"""Project enrollment must preserve the caller's separate memory grants."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
from uuid import uuid4


class DecisionAccessSyncTest(TestCase):
    def test_new_projects_preserve_readable_banks(self):
        script = Path(__file__).resolve().parents[1] / "deployment/decision-access/apply-caller.py"
        agent, project = str(uuid4()), str(uuid4())
        token = "mds_" + "x" * 48
        banks = ["own-project", "workspace-shared"]
        policy = {"caller_scope": "multica-agent-" + agent, "project_ids": [], "bank_ids": banks}
        request = {"agent_id": agent, "token": token, "project_ids": [project]}
        with TemporaryDirectory() as directory:
            config = Path(directory) / "config.json"
            config.write_text(json.dumps({"callers": {token: policy}}))
            def resolve(path):
                return config if str(path) == "/etc/decision-service/config.json" else type(config)(path)
            with (mock.patch("pathlib.Path", side_effect=resolve),
                  mock.patch("sys.stdin", StringIO(json.dumps(request))),
                  mock.patch("subprocess.run") as restart,
                  mock.patch("urllib.request.urlopen", return_value=StringIO('{"status":"ok"}')),
                  mock.patch("os.fchown"), redirect_stdout(StringIO()) as output):
                runpy.run_path(str(script))
            restart.assert_called_once_with(["systemctl", "restart", "decision-service.service"], check=True)
            self.assertEqual(json.loads(config.read_text())["callers"][token],
                             {**policy, "project_ids": [project]})
            self.assertEqual(json.loads(output.getvalue())["bank_count"], len(banks))
