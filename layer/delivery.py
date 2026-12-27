import json
import os
import shlex
import tempfile
import unicodedata
from pathlib import Path

from .integrate import verify
from .store import Refused, call, clean_env, lock


def source(s, *args, data=None, codes=(0,)):
    env = clean_env()
    env.update(GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="")
    return call(
        ["git", "--no-optional-locks", "-c", "core.hooksPath=" + os.devnull, *args],
        cwd=s.project["origin"],
        env=env,
        data=data,
        codes=codes,
    )


def branch_ref(s, name):
    if not name or name.startswith(("-", "refs/")) or "\0" in name:
        raise Refused("Use a local branch name")
    ref = "refs/heads/" + name
    s.git("check-ref-format", ref)
    s.git("check-ref-format", "--branch", name)
    return ref


def ref_key(ref):
    return unicodedata.normalize("NFD", ref).casefold()


def check_source(s, ref):
    root = source(s, "rev-parse", "--show-toplevel").removesuffix(b"\n")
    if Path(os.fsdecode(root)).resolve() != Path(s.project["origin"]):
        raise Refused("The original project root changed")
    if source(s, "rev-parse", "HEAD").strip().decode() != s.project["base"]:
        raise Refused("Source HEAD moved since init")
    if source(s, "status", "--porcelain", "-z", "--untracked-files=normal"):
        raise Refused("Save local changes in the source checkout first")
    records = source(s, "worktree", "list", "--porcelain", "-z").split(b"\0")
    for record in records:
        if record.startswith(b"branch ") and ref_key(
            os.fsdecode(record[7:])
        ) == ref_key(ref):
            raise Refused("Branch is checked out in a worktree")
    if source(s, "symbolic-ref", "-q", ref, codes=(0, 1)):
        raise Refused("Choose a branch without a symbolic reference")


def delivered(s, ref, head):
    listing = source(s, "for-each-ref", "--format=%(refname) %(objectname)", ref)
    for line in listing.split(b"\n"):
        name, _, oid = line.partition(b" ")
        if name != os.fsencode(ref):
            continue
        expected = {"ref": ref, "head": head, "oid": oid.decode()}
        rows = s.db.execute(
            "SELECT detail FROM activity WHERE kind='branch-prepared' ORDER BY id DESC"
        )
        for row in rows:
            if json.loads(row[0]) == expected:
                return expected["oid"]
        raise Refused("Branch already exists or changed. Choose a new name")


def branch(s, name, message):
    ref = branch_ref(s, name)
    if not message.strip() or "\0" in message:
        raise Refused("Provide a commit message")
    with lock(s.root / "integration.lock"):
        base, head = s.project["base"], s.head()
        tree = s.git("rev-parse", head + "^{tree}")
        if tree == s.git("rev-parse", base + "^{tree}"):
            raise Refused("No accepted changes to deliver")
        check_source(s, ref)
        oid = delivered(s, ref, head)
        if oid:
            previous = s.raw("show", "-s", "--format=%B", oid)
            if previous.rstrip(b"\n") != message.encode().rstrip(b"\n"):
                raise Refused("Branch already exists with a different message")
        with tempfile.TemporaryDirectory(dir=s.root) as tmp:
            verify(s, Path(tmp), head, s.accepted())
        if oid:
            operation = "verify"
        else:
            oid = s.commit(tree, base, message)
            pack = s.raw(
                "pack-objects", "--stdout", "--revs", data=f"{oid}\n^{base}\n".encode()
            )
            source(s, "index-pack", "--stdin", data=pack)
            s.record(
                "system", "branch-prepared", {"ref": ref, "head": head, "oid": oid}
            )
            operation = "create"
        check_source(s, ref)
        if s.head() != head:
            raise Refused("Project moved during verification, retry")
        transaction = f"verify HEAD {base}\noption no-deref\n{operation} {ref} {oid}\n"
        source(s, "update-ref", "--stdin", data=transaction.encode())
        return oid


def pr(s, name):
    ref = branch_ref(s, name)
    with lock(s.root / "integration.lock"):
        base, head = s.project["base"], s.head()
        check_source(s, ref)
        oid = delivered(s, ref, head)
        if not oid:
            raise Refused("Run layer branch first")
        title = source(s, "show", "-s", "--format=%s", oid).decode().strip()
        diff = ["diff", "--no-ext-diff", "--no-textconv", "--no-color"]
        stat = source(s, *diff, "--stat=100,80,20", base, oid, "--").decode(
            errors="replace"
        )
        target = source(s, "symbolic-ref", "-q", "HEAD", codes=(0, 1))
        target = (
            os.fsdecode(target).strip().removeprefix("refs/heads/")
            or f"the branch at {base}"
        )
        if not stat or s.head() != head or delivered(s, ref, head) != oid:
            raise Refused("The branch or project changed. Prepare a new branch")
        patch = shlex.join(["git", *diff, "--binary", base, oid, "--"])
        push = shlex.join(["git", "push", "origin", f"{oid}:{ref}"])
        return f"""Local PR plan for {name}
Base {base}
Commit {oid}

Review the patch in the source repository
{patch}

Only after approval, push the reviewed commit
{push}
Open a pull request from {name} into {target} after confirming the remote base.

Title
{title}

## What changed

```text
{stat.rstrip()}
```

## Verification

Layer checks passed on {head} when the branch was prepared. The commit contains that exact tree."""
