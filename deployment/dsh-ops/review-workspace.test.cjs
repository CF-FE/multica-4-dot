"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
const {selectWorkspace, rewriteExecute, nativeRows} = require("./review-workspace.cjs");
const id = n => "a0000000-aaaa-4aaa-8aaa-"+String(n).padStart(12,"0");
function fixture({ws=id(1), agent=id(2), task=id(3), issue=id(4), project=id(5), trigger=id(6)}={}) {
  const lead=id(7), daemon=id(8), runtime=id(9), source=id(10);
  const cwd="D:\\repo", env={MULTICA_TASK_ID:task,MULTICA_AGENT_ID:agent,
    MULTICA_WORKSPACE_ID:ws,LOCALAPPDATA:"C:\\Users\\test\\AppData\\Local"};
  const run={id:task,workspace_id:ws,agent_id:agent,status:"running",work_dir:cwd,
    kind:"comment",issue_id:issue,runtime_id:runtime,trigger_comment_id:trigger,
    attribution:{precise:true,source:"delegation",delegated_from_task_id:source,
      evidence:{kind:"comment",ref_id:trigger}}};
  const fields={workspace_id:ws, project_id:project};
  const data={
    "agent tasks":[structuredClone(run)],"issue runs":[run],
    "issue get":{...fields,id:issue,status:"in_review",assignee_type:"agent",assignee_id:lead},
    "project get":{workspace_id:ws,id:project,lead_type:"agent",lead_id:lead},
    "runtime list":[{id:runtime,workspace_id:ws,daemon_id:daemon}],
    "project resource":[{...fields,resource_type:"local_directory",resource_ref:{
      daemon_id:daemon,execution_mode:"in_place",local_path:cwd}}],
    "issue comment":[{id:trigger,issue_id:issue,author_type:"agent",author_id:lead,revision:1,
      source_task_id:source,content:`[@X](mention://agent/${agent})`}],
  };
  const created=[],dirs={create:d=>created.push(d),realpath:d=>d,isDirectory:()=>true},out={};
  const select=()=>selectWorkspace(env,cwd,(a,b)=>data[a+" "+b],dirs,out);
  return {env,cwd,run,data,created,dirs,out,select};
}

test("fresh projects and roles, concurrent tasks, restart and temp isolation",()=>{
  const selected=new Set();
  for (const key of ["ws","project","issue","agent","task","trigger"]) {
    const f=fixture({[key]:id(100)});
    const to=f.select();
    assert.ok(to.startsWith(f.env.LOCALAPPDATA+"\\MulticaReview\\"));
    const tmp=to+"-tmp";
    assert.deepEqual(f.out,{TEMP:tmp,TMP:tmp,TMPDIR:tmp});
    assert.equal(f.env.TEMP,undefined);
    selected.add(to);
  }
  assert.equal(selected.size,6);
  assert.ok(selected.has(fixture().select()));
});

test("native review uses evidence without keyword inference",()=>{
  const f=fixture();
  f.data["project get"].lead_id=id(53);
  f.data["issue comment"][0].author_id=id(22);
  f.data["issue comment"][0].content=" 文本变化不改变工作方式";
  assert.ok(f.select());
});

test("ordinary task, assigned writer, worktree and unverified dispatch preserve native cwd",()=>{
  for(const mutate of [
    f=>f.data["issue get"].assignee_id=f.env.MULTICA_AGENT_ID,
    f=>f.data["issue get"].status="done",
    f=>f.data["project resource"][0].resource_ref.execution_mode="worktree",
    f=>f.data["project resource"][0].resource_ref.local_path="D:\\other",
    f=>f.data["project resource"].push(f.data["project resource"][0]),
    f=>f.data["agent tasks"]=null, f=>f.data["issue runs"].push(f.run),
    f=>f.run.kind="issue", f=>f.run.work_dir="D:\\other", f=>f.run.status="completed",
    f=>f.run.attribution.precise=false, f=>f.run.attribution.source="direct_human",
    f=>f.run.attribution.evidence.ref_id=id(55),f=>f.run.attribution.delegated_from_task_id=id(44),
    f=>f.data["issue get"].project_id=id(54), f=>f.data["project get"].archived_at="2026",
    f=>f.data["issue get"].status="in_progress",
    f=>f.data["issue comment"][0].revision++,f=>f.data["issue comment"][0].source_task_id=id(43),
    f=>f.data["issue comment"][0].deleted_at="2026",f=>f.data["issue comment"][0].author_id=f.env.MULTICA_AGENT_ID,
  ]){
    const f=fixture(); mutate(f);
    assert.equal(f.select(),null,String(mutate));assert.deepEqual(f.created,[]);assert.deepEqual(f.out,{});
  }
});

function attachmentTask() {
  const f=fixture(), issue=f.data["issue get"], c=f.data["issue comment"][0];
  issue.status="in_progress";
  c.author_id=f.data["project get"].lead_id;
  c.content=JSON.stringify({mode:"isolated_task",issue:issue.id,
    agent:f.env.MULTICA_AGENT_ID,source:c.source_task_id})+"\nprocess the attachment";
  return f;
}

test("explicit lead delegation gives attachment work its own root, never a review identity",()=>{
  const f=attachmentTask(), to=f.select();
  assert.match(to,/\\MulticaTask\\[a-f0-9]{64}$/);
  assert.equal(f.out.MULTICA_DSH_TASK_WORKSPACE,to);
  assert.equal(f.out.MULTICA_DSH_REVIEW_WORKSPACE,undefined);
  assert.equal(f.out.TEMP,to+"-tmp");
  assert.notEqual(to,fixture().select());
  const frame={v:1,type:"execute",request_id:f.run.id,cwd:f.cwd,resume_session_id:"other"};
  assert.deepEqual(JSON.parse(rewriteExecute(JSON.stringify(frame),f.run.id,f.cwd,to)),
    {v:1,type:"execute",request_id:f.run.id,cwd:to});
});

test("attachment work cannot use a stale lead, truncated declaration or arbitrary directory",()=>{
  for(const mutate of [
    f=>f.data["project get"].lead_id=id(33),
    f=>f.data["issue comment"][0].content_truncated=true,
    f=>f.data["issue get"].archived_at="2026",
    f=>f.dirs.realpath=d=>d===f.cwd ? d : "D:\\other"
  ]){
    const f=attachmentTask(); mutate(f);
    assert.throws(f.select);
    assert.deepEqual(f.out,{});
  }
  for(const mutate of [
    f=>f.run.kind="direct",
    f=>f.data["issue comment"][0].content="just use isolated_task",
    f=>f.data["issue comment"][0].content=f.data["issue comment"][0].content.replace(id(4),id(18)),
    f=>f.data["project resource"][0].resource_ref.execution_mode="worktree"
  ]){
    const f=attachmentTask(); mutate(f);
    assert.equal(f.select(),null);
    assert.deepEqual(f.created,[]);
  }
});

test("reject redirected and restricted directories",()=>{
  const seed=fixture();seed.select();
  for(const target of [seed.cwd,seed.env.LOCALAPPDATA,...seed.created]){
    const f=fixture();f.dirs.realpath=d=>d===target?"C:\\other":d;
    assert.throws(f.select,/scope|source/);
  }
  const f=fixture();f.dirs.create=()=>{throw Error("EACCES")};
  assert.throws(f.select,/EACCES/);
});

test("rewrite only same Run and clear prior session",()=>{
  const f=fixture(),to=f.select();
  const request={v:1,type:"execute",request_id:f.run.id,cwd:f.cwd,resume_session_id:"old"};
  const result=JSON.parse(rewriteExecute(JSON.stringify(request),f.run.id,f.cwd,to));
  assert.equal(result.cwd,to);assert.equal(result.resume_session_id,undefined);
  assert.throws(()=>rewriteExecute(JSON.stringify(request),id(43),f.cwd,to));
  assert.equal(nativeRows({status:2}),null);
});
test("cleanup removes only empty unchanged scratch and preserves evidence", () => {
  const {cleanupEmpty} = require("./review-workspace.cjs");
  const fs = require("node:fs"), path = require("node:path");
  const root = fs.mkdtempSync(path.join(fs.realpathSync.native(require("node:os").tmpdir()),"review-"));
  const tmp = path.join(root, "tmp"), evidence = path.join(tmp,"saved");
  fs.mkdirSync(tmp);
  fs.writeFileSync(evidence,"reconcile");
  cleanupEmpty(tmp);
  assert.equal(fs.readFileSync(evidence,"utf8"),"reconcile");
  fs.unlinkSync(evidence);
  cleanupEmpty(tmp);
  assert.equal(fs.existsSync(tmp),false);
  fs.rmdirSync(root);
});

test("fresh retry requires exact original native delegation",()=>{
  const f=fixture();
  const prior={...f.run,id:id(45),status:"completed"};
  f.data["agent tasks"].push(prior);
  f.data["agent tasks"][0].attribution=f.run.attribution={source:"direct_human",precise:true,
    rerun_of_task_id:prior.id,evidence:{kind:"issue_assignment",ref_id:f.run.issue_id}};
  assert.ok(f.select());
  prior.issue_id=id(91);
  assert.equal(f.select(),null);
});

test("ongoing production stays in place except a scoped review declaration",()=>{
  const f=fixture(), c=f.data["issue comment"][0];
  f.data["issue get"].status="in_progress";
  c.author_id=id(43);
  const header={mode:"isolated_review",issue:c.issue_id,agent:f.env.MULTICA_AGENT_ID,source:c.source_task_id};
  for(const change of [{issue:id(15)},{agent:id(18)},{source:id(28)},{mode:"write"},{}]){
    c.content=JSON.stringify({...header,...change})+"\nreview";
    assert.equal(!!f.select(),!Object.keys(change).length);
  }
  c.content_truncated=true;
  assert.equal(f.select(),null);
});

test("daemon reports cwd late, authoritative project resource is still required",()=>{
  const f=fixture();
  delete f.run.work_dir;
  delete f.data["agent tasks"][0].work_dir;
  assert.ok(f.select());
  f.data["runtime list"][0].daemon_id=id(50);
  assert.equal(f.select(),null);
});

test("assigned diagnostic still requires explicit delegation and never self-review",()=>{
  const f=fixture(), c=f.data["issue comment"][0], issue=f.data["issue get"];
  issue.assignee_id=f.env.MULTICA_AGENT_ID;
  issue.status="in_progress";
  assert.equal(f.select(),null);
  c.content=JSON.stringify({mode:"isolated_review",issue:c.issue_id,agent:issue.assignee_id,source:c.source_task_id});
  assert.ok(f.select());
  issue.status="in_review";
  assert.equal(f.select(),null);
  issue.status="in_progress";
  c.author_id=issue.assignee_id;
  assert.equal(f.select(),null);
});

test('416 temporary audio workspace is exact, role-bound and expires',()=>{
  const {audioWorkspace}=require('./review-workspace.cjs');
  const env={MULTICA_AGENT_ID:'956acca2-b8a6-4c52-92fa-3718de77abb7',MULTICA_TASK_ID:id(9),
    MULTICA_WORKSPACE_ID:'e25be43b-82b6-419d-9085-bb5c5700b1af'};
  const card={id:'01a2b2bc-36e1-7b75-bd2b-3f8e455458dd',project_id:'be3d81b3-9bbd-4b58-98f6-6180911cea96',
    workspace_id:env.MULTICA_WORKSPACE_ID,status:'in_progress',assignee_type:'agent',assignee_id:env.MULTICA_AGENT_ID};
  const root='C:/ProgramData/FanrenAudioLocal/tasks/'+card.id;
  const row={id:id(9),agent_id:env.MULTICA_AGENT_ID,issue_id:card.id,workspace_id:card.workspace_id,status:'running'};
  const read=(_,cmd,i)=>cmd==='get'?card:(i===card.id?[row]:[]);
  const io={existsSync:()=>true,realpathSync:{native:x=>x},lstatSync:()=>({isDirectory:()=>true})};
  const run=()=>audioWorkspace(env,read,io,Date.parse("2026-12-27T00:00:00Z"));
  assert.equal(run(),require('node:path').win32.normalize(root+'/work'));
  assert.equal(audioWorkspace(env,read,io,Date.parse("2027-01-02T14:10:00Z")),'');
  for(const [obj,k] of [[env,'MULTICA_AGENT_ID'],[row,'status'],[card,'assignee_id'],[card,'project_id'],[row,'id']]){
    const v=obj[k];obj[k]='other';assert.equal(run(),'');obj[k]=v;
  }
  io.realpathSync.native=()=>'';assert.equal(run(),'');
});
