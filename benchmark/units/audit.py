"""Recheck the recorded submissions against the original retail fixture."""

import json
import os
import shutil
import subprocess as sp
import sys
import tempfile
from pathlib import Path

here = Path(__file__).resolve().parent
proof = here.parents[1] / "evidence" / "retail"


def evaluate(name, patches, members):
    with tempfile.TemporaryDirectory() as temp:
        dest = Path(temp) / "project"
        shutil.copytree(here / "seed", dest)
        for patch, pattern in patches:
            sp.run(
                ["git", "apply", "--include=" + pattern, proof / (patch + ".patch")],
                cwd=dest,
                env={
                    **os.environ,
                    "GIT_CEILING_DIRECTORIES": str(dest.parent.resolve()),
                },
                check=True,
            )
        result = sp.run(
            [sys.executable, "-B", here / "check.py"],
            cwd=dest,
            env={**os.environ, "LAYER_MEMBERS": json.dumps(members)},
            text=True,
            capture_output=True,
        )
        return {
            "case": name,
            "passed": result.returncode == 0,
            "output": (result.stderr + result.stdout).strip(),
        }


if __name__ == "__main__":
    storage = [("storage", "*")]
    before = [("before-sync", "receipt.py")]
    final = [("receipts", "receipt.py")]
    both = ["storage", "receipts"]
    cases = [
        evaluate("storage", storage, ["storage"]),
        evaluate("receipt draft before sync", before, ["receipts"]),
        evaluate("draft plus migration", storage + before, both),
        evaluate("final receipt on original base", final, ["receipts"]),
        evaluate("final receipt plus migration", storage + final, both),
    ]
    print(
        json.dumps(
            {
                "cases": cases,
                "independence_passed": cases[0]["passed"] and cases[3]["passed"],
                "integrated_passed": cases[4]["passed"],
            },
            indent=2,
        )
    )
    if [c["passed"] for c in cases] != [True, True, False, False, True]:
        sys.exit("Archived outcomes differ from the documented audit")
