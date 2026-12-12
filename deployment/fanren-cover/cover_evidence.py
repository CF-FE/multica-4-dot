"""Append evidenced revisions for the original, already executed cover revision."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import sys
from uuid import UUID

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
LOCKS = ROOT / "cover-evidence-v1"


def check(value, message):
    if not value:
        raise ValueError(message)


def plan(rules, site, state, source, thread, evidence):
    from decision_service.project_rules import evaluate_rules, load_rules, stable_id
    from cycle import instant

    check(stable_id("registration", site.identity()) == source == state["registration_id"]
          and state["route"] == "v2" and site.scene == "cover.internal_review"
          and site.sample_kind == "natural" and site.evidence_ready_at
          and [c.candidate_id for c in site.choices] == [evidence["candidate_id"]] == ["revise"],
          "not an original single-candidate repair")
    details = dict(comment=evidence["evidence_comment_id"], refs=evidence["evidence_refs"],
                   confirmed_at=evidence["evidence_at"], facts=evidence["facts"])
    if state.get("cover_evidence"):
        check(state["cover_evidence"] == details, "different evidence already bound")
        return state
    check(state["status"] == "needs_evidence" and state["missing"] and not state["expected_event_ids"]
          and not any(state.get(k) for k in ("node","application","result","first_effective_action","feedback")),
          "registration is not awaiting first evidence")
    check(all(site.facts[k] == v and type(site.facts[k]) == type(v)
              for k,v in evidence["facts"].items() if k in site.facts), "conflicting frozen fact")
    binding = rules.binding(site)
    check(binding is not None, "original binding unavailable")
    loaded = load_rules(binding, state["commit"])
    before = evaluate_rules(site, loaded)
    check(all(state.get(k) == v for k,v in before.items()), "original rule evaluation differs")
    updated = site.model_copy(update={"facts":{**site.facts, **evidence["facts"]}})
    result = evaluate_rules(updated, loaded)
    check(result["status"] == "direct" and result["recommended_candidate_id"] == "revise"
          and result["rule_ids"] == state["rule_ids"] and result["retest_links"] == state["retest_links"]
          and instant(site.observed_at) <= instant(evidence["adoption_at"]), "scope not resolved by original rules")
    events = ["application", "result"]
    return dict(state, **result, cover_evidence=details, expected_events=events,
                expected_event_ids={k:stable_id(k,source) for k in events})


def observations(site, thread, evidence):
    ref = thread.reference
    adopted, executed, reviewed = [ref(evidence[k+"_comment_id"]) for k in ("adoption","execution","verification")]
    base = dict(task_id=site.task_id, unit_id=site.unit_id, artifact_version=site.target_version, revision=1)
    proof = list(dict.fromkeys([reviewed, executed, ref(evidence["evidence_comment_id"]),
                               *evidence["verification"]["evidence_refs"]]))
    outcome = evidence["verification"]["outcome"]
    return [
        dict(base, kind="application", observed_at=evidence["adoption_at"], selection="recommended",
             effective_candidate_id="revise", reason="补记原修图方案的实际采用，仅限同版候选，未替换内部装配。",
             evidence_refs=[adopted]),
        dict(base, kind="node", node_id=site.acceptance_node, observed_at=evidence["verification_at"],
             evidence_refs=proof),
        dict(base, kind="result", goal_id=site.goal_scope, action_ref=executed, outcome=outcome,
             observed_at=evidence["verification_at"], execution_status="completed",
             quality_status={"met":"passed","not_met":"failed"}[outcome], result_refs=[reviewed],
             evidence_refs=proof, first_effective_action=dict(occurred_at=evidence["execution_at"],
                                                            evidence_refs=[executed])),
    ]


def supplement(pilot, source, thread, evidence, apply=False):
    from decision_service.project_rules import registration_request, same_fields, instant
    from cover_outcome import response
    rules = pilot.rules
    with rules.transaction() as db:
        site,state = rules.load_site(db,source)
        check(site == thread.site, "pilot and original input differ")
        target = db.execute("SELECT receipt FROM fanren_outcome_outbox WHERE id=? AND operation='target' AND revision=1",
                            (source,)).fetchone()
        check(target and target[0], "no original target")
        target = json.loads(target[0])["target"]
        check(target["registration_id"] == source and target["registration_revision"] == 1
              and target["artifact_version"] == site.target_version
              and instant(target["frozen_at"]) < instant(evidence["adoption_at"]), "invalid frozen target")
        check(not db.execute("SELECT 1 FROM fanren_outcome_units WHERE json_extract(snapshot,'$.prior_registration_id')=?",
                             (source,)).fetchone(), "successor already exists")
    initial = pilot.confirmed_registration(source,1)
    check(initial["decision"]["path"] == "needs_evidence", "unexpected registration baseline")
    amended = plan(rules,site,state,source,thread,evidence)
    records = observations(site,thread,evidence)
    path = pilot.root + "/registrations/" + source
    # The original writer has outcome read, not workspace-wide audit read.
    # Delivery verifies registration acknowledgement bodies under this writer.
    remote = response(pilot.client,"GET",path+"/outcome")
    check(same_fields(target,remote["target"]), "original target changed")
    prior = pilot.confirmed_registration(source)
    if not state.get("cover_evidence"):
        check(prior == initial and remote["latest_recorded_revision"] == 0,
              "already observed or superseded")
    if not apply:
        return dict(status="ready", revision=prior["revision"], outcome=records[-1]["outcome"],
                    missing=amended["missing"], source=source)
    if not state.get("cover_evidence"):
        with rules.transaction() as db:
            _, latest = rules.load_site(db,source)
            check(state == latest and prior["revision"] == 1 and
                  registration_request(site,state,1) == initial, "original changed")
            rules.update_registration(db,site,amended)
    # Each step is deterministic. Resume by reading the exact revision, including a lost ACK.
    for revision,record in enumerate([None,*records],2):
        if record:
            rules.record(source,record)
        flushed = rules.flush(pilot.client,only_site=source)
        check(not flushed["errors"], "pending registration %d: %s" % (revision,flushed["errors"]))
        local = pilot.confirmed_registration(source,revision)
        check(local["revision"] == revision and local["registration_id"] == source,
              "registration acknowledgement differs")
    check(local["first_effective_action"] and local["result"]["outcome"] == records[-1]["outcome"]
          and local["application"]["effective_candidate_id"]=="revise" and local["node"]["reached_at"], "incomplete result")
    return dict(status="confirmed",registration_id=source,revision=revision,
                application_revision=local["application"]["revision"], outcome=local["result"]["outcome"],
                original_review=evidence["verification_comment_id"], original_revision_unchanged=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("registration", type=UUID)
    cli.add_argument("evidence", type=UUID)
    cli.add_argument("--apply",action="store_true")
    args = cli.parse_args()
    reg = str(args.registration)
    settings = json.loads((ROOT/"cycle/settings.json").read_bytes())
    sys.path[:0] = [str(HERE),str(ROOT/"cover"),str(ROOT/"cycle"),str(ROOT/settings["scripts"]),str(ROOT/settings["runtime"])]
    from warm import overlay_env
    from cover_outcome import Pilot,project_client
    from supplement_evidence import verify
    from cover_cycle import attachment
    os.environ.update(overlay_env(os.environ))
    os.umask(0o077)
    policy = json.loads((ROOT/"cover/policy.json").read_bytes())
    native = json.loads((ROOT/"pilot.json").read_bytes())
    check(policy["lead"] == native["lead_id"] == os.environ["MULTICA_AGENT_ID"]
          and native["workspace_id"] == policy["workspace"] == os.environ["MULTICA_WORKSPACE_ID"]
          and native["project_id"] == policy["project"]
          and Path(os.environ["MULTICA_CLI_PATH"]).resolve() == Path("/usr/local/bin/multica").resolve(),
          "original owner Run required")
    os.environ["DECISION_PROJECT_SERVICE_URL"] = settings["service"]
    os.environ["DECISION_PROJECT_TOKEN"] = os.environ["DECISION_AGENT_TOKEN"]
    check(LOCKS.is_dir() and LOCKS.resolve() == LOCKS, "original evidence lock directory unavailable")
    with (LOCKS/(reg+".lock")).open("a") as lock, project_client() as client:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        pilot = Pilot(json.loads((ROOT/"binding.json").read_bytes()), ROOT/"source.sqlite3", native,client,
                      read_only=not args.apply)
        with pilot.rules.transaction() as db:
            prep,_,_ = pilot.state(db,reg)
            site,_ = pilot.rules.load_site(db,reg)
        thread = pilot.thread(site)
        project = thread.query([*thread.native,"project","get",site.project_id])
        runs = thread.query([*thread.native,"issue","runs",site.task_id,"--active"])
        check(project["lead_type"]=="agent" and project["lead_id"]==policy["lead"] and not project.get("archived_at")
              and any(r["id"]==os.environ["MULTICA_TASK_ID"] and r["status"]=="running"
                      and r["agent_id"]==policy["lead"] and r["issue_id"]==site.task_id
                      and thread.in_scope(thread.comments[r["trigger_comment_id"]]) for r in runs),
              "no active original owner in this thread")
        evidence = verify(thread,prep,reg,policy,str(args.evidence),
                          lambda key: attachment(os.environ["MULTICA_CLI_PATH"],key))
        print(json.dumps(supplement(pilot,reg,thread,evidence,args.apply),ensure_ascii=False))


if __name__=="__main__":
    try:
        main()
    except (ValueError, KeyError, OSError) as exc:
        sys.exit("cover-evidence: "+str(exc)[:460])
