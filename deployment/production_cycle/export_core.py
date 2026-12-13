"""Produce a deterministic stdlib-only library. No host launcher, ledger or project policy."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo

HERE = Path(__file__).resolve().parent
MODULES = ("engine", "pause_repair", "history", "evidence", "handoff_trace", "outcome", "project_probe", "selection")
SUITES = ("project_contract", "pause_repair", "history", "evidence", "trace_outcome", "project_probe", "selection")


def build():
    buf = BytesIO()
    with ZipFile(buf, "w") as package:
        package.writestr(ZipInfo("production_cycle/__init__.py"), b"")
        for name in MODULES:
            package.writestr(ZipInfo(f"production_cycle/{name}.py"), (HERE/(name+".py")).read_bytes())
    with TemporaryDirectory() as tmp:
        path = Path(tmp)
        with ZipFile(buf) as package:
            package.extractall(path)
        for suite in SUITES:
            test = "test_"+suite+".py"
            (path/"production_cycle"/test).write_bytes((HERE/test).read_bytes())
        subprocess.run([sys.executable, "-I", "-B", "-m", "unittest", "discover", "-s", "production_cycle"],
                       cwd=path, check=True, timeout=60)
    return buf.getvalue()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: export_core.py NEW_ARCHIVE.zip")
    payload = build()
    with Path(sys.argv[1]).open("xb") as out:
        out.write(payload)
    print(sha256(payload).hexdigest())
