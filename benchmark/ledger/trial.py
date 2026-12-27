import sys
import json
import shutil
import hashlib
from pathlib import Path

here = Path(__file__).resolve().parent
repo = here.parents[1]
sys.path.insert(0, str(repo))
from layer import store

roles = (
    "credit debit reserve release capture transfer escrow payout reward charge".split()
)


def git(seed, *args):
    return (
        store.call(["git", "-C", seed, *args], env=store.clean_env()).decode().strip()
    )


def cli(folder, *args):
    return (
        store.call([repo / "bin/layer", "--home", folder / "state", *args])
        .decode()
        .strip()
    )


def prepare(folder):
    folder.mkdir(parents=True)
    seed = folder / "source"
    shutil.copytree(here / "seed", seed)
    (seed / ".gitignore").write_text("node_modules/\ndist/\n.cache/\n")
    (seed / "package.json").write_text(
        '{"private":true,"dependencies":{"typescript":"5.9.3","units":"file:units"}}\n'
    )
    units = seed / "units"
    units.mkdir()
    (units / "index.js").write_text(
        "exports.positive=n=>Number.isSafeInteger(n)&&n>0;\n"
    )
    (units / "index.d.ts").write_text(
        "export declare function positive(value:number):boolean;\n"
    )
    (units / "package.json").write_text('{"name":"units","version":"1.0.0"}\n')
    git(seed, "init", "-q", "-b", "main")
    git(seed, "add", ".")
    env = store.clean_env()
    env.update(
        GIT_AUTHOR_DATE="2026-01-01T00:00:00Z",
        GIT_COMMITTER_DATE="2026-01-01T00:00:00Z",
    )
    store.call(
        [
            "git",
            "-C",
            seed,
            "-c",
            "user.name=Trial",
            "-c",
            "user.email=trial@example.org",
            "commit",
            "-qm",
            "fixture",
        ],
        env=env,
    )
    shutil.copytree(units, seed / "node_modules/units")
    shutil.copytree(repo / "node_modules/typescript", seed / "node_modules/typescript")
    base = cli(folder, "init", "--independent", seed, "--", "node", here / "check.cjs")
    cli(folder, "cache", "deps", "node_modules")
    cli(folder, "verify")
    for role in roles:
        cli(folder, "start", role, role)
        print(role, cli(folder, "open", role), flush=True)
    print("base", base)
    (folder / "frozen.json").write_text(
        json.dumps(
            {
                "base": base,
                "checker": hashlib.sha256(
                    (here / "check.cjs").read_bytes()
                ).hexdigest(),
            }
        )
    )


if __name__ == "__main__":
    prepare(Path(sys.argv[1]).resolve())
