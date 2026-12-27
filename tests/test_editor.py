import os
import subprocess as sp
import sys
import tempfile
import unittest
from pathlib import Path

from layer.store import clean_env

LAYER = Path(__file__).resolve().parents[1] / "bin/layer"


class Editors(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR", Path.home()))
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.state = self.root / "state"
        self.src = self.root / "source"
        self.src.mkdir()
        (self.src / "file").write_text("base")
        (self.src / "package.json").write_text("{}")
        (self.src / ".gitignore").write_text("node_modules/\ndist/\n.cache/\n")
        for d in ("node_modules", "dist", ".cache"):
            (self.src / d).mkdir()
            (self.src / d / "large").write_bytes(os.urandom(65536))
        for args in (
            ["init", "-q"],
            ["add", "."],
            [
                "-c",
                "user.name=Demo",
                "-c",
                "user.email=a@example.invalid",
                "commit",
                "-qm",
                "fixture",
            ],
        ):
            self.git(self.src, *args)
        self.cli("init", self.src, "--", "test", "-s", "file")
        self.cli("start", "one", "first")
        self.cli("start", "two", "second")

    def git(self, folder, *args):
        return sp.check_output(
            ["git", "-C", folder, *args], text=True, env=clean_env()
        ).strip()

    def cli(self, *args, ok=True):
        result = sp.run(
            [LAYER, "--home", self.state, *args],
            text=True,
            capture_output=True,
            timeout=40,
            check=False,
        )
        self.assertEqual(
            result.returncode == 0, ok, (args, result.stdout, result.stderr)
        )
        return (result.stdout if ok else result.stderr).strip()

    def test_native_git_and_edits(self):
        view = Path(self.cli("open", "one"))
        other = Path(self.cli("open", "two"))
        self.assertEqual(view, Path(self.cli("open", "one")))
        self.assertEqual(self.git(view, "rev-parse", "--show-toplevel"), str(view))
        self.assertEqual(self.git(view, "status", "--porcelain"), "")
        (view / "file").write_text("edited")
        self.git(
            view,
            "-c",
            "user.name=Demo",
            "-c",
            "user.email=a@example.invalid",
            "commit",
            "-qam",
            "native",
        )
        (view / "more").write_text("unstaged")
        self.assertEqual((other / "file").read_text(), "base")
        (view / "subdir").mkdir()
        sp.run(
            [LAYER, "checkpoint"],
            cwd=view / "subdir",
            check=True,
            capture_output=True,
            env={k: v for k, v in os.environ.items() if k != "LAYER_HOME"},
        )
        self.assertIn("unstaged", self.cli("diff", "one"))
        self.assertIn("file", self.cli("inbox", "two"))
        self.cli("submit", "one")
        self.assertEqual(self.cli("preview", "--", "cat", "file"), "edited")
        self.assertEqual(self.cli("preview", "--", "cat", "more"), "unstaged")
        self.assertEqual(self.git(self.src, "status", "--porcelain"), "")
        self.assertEqual(
            self.git(self.src, "worktree", "list", "--porcelain").count("worktree "), 1
        )

    def test_wrapped_and_native_paths_are_distinct(self):
        self.cli("run", "one", "--", "touch", "local")
        self.cli("open", "one", ok=False)
        self.assertIn("local", self.cli("diff", "one"))

    def test_protected_agent(self):
        other = Path(self.cli("open", "two"))
        script = """import pathlib,sys
pathlib.Path('edited').write_text('my change')
for path in sys.argv[1:]:
 try:
  pathlib.Path(path).write_text('changed')
 except PermissionError:
  continue
 except OSError as e:
  if e.errno==30: continue
  raise
 raise RuntimeError(path)
"""
        self.cli(
            "agent",
            "one",
            "--",
            sys.executable,
            "-c",
            script,
            self.src / "file",
            other / "file",
            self.state / "base/file",
        )
        self.assertEqual((other / "file").read_text(), "base")
        self.assertIn("my change", self.cli("diff", "one"))

    def test_cache_private_and_invalidated(self):
        self.cli("cache", "deps", "node_modules")
        self.cli("cache", "build", "dist", ".cache")
        view = Path(self.cli("open", "one"))
        other = Path(self.cli("open", "two"))
        for folder in ("node_modules", "dist", ".cache"):
            f = Path(folder) / "large"
            self.assertFalse((view / f).samefile(other / f))
            self.assertEqual((self.src / f).read_bytes(), (view / f).read_bytes())
            (view / f).write_text("private")
            self.assertEqual((self.src / f).read_bytes(), (other / f).read_bytes())
        (view / "file").write_text("new")
        self.cli("submit", "one")
        self.cli("start", "late", "reader")
        late = Path(self.cli("open", "late"))
        self.assertTrue((late / "node_modules/large").is_file())
        self.assertFalse((late / "dist").exists())
        self.assertFalse((late / ".cache").exists())
        (other / "package.json").write_text('{"version":"2"}')
        self.cli("submit", "two")
        self.cli("start", "new", "reader")
        self.assertFalse((Path(self.cli("open", "new")) / "node_modules").exists())

    def test_cache_rejects_external_links_and_tracked_files(self):
        (self.src / "dist/bad").symlink_to(self.src / "file")
        self.cli("cache", "build", "dist", ok=False)
        self.cli("cache", "build", ".git", ok=False)
        self.cli("cache", "build", "../source", ok=False)
        self.cli("cache", "deps", "file", ok=False)
        self.assertFalse((self.state / "cache/dist").exists())

    def test_removed_ignore_rule_cannot_publish_cache(self):
        self.cli("cache", "deps", "node_modules")
        view = Path(self.cli("open", "one"))
        (view / ".gitignore").unlink()
        self.assertIn("must stay ignored", self.cli("submit", "one", ok=False))
        self.assertEqual(self.cli("diff"), "")
        (view / ".gitignore").write_bytes((self.src / ".gitignore").read_bytes())
        (view / "file").write_text("ok")
        self.cli("submit", "one")
        self.assertNotIn("node_modules", self.cli("diff"))

    def test_changed_after_acceptance_is_not_silently_submitted(self):
        view = Path(self.cli("open", "one"))
        (view / "file").write_text("first")
        self.cli("submit", "one")
        (view / "file").write_text("second")
        self.cli("submit", "one", ok=False)
        self.assertEqual(self.cli("preview", "--", "cat", "file"), "first")

    def test_missing_native_project_cannot_publish_stale_tip(self):
        view = Path(self.cli("open", "one"))
        (view / "file").write_text("first")
        self.cli("checkpoint", "one")
        view.rename(self.root / "saved")
        self.cli("submit", "one", ok=False)
        self.cli("doctor", ok=False)
        self.assertEqual(self.cli("diff"), "")
        (self.root / "saved").rename(view)
        self.cli("submit", "one")

    def test_native_git_tracking_and_exclusions(self):
        view = Path(self.cli("open", "one"))
        (view / ".git/info/exclude").write_text("private.txt\n")
        (view / "private.txt").write_text("local only")
        (view / "dist").mkdir()
        (view / "dist/included").write_text("keep")
        self.git(view, "add", "-f", "dist/included")
        self.git(
            view,
            "-c",
            "user.name=Demo",
            "-c",
            "user.email=a@example.invalid",
            "commit",
            "-qm",
            "explicitly tracked",
        )
        (view / "dist/staged").write_text("stage")
        self.git(view, "add", "-f", "dist/staged")
        before = self.git(view, "status", "--porcelain")
        self.cli("submit", "one")
        self.assertEqual(self.git(view, "status", "--porcelain"), before)
        self.cli("branch", "trial/native", "-m", "Native selection")
        self.assertEqual(
            self.git(self.src, "show", "trial/native:dist/included"), "keep"
        )
        self.assertEqual(
            self.git(self.src, "show", "trial/native:dist/staged"), "stage"
        )
        self.assertNotIn(
            "private.txt",
            self.git(self.src, "ls-tree", "-r", "--name-only", "trial/native"),
        )

    def test_local_dependency_invalidates_verification(self):
        project = self.root / "units-project"
        self.git(self.src, "clone", "-q", ".", project)
        (project / "package.json").write_text('{"dependencies":{"units":"file:units"}}')
        (project / "units").mkdir()
        (project / "units/index.js").write_text("good")
        (project / "units/package.json").write_text('{"name":"units"}')
        (project / "node_modules/units").mkdir(parents=True)
        (project / "node_modules/units/index.js").write_text("good")
        self.git(project, "add", ".")
        self.git(
            project,
            "-c",
            "user.name=Demo",
            "-c",
            "user.email=a@example.invalid",
            "commit",
            "-qm",
            "local package",
        )
        self.state = self.root / "local-deps"
        self.cli(
            "init", project, "--", "grep", "-q", "good", "node_modules/units/index.js"
        )
        self.cli("cache", "deps", "node_modules")
        self.cli("verify")
        self.cli("start", "local", "edit units")
        view = Path(self.cli("open", "local"))
        (view / "units/index.js").write_text("broken")
        self.cli("submit", "local", ok=False)
        self.assertEqual(self.cli("diff"), "")
        self.cli("verify")

    def test_wrapper_keeps_private_build_and_dependencies(self):
        self.cli("cache", "deps", "node_modules")
        self.cli("cache", "build", "dist")
        self.cli(
            "run",
            "one",
            "--",
            "sh",
            "-ec",
            """echo newer >file
echo '{"version":"2"}' > package.json
echo rebuilt >dist/large
echo installed >node_modules/large""",
        )
        self.assertEqual(
            self.cli("run", "one", "--", "cat", "dist/large", "node_modules/large"),
            "rebuilt\ninstalled",
        )
        self.cli("submit", "one")
        self.cli("start", "late", "clean")
        self.cli(
            "run", "late", "--", "sh", "-ec", "test ! -e dist && test ! -e node_modules"
        )

    def test_external_submission_for_protected_agent(self):
        brief = self.cli("brief", "one", "--protected")
        self.assertIn("stop writing and exit", brief)
        self.assertNotIn(" inbox ", brief)
        self.assertNotIn(" submit ", brief)
        self.assertEqual(self.cli("agent", "one", "--", LAYER, "brief", "one"), brief)
        self.cli("agent", "one", "--", "sh", "-ec", "echo updated >file")
        self.cli("inbox", "one")
        self.cli("submit", "one")
        self.assertEqual(self.cli("preview", "--", "cat", "file"), "updated")
