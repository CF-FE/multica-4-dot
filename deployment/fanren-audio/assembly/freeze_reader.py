"""Extract only index validation from the archived CLOU-123 reader package."""
from hashlib import sha256
import json
from pathlib import Path
import sys

SOURCE = "206a0289ceeab8c4d3783de357b507a8d5959b8f777d925c5cb1a2cc7ec48f11"
FILES = ("role_reader.py", "role_scopes.json", "audio_pace.py", "role_first.py", "role_cast.py",
         "win_role.py", "selection_plan.py", "win_assembly.py", "audio_integrity.py", "audio_pace_policy.py")


def digest(files):
    hashes = {name: sha256(raw).hexdigest() for name, raw in files.items()}
    return sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()


def extract(source):
    files = {name: (source/name).read_bytes() for name in FILES}
    if digest(files) != SOURCE:
        raise ValueError("changed source")
    return {
        "selection_plan.py": files["selection_plan.py"],
        "role_scopes.json": files["role_scopes.json"],
        "role_reader.py": files["role_reader.py"].split(b"def original(")[0],
        "win_assembly.py": files["win_assembly.py"].split(b"def prepare(")[0].replace(
            b"from role_first import binding", b"").replace(b"read_base, measure", b"read_base"),
    }


if __name__ == "__main__":
    frozen = extract(Path(sys.argv[1]))
    folder = Path(sys.argv[2])/digest(frozen)
    folder.mkdir()
    for name, raw in frozen.items():
        (folder/name).write_bytes(raw)
    print(folder)
