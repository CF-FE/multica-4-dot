"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { nativeRows, resolveRoute, rewriteExecute } = require("./review-workspace.cjs");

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
