import sys
import tempfile
from pathlib import Path

from .store import Refused, call, clean_env, lock, validate_links


def locate(cwd):
    for path in (cwd, *cwd.parents):
        if path.name == "editor" and path.parent.parent.name == "sessions":
            root = path.parent.parent.parent
            if (root / "state.db").is_file() and (root / "store").is_dir():
                return root, path.parent.name
    return None, None


def clone(source, target):
    if sys.platform == "darwin":
        from .apple import clone as apfs_clone

        apfs_clone(source, target)
    else:
        call(["cp", "-a", "--reflink=always", "--", source, target])


def shared_revision(s, rev):
    base = s.project["base"]
    if rev == base:
        return s.root / "base"
    if sys.platform == "darwin":
        from .view import snapshot

        snapshot(s, rev)
        return s.root / "versions" / rev
    from .view import populate

    versions = s.root / "editor-versions"
    versions.mkdir(exist_ok=True)
    target = versions / rev
    with lock(versions / (rev + ".lock")):
        if not target.is_dir():
            with tempfile.TemporaryDirectory(dir=versions) as d:
                stage = Path(d) / "snapshot"
                clone(s.root / "base", stage)
                populate(s, stage, base, rev)
                if s.tree(stage, rev) != s.git("rev-parse", rev + "^{tree}"):
                    raise Refused("Cannot stage editor revision")
                stage.rename(target)
    return target


def open_editor(s, name):
    s.session(name)
    with lock(s.root / "sessions" / name / "run.lock", wait=False):
        row = s.session(name)
        if row["state"] == "accepted":
            raise Refused("Accepted sessions are sealed")
        folder = s.workspace(name)
        folder.mkdir(exist_ok=True)
        editor = folder / "editor"
        if editor.is_symlink():
            raise Refused("Expected a real editor directory")
        if editor.is_dir():
            return editor
        if (
            folder != s.root / "sessions" / name
            or (folder / "pending").exists()
            or (folder / "ready").exists()
        ):
            raise Refused("Open a fresh session before running wrapper commands")
        from .cache import restore

        rev = row["tip"]
        s.validate_tree(rev)
        with tempfile.TemporaryDirectory(dir=folder) as d:
            view = Path(d) / "project"
            clone(shared_revision(s, rev), view)
            validate_links(view, s.raw("ls-tree", "-r", "-z", rev))
            restore(s, view, rev)
            if s.tree(view, rev) != s.git("rev-parse", rev + "^{tree}"):
                raise Refused("Editor view differs from its session")
            git = ["git", "-C", view]
            fmt = s.git("rev-parse", "--show-object-format")
            call(
                [*git, "init", "-q", "--object-format=" + fmt, "-b", "layer/" + name],
                env=clean_env(),
            )
            alternate = view / ".git/objects/info/alternates"
            alternate.write_text(str(s.root / "store/objects") + "\n")
            call([*git, "reset", "--mixed", "-q", rev], env=clean_env())
            view.rename(editor)
        s.record(name, "editor", {"base": rev})
        return editor


def guard(s, view, argv, offline=False):
    if sys.platform == "darwin":
        from .apple import command

        return command(s, view, argv)
    scratch = view.parent / "tmp"
    scratch.mkdir(mode=0o700, exist_ok=True)
    return [
        "bwrap",
        "--die-with-parent",
        *(
            ["--unshare-net", "--unshare-pid", "--unshare-ipc", "--new-session"]
            if offline
            else []
        ),
        "--ro-bind",
        "/",
        "/",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--bind",
        view,
        view,
        "--bind",
        scratch,
        scratch,
        "--setenv",
        "TMPDIR",
        scratch,
        "--chdir",
        view,
        "--",
        *argv,
    ]


def capture(s, name):
    folder = s.workspace(name)
    editor = folder / "editor"
    if editor.is_dir() and s.session(name)["state"] != "accepted":
        from .view import checkpoint

        if (folder / "pending").exists():
            raise Refused("Interrupted editor command. Recover this session first")
        checkpoint(s, editor, name)


def unchanged(s, name):
    folder = s.workspace(name)
    editor = folder / "editor"
    if editor.is_dir():
        rev = s.session(name)["tip"]
        if s.tree(editor, rev) != s.git("rev-parse", rev + "^{tree}"):
            if s.session(name)["state"] == "accepted":
                raise Refused(
                    "Sealed editor has newer edits. Save them in a new session"
                )
            raise Refused("Editor changed during verification. Stop edits and retry")


def register(s, name):
    path = open_editor(s, name)
    call(["t3", "project", "add", path, "--title", f"Layer · {name}"])
    return path
