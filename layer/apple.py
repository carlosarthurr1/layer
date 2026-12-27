import ctypes as c
import os
import threading
import unicodedata
from pathlib import Path

from .store import Refused, Store, paths


def clone(source, target):
    libc = c.CDLL(None, use_errno=True)
    if libc.clonefile(os.fsencode(source), os.fsencode(target), 0):
        reason = os.strerror(c.get_errno())
        raise Refused(f"APFS clone failed for {source}: {reason}. Use one APFS volume")


def validate_names(files):
    seen = {}
    for path in files:
        parent = ""
        for part in path.split("/"):
            key = parent, unicodedata.normalize("NFD", part).casefold()
            if seen.setdefault(key, part) != part:
                raise Refused(f"Ambiguous Mac filename in {path}")
            parent += "/" + part


def refresh_spelling(s, view, index):
    listings = {}
    stale = []
    for path in paths(s.raw("ls-files", "-z", index=index)):
        folder = view
        for part in path.split("/"):
            if folder not in listings:
                if folder.is_symlink() or not folder.is_dir():
                    break
                listings[folder] = {
                    unicodedata.normalize("NFD", f) for f in os.listdir(folder)
                }
            if unicodedata.normalize("NFD", part) not in listings[folder]:
                if (folder / part).exists() or (folder / part).is_symlink():
                    stale.append(os.fsencode(path) + b"\0")
                break
            folder /= part
    if stale:
        s.git(
            "update-index",
            "--force-remove",
            "-z",
            "--stdin",
            view=view,
            index=index,
            data=b"".join(stale),
        )


def seed(project, base, files):
    validate_names(files)
    for name in files:
        src, dest = project / name, base / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src.is_symlink():
            dest.symlink_to(os.readlink(src))
        else:
            clone(src, dest)


def command(s, view, argv, guarded=False):
    protect = {"SOURCE": s.project["origin"], "LAYER": s.root}
    args = ["/usr/bin/sandbox-exec"]
    for key, path in {**protect, "VIEW": view}.items():
        args.extend(["-D", f"{key}={path}"])
    profile = """
    (version 1)
    (allow default)
    (deny file-write* (subpath (param "SOURCE")) (subpath (param "LAYER")))
    (allow file-write* (subpath (param "VIEW")))
    """
    if guarded:
        profile += """
        (deny network*)
        (deny file-write*)
        (allow file-write* (subpath (param "VIEW")) (literal "/dev/null"))
        """
    return [*args, "-p", profile, *argv]


class Watch:
    def __init__(self, view, s, name):
        self.view, self.root, self.name = view, s.root, name
        self.done = threading.Event()
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self.listen, daemon=True)

    def start(self):
        self.thread.start()
        self.ready.wait()

    def stop(self):
        self.done.set()
        self.thread.join()

    def listen(self):
        try:
            db = Store(self.root)
            try:
                self.stream(db)
            except (OSError, AttributeError, RuntimeError):
                db.record(self.name, "watch-limit", {})
            finally:
                db.db.close()
        finally:
            self.ready.set()

    def stream(self, db):
        lib = c.CDLL("/System/Library/Frameworks/CoreServices.framework/CoreServices")
        ptr, uint, size = c.c_void_p, c.c_uint32, c.c_size_t
        callback = c.CFUNCTYPE(
            None, ptr, ptr, size, c.POINTER(c.c_char_p), c.POINTER(uint), ptr
        )
        seen = set()

        @callback
        def receive(stream, ctx, count, paths, flags, ids):
            edited = set()
            for i in range(count):
                if flags[i] & 7:
                    db.record(self.name, "watch-overflow", {})
                path = Path(os.fsdecode(paths[i]))
                if not path.is_relative_to(self.view):
                    continue
                rel = path.relative_to(self.view)
                if flags[i] & 0x10000 and not set(rel.parts).intersection(
                    {".git", "node_modules", "__pycache__", ".venv"}
                ):
                    edited.add(str(rel))
            if edited - seen:
                db.record(self.name, "editing", {"files": sorted(edited - seen)})
                seen.update(edited)

        def bind(name, result, *args):
            fn = getattr(lib, name)
            fn.argtypes, fn.restype = args, result
            return fn

        string = bind(
            "CFStringCreateWithFileSystemRepresentation", ptr, ptr, c.c_char_p
        )
        array = bind("CFArrayCreate", ptr, ptr, c.POINTER(ptr), size, ptr)
        release = bind("CFRelease", None, ptr)
        create = bind(
            "FSEventStreamCreate",
            ptr,
            ptr,
            callback,
            ptr,
            ptr,
            c.c_uint64,
            c.c_double,
            uint,
        )
        loop = bind("CFRunLoopGetCurrent", ptr)()
        mode = ptr.in_dll(lib, "kCFRunLoopDefaultMode")
        schedule = bind("FSEventStreamScheduleWithRunLoop", None, ptr, ptr, ptr)
        start = bind("FSEventStreamStart", c.c_bool, ptr)
        tick = bind("CFRunLoopRunInMode", c.c_int, ptr, c.c_double, c.c_bool)
        stop = bind("FSEventStreamStop", None, ptr)
        invalidate = bind("FSEventStreamInvalidate", None, ptr)
        dispose = bind("FSEventStreamRelease", None, ptr)
        path = ptr(string(None, os.fsencode(self.view)))
        roots = array(None, c.byref(path), 1, None)
        stream = create(None, receive, None, roots, -1, 0.05, 0x12)
        try:
            if not stream:
                raise RuntimeError("Cannot create event stream")
            schedule(stream, loop, mode)
            if not start(stream):
                raise RuntimeError("Cannot start event stream")
            self.ready.set()
            while not self.done.is_set():
                tick(mode, 0.05, True)
            stop(stream)
        finally:
            if stream:
                invalidate(stream)
                dispose(stream)
            release(roots)
            release(path)
