"""Read the active Task Mailbox store through the existing service account."""

import argparse
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import sqlite3
import sys

from mailbox_store import Store, _identifier


@contextmanager
def read_transaction():
    backend = os.environ.get("TASK_MAILBOX_STORAGE_ENGINE", "sqlite")
    if backend == "postgresql":
        from platform_service.database import LegacyConnection, configured_engine

        engine = configured_engine(service_timeouts=True)
        try:
            with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
                with connection.begin():
                    connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                    yield LegacyConnection(connection)
        finally:
            engine.dispose()
    elif backend == "sqlite":
        database = Path(os.environ["TASK_MAILBOX_DATA_DIR"]) / "mailbox.sqlite3"
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only=ON")
            connection.execute("BEGIN")
            yield connection
    else:
        raise ValueError("unknown Task Mailbox storage engine")


class _EventReader(Store):
    def __init__(self):
        # The regular Store constructor initializes the schema.
        pass

    def _transaction(self):
        return read_transaction()


def read_mailbox(job_id):
    """Return the original job and each result version in one consistent snapshot."""
    _identifier(job_id, "job_id")
    with read_transaction() as connection:
        job = Store._job(connection, job_id)
        if job["payload"]["recipient"] != "cloud-dot":
            raise KeyError(job_id)
        results = [
            Store._result(connection, job_id, version)
            for version in range(1, job["latest_result_version"] + 1)
        ]
    return {"job": job, "results": results}


def list_events(cursor=0, recipient="cloud-dot", limit=50):
    """Read the original cursor envelope for the specified inbox."""
    if recipient != "cloud-dot":
        raise ValueError("the T5 reader is scoped to cloud-dot")
    return _EventReader().list_events(cursor=cursor, limit=limit, recipient=recipient)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    job = commands.add_parser("job")
    job.add_argument("job_id")
    events = commands.add_parser("events")
    events.add_argument("cursor", type=int)
    events.add_argument("--limit", type=int, default=50)
    args = parser.parse_args(argv)
    try:
        if args.command == "job":
            value = read_mailbox(args.job_id)
        else:
            value = list_events(args.cursor, limit=args.limit)
    except Exception as error:
        print(f"Task Mailbox read failed ({type(error).__name__})", file=sys.stderr)
        return 1
    print(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
