# Warehouse ledger

Implement only your assigned section in `ledger.py` using Python 3.12. Keep all existing code intact except the final registry. Insert your new top-level functions immediately before it. Give helpers your section's prefix to avoid collisions. Keep `HANDLERS` as one literal dictionary at EOF with one string key per assigned operation and a named function as each value. No new imports, files, globals or dependencies on another section's functions.

## Contract

`Ledger(initial=None)` accepts a trusted opening snapshot, including existing holds and shipments. Its history starts empty. `apply(event)` returns True on commit. Reusing an id with identical content returns False even after time advances. Other reuse raises `Invalid`. Rejections change nothing. `history()` and `snapshot()` return independent copies. `Ledger.replay(events, initial=None)` rebuilds from that same opening balance.

Each handler takes `(state, event)`, mutates only the draft state and raises `Invalid` for every invalid command. The ledger handles retries, copies, time and rollback. Every event is a dict with exactly `id`, `op`, `day` plus the fields listed below. The ledger checks those three values and dispatches by op. Use `command(event, *names)` for the exact field set and `fields(record, *names)` for nested dicts. Use `label` for every identifier (nonblank string, preserved verbatim), `positive` for quantities and deadlines (positive int, excluding bool), and `require` for other conditions.

Days are nonnegative integers and never decrease. Before each new command the ledger sets the day and removes holds with `until <= day`. A lot expires at the start of its expiry day. Keep expired and zero rows forever. The existing `tick` has no extra fields. `receive` adds `qty` at `site, sku, lot` with future `expiry` matching any existing row.

An example snapshot after shipping two units follows.

```python
{
    "day": 3,
    "lots": {("A", "tea", "x"): {"expiry": 7, "qty": 5}},
    "holds": {"o": {"site": "A", "sku": "tea", "until": 6, "parts": [("x", 3)]}},
    "shipments": {"p": {"site": "A", "sku": "tea", "parts": [("x", 2)], "returned": 0}},
}
```

These are the only fields. Lot keys are tuples. Physical qty includes held units. `available(state, site, sku, lot)` excludes active holds and returns zero for expired or missing lots. Parts are ordered lists of unique (lot, positive quantity) tuples. Remove exhausted parts and empty holds. Keep shipment parts unchanged forever. Event ids, order names and shipment names have independent namespaces.

## holds

- `hold` takes `order, site, sku, qty, until`. Reject an active order anywhere or a deadline at or before today. An inactive order name can be reused. Reserve exactly qty available units at that site and SKU. Only lots with expiry **at least** until qualify. Use earliest expiry first, breaking ties by ascending lot string. Split across lots as needed. Reject shortages. Store the hold in allocation order.
- `release` takes `order, qty`. Remove exactly qty from the tail of that active hold, working backwards across parts. Reject unknown orders and excess quantities. Neither operation changes physical stock.

## shipping

- `ship` takes `order, shipment, qty`. Require an active hold and a globally unused shipment name. Consume exactly qty from the front of the hold across parts, reducing physical stock on those same lots. Reject excess. Record just the units picked, in pick order, with returned set to 0. Leave any unshipped remainder reserved.
- `return` takes `shipment, qty`. Restore exactly qty to the original site, SKU and lots in reverse pick order, skipping units already returned. Increase the cumulative returned count. Reject unknown shipments and excess returns. Accept returns even after expiry. Never recreate a hold or remove a shipment.

## transfers

- `transfer` takes `moves`, a nonempty list of dicts each with exactly `src, dst, sku, lot, qty`. Source and destination must differ on each line. Move physical stock preserving SKU, lot and expiry. Create missing destination rows. All incoming expiries must agree with each other and any existing destination row, even an empty one.
- Validate the batch as a whole. Total outbound per source lot must fit its available stock **before any moves**. Duplicate lines add up. Incoming units cannot fund outgoing moves. Allow cycles that meet those rules. Reject an invalid batch in full. Preserve holds and shipments.
