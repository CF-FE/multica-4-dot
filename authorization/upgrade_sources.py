"""Emit a transactional source-binding upgrade without replaying enrollment or static triggers."""
from pathlib import Path

root = Path(__file__).resolve().parent


def sql():
    install = (root / "install.sql").read_text()
    source = (root / "sources.sql").read_text()
    native = (root / "native_sources.sql").read_text()
    assert native.rstrip().endswith("COMMIT;")
    yield native.rstrip().removesuffix("COMMIT;").replace("BEGIN;", "BEGIN;\n" + (root / "native_answer.sql").read_text(), 1)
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
    yield "COMMIT;"


if __name__ == "__main__":
    print("\n".join(sql()))
