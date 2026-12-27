import json
import re
import sqlite3
import sys
from contextlib import contextmanager

from . import view
from .store import Refused, lock, valid


def _check_store(s):
    result = s.db.execute("PRAGMA integrity_check").fetchone()
    if not result or result[0] != "ok":
        raise Refused(f"SQLite integrity check failed: {result and result[0]}")

    projects = s.db.execute("SELECT base, head FROM project").fetchall()
    if len(projects) != 1:
        raise Refused("Expected one Layer project")
    base, head = projects[0]
    sessions = s.db.execute("SELECT * FROM sessions ORDER BY name").fetchall()
    commits = {base, head}
    for row in sessions:
        valid(row["name"])
        commits.update((row["base"], row["tip"]))

    accepted = set()
    recorded = None
    for sender, kind, detail in s.db.execute(
        "SELECT sender, kind, detail FROM activity WHERE kind IN ('init','accepted') ORDER BY id"
    ):
        event = json.loads(detail)
        if kind == "init":
            if recorded is not None or event["base"] != base:
                raise Refused("Project base disagrees with the journal")
            recorded = base
        else:
            if recorded is None or sender in accepted:
                raise Refused("Inconsistent acceptance journal")
            accepted.add(sender)
            recorded = event["head"]
            commits.add(recorded)
    if recorded != head or accepted != {
        row["name"] for row in sessions if row["state"] == "accepted"
    }:
        raise Refused("Project head or accepted sessions disagree with the journal")

    if not all(re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", oid) for oid in commits):
        raise Refused("Invalid Git revision in Layer state")
    revisions = sorted(commits)
    refs = [oid if oid == base else "refs/layer/" + oid for oid in revisions]
    actual = (
        s.raw(
            "cat-file",
            "--batch-check=%(objectname) %(objecttype)",
            data="".join(ref + "\n" for ref in refs).encode(),
        )
        .decode()
        .splitlines()
    )
    for oid, line in zip(revisions, actual, strict=True):
        if line != oid + " commit":
            raise Refused(f"Missing or invalid Git commit or retention ref for {oid}")
    try:
        s.git("fsck", "--full", "--no-dangling")
    except Refused as exc:
        raise Refused(f"Git integrity check failed: {exc}") from exc
    return head, sessions


@contextmanager
def _inspection(s):
    try:
        with lock(s.root / "integration.lock", wait=False):
            yield
    except (OSError, sqlite3.Error) as exc:
        raise Refused(f"Cannot access Layer state: {exc}") from exc
    except (KeyError, TypeError, ValueError) as exc:
        raise Refused(f"Invalid Layer state: {exc}") from exc


def _interrupted(s, name):
    event = s.db.execute(
        """SELECT kind FROM activity WHERE sender=?
           AND kind IN ('attempt','accepted','blocked','recovered')
           ORDER BY id DESC LIMIT 1""",
        (name,),
    ).fetchone()
    return event is not None and event[0] == "attempt"


def doctor(s):
    issues = []
    with _inspection(s):
        head, sessions = _check_store(s)
        for row in sessions:
            name = row["name"]
            try:
                with lock(s.root / "sessions" / name / "run.lock", wait=False):
                    if (s.workspace(name) / "pending").exists():
                        issues.append(
                            f"{name} has a pending checkpoint. Run layer recover {name}"
                        )
                    if _interrupted(s, name):
                        issues.append(
                            f"{name} has an interrupted submission. Run layer recover {name}"
                        )
            except Refused as exc:
                issues.append(f"{name}: {exc}")
        report = f"SQLite and Git OK. Head {head}"
        if issues:
            raise Refused("\n".join([report, *issues]))
        return report


def recover(s, name):
    with _inspection(s):
        s.session(name)
        with lock(s.root / "sessions" / name / "run.lock", wait=False) as fd:
            head, _ = _check_store(s)
            row = s.session(name)
            folder = s.workspace(name)
            marker = folder / "pending"
            pending = marker.exists()
            if row["state"] == "accepted":
                if pending:
                    raise Refused(f"Sealed session {name} has a pending checkpoint")
                return f"{name} already accepted. Head {head}"

            editor = (folder / "editor").is_dir()
            interrupted = _interrupted(s, name)
            if pending and not editor:
                storage = folder / ("view" if sys.platform == "darwin" else "upper")
                if not (folder / "ready").is_file() or not storage.is_dir():
                    raise Refused(
                        f"Incomplete private view for {name}. Preserve the state directory"
                    )
            if pending or editor:
                if view.run_locked(s, name, ["/usr/bin/true"], fd) or marker.exists():
                    raise Refused(
                        f"Checkpoint failed for {name}. Inspect the private view and retry"
                    )
            elif not interrupted:
                return f"Nothing to recover for {name}. Head {head}"

            tip = s.session(name)["tip"]
            if interrupted:
                s.record(name, "recovered", {"head": head, "tip": tip})
            return f"Recovered {name} at {tip}. Head {head}. Review layer diff {name} before layer submit {name}"
