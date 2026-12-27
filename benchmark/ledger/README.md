# Ten independent editors

Use Node 26, Python 3.12+, Git and a same-volume Layer installation with TypeScript available. All data is synthetic. The test runs a local HTTP server on an ephemeral loopback port and uses SQLite. It makes no calls to an external identity provider. The service supplies token validation, the transaction boundary and a local dependency. Each worker implements its own authorization rules, SQL migration, request deduplication and balance operation.

Run from the Layer root with a new trial directory.

```sh
mkdir -p .lab/tmp-tests
export TMPDIR="$PWD/.lab/tmp-tests"
python3 benchmark/ledger/trial.py .lab/ledger
python3 benchmark/ledger/storage.py .lab/ledger
python3 benchmark/ledger/score.py .lab/ledger --replay
```

The storage probe uses filefrag on Linux and APFS clone identifiers on macOS. It checks the compiler file in all ten independent dependency folders against the original. It does not measure overall disk use.

For the live run, register the ten printed roots as separate local T3 projects. Give each agent the role matching its directory, the same SPEC.md and the same base. Each edits only features.ts using its normal relative editor tool and runs the supplied typecheck. No manual assistance or retries. Archive their first final files as evidence/ledger/submissions/ROLE.ts in a separate test distribution, preserving historical evidence. Omit --replay. The scorer compares each file against the archived input, checkpoints all ten, invokes all submissions concurrently, checks the original project and compares default Git merges for every pair. Layer serializes acceptance. The order can differ between hosts.

The scorer requires the accepted tree to pass its external checks again for Git delivery. It tests a real local branch and PR plan in the disposable source repository. It never pushes or opens a PR.

On Linux, `LC_ALL=C benchmark/ledger/full-disk.sh` fills a private 8 MiB tmpfs inside an unprivileged mount namespace. It checks the mount type and device before writing at most 8 MiB plus one block. The test verifies the old revision, frees the bounded allocation and retries the saved change. Both platforms also exercise SQLite's page limit and injected checkpoint errors in the recovery suite.
