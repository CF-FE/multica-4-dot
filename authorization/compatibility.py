"""Read-only native contract inventory. No version-number exception or automatic migrations."""
import argparse
import json
from pathlib import Path
import re
import subprocess

NATIVE = {
    "server/cmd/server/router.go": ["h.GetIssue)", "h.DownloadAttachment)"],
    "server/internal/handler/issue.go": ["func (h *Handler) GetIssue(", "loadIssueForUser"],
    "server/internal/middleware/auth.go": ["GetTaskTokenByHash", "HashToken(tokenString)", "NewTaskRun"],
    "server/internal/auth/jwt.go": ["mat_", "sha256.Sum256", "hex.EncodeToString"],
    "server/pkg/db/queries/task_token.sql": ["agent_task_queue", "expires_at", "token_hash"],
    "server/pkg/db/queries/comment.sql": ["UPDATE comment", "DELETE FROM comment"],
}
HERE = Path(__file__).resolve().parent


def sql(container, script):
    command = [
        "docker",
        "exec",
        "-i",
        container,
        "psql",
        "-U",
        "multica",
        "-d",
        "multica",
        "-XqAtw",
        "-v",
        "ON_ERROR_STOP=1",
    ]
    return subprocess.check_output(
        command, input="BEGIN READ ONLY;\n" + script + "\nROLLBACK;", text=True, timeout=45
    ).strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", required=True, type=Path)
    parser.add_argument("--target")
    parser.add_argument("--container", default="multica-postgres-1")
    parser.add_argument("--installed", action="store_true")
    args = parser.parse_args()

    def git(*parts):
        return subprocess.check_output(["git", "-C", str(args.live), *parts], text=True)

    current = git("rev-parse", "HEAD").strip()
    target = git(
        "rev-parse", "--verify", "--end-of-options", (args.target or current) + "^{commit}"
    ).strip()
    print("source:", current, "target:", target)
    diff = git(
        "diff",
        "--name-status",
        current,
        target,
        "--",
        *NATIVE,
        "server/migrations",
        "server/internal/projectaccess",
        "server/internal/handler/comment.go",
        "server/internal/handler/file.go",
    )
    print(diff or "No source delta in tracked paths")
    for path, markers in NATIVE.items():
        data = git("show", target + ":" + path)
        missing = [m for m in markers if m not in data]
        if missing:
            raise SystemExit(f"review missing native contract: {path} {missing}")
    columns = re.findall(
        r"GRANT SELECT \(([^)]+)\) ON public\.(\w+) TO", (HERE / "install.sql").read_text()
    )
    if not columns:
        raise SystemExit("no native contracts found")
    checks = [f"SELECT {cols} FROM public.{table} LIMIT 0;" for cols, table in columns]
    checks.append("SELECT id,role,created_at FROM public.member LIMIT 0;")
    sql(args.container, "\n".join(checks))
    names = {
        x.split("/")[-1].split(".up.sql")[0]
        for x in git("ls-tree", "-r", "--name-only", target, "server/migrations").splitlines()
        if x.endswith(".up.sql")
    }
    applied = set(sql(args.container, "SELECT version FROM public.schema_migrations;").splitlines())
    print(
        "native tables",
        len(columns),
        "migration count",
        len(applied),
        "new scripts",
        sorted(names - applied)[-20:],
        "applied without target source",
        sorted(applied - names)[-10:],
    )
    if args.installed:
        if sql(args.container, "SELECT count(*) FROM guard_evidence.native_workspace WHERE fingerprint IS DISTINCT FROM release_guard.extra_identity(workspace_id);") != "0":
            raise SystemExit("Guard native workspace capture changed")
        report = json.loads(sql(args.container, (HERE / "audit.sql").read_text()))
        print(json.dumps(report, ensure_ascii=False))
        if not report or not all(s["consistent"] and s["enabled"] for s in report):
            raise SystemExit("Guard not ready: reconcile continuity before use")


if __name__ == "__main__":
    main()
