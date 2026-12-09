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
        config = json.loads(Path("/etc/decision-service/config.json").read_bytes())
        policy = config["approval_projects"][self.project]
        fields = ("web_origin", "api_origin", "workspace_id", "workspace_slug", "token_file",
                  "approver_ids", "write_enabled", "private_http")
        projection = dict(db_path=config["db_path"], timeout_seconds=config.get("timeout_seconds", 10),
                          approval_projects={self.project: {k: policy[k] for k in fields if k in policy}})
        if policy["token_file"] != "/run/credentials/decision-service.service/approval-multica-project-read":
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


def policy_for(project, entry, config):
    authority = config["approval_projects"][project]
    if "standard" in entry:
        require(not authority.get("pilot_request") and not authority.get("pilot_requests")
                and entry["issue_base_url"] == authority["web_origin"].rstrip("/") + "/"
                + authority["workspace_slug"] + "/issues", "standard_project_unavailable")
    witness, = [c for c in config["github_oauth"]["confidential_clients"].values()
                if c.get("enabled") is True and c["caller_scope"] == entry["witness"]]
    grants = witness.get("project_grants") or {witness.get("project_id"): witness.get("permissions", [])}
    require({"approval_attest", "approval_read"}.issubset(grants.get(project, []))
            and authority["workspace_id"] == entry["workspace_id"]
            and set(entry["approvers"]).issubset(authority["approver_ids"])
            and entry["approvers"] and entry["witness"] == "g8-private-approval"
            and (entry["mode"] == "observe" or authority["write_enabled"] is True), "project_not_authorized")
    return entry


class Registry:
    def __init__(self, projects):
        self.projects = projects

    def get(self, project):
        if project not in self.projects:
            return None
        return policy_for(project, self.projects[project],
                          json.loads(Path("/etc/decision-service/config.json").read_bytes()))


def main():
    from transport import Transport
    root = Path(os.environ["STATE_DIRECTORY"].split(":")[0])
    control = Path("/etc/t5-handoff/projects.json")
    require(control.is_file() and not control.is_symlink() and control.stat().st_uid == 0
            and not control.stat().st_mode & 0o022, "unsafe_policy")
    config = json.loads(control.read_bytes())
    require(config["schema_version"] == 2 and isinstance(config["projects"], dict), "registry_invalid")
    with Transport(Readers()) as inbox:
        report = sweep(root, Registry(config["projects"]), Readers, inbox, inbox.for_job,
                       Path("/var/lib/t5-routing"), fast_delays=(30, 60),
                       trace=lambda details: print(json.dumps(details), flush=True))
    publish(report, "managed" if report["coverage"]["managed"] else "observe")
    print(json.dumps({k: report[k] for k in ("cursor", "events", "stages", "release", "invocation")}))


if __name__ == "__main__":
    main()
