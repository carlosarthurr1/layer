import os
import json
import sys
import re
import subprocess as sp
from pathlib import Path
from trial import roles, here

sys.path.insert(0, str(here.parent))
from sharing import clone_id


def extent_id(path):
    if sys.platform == "darwin":
        return clone_id(path)
    report = sp.check_output(
        ["filefrag", "-sve", path], text=True, env={**os.environ, "LC_ALL": "C"}
    )
    rows = [line for line in report.splitlines() if re.match(r"^\s*\d+:", line)]
    assert rows and all("shared" in row for row in rows)
    return tuple(row.split(":")[2] for row in rows)


def measure(folder):
    dep = Path("node_modules/typescript/lib/typescript.js")
    original = folder / "source" / dep
    source = extent_id(original)
    views = [folder / "state/sessions" / role / "editor" / dep for role in roles]
    for view in views:
        assert not original.samefile(view)
        assert extent_id(view) == source
        assert original.read_bytes() == view.read_bytes()
    print(
        json.dumps(
            {
                "verified_file": str(dep),
                "logical_bytes": original.stat().st_size,
                "views_sharing_data": len(views),
                "method": "APFS clone IDs"
                if sys.platform == "darwin"
                else "matching shared FIEMAP extents",
            }
        )
    )


if __name__ == "__main__":
    measure(Path(sys.argv[1]).resolve())
