import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from layer.store import Refused
from layer.typescript import process

LAYER = Path(__file__).resolve().parents[1] / "bin/layer"


def fill(template, *values):
    return [template.replace("@@", value) for value in values]


def merge_all(cases):
    return {
        name: source.decode()
        for name, source in process(
            {
                name: [source.encode() for source in sources]
                for name, sources in cases.items()
            }
        ).items()
    }


class Accepted(unittest.TestCase):
    maxDiff = None

    def assert_merges(self, cases):
        merged = merge_all({name: sources for name, (sources, _) in cases.items()})
        for name, (_, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(merged[name], expected)

    def test_arrays_and_keyed_rows(self):
        strings = 'export const kinds = [\n  "a",\n@@] as const;\n'
        loop = "for (const [name, aisle] of [@@] as const) check(name, aisle);\n"
        typed = "const all: [string, unknown, Read][] = [\n@@];\n"
        first = '  ["a", a("x"), readA], ["b", b(), readB],'
        last = '  ["z", z(1), readZ],'
        records = 'export const tools = [\n  { slug: "a", kind: "x" },\n@@];\n'
        self.assert_merges(
            {
                "strings.ts": (
                    fill(strings, "", '  "b", // bee\n', '  "c",\n'),
                    strings.replace("@@", '  "b", // bee\n  "c",\n'),
                ),
                "loop.ts": (
                    fill(
                        loop,
                        '["a", 1]',
                        '["a", 1], ["b", 2]',
                        '["a", 1], ["c", 3]',
                    ),
                    loop.replace("@@", '["a", 1], ["b", 2], ["c", 3]'),
                ),
                "typed.ts": (
                    fill(
                        typed,
                        f"{first}\n{last}\n",
                        f'{first} ["c", c(), readC],\n{last}\n',
                        f'{first}\n{last} ["d", d(), readD],\n',
                    ),
                    typed.replace(
                        "@@",
                        f'{first} ["c", c(), readC],\n{last} ["d", d(), readD],\n',
                    ),
                ),
                "records.ts": (
                    fill(
                        records,
                        "",
                        '  { slug: "b", kind: "y" },\n',
                        '  { slug: "c", kind: "y" },\n',
                    ),
                    records.replace(
                        "@@",
                        '  { slug: "b", kind: "y" },\n  { slug: "c", kind: "y" },\n',
                    ),
                ),
                "edited-row.ts": (
                    [
                        'const t = [{ id: "a", n: 1 }];\n',
                        'const t = [{ id: "a", n: 2 }];\n',
                        'const t = [{ id: "a", n: 1 }, { id: "b", n: 5 }];\n',
                    ],
                    'const t = [{ id: "a", n: 2 }, { id: "b", n: 5 }];\n',
                ),
            }
        )

    def test_nested_registries(self):
        nested = 'const r = {\n  one: { tags: ["x"@@] },\n  two: {},\n};\n'
        table = 'const m = new Map([["a", 1]@@]);\n'
        spread = "const o = { ...shared@@ };\n"
        self.assert_merges(
            {
                "nested.ts": (
                    fill(nested, "", ', "y"', ', "z"'),
                    nested.replace("@@", ', "y", "z"'),
                ),
                "table.ts": (
                    fill(table, "", ', ["b", 2]', ', ["c", 3]'),
                    table.replace("@@", ', ["b", 2], ["c", 3]'),
                ),
                "spread.ts": (
                    fill(spread, "", ", a: 1", ", b: 2"),
                    spread.replace("@@", ", a: 1, b: 2"),
                ),
            }
        )

    def test_named_imports(self):
        named = 'import { a@@ } from "x";\nuse(a);\n'
        barrel = 'export * from "./a";\n@@'
        self.assert_merges(
            {
                "different.ts": (
                    fill(named, "", ", b", ", c"),
                    named.replace("@@", ", b, c"),
                ),
                "shared.ts": (
                    fill(named, "", ", b, d", ", b, c"),
                    named.replace("@@", ", b, d, c"),
                ),
                "new-module.ts": (
                    [
                        "use();\n",
                        'import { a, b } from "x";\nuse();\n',
                        'import { b, c } from "x";\nuse();\n',
                    ],
                    'import { a, b, c } from "x";\nuse();\n',
                ),
                "barrel.ts": (
                    fill(
                        barrel, "", 'export * from "./b";\n', 'export { c } from "c";\n'
                    ),
                    barrel.replace(
                        "@@", 'export * from "./b";\nexport { c } from "c";\n'
                    ),
                ),
            }
        )

    def test_function_bodies(self):
        body = "function f(o: O) {\n  start(o);\n@@}\n"
        helper = "function f() {\n  start();\n@@}\n"
        self.assert_merges(
            {
                "constants.ts": (
                    fill(body, "", "  const a = o.a;\n", "  const b = o.b;\n"),
                    body.replace("@@", "  const a = o.a;\n  const b = o.b;\n"),
                ),
                "helpers.ts": (
                    [
                        helper.replace("@@", ""),
                        'import { one } from "one";\n'
                        + helper.replace("@@", "  one(1);\n"),
                        'import { two } from "two";\n'
                        + helper.replace("@@", '  two("x");\n'),
                    ],
                    'import { one } from "one";\nimport { two } from "two";\n'
                    + helper.replace("@@", '  one(1);\n  two("x");\n'),
                ),
                "different-places.ts": (
                    [
                        "function f() {\n  a(1);\n  b();\n}\n",
                        "function f() {\n  x();\n  a(1);\n  b();\n}\n",
                        "function f() {\n  a(2);\n  b();\n  y();\n}\n",
                    ],
                    "function f() {\n  x();\n  a(2);\n  b();\n  y();\n}\n",
                ),
            }
        )

    def test_displayed_phrases(self):
        text = "console.log(`Passed: ${all.length} tools, a, b@@, links and pages.`);\n"
        merged = merge_all(
            {
                "forward.ts": fill(text, "", ", cat runs", ", dog plans"),
                "reverse.ts": fill(text, "", ", dog plans", ", cat runs"),
            }
        )
        self.assertEqual(
            merged["forward.ts"], text.replace("@@", ", cat runs, dog plans")
        )
        self.assertEqual(
            merged["reverse.ts"], text.replace("@@", ", dog plans, cat runs")
        )

    def test_comments_survive_once(self):
        above = "const o = {\n  // about z\n@@  z: 1,\n};\n"
        below = 'const k = [\n  "a",\n  // end\n@@];\n'
        self.assert_merges(
            {
                "above.ts": (
                    fill(above, "", "  a: 2,\n", "  b: 3, // bee\n"),
                    above.replace("@@", "  a: 2,\n  b: 3, // bee\n"),
                ),
                "below.ts": (
                    fill(below, "", '  "b",\n', '  "c",\n'),
                    below.replace("@@", '  "b",\n  "c",\n'),
                ),
            }
        )


REFUSED = {
    "same tuple key": fill(
        "const t = [@@];", '["a", 1]', '["b", 2], ["a", 1]', '["a", 1], ["b", 3]'
    ),
    "same record slug": fill(
        'const t = [{ title: "A", slug: "a" }@@];',
        "",
        ', { title: "B", slug: "n" }',
        ', { title: "C", slug: "n" }',
    ),
    "same unique column": fill(
        'const t = [{ t: "A", route: "/a" }, { t: "B", route: "/b" }@@];',
        "",
        ', { t: "C", route: "/n" }',
        ', { t: "D", route: "/n" }',
    ),
    "same nested key": fill("const r = { x: {@@} };", "", " k: 1 ", " 'k': 2 "),
    "same import name": fill('import { a@@ } from "x";', "", ", b as z", ", c as z"),
    "coordinates": fill("const p = [1, 2@@];", "", ", 3", ", 4"),
    "tuple row": fill('const t = [["a", "b"@@]];', "", ', "c"', ', "d"'),
    "tuple type": fill('const t: [string, string?] = ["a"@@];', "", ', "c"', ', "d"'),
    "tuple alias": fill('const t: Pair = ["a"@@];', "", ', "c"', ', "d"'),
    "destructured": fill('const [a, b] = ["a"@@];', "", ', "c"', ', "d"'),
    "returned pair": fill("function u() { return [v@@]; }", "", ", w", ", z"),
    "call arguments": fill("f(a@@);", "", ", b", ", c"),
    "calls in a list": fill("const m = [a()@@];", "", ", b()", ", c()"),
    "deleted and edited": [
        'const t = [["a", 1], ["b", 2]];',
        'const t = [["a", 1]];',
        'const t = [["a", 1], ["b", 3]];',
    ],
    "new spread": [
        "const o = { a: 1 };",
        "const o = { b: 2, a: 1 };",
        "const o = { a: 1, ...x };",
    ],
    "effects at one place": fill(
        "function f() {\n  a();\n@@}", "", "  b();\n", "  c();\n"
    ),
    "read beside effect": fill(
        "function f() {\n  a();\n@@}", "", "  const n = count;\n", "  bump();\n"
    ),
    "imports for side effects": fill(
        'import "a";\n@@', "", 'import "b";\n', 'import "c";\n'
    ),
    "captured name": [
        "const n = 5;\nfunction f() {\n  a();\n  b();\n}",
        "const n = 5;\nfunction f() {\n  const n = 1;\n  a();\n  b();\n}",
        "const n = 5;\nfunction f() {\n  a();\n  b();\n  use(n);\n}",
    ],
    "removed name": [
        'import { z } from "z";\nimport { a } from "x";\na();\nb();',
        'import { a, n } from "x";\na();\nb();',
        'import { z } from "z";\nimport { a, m } from "x";\na();\nb();\nz();',
    ],
    "assigned name": [
        "let n = 1;\nfunction f() {\n  a();\n  b();\n}",
        "let n = 1;\nfunction f() {\n  n = 2;\n  a();\n  b();\n}",
        "let n = 1;\nfunction f() {\n  a();\n  b();\n  use(n);\n}",
    ],
    "unreachable addition": [
        "function f() {\n  a();\n  b();\n}",
        "function f() {\n  a();\n  return;\n  b();\n}",
        "function f() {\n  a();\n  b();\n  c();\n}",
    ],
    "same nested function": [
        "function f() {\n  a();\n  b();\n}",
        "function f() {\n  function h() {}\n  a();\n  b();\n}",
        "function f() {\n  a();\n  b();\n  function h() {}\n}",
    ],
    "count raised by both": [
        'const n = 1;\nconst k = ["a"];',
        'const n = 2;\nconst k = ["a", "b"];',
        'const n = 2;\nconst k = ["a", "c"];',
    ],
    "text used as data": fill("const s = `a, b, c@@, d`;", "", ", cats", ", dogs"),
    "same phrase": fill('console.log("a, b, c@@, d");', "", ", cats", ", cats, dogs"),
    "phrase with a value": fill(
        "console.log(`a, b, c@@, d`);", "", ", ${n} cats", ", dogs"
    ),
}


class Refusals(unittest.TestCase):
    def test_either_order(self):
        def attempt(sources):
            try:
                return merge_all({"x.ts": sources})["x.ts"]
            except Refused:
                return None

        cases = [
            (name, order, [base, *sides])
            for name, (base, left, right) in REFUSED.items()
            for order, sides in (("one", (left, right)), ("two", (right, left)))
        ]
        with ThreadPoolExecutor(8) as pool:
            results = list(pool.map(lambda case: attempt(case[2]), cases))
        for (name, order, _), result in zip(cases, results, strict=True):
            with self.subTest(name, order=order):
                self.assertIsNone(result)


class Submissions(unittest.TestCase):
    def layer(self, *args):
        result = subprocess.run(
            [LAYER, "--home", self.root / "state", *args],
            check=False,
            cwd=self.root,
            text=True,
            capture_output=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, (args, result.stdout, result.stderr))
        return result.stdout

    def test_two_sessions_extend_one_check(self):
        source = """import assert from "node:assert/strict";
import { a } from "./lib.ts";

const examples: [string, unknown][] = [
  ["a", a],
];
for (const [name, value] of examples) assert.ok(value, name);
@@
console.log(`Passed: ${examples.length} examples, letters, names, links and pages.`);
"""
        library = "".join(f"export const {name} = true;\n" for name in "abc")
        with tempfile.TemporaryDirectory() as folder:
            self.root = Path(folder).resolve()
            seed = self.root / "seed"
            seed.mkdir()
            (seed / "check.ts").write_text(source.replace("@@", ""))
            (seed / "lib.ts").write_text(library)
            identity = ["-c", "user.name=Demo", "-c", "user.email=a@example.invalid"]
            for args in (
                ["init", "-q"],
                ["add", "."],
                [*identity, "commit", "-qm", "seed"],
            ):
                subprocess.run(["git", *args], cwd=seed, check=True)
            self.layer("init", seed, "--", "node", "check.ts")
            for name, phrase in (("b", "bees"), ("c", "cats")):
                self.layer("start", name, name)
                edited = (
                    source.replace("{ a }", f"{{ a, {name} }}")
                    .replace('["a", a],', f'["a", a], ["{name}", {name}],')
                    .replace("names, ", f"names, {phrase}, ")
                    .replace("@@", "")
                )
                self.layer(
                    "run",
                    name,
                    "--",
                    sys.executable,
                    "-c",
                    "import json,sys,pathlib\n"
                    "pathlib.Path('check.ts').write_text(json.loads(sys.argv[1]))",
                    json.dumps(edited),
                )
            self.layer("submit", "b")
            self.layer("submit", "c")
            self.layer("export", self.root / "output")
            result = subprocess.run(
                ["node", "check.ts"],
                cwd=self.root / "output",
                check=True,
                text=True,
                capture_output=True,
            )
        self.assertEqual(
            result.stdout,
            "Passed: 3 examples, letters, names, bees, cats, links and pages.\n",
        )


if __name__ == "__main__":
    unittest.main()
