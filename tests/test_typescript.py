import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from layer.store import Refused
from layer.typescript import process

LAYER = Path(__file__).resolve().parents[1] / "bin/layer"


class TypeScript(unittest.TestCase):
    def test_merge_source_text(self):
        def variants(template, *values):
            return [template.replace("VAR", v).encode() for v in values]

        files = {
            "options.ts": variants(
                "export const handlers = {VAR} as const;\r\n",
                "",
                "\r\n  // α\r\n  one: () => 1, // first\r\n",
                "\r\n  two: () => 2,\r\n",
            ),
            "props.tsx": variants(
                "export interface Props { VAR }\n", "", "a?: string", "b(): void"
            ),
            "data.mts": variants(
                "export const data = { VAR };\n",
                "a: 1, b: 2",
                "a: 3, b: 2",
                "a: 1, b: 4",
            ),
            "module.cts": variants(
                "export const start = 1;\nVARexport const end = 2;",
                "",
                "export function first() {}\n",
                "export type Last = number;\n",
            ),
        }
        merged = process(files)
        self.assertEqual(
            merged["options.ts"].decode(),
            "export const handlers = {\r\n  // α\r\n  one: () => 1, // first\r\n"
            "  two: () => 2,\r\n} as const;\r\n",
        )
        self.assertEqual(
            merged["props.tsx"], b"export interface Props { a?: string; b(): void }\n"
        )
        self.assertEqual(merged["data.mts"], b"export const data = { a: 3, b: 4 };\n")
        self.assertEqual(
            merged["module.cts"],
            b"export const start = 1;\nexport function first() {}\n"
            b"export type Last = number;\nexport const end = 2;",
        )

    def test_append_after_existing_comment(self):
        base = b"// preserved once\n"
        one = b"export function one() {}\n"
        two = b"export function two() {}\n"
        merged = process({"api.ts": [base, base + one, base + two]})
        self.assertEqual(merged["api.ts"], base + one + two)

    def test_ambiguous_overlaps(self):
        for template, base, left, right in (
            ("export const x = { %s };", "", "k: 1", "'k': 2"),
            ("export const x = { %s };", "", "...a", "b: 2"),
            ("export const x = { %s };", "", "[key]: 1", "b: 2"),
            ("export interface I { %s }", "", "a: string", "a: number"),
            ("export function x() { return %s }", "0", "1", "2"),
            ("%s", "", "start()", "stop()"),
            ("%s", "", "export function x() {}", "export const x = 1"),
            ("%s", "export const x = 1", "", "export const x = 2"),
        ):
            with self.subTest(left=left), self.assertRaises(Refused):
                process(
                    {"x.ts": [(template % v).encode() for v in (base, left, right)]}
                )

    def test_class_scopes_and_signed_keys(self):
        valid = b"class A { static count() {} count() {} get x(){return 0} set x(v:number){} }"
        self.assertEqual(process({"x.ts": [valid]}), {})
        for source in (
            b"const x = {[-1]: 2, '-1': 3};",
            b"class A {[-0](){} '0'(){} }",
        ):
            with self.assertRaises(Refused):
                process({"x.ts": [source]})

    def test_invalid_clean_merge(self):
        for source in (
            b"export const x = ;",
            b"export const x = 1; function x() {}",
            b"const {x} = value; const x = 2;",
            b"export default 1; export default 2;",
            b"export { a as x }; export { b as x };",
            b"const x = { nested: {a: 1, ['a']: 2} };",
            b"interface A { x: number; 'x': string }",
            b"\xff",
        ):
            with self.subTest(source=source), self.assertRaises(Refused):
                process({"x.ts": [source]})

    def test_node_override(self):
        node = shutil.which(os.environ.get("LAYER_NODE") or "node")
        self.assertIsNotNone(node)
        with patch.dict(os.environ, PATH="", LAYER_NODE=node):
            self.assertEqual(process({"x.ts": [b"export const x = 1;"]}), {})
        with (
            patch.dict(os.environ, LAYER_NODE="/missing/node"),
            self.assertRaisesRegex(Refused, "LAYER_NODE"),
        ):
            process({"x.ts": [b""]})


class LayerTypeScript(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        src = self.root / "seed"
        src.mkdir()
        (src / "api.ts").write_text("export const handlers = {};\n")
        (src / "view.tsx").write_text("export const el = <main />;\n")
        (src / "schema.mts").write_text("export interface Schema {}\n")
        (src / "hooks.cts").write_text("export const end = 0;\n")
        (src / "config.ts").write_text(
            "export const config = {\n  a: 1,\n  b: 2,\n  c: 3,\n};\n"
        )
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
                "seed",
            ],
        ):
            subprocess.run(["git", *args], cwd=src, check=True)
        self.cli("init", src, "--", "true")
        for task in ("one", "two"):
            self.cli("start", task, task)

    def cli(self, *args, ok=True):
        result = subprocess.run(
            [LAYER, "--home", self.root / "state", *args],
            check=False,
            cwd=self.root,
            text=True,
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(
            result.returncode == 0, ok, (args, result.stderr, result.stdout)
        )
        return result.stdout if ok else result.stderr

    def write(self, task, files):
        self.cli(
            "run",
            task,
            "--",
            sys.executable,
            "-c",
            "import json,sys,pathlib\nfor p,s in json.loads(sys.argv[1]).items(): pathlib.Path(p).write_text(s)",
            json.dumps(files),
        )

    def test_submit_disjoint_conflicts(self):
        fake = self.root / "node_modules/typescript"
        fake.mkdir(parents=True)
        (fake / "index.js").write_text("throw Error('loaded caller compiler')")
        for task in ("one", "two"):
            self.write(
                task,
                {
                    "api.ts": f"export const handlers = {{ {task}: () => 1 }};\n",
                    "view.tsx": "export const el = <main />;\n"
                    f"export function {task}() {{ return <span />; }}\n",
                    "schema.mts": f"export interface Schema {{ {task}: string; }}\n",
                    "hooks.cts": f"export const {task} = 1;\nexport const end = 0;\n",
                },
            )
            self.cli("submit", task)
        dest = self.root / "output"
        self.cli("export", dest)
        for file in ("api.ts", "view.tsx", "schema.mts", "hooks.cts"):
            text = (dest / file).read_text()
            self.assertLess(text.index("one"), text.index("two"))
        self.assertIn("one: () => 1, two: () => 1", (dest / "api.ts").read_text())

    def test_clean_git_merge_duplicate_preserves_head(self):
        original = (self.root / "seed/config.ts").read_text()
        self.write("one", {"config.ts": original.replace("  a:", "  extra: 1,\n  a:")})
        self.write("two", {"config.ts": original.replace("};", "  'extra': 2,\n};")})
        self.cli("submit", "one")
        head = json.loads(self.cli("status"))["head"]
        self.assertIn(
            "Duplicate TypeScript object key", self.cli("submit", "two", ok=False)
        )
        self.assertEqual(head, json.loads(self.cli("status"))["head"])

    def test_clean_git_merge_conflicting_members(self):
        source = "export class Ledger {\n a = 1;\n b = 2;\n c = 3;\n}\n"
        self.write("one", {"ledger.ts": source})
        self.cli("submit", "one")
        for role, after, code in [
            ("early", "{", "count() {return 1;}"),
            ("late", "c = 3;", "count() {return 2;}"),
        ]:
            self.cli("start", role, role)
            self.write(role, {"ledger.ts": source.replace(after, after + "\n " + code)})
        self.cli("submit", "early")
        self.assertIn(
            "Duplicate TypeScript class member", self.cli("submit", "late", ok=False)
        )
