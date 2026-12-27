import json
import os
import subprocess as sp
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from layer.integrate import submit
from layer.resolver import propose, regions
from layer.store import Refused, Store

LAYER = Path(__file__).resolve().parents[1] / "bin/layer"


class Resolution(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / "state"
        self.src = self.root / "source"
        self.src.mkdir()
        (self.src / "price.py").write_text("price = 100\n")
        self.padding = "".join(f"line{i} = {i}\n" for i in range(10))
        (self.src / "fees.py").write_text(f"price = 100\n{self.padding}fee = 100\n")
        (self.src / "options.py").write_text("options = ['base']\n")
        (self.src / "price.ts").write_text("export const price = 100;\n")
        self.git("init", "-q")
        self.git("add", ".")
        self.git(
            "-c",
            "user.name=Demo",
            "-c",
            "user.email=demo@example.org",
            "commit",
            "-qm",
            "base",
        )
        self.cli(
            "init",
            self.src,
            "--",
            sys.executable,
            "-c",
            "from price import price; assert 0 < price < 300",
        )
        self.store = Store(self.state)
        self.addCleanup(self.store.db.close)
        self.views = {}
        for task in ("tax", "double"):
            self.cli("start", task, task)
            self.views[task] = Path(self.cli("open", task).strip())
        self.check = self.root / "verify"
        self.write_check('grep -qx "price = 220" price.py')

    def git(self, *args):
        return sp.check_output(["git", "-C", self.src, *args])

    def cli(self, *args):
        return sp.check_output(
            [LAYER, "--home", self.state, *args], text=True, timeout=30
        )

    def write_check(self, script):
        self.check.write_text("#!/bin/sh\nset -eu\n" + script + "\n")
        self.check.chmod(0o700)

    def conflict(self, path="price.py"):
        for task, number in (("tax", "110"), ("double", "200")):
            file = self.views[task] / path
            file.write_text(file.read_text().replace("100", number))
        self.cli("submit", "tax")
        return self.store.head()

    def events(self, kind):
        events = map(json.loads, self.cli("events").splitlines())
        return [e["detail"] for e in events if e["kind"] == kind]

    def test_git_does_not_consult_ai(self):
        for task, view in self.views.items():
            (view / task).write_text(task)
            with patch("layer.resolver.propose") as model:
                submit(self.store, task, self.check)
                model.assert_not_called()
        self.assertEqual([e["level"] for e in self.events("candidate")], ["git", "git"])

    def test_cli_retry_checks_both_sides_and_keeps_private_views(self):
        head = self.conflict()
        with patch("layer.resolver.propose") as model:
            with self.assertRaisesRegex(Refused, "Conflicting Python"):
                submit(self.store, "double")
            model.assert_not_called()
        self.assertEqual(self.store.head(), head)
        fake = self.root / "codex"
        fake.write_text(
            "#!/usr/bin/env python3\n"
            "import json, sys, pathlib\n"
            "assert '--ephemeral' in sys.argv and 'read-only' in sys.argv\n"
            "assert not pathlib.Path('price.py').exists()\n"
            "assert 'price = 110' in sys.stdin.read()\n"
            "out = pathlib.Path(sys.argv[sys.argv.index('-o') + 1])\n"
            "out.write_text(json.dumps({'replacements':['price = 220\\n']}))\n"
        )
        fake.chmod(0o700)
        with patch.dict(
            os.environ, PATH=str(self.root) + os.pathsep + os.environ["PATH"]
        ):
            self.cli("submit", "double", "--ai-with-check", self.check)
        self.assertEqual(self.cli("preview", "--", "cat", "price.py"), "price = 220\n")
        self.assertEqual(self.events("candidate")[-1]["ai"], ["price.py"])
        self.assertEqual(
            self.events("ai-verified"), [{"oid": self.store.head(), "controls": 2}]
        )
        self.assertEqual(
            (self.views["double"] / "price.py").read_text(), "price = 200\n"
        )
        self.assertEqual(self.git("status", "--porcelain"), b"")

    def test_wrong_unverified_or_broken_replies_leave_head_untouched(self):
        head = self.conflict()
        for answer, reason in [
            ([], "declined"),
            (["price = 110\n"], "one-sided"),
            (["price = \n"], "Invalid Python"),
            (["price = 900\n"], "failed its checks"),
            (["price = 210\n"], "Independent AI check failed"),
            (["<<<<<<< x\n"], "Invalid"),
            (["price = 220\n", "extra"], "every region"),
            (["price = 220\nprice = {'x':1, 'x':2}\n"], "Duplicate"),
        ]:
            with (
                self.subTest(answer=answer),
                patch("layer.resolver.propose", return_value=answer),
            ):
                with self.assertRaisesRegex(Refused, reason):
                    submit(self.store, "double", self.check)
                self.assertEqual(self.store.head(), head)
                self.assertEqual(self.store.session("double")["state"], "blocked")
        self.assertEqual(self.events("ai-verified"), [])

    def test_weak_checker_or_write_outside_candidate_blocked(self):
        head = self.conflict()
        outside = self.root / "untouched"
        for script, reason in [
            ("true", "one-sided result"),
            ("grep -qE '110|220' price.py", "one-sided result"),
            ("grep -qE '200|220' price.py", "one-sided result"),
            (f"echo changed > '{outside}'", "Independent AI check failed"),
        ]:
            self.write_check(script)
            with (
                self.subTest(script=script),
                patch("layer.resolver.propose", return_value=["price = 220\n"]),
            ):
                with self.assertRaisesRegex(Refused, reason):
                    submit(self.store, "double", self.check)
                self.assertEqual(self.store.head(), head)
                self.assertFalse(outside.exists())

        self.write_check("echo changed > price.py")
        with patch("layer.resolver.propose", return_value=["price = 220\n"]):
            with self.assertRaises(Refused):
                submit(self.store, "double", self.check)
        self.assertEqual(self.events("candidate")[-1]["ai"], ["price.py"])
        self.assertEqual(self.events("ai-verified"), [])
        self.assertEqual(self.store.session("double")["state"], "blocked")
        self.assertEqual(self.store.head(), head)
        self.assertEqual(self.cli("preview", "--", "cat", "price.py"), "price = 110\n")
        self.assertEqual(
            (self.views["double"] / "price.py").read_text(), "price = 200\n"
        )

    def test_mixed_submission_sends_only_unresolved_regions(self):
        for task, view in self.views.items():
            (view / "options.py").write_text(f"options = ['base', '{task}']\n")
            (view / (task + ".txt")).write_text("unrelated")
        self.conflict()
        with patch("layer.resolver.propose", return_value=["price = 220\n"]) as model:
            submit(self.store, "double", self.check)
        requests = model.call_args.args[1]
        self.assertEqual([r["path"] for r in requests], ["price.py"])
        self.assertEqual(self.events("candidate")[-1]["structural"], ["options.py"])
        self.assertEqual(
            self.cli(
                "preview",
                "--",
                sys.executable,
                "-c",
                "import options; print(sorted(options.options))",
            ),
            "['base', 'double', 'tax']\n",
        )
        self.assertEqual(
            self.cli("preview", "--", "cat", "tax.txt", "double.txt"),
            "unrelatedunrelated",
        )

    def test_each_region_needs_independent_coverage(self):
        self.write_check('grep -qx "price = 220" fees.py')
        for task, number in (("tax", "110"), ("double", "200")):
            (self.views[task] / "fees.py").write_text(
                f"price = {number}\n{self.padding}fee = {number}\n"
            )
        self.cli("submit", "tax")
        head = self.store.head()
        with patch(
            "layer.resolver.propose", return_value=["price = 220\n", "fee = 220\n"]
        ):
            with self.assertRaisesRegex(Refused, "one-sided result"):
                submit(self.store, "double", self.check)
            self.assertEqual(self.store.head(), head)
            self.write_check(
                "python3 -c 'from fees import price, fee; assert price == fee'"
            )
            with self.assertRaisesRegex(Refused, "one-sided result"):
                submit(self.store, "double", self.check)
            self.assertEqual(self.store.head(), head)
            self.write_check(
                'grep -qx "price = 220" fees.py && grep -qx "fee = 220" fees.py'
            )
            submit(self.store, "double", self.check)
        self.assertEqual(self.events("ai-verified")[-1]["controls"], 6)
        self.assertEqual(
            self.cli("preview", "--", "cat", "fees.py"),
            f"price = 220\n{self.padding}fee = 220\n",
        )

    def test_preserve_shared_lines_next_to_a_conflict(self):
        for task, number in (("tax", "110"), ("double", "200")):
            (self.views[task] / "price.py").write_text(
                f"flag = True\nprice = {number}\nready = True\n"
            )
        self.cli("submit", "tax")
        with patch("layer.resolver.propose", return_value=["price = 220\n"]):
            submit(self.store, "double", self.check)
        self.assertEqual(
            self.cli("preview", "--", "cat", "price.py"),
            "flag = True\nprice = 220\nready = True\n",
        )

    def test_missing_checker_is_not_a_valid_negative_result(self):
        head = self.conflict()
        from layer.resolver import enter

        def remove_after_check(*args, **kwargs):
            result = enter(*args, **kwargs)
            if args[4] == [str(self.check)]:
                self.check.chmod(0o600)
            return result

        with (
            patch("layer.resolver.propose", return_value=["price = 220\n"]),
            patch("layer.resolver.enter", side_effect=remove_after_check),
        ):
            with self.assertRaisesRegex(Refused, "one-sided result"):
                submit(self.store, "double", self.check)
        self.assertEqual(self.store.head(), head)
        self.assertEqual(self.events("ai-verified"), [])

    def test_preview_and_candidate_relay_command_status(self):
        for action in (["preview"], ["candidate", "tax"]):
            proc = sp.run(
                [LAYER, "--home", self.state, *action, "--", "sh", "-c", "exit 42"]
            )
            self.assertEqual(proc.returncode, 42)

    def test_typescript_conflict_validates_the_result(self):
        head = self.conflict("price.ts")
        self.write_check("grep -qx 'export const price = 220;' price.ts")
        with patch("layer.resolver.propose", return_value=["export const price = ;\n"]):
            with self.assertRaises(Refused):
                submit(self.store, "double", self.check)
        self.assertEqual(self.store.head(), head)
        with patch(
            "layer.resolver.propose", return_value=["export const price = 220;\n"]
        ):
            submit(self.store, "double", self.check)
        self.assertEqual(self.events("candidate")[-1]["ai"], ["price.ts"])

    def test_only_external_checks_and_bounded_text(self):
        self.conflict()
        internal = self.views["double"] / "unsafe"
        internal.write_text("#!/bin/sh\nexit 0\n")
        internal.chmod(0o700)
        link = self.root / "link"
        link.symlink_to(internal)
        with patch("layer.resolver.propose") as model:
            for path in (internal, link, "relative"):
                with self.assertRaises(Refused):
                    submit(self.store, "double", path)
            model.assert_not_called()
        for blob in (b"\x00", b"\xff", b"<<<<<<< left\n"):
            with self.assertRaises(Refused):
                regions(self.root, [blob, b"one", b"two"])
        with self.assertRaisesRegex(Refused, "64 KiB"):
            propose(self.store, ["a" * 65536])
