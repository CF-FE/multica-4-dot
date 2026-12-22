"""Service-side authority with a real temporary DB, no actual Job or bearer."""
from datetime import datetime, timezone, timedelta
from unittest import TestCase
from unittest.mock import Mock, patch

from first_provider import Client, Provider
import first_supervision as s
import test_first_supervision as f


class Access(TestCase):
    def test_ledger_uses_original_supervisor_and_current_writer(self):
        key=dict(identity=self.key,execution=f.uid(),action="recording.produce",
                 generation_sha256="a"*64,intent_sha256="b"*64)
        with self.assertRaises(ValueError):
            self.client.ledger_preview(self.key)
        ledger=self.service.ledger=Mock()
        self.client.ledger_preview(self.key)
        ledger.ledger_preview.assert_called_once_with(self.key)
        with self.assertRaises(ValueError):
            self.client.ledger_transition(key,"preparing")
        self.client.reserve_start(self.key)
        self.client.ledger_transition(key,"preparing")
        self.client.ledger_readback(key)
        self.client.ledger_transition(key,"debited")
        with self.assertRaises(ValueError):
            self.client.ledger_transition(key,"complete")
        self.client.launch(self.key)
        for phase in ("preparing","debited","complete"):
            with self.assertRaisesRegex(ValueError,"wrong supervision phase"):
                self.client.ledger_transition(key,phase)
        self.service.collect(self.key)
        self.client.ledger_transition(key,"complete")
        with self.assertRaises(ValueError):
            self.client.ledger_transition(key,"debited")
        history={k:self.key[k] for k in ("registration_id","issue_id","slot_id")}
        history.update(action=key["action"])
        self.client.ledger_history(history)
        self.actor.update(agent=self.p["reader"],task=f.uid())
        for op,k in (("ledger_history",history),("ledger_preview",self.key),("ledger_readback",key)):
            with self.assertRaises(ValueError):
                self.service.request(op,k)
        self.assertEqual(ledger.ledger_transition.call_count,3)
        ledger.ledger_history.assert_called_once_with(history)

    def setUp(self):
        self.data = data = f.Supervision()
        data.setUp()
        self.addCleanup(data.doCleanups)
        self.key = data.key
        self.p = dict(writer=self.key["owner_id"], reader=f.uid(), issue=s.FIRST_ISSUE,
                      workspace=f.uid(), project=f.uid(), runtime=f.uid(),
                      expires=datetime.now(timezone.utc)+timedelta(minutes=3))
        self.actor = {k:self.p[k] for k in ("workspace","project","issue","runtime")}
        self.actor.update(running=True,task=self.key["run_id"],agent=self.p["writer"])
        self.run = Mock(return_value="supervised")
        self.allowed = Mock(return_value=True)
        self.service = self.make(data.db)
        self.client = Client(self.service.request)

    def make(self, db):
        return Provider(db, policy=self.p, principal=lambda:dict(self.actor), authorize=self.allowed,
                        launch_fixed=self.run, observe=lambda *_:self.data.job())

    def test_authority_not_client_coordinates(self):
        for k in ("workspace","project","issue","runtime","task","agent","running"):
            with patch.dict(self.actor,{k:f.uid()}), self.assertRaises(ValueError):
                self.client.reserve_start(self.key)
        for arg in ("command","path","role","action","environment","proof"):
            with self.assertRaises(ValueError):
                self.client.reserve_start(dict(self.key,**{arg:"injected"}))
        self.service.policy["expires"] = datetime.now(timezone.utc)
        with self.assertRaises(ValueError):
            self.client.reserve_start(self.key)
        self.assertEqual(self.data.db.execute("SELECT count(*) FROM supervision").fetchone()[0],0)

    def test_read_separated_from_launch(self):
        self.client.reserve_start(self.key)
        with self.assertRaises(ValueError):
            self.service.collect(self.key)
        self.client.launch(self.key)
        self.service.collect(self.key)
        self.assertFalse(self.client.readback(self.key)["pending"])
        self.assertNotIn("proof",self.client.readback(self.key))
        with self.assertRaises(ValueError):
            self.client.terminal(self.key)
        self.actor.update(task=f.uid(),agent=self.p["reader"])
        for op in ("reserve","launch","status","seal","collect"):
            with self.assertRaises(ValueError):
                self.service.request(op,self.key)
        actual=self.client.terminal(self.key)
        self.assertEqual(actual["proof"]["pid"],42)
        self.assertNotIn("request",actual["proof"])
        self.run.assert_called_once_with(self.key)

    def test_crash_after_dispatch_original_only(self):
        self.client.reserve_start(self.key)
        self.run.side_effect=TimeoutError
        with self.assertRaises(TimeoutError):
            self.client.launch(self.key)
        restart=Client(self.make(self.data.connect()).request)
        with self.assertRaises(ValueError):
            restart.launch(self.key)
        self.assertTrue(restart.readback(self.key)["pending"])
        self.run.assert_called_once_with(self.key)

    def test_late_stop(self):
        self.client.reserve_start(self.key)
        self.allowed.side_effect=[True, False, True]
        for _ in range(2):
            with self.assertRaises(ValueError):
                self.client.launch(self.key)
        self.run.assert_not_called()

    def test_sealed_is_not_a_terminal(self):
        s.seal(self.data.db,self.key)
        with self.assertRaises(ValueError):
            self.client.launch(self.key)
        self.actor.update(task=f.uid(),agent=self.p["reader"])
        with self.assertRaises(ValueError):
            self.client.terminal(self.key)
        self.service.observe=self.data.stopped
        self.service.collect(self.key)
        self.assertFalse(self.client.terminal(self.key)["proof"]["job_started"])
        self.run.assert_not_called()

    def test_separate_source_and_return_pins(self):
        import first_bridge
        from first_provider import scheduler_terminal
        s.seal(self.data.db,self.key)
        self.service.observe=self.data.stopped
        record=self.service.collect(self.key)
        ops=[]
        for action in ("recording.claim","recording.produce"):
            op=dict(action=action,execution=f.uid())
            ops.append(dict(op,receipt=dict(op,task=self.key["run_id"],registration_id=self.key["registration_id"],
                                             used=False,status="unused_verified")))
        ledger=dict(identity=self.key,pending=False,tickets_pending=False,debited=False,operations=ops)
        def lookup(key):
            return scheduler_terminal(key,read_terminal=lambda _:record,read_accounting=lambda _:ledger)
        merged=lookup(self.key)
        pin=s.digest(s.canonical(merged))
        self.assertEqual(merged["source_sha256"],record["sha256"])
        self.assertNotEqual(pin,record["sha256"])
        doc=dict(self.key,result="unclaimed",supervisor_sha256=pin)
        verify=first_bridge.supervisor(lookup)
        self.assertTrue(verify(self.key["owner_id"],doc))
        with self.assertRaises(ValueError):
            verify(self.key["owner_id"],dict(doc,supervisor_sha256=record["sha256"]))
        for bad in (dict(used=True),dict(status="unconfirmed"),dict(task=f.uid()),
                    dict(registration_id=f.uid()),dict(execution=f.uid())):
            with patch.dict(ops[1]["receipt"],bad),self.assertRaises(ValueError):
                lookup(self.key)
        for bad in (dict(debited=True),dict(pending=True),dict(tickets_pending=True)):
            with patch.dict(ledger,bad),self.assertRaises(ValueError):
                lookup(self.key)
        with patch.dict(record,sha256="0"*64),self.assertRaises(ValueError):
            lookup(self.key)
