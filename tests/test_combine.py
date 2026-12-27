import unittest

from layer.combine import merge


class CombineTests(unittest.TestCase):
    def test_append_functions_to_same_end(self):
        base = b"import functools\n"
        left = b"\n# cache\n@functools.cache\ndef first():\n    return 1\n"
        right = b"\n# async\nasync def second():\n    return 2\n"
        self.assertEqual(merge(base, base + left, base + right), base + left + right)

    def test_empty_file_and_no_final_newline(self):
        self.assertEqual(
            merge(b"", b"def f(): pass", b"def g(): pass"),
            b"def f(): pass\ndef g(): pass",
        )

    def test_independent_changes_keep_surrounding_code(self):
        base = b"# module\nx = 1\n\ndef f(): return 1\n\ndef g(): return 2\n# end\n"
        left = base.replace(b"return 1", b"return 3").replace(b"x = 1", b"x = 4")
        right = b"import os\n" + base.replace(b"return 2", b"return os.name")
        expected = b"import os\n" + left.replace(b"return 2", b"return os.name")
        self.assertEqual(merge(base, left, right), expected)
        self.assertEqual(merge(base, right, left), expected)

    def test_mixed_edits_in_a_single_merge(self):
        base = b"D = {}\n\ndef old(): pass\n"
        left = (
            base.replace(b"{}", b"{'a': 1}").replace(b"pass", b"return 5")
            + b"def a(): pass\n"
        )
        right = base.replace(b"{}", b"{'b': 2}") + b"def b(): pass\n"
        result = merge(base, left, right)
        namespace = {}
        exec(result, namespace)
        self.assertEqual(namespace["D"], {"a": 1, "b": 2})
        self.assertEqual(namespace["old"](), 5)
        self.assertTrue(callable(namespace["a"]) and callable(namespace["b"]))

    def test_dictionary_order_comments_nested_values_and_crlf(self):
        header = "café: dict[str, object] = {\r\n    'base': 0,\r\n"
        first = "    # left\r\n    'α': (1, 2),\r\n"
        second = "    # right\r\n    'β': {'a': [1, 2]},\r\n"

        def source(extra):
            return (header + extra + "}  # keep\r\n").encode()

        self.assertEqual(
            merge(source(""), source(first), source(second)), source(first + second)
        )

    def test_existing_dict_without_trailing_comma(self):
        base = b"items = {'old': 0}\n"
        left = b"items = {'old': 0, 'a': (1 + 2)}\n"
        right = b"items = {'old': 0, 'b': 'x,y'}\n"
        self.assertEqual(
            merge(base, left, right), b"items = {'old': 0, 'a': (1 + 2), 'b': 'x,y'}\n"
        )

    def test_identical_addition_once(self):
        for base, changed in [(b"", b"def f(): pass\n"), (b"d = {}", b"d = {'x': 2}")]:
            self.assertEqual(merge(base, changed, changed), changed)

    def test_refuse_collisions(self):
        for base, left, right in [
            (b"", b"def f(): pass", b"def f(): return 1"),
            (b"def f(): pass", b"def f(): return 1", b"def f(): return 2"),
            (b"", b"def f(): pass\ndef f(): return 1", b"def g(): pass"),
            (b"x = {}", b"x = {'x': 1}", b'x = {"x": 2}'),
            (b"x = {}", b"x = {'x': 1, 'x': 3}", b"x = {'z': 4}"),
            (b"x = {'x': 0}", b"x = {'x': 1}", b"x = {'x': 2}"),
            (b"def f(): pass", b"", b"def f(): return 2"),
        ]:
            with self.subTest(left=left, right=right):
                self.assertIsNone(merge(base, left, right))

    def test_refuse_unsupported_edits(self):
        for base, left, right in [
            (b"", b"run(1)", b"run(2)"),
            (b"", b"def f(", b"def g(): pass"),
            (b"", b"\xff", b"def g(): pass"),
            (b"x = {}", b"x = {**other}", b"x = {'y': 3}"),
            (b"x = {}", b"x = {1: 2}", b"x = {'y': 3}"),
            (b"a=1\nb=2\n", b"b=2\na=1\n", b"a=3\nb=2\n"),
            (b"", b"def f(): pass\n", b"return 3\n"),
        ]:
            with self.subTest(left=left, right=right):
                self.assertIsNone(merge(base, left, right))

    def test_lambda_commas_are_not_entry_separators(self):
        result = merge(b"d = {}", b"d = {'a': lambda x,y: (x,y)}", b"d = {'b': 2}")
        self.assertEqual(result, b"d = {'a': lambda x,y: (x,y),'b': 2}")

    def test_header_only_base_is_not_duplicated(self):
        base = b"# module\n"
        first, second = b"def f(): pass\n", b"def g(): pass\n"
        self.assertEqual(
            merge(base, base + first, base + second), base + first + second
        )

    def test_keep_inline_comments_with_their_entries(self):
        left = b"d = {\n    'x': 1,  # left\n}\n"
        right = b"d = {\n    'y': 2,  # right\n}\n"
        self.assertEqual(
            merge(b"d = {}\n", left, right),
            b"d = {\n    'x': 1,  # left\n    'y': 2,  # right\n}\n",
        )

    def test_duplicate_keys_even_if_the_other_edit_is_elsewhere(self):
        self.assertIsNone(
            merge(b"d = {}\n", b"d = {'x': 1, 'x': 2}\n", b"d = {}\ndef f(): pass\n")
        )

    def test_refuse_comment_that_would_hide_another_key(self):
        self.assertIsNone(
            merge(b"d = {}", b"d = {'a': 1 # hello\n}", b"d = {'b': 2\n}")
        )

    def both_orders(self, base, left, right):
        results = merge(base, left, right), merge(base, right, left)
        self.assertNotIn(None, results)
        return results

    def test_list_additions_keep_order_and_comments(self):
        for base, left, right, expected in [
            (
                b"L = ['a']\n",
                b"L = ['a', 'b']\n",
                b"L = ['a', 'c']\n",
                b"L = ['a', 'b', 'c']\n",
            ),
            (
                b"L: list[str] = [\r\n    'a',\r\n]  # end\r\n",
                b"L: list[str] = [\r\n    'a',\r\n    'b',  # left\r\n]  # end\r\n",
                b"L: list[str] = [\r\n    # right\r\n    'c',\r\n    'a',\r\n    'd',\r\n]  # end\r\n",
                b"L: list[str] = [\r\n    # right\r\n    'c',\r\n    'a',\r\n    'b',  # left\r\n    'd',\r\n]  # end\r\n",
            ),
        ]:
            with self.subTest(base=base):
                self.assertEqual(merge(base, left, right), expected)

    def test_refuse_ambiguous_lists(self):
        for base, left, right in [
            (b"['a', 'b']", b"['a']", b"['a', 'b', 'c']"),
            (b"['a', 'b']", b"['b', 'a']", b"['a', 'b', 'c']"),
            (b"['a']", b"['x']", b"['a', 'c']"),
            (b"['a']", b"['a', 'b']", b"['a', 'c', 'b']"),
            (b"['a']", b"['a', 'a']", b"['a', 'c']"),
            (b"['a']", b"['a', b]", b"['a', 'c']"),
            (b"['run', '-o']", b"['run', '-o', 'a']", b"['run', '-o', 'b']"),
            (b"[]", b"['a']", b"{}"),
            (b"[\n# x\n]", b"[\n# x\n'a']", b"[\n# x\n'b']"),
        ]:
            with self.subTest(left=left, right=right):
                sources = [b"L = " + side + b"\n" for side in (base, left, right)]
                self.assertIsNone(merge(*sources))
                self.assertIsNone(merge(sources[0], sources[2], sources[1]))

    def test_import_names_and_statements(self):
        for base, left, right, expected in [
            (
                b"from .m import a  # keep\n",
                b"from .m import a, b  # keep\n",
                b"from .m import a, d as c  # keep\n",
                b"from .m import a, b, d as c  # keep\n",
            ),
            (
                b"from m import (\n    a,\n    z,\n)\n",
                b"from m import (\n    a,\n    b,  # left\n    z,\n)\n",
                b"from m import (\n    a,\n    # right\n    c,\n    z,\n)\n",
                b"from m import (\n    a,\n    b,  # left\n    # right\n    c,\n    z,\n)\n",
            ),
            (
                b"from m import a\n",
                b"from m import (\n    a,\n    b,\n)\n",
                b"from m import a, c\n",
                b"from m import (\n    a,\n    b, c,\n)\n",
            ),
            (
                b"import a\n\nx = 1\n",
                b"import a\nimport b  # noqa\n\nx = 1\n",
                b"import a\nfrom c import d, e  # noqa\n\nx = 1\n",
                b"import a\nimport b  # noqa\nfrom c import d, e  # noqa\n\nx = 1\n",
            ),
        ]:
            with self.subTest(base=base):
                self.both_orders(base, left, right)
                self.assertEqual(merge(base, left, right), expected)

    def test_refuse_ambiguous_imports(self):
        for base, left, right in [
            (
                b"import os\n",
                b"import os.path as os\n",
                b"import os\ncwd = os.getcwd()\n",
            ),
            (b"", b"import os.path, sys\n", b"import os.path as os\n"),
            (b"from m import a, b\n", b"from m import a\n", b"from m import a, b, c\n"),
            (
                b"from m import a, b\n",
                b"from m import a\n",
                b"from m import a, b\nx = b\n",
            ),
            (
                b"from m import a\n",
                b"from m import a, b\n",
                b"from m import a, c as b\n",
            ),
            (
                b"from m import a\n",
                b"from m import a, b\n",
                b"from m import a\ndef b(): pass\n",
            ),
            (b"x = 1\n", b"from m import a, b\nx = 1\n", b"x = 1\ndef b(): pass\n"),
            (b"x = 1\n", b"import a\nx = 1\n", b"from m import *\nx = 1\n"),
            (
                b"x = 1\n",
                b"from m import a, b\nx = 1\n",
                b"from n import b, c\nx = 1\n",
            ),
            (
                b"# top\nx = 1\n",
                b"# top\nimport a\nx = 1\n",
                b"# top\nimport b\nx = 1\n",
            ),
        ]:
            with self.subTest(left=left, right=right):
                self.assertIsNone(merge(base, left, right))
                self.assertIsNone(merge(base, right, left))

    BODY = (
        b"async def main(app):\n"
        b"    if app:\n"
        b"        await old(app)\n"
        b"    return app\n"
        b"\n"
        b"RUN = main\n"
    )

    def addition(self, name, call, before=b"    return app\n", base=BODY):
        helper = b"async def " + name + b"(app, **options): pass\n\n"
        return helper + base.replace(before, call + before)

    def test_calls_to_new_helpers_in_the_same_block(self):
        first = b"        # left\n        await first(app)\n"
        second = (
            b"        await second(\n            app, retries=2,\n        )  # right\n"
        )
        left, right = self.addition(b"first", first), self.addition(b"second", second)
        one, two = self.both_orders(self.BODY, left, right)
        self.assertIn(b"await old(app)\n" + first + second + b"    return", one)
        self.assertIn(b"await old(app)\n" + second + first + b"    return", two)
        for name in (b"first", b"second"):
            self.assertEqual(one.count(b"async def " + name), 1)

    def test_comprehension_variable_is_not_a_collision(self):
        base = b"x = 1\ny = 2\n"
        left = b"import item\n" + base
        right = base + b"z = [item for item in ()]\n"
        self.assertEqual(
            self.both_orders(base, left, right), (left + right[len(base) :],) * 2
        )

    def test_calls_to_newly_imported_helpers(self):
        base = b"from m import a\n\ndef main():\n    a()\n"
        left = b"from m import a, b\n\ndef main():\n    a()\n    b(1)\n"
        right = b"from m import a, c\n\ndef main():\n    a()\n    c('x')\n"
        self.assertEqual(
            merge(base, left, right),
            b"from m import a, b, c\n\ndef main():\n    a()\n    b(1)\n    c('x')\n",
        )

    def test_refuse_other_body_changes(self):
        left = self.addition(b"first", b"    await first(app)\n")
        self.assertIsNotNone(
            merge(self.BODY, left, self.addition(b"second", b"    await second(app)\n"))
        )
        for call in [
            b"    await old(app)\n",
            b"    app = await second(app)\n",
            b"    await second(change(app))\n",
            b"    await second(app); await old(app)\n",
            b"    if app: await second(app)\n",
            b"    await second(app)\n    # about the return\n",
            b"    return await second(app)\n",
        ]:
            with self.subTest(call=call):
                right = self.addition(b"second", call)
                self.assertIsNone(merge(self.BODY, left, right))
                self.assertIsNone(merge(self.BODY, right, left))
        for old, new in [
            (b"        await old(app)\n", b"        await second(app)\n"),
            (b"    if app:\n", b"    if not app:\n"),
            (b"main(app)", b"main(app, extra=1)"),
        ]:
            with self.subTest(new=new):
                right = self.addition(b"second", b"").replace(old, new)
                self.assertIsNone(merge(self.BODY, left, right))
                self.assertIsNone(merge(self.BODY, right, left))

    def test_refuse_helper_collisions(self):
        call = b"    await first(app)\n"
        left = self.addition(b"first", call)
        for right in [
            left.replace(b"pass", b"return 1"),
            left.replace(call, call + call),
            left.replace(
                b"async def first(app, **options): pass", b"from m import first"
            ),
        ]:
            with self.subTest(right=right):
                self.assertIsNone(merge(self.BODY, left, right))
                self.assertIsNone(merge(self.BODY, right, left))

    def test_refuse_calls_inserted_into_text(self):
        base = b'def f():\n    x = """\n    """\n'
        sides = [
            b"def "
            + name
            + b"(): pass\n"
            + base.replace(b'"""\n    ', b'"""\n    ' + name + b"()\n    ")
            for name in (b"a", b"b")
        ]
        self.assertIsNone(merge(base, *sides))

    def test_registry_import_helper_and_call_together(self):
        base = (
            b"import asyncio\n\nNAMES = ['old']\n\nasync def old(page): pass\n\n"
            b"async def main(page):\n    await old(page)\n    NAMES.append('done')\n\n"
            b"asyncio.run(main(1))\n"
        )

        def side(name, module):
            return (
                base.replace(b"asyncio\n\n", b"asyncio\nimport " + module + b"\n\n", 1)
                .replace(b"'old']", b"'old', '" + name + b"']")
                .replace(
                    b"async def main",
                    b"async def "
                    + name
                    + b"(page): NAMES.append(page)\n\nasync def main",
                )
                .replace(b"    NAMES", b"    await " + name + b"(page)\n    NAMES")
            )

        left, right = side(b"left", b"json"), side(b"right", b"re")
        for result, order in zip(
            self.both_orders(base, left, right), (["left", "right"], ["right", "left"])
        ):
            namespace = {}
            exec(result, namespace)
            self.assertEqual(namespace["NAMES"], ["old", *order, 1, 1, "done"])
            self.assertTrue(namespace["json"] and namespace["re"])
