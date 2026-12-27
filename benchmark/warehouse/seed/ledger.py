from copy import deepcopy


class Invalid(ValueError):
    pass


def require(condition):
    if not condition:
        raise Invalid("invalid command")


def fields(record, *names):
    require(type(record) is dict and record.keys() == set(names))


def command(event, *names):
    fields(event, "id", "op", "day", *names)


def label(value):
    require(type(value) is str and value.strip())
    return value


def positive(value):
    require(type(value) is int and value > 0)
    return value


def available(state, site, sku, lot):
    row = state["lots"].get((site, sku, lot))
    if not row or row["expiry"] <= state["day"]:
        return 0
    reserved = sum(
        units
        for hold in state["holds"].values()
        if (hold["site"], hold["sku"]) == (site, sku)
        for name, units in hold["parts"]
        if name == lot
    )
    return row["qty"] - reserved


def receive(state, event):
    command(event, "site", "sku", "lot", "expiry", "qty")
    key = tuple(label(event[k]) for k in ("site", "sku", "lot"))
    expiry = positive(event["expiry"])
    require(expiry > state["day"])
    row = state["lots"].setdefault(key, {"expiry": expiry, "qty": 0})
    require(row["expiry"] == expiry)
    row["qty"] += positive(event["qty"])


def identical(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(identical(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(identical(x, y) for x, y in zip(a, b))
    return a == b


class Ledger:
    def __init__(self, initial=None):
        self._state = deepcopy(initial) if initial is not None else {
            "day": 0, "lots": {}, "holds": {}, "shipments": {}
        }
        self._events = {}

    def snapshot(self):
        return deepcopy(self._state)

    def history(self):
        return deepcopy(list(self._events.values()))

    def apply(self, event):
        require(type(event) is dict)
        key = label(event.get("id"))
        if key in self._events:
            require(identical(event, self._events[key]))
            return False
        op = label(event.get("op"))
        day = event.get("day")
        require(type(day) is int and day >= self._state["day"])
        draft = self.snapshot()
        draft["day"] = day
        draft["holds"] = {
            order: hold for order, hold in draft["holds"].items() if hold["until"] > day
        }
        if op == "tick":
            command(event)
        else:
            handler = receive if op == "receive" else HANDLERS.get(op)
            require(handler is not None)
            handler(draft, deepcopy(event))
        self._events[key] = deepcopy(event)
        self._state = draft
        return True

    @classmethod
    def replay(cls, events, initial=None):
        ledger = cls(initial)
        for event in events:
            ledger.apply(event)
        return ledger


HANDLERS = {}
