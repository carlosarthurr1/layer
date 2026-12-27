"""Reproduce the scripted TypeScript registry pressure test from the release root."""

import concurrent.futures
import json
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / "benchmark"))
from trial import git, launch, store


def source(name=None):
    entry = f"{name}: (n: number) => number;" if name else ""
    route = name or ""
    body = (
        f"export function {name}(n: number) {{return n + {int(name[1:])};}}\n"
        if name
        else ""
    )
    return f"export interface Routes {{ {entry} }}\nexport const routes: Routes = {{ {route} }};\n{body}"


def exercise(folder):
    seed = folder / "source"
    seed.mkdir()
    git(seed, "init", "-q")
    (seed / "routes.ts").write_text(source())
    git(seed, "add", ".")
    git(
        seed,
        "-c",
        "user.name=Trial",
        "-c",
        "user.email=trial@example.org",
        "commit",
        "-qm",
        "seed",
    )
    oracle = """
const assert = require("node:assert/strict");
const {routes} = require("./routes.ts");
const members = JSON.parse(process.env.LAYER_MEMBERS);
assert.deepEqual(Object.keys(routes).sort(), members.sort());
for (const name of members)
  for (let n=-32; n<=32; n++)
    assert.equal(routes[name](n), n + Number(name.slice(1)));
"""
    launch(folder, "init", seed, "--", "node", "-e", oracle)
    names = [f"r{i:02}" for i in range(12)]
    for name in names:
        launch(folder, "start", name, "add a typed route")

    def write(name):
        launch(
            folder,
            "run",
            name,
            "--",
            sys.executable,
            "-c",
            "from pathlib import Path; Path('routes.ts').write_text("
            + repr(source(name))
            + ")",
        )

    with concurrent.futures.ThreadPoolExecutor(len(names)) as pool:
        list(pool.map(write, names))
        list(pool.map(lambda name: launch(folder, "submit", name), names))
    launch(folder, "verify")
    launch(
        folder,
        "preview",
        "--",
        "node",
        root / "node_modules/typescript/bin/tsc",
        "--strict",
        "--noEmit",
        "--skipLibCheck",
        "--target",
        "es2022",
        "routes.ts",
    )
    db = store.Store(folder / "state")
    history = [json.loads(line) for line in launch(folder, "events").splitlines()]
    resolved = sum(
        e["kind"] == "candidate" and e["detail"]["structural"] == ["routes.ts"]
        for e in history
    )
    assert resolved == 11 and sorted(db.accepted()) == names
    assert not git(seed, "status", "--porcelain")
    print(
        json.dumps(
            {
                "scripted_writers": len(names),
                "structural_merges": resolved,
                "final_behavior_checks": 65 * len(names),
                "strict_types": True,
                "original_clean": True,
            }
        )
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        exercise(Path(d))
