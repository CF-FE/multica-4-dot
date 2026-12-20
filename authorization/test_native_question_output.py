"""Exercise CLI byte output without a live Run, service or database."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from uuid import UUID


HERE = Path(__file__).resolve().parent
BOOT = r"""
import runpy, sys
sys.path.insert(0, sys.argv.pop(1))
import guard_writer
from uuid import UUID
actor = {k: str(UUID(int=i)) for i, k in enumerate(("task", "workspace", "project", "issue", "agent"), 1)}
guard_writer.resolve = lambda action: (actor, None, [])
guard_writer.request = lambda token, req: {"status": "fixture"}
sys.stdout.reconfigure(encoding="utf-8-sig", newline="\r\n")
runpy.run_path("native_qualification.py", run_name="__main__")
"""


class NativeQuestionOutput(unittest.TestCase):
    def test_question_bytes_for_pipe_and_file(self):
        with tempfile.TemporaryDirectory() as folder:
            plan = Path(folder) / "plan.json"
            subjects = [dict(operation_id=str(UUID(int=7)), resource="测试", version="r2")]
            plan.write_text(json.dumps(subjects), encoding="utf-8")
            common = [sys.executable, "-IB", "-c", BOOT, str(HERE)]
            args = ["auto", "episode_cover_only", "--action", "cover.adopt", "--subjects", str(plan)]
            command = common + ["question", *args, "--terms", str(UUID(int=8)), "1",
                                "2026-12-20T00:00:00Z", "2026-12-21T00:00:00Z"]
            raw = subprocess.check_output(command, cwd=HERE)
            target = Path(folder) / "question.txt"
            with target.open("wb") as output:
                subprocess.run(command, cwd=HERE, stdout=output, check=True)
            self.assertEqual(target.read_bytes(), raw)
            title, data = raw.split(b"\n")
            self.assertEqual(title, "是否同意以下限定授权？".encode())
            self.assertNotIn(b"\r", raw)
            doc = json.loads(data.removeprefix(b"AUTHZ-REQUEST/1 "))
            self.assertEqual(doc["subjects"], subjects)
            self.assertEqual(data, b"AUTHZ-REQUEST/1 " + json.dumps(
                doc, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode())
            # JSON responses still go through the configured text stream.
            self.assertEqual(subprocess.check_output(common + ["bind", *args], cwd=HERE),
                             b'\xef\xbb\xbf{"status": "fixture"}\r\n')
