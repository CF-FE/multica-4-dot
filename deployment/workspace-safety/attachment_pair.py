"""Acceptance ONLY. Dedicated synthetic pair, no caller-supplied host paths."""
from pathlib import Path
import json
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import attachment_scope as reader
from run_scope import Stop, plain, uid, require, native


def witness(ctx, receipt):
    import win32file
    import pywintypes
    config = reader.loads((HERE / "test-pair.json").read_bytes())
    require(receipt["sha256"] == config["sha256"][ctx["issue_id"]] and receipt["records"] == 2400
            and receipt["output_bytes"] > 100000, "unexpected_fixture")
    pair = config["pair"]
    if ctx["issue_id"] == pair[0]:
        with (ctx["cwd"] / "synthetic-ready.txt").open("x",encoding="ascii") as f:
            f.write(ctx["temp"].name)
        time.sleep(85)
        receipt["held_seconds"] = 85
        return
    require(ctx["issue_id"] == pair[1], "wrong_test")
    # A live peer must still hold both non-empty files. ENOENT never counts.
    for attempt in range(20):
        peers = [r for r in native(ctx,"issue","runs",uid(pair[0]),"--active")
                 if r["agent_id"] == ctx["agent_id"] and r["status"] == "running"]
        if len(peers)==1:
            peer = peers[0]
            task = uid(peer["id"])
            require(peer["workspace_id"]==ctx["workspace_id"] and peer["issue_id"]==pair[0]
                    and task!=ctx["id"],"wrong_peer")
            base = ctx["cwd"].parent.parent / (config["prefix"]+"-"+task[-12:]) / "worktree"
            if (base/"synthetic-ready.txt").exists():
                break
        time.sleep(2)
    else:
        raise Stop("no_live_peer")
    require(plain(base).resolve(strict=True)==base and
            reader.loads(plain(base.parent/".task_owner").read_bytes())["task_id"]==task,
            "wrong_peer_root")
    name=plain(base/"synthetic-ready.txt").read_text(encoding="ascii")
    require(name.startswith(".review-") and Path(name).name==name and name!=ctx["temp"].name,
            "wrong_peer_marker")
    temp=plain(base/name)
    require(temp.resolve(strict=True)==temp,"peer_redirect")
    denied=[]
    for leaf in ("synthetic.json","parsed.out"):
        path=plain(temp/leaf)
        size=path.stat().st_size
        require(size>100000,"empty_peer")
        # The CRT maps sharing violations to errno 13 and drops winerror.
        try:
            handle = win32file.CreateFile(str(path),0x80000000,7,None,3,0x80,None)
        except pywintypes.error as exc:
            require(exc.winerror in (5,32) and path.stat().st_size==size, "not_proven")
            denied.append([leaf, size, exc.winerror])
        else:
            handle.Close()
            raise Stop("foreign_open_succeeded")
    receipt.update(peer=task,peer_temp_sha256=reader.sha(str(temp).encode()),read_denied=denied)


if __name__=="__main__":
    try:
        args=reader.arguments()
        cfg=reader.loads((HERE/"test-pair.json").read_bytes())
        require(args.issue in cfg["pair"] and args.attachment==cfg["items"][args.issue]
                and args.project==cfg["project"] and args.offset is None,"not_test_issue")
        print(json.dumps(reader.run(args,witness),separators=(",",":")))
    except Exception as exc:
        import traceback
        frames = [f.name+":"+str(f.lineno) for f in traceback.extract_tb(exc.__traceback__)
                  if Path(f.filename).parent == HERE]
        print("STOP",str(exc) if isinstance(exc,Stop) else type(exc).__name__,
              getattr(exc,"winerror",None),getattr(exc,"returncode",None),frames[-5:])
        sys.exit(1)
