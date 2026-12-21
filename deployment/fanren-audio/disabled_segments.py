"""Offline only. Synthetic authority objects and an owned temporary DB. Never part of a release."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import first_cast
import first_compile
import first_quota as quota
import managed_voice
from first_episode import canonical, compile_turns, digest, require
from role_source import source_slot


def pin(value):
    return digest(canonical(value))


def project(spec, inputs, turn, contract, context):
    require(spec["enabled"] is False and "P"+turn not in spec["pilot_turns"], "not a disabled non-pilot")
    rows, _ = compile_turns(spec, inputs)
    row = rows[turn]
    text = row["spoken_text"]
    parent = source_slot(turn, row, 0, len(text))
    require(row["speaker"] == contract["speaker"] and contract["preset"] == "base_fixed_reference",
            "wrong role or model")
    units = sum("\u4e00" <= ch <= "\u9fff" for ch in text)
    full = first_compile.budget(contract, row, units, context)
    require(full["token_budget"]["required_tokens"] > contract["generation"]["max_new_tokens"],
            "whole turn already fits")
    pair = first_compile.split_option(contract, row, context)
    require(pair is not None, "no two ready sentences")
    parts = []
    offset = 0
    for item in pair:
        start, end = item["start"], item["end"]
        chunk = text[start:end]
        slot = source_slot(turn, row, start, end)
        plan = first_compile.budget(contract, dict(row, spoken_text=chunk), item["units"], context)
        require(start == offset and start < end <= len(text) and chunk.endswith("。")
                and plan["status"] == "ready" and plan["maximum_generation_calls"] == 1
                and slot["sha256"] == item["sha256"] == plan["text_sha256"], "invalid division")
        parts.append(dict(slot=slot, byte_range=[len(text[:start].encode()), len(text[:end].encode())],
                          units=item["units"], plan=plan))
        offset = end
    require(len(parts) == 2 and offset == len(text) and digest(text.encode()) == parent["sha256"],
            "incomplete parent")
    return dict(parent=parent, parts=parts, source=spec["tsv"]["sha256"], freeze=spec["freeze"]["sha256"],
                contract=pin(contract), pilots=spec["pilot_turns"], count=len(rows), execution_permitted=False)


def subjects(config, division, index, attempt, base, operation):
    """Build the actual two identities with test-only input. Never resolve or consume a grant."""
    part = division["parts"][index]
    s = part["slot"]
    slot = s["id"]
    ticket = first_cast.binding(config, slot, attempt)
    require(ticket["text_sha256"] == s["sha256"] and ticket["freeze_sha256"] == division["freeze"]
            and ticket["source_sha256"] == division["source"] and ticket["units"] == part["units"]
            and division["execution_permitted"] is False, "wrong batch")
    ticket.update(projection=pin(division), parent=division["parent"], byte_range=part["byte_range"],
                  plan_sha256=pin(part["plan"]))
    cast = object.__new__(first_cast.EpisodeCast)
    cast.binding, cast.slot = ticket, slot
    claim = cast.claim_subject()
    unit = dict(source_slot=s, generation=part["plan"]["generation"], generation_plan=part["plan"],
                identity_note=ticket["character_id"], seed=ticket["seed"], preset=ticket["preset"],
                language="Chinese", instruct="")
    job = SimpleNamespace(ctx=SimpleNamespace(units={slot:unit}, base=base), scope=ticket,
                          claim_subject=claim, action=cast.action_key(), ticket=ticket)
    action = quota.REWORK if attempt else quota.PRODUCE
    work = managed_voice.Job.subject(job, slot)
    return (ticket, action, operation("recording.claim", claim, ticket["project_id"]),
            operation(action, work, ticket["project_id"]))


class Rehearsal:
    """No supplied DB paths. Every call reopens the same isolated ledger, including recovery."""
    def __init__(self, division, attempts, limits):
        self.tmp = TemporaryDirectory()
        self.folder = Path(self.tmp.name).resolve()
        self.path = self.folder / "first-quota.sqlite3"
        self.pin = pin(division)
        self.attempts = attempts
        self.expected = {key:pin(value) for key,value in attempts.items()}
        self.limits = limits.copy()
        self.slots = tuple(p["slot"]["id"] for p in division["parts"])
        self.turn = int(division["parent"]["turn"])
        with closing(sqlite3.connect(self.path)) as db, db:
            quota._schema(db)
            db.execute("""CREATE TABLE simulated(
                registration TEXT PRIMARY KEY, projection TEXT, slot TEXT, attempt INTEGER,
                claim_op TEXT UNIQUE, work_op TEXT UNIQUE, state TEXT, output TEXT,
                UNIQUE(slot,attempt))""")

    def history(self, db):
        records = db.execute("""SELECT registration,projection,slot,attempt,claim_op,work_op,state,output
                                FROM simulated ORDER BY rowid""").fetchall()
        charges = db.execute("""SELECT registration,slot,action,body,freeze,seconds FROM debits
                                WHERE turn=? ORDER BY rowid""", (self.turn,)).fetchall()
        require(len(charges) == len(records), "whole or unknown debit")
        for record, charge in zip(records, charges):
            reg, projection, slot, attempt, claim, work, state, output = record
            key = self.slots.index(slot), attempt
            ticket, action, expected_claim, expected_work = self.attempts[key]
            require(pin(self.attempts[key]) == self.expected[key] and projection == self.pin
                    and reg == ticket["registration_id"] and (claim,work) == (expected_claim,expected_work)
                    and charge == (reg,slot,action,ticket["text_sha256"],ticket["freeze_sha256"],180)
                    and state in ("accepted","pending","failed") and (state=="accepted") == bool(output),
                    "inconsistent attempt or receipt")
        return [(r[0], r[2], r[6]) for r in records]

    def spend(self, index, attempt=0):
        ticket, action, claim, work = self.attempts[index, attempt]
        require(pin(self.attempts[index,attempt]) == self.expected[index,attempt]
                and ticket["projection"] == self.pin and ticket["slot_id"] == self.slots[index]
                and action == (quota.REWORK if attempt else quota.PRODUCE), "projection changed")
        quota.validate_limits(self.limits, 180)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            rows, owner, current = quota._history(db, ticket, self.turn)
            history = self.history(db)
            latest = {slot:state for _,slot,state in history}
            require("pending" not in latest.values(), "reconcile original operations")
            require(not index or latest.get(self.slots[0]) == "accepted", "first segment not accepted")
            previous = [r for r in history if r[1] == ticket["slot_id"]]
            require(len(previous) == attempt and (not attempt or previous[-1][2] == "failed"),
                    "invalid replacement")
            require(not attempt or sum(r[10] == quota.REWORK and r[4] == self.turn for r in rows)
                    < self.limits["per_slot"], "parent retry limit")
            counts = quota._post(db, rows, owner, current, ticket, action, 180, self.limits, True)
            db.execute("INSERT INTO simulated VALUES(?,?,?,?,?,?,'pending',NULL)",
                       (ticket["registration_id"], self.pin, ticket["slot_id"], attempt, claim, work))
            return claim, work, counts

    def reconcile(self, claim, work, state, pcm=None):
        require((state == "failed" and pcm is None) or
                (state == "accepted" and type(pcm) is bytes and pcm and len(pcm)%2 == 0), "invalid result")
        output = digest(pcm) if pcm else None
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self.history(db)
            prior = db.execute("""SELECT state,output FROM simulated JOIN debits USING(registration)
                WHERE projection=? AND claim_op=? AND work_op=?""", (self.pin,claim,work)).fetchone()
            if prior == (state,output):
                return
            require(prior == ("pending",None), "unmatched or conflicting receipt")
            db.execute("UPDATE simulated SET state=?,output=? WHERE work_op=?", (state,output,work))

    def merge(self, frames):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("BEGIN")
            self.history(db)
            results = db.execute("""SELECT simulated.slot,output FROM simulated JOIN debits USING(registration)
                WHERE projection=? AND state='accepted' ORDER BY simulated.rowid""", (self.pin,)).fetchall()
        require(len(frames) == 2 and results == list(zip(self.slots,map(digest,frames))), "unverified sequence")
        return b"".join(frames)
