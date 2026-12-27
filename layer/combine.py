"""Conservative three-way merge for Python source, without executing it."""

import ast
import io
import re
import tokenize
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_IMPORTS = (ast.Import, ast.ImportFrom)


class _Conflict(Exception):
    pass


def _choose(base, left, right):
    if left == right or right == base:
        return left
    if left == base:
        return right
    raise _Conflict


@dataclass(frozen=True)
class _Statement:
    text: str
    node: ast.stmt
    first_line: int


def _lines(text: str) -> list[str]:
    *complete, last = text.split("\n")
    return [line + "\n" for line in complete] + [last]


def _module(source: str) -> tuple[dict[str, _Statement], str]:
    tree = ast.parse(source)
    lines = _lines(source)
    statements = {}
    start = 0
    for node in tree.body:
        if node.lineno <= start:
            raise _Conflict
        if isinstance(node, (*_FUNCTIONS, ast.ClassDef)):
            name = node.name
        elif (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        ):
            name = node.targets[0].id
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            name = node.target.id
        elif isinstance(node, ast.Import) and len(node.names) == 1:
            name = node.names[0].asname or node.names[0].name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and len(node.names) == 1:
            name = node.names[0].asname or node.names[0].name
        else:
            name = "@" + ast.dump(node)
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(
            node.value, ast.Dict
        ):
            strings = [
                key.value
                for key in node.value.keys
                if isinstance(key, ast.Constant) and isinstance(key.value, str)
            ]
            if len(strings) != len(set(strings)):
                raise _Conflict
        if name in statements:
            raise _Conflict
        text = "".join(lines[start : node.end_lineno])
        statements[name] = _Statement(text, node, start + 1)
        start = node.end_lineno
    return statements, "".join(lines[start:])


def _gaps(base, side):
    existing = iter(base)
    anchor = next(existing, None)
    gaps = {}
    for key in side:
        if key in base:
            if key != anchor:
                raise _Conflict
            anchor = next(existing, None)
        else:
            gaps.setdefault(anchor, []).append(key)
    if anchor is not None:
        raise _Conflict
    return gaps


def _leading(statement):
    count = statement.node.lineno - statement.first_line
    return "".join(_lines(statement.text)[:count])


def _independent(left, right):
    added = [statement.node for statement in (*left, *right)]
    if all(isinstance(node, _FUNCTIONS) for node in added):
        return True
    comment = _leading(left[0])
    return all(
        isinstance(node, _IMPORTS) and node.names[0].name != "*" for node in added
    ) and not ("#" in comment and comment == _leading(right[0]))


def _order(base, left, right, *, statements=False):
    first, second = _gaps(base, left), _gaps(base, right)
    for anchor in (*base, None):
        a, b = first.get(anchor, []), second.get(anchor, [])
        if (
            statements
            and a
            and b
            and a != b
            and not _independent([left[k] for k in a], [right[k] for k in b])
        ):
            raise _Conflict
        for key in dict.fromkeys(a + b):
            if key in left and key in right and a != b:
                raise _Conflict
            yield key
        if anchor is not None:
            yield anchor


_AFTER_VALUE = re.compile(rb"(?:[\s)]|#[^\n]*|\\\r?\n)*([,}\]])")
_AFTER_NAME = re.compile(rb"(?:\s|#[^\n]*|\\\r?\n)*([,)])")
_IMPORT = re.compile(rb"from\b.*?\bimport\b(?:(?:[ \t]|\\\r?\n)*\()?", re.DOTALL)
_INLINE = re.compile(rb"[ \t]*#[^\r\n]*")


def _members(node: ast.stmt) -> dict[str, ast.expr | ast.alias]:
    if isinstance(node, ast.ImportFrom):
        pairs = [(alias.asname or alias.name, alias) for alias in node.names]
    else:
        value = node.value if isinstance(node, (ast.Assign, ast.AnnAssign)) else None
        if isinstance(value, ast.Dict):
            keys, values = value.keys, value.values
        elif isinstance(value, ast.List):
            keys = values = value.elts
        else:
            raise _Conflict
        if not all(
            isinstance(key, ast.Constant) and isinstance(key.value, str) for key in keys
        ):
            raise _Conflict
        pairs = [(key.value, item) for key, item in zip(keys, values)]
        if isinstance(value, ast.List) and any(key.startswith("-") for key, _ in pairs):
            raise _Conflict
    members = dict(pairs)
    if len(members) != len(pairs):
        raise _Conflict
    return members


def _entries(statement: _Statement) -> tuple[str, dict[str, tuple[str, str]], str]:
    node = statement.node
    members = _members(node)
    raw = statement.text.encode()
    offsets = [0, *(match.end() for match in re.finditer(b"\n", raw))]

    def offset(line, column):
        return offsets[line - statement.first_line] + column

    if isinstance(node, ast.ImportFrom):
        opening = _IMPORT.match(raw, offset(node.lineno, node.col_offset))
        if opening is None:
            raise _Conflict
        start, enclosed = opening.end(), opening[0].endswith(b"(")
        separator = _AFTER_NAME
    else:
        start = offset(node.value.lineno, node.value.col_offset) + 1
        enclosed, separator = True, _AFTER_VALUE
    cursor = start
    entries = {}
    trailing_comma = False
    for index, (key, item) in enumerate(members.items()):
        cut = end = offset(item.end_lineno, item.end_col_offset)
        trailing_comma = False
        if enclosed or index + 1 < len(members):
            delimiter = separator.match(raw, end)
            if delimiter is None:
                raise _Conflict
            cut = delimiter.start(1)
            trailing_comma = raw[cut] == ord(",")
        if not trailing_comma:
            closing = raw[end:cut]
            if b"#" in closing:
                raise _Conflict
            cut = end + len(closing.rstrip())
        text = raw[cursor:cut].decode()
        cursor = cut + int(trailing_comma)
        inline = _INLINE.match(raw, cursor) if trailing_comma else None
        comment = inline[0].decode() if inline else ""
        if inline:
            cursor = inline.end()
        entries[key] = text, comment
    tail = ("," if trailing_comma else "") + raw[cursor:].decode()
    return raw[:start].decode(), entries, tail


def _comments(text):
    tokens = tokenize.generate_tokens(io.StringIO(text).readline)
    return Counter(token.string for token in tokens if token.type == tokenize.COMMENT)


def _merge_entries(base, left, right):
    (head, original, tail), (lh, one, lt), (rh, two, rt) = map(
        _entries, (base, left, right)
    )
    keys = list(_order(original, one, two))
    values = [_choose(original.get(k), one.get(k), two.get(k)) for k in keys]
    suffix = _choose(tail, lt, rt)
    result = [_choose(head, lh, rh)]
    for index, (text, comment) in enumerate(values):
        result.append(text)
        if index + 1 < len(values):
            result.append(",")
            following = values[index + 1][0]
        else:
            if suffix.startswith(","):
                result.append(",")
                suffix = suffix[1:]
            following = suffix
        if comment:
            if not following.startswith(("\r\n", "\n")):
                raise _Conflict
            result.append(comment)
    merged = "".join(result) + suffix
    (statement,) = ast.parse(merged).body
    if list(_members(statement)) != keys:
        raise _Conflict
    if not isinstance(getattr(statement, "value", None), ast.Dict):
        before, a, b = (_comments(side.text) for side in (base, left, right))
        if _comments(merged) + before != a + b:
            raise _Conflict
    return merged


def _align_imports(modules):
    sources = []
    for module in modules:
        found = {}
        for key, statement in module.items():
            node = statement.node
            if isinstance(node, ast.ImportFrom):
                found.setdefault((node.level, node.module), []).append(key)
        sources.append(found)
    renamed = [{} for _ in modules]
    for source in sources[0]:
        keys = [found.get(source, []) for found in sources]
        if any(len(matches) != 1 for matches in keys):
            continue
        keys = [key for (key,) in keys]
        if all(key == keys[0] or keys[0] in m for key, m in zip(keys, modules)):
            continue
        base, *sides = (_members(m[key].node) for m, key in zip(modules, keys))
        for side in sides:
            _gaps(base, side)
        for names, key in zip(renamed, keys):
            names[key] = "from " + "." * source[0] + (source[1] or "")
    return [
        {names.get(key, key): statement for key, statement in module.items()}
        for names, module in zip(renamed, modules)
    ]


def _bindings(module):
    bindings = {}
    for statement in module.values():
        node = statement.node
        if isinstance(node, (*_FUNCTIONS, ast.ClassDef)):
            bindings.setdefault(node.name, set()).add("definition")
            continue
        local = {
            name
            for child in ast.walk(node)
            if isinstance(child, ast.comprehension)
            for name in ast.walk(child.target)
        }
        for child in ast.walk(node):
            if child in local:
                continue
            if isinstance(child, _IMPORTS):
                source = getattr(child, "level", None), getattr(child, "module", None)
                for alias in child.names:
                    name = alias.asname or alias.name.split(".")[0]
                    bound = (
                        name
                        if isinstance(child, ast.Import) and not alias.asname
                        else alias.name
                    )
                    bindings.setdefault(name, set()).add((*source, bound))
            elif isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                bindings.setdefault(child.id, set()).add("variable")
    return bindings


def _helpers(original, one, two):
    known, left, right = map(_bindings, (original, one, two))
    for name, origins in known.items():
        if any(isinstance(origin, tuple) for origin in origins):
            if any(side.get(name) != origins for side in (left, right)):
                raise _Conflict
    left, right = (
        {name: origins for name, origins in side.items() if name not in known}
        for side in (left, right)
    )
    if any(left[name] != right[name] for name in left.keys() & right.keys()):
        raise _Conflict
    return tuple(
        {name for name in side if name not in other and "variable" not in side[name]}
        for side, other in ((left, right), (right, left))
    )


class _WithoutCalls(ast.NodeTransformer):
    def __init__(self, names):
        self.names = names

    def visit_Expr(self, node):
        call = node.value.value if isinstance(node.value, ast.Await) else node.value
        if (
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id in self.names
            and all(
                isinstance(argument, (ast.Name, ast.Constant))
                for argument in (*call.args, *(k.value for k in call.keywords))
            )
        ):
            return None
        return node


def _insertions(base, side):
    blocks = {}
    for tag, position, _, start, end in SequenceMatcher(
        None, base, side, autojunk=False
    ).get_opcodes():
        if tag == "equal":
            continue
        block = side[start:end]
        last = next((line for line in reversed(block) if line.strip()), "")
        if tag != "insert" or last.lstrip().startswith("#"):
            raise _Conflict
        blocks[position] = block
    return blocks


def _merge_function(base, left, right, left_helpers, right_helpers):
    original, one, two = (_lines(side.text) for side in (base, left, right))
    first, second = _insertions(original, one), _insertions(original, two)
    merged = "".join(
        line
        for position in range(len(original) + 1)
        for line in (
            *first.get(position, []),
            *second.get(position, []),
            *original[position : position + 1],
        )
    )
    for side, added in ((left, right_helpers), (right, left_helpers)):
        (statement,) = ast.parse(merged).body
        if ast.dump(_WithoutCalls(added).visit(statement)) != ast.dump(side.node):
            raise _Conflict
    return merged


def _combine(base, left, right):
    (original, tail), (one, lt), (two, rt) = map(_module, (base, left, right))
    original, one, two = _align_imports((original, one, two))
    left_helpers, right_helpers = _helpers(original, one, two)
    repeated_footer = None
    if (
        tail
        and base.endswith("\n")
        and left.startswith(base)
        and right.startswith(base)
    ):
        additions = list(two)[len(original) :]
        if additions and additions[0] not in one and len(one) > len(original):
            repeated_footer = additions[0]
    result = []
    for key in _order(original, one, two, statements=True):
        before, a, b = original.get(key), one.get(key), two.get(key)
        try:
            text = _choose(before and before.text, a and a.text, b and b.text)
        except _Conflict:
            if before is None:
                raise
            if isinstance(before.node, _FUNCTIONS):
                text = _merge_function(before, a, b, left_helpers, right_helpers)
            else:
                text = _merge_entries(before, a, b)
        if key == repeated_footer:
            text = text.removeprefix(tail)
        if result and not result[-1].endswith("\n"):
            result.append("\n")
        result.append(text)
    result.append(_choose(tail, lt, rt))
    return "".join(result)


def merge(base: bytes, left: bytes, right: bytes) -> bytes | None:
    """Combine independent edits, returning None when their order or content conflicts."""
    try:
        for source in (base, left, right):
            encoding, _ = tokenize.detect_encoding(io.BytesIO(source).readline)
            if encoding != "utf-8" or b"\r" in source.replace(b"\r\n", b""):
                return None
        sources = [source.decode() for source in (base, left, right)]
        result = _combine(*sources).encode()
        compile(result, "<merged>", "exec", dont_inherit=True)
        return result
    except (
        _Conflict,
        SyntaxError,
        UnicodeError,
        tokenize.TokenError,
        ValueError,
        RecursionError,
    ):
        return None
