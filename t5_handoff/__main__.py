"""Run one T5 sweep using a host-provided set of authenticated connections."""

import argparse
import asyncio
import fcntl
from importlib import import_module
import os
from pathlib import Path
import sqlite3
import sys

from decision_service.dot_poll import PollError
from decision_service.storage import canonical

from .worker import scan_once


async def run(args):
    module, name = args.factory.split(":")
    factory = getattr(import_module(module), name)
    async with factory(args.state) as connections:
        return await scan_once(args.state, stop_new=args.stop_new, **connections)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=Path, help="Persistent private Dot SQLite file")
    parser.add_argument("--factory", default="t5_handoff.host:connect", help="Trusted host async context factory, module:name")
    parser.add_argument("--stop-new", action="store_true", help="Reconcile previous deliveries only")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        args.state.parent.mkdir(parents=True, exist_ok=True)
        with args.state.with_name(args.state.name + ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            report = asyncio.run(run(args))
    except (PollError, OSError, sqlite3.Error, ValueError, ImportError, AttributeError, KeyError,
            TypeError, RuntimeError, ExceptionGroup) as exc:
        reason = exc.code if isinstance(exc, PollError) else type(exc).__name__
        print(canonical({"status": "interrupted", "reason": reason}), file=sys.stderr)
        return 1
    print(canonical(report))
    return int(bool(report["scan_error"]) or any(j["phase"] == "pending" for j in report["jobs"]))


if __name__ == "__main__":
    sys.exit(main())
