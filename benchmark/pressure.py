import concurrent.futures
import json
import os
import sys
import tempfile
from pathlib import Path

from trial import git, launch, store
from sharing import shared


def exercise(folder, count):
    seed = folder / "source"
    seed.mkdir()
    git(seed, "init", "-q", "-b", "main")
    (seed / "routing.py").write_text("routes = {}\n")
    (seed / "untouched.bin").write_bytes(os.urandom(8 * 1024 * 1024))
    git(seed, "add", ".")
    git(
        seed,
        "-c",
        "user.name=Trial",
        "-c",
        "user.email=trial@example.org",
        "commit",
        "-qm",
        "fixture",
    )
    check = """import routing,json,os
names=json.loads(os.environ["LAYER_MEMBERS"])
assert set(routing.routes)==set(names)
for name in names:
    assert routing.routes[name]()==name
"""
    launch(folder, "init", seed, "--", sys.executable, "-B", "-c", check)
    names = [f"agent{i:02}" for i in range(count)]
    for name in names:
        launch(folder, "start", name, "independent endpoint")

    def write(name):
        script = f"def f_{name}(): return {name!r}\n\nroutes = {{{name!r}: f_{name}}}\n"
        launch(
            folder,
            "run",
            name,
            "--",
            sys.executable,
            "-B",
            "-c",
            f"from pathlib import Path; Path('routing.py').write_text({script!r})",
        )

    def submit(name):
        launch(folder, "submit", name)

    def read(name):
        launch(
            folder,
            "run",
            name,
            "--",
            sys.executable,
            "-B",
            "-c",
            f"import routing;assert len(routing.routes)=={count}",
        )

    with concurrent.futures.ThreadPoolExecutor(count) as pool:
        list(pool.map(write, names))
        list(pool.map(submit, names))
        launch(folder, "verify")
        late = ["late" + n for n in names]
        for name in late:
            launch(folder, "start", name, "late reader")
        list(pool.map(read, late))
    sessions = folder / "state/sessions"
    state = store.Store(folder / "state")
    for n in names + late:
        row = state.session(n)
        changes = state.changes(row["base"], row["tip"])
        assert changes == (["routing.py"] if n in names else [])
        assert shared(sessions / n, seed / "untouched.bin", "untouched.bin")
        if sys.platform == "darwin" and n in late:
            assert shared(
                sessions / n,
                state.root / "versions" / state.head() / "routing.py",
                "routing.py",
            )
        if sys.platform != "darwin":
            assert [
                p.name for p in (sessions / n / "upper").rglob("*") if p.is_file()
            ] == changes
    assert not git(seed, "status", "--porcelain")
    print(
        json.dumps(
            {
                "parallel_writers": count,
                "accepted_routes": count,
                "late_readers": count,
                "late_changes": 0,
                "storage_check": "APFS clone IDs"
                if sys.platform == "darwin"
                else "OverlayFS upper files",
                "original_clean": True,
                "private_payload_copies": 0,
            }
        )
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        exercise(Path(d), 12)
