import { test } from "node:test";
import assert from "node:assert/strict";
import register, {check} from "./multica-cleanup.ts";

const cwd = "C:\\Users\\worker\\multica_workspaces\\project\\run\\worktree";
const bash = command => ({ toolName: "bash", input: {command} });
// Data only. Never hand these strings to a shell.
const incident = 'ROOT="$(cd ./fixture && pwd -W)"\n"$PY" -c \'import pathlib,shutil,sys; p=pathlib.Path(sys.argv[1]); shutil.rmtree(p)\' "$ROOT"';
test("original failure and each of the two individual steps", () => {
  for (const cmd of [incident, ...incident.split("\n")]) assert.equal(check(bash(cmd),cwd).block,true);
});
test("recursive operations in common worker tools", () => {
  for (const command of ["rm -fr .", "rm --recursive a", "Remove-Item -LiteralPath $x -Force -Recurse",
    "cmd /c rd /s /q x", "rmdir /S X", "git clean -fd", "find . -delete",
    "node -e 'fs.rmSync(path, {recursive:true})'", "robocopy dir target /mir"]) {
    assert.equal(check(bash(command),cwd)?.block,true, command);
  }
  assert.equal(check({toolName:"eval",input:{code:"shutil.rmtree(path)"}},cwd).block,true);
  assert.equal(check({toolName:"powershell",input:{command:"Remove-Item tmp -Recurse"}},cwd).block,true);
  assert.equal(check({toolName:"cmd",input:{command:"rd /s tmp"}},cwd).block,true);
});
test("legacy cwd and explicit protected target", () => {
  assert.equal(check(bash("run"),"d:/FANREN-workspace/old").block,true);
  assert.equal(check(bash("cd D:/fanren-workspace"),cwd).block,true);
  assert.equal(check({toolName:"write",input:{path:"D:\\fanren-workspace\\a"}},cwd).block,true);
  assert.equal(check(bash("run"),"X:/demo/item",["x:/demo"]).block,true);
});
test("regular tools and guarded release remain available", () => {
  for (const command of ["git status", "python -IB scratch.py release RUN RECEIPT",
    "multica issue comment list CLOU-1", "python -B -m unittest discover"]) {
    assert.equal(check(bash(command),cwd),undefined);
  }
  assert.equal(check({toolName:"write",input:{path:"result.md",content:incident}},cwd),undefined);
  assert.equal(check({toolName:"read",input:{path:"log"}},cwd),undefined);
});
test("install tool_call hook, no child process", () => {
  const hooks = {};
  register({on(event,handler) {hooks[event]=handler;}});
  assert.equal(typeof hooks.tool_call,"function");
  if (process.platform === "win32") {
    delete process.env.MULTICA_TASK_ID;
    delete process.env.MULTICA_WORKSPACE_ID;
    delete process.env.MULTICA_TASK_ENV_FILE;
    assert.equal(hooks.tool_call(bash("pwd"),{cwd:"D:/fanren-workspace"}).block,true);
    process.env.MULTICA_TASK_ID="isolated-test";
    assert.equal(hooks.tool_call(bash(incident)).block,true);
    assert.equal(hooks.tool_call(bash("git status")),undefined);
  }
});
