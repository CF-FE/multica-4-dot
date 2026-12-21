"""Verify one frozen external action at the resource writer and reconcile its effect."""
import re
import sqlite3
import subprocess
from . import writers


class BoundWriter:
    def __init__(self, rt, client, plan, recheck):
        self.rt, self.client, self.plan, self.recheck = rt, client, plan, recheck
        self.execution = plan["intent"]

    def for_claim(self):
        from .cross import claim_plan, VOICE
        if self.plan["action"] not in VOICE:
            raise PermissionError("not an audio operation")
        return BoundWriter(self.rt,self.client,claim_plan(self.inputs),self.recheck)

    def __getattr__(self, name):
        if name not in ("valid_hash","valid_uuid","operation","native_identity","request"):
            raise AttributeError(name)
        return getattr(self.client, name)

    def check(self, rule, execution):
        p = self.plan
        if (execution != self.execution or rule["id"] != p["scope"]
                or rule["adapter"] != "external_effect"
                or any(rule[k] != p[k] for k in ("action","candidate","purpose"))
                or rule["review_ref"] != dict(id=p["review"], sha=p["review_sha"], revision=1)):
            raise PermissionError("grant or review changed")
        self.recheck(rule["id"], execution)

    def resolve(self, action):
        if action != self.plan["action"]:
            raise PermissionError("different action")
        actor, token, rules = self.client.resolve(action)
        ctx, cp = self.rt.context, self.rt.checkpoint
        if (actor["workspace"],actor["project"],actor["issue"],actor["agent"],actor["task"]) != (
                cp.workspace_id,cp.project_id,cp.issue_id,ctx.agent_id,ctx.run_id):
            raise PermissionError("different Run")
        rule, = [r for r in rules if self.execution in r.get("executions",())]
        if rule["id"] != self.plan["scope"]:
            raise PermissionError("different grant")
        return actor, token, [rule]

    def _write(self, action, subject, effect, *, nonce=None, attested=False, recheck=None):
        actor,token,rules = self.resolve(action)
        if self.operation(action,subject,actor["project"]) != self.execution:
            raise PermissionError("writer operation mismatch")
        def check(rule, execution):
            self.check(rule, execution)
            if recheck is not None:
                recheck(rule, execution)
        return self.client._execute(action,subject,nonce,effect,context=(actor,token,rules),
                                    attested=attested,recheck=check)

    def run_attested(self, action, subject, effect, *, context=None, recheck=None):
        if action not in ("artifact.freeze","cover.adopt"):
            raise PermissionError("unexpected attestation")
        return self._write(action,subject,effect,attested=True,recheck=recheck)

    def run_protected(self, action, subject, effect):
        if action not in ("episode.accept","cover.claim","recording.claim"):
            raise PermissionError("unsupported direct writer")
        return self._write(action,subject,effect)

    def run_delegated(self, action, subject, nonce, effect):
        if action != "sample.adopt" or not nonce:
            raise PermissionError("missing writer challenge")
        return self._write(action,subject,effect,nonce=nonce)

    def receipt(self):
        actor,token,_ = self.resolve(self.plan["action"])
        req = dict(task=actor["task"], execution=self.execution,scope=self.plan["scope"])
        row = self.client.request(token,dict(req,mode="receipt"))
        if (row["action"] != self.plan["action"] or row["execution"] != self.execution
                or row["scope"] != req["scope"] or row["decision"] != req["scope"]):
            raise PermissionError("unrelated receipt")
        return row


def execute_once(rt, client, plan, inputs, recheck):
    action, execution = plan["action"], plan["intent"]
    guard = BoundWriter(rt,client,plan,recheck)
    guard.inputs = inputs
    if action == "sample.adopt":
        from . import sample as handler
        args = (inputs,execution,guard)
    else:
        handler = writers
        if action=="cover.claim":
            from . import cover as handler
        elif action in ("recording.produce","recording.rework"):
            from . import audio as handler
        args = (action,inputs,execution,guard)
    receipt = guard.receipt()
    if receipt["status"] in ("not_registered","expired"):
        try:
            handler.execute(*args)
        except (OSError,RuntimeError,ValueError,KeyError,TypeError,sqlite3.Error,subprocess.SubprocessError):
            # A failed call may have committed. Never repeat the writer here.
            receipt = guard.receipt()
            if receipt["status"] in ("not_registered","expired"):
                raise
        else:
            receipt = guard.receipt()
    status = receipt["status"]
    if status not in ("committed","writer_returned"):
        return "pending" if status=="unconsumed" else "unknown",None
    if receipt["refs"] != [plan["review"]]:
        raise PermissionError("review mismatch")
    try:
        proof = handler.reconcile(*args)
    except (OSError,RuntimeError,ValueError,KeyError,TypeError,sqlite3.Error,subprocess.SubprocessError):
        return status,None
    if not isinstance(proof,str) or not re.fullmatch("[0-9a-f]{64}",proof):
        return status,None
    if status=="committed":
        # A lost writer report may be repaired only after authoritative readback.
        actor,token,_ = guard.resolve(action)
        guard.request(token,dict(task=actor["task"],scope=plan["scope"],execution=execution,mode="report"))
        if guard.receipt()["status"] != "writer_returned":
            return "committed",None
    return "completed",proof
