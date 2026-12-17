"""P023 qualification registration only. Never records audio or publishes media."""
import argparse
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
if (Path(__file__).resolve().parents[3]/"authorization").is_dir():
    sys.path.append(str(Path(__file__).resolve().parents[3]/"authorization"))
import guard_writer as client
import p023_representative_policy as p


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    for name in ("inspect", "register", "receipt"):
        modes.add_argument("--" + name, action="store_true")
    parser.add_argument("--execution")
    parser.add_argument("--ab", type=Path)
    keys = ("review", "adoption", "clearance")
    for key in keys:
        parser.add_argument("--" + key, nargs=3, metavar=("UUID", "REV", "BODY_SHA256"))
    args = parser.parse_args()
    try:
        actor, token, grants = client.resolve("representative.register")
        cfg, = grants
        p.require((actor["agent"],actor["project"],actor["workspace"],actor["issue"]) ==
                  (p.OWNER,p.PROJECT,p.WORKSPACE,p.ISSUE) and cfg["candidate"] == p.BINDING["candidate_sha256"],
                  "incorrect business scope")
        req = dict(task=actor["task"], scope=cfg["id"], mode="inspect")
        if not args.inspect:
            p.require(p.uuid(args.execution), "stable execution UUID required")
            req.update(execution=args.execution, mode="receipt")
        if args.register:
            p.verify_ab_bundle(args.ab.read_bytes())
            req.update(mode="prepare", references={}, ticket=None, version=None)
            for key in keys:
                cid, revision, sha = getattr(args, key)
                p.require(revision.isascii() and revision.isdigit(), "bad revision")
                req["references"][key] = dict(id=cid, revision=int(revision), sha=sha)
            ok, prepared = client.invoke(req, cfg, token)
            if not ok:
                print(
                    p.encode({k: v for k, v in prepared.items() if k != "ticket"}).decode(),
                    file=sys.stderr,
                )
                return 2
            # The fixed writer cannot run on a cached answer or a caller-supplied permit.
            p.verify_ab_bundle(args.ab.read_bytes())
            req.update(mode="consume", ticket=prepared["ticket"], version=prepared["version"])
        ok, result = client.invoke(req, cfg, token)
        result.pop("ticket", None)
        print(p.encode(result).decode().strip(), file=sys.stdout if ok else sys.stderr)
        return 0 if ok else 2
    except Exception as exc:
        if args.receipt:
            print(p.encode(dict(status="not_readable" if isinstance(exc, PermissionError) else "unknown",
                                reason=type(exc).__name__)).decode().strip(), file=sys.stderr)
        else:
            print("Authorization blocked:", type(exc).__name__, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
