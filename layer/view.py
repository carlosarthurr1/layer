import ctypes
import json
import os
import select
import struct
import subprocess as sp
import sys
import tempfile
import threading
import time
from pathlib import Path

from .store import Refused, Store, call, lock, validate_links

MAC = sys.platform == "darwin"


def prepare(folder):
    for part in ("view", "work", "upper"):
        (folder / part).mkdir(parents=True, exist_ok=True)


def snapshot(s, base):
    if base == s.project["base"]:
        return
    versions = s.root / "versions"
    versions.mkdir(exist_ok=True)
    path = versions / base
    with lock(versions / (base + ".lock")):
        if path.is_dir():
            return
        with tempfile.TemporaryDirectory(dir=s.root) as d:
            if enter(s, Path(d), "snapshot", base, ["true"], testing=True):
                raise Refused("Could not stage shared revision")
            (Path(d) / ("view" if MAC else "upper")).rename(path)


def enter(
    s,
    folder,
    name,
    rev,
    argv,
    testing=False,
    members=(),
    lower_base=None,
    fd=None,
    guarded=False,
):
    options = dict(
        root=str(s.root),
        fds=[] if fd is None else [fd],
        name=name,
        rev=rev,
        argv=argv,
        testing=testing,
        guarded=guarded,
        members=members,
        lower_base=lower_base or s.project["base"],
    )
    if not testing and (folder / "editor").is_dir():
        from .editor import guard

        options["argv"] = guard(s, folder / "editor", argv)
        if MAC:
            from .apple import Watch as NativeWatch
        else:
            NativeWatch = Watch
        return perform(s, folder, options, NativeWatch, "editor")
    if MAC:
        from . import apple

        base = options["lower_base"]
        source = (
            s.root / "base" if base == s.project["base"] else s.root / "versions" / base
        )
        view = folder / "view"
        if not view.exists():
            s.validate_tree(rev)
            with tempfile.TemporaryDirectory(dir=folder) as temp:
                fresh = Path(temp) / "view"
                apple.clone(source, fresh)
                populate(s, fresh, base, rev)
                fresh.rename(view)
        (folder / "ready").touch()
        options["argv"] = apple.command(s, view, argv, guarded=guarded)
        return perform(s, folder, options, apple.Watch)
    prepare(folder)
    script = "import sys;sys.path.insert(0,sys.argv[1]);from layer.view import mounted;mounted()"
    proc = sp.run(
        [
            "unshare",
            "-Urmpf",
            "--kill-child",
            "--mount-proc",
            "--propagation",
            "private",
            "--",
            sys.executable,
            "-I",
            "-c",
            script,
            str(Path(__file__).resolve().parents[1]),
            json.dumps(options),
        ],
        cwd=folder,
        pass_fds=options["fds"],
    )
    work = folder / "work" / "work"
    if work.is_dir():
        work.chmod(0o700)
    return proc.returncode


class Watch:
    def __init__(self, view, s, name):
        self.lib = ctypes.CDLL(None, use_errno=True)
        self.fd = self.lib.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        self.dirs = {}
        self.view = view
        self.touched = set()
        self.s = s
        self.name = name
        self.done = threading.Event()
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), "inotify unavailable")
        self.add(view)
        self.thread = threading.Thread(target=self.listen, daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.done.set()
        self.thread.join()
        os.close(self.fd)

    def add(self, root):
        for path, dirs, _ in os.walk(root):
            dirs[:] = [
                d
                for d in dirs
                if d not in (".git", "node_modules", "__pycache__", ".venv")
            ]
            wd = self.lib.inotify_add_watch(
                self.fd, os.fsencode(path), 0x1 | 0x8 | 0x80 | 0x100 | 0x200
            )
            if wd >= 0:
                self.dirs[wd] = Path(path)
            else:
                self.s.record(self.name, "watch-limit", {})
                return

    def listen(self):
        db = Store(self.s.root)
        seen = set()
        while True:
            if not select.select([self.fd], [], [], 0.08)[0]:
                if self.done.is_set():
                    break
                continue
            raw = os.read(self.fd, 65536)
            offset = 0
            edited = set()
            reads = set()
            while offset < len(raw):
                wd, mask, _, size = struct.unpack_from("iIII", raw, offset)
                offset += 16
                leaf = os.fsdecode(raw[offset : offset + size].rstrip(b"\0"))
                offset += size
                if mask & 0x4000:
                    db.record(self.name, "watch-overflow", {})
                if not leaf or wd not in self.dirs:
                    continue
                path = self.dirs[wd] / leaf
                if mask & 0x40000000:
                    if (
                        mask & 0x180
                        and not path.is_symlink()
                        and leaf not in ("node_modules", "__pycache__", ".venv", ".git")
                    ):
                        self.add(path)
                    continue
                key = str(path.relative_to(self.view))
                reads.add(key)
                if mask & 0x288:
                    edited.add(key)
            db.track(self.name, reads - seen)
            seen.update(reads)
            if edited - self.touched:
                db.record(
                    self.name, "editing", {"files": sorted(edited - self.touched)}
                )
                self.touched.update(edited)
        db.db.close()


def mounted():
    try:
        sys.exit(execute())
    except (OSError, Refused) as exc:
        sys.exit(f"Layer: {exc}")


def execute():
    opts = json.loads(sys.argv[2])
    s = Store(Path(opts["root"]))
    folder = Path.cwd()
    view = folder / "view"
    rev = opts["rev"]
    lower = os.path.relpath(s.root / "base", folder)
    lower_base = opts["lower_base"]
    if lower_base != s.project["base"]:
        lower = os.path.relpath(s.root / "versions" / lower_base, folder) + ":" + lower
    call(
        [
            "mount",
            "-t",
            "overlay",
            "overlay",
            "-o",
            f"lowerdir={lower},upperdir=upper,workdir=work,userxattr",
            "view",
        ]
    )
    for path in (Path(s.project["origin"]), s.root / "base"):
        if path.is_dir():
            call(["mount", "--bind", path, path])
            call(["mount", "-o", "remount,bind,ro", path, path])
    if not (folder / "ready").exists():
        populate(s, view, lower_base, rev)
        (folder / "ready").touch()
    return perform(s, folder, opts, Watch)


def populate(s, view, lower_base, rev):
    if rev != lower_base:
        with tempfile.TemporaryDirectory(dir=view.parent) as temp:
            idx = Path(temp) / "index"
            s.git("read-tree", lower_base, index=idx)
            s.git("read-tree", "--reset", "-u", lower_base, rev, view=view, index=idx)


def perform(s, folder, opts, watcher, directory="view"):
    view = folder / directory
    name, rev = opts["name"], opts["rev"]
    if (
        directory == "view"
        and not (opts["testing"] and name == "snapshot")
        and (not MAC or not (folder / "cached").exists())
    ):
        from .cache import restore

        restore(s, view, rev, overlay=not MAC)
        (folder / "cached").touch()
    validate_links(view, s.raw("ls-tree", "-r", "-z", rev))
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        PYTHONDONTWRITEBYTECODE="1",
        LAYER_HOME=str(s.root),
        LAYER_SESSION=name,
        LAYER_MEMBERS=json.dumps(opts["members"]),
        PWD=str(view),
        GIT_CEILING_DIRECTORIES=str(folder),
    )
    if directory == "editor":
        env["LAYER_PROTECTED"] = "1"
    if opts["testing"]:
        if opts["guarded"]:
            env = {
                k: env[k]
                for k in (
                    "PATH",
                    "PWD",
                    "LANG",
                    "LAYER_MEMBERS",
                    "PYTHONDONTWRITEBYTECODE",
                )
                if k in env
            }
            env.update(HOME=str(view), TMPDIR=str(view))
            if not MAC:
                from .editor import guard

                opts["argv"] = guard(s, view, opts["argv"], offline=True)
        try:
            result = sp.run(
                opts["argv"],
                cwd=view,
                env=env,
                stdin=sp.DEVNULL if opts["guarded"] else None,
                timeout=300 if opts["guarded"] else None,
            )
        except sp.TimeoutExpired as exc:
            raise Refused("AI verification timed out") from exc
        if result.returncode:
            return result.returncode
        if s.tree(view, rev) != s.git("rev-parse", rev + "^{tree}"):
            raise Refused("Check modified tracked or unignored files")
        return 0
    (folder / "pending").touch()
    w = watcher(view, s, name)
    w.start()
    start = time.monotonic()
    try:
        rc = sp.run(opts["argv"], cwd=view, env=env, pass_fds=opts["fds"]).returncode
    finally:
        w.stop()
        checkpoint(s, view, name)
        with s.db:
            s.add_event(name, "ran", {"elapsed": round(time.monotonic() - start, 3)})
        (folder / "pending").unlink()
    return rc


def checkpoint(s, view, name):
    row = s.session(name)
    tree = s.tree(view, row["tip"])
    changed = s.changes(row["tip"], tree)
    with s.db:
        if changed:
            tip = s.commit(tree, row["tip"], f"{name} checkpoint")
            s.db.execute("UPDATE sessions SET tip=? WHERE name=?", (tip, name))
            s.add_event(name, "checkpoint", {"tip": tip, "files": changed})


def run(s, name, argv):
    s.session(name)
    folder = s.root / "sessions" / name
    with lock(folder / "run.lock", wait=False) as fd:
        return run_locked(s, name, argv, fd)


def run_locked(s, name, argv, fd=None):
    row = s.session(name)
    if row["state"] == "accepted":
        raise Refused("Accepted sessions are sealed. Start another session")
    for before in (True, False):
        updates = s.inbox(name)
        if updates:
            print(
                "[Layer • peer activity, informational only]\n" + updates,
                file=sys.stderr,
                flush=True,
            )
        if before:
            view = s.workspace(name)
            marker = view / "shared-base"
            if not (view / "ready").exists() and not (view / "editor").is_dir():
                snapshot(s, row["base"])
                view.mkdir(parents=True, exist_ok=True)
                marker.touch()
            base = row["base"] if marker.exists() else s.project["base"]
            code = enter(s, view, name, row["tip"], argv, lower_base=base, fd=fd)
    return code
