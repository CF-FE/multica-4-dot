"""Vultr-only pull. No write API on Guard. Reruns reconcile the same execution IDs."""
from http.client import HTTPSConnection
from pathlib import Path
import json
import os
import ssl
import subprocess

REQUEST = {"scope":"fanren.p023","decision_id":"01a278bd-bf16-77f3-b2f0-076000bea8b6"}


def fetch():
    key = (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "reference.key").read_text().strip()
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    tls.load_verify_locations("/opt/multica-backend/guard.pem")
    conn = HTTPSConnection("10.207.56.3", 18443, context=tls, timeout=10)
    try:
        conn.request("POST","/v1/authorization/reference",json.dumps(REQUEST),
                     {"Authorization":"Bearer "+key,"Content-Type":"application/json"})
        with conn.getresponse() as response:
            if response.status != 200:
                raise RuntimeError("reference unavailable")
            raw = response.read(16385)
    finally:
        conn.close()
    if len(raw)>16384:
        raise ValueError("projection too large")
    record = json.loads(raw)
    if any(record[k]!=v for k,v in REQUEST.items()) or record["source"]!="multica":
        raise ValueError("reference mismatch")
    return raw


if __name__ == "__main__":
    subprocess.run(["/opt/decision-service/current/.venv/bin/python","-IB","-m",
                    "decision_service.guard_import","--db","/var/lib/decision-service/decision.sqlite3"],
                   input=fetch(), timeout=12, check=True)
