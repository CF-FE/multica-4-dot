"""Dry-run CLOU-99 retirement. Only reads files. Never loads the inspected modules."""
from collections import deque
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit import BASE, HISTORY, ORIGINALS, PIN, digest, verify_history


def trace(files, targets, original):
    """Find a shortest concrete dependency path per consumer, retaining duplicate copies."""
    index = {}
    for name, raw in files.items():
        index.setdefault(digest(raw), []).append(name)
    if digest(files[original]) != ORIGINALS[original]:
        raise ValueError("original digest mismatch")
    queue = deque([[name] for name in targets])
    seen = set()
    while queue:
        path = queue.popleft()
        name = path[-1]
        if name in seen:
            continue
        seen.add(name)
        if digest(files[name]) == ORIGINALS[original]:
            return path
        for key in sorted(set(PIN.findall(files[name]))):
            for child in sorted(index.get(key.decode(), [])):
                queue.append(path + [child])
    return []


def inventory(root, package):
    root = root.resolve(strict=True)
    def read(name):
        path = root / name
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError("unexpected evidence path")
        return path.read_bytes()

    files = {p.relative_to(root).as_posix(): read(p.relative_to(root))
             for p in root.glob("clou*/tools/*.py")}
    source = {sha: BASE + name for name, sha in HISTORY.values()}
    if any(digest(files[name]) != sha for sha, name in source.items()):
        raise ValueError("historical source changed")
    if not PIN.fullmatch(package.encode()):
        raise ValueError("full role package digest required")
    role = "audio-speed-runtime/role-readers/" + package + "/"
    supervisor = "audio-speed-bridge/audio_speed_supervisor.py"
    files[supervisor] = read(supervisor)
    cast = read(role + "role_cast.py")
    scopes = read(role + "role_scopes.json")
    episodes = json.loads(scopes)["episodes"]
    if not episodes or b"native_sha256" not in cast or b"continue_episode.py" not in cast:
        raise ValueError("unknown role loader")
    entries = [supervisor]
    for episode in episodes.values():
        path = episode["directory"] + "/tools/continue_episode.py"
        if digest(files[path]) != episode["native_sha256"]:
            raise ValueError("episode pin mismatch")
        entries.append(path)
    history = {}
    for group in HISTORY:
        for req in sorted((root / "clou99-0904" / group).glob("*/request.json")):
            rel = req.relative_to(root).as_posix()
            body = read(rel)
            verify_history(json.loads(body), group, req.parent.name, source)
            history[rel] = digest(body)
        if not any(Path(name).parent.parent.name == group for name in history):
            raise ValueError("missing historical group")
    if len(history) != 18:
        raise ValueError("historical request count changed")
    paths = {name: {original: trace(files, [name], original) for original in ORIGINALS}
             for name in entries}
    dependencies = {n for row in paths.values() for chain in row.values() for n in chain}
    fingerprints = {n: digest(files[n]) for n in sorted(dependencies | set(entries))}
    return dict(switch_allowed=False, package=package, role_cast=digest(cast), scopes=digest(scopes),
                paths=paths, fingerprints=fingerprints, history=history)


if __name__ == "__main__":
    print(json.dumps(inventory(Path(sys.argv[1]), sys.argv[2]), sort_keys=True))
