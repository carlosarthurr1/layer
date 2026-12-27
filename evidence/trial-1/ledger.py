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


def hold(state, event):
    command(event, "order", "site", "sku", "qty", "until")
    order = label(event["order"])
    site = label(event["site"])
    sku = label(event["sku"])
    remaining = positive(event["qty"])
    until = positive(event["until"])
    require(order not in state["holds"] and until > state["day"])

    eligible = sorted(
        (row["expiry"], lot)
        for (location, product, lot), row in state["lots"].items()
        if location == site and product == sku and row["expiry"] >= until
    )
    parts = []
    for _, lot in eligible:
        units = min(remaining, available(state, site, sku, lot))
        if units > 0:
            parts.append((lot, units))
            remaining -= units
        if remaining == 0:
            break
    require(remaining == 0)
    state["holds"][order] = {"site": site, "sku": sku, "until": until, "parts": parts}


def release(state, event):
    command(event, "order", "qty")
    order = label(event["order"])
    remaining = positive(event["qty"])
    require(order in state["holds"])
    parts = state["holds"][order]["parts"]
    while remaining:
        require(parts)
        lot, units = parts.pop()
        if units > remaining:
            parts.append((lot, units - remaining))
            break
        remaining -= units
    if not parts:
        del state["holds"][order]


def shipping_ship(state, event):
    command(event, "order", "shipment", "qty")
    order = label(event["order"])
    shipment = label(event["shipment"])
    remaining = positive(event["qty"])
    require(order in state["holds"] and shipment not in state["shipments"])
    hold = state["holds"][order]
    site, sku = hold["site"], hold["sku"]
    picked = []
    reserved = []
    for lot, units in hold["parts"]:
        take = min(remaining, units)
        if take:
            picked.append((lot, take))
            state["lots"][site, sku, lot]["qty"] -= take
            remaining -= take
        if units > take:
            reserved.append((lot, units - take))
    require(remaining == 0)
    if reserved:
        hold["parts"] = reserved
    else:
        del state["holds"][order]
    state["shipments"][shipment] = {
        "site": site, "sku": sku, "parts": picked, "returned": 0
    }


def shipping_return(state, event):
    command(event, "shipment", "qty")
    shipment = label(event["shipment"])
    qty = positive(event["qty"])
    require(shipment in state["shipments"])
    record = state["shipments"][shipment]
    site, sku = record["site"], record["sku"]
    skip = record["returned"]
    remaining = qty
    for lot, units in reversed(record["parts"]):
        if skip >= units:
            skip -= units
            continue
        restore = min(remaining, units - skip)
        skip = 0
        state["lots"][site, sku, lot]["qty"] += restore
        remaining -= restore
        if not remaining:
            break
    require(remaining == 0)
    record["returned"] += qty


def transfer(state, event):
    command(event, "moves")
    moves = event["moves"]
    require(type(moves) is list and moves)
    lots = state["lots"]
    outbound = {}
    incoming = {}
    for move in moves:
        fields(move, "src", "dst", "sku", "lot", "qty")
        src, dst, sku, lot = (label(move[k]) for k in ("src", "dst", "sku", "lot"))
        require(src != dst)
        qty = positive(move["qty"])
        source = (src, sku, lot)
        destination = (dst, sku, lot)
        require(source in lots)
        outbound[source] = outbound.get(source, 0) + qty
        expiry = lots[source]["expiry"]
        if destination in lots:
            require(lots[destination]["expiry"] == expiry)
        row = incoming.setdefault(destination, {"expiry": expiry, "qty": 0})
        require(row["expiry"] == expiry)
        row["qty"] += qty

    for source, qty in outbound.items():
        require(qty <= available(state, *source))
    for source, qty in outbound.items():
        lots[source]["qty"] -= qty
    for destination, row in incoming.items():
        if destination in lots:
            lots[destination]["qty"] += row["qty"]
        else:
            lots[destination] = row


HANDLERS = {"hold": hold, "release": release,"ship": shipping_ship, "return": shipping_return,"transfer": transfer}
