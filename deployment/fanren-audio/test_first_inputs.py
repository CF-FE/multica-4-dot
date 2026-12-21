from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import first_cast
import first_guard
import first_inputs
import first_release
import voice_catalog
from first_episode import canonical, digest


def uid():
    return str(uuid4())


class Preparation(unittest.TestCase):
    def test_index_required_even_when_disabled(self):
        read = Mock()
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises((ValueError,FileNotFoundError)):
            first_inputs.prepare(first_release.baseline(),Path(tmp).resolve(),read)
        read.assert_not_called()

    def test_same_preset_keeps_exact_speaker_order(self):
        doc = dict(entries={k:dict(turns=t,preset="same") for k,t in
                            (("A",["P001","P003"]),("B",["P002"]))})
        def check(a,b):
            voice_catalog.check_turns(doc,{k:[({"turn":n},None) for n in turns]
                                            for k,turns in (("A",a),("B",b))})
        check(["001","003"],["002"])
        for turns in ((["002","003"],["001"]),(["003","001"],["002"])):
            with self.assertRaises(ValueError):
                check(*turns)

    def test_freeze_needs_real_commit_and_originating_run(self):
        base = first_release.baseline()
        for field in ("freeze_parent","freeze_execution","freeze_issue"):
            with self.assertRaises(ValueError):
                first_release.check_baseline(dict(base,**{field:uid()}))
        spec = dict(base,lead=uid(),freeze_approval=uid(),freeze_review=uid())
        op = spec["freeze_execution"]
        post = dict(source_task_id=uid())
        row = dict(current=True,committed=True,reported=True,execution=op,candidate=digest(canonical([op])),
                   approval=spec["freeze_approval"],scope="native_"+spec["freeze_approval"].replace("-",""),
                   purpose="internal_script_freeze",review=spec["freeze_review"],writer=spec["lead"],
                   task=post["source_task_id"])
        with patch.object(first_guard,"primary",return_value=row):
            first_guard.confirm(spec,post)
        for bad in (None,dict(row,current=False),dict(row,committed=False),dict(row,task=uid()),
                    dict(row,reported=None),dict(row,review=uid())):
            with patch.object(first_guard,"primary",return_value=bad), self.assertRaises(ValueError):
                first_guard.confirm(spec,post)

    def test_pair_never_prepares_or_consumes(self):
        actor = dict(task=uid(),issue=uid(),project=uid(),workspace=uid(),agent=uid())
        ids = {k+"_id":actor[k] for k in ("workspace","project","issue")}
        spec = dict(ids,lead=uid(),writer=actor["agent"],valid_from="2026-12-01T00:00:00Z",
                    valid_until="2027-01-03T03:41:00Z")
        claim = dict(ids,resource="slot",version="1"*64,operation_id="one",grant_id=uid())
        guard = Mock()
        rules = {op:dict(actor,action=op,adapter="external_effect",executions=[uid()],id=uid(),
                         review_ref=dict(id=uid(),sha="e"*64),purpose="internal",candidate="a"*64)
                 for op in ("recording.claim","recording.produce","recording.rework")}
        executions = {op:r["executions"][0] for op,r in rules.items()}
        guard.operation.side_effect = lambda op,*args:executions[op]
        guard.resolve.side_effect = lambda op:(actor,"fixture",[rules[op]])
        def route(token,req):
            self.assertEqual(req["mode"],"route_check")
            r, = [r for r in rules.values() if r["id"]==req["scope"]]
            return dict(req,status="eligible" if r["action"]=="recording.claim" else status,
                        actor=dict(actor,specialist=actor["agent"],lead=spec["lead"]),action=r["action"],
                        candidate=r["candidate"],purpose=r["purpose"],review=r["review_ref"]["id"],
                        review_sha=r["review_ref"]["sha"])
        guard.request.side_effect = route
        def check(op):
            first_cast.check_pair(guard,spec,actor["task"],datetime(2026,12,20,tzinfo=timezone.utc),
                                  claim,op,dict(claim,version="2"*64))
        for op in ("recording.produce","recording.rework"):
            status="eligible"
            check(op)
            with patch.dict(rules[op],executions=[]), self.assertRaises(ValueError):
                check(op)
            for status in ("pending","blocked","committed","writer_returned","unknown"):
                with self.assertRaises(ValueError):
                    check(op)
