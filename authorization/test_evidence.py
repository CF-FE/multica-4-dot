import base64
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

path = Path(__file__).resolve().parent / "evidence/authority.py"
spec = importlib.util.spec_from_file_location("authority", path)
authority = importlib.util.module_from_spec(spec)
spec.loader.exec_module(authority)


def test_authority(tmp_path, monkeypatch):
    # Test key and psql capture stay in the fixture. No database connection.
    binary = shutil.which("openssl")
    if not binary or not subprocess.check_output([binary, "version"]).startswith(b"OpenSSL 3"):
        pytest.skip("put OpenSSL 3 on PATH for authority verification")
    (tmp_path / "openssl").symlink_to(binary)
    psql = tmp_path / "psql"
    psql.write_text('#!/bin/sh\n/bin/cat > "$0.sql"\necho stored\n')
    psql.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path))
    signer = Ed25519PrivateKey.generate()
    p = {k: str(uuid4()) for k in ("workspace", "project", "agent", "issue", "approver")}
    p.update(action="register", purpose="fixture", candidate="a"*64, policy="b"*64, level=3,
             independent=True, max_uses=2, valid_from="2026-01-01T00:00:00Z", valid_until="2027-01-01T00:00:00Z")
    answer = dict(channel="codex", question_id="q-1", reply_id="reply-1",
                  question_revision=1, reply_revision=1, respondent=p["approver"], meaning="explicit_grant",
                  question_sha256=hashlib.sha256("是否授权此范围内两次登记？".encode()).hexdigest(),
                  reply_sha256=hashlib.sha256("可以".encode()).hexdigest())
    base = dict(logical_id="fixture.1", source_id=str(uuid4()), payload=p, confirmation=answer)
    anchor = dict(base, public_key=base64.b64encode(signer.public_key().public_bytes_raw()).decode())
    registry = tmp_path / "issuers.json"
    registry.write_text("[]")
    doc = dict(base, state="active", revision=1)

    def signed(body):
        msg = b"authorization-guard/evidence/v1\n" + json.dumps(body, separators=(",", ":"), sort_keys=True).encode()
        return dict(body, signature=base64.b64encode(signer.sign(msg)).decode())

    def run(data):
        return authority.apply(json.dumps(data).encode(), registry)

    with pytest.raises(ValueError):
        run(signed(doc))
    registry.write_text(json.dumps([anchor]))
    for key, value in dict(logical_id="other", source_id=str(uuid4()), payload=dict(p, project=str(uuid4())),
                           state="yes", revision=True, approval="spoof").items():
        with pytest.raises(ValueError):
            run(signed(doc | {key: value}))
    for change in (dict(state="revoked"), dict(revision=2)):
        with pytest.raises(subprocess.CalledProcessError):
            run(signed(doc) | change)
    for change in (dict(meaning="ambiguous"), dict(respondent=str(uuid4())), dict(channel="dot"),
                   dict(reply_revision=2), dict(question_id="q-2"), dict(reply_sha256="f"*64)):
        with pytest.raises(ValueError):
            run(signed(doc | dict(confirmation=answer | change)))
    with pytest.raises(ValueError):
        run(signed({k: v for k, v in doc.items() if k != "confirmation"}))
    capture = tmp_path / "psql.sql"
    assert not capture.exists()
    for rev, state in enumerate(("active", "paused", "active", "revoked"), 1):
        original = signed(dict(doc, revision=rev, state=state))
        assert run(original) == "stored"
        assert hashlib.sha256(authority.message(original)).hexdigest() in capture.read_text()


@pytest.fixture
def scoped_key(tmp_path, monkeypatch):
    binary = shutil.which("openssl")
    if not binary or not subprocess.check_output([binary, "version"]).startswith(b"OpenSSL 3"):
        pytest.skip("put OpenSSL 3 on PATH for authority verification")
    (tmp_path / "openssl").symlink_to(binary)
    psql = tmp_path / "psql"
    psql.write_text('#!/bin/sh\n/bin/cat > "$0.sql"\necho stored\n')
    psql.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path))
    signer = Ed25519PrivateKey.generate()
    p = {k: str(uuid4()) for k in ("workspace", "project", "agent", "issue", "approver")}
    p.update(action="qualification.register", purpose="fixture", candidate="a"*64, policy="b"*64,
             level=2, independent=True, max_uses=2,
             valid_from="2026-01-01T00:00:00Z", valid_until="2026-01-02T00:00:00Z")
    anchor = {k: p[k] for k in authority.SCOPE}
    anchor.update(public_key=base64.b64encode(signer.public_key().public_bytes_raw()).decode(),
                  reviewer=str(uuid4()), max_uses=2, max_valid_seconds=86400)
    registry = tmp_path / "issuers.json"
    registry.write_text(json.dumps([anchor]))
    from datetime import datetime

    class FixtureClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 1, 1, 0, 0, 1, tzinfo=tz)

    monkeypatch.setattr(authority, "datetime", FixtureClock)

    def envelope(payload=None, text="可以", **changes):
        payload = p if payload is None else payload
        source = uuid4()
        question = "是否同意以下限定授权？\nAUTHZ-REQUEST/1 " + json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        answer = dict(channel="multica", question_id=str(uuid4()), reply_id=str(source),
                      question_revision=1, reply_revision=1, respondent=payload["approver"],
                      meaning="explicit_grant", question_sha256=hashlib.sha256(question.encode()).hexdigest(),
                      reply_sha256=hashlib.sha256(text.encode()).hexdigest())
        body = dict(logical_id="native_" + source.hex, source_id=str(source), payload=payload,
                    confirmation=answer, revision=1, state="active")
        return body | changes

    def sign(body):
        msg = authority.message(body)
        return body | {"signature": base64.b64encode(signer.sign(msg)).decode()}

    return p, anchor, registry, envelope, sign, tmp_path / "psql.sql"


def test_template_registers_different_native_replies_and_projects(scoped_key):
    p, anchor, registry, envelope, sign, capture = scoped_key
    assert authority.question(p).startswith("是否同意以下限定授权？\nAUTHZ-REQUEST/1 ")
    with pytest.raises(ValueError):
        authority.question(p | {"purpose": "中文"})
    for answer in ("可以", "同意", "批准"):
        doc = sign(envelope(p | {"project": str(uuid4()), "max_uses": 1}, text=answer))
        raw = json.dumps(doc).encode()
        assert authority.apply(raw, registry) == "stored"
        sql = capture.read_text()
        assert sql.startswith("SELECT guard_evidence.enroll_verified(")
        assert sql.endswith(f"'{anchor['reviewer']}'::uuid);")
        assert json.dumps(doc, sort_keys=True).encode().hex() in sql
        assert hashlib.sha256(authority.message(doc)).hexdigest() in sql
        assert "accept_verified" not in sql
    registry.write_text(json.dumps([anchor | {"project": p["project"]}]))
    assert authority.apply(json.dumps(sign(envelope())).encode(), registry) == "stored"


def test_template_fails_closed_before_psql(scoped_key):
    p, anchor, registry, envelope, sign, capture = scoped_key
    body = envelope()
    evidence = body["confirmation"]

    def reject(doc):
        with pytest.raises(ValueError):
            authority.apply(json.dumps(sign(doc)).encode(), registry)
        assert not capture.exists()

    for update in (dict(action="representative.register"), dict(policy="c"*64), dict(purpose="other"),
                   dict(level=3), dict(independent=False), dict(max_uses=3), dict(max_uses=True),
                   dict(agent=anchor["reviewer"]), dict(approver=str(uuid4())), dict(workspace=str(uuid4())),
                   dict(valid_until="2026-01-02T00:00:01Z"), dict(valid_from="2026-01-01T00:00:02Z"),
                   dict(valid_from="2025-12-31T00:00:00Z", valid_until="2026-01-01T00:00:01Z")):
        reject(envelope(p | update))
    for update in (dict(channel="codex"), dict(channel="dot"), dict(respondent=str(uuid4())),
                   dict(question_revision=2), dict(reply_revision=2), dict(reply_id=str(uuid4())),
                   dict(question_id="not-an-id"), dict(question_id=body["source_id"]),
                   dict(question_sha256="d"*64), dict(meaning="recommendation")):
        reject(body | {"confirmation": evidence | update})
    for answer in ("可以。", "同意\n", "批准 ", "采用 B", "不可以"):
        reject(envelope(text=answer))
    for update in (dict(logical_id="other"), dict(source_id=str(uuid4())), dict(state="paused"),
                   dict(state="revoked"), dict(payload=p | {"issue": str(uuid4())})):
        reject(body | update)
    for update in (dict(revision=2), dict(state="revoked", revision=2)):
        with pytest.raises(subprocess.CalledProcessError):
            authority.apply(json.dumps(sign(body) | update).encode(), registry)
    exact = {k: body[k] for k in authority.EXACT - {"public_key"}} | {"public_key": anchor["public_key"]}
    for entries in ([anchor, anchor], [anchor, anchor | {"project": p["project"]}], [exact, anchor],
                    [anchor | {"project": str(uuid4())}], [anchor | {"project": None}],
                    [anchor | {"reviewer": p["approver"]}], [anchor | {"reviewer": "not-an-id"}],
                    [anchor | {"max_valid_seconds": True}], [anchor | {"issue": p["issue"]}]):
        registry.write_text(json.dumps(entries))
        reject(body)


def test_template_expired_grant_can_still_be_stopped(scoped_key):
    p, anchor, registry, envelope, sign, capture = scoped_key
    body = envelope(p | {"valid_from": "2025-12-30T00:00:00Z", "valid_until": "2025-12-31T00:00:00Z"})
    for state in ("paused", "revoked"):
        raw = json.dumps(sign(body | dict(state=state, revision=2))).encode()
        assert authority.apply(raw, registry) == "stored"
        assert "guard_evidence.enroll_verified" in capture.read_text()


def test_native_pair_derives_unsigned_only(scoped_key):
    p, _, registry, envelope, sign, capture = scoped_key
    doc = envelope()
    q = dict(type="comment", issue_id=p["issue"], revision=1, id=doc["confirmation"]["question_id"],
             content=authority.question(p))
    a = dict(type="comment", issue_id=p["issue"], revision=1, id=doc["source_id"], content="可以",
             author_id=p["approver"], author_type="member", parent_id=q["id"])
    assert authority.derive(q, a) == doc
    with pytest.raises(ValueError):
        authority.apply(json.dumps(doc).encode(), registry)
    for change in (dict(content="采用 B"), dict(parent_id=None), dict(author_type="agent"),
                   dict(author_id=str(uuid4())), dict(deleted_at="now"), dict(revision=2)):
        with pytest.raises(ValueError):
            authority.derive(q, a | change)
    assert not capture.exists()
