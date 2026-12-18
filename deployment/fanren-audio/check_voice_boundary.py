"""Run -IB from a sealed Windows acceptance bundle. No live write, CUDA or token output."""
from contextlib import redirect_stdout
import ctypes
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from uuid import UUID

HERE = Path(__file__).resolve().parent
ROOT = Path("D:/fanren-workspace")
DOWNLOADS = Path("D:/fanren-work/_preparation/model-readiness-20261026/downloads")


def access(path, mask):
    # OPEN_EXISTING, share all. Only request a handle, never read or change data.
    dll = ctypes.WinDLL("kernel32", use_last_error=True)
    open_file = dll.CreateFileW
    open_file.restype = ctypes.c_void_p
    handle = open_file(str(path), mask, 7, None, 3, 0x02000000, None)
    if handle == ctypes.c_void_p(-1).value:
        code = ctypes.get_last_error()
        return "denied" if code == 5 else f"error_{code}"
    if not dll.CloseHandle(ctypes.c_void_p(handle)):
        raise ctypes.WinError()
    return "allowed"


def boundaries():
    readers = ROOT/"audio-speed-runtime/role-readers"
    paths = {name: DOWNLOADS/name/"model.safetensors" for name in ("base", "custom_voice")}
    paths["bridge"] = ROOT/"audio-speed-bridge/managed_voice.py"
    paths["role"] = readers/(HERE/"revision.txt").read_text().strip()/"managed_voice.py"
    return {key: {op: access(p, mask) for op, mask in
                  (("read", 1), ("write", 2), ("delete", 65536), ("acl", 262144))}
            for key, p in paths.items()}


def isolated():
    import audio_speed_bridge as bridge
    import test_managed_voice
    import test_win_managed_speed
    suite = unittest.TestSuite()
    for module in (test_managed_voice, test_win_managed_speed):
        for name in unittest.defaultTestLoader.getTestCaseNames(module.Managed):
            if name != "test_complete_worker_with_isolated_model_and_real_wav":
                suite.addTest(module.Managed(name))
    result = unittest.TestResult()
    suite.run(result)
    if not result.wasSuccessful() or result.skipped or result.testsRun < 9:
        raise RuntimeError([t.id() for t, _ in result.errors + result.failures + result.skipped])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        (root/"audio-speed-state").mkdir()
        (root/"audio-speed-state/slots.sqlite").touch()
        ids = [str(UUID(int=i)) for i in range(1, 5)]
        args = SimpleNamespace(action="check", issue=ids[2], registration=ids[3], revision=1, slot="fixture")
        policy = dict(workspace_id=ids[0], project_id=ids[1], workspace_root=str(root))
        with redirect_stdout(StringIO()) as buf:
            code = bridge.win_main(args, policy, None)
        if code or json.loads(buf.getvalue())["status"] != "unclaimed":
            raise RuntimeError("unexpected bridge outcome")
    return dict(synthetic=result.testsRun, bridge="unclaimed")


def main():
    if not (sys.flags.isolated and sys.dont_write_bytecode and sys.platform == "win32"):
        raise SystemExit("Windows -IB required")
    sys.path.insert(0, str(HERE))
    import check_win_identity as identity
    report = dict(access=boundaries(), execution_permitted=False)
    try:
        report.update(identity.verify_identity(HERE, identity.DIGESTS, identity.native))
        report["task_hash"] = sha256(report.pop("task").encode()).hexdigest()[:16]
    except Exception as error:
        report["identity_error"] = type(error).__name__
    print(json.dumps(report), flush=True)
    print(json.dumps(isolated()), flush=True)
    return 0 if report.get("identity") == "verified" else 2


if __name__ == "__main__":
    raise SystemExit(main())
