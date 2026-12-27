"use strict";

const fs = require("node:fs");
const path = require("node:path");
const { spawn, spawnSync } = require("node:child_process");
const { createHash } = require("node:crypto");

const uuid = value => typeof value === "string" &&
  /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(value);
const normalized = directory => path.win32.normalize(directory).replace(/[\\]+$/, "").toLowerCase();
const same = (a,b) => typeof a === "string" && typeof b === "string" && normalized(a) === normalized(b);
function one(rows, id) {
  if (!Array.isArray(rows)) return null;
  const found = rows.filter(row => row?.id === id);
  return found.length === 1 ? found[0] : null;
}

// A mention or an available attachment alone does not establish a delegation.
function delegated(row, agent, ws, cwd, recent) {
  const retry = row?.attribution;
  if (retry?.source === "direct_human" && retry.precise === true && !retry.delegated_from_task_id && uuid(retry.rerun_of_task_id)) {
    const prior = one(recent, retry.rerun_of_task_id);
    if (!prior || prior.attribution?.source !== "delegation" ||
        !["completed","failed"].includes(prior.status) || retry.evidence?.kind !== "issue_assignment" ||
        retry.evidence.ref_id !== row.issue_id ||
        ["workspace_id","issue_id","agent_id","trigger_comment_id","runtime_id","kind"].some(k => prior[k] !== row[k])) return false;
    row = {...row, attribution:prior.attribution};
  }
  const a = row?.attribution;
  return row?.workspace_id === ws && row.agent_id === agent && row.status === "running" &&
    row.kind === "comment" && uuid(row.issue_id) && uuid(row.runtime_id) &&
    (row.work_dir == null || row.work_dir === "" || same(row.work_dir, cwd)) && uuid(row.trigger_comment_id) && a?.source === "delegation" &&
    a.precise === true && uuid(a.delegated_from_task_id) && a.delegated_from_task_id !== row.id &&
    a.evidence?.kind === "comment" && a.evidence.ref_id === row.trigger_comment_id;
}

function selectWorkspace(env, cwd, read, dirs, overrides = {}) {
  const { MULTICA_TASK_ID: task, MULTICA_WORKSPACE_ID: ws, MULTICA_AGENT_ID: agent } = env;
  if (![task,ws,agent].every(uuid) || !path.win32.isAbsolute(cwd)) return null;
  const recent = read("agent","tasks",agent,"--limit","50");
  const hint = one(recent, task);
  if (!delegated(hint,agent,ws,cwd,recent)) return null;
  const run = one(read("issue","runs",hint.issue_id,"--active"),task);
  if (!delegated(run,agent,ws,cwd,recent) || run.issue_id !== hint.issue_id ||
      run.runtime_id !== hint.runtime_id || run.trigger_comment_id !== hint.trigger_comment_id ||
      run.attribution.rerun_of_task_id !== hint.attribution.rerun_of_task_id ||
      run.attribution.delegated_from_task_id !== hint.attribution.delegated_from_task_id) return null;
  const issue = read("issue","get",run.issue_id);
  if (issue?.id !== run.issue_id || issue.workspace_id !== ws || !uuid(issue.project_id) ||
      !["in_review","in_progress"].includes(issue.status) ||
      issue.assignee_type !== "agent" || !uuid(issue.assignee_id) ||
      (issue.status === "in_review" && issue.assignee_id === agent)) return null;
  const project = read("project","get",issue.project_id);
  if (project?.id !== issue.project_id || project.workspace_id !== ws || project.archived_at) return null;
  const runtime = one(read("runtime","list"),run.runtime_id);
  if (runtime?.workspace_id !== ws || !uuid(runtime.daemon_id)) return null;
  const resources = read("project","resource","list",project.id);
  if (!Array.isArray(resources)) return null;
  const local = resources.filter(r => r?.resource_type === "local_directory" &&
    r.workspace_id === ws && r.project_id === project.id && r.resource_ref?.daemon_id === runtime.daemon_id);
  if (local.length !== 1 || local[0].resource_ref.execution_mode !== "in_place" ||
      !same(local[0].resource_ref.local_path,cwd)) return null;
  const trigger = one(read("issue","comment","list",issue.id,"--thread",run.trigger_comment_id,"--full"),
    run.trigger_comment_id);
  if (trigger?.issue_id !== issue.id || (trigger.workspace_id != null && trigger.workspace_id !== ws) ||
      trigger.author_type !== "agent" || !uuid(trigger.author_id) || trigger.author_id === agent ||
      trigger.source_task_id !== (run.attribution.delegated_from_task_id ?? one(recent,run.attribution.rerun_of_task_id)?.attribution.delegated_from_task_id) || trigger.revision !== 1 ||
      trigger.deleted_at) return null;
  let work = false;
  if (issue.status === "in_progress") {
    // A lead can delegate attachment work without granting access to a shared
    // production root. Never redirect assignments or infer intent from prose.
    const header = mode => JSON.stringify({mode,issue:issue.id,agent,source:trigger.source_task_id});
    const first = trigger.content?.split(/\r?\n/,1)[0];
    work = first === header("isolated_task");
    if (work) {
      if (trigger.content_truncated || project.lead_type !== "agent" ||
          project.lead_id !== trigger.author_id || issue.archived_at ||
          issue.deleted_at || issue.restricted) throw Error("Invalid isolated task delegation");
    } else if (trigger.content_truncated || first !== header("isolated_review")) return null;
  }
  const base = env.LOCALAPPDATA;
  if (!base || !path.win32.isAbsolute(base) || !same(dirs.realpath(base),base) ||
      !same(dirs.realpath(cwd),cwd)) throw Error("Invalid review source");
  const root = path.win32.join(base,work ? "MulticaTask" : "MulticaReview");
  if (same(root,cwd) || normalized(root).startsWith(normalized(cwd)+"\\") ||
      normalized(cwd).startsWith(normalized(root)+"\\")) throw Error("Overlapping review scope");
  const key = createHash("sha256").update(JSON.stringify([ws,project.id,issue.id,agent,task])).digest("hex");
  const to = path.win32.join(root,key), tmp = path.win32.join(root,key+"-tmp");
  for (const dir of [root,to,tmp]) {
    dirs.create(dir);
    if (!dirs.isDirectory(dir) || !same(dirs.realpath(dir),dir)) throw Error("Redirected review scope");
  }
  Object.assign(overrides,{TEMP:tmp,TMP:tmp,TMPDIR:tmp});
  if (work) overrides.MULTICA_DSH_TASK_WORKSPACE = to;
  return to;
}

function cleanupEmpty(tmp, io = fs) {
  if (!tmp) return;
  try {
    if (io.lstatSync(tmp).isDirectory() && normalized(io.realpathSync.native(tmp)) === normalized(tmp))
      io.rmdirSync(tmp);
  } catch (error) {
    if (!["ENOENT", "ENOTEMPTY"].includes(error.code))
      console.error("DSH review scratch directory retained:", error.code);
  }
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

// The only additional roots are the protected, time-limited audio work directories.
// Use the native active assignment and a fixed directory. Never derive paths from a comment.
function audioWorkspace(env,read,io=fs,now=Date.now()) {
  const agent = "956acca2-b8a6-4c52-92fa-3718de77abb7";
  const ws = "e25be43b-82b6-419d-9085-bb5c5700b1af";
  const project = "be3d81b3-9bbd-4b58-98f6-6180911cea96";
  const task = env.MULTICA_TASK_ID;
  if (env.MULTICA_AGENT_ID!==agent || env.MULTICA_WORKSPACE_ID!==ws || !uuid(task) ||
      now>=Date.parse("2027-01-02T14:10:00Z")) return "";
  const issue="01a2b2bc-36e1-7b75-bd2b-3f8e455458dd";
  const r=one(read("issue","runs",issue,"--active"),task);
  if (!r || r.status!=="running" || r.agent_id!==agent || r.issue_id!==issue || r.workspace_id!==ws) return "";
  const card=read("issue","get",issue);
  if (card?.id!==issue || card.project_id!==project || card.workspace_id!==ws || card.status!=="in_progress" ||
      card.assignee_id!==agent || card.assignee_type!=="agent") return "";
  const target=path.win32.normalize("C:/ProgramData/FanrenAudioLocal/tasks/"+issue+"/work");
  if (!io.existsSync(target) || !same(io.realpathSync.native(target),target) ||
      !io.lstatSync(target).isDirectory()) return "";
  return target;
}

function main() {
  const env = process.env;
  const [runtime] = process.argv.slice(2);
  if (!/^[a-z]:\\[a-z0-9_.\\:-]+\.cmd$/i.test(runtime || "")) {
    throw new Error("Expected the fixed DSH runtime command");
  }
  const cwd = process.cwd();
  const readNative = (...args) => nativeRows(spawnSync(env.MULTICA_CLI_PATH, [
    "--workspace-id", env.MULTICA_WORKSPACE_ID, ...args, "--output", "json",
  ], { encoding: "utf8", timeout: 10000, maxBuffer: 4 * 1024 * 1024, stdio: ["ignore", "pipe", "ignore"] }));
  const directories = {
    realpath: fs.realpathSync.native,
    isDirectory: (directory) => fs.lstatSync(directory).isDirectory(),
    create: (directory) => {
      try {
        fs.mkdirSync(directory);
      } catch (err) {
        if (err.code !== "EEXIST") throw err;
      }
    },
  };
  const childEnv = {};
  const native = env.MULTICA_TOKEN?.startsWith("mat_") && path.isAbsolute(env.MULTICA_CLI_PATH || "");
  const audio = native && audioWorkspace(env,readNative);
  const to = audio || (native ? selectWorkspace(env, cwd, readNative, directories, childEnv) : null);
  if (audio) childEnv.MULTICA_DSH_TASK_WORKSPACE = audio;
  if (to && !childEnv.MULTICA_DSH_TASK_WORKSPACE) childEnv.MULTICA_DSH_REVIEW_WORKSPACE = to;
  const launchEnv = {...env};
  delete launchEnv.MULTICA_DSH_REVIEW_WORKSPACE;
  delete launchEnv.MULTICA_DSH_TASK_WORKSPACE;
  const child = spawn(process.env.ComSpec, ["/d", "/s", "/c", runtime + " --profile multica --stdio"], {
    cwd: to || cwd,
    env: { ...launchEnv, ...childEnv },
    stdio: [to ? "pipe" : "inherit", "inherit", "inherit"],
    windowsHide: true,
  });
  child.on("error", fail);
  child.on("exit", (code) => {
    cleanupEmpty(childEnv.TMP);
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
      child.stdin.write(rewriteExecute(pending.subarray(0, end), env.MULTICA_TASK_ID, cwd, to));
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

module.exports = { audioWorkspace, cleanupEmpty, selectWorkspace, rewriteExecute, nativeRows };
if (require.main === module) {
  try { main(); } catch (_) { fail(); }
}
