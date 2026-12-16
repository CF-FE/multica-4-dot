"""Stage the reviewed commits and host-specific overlays without copying local caches."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
HINDSIGHT = "d05ae1161ebcf6a32132a5628376dbb5e0f5be5a"
CURATOR = "1118e083e1ca4ecd16e60f76f4d7727b225f470b"


def source(repo, commit, path):
    return subprocess.check_output(["git", "-C", str(repo), "show", f"{commit}:{path}"])


def stage(output, hindsight_repo, curator_repo):
    output.mkdir(mode=0o700, exist_ok=False)
    base = "plugin/hindsight-memory/skills/hindsight-memory/"
    shared = {n: source(hindsight_repo, HINDSIGHT, base + n)
              for n in ("SKILL.md", "SOURCE.json", "LICENSE")}
    meta = json.loads(shared["SOURCE.json"])
    if sha256(shared["SKILL.md"]).hexdigest() != meta["adapted_sha256"]:
        raise ValueError("Unexpected Hindsight skill digest")
    def adapt(host, note):
        files = shared.copy()
        files["SKILL.md"] = shared["SKILL.md"].rstrip() + b"\n\n" + (HERE / f"win-{host}.md").read_bytes()
        provenance = dict(meta, base_sha256=meta["adapted_sha256"],
                          adapted_sha256=sha256(files["SKILL.md"]).hexdigest(),
                          adaptation=meta["adaptation"] + " " + note)
        files["SOURCE.json"] = (json.dumps(provenance, indent=2) + "\n").encode()
        return files

    hermes = adapt("hermes", "Retain the Hermes canonical append and digest instructions.")
    windows = adapt("kimi", "Retain the Windows Kimi project proxy instructions.")
    windows["scripts/win_kimi_memory.py"] = (HERE / "win_kimi_memory.py").read_bytes()
    kimi = {"SKILL.md": (HERE / "kimi-project-memory.md").read_bytes(),
            "scripts/project_memory.py": (HERE / "project_memory.py").read_bytes()}
    prefix = "plugins/memory-curator/skills/memory-curator/references/"
    curator = {"SKILL.md": (HERE / "memory-curator.md").read_bytes(),
               "LICENSE": source(curator_repo, CURATOR, "LICENSE")}
    for n in ("hindsight-workflow.md", "hindsight-evaluation.md"):
        body = source(curator_repo, CURATOR, prefix + n).decode()
        # These two file-store experiments are separate tools, not bundled dependencies.
        for script in ("memory_outcomes.py", "memory_benchmark.py"):
            body = body.replace(f"[{script}](../scripts/{script})", f"`{script}`")
        curator["references/" + n] = body.encode()
    for path, files in (("shared/hindsight-memory", shared),
                        ("hermes/hindsight-memory", hermes),
                        ("multica/hindsight-memory", windows),
                        ("multica/kimi-project-memory", kimi),
                        ("multica/memory-curator", curator),
                        ("cloud/skills/hindsight-memory", shared),
                        ("cloud/skills/memory-curator", curator)):
        for name, data in files.items():
            target = output / path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        print(path, len(files), sha256(files["SKILL.md"]).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--hindsight-repo", type=Path, default=HERE.parents[2] / "mymcp-4-codexcloud")
    parser.add_argument("--curator-repo", type=Path, default=HERE.parents[2] / "memory-curator")
    args = parser.parse_args()
    stage(args.output, args.hindsight_repo, args.curator_repo)
