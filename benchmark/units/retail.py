import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent))
from trial import fingerprints, git, launch, store

roles = ["storage", "receipts"]


def prepare(folder, independent=True):
    folder.mkdir(parents=True)
    seed = folder / "source"
    shutil.copytree(here / "seed", seed, ignore=shutil.ignore_patterns("__pycache__"))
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
        "Retail",
    )
    base = (
        launch(
            folder,
            "init",
            *(["--independent"] if independent else []),
            seed,
            "--",
            sys.executable,
            "-B",
            here / "check.py",
        )
        .decode()
        .strip()
    )
    print(launch(folder, "verify").decode())
    for name in roles:
        launch(folder, "start", name, "Retail " + name)
    (folder / "frozen.json").write_text(
        json.dumps(dict(base=base, files=fingerprints()), indent=2)
    )
    print("Frozen", base)


def score(folder):
    frozen = json.loads((folder / "frozen.json").read_text())
    assert frozen["files"] == fingerprints()
    s = store.Store(folder / "state")
    history = [json.loads(line) for line in launch(folder, "events").splitlines()]
    (folder / "events.jsonl").write_text("".join(json.dumps(r) + "\n" for r in history))
    first = {}
    result = {
        "attempts": {},
        "base": frozen["base"],
        "isolated": {},
        "final_isolated": {},
        "accepted": s.accepted(),
    }

    def check(tree, members, filename):
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            path = Path(temp)
            out = path / "out"
            out.mkdir()
            s.git("read-tree", tree, index=path / "index")
            s.git(
                "checkout-index",
                "-a",
                "--prefix=" + str(out) + "/",
                index=path / "index",
                view=out,
            )
            run = sp.run(
                [sys.executable, "-B", here / "check.py"],
                cwd=out,
                capture_output=True,
                env={**os.environ, "LAYER_MEMBERS": json.dumps(members)},
            )
            (folder / filename).write_bytes(run.stdout + run.stderr)
            return run.returncode == 0

    for role in roles:
        attempts = [
            r["detail"]["tip"]
            for r in history
            if r["sender"] == role and r["kind"] == "attempt"
        ]
        result["attempts"][role] = attempts
        attempted = [
            r for r in history if r["sender"] == role and r["kind"] == "attempt"
        ]
        for pos, attempt in enumerate(attempted):
            key = "isolated" if pos == 0 else "final_isolated"
            prefix = role if pos == 0 else f"{role}-{pos + 1}"
            parent = frozen["base"]
            for row in history:
                if row["id"] >= attempt["id"]:
                    break
                if row["sender"] == role and row["kind"] == "sync":
                    parent = row["detail"]["base"]
            patch = s.raw("diff", "--binary", parent, attempts[pos])
            (folder / (prefix + ".patch")).write_bytes(patch)
            with tempfile.TemporaryDirectory(dir=folder) as temp:
                index = Path(temp) / "index"
                s.git("read-tree", frozen["base"], index=index)
                try:
                    s.git("apply", "--cached", "-", index=index, data=patch)
                except store.Refused:
                    result[key][role] = False
                    continue
                tree = s.git("write-tree", index=index)
                if pos == 0:
                    first[role] = s.commit(tree, frozen["base"], "Independent " + role)
                result[key][role] = check(tree, [role], prefix + ".log")
                if pos == len(attempted) - 1:
                    result["final_isolated"][role] = result[key][role]
    if len(first) == 2:
        merged = s.raw("merge-tree", "--write-tree", *first.values(), codes=(0, 1))
        (folder / "git.log").write_bytes(merged)
        result["git_clean"] = len(merged.splitlines()) == 1
        if result["git_clean"]:
            result["git_correct"] = check(
                merged.splitlines()[0].decode(), roles, "combined.log"
            )
    accepted = []
    valid = []
    for r in history:
        if r["kind"] == "accepted":
            accepted.append(r["sender"])
            valid.append(
                check(r["detail"]["head"], accepted, f"head-{len(accepted)}.log")
            )
    result["verified_history"] = valid
    result["blocked"] = sum(r["kind"] == "blocked" for r in history)
    result["clean"] = (
        not git(folder / "source", "status", "--porcelain")
        and git(folder / "source", "rev-parse", "HEAD") == frozen["base"]
    )
    result["passed"] = (
        set(accepted) == set(roles)
        and all(valid)
        and all(result["final_isolated"].get(role, False) for role in roles)
        and result["clean"]
        and all(0 < len(a) <= 3 for a in result["attempts"].values())
    )
    launch(folder, "export", folder / "result")
    (folder / "score.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(
        {"prepare": prepare, "original": lambda d: prepare(d, False), "score": score}[
            sys.argv[1]
        ](Path(sys.argv[2]).resolve())
    )
