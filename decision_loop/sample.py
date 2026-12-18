"""Use only the installed, signed internal selection writer. No draft, CLI or actor inputs."""
from importlib import import_module
from pathlib import Path
import re
import sys
from uuid import UUID

ROOT = Path.home()/".config/decision-service/fanren-cover"


def _load(revision):
    from . import production_manifest as manifest
    base = ROOT/"production"
    if (ROOT != manifest.ROOT or base.resolve() != base or (base/"active").is_symlink()
            or (base/"active").read_text().strip() != revision):
        raise ValueError("inactive production release")
    release = base/revision
    names = (*manifest.FILES, *("fanren-audio/pace/"+n for n in manifest.PACE_FILES))
    if manifest.release_id((n, manifest.read(release/n)) for n in names) != revision:
        raise ValueError("release drift")
    old = list(sys.path)
    try:
        sys.path[:0] = [str(release/"fanren-audio"), str(release)]
        writer = import_module("role_adopt")
        if Path(writer.__file__).resolve() != release/"fanren-audio/role_adopt.py":
            raise ValueError("wrong selection writer")
        return writer, release
    finally:
        sys.path[:] = old


class Selection:
    def __init__(self, inputs, execution, guard):
        if (set(inputs) != {"issue","release","owner_comment"}
                or not re.fullmatch("[a-f0-9]{64}", inputs["release"])
                or any(str(UUID(x)) != x for x in (inputs["issue"], inputs["owner_comment"], execution))):
            raise ValueError("wrong frozen selection")
        self.issue = inputs["issue"]
        self.owner_comment = inputs["owner_comment"]
        self.execution = execution
        self.guard = guard
        self.writer, self.release = _load(inputs["release"])
        self.subject = None

    def verify(self, config, proof):
        if proof["owner_comment"] != self.owner_comment or proof["issue_id"] != self.issue:
            raise ValueError("wrong signed selection")
        self.subject = dict(resource=self.issue, issue_id=self.issue, operation_id=self.owner_comment,
                            version=self.writer.digest(self.writer.encode(proof)),
                            receipt_sha256=proof["receipt_sha256"])
        if self.guard.operation("sample.adopt", self.subject, config["project_id"]) != self.execution:
            raise ValueError("wrong sample execution")

    def delegate(self, action, subject, nonce, commit):
        if action != "sample.adopt" or not self.subject or subject != self.subject:
            raise ValueError("challenge target changed")
        return self.guard.run_delegated(action, subject, nonce, commit)

    def read(self, mode):
        row = self.writer.main(ROOT, self.release, mode, self.issue, continuation=self)
        if not self.subject or row["receipt"] != self.owner_comment or row["issue_id"] != self.issue:
            raise ValueError("selection mismatch")
        if mode == "adopt-preview" and row["status"] == "preview":
            return None
        if (row["status"] not in ("applied","already_applied") or row["internal_only"] is not True
                or not re.fullmatch("[a-f0-9]{64}", row["index_sha256"])):
            raise ValueError("selection unresolved")
        return row["index_sha256"]


def execute(inputs, execution, guard):
    return Selection(inputs, execution, guard).read("adopt-role")


def reconcile(inputs, execution, guard):
    return Selection(inputs, execution, guard).read("adopt-preview")
