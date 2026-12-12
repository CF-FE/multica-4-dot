"""Compare local acknowledgements, never infer adoption or authorize a write."""


def summarize(binding, result, observation, pending):
    """Adapters supply the latest confirmed result and optional exact observation."""
    if type(pending) is not int or pending < 0:
        raise ValueError("unknown pending count")
    required = ("project_id", "registration_id", "artifact_version")
    if any(not binding.get(key) for key in required):
        raise ValueError("missing registration binding")
    facts = dict(binding, pending=pending, result=result, observation=None)
    if observation is not None:
        item = observation["observation"]
        if (any(item.get(k) != binding[k] for k in required[:2])
                or item["application_artifact_version"] != binding["artifact_version"]
                or not item["verification"]["event_id"]):
            raise ValueError("observation scope mismatch")
        facts["observation"] = dict(revision=item["revision"], outcome=item["outcome"],
                                    verification=item["verification"]["event_id"])
    if pending:
        status = "reconcile_outbox"
    elif observation is None:
        status = "no_observation" if result in ("met", "not_met") else "awaiting_result"
    elif observation["current"] is not True or (result in ("met", "not_met") and result != item["outcome"]):
        status = "reconcile"
    else:
        status = "observation_acknowledged"
    return dict(facts, status=status)
