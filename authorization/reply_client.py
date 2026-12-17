"""Interpret one verified native reply. No raw text, approval or ticket on the output."""
from hashlib import sha256
import os
from uuid import UUID

if __package__:
    from . import guard_writer as client
else:
    import guard_writer as client

KINDS = ("approval","choice","adoption","feedback","stop","continuation")


def classify(kind, answer_id, *, parent=None):
    unknown = dict(intent="unknown",source="unavailable",option=None,execution_authorized=False)
    try:
        if kind not in KINDS or str(UUID(answer_id))!=answer_id:
            return unknown
        task,token=client.native_identity()
        actor=client.request(token,dict(mode="resolve",task=task,action="issue.read"))["actor"]
        if actor["task"]!=task or actor["agent"]!=os.environ["MULTICA_AGENT_ID"]:
            return unknown
        query = dict(mode="reply_intent",task=task,answer_id=answer_id,kind=kind)
        pair = client.request(token,query)
        if (pair["answer_id"]!=answer_id or pair["kind"]!=kind or parent and pair["question_id"]!=parent
                or any(pair[k]!=actor[k] for k in ("workspace","project","issue"))):
            return unknown
        ref = {k:pair[k] for k in ("question_id","answer_id","question_revision","answer_revision",
                                    "issue","project","workspace","kind")}
        ref.update(agent=actor["agent"],task=task)
        for field in ("question","answer"):
            ref[field+"_sha"]=sha256(pair[field].encode()).hexdigest()
        label=pair["intent"]
        source="native"
        if label=="unclear":
            if __package__:
                from . import semantic
            else:
                import semantic
            label=semantic.classify(pair["question"],pair["answer"],actor["project"],pair)
            if label=="unknown" or client.request(token,query)!=pair:
                return unknown
            source="advisory"
        return dict(**ref,intent=label,source=source,option=pair.get("option") if label=="select" else None,
                    execution_authorized=False)
    except (ImportError,OSError,ValueError,TypeError,AttributeError,KeyError):
        return unknown
