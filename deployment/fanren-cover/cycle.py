"""Fanren cover repair: approve a bounded chain once, reserve one native handoff per source."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import importlib.util
from pathlib import Path
import sqlite3
from uuid import UUID


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def canonical(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def digest(value):
    return sha256(canonical(value).encode()).hexdigest()


def instant(value):
    t = datetime.fromisoformat(value)
    require(t.utcoffset() is not None, "missing offset")
    return t


def next_version(source):
    return "cover-" + str(UUID(source))


def immutable(row):
    return (
        row
        and not row.get("deleted_at")
        and row.get("revision") == 1
        and instant(row.get("updated_at") or row["created_at"])
        == instant(row["created_at"])
    )


def check_permission(policy, proposal, expected, comments, receipt):
    replies = [
        r
        for r in comments
        if r.get("parent_id") == proposal["id"]
        and r.get("author_type") in ("member", "user")
        and r["author_id"] == policy["approver"]
    ]
    if replies:
        require(
            len(replies) == 1
            and immutable(replies[0])
            and replies[0]["content"].strip() in ("同意", "同意。")
            and instant(replies[0]["created_at"]) > instant(proposal["created_at"]),
            "ambiguous, changed or withdrawn approval",
        )
        require(receipt is None, "multiple authorization channels")
        return "comment:" + replies[0]["id"]
    require(
        receipt
        and all(receipt.get(k) == v for k, v in expected.items())
        and receipt.get("status") == receipt.get("decision") == "approved"
        and receipt.get("approver_id") == policy["approver"]
        and receipt.get("attested_by") == policy["attestor"]
        and str(receipt.get("reply_ref") or "").strip()
        and instant(proposal["created_at"])
        <= instant(receipt["attested_at"])
        <= datetime.now(timezone.utc),
        "no exact active approval",
    )
    return "approval:" + digest(receipt)


# Existing releases update claimant through SQL without this connection-local function.
# This interlock blocks stale writers, not a database administrator with arbitrary SQL.
CLAIM_TRIGGER = """CREATE TRIGGER fanren_cover_guard_v1 BEFORE UPDATE OF claimant ON slots
WHEN NEW.claimant IS NOT OLD.claimant
BEGIN
 SELECT CASE WHEN json_extract(OLD.data,'$.plan.method') IS NOT 'layout'
 THEN RAISE(ABORT,'missing controlled image writer') END;
 SELECT CASE WHEN fanren_cover_permit(NEW.source,NEW.dispatch,NEW.claimant) IS NOT 1
 THEN RAISE(ABORT,'missing Guard claim') END;
END"""


def guarded_claim(subject, effect):
    path = Path("/Users/ghy/.config/authorization-guard/guard_writer.py")
    require(path.resolve(strict=True) == path, "unexpected Guard path")
    spec = importlib.util.spec_from_file_location("guard_writer", path)
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    return guard.run_protected("cover.claim", subject, effect)


def claim_subject(row):
    return dict(operation_id=row["source"], resource=next_version(row["source"]),
                version=row["image"], round=row["round"], dispatch=row["dispatch"],
                grant_key=row["grant_key"], plan_digest=digest(row["data"]))


class Slots:
    """Host-private consumption records. A missing ACK never releases a reservation."""

    def __init__(self, path):
        self.path = path
        require(not path.is_symlink(), "invalid slot ledger")
        if path.is_file():
            with closing(self.reader()) as db:
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='slots'").fetchone():
                    return
        with self.write() as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='slots'").fetchone():
                return
            db.execute(
                """CREATE TABLE slots(
                source TEXT PRIMARY KEY, grant_key TEXT NOT NULL, round INTEGER NOT NULL,
                image TEXT NOT NULL, data TEXT NOT NULL, state TEXT NOT NULL,
                dispatch TEXT UNIQUE, claimant TEXT UNIQUE, delivery TEXT UNIQUE, output TEXT,
                manifest TEXT, returned TEXT UNIQUE,
                UNIQUE(grant_key,round), UNIQUE(grant_key,image))"""
            )

            db.execute(CLAIM_TRIGGER)

    @contextmanager
    def write(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    @staticmethod
    def row(db, source):
        raw = db.execute("SELECT * FROM slots WHERE source=?", (source,)).fetchone()
        return dict(dict(raw), data=json.loads(raw["data"])) if raw else None

    def reader(self):
        db = sqlite3.connect(self.path.absolute().as_uri() + "?mode=ro", uri=True, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def get(self, source):
        with closing(self.reader()) as db:
            return self.row(db, source)

    def reserve(self, source, grant, limit, image, previous, data):
        with self.write() as db:
            existing = self.row(db, source)
            if existing:
                if existing["state"] == "intent":
                    # No sender passed the compare-and-set yet. A later Run may take
                    # over only the unfired reservation after the same live checks.
                    before = existing["data"]
                    same = {
                        k: v for k, v in before.items() if k not in ("run", "parent")
                    }
                    require(
                        same
                        == {k: v for k, v in data.items() if k not in ("run", "parent")}
                        and existing["grant_key"] == grant
                        and existing["image"] == image,
                        "changed reservation",
                    )
                    db.execute(
                        "UPDATE slots SET data=? WHERE source=? AND state='intent'",
                        (canonical(data), source),
                    )
                    return self.row(db, source)
                require(
                    (existing["grant_key"], existing["image"], existing["data"])
                    == (grant, image, data),
                    "source already bound; reconcile original",
                )
                return existing
            last = db.execute(
                "SELECT * FROM slots WHERE grant_key=? ORDER BY round DESC LIMIT 1",
                (grant,),
            ).fetchone()
            number = last["round"] + 1 if last else 1
            require(type(limit) is int and number <= limit, "quota exhausted")
            if last:
                require(
                    last["source"] == previous
                    and last["state"] == "delivered"
                    and last["output"] == image,
                    "not the previous delivered candidate",
                )
            else:
                require(previous is None, "missing prior claim")
            require(
                not db.execute(
                    "SELECT 1 FROM slots WHERE image=? AND grant_key=?", (image, grant)
                ).fetchone(),
                "original already consumed",
            )
            db.execute(
                "INSERT INTO slots(source,grant_key,round,image,data,state) VALUES(?,?,?,?,?,'intent')",
                (source, grant, number, image, canonical(data)),
            )
            return dict(self.row(db, source), state="new")

    def sending(self, source, data):
        with self.write() as db:
            return (
                db.execute(
                    "UPDATE slots SET state='sending' WHERE source=? AND state='intent' AND data=?",
                    (source, canonical(data)),
                ).rowcount
                == 1
            )

    def posted(self, source, comment):
        with self.write() as db:
            row = self.row(db, source)
            require(
                row and row["state"] != "intent" and row["dispatch"] in (None, comment),
                "dispatch conflict",
            )
            db.execute(
                "UPDATE slots SET dispatch=?,state='posted' WHERE source=? AND state='sending'",
                (comment, source),
            )

    def protect(self, subject, effect):
        return guarded_claim(subject, effect)

    def claim(self, source, comment, run):
        with self.write() as db:
            row = self.row(db, source)
            require(row and row["dispatch"] == comment and comment, "foreign trigger")
            if row["state"] != "posted":
                return False
            trigger = db.execute(
                "SELECT sql FROM sqlite_master WHERE type='trigger' AND name='fanren_cover_guard_v1'"
            ).fetchone()
            require(trigger and trigger[0] == CLAIM_TRIGGER, "cover guard interlock missing or changed")
            require(row["data"].get("plan", {}).get("method") == "layout",
                    "cover.produce writer not enforced")
            require(run and not row["claimant"], "invalid claimant")
            subject = claim_subject(row)

            def commit_claim():
                db.create_function(
                    "fanren_cover_permit", 3,
                    lambda src, parent, who: int((src, parent, who) == (source, comment, run)),
                )
                cursor = db.execute(
                    "UPDATE slots SET claimant=?,state='claimed' "
                    "WHERE source=? AND state='posted' AND claimant IS NULL AND dispatch=?",
                    (run, source, comment),
                )
                require(cursor.rowcount == 1, "claim conflict")
                db.commit()
                return True

            return self.protect(subject, commit_claim)

    def finish(self, source, run, delivery, files):
        image = files["original"]["sha256"]
        with self.write() as db:
            row = self.row(db, source)
            require(
                row
                and row["claimant"] == run
                and row["state"] in ("claimed", "delivered")
                and row["image"] != image,
                "wrong claimant or unchanged image",
            )
            if row["state"] == "delivered":
                require(
                    (row["delivery"], row["manifest"]) == (delivery, canonical(files)),
                    "conflicting delivery",
                )
                return
            db.execute(
                "UPDATE slots SET delivery=?,output=?,manifest=?,state='delivered' WHERE source=?",
                (delivery, image, canonical(files), source),
            )

    def returned(self, source, comment):
        with self.write() as db:
            row = self.row(db, source)
            require(
                row
                and row["state"] == "delivered"
                and row["returned"] in (None, comment),
                "return conflict",
            )
            db.execute("UPDATE slots SET returned=? WHERE source=?", (comment, source))


SCENE = "cover.internal_review"
MARK = "FANREN-COVER/1 "
METHODS = {
    "layout": "仅本地排字、图层与构图调整，禁止调用出图模型",
    "imagegen": "沿原设计师内置 ImageGen 每轮至多生成一张，禁止额外付费接口",
}
PREFIX = "仅限同一集封面内部返修，禁止覆盖已采用资产、嵌图或发布。"


def proposal_text(plan):
    require(
        type(plan["limit"]) is int and plan["limit"] > 0,
        "positive round budget required",
    )
    require(
        plan["method"] in METHODS and plan["channel"] in ("native", "g8"),
        "invalid method or channel",
    )
    require(
        all(
            isinstance(plan[k], str)
            and 0 < len(plan[k]) <= 200
            and plan[k].isprintable()
            for k in ("unit", "version")
        ),
        "bad cover labels",
    )
    action = (
        "由批准人直接回复本条「同意」。停新或撤回请直接回复本条「撤回」。"
        if plan["channel"] == "native"
        else "仅接受原 G8 核证，原卡直接回复「撤回」可停新。"
    )
    return (
        f"{PREFIX} 单元 {plan['unit']}，从 {plan['version']} 起，仅在原独审确认未达标时按"
        f"原简报 {plan['brief']} 修复未达标项。共最多 {plan['limit']} 轮，每轮只交一个新版本。"
        f"{METHODS[plan['method']]}。{action}\n{MARK}{canonical(plan)}"
    )


def request(policy, row, plan):
    return {
        "project_id": policy["project"],
        "request_id": "cover-" + digest(plan),
        "issue_ref": policy["issue_base"]
        + "/"
        + plan["issue"]
        + "#comment-"
        + row["id"],
        "scope": proposal_text(plan),
    }


def review(site, prep, source, thread, observation, policy, read):
    from assets import validate_assets

    version = site.target_version
    require(
        (
            site.scene,
            site.sample_kind,
            site.workspace_id,
            site.project_id,
            site.owner_ref,
            site.origin.instance_id,
        )
        == (
            SCENE,
            "natural",
            policy["workspace"],
            policy["project"],
            "agent:" + policy["lead"],
            policy["instance"],
        ),
        "outside current natural cover project",
    )
    require(
        instant(site.observed_at) > instant(policy["enabled_at"])
        and instant(thread.comments[prep["comment_id"]]["created_at"])
        > instant(policy["enabled_at"]),
        "historical unit",
    )
    producer, reviewer = prep["producer_id"], prep["reviewer_id"]
    require(
        producer == policy["designer"]
        and reviewer in policy["reviewers"]
        and len({policy["lead"], producer, reviewer}) == 3,
        "incorrect production or independent review role",
    )
    require(
        (
            observation["registration_id"],
            observation["project_id"],
            observation["outcome"],
            observation["verification_registration_id"],
            observation["application_artifact_version"],
            observation["verification_artifact_version"],
        )
        == (source, site.project_id, "not_met", source, version, version),
        "no same-version failure",
    )
    before, _ = thread.receipt(prep["comment_id"], "prepare", policy["lead"])
    eid = observation["execution"]["event_id"]
    vid = observation["verification"]["event_id"]
    execution, _ = thread.receipt(eid, "execution", producer)
    verification, _ = thread.receipt(vid, "verification", reviewer)
    require(
        before["artifact_version"]
        == execution["artifact_version"]
        == verification["artifact_version"]
        == version
        and before["producer_id"] == producer
        and before["reviewer_id"] == reviewer
        and before["execution_started"] is False
        and verification["execution_comment_id"] == eid
        and verification["registration_id"] == source
        and verification["outcome"] == "not_met"
        and verification["registration_revision"]
        == observation["verification_registration_revision"]
        and observation["execution"]["evidence_ref"] == thread.reference(eid)
        and observation["verification"]["evidence_ref"] == thread.reference(vid)
        and verification["reason"].strip(),
        "inconsistent evidence",
    )
    for cid, record in thread.matching("verification", reviewer):
        if record.get("registration_id") == source and cid != vid:
            require(
                instant(thread.comments[cid]["created_at"])
                < instant(thread.comments[vid]["created_at"]),
                "newer unconfirmed review",
            )
    facts = site.facts
    require(
        facts.get("original_version") == facts.get("sample_version") == version
        and facts.get("sample_px") == 160
        and all(
            facts.get(k) is True
            for k in (
                "source_binding_verified",
                "same_source_verified",
                "independent_review_verified",
                "series_reference_verified",
            )
        ),
        "missing approved source, lineage, series or review",
    )
    asset = thread.comments[execution.get("asset_comment_id", eid)]
    require(
        immutable(asset)
        and thread.in_scope(asset)
        and asset["author_type"] == "agent"
        and asset["author_id"] == producer
        and instant(asset["created_at"]) <= instant(thread.comments[eid]["created_at"]),
        "invalid asset source",
    )
    files = validate_assets(asset, execution["cover_assets"], read)
    for item in files.values():
        key = "sha256:" + item["sha256"]
        require(
            key in execution["evidence_refs"] and key in verification["evidence_refs"],
            "unverified cover bytes",
        )
    return dict(
        source=source,
        version=version,
        unit=site.unit_id,
        issue=site.task_id,
        parent=site.origin.parent_comment_id,
        reviewer=reviewer,
        execution=eid,
        verification=vid,
        asset=asset["id"],
        assets=files,
        revision=observation["revision"],
        next_version=next_version(source),
    )


def bind(plan, context, previous):
    if plan["root"] == context["source"]:
        require(
            plan["version"] == context["version"]
            and plan["image"] == context["assets"]["original"]["sha256"],
            "original cover changed",
        )
        return None
    require(
        previous
        and previous["state"] == "delivered"
        and previous["data"]["plan"] == plan
        and previous["data"]["context"]["next_version"] == context["version"]
        and previous["delivery"] == context["asset"]
        and previous["manifest"] == canonical(context["assets"]),
        "candidate not delivered under this authorization",
    )
    return previous["source"]


def dispatch_text(policy, data, number):
    c, plan = data["context"], data["plan"]
    return (
        f"[@视觉设计师（mac-work Codex）](mention://agent/{policy['designer']}) "
        f"封面 {c['unit']} 同范围返修 {number}/{plan['limit']}。仅按原简报 {plan['brief']} 和"
        f"同版核验 {c['verification']} 修复，素材评论 {c['asset']}。{METHODS[plan['method']]}。"
        f"{PREFIX}\n先执行 {policy['entry']} claim {c['source']}，仅返回 granted 方可执行一次；"
        f"其他状态只核账。目标版本 {c['next_version']}。同一 Run 在本触发下用 /note 交高清、"
        "160px 带字和遮题 PNG（同一评论），保留分层源、实际工具及改动记录。"
        f"执行 {policy['entry']} finish {c['source']} --delivery 交件评论UUID --manifest 清单文件。"
        '清单按 original、titled、masked 分别写 {"id":"附件UUID","sha256":"小写摘要"}。'
        f"\nFANREN-COVER-JOB/1 {digest(data)}"
    )
