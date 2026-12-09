"""Root launcher. Keep service credentials in their original identity boundaries."""
import json
import os
from pathlib import Path
import pwd
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from t5_handoff.observe import require
from t5_handoff.sweep import sweep


class Readers:
    mailbox_subject = "363129"
    workspace = "e25be43b-82b6-419d-9085-bb5c5700b1af"
    def __init__(self, project=None):
        self.project = project
    approver = "e4bbeb4b-52ec-44bd-94c1-0795c376ed05"
    principal = "github:363129"
    author = "eca63181-1450-4c18-8e4f-038d0012b973"

    @staticmethod
    def child(user, executable, args, data=None, extra="", env=None):
        identity = pwd.getpwnam(user)
        # The launcher cannot signal another UID. Enforce the deadline after
        # dropping privileges so a timeout never turns into PermissionError.
        command = ["/usr/bin/timeout", "-k", "5", "70", executable, "-B", "-P", *args]
        process = subprocess.run(command, cwd="/",
                                 user=identity.pw_uid, group=identity.pw_gid, extra_groups=[],
                                 env={"PYTHONPATH": str(ROOT) + extra, "PYTHONNOUSERSITE": "1", **(env or {})},
                                 input=json.dumps(data).encode(), capture_output=True)
        if process.returncode == 124:
            print(user, "read timed out", file=sys.stderr)
            raise TimeoutError(user)
        if process.returncode:
            print(user, "read failed", file=sys.stderr)
            raise RuntimeError(user)
        return json.loads(process.stdout)

    def projection(self):
        config = live_config()
        if hasattr(self, "workspace_grant"):
            from t5_policy import workspace_rule
            rule = workspace_rule(config, self.workspace)
            grant, policy = native_enrollment(config, self.project, rule, self.workspace_grant["approval_id"])
            require(all(self.workspace_grant.get(k) == v for k,v in grant.items()), "workspace_access_changed")
        else:
            policy = config["approval_projects"][self.project]
        fields = ("web_origin", "api_origin", "workspace_id", "workspace_slug", "token_file",
                  "approver_ids", "write_enabled", "private_http")
        projection = dict(db_path=config["db_path"], timeout_seconds=config.get("timeout_seconds", 10),
                          approval_projects={self.project: {k: policy[k] for k in fields if k in policy}})
        if policy["token_file"] not in (NATIVE, "/run/t5-native-read"):
            raise RuntimeError("native reader reference changed")
        projection["approval_projects"][self.project]["token_file"] = "/run/t5-native-read"
        return projection

    def approval(self, request):
        projection = self.projection()
        return self.child("decision-service", "/opt/decision-service/current/.venv/bin/python",
                          ["-c", "import json,sys; from t5_handoff.approval_read import read_approval; "
                           "print(json.dumps(read_approval(*sys.argv[1:],projection=json.load(sys.stdin))))",
                           self.project, request], projection,
                          extra=":/opt/multica-backend/current/.venv/lib/python3.14/site-packages")

    def delivery(self, approval):
        return self.child("multica-backend", "/opt/multica-backend/current/.venv/bin/python",
                          ["-c", "import json,sys; from t5_handoff.gateway_read import read_delivery; "
                           "print(json.dumps(read_delivery(json.load(sys.stdin))))"], approval)



    def runs(self, approval):
        return self.child("decision-service", "/opt/decision-service/current/.venv/bin/python",
                          ["-c", "import json,sys; from t5_handoff.managed import read_runs; "
                           "a,c=json.load(sys.stdin); print(json.dumps(read_runs(a,projection=c)))"],
                          [approval, self.projection()],
                          extra=":/opt/multica-backend/current/.venv/lib/python3.14/site-packages")

    def claimed(self, args):
        return self.child("multica-backend", "/opt/multica-backend/current/.venv/bin/python",
                          ["-c", "import json,sys; from t5_handoff.managed import request_claimed; "
                           "print(json.dumps(request_claimed(*json.load(sys.stdin))))"], [args, self.principal])


def publish(summary, mode):
    directory = Path("/run/t5-reconciliation")
    # Keep the directory owned by systemd (root:root 0711). A group mismatch
    # makes systemd recursively reset the previous summary on the next start.
    temp = directory / ".new"
    report = dict(summary, generated_at=int(time.time()), schema_version=1, mode=mode)
    with temp.open("w") as out:
        json.dump(report, out)
        os.fchown(out.fileno(), 0, pwd.getpwnam("task-mailbox").pw_gid)
        os.fchmod(out.fileno(), 0o640)
    temp.replace(directory / "summary.json")


def live_config():
    raw = Path("/etc/decision-service/config.json").read_bytes()
    require(raw == Path(os.environ.get("T5_LOADED_CONFIG", "/run/credentials/decision-service.service/config.json")).read_bytes(),
            "decision_config_not_loaded")
    return json.loads(raw)


NATIVE = "/run/credentials/decision-service.service/approval-multica-project-read"


def native_enrollment(config, project, rule, request_id):
    from collections import Counter
    from t5_handoff.managed import _uuid
    import re
    require(_uuid(project) and rule and rule["native"]["token_file"] == NATIVE
            and isinstance(request_id, str) and re.fullmatch(r"t5-standard-[0-9a-f]{64}", request_id),
            "workspace_reader_scope")
    oauth = config["github_oauth"]
    from t5_policy import project_blocks_workspace
    require(not project_blocks_workspace(config, Readers.workspace, project), "workspace_excluded")
    scopes = Counter(c["caller_scope"] for c in config["callers"].values())
    programs = {c["caller_scope"] for token,c in config["callers"].items()
                if token.startswith("mds_") and len(token) >= 50}
    registrars = [s for s,n in scopes.items() if n == 1 and s in programs and s not in oauth["principals"].values()
                  and s.startswith(("multica-agent-","multica-member-"))]
    # No bearer, client secret or private-chat credential leaves the launcher.
    clients = {str(i): {k:client.get(k) for k in ("caller_scope","enabled")}
               for i,client in enumerate(oauth["confidential_clients"].values())}
    native = dict(rule["native"], token_file="/run/t5-native-read")
    existing = config["approval_projects"].get(project)
    if existing:
        existing = {k:existing[k] for k in ("workspace_id", "write_enabled")}
    subset = dict(db_path=config["db_path"], timeout_seconds=config.get("timeout_seconds",10),
                  registrar_scopes=registrars, github_oauth=dict(confidential_clients=clients),
                  workspace_relays={Readers.workspace:dict(rule,native=native)},
                  approval_projects={project:existing} if existing else {})
    result = Readers.child("decision-service", "/opt/decision-service/current/.venv/bin/python",
        ["-c", "import json,sys; from decision_service.t5_workspace import workspace_enrollment; "
         "print(json.dumps(workspace_enrollment(json.load(sys.stdin),sys.argv[1],sys.argv[2],request_id=sys.argv[3])))",
         Readers.workspace,project,request_id],subset)
    require(result, "workspace_native_access_denied")
    return result


def registry_for(root, routing):
    from t5_handoff.enrollment import Registry
    from t5_policy import effective, workspace_rule
    return Registry(root, routing, live_config, effective, workspace=Readers.workspace,
                    rule_for=workspace_rule, discover=lambda *args: native_enrollment(*args)[0])


def main():
    from transport import Transport
    root = Path(os.environ["STATE_DIRECTORY"].split(":")[0])
    routing = Path("/var/lib/t5-routing")
    registry = registry_for(root, routing)
    with Transport(Readers(), registry) as inbox:
        report = sweep(root, registry, Readers, inbox, inbox.for_job,
                       routing, fast_delays=(30, 60),
                       trace=lambda details: print(json.dumps(details), flush=True))
    publish(report, "managed" if report["coverage"]["managed"] else "observe")
    print(json.dumps({k: report[k] for k in ("cursor", "events", "stages", "release", "invocation")}))


if __name__ == "__main__":
    main()
