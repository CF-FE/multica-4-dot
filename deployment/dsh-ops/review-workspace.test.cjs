"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { nativeRows, resolveRoute, selectWorkspace, rewriteExecute } = require("./review-workspace.cjs");

const task = "a96b09f0-d1ca-42a5-b60d-bbc20119ba9f";
const route = {
  workspace_id: "work",
  agent_id: "reviewer",
  issue_id: "original-issue",
  trigger_comment_id: "original-review",
  from: "D:\\production",
  review_root: "C:\\reviews",
  to: "C:\\reviews\\charge-42",
};
const env = { MULTICA_WORKSPACE_ID: "work", MULTICA_AGENT_ID: "reviewer", MULTICA_TASK_ID: task };
const rows = [{ id: task, agent_id: "reviewer", workspace_id: "work", issue_id: "original-issue",
  status: "running", trigger_comment_id: "original-review" }];
const realpath = (value) => value;

test("only the registered original review can select its workspace", () => {
  assert.equal(resolveRoute(route, env, rows, route.from, realpath), route.to);
  assert.equal(resolveRoute(route, env, [], route.from, realpath), null);
  assert.equal(resolveRoute(route, { ...env, MULTICA_AGENT_ID: "another" }, rows, route.from, realpath), null);
  for (const change of [{ trigger_comment_id: "other" }, { issue_id: "other" },
    { workspace_id: "other" }, { status: "queued" }]) {
    assert.equal(resolveRoute(route, env, [{ ...rows[0], ...change }], route.from, realpath), null);
  }
  assert.equal(resolveRoute(route, env, rows, "D:\\other", realpath), null);
  assert.throws(() => resolveRoute(route, env, rows, route.from, () => route.from));
  assert.throws(() => resolveRoute({ ...route, to: "C:\\reviews-old\\charge-42" }, env, rows, route.from, realpath));
});

test("rewrite only the native execute frame and start a fresh review session", () => {
  const request = { v: 1, type: "execute", request_id: task, cwd: route.from, prompt: "read the same audio",
    resume_session_id: "old", model: { provider: "local-gpt", id: "example" } };
  const { resume_session_id, ...expected } = request;
  assert.deepEqual(JSON.parse(rewriteExecute(JSON.stringify(request), task, route.from, route.to)),
    { ...expected, cwd: route.to });
  assert.throws(() => rewriteExecute(JSON.stringify({ ...request, request_id: "other" }), task, route.from, route.to));
  assert.throws(() => rewriteExecute(JSON.stringify({ ...request, type: "cancel" }), task, route.from, route.to));
});

test("unavailable Run readback retains the native directory", () => {
  for (const check of [{ status: 2 }, { status: 0, stdout: "invalid JSON" }]) {
    assert.equal(resolveRoute(route, env, nativeRows(check), route.from, realpath), null);
  }
  assert.deepEqual(nativeRows({ status: 0, stdout: "\uFEFF" + JSON.stringify(rows) }), rows);
});

const id = (n) => "a0000000-aaaa-4aaa-8aaa-" + String(n).padStart(12, "0");

function audioFixture() {
  const workspace = id(1), projectId = id(2), issueId = id(3), reviewer = id(4), lead = id(5);
  const registration = id(6), producerRun = id(7), originalThread = id(8);
  const route = { kind: "fanren_audio_review", workspace_id: workspace, project_id: projectId,
    agent_id: reviewer, from: "D:\\production", review_root: "C:\\reviews" };
  const env = { MULTICA_WORKSPACE_ID: workspace, MULTICA_AGENT_ID: reviewer, MULTICA_TASK_ID: task };
  const issue = { id: issueId, workspace_id: workspace, project_id: projectId };
  const project = { id: projectId, workspace_id: workspace, lead_type: "agent", lead_id: lead };
  const scope = { episode_id: "11-10", segment_id: "P028", transcript_revision: "v2", line_text: "听核本轮。" };
  const version = { unit_id: "11-10:P028", artifact_version: "v2-p028-third", registration_id: registration,
    registration_revision: 2 };
  const stamp = (n) => `2026-12-11T04:00:0${n}Z`;
  const post = (n, fields) => ({
    id: id(10 + n), parent_id: originalThread, issue_id: issueId, author_type: "agent", author_id: lead,
    revision: 1, source_task_id: producerRun, created_at: stamp(n), updated_at: stamp(n), attachments: [],
    content: "/note\n\nFANREN-ADR005\n" + JSON.stringify(fields),
  });
  const sha = "a".repeat(64);
  const prepare = post(1, { ...version, kind: "prepare", producer_id: lead, reviewer_id: reviewer,
    execution_started: false, audio_scope: scope });
  const adoption = post(2, { ...version, kind: "adoption", candidate_id: "retake-segment" });
  const execution = post(3, { ...version, kind: "execution", adoption_comment_id: adoption.id, audio_scope: scope,
    speed_artifact_sha256: sha, evidence_refs: ["sha256:" + sha] });
  execution.attachments.push({
    id: id(25), issue_id: issueId, workspace_id: workspace, comment_id: execution.id,
    uploader_type: "agent", uploader_id: lead, filename: "existing.wav", content_type: "audio/wave",
  });
  const trigger = post(4);
  trigger.content = `[@审核员](mention://agent/${reviewer}) 请复核同版原 WAV。`;
  const run = { id: task, workspace_id: workspace, issue_id: issueId, agent_id: reviewer,
    status: "running", trigger_comment_id: trigger.id };
  const data = { hint: [{ ...run }], active: [run], issue, project, comments: [prepare, adoption, execution, trigger] };
  const reads = [];
  const read = (...args) => {
    reads.push(args);
    if (args[0] === "agent") return data.hint;
    if (args[0] === "project") return data.project;
    if (args[1] === "runs") return data.active;
    if (args[1] === "get") return data.issue;
    if (args[1] === "comment") return data.comments;
    throw new Error("Unexpected native read");
  };
  const created = [];
  const directories = { realpath, isDirectory: () => true, create: (dir) => created.push(dir) };
  const destination = `C:\\reviews\\${issueId}-${registration}`;
  const select = (config = route) => selectWorkspace(config, env, route.from, read, directories);
  return { route, env, issue, project, run, data, reads, created, directories, select, destination,
    prepare, adoption, execution, trigger };
}

test("native review routes the original Run and per-registration directory without a trigger binding", () => {
  const f = audioFixture();
  assert.equal(f.select(), f.destination);
  assert.deepEqual(f.created, [f.destination]);
  assert.deepEqual(f.reads, [["agent", "tasks", f.route.agent_id, "--limit", "50"],
    ["issue", "runs", f.issue.id, "--active"], ["issue", "get", f.issue.id],
    ["project", "get", f.project.id],
    ["issue", "comment", "list", f.issue.id, "--thread", f.trigger.id, "--full"]]);
  for (const [version, registration, trigger] of [["fourth", 26, 28], ["fifth", 27, 29]]) {
    const next = audioFixture();
    for (const row of [next.prepare, next.adoption, next.execution]) {
      row.content = row.content.replaceAll("v2-p028-third", "v2-p028-" + version).replaceAll(id(6), id(registration));
    }
    next.trigger.id = id(trigger);
    next.run.trigger_comment_id = next.trigger.id;
    next.data.hint[0].trigger_comment_id = next.trigger.id;
    assert.equal(next.select(f.route), f.destination.replace(id(6), id(registration)));
  }
});

test("keeps old static routing when its exact trigger matches", () => {
  const f = audioFixture();
  const old = {
    workspace_id: f.route.workspace_id, agent_id: f.route.agent_id, issue_id: f.issue.id,
    trigger_comment_id: f.trigger.id, from: f.route.from, review_root: "C:\\reviews",
    to: "C:\\reviews\\old-receipt",
  };
  assert.equal(f.select({ routes: [old, f.route] }), old.to);
  assert.deepEqual(f.created, []);
  old.trigger_comment_id = id(25);
  assert.equal(f.select({ routes: [old, f.route] }), f.destination);
});

test("does not create directories for missing authority, task, or original audio evidence", () => {
  const changes = {
    task_read_unavailable: (f) => { f.data.hint = null; },
    wrong_native_task: (f) => { f.data.hint[0].id = id(60); },
    wrong_native_trigger: (f) => { f.data.hint[0].trigger_comment_id = id(60); },
    wrong_project: (f) => { f.issue.project_id = id(60); },
    archived_project: (f) => { f.project.archived_at = "2026-12-10T00:00:00Z"; },
    another_reviewer: (f) => { f.env.MULTICA_AGENT_ID = id(60); },
    non_running: (f) => { f.run.status = "completed"; },
    another_issue: (f) => { f.execution.issue_id = id(60); },
    different_parent_and_source: (f) => { f.execution.source_task_id = id(60); },
    human_trigger: (f) => { f.trigger.author_type = "member"; },
    edited_trigger: (f) => { f.trigger.revision = 2; },
    deleted_execution: (f) => { f.execution.deleted_at = f.execution.created_at; },
    missing_wav_attachment: (f) => { f.execution.attachments = []; },
    wrong_attachment_uploader: (f) => { f.execution.attachments[0].uploader_id = id(60); },
    missing_digest_evidence: (f) => { f.execution.content = f.execution.content.replace("sha256:", "wav:"); },
    duplicate_execution: (f) => { f.data.comments.push({ ...f.execution, id: id(60),
      attachments: [{ ...f.execution.attachments[0], comment_id: id(60) }] }); },
    wrong_adoption: (f) => { f.adoption.content = f.adoption.content.replace(id(6), id(60)); },
    mismatched_preparation: (f) => { f.prepare.content = f.prepare.content.replace("v2-p028-third", "old"); },
    wrong_reviewer_in_preparation: (f) => { f.prepare.content = f.prepare.content.replace(f.route.agent_id, id(60)); },
    mismatched_frozen_scope: (f) => { f.prepare.content = f.prepare.content.replace("听核本轮。", "另一轮。"); },
  };
  for (const [name, change] of Object.entries(changes)) {
    const f = audioFixture();
    change(f);
    assert.equal(f.select(), null, name);
    assert.deepEqual(f.created, [], name);
  }
  const f = audioFixture();
  assert.equal(f.select({ routes: [f.route, { ...f.route }] }), null);
  assert.deepEqual(f.created, []);
});

test("rejects production, reparse, and non-directory targets", () => {
  const f = audioFixture();
  assert.throws(() => f.select({ ...f.route, review_root: f.route.from + "\\child" }), /scope/);
  f.directories.realpath = (dir) => dir === f.route.review_root ? "D:\\other-root" : dir;
  assert.throws(() => f.select(), /scope/);
  assert.deepEqual(f.created, []);
  f.directories.realpath = (dir) => dir === f.destination ? "D:\\production" : dir;
  assert.throws(() => f.select(), /scope/);
  f.directories.realpath = realpath;
  f.directories.isDirectory = (dir) => dir !== f.destination;
  assert.throws(() => f.select(), /scope/);
});
