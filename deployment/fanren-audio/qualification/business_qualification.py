"""Only the P023 adapter knows the original review, adoption, asset and publisher rules."""
from pathlib import Path
import p023_representative_policy as p


def validate(cfg, notes, actor, when, asset):
    proof = cfg.get("registration_proof")
    anchors = {p.ASSEMBLY_APPROVAL, p.ASSEMBLY_OWNER_RECEIPT}
    if proof is not None:
        p.require(set(proof) == {"origin","identity","verification","sample_review","adoption"}
                  and len({proof[k] for k in ("origin","identity","verification")} | anchors) == 5
                  and cfg["authorization_source"] == proof["identity"]
                  and all(cfg["anchors"][proof[k]][:2] == ["member",p.MEMBER] for k in ("origin","identity"))
                  and cfg["anchors"][proof["verification"]][0] == "agent"
                  and cfg["anchors"][proof["verification"]][1] not in (p.OWNER,p.REVIEWER,p.COMPILER),
                  "invalid independent registration evidence")
        anchors.update(proof[k] for k in ("origin","identity","verification"))
    p.require(
        cfg["action"] == "representative.register"
        and cfg["independent"] is True
        and cfg["level"] in (2, 3)
        and cfg["max_uses"] == 1
        and cfg["require_lead"] is True
        and cfg["references"] == ["review", "adoption", "clearance"]
        and set(cfg["authorizers"]) == {p.OWNER, p.REVIEWER, p.MEMBER}
        and cfg["decision_id"] == cfg["id"]
        and cfg["mirror_source"] == p.ASSEMBLY_APPROVAL
        and cfg["asset"] == "01a27dde-f74f-7b6f-8aa7-917d855fa8d4"
        and set(cfg["anchors"]) == anchors
        and set(cfg["revokers"]) == {"agent:" + p.OWNER, "agent:" + p.REVIEWER, "member:" + p.MEMBER}
        and p.REVOCATION_PREFIX in cfg["targeted"]
        and "FANREN-ROLE-REVOKE/1" in cfg["stop"],
        "unsupported role, policy or action",
    )
    p.require(
        (
            cfg["workspace"],
            cfg["project"],
            cfg["issue"],
            cfg["agent"],
            cfg["purpose"],
            cfg["candidate"],
            cfg["policy"],
            cfg["asset_sha256"],
        )
        == (
            p.WORKSPACE,
            p.PROJECT,
            p.ISSUE,
            p.OWNER,
            p.PURPOSE,
            p.BINDING["candidate_sha256"],
            p.digest(Path(p.__file__).read_bytes()),
            p.BINDING["ab_sha256"],
        ),
        "binding",
    )
    p.verify_ab_bundle(asset)
    if not notes:
        return
    evidence = dict(schema=p.EVIDENCE_SCHEMA, binding=p.BINDING)
    for key in ("review", "adoption"):
        note = notes[key]
        evidence[key] = dict(comment={k: note[k] for k in p.NOTE_KEYS}, run=note["run"])
    evidence["review"]["sources"] = notes["review"].get("sources", [])
    publisher = dict(
        id=actor["task"],
        issue_id=actor["issue"],
        workspace_id=actor["workspace"],
        agent_id=actor["agent"],
        started_at=actor["started_at"],
        status="running",
        completed_at=None,
    )
    if proof is not None:
        p.require(p.reference(notes["adoption"]) == proof["adoption"], "adoption changed")
    p.build_manifest(p.encode(evidence), publisher, when, cfg["policy"],
                     sample=proof["sample_review"] if proof is not None else None)
    p.require(
        p.instant(notes["adoption"]["run"]["completed_at"]) <= p.instant(publisher["started_at"]),
        "adoption must be complete before publisher starts",
    )
