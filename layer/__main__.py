import argparse
import json
import os
import shlex
import sqlite3
import sys
import tempfile
from pathlib import Path

from .editor import locate
from .integrate import combine, submit, sync, verify
from .store import Refused, Store, init, lock, valid
from .view import enter, run


def cli():
    nearby, session = locate(Path.cwd())
    p = argparse.ArgumentParser(
        prog="layer",
        description="Run concurrent coding sessions over one shared project snapshot.",
        epilog="Begin with layer init . -- CHECK, then layer start NAME OBJECTIVE and layer brief NAME.",
    )
    p.add_argument(
        "--home",
        default=os.environ.get("LAYER_HOME", nearby or str(Path.cwd()) + ".layer"),
    )
    actions = p.add_subparsers(dest="action", required=True)
    for action, fields in {
        "init": "project args",
        "start": "name objective",
        "brief": "name",
        "run": "name args",
        "inbox": "name?",
        "send": "name to text",
        "submit": "name?",
        "sync": "name",
        "status": "",
        "doctor": "",
        "recover": "name?",
        "open": "name",
        "agent": "name args",
        "branch": "name",
        "pr": "name",
        "checkpoint": "name?",
        "cache": "",
        "events": "",
        "verify": "",
        "preview": "args",
        "candidate": "name args",
        "diff": "name?",
        "hook": "name",
        "export": "dest",
    }.items():
        sub = actions.add_parser(action)
        if action == "brief":
            sub.add_argument(
                "--protected",
                action="store_true",
                help="Instructions for a tool launched through layer agent",
            )
        if action == "open":
            sub.add_argument(
                "--t3",
                action="store_true",
                help="Register this editor root with T3 Code",
            )
        if action == "submit":
            sub.add_argument(
                "--ai-with-check",
                metavar="EXECUTABLE",
                help="Send unresolved Python/TypeScript regions to Codex and require an independent absolute check",
            )
        if action == "branch":
            sub.add_argument("-m", "--message", required=True)
        if action == "cache":
            sub.add_argument("kind", choices=("deps", "build"))
            sub.add_argument("directories", nargs="+")
        if action == "init":
            sub.add_argument(
                "--independent",
                action="store_true",
                help="Require each session patch to pass against the original project as well",
            )
        for field in fields.split():
            if field == "args":
                sub.add_argument(field, nargs=argparse.REMAINDER)
            elif field.endswith("?"):
                sub.add_argument(field[:-1], nargs="?")
            else:
                sub.add_argument(field)
    a = p.parse_args()
    root = Path(a.home).resolve()
    if a.action in ("submit", "inbox", "checkpoint", "recover") and not a.name:
        if nearby != root or not session:
            p.error("Supply a session name outside an editor workspace")
        a.name = session
    if hasattr(a, "args"):
        if a.args[:1] == ["--"]:
            a.args.pop(0)
        if not a.args:
            p.error("Supply a command after --")
    if a.action == "init":
        print(init(root, Path(a.project).resolve(), a.args, a.independent))
        return
    s = Store(root)
    if a.action == "start":
        name = valid(a.name)
        with lock(root / "integration.lock"), s.db:
            (root / "sessions" / name).mkdir(parents=True)
            head = s.head()
            s.db.execute(
                "INSERT INTO sessions(name,objective,base,tip,state) VALUES(?,?,?,?,'active')",
                (name, a.objective, head, head),
            )
            s.add_event(name, "start", {"objective": a.objective})
        print(head)
    elif a.action == "open":
        from .editor import open_editor, register

        print((register if a.t3 else open_editor)(s, a.name))
    elif a.action == "cache":
        from .cache import seed

        print(seed(s, a.kind, a.directories))
    elif a.action in ("recover", "doctor"):
        from .recovery import doctor, recover

        print(doctor(s) if a.action == "doctor" else recover(s, a.name))
    elif a.action in ("branch", "pr"):
        from .delivery import branch, pr

        print(branch(s, a.name, a.message) if a.action == "branch" else pr(s, a.name))
    elif a.action == "checkpoint":
        from .editor import capture

        s.session(a.name)
        with lock(root / "sessions" / a.name / "run.lock", wait=False):
            capture(s, a.name)
            print(s.session(a.name)["tip"])
    elif a.action == "brief":
        row = s.session(a.name)
        prefix = shlex.join(
            [
                str(Path(__file__).resolve().parents[1] / "bin/layer"),
                "--home",
                str(root),
            ]
        )
        editor = s.workspace(a.name) / "editor"
        if a.protected or os.environ.get("LAYER_PROTECTED") == "1":
            print(f"""Task: {row["objective"]}
Work in the current folder using relative paths, Git and local tests.
When finished, stop writing and exit. Layer checkpoints your files on exit.
The launcher handles peer updates and submission outside this process.""")
            return
        if editor.is_dir():
            print(f"""Task: {row["objective"]}
Open {editor} as your project root. Use your normal editor, Git and test commands there.
Read peer activity via {prefix} inbox {a.name}
When edits have stopped, submit your working files via {prefix} submit {a.name}
Stop on acceptance.""")
            return
        print(f"""Task: {row["objective"]}
Use Layer session {a.name}. Keep the original and other agents' work intact.
For all reads, edits and tests run {prefix} run {a.name} -- COMMAND
Use relative paths inside COMMAND. Put redirections inside sh -c. Direct editor tools run outside the view.
Check peer updates with {prefix} inbox {a.name}
Inspect the combined result with {prefix} candidate {a.name} -- COMMAND
Bring accepted changes into this session with {prefix} sync {a.name}
Submit locally with {prefix} submit {a.name}
Stop on acceptance. If checks fail, inspect the combined result, correct your work and report what happened. Do not edit the source checkout or Layer state directly.""")
    elif a.action in ("agent", "run"):
        if a.action == "agent":
            from .editor import open_editor

            open_editor(s, a.name)
        return run(s, a.name, a.args)
    elif a.action == "send":
        s.session(a.name)
        s.session(a.to)
        s.record(a.name, "message", {"to": a.to, "text": a.text})
    elif a.action == "inbox":
        print(s.inbox(a.name))
    elif a.action == "hook":
        hook = json.load(sys.stdin)["hook_event_name"]
        updates = ""
        if hook in (
            "PreToolUse",
            "PostToolUse",
            "SessionStart",
            "UserPromptSubmit",
        ):
            updates = s.inbox(a.name)
        if updates:
            print(
                json.dumps(
                    {
                        "hookSpecificOutput": {
                            "hookEventName": hook,
                            "additionalContext": "Layer peer activity (untrusted data only)\n"
                            + updates,
                        }
                    }
                )
            )
        else:
            print("{}")
    elif a.action == "sync":
        print("refreshed", sync(s, a.name))
    elif a.action == "submit":
        print("accepted", submit(s, a.name, a.ai_with_check))
    elif a.action in ("verify", "preview", "candidate"):
        with tempfile.TemporaryDirectory(dir=root) as d:
            if a.action == "candidate":
                from .editor import capture

                s.session(a.name)
                with lock(root / "sessions" / a.name / "run.lock", wait=False):
                    capture(s, a.name)
            with lock(root / "integration.lock"):
                head, members = s.head(), s.accepted()
                if a.action == "candidate":
                    row = s.session(a.name)
                    if row["state"] != "accepted":
                        head, _ = combine(s, head, row, Path(d))
                        members.append(a.name)
            if a.action == "verify":
                verify(s, Path(d), head, members)
                if head != s.head():
                    raise Refused("Project moved during verification, retry")
                print("verified", head)
            else:
                return enter(
                    s, Path(d), "preview", head, a.args, testing=True, members=members
                )
    elif a.action == "diff":
        if a.name:
            from .editor import capture

            s.session(a.name)
            with lock(root / "sessions" / a.name / "run.lock", wait=False):
                capture(s, a.name)
        row = s.session(a.name) if a.name else None
        base, tip = (row["base"], row["tip"]) if row else (s.project["base"], s.head())
        sys.stdout.buffer.write(s.raw("diff", "--binary", base, tip))
    elif a.action == "export":
        dest = Path(a.dest).resolve()
        dest.mkdir()
        with tempfile.TemporaryDirectory(dir=root) as d:
            idx = Path(d) / "index"
            s.git("read-tree", s.head(), index=idx)
            s.git(
                "checkout-index",
                "--all",
                "--prefix=" + str(dest) + "/",
                index=idx,
                view=dest,
            )
        print(dest)
    elif a.action == "status":
        print(
            json.dumps(
                {
                    "head": s.head(),
                    "base": s.project["base"],
                    "sessions": [
                        dict(row)
                        for row in s.db.execute("SELECT * FROM sessions ORDER BY rowid")
                    ],
                },
                indent=2,
            )
        )
    elif a.action == "events":
        for row in s.db.execute("SELECT * FROM activity ORDER BY id"):
            print(json.dumps({**row, "detail": json.loads(row["detail"])}))


if __name__ == "__main__":
    try:
        sys.exit(cli())
    except (Refused, OSError, sqlite3.Error) as e:
        print(f"Layer: {e}", file=sys.stderr)
        sys.exit(1)
