"""Disposable two-project integration only. Emit verified fixture SQL to the isolated runner."""
import base64
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_guard import synthetic_rules, synthetic_rules_confirmation
from evidence import authority as ds


def statement(cfg=None, confirmation=None):
    cfg = cfg or synthetic_rules()[1]
    doc = dict(logical_id=cfg["decision_id"], source_id=cfg["formal"]["id"],
               revision=1, state="active", payload={k:cfg[k] for k in ds.FIELDS})
    doc["confirmation"]=confirmation or synthetic_rules_confirmation()
    with tempfile.TemporaryDirectory() as tmp:
        def openssl(*args):
            return subprocess.check_output(["openssl",*args], cwd=tmp)
        openssl("genpkey","-algorithm","ed25519","-out","test.key")
        key=openssl("pkey","-in","test.key","-pubout","-outform","DER")[-32:]
        root=Path(tmp)
        (root/"message").write_bytes(ds.message(doc))
        signature=openssl("pkeyutl","-sign","-inkey","test.key","-rawin","-in","message")
        doc["signature"]=base64.b64encode(signature).decode()
        issuer=root/"trusted.json"
        issuer.write_text(json.dumps([{k:doc[k] for k in ("logical_id","source_id","payload","confirmation")}
                                      | {"public_key":base64.b64encode(key).decode()}]))
        verified,digest=ds.verify(json.dumps(doc).encode(),issuer)
        if digest != cfg["formal"]["sha"]:
            raise ValueError("wrong signature domain")
        raw=json.dumps(verified).encode().hex()
        return f"SELECT guard_evidence.accept_verified(convert_from(decode('{raw}','hex'),'UTF8')::jsonb,'{digest}');"


if __name__=="__main__":
    print(statement())
