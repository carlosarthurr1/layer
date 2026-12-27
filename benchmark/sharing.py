import ctypes
import struct
import os
import sys


def clone_id(path):
    attrs = struct.pack("=HHIIIII", 5, 0, 0x80000000, 0, 0, 0, 0x100)
    buf = ctypes.create_string_buffer(32)
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.getattrlist(os.fsencode(path), attrs, buf, len(buf), 0x20):
        raise OSError(ctypes.get_errno(), "Cannot query APFS clone ID", path)
    length, _, _, _, _, returned, value = struct.unpack("=IIIIIIQ", buf.raw)
    if length != 32 or returned != 0x100 or not value:
        raise RuntimeError(f"No APFS clone ID for {path}")
    return value


def shared(session, original, relative):
    if sys.platform == "darwin":
        view = session / "view" / relative
        return not view.samefile(original) and clone_id(view) == clone_id(original)
    return (session / "upper").is_dir() and not (session / "upper" / relative).exists()
