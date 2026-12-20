"""Create or release one empty, Run-scoped scratch directory. Invoke with -IB.

The launcher supplies MULTICA_TASK_ID. This helper protects against mistakes,
not a hostile process running as the same user. Keep the receipt outside the
directory. On any error retain the directory for inspection, never retry by path.
"""
import argparse
from contextlib import ExitStack, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import stat
from uuid import UUID


def user_root():
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        # Use the process access token. The shell's Known Folder lookup can
        # expand a changed USERPROFILE in a child process.
        buf = ctypes.create_unicode_buffer(32768)
        length = wintypes.DWORD(len(buf))
        get_profile = ctypes.WinDLL("userenv", use_last_error=True).GetUserProfileDirectoryW
        get_profile.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        if not get_profile(wintypes.HANDLE(-4), buf, ctypes.byref(length)):
            raise ctypes.WinError(ctypes.get_last_error())
        profile = Path(buf.value)
        if not re.fullmatch(r"[A-Za-z]:", profile.drive) or profile.parent == profile:
            raise ValueError("local user profile required")
        return profile / "AppData" / "Local" / "MulticaScratch"
    import pwd
    return Path(pwd.getpwuid(os.getuid()).pw_dir) / ".multica-scratch"


def identity(path):
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or not info.st_ino
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("not a physical directory")
    return info.st_dev, info.st_ino, (info.st_ctime_ns if os.name == "nt" else getattr(info, "st_birthtime", None))


@contextmanager
def pinned(path, delete=False):
    """Pin a Windows directory against rename while validating its identity."""
    if os.name != "nt":
        yield None
        return
    import ctypes as c
    from ctypes import wintypes as w
    kernel = c.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, c.c_void_p, w.DWORD, w.DWORD, w.HANDLE]
    create.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    # READ_ATTRIBUTES, optionally DELETE. No FILE_SHARE_DELETE. Open the
    # actual path entry, never traverse a reparse point at this component.
    handle = create(str(path), 0x80 | (0x10000 if delete else 0), 3, None, 3, 0x02200000, None)
    if handle == w.HANDLE(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        yield handle
    finally:
        if not kernel.CloseHandle(handle):
            raise c.WinError(c.get_last_error())


def remove_empty(parent, child, handle, expected):
    if os.name == "nt":
        import ctypes as c
        from ctypes import wintypes as w
        disposition = c.WinDLL("kernel32", use_last_error=True).SetFileInformationByHandle
        disposition.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD]
        # FileDispositionInfo targets the pinned object. The OS rejects nonempty directories.
        flag = w.DWORD(1)
        if not disposition(handle, 4, c.byref(flag), c.sizeof(flag)):
            raise c.WinError(c.get_last_error())
        return
    fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        st = os.stat(child.name, dir_fd=fd, follow_symlinks=False)
        if (st.st_dev, st.st_ino) != expected[:2] or not stat.S_ISDIR(st.st_mode):
            raise ValueError("changed directory")
        os.rmdir(child.name, dir_fd=fd)
    finally:
        os.close(fd)


def scratch(run, receipt=None):
    if (str(UUID(run)) != run or not UUID(run).int or run != os.environ.get("MULTICA_TASK_ID")):
        raise ValueError("expected canonical current Run ID")
    if receipt is not None and not re.fullmatch("[0-9a-f]{32}:[0-9a-f]{64}", receipt):
        raise ValueError("malformed receipt")
    nonce = secrets.token_hex(16) if receipt is None else receipt[:32]
    root = user_root()
    if not root.is_absolute() or root.parent == Path(root.anchor) or ".." in root.parts:
        raise ValueError("unsafe scratch root")
    child = root / (run + "-" + nonce)
    with ExitStack() as locks:
        for path in reversed(root.parents):
            if os.name == "nt" and path == Path(path.anchor):
                continue
            locks.enter_context(pinned(path))
            identity(path)
        if receipt is None:
            root.mkdir(mode=0o700, exist_ok=True)
        locks.enter_context(pinned(root))
        parent_id = identity(root)
        if os.name != "nt":
            info = root.lstat()
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise PermissionError("private user directory required")
        if receipt is None:
            child.mkdir(mode=0o700)
        handle = locks.enter_context(pinned(child, delete=receipt is not None))
        child_id = identity(child)
        proof = json.dumps([str(child), parent_id, child_id]).encode()
        token = nonce + ":" + sha256(proof).hexdigest()
        if receipt is None:
            return {"path": str(child), "receipt": token}
        if not secrets.compare_digest(token, receipt):
            raise ValueError("directory identity changed")
        if any(child.iterdir()):
            raise ValueError("nonempty directory retained")
        remove_empty(root, child, handle, child_id)
    if os.path.lexists(child):
        raise OSError("release unconfirmed")
    return {"released": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(required=True)
    actions.add_parser("create").add_argument("run")
    release = actions.add_parser("release")
    release.add_argument("run")
    release.add_argument("receipt")
    print(json.dumps(scratch(**vars(parser.parse_args()))))


if __name__ == "__main__":
    main()
