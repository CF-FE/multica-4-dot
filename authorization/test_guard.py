"""No credentials, live traffic or release files. Integration is confined to a synthetic DB."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.append(str(Path(__file__).resolve().parents[1]/"deployment/fanren-audio/qualification"))
import authority as a
import guard_writer as client
import protocol
from uuid import uuid4
import p023_representative_policy as p

TASK = "77777777-7777-4777-8777-777777777777"
REVIEW = "33333333-3333-4333-8333-333333333333"
ADOPT = "44444444-4444-4444-8444-444444444444"
SCOPE, = [c["id"] for c in protocol.RULES.values() if c["action"] == "representative.register"]
TOKEN = "synthetic-task-token"
DIGEST = p.digest(TOKEN.encode())


def verify(req, result):
    return client.verify(req, result, protocol.RULES[req["scope"]])


def example():
    review = dict(
        binding=p.BINDING,
        independent=True,
        method="isolated only",
        count_basis="verified_spoken",
        spoken_han=28,
        checks=dict.fromkeys(p.CHECKS, True),
        mode="whole",
        listening={
            k: dict(
                **p.media_identity(k),
                clips=[dict(start_frame=0, end_frame=p.BOUNDS[k][-1], checks=list(p.CHECKS))],
            )
            for k in p.BOUNDS
        },
    )

    def note(cid, agent, run, minute, prefix, payload):
        def ts(n):
            return datetime(2026, 12, 16, 10, minute + n, tzinfo=timezone.utc).isoformat()

        return dict(
            id=cid,
            issue_id=p.ISSUE,
            author_type="agent",
            author_id=agent,
            source_task_id=run,
            revision=1,
            created_at=ts(0),
            updated_at=ts(0),
            deleted_at=None,
            content=prefix + p.encode(payload).decode().strip(),
            run=dict(
                id=run,
                issue_id=p.ISSUE,
                workspace_id=p.WORKSPACE,
                agent_id=agent,
                status="completed",
                started_at=ts(-1),
                completed_at=ts(1),
            ),
        )

    first = note(REVIEW, p.REVIEWER, "55555555-5555-4555-8555-555555555555", 1, p.REVIEW_PREFIX, review)
    second = note(
        ADOPT,
        p.OWNER,
        "66666666-6666-4666-8666-666666666666",
        4,
        p.ADOPTION_PREFIX,
        dict(binding=p.BINDING, purpose=p.PURPOSE, review=p.reference(first)),
    )

    def ref(n):
        return dict(id=n["id"], revision=1, sha=p.digest(n["content"].encode()))

    cfg = deepcopy(protocol.RULES[SCOPE])
    cfg["valid_from"] = "2026-12-15T08:07:10Z"
    cfg["anchors"] = {k:cfg["anchors"][k] for k in (p.ASSEMBLY_APPROVAL, p.ASSEMBLY_OWNER_RECEIPT)}
    cfg.pop("registration_proof", None)
    cfg.pop("authorization_source", None)
    cfg.pop("quality_sources", None)
    cfg.pop("purpose_unverified", None)
    clearance = note("88888888-8888-4888-8888-888888888888", p.OWNER, TASK, 9, "", {})
    clearance["run"]["status"] = "running"
    clearance["content"] = "/note\n\nAUTHZ-NO-OBJECTION/1 " + SCOPE + " " + TASK
    request = dict(
        scope=cfg["id"],
        mode="prepare",
        task=TASK,
        ticket=None,
        version=None,
        execution=str(uuid4()),
        references=dict(review=ref(first), adoption=ref(second), clearance=ref(clearance)),
    )
    state = dict(
        actor=dict(
            task=TASK,
            issue=p.ISSUE,
            project=p.PROJECT,
            agent=p.OWNER,
            user=p.MEMBER,
            workspace=p.WORKSPACE,
            visibility="workspace",
            revision=2,
            started_at="2026-12-17T10:00:00Z",
        ),
        origin=dict(
            scope=cfg["id"],
            config=cfg,
            epoch=ADOPT,
            baseline_sha256="a" * 64,
            started="2026-12-17",
            intact=True,
            rows=5,
            roots=1,
            changes=0,
            challenge=TASK,
        ),
        remaining=1,
        asset="a" * 64,
        notes=[first, second, clearance],
        intact=True,
        signals=[],
        verified_source=REVIEW,
        proof=dict(valid=True,logical_id=cfg["decision_id"],authority="multica"),
        anchors=sorted([cid, k, u, 1, None, h] for cid, (k, u, h) in cfg["anchors"].items()),
    )
    return state, request


def synthetic_rules_confirmation():
    return dict(channel="codex",question_id="isolated-question-1",reply_id="isolated-reply-1",
                question_revision=1,reply_revision=1,question_sha256=p.digest("仅批准本次隔离资格登记两次？".encode()),
                reply_sha256=p.digest("可以".encode()),respondent=p.MEMBER,meaning="explicit_grant")


def sample_example():
    state, request = example()
    rq, aq = state["notes"][:2]
    rq["content"] = "Same version, no material sample objections. Count unknown."
    ref = p.reference(rq)
    aq["content"] = p.SAMPLE_PREFIX.rstrip() + "\n" + p.encode(dict(
        candidate_sha256=p.BINDING["candidate_sha256"], purpose=p.PURPOSE, review_id=rq["id"],
        review_sha256=ref["content_sha256"], decision="adopt_voice_and_rhythm_only",
        material_objections=[], deferred=["spoken_count","final_listening","master_joins"])).decode()
    for key, note in zip(("review","adoption"), (rq,aq)):
        request["references"][key]["sha"] = p.digest(note["content"].encode())
    return state, request


def synthetic_rules():
    cfg = deepcopy(protocol.RULES[SCOPE])
    cfg["valid_from"] = "2026-12-15T08:07:10Z"
    cfg["anchors"] = {k:cfg["anchors"][k] for k in (p.ASSEMBLY_APPROVAL, p.ASSEMBLY_OWNER_RECEIPT)}
    cfg.pop("registration_proof", None)
    cfg.pop("authorization_source", None)
    cfg.pop("quality_sources", None)
    cfg.pop("purpose_unverified", None)
    for val in cfg["anchors"].values():
        val[2] = p.digest(b"fixture")
    other = dict(
        cfg,
        id="example.second",
        purpose="dry_run",
        action="qualification.register",
        adapter="signed_qualification",
        approver=p.MEMBER, reviewer=p.REVIEWER,
        valid_until="2099-12-31T23:59:59Z",
        issue="11111111-1111-4111-8111-111111111111",
        project="22222222-2222-4222-8222-222222222222",
        references=["review"],
        anchors={},
        max_uses=2,
        asset=None,
        asset_sha256=None,
        decision_id="synthetic",
    )
    doc = dict(logical_id=other["decision_id"],source_id="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
               revision=1,state="active",payload={k:other[k] for k in
               "workspace project issue agent action purpose candidate policy level independent max_uses valid_from valid_until approver".split()})
    doc["confirmation"] = synthetic_rules_confirmation()
    other["formal"] = dict(id=doc["source_id"],revision=1,
          sha=p.digest(b"authorization-guard/evidence/v1\n"+json.dumps(doc,sort_keys=True,separators=(",",":")).encode()))
    state, _ = sample_example()
    rq, aq = state["notes"][:2]
    cfg["registration_proof"] = proof = dict(origin=str(p.UUID(int=81)),identity=str(p.UUID(int=82)),
        verification=str(p.UUID(int=83)),sample_review=p.reference(rq),adoption=p.reference(aq))
    cfg["authorization_source"] = proof["identity"]
    for key in ("origin","identity","verification"):
        cfg["anchors"][proof[key]] = (["agent",str(p.UUID(int=84))] if key=="verification"
            else ["member",p.MEMBER]) + [p.digest(b"fixture")]
    return [cfg, other]


class Decisions(unittest.TestCase):
    def test_trusted_routes(self):
        policy = protocol.policy
        cfg = protocol.RULES[SCOPE]
        for op in ("issue.read", "candidate.test", "decision.record", "authorization.stop"):
            self.assertEqual(policy.route(op), "native")
        for op in ("recording.claim", "media.publish", "unknown", "representative.register"):
            with self.assertRaises(ValueError):
                policy.route(op)
        for override in (dict(level=1), dict(adapter="other"), dict(level=3, independent=False)):
            with self.assertRaises(ValueError):
                policy.route(cfg["action"], dict(cfg, **override))
        self.assertEqual(policy.minimum("candidate.test", ["media.publish"]), 3)
        with self.assertRaises(ValueError):
            policy.route(cfg["action"], dict(cfg, impacts=["privilege.expand"]))
        strict = dict(cfg, level=3)
        self.assertEqual(policy.route(cfg["action"], strict), "guard")
        note = example()[0]["notes"][0]
        policy.independent(strict, dict(review=note))
        with self.assertRaises(ValueError):
            policy.independent(strict, dict(review=dict(note, author_id=p.OWNER)))

    def test_sample_review_and_wire_boundaries(self):
        state, req = example()
        rq, aq = state["notes"][:2]
        rq["content"] = "Independent review. Sample only. Final listening unverified."
        ref = p.reference(rq)
        verdict = dict(candidate_sha256=p.BINDING["candidate_sha256"], purpose=p.PURPOSE,
                       review_id=rq["id"], review_sha256=ref["content_sha256"],
                       decision="adopt_voice_and_rhythm_only", material_objections=[],
                       deferred=["spoken_count","final_listening","master_joins"])
        doc = dict(schema=p.EVIDENCE_SCHEMA, binding=p.BINDING,
                   review=dict(comment=rq,run=rq["run"]), adoption=dict(comment=aq,run=aq["run"]))
        hashes = set()
        for sep in (" ", "   ", "\n", "\r\n  "):
            aq["content"] = p.SAMPLE_PREFIX.rstrip() + sep + p.encode(verdict).decode()
            self.assertIsNone(p.validate_evidence(doc, sample=ref)[2])
            hashes.add(p.reference(aq)["content_sha256"])
            with self.assertRaises(ValueError):
                p.validate_evidence(doc)
        self.assertEqual(len(hashes),4)
        for change in (dict(material_objections=["voice"]),dict(purpose="production"),
                       dict(candidate_sha256="a"*64),dict(deferred=[]),dict(review_sha256="b"*64)):
            with patch.dict(aq,content=p.SAMPLE_PREFIX+p.encode(verdict|change).decode()),self.assertRaises(ValueError):
                p.validate_evidence(doc,sample=ref)
        for tail in ("{}",p.SAMPLE_PREFIX+"{}",p.ADOPTION_PREFIX+"{}"):
            with patch.dict(aq,content=aq["content"]+tail), self.assertRaises(ValueError):
                p.validate_evidence(doc,sample=ref)
        for change in (dict(author_id=p.OWNER),dict(revision=2),dict(content="changed"),
                       dict(deleted_at=rq["created_at"]),dict(updated_at=aq["created_at"])):
            with patch.dict(rq,change),self.assertRaises(ValueError):
                p.validate_evidence(doc,sample=ref)
        with self.assertRaises(ValueError):
            p.note_payload({"content":p.SAMPLE_PREFIX+'{"x":1,"x":2}'},p.SAMPLE_PREFIX)

    def test_corroboration_is_not_inferred_listening(self):
        state, _ = example()
        rq, aq = state["notes"][:2]
        review = p.note_payload(rq, p.REVIEW_PREFIX)
        review.pop("listening")
        review.update(mode="corroborated", direct_listening=False, final_listening_required=False,
                      unresolved=[], findings={k: "fixture disposition " + k for k in p.FINDINGS}, sources={})
        sources = []
        pinned = {}

        def add(kind, body):
            cid = str(uuid4())
            note = dict(rq, id=cid, source_task_id=str(uuid4()), content=body,
                        created_at="2026-12-16T09:30:00Z", updated_at="2026-12-16T09:30:00Z")
            sources.append(note)
            sha = p.digest(body.encode())
            review["sources"][kind] = [dict(id=cid, revision=1, sha=sha)]
            return {cid: sha}

        for kind in p.QUALITY_ORIGINALS:
            pinned[kind] = add(kind, "fixture " + kind)
        base = dict(candidate_sha256=p.BINDING["candidate_sha256"], transcript=p.FROZEN_SPEECH)
        add("asr", "FANREN-P023-ASR/1 " + p.encode(dict(base, frames=175200, engine="fixture",
                                                          artifact_sha256="a"*64)).decode().strip())

        def verify(doc):
            comment = dict(rq, content=p.REVIEW_PREFIX + p.encode(doc).decode().strip())
            approval = dict(binding=p.BINDING, purpose=p.PURPOSE, review=p.reference(comment))
            adoption = dict(aq, content=p.ADOPTION_PREFIX + p.encode(approval).decode().strip())
            return p.validate_evidence(dict(schema=p.EVIDENCE_SCHEMA, binding=p.BINDING,
                                            review=dict(comment=comment, run=rq["run"], sources=sources),
                                            adoption=dict(comment=adoption, run=aq["run"])))[2]

        with patch.object(p, "QUALITY_ORIGINALS", pinned):
            self.assertEqual(verify(review), 28)
            for bad in (dict(final_listening_required=True), dict(direct_listening=True),
                        dict(unresolved=["tail"]), dict(listening={}), dict(spoken_han=27),
                        dict(method=""), dict(independent=False), dict(findings={}),
                        dict(checks=dict(review["checks"], tail_complete=False))):
                with self.assertRaises(ValueError):
                    verify(dict(review, **bad))
            for bad in (dict(content="edited"), dict(revision=2), dict(issue_id=TASK),
                        dict(deleted_at=rq["created_at"]), dict(updated_at=aq["created_at"])):
                with patch.dict(sources[0], bad), self.assertRaises(ValueError):
                    verify(review)
            sources.pop()
            add("asr", "FANREN-P023-ASR/1 " + p.encode(dict(base, frames=175200, engine="fixture",
                transcript=p.FROZEN_SPEECH.replace("虽淡", "虽但"), artifact_sha256="a"*64)).decode().strip())
            with self.assertRaises(ValueError):
                verify(review)
            resolution = dict(source=review["sources"]["asr"][0], position=18, observed="但",
                              expected="淡", reason="fixture independent finding")
            self.assertEqual(verify(dict(review, asr_resolution=resolution)), 28)
            for change in [dict(position=17), dict(source={}), dict(reason=" ")]:
                with self.assertRaises(ValueError):
                    verify(dict(review, asr_resolution=resolution | change))
            review["sources"].pop("asr")
            with self.assertRaises(ValueError):
                verify(review)
            for change in (dict(candidate_sha256="b"*64), dict(transcript=p.FROZEN_SPEECH[:-1]),
                           dict(tail_complete=False), {}):
                report = dict(base, tail_complete=True, no_omission_or_repeat=True) | change
                add("listening_report", "FANREN-P023-HEARING/1 " + p.encode(report).decode().strip())
                if change:
                    with self.assertRaises(ValueError):
                        verify(review)
                else:
                    self.assertEqual(verify(review), 28)

    def test_scope_and_evidence(self):
        state, req = sample_example()
        cfg = synthetic_rules()[0]
        state["origin"]["config"] = cfg
        state["anchors"] = sorted([k,*v[:2],1,None,v[2]] for k,v in cfg["anchors"].items())
        state["verified_source"] = cfg["registration_proof"]["verification"]
        state["proof"].update(source_id=cfg["authorization_source"],source_revision=1)

        def decide(data, material=b"fixture"):
            with patch.dict(protocol.RULES, {SCOPE: data["origin"]["config"]}):
                return a.decide(dict(data=data, at="2026-12-17T10:01:00Z"), req, material)

        self.assertIn("asset_unverified", decide(state, None)["reasons"])
        with patch.object(
            a.p,
            "digest",
            side_effect=lambda x: p.BINDING["ab_sha256"] if x == b"fixture" else p.digest(x),
        ), patch.object(p, "verify_ab_bundle"):
            self.assertEqual(decide(state)["result"], "pending")
            unsigned = deepcopy(state)
            unsigned["origin"]["config"]["purpose_unverified"] = True
            self.assertEqual(decide(unsigned)["result"], "blocked")
            for key, value in [
                ("signals", [[1, TASK, [REVIEW]]]),
                ("signals", [[1, TASK, ["unknown"]]]),
                ("anchors", []),
                ("verified_source", None),
                ("verified_source", REVIEW),
                ("proof", None),
                ("proof", dict(valid=True,logical_id=req["scope"],authority="guard_signed")),
                ("intact", False),
                ("notes", []),
            ]:
                self.assertEqual(decide(dict(state, **{key: value}))["result"], "blocked")
            for i in range(3):
                changed = deepcopy(state)
                changed["notes"][i]["revision"] = 2
                self.assertEqual(decide(changed)["result"], "blocked")
            changed = deepcopy(state)
            changed["notes"][1]["run"]["completed_at"] = "2099-01-01T00:00:00Z"
            self.assertEqual(decide(changed)["result"], "blocked")
            self.assertEqual(
                decide(dict(state, origin=dict(state["origin"], challenge=ADOPT)))["result"], "blocked"
            )
        with patch.object(a.native, "allowed", return_value=False), patch.object(a.native, "query") as q:
            self.assertIsNone(a.authorize(req, TOKEN))
            q.assert_not_called()

    def test_controlled_cli(self):
        import qualify as guard, contextlib, io

        _, req = example()
        args = ["qualify.py", "--register", "--execution", req["execution"], "--ab", __file__]
        for name, ref in req["references"].items():
            args.extend(["--" + name, ref["id"], str(ref["revision"]), ref["sha"]])
        prepared = {"ticket": REVIEW, "version": "a" * 64}
        for calls, expected in (
            ([OSError()], 2),
            ([(False, {"result": "blocked"})], 2),
            ([(True, prepared), OSError()], 2),
            ([(True, prepared), (True, {"result": "registered"})], 0),
        ):
            out = io.StringIO()
            with patch.object(sys, "argv", args), patch.dict(
                os.environ, MULTICA_TASK_ID=TASK
            ), patch.object(p, "verify_ab_bundle"), patch.object(
                client, "resolve", return_value=(example()[0]["actor"],TOKEN,[protocol.RULES[SCOPE]])
            ), patch.object(
                client, "invoke", side_effect=calls
            ) as check, contextlib.redirect_stderr(
                out
            ), contextlib.redirect_stdout(
                out
            ):
                self.assertEqual(guard.main(), expected)
                self.assertEqual(check.call_count, len(calls))
                self.assertNotIn(REVIEW, out.getvalue())

    def test_receipt_diagnostics(self):
        import qualify as guard, contextlib, io
        for error, expected in ((PermissionError(), "not_readable"), (ConnectionError(), "unknown")):
            out = io.StringIO()
            with patch.object(sys, "argv", ["qualify.py","--receipt","--execution",TASK]), \
                 patch.object(client, "resolve", side_effect=error), contextlib.redirect_stderr(out):
                self.assertEqual(guard.main(), 2)
                self.assertEqual(json.loads(out.getvalue())["status"], expected)

    def test_reject_bad_input(self):
        state, r = example()
        for bad in [
            dict(r, level=0),
            dict(r, skip_guard=True),
            dict(r, action="record"),
            dict(r, scope="unregistered"),
            dict(r, mode="grant"),
            dict(r, ticket=TASK),
            dict(r, task=""),
            dict(r, references={}),
        ]:
            with self.assertRaises((KeyError, ValueError)):
                protocol.parse(bad)
        with self.assertRaises(ValueError):
            protocol.decode('{"decision":1,"decision":2}')


@unittest.skipUnless(os.getenv("GUARD_SYNTHETIC") == "1", "requires disposable PostgreSQL")
class Integration(unittest.TestCase):
    def test_postgres(self):
        run = subprocess.run

        def sql(script, role="multica"):
            return run(
                [
                    "docker",
                    "exec",
                    "-i",
                    "clou170-pgcheck-61217",
                    "psql",
                    "-XqAtw",
                    "-U",
                    role,
                    "-d",
                    "synthetic",
                    "-v",
                    "ON_ERROR_STOP=1",
                ],
                input=script,
                capture_output=True,
                check=True,
                timeout=15,
            )

        def reader(cmd, **kwargs):
            self.assertEqual(cmd[0], "psql")
            return sql(kwargs["input"], "release_guard_reader")

        def execute(script):
            return sql(script.encode()).stdout.decode().strip()

        self.assertEqual(execute("SELECT current_database();"), "synthetic")
        # A second logical identifier cannot reuse a verified answer even at the storage boundary.
        with self.assertRaises(subprocess.CalledProcessError) as duplicate:
            execute("""SELECT guard_evidence.accept_verified(
                envelope || jsonb_build_object('logical_id','copy','source_id',gen_random_uuid()),
                repeat('a',64)) FROM guard_evidence.original WHERE revision=1""")
        self.assertIn(b"duplicate key", duplicate.exception.stderr)
        state, req = sample_example()
        rules = synthetic_rules()
        other = rules[1]

        def add(cid, issue, kind, author, body, source=None, at=None):
            execute(
                f"INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content,source_task_id,created_at,updated_at) VALUES ('{cid}','{p.WORKSPACE}','{issue}','{kind}','{author}',$body${body}$body$,nullif('{source}','None')::uuid,'{at or '2026-12-17T06:00:00Z'}','{at or '2026-12-17T06:00:00Z'}');"
            )

        verification = rules[0]["registration_proof"]["verification"]
        attestor = rules[0]["anchors"][verification][1]
        witness_run = str(uuid4())
        execute(f"INSERT INTO public.agent VALUES ('{attestor}','{p.WORKSPACE}',NULL,NULL);"
                f"INSERT INTO agent_task_queue VALUES ('{witness_run}','{p.ISSUE}','{attestor}','completed','2026-12-17T05:00:00Z','2026-12-17T06:30:00Z')")
        for cid, (kind, author, _) in rules[0]["anchors"].items():
            add(cid, p.ISSUE, kind, author, "fixture", witness_run if cid==verification else None)
        for n in state["notes"][:2]:
            r = n["run"]
            execute(
                f"INSERT INTO agent_task_queue VALUES ('{r['id']}','{p.ISSUE}','{r['agent_id']}','completed','{r['started_at']}','{r['completed_at']}');"
            )
            add(n["id"], p.ISSUE, "agent", n["author_id"], n["content"], r["id"], n["created_at"])
        execute("UPDATE task_token SET token_hash='" + DIGEST + "' WHERE token_hash='fixture'")

        def confirm():
            nonce = execute("SELECT challenge FROM release_guard.origin WHERE scope='" + SCOPE + "';")
            cid = str(uuid4())
            body = "/note\n\nAUTHZ-NO-OBJECTION/1 " + SCOPE + " " + nonce
            add(cid, p.ISSUE, "agent", p.OWNER, body, req["task"])
            req["references"]["clearance"] = dict(id=cid, revision=1, sha=p.digest(body.encode()))

        confirm()

        with patch.dict(protocol.RULES, {c["id"]: c for c in rules}), patch.object(
            a.native, "allowed", return_value=True
        ), patch.object(
            a.native, "asset", return_value=b"fixture"
        ), patch.object(
            a.p,
            "digest",
            side_effect=lambda b: p.BINDING["ab_sha256"] if b == b"fixture" else p.digest(b),
        ), patch.object(
            p, "verify_ab_bundle"
        ), patch.object(
            a.native.subprocess, "run", side_effect=reader
        ):
            self.assertIsNone(a.authorize(req, "other"))
            self.assertIsNone(a.authorize(dict(req, task=ADOPT), TOKEN))

            def prepare(base, token, same_id=None):
                r = deepcopy(dict(base, execution=same_id or str(uuid4())))
                ctx = a.resolve(dict(mode="resolve", task=r["task"], action=protocol.RULES[r["scope"]]["action"]), token)
                cfg, = [c for c in ctx["bindings"] if c["id"] == r["scope"]]
                response = a.authorize(r, token)
                self.assertTrue(client.verify(r, response, cfg), response)
                return dict(r, mode="consume", version=response["version"], ticket=response["ticket"])

            with self.assertRaises(subprocess.CalledProcessError):
                sql(b"INSERT INTO release_guard.attestation DEFAULT VALUES", "release_guard_reader")
            self.assertEqual(execute("SELECT '我不撤回对 P023 代表轮的采用' ~* (config->>'withdrawal') FROM release_guard.origin WHERE scope='" + SCOPE + "'"), "f")
            def reference(anchor=p.ASSEMBLY_APPROVAL):
                raw = sql(("SELECT release_guard.reference('" + SCOPE + "','" + anchor + "');").encode(), "release_guard_reader").stdout.strip()
                return json.loads(raw) if raw else None

            self.assertFalse(reference(REVIEW))
            self.assertEqual(reference()["state"], "review_required")
            self.assertEqual(reference()["executions"], [])
            missing = dict(mode="receipt", task=TASK, scope=SCOPE, execution=req["execution"])
            empty = a.authorize(missing, TOKEN)
            self.assertEqual(empty["status"], "not_registered")
            self.assertFalse(verify(missing, empty))
            self.assertIsNone(a.authorize(missing, "other"))
            execute("UPDATE release_guard.origin SET intact=false WHERE scope='"+SCOPE+"'")
            self.assertEqual(a.authorize(missing, TOKEN)["status"],"unknown")
            execute("UPDATE release_guard.origin SET intact=true WHERE scope='"+SCOPE+"'")
            execute(f"UPDATE agent SET archived_at=now() WHERE id='{attestor}'")
            self.assertIn("independent_source_check_missing",a.authorize(req, TOKEN)["reasons"])
            execute(f"UPDATE agent SET archived_at=NULL WHERE id='{attestor}'")
            self.assertEqual(execute("SELECT count(*) FROM release_guard.attestation"), "0")
            expired = prepare(req, TOKEN)
            self.assertEqual(execute("SELECT evidence_id FROM release_guard.attestation"), verification)
            execute("UPDATE release_guard.ticket SET expires_at=now()-interval '1 second'")
            self.assertFalse(verify(expired, a.authorize(expired, TOKEN)))
            old = prepare(req, TOKEN)
            # Hold a concurrent uncommitted proof withdrawal. No consumption under stale evidence.
            with subprocess.Popen(["docker","exec","-i","clou170-pgcheck-61217","psql","-XqAtw","-U","multica","-d","synthetic","-v","ON_ERROR_STOP=1"], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as writer:
                writer.stdin.write(b"BEGIN; DELETE FROM release_guard.attestation; SELECT 1;\n")
                writer.stdin.flush()
                self.assertEqual(writer.stdout.readline(), b"1\n")
                with self.assertRaises(subprocess.CalledProcessError) as error:
                    a.authorize(old, TOKEN)
                self.assertIn(b"could not obtain lock", error.exception.stderr)
                writer.communicate(b"ROLLBACK;\n",timeout=10)
            self.assertEqual(execute("SELECT count(*) FROM release_guard.execution"), "0")
            self.assertEqual(execute("SELECT count(*) FROM release_guard.attestation"), "1")
            execute(
                "UPDATE comment SET content='new' WHERE content='ordinary'; UPDATE comment SET content='ordinary' WHERE content='new';"
            )
            self.assertIn("version_changed", a.authorize(old, TOKEN)["reasons"])
            execute("UPDATE release_guard.ticket SET expires_at=now()-interval '1 second'")
            next_run = str(uuid4())
            execute(f"UPDATE agent_task_queue SET status='completed' WHERE id='{TASK}';"
                    f"INSERT INTO agent_task_queue SELECT '{next_run}',issue_id,agent_id,'running',now(),NULL FROM agent_task_queue WHERE id='{TASK}';"
                    f"UPDATE task_token SET task_id='{next_run}' WHERE task_id='{TASK}'")
            self.assertIsNone(a.authorize(old,TOKEN))
            req["task"] = next_run
            self.assertEqual(a.authorize(req,TOKEN)["result"],"blocked")
            confirm()
            first = prepare(req, TOKEN, old["execution"])
            self.assertEqual(execute("SELECT count(*) FROM release_guard.attestation"),"2")
            self.assertEqual(a.authorize(dict(req,execution=first["execution"]), TOKEN)["result"],"blocked")
            self.assertEqual(execute("SELECT count(*) FROM release_guard.attestation"),"2")
            self.assertEqual(execute("SELECT previous#>>'{0,refs,2}' FROM release_guard.ticket WHERE execution='"+old["execution"]+"'"),old["references"]["clearance"]["id"])
            self.assertFalse(verify(first,a.authorize(dict(first,ticket=old["ticket"]),TOKEN)))
            self.assertEqual(a.authorize(dict(first, ticket=str(uuid4())), TOKEN)["result"], "blocked")
            self.assertEqual(a.authorize(dict(first, version="b" * 64), TOKEN)["result"], "blocked")
            self.assertEqual(execute("SELECT count(*) FROM release_guard.execution"), "0")
            token2 = "fixture2"
            tid2 = "99999999-9999-4999-8999-999999999999"
            rid = str(uuid4())
            review_task = str(uuid4())
            execute(f"INSERT INTO agent_task_queue VALUES ('{review_task}','{other['issue']}','{p.REVIEWER}','completed','2026-12-17T05:00:00Z','2026-12-17T06:30:00Z')")
            text = "/note\n\nQUALIFICATION-REVIEW/1 " + other["formal"]["sha"]
            add(rid, other["issue"], "agent", p.REVIEWER, text, review_task)
            second = dict(
                req,
                scope=other["id"],
                task=tid2,
                references=dict(review=dict(id=rid, revision=1, sha=p.digest(text.encode()))),
            )
            self.assertIsNone(a.authorize(second, TOKEN))
            second_use = prepare(second, token2)
            with subprocess.Popen(["docker","exec","-i","clou170-pgcheck-61217","psql","-XqAtw","-U","multica","-d","synthetic","-v","ON_ERROR_STOP=1"], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as writer:
                writer.stdin.write(b"BEGIN; UPDATE guard_evidence.grant_record SET state='revoked'; SELECT 1;\n")
                writer.stdin.flush()
                self.assertEqual(writer.stdout.readline(), b"1\n")
                with self.assertRaises(subprocess.CalledProcessError) as error:
                    a.authorize(second_use, token2)
                self.assertIn(b"could not obtain lock",error.exception.stderr)
                writer.communicate(b"ROLLBACK;\n",timeout=10)
            self.assertEqual(
                a.authorize(dict(second_use, ticket=first["ticket"]), token2)["result"], "blocked"
            )
            self.assertIsNone(a.authorize(dict(first, task=tid2), token2))
            execute("UPDATE project SET visibility='private' WHERE id='" + p.PROJECT + "'")
            self.assertIsNone(a.authorize(first, TOKEN))
            execute("UPDATE project SET visibility='workspace'")

            def consume(_):
                try:
                    return verify(first, a.authorize(first, TOKEN))
                except subprocess.CalledProcessError as error:
                    if b"could not obtain lock" not in error.stderr:
                        raise
                    return False

            with ThreadPoolExecutor(2) as pool:
                self.assertEqual(sorted(pool.map(consume, range(2))), [False, True])
            self.assertFalse(consume(None))
            self.assertEqual(execute("SELECT count(*) FROM release_guard.execution"), "1")
            self.assertEqual(
                execute("SELECT count(*) FROM release_guard.ticket WHERE used_at IS NOT NULL"), "1"
            )
            self.assertEqual(a.authorize(req, TOKEN)["result"], "blocked")
            receipt = dict(mode="receipt", task=req["task"], scope=req["scope"], execution=first["execution"])
            self.assertEqual(a.authorize(receipt, TOKEN)["status"], "registered")
            self.assertEqual(reference()["executions"][0]["execution_id"], first["execution"])
            self.assertEqual(a.authorize(dict(receipt, task=tid2, scope=other["id"]), token2)["status"], "not_registered")
            execute(
                "UPDATE comment SET content='我撤回对 P023 代表轮的采用' WHERE content='ordinary'; UPDATE comment SET content='gone' WHERE content LIKE '我撤回%'; DELETE FROM comment WHERE content='gone';"
            )
            self.assertIn("revoked_or_ambiguous", a.authorize(req, TOKEN)["reasons"])
            self.assertEqual(reference()["state"], "blocked")
            self.assertEqual(a.authorize(second_use, token2)["remaining"], 1)
            # The decision survives a handoff. The prior token and expired receipt do not.
            next_use = prepare(second, token2)
            newtask = str(uuid4())
            execute(
                f"UPDATE release_guard.ticket SET expires_at=now()-interval '1 second' WHERE execution='{next_use['execution']}'; UPDATE agent_task_queue SET status='completed' WHERE id='{tid2}'; INSERT INTO agent_task_queue SELECT '{newtask}',issue_id,agent_id,'running',now(),NULL FROM agent_task_queue WHERE id='{tid2}'; UPDATE task_token SET task_id='{newtask}' WHERE task_id='{tid2}';"
            )
            self.assertIsNone(a.authorize(next_use, token2))
            second.update(task=newtask, execution=next_use["execution"])
            after = a.authorize(second, token2)
            self.assertTrue(verify(second, after))
            self.assertNotEqual(after["ticket"], next_use["ticket"])
            next_use = dict(second, mode="consume", ticket=after["ticket"], version=after["version"])
            self.assertEqual(a.authorize(next_use, token2)["remaining"], 0)
            self.assertEqual(a.authorize(second, token2)["result"], "blocked")
            self.assertEqual(execute("SELECT count(*) FROM release_guard.execution"), "3")
            self.assertEqual(execute("SELECT count(*) FROM release_guard.formal_receipts"), "2")
            execute("UPDATE guard_evidence.grant_record SET state='revoked',revision=2")
            self.assertIn("authority_invalid", a.authorize(second,token2)["reasons"])
            self.assertNotIn("authority_invalid",a.authorize(req,TOKEN)["reasons"])
            # A failed journal write must not break ordinary business writes.
            execute("ALTER TABLE release_guard.journal ADD CHECK (event != 'INSERT') NOT VALID")
            add(str(uuid4()), other["issue"], "agent", p.OWNER, "fault sample")
            self.assertIn("continuity_gap", a.authorize(second, token2)["reasons"])
            self.assertNotIn("continuity_gap", a.authorize(req, TOKEN)["reasons"])
            self.assertEqual(execute("SELECT count(*) FROM comment WHERE content='fault sample'"), "1")
            with self.assertRaises(subprocess.CalledProcessError):
                sql(b"INSERT INTO release_guard.execution DEFAULT VALUES", "release_guard_reader")
            execute(
                "ALTER TABLE comment DISABLE TRIGGER release_guard_edit; ALTER TABLE comment ENABLE ALWAYS TRIGGER release_guard_edit;"
            )
            self.assertIn("continuity_gap", a.authorize(req, TOKEN)["reasons"])
            execute("UPDATE agent_task_queue SET status='completed' WHERE id='" + req["task"] + "'")
            self.assertIsNone(a.authorize(req, TOKEN))


if __name__ == "__main__":
    unittest.main()
