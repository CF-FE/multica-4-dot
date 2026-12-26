"""One immutable program tree, two temporary namespaces, no actual Guard or speech."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch
from uuid import uuid4

SOURCE = Path(__file__).resolve().parent


def run(tree, action):
    sys.path.insert(0,str(tree))
    import host416 as h
    q = h.b.qa
    sel = h.b.SELECTION
    if action=="init":
        h.st.initialize(h.HOME)
        return
    if action=="revoke":
        h.st.seal(h.HOME,dict(execution=sel["operation"]))
        return
    if action=="verify":
        state=h.st.verify(h.HOME)
        assert state["used_confirmed"]==1 and state["stopped"] and state["unresolved"]
        return
    item=q.ITEMS[0]
    row={k:item[k] for k in ("character_id","turn_id","text_sha256","voice_version","variant")}
    row.update(contract_sha256="b"*64,prior_sha256=None)
    req=dict(schema="fanren.audio-request/v1",action=item["command"],operation=sel["operation"],
             turns=[row],manifest_sha256="a"*64,script_sha256=q.SCRIPT,acceptance_sha256=q.PLAN)
    binding=dict(request=req,scope=q.SCOPE,direction=item["direction"],action=item["action"])
    if action=="wrong_issue":
        binding["scope"]=dict(q.SCOPE,issue=str(uuid4()))
    if action=="wrong_version":
        req["script_sha256"]="f"*64
    q.current()
    n,unit=h.b.material(binding)
    assert unit["preset"]==item["voice_version"]
    calls=[]
    def boundary(mode, body):
        calls.append(mode)
        if mode=="preflight":
            return dict(authorized=True,supervised=True,licensed=True,independent_pass=True,
                        pending=False,active=True,remaining=1,execution=req["operation"],
                        expires=int(time.time())+60,run=str(uuid4()),job=str(uuid4()),
                        supervisor=str(uuid4()),subject_sha256="c"*64)
        assert mode=="dispatch"
        return dict(state="writer_returned",pending=False,supervisor_final=True,processes_after=0,
                    used=True,calls=1,receipt_ref="offline",wav_sha256="d"*64)
    with closing(h.st.database(h.HOME,True)) as db,patch.object(q,"bridge",boundary):
        q.transact(db,req,n,False)
    assert calls==["preflight","dispatch"]


def test(client,content,base):
    sys.path.insert(0,str(SOURCE))
    import install_host416 as inst
    program=base/"program"
    pin = inst.aggregate(inst.package())
    tool = [sys.executable,"-B","-I","-S",SOURCE/"install_host416.py"]
    before = json.loads(subprocess.check_output([*tool,"stage",program,client,pin]))
    assert before == json.loads(subprocess.check_output([*tool,"verify",program,pin]))
    source=json.loads((SOURCE/"profiles/416.json").read_bytes())
    def call(action,denied=False):
        result=subprocess.run([sys.executable,"-B","-I","-S",__file__,"run",program,action],capture_output=True)
        if denied:
            assert result.returncode and (b"PermissionError" in result.stderr or b"IntegrityError" in result.stderr), result.stderr
        else:
            assert result.returncode==0,result.stderr
    def setup(doc,raw):
        issue=doc["scope"]["issue"]
        home=base/"tasks"/issue
        home.mkdir(parents=True,mode=0o700)
        contract=home/"contract.json"
        if doc==source:
            contract.write_bytes((SOURCE/"profiles/416.json").read_bytes())
        else:
            contract.write_text(json.dumps(doc))
        selection=json.dumps(dict(issue=issue,contract=sha256(contract.read_bytes()).hexdigest(),
                                  operation=str(uuid4()),slot=0))
        active.write_text(selection)
        call("init")
        (home/"inputs/content.json").write_bytes(raw)
        return selection
    active=base/"active.json"
    first=setup(source,content.read_bytes())
    call("wrong_issue",True)
    call("wrong_version",True)
    call("valid")
    call("valid",True)
    call("revoke")
    call("valid",True)
    doc=json.loads(json.dumps(source))
    doc["scope"].update(issue=str(uuid4()),purpose="test-only",max_total=1)
    doc.update(episode="test-only",script="1"*64,plan="2"*64,channel="other")
    doc["items"]=doc["items"][:1]
    doc["items"][0].update(turn_id="TEST01",seed=333)
    item=json.loads(content.read_bytes())["items"][0]["input"]
    item.update(issue=doc["scope"]["issue"],id="TEST01",turn="TEST01",script_sha256=doc["script"],plan_sha256=doc["plan"])
    pin=sha256(json.dumps(item,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    raw=json.dumps(dict(items=[dict(input=item,input_sha256=pin)])).encode()
    doc["inputs"]=sha256(raw).hexdigest()
    setup(doc,raw)
    call("valid")
    active.write_text(first)
    call("verify")
    call("valid",True)
    assert before==inst.inventory(program)
    print("Two namespaces, same installed digest",inst.aggregate(before))


if __name__=="__main__":
    if sys.argv[1]=="run":
        run(Path(sys.argv[2]),sys.argv[3])
    else:
        with tempfile.TemporaryDirectory() as tmp:
            test(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve(),Path(tmp).resolve())
