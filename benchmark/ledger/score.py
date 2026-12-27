import concurrent.futures
import hashlib
import itertools
import json
import subprocess as sp
import sys
from pathlib import Path
from trial import cli, git, here, repo, roles, store


def score(folder, replay):
    frozen = json.loads((folder / "frozen.json").read_text())
    assert (
        frozen["checker"]
        == hashlib.sha256((here / "check.cjs").read_bytes()).hexdigest()
    )
    s = store.Store(folder / "state")
    results = {}
    tips = []
    for role in roles:
        view = s.workspace(role) / "editor"
        assert git(view, "rev-parse", "HEAD") == frozen["base"]
        draft = (repo / "evidence/ledger/submissions" / (role + ".ts")).read_bytes()
        if replay:
            assert not git(view, "status", "--porcelain")
            (view / "features.ts").write_bytes(draft)
        assert draft == (view / "features.ts").read_bytes()
        assert git(view, "status", "--porcelain") == "M features.ts"
        cli(folder, "checkpoint", role)
        row = s.session(role)
        assert s.changes(row["base"], row["tip"]) == ["features.ts"]
        tips.append(row["tip"])

    def send(role):
        try:
            return role, cli(folder, "submit", role)
        except store.Refused as exc:
            return role, str(exc)

    with concurrent.futures.ThreadPoolExecutor(10) as pool:
        for name, value in pool.map(send, roles):
            results[name] = value
            print(name, value, flush=True)
    conflicts = 0
    for a, b in itertools.combinations(tips, 2):
        result = sp.run(
            ["git", "merge-tree", "--write-tree", a, b],
            cwd=s.root / "store",
            capture_output=True,
            env=store.clean_env(),
            check=False,
        )
        assert result.returncode in (0, 1)
        conflicts += result.returncode
    source = folder / "source"
    events = [json.loads(line) for line in cli(folder, "events").splitlines()]
    stats = {
        kind: sum(e["kind"] == kind for e in events)
        for kind in ("attempt", "accepted", "blocked")
    }
    stats["structural"] = sum(
        e["kind"] == "candidate" and e["detail"]["structural"] == ["features.ts"]
        for e in events
    )
    stats["git_pair_conflicts"] = conflicts
    stats["accepted_order"] = s.accepted()
    stats["verification"] = cli(folder, "verify").splitlines()[0]
    stats["doctor"] = cli(folder, "doctor")
    if len(s.accepted()) == len(roles):
        title = "Implement tenant ledger operations"
        oid = cli(folder, "branch", "trial/ledger", "-m", title).splitlines()[-1]
        assert git(source, "rev-parse", "trial/ledger^{tree}") == s.git(
            "rev-parse", s.head() + "^{tree}"
        )
        assert git(source, "rev-parse", "trial/ledger^") == frozen["base"]
        assert oid in cli(folder, "pr", "trial/ledger")
        stats["branch_verified"] = True
    assert git(source, "rev-parse", "HEAD") == frozen["base"] and not git(
        source, "status", "--porcelain"
    )
    stats["original_clean"] = True
    (folder / "score.json").write_text(json.dumps(stats, indent=2) + "\n")
    print(stats)
    return 0 if stats["attempt"] == stats["accepted"] == 10 else 1


if __name__ == "__main__":
    sys.exit(score(Path(sys.argv[1]).resolve(), sys.argv[2:] == ["--replay"]))
