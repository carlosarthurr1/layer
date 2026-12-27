import ast
import json
import os
import tempfile
from pathlib import Path

from . import editor, typescript
from .combine import merge
from .resolver import Resolver
from .store import Refused, lock
from .view import enter


def validate_python(path, source):
    try:
        module = ast.parse(source, filename=path)
        compile(module, path, "exec", dont_inherit=True)
    except (ValueError, SyntaxError, RecursionError) as e:
        raise Refused(f"Invalid Python file {path}: {e}") from e
    functions = set()
    for node in module.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name in functions:
                raise Refused(f"Duplicate definition {node.name} in {path}")
            functions.add(node.name)
    for node in ast.walk(module):
        if isinstance(node, ast.Dict):
            keys = []
            for key in node.keys:
                try:
                    value = ast.literal_eval(key)
                    hash(value)
                except (ValueError, TypeError):
                    continue
                keys.append(value)
            if len(keys) != len(set(keys)):
                raise Refused(f"Duplicate dictionary key in {path}")


def validate_sources(s, head, tree, resolved, triples, unresolved):
    requests = dict(triples)
    for path in s.changes(head, tree):
        if path in triples or path in unresolved:
            continue
        if not path.endswith((".py", *typescript.EXTENSIONS)):
            continue
        if path in resolved:
            source = resolved[path]
        else:
            entry = s.raw("ls-tree", "-z", tree, "--", ":(literal)" + path)
            if not entry or entry.startswith(b"120000 "):
                continue
            source = s.raw("cat-file", "blob", entry.split(b"\t", 1)[0].split()[2])
        if path.endswith(typescript.EXTENSIONS):
            requests[path] = [source]
        else:
            validate_python(path, source)
    return typescript.process(requests)


def combine(s, head, row, tmp, resolver=None):
    raw = s.raw(
        "merge-tree",
        "--write-tree",
        "-z",
        "--no-messages",
        head,
        row["tip"],
        codes=(0, 1),
    )
    first, *records = raw.rstrip(b"\0").split(b"\0")
    tree = first.decode()
    stages = {}
    for entry in records:
        fields, path = entry.split(b"\t", 1)
        mode, oid, stage = fields.decode().split()
        path = os.fsdecode(path)
        if mode not in ("100644", "100755") or not path.endswith(
            (".py", *typescript.EXTENSIONS)
        ):
            raise Refused("Unresolved overlap in " + path)
        stages.setdefault(path, {})[int(stage)] = (mode, oid)
    unresolved, resolved, triples = {}, {}, {}
    for path, versions in stages.items():
        modes = {v[0] for v in versions.values()}
        if len(modes) != 1 or set(versions) != {1, 2, 3}:
            raise Refused("Incompatible additions, deletions or modes in " + path)
        blobs = [s.raw("cat-file", "blob", versions[k][1]) for k in (1, 2, 3)]
        if path.endswith(typescript.EXTENSIONS):
            if resolver is None:
                triples[path] = blobs
                continue
            try:
                resolved.update(typescript.process({path: blobs}))
                continue
            except Refused:
                for blob in blobs:
                    typescript.process({path: [blob]})
        else:
            result = merge(*blobs)
            if result is not None:
                resolved[path] = result
                continue
            if not resolver:
                raise Refused("Conflicting Python changes in " + path)
            for blob in blobs:
                validate_python(path, blob)
        unresolved[path] = blobs
    resolved.update(validate_sources(s, head, tree, resolved, triples, unresolved))
    structural = [path for path in stages if path in resolved]
    if unresolved:
        answers = resolver.resolve(s, tmp, unresolved, row["name"])
        for path, source in answers.items():
            if path.endswith(typescript.EXTENSIONS):
                typescript.process({path: [source]})
            else:
                validate_python(path, source)
        resolved.update(answers)
    if not stages:
        return tree, []
    idx = tmp / "combine.index"
    s.git("read-tree", tree, index=idx)
    for path, result in resolved.items():
        obj = s.git("hash-object", "-w", "--stdin", data=result)
        s.git(
            "update-index",
            "--add",
            "--cacheinfo",
            stages[path][1][0],
            obj,
            path,
            index=idx,
        )
    result_tree = s.git("write-tree", index=idx)
    return result_tree, structural


def verify(s, tmp, oid, members, guarded=False):
    if enter(
        s,
        tmp,
        "verify",
        oid,
        json.loads(s.project["checks"]),
        testing=True,
        members=members,
        guarded=guarded,
    ):
        raise Refused("Candidate failed its checks")


def check_independence(s, row, head):
    origin = s.project["base"]
    if origin == head:
        return
    initial = s.db.execute(
        "SELECT detail FROM activity WHERE kind='init' ORDER BY id LIMIT 1"
    ).fetchone()
    if not json.loads(initial[0]).get("independent"):
        return
    with tempfile.TemporaryDirectory(dir=s.root) as d:
        path = Path(d)
        tree = row["tip"]
        try:
            if row["base"] != origin:
                patch = s.raw(
                    "diff", "--binary", "--no-renames", row["base"], row["tip"]
                )
                index = path / "isolated.index"
                s.git("read-tree", origin, index=index)
                s.git("apply", "--cached", "-", data=patch, index=index)
                tree = s.git("write-tree", index=index)
            verify(s, path, tree, [row["name"]])
        except Refused as e:
            raise Refused(
                f"Independent check failed against the original project without peer changes: {e}"
            ) from e
        s.record(
            row["name"], "independent-pass", {"against": origin, "tip": row["tip"]}
        )


def submit(s, name, ai_check=None):
    s.session(name)
    with (
        lock(s.root / "sessions" / name / "run.lock", wait=False),
        lock(s.root / "integration.lock"),
    ):
        row = s.session(name)
        if row["state"] == "accepted":
            editor.unchanged(s, name)
            return s.head()
        editor.capture(s, name)
        row = s.session(name)
        s.record(name, "attempt", {"tip": row["tip"]})
        if (s.workspace(name) / "pending").exists():
            raise Refused(
                "Interrupted checkpoint. Run another command to recover your changes"
            )
        head = s.head()
        try:
            if not s.changes(row["base"], row["tip"]):
                raise Refused("No changes to submit")
            check_independence(s, row, head)
            with tempfile.TemporaryDirectory(dir=s.root) as d:
                tmp = Path(d)
                resolver = Resolver(s, ai_check) if ai_check is not None else None
                tree, resolved = combine(s, head, row, tmp, resolver)
                ai = (
                    sorted({path for control in resolver.controls for path in control})
                    if resolver
                    else []
                )
                oid = s.commit(tree, head, "Integrate " + name)
                s.record(
                    name,
                    "candidate",
                    {
                        "against": head,
                        "tip": row["tip"],
                        "oid": oid,
                        "structural": resolved,
                        "ai": ai,
                        "level": "ai" if ai else "structural" if resolved else "git",
                    },
                )
                members = s.accepted() + [name]
                verify(s, tmp, oid, members, guarded=bool(ai))
                if ai:
                    resolver.verify(s, tmp, oid, members)
                    s.record(
                        name,
                        "ai-verified",
                        {"oid": oid, "controls": len(resolver.controls)},
                    )
            editor.unchanged(s, name)
            with s.db:
                moved = s.db.execute(
                    "UPDATE project SET head=? WHERE head=?", (oid, head)
                )
                if not moved.rowcount:
                    raise Refused("Project moved, retry")
                s.db.execute(
                    "UPDATE sessions SET state='accepted' WHERE name=?", (name,)
                )
                s.add_event(
                    name, "accepted", {"head": oid, "files": s.changes(head, oid)}
                )
            return oid
        except Refused as e:
            with s.db:
                s.db.execute(
                    "UPDATE sessions SET state='blocked' WHERE name=?", (name,)
                )
                s.add_event(name, "blocked", {"reason": str(e)[:300], "against": head})
            raise


def sync(s, name):
    s.session(name)
    with (
        lock(s.root / "sessions" / name / "run.lock", wait=False),
        lock(s.root / "integration.lock"),
    ):
        row = s.session(name)
        if (s.workspace(name) / "editor").is_dir():
            raise Refused(
                "Editor roots stay pinned. Use candidate or start a fresh session"
            )
        if row["state"] == "accepted" or (s.workspace(name) / "pending").exists():
            raise Refused("Cannot refresh a sealed or interrupted session")
        head = s.head()
        if head == row["base"]:
            return head
        with tempfile.TemporaryDirectory(dir=s.root) as d:
            tree, _ = combine(s, head, row, Path(d))
        s.validate_tree(tree)
        tip = s.commit(tree, head, "Refresh " + name)
        with s.db:
            s.db.execute(
                "UPDATE sessions SET base=?,tip=?,state='active' WHERE name=?",
                (head, tip, name),
            )
            s.add_event(
                name,
                "sync",
                {
                    "view": "refresh-" + head,
                    "previous": row["tip"],
                    "tip": tip,
                    "base": head,
                },
            )
        return head
