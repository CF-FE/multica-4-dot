// OMP tool-call guard for managed Windows jobs. The primary control is the
// daemon's isolated worktree. Command inspection cannot sandbox arbitrary code.
import { win32 } from "node:path";

const protectedRoots = ["D:\\fanren-workspace"];
const shells = new Set(["bash", "eval", "python", "shell", "powershell", "pwsh", "cmd", "exec"]);
const message = "Multica cleanup blocked. Keep evidence. Release only the current Run's empty scratch directory with scratch.py and its receipt.";

function under(cwd: string, root: string) {
  const name = win32.normalize(cwd).toLowerCase();
  const base = win32.normalize(root).toLowerCase();
  return name === base || name.startsWith(base + "\\");
}

function managed(cwd: string) {
  return process.platform === "win32" && (
    !!(process.env.MULTICA_TASK_ID || process.env.MULTICA_WORKSPACE_ID || process.env.MULTICA_TASK_ENV_FILE)
    || /[\\/]multica_workspaces(?:[\\/]|$)/i.test(cwd)
    || protectedRoots.some(root => under(cwd, root))
  );
}

function recursive(text: string) {
  const cmd = text.replace(/(?:\\|`|\^)\r?\n/g, "").replace(/["']/g, "");
  return /\bpwd\s+-W\b/.test(cmd)
    || /\b(?:rmtree|removedirs|remove_all|RemoveAll|DeleteDirectory)\s*\(/i.test(cmd)
    || /\b(?:rmSync|rm|rmdirSync|rmdir)\s*\([^)]*\brecursive\s*:\s*true/i.test(cmd)
    || /(?:^|[\s;&|(/])(?:rm|del|erase|rd|rmdir|remove-item|ri)(?:\.exe)?\s+[^;\r\n|&]*?(?:--recursive\b|-[a-z]*r[a-z]*\b|\/s\b)/im.test(cmd)
    || /\b(?:directory\]::delete|directory\.delete)\s*\([^)]*\$?true/i.test(cmd)
    || /\bfind\b[^;\n]*\s-delete\b|\bgit\s+clean\b|\brobocopy\b[^;\n]*\/(?:mir|purge)\b/i.test(cmd);
}

export function check(event: any, cwd: string, roots: string[] = protectedRoots) {
  const tool = event.toolName;
  const shell = shells.has(tool);
  if (!shell && !["write", "edit", "ast_edit", "delete", "remove"].includes(tool)) return;
  const input = event.input;
  if (!input || !cwd) return {block: true, reason: message};
  const text = shell ? Object.values(input).map(v => typeof v === "string" ? v : JSON.stringify(v)).join("\n")
    : [input.path, input.file, input.file_path, input.cwd, input.paths].flat().filter(Boolean).join("\n");
  const target = text.replace(/[\\/]+/g, "\\").toLowerCase();
  for (const root of roots) {
    const base = win32.normalize(root).toLowerCase();
    if (under(cwd, root) || target.includes(base)) {
      return {block: true, reason: "Multica protected workspace. Use the isolated Run directory."};
    }
  }
  if ((shell && (!text.trim() || recursive(text))) || ["delete","remove"].includes(tool)) {
    return {block: true, reason: message};
  }
}

export default function register(pi: any) {
  pi.on("tool_call", (event: any, ctx: any) => {
    try {
      const dirs = [process.cwd()];
      if (typeof ctx?.cwd === "string") dirs.push(ctx.cwd);
      if (dirs.some(managed)) {
        for (const dir of dirs) {
          const denied = check(event,dir);
          if (denied) return denied;
        }
      }
    } catch {
      return {block: true, reason: message};
    }
  });
}
