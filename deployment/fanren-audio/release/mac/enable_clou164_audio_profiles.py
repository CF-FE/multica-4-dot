"""Install or stop the reviewed CLOU-164 route catalogue in the existing Mac bridge."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile

ROOT = Path('/Users/ghy/.config/decision-service/fanren-cover/audio-speed-bridge')
CONFIG = ROOT / 'audio-speed-bridge.json'
BACKUP = ROOT / 'clou164-audio-bridge-rollback' / 'original-audio-speed-bridge.json'
STAGE = Path(__file__).resolve().parent
DORMANT = '0e57493f052c9b8407c59ec479a51c1ddac74d4bc83f0762a7bfd67adfbda0ac'
ACTIVE_DELTA = 'afbbb72d42ce6641b0c376191bbfab51d3d183b4046a05b06a8c8b004a3204d4'
STOPPED_DELTA = 'f16daba6bca5ca1fd7e5eb785eb4b9ab1d16619268aa83881a0659a9b30cdf18'
ACTIVE = '16e6f400ccb02bdb04cdab8c0177a761bfa4650fe4b025a073c86b4adead64d9'
STOPPED = 'b046c47cf51f2e2d6171d89203265defd0246472bdbb02e05c714bf09aa3ca68'
CODE = {
    'audio_speed_bridge.py': '60d076ae0fcd8f94c1f679c4c4a0f1f28d76de674e5dea7a96cce253140f5624',
    'audio_managed_profiles.py': '543fad38dda6d854ef70b40f001a7cfa6fffb41daa539dff6be93dc0500a1c50',
}


def digest(path):
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError(f'expected a physical configuration file: {path.name}')
    return sha256(path.read_bytes()).hexdigest()


def permissions(path):
    entry = path.stat()
    acl = subprocess.check_output(['/bin/ls', '-le', str(path)], text=True).splitlines()[1:]
    return entry.st_uid, entry.st_gid, stat.S_IMODE(entry.st_mode), acl


def project(original, delta):
    before, extra = json.loads(original), json.loads(delta)
    if set(extra) != {'audio_managed_profiles'} or before.keys() & extra.keys():
        raise ValueError('expected exactly one previously undefined managed-audio field')
    end = original.rfind(b'}')
    projected = original[:end] + b',' + delta.strip()[1:-1] + original[end:]
    if json.loads(projected) != {**before, **extra}:
        raise ValueError('existing settings must be byte-preserved and semantically unchanged')
    return projected


def assert_quiet():
    for line in subprocess.check_output(['/bin/ps', '-axo', 'comm=,args='], text=True).splitlines():
        command, _, args = line.strip().partition(' ')
        if 'python' in Path(command).name.lower() and (
                str(ROOT / 'audio_speed_bridge.py') in args and ' mac run ' in args
                or 'cover_outcome.py' in args and 'audio-speed-ticket' in args):
            raise RuntimeError('supervised audio action still in flight')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('check', 'enable', 'stop-new'))
    mode = parser.parse_args().mode
    if ROOT.resolve(strict=True) != ROOT or BACKUP.parent.resolve(strict=True) != BACKUP.parent:
        raise ValueError('expected the exact physical Mac bridge installation')
    for file, expected in CODE.items():
        if digest(ROOT / file) != expected:
            raise ValueError(f'approved bridge code is missing: {file}')
    old = digest(CONFIG)
    if old not in (DORMANT, ACTIVE, STOPPED):
        raise ValueError('configuration changed after independent review')
    if BACKUP.exists() and digest(BACKUP) != DORMANT or old != DORMANT and not BACKUP.exists():
        raise ValueError('original configuration snapshot differs')
    original = (CONFIG if old == DORMANT else BACKUP).read_bytes()
    candidates = {}
    for name, approved_delta, approved_config in [('active', ACTIVE_DELTA, ACTIVE), ('stopped', STOPPED_DELTA, STOPPED)]:
        delta = STAGE / f'audio-managed-profiles-{name}.json'
        if digest(delta) != approved_delta:
            raise ValueError('approved routing catalogue differs')
        candidate = project(original, delta.read_bytes())
        if sha256(candidate).hexdigest() != approved_config:
            raise ValueError('projected configuration differs')
        candidates[name] = candidate
    if mode == 'enable' and old == STOPPED:
        raise ValueError('re-enablement after stop requires a new reviewed cutover')
    desired = {'check': old, 'enable': ACTIVE, 'stop-new': STOPPED if old == ACTIVE else old}[mode]
    if desired != old:
        if mode == 'enable':
            assert_quiet()
        metadata = permissions(CONFIG)
        if not BACKUP.exists():
            subprocess.run(['/bin/cp', '-np', str(CONFIG), str(BACKUP)], check=True)
        if digest(BACKUP) != DORMANT or permissions(BACKUP) != metadata:
            raise ValueError('original config backup or its access metadata differs')
        fd, tmp = tempfile.mkstemp(prefix='.clou164-profile-', dir=ROOT)
        os.close(fd)
        staged = Path(tmp)
        try:
            subprocess.run(['/bin/cp', '-p', str(CONFIG), str(staged)], check=True)
            payload = candidates['active' if desired == ACTIVE else 'stopped']
            with staged.open('wb') as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            if mode == 'enable':
                assert_quiet()
            if digest(CONFIG) != old or digest(staged) != desired or permissions(CONFIG) != metadata or permissions(staged) != metadata:
                raise ValueError('config changed while preparing the original replacement')
            os.replace(staged, CONFIG)
            if permissions(CONFIG) != metadata:
                raise ValueError('active config access metadata differs')
        finally:
            staged.unlink(missing_ok=True)
    if digest(CONFIG) != desired:
        raise ValueError('live configuration does not match the intended mode')
    print(json.dumps({'mode': mode, 'catalogue': {DORMANT:'dormant', ACTIVE:'active', STOPPED:'stopped'}[desired],
                      'configuration_sha256': desired, 'rollback_original_sha256': digest(BACKUP) if BACKUP.exists() else None}))


if __name__ == '__main__':
    main()
