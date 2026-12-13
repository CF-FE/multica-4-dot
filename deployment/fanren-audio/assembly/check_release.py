"""Run authorization negative cases against the unpacked, verified Mac bundle, off-line."""
from hashlib import sha256
import importlib.util
from pathlib import Path
import sys
from uuid import uuid4


def check(directory):
    if sha256((directory / "assembly.py").read_bytes()).hexdigest() != (
            "bc43d1d6436dbbfb5d49c7ba6825ca054b4c23585a295b260405f72412ec1e3e"):
        raise RuntimeError("wrong reader version")
    spec = importlib.util.spec_from_file_location("reader", directory / "assembly.py")
    reader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reader)
    auth = reader.load_authority()
    comment, run, parent = (str(uuid4()) for _ in range(3))
    line = auth.marker(run)
    wire = dict(id=comment, issue_id=auth.ISSUE, author_type="agent", author_id=auth.base.OWNER,
                source_task_id=run, revision=1, parent_id=parent, transfer=auth.TRANSFER, content=line)
    active = dict(id=run, issue_id=auth.ISSUE, agent_id=auth.base.OWNER, status="running")
    auth.authorize(wire, active, comment, run, line)
    changes = [dict(transfer="other"), dict(revision=2), dict(author_id=str(uuid4())),
               dict(issue_id=str(uuid4())), dict(content=line + "!"), dict(source_task_id=str(uuid4())),
               dict(parent_id=None)]
    tests = [(dict(wire, **change), active) for change in changes]
    tests.extend((wire, dict(active, status=s)) for s in ("completed", "queued", "failed", "cancelled"))
    for note, state in tests:
        try:
            auth.authorize(note, state, comment, run, line)
        except RuntimeError:
            continue
        raise AssertionError("unexpected authorization")
    print(f"{len(tests)} invalid authorizations rejected")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
