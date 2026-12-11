"""Resume exactly one original choice after the service confirms a pre-model recall timeout."""
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID
import argparse
import fcntl
import json
import os
import sqlite3
import subprocess
import sys

import httpx


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def recover(rules, client, reg, decision_id, authorize):
    """Reconcile the original service record before considering a single recovery."""
    from decision_service.project_rules import response_json, same_fields
    from decision_service.storage import digest

    with rules.transaction() as db:
        site, state = rules.load_site(db, reg)
        bound = db.execute("SELECT service_url FROM delivery_target WHERE rowid=1").fetchone()
        check(bound and bound[0] == str(client.base_url), "original service binding required")
        item = db.execute("SELECT * FROM outbox WHERE site_id=? AND operation='evaluate' AND revision=1",
                          (reg,)).fetchone()
        check(item and item["receipt"], "original decision missing")
        original, body = json.loads(item["receipt"]), json.loads(item["body"])
        check(state["decision_id"] == original["decision_id"] == decision_id
              and body["project_id"] == site.project_id and body["request_id"] == state["request_id"]
              and original["status"] == "complete" and original["disposition"] == "unavailable"
              and original["candidate_id"] is None and not state.get("feedback")
              and not any(state.get(k) for k in ("application", "first_effective_action", "node", "result")),
              "decision or action moved; inspect the original receipts")
        prior = state.get("decision_recovery")
        if not prior:
            check(state["status"] == "unresolved" and state["recommended_candidate_id"] is None,
                  "no unresolved selection")
            check(not db.execute("SELECT 1 FROM outbox WHERE site_id=? AND receipt IS NULL", (reg,)).fetchone(),
                  "original checkpoint pending")
    lookup = "/v1/decisions/" + decision_id
    def validate(result):
        check(result["decision_id"] == decision_id and result["request_id"] == body["request_id"]
              and result["project_id"] == site.project_id and result["candidate_digest"] == digest(body["choices"])
              and same_fields(body["subject_ref"],result["subject_ref"])
              and same_fields(body["snapshot"],result["snapshot"]), "different frozen decision")
        check(result["status"] == "complete", "decision in flight or unknown; read back only")
        return result

    result = validate(response_json(client.get(lookup)))
    if len(result["attempts"]) == 1:
        check(not prior and result["disposition"] == "unavailable"
              and result["reason_codes"] == ["decision_budget_exhausted"]
              and result["decision_model"]["status"] == "not_invoked",
              "not an eligible pre-inference timeout")
        authorize()
        path = f"/v2/projects/{site.project_id}/registrations/{reg}/recover-decision"
        try:
            result = validate(response_json(client.post(path,json=body,timeout=55)))
        except httpx.TransportError:
            # No resend here, even if the original unavailable response is still visible.
            result = validate(response_json(client.get(lookup)))
    attempts = result["attempts"]
    check(len(attempts) == 2 and attempts[-1].get("recovery_registration_id") == reg
          and attempts[-1]["status"] == "complete", "no matching recovery receipt; reconcile only")
    proof = dict(attempt_id=attempts[-1]["attempt_id"], decision_id=decision_id,
                 disposition=result["disposition"], candidate_id=result["candidate_id"])
    if result["disposition"] != "suggested":
        return proof
    with rules.transaction() as db:
        _, latest = rules.load_site(db,reg)
        check(latest == state, "local record changed during recovery")
        if prior:
            check(prior == proof, "different recovery receipt")
        else:
            # Keep the original evaluate acknowledgement intact. Only queue the
            # next registration revision in the same transaction as the local link.
            check(not db.execute("SELECT 1 FROM observations WHERE site_id=?", (reg,)).fetchone(),
                  "action already observed")
            state["decision_recovery"] = proof
            db.execute("UPDATE sites SET state=? WHERE id=?", (json.dumps(state,sort_keys=True),reg))
            rules.acknowledge(db,item,result)
    sent = rules.flush(client,only_site=reg)
    check(not sent["errors"] and not any(x["registration_id"] == reg for x in sent["pending"]),
          "recommendation pending registration; reconcile by original ID")
    return proof


def run(root, reg, decision_id):
    active = (root/"production/active").read_text().strip()
    check(len(active)==64 and all(c in "0123456789abcdef" for c in active), "no managed engine")
    sys.path[:0] = [str(root/"production"/active/"fanren-audio"), str(root/"cycle")]
    from warm import overlay_env
    from audio_cycle import Owner, ReadClient, load_runtime
    os.environ.update(overlay_env(os.environ))
    os.environ["FANREN_CYCLE_INNER"]="1"
    settings = json.loads((root/"cycle/settings.json").read_bytes())
    scripts = (root/settings["scripts"]).resolve(strict=True)
    check(settings["enabled"] and scripts.is_relative_to(root/"releases") and scripts.name=="scripts",
          "owner entry disabled")
    runtime, bridge = load_runtime(root, settings, scripts)
    os.environ["DECISION_PROJECT_TOKEN"] = os.environ["DECISION_AGENT_TOKEN"]
    os.environ["DECISION_PROJECT_SERVICE_URL"] = settings["service"]
    config = json.loads((root/"binding.json").read_bytes())
    policy = json.loads((root/"pilot.json").read_bytes())
    with runtime.project_client() as client, (root/"cycle/locks"/(reg+".lock")).open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        pilot = runtime.Pilot(config,root/"source.sqlite3",policy,ReadClient(client),read_only=True)
        host = Owner(root,pilot,bridge,runtime,reg)
        prep = host.prep["audio_authorization"]
        check(prep["role"]=="speed_renewal" and host.site.prior_registration_id and
              host.site.question_key=="speed-"+host.site.prior_registration_id,
              "only existing managed audio renewals")
        host.profile("managed_speed_renewal")
        slots = pilot._managed_audio_slots(reg,host.site,prep)
        current = pilot.current(reg,"/outcome")
        target = current["target"]
        check(current["status"]=="pending" and target["registration_id"]==reg
              and target["artifact_version"]==host.site.target_version
              and target["project_id"]==host.site.project_id, "original target no longer pending")
        with pilot.rules.transaction() as db:
            frozen = db.execute("SELECT receipt FROM fanren_outcome_outbox WHERE id=? AND operation='target'",
                                (reg,)).fetchone()
            check(frozen and frozen[0] and json.loads(frozen[0])["target"]==target, "target drift")
            check(db.execute("SELECT 1 FROM fanren_audio_authorization_uses WHERE registration_id=? AND origin_ref=?",
                             (reg,prep["authority_key"])).fetchone(), "no original reservation")
        coords = dict(workspace_id=host.site.workspace_id,project_id=host.site.project_id,
                      issue_id=host.issue,registration_id=reg,target_revision=target["registration_revision"],
                      slot_id=slots["slot_ids"][0])
        ledger = host.check(coords)
        if ledger["status"]!="unclaimed":
            return ledger
        listening = host.pace_hold(host.site.prior_registration_id)
        if listening:
            return host.listen(listening)

        def authorize():
            host.assert_run()
            proof = runtime.speed_authorization(pilot,host.thread,datetime.now(timezone.utc).isoformat(),
                                                allow_newer_review=True)
            check(all(proof[k]==prep[k] for k in ("authority_key","poster","scope","renewal")),
                  "original permission changed")
            check(not any(row.get("registration_id")==reg for _,row in host.thread.matching("adoption",host.agent)),
                  "prior adoption; use original resume")
        rules = runtime.ProjectRules(config,root/"source.sqlite3")
        proof = recover(rules,client,reg,decision_id,authorize)
        print(json.dumps(proof),flush=True)
        if proof["candidate_id"] != "retake-segment" or proof["disposition"]!="suggested":
            return dict(status="hold",registration_id=reg)
        # Original source authority, target, Win ledger, ticket and window are all
        # rechecked by the installed adapter before execution.
        result = host.resume(reg)
        return host.listen(result) if result.get("status") == "listening_required" else result


if __name__=="__main__":
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("registration_id",type=UUID)
    parser.add_argument("decision_id",type=UUID)
    args=parser.parse_args()
    try:
        print(json.dumps(run(Path(__file__).resolve().parents[1],str(args.registration_id),str(args.decision_id))))
    except (ValueError, KeyError, OSError, sqlite3.Error, subprocess.SubprocessError, httpx.HTTPError) as exc:
        sys.exit("recover-decision: "+(str(exc)[:330] if isinstance(exc,ValueError) else type(exc).__name__))
