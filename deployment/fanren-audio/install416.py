"""Offline disabled staging from independently pinned artifacts. No host or state."""
from hashlib import sha256
import json
from pathlib import Path
import sys

BASE = Path(__file__).resolve().parent
PINS = {
    "managed_voice.py":"82f23b50bd441d6fb95d7fecb3753788c175c163d0aebbd8e9ae4b6b530fd25c",
    "guard_writer.py":"5481113ae6f343baacbb023659a91c2644d3ee43485bb3cf0b8fa24e10d23b02",
    "job_observer.py":"57d1b180edb9ea7a263f1b478683947f0aca5290affbaa108d07b15a25236808",
    "qa_contract.py":"f53d3007825b2ec39886db854b162b8e803bdcbc92800ad01e58bf55d19e9fe9",
    "416-inputs.json":"9f2731d0c14b0023336c17a8fb8de0897ec2e3d8d9d00e8fa1fff60653e5d9db",
}


def stage(target, client, content, bridge_pin):
    paths = {"managed_voice.py":BASE/"managed_voice.py",
             "guard_writer.py":BASE.parents[1]/"authorization/guard_writer.py",
             "job_observer.py":BASE/"supervisor/job_observer.py",
             "qa416.py":BASE/"qa416.py", "qa_contract.py":client, "416-inputs.json":content}
    pins = dict(PINS, **{"qa416.py":bridge_pin})
    data = {}
    for name, path in paths.items():
        if path.resolve(strict=True) != path.absolute():
            raise ValueError("redirected input")
        data[name] = path.read_bytes()
        if sha256(data[name]).hexdigest() != pins[name]:
            raise ValueError(name)
    if b"\nRELEASE = None " not in data["qa416.py"] or target.absolute() != target.resolve():
        raise ValueError("disabled stage only")
    target.mkdir(mode=0o700)
    for name, raw in data.items():
        with (target/name).open("xb") as f:
            f.write(raw)
    actual = {p.name:sha256(p.read_bytes()).hexdigest() for p in target.iterdir()}
    if actual != pins:
        raise ValueError("quarantine stage")
    return actual


if __name__ == "__main__":
    _, root, client, content, expected = sys.argv
    print(json.dumps(stage(Path(root), Path(client), Path(content), expected), sort_keys=True))
