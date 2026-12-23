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
    if "segments" in spec:
        require(spec.get("dispatch_pins") and spec.get("supply_receipt"), "missing sealed dispatch roster")
    return spec


def managed_workspace(spec):
    return spec["issue_id"]==role_window.FIRST_ISSUE or "dispatch_pins" in spec


def work_root(spec,*,history=False):
    if spec["issue_id"]==role_window.FIRST_ISSUE:
        # Never put worker inputs or outputs in the service's protected ledger tree.
        import first_workspace as ws
        from first_bridge import SCHEDULER
        reader=getattr(SCHEDULER,"worker_root",None)
        require(callable(reader) and spec.get("enabled") is True,
                "no independently approved worker workspace")
        proof=reader(spec["issue_id"],history=history)
        require(proof["release"]==digest(canonical(spec)) and proof["history"] is history
                and proof["receipt_id"]=="4dad7ef9-f664-4865-aba9-f0b91f233c15"
                and proof["isolated"] is True, "unverified worker workspace")
        root=Path(proof["root"])
        ws._stat(root,True)
        require(not root.is_relative_to(ws.ROOT) and not ws.ROOT.is_relative_to(root),
                "worker and service roots overlap")
        return root
    if managed_workspace(spec):
        import first_workspace
        return first_workspace.root(spec,history=history)
    return role_cast.ROOT


def registration_id(issue, freeze, slot, retry):
    require(type(retry) is int and retry in (0,1,2), "invalid attempt")
    key = str(uuid5(NAMESPACE_URL, issue+"/role-first/"+freeze+"/"+slot))
    return str(uuid5(NAMESPACE_URL, key+"/retake/"+str(retry))) if retry else key


def input_window(spec,slot,retry,execution):
    import first_join
    require(execution is not None,"current dispatch and window required for input access")
    run,window,dispatch = (uuid(execution[key]) for key in role_cast.EXECUTION)
    first_join._actor(spec,run)
    import first_bridge
    worker_read=getattr(first_bridge.SCHEDULER,"worker_window",None)
    if callable(worker_read) and spec["issue_id"]==role_window.FIRST_ISSUE:
        coords=dispatch_fields(spec,slot,retry,run,window)
        verified=worker_read(spec,execution)
        require(verified["id"]==window and verified["run_id"]==run and verified["slot_id"]==slot,
                "different checked parent window")
    else:
        coords = first_join._window(spec,run,window,dispatch)
    if "dispatch_pins" in spec:
        require(canonical(coords)==canonical(dispatch_fields(spec,slot,retry,run,window)),
                "different approved dispatch")
    freeze = spec["freeze"]["sha256"]
    require(coords["slot_id"]==slot and coords["freeze_sha256"]==freeze
            and coords["grant_id"]==spec["grant_id"]
            and coords["registration_id"]==registration_id(spec["issue_id"],freeze,slot,retry),
            "input window for different slot or attempt")
    return coords


def slot_details(config, slot):
    issue, = config["episodes"]
    profile = config["episodes"][issue]
    part = profile.get("segments",{}).get("parts",{}).get(slot)
    target = part["parent"]["id"] if part else slot
    role, = [r for r,g in profile["groups"].items() if target in g["targets"]]
    group = profile["groups"][role]
    preset, seed = group["voice"].split("/")
    ticket = dict(issue_id=issue,workspace_id=config["workspace_id"],project_id=config["project_id"],
        episode=profile["episode"],directory=profile["directory"],text_version=profile["version"],
        source_sha256=profile["source_sha256"],freeze_sha256=profile["freeze_sha256"],slot_id=slot,
        text_sha256=group["targets"][target],character_id=role,preset=preset,seed=int(seed),
        units=group["units"][target],scope_id=group["scope_id"],maximum_attempts=1)
    if part:
        require(part["slot"]["id"] == slot and part["parent"]["sha256"] == ticket["text_sha256"]
                and part["projection"] == profile["segments"]["projection"]
                and preset == "base_fixed_reference", "different segment parent or projection")
        ticket.update(segment=part, units=part["units"], text_sha256=part["slot"]["sha256"])
    return ticket


def binding(config, slot, retry=0):
    ticket = slot_details(config,slot)
    issue = ticket["issue_id"]
    return dict(ticket,grant_id=config["episodes"][issue]["grant"]["id"],
                registration_id=registration_id(issue,ticket["freeze_sha256"],slot,retry))


def slot_inputs(spec, groups, division):
    """No grant, task or resource assumptions. Preserve the exact per-slot binding used by the worker."""
    profile = dict(groups=groups,segments=division,episode=spec["episode"],directory=spec["directory"],
                   version=spec["version"],source_sha256=spec["tsv"]["sha256"],freeze_sha256=spec["freeze"]["sha256"])
    config = dict(workspace_id=spec["workspace_id"],project_id=spec["project_id"],episodes={spec["issue_id"]:profile})
    slots = [slot for group in groups.values() for slot in group["targets"]]
    require(len(slots)==len(set(slots))==spec["count"], "duplicate or missing parent")
    parts = division["parts"]
    parents = {part["parent"]["id"] for part in parts.values()}
    require(len(parents)==1 and parents.issubset(slots) and len(parts)==2 and not set(parts).intersection(slots),
            "incorrect split scope")
    return {slot:slot_details(config,slot) for slot in sorted((set(slots)-parents)|set(parts))}


def roster(spec, groups, division):
    return {slot:slot_pin(view) for slot,view in slot_inputs(spec,groups,division).items()}


def slot_pin(ticket):
    # The release separately pins the real grant. A retry changes only the registration.
    return digest(canonical({k:v for k,v in ticket.items() if k not in ("registration_id","grant_id")}))


def dispatch_fields(spec,slot,retry,run,window=None,*,ticket=None):
    """No transcript, scene direction or model request is needed to identify the authorized slot."""
    import re
    pins = spec["dispatch_pins"]
    require(spec["enabled"] is True and slot in pins and re.fullmatch("[0-9a-f]{64}",pins[slot]),
            "missing approved slot")
    freeze = spec["freeze"]["sha256"]
    coords = dict(workspace_id=uuid(spec["workspace_id"]),project_id=uuid(spec["project_id"]),
                  issue_id=uuid(spec["issue_id"]),owner_id=uuid(spec["writer"]),grant_id=uuid(spec["grant_id"]),
                  slot_id=slot,freeze_sha256=freeze,binding_sha256=pins[slot],run_id=uuid(run),
                  registration_id=registration_id(spec["issue_id"],freeze,slot,retry))
    if window is not None:
        coords["window_id"] = uuid(window)
    if ticket is not None:
        require(slot_pin(ticket)==pins[slot] and all(ticket[k]==coords[k] for k in
                ("registration_id","grant_id","slot_id","issue_id","workspace_id","project_id","freeze_sha256")),
                "compiled slot differs from dispatch")
    return coords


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
    import first_handoff
    if "dispatch_pins" in spec:
        first_handoff.mandate(spec,read)
    issue = spec["issue_id"]
    if spec.get("base_approvals"):
        require(spec["library_reader"] not in (spec["writer"],spec["reviewer"]),
                "registry reader cannot record or independently review")
        native_note(issue, uuid(spec["evidence"]["library"]), uuid(spec["library_reader"]),
                    first_registry.note(spec), read)
    for role in ("reviewer","lead"):
        note = uuid(spec["evidence"][role])
        expected = first_handoff.note(spec,role)
        row = native_note(issue,note,spec[role],expected,read)
        if role=="reviewer" and spec.get("base_approvals") and "voice_register" in spec:
            first_registry.verify_review(spec,read,row)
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
    if coords["issue_id"]==role_window.FIRST_ISSUE:
        from first_bridge import verify
        return verify(read,coords)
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


def check_pair(guard, spec, task, now, claim, action, generation, *, claim_prepared=False):
    """Preflight the exact pair on the assigned Run without acquiring either ticket."""
    require(action in ("recording.produce","recording.rework") and all(
        claim[k] == generation[k] for k in ("workspace_id","project_id","issue_id","resource","grant_id","operation_id")),
        "different generation target")
    for op, subject in (("recording.claim",claim),(action,generation)):
        if claim_prepared and op=="recording.claim":
            continue  # The original writer owns the prepared claim; do not test it as a fresh one.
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

    def __init__(self, issue, slot, retry=0, execution=None, prerequisite_for=None):
        self.spec = spec = installed(issue)
        require(spec["directory"] == "clou"+str(int(spec["issue_number"]))+"-"+spec["episode"].replace("-","")
                and type(spec["issue_number"]) is int and spec["issue_number"]>0, "invalid issue directory")
        dispatch = None
        self.prerequisite_for = prerequisite_for
        if "segments" in spec:
            # Only internal predecessor checks inherit their consumer's original window.
            target, attempt = prerequisite_for or (slot,retry)
            dispatch = input_window(spec,target,attempt,execution)
        require(not managed_workspace(spec) or dispatch is not None,"missing supervised input window")
        root = work_root(spec)
        from first_episode import T001_RELEASE,T001_SLOT,narrator_profile
        self.narrator_only = digest(canonical(spec)) == T001_RELEASE
        if self.narrator_only:
            require(slot==T001_SLOT and retry==0 and prerequisite_for is None,
                    "single narrator take only")
            inputs=role_cast.local(root/("first-supply-"+issue+"-v2"),root)
        else:
            inputs=role_cast.local(root/spec["directory"]/"inputs",root)
        self.inputs=inputs
        if spec.get("base_approvals"):
            first_registry.binding(spec, inputs)
        profile, self.scope, self.roles = (narrator_profile(spec,inputs,slot,retry)
             if self.narrator_only else compile_profile(spec,inputs))
        config = dict(workspace_id=spec["workspace_id"],project_id=spec["project_id"],
                      owner=uuid(spec["writer"]),episodes={issue:profile})
        require(len({uuid(spec["reviewer"]),config["owner"],uuid(spec["lead"])})==3,
                "independent reviewer required")
        if dispatch is not None:
            expected = dict(binding(config,target,attempt),run_id=execution["run_id"],
                            window_id=execution["window_id"],owner_id=spec["writer"])
            if "dispatch_pins" in spec:
                dispatch_fields(spec,target,attempt,execution["run_id"],execution["window_id"],
                                ticket=binding(config,target,attempt))
            else:
                require(canonical(dispatch)==canonical(expected),"input dispatch differs from frozen slot")
            if prerequisite_for:
                group = profile["groups"][expected["character_id"]]
                allowed = prerequisites(group,target,profile["pilot_slots"])
                if "segment" in expected and expected["segment"]["slot"]["start"]:
                    allowed += (expected["segment"]["sibling"]["id"],)
                require((slot==target and attempt==retry+1) or
                        (slot in allowed and spec["selected"][slot]==retry),
                        "not a selected predecessor")
        frozen = binding(config,slot,retry)
        if execution is not None:
            frozen.update({k:uuid(execution[k]) for k in role_cast.EXECUTION})
        self.retry = retry
        super().__init__(frozen,root=root,entry=ENTRY,profiles=config)
        require(not hasattr(self,"original_claim"), "legacy resume not allowed")
        import first_bridge
        self.retained = self.narrator_only and getattr(first_bridge.SCHEDULER,"retained",False)
        if self.retained:
            import t001_carry as old
            require(execution and old.target(dict(self.binding,**execution,owner_id=spec["writer"]))
                    and self.retry==0 and slot==old.SLOT,"bad carry")
            ledger = self.folder/role_cast.LEDGER/("carry-"+execution["run_id"])
            self.claim = role_cast.local(ledger/"claims"/slot,root)
            self.output = role_cast.local(ledger/"native"/slot,root)
        if retry:
            self.job_purpose = "episode_defect_retake"
            self.recording_action = first_quota.REWORK
            ledger = self.folder/role_cast.LEDGER/("retake-"+str(retry))
            self.claim = role_cast.local(ledger/"claims"/slot,root)
            self.output = role_cast.local(ledger/"native"/slot,root)

    def segment_binding(self, issue, slot):
        expected = binding(self.profiles,slot,self.retry)
        require(self.binding == {k:expected[k] for k in role_cast.FROZEN}, "different segment identity")
        part = self.binding["segment"] = expected["segment"]
        return dict(parent=part["parent"]["id"], text_sha256=part["slot"]["sha256"],
                    units=part["units"]), expected["grant_id"]

    def check_slot(self):
        require(self.prerequisite_for is None, "predecessor access is read-only")
        # Keep original whole-turn history observable. Never start or replay it under a split release.
        require(all(p["parent"]["id"] != self.slot
                    for p in self.profile.get("segments",{}).get("parts",{}).values()),
                "whole turn replaced by approved segments")

    def voice_anchor(self):
        ref = self.group["anchor"]
        if getattr(self,"narrator_only",False):
            return str(self.inputs.relative_to(self.root)/ref["file"]),ref["sha256"]
        return self.profile["directory"]+"/inputs/"+ref["file"], ref["sha256"]

    def pace_context(self):
        if not managed_workspace(self.spec):
            return super().pace_context()
        import first_direction
        raw=asset(ENTRY.parent,dict(file="project-policy.json",sha256=first_direction.POLICY_PIN))
        return first_direction.context(raw)

    def action_key(self):
        if self.binding["preset"] == "base_fixed_reference":
            # The slot registration, claim directory and quota ledger are shared.
            return f'{self.binding["registration_id"]}/{self.slot}/generate_voice_clone/1'
        return super().action_key()

    def native_profile(self, held=None):
        spec = installed(self.binding["issue_id"])
        require(self.root==work_root(spec), "recording workspace changed")
        if spec.get("base_approvals"):
            first_registry.binding(spec, self.inputs)
        from first_episode import narrator_profile
        current = (narrator_profile(spec,self.inputs,self.slot,self.retry)
                   if self.narrator_only else compile_profile(spec,self.inputs))
        require(spec == self.spec and current ==
                (self.profile,self.scope,self.roles), "release or evidence changed")
        episode = SimpleNamespace(SCOPE=self.scope, FIRST_SHA=self.profile["freeze_sha256"],
                                  ROLES=self.roles, engine=role_source)
        role = self.roles[self.scope["rows"][self.turn]["speaker"]]
        options = {}
        if "base" in role:
            from first_reference import runtime_input
            options["base"] = runtime_input(self.inputs, role["base"])
        return episode, managed_voice.load_context(self.scope["rows"],
                    digest(Path(managed_voice.__file__).read_bytes()),held,**options)

    def plan_generation(self, original, text, intent):
        if self.part:
            plan = super().plan_generation(original,text,intent)
            require(digest(canonical(plan)) == self.binding["segment"]["plan_sha256"],
                    "unreviewed segment plan")
            return plan
        if "direction_schema" not in original:
            return super().plan_generation(original,text,intent)
        import first_direction
        plan = first_direction.project(original,text,intent,self.binding["units"],self.pace_context())
        first_direction.match(original["turn_plans"], self.slot, plan)
        return plan

    def native_job(self, profile, claim, *, plan_new=False, plan_only=False):
        if plan_new:
            self.check_slot()
        if self.part:
            part = self.binding["segment"]
            if not plan_only:
                require(claim["ticket"]["segment"] == part, "segment ticket mismatch")
            if not plan_new:
                require(digest(canonical(claim["generation_plan"])) == part["plan_sha256"],
                        "segment replay mismatch")
        result = super().native_job(profile,claim,plan_new=plan_new,plan_only=plan_only)
        if not plan_only:
            role = self.roles[self.scope["rows"][self.turn]["speaker"]]
            if "turn_plans" in role:
                import first_direction
                first_direction.match(role["turn_plans"], self.slot, claim["generation_plan"])
        if plan_new and not plan_only and "voice_register" in self.spec:
            import guard_writer
            generation=result[1].subject(self.slot)
            if managed_workspace(self.spec):
                import first_pair
                first_pair.require_subjects(self,guard_writer,self.claim_subject(),generation,
                                            claim_prepared=getattr(self,"retained",False))
                self._generation=dict(generation)
            else:
                check_pair(guard_writer,self.spec,self.execution["run_id"],self.clock(),
                           self.claim_subject(),self.recording_action,generation)
            if self.part:
                claim["generation_subject"] = result[1].subject(self.slot)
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
        args = (self.execution,(self.slot,self.retry)) if "segments" in self.spec else ()
        prior = EpisodeCast(issue,slot,attempt,*args).observed()
        receipt = self.spec["decisions"][slot][str(attempt)]
        review(receipt["review"],issue,prior,decision,self.spec["reviewer"],read)
        if decision=="pass":
            review(receipt["adoption"],issue,prior,"adopt",self.spec["lead"],read)

    def live(self):
        self.check_actor("recording.claim")
        require(self.root==work_root(self.spec),"unverified active recording workspace")
        issue = self.binding["issue_id"]
        if self.spec.get("base_approvals"):
            writer = self.read("agent","get",self.spec["writer"])
            require(writer["id"] == self.spec["writer"] and writer["workspace_id"] == self.spec["workspace_id"]
                    and writer["runtime_id"] == self.spec["writer_runtime"] and not writer.get("archived_at")
                    and writer["permission_mode"] == "private" and not writer.get("invocation_targets")
                    and writer["max_concurrent_tasks"] == 1, "writer scope drift")
            first_registry.binding(self.spec, self.inputs)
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
        check_release(self.spec, getattr(self,"inputs",self.folder/"inputs"), evidence)
        if self.retry:
            self.prior(self.slot,self.retry-1,"defect",evidence)
        needed = prerequisites(self.group,self.slot,self.profile["pilot_slots"])
        if "segment" in self.binding and self.binding["segment"]["slot"]["start"]:
            needed += (self.binding["segment"]["sibling"]["id"],)
        for slot in needed:
            self.prior(slot,self.spec["selected"][slot],"pass",evidence)
        coords = dict(self.binding,**self.execution,owner_id=self.spec["writer"])
        note, = [c for c in evidence("issue","comment","list",issue,"--full")
                 if c["id"]==coords["dispatch_id"]]
        expected = {k:v for k,v in coords.items() if k!="dispatch_id"}
        if "dispatch_pins" in self.spec:
            expected = dispatch_fields(self.spec,self.slot,self.retry,coords["run_id"],coords["window_id"],
                                       ticket=self.binding)
        require(note["issue_id"]==issue and note["author_id"]==self.spec["writer"]
                and note["author_type"]=="agent" and note["source_task_id"]==coords["run_id"]
                and note["revision"]==1 and not note.get("deleted_at")
                and note["content"]=="/note\nFANREN-ROLE-DISPATCH/1 "+json.dumps(expected,sort_keys=True),
                "missing exact Win dispatch")
        projection=expected if "dispatch_pins" in self.spec else coords
        if getattr(self,"retained",False):
            import t001_carry as old
            coords["previous_claim"]=old.LINK
        return dict(coords,window=shared_window(self.read,projection),
                    verified_at=self.clock().isoformat())

    def _ledger_key(self, intent):
        import first_supervision, guard_writer
        return dict(identity=first_supervision.start_identity(self),
                    execution=uuid(guard_writer.operation("recording.claim", intent["subject"],
                                                         self.spec["project_id"])),
                    intent_sha256=digest(canonical(intent)), action=self.recording_action,
                    generation_sha256=digest(canonical(self._generation)))

    def _ledger_check(self, key, phase, *, transition=False):
        # Only send coordinates and digests. The service must verify native
        # authority, independent Guard/Job state and original ledger itself.
        import first_supervision
        provider = first_supervision.source()
        require(callable(getattr(provider,"ledger_transition",None))
                and callable(getattr(provider,"ledger_readback",None)), "missing ledger provider")
        intent = dict(binding=self.binding, execution=self.execution, subject=self.claim_subject())
        if getattr(self,"retained",False):
            import t001_carry as old
            require(phase=="complete" or (phase=="debited" and not transition),"no further debits")
            intent["execution"]=old.PREVIOUS
        require(self._ledger_key(intent)==key, "changed claim identity")
        expected = dict(key=key,phase=phase)
        if transition:
            require(provider.ledger_transition(load(canonical(key)),phase)==expected,
                    "unknown ledger transition; reconcile original")
        require(provider.ledger_readback(load(canonical(key)))==expected,
                "unconfirmed ledger state; reconcile original")

    def submit_retained(self):
        """Only the one already-debited claim. Never re-enter the first-claim flow."""
        import t001_carry as old
        require(self.retained and self.retry==0 and self.slot==old.SLOT and
                self.recording_action==first_quota.PRODUCE and self.observed()["status"]=="unclaimed",
                "occupied continuation")
        self.check_slot()
        result=role_cast.Cast.submit(self,self.live)
        require(result["status"]=="complete" and result["run_id"]==self.execution["run_id"],
                "unsettled generation")
        self._ledger_check(self._debit_key,"complete",transition=True)
        return result

    def retain_claim(self,reserve,ctx,serial,session,resources,claim):
        import first_supervision,t001_carry as old
        _,actor,_,_,subject,execution=serial.preflight(self.slot)
        require(execution==old.PRODUCE and subject==self._generation and actor["task"]==self.execution["run_id"]
                and actor["task"]!=old.RUN and not hasattr(self,"_launch_inputs"),"wrong retained claim")
        self._debit_key=self._ledger_key(dict(binding=self.binding,execution=old.PREVIOUS,subject=self.claim_subject()))
        self._launch_inputs=ctx,serial,session,resources,canonical(claim)
        try:
            self._launch_once=first_supervision.claim_start(self)
        finally:
            del self._launch_inputs
        self._ledger_check(self._debit_key,"debited")
        # This local callback only creates the new attempt metadata; it
        # contains no Guard, ledger reservation or first-claim call.
        reserve()

    def reserve_claim(self,reserve,ctx,serial,session,resources,claim):
        if getattr(self,"retained",False):
            return self.retain_claim(reserve,ctx,serial,session,resources,claim)
        import first_supervision
        if (self.spec["issue_id"] != role_window.FIRST_ISSUE
                or not first_supervision.attended(first_supervision.start_identity(self))):
            return super().reserve_claim(reserve,ctx,serial,session,resources,claim)
        require(not hasattr(self,"_launch_inputs"),"already staging")
        self._launch_inputs = ctx,serial,session,resources,canonical(claim)
        try:
            self.protected("recording.claim",reserve)
        finally:
            del self._launch_inputs

    def stage_worker(self,stage,identity):
        import guard_writer
        ctx,serial,session,resources,claim = self._launch_inputs
        actor,_,_ = guard_writer.resolve("recording.claim")
        first_identity.verify(self.spec,actor,identity["run_id"],self.clock(),managed_voice.WALL_SECONDS+5)
        frozen,env = serial.prepare_local(ctx,self.slot,identity["run_id"],session,resources,actor)
        # This callback runs in the writer. The service never receives env or the request.
        stage(self,identity,self.command(ctx,str(self.entry)),env,self.entry.parent)
        self._staged = frozen,claim

    def protected(self,action,effect):
        require(action=="recording.claim","unexpected claim")
        remote = self.spec["issue_id"] == role_window.FIRST_ISSUE
        intent = dict(binding=self.binding, execution=self.execution, subject=self.claim_subject())
        if remote:
            import first_supervision
            self.ensure_ready()
            self.__dict__.pop("_launch_once", None)
            provider=first_supervision.source()
            require(callable(getattr(provider,"ledger_transition",None))
                    and callable(getattr(provider,"ledger_readback",None)), "missing ledger provider")
            key=self._ledger_key(intent)
            reservation = first_supervision.claim_start(self)
            self._ledger_check(key,"preparing",transition=True)
        else:
            pending = self.pending_path()
            managed_voice.write_new(pending,intent)

        def debit():
            self.live()
            if remote:
                self._ledger_check(key,"debited",transition=True)
            else:
                first_quota.reserve(self.folder,self.binding,self.recording_action,
                                    managed_voice.WALL_SECONDS,self.spec["limits"],existing=managed_workspace(self.spec))
            return effect()

        if managed_workspace(self.spec):
            import first_pair,guard_writer
            generation=self._generation
            prepared=False
            def recheck(rule,op):
                nonlocal prepared
                require(rule["action"]==action and op==guard_writer.operation(action,intent["subject"],
                        self.spec["project_id"]), "changed pending claim")
                if remote:
                    self._ledger_check(key,"preparing")
                else:
                    require(load(pending.read_bytes())==intent,"changed pending claim")
                first_pair.require_subjects(self,guard_writer,intent["subject"],generation,claim_prepared=prepared)
                if remote and first_supervision.attended(key["identity"]):
                    stage = "prepared" if prepared else "preparing"
                    require(provider.before_claim(dict(key["identity"]),stage)==
                            dict(identity=key["identity"],stage=stage), "unverified suspended worker")
                prepared=True
            result=guard_writer._execute(action,intent["subject"],None,debit,recheck=recheck)
        else:
            result = super().protected(action,debit)
        if remote:
            self._ledger_check(key,"debited")
            self._debit_key = key
            self._launch_once = reservation
        else:
            require(load(pending.read_bytes())==intent,"claim reconciliation required")
        return result

    def pending_path(self):
        return role_cast.local(self.folder/"first-claim.pending.json",self.root)

    def ensure_ready(self):
        self.check_slot()
        if self.spec["issue_id"] != role_window.FIRST_ISSUE:
            require(not self.pending_path().exists(), "reconcile previous Guard claim")
            return None
        import first_supervision
        identity=first_supervision.start_identity(self)
        reader=getattr(first_supervision.source(),"ledger_preview",None)
        require(callable(reader),"missing ledger preview")
        result=reader(dict(identity))
        require(result and result["identity"]==identity and result["pending"] is False,
                "reconcile previous Guard claim")
        totals=result["projected"]
        require(set(totals)=={"claims","calls","first","rework","gpu_seconds"}
                and all(type(n) is int and 0<=n<=self.spec["limits"][k] for k,n in totals.items())
                and totals["claims"]==totals["calls"]==totals["first"]+totals["rework"]>0
                and totals["gpu_seconds"]==totals["claims"]*managed_voice.WALL_SECONDS,
                "invalid ledger projection")
        return totals

    def launch_job(self, ctx, serial, ticket, session, nvml, resources):
        if self.spec["issue_id"] != role_window.FIRST_ISSUE:
            return super().launch_job(ctx, serial, ticket, session, nvml, resources)
        import first_supervision
        original = self.__dict__.pop("_launch_once", None)
        require(original is not None and original == first_supervision.check_start(self),
                "missing single-use launch reservation")
        # Never send command, environment, media, output path or a local process callback.
        identity = first_supervision.start_identity(self)
        require(all(ticket[k] == identity[k] for k in (*role_window.COORDS, "window_id", "owner_id")),
                "changed job ticket")
        role_cast.check_window(ticket, self.clock(), managed_voice.WALL_SECONDS+5)
        self._ledger_check(self._debit_key,"debited")
        if first_supervision.attended(identity):
            frozen,claim = self.__dict__.pop("_staged")
            actual = load(role_cast.local(self.claim/"attempt.json",self.root).read_bytes())
            require(canonical(actual)==claim and actual["ticket"]==ticket,"different staged attempt")
            _,actor,_,_,subject,_ = serial.preflight(self.slot)
            require(actor["task"]==identity["run_id"] and subject==self._generation
                    and load(frozen.encode())["run_id"]==identity["run_id"],"staged operation drift")
            request_pin=serial.publish_local(ctx,self.slot,frozen)
            import first_bridge
            terminal=first_bridge.SCHEDULER.await_exit(identity,ctx,nvml)
        else:
            terminal = first_supervision.source().launch(identity)
        if first_supervision.attended(identity):
            require(terminal["request_sha256"]==request_pin,"different admitted request")
        require(terminal["run_id"] == identity["run_id"] and terminal["api_action"] == self.action_key(),
                "different service response")
        return self.output, terminal

    def check_worker(self,ticket):
        if self.spec["issue_id"] == role_window.FIRST_ISSUE:
            import first_supervision
            first_supervision.check_start(self)
        require("continuation" not in ticket,"wrong path")
        self.check_actor(self.recording_action)
        import first_bridge
        worker_read=getattr(first_bridge.SCHEDULER,"worker_window",None)
        if callable(worker_read) and self.spec["issue_id"]==role_window.FIRST_ISSUE:
            require(worker_read(self.spec,self.execution)==ticket["window"],"parent window changed")
        else:
            require(self.live()["window"]==ticket["window"],"GPU window changed")
        super().check_worker(ticket)

    def command(self,ctx,worker_entry,*,historical=False,ticket=None):
        require(not historical,"legacy command not allowed")
        cmd = [*super().command(ctx,worker_entry),str(self.retry)]
        if "segments" in self.spec:
            source = self.execution if ticket is None else ticket
            cmd.extend(uuid(source[k]) for k in role_cast.EXECUTION)
        return cmd

    def plan(self):
        # Identical subjects to the actual Guard checks. No Job or consumption.
        totals = self.ensure_ready()
        require(self.observed()["status"]=="unclaimed","reconcile previous attempt")
        if self.spec["issue_id"] != role_window.FIRST_ISSUE:
            totals = first_quota.preview(self.folder,self.binding,self.recording_action,
                                         managed_voice.WALL_SECONDS,self.spec["limits"],existing=managed_workspace(self.spec))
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
        if self.spec["issue_id"]==role_window.FIRST_ISSUE:
            import first_pair
            first_pair.require_subjects(self,guard_writer,claim,generation)
        else:
            check_pair(guard_writer, self.spec, self.execution["run_id"], self.clock(),
                       claim, self.recording_action, generation)
        self.ensure_ready()
        return dict(slot=self.slot, action=self.recording_action, projected=plan["projected"],
                    routes="observed_eligible", reserved=False, execution_permitted=False)

    def submit(self):
        require(not getattr(self,"retained",False),"use retained claim only")
        previous = self.observed()
        if previous["status"]!="unclaimed":
            return previous
        self.ensure_ready()
        if managed_workspace(self.spec):
            import first_pair,guard_writer
            first_pair.require_pair(self,guard_writer)
        else:
            first_quota.preview(self.folder,self.binding,self.recording_action,
                                managed_voice.WALL_SECONDS,self.spec["limits"])
        result=super().submit(self.live)
        if result["status"]=="complete" and result["run_id"]==self.execution["run_id"]:
            if self.spec["issue_id"] == role_window.FIRST_ISSUE:
                key = self.__dict__.pop("_debit_key",None)
                require(key is not None,"missing original debit")
                self._ledger_check(key,"complete",transition=True)
                return result
            pending = self.pending_path()
            intent = dict(binding=self.binding, execution=self.execution, subject=self.claim_subject())
            require(load(pending.read_bytes())==intent,"claim reconciliation required")
            pending.unlink()
        return result


def pilot_plan(issue, first_slot, task, *coordinates):
    """Build the two fixed native subject lists once. No new attempts, grants or tickets."""
    import guard_writer
    from datetime import datetime, timezone
    spec = installed(issue)
    actions = ("recording.claim", first_quota.PRODUCE)
    for action in actions:
        actor, _, _ = guard_writer.resolve(action)
        first_identity.verify(spec, actor, uuid(task), datetime.now(timezone.utc), managed_voice.WALL_SECONDS+5)
    if "segments" in spec:
        window, dispatch = coordinates
        lead_slot = EpisodeCast(issue, first_slot, 0, dict(run_id=task,window_id=window,dispatch_id=dispatch))
    else:
        require(not coordinates,"unexpected pilot coordinates")
        lead_slot = EpisodeCast(issue, first_slot)
    require(lead_slot.spec == spec, "release changed")
    slots = lead_slot.profile["pilot_slots"]
    if "segments" in spec:
        require(first_slot in slots,"expected pilot slot")
        slots = (first_slot,)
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


def worker(issue,slot,grant,retry,execution=None):
    require(os.environ.get(role_cast.NONCE),"supervised worker required")
    if issue==role_window.FIRST_ISSUE and slot=="T001_000_089" and retry==0:
        # The constructor reads the approved inputs. Check the actual pipe
        # client against the admitted venv child before opening those files.
        import first_bridge
        admit=getattr(first_bridge.SCHEDULER,"admit_worker",None)
        require(callable(admit) and execution and admit(issue,slot,dict(execution))==
                dict(run_id=execution["run_id"],window_id=execution["window_id"],pid=os.getpid()),
                "unconfirmed venv child")
    obj=EpisodeCast(issue,slot,retry,execution)
    attempt=load(role_cast.local(obj.claim/"attempt.json",obj.root).read_bytes())
    ticket=attempt["ticket"]
    require(ticket["grant_id"]==grant==obj.binding["grant_id"] and "continuation" not in ticket,
            "worker grant changed")
    obj.check_slot()
    if "segments" in obj.spec:
        require(all(ticket[k]==execution[k] for k in role_cast.EXECUTION),"worker window changed")
    obj.bind_execution(ticket)
    obj.worker()


if __name__=="__main__":
    require(os.name=="nt" and sys.flags.isolated and sys.dont_write_bytecode,"managed Windows only")
    mode,issue,slot,*rest=sys.argv[1:]
    if mode=="_worker" and issue==role_window.FIRST_ISSUE and slot=="T001_000_089":
        import t001_native
        t001_native.child_entry(issue,slot,rest)
        sys.exit(0)
    if mode=="_worker":
        grant,attempt,*coords=rest
        worker(issue,slot,grant,int(attempt),dict(zip(role_cast.EXECUTION,coords,strict=True)) if coords else None)
    elif mode=="dispatch-plan":
        attempt, task, *windows = rest
        spec = installed(issue)
        import first_join
        first_join._actor(spec,task)
        def read(*args):
            return EpisodeCast.read(SimpleNamespace(spec=spec), *args)
        card = current_project(spec,read)
        require(card["assignee_id"]==spec["writer"] and card["assignee_type"]=="agent"
                and card["status"]=="in_progress" and card["blocked_count"]==0 and len(windows)<=1,
                "not assigned")
        attest(spec,read)
        coords=dispatch_fields(spec,slot,int(attempt),task,*windows)
        import first_bridge
        observation=role_window.probe(read,coords,writer_runtime=spec["writer_runtime"],**first_bridge.sources())
        if windows:
            shared_window(read,coords)
        print(canonical(dict(coordinates=coords,window=observation,execution_permitted=False)).decode())
    elif mode=="pilot-plan":
        print(canonical(pilot_plan(issue,slot,*rest)).decode())
    elif mode=="pending":
        from first_reconcile import pending_history
        retry, task = rest
        print(canonical(pending_history(issue,slot,int(retry),task)).decode())
    elif mode in ("plan","observe","reconcile"):
        attempt,*coords=rest
        obj=EpisodeCast(issue,slot,int(attempt),dict(zip(role_cast.EXECUTION,coords,strict=True)) if coords else None)
        if mode=="reconcile":
            from first_reconcile import native
            print(canonical(native(obj)).decode())
        else:
            print(json.dumps(obj.plan() if mode=="plan" else obj.observed()))
    else:
        require(mode in ("record","preflight","pair"),"invalid mode")
        attempt,run,window,dispatch=rest
        obj=EpisodeCast(issue,slot,int(attempt),dict(run_id=run,window_id=window,dispatch_id=dispatch))
        if mode=="pair":
            import first_pair, guard_writer
            print(canonical(first_pair.inspect(obj,guard_writer)).decode())
        else:
            print(json.dumps(obj.preflight() if mode=="preflight" else obj.submit(),ensure_ascii=True))
