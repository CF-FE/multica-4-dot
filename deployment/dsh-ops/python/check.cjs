'use strict';
// Run with the host's existing DSH ACL package, without model or network calls.
const fs = require('node:fs');
const path = require('node:path');
const { AclSandbox, workspaceWriteSid, tempWriteSid } = require(process.argv[2]);
const python = process.argv[3];
const parent = fs.mkdtempSync(path.join(__dirname, 'sandbox-'));
const workspace = path.join(parent, 'work');
const temp = path.join(parent, 'temp');
const outside = path.join(parent, 'outside');
for (const dir of [workspace, temp, outside]) fs.mkdirSync(dir);

async function run(mode) {
  const box = new AclSandbox({
    writableDirs: mode === 'workspace-write' ? [workspace] : [],
    mode,
    ...(mode === 'workspace-write' ? {
      tempDir: temp, writeSid: workspaceWriteSid(workspace), tempWriteSid: tempWriteSid(temp),
    } : {}),
  });
  await box.init();
  try {
    async function invoke(args) {
      const child = box.spawn({ command: python, args: ['-IB', '-X', 'utf8', ...args], cwd: workspace });
      const {stdout, stderr, exitCode} = await child.wait();
      console.log(String(stdout), String(stderr), exitCode);
      if (exitCode !== 0 || String(stderr).includes('Error in sitecustomize')) throw Error('probe failed');
    }
    if (mode === 'workspace-write') {
      await invoke([path.join(__dirname, 'probe.py')]);
    }
    await invoke(['-c', [
      'import sys,tempfile,os; tempfile.TMP_MAX=4',
      'for d in sys.argv[1:]:',
      ' try: tempfile.mkdtemp(dir=d)',
      ' except (PermissionError,FileExistsError): print("PASS denied",d)',
      ' else: raise RuntimeError("unexpected write access")',
    ].join('\n'), outside, ...(mode === 'read-only' ? [workspace, temp] : [])]);
  } finally {
    box.dispose();
  }
}

(async () => {
  process.env.TEMP = process.env.TMP = temp;
  await run('workspace-write');
  await run('read-only');
  if (fs.readdirSync(outside).length || fs.readdirSync(workspace).length) throw Error('unexpected residue');
  console.log('PASS DSH ACL boundary');
})().catch(error => { console.error(error); process.exitCode = 1; })
  .finally(() => fs.rmSync(parent, {recursive: true, force: true}));
