import argparse
import hashlib
import json
import os
import subprocess as sp
import sys
import tempfile
from pathlib import Path

from trial import fingerprints, git, integrate, launch, repo, store

roles = ("summary", "dedupe")
target = "src/lib/csv.ts"
here = Path(__file__).resolve()


def prepare(folder, source):
    folder.mkdir(parents=True)
    seed = folder / "source"
    (seed / target).parent.mkdir(parents=True)
    (seed / target).write_bytes(source.read_bytes())
    git(seed, "init", "-q", "-b", "main")
    git(seed, "add", ".")
    git(
        seed,
        "-c",
        "user.name=Trial",
        "-c",
        "user.email=trial@example.org",
        "commit",
        "-qm",
        "CSV",
    )
    base = (
        launch(
            folder,
            "init",
            "--independent",
            seed,
            "--",
            sys.executable,
            "-B",
            here,
            "check",
        )
        .decode()
        .strip()
    )
    launch(folder, "verify")
    for role in roles:
        launch(folder, "start", role, "Add CSV " + role)
    (folder / "frozen.json").write_text(
        json.dumps(dict(files=fingerprints(), base=base))
    )
    print(base)


def check():
    node = os.environ.get("LAYER_NODE") or "node"
    with tempfile.TemporaryDirectory() as d:
        sp.run(
            [
                node,
                repo / "node_modules/typescript/bin/tsc",
                "--strict",
                "--skipLibCheck",
                "--target",
                "es2022",
                "--module",
                "commonjs",
                "--outDir",
                d,
                target,
            ],
            check=True,
        )
        sp.run([node, here.with_name("csv_check.cjs"), Path(d) / "csv.js"], check=True)


def score(folder):
    frozen = json.loads((folder / "frozen.json").read_text())
    assert frozen["files"] == fingerprints()
    s = store.Store(folder / "state")
    seed = folder / "source"
    base = frozen["base"]
    assert git(seed, "rev-parse", "HEAD") == base and not git(
        seed, "status", "--porcelain"
    )
    events = [json.loads(row) for row in launch(folder, "events").splitlines()]
    result = dict(
        seed=hashlib.sha256((seed / target).read_bytes()).hexdigest(),
        accepted=s.accepted(),
        original_clean=True,
    )
    result["attempts"] = {
        r: sum(e["sender"] == r and e["kind"] == "attempt" for e in events)
        for r in roles
    }
    result["structural"] = [
        e["detail"]["structural"] for e in events if e["kind"] == "candidate"
    ]
    result["blocked"] = sum(e["kind"] == "blocked" for e in events)
    print(json.dumps(result), flush=True)
    assert set(s.accepted()) == set(roles) and list(result["attempts"].values()) == [
        1,
        1,
    ]
    result["orders"] = []
    for one, two in (roles, roles[::-1]):
        row = s.session(one)
        assert row["base"] == base and s.changes(base, row["tip"]) == [target]
        assert s.raw("show", row["tip"] + ":" + target).startswith(
            (seed / target).read_bytes()
        )
        head = row["tip"]
        git_result = sp.run(
            ["git", "merge-tree", "--write-tree", head, s.session(two)["tip"]],
            cwd=s.root / "store",
            env=store.clean_env(),
            capture_output=True,
        )
        assert git_result.returncode in (0, 1)
        with tempfile.TemporaryDirectory(dir=s.root) as d:
            integrate.verify(s, Path(d), head, [one])
        with tempfile.TemporaryDirectory(dir=s.root) as d:
            tree, merged = integrate.combine(s, head, s.session(two), Path(d))
            integrate.verify(s, Path(d), tree, [one, two])
        result["orders"].append(
            dict(
                first=one,
                git_clean=git_result.returncode == 0,
                layer_pass=True,
                resolved=merged,
            )
        )
    launch(folder, "verify")
    with tempfile.TemporaryDirectory(dir=folder) as d:
        dest = Path(d) / "export"
        launch(folder, "export", dest)
        sp.run(
            [sys.executable, here, "check"],
            cwd=dest,
            env={**os.environ, "LAYER_MEMBERS": json.dumps(roles)},
            check=True,
        )
    (folder / "score.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))


def replay(source, platform):
    evidence = repo / "evidence/cross-platform" / platform
    previous = json.loads((evidence / "score.json").read_text())
    if hashlib.sha256(source.read_bytes()).hexdigest() != previous["seed"]:
        raise ValueError("CSV module differs from the original trial")
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp) / "trial"
        prepare(folder, source)
        for role in roles:
            addition = (evidence / (role + ".ts")).read_bytes()
            store.call(
                [
                    repo / "bin/layer",
                    "--home",
                    folder / "state",
                    "run",
                    role,
                    "--",
                    "sh",
                    "-c",
                    "cat >> src/lib/csv.ts",
                ],
                data=addition,
            )
            launch(folder, "submit", role)
        score(folder)
        assert (
            json.loads((folder / "score.json").read_text())["orders"]
            == previous["orders"]
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    setup = sub.add_parser("prepare")
    setup.add_argument("folder", type=Path)
    setup.add_argument("source", type=Path)
    sub.add_parser("score").add_argument("folder", type=Path)
    repeat = sub.add_parser("replay")
    repeat.add_argument("source", type=Path)
    repeat.add_argument("platform", choices=("linux", "mac"))
    sub.add_parser("check")
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.folder.resolve(), args.source)
    elif args.action == "score":
        score(args.folder.resolve())
    elif args.action == "replay":
        replay(args.source, args.platform)
    else:
        check()
