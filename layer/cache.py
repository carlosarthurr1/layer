import hashlib
import json
import os
import stat
import tempfile
from pathlib import Path

from .editor import clone
from .store import Refused, call, clean_env, lock


def fingerprint(s, rev, kind):
    if kind == "build":
        return s.git("rev-parse", rev + "^{tree}")
    manifests = (
        "package.json",
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "pnpm-workspace.yaml",
        "bun.lock",
        "bun.lockb",
        "npm-shrinkwrap.json",
        ".npmrc",
        ".yarnrc.yml",
        ".pnpmfile.cjs",
        "pyproject.toml",
        "poetry.lock",
        "uv.lock",
        "requirements.txt",
        "Cargo.toml",
        "Cargo.lock",
        "go.mod",
        "go.sum",
        "Gemfile",
        "Gemfile.lock",
    )
    records = {
        os.fsdecode(r.split(b"\t", 1)[1]): r
        for r in s.raw("ls-tree", "-r", "-t", "-z", rev).split(b"\0")
        if r
    }
    selected = [r for path, r in records.items() if os.path.basename(path) in manifests]
    if "package.json" not in records:
        return s.git("rev-parse", rev + "^{tree}")
    for path in records:
        if os.path.basename(path) != "package.json":
            continue
        parent = os.path.dirname(path)
        if parent:
            selected.append(records[parent])
        try:
            package = json.loads(
                s.raw("cat-file", "blob", records[path].split(b"\t", 1)[0].split()[2])
            )
        except (ValueError, RecursionError):
            return s.git("rev-parse", rev + "^{tree}")
        if not isinstance(package, dict):
            return s.git("rev-parse", rev + "^{tree}")
        for field in (
            "dependencies",
            "devDependencies",
            "optionalDependencies",
            "peerDependencies",
        ):
            dependencies = package.get(field, {})
            if not isinstance(dependencies, dict):
                return s.git("rev-parse", rev + "^{tree}")
            for spec in dependencies.values():
                if not isinstance(spec, str) or not spec.startswith(
                    ("file:", "link:", "portal:", "./", "../", "/")
                ):
                    continue
                target = os.path.normpath(os.path.join(parent, spec.split(":", 1)[-1]))
                if target not in records or records[target].startswith(b"120000 "):
                    return s.git("rev-parse", rev + "^{tree}")
                selected.append(records[target])
    return hashlib.sha256(b"\0".join(selected)).hexdigest()


def validate(folder):
    for path in folder.rglob("*"):
        mode = path.lstat().st_mode
        if path.name == ".git":
            raise Refused("Nested Git metadata in cache")
        if stat.S_ISLNK(mode):
            if Path(
                os.readlink(path)
            ).is_absolute() or not path.resolve().is_relative_to(folder):
                raise Refused(f"Cache link leaves directory: {path.name}")
        elif not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
            raise Refused("Only ordinary files and internal links can be cached")


def seed(s, kind, names):
    origin = Path(s.project["origin"])
    cache = s.root / "cache"
    cache.mkdir(exist_ok=True)
    with lock(s.root / "integration.lock"):
        base = s.project["base"]
        if s.tree(origin, base) != s.git("rev-parse", base + "^{tree}"):
            raise Refused("Cache must come from an unchanged original checkout")
        key = fingerprint(s, base, kind)
        for name in names:
            folder = origin / name
            if (
                not name
                or name in (".", "..")
                or "/" in name
                or name.lower() == ".git"
                or folder.is_symlink()
                or not folder.is_dir()
            ):
                raise Refused("Choose an ignored top-level directory")
            call(
                ["git", "-C", origin, "check-ignore", "-q", "--", name + "/"],
                env=clean_env(),
            )
            if s.raw("ls-tree", "-z", base, "--", ":(literal)" + name):
                raise Refused("Tracked paths cannot be cached")
            with tempfile.TemporaryDirectory(dir=s.root) as d:
                stage = Path(d)
                clone(folder, stage / "data")
                validate(stage / "data")
                (stage / "key").write_text(json.dumps([kind, key]))
                stage.rename(cache / name)
            s.record("system", "cached", {"directory": name, "kind": kind, "key": key})
    return key


def ignored(s, view, name):
    return s.raw(
        "check-ignore",
        "--no-index",
        "-z",
        "--stdin",
        data=os.fsencode(name + "/") + b"\0",
        view=view,
        codes=(0, 1),
    )


def check_ignored(s, view):
    for entry in (s.root / "cache").iterdir():
        if (view / entry.name).exists() and not ignored(s, view, entry.name):
            raise Refused(f"Cached directory must stay ignored: {entry.name}")


def restore(s, view, rev, overlay=False):
    cache = s.root / "cache"
    if not cache.is_dir():
        return
    keys = {}
    for entry in cache.iterdir():
        dest = view / entry.name
        if dest.is_symlink() or (
            dest.exists()
            and not (
                overlay
                and (view.parent / "private" / entry.name).is_dir()
                and dest.is_dir()
                and not any(dest.iterdir())
            )
        ):
            continue
        private = view.parent / "private"
        copy = private / entry.name
        if not (overlay and copy.is_dir()):
            kind, key = json.loads((entry / "key").read_text())
            if kind not in keys:
                keys[kind] = fingerprint(s, rev, kind)
            if key != keys[kind]:
                continue
        if s.raw("ls-tree", "-z", rev, "--", ":(literal)" + entry.name):
            continue
        if not ignored(s, view, entry.name):
            continue
        if not overlay:
            clone(entry / "data", dest)
            continue
        private.mkdir(exist_ok=True)
        if not copy.exists():
            with tempfile.TemporaryDirectory(dir=private) as d:
                fresh = Path(d) / "data"
                clone(entry / "data", fresh)
                fresh.rename(copy)
        dest.mkdir(exist_ok=True)
        call(["mount", "--bind", copy, dest])
