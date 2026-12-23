"""Offline tests of one transfer; no native commands, tokens or media."""
from unittest import TestCase
from unittest.mock import patch
import first_window as fw
import role_window as w
import t001_carry as prior
import test_first_window as fixture
from test_role_window import uid


class Transfer(TestCase):
    def setUp(self):
        h=self.h=fixture.Handoff()
        h.setUp()
        self.addCleanup(h.doCleanups)
        h.coords.update(run_id=prior.RUN,owner_id=w.FAILED_OWNER,slot_id=prior.SLOT,registration_id=prior.REG,
                        project_id="be3d81b3-9bbd-4b58-98f6-6180911cea96")
        self.old=h.send()["window_id"]
        self.enterContext(patch.object(prior,"WINDOW",self.old))
        self.enterContext(patch.object(prior,"OLD_GRANT",w.sha256(h.native.rows[-1]["content"].encode()).hexdigest()))
        self.enterContext(patch.dict(prior.LINK,window_id=self.old))
        h.native.clock+=w.WINDOW
        h.coords["run_id"]=uid(711)

    def take(self):
        h=self.h
        return fw.exchange(h.read,h.relay,h.coords,runtime=uid(8),authorize=h.allow,supervisor=h.valid,transfer=True)

    def test_lost_ack_no_second_grant(self):
        self.h.native.lost=True
        with self.assertRaises(TimeoutError):
            self.take()
        self.h.native.lost=False
        with self.assertRaises(ValueError):
            self.take()
        record=self.h.recover()
        self.assertEqual(record["status"],"observed")
        self.assertEqual(len(self.h.native.posts),2)
        self.assertEqual(self.h.send(self.h.finish(record))["status"],"returned")
        self.assertEqual(self.h.recover()["status"],"returned")

    def test_foreign_original_or_wrong_transfer(self):
        with patch.object(prior,"OLD_GRANT","b"*64),self.assertRaises(ValueError):
            self.take()
        self.take()
        row=self.h.native.rows[-1]
        row["content"]=row["content"].replace(prior.CLAIM,uid(60))
        with self.assertRaises(ValueError):
            self.h.recover()
