"""Prepare an overlay for the existing private Hindsight App, using its verified export."""
import argparse
import json
from pathlib import Path
import zipfile


def package(export, stage, version, output):
    plugin = export["plugin"]
    files = export["contents"]
    name = "dev-6b1629a8aaa481919bd0ec9a0ef22b13"
    app = json.loads(files[".app.json"])["apps"][name]["id"]
    old = json.loads(files[".codex-plugin/plugin.json"])
    if (app != "asdk_app_" + name[4:] or plugin["plugin_id"] != "plugin_" + app
            or plugin["scope"] != "USER" or plugin["discoverability"] != "PRIVATE"
            or old["name"] != name or old["version"] != plugin["version"]):
        raise ValueError("Wrong App, scope or version")
    parsed = version.split(".")
    if len(parsed) != 3 or tuple(map(int, parsed)) <= tuple(map(int, old["version"].split("."))):
        raise ValueError("Choose a higher release version")
    if old.get("skills", "./skills") != "./skills" or old["apps"] != "./.app.json":
        raise ValueError("Unexpected plugin paths")
    if "plugin.json" in files:
        root = json.loads(files["plugin.json"])
    else:
        if set(old) != {"name", "description", "version", "author", "interface", "apps"}:
            raise ValueError("Legacy metadata needs explicit mapping")
        root = {"$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
                **{k: old[k] for k in ("name", "description", "version", "author")},
                "extensions": {"com.openai": {k: old[k] for k in ("interface", "apps")}}}
    for key in ("name", "version", "description", "author", "interface", "apps"):
        if root["extensions"]["com.openai"].get(key, root.get(key)) != old[key]:
            raise ValueError(f"Manifest mismatch: {key}")
    root["version"] = old["version"] = version
    old["skills"] = "./skills"
    paths = [p for p in (stage / "skills").rglob("*") if p.is_file()]
    expected = {"skills/hindsight-memory/" + n for n in ("SKILL.md", "SOURCE.json", "LICENSE")}
    expected.update("skills/memory-curator/" + n for n in (
        "SKILL.md", "LICENSE", "references/hindsight-workflow.md", "references/hindsight-evaluation.md"))
    if {p.relative_to(stage).as_posix() for p in paths} != expected or any(
            p.is_symlink() or not p.stat().st_size for p in paths):
        raise ValueError("Incomplete cloud skills")
    with zipfile.ZipFile(output, "x", zipfile.ZIP_DEFLATED) as z:
        z.writestr("plugin.json", json.dumps(root, ensure_ascii=False, indent=2))
        z.writestr(".codex-plugin/plugin.json", json.dumps(old, ensure_ascii=False, indent=2))
        for path in paths:
            rel = path.relative_to(stage)
            z.write(path, rel.as_posix())
    print(plugin["plugin_id"], plugin["current_release_id"], version, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path, help="Verified Plugin Creator get_plugin_files result")
    parser.add_argument("stage", type=Path, help="cloud directory produced by build_skills.py")
    parser.add_argument("version")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    package(json.loads(args.export.read_bytes()), args.stage, args.version, args.output)
