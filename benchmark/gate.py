import json
import os
import subprocess as sp
import sys
from pathlib import Path

members = json.loads(os.environ["LAYER_MEMBERS"])
sp.run([sys.executable, "-B", "-m", "unittest", "-q"], check=True)
sp.run(
    [
        sys.executable,
        "-B",
        Path(__file__).with_name("warehouse") / "check.py",
        *members,
    ],
    check=True,
)
