"use strict";

const fs = require("node:fs");
const path = require("node:path");
const { spawn, spawnSync } = require("node:child_process");

const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const normalized = (directory) => path.win32.normalize(directory).replace(/[\\]+$/, "").toLowerCase();

function candidateRoute(route, env, cwd) {
  return route && route.workspace_id === env.MULTICA_WORKSPACE_ID &&
    route.agent_id === env.MULTICA_AGENT_ID && uuid.test(env.MULTICA_TASK_ID || "") &&
    typeof route.from === "string" && normalized(cwd) === normalized(route.from);
}

function resolveRoute(route, env, activeRuns, cwd, realpath) {
  if (!candidateRoute(route, env, cwd) || !Array.isArray(activeRuns)) return null;
  const run = activeRuns.find((item) => item.id === env.MULTICA_TASK_ID);
  if (!run || run.workspace_id !== route.workspace_id || run.issue_id !== route.issue_id ||
      run.status !== "running" || run.agent_id !== route.agent_id ||
      run.trigger_comment_id !== route.trigger_comment_id) {
    return null;
  }
  if (!path.win32.isAbsolute(route.from) || !path.win32.isAbsolute(route.to) ||
      !path.win32.isAbsolute(route.review_root) ||
      normalized(realpath(route.to)) !== normalized(route.to) ||
      !normalized(route.to).startsWith(normalized(route.review_root) + "\\") ||
      normalized(route.to).startsWith(normalized(route.from) + "\\") ||
      normalized(route.to) === normalized(route.from)) {
    throw new Error("Host review workspace is outside its registered scope");
  }
  return route.to;
}

function rewriteExecute(line, runId, from, to) {
  const request = JSON.parse(line);
  if (request.v !== 1 || request.type !== "execute" || request.request_id !== runId ||
      typeof request.cwd !== "string" || normalized(request.cwd) !== normalized(from)) {
    throw new Error("Unexpected DSH execute envelope");
  }
  request.cwd = to;
  // A session previously opened on the production folder cannot be reused here.
  delete request.resume_session_id;
  return JSON.stringify(request) + "\n";
}

function nativeRows(check) {
  if (check.status !== 0) return null;
  try {
    return JSON.parse(check.stdout.replace(/^\uFEFF/, ""));
  } catch (_) {
    return null;
  }
}

function main() {
  const env = process.env;
  const [runtime] = process.argv.slice(2);
  if (!/^[a-z]:\\[a-z0-9_.\\:-]+\.cmd$/i.test(runtime || "")) {
    throw new Error("Expected the fixed DSH runtime command");
  }
  const configPath = path.join(__dirname, "review-workspace.json");
  const route = fs.existsSync(configPath) ? JSON.parse(fs.readFileSync(configPath, "utf8")) : null;
  let to = null;
  if (candidateRoute(route, env, process.cwd())) {
    if (env.MULTICA_TOKEN?.startsWith("mat_") && path.isAbsolute(env.MULTICA_CLI_PATH || "")) {
      const check = spawnSync(env.MULTICA_CLI_PATH, [
        "--workspace-id", route.workspace_id, "issue", "runs", route.issue_id, "--active", "--output", "json",
      ], { encoding: "utf8", timeout: 10000, stdio: ["ignore", "pipe", "ignore"] });
      const rows = nativeRows(check);
      if (!Array.isArray(rows)) {
        console.error("DSH review workspace kept the native cwd because Run readback was unavailable");
      }
      to = resolveRoute(route, env, rows, process.cwd(), fs.realpathSync.native);
    }
  }
  const child = spawn(process.env.ComSpec, ["/d", "/s", "/c", runtime + " --profile multica --stdio"], {
    cwd: to || process.cwd(),
    env: { ...env, ...(to ? { MULTICA_DSH_REVIEW_WORKSPACE: to } : {}) },
    stdio: [to ? "pipe" : "inherit", "inherit", "inherit"],
    windowsHide: true,
  });
  child.on("error", fail);
  child.on("exit", (code) => {
    process.exitCode = process.exitCode || code || (code === null ? 1 : 0);
    process.stdin.pause();
  });
  if (!to) return;

  let pending = Buffer.alloc(0);
  function firstFrame(chunk) {
    pending = Buffer.concat([pending, chunk]);
    if (pending.length > 8 * 1024 * 1024) { child.kill(); fail(); return; }
    const end = pending.indexOf(10);
    if (end === -1) return;
    process.stdin.off("data", firstFrame);
    try {
      child.stdin.write(rewriteExecute(pending.subarray(0, end), env.MULTICA_TASK_ID, route.from, to));
      child.stdin.write(pending.subarray(end + 1));
      process.stdin.pipe(child.stdin);
    } catch (_) {
      child.kill();
      fail();
    }
  }
  child.stdin.on("error", fail);
  process.stdin.on("data", firstFrame);
  process.stdin.on("end", () => child.stdin.end());
}

function fail() {
  // The protocol stream must not include diagnostics, request text, or credentials.
  console.error("DSH review workspace could not verify or start the original Run");
  process.exitCode = 1;
  process.stdin.pause();
}

module.exports = { resolveRoute, rewriteExecute, nativeRows };
if (require.main === module) {
  try { main(); } catch (_) { fail(); }
}
