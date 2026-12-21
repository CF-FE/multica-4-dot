"""Run only against a disposable, synthetic DSH workspace in the host rollout."""
import sys
from pathlib import Path
import tempfile
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import attachment_scope as s


def fixture(ctx,item,name,size,pin,stream):
    import win32file as win
    data=b'[{"record":"item"}]'
    f=win.CreateFile(str(ctx["temp"]/name),0x40000000,3,None,2,0x80,None)
    try:
        win.WriteFile(f,data)
    finally:
        f.Close()
    stream.seek(0)
    assert stream.read()==data
    return data


if __name__=="__main__":
    assert tempfile._os is not s.os
    tempfile.TMP_MAX=4
    cwd=Path.cwd()
    ctx=dict(temp=Path(tempfile.mkdtemp(dir=cwd,prefix=".review-")),cwd=cwd)
    with patch.object(s,"download",side_effect=fixture):
        result=s.process(ctx,None,(None,"sample.json",19,s.sha(b'[{"record":"item"}]'),False),None)
        assert result["records"]==1
        print("PASS synthetic process")
