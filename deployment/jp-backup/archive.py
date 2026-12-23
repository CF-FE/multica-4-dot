"""JP online snapshots, signed ciphertext collection, and offline restore checks."""
import argparse
import base64
from contextlib import closing, ExitStack
from datetime import datetime, timezone
import grp
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import sys
import sqlite3
import subprocess
import tarfile
import tempfile
import time

JP = Path('/etc/jp-backup')
VAULT = Path('/var/backups/jp-archive')
PULL = Path('/etc/jp-archive')
LIMIT = 128 * 1024**2
NAMESPACE = 'jp-collaboration-backup'
T5 = ('mailbox', 'multica-backend')
DATABASES = {
    'decision.sqlite3': ('decisions', 'feedback', 'v2_registrations', 'v2_approval_requests', 'guard_references'),
    'mailbox.sqlite3': ('jobs', 'events', 'results'),
    'actions.sqlite3': ('native_operation_requests',),
    'delivery.sqlite3': (),
    'state.db': ('jobs',),
    'managed.db': ('writes',),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def run(*args, data=b''):
    return subprocess.run(args, input=data, stdout=subprocess.PIPE, check=True, timeout=120).stdout


def digest(data):
    return hashlib.sha256(data).hexdigest()


def inventory(db, name):
    require(db.execute('PRAGMA integrity_check').fetchall() == [('ok',)], 'SQLite integrity failure')
    counts = {t: db.execute('SELECT count(*) FROM ' + t).fetchone()[0] for t in DATABASES[name]}
    if name == 'state.db':
        counts['cursor'] = db.execute('PRAGMA user_version').fetchone()[0]
    return counts


def paths():
    units = Path('/etc/systemd/system')
    roots = [Path('/etc') / name for name in (
        'decision-service', 'multica-backend', 'multica-wakeup-gate', 'task-mailbox',
        'task-mailbox-pg', 'task-mailbox-pg18', 'hindsight-memory', 't5-handoff')]
    roots += [Path('/var/lib') / name for name in (
        'decision-service', 'decision-service-directory', 'multica-backend', 'task-mailbox',
        'hindsight-memory', 't5-handoff', 't5-routing', 't5-relay-policy', 't5-oauth')]
    for name in ('decision-service', 'task-mailbox', 'task-mailbox-pg-forward', 'multica-backend',
                 'hindsight-memory', 't5-handoff-observe', 'decision-service-workspace-directory',
                 'multica-guard-reference', 'multica-mailbox-project@', 'decision-forward', 'migration-forward@'):
        roots.append(units / (name + '.service'))
        roots.extend(units.glob(name + '.service.d'))
    for name in ('decision-service-workspace-directory', 'multica-guard-reference', 't5-handoff-observe'):
        roots.append(units / (name + '.timer'))
    for name in ('multica-mailbox-project', 'decision-forward', 'migration-forward@'):
        roots.append(units / (name + '.socket'))
    roots += [Path(x) for x in (
        '/opt/multica-guard-reference', '/opt/multica-backend/project-scope.py',
        '/opt/multica-backend/read-appointment.py', '/opt/multica-backend/readers.json',
        '/opt/multica-backend/guard.pem', '/opt/multica-backend/enroll-pat',
        '/usr/local/sbin/multica-unblock-appointment-ssh', '/etc/sudoers.d/98-multica-appointment-reader',
        '/etc/ssh/sshd_config.d/83-win-decision-tunnel.conf', '/etc/ssh/sshd_config.d/85-multica-appointment.conf',
        '/var/lib/multica-appointment-reader/.ssh/authorized_keys',
        '/var/lib/win-decision-tunnel/.ssh/authorized_keys')]
    releases = {}
    for name in ('decision-service', 'multica-backend', 't5-handoff', 'hindsight-memory', 'task-mailbox'):
        base = Path('/opt') / name
        if name == 'task-mailbox':
            target = Path(run('systemctl', 'show', 'task-mailbox', '-p', 'WorkingDirectory', '--value').decode().strip())
        else:
            target = (base / 'current').resolve(strict=True)
        require(target.parent == base / 'releases', 'unexpected release path')
        releases[name] = str(target)
        roots.append(target)
    # Backend ships its own application package inside the venv.
    packages = list(Path(releases['multica-backend']).glob('.venv/lib/python*/site-packages/multica_backend'))
    require(len(packages) == 1, 'backend package missing')
    roots.extend(packages)
    files = {}
    for root in roots:
        require(root.exists() and not root.is_symlink(), 'missing or linked input: ' + str(root))
        for parent, dirs, names in os.walk(root, onerror=raise_error) if root.is_dir() else [(root.parent, [], [root.name])]:
            dirs[:] = sorted(set(dirs) - {'.venv', '__pycache__', 'acceptance-wakeup-168'})
            require(not any((Path(parent)/x).is_symlink() for x in dirs), 'linked directory')
            for name in sorted(names):
                if name in ('lock', 'routing.lock', 'ready', 'check', 'pre-projects.db') or name.endswith(('-wal','-shm','-journal','.log')):
                    continue
                path = Path(parent) / name
                require(path.is_file() and not path.is_symlink(), 'unexpected input type')
                st = path.stat()
                files[path] = (st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    return files, releases


def raise_error(error):
    raise error


def add(archive, name, content, info=None):
    entry = info or tarfile.TarInfo(name)
    entry.name, entry.size = name, len(content)
    if not info:
        entry.mode = 0o600
    archive.addfile(entry, io.BytesIO(content))


def open_reader(path):
    # WAL may need sidecars. Initialize as the service owner, never as root.
    uid, gid = os.geteuid(), os.getegid()
    st = path.stat()
    try:
        os.setegid(st.st_gid)
        os.seteuid(st.st_uid)
        db = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
        db.execute('PRAGMA data_version').fetchone()
        return db
    finally:
        os.seteuid(uid)
        os.setegid(gid)


def snapshot():
    files, releases = paths()
    databases = [p for p in files if p.name in DATABASES]
    require(sorted(p.name for p in databases) == sorted(DATABASES), 'unexpected ledger set')
    for name in T5:
        require(Path('/var/lib/t5-oauth', name) in files, 'missing T5 grant')
    for name in ('decision-service', 'task-mailbox', 'multica-backend', 'hindsight-memory'):
        require(any(Path('/var/lib', name, 'oauth') in p.parents for p in files), 'missing OAuth state')
    stats = {}
    buf = io.BytesIO()
    with ExitStack() as stack, tempfile.TemporaryDirectory(dir='/dev/shm') as tmp:
        dbs = {p: stack.enter_context(closing(open_reader(p)))
               for p in databases}
        versions = {p: db.execute('PRAGMA data_version').fetchone() for p, db in dbs.items()}
        with tarfile.open(fileobj=buf, mode='w:gz', dereference=True) as archive:
            for p in files:
                name = str(p.relative_to('/'))
                info = archive.gettarinfo(str(p), arcname=name)
                require(info.isfile(), 'unexpected tar entry')
                if p in dbs:
                    copy = Path(tmp) / p.name
                    with closing(sqlite3.connect(copy)) as db:
                        dbs[p].backup(db)
                        db.execute('PRAGMA journal_mode=DELETE')
                        stats[p.name] = inventory(db, p.name)
                    data = copy.read_bytes()
                elif p.parent == Path('/var/lib/t5-oauth'):
                    require(p.name in T5, 'unexpected T5 grant')
                    data = run('systemd-creds', 'decrypt', '--name=t5-'+p.name, '-', '-', data=p.read_bytes())
                    require(all(json.loads(data).get(k) for k in ('client','access','refresh','expiry')), 'bad grant')
                    name = 'recovery/t5/' + p.name
                else:
                    data = p.read_bytes()
                add(archive, name, data, info)
            require(paths() == (files, releases), 'file set changed during capture')
            for p, db in dbs.items():
                require(db.execute('PRAGMA data_version').fetchone() == versions[p], 'ledger changed during capture')
            add(archive, 'recovery/manifest.json', json.dumps(dict(releases=releases, databases=stats,
                files=len(files), captured=int(time.time()))).encode())
    return buf.getvalue()


def atomic(path, data, group=None):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            if group:
                os.fchown(f.fileno(), 0, grp.getgrnam(group).gr_gid)
                os.fchmod(f.fileno(), 0o640)
            os.fsync(f.fileno())
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def export():
    latest = Path('/var/lib/jp-backup/latest.bundle')
    if latest.exists():
        stamp, _ = verify(latest.read_bytes(), JP/'allowed_signers')
        if stamp // 86400 == int(time.time()) // 86400:
            print('already exported this UTC day')
            return
    payload = snapshot()
    restore(payload)
    encrypted = run('openssl', 'cms', '-encrypt', '-binary', '-aes-256-gcm', '-outform', 'DER',
                    '-recip', JP/'recipient.crt', '-keyopt', 'rsa_padding_mode:oaep', data=payload)
    header = f'JP1 {int(time.time())} {digest(encrypted)}'.encode()
    signature = run('ssh-keygen', '-Y', 'sign', '-q', '-n', NAMESPACE, '-f', JP/'sign', data=header)
    bundle = header + b' ' + base64.b64encode(signature) + b'\n' + encrypted
    require(len(bundle) < LIMIT, 'backup exceeds configured limit')
    verify(bundle, JP/'allowed_signers')
    atomic(latest, bundle, 'jp-archive')
    print('snapshot', header.decode(), len(bundle))


def verify(bundle, signers):
    line, body = bundle.split(b'\n', 1)
    head, signature = line.rsplit(b' ', 1)
    require(len(line) < 4096 and len(bundle) < LIMIT, 'bad envelope')
    with tempfile.NamedTemporaryFile() as sig:
        sig.write(base64.b64decode(signature, validate=True))
        sig.flush()
        run('ssh-keygen', '-Y', 'verify', '-q', '-n', NAMESPACE, '-f', signers,
            '-I', 'jp-backup', '-s', sig.name, data=head)
    magic, stamp, expected = head.decode('ascii').split()
    require(magic == 'JP1' and digest(body) == expected, 'ciphertext mismatch')
    return int(stamp), body


def collect(bundle, vault, signers):
    stamp, _ = verify(bundle, signers)
    require(-300 <= time.time()-stamp and stamp//86400 == int(time.time())//86400, 'snapshot stale or clock incorrect')
    day = datetime.fromtimestamp(stamp, timezone.utc).strftime('%Y%m%d')
    dest = vault / ('jp-' + day + '.bundle')
    if dest.exists():
        require(dest.read_bytes() == bundle, 'refuse to overwrite a different snapshot for this UTC day')
    else:
        require(shutil.disk_usage(vault).free > len(bundle) + 2*1024**3, 'vault low on space')
        atomic(dest, bundle)
    require(dest.read_bytes() == bundle, 'readback mismatch')
    # Only this dedicated vault, one verified snapshot per UTC day.
    snapshots = sorted(p for p in vault.iterdir() if re.fullmatch(r'jp-\d{8}\.bundle', p.name))
    require(dest == snapshots[-1], 'unexpected newer backup')
    for old in snapshots[:-14]:
        require(old.is_file() and not old.is_symlink(), 'unexpected vault entry')
        verify(old.read_bytes(), signers)
        old.unlink()
    print(dest.name, digest(bundle), len(bundle))


def restore(payload, stage=None):
    # Never extract host paths or write an unsealed OAuth grant to disk.
    with tarfile.open(fileobj=io.BytesIO(payload), mode='r:gz') as archive:
        manifest = json.load(archive.extractfile('recovery/manifest.json'))
        seen, counts, grants = set(), {}, set()
        for entry in archive:
            key = Path(entry.name)
            require(entry.isfile() and not key.is_absolute() and '..' not in key.parts
                    and key not in seen, 'unsafe or duplicate member')
            seen.add(key)
            data = archive.extractfile(entry).read()
            if key.name in DATABASES:
                with closing(sqlite3.connect(':memory:')) as db:
                    db.deserialize(data)
                    db.execute('PRAGMA query_only=ON')
                    counts[key.name] = inventory(db, key.name)
            if key.parent == Path('recovery/t5'):
                require(key.name in T5 and all(json.loads(data).get(k)
                        for k in ('client','access','refresh','expiry')), 'invalid OAuth record')
                grants.add(key.name)
                if stage:
                    plain = data
                    data = run('systemd-creds', 'encrypt', '--name=t5-'+key.name, '-', '-', data=plain)
                    require(run('systemd-creds', 'decrypt', '--name=t5-'+key.name, '-', '-', data=data)
                            == plain, 'T5 re-seal failed')
                    key = Path('var/lib/t5-oauth') / key.name
            if stage:
                target = stage / key
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with target.open('xb') as f:
                    f.write(data)
                require(target.read_bytes() == data, 'staging readback failed')
                if key.name in DATABASES:
                    with closing(sqlite3.connect(target.as_uri()+'?mode=ro', uri=True)) as db:
                        require(inventory(db, key.name) == counts[key.name], 'staged ledger mismatch')
        require(len(seen) == manifest['files']+1 and set(counts) == set(DATABASES)
                and counts == manifest['databases'] and grants == set(T5), 'restore inventory mismatch')
        require(counts['state.db']['cursor'] <= counts['mailbox.sqlite3']['events'], 'cursor ahead of mailbox')
        print(json.dumps(manifest, sort_keys=True))


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['snapshot', 'pull', 'verify', 'stage'])
    parser.add_argument('--bundle', type=Path)
    parser.add_argument('--keys', type=Path)
    parser.add_argument('--stage', type=Path)
    parser.add_argument('--drill-host', help='SSH alias of an authorized Linux recovery host')
    args = parser.parse_args()
    if args.action == 'snapshot':
        export()
    elif args.action == 'pull':
        data = run('ssh', '-n', '-F', PULL/'ssh.conf', 'jp-archive')
        collect(data, VAULT, PULL/'allowed_signers')
    elif args.action == 'stage':
        require(args.stage is not None and not args.stage.exists(), 'use a new private staging path')
        args.stage.mkdir(mode=0o700)
        restore(sys.stdin.buffer.read(), args.stage)
    else:
        require(args.keys and args.bundle, 'supply --keys and --bundle')
        stamp, encrypted = verify(args.bundle.read_bytes(), args.keys/'allowed_signers')
        data = run('openssl', 'cms', '-decrypt', '-binary', '-inform', 'DER',
                   '-recip', args.keys/'recipient.crt', '-inkey', args.keys/'recovery.pem', data=encrypted)
        restore(data)
        print('verified UTC', datetime.fromtimestamp(stamp, timezone.utc).isoformat())
        if args.drill_host:
            require(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9.-]*', args.drill_host), 'invalid host alias')
            print(run('ssh', '-T', '-oBatchMode=yes', '-oStrictHostKeyChecking=yes', args.drill_host,
                      'systemd-run --wait --pipe --collect -p PrivateNetwork=yes '
                      '-p ProtectSystem=strict -p ProtectHome=yes -p LimitCORE=0 '
                      '-p TemporaryFileSystem=/run/jp-restore:mode=0700,nodev,nosuid,noexec '
                      '/usr/bin/python3 -IB /usr/local/lib/jp-backup/archive.py stage '
                      '--stage /run/jp-restore/verified', data=data).decode().strip())


if __name__ == '__main__':
    main()
