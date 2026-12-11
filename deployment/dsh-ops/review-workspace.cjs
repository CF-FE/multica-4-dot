"use strict";

const fs = require("node:fs");
const path = require("node:path");
const { spawn, spawnSync } = require("node:child_process");
const { isDeepStrictEqual } = require("node:util");

const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const digest = /^[0-9a-f]{64}$/i;
const audioMarker = "FANREN-ADR005\n";
const audioRouteKind = "fanren_audio_review";
const normalized = (directory) => path.win32.normalize(directory).replace(/[\\]+$/, "").toLowerCase();
const under = (directory, parent) => normalized(directory).startsWith(normalized(parent) + "\\");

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
      !under(route.to, route.review_root) || under(route.to, route.from) ||
      normalized(route.to) === normalized(route.from)) {
    throw new Error("Host review workspace is outside its registered scope");
  }
  return route.to;
}

function activeRun(rows, route, env) {
  if (!Array.isArray(rows)) return null;
  const matches = rows.filter((row) => row?.id === env.MULTICA_TASK_ID);
  const run = matches.length === 1 ? matches[0] : null;
  return run && run.workspace_id === route.workspace_id && run.agent_id === route.agent_id &&
    run.status === "running" && uuid.test(run.issue_id || "") &&
    uuid.test(run.trigger_comment_id || "") ? run : null;
}

function nativeReceipt(row, author) {
  return row?.author_type === "agent" && row.author_id === author && row.revision === 1 &&
    !row.deleted_at && typeof row.content === "string" && uuid.test(row.source_task_id || "") &&
    Number.isFinite(Date.parse(row.created_at)) && (!row.updated_at || row.updated_at === row.created_at);
}

function audioFields(row) {
  const body = row.content.replace(/^\/note\s*\n/, "").trim();
  const at = body.startsWith(audioMarker) ? 0 : body.lastIndexOf("\n" + audioMarker) + 1;
  if (!body.startsWith(audioMarker, at)) return null;
  try {
    return JSON.parse(body.slice(at + audioMarker.length));
  } catch (_) {
    return null;
  }
}

function wavAttachment(row, issue) {
  return Array.isArray(row.attachments) && row.attachments.some((item) =>
    uuid.test(item?.id || "") && item.comment_id === row.id && item.issue_id === issue.id &&
    item.workspace_id === issue.workspace_id && item.uploader_type === "agent" &&
    item.uploader_id === row.author_id && /\.wav$/i.test(item.filename || "") &&
    /^audio\/(wav|wave|x-wav|vnd\.wave)$/i.test(item.content_type || ""));
}

function audioExecution(route, run, issue, project, comments) {
  if (issue?.id !== run.issue_id || issue.workspace_id !== route.workspace_id ||
      issue.project_id !== route.project_id || project?.id !== route.project_id ||
      project.workspace_id !== route.workspace_id || project.archived_at || project.lead_type !== "agent" ||
      !uuid.test(project.lead_id || "") || project.lead_id === route.agent_id || !Array.isArray(comments)) {
    return null;
  }
  const byId = new Map();
  for (const row of comments) {
    if (!uuid.test(row?.id || "") || row.issue_id !== issue.id || byId.has(row.id)) return null;
    byId.set(row.id, row);
  }
  const trigger = byId.get(run.trigger_comment_id);
  if (!nativeReceipt(trigger, project.lead_id) || !trigger.content.includes(`(mention://agent/${route.agent_id})`)) {
    return null;
  }
  const receipts = comments
    .filter((row) => nativeReceipt(row, project.lead_id))
    .map((row) => ({ row, fields: audioFields(row) }))
    .filter(({ fields }) => fields && typeof fields === "object");
  const matching = receipts.filter(({ row, fields }) =>
    fields.kind === "execution" && row.source_task_id === trigger.source_task_id &&
    (row.id === trigger.id || row.parent_id === trigger.parent_id || row.id === trigger.parent_id) &&
    Date.parse(row.created_at) <= Date.parse(trigger.created_at) &&
    uuid.test(fields.registration_id || "") && Number.isInteger(fields.registration_revision) &&
    fields.registration_revision > 0 && typeof fields.unit_id === "string" && fields.unit_id.length &&
    typeof fields.artifact_version === "string" && fields.artifact_version.length &&
    fields.audio_scope && typeof fields.audio_scope.line_text === "string" &&
    fields.unit_id === `${fields.audio_scope.episode_id}:${fields.audio_scope.segment_id}` &&
    digest.test(fields.speed_artifact_sha256 || "") &&
    Array.isArray(fields.evidence_refs) && fields.evidence_refs.includes(`sha256:${fields.speed_artifact_sha256}`) &&
    (wavAttachment(row, issue) || (wavAttachment(trigger, issue) &&
      trigger.content.includes(fields.speed_artifact_sha256))));
  if (matching.length !== 1) return null;
  const [{ row, fields }] = matching;
  const adoptionRow = byId.get(fields.adoption_comment_id);
  const adoption = nativeReceipt(adoptionRow, project.lead_id) && audioFields(adoptionRow);
  if (adoption?.kind !== "adoption" || adoption.candidate_id !== "retake-segment" ||
      adoption.registration_id !== fields.registration_id ||
      adoption.registration_revision !== fields.registration_revision ||
      adoption.unit_id !== fields.unit_id || adoption.artifact_version !== fields.artifact_version ||
      Date.parse(adoptionRow.created_at) > Date.parse(row.created_at)) return null;
  const preparations = receipts.filter(({ row: preparedAt, fields: prepare }) =>
    prepare.kind === "prepare" && prepare.execution_started === false &&
    prepare.producer_id === project.lead_id && prepare.reviewer_id === route.agent_id &&
    prepare.unit_id === fields.unit_id && prepare.artifact_version === fields.artifact_version &&
    isDeepStrictEqual(prepare.audio_scope, fields.audio_scope) &&
    Date.parse(preparedAt.created_at) <= Date.parse(adoptionRow.created_at));
  return preparations.length === 1 ? fields.registration_id : null;
}

function resolveAudioRoute(route, env, cwd, readNative, directories) {
  if (!candidateRoute(route, env, cwd) || !uuid.test(route.project_id || "")) return null;
  // A review Run has a task ID but no injected Issue ID. Resolve that hint
  // from its own Agent and read the exact running task back on the Issue.
  const hint = activeRun(readNative("agent", "tasks", route.agent_id, "--limit", "50"), route, env);
  if (!hint) return null;
  const run = activeRun(readNative("issue", "runs", hint.issue_id, "--active"), route, env);
  if (!run || run.issue_id !== hint.issue_id || run.trigger_comment_id !== hint.trigger_comment_id) return null;
  const issue = readNative("issue", "get", run.issue_id);
  if (issue?.id !== run.issue_id || issue.workspace_id !== route.workspace_id ||
      issue.project_id !== route.project_id) return null;
  const project = readNative("project", "get", route.project_id);
  const comments = readNative("issue", "comment", "list", run.issue_id, "--thread", run.trigger_comment_id, "--full");
  const registration = audioExecution(route, run, issue, project, comments);
  if (!registration) return null;
  const root = route.review_root;
  if (typeof root !== "string" || !path.win32.isAbsolute(root) ||
      normalized(root) === normalized(route.from) || under(root, route.from) ||
      normalized(directories.realpath(root)) !== normalized(root) || !directories.isDirectory(root)) {
    throw new Error("Host audio review root is outside its registered scope");
  }
  const to = path.win32.join(root, run.issue_id + "-" + registration);
  directories.create(to);
  if (!directories.isDirectory(to) || normalized(directories.realpath(to)) !== normalized(to)) {
    throw new Error("Host audio review workspace is outside its registered scope");
  }
  return to;
}

function selectWorkspace(config, env, cwd, readNative, directories) {
  const routes = Array.isArray(config?.routes) ? config.routes : [config];
  const candidates = routes.filter((route) => candidateRoute(route, env, cwd));
  for (const route of candidates.filter((candidate) => !candidate.kind)) {
    const rows = readNative("issue", "runs", route.issue_id, "--active");
    const to = resolveRoute(route, env, rows, cwd, directories.realpath);
    if (to) return to;
  }
  const audio = candidates.filter((route) => route.kind === audioRouteKind);
  return audio.length === 1 ? resolveAudioRoute(audio[0], env, cwd, readNative, directories) : null;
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
  const config = fs.existsSync(configPath) ? JSON.parse(fs.readFileSync(configPath, "utf8")) : null;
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
  const to = env.MULTICA_TOKEN?.startsWith("mat_") && path.isAbsolute(env.MULTICA_CLI_PATH || "")
    ? selectWorkspace(config, env, cwd, readNative, directories) : null;
  const child = spawn(process.env.ComSpec, ["/d", "/s", "/c", runtime + " --profile multica --stdio"], {
    cwd: to || cwd,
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

module.exports = { resolveRoute, selectWorkspace, rewriteExecute, nativeRows };
if (require.main === module) {
  try { main(); } catch (_) { fail(); }
}
