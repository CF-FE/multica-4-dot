"""Read-only service client and native command receipts for both adapters."""
import json
from pathlib import Path
import subprocess
from .engine import Conflict, require


def checked_json(command, data=None, timeout=60, *, check_ledger=False):
    proc = subprocess.run(command, input=data, text=True, capture_output=True, timeout=timeout)
    if proc.returncode and not (check_ledger and proc.returncode == 2):
        # Never copy a credential-bearing subprocess command or raw stderr into a comment.
        reason = next((marker for marker in (
            "pilot service connection failed; retry the original checkpoint",
            "the pilot registration was already frozen with a different input",
            "prior result was not current and available before this decision",
            "the prior failure already has a successor registration",
            "registration receipt is pending", "prior result is outside the accepted pilot project",
            "the project launcher could not read the original speed ticket",
            "no current speed execution ticket for the exact registration",
            "SSH Mac authority readback timed out",
            "native Issue, Run or scheduling read failed",
            "the current original GPU window is closed",
            "the original GPU window has no explicit lifetime, has not started or expired",
            "timed out after 25 seconds", "Connection timed out", "Permission denied",
            "inactive, unavailable or inconsistent native Run context",
        ) if marker in proc.stderr), "verify original receipt")
        raise Conflict(f"{Path(command[0]).name} exited {proc.returncode}, {reason}")
    raw = proc.stdout.strip()
    if raw.startswith("Comment added to issue "):
        raw = raw.partition("\n")[2]
    result = json.loads(raw)
    if proc.returncode:
        require(result.get("status") in ("reconcile", "terminal_rejected"), "unverified ledger reply")
    return result


class ReadClient:
    """Bound a connection failure before an authenticated read. No write transport."""
    def __init__(self, client):
        self.client = client

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def request(self, method, url, **kwargs):
        import httpx
        require(method == "GET", "write through original registrar only")
        for attempt in range(2):
            try:
                return self.client.request(method, url, **kwargs)
            except (httpx.ConnectTimeout, httpx.ConnectError, httpx.ReadTimeout,
                    httpx.ReadError, httpx.RemoteProtocolError) as error:
                if attempt:
                    raise Conflict(f"Decision Service GET {type(error).__name__}; check original registration") from error
            except httpx.RequestError as error:
                raise Conflict(f"original service read failed ({type(error).__name__}); reconcile original registration") from error
