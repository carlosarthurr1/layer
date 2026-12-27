import errno
import os
import select
import signal
import sqlite3
import subprocess as sp
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from layer.integrate import submit
from layer.recovery import doctor, recover
from layer.store import Refused, Store, clean_env

LAYER = Path(__file__).resolve().parents[1] / "bin/layer"
PAUSE = "print('ready', flush=True); time.sleep(30)"


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR", Path.home()))
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.src = self.root / "seed"
        self.src.mkdir()
        (self.src / "value").write_text("original")
        for args in [
            ["init", "-q"],
            ["add", "."],
            [
                "-c",
                "user.name=Demo",
                "-c",
                "user.email=demo@example.invalid",
                "commit",
                "-qm",
                "fixture",
            ],
        ]:
            sp.run(["git", "-C", self.src, *args], env=clean_env(), check=True)
        self.cmd = [LAYER, "--home", self.root / "state"]
        self.pause = self.root / "pause"
        check = (
            "from pathlib import Path\nimport time\n"
            f"if Path({str(self.pause)!r}).exists(): {PAUSE}\n"
            "assert Path('value').read_text() in ('original', 'saved')"
        )
        self.base = self.cli("init", self.src, "--", sys.executable, "-c", check)
        self.cli("start", "a", "edit")
        self.s = Store(self.root / "state")
        self.addCleanup(self.s.db.close)

    def cli(self, *args, ok=True):
        result = sp.run(
            [*self.cmd, *args], check=False, capture_output=True, text=True, timeout=20
        )
        self.assertEqual(
            result.returncode, 0 if ok else 1, (args, result.stderr, result.stdout)
        )
        return (result.stdout if ok else result.stderr).strip()

    def interrupt(self, *args):
        with sp.Popen(
            [*self.cmd, *args], start_new_session=True, stdout=sp.PIPE, stderr=sp.PIPE
        ) as proc:
            try:
                self.assertTrue(select.select([proc.stdout], [], [], 15)[0])
                self.assertEqual(proc.stdout.readline(), b"ready\n")
                self.assertIn("busy", self.cli("recover", "a", ok=False))
                self.assertIn("busy", self.cli("doctor", ok=False))
                if args[0] == "run":
                    proc.kill()
                    proc.wait(timeout=5)
                    self.assertIn("busy", self.cli("recover", "a", ok=False))
            finally:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.communicate(timeout=10)
            self.assertEqual(proc.returncode, -signal.SIGKILL)

    def assert_head(self, head, value):
        self.assertEqual(self.s.head(), head)
        self.assertEqual(self.cli("preview", "--", "cat", "value"), value)
        self.assertIn(head, self.cli("verify"))
        self.assertEqual((self.src / "value").read_text(), "original")

    def test_kill_during_edit_after_sync(self):
        self.cli("start", "b", "base change")
        self.cli("run", "b", "--", "sh", "-ec", "printf saved > value")
        self.cli("submit", "b")
        safe = self.s.head()
        self.assertNotEqual(safe, self.base)
        self.cli("sync", "a")
        self.interrupt(
            "run",
            "a",
            "--",
            sys.executable,
            "-c",
            "from pathlib import Path; import time; Path('edit').write_text('kept'); "
            + PAUSE,
        )
        self.assertIn("pending", self.cli("doctor", ok=False))
        self.assert_head(safe, "saved")
        self.assertIn("Recovered", self.cli("recover", "a"))
        tip = self.s.session("a")["tip"]
        self.assertIn("kept", self.cli("diff", "a"))
        self.assertIn("Nothing", self.cli("recover", "a"))
        self.assertEqual(self.s.session("a")["tip"], tip)
        self.assertIn(safe, self.cli("doctor"))
        self.assert_head(safe, "saved")
        self.cli("submit", "a")
        self.assertEqual(self.cli("preview", "--", "cat", "edit"), "kept")
        self.assertIn("accepted", self.cli("recover", "a"))

    def test_kill_during_integration_requires_new_checks(self):
        self.cli("run", "a", "--", "sh", "-ec", "printf broken > value")
        self.pause.touch()
        self.interrupt("submit", "a")
        self.pause.unlink()
        self.assertIn("interrupted submission", self.cli("doctor", ok=False))
        self.assertIn("Recovered", self.cli("recover", "a"))
        self.assertIn("Nothing", self.cli("recover", "a"))
        self.assert_head(self.base, "original")
        self.assertIn("failed its checks", self.cli("submit", "a", ok=False))
        self.assertIn(self.base, self.cli("doctor"))
        self.assertIn("broken", self.cli("diff", "a"))
        self.cli("run", "a", "--", "sh", "-ec", "printf saved > value")
        self.cli("submit", "a")
        self.assert_head(self.s.head(), "saved")

    def test_enospc_during_editor_checkpoint_preserves_edits(self):
        editor = Path(self.cli("open", "a"))
        (editor / "value").write_text("saved")
        full = OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        with (
            patch.object(self.s, "commit", side_effect=full),
            self.assertRaisesRegex(Refused, os.strerror(errno.ENOSPC)),
        ):
            recover(self.s, "a")
        self.assertEqual(self.s.session("a")["tip"], self.base)
        self.assertEqual((editor / "value").read_text(), "saved")
        self.assertIn("pending", self.cli("doctor", ok=False))
        self.assert_head(self.base, "original")
        self.cli("recover", "a")
        tip = self.s.session("a")["tip"]
        self.assertNotEqual(tip, self.base)
        self.cli("recover", "a")
        self.assertEqual(self.s.session("a")["tip"], tip)
        self.cli("submit", "a")
        self.assert_head(self.s.head(), "saved")

    def test_sqlite_full_rolls_back_acceptance(self):
        self.cli("run", "a", "--", "sh", "-ec", "printf saved > value")
        db = self.s.db
        pages = db.execute("PRAGMA page_count").fetchone()[0]
        db.execute(f"PRAGMA max_page_count={pages + 2}")
        db.execute("""
            CREATE TEMP TRIGGER fill BEFORE INSERT ON activity WHEN new.kind='accepted'
            BEGIN
                INSERT INTO activity(detail) VALUES(zeroblob(524288));
            END
        """)
        with self.assertRaises(sqlite3.OperationalError) as error:
            submit(self.s, "a")
        self.assertEqual(error.exception.sqlite_errorcode, sqlite3.SQLITE_FULL)
        self.assertEqual(self.s.accepted(), [])
        self.assertEqual(self.s.session("a")["state"], "active")
        self.assert_head(self.base, "original")
        self.cli("recover", "a")
        self.assertIn("saved", self.cli("diff", "a"))
        self.cli("submit", "a")
        self.assert_head(self.s.head(), "saved")
        self.assertEqual(self.s.accepted(), ["a"])

    def test_doctor_refuses_unjournaled_head_and_missing_git_ref(self):
        self.cli("run", "a", "--", "sh", "-ec", "printf saved > value")
        tip = self.s.session("a")["tip"]
        with self.s.db:
            self.s.db.execute("UPDATE project SET head=?", (tip,))
        with self.assertRaisesRegex(Refused, "journal"):
            doctor(self.s)
        with self.s.db:
            self.s.db.execute("UPDATE project SET head=?", (self.base,))
        self.s.git("update-ref", "-d", "refs/layer/" + tip)
        with self.assertRaisesRegex(Refused, "Git"):
            doctor(self.s)
        with self.assertRaises(Refused):
            recover(self.s, "a")
        self.assertEqual(self.s.head(), self.base)

    def test_doctor_checks_sqlite_integrity(self):
        self.s.db.executescript("""
            CREATE TABLE fixture(value INTEGER CHECK(value>0));
            PRAGMA ignore_check_constraints=ON;
            INSERT INTO fixture VALUES(-1);
            PRAGMA ignore_check_constraints=OFF;
        """)
        self.assertIn("SQLite integrity", self.cli("doctor", ok=False))
        self.assertIn("SQLite integrity", self.cli("recover", "a", ok=False))
        self.assertEqual(self.s.head(), self.base)

    def test_doctor_finds_missing_blob_under_intact_commit(self):
        self.cli("run", "a", "--", "sh", "-ec", "printf saved > value")
        tip = self.s.session("a")["tip"]
        blob = self.s.git("rev-parse", tip + ":value")
        obj = self.s.root / "store" / "objects" / blob[:2] / blob[2:]
        obj.rename(self.root / "detached-blob")
        self.assertIn("Git integrity", self.cli("doctor", ok=False))
        self.assertIn("Git integrity", self.cli("recover", "a", ok=False))
        self.assertEqual(self.s.head(), self.base)
        self.assertEqual(self.s.session("a")["tip"], tip)
