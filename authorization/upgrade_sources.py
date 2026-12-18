"""Emit a transactional source-binding upgrade without replaying enrollment or static triggers."""
from pathlib import Path

root = Path(__file__).resolve().parent


def sql():
    install = (root / "install.sql").read_text()
    source = (root / "sources.sql").read_text()
    native = (root / "native_sources.sql").read_text()
    assert native.rstrip().endswith("COMMIT;")
    history = install[install.index("CREATE TABLE IF NOT EXISTS release_guard.reply_edit"):install.index("CREATE FUNCTION release_guard.trigger_identity")].replace("CREATE FUNCTION release_guard.capture", "CREATE OR REPLACE FUNCTION release_guard.capture")
    yield native.rstrip().removesuffix("COMMIT;").replace("BEGIN;", "BEGIN;\n" + "SET LOCAL ROLE release_guard_owner;\n" + history + "RESET ROLE;\n" + (root / "native_answer.sql").read_text(), 1)
    yield """LOCK TABLE release_guard.origin,release_guard.ticket IN SHARE ROW EXCLUSIVE MODE;
    DO $guard$
    BEGIN
      IF EXISTS(SELECT FROM release_guard.ticket WHERE used_at IS NULL AND expires_at>clock_timestamp())
      THEN RAISE EXCEPTION 'pending tickets'; END IF;
    END $guard$;"""
    for text, name in [(source,"proof"), (install,"snapshot"), (install,"bind")]:
        first = text.index("CREATE FUNCTION release_guard." + name + "(")
        last = text.index("END $$;", first) + len("END $$;")
        yield text[first:last].replace("CREATE FUNCTION","CREATE OR REPLACE FUNCTION",1)
    yield (root / "reply_stop.sql").read_text().strip().removeprefix("BEGIN;").removesuffix("COMMIT;")
    # Only refresh installed functions. Never replay the read API ACL seed.
    for filename, name, signature in (("read_api.sql","read_flags","text,uuid"),
                                       ("reference.sql","reference","text,uuid")):
        data = (root / filename).read_text()
        begin = data.index(f"CREATE OR REPLACE FUNCTION release_guard.{name}(")
        body = data[begin:data.index("$$;",begin)+3]
        yield f"""DO $refresh$
        BEGIN
          IF to_regprocedure('release_guard.{name}({signature})') IS NOT NULL THEN
            EXECUTE $body${body}$body$;
          END IF;
        END $refresh$;"""
    yield "COMMIT;"


if __name__ == "__main__":
    print("\n".join(sql()))
