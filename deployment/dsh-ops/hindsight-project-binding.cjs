'use strict';

// DSH preloader. The native Run owns the Issue and the project, including worktrees.
const fs = require('node:fs');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const workspace = 'e25be43b-82b6-419d-9085-bb5c5700b1af';
const workspaceDirectory = 'cloud-work-bb5c5700b1af';
const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;
const banks = new Set(['multica-4-dot', 'fanren-work']);

function resolveBank(env, read, routes) {
  const agent = env.MULTICA_AGENT_ID;
  const task = env.MULTICA_TASK_ID;
  if (env.MULTICA_WORKSPACE_ID !== workspace || !uuid.test(task) || !uuid.test(agent)
      || !env.MULTICA_TOKEN?.startsWith('mat_')) return null;
  const matches = read('agent', 'tasks', agent, '--limit', '20').filter(row => row.id === task);
  const run = matches[0];
  if (matches.length !== 1 || run.workspace_id !== workspace || run.status !== 'running'
      || run.agent_id !== agent || !uuid.test(run.issue_id)) return null;
  const issue = read('issue', 'get', run.issue_id);
  if (issue.id !== run.issue_id || issue.workspace_id !== workspace || !uuid.test(issue.project_id)) return null;
  const bank = routes[issue.project_id];
  return banks.has(bank) && Object.values(routes).filter(b => b === bank).length === 1 ? bank : null;
}

function configure(env) {
  const root = __dirname;
  const disabled = path.join(root, 'hindsight-disabled.json');
  env.HINDSIGHT_CONFIG = disabled;
  env.MULTICA_DSH_HINDSIGHT_CONFIG = disabled;
  env.HINDSIGHT_DISABLED = '1';
  delete env.MULTICA_DSH_BANK;
  env.HINDSIGHT_DIAG_FILE = path.join(root, 'hindsight-diagnostics.jsonl');
  try {
    const cli = path.join(env.USERPROFILE, '.multica', 'bin', 'multica.exe');
    if (!env.MULTICA_CLI_PATH || path.resolve(env.MULTICA_CLI_PATH).toLowerCase() !== cli.toLowerCase()) return;
    const catalog = path.join(root, '..', 'hindsight', 'omp-project-banks.json');
    const routes = JSON.parse(fs.readFileSync(catalog, 'utf8').replace(/^\uFEFF/, '')).multicaWorkspaces[workspaceDirectory];
    const read = (...args) => {
      const result = spawnSync(cli, ['--workspace-id', workspace, ...args, '--output', 'json'],
        { timeout: 4200, windowsHide: true, encoding: 'utf8', maxBuffer: 4194304, stdio: ['ignore', 'pipe', 'ignore'] });
      if (result.status !== 0) throw new Error('native query failed');
      return JSON.parse(result.stdout);
    };
    const bank = resolveBank(env, read, routes);
    if (!bank) return;
    const location = path.join(root, 'hindsight-' + bank + '.json');
    const cfg = JSON.parse(fs.readFileSync(location, 'utf8'));
    if (cfg.disabled !== false || cfg.bankId !== bank || cfg.serverMode !== 'self-hosted'
        || cfg.apiUrl !== 'http://127.0.0.1:8888' || cfg.autoInject !== 'recall'
        || cfg.gitIngest !== 'none' || ['autoUpdate', 'retainSessions', 'autoSeed', 'codebaseSurvey',
          'manageBankConfig', 'dynamicBankId', 'resolveWorktrees'].some(k => cfg[k] !== false)) return;
    env.HINDSIGHT_CONFIG = location;
    env.MULTICA_DSH_HINDSIGHT_CONFIG = location;
    env.MULTICA_DSH_BANK = bank;
    // Only the verified project's explicit disabled:false overrides the safe environment default.
  } catch {
    // Keep the task running without memory on a failed or incomplete identity lookup.
    process.stderr.write('DSH Hindsight: project binding unavailable; recall disabled.\n');
  }
}

const entry = process.argv[1]?.replace(/\\/g, '/').toLowerCase();
const profile = process.argv.indexOf('--profile');
if (entry?.endsWith('/@deepseek-ai/dsh-desktop-host/lib/cli.js')
    && profile > 0 && process.argv[profile+1] === 'multica' && process.argv.includes('--stdio')) {
  configure(process.env);
}
module.exports = { resolveBank };
