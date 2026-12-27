import ast
from collections import Counter
from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from random import Random
import sys


TASKS = {"holds": {"hold", "release"}, "shipping": {"ship", "return"},
         "transfers": {"transfer"}}
counts = Counter()
context = "loading ledger.py"


def ensure(condition, message):
    if not condition:
        raise AssertionError(message)


def same(actual, expected, path="result"):
    ensure(type(actual) is type(expected), f"{path}: {actual!r} should be {expected!r}")
    if isinstance(expected, dict):
        ensure(actual.keys() == expected.keys(),
               f"{path}: keys {list(actual)} should be {list(expected)}")
        for key in expected:
            same(actual[key], expected[key], f"{path}[{key!r}]")
    elif isinstance(expected, (list, tuple)):
        ensure(len(actual) == len(expected), f"{path}: {actual!r} should be {expected!r}")
        for i, value in enumerate(expected):
            same(actual[i], value, f"{path}[{i}]")
    else:
        ensure(actual == expected, f"{path}: {actual!r} should be {expected!r}")


def load(selected):
    path = Path.cwd() / "ledger.py"
    tree = ast.parse(path.read_text())
    original=ast.parse((Path(__file__).parent/"seed"/"ledger.py").read_text()).body[:-1]
    ensure([ast.dump(node) for node in tree.body[:len(original)]] == [ast.dump(node) for node in original], "starter changed")
    ensure(all(isinstance(node, ast.FunctionDef) for node in tree.body[len(original):-1]),"unexpected top-level declaration")
    registry = tree.body[-1]
    ensure(isinstance(registry, ast.Assign) and len(registry.targets) == 1
           and isinstance(registry.targets[0], ast.Name)
           and registry.targets[0].id == "HANDLERS" and isinstance(registry.value, ast.Dict),
           "expected literal HANDLERS dictionary at EOF")
    names = [ast.literal_eval(k) for k in registry.value.keys]
    wanted = set().union(*(TASKS[t] for t in selected))
    ensure(set(names) == wanted and len(names) == len(wanted),
           f"expected handlers {sorted(wanted)}, found {names}")
    functions = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    for fn in registry.value.values:
        ensure(isinstance(fn, ast.Name) and fn.id in functions, "expected top-level handler")
    spec = spec_from_file_location("ledger", path)
    module = module_from_spec(spec)
    sys.modules["ledger"] = module
    spec.loader.exec_module(module)
    ensure(set(module.HANDLERS) == wanted, "runtime registry mismatch")
    return module


def empty():
    return dict(day=0, lots={}, holds={}, shipments={})


def total(state):
    units = Counter()
    for (_, sku, lot), row in state["lots"].items():
        units[sku, lot] += row["qty"]
    for shipment in state["shipments"].values():
        remaining = sum(q for _, q in shipment["parts"]) - shipment["returned"]
        for lot, qty in shipment["parts"]:
            units[shipment["sku"], lot] += min(remaining, qty)
            remaining -= min(remaining, qty)
    return units


class Trace:
    def __init__(self, initial=None):
        self.opening = deepcopy(initial)
        self.expected = deepcopy(initial) if initial is not None else empty()
        self.book = ledger.Ledger(initial)
        if initial is not None:
            same(initial, self.expected)
            initial.clear()
        self.log = []
        self.units = total(self.expected)
        self.verify()

    def verify(self):
        actual = self.book.snapshot()
        same(actual, self.expected, "snapshot")
        same(self.book.history(), self.log, "history")
        ensure(total(actual) == self.units, "units lost or created")
        counts["balances"] += 1

    def send(self, event, result=True):
        global context
        context = f"trace {counts['traces']} step {len(self.log)} {event!r}"
        supplied = deepcopy(event)
        try:
            actual = self.book.apply(supplied)
        except ledger.Invalid:
            ensure(result is None, "valid command rejected")
            counts["rejected"] += 1
        else:
            ensure(result is not None, "invalid command accepted")
            same(actual, result)
            if result:
                self.log.append(deepcopy(event))
                self.expected["day"] = event["day"]
                if event["op"] == "receive":
                    self.units[event["sku"], event["lot"]] += event["qty"]
                counts[event["op"]] += 1
            else:
                counts["retries"] += 1
        same(supplied, event, "input")
        if "moves" in supplied and isinstance(supplied["moves"], list):
            for move in supplied["moves"]:
                if isinstance(move, dict):
                    move.clear()
        supplied.clear()
        self.verify()

    def event(self, op, **payload):
        return dict(id=str(len(self.log)), op=op, day=self.expected["day"], **payload)

    def bad(self, op, **payload):
        self.send(self.event(op, **payload), None)

    def malformed(self, op, **payload):
        good = self.event(op, **payload)
        self.send(dict(good, extra=0), None)
        for key, value in payload.items():
            self.send({k: v for k, v in good.items() if k != key}, None)
            for wrong in ([0, -1, True, 1.0, "1"] if type(value) is int else [" ", [], 1]):
                self.send(dict(good, **{key: wrong}), None)

    def receive(self, site, sku, lot, expiry, qty):
        row = self.expected["lots"].setdefault((site, sku, lot), dict(expiry=expiry, qty=0))
        row["qty"] += qty
        self.send(self.event("receive", site=site, sku=sku, lot=lot, expiry=expiry, qty=qty))

    def tick(self, day, *expired):
        for order in expired:
            del self.expected["holds"][order]
        self.send(dict(self.event("tick"), day=day))

    def finish(self, rng):
        global context
        retries = self.log.copy()
        rng.shuffle(retries)
        for event in retries:
            self.send(dict(reversed(event.items())), False)
        context = "replay and snapshot isolation"
        stream = deepcopy(self.log + retries)
        opening = deepcopy(self.opening)
        copy = ledger.Ledger.replay(iter(stream), opening)
        same(stream, self.log + retries)
        same(opening, self.opening)
        same(copy.snapshot(), self.expected)
        same(copy.history(), self.log)
        history = self.book.history()
        history[0].clear()
        state = self.book.snapshot()
        for table in ("holds", "shipments", "lots"):
            for row in state[table].values():
                row.clear()
        self.verify()
        counts["traces"] += 1


def baseline():
    t = Trace()
    receipt = dict(site="X", sku="Y", lot="Z", expiry=5, qty=1)
    t.malformed("receive", **receipt)
    t.receive("X", "Y", "Z", 5, 1)
    for delta in [dict(qty=True), dict(qty=1.0), dict(day=False), dict(op="tick")]:
        t.send(dict(t.log[0], **delta), None)
    for change in [dict(day=-1), dict(day=True), dict(day=5), dict(expiry=4),
                   dict(op="unknown"), dict(id=" "), dict(id=[])]:
        t.send(dict(t.event("receive", **receipt), **change), None)
    t.receive("X", "Y", "Z", 5, 3)
    t.tick(5)
    t.send(dict(t.event("tick"), day=4), None)
    same(ledger.available(t.book.snapshot(), "X", "Y", "Z"), 0)
    t.finish(Random(1))


def move(src, dst, sku, lot, qty):
    return dict(src=src, dst=dst, sku=sku, lot=lot, qty=qty)


def transfers(t, sku, c, rng, thorough):
    lots = t.expected["lots"]
    line = move("A", "B", sku, c, 2)
    back = move("B", "A", sku, c, 1)
    if thorough:
        t.malformed("transfer", moves=[line])
        for bad in [None, [], [None], (line,), [dict(line, extra=True)]]:
            t.bad("transfer", moves=bad)
        for key in line:
            t.bad("transfer", moves=[{k: v for k, v in line.items() if k != key}])
            for value in ([True, -1, 0, 1.5, "1"] if key == "qty" else [[], " ", 0]):
                t.bad("transfer", moves=[line, dict(line, **{key: value})])
    for change in [dict(dst="A"), dict(src="missing"), dict(qty=5), dict(dst="D")]:
        t.bad("transfer", moves=[back, dict(line, **change)])
    t.bad("transfer", moves=[line, line, dict(line, qty=1)])
    t.bad("transfer", moves=[line, dict(back, qty=3)])
    t.bad("transfer", moves=[dict(line, dst="N"), dict(line, src="D", dst="N")])
    batch = [line, dict(line), back]
    rng.shuffle(batch)
    lots["A", sku, c]["qty"] = 2
    lots["B", sku, c]["qty"] = 5
    event = t.event("transfer", moves=batch)
    t.send(event)
    t.send(dict(event, moves=[dict(back, qty=True) if m == back else m for m in batch]), None)
    lots["B", sku, c]["qty"] = 0
    lots["N", sku, c] = dict(expiry=10, qty=5)
    t.send(t.event("transfer", moves=[move("B", "N", sku, c, 5)]))
    t.bad("transfer", moves=[move("D", "B", sku, c, 1)])


def scenario(selected, rng, index):
    holds, shipping, moving = (task in selected for task in TASKS)
    sku = f"tea:{index}"
    x, y = sorted(rng.sample(["Z", "a", "10", "2", "β", "A"], 2))
    c = "0-last"
    blocked = rng.randint(1, 7)
    first, second = rng.randint(2, 8), rng.randint(2, 8)
    qty = first + second + 1
    rows = [
        ("A", sku, y, 8, second), ("A", sku, x, 8, first + blocked),
        ("A", sku, c, 10, 5), ("A", sku, "early", 6, 100),
        ("A", "other", x, 8, 41), ("B", sku, x, 8, 25),
        ("B", sku, c, 10, 2), ("D", sku, c, 11, 6)
    ]
    rng.shuffle(rows)
    rival = dict(site="A", sku=sku, until=8, parts=[(x, blocked)])
    main = dict(site="A", sku=sku, until=8, parts=[(x, first), (y, second), (c, 1)])
    if holds:
        t = Trace()
        for row in rows:
            t.receive(*row)
        t.tick(2)
        t.expected["holds"]["r"] = rival
        t.send(t.event("hold", order="r", site="A", sku=sku, qty=blocked, until=8))
    else:
        initial = dict(day=2, holds={"r": rival, "o": main}, shipments={},
                       lots={(s, k, l): dict(expiry=e, qty=q) for s, k, l, e, q in rows})
        t = Trace(initial)
    state = t.expected
    lots, orders, shipped = state["lots"], state["holds"], state["shipments"]
    request = dict(order="o", site="A", sku=sku, qty=qty, until=8)
    if holds:
        if index == 0:
            t.malformed("hold", **request)
            t.malformed("release", order="r", qty=1)
        for change in [dict(qty=qty + 5), dict(until=2), dict(until=11),
                       dict(site="X"), dict(sku="X"), dict(order="r", site="B", qty=1)]:
            t.bad("hold", **dict(request, **change))
        orders["o"] = dict(main, parts=[(x, first), (y, second), (c, 3)])
        t.send(t.event("hold", **dict(request, qty=qty + 2)))
        t.bad("release", order="o", qty=qty + 3)
        t.bad("release", order="missing", qty=1)
        orders["o"]["parts"] = [(x, first), (y, second - 1)]
        t.send(t.event("release", order="o", qty=4))
        del orders["o"]
        t.send(t.event("release", order="o", qty=qty - 2))
        orders["o"] = main
        t.send(t.event("hold", **request))
    same(ledger.available(t.book.snapshot(), "A", sku, x), 0)
    t.send(dict(t.event("bad"), day=8), None)
    if moving:
        t.bad("transfer", moves=[move("A", "B", sku, x, 1)])
    if shipping:
        if index == 0:
            t.malformed("ship", order="o", shipment="o", qty=1)
        t.bad("ship", order="o", shipment="o", qty=qty + 1)
        t.bad("ship", order="missing", shipment="o", qty=1)
        lots["A", sku, x]["qty"] = blocked
        lots["A", sku, y]["qty"] = second - 1
        orders["o"]["parts"] = [(y, second - 1), (c, 1)]
        shipped["o"] = dict(site="A", sku=sku, parts=[(x, first), (y, 1)], returned=0)
        t.send(t.event("ship", order="o", shipment="o", qty=first + 1))
        t.bad("ship", order="r", shipment="o", qty=1)
        if index == 0:
            t.malformed("return", shipment="o", qty=1)
        t.bad("return", shipment="missing", qty=1)
        t.bad("return", shipment="o", qty=first + 2)
    if moving:
        transfers(t, sku, c, rng, index == 0)
    if shipping:
        lots["A", sku, y]["qty"] = 0
        lots["A", sku, c]["qty"] -= 1
        del orders["o"]
        shipped["p"] = dict(site="A", sku=sku, parts=[(y, second - 1), (c, 1)], returned=0)
        t.send(t.event("ship", order="o", shipment="p", qty=second))
        lots["A", sku, y]["qty"] = 1
        lots["A", sku, x]["qty"] += 1
        shipped["o"]["returned"] = 2
        t.send(t.event("return", shipment="o", qty=2))
        t.bad("return", shipment="o", qty=first)
        if moving:
            lots["A", sku, x]["qty"] -= 1
            lots["B", sku, x]["qty"] += 1
            t.send(t.event("transfer", moves=[move("A", "B", sku, x, 1)]))
        if holds:
            orders["o"] = dict(site="A", sku=sku, until=7, parts=[(y if moving else x, 1)])
            t.send(t.event("hold", **dict(request, qty=1, until=7)))
            t.bad("ship", order="o", shipment="p", qty=1)
    if holds and moving:
        orders["dest"] = dict(site="N", sku=sku, until=9, parts=[(c, 4)])
        t.send(t.event("hold", order="dest", site="N", sku=sku, qty=4, until=9))
        t.bad("transfer", moves=[move("N", "A", sku, c, 2)])
        if shipping:
            lots["N", sku, c]["qty"] = 3
            orders["dest"]["parts"] = [(c, 2)]
            shipped["remote"] = dict(site="N", sku=sku, parts=[(c, 2)], returned=0)
            t.send(t.event("ship", order="dest", shipment="remote", qty=2))
        orders["dest"]["parts"] = [(c, 1)]
        t.send(t.event("release", order="dest", qty=1 if shipping else 3))
        outbound = 2 if shipping else 4
        lots["N", sku, c]["qty"] = 1
        lots["A", sku, c]["qty"] += outbound
        t.send(t.event("transfer", moves=[move("N", "A", sku, c, outbound)]))
        t.send(dict(t.event("transfer", moves=[move("N", "A", sku, c, 2)]), day=9), None)
    t.tick(8, *(order for order in orders if order != "dest"))
    if holds:
        t.bad("release", order="r", qty=1)
    if moving:
        t.bad("transfer", moves=[move("A", "B", sku, x, 1)])
    if shipping:
        t.bad("ship", order="r", shipment="late", qty=1)
        lots["A", sku, x]["qty"] += first - 1
        shipped["o"]["returned"] = first + 1
        t.send(t.event("return", shipment="o", qty=first - 1))
        t.bad("return", shipment="o", qty=1)
        lots["A", sku, c]["qty"] += 1
        lots["A", sku, y]["qty"] += second - 1
        shipped["p"]["returned"] = second
        t.send(t.event("return", shipment="p", qty=second))
    if holds and moving:
        t.tick(9, "dest")
        if shipping:
            lots["N", sku, c]["qty"] = 3
            shipped["remote"]["returned"] = 2
            t.send(t.event("return", shipment="remote", qty=2))
        t.bad("transfer", moves=[move("B", "A", sku, c, 1)])
    t.finish(rng)


if __name__ == "__main__":
    args = sys.argv[1:]
    selected = set(args)
    if selected - TASKS.keys() or len(selected) != len(args):
        sys.exit("usage: check.py [holds] [shipping] [transfers] in any order, once each")
    sys.dont_write_bytecode = True
    try:
        ledger = load(selected)
        baseline()
        if selected:
            rng = Random(15873)
            for index in range(12):
                scenario(selected, rng, index)
    except Exception as exc:
        sys.exit(f"FAIL {context}: {type(exc).__name__}: {exc}")
    print("PASS", "+".join(sorted(selected)) or "base",
          " ".join(f"{key}={value}" for key, value in sorted(counts.items())))
