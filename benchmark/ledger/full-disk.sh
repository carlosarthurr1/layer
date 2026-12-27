#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
export PATH="$PWD/bin:$PATH"
mkdir -p .lab
trial=$(mktemp -d "$PWD/.lab/full.XXXXXXXX")
trap 'rm -rf -- "$trial"' EXIT
cd "$trial"
mkdir bounded seed
git -C seed init -q
echo original > seed/value
git -C seed add value
git -C seed -c user.name=Trial -c user.email=trial@example.org commit -qm base
unshare -Urmpf --kill-child --mount-proc --propagation private -- sh -eu <<'INNER'
mount -t tmpfs -o size=8M tmpfs bounded
test "$(stat -f -c %T bounded)" = tmpfs
test "$(stat -c %d bounded)" != "$(stat -c %d .)"
export LAYER_HOME="$PWD/bounded/state"
cp -R seed bounded/seed
layer init bounded/seed -- test -s value
layer start writer update
layer run writer -- sh -ec 'echo saved > value'
before=$(layer verify)
if dd if=/dev/zero of=bounded/filler bs=4096 count=2049 2>dd.log; then exit 1; fi
grep -i 'no space left' dd.log
if layer submit writer >failed.log 2>&1; then exit 1; fi
cat failed.log
rm bounded/filler
test "$before" = "$(layer verify)"
layer recover writer
layer doctor
layer submit writer
test "$(layer preview -- cat value)" = saved
test "$(cat bounded/seed/value)" = original
layer verify
echo "Recovered checkpoint and verified accepted data after real ENOSPC"
INNER
