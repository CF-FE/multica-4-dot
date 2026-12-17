"""Minimum levels for trusted operation handlers. Only explicitly bound writers are online."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Action:
    level: int
    adapter: str | None = None


# Never accept the action or level from the caller. None for a protected handler = closed.
ACTIONS = {
    "issue.read": Action(0),
    "decision.record": Action(1),
    "candidate.test": Action(1),
    "authorization.stop": Action(1),
    "qualification.register": Action(2, "signed_qualification"),
    "representative.register": Action(2, "business_qualification"),
    "sample.adopt": Action(2, "external_effect"),
    "recording.claim": Action(2, "external_effect"),
    "recording.produce": Action(2, "external_effect"),
    "recording.batch": Action(2, "external_effect"),
    "recording.rework": Action(2, "external_effect"),
    "recording.reuse": Action(2, "external_effect"),
    "cover.claim": Action(2, "external_effect"),
    "cover.adopt": Action(2, "external_effect"),
    "cover.produce": Action(2, "external_effect"),
    "episode.accept": Action(2, "external_effect"),
    "media.publish": Action(3, "external_effect"),
    "privilege.expand": Action(3),
    "external.commit": Action(3),
    "data.disclose": Action(3),
    "system.change": Action(3),
    "data.delete": Action(3),
    "resource.spend": Action(2),
    "artifact.freeze": Action(2, "external_effect"),
}


def minimum(operation, impacts=()):
    # Additional effects are supplied by trusted deployment policy, never by tool arguments.
    try:
        return max(ACTIONS[key].level for key in (operation, *impacts))
    except KeyError as exc:
        raise ValueError("unclassified action") from exc


def route(operation, binding=None):
    spec = ACTIONS.get(operation)
    if not spec:
        raise ValueError("unknown operation")
    if spec.level < 2 and binding is None:
        return "native"
    if (
        not binding
        or binding["action"] != operation
        or binding["level"] not in (2, 3)
        or binding["level"] < minimum(operation, binding.get("impacts", ()))
        or not spec.adapter
        or spec.adapter != binding["adapter"]
    ):
        raise ValueError("missing binding or policy conflict")
    if binding["level"] == 3 and (
        binding["independent"] is not True
        or "review" not in binding["references"]
        or binding["agent"] not in binding["authorizers"]
        or len(set(binding["authorizers"])) < 2
    ):
        raise ValueError("independent approval required")
    return "guard"


def independent(cfg, notes):
    if cfg["level"] == 3:
        note = notes["review"]
        run = note["run"]
        if (
            note["author_type"] != "agent"
            or note["author_id"] == cfg["agent"]
            or note["author_id"] not in cfg["authorizers"]
            or run["agent_id"] != note["author_id"]
            or run["status"] != "completed"
            or run["id"] != note["source_task_id"]
        ):
            raise ValueError("missing independent reviewer")
