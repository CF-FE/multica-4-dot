from pathlib import Path
import runpy
import unittest


grant = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                           'deployment/dsh-ops/python/dsh_tempfile.py'))['matching_grant']
WORK = 'S-1-4-10-20'
TEMP = 'S-1-4-10-20-1'
DENY = ((1, 2), 0x40, 'S-1-1-0')
ALLOW = ((0, 3), 0x110156, WORK)


class TempfileGrantTests(unittest.TestCase):
    def test_root_and_nested(self):
        self.assertEqual(grant([DENY, ALLOW], {WORK, TEMP}), WORK)
        self.assertEqual(grant([((1, 18), 0x40, 'S-1-1-0'),
                                ((0, 19), 0x110156, TEMP)], {WORK, TEMP}), TEMP)

    def test_no_cross_workspace_or_ambiguous_grants(self):
        for entries, active in [
            ([ALLOW], set()), ([ALLOW], {TEMP}), ([ALLOW, ALLOW], {WORK}),
            ([ALLOW, ((0, 3), 0x110156, TEMP)], {WORK, TEMP}),
            ([((0, 3), 0x110157, WORK)], {WORK}),
            ([((0, 1), 0x110156, WORK)], {WORK}),
            ([((1, 2), 0x40, WORK), ALLOW], {WORK}),
            ([ALLOW, ((2, 3), 0x110156, WORK)], {WORK}),
        ]:
            with self.subTest(entries=entries, active=active):
                self.assertIsNone(grant(entries, active))
