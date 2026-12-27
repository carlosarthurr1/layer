import contextlib
import fcntl
import json
import os
import re
import sqlite3
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path


class Refused(Exception):
    pass


def call(args, *, data=None, cwd=None, env=None, codes=(0,)):
    result = sp.run(args, cwd=cwd, input=data, capture_output=True, env=env)
    if result.returncode not in codes:
        raise Refused(
            result.stderr.decode(errors="replace").strip()
            or f"{args[0]} exited {result.returncode}"
        )
    return result.stdout


def clean_env():
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0"
    )
    return env


def paths(raw):
    return [os.fsdecode(p) for p in raw.split(b"\0") if p]


def valid(name):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}", name):
        raise Refused("Use a short alphanumeric session name with optional - or _")
    return name


@contextlib.contextmanager
def lock(path, wait=True):
    with open(path, "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            raise Refused("Session busy, retry when its command finishes") from None
        yield f.fileno()


def validate_links(view, index_entries):
    for entry in index_entries.split(b"\0"):
        if entry.startswith(b"160000 "):
            raise Refused("Nested Git repositories cannot be exported")
        if entry.startswith(b"120000 "):
            link = view / os.fsdecode(entry.split(b"\t", 1)[1])
            if not link.is_symlink():
                continue
            target = Path(os.readlink(link))
            if target.is_absolute() or not link.resolve().is_relative_to(view):
                raise Refused(f"Symlink leaves the view: {link.relative_to(view)}")


def init(root, project, check, independent=False):
    if not check:
        raise Refused("Provide a check command after --")
    if root.is_relative_to(project):
        raise Refused("State directory must be outside the project")

    def source(*args):
        return call(["git", "-C", project, *args], env=clean_env())

    if source("rev-parse", "--show-prefix").strip() or source(
        "status", "--porcelain", "-z"
    ):
        raise Refused("Use a clean Git project root. Commit or save local edits first")
    if b"160000 " in [
        entry[:7] for entry in source("ls-files", "-s", "-z").split(b"\0")
    ]:
        raise Refused("Submodules require a separate project")
    validate_links(project, source("ls-files", "-s", "-z"))
    base = source("rev-parse", "HEAD").decode().strip()
    root.mkdir(mode=0o700, parents=True)
    if sys.platform == "darwin" and root.stat().st_dev != project.stat().st_dev:
        root.rmdir()
        raise Refused("Keep the Layer state and project on the same APFS volume")
    (root / "base").mkdir()
    call(
        [
            "git",
            "clone",
            "--bare",
            "--local",
            "--no-tags",
            "--",
            project,
            root / "store",
        ],
        env=clean_env(),
    )
    files = paths(source("ls-files", "-z"))
    if sys.platform == "darwin":
        from .apple import seed

        seed(project, root / "base", files)
    else:
        for i in range(0, len(files), 64):
            call(
                [
                    "cp",
                    "-a",
                    "--reflink=auto",
                    "--parents",
                    "--",
                    *files[i : i + 64],
                    root / "base",
                ],
                cwd=project,
            )
    with contextlib.closing(sqlite3.connect(root / "state.db")) as db:
        db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE project(origin TEXT, base TEXT, head TEXT, checks TEXT);
            CREATE TABLE sessions(name TEXT PRIMARY KEY, objective TEXT, base TEXT, tip TEXT, state TEXT, cursor INTEGER DEFAULT 0);
            CREATE TABLE activity(id INTEGER PRIMARY KEY, ts REAL, sender TEXT, kind TEXT, detail TEXT);
            CREATE TABLE interest(name TEXT, path TEXT, PRIMARY KEY(name,path));
        """)
        db.execute(
            "INSERT INTO project VALUES(?,?,?,?)",
            (str(project), base, base, json.dumps(check)),
        )
        db.commit()
    s = Store(root)
    with contextlib.closing(s.db):
        if s.tree(root / "base", base) != s.git("rev-parse", base + "^{tree}"):
            raise Refused(
                "Snapshot changed or filters altered contents. Discard this new state and retry"
            )
        s.record(
            "system",
            "init",
            {"base": base, "files": len(files), "independent": independent},
        )
    return base


class Store:
    def __init__(self, root):
        self.root = root
        if not (root / "state.db").is_file():
            raise Refused(f"No Layer project at {root}")
        self.db = sqlite3.connect(root / "state.db", timeout=30)
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.row_factory = sqlite3.Row
        self.project = self.db.execute("SELECT * FROM project").fetchone()

    def raw(self, *args, data=None, view=None, index=None, codes=(0,)):
        env = clean_env()
        env.update(
            GIT_DIR=str(self.root / "store"),
            GIT_AUTHOR_NAME="Layer",
            GIT_COMMITTER_NAME="Layer",
            GIT_AUTHOR_EMAIL="local@layer.invalid",
            GIT_COMMITTER_EMAIL="local@layer.invalid",
        )
        if view:
            env["GIT_WORK_TREE"] = str(view)
        if index:
            env["GIT_INDEX_FILE"] = str(index)
        return call(
            ["git", "-c", "core.fsync=committed", *args],
            data=data,
            env=env,
            cwd=view or self.root,
            codes=codes,
        )

    def git(self, *args, **kw):
        return self.raw(*args, **kw).decode().strip()

    def editor_index(self, view, index):
        git = ["git", "-C", view, "-c", "core.hooksPath=" + os.devnull]
        env = clean_env()
        if call([*git, "ls-files", "-u", "-z"], env=env):
            raise Refused("Resolve the editor's Git conflicts before submitting")
        tracked = call([*git, "ls-files", "--cached", "-z"], env=env)
        empty = self.raw("hash-object", "-w", "--stdin", data=b"").strip()
        entries = b"".join(
            b"100644 " + empty + b"\t" + path + b"\0"
            for path in tracked.split(b"\0")
            if path
        )
        self.git("update-index", "-z", "--index-info", index=index, data=entries)
        env.update(
            GIT_INDEX_FILE=str(index),
            GIT_OBJECT_DIRECTORY=str(self.root / "store/objects"),
        )
        return git, env

    def tree(self, view, base):
        if (self.root / "cache").is_dir():
            from .cache import check_ignored

            check_ignored(self, view)
        with tempfile.TemporaryDirectory(dir=self.root) as d:
            index = Path(d) / "index"
            native = (
                view.name == "editor" and view.parent.parent == self.root / "sessions"
            )
            if native:
                git, env = self.editor_index(view, index)
            else:
                self.git("read-tree", base, index=index)
            if sys.platform == "darwin":
                from .apple import refresh_spelling

                refresh_spelling(self, view, index)
            if native:
                call([*git, "add", "-A", "--", "."], env=env)
            else:
                self.git("add", "-A", "--", ".", view=view, index=index)
            validate_links(view, self.raw("ls-files", "-s", "-z", index=index))
            return self.git("write-tree", index=index)

    def validate_tree(self, rev):
        if sys.platform == "darwin":
            from .apple import validate_names

            validate_names(paths(self.raw("ls-tree", "-r", "--name-only", "-z", rev)))

    def commit(self, tree, parent, note):
        oid = self.git("commit-tree", tree, "-p", parent, "-m", note)
        self.git("update-ref", "refs/layer/" + oid, oid)
        return oid

    def head(self):
        return self.db.execute("SELECT head FROM project").fetchone()[0]

    def session(self, name):
        row = self.db.execute(
            "SELECT * FROM sessions WHERE name=?", (valid(name),)
        ).fetchone()
        if not row:
            raise Refused(f"Unknown session {name}")
        return row

    def workspace(self, name):
        self.session(name)
        last = self.db.execute(
            "SELECT detail FROM activity WHERE sender=? AND kind='sync' ORDER BY id DESC LIMIT 1",
            (name,),
        ).fetchone()
        path = self.root / "sessions" / name
        folder = path / json.loads(last[0])["view"] if last else path
        if self.db.execute(
            "SELECT 1 FROM activity WHERE sender=? AND kind='editor' LIMIT 1", (name,)
        ).fetchone():
            editor = folder / "editor"
            if editor.is_symlink() or not (editor / ".git").is_dir():
                raise Refused(
                    "Missing native editor project. Restore it before continuing"
                )
        return folder

    def accepted(self):
        return [
            r[0]
            for r in self.db.execute(
                "SELECT sender FROM activity WHERE kind='accepted' ORDER BY id"
            )
        ]

    def add_event(self, name, kind, detail):
        self.db.execute(
            "INSERT INTO activity(ts,sender,kind,detail) VALUES(?,?,?,?)",
            (time.time(), name, kind, json.dumps(detail)),
        )

    def record(self, name, kind, detail):
        with self.db:
            self.add_event(name, kind, detail)

    def track(self, name, files):
        with self.db:
            self.db.executemany(
                "INSERT OR IGNORE INTO interest VALUES(?,?)", ((name, p) for p in files)
            )

    def changes(self, base, tip):
        return paths(self.raw("diff", "--no-renames", "--name-only", "-z", base, tip))

    def inbox(self, name):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            since = self.session(name)["cursor"]
            broadcast = (
                sys.platform == "darwin" or (self.workspace(name) / "editor").is_dir()
            )
            updates = []
            for row in self.db.execute(
                "SELECT * FROM activity WHERE id>? ORDER BY id", (since,)
            ):
                since = row["id"]
                if row["sender"] == name:
                    continue
                d = json.loads(row["detail"])
                if row["kind"] in (
                    "start",
                    "accepted",
                    "blocked",
                    "checkpoint",
                    "editing",
                    "message",
                ):
                    if row["kind"] == "message" and d["to"] != name:
                        continue
                    if row["kind"] in ("checkpoint", "editing"):
                        overlap = [
                            p
                            for p in d["files"]
                            if broadcast
                            or self.db.execute(
                                "SELECT 1 FROM interest WHERE name=? AND path=?",
                                (name, p),
                            ).fetchone()
                        ]
                        if not overlap:
                            continue
                        d = {"files": overlap[:8]}
                    updates.append(
                        f"{row['sender']} {row['kind']} {json.dumps(d)[:400]}"
                    )
                    if len(updates) == 10:
                        break
            self.db.execute("UPDATE sessions SET cursor=? WHERE name=?", (since, name))
            if updates:
                self.add_event(
                    name, "delivered", {"through": since, "count": len(updates)}
                )
            return "\n".join(updates)
