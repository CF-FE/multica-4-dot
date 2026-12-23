"""Read-only NTFS pins for the T001 workspace. The manager holds outer ancestors."""
import ctypes as c
import os
from contextlib import ExitStack,contextmanager
from pathlib import Path
from ctypes import wintypes as wt
from trusted_take import kernel,checked,H,D,B,P
from first_episode import require

ROOT=Path("C:/Users/admin/.multica/integrations/clou179-1201")
VOLUME=0x10e6cc3f
ROOT_ID=0x000200000010c37f


@contextmanager
def pin(path,*,directory):
    path=Path(path)
    require(os.name=="nt" and path.is_absolute() and ".." not in path.parts,"invalid path")
    # Directory handles permit child writes but not replacement. File
    # handles deny shared write/delete and never follow a final reparse point.
    create=kernel("CreateFileW",H,wt.LPCWSTR,D,D,P,D,D,H)
    h=create(str(path),0x80 if directory else 0x80000000,3 if directory else 1,
             None,3,0x00200000 | (0x02000000 if directory else 0),None)
    if h==H(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        def info():
            v=(D*13)()
            checked(kernel("GetFileInformationByHandle",B,H,P)(h,c.byref(v)))
            ident=(v[11]<<32)|v[12]
            require(v[7]==VOLUME and ident and bool(v[0]&16)==directory and not v[0]&1024
                    and (directory or v[10]==1) and (path!=ROOT or ident==ROOT_ID),"changed NTFS object")
            return ident if directory else tuple(v[i] for i in (0,1,2,5,6,7,8,9,10,11,12))
        before=info()
        yield h
        require(before==info(),"evidence changed while held")
    finally:
        checked(kernel("CloseHandle",B,H)(h))


def keep(stack,folder,*,outer=False):
    top=Path(ROOT.anchor) if outer else ROOT
    require(folder.is_relative_to(top) and (not outer or folder==ROOT),"outside take workspace")
    for node in (*reversed(folder.parents),folder):
        if node.is_relative_to(top):
            stack.enter_context(pin(node,directory=True))


@contextmanager
def locked(path):
    with ExitStack() as stack:
        keep(stack,path.parent)
        h=stack.enter_context(pin(path,directory=False))
        yield h


def read(path,limit=2**20):
    with locked(path) as h:
        size=c.c_longlong()
        checked(kernel("GetFileSizeEx",B,H,P)(h,c.byref(size)))
        require(0<size.value<=limit,"unexpected evidence length")
        buffer=c.create_string_buffer(size.value)
        count=D()
        checked(kernel("ReadFile",B,H,P,D,P,P)(h,buffer,size.value,c.byref(count),None))
        require(count.value==size.value,"incomplete read")
        return buffer.raw
