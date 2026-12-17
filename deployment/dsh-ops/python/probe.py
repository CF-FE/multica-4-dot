"""Run under the DSH token, inside an isolated, disposable workspace."""
import os
from pathlib import Path
import sys
import tempfile


def check(parent):
    with tempfile.TemporaryDirectory(dir=parent) as root:
        import win32security as security
        import win32api
        token = security.OpenProcessToken(win32api.GetCurrentProcess(), 8)
        try:
            user = security.ConvertSidToStringSid(security.GetTokenInformation(token, security.TokenUser)[0])
        finally:
            token.Close()
        acl = security.GetFileSecurity(root, security.DACL_SECURITY_INFORMATION).GetSecurityDescriptorDacl()
        allowed = {security.ConvertSidToStringSid(ace[2]) for ace in
                   (acl.GetAce(i) for i in range(acl.GetAceCount())) if ace[0][0] == 0}
        others = allowed - {user, "S-1-5-18", "S-1-5-32-544"}
        assert len(others) == 1 and others.pop().startswith("S-1-4-"), allowed
        child = Path(root) / "child"
        child.mkdir()
        with tempfile.TemporaryDirectory(dir=child) as nested:
            with tempfile.NamedTemporaryFile(dir=nested) as marker:
                marker.write(b"ok")
                marker.seek(0)
                assert marker.read() == b"ok"
        assert not Path(nested).exists()
    assert not Path(root).exists()
    print("PASS nested/read/write/cleanup", parent or "default")


if __name__ == "__main__":
    if not sys.flags.isolated or not sys.dont_write_bytecode or not __debug__:
        raise RuntimeError("use -IB without -O")
    print(sys.executable, sys.version, "adapter:", tempfile._os is not os, flush=True)
    assert tempfile._os is not os and sys.flags.no_site == 0
    check(Path.cwd())
    check(None)
