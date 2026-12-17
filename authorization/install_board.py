"""Install/update the mac-work single-user board under the current login."""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys

if sys.platform != "darwin" or not os.getuid():
    sys.exit("Requires mac-work operator login")
os.umask(0o077)
source = Path(__file__).resolve().parent
target = Path.home() / ".config/multica-guard-board"
label = "com.cf-fe.multica-guard-board"
plist = Path.home() / "Library/LaunchAgents" / (label + ".plist")
domain = f"gui/{os.getuid()}"
service = domain + "/" + label
(target / "board").mkdir(parents=True, exist_ok=True)
plist.parent.mkdir(parents=True, exist_ok=True)
if subprocess.run(["launchctl", "print", service], stdout=subprocess.DEVNULL,
                  stderr=subprocess.DEVNULL).returncode == 0:
    subprocess.run(["launchctl", "bootout", service], check=True)
for item in ("board_server.py", "board.sql", "board/index.html", "protocol.py",
             "bindings.json", "policy.py"):
    shutil.copyfile(source / item, target / item)
plist.write_bytes(plistlib.dumps(dict(
    Label=label, RunAtLoad=True, KeepAlive=True, WorkingDirectory=str(target),
    ProgramArguments=[sys.executable, "-IB", str(target / "board_server.py")],
    EnvironmentVariables={"PATH": "/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
                          "HOME": str(Path.home())},
    StandardErrorPath=str(target / "error.log"),
)))
subprocess.run(["launchctl", "bootstrap", domain, str(plist)], check=True)
