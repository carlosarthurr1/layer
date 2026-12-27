import unittest

from layer.store import Refused
from layer.typescript import process


class StructuralGuardrails(unittest.TestCase):
    def assert_blocked(self, base, left, right):
        for one, two in ((left, right), (right, left)):
            with self.subTest(one=one, two=two), self.assertRaises(Refused):
                process({"feature.ts": [part.encode() for part in (base, one, two)]})

    def test_multiple_imports_with_the_same_source(self):
        self.assert_blocked(
            "",
            'import { x } from "./lib";\n',
            'import { y } from "./lib";\nimport { z } from "./lib";\n',
        )

    def test_changed_import_origin(self):
        base = 'import { a as f } from "./lib";\nexport const values = [];\n'
        self.assert_blocked(
            base, base.replace("a as f", "b as f"), base.replace("[]", "[f()]")
        )

    def test_bracket_and_dot_access(self):
        base = "export function read() {\n  const s = { a: 1 };\n  return 0;\n}\n"
        self.assert_blocked(
            base,
            base.replace("  return", '  s["a"] = 2;\n  return'),
            base.replace("return 0", "return s.a"),
        )

    def test_equivalent_numeric_keys(self):
        for number in ("1.0", "0x1", "+1", "1e0"):
            self.assert_blocked(
                "export const rows = [];\n",
                "export const rows = [{id:1, title:'x'}];\n",
                f"export const rows = [{{id:{number}, title:'y'}}];\n",
            )

    def test_repeated_display_text(self):
        self.assert_blocked(
            'console.log("A, B, C");\n',
            'console.log("A, B, C, D");\n',
            'console.log("A, B, C, D, E");\n',
        )
