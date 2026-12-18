"""Native Fanren cover handoff. Only a live, approved designer Run can consume a slot."""
import argparse
from functools import cached_property
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from production_cycle.engine import (Hold, Permit, current_failure, dispatch_once,
                                     original_parent, require)
from production_cycle.fanren import successor_id
from production_cycle.transport import ReadClient, checked_json

from assets import validate_assets
from cycle import (
    SCENE,
    MARK,
    Slots,
    bind,
    canonical,
    check_permission,
    digest,
    dispatch_text,
    immutable,
    instant,
    next_version,
    proposal_text,
    request,
    review,
)


def attachment(cli, identifier):
    with TemporaryDirectory(prefix="cover-read-", dir=Path.cwd()) as tmp:
        subprocess.run(
            [cli, "attachment", "download", identifier],
            cwd=tmp,
            timeout=75,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        (path,) = Path(tmp).iterdir()
        require(
            path.is_file()
            and not path.is_symlink()
            and path.stat().st_size <= 64 * 1024 * 1024,
            "invalid native attachment",
        )
        return path.read_bytes()


def observation(db, source):
    row = db.execute(
        """SELECT receipt FROM fanren_outcome_outbox
        WHERE id=? AND operation='observe' ORDER BY revision DESC LIMIT 1""",
        (source,),
    ).fetchone()
    if not row or not row[0]:
        return None
    return json.loads(row[0])["observation"]


def original(db, source):
    row = db.execute(
        "SELECT prepare,snapshot FROM fanren_outcome_units WHERE id=?", (source,)
    ).fetchone()
    return (json.loads(row[0]), json.loads(row[1])) if row else (None, None)


def checked_plan(plan, thread, policy):
    require(
        plan["issue"] == thread.site.task_id
        and plan["unit"] == thread.site.unit_id
        and plan["parent"] == thread.site.origin.parent_comment_id
        and plan["project"] == policy["project"]
        and plan["workspace"] == policy["workspace"]
        and plan["designer"] == policy["designer"]
        and plan["goal"]
        == digest(
            [
                thread.site.goal_scope,
                thread.site.success_criteria,
                thread.site.acceptance_node,
            ]
        ),
        "different project, unit, goal or owner",
    )
    brief = thread.comments.get(plan["brief"])
    require(
        immutable(brief)
        and thread.in_scope(brief)
        and brief["author_type"] == "agent"
        and brief["author_id"] == policy["lead"]
        and digest(brief["content"]) == plan["brief_hash"],
        "missing or changed original owner brief",
    )
    return proposal_text(plan)


class Host:
    @cached_property
    def client(self):
        # Existing dispatches reconcile against the native thread and local ledger.
        return self._open_client()

    def __init__(self, root, runtime, policy, source, db, open_client):
        self.root, self.policy, self.source, self.db, self._open_client = (
            root,
            policy,
            source,
            db,
            open_client,
        )
        self.prep, snapshot = original(db, source)
        require(
            snapshot and snapshot["scene"] == SCENE,
            "no original cover pilot registration",
        )
        self.site = runtime.Site.model_validate(snapshot)
        self.agent = os.environ["MULTICA_AGENT_ID"]
        self.run = os.environ["MULTICA_TASK_ID"]
        self.cli = os.environ["MULTICA_CLI_PATH"]
        self.native_policy = json.loads((root / "pilot.json").read_bytes())
        self.runtime = runtime
        self.issue = self.site.task_id
        require(
            (root / "cover/slots.sqlite3").is_file(), "missing original handoff ledger"
        )
        self.slots = Slots(root / "cover/slots.sqlite3")
        self.refresh()

    def native(self, *args):
        return checked_json(
            [
                self.cli,
                "--workspace-id",
                self.policy["workspace"],
                *args,
                "--output",
                "json",
            ]
        )

    def refresh(self):
        p = self.policy
        require(
            self.agent in (p["lead"], p["designer"])
            and self.site.project_id == p["project"]
            and self.site.workspace_id == p["workspace"],
            "foreign role or project",
        )
        self.thread = self.runtime.NativeThread(self.native_policy, self.site)
        project = self.native("project", "get", p["project"])
        require(
            (project["lead_type"], project["lead_id"], project["workspace_id"])
            == ("agent", p["lead"], p["workspace"])
            and not project.get("archived_at"), "lead changed",
        )
        self.parent = original_parent(self)

    def post(self, body, key):
        row = self.native(
            "issue",
            "comment",
            "add",
            self.issue,
            "--parent",
            self.parent,
            "--content",
            body,
            "--idempotency-key",
            key,
        )
        self.refresh()
        item = self.thread.comments.get(row["id"])
        require(
            immutable(item)
            and item["source_task_id"] == self.run
            and item["parent_id"] == self.parent
            and item["content"] == body
            and item["author_id"] == self.agent
            and item["author_type"] == "agent"
            and self.thread.in_scope(item),
            "unknown comment; reconcile",
        )
        return item

    def read(self, identifier):
        return attachment(self.cli, identifier)

    def source_check(self, live):
        obs = observation(self.db, self.source)
        require(obs and obs["outcome"] == "not_met", "need current independent failure")
        if live:
            ref = dict(
                registration_id=self.source,
                project_id=self.policy["project"],
                revision=obs["revision"],
            )
            path = f"/v2/projects/{self.policy['project']}/registrations/{self.source}/outcome/observations/{obs['revision']}"
            data = self.runtime.response(self.client, "GET", path)
            require(
                current_failure(data, ref, self.source)
                and data["status"] == "not_met"
                and data["observation"] == obs
                and data["target"]["artifact_version"] == self.site.target_version,
                "superseded or unconfirmed outcome",
            )
        return review(
            self.site, self.prep, self.source, self.thread, obs, self.policy, self.read
        )

    def plans(self, root):
        result = []
        for row in self.thread.comments.values():
            if (
                row["author_type"] != "agent"
                or row["author_id"] != self.policy["lead"]
                or not self.thread.in_scope(row)
            ):
                continue
            marker = row["content"].splitlines()[-1:] or [""]
            if not marker[0].startswith(MARK):
                continue
            item = json.loads(marker[0][len(MARK) :])
            if item.get("root") != root:
                continue
            require(
                immutable(row)
                and row["content"]
                == "/note\n\n" + checked_plan(item, self.thread, self.policy),
                "proposal changed",
            )
            result.append((row, item))
        require(len(result) <= 1, "ambiguous proposal")
        return result

    def propose(self, ctx, brief_id, limit, method, channel):
        require(self.agent == self.policy["lead"], "wrong lead role")
        require(
            not self.slots.get(self.source), "source already reserved; recover original"
        )
        brief = self.thread.comments[brief_id]
        plan = dict(
            root=self.source,
            issue=self.issue,
            parent=ctx["parent"],
            workspace=self.policy["workspace"],
            project=self.policy["project"],
            unit=ctx["unit"],
            version=ctx["version"],
            designer=self.policy["designer"],
            reviewer=ctx["reviewer"],
            image=ctx["assets"]["original"]["sha256"],
            goal=digest(
                [
                    self.site.goal_scope,
                    self.site.success_criteria,
                    self.site.acceptance_node,
                ]
            ),
            brief=brief_id,
            brief_hash=digest(brief["content"]),
            limit=limit,
            method=method,
            channel=channel,
        )
        text = checked_plan(plan, self.thread, self.policy)
        existing = self.plans(self.source)
        if existing:
            row, old = existing[0]
            require(old == plan, "proposal already frozen with different terms")
        else:
            row = self.post("/note\n\n" + text, "cover-proposal-" + self.source)
        return dict(
            status="proposal",
            comment=row["id"],
            channel=channel,
            request=request(self.policy, row, plan),
        )

    def permission(self, row, plan, sealed=None):
        expected = request(self.policy, row, plan)
        require(
            any(
                m["user_id"] == self.policy["approver"]
                and m["workspace_id"] == self.policy["workspace"]
                and m["role"] == "owner"
                for m in self.native("workspace", "member", "list")
            ),
            "approver no longer workspace owner",
        )
        comments = list(self.thread.comments.values())
        if plan["channel"] == "g8":
            require(
                not any(
                    x.get("parent_id") == row["id"]
                    and x["author_id"] == self.policy["approver"]
                    for x in comments
                ),
                "owner reply conflicts with private channel",
            )
            if sealed:
                require(sealed.startswith("approval:"), "superseded private approval")
                return sealed
            path = f"/v2/projects/{self.policy['project']}/approvals/{expected['request_id']}"
            result = self.runtime.response(self.client, "GET", path)
            receipt = result.get("approval", result)
        else:
            receipt = None
        return check_permission(self.policy, row, expected, comments, receipt)

    def eligible(self):
        require(
            json.loads((self.root / "cover/policy.json").read_bytes()) == self.policy
            and self.policy["enabled"],
            "stopped or changed",
        )
        require(
            successor_id(self.db, self.source) is None,
            "a successor already exists",
        )
        require(
            not self.db.execute(
                """SELECT 1 FROM outbox WHERE site_id=? AND receipt IS NULL""",
                (self.source,),
            ).fetchone(),
            "pending source; reconcile",
        )
        for agent in (self.policy["designer"], self.prep["reviewer_id"]):
            row = self.native("agent", "get", agent)
            require(
                row["id"] == agent
                and row["workspace_id"] == self.policy["workspace"]
                and not row.get("archived_at")
                and row["status"] not in ("disabled", "archived", "terminated"),
                "inactive role",
            )

    def attempt(self):
        return dispatch_once(self)

    def lookup(self):
        require(self.agent == self.policy["lead"], "wrong lead role")
        old = self.slots.get(self.source)
        if old and old["state"] != "intent":
            return self.reconcile(old)
        return None

    def authorize(self):
        prior = (
            self.slots.get(self.site.prior_registration_id)
            if self.site.prior_registration_id
            else None
        )
        known = self.plans(self.source)
        if not known and prior:
            known = self.plans(prior["data"]["plan"]["root"])
        if not known:
            return Hold({"status": "no_proposal"})
        row, plan = known[0]
        self.eligible()
        ctx = self.source_check(True)
        previous = bind(plan, ctx, prior)
        require(ctx["reviewer"] == plan["reviewer"], "reviewer changed")
        self.refresh()
        require(self.plans(plan["root"]) == known, "proposal changed before dispatch")
        require(
            observation(self.db, self.source)["revision"] == ctx["revision"],
            "source changed before dispatch",
        )
        proof = self.permission(row, plan)
        if plan["method"] != "layout":
            return Hold({"status": "blocked", "reason": "cover_produce_writer_unavailable"})
        data = dict(
            plan=plan,
            proposal=row["id"],
            proof=proof,
            context=ctx,
            run=self.run,
            parent=self.parent,
        )
        return Permit(self.source, proof, plan["limit"], (data, previous))

    def reserve(self, permit):
        self.eligible()
        data, previous = permit.payload
        slot = self.slots.reserve(
            self.source, digest(data["plan"]), permit.limit,
            data["context"]["assets"]["original"]["sha256"], previous, data,
        )
        if not self.slots.sending(self.source, data):
            return Hold(self.reconcile(self.slots.get(self.source)))
        return slot

    def submit(self, intent):
        require(intent["data"]["plan"]["method"] == "layout", "cover.produce writer not enforced")
        return self.post(
            dispatch_text(self.policy, intent["data"], intent["round"]),
            "cover-revise-" + self.source,
        )

    def receipt(self, intent, response, error):
        if error:
            # The local thread may predate the send. Leave sending for fresh readback.
            raise error
        self.slots.posted(self.source, response["id"])
        return dict(status="posted", dispatch=response["id"],
                    version=intent["data"]["context"]["next_version"], round=intent["round"])

    def inspect_continuation(self, answer_id):
        """Inspect only an existing handoff. Never repair, reserve, retry or post."""
        slot = self.slots.get(self.source)
        require(self.agent == self.policy["lead"] and slot and slot["dispatch"], "missing original handoff")
        rows = self.thread.comments
        dispatch = rows[slot["dispatch"]]
        answer = rows[answer_id]
        question = rows[answer["parent_id"]]
        require(immutable(dispatch) and all(not row.get("deleted_at") and type(row.get("revision")) is int
                    and (immutable(row) or row["revision"] > 1)
                    and self.thread.in_scope(row) and row.get("type") == "comment"
                    and not row.get("resolved_at") and not row.get("content_truncated")
                    for row in (dispatch, question, answer)), "invalid continuation thread")
        require(dispatch["content"] == dispatch_text(self.policy, slot["data"], slot["round"])
                and dispatch["source_task_id"] == slot["data"]["run"]
                and dispatch["parent_id"] == slot["data"]["parent"]
                and dispatch["author_type"] == question["author_type"] == "agent"
                and dispatch["author_id"] == question["author_id"] == self.agent
                and question["parent_id"] == dispatch["id"]
                and question["content"].strip().rstrip("？?") == "是否继续核对本次封面交接回执"
                and answer["author_type"] == "member"
                and instant(dispatch["created_at"]) < instant(question["created_at"]) < instant(answer["created_at"]),
                "unverified continuation question")
        # Guard checks native member role and competing replies against current originals.
        reply = continuation_reply(answer_id)
        expected = dict(kind="continuation", task=self.run, agent=self.agent, issue=self.issue,
                        workspace=self.policy["workspace"], project=self.policy["project"])
        for key, row in (("question", question), ("answer", answer)):
            expected[key+"_id"] = row["id"]
            expected[key+"_revision"] = row["revision"]
            expected[key+"_sha"] = sha256(row["content"].encode()).hexdigest()
        require(isinstance(reply, dict) and reply.get("execution_authorized") is False
                and all(reply.get(k) == v for k, v in expected.items()), "continuation receipt mismatch")
        intent = reply.get("intent") if reply.get("source") == "native" else "unknown"
        state = {"yes": "receipt_checked", "pause": "paused", "reject": "declined",
                 "revoke": "withdrawn", "limited": "scope_review"}.get(intent, "unconfirmed")
        result = dict(status=state, dispatch=dispatch["id"], answer=answer_id, execution_authorized=False)
        if intent == "conditional" and reply.get("condition") == "verify_first":
            # The only continuation in scope is reconciling the exact existing dispatch.
            if self.slots.get(self.source) != slot or slot["state"] not in ("posted", "claimed", "delivered"):
                return dict(result, status="scope_review")
            state = result["status"] = "receipt_checked"
        if state == "receipt_checked":
            result.update(ledger_state=slot["state"], delivery=slot["delivery"], returned=slot["returned"])
        return result

    def reconcile(self, slot):
        body = dispatch_text(self.policy, slot["data"], slot["round"])
        found = [
            r
            for r in self.thread.comments.values()
            if r["content"] == body
            and immutable(r)
            and r["author_type"] == "agent"
            and r["author_id"] == self.policy["lead"]
            and r.get("source_task_id") == slot["data"]["run"]
            and r["parent_id"] == slot["data"]["parent"]
        ]
        require(len(found) == 1, "unknown dispatch; inspect original Run, never repost")
        if slot["state"] == "sending":
            self.slots.posted(self.source, found[0]["id"])
        row = self.slots.get(self.source)
        require(row and row["dispatch"] == found[0]["id"], "dispatch conflict")
        return dict(
            status=row["state"],
            dispatch=row["dispatch"],
            delivery=row["delivery"],
            returned=row["returned"],
        )

    def claim(self, *, continuation=None):
        require(self.agent == self.policy["designer"], "wrong designer role")
        slot = self.slots.get(self.source)
        require(slot, "missing reservation")
        state = self.reconcile(slot)
        if continuation is None:
            require(state["dispatch"] == self.parent, "wrong Run trigger")
        else:
            continuation.verify(self, slot)
        if state["status"] != "posted":
            return dict(state, status="already_claimed")
        d = slot["data"]
        require(d["context"] == self.source_check(False), "source evidence changed")
        self.refresh()
        self.reconcile(slot)
        require(
            observation(self.db, self.source)["revision"] == d["context"]["revision"],
            "source changed before claim",
        )
        row, plan = self.plans(d["plan"]["root"])[0]
        require(
            plan == d["plan"]
            and row["id"] == d["proposal"]
            and self.permission(row, plan, d["proof"]) == d["proof"],
            "grant changed",
        )
        self.eligible()
        if plan["method"] != "layout":
            return {"status": "blocked", "reason": "cover_produce_writer_unavailable"}
        if continuation is not None:
            continuation.verify(self, slot)
        granted = self.slots.claim(self.source, state["dispatch"], self.run)
        return dict(
            status="granted" if granted else "already_claimed",
            version=d["context"]["next_version"],
            method=plan["method"],
            round=slot["round"],
        )

    def finish(self, delivery, manifest):
        require(self.agent == self.policy["designer"], "wrong designer role")
        slot = self.slots.get(self.source)
        require(
            slot and slot["claimant"] and slot["dispatch"] == self.parent,
            "wrong delivery trigger",
        )
        row = self.thread.comments[delivery]
        require(
            immutable(row)
            and row["author_type"] == "agent"
            and row["author_id"] == self.agent
            and row["source_task_id"] == slot["claimant"]
            and row["parent_id"] == self.parent,
            "foreign delivery",
        )
        files = validate_assets(row, manifest, self.read)
        self.slots.finish(self.source, slot["claimant"], delivery, files)
        body = (
            f"[@凡人项目负责人](mention://agent/{self.policy['lead']}) 封面返修已交件，按原卡核图、同版独审后"
            f"沿原登记入口登记 {next_version(self.source)}，prior_registration_id={self.source}。"
            f"资产评论 {delivery}。执行回执保留 asset_comment_id、cover_assets 和三份 sha256 证据。"
            f"禁止自动采用或发布。\ncover_assets={canonical(files)}"
        )
        key = "cover-return-" + self.source
        existing = [
            r
            for r in self.thread.comments.values()
            if r["content"] == body
            and r["author_id"] == self.agent
            and r["parent_id"] == self.parent
            and immutable(r)
        ]
        require(len(existing) <= 1, "duplicate return")
        result = existing[0] if existing else self.post(body, key)
        self.slots.returned(self.source, result["id"])
        return dict(status="delivered", comment=result["id"])


def continuation_reply(answer_id):
    path = Path("/Users/ghy/.config/authorization-guard/reply_client.py")
    require(path.resolve(strict=True) == path, "unexpected reply client path")
    spec = importlib.util.spec_from_file_location("reply_client", path)
    client = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    try:
        spec.loader.exec_module(client)
        return client.classify("continuation", answer_id)
    finally:
        sys.path.remove(str(path.parent))


def cli(root):
    from contextlib import closing, ExitStack

    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("status")
    actions.add_parser("probe").add_argument("issue", type=UUID)
    for name in ("after", "resume", "claim", "finish", "propose", "inspect"):
        sub = actions.add_parser(name)
        sub.add_argument("source", type=UUID)
        if name == "inspect":
            sub.add_argument("--continuation", type=UUID, help="Direct reply to receipt-check question")
        if name == "propose":
            sub.add_argument("--brief", type=UUID, required=True)
            sub.add_argument("--limit", type=int, required=True)
            sub.add_argument("--method", choices=["layout", "imagegen"], required=True)
            sub.add_argument("--channel", choices=["native", "g8"], required=True)
        if name == "finish":
            sub.add_argument("--delivery", type=UUID, required=True)
            sub.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args()
    policy = json.loads((root / "cover/policy.json").read_bytes())
    settings = json.loads((root / "cycle/settings.json").read_bytes())
    sys.path[:0] = [
        str(root / "cycle"),
        str(root / settings["scripts"]),
        str(root / settings["runtime"]),
    ]
    from warm import overlay_env
    import cover_outcome as runtime

    if args.action == "status":
        return dict(
            project=policy["project"],
            scene=SCENE,
            enabled=policy["enabled"],
            enabled_at=policy["enabled_at"],
        )
    with ExitStack() as stack:
        db = stack.enter_context(
            closing(
                sqlite3.connect(
                    (root / "source.sqlite3").as_uri() + "?mode=ro", uri=True
                )
            )
        )
        if args.action == "after":
            _, s = original(db, str(args.source))
            if not s or s.get("scene") != SCENE or not policy["enabled"]:
                return
            obs = observation(db, str(args.source))
            if not obs or obs["outcome"] != "not_met":
                return
        os.environ.update(overlay_env(os.environ))
        agent = os.environ["MULTICA_AGENT_ID"]
        require(
            Path(os.environ["MULTICA_CLI_PATH"]).resolve()
            == Path("/usr/local/bin/multica").resolve()
            and os.environ.get("MULTICA_TOKEN")
            and os.environ.get("MULTICA_TASK_CONFIG_ROOT"),
            "original Mac task identity required",
        )
        if args.action == "probe":

            def get(*cmd):
                return checked_json(
                    [
                        os.environ["MULTICA_CLI_PATH"],
                        "--workspace-id",
                        policy["workspace"],
                        *cmd,
                        "--output",
                        "json",
                    ]
                )

            issue = get("issue", "get", str(args.issue))
            active = get("issue", "runs", str(args.issue), "--active")
            require(
                agent in (policy["lead"], policy["designer"])
                and issue["project_id"] == policy["project"]
                and issue["workspace_id"] == policy["workspace"]
                and any(
                    r["id"] == os.environ["MULTICA_TASK_ID"]
                    and r["agent_id"] == agent
                    and r["status"] == "running"
                    for r in active
                ),
                "wrong probe identity",
            )
            access = "no_project_identity"
            if os.environ.get("DECISION_AGENT_TOKEN"):
                import httpx

                os.environ["DECISION_PROJECT_TOKEN"] = os.environ[
                    "DECISION_AGENT_TOKEN"
                ]
                os.environ["DECISION_PROJECT_SERVICE_URL"] = settings["service"]
                with runtime.project_client() as probe:
                    try:
                        response = probe.get(
                            f"/v2/projects/{policy['project']}/decision-outcomes",
                            params={
                                "scene_id": SCENE,
                                "sample_kind": "natural",
                                "limit": 1,
                            },
                        )
                        access = response.status_code
                    except httpx.RequestError as exc:
                        access = type(exc).__name__
            members = get("workspace", "member", "list")
            require(
                any(
                    x["role"] == "owner" and x["user_id"] == policy["approver"]
                    for x in members
                ),
                "workspace owner missing",
            )
            with closing(
                sqlite3.connect(
                    (root / "cover/slots.sqlite3").as_uri() + "?mode=ro", uri=True
                )
            ) as ledger:
                held = ledger.execute("SELECT COUNT(*) FROM slots").fetchone()[0]
            return dict(
                status="ready",
                agent=agent,
                project=issue["project_id"],
                run=os.environ["MULTICA_TASK_ID"],
                reservations=held,
                cover_history=access,
                scene=SCENE,
                enabled=policy["enabled"],
                registrations=db.execute(
                    "SELECT COUNT(*) FROM fanren_outcome_units WHERE json_extract(snapshot,'$.scene')=?",
                    (SCENE,),
                ).fetchone()[0],
                generated=False,
            )
        designer = args.action in ("claim", "finish")
        require(
            agent == policy["designer" if designer else "lead"],
            "incorrect original role",
        )
        def open_client():
            require(not designer, "lead project connection required")
            os.environ["DECISION_PROJECT_SERVICE_URL"] = settings["service"]
            os.environ["DECISION_PROJECT_TOKEN"] = os.environ["DECISION_AGENT_TOKEN"]
            return ReadClient(stack.enter_context(runtime.project_client()))

        host = Host(root, runtime, policy, str(args.source), db, open_client)
        if args.action == "inspect":
            if args.continuation:
                return host.inspect_continuation(str(args.continuation))
            existing = host.slots.get(host.source)
            return host.reconcile(existing) if existing else {"status": "unreserved"}
        if args.action == "finish":
            return host.finish(
                str(args.delivery), json.loads(args.manifest.read_bytes())
            )
        require(policy["enabled"], "new actions stopped")
        if args.action == "claim":
            return host.claim()
        if args.action == "propose":
            host.eligible()
            return host.propose(
                host.source_check(True),
                str(args.brief),
                args.limit,
                args.method,
                args.channel,
            )
        return host.attempt()


if __name__ == "__main__":
    os.umask(0o077)
    try:
        result = cli(Path(__file__).resolve().parents[1])
        if result is not None:
            print(canonical(result))
    except (
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        sqlite3.Error,
        OSError,
        subprocess.SubprocessError,
    ) as exc:
        message = str(exc)[:220] if isinstance(exc, ValueError) else type(exc).__name__
        sys.exit("cover-cycle: " + message)
