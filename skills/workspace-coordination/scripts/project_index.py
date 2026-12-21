"""Filter an authorized issue/manifest in memory. No file access, retrieval or grants."""
import argparse
import hashlib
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


def supply(raw, workspace, project, issue, index_sha256, target, seen):
    """Locate one digest in an independently pinned export. Never attest availability."""
    check(hashlib.sha256(raw).hexdigest() == index_sha256)
    for pin in [target, *seen]:
        check(isinstance(pin, str) and re.fullmatch("[0-9a-f]{64}", pin))
    doc = json.loads(raw, object_pairs_hook=unique)
    check(isinstance(doc, dict) and set(doc) == {
        "workspace_id", "project_id", "issue_id", "source_id", "version",
        "holder_id", "return_comment_id", "members"})
    for key, expected in (("workspace_id", workspace), ("project_id", project), ("issue_id", issue)):
        check(doc[key] == uid(expected))
    uid(doc["holder_id"])
    uid(doc["return_comment_id"])

    def opaque(value):
        check(isinstance(value, str) and re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}", value)
              and value.lower() not in ("unknown", "none", "null", "pending", "tbd"))
        return value

    source = opaque(doc["source_id"])
    opaque(doc["version"])
    check(isinstance(doc["members"], list) and doc["members"])
    inventory, matches = {}, []
    for i, row in enumerate(doc["members"], 1):
        check(isinstance(row, dict) and set(row) == {"id", "sha256"})
        key, pin = opaque(row["id"]), row["sha256"]
        check(key not in inventory and isinstance(pin, str) and re.fullmatch("[0-9a-f]{64}", pin))
        inventory[key] = pin
        if pin == target:
            matches.append(i)
    # New wrappers, holder changes and reordering alone do not prove new material.
    canonical = json.dumps([source, inventory], sort_keys=True, separators=(",", ":"))
    fingerprint = hashlib.sha256(canonical.encode()).hexdigest()
    check(index_sha256 not in seen and fingerprint not in seen)
    return dict(issue=issue, index_sha256=index_sha256, inventory_sha256=fingerprint,
                target_sha256=target, compared_pins=len(set(seen)), checked=len(inventory),
                hint_rows=matches, ambiguous=len(matches)>1, bytes_verified=False,
                rights_verified=False, return_verified=False, recovered=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("mode", choices=("copies", "children", "supply"))
    for key in ("workspace", "project", "issue"):
        parser.add_argument(key)
    parser.add_argument("--sha256")
    parser.add_argument("--size", type=int)
    parser.add_argument("--index-sha256")
    parser.add_argument("--seen", action="append", default=[])
    args = parser.parse_args()
    try:
        check((args.mode != "children") == (args.sha256 is not None))
        raw = sys.stdin.buffer.read(LIMIT + 1)
        check(len(raw) <= LIMIT)
        if args.mode == "supply":
            check(args.size is None)
            result = supply(raw, args.workspace, args.project, args.issue,
                            args.index_sha256, args.sha256, args.seen)
        else:
            check(args.index_sha256 is None and not args.seen)
            result = project_index(json.loads(raw, object_pairs_hook=unique), args.project,
                                   args.workspace, args.issue, sha256=args.sha256, size=args.size)
        output = json.dumps(result, separators=(",", ":"))
        check(len(output) <= 2400)
    except (KeyError, TypeError, ValueError, RecursionError, AttributeError, OSError):
        sys.exit("STOP: verify scope, fields, digest, prior coverage and size; no partial output")
    print(output)


if __name__ == "__main__":
    main()
