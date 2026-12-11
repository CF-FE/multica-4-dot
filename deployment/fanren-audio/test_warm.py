import json
from pathlib import Path
import tempfile
from unittest import TestCase
from warm import overlay_env

class Warm(TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file=Path(tmp.name)/"task.json"
        self.env={"MULTICA_TASK_ENV_FILE":str(self.file),"MULTICA_AGENT_ID":"owner"}
        self.fields=dict(MULTICA_TASK_ID="01a263cf-8bb2-7090-a188-c4ca23a4f2a3",
                         MULTICA_TASK_CONFIG_ROOT=tmp.name,MULTICA_TOKEN="mat_fixture",
                         MULTICA_TASK_SLOT="s",PATH="ignore",MULTICA_AGENT_ID="other")
    def test_overlay_only_current_identity(self):
        self.file.write_text(json.dumps(dict(active=True,env=self.fields)))
        output=overlay_env(self.env)
        self.assertNotIn("PATH",output)
        self.assertEqual(output["MULTICA_AGENT_ID"],"owner")
        self.assertEqual(output["MULTICA_TASK_ID"],self.fields["MULTICA_TASK_ID"])
        self.assertNotIn("MULTICA_TOKEN",self.env)
        self.assertEqual(overlay_env(output),output)
    def test_stale_inactive_incomplete_fail_closed(self):
        for active, override in [(False,{}),(True,{"MULTICA_TOKEN":"bad"}),(True,{"MULTICA_TASK_ID":""})]:
            self.file.write_text(json.dumps(dict(active=active,env={**self.fields,**override})))
            with self.assertRaises(ValueError):
                overlay_env(self.env)
        self.file.write_text(json.dumps(dict(active=True,env=self.fields)))
        with self.assertRaises(ValueError):
            overlay_env(dict(self.env,MULTICA_TASK_ID="stale"))
    def test_direct_session_unchanged(self):
        self.assertEqual(overlay_env({"MULTICA_TASK_ID":"direct"}),{"MULTICA_TASK_ID":"direct"})
