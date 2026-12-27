#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
mkdir -p .lab
run=$(mktemp -d "$PWD/.lab/replay.XXXXXXXX")
trap 'rm -rf -- "$run"' EXIT
export LAYER_HOME="$run/warehouse/state"
python3 benchmark/trial.py prepare "$run/warehouse"
for role in holds shipping transfers; do
    bin/layer run "$role" -- git apply - < "evidence/trial-1/$role.patch"
    bin/layer submit "$role"
done
python3 benchmark/trial.py score "$run/warehouse"
bin/layer start later "Read the accepted ledger"
bin/layer run later -- python3 -B "$PWD/benchmark/warehouse/check.py" holds shipping transfers
test -z "$(bin/layer diff later)"
export LAYER_HOME="$run/shop/state"
python3 benchmark/units/retail.py original "$run/shop"
bin/layer run storage -- git apply - < evidence/retail/storage.patch
bin/layer run receipts -- git apply - < evidence/retail/before-sync.patch
bin/layer submit storage
if bin/layer submit receipts > "$run/rejection" 2>&1; then
    echo "Expected the incorrect receipt to be rejected" >&2
    exit 1
fi
grep -F '1900.00' "$run/rejection"
bin/layer verify
bin/layer sync receipts
bin/layer run receipts -- git apply --include=receipt.py -R - < evidence/retail/before-sync.patch
bin/layer run receipts -- git apply --include=receipt.py - < evidence/retail/receipts.patch
bin/layer submit receipts
bin/layer verify
echo "Replay passed"
