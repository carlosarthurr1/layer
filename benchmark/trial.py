import argparse
import hashlib
import itertools
import json
import random
import shutil
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path

bench = Path(__file__).resolve().parent
repo = bench.parent
sys.path.insert(0, str(repo))
from layer import integrate, store
from sharing import shared

roles = ("holds", "shipping", "transfers")


def git(path, *args, data=None):
    return (
        store.call(["git", "-C", path, *args], data=data, env=store.clean_env())
        .decode()
        .strip()
    )


def launch(folder, *args):
    return store.call([repo / "bin/layer", "--home", folder / "state", *args])


def fingerprints():
    return {
        str(p.relative_to(repo)): hashlib.sha256(p.read_bytes()).hexdigest()
        for section in (bench, repo / "layer", repo / "bin")
        for p in sorted(section.rglob("*"))
        if p.is_file() and "__pycache__" not in p.parts
    }


def prepare(folder):
    folder.mkdir(parents=True)
    seed = folder / "source"
    shutil.copytree(
        bench / "warehouse/seed", seed, ignore=shutil.ignore_patterns("__pycache__")
    )
    stock = seed / "historical"
    stock.mkdir()
    random_bytes = random.Random(7122)
    for i in range(512):
        (stock / f"batch{i:03}.bin").write_bytes(random_bytes.randbytes(65536))
    git(seed, "init", "-q", "-b", "main")
    git(seed, "add", ".")
    git(
        seed,
        "-c",
        "user.name=Trial",
        "-c",
        "user.email=trial@layer.invalid",
        "commit",
        "-qm",
        "Frozen fixture",
    )
    start = time.monotonic()
    base = (
        launch(folder, "init", seed, "--", sys.executable, "-B", bench / "gate.py")
        .decode()
        .strip()
    )
    print(launch(folder, "verify").decode())
    for name in roles:
        launch(folder, "start", name, "Implement " + name + " in ledger.py")
        launch(folder, "run", name, "--", "test", "-f", "SPEC.md")
    manifest = dict(
        base=base, roles=roles, files=fingerprints(), seconds=time.monotonic() - start
    )
    (folder / "frozen.json").write_text(json.dumps(manifest, indent=2))
    print("Frozen", base)


def size(path):
    files = [f for f in path.rglob("*") if f.is_file() and f.name != ".git"]
    return dict(files=len(files), logical_bytes=sum(f.stat().st_size for f in files))


def score(folder):
    manifest = json.loads((folder / "frozen.json").read_text())
    assert manifest["files"] == fingerprints(), "Benchmark or implementation changed"
    s = store.Store(folder / "state")
    seed = folder / "source"
    base = manifest["base"]
    assert git(seed, "rev-parse", "HEAD") == base and not git(
        seed, "status", "--porcelain"
    )
    history = [dict(row) for row in s.db.execute("SELECT * FROM activity ORDER BY id")]
    (folder / "events.jsonl").write_bytes(launch(folder, "events"))
    (folder / "status.json").write_bytes(launch(folder, "status"))
    results = {"base": base, "sessions": {}, "orders": [], "accepted": s.accepted()}
    oracle = bench / "warehouse/check.py"
    tips = {}
    for name in roles:
        row = s.session(name)
        assert row["base"] == base
        dest = folder / ("git-" + name)
        git(seed, "worktree", "add", "--detach", "-q", dest, base)
        try:
            patch = launch(folder, "diff", name)
            (folder / (name + ".patch")).write_bytes(patch)
            if patch:
                git(dest, "apply", "--index", "-", data=patch)
            tree = git(dest, "write-tree")
            assert tree == s.git("rev-parse", row["tip"] + "^{tree}")
            tips[name] = git(
                dest,
                "-c",
                "user.name=Trial",
                "-c",
                "user.email=trial@layer.invalid",
                "commit-tree",
                tree,
                "-p",
                base,
                "-m",
                name,
            )
            single = sp.run(
                [sys.executable, "-B", oracle, name], cwd=dest, capture_output=True
            )
            (folder / (name + ".log")).write_bytes(single.stdout + single.stderr)
            upper = folder / "state/sessions" / name / "upper"
            results["sessions"][name] = dict(
                tip=row["tip"],
                isolated_pass=single.returncode == 0,
                files=s.changes(base, row["tip"]),
                state=row["state"],
                upper=size(upper) if upper.exists() else None,
                worktree=size(dest),
                unchanged_data_copied=not all(
                    shared(upper.parent, f, f.relative_to(seed))
                    for f in (seed / "historical").iterdir()
                ),
            )
        finally:
            git(seed, "worktree", "remove", "--force", dest)
    for order in itertools.permutations(roles):
        one, two, three = order
        outcome = {"order": order}
        baseline = sp.run(
            ["git", "merge-tree", "--write-tree", tips[one], tips[two]],
            cwd=seed,
            capture_output=True,
            env=store.clean_env(),
        )
        if baseline.returncode == 0:
            pair = git(
                seed,
                "-c",
                "user.name=Trial",
                "-c",
                "user.email=trial@layer.invalid",
                "commit-tree",
                baseline.stdout.decode().splitlines()[0],
                "-p",
                tips[one],
                "-p",
                tips[two],
                "-m",
                "pair",
            )
            baseline = sp.run(
                ["git", "merge-tree", "--write-tree", pair, tips[three]],
                cwd=seed,
                capture_output=True,
                env=store.clean_env(),
            )
        assert baseline.returncode in (0, 1)
        outcome["git_clean"] = baseline.returncode == 0
        (folder / ("git-" + "-".join(order) + ".log")).write_bytes(
            baseline.stdout + baseline.stderr
        )
        head = base
        outcome["layer_pass"] = False
        try:
            for i, name in enumerate(order):
                with tempfile.TemporaryDirectory(dir=s.root) as d:
                    tree, _ = integrate.combine(s, head, s.session(name), Path(d))
                    head = s.commit(tree, head, "Replay " + name)
                    integrate.verify(s, Path(d), head, list(order[: i + 1]))
            outcome["layer_pass"] = True
        except store.Refused as e:
            outcome["error"] = str(e)
        results["orders"].append(outcome)
    results["origin_clean"] = (
        not git(seed, "status", "--porcelain")
        and git(seed, "rev-parse", "HEAD") == base
    )
    results["live_complete"] = (
        set(s.accepted()) == set(roles)
        and not any(r["kind"] == "blocked" for r in history)
        and all(
            sum(r["sender"] == role and r["kind"] == event for r in history) == 1
            for role in roles
            for event in ("attempt", "candidate", "accepted")
        )
    )
    if results["live_complete"]:
        launch(folder, "verify")
        launch(folder, "export", folder / "result")
        sp.run(
            [sys.executable, "-B", oracle, *roles], cwd=folder / "result", check=True
        )
    results["passed"] = (
        results["live_complete"]
        and results["origin_clean"]
        and all(r["layer_pass"] for r in results["orders"])
        and all(
            r["isolated_pass"]
            and r["files"] == ["ledger.py"]
            and not r["unchanged_data_copied"]
            for r in results["sessions"].values()
        )
    )
    (folder / "score.json").write_text(json.dumps(results, indent=2))
    print(json.dumps(results, indent=2))
    return 0 if results["passed"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("prepare", "score"))
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    sys.exit((prepare if args.command == "prepare" else score)(args.folder.resolve()))
