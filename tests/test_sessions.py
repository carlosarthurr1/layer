import concurrent.futures
import json
import subprocess as sp
import sys
import tempfile
import unittest
from pathlib import Path

LAYER = Path(__file__).resolve().parents[1] / "bin/layer"
sys.path.insert(0, str(LAYER.parents[1] / "benchmark"))
from sharing import shared


class Sessions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / "state"
        self.src = self.root / "seed"
        self.src.mkdir()
        (self.src / "amount.py").write_text("amount = 19\n")
        (self.src / "data.bin").write_bytes(b"abc" * 10000)
        (self.src / "cart.py").write_text("from amount import amount\ntotal = amount\n")
        self.git("init", "-q")
        self.git("add", ".")
        self.git(
            "-c",
            "user.name=Demo",
            "-c",
            "user.email=demo@example.invalid",
            "commit",
            "-qm",
            "fixture",
        )
        self.cli(
            "init",
            self.src,
            "--",
            sys.executable,
            "-c",
            "import cart,os;assert cart.total==19\nif os.path.exists('receipt.py'):\n import receipt;assert receipt.total==cart.total",
        )
        for task in ("a", "b"):
            self.cli("start", task, task)

    def git(self, *args):
        return sp.check_output(["git", "-C", self.src, *args])

    def cli(self, *args, ok=True, data=None):
        proc = sp.run(
            [LAYER, "--home", self.state, *args],
            input=data,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode == 0, ok, (args, proc.stderr, proc.stdout))
        return proc.stdout if ok else proc.stderr

    def head(self):
        return json.loads(self.cli("status"))["head"]

    def shell(self, name, cmd, **kw):
        return self.cli("run", name, "--", "sh", "-ec", cmd, **kw)

    def test_behavioral_conflict_and_recovery(self):
        self.shell("a", "echo 'amount = 1900' > amount.py; echo 'total = 19' > cart.py")
        self.shell("b", "echo 'from amount import amount as total' > receipt.py")
        self.cli("submit", "a")
        safe = self.head()
        self.assertIn("failed its checks", self.cli("submit", "b", ok=False))
        self.assertEqual(self.head(), safe)
        self.cli("preview", "--", "test", "!", "-e", "receipt.py")
        self.shell("b", "echo 'from cart import total' > receipt.py")
        self.cli("submit", "b")
        self.cli("verify")
        self.assertNotEqual(self.head(), safe)
        self.assertEqual(self.git("status", "--porcelain"), b"")
        self.assertFalse((self.src / "receipt.py").exists())

    def test_contradiction_sealed_sessions_and_clone(self):
        for who, value in [("a", "red"), ("b", "yellow")]:
            self.shell(who, f"""echo "label = '{value}'" >> amount.py""")
        self.cli("submit", "a")
        self.cli("submit", "a")
        self.cli("submit", "b", ok=False)
        self.cli("run", "a", "--", "true", ok=False)
        self.cli("start", "c", "fresh")
        self.assertIn("red", self.shell("c", "cat amount.py"))
        self.assertIn("yellow", self.shell("b", "cat amount.py"))
        self.assertTrue(
            shared(self.state / "sessions/c", self.src / "data.bin", "data.bin")
        )

    def test_simultaneous_submit_and_independent_changes(self):
        def work(name):
            self.shell(
                name,
                f"test ! -e other; echo {name} > {name}.txt; echo 'def f_{name}(): return 1' >> cart.py",
            )
            self.cli("submit", name)

        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            list(pool.map(work, ("a", "b")))
        out = self.root / "output"
        self.cli("export", out)
        for task in ("a", "b"):
            self.assertEqual((out / (task + ".txt")).read_text().strip(), task)
            self.assertIn("def f_" + task, (out / "cart.py").read_text())
        self.cli("export", out, ok=False)

    def test_inbox_and_hook(self):
        self.cli("inbox", "b")
        self.shell("b", "cat amount.py")
        self.shell("a", "echo 'discount=2' >> amount.py")
        self.cli("send", "a", "b", "review units")
        notice = json.loads(
            self.cli("hook", "b", data='{"hook_event_name":"PostToolUse"}')
        )["hookSpecificOutput"]
        self.assertIn("amount.py", notice["additionalContext"])
        self.assertIn("review units", notice["additionalContext"])
        self.assertEqual("", self.cli("inbox", "b").strip())

    def test_removal_and_binary(self):
        self.shell(
            "a", "rm data.bin; printf '\\000\\001' > next.bin; ln -s next.bin link"
        )
        self.cli("submit", "a")
        self.cli("start", "later", "late")
        self.shell("later", "test ! -e data.bin && test -L link")
        self.cli("export", self.root / "copy")
        self.assertEqual((self.root / "copy/link").read_bytes(), bytes([0, 1]))
        self.assertTrue((self.src / "data.bin").exists())

    def test_project_boundary_and_dirty_tree(self):
        self.cli("start", "../oops", "nothing", ok=False)
        (self.src / "local.txt").write_text("retain")
        self.cli(
            "--home", self.root / "another", "init", self.src, "--", "true", ok=False
        )
        self.assertEqual((self.src / "local.txt").read_text(), "retain")

    def test_links_and_nested_git(self):
        for path in (self.src, self.state / "base"):
            self.shell("a", f'echo changed > "{path}/cart.py"', ok=False)
            self.assertIn("from amount", (path / "cart.py").read_text())
        self.assertIn(
            "Symlink", self.shell("a", f'ln -s "{self.src}/cart.py" alias', ok=False)
        )
        self.shell("a", "rm alias; echo fixed > item")
        self.cli("submit", "a")
        self.shell(
            "b",
            "git init -q nested; cd nested; touch t; git add t; git -c user.name=Trial -c user.email=trial@example.org commit -qm base",
            ok=False,
        )
        self.cli("submit", "b", ok=False)
        self.assertEqual(self.git("status", "--porcelain"), b"")

    def test_clean_merge_cannot_overwrite_dictionary_key(self):
        self.shell(
            "a", """printf 'd = {\n "k":1,\n "z":2,\n "g":3,\n}\n' > options.py"""
        )
        self.cli("submit", "a")
        self.cli("start", "c", "first key")
        self.cli("start", "d", "last key")
        for name, line, value in [("c", 1, 1), ("d", 4, 2)]:
            self.shell(
                name,
                f"""awk '1; NR=={line} {{print "  \\"new\\":{value},"}}' options.py > next && mv next options.py""",
            )
        self.cli("submit", "c")
        self.assertIn("Duplicate dictionary", self.cli("submit", "d", ok=False))

    def test_editor_recovery_and_inbox_pagination(self):
        self.shell("a", "true")
        (self.state / "sessions/a/index.lock").touch()
        self.shell("a", "echo foo > file")
        self.cli("submit", "a")
        self.cli("inbox", "b")
        for i in range(12):
            self.cli("send", "a", "b", f"notice-{i}.")
        page1 = self.cli("inbox", "b")
        page2 = self.cli("inbox", "b")
        self.assertIn("notice-0.", page1)
        self.assertIn("notice-11.", page2)

    def test_refresh_pins_new_base_and_keeps_private_work(self):
        self.shell("b", "echo prior > private.txt")
        self.shell("a", "echo published > other.txt")
        self.cli("submit", "a")
        self.shell("b", "test ! -e other.txt")
        self.cli("candidate", "b", "--", "test", "-f", "other.txt")
        self.cli("sync", "b")
        self.shell(
            "b",
            "grep prior private.txt; grep published other.txt; echo follow >> private.txt",
        )
        self.assertNotIn("other.txt", self.cli("diff", "b"))
        self.cli("submit", "b")
        self.cli("preview", "--", "grep", "follow", "private.txt")

    def test_multiple_readers_share_accepted_changes(self):
        self.shell("a", "mkdir new; cp data.bin new/history; rm data.bin")
        self.cli("submit", "a")
        for task in ("late1", "late2", "late3"):
            self.cli("start", task, "check availability")

        def read(who):
            self.shell(who, "test -s new/history && test ! -e data.bin")
            revision = self.state / "versions" / self.head()
            self.assertTrue(
                shared(
                    self.state / "sessions" / who,
                    revision / "new/history",
                    "new/history",
                )
            )

        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            list(pool.map(read, ("late1", "late2", "late3")))
        self.shell("late1", "echo private > new/history")
        self.shell("late2", "test $(wc -c <new/history) -eq 30000")

    def test_two_links_must_be_safe_in_combination(self):
        self.shell("a", "mkdir deep; ln -s .. deep/place")
        self.shell("b", "ln -s deep/place/../../file pointer")
        self.cli("submit", "a")
        safe = self.head()
        self.assertIn("Symlink", self.cli("candidate", "b", "--", "true", ok=False))
        self.cli("submit", "b", ok=False)
        self.assertEqual(self.head(), safe)

    def test_duplicate_negative_keys(self):
        self.shell("a", "echo 'routing = {-1: 1, -1: 2}' > mapping.py")
        self.assertIn("Duplicate dictionary", self.cli("submit", "a", ok=False))

    def test_strict_group_tests_each_change_on_original_seed(self):
        self.state = self.root / "strict"
        self.cli(
            "init",
            "--independent",
            self.src,
            "--",
            sys.executable,
            "-c",
            "import cart;assert cart.total==19",
        )
        self.cli("start", "a", "add new name")
        self.cli("start", "b", "use that name")
        self.shell("a", "echo 'alternate = 19' >> amount.py")
        self.cli("submit", "a")
        self.cli("sync", "b")
        self.shell("b", "echo 'from amount import alternate as total' > cart.py")
        self.assertIn("Independent check failed", self.cli("submit", "b", ok=False))
        self.shell("b", "echo 'from amount import amount as total' > cart.py")
        self.cli("submit", "b")
        self.cli("verify")

    def test_activity_before_command_finishes(self):
        import time

        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            task = pool.submit(self.shell, "a", "echo 1 >> cart.py; sleep 3")
            for _ in range(25):
                events = [json.loads(line) for line in self.cli("events").splitlines()]
                if any(
                    e["kind"] == "editing" and "cart.py" in e["detail"]["files"]
                    for e in events
                ):
                    break
                time.sleep(0.05)
            else:
                self.fail("No live edit reported")
            self.assertFalse(task.done())
            task.result()

    def test_case_only_rename(self):
        self.shell("a", "mv data.bin Data.bin")
        self.cli("submit", "a")
        self.cli("export", self.root / "result")
        names = {p.name for p in (self.root / "result").iterdir()}
        self.assertIn("Data.bin", names)
        self.assertNotIn("data.bin", names)

    def test_command_path_precedence(self):
        import os
        from unittest.mock import patch

        tool = self.root / "node"
        tool.write_text("#!/bin/sh\necho project-runtime\n")
        tool.chmod(0o755)
        with patch.dict(os.environ, PATH=str(self.root) + ":" + os.environ["PATH"]):
            self.assertEqual(self.shell("a", "node -v").strip(), "project-runtime")

    def test_mac_sync_refuses_case_collision_before_advancing(self):
        if sys.platform != "darwin":
            from layer.apple import validate_names
            from layer.store import Refused

            with self.assertRaises(Refused):
                validate_names(["Docs/one.txt", "docs/two.txt"])
            return
        self.shell("a", "echo a > Help.md")
        self.shell("b", "echo b > help.md")
        self.cli("submit", "a")
        before = self.cli("status")
        self.assertIn("Ambiguous", self.cli("sync", "b", ok=False))
        self.assertEqual(self.cli("status"), before)
        self.shell("b", "mv help.md second.md")
        self.cli("submit", "b")
        self.cli("verify")
