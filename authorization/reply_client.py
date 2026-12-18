"""Interpret one verified native reply. No raw text, approval or ticket on the output."""
from hashlib import sha256
import json
import os
from uuid import UUID

if __package__:
    from . import guard_writer as client
else:
    import guard_writer as client

KINDS = ("approval","choice","adoption","feedback","stop","continuation")


def classify(kind, answer_id, *, parent=None, include_plan=False):
    unknown = dict(intent="unknown",source="unavailable",option=None,execution_authorized=False)
    try:
        if kind not in KINDS or str(UUID(answer_id))!=answer_id:
            return unknown
        task,token=client.native_identity()
        query = dict(mode="reply_intent",task=task,answer_id=answer_id,kind=kind)
        pair = client.request(token,query)
        actor=pair["actor"]
        if actor["task"]!=task or actor["agent"]!=os.environ["MULTICA_AGENT_ID"]:
            return unknown
        if (pair["answer_id"]!=answer_id or pair["kind"]!=kind or parent and pair["question_id"]!=parent
                or any(pair[k]!=actor[k] for k in ("workspace","project","issue"))):
            return unknown
        if (pair["answer_id"] == pair["question_id"] or
                any(type(pair[k]) is not int or pair[k] < 1 for k in ("answer_revision", "question_revision"))):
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
        if source=="native":
            if include_plan and kind=="continuation" and "\nCONTINUE/1 " in pair["question"]:
                ref["next_step"]=json.loads(pair["question"].split("\nCONTINUE/1 ",1)[1])
            for key in ("question_author","question_parent_id","condition","polarity","aspects"):
                if key in pair:
                    ref[key]=pair[key]
        return dict(**ref,intent=label,source=source,option=pair.get("option") if source=="native" and label=="select" else None,
                    execution_authorized=False)
    except (ImportError,OSError,ValueError,TypeError,AttributeError,KeyError,RecursionError):
        return unknown
