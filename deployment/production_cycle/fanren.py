"""Read the existing Fanren ledger. Never create a second registration store."""
import json
from uuid import UUID

from .engine import require, route_snapshot, unique_successor

SCENES = {"audio.targeted-rework": "audio", "cover.internal_review": "cover"}


def route(db, registration, policy):
    row = db.execute("SELECT snapshot FROM fanren_outcome_units WHERE id=?",
                     (str(UUID(registration)),)).fetchone()
    return route_snapshot(json.loads(row[0]), policy, SCENES) if row else None


def successor_id(db, source):
    rows = db.execute("""SELECT id,snapshot FROM fanren_outcome_units
        WHERE json_extract(snapshot,'$.prior_registration_id')=? LIMIT 2""", (source,)).fetchall()
    child = unique_successor([row[0] for row in rows])
    if child is None:
        return None
    parent = db.execute("SELECT snapshot FROM fanren_outcome_units WHERE id=?", (source,)).fetchone()
    require(parent is not None, "missing original registration")
    original, candidate = json.loads(parent[0]), json.loads(rows[0][1])
    require(child != source and all(original.get(k) and original[k] == candidate.get(k)
                                   for k in ("workspace_id", "project_id", "task_id", "scene", "unit_id")),
            "foreign successor: reconcile the original unit")
    # Legacy Site snapshots omit sample_kind (the schema defaults to natural).
    # This is lookup only: entry.route still requires explicit production scope.
    require(original["scene"] in SCENES and original.get("sample_kind", "natural")
            == candidate.get("sample_kind", "natural") == "natural", "unrouted successor")
    return child


def local_result(db, identifier, policy):
    """Report frozen receipts only; current eligibility always needs live revalidation."""
    from .outcome import summarize

    require(route(db, identifier, policy), "unknown registration scope")
    snapshot = json.loads(db.execute("SELECT snapshot FROM fanren_outcome_units WHERE id=?",
                                     (identifier,)).fetchone()[0])
    latest = db.execute("""SELECT revision,body,receipt FROM outbox WHERE site_id=?
        AND operation='registration' AND receipt IS NOT NULL ORDER BY revision DESC LIMIT 1""",
                        (identifier,)).fetchone()
    require(latest, "no acknowledged registration")
    revision, body, ack = latest
    body = json.loads(body)
    require(json.loads(ack) == {"registration_id": identifier, "revision": revision}
            and body["registration_id"] == identifier and body["revision"] == revision
            and body["artifact_version"] == snapshot["target_version"]
            and body["subject_ref"]["task_id"] == snapshot["task_id"]
            and body["subject_ref"]["unit_id"] == snapshot["unit_id"], "registration scope differs")
    observed = db.execute("""SELECT revision,body,receipt FROM fanren_outcome_outbox WHERE id=?
        AND operation='observe' AND receipt IS NOT NULL ORDER BY revision DESC LIMIT 1""",
                          (identifier,)).fetchone()
    receipt = None
    if observed:
        sent, receipt = json.loads(observed[1]), json.loads(observed[2])
        item = receipt["observation"]
        require(item["revision"] == sent["revision"] == observed[0]
                and item["outcome"] == sent["outcome"]
                and all(item[k]["event_id"] == sent[k]["event_id"] for k in ("execution", "verification")),
                "observation acknowledgement differs")
    pending = db.execute("""SELECT (SELECT count(*) FROM outbox WHERE site_id=? AND receipt IS NULL)
        + (SELECT count(*) FROM fanren_outcome_outbox WHERE id=? AND receipt IS NULL)""",
                         (identifier, identifier)).fetchone()[0]
    return summarize(dict(project_id=policy["project_id"], registration_id=identifier,
                          artifact_version=snapshot["target_version"], registration_revision=revision),
                     (body.get("result") or {}).get("outcome"), receipt, pending)
