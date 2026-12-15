'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {resolveBank} = require('./hindsight-project-binding.cjs');
const workspace='e25be43b-82b6-419d-9085-bb5c5700b1af';
const task='01111111-1111-1111-1111-111111111111';
const agent='02222222-2222-2222-2222-222222222222';
const card='03333333-3333-3333-3333-333333333333';
const project='04444444-4444-4444-4444-444444444444';
const env={MULTICA_WORKSPACE_ID:workspace, MULTICA_TASK_ID:task, MULTICA_AGENT_ID:agent, MULTICA_TOKEN:'mat_fixture'};
const run={workspace_id:workspace,id:task,agent_id:agent,issue_id:card,status:'running'};
const issue={workspace_id:workspace,id:card,project_id:project};
function resolve({identity=env, rows=[run], cardInfo=issue, routes={[project]:'multica-4-dot'}}={}) {
  return resolveBank(identity,(kind)=>kind==='agent'?rows:cardInfo,routes);
}
test('only registered scoped banks',()=>{
 for(const bank of ['multica-4-dot','fanren-work'])assert.equal(resolve({routes:{[project]:bank}}),bank);
 for(const bank of ['default','other',undefined])assert.equal(resolve({routes:{[project]:bank}}),null);
 assert.equal(resolve({routes:{[project]:'fanren-work',[card]:'fanren-work'}}),null);
});
test('unknown identity, another project or stale run disables recall',()=>{
 for (const f of Object.keys(env))assert.equal(resolve({identity:{...env,[f]:''}}),null);
 for (const rows of [[],[run,run],[{...run,agent_id:task}],[{...run,status:'completed'}],[{...run,workspace_id:project}]])assert.equal(resolve({rows}),null);
 for (const cardInfo of [{...issue,workspace_id:project},{...issue,id:task},{...issue,project_id:card}])assert.equal(resolve({cardInfo}),null);
});
