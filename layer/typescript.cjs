"use strict";

const fs = require("node:fs");
const ts = require("../node_modules/typescript");

function check(ok, reason = "Conflicting TypeScript changes") {
  if (!ok) throw new Error(reason);
}

function propertyName(name) {
  if (!name) return;
  if (ts.isIdentifier(name)) return name.text;
  if (ts.isComputedPropertyName(name)) {
    name = name.expression;
    while (
      ts.isParenthesizedExpression(name) ||
      ts.isAsExpression(name) ||
      ts.isTypeAssertionExpression(name) ||
      ts.isSatisfiesExpression(name)
    )
      name = name.expression;
  }
  if (ts.isPrefixUnaryExpression(name) && ts.isNumericLiteral(name.operand)) {
    if (name.operator === ts.SyntaxKind.MinusToken)
      return String(-Number(name.operand.text));
    if (name.operator === ts.SyntaxKind.PlusToken)
      return String(Number(name.operand.text));
  }
  if (
    ts.isStringLiteralLike(name) ||
    ts.isNumericLiteral(name) ||
    ts.isPrivateIdentifier(name)
  )
    return name.text;
}

function unique(names, kind) {
  const seen = new Set();
  for (const name of names) {
    if (name === undefined) continue;
    check(!seen.has(name), `Duplicate TypeScript ${kind} ${name}`);
    seen.add(name);
  }
}

function bindings(name) {
  if (ts.isIdentifier(name)) return [name.text];
  return name.elements.flatMap((e) => (e.name ? bindings(e.name) : []));
}

function declared(node) {
  if (ts.isVariableStatement(node))
    return node.declarationList.declarations.flatMap((d) => bindings(d.name));
  if (ts.isImportDeclaration(node)) {
    const clause = node.importClause;
    const named = clause?.namedBindings;
    const names = clause?.name ? [clause.name.text] : [];
    if (!named) return names;
    return names.concat(
      named.elements ? named.elements.map((e) => e.name.text) : named.name.text,
    );
  }
  return node.name ? [node.name.text] : [];
}

function has(node, kind) {
  return node.modifiers?.some((m) => m.kind === kind);
}

function validateClass(node) {
  const members = new Map();
  for (const member of node.members) {
    if (ts.isClassStaticBlockDeclaration(member)) continue;
    if (
      (ts.isMethodDeclaration(member) || ts.isConstructorDeclaration(member)) &&
      !member.body
    )
      continue;
    const name = ts.isConstructorDeclaration(member)
      ? "constructor"
      : propertyName(member.name);
    if (name === undefined) continue;
    const key =
      (has(member, ts.SyntaxKind.StaticKeyword) ? "static:" : "instance:") +
      name;
    const kind = ts.isGetAccessorDeclaration(member)
      ? 1
      : ts.isSetAccessorDeclaration(member)
        ? 2
        : 3;
    const prior = members.get(key) ?? 0;
    check(!(prior & kind), `Duplicate TypeScript class member ${name}`);
    members.set(key, prior | kind);
  }
}

function parse(path, text) {
  const file = ts.createSourceFile(path, text, ts.ScriptTarget.Latest, true);
  const error = file.parseDiagnostics[0];
  if (error)
    throw new Error(
      "Invalid TypeScript: " +
        ts.flattenDiagnosticMessageText(error.messageText, " "),
    );
  unique(file.statements.flatMap(declared), "definition");
  const exports = [];
  for (const node of file.statements) {
    if (ts.isExportAssignment(node) || has(node, ts.SyntaxKind.DefaultKeyword))
      exports.push("default");
    else if (ts.isExportDeclaration(node) && node.exportClause) {
      const clause = node.exportClause;
      exports.push(
        ...(clause.elements
          ? clause.elements.map((e) => e.name.text)
          : [clause.name.text]),
      );
    } else if (has(node, ts.SyntaxKind.ExportKeyword))
      exports.push(...declared(node));
  }
  unique(exports, "export");
  function visit(node) {
    if (ts.isClassLike(node)) validateClass(node);
    if (ts.isObjectLiteralExpression(node))
      unique(
        node.properties.map((p) => propertyName(p.name)),
        "object key",
      );
    if (ts.isInterfaceDeclaration(node) || ts.isTypeLiteralNode(node))
      unique(
        node.members.map((m) => propertyName(m.name)),
        "member",
      );
    ts.forEachChild(node, visit);
  }
  visit(file);
  return file;
}

const IDENTITY = ["id", "key", "slug", "name"];
const DISPLAY = /^console\.(?:debug|error|info|log|warn)$/;
const COMMAS = new Set(["array", "names", "object", "text"]);
const LIMIT = 4e7;
const helpers = new WeakMap();

function begin(node) {
  return ts.isSourceFile(node) ? 0 : node.getStart();
}

function span(node, side, start, end) {
  const text = node.getSourceFile().text.slice(start, end);
  return { text, at: { [side]: start } };
}

function unwrap(node) {
  while (
    ts.isAsExpression(node) ||
    ts.isSatisfiesExpression(node) ||
    ts.isParenthesizedExpression(node)
  )
    node = node.expression;
  return node;
}

function checkCount(before, after) {
  const words = (text) => text.replace(/\d+/g, "0");
  check(
    before === after || words(before) !== words(after),
    "Both TypeScript changes set the same number",
  );
}

function pick(base, left, right) {
  if (left.text === right.text) {
    checkCount(base.text, left.text);
    const known = base.text === left.text ? base.at : {};
    return { text: left.text, at: { ...known, ...left.at, ...right.at } };
  }
  if (base.text === left.text) return right;
  check(base.text === right.text);
  return left;
}

function pickSpace(base, left, right) {
  if ([base, left, right].some((s) => s.text.trim()))
    return pick(base, left, right);
  if (left.text === base.text) return right;
  if (right.text === base.text || left.text.includes("\n")) return left;
  return right.text.includes("\n") ? right : left;
}

function primitive(node) {
  node = node && unwrap(node);
  if (!node) return;
  if (ts.isStringLiteralLike(node)) return JSON.stringify(node.text);
  if (ts.isNumericLiteral(node)) return String(Number(node.text));
  if (ts.isPrefixUnaryExpression(node) && ts.isNumericLiteral(node.operand)) {
    const value = Number(node.operand.text);
    if (node.operator === ts.SyntaxKind.MinusToken) return String(-value);
    if (node.operator === ts.SyntaxKind.PlusToken) return String(value);
  }
}

function columns(node) {
  node = unwrap(node);
  const cells = ts.isArrayLiteralExpression(node)
    ? node.elements.map((e, i) => [String(i), primitive(e)])
    : ts.isObjectLiteralExpression(node)
      ? node.properties.map((p) => [
          propertyName(p.name),
          primitive(p.initializer),
        ])
      : [];
  return new Map(cells.filter(([, value]) => value !== undefined));
}

function reference(node) {
  while (ts.isPropertyAccessExpression(node)) node = node.expression;
  return ts.isIdentifier(node);
}

function identify(element) {
  const node = unwrap(element);
  if (ts.isStringLiteralLike(node))
    return { shape: "string", key: primitive(node) };
  if (reference(node)) return { shape: "reference", key: node.getText() };
  const cells = columns(node);
  const tuple = ts.isArrayLiteralExpression(node);
  const first = tuple ? "0" : propertyName(node.properties?.[0]?.name);
  const column = tuple ? first : (IDENTITY.find((k) => cells.has(k)) ?? first);
  if (cells.has(column))
    return {
      shape: tuple ? "tuple" : "record",
      key: `${column} ${cells.get(column)}`,
    };
}

function isListType(type, rows) {
  if (!type || ts.isArrayTypeNode(type)) return true;
  if (ts.isTypeOperatorNode(type)) return isListType(type.type, rows);
  if (ts.isTupleTypeNode(type)) return false;
  return (
    rows ||
    (ts.isTypeReferenceNode(type) &&
      /^(?:const|Array|ReadonlyArray)$/.test(type.typeName.getText()))
  );
}

function isPositional(node, shape) {
  const rows = shape === "tuple" || shape === "record";
  let parent = node.parent;
  while (
    ts.isAsExpression(parent) ||
    ts.isSatisfiesExpression(parent) ||
    ts.isParenthesizedExpression(parent)
  ) {
    if (!isListType(parent.type, rows)) return true;
    parent = parent.parent;
  }
  if (ts.isArrayLiteralExpression(parent) || ts.isSpreadElement(parent))
    return true;
  if (!isListType(parent.type, rows)) return true;
  if (!rows && (ts.isReturnStatement(parent) || ts.isArrowFunction(parent)))
    return true;
  if (
    shape === "reference" &&
    (ts.isCallExpression(parent) || ts.isNewExpression(parent))
  )
    return true;
  while (parent && !ts.isStatement(parent)) {
    if (ts.isVariableDeclaration(parent))
      return ts.isArrayBindingPattern(parent.name);
    parent = parent.parent;
  }
  return false;
}

function isList(nodes) {
  const found = nodes.flatMap((node) => node.elements.map(identify));
  const shape = found[0]?.shape;
  return (
    shape !== undefined &&
    found.every((item) => item?.shape === shape) &&
    !nodes.some((node) => isPositional(node, shape))
  );
}

function isDisplayed(node) {
  return (
    (ts.isStringLiteralLike(node) || ts.isTemplateExpression(node)) &&
    ts.isCallExpression(node.parent) &&
    node.parent.expression !== node &&
    DISPLAY.test(node.parent.expression.getText())
  );
}

function listKind(nodes) {
  const [node] = nodes;
  if (ts.isSourceFile(node) || ts.isBlock(node) || ts.isModuleBlock(node))
    return "statements";
  if (ts.isObjectLiteralExpression(node)) return "object";
  if (ts.isInterfaceDeclaration(node) || ts.isTypeLiteralNode(node))
    return "members";
  if (ts.isNamedImports(node) || ts.isNamedExports(node)) return "names";
  if (ts.isArrayLiteralExpression(node) && isList(nodes)) return "array";
  if (nodes.every(isDisplayed)) return "text";
}

function statementKey(node) {
  if (ts.isImportDeclaration(node) && node.importClause) {
    const { isTypeOnly, name, namedBindings } = node.importClause;
    const all =
      namedBindings && ts.isNamespaceImport(namedBindings)
        ? namedBindings.name.text
        : "";
    return `from ${node.moduleSpecifier.text} ${isTypeOnly} ${name?.text} ${all}`;
  }
  if (ts.isExportDeclaration(node)) {
    const { exportClause, isTypeOnly, moduleSpecifier } = node;
    return `export ${moduleSpecifier?.text} ${isTypeOnly} ${exportClause?.name?.text ?? !exportClause}`;
  }
  const names = declared(node);
  return names.length ? "name " + names.join() : "@" + node.getText();
}

function itemKey(kind, node) {
  if (kind === "statements") return statementKey(node);
  if (kind === "array") return identify(node).key;
  if (ts.isSpreadAssignment(node)) return node.getText();
  return propertyName(node.name);
}

function signature(node) {
  let call = ts.isExpressionStatement(node) && node.expression;
  if (call && ts.isAwaitExpression(call)) call = call.expression;
  return call && ts.isCallExpression(call)
    ? `call ${call.expression.getText()}`
    : `kind ${node.kind}`;
}

function makeItem(fields, side, index) {
  const none = { text: "", at: {} };
  const item = { prefix: none, inline: none, ...fields };
  const { prefix, content, inline } = item;
  return {
    ...item,
    text: content.text,
    full: [prefix.text, content.text, inline.text].join("\0"),
    body: [content],
    index: { [side]: index },
  };
}

function splitText(node, side) {
  const source = node.getSourceFile().text;
  const end = node.end - 1;
  const start = node.getStart() + 1;
  const cut = (a, b) => span(node, side, a, b);
  const code = (node.templateSpans ?? []).map((s) => [
    s.expression.pos,
    s.literal.getStart(),
  ]);
  const stops = [...source.slice(start, end).matchAll(/,(?=\s)/g)]
    .map((match) => start + match.index)
    .filter((stop) => !code.some(([a, b]) => a <= stop && stop < b));
  let cursor = start;
  const items = [...stops, end].map((stop, index) => {
    const from = cursor + /^\s*/.exec(source.slice(cursor, stop))[0].length;
    const prefix = cut(cursor, from);
    const content = cut(from, stop);
    cursor = stop + 1;
    return makeItem({ key: content.text, node, prefix, content }, side, index);
  });
  return {
    node,
    items,
    comma: false,
    head: cut(start - 1, start),
    tail: cut(end, end),
    close: cut(end, node.end),
  };
}

function split(kind, node, side) {
  if (kind === "text") return splitText(node, side);
  const source = node.getSourceFile().text;
  const nodes =
    node.statements ?? node.properties ?? node.elements ?? node.members;
  const cut = (start, end) => span(node, side, start, end);
  let cursor = nodes.pos;
  const items = nodes.map((child, index) => {
    const key = itemKey(kind, child);
    check(key !== undefined, "Computed TypeScript key in a combined list");
    const prefix = cut(cursor, child.getStart());
    const content = cut(child.getStart(), child.end);
    let separator;
    cursor = child.end;
    if (
      COMMAS.has(kind) &&
      (index + 1 < nodes.length || nodes.hasTrailingComma)
    ) {
      cursor = nodes[index + 1]?.pos ?? nodes.end;
      separator = cut(child.end, cursor);
      check(/^\s*,$/.test(separator.text));
    }
    const comment = /^[ \t]*\/\/[^\r\n]*/.exec(source.slice(cursor));
    const inline = cut(cursor, cursor + (comment?.[0].length ?? 0));
    cursor += inline.text.length;
    return makeItem(
      { key, node: child, prefix, content, separator, inline },
      side,
      index,
    );
  });
  const close = ts.isSourceFile(node) ? node.end : node.end - 1;
  return {
    node,
    items,
    comma: nodes.hasTrailingComma,
    head: cut(begin(node), nodes.pos),
    tail: cut(cursor, close),
    close: cut(close, node.end),
  };
}

function align(base, side, backward) {
  if (backward) {
    const found = align(base.toReversed(), side.toReversed(), false);
    return found.map((i) => (i < 0 ? i : side.length - 1 - i)).toReversed();
  }
  const found = base.map(() => -1);
  let start = 0;
  let a = base.length;
  let b = side.length;
  while (start < a && start < b && base[start] === side[start])
    found[start] = start++;
  while (a > start && b > start && base[a - 1] === side[b - 1])
    found[--a] = --b;
  const width = b - start + 1;
  check((a - start + 1) * width < LIMIT, "TypeScript changes are too large");
  const common = new Uint32Array((a - start + 1) * width);
  const cell = (i, j) => (i - start) * width + j - start;
  for (let i = a - 1; i >= start; i--)
    for (let j = b - 1; j >= start; j--)
      common[cell(i, j)] =
        base[i] === side[j]
          ? common[cell(i + 1, j + 1)] + 1
          : Math.max(common[cell(i + 1, j)], common[cell(i, j + 1)]);
  for (let i = start, j = start; i < a && j < b;)
    if (base[i] === side[j]) found[i++] = j++;
    else if (common[cell(i + 1, j)] >= common[cell(i, j + 1)]) i++;
    else j++;
  return found;
}

function anchors(kind, runs, retry, backward) {
  let keys = runs.map((items) => items.map((item) => item.key));
  if (retry) {
    keys = runs.map((items) => items.map((item) => signature(item.node)));
    const single = (key) =>
      keys.every((side) => side.indexOf(key) === side.lastIndexOf(key));
    keys = keys.map((side) => side.map((key) => (single(key) ? key : {})));
  }
  const [base, left, right] = keys;
  const one = align(base, left, backward);
  const two = align(base, right, backward);
  return base
    .map((_, i) => [i, one[i], two[i]])
    .filter((places) => places.every((i) => i >= 0));
}

function rank(node) {
  const most = (nodes) => Math.max(0, ...nodes.map(rank));
  if (
    ts.isFunctionLike(node) ||
    ts.isInterfaceDeclaration(node) ||
    ts.isTypeAliasDeclaration(node) ||
    ts.isLiteralExpression(node) ||
    node.kind === ts.SyntaxKind.TrueKeyword ||
    node.kind === ts.SyntaxKind.FalseKeyword ||
    node.kind === ts.SyntaxKind.NullKeyword ||
    ts.isExportDeclaration(node)
  )
    return ts.isComputedPropertyName(node.name ?? node) ? 2 : 0;
  if (ts.isImportDeclaration(node)) return node.importClause ? 0 : 2;
  if (ts.isVariableStatement(node)) {
    const { flags, declarations } = node.declarationList;
    return flags & ts.NodeFlags.Using ? 2 : most(declarations);
  }
  if (ts.isVariableDeclaration(node)) {
    const plain =
      ts.isIdentifier(node.name) ||
      (ts.isObjectBindingPattern(node.name) &&
        node.name.elements.every(
          (e) => ts.isIdentifier(e.name) && !e.initializer && !e.dotDotDotToken,
        ));
    if (!plain) return 2;
    return node.initializer ? rank(node.initializer) : 0;
  }
  if (ts.isIdentifier(node) || node.kind === ts.SyntaxKind.ThisKeyword)
    return 1;
  if (ts.isPropertyAccessExpression(node))
    return Math.max(1, rank(node.expression));
  if (ts.isArrayLiteralExpression(node)) return most(node.elements);
  if (ts.isObjectLiteralExpression(node)) return most(node.properties);
  if (ts.isShorthandPropertyAssignment(node)) return 1;
  if (ts.isPropertyAssignment(node))
    return ts.isComputedPropertyName(node.name) ? 2 : rank(node.initializer);
  if (ts.isTemplateExpression(node))
    return most(node.templateSpans.map((s) => s.expression));
  if (ts.isConditionalExpression(node))
    return most([node.condition, node.whenTrue, node.whenFalse]);
  if (ts.isBinaryExpression(node)) {
    const operator = node.operatorToken.kind;
    const assigns =
      operator >= ts.SyntaxKind.FirstAssignment &&
      operator <= ts.SyntaxKind.LastAssignment;
    return assigns ? 2 : most([node.left, node.right]);
  }
  if (ts.isPrefixUnaryExpression(node))
    return node.operator === ts.SyntaxKind.PlusPlusToken ||
      node.operator === ts.SyntaxKind.MinusMinusToken
      ? 2
      : rank(node.operand);
  if (ts.isNonNullExpression(node) || unwrap(node) !== node)
    return rank(node.expression);
  return 2;
}

function callsNewHelper(node) {
  if (!ts.isExpressionStatement(node) || ts.isSourceFile(node.parent))
    return false;
  let call = node.expression;
  if (ts.isAwaitExpression(call)) call = call.expression;
  return (
    ts.isCallExpression(call) &&
    ts.isIdentifier(call.expression) &&
    helpers.get(node.getSourceFile()).has(call.expression.text) &&
    call.arguments.every((a) => ts.isIdentifier(a) || rank(a) === 0)
  );
}

function canFollow(left, right) {
  const sides = [left, right].map((items) => items.map((item) => item.node));
  const every = sides.flat();
  if (
    every.every(
      (node) => declared(node).length && has(node, ts.SyntaxKind.ExportKeyword),
    )
  )
    return true;
  const ranks = sides.map((nodes) => Math.max(...nodes.map(rank)));
  return (
    Math.min(...ranks) === 0 ||
    Math.max(...ranks) === 1 ||
    every.every((node) => rank(node) === 0 || callsNewHelper(node))
  );
}

function append(kind, left, right, [gap, afterLeft, afterRight]) {
  check(kind !== "lines");
  check(
    kind !== "statements" || canFollow(left, right),
    "TypeScript statements added at the same place may depend on their order",
  );
  if (
    gap.text.trim() &&
    afterLeft.text !== gap.text &&
    afterRight.text !== gap.text
  ) {
    const [first, ...rest] = right;
    check(left[0].prefix.text.startsWith(gap.text));
    check(first.prefix.text.startsWith(gap.text));
    const own = first.prefix.text.slice(gap.text.length);
    const prefix = { text: afterRight.text + own, at: {} };
    right = [{ ...first, prefix }, ...rest];
  }
  return [...left, ...right];
}

function mergeItem(kind, [base, left, right]) {
  const changed = left.text === base.text ? right : left;
  return {
    ...changed,
    index: { ...base.index, ...left.index, ...right.index },
    separator: left.separator ?? right.separator ?? base.separator,
    prefix: pickSpace(base.prefix, left.prefix, right.prefix),
    inline: pick(base.inline, left.inline, right.inline),
    body:
      kind === "text" || kind === "lines"
        ? [pick(base.content, left.content, right.content)]
        : mergeNode([base.node, left.node, right.node]),
  };
}

function weave(kind, runs, ends = [], retry = false) {
  const [base, left, right] = runs;
  const same = (a, b) =>
    a.length === b.length && a.every((item, i) => item.full === b[i].full);
  if (same(left, right)) {
    const text = (items) => items.map((item) => item.full).join("\0");
    checkCount(text(base), text(left));
    return left.map((item, i) => ({
      ...item,
      index: { ...item.index, ...right[i].index },
      body: [
        {
          text: item.text,
          at: { ...item.content.at, ...right[i].content.at },
        },
      ],
    }));
  }
  if (same(base, left)) return right;
  if (same(base, right)) return left;
  if (!base.length) return append(kind, left, right, ends);
  check(!retry || kind === "statements");
  const stitch = (places) => {
    check(places.length || !retry);
    const result = [];
    let from = [0, 0, 0];
    for (const place of [...places, runs.map((items) => items.length)]) {
      const found = runs.map((items, side) => items[place[side]]);
      const gap = runs.map((items, side) =>
        items.slice(from[side], place[side]),
      );
      const next = found[0] ? found.map((item) => item.prefix) : ends;
      result.push(...weave(kind, gap, next, true));
      if (found[0]) result.push(mergeItem(kind, found));
      from = place.map((i) => i + 1);
    }
    return result;
  };
  const [first, last] = [false, true].map((backward) =>
    anchors(kind, runs, retry, backward),
  );
  const result = stitch(first);
  if (JSON.stringify(first) !== JSON.stringify(last)) {
    const text = (items) =>
      JSON.stringify(
        items.map((i) => [i.prefix.text, flatten(i.body).text, i.inline.text]),
      );
    check(
      text(result) === text(stitch(last)),
      "TypeScript changes fit in more than one place",
    );
  }
  return result;
}

function checkSpacing(item, twin) {
  check(
    ["prefix", "inline"].every(
      (part) => !item[part].text.trim() || item[part].text === twin[part].text,
    ),
  );
}

function share(kind, [base, left, right]) {
  const known = new Set(base.items.map((item) => item.key));
  right.items = right.items.filter((item) => {
    if (known.has(item.key)) return true;
    const twin = left.items.find((other) => other.key === item.key);
    if (!twin) return true;
    if (kind === "names" && twin.text !== item.text) return true;
    if (kind === "statements") {
      if (!ts.isImportDeclaration(item.node)) return true;
      for (const group of [left, right])
        check(
          group.items.filter((entry) => entry.key === item.key).length === 1,
          "Multiple TypeScript imports from the same source",
        );
    }
    checkSpacing(item, twin);
    if (twin.text !== item.text) twin.body = mergeNewImports(twin, item);
    return false;
  });
}

function mergeNewImports(left, right) {
  const nodes = [left.node, right.node];
  const named = nodes.map((node) => node.importClause?.namedBindings);
  check(named.every((node) => node && ts.isNamedImports(node)));
  const outside = (from, to) =>
    nodes.map((node, i) => span(node, i + 1, from(node, i), to(node, i)));
  const before = outside(begin, (_, i) => named[i].getStart());
  const after = outside(
    (_, i) => named[i].end,
    (node) => node.end,
  );
  for (const [one, two] of [before, after]) check(one.text === two.text);
  const groups = named.map((node, i) => split("names", node, i + 1));
  const empty = { ...groups[0], items: [] };
  return [before[0], ...mergeList("names", [empty, ...groups]), after[0]];
}

function checkRows([base, left, right]) {
  const known = new Set(base.map((item) => item.key));
  const [one, two] = [left, right].map((items) =>
    items
      .filter((item) => !known.has(item.key))
      .map((item) => columns(item.node)),
  );
  const distinct = (column) =>
    [base, left, right].every((items) => {
      const values = items
        .map((item) => columns(item.node).get(column))
        .filter((value) => value !== undefined);
      return values.length > 1 && new Set(values).size === values.length;
    });
  for (const row of one)
    for (const other of two)
      for (const [column, value] of row)
        if (other.get(column) === value)
          check(
            !IDENTITY.includes(column) && !distinct(column),
            `Both TypeScript changes add ${column} ${value}`,
          );
}

function checkPhrases(runs) {
  const [base, ...sides] = runs.map((items) => items.map((item) => item.key));
  check(base.length > 2 && new Set(base).size === base.length);
  for (const side of sides) {
    check(align(base, side, false).every((i) => i >= 0));
    check(
      side.every(
        (text) =>
          base.includes(text) || (/\p{L}/u.test(text) && !/[$%\\]/.test(text)),
      ),
    );
  }
}

function checkKeys(runs, merged) {
  const [, left, right, all] = [...runs, merged].map((items) =>
    Map.groupBy(items, (item) => item.key),
  );
  const count = (items, key) => items.get(key)?.length ?? 0;
  for (const [key, items] of all)
    check(
      ts.isImportDeclaration(items[0].node) ||
        items.length <= Math.max(count(left, key), count(right, key)),
      `Both TypeScript changes add ${key.replace(/^(?:@|name )/, "").slice(0, 80)}`,
    );
}

function mergeList(kind, groups) {
  const [head] = groups.map((group) => group.head);
  check(groups.every((group) => group.head.text === head.text));
  if (kind === "statements" || kind === "names") share(kind, groups);
  const runs = groups.map((group) => group.items);
  const [base, left, right] = runs;
  if (kind === "object") {
    const known = new Set(base.map((item) => item.key));
    check(
      [...left, ...right].every(
        (item) => known.has(item.key) || !ts.isSpreadAssignment(item.node),
      ),
      "A new TypeScript spread may replace other keys",
    );
  }
  if (kind === "array") checkRows(runs);
  if (kind === "text") checkPhrases(runs);
  const items = weave(
    kind,
    runs,
    groups.map((group) => group.tail),
  );
  checkKeys(runs, items);
  const [before, one, two] = groups.map((group) => group.comma);
  return render(kind, items, {
    node: groups[0].node,
    head: pick(...groups.map((group) => group.head)),
    tail: pickSpace(...groups.map((group) => group.tail)),
    close: pick(...groups.map((group) => group.close)),
    comma: one === before ? two : one,
  });
}

function render(kind, items, { node, head, tail, close, comma }) {
  const literal = (text) => ({ text, at: {} });
  const newline = node.getSourceFile().text.includes("\r\n") ? "\r\n" : "\n";
  const breaks = (space) => /^[ \t]*\r?\n/.test(space.text);
  const parts = [head];
  for (const [i, item] of items.entries()) {
    const previous = items[i - 1];
    const following = items[i + 1];
    const together =
      !previous ||
      [0, 1, 2].some((side) => item.index[side] === previous.index[side] + 1);
    if (!together && !breaks(item.prefix)) {
      const ends = /[;}]$/.test(flatten(previous.body).text);
      if (
        previous.inline.text ||
        (kind === "statements" && (ts.isSourceFile(node) || !ends))
      )
        parts.push(literal(newline));
      else if (!item.prefix.text) parts.push(literal(" "));
    }
    const body = [...item.body];
    if (
      kind === "members" &&
      following &&
      !breaks(following.prefix) &&
      !/[;,]$/.test(flatten(body).text)
    )
      body.push(literal(";"));
    parts.push(item.prefix);
    if (kind === "text") parts.push(...body);
    else parts.push({ kind: item.node.kind, body });
    if (COMMAS.has(kind) && (following || comma))
      parts.push(item.separator ?? literal(","));
    parts.push(item.inline);
  }
  return [...parts, tail, close];
}

function mergeChild(nodes) {
  const children = nodes.map((node) => {
    const found = [];
    ts.forEachChild(node, (child) => void found.push(child));
    return found;
  });
  const [first] = children;
  if (children.some((list) => list.length !== first.length)) return;
  const index = first.findIndex((child, i) =>
    children.some((list) => list[i].getText() !== child.getText()),
  );
  if (index < 0) return;
  const changed = children.map((list) => list[index]);
  const before = nodes.map((node, side) =>
    span(node, side, node.getStart(), changed[side].getStart()),
  );
  const after = nodes.map((node, side) =>
    span(node, side, changed[side].end, node.end),
  );
  if ([before, after].some((all) => all.some((s) => s.text !== all[0].text)))
    return;
  return [pick(...before), ...mergeNode(changed), pick(...after)];
}

function mergeLines(nodes) {
  const runs = nodes.map((node, side) => {
    let start = node.getStart();
    return node
      .getText()
      .split(/(?<=\n)/)
      .map((text, index) => {
        const content = { text, at: { [side]: start } };
        start += text.length;
        return makeItem({ key: text, node, content }, side, index);
      });
  });
  return weave("lines", runs).flatMap((item) => item.body);
}

function mergeNode(nodes) {
  const versions = nodes.map((node, side) =>
    span(node, side, begin(node), node.end),
  );
  const [base, left, right] = versions.map((version) => version.text);
  if (left === right || base === left || base === right)
    return [pick(...versions)];
  check(nodes.every((node) => node.kind === nodes[0].kind));
  const kind = listKind(nodes);
  if (kind)
    return mergeList(
      kind,
      nodes.map((node, side) => split(kind, node, side)),
    );
  const child = mergeChild(nodes);
  if (child) return child;
  check(
    !ts.isArrayLiteralExpression(nodes[0]),
    "TypeScript array positions may have a meaning",
  );
  return mergeLines(nodes);
}

function flatten(parts) {
  const result = { text: "", pieces: [], nodes: [] };
  const visit = (part) => {
    const start = result.text.length;
    if (part.body) {
      part.body.forEach(visit);
      result.nodes.push(`${part.kind} ${start} ${result.text.length}`);
    } else {
      result.pieces.push({ start, end: start + part.text.length, at: part.at });
      result.text += part.text;
    }
  };
  parts.forEach(visit);
  return result;
}

function isLexical(node) {
  const { parent } = node;
  return !(
    (ts.isPropertyAccessExpression(parent) && parent.name === node) ||
    (ts.isPropertyAssignment(parent) && parent.name === node) ||
    (ts.isQualifiedName(parent) && parent.right === node) ||
    (ts.isBindingElement(parent) && parent.propertyName === node) ||
    (ts.isImportSpecifier(parent) && parent.propertyName === node) ||
    (ts.isExportSpecifier(parent) && parent.parent.parent.moduleSpecifier) ||
    ts.isJsxAttribute(parent) ||
    ts.isMetaProperty(parent)
  );
}

function isScope(node) {
  return (
    ts.isSourceFile(node) ||
    ts.isBlock(node) ||
    ts.isModuleBlock(node) ||
    ts.isCaseBlock(node) ||
    ts.isCatchClause(node) ||
    ts.isClassLike(node) ||
    ts.isFunctionLike(node) ||
    ts.isIterationStatement(node, false)
  );
}

function binding(symbol) {
  let count = 0;
  const declaration = symbol?.declarations?.[0];
  for (let node = declaration?.parent; node; node = node.parent)
    if (isScope(node)) count++;
  if (!declaration) return count;
  const named = ts.isImportSpecifier(declaration);
  const namespace = ts.isNamespaceImport(declaration);
  const clause = named
    ? declaration.parent.parent
    : namespace
      ? declaration.parent
      : declaration;
  if (!ts.isImportClause(clause)) return count;
  const source = clause.parent.moduleSpecifier.text;
  const exported = named
    ? (declaration.propertyName ?? declaration.name).text
    : namespace
      ? "*"
      : "default";
  return JSON.stringify([
    count,
    source,
    exported,
    !!(clause.isTypeOnly || declaration.isTypeOnly),
  ]);
}

function resolveNames(file) {
  const program = ts.createProgram({
    rootNames: [file.fileName],
    options: {
      allowUnreachableCode: false,
      jsx: ts.JsxEmit.Preserve,
      noLib: true,
      noResolve: true,
      target: ts.ScriptTarget.Latest,
      types: [],
    },
    host: {
      fileExists: () => false,
      getCanonicalFileName: (name) => name,
      getCurrentDirectory: () => "",
      getDefaultLibFileName: () => "",
      getNewLine: () => "\n",
      getSourceFile: () => file,
      readFile: () => undefined,
      useCaseSensitiveFileNames: () => true,
      writeFile: () => {},
    },
  });
  const checker = program.getTypeChecker();
  const names = new Map();
  const visit = (node) => {
    if (ts.isIdentifier(node) && isLexical(node)) {
      const { parent } = node;
      const symbol = ts.isShorthandPropertyAssignment(parent)
        ? checker.getShorthandAssignmentValueSymbol(parent)
        : ts.isExportSpecifier(parent)
          ? checker.getExportSpecifierLocalTargetSymbol(parent)
          : checker.getSymbolAtLocation(node);
      names.set(node.getStart(), { node, symbol, binding: binding(symbol) });
    }
    ts.forEachChild(node, visit);
  };
  visit(file);
  const problems = file.bindDiagnostics.map(
    ({ code, start, length }) =>
      `${code} ${file.text.slice(start, start + length)}`,
  );
  return { names, problems };
}

function countRepeats(file) {
  let count = 0;
  const visit = (node) => {
    if (ts.isArrayLiteralExpression(node)) {
      const keys = node.elements.map((e) => identify(e)?.key).filter(Boolean);
      count += keys.length - new Set(keys).size;
    }
    ts.forEachChild(node, visit);
  };
  visit(file);
  return count;
}

function newLines(base, side) {
  const [before, after] = [base, side].map((f) => f.text.split("\n"));
  const kept = new Set(align(before, after, false));
  return new Set(after.keys().filter((line) => !kept.has(line)));
}

function readAccess(node) {
  let access = node;
  let path = "";
  let dynamic = false;
  while (
    ts.isAccessExpression(access.parent) &&
    access.parent.expression === access
  ) {
    access = access.parent;
    const key = ts.isPropertyAccessExpression(access)
      ? access.name.text
      : ts.isStringLiteralLike(access.argumentExpression)
        ? access.argumentExpression.text
        : primitive(access.argumentExpression);
    if (key === undefined) dynamic = true;
    if (!dynamic) path += "." + JSON.stringify(key);
  }
  const written =
    ts.isWriteAccess(access) || ts.isDeleteExpression(access.parent);
  return { path, written };
}

function checkUses([left, right]) {
  const within = (path, other) => `${other}.`.startsWith(`${path}.`);
  for (const [symbol, uses] of left)
    for (const one of uses)
      for (const two of right.get(symbol) ?? [])
        check(
          !(one.written || two.written) ||
            !(within(one.path, two.path) || within(two.path, one.path)),
          `One TypeScript change sets ${symbol.name}, which the other uses`,
        );
}

function checkNames(files, merged, pieces) {
  const sides = files.map(resolveNames);
  const { names, problems } = resolveNames(merged);
  const known = new Set([...sides[1].problems, ...sides[2].problems]);
  check(
    problems.every((problem) => known.has(problem)),
    "TypeScript changes leave a repeated name or unreachable code",
  );
  const added = [1, 2].map((side) => newLines(files[0], files[side]));
  const uses = [new Map(), new Map()];
  let index = 0;
  for (const [position, { node, symbol, binding: actual }] of [...names].sort(
    ([a], [b]) => a - b,
  )) {
    while (pieces[index].end <= position) index++;
    const { start, at } = pieces[index];
    const places = [0, 1, 2].map((side) =>
      at[side] === undefined ? undefined : at[side] + position - start,
    );
    const [base, left, right] = sides.map(
      (side, i) => side.names.get(places[i])?.binding,
    );
    const agreed =
      places[1] === undefined ||
      left === actual ||
      (places[0] !== undefined && left === base);
    const accepted =
      places[2] === undefined ||
      right === actual ||
      (places[0] !== undefined && right === base);
    check(
      agreed && accepted && [left, right].includes(actual),
      `One TypeScript change alters what ${node.text} refers to in the other`,
    );
    const only = places[1] === undefined ? 2 : 1;
    if (!symbol || places[3 - only] !== undefined) continue;
    const { line } = files[only].getLineAndCharacterOfPosition(places[only]);
    if (!added[only - 1].has(line)) continue;
    const used = uses[only - 1];
    if (!used.has(symbol)) used.set(symbol, []);
    used.get(symbol).push(readAccess(node));
  }
  checkUses(uses);
}

function findHelpers(files) {
  const all = files.map((file) => {
    const found = new Map();
    for (const node of file.statements) {
      const helper =
        ts.isImportDeclaration(node) || ts.isFunctionDeclaration(node);
      for (const name of declared(node)) found.set(name, helper);
    }
    return found;
  });
  for (const [side, file] of files.entries()) {
    const others = all.filter((_, i) => i !== side);
    const own = [...all[side]].filter(
      ([name, helper]) => helper && !others.some((names) => names.has(name)),
    );
    helpers.set(file, new Set(own.map(([name]) => name)));
  }
}

function merge(files) {
  findHelpers(files);
  const { text, pieces, nodes } = flatten(mergeNode(files));
  const merged = parse(files[0].fileName, text);
  const found = new Set();
  const visit = (node) => {
    found.add(`${node.kind} ${begin(node)} ${node.end}`);
    ts.forEachChild(node, visit);
  };
  visit(merged);
  check(nodes.every((node) => found.has(node)));
  checkNames(files, merged, pieces);
  const [base, left, right] = files.map(countRepeats);
  check(
    countRepeats(merged) <= Math.max(left, right, left + right - base),
    "Both TypeScript changes add the same array entry",
  );
  return text;
}

const results = [];
for (const [path, sources] of JSON.parse(fs.readFileSync(0, "utf8"))) {
  try {
    const nodes = sources.map((source) => parse(path, source));
    if (nodes.length === 3) results.push([path, merge(nodes)]);
  } catch (error) {
    process.stderr.write(`${error.message} in ${path}\n`);
    process.exitCode = 1;
    break;
  }
}
process.stdout.write(JSON.stringify(results));
