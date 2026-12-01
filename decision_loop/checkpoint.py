"""Persist an intent before sending it. Replay within the original role and Issue."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from uuid import uuid4


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def label(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")
    return value


class Checkpoint:
    def __init__(self, path, *, workspace_id, project_id, issue_id, checkpoint_id, caller_scope):
        self.workspace_id = label(workspace_id, "workspace_id")
        self.project_id = label(project_id, "project_id")
        self.issue_id = label(issue_id, "issue_id")
        self.checkpoint_id = label(checkpoint_id, "checkpoint_id")
        self.caller_scope = label(caller_scope, "caller_scope")
        self._namespace = canonical([workspace_id, project_id, issue_id, checkpoint_id, caller_scope])
        self._path = Path(path)
        if not self._path.is_absolute():
            raise ValueError("use an absolute state path in the operator's persistent directory")
        with closing(self._connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS decision_loop_intents (
                scope TEXT NOT NULL, kind TEXT NOT NULL, intent TEXT NOT NULL,
                operation_id TEXT NOT NULL UNIQUE, payload TEXT NOT NULL, result TEXT,
                claimed INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (scope, kind, intent))""")

            db.execute("""CREATE TABLE IF NOT EXISTS decision_loop_case_writers (
                bank TEXT NOT NULL, document TEXT NOT NULL, operation_id TEXT NOT NULL,
                PRIMARY KEY (bank, document))""")

    def reserve_document(self, bank, document, operation_id):
        # The same document can be maintained from two different Issues. Hold the
        # right to write across processes AND asynchronous retain acknowledgements.
        with closing(self._connect()) as db, db:
            db.execute("""INSERT INTO decision_loop_case_writers VALUES (?,?,?)
                ON CONFLICT(bank,document) DO NOTHING""", (bank, document, operation_id))
            return db.execute("SELECT operation_id FROM decision_loop_case_writers WHERE bank=? AND document=?",
                              (bank, document)).fetchone()[0]

    def release_document(self, bank, document, operation_id):
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM decision_loop_case_writers WHERE bank=? AND document=? AND operation_id=?",
                       (bank, document, operation_id))

    def _connect(self):
        return sqlite3.connect(self._path, timeout=10)

    def _key(self, kind, intent_key):
        return self._namespace, label(kind, "kind"), label(intent_key, "intent_key")

    def freeze(self, kind, intent_key, payload):
        """Same logical intent gets one UUID across workers and resumed Runs."""
        key = self._key(kind, intent_key)
        frozen = canonical(payload)
        with closing(self._connect()) as db, db:
            db.execute("""INSERT INTO decision_loop_intents
                (scope,kind,intent,operation_id,payload) VALUES (?,?,?,?,?)
                ON CONFLICT(scope,kind,intent) DO NOTHING""", (*key, str(uuid4()), frozen))
            op, saved = db.execute("""SELECT operation_id,payload FROM decision_loop_intents
                WHERE scope=? AND kind=? AND intent=?""", key).fetchone()
            if saved != frozen:
                raise ValueError("intent already frozen with different input; reconcile the original")
            return op, json.loads(saved)

    def claim(self, kind, intent_key):
        """One first sender wins. A previous claim means reconcile its original UUID."""
        key = self._key(kind, intent_key)
        with closing(self._connect()) as db, db:
            updated = db.execute("""UPDATE decision_loop_intents SET claimed=1
                WHERE scope=? AND kind=? AND intent=? AND claimed=0""", key)
            if updated.rowcount:
                return True
            if not db.execute("""SELECT 1 FROM decision_loop_intents
                    WHERE scope=? AND kind=? AND intent=?""", key).fetchone():
                raise ValueError("unknown intent; freeze before claiming")
            return False

    def claim_decision(self, question_key, *, rejected_receipt=None):
        """Reserve a first submission or replace one exact, confirmed rejection."""
        key = self._key("decision", question_key)
        prior = None if rejected_receipt is None else canonical(rejected_receipt)
        with closing(self._connect()) as db, db:
            updated = db.execute("""UPDATE decision_loop_intents SET claimed=1, result=NULL
                WHERE scope=? AND kind=? AND intent=? AND claimed=? AND result IS ?
                AND NOT EXISTS (
                    SELECT 1 FROM decision_loop_intents AS route
                    WHERE route.scope=decision_loop_intents.scope
                    AND route.kind='decision-loop-application-v1'
                    AND route.intent=decision_loop_intents.intent
                )""", (*key, int(rejected_receipt is not None), prior))
            return updated.rowcount == 1

    def save(self, kind, intent_key, result):
        """Record a readback. External receipts, not this cached result, prove business state."""
        with closing(self._connect()) as db, db:
            updated = db.execute("""UPDATE decision_loop_intents SET result=?
                WHERE scope=? AND kind=? AND intent=?""", (canonical(result), *self._key(kind, intent_key)))
            if updated.rowcount != 1:
                raise ValueError("unknown intent; freeze before sending")

    def load(self, kind, intent_key):
        with closing(self._connect()) as db:
            row = db.execute("""SELECT result FROM decision_loop_intents
                WHERE scope=? AND kind=? AND intent=?""", self._key(kind, intent_key)).fetchone()
            return json.loads(row[0]) if row and row[0] is not None else None

    def save_feedback_attempt(self, intent_key, result):
        """Preserve confirmed receipts and superseded revisions across late attempts."""
        key = self._key("decision-feedback", intent_key)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT result FROM decision_loop_intents
                WHERE scope=? AND kind=? AND intent=?""", key).fetchone()
            if row is None:
                raise ValueError("unknown feedback revision; freeze before sending")
            previous = json.loads(row[0]) if row[0] is not None else None
            if previous is not None and (
                previous["status"] == "confirmed"
                or (previous["status"] == "superseded" and result["status"] != "confirmed")
            ):
                return previous
            db.execute("""UPDATE decision_loop_intents SET result=?
                WHERE scope=? AND kind=? AND intent=?""", (canonical(result), *key))
        return result

    def entry(self, kind, intent_key):
        """Read a frozen binding, native operation ID, and send claim."""
        with closing(self._connect()) as db:
            row = db.execute("""SELECT operation_id,payload,result,claimed FROM decision_loop_intents
                WHERE scope=? AND kind=? AND intent=?""", self._key(kind, intent_key)).fetchone()
            if row is None:
                return None
            return {"key": intent_key, "operation_id": row[0], "input": json.loads(row[1]),
                    "receipt": json.loads(row[2]) if row[2] is not None else None,
                    "claimed": bool(row[3])}

    def entries(self, kind):
        """Read frozen inputs and latest receipts for this checkpoint only."""
        with closing(self._connect()) as db:
            rows = db.execute("""SELECT intent,operation_id,payload,result FROM decision_loop_intents
                WHERE scope=? AND kind=? ORDER BY rowid""", (self._namespace, label(kind, "kind")))
            return [{"key": k, "operation_id": op, "input": json.loads(p),
                     "receipt": json.loads(r) if r is not None else None} for k, op, p, r in rows]
