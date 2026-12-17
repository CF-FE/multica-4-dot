"""Managed Windows speed worker. Former dispatches are evidence only."""
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
from types import SimpleNamespace

from audio_speed_bridge import ENTRY, ERRORS, need
from audio_speed_slots import SITE_KEYS, SpeedSlots, action_key, check_window, slot_request, claim_subject
import audio_managed_profiles as managed

NONCE = "FANREN_AUDIO_SPEED_NONCE"
BUDGET = "FANREN_AUDIO_SPEED_BUDGET"
ARCHIVE = ENTRY.with_name("speed_evidence.json")


def verified(path, expected=None):
    need(path.resolve(strict=True) == path and path.is_file(), "redirected evidence")
    data = path.read_bytes()
    need(expected is None or sha256(data).hexdigest() == expected, "changed evidence")
    return data


def history(folder, evidence):
    slot = folder.name
    request = json.loads(verified(folder/"request.json", evidence["request"]))
    terminal = json.loads(verified(folder/"run.json", evidence["terminal"]))
    wave = json.loads(verified(folder/"wave.json", evidence["wave"]))
    path = folder/(slot+".wav")
    raw = verified(path, wave["sha256"])
    job = terminal["job"]
    need(Path(wave["path"]) == path and len(raw) == wave["bytes"]
         and request["source_slot"]["id"] == slot and request["output"] == str(path)
         and terminal["request_sha256"] == evidence["request"]
         and wave["api_action"] == request["api_action"] == terminal["api_action"]
         and request["run_id"] == terminal["run_id"] and job["finished_utc"]
         and job["actual_exit_code"] == job["own_job_active_processes_after"] == 0, "incomplete original")
    return request, dict(status="complete", pid=job["pid"], terminal_sha256=evidence["terminal"],
                         request_sha256=evidence["request"], wav_sha256=wave["sha256"], wav_path=str(path))


def local_run(site, action):
    import guard_writer
    actor, _, _ = guard_writer.resolve(action)
    need(all(actor[k] == site[k+"_id"] for k in ("workspace","project","issue")), "wrong local Run")


class Supervisor:
    def __init__(self, policy, site):
        action_key(site)
        self.policy, self.site = policy, {k:site[k] for k in SITE_KEYS}
        self.root = Path(policy["workspace_root"])/"audio-speed-state"
        self.parent = self.root/site["registration_id"]/f'r{site["target_revision"]}'
        self.directory = self.parent/site["slot_id"]
        db = self.root/"slots.sqlite"
        need(self.directory.resolve() == self.directory and db.resolve(strict=True) == db,
             "missing or redirected speed ledger")
        self.slots = SpeedSlots(db)
        self.evidence = json.loads(verified(ARCHIVE))

    def sample(self):
        profile = managed.profile_for(self.policy, self.site)
        need(profile is not None, "no active profile")
        (location, evidence), = [(k,v) for k,v in self.evidence.items() if v.get("sample") == profile["unit_id"]]
        folder = self.root/location
        need(folder.resolve(strict=True).is_relative_to(self.root), "foreign sample")
        source, _ = history(folder, evidence)
        identity, preset, seed = source["identity_note"], source["preset"], source["seed"]
        language, generation = source["language"], source["generation"]
        # Existing profiles describe a frozen voice in one of three notations.
        labels = {
            f"{identity}/{preset}/{seed}",
            f"{identity}/{preset}/{language}/seed={seed}/"+json.dumps(
                generation, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False),
            f"{identity} / {preset} / {language} / seed={seed} / "
            f'temperature={generation["temperature"]} / top_p={generation["top_p"]}',
        }
        need(set(profile["voices"].values()) <= labels and source["issue_id"] == profile["issue_id"] and source["source_slot"]["id"] == profile["slot_id"]
             and source["episode"]+":P"+source["source_slot"]["turn"] == profile["unit_id"]
             and source["text_version"] == profile["transcript_revision"]
             and source["source_sha256"] == profile["transcript_sha256"]
             and source["source_slot"]["sha256"] == sha256(source["spoken_text"].encode()).hexdigest()
             == profile["line_sha256"], "voice source differs from enrolled slot")
        return source

    def job_context(self, record, held=None):
        import managed_voice
        ticket = record["ticket"]
        profile = managed.checked_ticket(self.policy, self.site, ticket)
        slot = self.site["slot_id"]
        request = slot_request(ticket, self.site["registration_id"], slot)
        need(all(record[k] == v for k,v in request.items()) and record["action_key"] == action_key(self.site),
             "reservation changed")
        sample = self.sample()
        need(request["text"] == sample["spoken_text"]
             and request["voice_reference"] == profile["voices"][ticket["ticket_kind"]], "voice changed")
        unit = {k:sample[k] for k in ("source_slot","source_evidence","spoken_text","text_utf8_bytes",
                "preset","preset_voice_dialect","language","identity_note","seed","generation","phrases")}
        unit["instruct"] = request["adjustment"]
        ctx = managed_voice.load_context({}, sha256(Path(__file__).read_bytes()).hexdigest(), held)
        ctx.units = {slot:unit}
        scope = {k:sample[k] for k in ("issue_id","episode","text_version","source_sha256","freeze_sha256")}
        episode = SimpleNamespace(SCOPE=scope, FIRST_SHA=sample["first_pieces_sha256"])
        dispatch = dict(record["execution"], grant_id=record["grant_id"], artifact_version=ticket["artifact_version"],
                        window=ticket["window"], action_key=record["action_key"],
                        registration_revision=ticket["registration_revision"])
        extra = dict(schema="fanren.speed-supervised-slot.v2", dispatch=dispatch,
                     character_id=sample["identity_note"], purpose=ticket["ticket_kind"])
        job = managed_voice.Job(ctx, episode=episode, entry=ENTRY, output=self.directory,
                                trigger=record["execution"]["comment_id"], nonce_env=NONCE, budget_env=BUDGET,
                                action_key=record["action_key"], extra=extra,
                                ticket=ticket, action="recording.rework", claim_subject=claim_subject(ticket, request))
        return ctx, job

    def check(self):
        record = self.slots.lookup_execution(self.site)
        result = dict(self.site, action_key=action_key(self.site))
        prior = self.evidence.get(self.directory.relative_to(self.root).as_posix())
        if record is None:
            return dict(result, status="reconcile" if prior or self.directory.exists() else "unclaimed")
        result.update(status="reconcile", run_id=record["execution"]["run_id"], job_id=record.get("job_id"))
        try:
            if prior:
                original = {k:v for k,v in record.items() if k not in ("job_id","status")}
                need(sha256(json.dumps(original, sort_keys=True).encode()).hexdigest() == prior["dispatch"],
                     "changed original ledger")
                request, receipt = history(self.directory, prior)
                need(request["run_id"] == result["run_id"] and request["api_action"] == result["job_id"]
                     == result["action_key"], "unmatched original")
                return dict(result, **receipt)
            ctx, job = self.job_context(record)
            item, hold = job.read_slot(ctx, self.site["slot_id"], self.directory)
            if hold:
                return dict(result, original_job=hold)
            terminal, digest = ctx.core.read_object(ctx.controls, self.directory/"run.json")
            need(terminal["job"]["command"] == self.command(ctx) and item["run_id"] == result["run_id"]
                 and item["api_action"] == result["action_key"], "unexpected terminal")
            return dict(result, status="complete", pid=terminal["job"]["pid"], job_id=result["action_key"],
                        terminal_sha256=digest, request_sha256=item["request_sha256"],
                        wav_sha256=item["sha256"], wav_path=item["path"])
        except ERRORS as exc:
            return dict(result, reason=type(exc).__name__)

    def command(self, ctx):
        site = self.site
        return [str(ctx.runtime.PYTHON), "-I", "-B", "-X", f"pycache_prefix={ctx.core.RUNTIME / 'python-cache'}",
                str(ENTRY), "win", "_worker", site["issue_id"], site["registration_id"],
                str(site["target_revision"]), site["slot_id"]]

    def submit(self, execution, read_live_ticket):
        observed = self.check()
        if observed["status"] != "unclaimed":
            return observed
        need(managed.entry_enabled(self.policy, self.site), "no managed profile")
        local_run(self.site, "recording.claim")
        ticket = read_live_ticket()
        managed.checked_ticket(self.policy, self.site, ticket)
        claim = dict(slot_request(ticket, self.site["registration_id"], self.site["slot_id"]),
                     execution=execution, ticket=ticket, action_key=action_key(self.site))
        with ExitStack() as held:
            ctx, job = self.job_context(claim, held)
            controls, core = ctx.controls, ctx.core
            token = controls.token_session()
            lock = controls.Mutex(token)
            try:
                observed = self.check()
                if observed["status"] != "unclaimed":
                    return observed
                nvml = controls.NVML(core.NVML)
                try:
                    resources = core.resources(controls, nvml)
                    check_window(ticket["window"], execution["run_id"])
                    controls.plain(self.root)
                    slots = SpeedSlots(self.slots.checkpoint, lambda _:ticket)
                    claim = slots.claim(self.site["registration_id"], self.site["slot_id"], execution=execution)
                    if claim["status"] != "claimed":
                        return self.check()
                    self.parent.mkdir(parents=True, exist_ok=True)
                    controls.plain(self.parent)
                    original = controls.supervise

                    def supervise(_argv, *args):
                        check_window(ticket["window"], execution["run_id"])
                        return original(self.command(ctx), *args)

                    controls.supervise = supervise
                    directory, terminal = job.launch(ctx, self.site["slot_id"], execution["run_id"],
                                                     token["Windows_session_id"], nvml, resources)
                finally:
                    nvml.close()
            finally:
                mutex = lock.close()
            core.write_new(directory/"run.json", {**terminal, "mutex":mutex})
        result = self.check()
        if result["status"] == "complete":
            slots.record_job(claim, claim["action_key"])
        return result

    def worker(self):
        need(os.environ.get(NONCE), "worker requires original supervisor")
        local_run(self.site, "recording.rework")
        record = self.slots.lookup_execution(self.site)
        need(record and record["job_id"] is None and not self.evidence.get(self.directory.relative_to(self.root).as_posix()),
             "no outstanding managed claim")
        _, job = self.job_context(record)

        def check_current():
            current = json.loads(verified(ENTRY.with_name("audio-speed-bridge.json")))
            managed.checked_ticket(current, self.site, record["ticket"])
            check_window(record["ticket"]["window"], record["execution"]["run_id"])

        job.worker(self.site["slot_id"], check_current)
