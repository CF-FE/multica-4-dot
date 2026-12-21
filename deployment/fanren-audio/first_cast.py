"""Win-native first takes for a pinned single-issue release. No ambient enrollment."""
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from uuid import NAMESPACE_URL, uuid5

ENTRY = Path(__file__).resolve()
if __name__ == "__main__":
    sys.path.insert(0,str(ENTRY.parent))
from first_episode import asset, canonical, compile_profile, digest, load, require, uuid
import first_quota
import first_identity
import first_registry
import managed_voice
import role_cast
import role_source
import role_window

# An enabled release ships its reviewed spec as first-active.json, pinned here by
# its publisher. No CLI, environment variable or operator input may select a pin.
ENROLLED = {}


def installed(issue):
    pin = ENROLLED.get(uuid(issue))
    require(pin and len(ENROLLED)==1, "no approved first-take release for this issue")
    raw = asset(ENTRY.parent,dict(file="first-active.json",sha256=pin))
    spec = load(raw)
    require(spec["issue_id"] == issue and spec["enabled"] is True, "inactive episode")
    import voice_sources
    voice_sources.policy(spec, issue)
    return spec


def binding(config, slot, retry=0):
    require(type(retry) is int and retry in (0,1,2), "invalid attempt")
    issue, = config["episodes"]
    profile = config["episodes"][issue]
    role, = [r for r,g in profile["groups"].items() if slot in g["targets"]]
    group = profile["groups"][role]
    preset, seed = group["voice"].split("/")
    registration = str(uuid5(NAMESPACE_URL, issue+"/role-first/"+profile["freeze_sha256"]+"/"+slot))
    if retry:
        registration = str(uuid5(NAMESPACE_URL, registration+"/retake/"+str(retry)))
    return dict(issue_id=issue,workspace_id=config["workspace_id"],project_id=config["project_id"],
        episode=profile["episode"],directory=profile["directory"],text_version=profile["version"],
        source_sha256=profile["source_sha256"],freeze_sha256=profile["freeze_sha256"],slot_id=slot,
        text_sha256=group["targets"][slot],character_id=role,preset=preset,seed=int(seed),
        units=group["units"][slot],scope_id=group["scope_id"],grant_id=profile["grant"]["id"],
        maximum_attempts=1,registration_id=registration)


def prerequisites(group,slot,pilots=()):
    first, rep = group["first"],group["representative"]
    local = () if slot == first else (first,) if slot == rep else (first,rep)
    return local if slot in pilots else tuple(dict.fromkeys((*pilots,*local)))


def current_project(spec, read):
    # Compare live authority with the reviewed release, never adopt a new lead implicitly.
    if "resource_mandate" in spec:
        grant = spec["resource_mandate"]
        origin = read("issue","get",uuid(grant["issue"]))
        require(origin["id"] == grant["issue"] and origin["project_id"] == spec["project_id"]
                and origin["workspace_id"] == spec["workspace_id"] and not origin.get("archived_at"),
                "foreign resource mandate")
        rows = read("issue","comment","list",origin["id"],"--thread",uuid(grant["comment"]),"--full")
        source, = [r for r in rows if r["id"] == grant["comment"]]
        require(source["issue_id"] == origin["id"] and source["revision"] == 1
                and source["author_type"] == "member" and source["author_id"] == uuid(grant["member"])
                and not source.get("deleted_at") and not source.get("content_truncated")
                and digest(source["content"].encode()) == grant["sha256"], "invalid resource mandate")
    card = read("issue","get",spec["issue_id"])
    project = read("project","get",spec["project_id"])
    require(card["id"] == spec["issue_id"]
            and card["project_id"] == project["id"] == spec["project_id"]
            and card["workspace_id"] == project["workspace_id"] == spec["workspace_id"]
            and not card.get("archived_at") and not project.get("archived_at")
            and project["lead_type"] == "agent" and project["lead_id"] == spec["lead"],
            "project or lead changed")
    if spec.get("base_approvals"):
        require(spec["library_reader"] == spec["lead"], "unappointed Library reader")
    return card


def attest(spec, read):
    # The publisher and the native writer independently check the same frozen
    # episode, registry and all referenced contracts, never a loose voice label.
    require(len({uuid(spec[k]) for k in ("lead","reviewer","writer")})==3,"roles must be distinct")
    pins = {k:v for k,v in spec.items() if k not in ("evidence","selected","decisions")}
    issue = spec["issue_id"]
    if spec.get("base_approvals"):
        require(spec["library_reader"] not in (spec["writer"],spec["reviewer"]),
                "registry reader cannot record or independently review")
        native_note(issue, uuid(spec["evidence"]["library"]), uuid(spec["library_reader"]),
                    first_registry.note(spec), read)
    for role in ("reviewer","lead"):
        note = uuid(spec["evidence"][role])
        expected = "/note\n\nFIRST-INPUTS/1 "+digest(canonical(pins))
        if role == "reviewer" and spec.get("base_approvals") and spec["library_reader"] == spec["lead"]:
            expected += "\nLIBRARY-SOURCE/1 "+digest(canonical(spec["library_origin"]))
        native_note(issue,note,spec[role],expected,read)
    return attest_freeze(spec,read)


def attest_freeze(spec,read):
    frozen = uuid(spec["evidence"]["freeze"])
    origin = uuid(spec["freeze_issue"])
    card = read("issue","get",origin)
    require(card["project_id"]==spec["project_id"] and card["workspace_id"]==spec["workspace_id"]
            and card["id"]==origin and not card.get("archived_at")
            and spec["freeze_attachment"]==spec["text_attachment"], "wrong freeze source")
    # Match artifact.freeze's canonical subject, including the exact native parent.
    subject = dict(operation_id=f'script-freeze/{origin}/{spec["version"]}',resource=spec["freeze_attachment"],
                   version=spec["source"]["sha256"],workspace_id=spec["workspace_id"],project_id=spec["project_id"],
                   issue_id=origin,parent_id=uuid(spec["freeze_parent"]),purpose="internal_script_freeze",
                   script_version=spec["version"])
    key = digest(canonical([spec["project_id"],"artifact.freeze",subject]))
    require(str(uuid5(NAMESPACE_URL,"guard.operation/v1/"+key))==spec["freeze_execution"],
            "wrong freeze execution")
    body = ("SCRIPT-FREEZE/1 "+spec["freeze_execution"]+"\n负责人冻结台本 "+spec["version"]+
            "，仅限内部制作输入。附件 "+uuid(spec["freeze_attachment"])+"，SHA-256 "+spec["source"]["sha256"]+
            "。批准 "+uuid(spec["freeze_approval"])+"，独审 "+uuid(spec["freeze_review"])+
            "。不含领用、录音或发布许可。")
    posted = native_note(origin,frozen,spec["lead"],body,read)
    require(posted["parent_id"]==spec["freeze_parent"], "wrong freeze parent")
    return posted


def review(evidence, issue, prior, decision, author, read):
    # Exact immutable evidence on this Issue from the appointed reviewer/lead.
    require(prior["status"] == "complete" and prior["job"]["actual_exit_code"] == 0
            and prior["job"]["own_job_active_processes_after"] == 0, "unresolved predecessor")
    expected = dict(issue=issue,decision=decision,slot=prior["slot_id"],registration=prior["registration_id"],
                    wav=prior["wav_sha256"],terminal=prior["terminal_sha256"])
    if decision in ("pass","adopt"):
        require(prior["disposition"]=="review_candidate","predecessor is on quality hold")
    native_note(issue,evidence,author,"/note\n\nFIRST-TAKE/1 "+canonical(expected).decode(),read)


def native_note(issue,evidence,author,body,read):
    rows = read("issue","comment","list",issue,"--thread",uuid(evidence),"--full")
    row, = [r for r in rows if r["id"] == evidence]
    require(row["issue_id"] == issue and row["author_type"]=="agent" and row["author_id"]==author
            and row["revision"]==1 and not row.get("deleted_at") and not row.get("content_truncated")
            and row["content"] == body,
            "missing exact predecessor decision")
    run, = [r for r in read("issue","runs",issue) if r["id"]==uuid(row["source_task_id"])]
    require(run["agent_id"]==author and run["status"]=="completed" and run["issue_id"]==issue
            and role_cast.utc(run["started_at"]) <= role_cast.utc(row["created_at"])
            <= role_cast.utc(run["completed_at"]), "unconfirmed decision source")
    return row


def shared_window(read, coords):
    # Use a single snapshot of the original GPU queue. The legacy reader checks
    # one owner at a time; all other owners must have closed their reservations.
    issue = read("issue","get",role_window.SCHEDULE)
    rows = read("issue","comment","list",role_window.SCHEDULE,"--thread",role_window.ROOT,"--full")
    def cached(*args):
        return issue if args[1]=="get" else rows
    owners = set()
    for row in rows:
        require(not row.get("restricted") and not row.get("content_truncated"),"incomplete GPU schedule")
        if role_window.payload(row["content"]):
            require(row["author_type"]=="agent","unknown GPU scheduler")
            owners.add(uuid(row["author_id"]))
    for owner in owners-{coords["owner_id"]}:
        grants, endings = role_window.read_windows(cached,dict(coords,owner_id=owner))
        require(not grants.keys()-endings.keys(),"another owner holds a GPU window")
    return role_window.verify_window(cached,coords)


def check_pair(guard, spec, task, now, claim, action, generation):
    """Preflight the exact pair on the assigned Run without acquiring either ticket."""
    require(action in ("recording.produce","recording.rework") and all(
        claim[k] == generation[k] for k in ("workspace_id","project_id","issue_id","resource","grant_id","operation_id")),
        "different generation target")
    for op, subject in (("recording.claim",claim),(action,generation)):
        actor, token, rules = guard.resolve(op)
        first_identity.verify(spec,actor,task,now,managed_voice.WALL_SECONDS+5)
        require(all(subject[k+"_id"]==actor[k] for k in ("workspace","project","issue")), "foreign slot")
        execution = guard.operation(op,subject,actor["project"])
        matches = [r for r in rules if r["action"] == op and execution in r["executions"]
                   and r["adapter"] == "external_effect"
                   and all(r[k] == actor[k] for k in ("issue","workspace","project","agent"))]
        require(len(matches)==1 and matches[0].get("review_ref"), "missing binding or review for "+op)
        rule, = matches
        route = guard.request(token,dict(mode="route_check",task=task,scope=rule["id"],execution=execution))
        require(route["status"]=="eligible" and route["execution"]==execution and route["scope"]==rule["id"]
                and all(route[k]==rule[k] for k in ("action","candidate","purpose"))
                and route["review"]==uuid(rule["review_ref"]["id"]) and route["review_sha"]==rule["review_ref"]["sha"]
                and all(route["actor"][k]==actor[k] for k in ("agent","issue","workspace","project","task"))
                and route["actor"]["specialist"]==actor["agent"] and route["actor"]["lead"]==spec["lead"],
                "reconcile Guard route for "+op)


class EpisodeCast(role_cast.Cast):
    job_purpose = "episode_first_take"

    def __init__(self, issue, slot, retry=0, execution=None):
        self.spec = spec = installed(issue)
        root = role_cast.ROOT
        require(spec["directory"] == "clou"+str(int(spec["issue_number"]))+"-"+spec["episode"].replace("-","")
                and type(spec["issue_number"]) is int and spec["issue_number"]>0, "invalid issue directory")
        inputs = role_cast.local(root/spec["directory"]/"inputs",root)
        if spec.get("base_approvals"):
            first_registry.binding(spec, inputs)
        profile, self.scope, self.roles = compile_profile(spec, inputs)
        config = dict(workspace_id=spec["workspace_id"],project_id=spec["project_id"],
                      owner=uuid(spec["writer"]),episodes={issue:profile})
        require(len({uuid(spec["reviewer"]),config["owner"],uuid(spec["lead"])})==3,
                "independent reviewer required")
        frozen = binding(config,slot,retry)
        if execution is not None:
            frozen.update({k:uuid(execution[k]) for k in role_cast.EXECUTION})
        super().__init__(frozen,root=root,entry=ENTRY,profiles=config)
        require(not hasattr(self,"original_claim"), "legacy resume not allowed")
        self.retry = retry
        if retry:
            self.job_purpose = "episode_defect_retake"
            self.recording_action = first_quota.REWORK
            ledger = self.folder/role_cast.LEDGER/("retake-"+str(retry))
            self.claim = role_cast.local(ledger/"claims"/slot,root)
            self.output = role_cast.local(ledger/"native"/slot,root)

    def voice_anchor(self):
        ref = self.group["anchor"]
        return self.profile["directory"]+"/inputs/"+ref["file"], ref["sha256"]

    def action_key(self):
        if self.binding["preset"] == "base_fixed_reference":
            # The slot registration, claim directory and quota ledger are shared.
            return f'{self.binding["registration_id"]}/{self.slot}/generate_voice_clone/1'
        return super().action_key()

    def native_profile(self, held=None):
        spec = installed(self.binding["issue_id"])
        if spec.get("base_approvals"):
            first_registry.binding(spec, self.folder/"inputs")
        require(spec == self.spec and compile_profile(spec,self.folder/"inputs") ==
                (self.profile,self.scope,self.roles), "release or evidence changed")
        episode = SimpleNamespace(SCOPE=self.scope, FIRST_SHA=self.profile["freeze_sha256"],
                                  ROLES=self.roles, engine=role_source)
        role = self.roles[self.scope["rows"][self.turn]["speaker"]]
        options = {}
        if "base" in role:
            from first_reference import runtime_input
            options["base"] = runtime_input(self.folder/"inputs", role["base"])
        return episode, managed_voice.load_context(self.scope["rows"],
                    digest(Path(managed_voice.__file__).read_bytes()),held,**options)

    def plan_generation(self, original, text, intent):
        if "direction_schema" not in original:
            return super().plan_generation(original,text,intent)
        import first_direction
        plan = first_direction.project(original,text,intent,self.binding["units"],self.pace_context())
        first_direction.match(original["turn_plans"], self.slot, plan)
        return plan

    def native_job(self, profile, claim, *, plan_new=False, plan_only=False):
        result = super().native_job(profile,claim,plan_new=plan_new,plan_only=plan_only)
        if not plan_only:
            role = self.roles[self.scope["rows"][self.turn]["speaker"]]
            if "turn_plans" in role:
                import first_direction
                first_direction.match(role["turn_plans"], self.slot, claim["generation_plan"])
        if plan_new and not plan_only and "voice_register" in self.spec:
            import guard_writer
            check_pair(guard_writer,self.spec,self.execution["run_id"],self.clock(),
                       self.claim_subject(),self.recording_action,result[1].subject(self.slot))
        return result

    def read(self,*args):
        raw = subprocess.check_output([os.environ["MULTICA_CLI_PATH"],"--workspace-id",
            self.spec["workspace_id"],*args,"--output","json"],timeout=20)
        return load(raw)

    def check_actor(self,action):
        import guard_writer
        actor, _, _ = guard_writer.resolve(action)
        first_identity.verify(self.spec, actor, self.execution["run_id"], self.clock(),
                              managed_voice.WALL_SECONDS + 5)

    def prior(self,slot,attempt,decision,read):
        issue = self.binding["issue_id"]
        prior = EpisodeCast(issue,slot,attempt).observed()
        receipt = self.spec["decisions"][slot][str(attempt)]
        review(receipt["review"],issue,prior,decision,self.spec["reviewer"],read)
        if decision=="pass":
            review(receipt["adoption"],issue,prior,"adopt",self.spec["lead"],read)

    def live(self):
        self.check_actor("recording.claim")
        issue = self.binding["issue_id"]
        if self.spec.get("base_approvals"):
            writer = self.read("agent","get",self.spec["writer"])
            require(writer["id"] == self.spec["writer"] and writer["workspace_id"] == self.spec["workspace_id"]
                    and writer["runtime_id"] == self.spec["writer_runtime"] and not writer.get("archived_at")
                    and writer["permission_mode"] == "private" and not writer.get("invocation_targets")
                    and writer["max_concurrent_tasks"] == 1, "writer scope drift")
            first_registry.binding(self.spec, self.folder/"inputs")
        card = current_project(self.spec, self.read)
        require(card["identifier"]=="CLOU-"+str(self.spec["issue_number"])
                and card["assignee_type"]=="agent" and card["assignee_id"]==self.spec["writer"]
                and card["status"]=="in_progress" and card["blocked_count"]==0,
                "not the active assigned writer")
        # Local to this check only. Never carry a pre-claim snapshot across a
        # Guard call or use a partial thread for a different card or schedule.
        comments = runs = None
        def evidence(*args):
            nonlocal comments, runs
            if args[:4] == ("issue","comment","list",issue) and "--roots-only" not in args:
                if comments is None:
                    comments = self.read("issue","comment","list",issue,"--full")
                    require(isinstance(comments,list) and all(c["issue_id"]==issue and
                            not any(c.get(k) for k in ("restricted","thread_folded","folded_count",
                                                      "content_truncated")) for c in comments),
                            "incomplete issue comments")
                return comments
            if args == ("issue","runs",issue):
                if runs is None:
                    runs = self.read(*args)
                    require(isinstance(runs,list) and all(r["issue_id"]==issue and not r.get("restricted")
                            for r in runs),"incomplete issue runs")
                return runs
            return self.read(*args)

        attest(self.spec,evidence)
        from voice_catalog import check_release
        check_release(self.spec, self.folder/"inputs", evidence)
        if self.retry:
            self.prior(self.slot,self.retry-1,"defect",evidence)
        for slot in prerequisites(self.group,self.slot,self.profile["pilot_slots"]):
            self.prior(slot,self.spec["selected"][slot],"pass",evidence)
        coords = dict(self.binding,**self.execution,owner_id=self.spec["writer"])
        note, = [c for c in evidence("issue","comment","list",issue,"--full")
                 if c["id"]==coords["dispatch_id"]]
        expected = {k:v for k,v in coords.items() if k!="dispatch_id"}
        require(note["issue_id"]==issue and note["author_id"]==self.spec["writer"]
                and note["author_type"]=="agent" and note["source_task_id"]==coords["run_id"]
                and note["revision"]==1 and not note.get("deleted_at")
                and note["content"]=="/note\nFANREN-ROLE-DISPATCH/1 "+json.dumps(expected,sort_keys=True),
                "missing exact Win dispatch")
        return dict(coords,window=shared_window(self.read,coords),
                    verified_at=self.clock().isoformat())

    def protected(self,action,effect):
        require(action=="recording.claim","unexpected claim")
        def debit():
            self.live()
            first_quota.reserve(self.folder,self.binding,self.recording_action,
                                managed_voice.WALL_SECONDS,self.spec["limits"])
            return effect()
        # Guard consumes before entering debit. A crash or an unverified reply
        # must block ALL later claims, even if the SQLite debit never ran.
        pending = self.pending_path()
        intent = dict(binding=self.binding, execution=self.execution, subject=self.claim_subject())
        managed_voice.write_new(pending,intent)
        result = super().protected(action,debit)
        require(load(pending.read_bytes())==intent,"claim reconciliation required")
        return result

    def pending_path(self):
        return role_cast.local(self.folder/"first-claim.pending.json",self.root)

    def ensure_ready(self):
        require(not self.pending_path().exists(), "reconcile previous Guard claim")

    def check_worker(self,ticket):
        require("continuation" not in ticket,"wrong path")
        self.check_actor(self.recording_action)
        require(self.live()["window"]==ticket["window"],"GPU window changed")
        super().check_worker(ticket)

    def command(self,ctx,worker_entry,*,historical=False):
        require(not historical,"legacy command not allowed")
        return [*super().command(ctx,worker_entry),str(self.retry)]

    def plan(self):
        # Identical subjects to the actual Guard checks. No Job or consumption.
        self.ensure_ready()
        require(self.observed()["status"]=="unclaimed","reconcile previous attempt")
        totals = first_quota.preview(self.folder,self.binding,self.recording_action,
                                     managed_voice.WALL_SECONDS,self.spec["limits"])
        subject = self.native_job(self.native_profile(),{},plan_new=True,plan_only=True)
        return {"recording.claim":[self.claim_subject()],self.recording_action:[subject],
                "projected":totals,"execution_permitted":False}

    def preflight(self):
        """Inspect the assigned slot in its real Run. Does not claim, reserve or generate."""
        import guard_writer
        self.ensure_ready()
        self.live()
        plan = self.plan()
        claim, = plan["recording.claim"]
        generation, = plan[self.recording_action]
        check_pair(guard_writer, self.spec, self.execution["run_id"], self.clock(),
                   claim, self.recording_action, generation)
        self.ensure_ready()
        return dict(slot=self.slot, action=self.recording_action, projected=plan["projected"],
                    routes="observed_eligible", reserved=False, execution_permitted=False)

    def submit(self):
        previous = self.observed()
        if previous["status"]!="unclaimed":
            return previous
        self.ensure_ready()
        first_quota.preview(self.folder,self.binding,self.recording_action,
                            managed_voice.WALL_SECONDS,self.spec["limits"])
        result=super().submit(self.live)
        if result["status"]=="complete" and result["run_id"]==self.execution["run_id"]:
            pending = self.pending_path()
            intent = dict(binding=self.binding, execution=self.execution, subject=self.claim_subject())
            require(load(pending.read_bytes())==intent,"claim reconciliation required")
            pending.unlink()
        return result


def pilot_plan(issue, first_slot, task):
    """Build the two fixed native subject lists once. No new attempts, grants or tickets."""
    import guard_writer
    from datetime import datetime, timezone
    spec = installed(issue)
    actions = ("recording.claim", first_quota.PRODUCE)
    for action in actions:
        actor, _, _ = guard_writer.resolve(action)
        first_identity.verify(spec, actor, uuid(task), datetime.now(timezone.utc), managed_voice.WALL_SECONDS+5)
    lead_slot = EpisodeCast(issue, first_slot)
    require(lead_slot.spec == spec, "release changed")
    slots = lead_slot.profile["pilot_slots"]
    require(0 < len(slots) <= 64 and slots[0] == first_slot and len(set(slots)) == len(slots)
            and spec["enabled"] is True, "expected complete pilot roster")
    card = current_project(spec,lead_slot.read)
    require(card["assignee_type"]=="agent" and card["assignee_id"]==spec["writer"]
            and card["status"]=="in_progress" and card["blocked_count"]==0, "not assigned")
    lists = {action:[] for action in actions}
    projected = None
    for slot in slots:
        item = lead_slot if slot == first_slot else EpisodeCast(issue,slot)
        require(item.spec == spec and item.profile == lead_slot.profile, "pilot release changed")
        plan = item.plan()
        if projected is None:
            projected = plan["projected"]
        require(plan["projected"] == projected, "quota changed during pilot preparation")
        claim, = plan["recording.claim"]
        generation, = plan[first_quota.PRODUCE]
        require(claim == item.claim_subject() and claim["resource"] == slot and
                all(claim[key] == generation[key] for key in
                    ("resource","operation_id","issue_id","project_id","workspace_id","grant_id")),
                "pilot subject mismatch")
        for action in actions:
            lists[action].extend(plan[action])
    # Each plan independently projected one more attempt from the same snapshot.
    unit = dict(first=1, rework=0, claims=1, calls=1, gpu_seconds=managed_voice.WALL_SECONDS)
    demand = {key: cost * len(slots) for key, cost in unit.items()}
    for key, cost in unit.items():
        require(projected[key] + cost * (len(slots)-1) <= spec["limits"][key],
                "pilot group exceeds local estimate")
    candidates = {}
    for action, subjects in lists.items():
        ids = sorted(guard_writer.operation(action,s,spec["project_id"]) for s in subjects)
        require(len(set(ids))==len(slots), "duplicate operation")
        candidates[action] = digest(canonical(ids))
    lead_slot.ensure_ready()
    return dict(subjects=lists, candidates=candidates, projected_demand=demand,
                reserved=False, execution_permitted=False)


def worker(issue,slot,grant,retry):
    require(os.environ.get(role_cast.NONCE),"supervised worker required")
    obj=EpisodeCast(issue,slot,retry)
    attempt=load(role_cast.local(obj.claim/"attempt.json",obj.root).read_bytes())
    ticket=attempt["ticket"]
    require(ticket["grant_id"]==grant==obj.binding["grant_id"] and "continuation" not in ticket,
            "worker grant changed")
    obj.bind_execution(ticket)
    obj.worker()


if __name__=="__main__":
    require(os.name=="nt" and sys.flags.isolated and sys.dont_write_bytecode,"managed Windows only")
    mode,issue,slot,*rest=sys.argv[1:]
    if mode=="_worker":
        grant,attempt=rest
        worker(issue,slot,grant,int(attempt))
    elif mode=="pilot-plan":
        task, = rest
        print(canonical(pilot_plan(issue,slot,task)).decode())
    elif mode in ("plan","observe"):
        attempt,=rest
        obj=EpisodeCast(issue,slot,int(attempt))
        print(json.dumps(obj.plan() if mode=="plan" else obj.observed()))
    else:
        require(mode in ("record","preflight"),"invalid mode")
        attempt,run,window,dispatch=rest
        obj=EpisodeCast(issue,slot,int(attempt),dict(run_id=run,window_id=window,dispatch_id=dispatch))
        print(json.dumps(obj.preflight() if mode=="preflight" else obj.submit(),ensure_ascii=True))
