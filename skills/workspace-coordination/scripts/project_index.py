"""Filter an authorized issue/manifest in memory. No file access, retrieval or grants."""
import argparse
import json
import re
import sys
from uuid import UUID

LIMIT = 8 << 20


def check(ok):
    if not ok:
        raise ValueError("invalid or incomplete index")


def uid(value):
    check(isinstance(value, str) and str(UUID(value)) == value and UUID(value).int)
    return value


def unique(pairs):
    result = dict(pairs)
    check(len(pairs) == len(result))
    return result


def project_index(doc, project, workspace, issue, *, sha256=None, size=None):
    """Accept one Issue or its children. A matching index never proves the bytes are readable."""
    uid(project), uid(workspace), uid(issue)
    if sha256 is not None:
        check(isinstance(sha256, str) and re.fullmatch("[0-9a-f]{64}", sha256))
        check(size is None or type(size) is int and size > 0)
        check(doc["workspace_id"] == workspace and doc["project_id"] == project and doc["id"] == issue)
        check(not doc.get("archived_at") and isinstance(doc["attachments"], list))
        seen, pins, leads, unknown = set(), [], [], 0
        for a in doc["attachments"]:
            ident = uid(a["id"])
            check(ident not in seen and a["workspace_id"] == workspace and a["issue_id"] == issue)
            seen.add(ident)
            length, pin = a.get("size_bytes"), a.get("sha256")
            check(length is None or type(length) is int and length >= 0)
            if pin is not None:
                check(isinstance(pin, str) and re.fullmatch("[0-9a-f]{64}", pin))
                if pin == sha256:
                    check(None in (length, size) or length == size)
                    pins.append(ident)
            elif size is None or length is None:
                unknown += 1
            elif length == size:
                leads.append(ident)
        return dict(issue=issue, checked=len(seen), digest_hints=pins, size_hints=leads,
                    insufficient_metadata=unknown, bytes_verified=False)
    check(size is None and isinstance(doc["unstaged"], list) and isinstance(doc["stages"], list))
    rows = list(doc["unstaged"])
    for stage in doc["stages"]:
        check(isinstance(stage["issues"], list))
        rows.extend(stage["issues"])
    check(type(doc["total"]) is int and len(rows) == doc["total"])
    children = {}
    for row in rows:
        ident = uid(row["id"])
        check(ident != issue and ident not in children and row["parent_issue_id"] == issue
              and row["workspace_id"] == workspace and row["project_id"] == project)
        check(row["status"] in ("backlog","todo","in_progress","in_review","done","cancelled","canceled","blocked"))
        children[ident] = row["status"]
    return dict(parent=issue, children=children)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("mode", choices=("copies", "children"))
    for key in ("workspace", "project", "issue"):
        parser.add_argument(key)
    parser.add_argument("--sha256")
    parser.add_argument("--size", type=int)
    args = parser.parse_args()
    try:
        check((args.mode == "copies") == (args.sha256 is not None))
        raw = sys.stdin.buffer.read(LIMIT + 1)
        check(len(raw) <= LIMIT)
        result = project_index(json.loads(raw, object_pairs_hook=unique), args.project,
                               args.workspace, args.issue, sha256=args.sha256, size=args.size)
        output = json.dumps(result, separators=(",", ":"))
        check(len(output) <= 2400)
    except (KeyError, TypeError, ValueError, RecursionError, AttributeError, OSError):
        sys.exit("STOP: verify scope, fields and size; no partial output")
    print(output)


if __name__ == "__main__":
    main()
