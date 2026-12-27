import concurrent.futures
import shlex
import subprocess as sp
import sys
import tempfile
import time
import unittest
from pathlib import Path

from layer.delivery import branch, pr
from layer.store import Refused, Store, clean_env, init, lock

LAYER = Path(__file__).resolve().parents[1] / "bin/layer"


class Delivery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.state = self.root / "state"
        self.src = self.root / "source repo"
        self.src.mkdir()
        self.git("init", "-q", "-b", "main")
        (self.src / "before").write_text("old\n")
        self.git("add", "before")
        self.commit("base")
        self.check = self.root / "check.py"
        self.check.write_text(
            "from pathlib import Path\n"
            "assert not Path('before').exists()\n"
            "assert Path('after').read_bytes() == bytes([0, 1])\n"
        )
        self.base = init(self.state, self.src, [sys.executable, str(self.check)])
        self.s = Store(self.state)
        self.addCleanup(self.s.db.close)

    def git(self, *args):
        return sp.check_output(["git", "-C", self.src, *args], env=clean_env())

    def commit(self, message):
        self.git(
            "-c",
            "user.name=Demo",
            "-c",
            "user.email=demo@example.invalid",
            "commit",
            "-qm",
            message,
            "--allow-empty",
        )

    def cli(self, *args):
        sp.run(
            [LAYER, "--home", self.state, *args],
            check=True,
            capture_output=True,
            timeout=30,
        )

    def accept(self):
        self.cli("start", "a", "change files")
        self.cli(
            "run",
            "a",
            "--",
            "sh",
            "-ec",
            r"""rm before; printf '\000\001' > after; ln -s after link""",
        )
        self.cli("submit", "a")

    def index(self):
        return (self.src / ".git/index").read_bytes()

    def test_branch_retry_history_and_review(self):
        self.accept()
        index = self.index()
        name = "review/files"
        message = "Replace old file\n\nPreserve the binary."
        oid = branch(self.s, name, message)
        self.assertEqual(branch(self.s, name, message), oid)
        with self.assertRaises(Refused):
            branch(self.s, name, "Another message")
        self.assertEqual(self.git("rev-parse", name).decode().strip(), oid)
        self.assertEqual(self.git("rev-parse", "HEAD").decode().strip(), self.base)
        self.assertEqual(self.git("symbolic-ref", "HEAD"), b"refs/heads/main\n")
        self.assertEqual(
            self.git("show", "-s", "--format=%P", oid).decode().strip(), self.base
        )
        self.assertEqual(
            self.git("show", "-s", "--format=%B", oid).decode().strip(), message
        )
        self.assertEqual(
            self.git("rev-parse", oid + "^{tree}"),
            self.s.raw("rev-parse", self.s.head() + "^{tree}"),
        )
        self.assertEqual(self.git("show", name + ":after"), b"\0\1")
        self.assertEqual(self.git("show", name + ":link"), b"after")
        self.assertEqual((self.src / "before").read_text(), "old\n")
        self.assertFalse((self.src / "after").exists())
        plan = pr(self.s, name)
        for word in (
            name,
            self.base,
            oid,
            "Replace old file",
            "before",
            "after",
            "link",
            "## Verification",
        ):
            self.assertIn(word, plan)
        review = next(
            line for line in plan.splitlines() if line.startswith("git diff ")
        )
        patch = sp.check_output(shlex.split(review), cwd=self.src, env=clean_env())
        self.assertIn(b"GIT binary patch", patch)
        copy = self.root / "copy"
        self.git("clone", "-q", "--local", self.src, copy)
        sp.run(
            ["git", "-C", copy, "apply", "--index", "-"],
            input=patch,
            check=True,
            env=clean_env(),
        )
        self.assertEqual(
            self.git("-C", copy, "write-tree"), self.git("rev-parse", oid + "^{tree}")
        )
        self.assertEqual(self.index(), index)
        self.git("fsck", "--no-dangling")

    def test_invalid_names_and_empty_delivery(self):
        with self.assertRaises(Refused):
            branch(self.s, "empty", "no changes")
        self.accept()
        for name in (
            "",
            "bad..ref",
            "refs/heads/x",
            "a\ncreate refs/heads/x",
            "@{-1}",
            "-dash",
            "HEAD",
            "a b",
        ):
            with self.subTest(name=name), self.assertRaises(Refused):
                branch(self.s, name, "message")
        with self.assertRaises(Refused):
            branch(self.s, "review", "  ")
        self.assertEqual(self.git("branch", "--format=%(refname:short)"), b"main\n")

    def test_changed_source_and_index_are_preserved(self):
        self.accept()
        for staged in (False, True):
            (self.src / "before").write_text("mine\n")
            if staged:
                self.git("add", "before")
            index = self.index()
            with self.assertRaises(Refused):
                branch(self.s, "review", "message")
            self.assertEqual(self.index(), index)
            self.assertEqual((self.src / "before").read_text(), "mine\n")
        self.commit("source moved")
        with self.assertRaises(Refused):
            branch(self.s, "review", "message")
        self.assertEqual(self.git("branch", "--list", "review"), b"")

    def test_checks_run_again_before_publication(self):
        self.accept()
        self.check.write_text("raise SystemExit(1)\n")
        with self.assertRaises(Refused):
            branch(self.s, "review", "message")
        self.assertEqual(self.git("branch", "--list", "review"), b"")
        with self.assertRaises(Refused):
            pr(self.s, "review")

    def test_blocked_session_stays_private(self):
        self.accept()
        self.cli("start", "blocked", "change files")
        self.cli("run", "blocked", "--", "sh", "-ec", "touch before private")
        with self.assertRaises(sp.CalledProcessError):
            self.cli("submit", "blocked")
        self.assertEqual(self.s.session("blocked")["state"], "blocked")
        oid = branch(self.s, "review", "message")
        self.assertEqual(self.git("ls-tree", "--name-only", oid), b"after\nlink\n")
        self.assertNotIn("private", pr(self.s, "review"))

    def test_other_refs_and_unborn_worktree_are_protected(self):
        self.accept()
        self.git("branch", "taken")
        self.git("symbolic-ref", "refs/heads/alias", "refs/heads/missing")
        self.git("worktree", "add", "-q", "--detach", self.root / "linked")
        self.git("-C", self.root / "linked", "switch", "-q", "--orphan", "unborn")
        for name in ("taken", "main", "alias", "unborn"):
            with self.subTest(name=name), self.assertRaises(Refused):
                branch(self.s, name, "message")
        self.assertEqual(self.git("rev-parse", "taken").decode().strip(), self.base)
        self.assertEqual(
            self.git("symbolic-ref", "refs/heads/alias"), b"refs/heads/missing\n"
        )
        self.assertEqual(self.git("branch", "--list", "unborn", "missing"), b"")
        with self.assertRaises(Refused):
            pr(self.s, "taken")

    def test_ref_replaced_or_new_head_is_not_the_verified_delivery(self):
        self.accept()
        oid = branch(self.s, "review", "message")
        self.git("update-ref", "refs/heads/review", self.base, oid)
        with self.assertRaises(Refused):
            pr(self.s, "review")
        with self.assertRaises(Refused):
            branch(self.s, "review", "message")
        self.git("update-ref", "refs/heads/review", oid, self.base)
        self.cli("start", "b", "change another file")
        self.cli("run", "b", "--", "touch", "more")
        self.cli("submit", "b")
        with self.assertRaises(Refused):
            pr(self.s, "review")
        with self.assertRaises(Refused):
            branch(self.s, "review", "message")
        self.assertEqual(self.git("rev-parse", "review").decode().strip(), oid)

    def test_competing_branch_during_checks(self):
        self.accept()
        waiting = self.root / "waiting"
        self.check.write_text(
            "from pathlib import Path\nimport time\n"
            f"path = Path({str(waiting)!r})\n"
            "path.touch()\n"
            "for _ in range(500):\n"
            "    if not path.exists(): break\n"
            "    time.sleep(0.02)\n"
            "else: raise SystemExit(1)\n"
        )

        def publish():
            s = Store(self.state)
            try:
                return branch(s, "race", "message")
            finally:
                s.db.close()

        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            result = pool.submit(publish)
            try:
                for _ in range(500):
                    if waiting.exists() or result.done():
                        break
                    time.sleep(0.02)
                self.assertTrue(waiting.exists())
                with (
                    self.assertRaises(Refused),
                    lock(self.state / "integration.lock", wait=False),
                ):
                    pass
                self.git("branch", "race")
            finally:
                waiting.unlink(missing_ok=True)
            with self.assertRaises(Refused):
                result.result(timeout=15)
        self.assertEqual(self.git("rev-parse", "race").decode().strip(), self.base)
