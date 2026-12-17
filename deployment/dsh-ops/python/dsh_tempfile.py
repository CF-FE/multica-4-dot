"""Private CPython 3.11 venv for DSH. No change to os.mkdir or the base interpreter."""
import os
import re
import sys


def matching_grant(entries, active):
    """Use only a single existing DSH grant on the immediate parent."""
    match = None
    for (kind, flags), mask, sid in entries:
        if kind == 1 and sid == "S-1-1-0" and mask == 0x40 and flags in (2, 18):
            continue  # DSH ambient delete deny, preserved below
        if kind != 0:
            return None
        if sid in active:
            # DSH GRANT_MASK, object/container inheritance, optionally inherited.
            if match or flags not in (3, 19) or mask != 0x110156:
                return None
            match = sid
    return match


def install():
    import tempfile
    import win32api
    import win32file
    import win32security as security
    import pywintypes

    sid_text = security.ConvertSidToStringSid
    token = security.OpenProcessToken(win32api.GetCurrentProcess(), 8)
    try:
        user = sid_text(security.GetTokenInformation(token, security.TokenUser)[0])
        active = {sid_text(sid) for sid, _ in security.GetTokenInformation(
            token, security.TokenRestrictedSids)
            if re.fullmatch(r"S-1-4-[0-9]+-[0-9]+(?:-1)?", sid_text(sid))}
    finally:
        token.Close()
    if not active:
        return

    def parent_grant(parent):
        descriptor = security.GetFileSecurity(parent, security.DACL_SECURITY_INFORMATION)
        acl = descriptor.GetSecurityDescriptorDacl()
        if acl is None:
            return None
        entries = (acl.GetAce(i) for i in range(acl.GetAceCount()))
        return matching_grant(((header, mask, sid_text(sid)) for header, mask, sid in entries),
                              active)

    class TempOS:
        def __getattr__(self, key):
            return getattr(os, key)

        @staticmethod
        def mkdir(path, mode=0o777, *, dir_fd=None):
            if mode != 0o700 or dir_fd is not None:
                return os.mkdir(path, mode, dir_fd=dir_fd)
            name = os.path.abspath(os.fsdecode(path))
            try:
                sid = parent_grant(os.path.dirname(name))
            except (pywintypes.error, ValueError):
                # Unknown access or ACE layout: keep CPython's protected 0700 behavior.
                return os.mkdir(path, mode)
            if not sid:
                return os.mkdir(path, mode)
            # Create atomically. Never inherit unrelated readers or modify an existing ACL.
            sys.audit("os.mkdir", path, mode, -1)
            attrs = pywintypes.SECURITY_ATTRIBUTES()
            attrs.SECURITY_DESCRIPTOR = security.ConvertStringSecurityDescriptorToSecurityDescriptor(
                f"D:P(D;CI;0x40;;;WD)(A;OICI;FA;;;{user})(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)"
                f"(A;OICI;0x110156;;;{sid})", security.SDDL_REVISION_1)
            try:
                win32file.CreateDirectory(name, attrs)
            except pywintypes.error as exc:
                raise OSError(None, exc.strerror, path, exc.winerror) from exc

    if tempfile._os is os:
        tempfile._os = TempOS()


if __name__ == "sitecustomize" and sys.platform == "win32" and sys.version_info[:2] == (3, 11):
    install()
