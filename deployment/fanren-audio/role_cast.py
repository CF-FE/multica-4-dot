"""Win-side one-attempt adapter for approved frozen turns or their exact segments."""

from contextlib import ExitStack, closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import runpy
import sqlite3
import stat
import sys
from types import SimpleNamespace
from uuid import UUID

ENTRY = Path(__file__).resolve()
ROOT = Path("D:/fanren-workspace")
if __name__ == "__main__":
    sys.path.insert(0, str(ENTRY.parent))
import managed_voice
import role_source
NONCE = "FANREN_ROLE_CAST_NONCE"
BUDGET = "FANREN_ROLE_CAST_BUDGET"
LEDGER = "role-first-v1"
PLAN_SCHEMA = "fanren.audio-generation-plan.v1"
QWEN_SAMPLES_PER_FRAME = 1920  # Pinned 24 kHz CustomVoice speech tokenizer, 12.5 Hz codec frames.
VOICE_FIELDS = ("character_id", "preset", "seed", "language", "model", "model_revision")
ROLE_STYLE = {"C139": {"tone": "grave", "cadence": "connected"},
              "CLOU123-XULING": {"tone": "assertive", "cadence": "connected"}}
ERRORS = (KeyError, TypeError, ValueError, AttributeError, OSError, RuntimeError, sqlite3.Error)
FROZEN = ("issue_id", "workspace_id", "project_id", "episode", "directory", "text_version", "source_sha256",
          "freeze_sha256", "slot_id", "text_sha256", "character_id", "preset", "seed", "units", "scope_id",
          "grant_id", "registration_id", "maximum_attempts")
EXECUTION = ("run_id", "window_id", "dispatch_id")
ANCHORS = {
    ("11-07", "C139"): (
        "audio-speed-state/9c9c8243-7e7b-5c38-b92c-d9538afdd2be/r2/T005_000_023/request.json",
        "d8fd395aa7921b44b6d91c6f6c2e49291b0bafaf20a7f926097c373d920d7d94"),
    ("11-08", "CLOU123-XULING"): (
        "audio-speed-state/54b8ff25-14fc-5069-8931-35a2cf1d19df/r1/T005_000_046/request.json",
        "ab4796b971ff3039275df12b615b4e8b51d1535068f9a07cb4338d6b04a42301"),
    ("11-08", "C139"): (
        "clou123-1108/cast-rerecord-p016-fresh1-v2/T016_000_031-fresh1/parts/T016_000_031/request.json",
        "8f2a9cd11e60d4de267f7ee42beb615f3f7bda8bf13c399910d3f9a928e2f12c"),
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def uuid(value):
    return isinstance(value, str) and UUID(value).int != 0 and str(UUID(value)) == value


def local(path, root):
    require(path.is_relative_to(root) and path.absolute().resolve() == path, "redirected role cast path")
    for node in (path, *path.parents):
        try:
            info = node.lstat()
        except FileNotFoundError:
            continue
        require(not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) &
                stat.FILE_ATTRIBUTE_REPARSE_POINT, "linked role cast path")
    return path


def utc(value):
    value = datetime.fromisoformat(value)
    require(value.utcoffset() == timedelta(0), "ticket timestamps must be in UTC")
    return value


def check_window(ticket, now, remaining=0):
    start, end = (utc(ticket["window"][name]) for name in ("starts_at", "ends_at"))
    require(start <= now and now + timedelta(seconds=remaining) < end, "original GPU0 slot window is unavailable")


def check_ticket(ticket, binding, owner, now, wall_seconds):
    managed_voice.require_execution(ticket)
    require(ticket.get("segment") == binding.get("segment") and all(ticket[field] == binding[field] for field in FROZEN + EXECUTION), "live ticket changed the frozen claim")
    window = ticket["window"]
    require(uuid(owner) and ticket["owner_id"] == owner and window["resource"] == "win-work/GPU0"
            and window["id"] == binding["window_id"] and all(window[field] == binding[field]
            for field in ("issue_id", "slot_id", "run_id")), "live owner or GPU0 window does not match the claim")
    verified = utc(ticket["verified_at"])
    require(now - timedelta(minutes=2) <= verified <= now + timedelta(seconds=5), "live ticket evidence is stale")
    check_window(ticket, now, wall_seconds + 5)


class Cast:
    job_purpose = "owner_approved_role_continuation"

    def segment_binding(self, issue, slot):
        from role_first import binding as freeze_slot
        require(self.binding == freeze_slot(self.profiles, issue, slot), "invalid segment binding")
        return self.part, self.profile["segments"]["grant"]["id"]

    def __init__(self, binding, *, root=ROOT, entry=ENTRY, profiles=None, clock=None):
        self.root, self.entry = root, entry
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.profiles = profiles if profiles is not None else json.loads(
            local(entry.with_name("role_scopes.json"), root).read_bytes())
        self.binding = {field: binding[field] for field in FROZEN}
        issue, slot, character = (self.binding[field] for field in ("issue_id", "slot_id", "character_id"))
        self.profile = self.profiles["episodes"][issue]
        self.group = self.profile["groups"][character]
        self.slot = slot
        self.part = self.profile.get("segments", {}).get("parts", {}).get(slot)
        self.turn = re.fullmatch(r"T([0-9]{3,})_[0-9]{3,}_[0-9]{3,}", slot)
        require(self.turn and (self.part or slot.split("_")[1] == "000"), "unbound slot range")
        self.turn = self.turn[1]
        self.folder = local(root / self.profile["directory"], root)
        ledger = self.folder / LEDGER
        self.recording_action = "recording.produce"
        grant = self.profile["grant"]["id"]
        if self.part:
            self.part, grant = self.segment_binding(issue, slot)
            ledger = ledger / "segments-1"
        elif self.binding["grant_id"] != grant:
            from role_first import binding as freeze_slot
            require(slot in self.profile.get("retake", {}).get("sources", {})
                    and self.binding == freeze_slot(self.profiles, issue, slot), "invalid retake scope, slot or voice")
            self.recording_action = "recording.rework"
            ledger = ledger / "retake-1"
            grant = self.profile["retake"]["grant"]["id"]
        self.claim = local(ledger / "claims" / slot, root)
        self.output = local(ledger / "native" / slot, root)
        voice = self.group.get("candidate", self.group)["voice"]
        preset, seed = voice.split("/", 1)
        expected = {**{name: self.profile[name] for name in ("episode", "directory", "source_sha256", "freeze_sha256")},
                    **{name: self.profiles[name] for name in ("workspace_id", "project_id")},
                    "text_version": self.profile["version"],
                    "text_sha256": self.part["text_sha256"] if self.part else self.group["targets"][slot],
                    "units": self.part["units"] if self.part else self.group["units"][slot],
                    "preset": preset, "seed": int(seed), "maximum_attempts": 1,
                    "grant_id": grant, "scope_id": self.group["scope_id"]}
        require(all(type(self.binding[field]) is type(value) and self.binding[field] == value
                    for field, value in expected.items()) and self.group["authorization"] == "first_once",
                "claim disagrees with installed scope, slot or voice")
        require(all(uuid(self.binding[key]) for key in ("issue_id", "workspace_id", "project_id", "grant_id", "registration_id"))
                and re.fullmatch(r"[0-9a-f]{64}", self.binding["scope_id"]), "invalid original role scope or registration")
        self.resume = self.claim / "resume"
        if self.resume.exists() and ledger == self.folder / LEDGER:
            self.select_resume()
        self.bind_execution(binding)

    def select_resume(self):
        self.original_claim, self.original_output = self.claim, self.output
        self.claim = local(self.resume, self.root)
        self.output = local(self.original_output.parent.parent / "resume" / self.slot, self.root)

    def verify_before_model(self):
        # One audited launch stopped in worker identity verification. No general retry policy.
        folder, claim = getattr(self, "original_output", self.output), getattr(self, "original_claim", self.claim)
        require(self.binding["registration_id"] == "d10a8abc-5194-5aac-802f-3bedbe938071"
                and {p.name for p in folder.iterdir()} == {"request.json", "qwen.samples.jsonl", "qwen.stderr.txt",
                                                           "qwen.stdout.txt", "run.json", "cache"}
                and not self.old_claim(), "unresolved previous execution")
        for path, expected in (
                (claim/"attempt.json", "31ef60d95bd54a4b9c134425862bbb7ee0e5ca4d27ea9b76f3e30505825e3157"),
                (folder/"run.json", "6cb6b12283f9c447827ac1366c2074a9e9b3c0914ad34c0259c505450888e7e2"),
                (folder/"request.json", "efdc765547c6f61d844de5100ecb6be83d69e3dd638df525734f00ffd972e089"),
                (folder/"qwen.stderr.txt", "9c27b2cd79367dad0f8cff354339702b890c779a250d111015bcb6fe994f1a3b")):
            require(sha256(local(path, self.root).read_bytes()).hexdigest() == expected, "prior evidence changed")
        return json.loads((claim/"attempt.json").read_bytes())["ticket"]

    def bind_execution(self, binding):
        supplied = {field: binding[field] for field in EXECUTION if field in binding}
        if supplied:
            require(tuple(supplied) == EXECUTION and all(uuid(value) for value in supplied.values()), "incomplete native execution binding")
        self.execution = supplied

    def action_key(self):
        return f'{self.binding["registration_id"]}/{self.slot}/generate_custom_voice/1'

    def claim_subject(self):
        version = sha256(json.dumps(self.binding, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        return dict(operation_id=self.action_key(), resource=self.slot, version=version,
                    **{key:self.binding[key] for key in ("workspace_id", "project_id", "issue_id", "grant_id")})

    def protected(self, action, effect):
        adapter = ENTRY.with_name("guard_writer.py")
        require(adapter.is_file() and adapter.resolve() == adapter, "missing or redirected role guard")
        run_protected = runpy.run_path(str(adapter))["run_protected"]
        return run_protected(action, self.claim_subject(), effect)

    def old_claim(self):
        # Native retries may have suffixes and split a whole turn into smaller slots.
        def matches(name):
            return re.match(rf"(?:T{self.turn}_[0-9]+_[0-9]+|P{self.turn})(?:\b|_|-)", name, re.IGNORECASE)

        for folder in self.folder.iterdir():
            if not folder.name.startswith(("cast-", "remaining-batches-", "first-pieces-")):
                continue
            local(folder, self.root)
            if not folder.is_dir():
                continue
            def unreadable(error):
                raise error
            for base, dirs, files in os.walk(folder, onerror=unreadable, followlinks=False):
                for name in dirs + files:
                    if matches(name):
                        return str(Path(base) / name)
                dirs[:] = [name for name in dirs if name not in ("cache", "__pycache__")]
                for name in dirs:
                    local(Path(base) / name, self.root)

        ledger = local(self.root / "audio-speed-state", self.root)
        checkpoint = local(ledger / "slots.sqlite", self.root)
        if checkpoint.is_file():
            with closing(sqlite3.connect(checkpoint.as_uri()+"?mode=ro", uri=True, timeout=5)) as db:
                columns = {row[1] for row in db.execute("PRAGMA table_info(audio_speed_slot_claims)")}
                if "dispatch" in columns:
                    for raw, in db.execute("SELECT dispatch FROM audio_speed_slot_claims WHERE dispatch IS NOT NULL"):
                        dispatch = json.loads(raw)
                        if dispatch["execution"]["issue_id"] == self.binding["issue_id"] and matches(dispatch["slot_id"]):
                            return str(checkpoint)
                if columns and db.execute("SELECT 1 FROM audio_speed_slot_claims WHERE registration_id=?",
                                          (self.binding["registration_id"],)).fetchone():
                    return str(checkpoint)
        for folder in ledger.glob(f"*/r*/T{self.turn}_*_*"):
            local(folder, self.root)
            request = folder / "request.json"
            if not request.is_file() or json.loads(local(request, self.root).read_bytes())["issue_id"] == self.binding["issue_id"]:
                return str(folder)
        return None

    def native_profile(self, held=None):
        from role_reader import file
        scope = role_source.read_frozen(self.folder, self.binding["issue_id"], self.profile, file)
        episode = SimpleNamespace(SCOPE=scope, FIRST_SHA=role_source.FIRST[scope["episode"]],
                                  ROLES=role_source.ROLES[scope["episode"]], engine=role_source)
        ctx = managed_voice.load_context(scope["rows"], sha256(Path(managed_voice.__file__).read_bytes()).hexdigest(), held)
        return episode, ctx

    def pace_context(self):
        path = local(self.root / "audio-speed-runtime/pace-v1/project-policy.json", self.root)
        raw = path.read_bytes()
        policy = json.loads(raw)
        detectors = {"sample_peak": dict(kind="sample_peak", threshold_pcm16="327.68"),
                     "frame_rms": dict(kind="frame_rms", threshold_pcm16="184", window_ms=10)}
        standard = dict(unit="han_character", reference_id="C001 Hanli contract v2", reference_units=47,
                        reference_effective_frames=262800, reference_sample_rate_hz=24000,
                        minimum_ratio_bps=policy["minimum_ratio_bps"], detector=detectors[self.profile["detector"]])
        return standard, policy, sha256(raw).hexdigest()

    def plan_generation(self, original, text, intent):
        if str(self.entry.parent) not in sys.path:
            sys.path.insert(0, str(self.entry.parent))
        from audio_pace_policy import plan_generation

        standard, policy, digest = self.pace_context()
        profile = {key: original[key] for key in VOICE_FIELDS}
        profile.update(tokens_per_second="12.5", max_new_tokens=original["generation"]["max_new_tokens"])
        plan = plan_generation(standard, policy, self.binding["units"], text=text, intent=intent,
                               reference=original, profile=profile, role_style=ROLE_STYLE.get(self.binding["character_id"]))
        require(plan["status"] == "ready", "frozen turn does not fit the authorized generation ceiling")
        return {**plan, "policy_file_sha256": digest}

    def voice_anchor(self):
        return ANCHORS[self.binding["episode"], self.binding["character_id"]]

    def native_job(self, profile, claim, *, plan_new=False, plan_only=False):
        episode, ctx = profile
        base = managed_voice
        row = ctx.rows[self.turn]
        text = row["spoken_text"]
        start, end = 0, len(text)
        if self.part:
            start, end = map(int, self.slot.split("_")[1:])
            parent = episode.engine.source_slot(self.turn, row, 0, len(text))
            require(parent["id"] == self.part["parent"] and parent["sha256"] == self.group["targets"][parent["id"]]
                    and 0 <= start < end <= len(text) and (not start or text[start-1] == "。")
                    and text[end-1] == "。", "segment not aligned to the frozen sentence")
            text = text[start:end]
        phrase = {"source_slot": episode.engine.source_slot(self.turn, row, start, end), "spoken_text": text}
        role = episode.ROLES[row["speaker"]]
        require(phrase["source_slot"]["id"] == self.slot and phrase["source_slot"]["sha256"] == self.binding["text_sha256"]
                and role["character_id"] == self.binding["character_id"]
                and sum("\u4e00" <= c <= "\u9fff" for c in text) == self.binding["units"], "native frozen turn changed")
        candidate, anchor = self.voice_anchor()
        original = json.loads(ctx.core.pin(ctx.controls, local(self.root / candidate, self.root), anchor))
        fixed = getattr(ctx, "base", None)
        require((fixed is not None) == ("base" in role), "wrong model route")
        if fixed is not None:
            require(all(fixed[k] == v for k, v in role["base"].items())
                    and fixed["role"] == role["character_id"], "fixed reference drift")
        model, revision = ((base.MODEL_ID, base.MODEL_REVISION) if fixed is None else
                           (base.BASE_ID, base.BASE_REVISION))
        require(all(original[field] == self.binding[field] for field in
                    ("issue_id", "episode", "text_version", "source_sha256", "freeze_sha256", "preset", "seed"))
                and original["identity_note"] == self.binding["character_id"] and original["language"] == "Chinese"
                and (original["model"], original["model_revision"], original["model_manifest_sha256"], original["model_path"])
                == (model, revision, base.MANIFEST_SHA, str(ctx.model_path)), "native reference voice changed")
        unit = {**phrase, **{key: original[key] for key in ("preset", "preset_voice_dialect", "language", "identity_note",
                                                           "seed", "generation")}, "phrases": [phrase],
                "text_utf8_bytes": len(text.encode("utf-8")), "source_evidence": row["evidence"],
                "instruct": f'{role["instruct"]} {row["performance"]}。按原词整轮读清，句间短换气，不拖尾。',
                "voice_anchor_request_sha256": anchor}
        if plan_new:
            require("generation_plan" not in claim, "original generation plan is already frozen")
            # Use the verified reference string in memory, never a copied draft transcript.
            target = original if fixed is None else dict(original, spoken_text=fixed["reference_text"])
            claim["generation_plan"] = self.plan_generation(target, text, row["performance"])
        require(fixed is None or "generation_plan" in claim, "Base requires a frozen generation plan")
        if "generation_plan" in claim:
            plan = claim["generation_plan"]
            settings, original_settings = plan["generation"], original["generation"]
            require(plan["schema"] == PLAN_SCHEMA and plan["status"] == "ready"
                    and plan["text_sha256"] == self.binding["text_sha256"] and type(plan["maximum_generation_calls"]) is int
                    and plan["maximum_generation_calls"] == 1 and plan["voice"] == {key: original[key] for key in VOICE_FIELDS}
                    and all(re.fullmatch(r"[0-9a-f]{64}", plan[field])
                            for field in ("policy_version", "policy_file_sha256"))
                    and isinstance(plan["draft_instruction"], str) and plan["draft_instruction"].strip()
                    and settings.keys() == original_settings.keys()
                    and type(settings["max_new_tokens"]) is int
                    and 0 < settings["max_new_tokens"] <= original_settings["max_new_tokens"]
                    and all(type(settings[key]) is type(value) and settings[key] == value
                            for key, value in original_settings.items() if key != "max_new_tokens"),
                    "recorded generation plan changes the frozen speech or voice parameters")
            unit.update(generation=settings, instruct=plan["draft_instruction"], generation_plan=plan)
        if fixed is not None:
            # Keep direction as review evidence only. Base has no instruct input.
            unit["instruct"] = ""
            managed_voice.base_binding(fixed, unit)
        job_ctx = SimpleNamespace(**{**vars(ctx), "units": {self.slot: unit}})
        if plan_only:
            require(plan_new, "plan requires the frozen generation parameters")
            # Project only immutable coordinates. Never create a Job or a ticket.
            view = SimpleNamespace(ctx=job_ctx, scope=episode.SCOPE, claim_subject=self.claim_subject(),
                                   action=self.action_key(), ticket=self.binding)
            return managed_voice.Job.subject(view, self.slot)
        if plan_new:
            claim["managed_adapter"] = ctx.adapter_sha256
        if "managed_adapter" in claim:
            require(claim["managed_adapter"] == ctx.adapter_sha256, "managed adapter drift")
        else:
            require(not plan_new, "new claim requires a managed adapter")
            job_ctx.adapter_sha256 = role_source.HISTORICAL[self.binding["episode"]]
        schema = "fanren.role-first-slot.v2" if "generation_plan" in claim else "fanren.role-first-slot.v1"
        job = managed_voice.Job(job_ctx, episode=episode, entry=self.entry, output=self.output,
                                trigger=self.binding["grant_id"], nonce_env=NONCE, budget_env=BUDGET,
                                ticket=claim["ticket"], action=self.recording_action, claim_subject=self.claim_subject(),
                                action_key=self.action_key(), extra=dict(schema=schema, authority=claim["ticket"],
                                character_id=self.binding["character_id"], purpose=self.job_purpose))
        return job_ctx, job

    def command(self, ctx, worker_entry, *, historical=False, ticket=None):
        return [str(ctx.runtime.PYTHON), "-I", "-B", "-X", f"pycache_prefix={ctx.core.RUNTIME / 'python-cache'}",
                worker_entry, "_worker", self.binding["issue_id"], self.slot,
                *([] if historical else [self.binding["grant_id"]])]

    def observed(self):
        result = dict(slot_id=self.slot, registration_id=self.binding["registration_id"])
        try:
            if hasattr(self, "original_claim"):
                self.verify_before_model()
            if not self.claim.exists():
                occupied = str(self.output) if self.output.exists() else self.old_claim()
                if occupied:
                    return dict(result, status="reconcile", reason="original slot is occupied", original_claim=occupied)
                return dict(result, status="unclaimed")
            claim = json.loads(local(self.claim / "attempt.json", self.root).read_bytes())
            require(claim["ticket"].get("segment") == self.binding.get("segment")
                    and all(claim["ticket"][field] == self.binding[field] for field in FROZEN)
                    and claim["job_id"] == self.action_key(), "slot was already spent under a different frozen binding")
            result.update(run_id=claim["ticket"]["run_id"], job_id=claim["job_id"], claim_path=str(self.claim))
            if not (self.output / "run.json").is_file():
                return dict(result, status="reconcile", reason="claim exists without a verified original Job terminal")
            ctx, serial = self.native_job(self.native_profile(), claim)
            core, controls = ctx.core, ctx.controls
            request, req_sha = serial.read_request(ctx, self.slot, self.output)
            terminal, digest = core.read_object(controls, self.output / "run.json")
            job, mutex = terminal["job"], terminal["mutex"]
            require(claim.get("worker_grant_id", self.binding["grant_id"]) == self.binding["grant_id"]
                    and job["command"] == self.command(ctx, claim["worker_entry"], historical="worker_grant_id" not in claim, ticket=claim["ticket"])
                    and job["label"] == "qwen"
                    and job["finished_utc"] and (terminal["run_id"], terminal["api_action"], terminal["request_sha256"])
                    == (request["run_id"], result["job_id"], req_sha) and request["run_id"] == result["run_id"],
                    "terminal does not belong to the supervised original action")
            summary = {field: job[field] for field in ("pid", "actual_exit_code", "own_job_active_processes_after")}
            result.update(request_sha256=req_sha, terminal_sha256=digest, job=summary, pid=job["pid"])
            item, hold = serial.read_slot(ctx, self.slot, self.output)
            if not hold:
                if "segments" in getattr(self,"spec",{}):
                    # Replay reports the historical ticket, never the current caller's window.
                    result["window_id"] = claim["ticket"]["window_id"]
                wav = Path(item["path"])
                return dict(result, status="complete", wav_path=str(wav), wav_sha256=item["sha256"],
                            output=str(wav), sha256=item["sha256"],
                            generation_plan=claim.get("generation_plan"),
                            **self.assess(wav, item["sha256"], request["generation"]))
            if (type(job["actual_exit_code"]) is int and job["actual_exit_code"] != 0
                    and type(job["own_job_active_processes_after"]) is int and job["own_job_active_processes_after"] == 0
                    and mutex["name"] == core.MUTEX and mutex["released"] is True and mutex["closed"] is True
                    and mutex["session_id"] == request["session"]
                    and not any((self.output / name).exists() for name in ("generate-return.json", "wave.json", request["output"]))):
                if not hasattr(self, "original_claim") and self.binding["registration_id"] == "d10a8abc-5194-5aac-802f-3bedbe938071":
                    previous = self.verify_before_model()
                    return dict(result, status="before_model", window_id=previous["window_id"], generation_calls=0)
                return dict(result, status="failed", original_job=hold)
            return dict(result, status="reconcile", original_job=hold)
        except ERRORS as exc:
            return dict(result, status="reconcile", reason=str(exc))

    def assess(self, path, digest, generation):
        if str(self.entry.parent) not in sys.path:
            sys.path.insert(0, str(self.entry.parent))
        quality = dict(pace=None, integrity=None)
        try:
            from audio_integrity import check_audio
            from audio_pace import measure_wav
            from audio_pace_policy import with_listening_requirement

            quality["integrity"] = check_audio(path, expected_sha256=digest, generation={
                "max_new_tokens": generation["max_new_tokens"], "samples_per_frame": QWEN_SAMPLES_PER_FRAME,
                "sample_rate_hz": 24000,
            })
            standard, policy, digest_policy = self.pace_context()
            pace = measure_wav(path, standard=standard, frozen_units=self.binding["units"])
            require(pace["artifact_sha256"] == digest and pace["sample_rate_hz"] == 24000, "measured WAV changed")
            quality["pace"] = {**with_listening_requirement(pace, policy), "policy_file_sha256": digest_policy}
            integrity = quality["integrity"]
            if pace["status"] == "unmeasurable":
                return dict(quality, disposition="quality_hold")
            if integrity["status"] == "awaiting_evidence":
                return dict(quality, disposition="awaiting_listening")
            if not integrity["integrity_pass"]:
                return dict(quality, disposition="quality_hold")
            if pace["status"] == "below_minimum":
                state = "repair_candidate" if integrity["allow_speed_edit"] else "quality_hold"
                return dict(quality, disposition=state)
            return dict(quality, disposition="review_candidate")
        except (*ERRORS, ImportError) as exc:
            return dict(quality, disposition="quality_hold", assessment_error=str(exc))

    def launch_job(self, ctx, serial, ticket, session, nvml, resources):
        original = ctx.controls.supervise

        def supervise(_argv, *args):
            check_window(ticket, self.clock(), ctx.core.WALL_SECONDS+5)
            return original(self.command(ctx, str(self.entry)), *args)

        ctx.controls.supervise = supervise
        try:
            return serial.launch(ctx, self.slot, ticket["run_id"], session, nvml, resources)
        finally:
            ctx.controls.supervise = original

    def reserve_claim(self, reserve, ctx, serial, session, resources, claim):
        self.protected("recording.claim", reserve)

    def submit(self, read_live_ticket, *, continuation=None):
        require(self.execution, "submit requires the original Run, window and dispatch")
        result = self.observed()
        if result["status"] not in ("unclaimed", "before_model"):
            return result
        with ExitStack() as held:
            profile = self.native_profile(held)
            core, controls = profile[1].core, profile[1].controls
            token = controls.token_session()
            lock = controls.Mutex(token)
            try:
                result = self.observed()
                if result["status"] not in ("unclaimed", "before_model"):
                    return result
                binding = {**self.binding, **self.execution}
                ticket = read_live_ticket()
                check_ticket(ticket, binding, self.profiles["owner"], self.clock(), core.WALL_SECONDS)
                if result["status"] == "before_model":
                    previous = self.verify_before_model()
                    require(previous["run_id"] != binding["run_id"] and previous["window_id"] != binding["window_id"]
                            and not self.resume.exists(), "original launch not closed")
                    self.select_resume()
                claim = dict(ticket=ticket, job_id=self.action_key(), worker_entry=str(self.entry),
                             worker_grant_id=self.binding["grant_id"])
                ctx, serial = self.native_job(profile, claim, plan_new=True)
                if continuation is not None:
                    continuation.verify_job(self, serial)
                nvml = controls.NVML(core.NVML)
                try:
                    resources = core.resources(controls, nvml)
                    check_window(ticket, self.clock(), core.WALL_SECONDS+5)
                    self.claim.parent.mkdir(parents=True, exist_ok=True)
                    controls.plain(self.claim.parent)
                    require(not self.output.exists(), "original output slot is already occupied")
                    def reserve():
                        check_window(ticket, self.clock(), core.WALL_SECONDS+5)
                        self.claim.mkdir()  # The directory spends the attempt even after an interrupted write.
                        core.write_new(self.claim / "attempt.json", claim)
                    if continuation is None:
                        self.reserve_claim(reserve,ctx,serial,token["Windows_session_id"],resources,claim)
                    else:
                        continuation.reserve(self, reserve)
                    self.output.parent.mkdir(parents=True, exist_ok=True)
                    directory, terminal = self.launch_job(ctx, serial, ticket, token["Windows_session_id"],
                                                          nvml, resources)
                finally:
                    nvml.close()
            finally:
                mutex = lock.close()
            core.write_new(directory / "run.json", {**terminal, "mutex": mutex})
        return self.observed()

    def check_worker(self, ticket):
        check_window(ticket, self.clock())

    def worker(self):
        require(os.environ.get(NONCE), "worker requires the original supervised parent")
        claim = json.loads(local(self.claim / "attempt.json", self.root).read_bytes())
        require(claim["worker_entry"] == str(self.entry) and claim["job_id"] == self.action_key()
                and claim.get("worker_grant_id") == self.binding["grant_id"]
                and self.execution and all(claim["ticket"][field] == value for field, value in
                                           {**self.binding, **self.execution}.items()),
                "native worker differs from the original claim")
        _, serial = self.native_job(self.native_profile(), claim)
        require("managed_adapter" in claim, "historical claims are read only")

        def check_current():
            self.check_worker(claim["ticket"])

        if "continuation" in claim["ticket"]:
            home = Path.home()/".config/authorization-guard"
            require(home.resolve(strict=True) == home, "redirected continuation")
            sys.path.insert(0,str(home))
            from decision_loop import audio, cross
            require(Path(audio.__file__) == home/"decision_loop/audio.py" and
                    Path(cross.__file__) == home/"decision_loop/cross.py", "wrong continuation code")
            def check_current():
                ticket = claim["ticket"]
                check_window(ticket, self.clock())
                audio.worker_check(self, serial, ticket, cross.recheck_child)
        check_current()
        serial.worker(self.slot, check_current)


def observe(binding):
    return Cast(binding).observed()


def submit(binding, read_live_ticket):
    return Cast(binding).submit(read_live_ticket)


def worker_ticket(root, profiles, issue, slot, grant_id):
    require(uuid(grant_id) and re.fullmatch(r"T[0-9]{3,}_[0-9]{3,}_[0-9]{3,}", slot), "invalid worker coordinates")
    profile = profiles["episodes"][issue]
    ledger = root / profile["directory"] / LEDGER
    if slot in profile.get("segments", {}).get("parts", {}):
        require(grant_id == profile["segments"]["grant"]["id"], "wrong segment grant")
        ledger /= "segments-1"
    elif grant_id != profile["grant"]["id"]:
        require(slot in profile.get("retake", {}).get("sources", {})
                and grant_id == profile["retake"]["grant"]["id"], "wrong retake grant")
        ledger /= "retake-1"
    claim_path = local(ledger / "claims" / slot, root)
    if grant_id == profile["grant"]["id"] and (claim_path/"resume").exists():
        claim_path = local(claim_path/"resume", root)
    claim = json.loads(local(claim_path/"attempt.json", root).read_bytes())
    ticket = claim["ticket"]
    require(ticket["slot_id"] == slot and ticket["issue_id"] == issue
            and ticket["grant_id"] == claim.get("worker_grant_id") == grant_id, "native worker claim coordinates changed")
    return ticket


if __name__ == "__main__":
    mode, issue, slot, grant_id = sys.argv[1:]
    require(mode == "_worker" and os.environ.get(NONCE), "worker requires the original supervised parent")
    profiles = json.loads(local(ENTRY.with_name("role_scopes.json"), ROOT).read_bytes())
    sys.path.insert(0, str(ENTRY.parent))
    Cast(worker_ticket(ROOT, profiles, issue, slot, grant_id), profiles=profiles).worker()
