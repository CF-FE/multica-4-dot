"""Run in this directory with python3 -B -m unittest -v."""
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import archive as a


class BackupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_rotates_only_signed_snapshots_in_its_vault(self):
        key = self.root / 'key'
        a.run('ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', key)
        pub = self.root / 'allowed_signers'
        pub.write_text('jp-backup ' + key.with_suffix('.pub').read_text())
        untouched = self.root / 'old-migration.bundle'
        untouched.write_bytes(b'preserve')
        for day in range(15):
            now = 1767225600 + 86400 * day
            body = str(day).encode()
            header = f'JP1 {now} {a.digest(body)}'.encode()
            sig = a.run('ssh-keygen', '-q', '-Y', 'sign', '-n', a.NAMESPACE, '-f', key, data=header)
            bundle = header + b' ' + a.base64.b64encode(sig) + b'\n' + body
            with patch.object(a.time, 'time', return_value=now), patch('builtins.print'):
                a.collect(bundle, self.root, pub)
                a.collect(bundle, self.root, pub)
        self.assertEqual(14, len(list(self.root.glob('jp-*.bundle'))))
        self.assertFalse((self.root / 'jp-20260101.bundle').exists())
        self.assertEqual(b'preserve', untouched.read_bytes())
        with self.assertRaises(ValueError):
            a.verify(bundle + b'corrupt', pub)
        with self.assertRaises(subprocess.CalledProcessError):
            a.verify(bundle.replace(b'JP1 ', b'JP2 '), pub)
        with patch.object(a.time, 'time', return_value=now + 86400), self.assertRaises(ValueError):
            a.collect(bundle, self.root, pub)

    def test_exact_ledger_and_t5_restore(self):
        buf = io.BytesIO()
        stats = {}
        with tarfile.open(fileobj=buf, mode='w:gz') as tar:
            for dbname, tables in a.DATABASES.items():
                with a.closing(sqlite3.connect(':memory:')) as db:
                    for table in tables or ('delivery_requests',):
                        db.execute('create table ' + table + '(id integer)')
                    stats[dbname] = a.inventory(db, dbname)
                    a.add(tar, 'var/lib/' + dbname, db.serialize())
            for service in a.T5:
                a.add(tar, 'recovery/t5/' + service,
                      json.dumps(dict(client='test', access='sample', refresh='test', expiry=1)).encode())
            a.add(tar, 'recovery/manifest.json', json.dumps(dict(files=8, databases=stats)).encode())
        with patch('builtins.print'):
            a.restore(buf.getvalue())
        stage = self.root / 'out'
        stage.mkdir()
        def seal(*args, data):
            return b'wrapped' if args[1] == 'encrypt' else json.dumps(
                dict(client='test', access='sample', refresh='test', expiry=1)).encode()
        with patch.object(a, 'run', side_effect=seal), patch('builtins.print'):
            a.restore(buf.getvalue(), stage)
        self.assertEqual((stage/'var/lib/t5-oauth/mailbox').read_bytes(), b'wrapped')
        self.assertFalse((stage/'recovery/t5/mailbox').exists())

    def test_restore_rejects_escaped_paths_and_bad_ledgers(self):
        for name, error in [('../escape', ValueError), ('/escape', ValueError),
                            ('actions.sqlite3', sqlite3.DatabaseError)]:
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode='w:gz') as tar:
                a.add(tar, 'recovery/manifest.json', b'{}')
                a.add(tar, name, b'invalid')
            with self.assertRaises(error):
                a.restore(buf.getvalue(), self.root / name.lstrip("/").replace("..", "parent").replace("/", "-"))
        self.assertFalse((self.root.parent/'escape').exists())


if __name__ == '__main__':
    unittest.main()
