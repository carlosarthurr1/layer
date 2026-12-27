# Layer measurements

## One tracked file across ten editor folders

I wanted to know what happened to a large file that none of the agents needed to edit. I put a 32 MiB file of random bytes and a small Python module in a fresh Git repository. On the same Linux machine and Btrfs filesystem, I made ten ordinary Git worktrees and opened ten Layer editor folders at that commit. Every folder got its own edit to the Python module. There were no dependency installs or builds.

All twenty folders showed a full 32 MiB file. I compared the actual data blocks with the original file, since adding up file sizes would count shared data repeatedly.

| Additional storage for that file across ten folders | Git worktrees | Layer editor folders |
| --- | ---: | ---: |
| Only the Python module changed | 320 MiB | 0 bytes |
| One writer then overwrote the first 16 bytes of the large file in place | 320 MiB | 4 KiB |

The other nine copies in each group and the original still matched byte for byte. Layer’s changed file had one new 4 KiB block and still shared the remaining 8,191 blocks. An editor that replaces the whole file can allocate far more. [Per-folder measurements after the edit](evidence/asset-blocks.txt)

**Scope.** These figures count only additional data blocks for that one file. They exclude the original, Git objects, Layer’s database, other files, metadata and build output. They cannot tell you the total disk space a project will save. Native Layer folders need a filesystem that can share blocks. Git worktrees on a different setup may also benefit from deduplication.

### How to check block sharing

The trial used Git 2.56.0, Layer 0.4.0, Linux 7.2.15 and Btrfs. From a new disposable repository on a supported volume, create the asset with `dd if=/dev/urandom of=asset.bin bs=1M count=32` and commit it alongside `routes.py`. Use `git worktree add --detach` with ten different paths and `HEAD`. From the original checkout, initialize Layer and use `layer start` and `layer open` for ten different sessions. Change only `routes.py` in each folder first.

Run `filefrag -sve -b4096` on the original asset and each editor’s asset. Confirm all files have distinct inodes and identical contents. For each group take the union of the physical block ranges, subtract the original file’s ranges and multiply the number of remaining blocks by 4,096. Run this on a single filesystem with fully allocated, uncompressed data. Skip the comparison if locations are unknown, encoded or still awaiting allocation.

For the second row, overwrite the first 16 bytes in just the first disposable folder in each group with `printf 'only in task one' | dd of=asset.bin conv=notrunc`. Repeat the measurement. In our run Git had 81,920 additional blocks both times. Layer went from zero to one.

## Release rehearsal

Version 0.4.0 passed 103 automated tests on Linux and an Apple silicon Mac mini. An initial macOS run correctly refused a checker that edited a tracked file but reported a different error from Linux. The revised test verifies the refusal and the contents of both saved versions. The runtime stayed the same.

We replayed two historical feature patches against a private 4,903-file application, once in each order on both platforms. Both jobs changed the same Python browser test and TypeScript check. Layer combined them locally without a model call. Both orders passed type checks and 635 feature checks across 13 tools. Each order produced the same Git tree on both machines. Changing the order changed only the two test scripts.

One order also went through a production build on each host. The build generated 209 pages. All 144 core tests and 29 offline browser checks passed. Dependencies were prepared separately, so this exercise does not establish automatic caching for that workspace layout. We used saved patches and no production services. The private inputs are excluded. Use the [public ledger replay](benchmark/ledger/README.md) to reproduce a same-file workload.

In separate live checks with synthetic examples, the optional Codex resolver combined two eligibility requirements and two text normalization steps. The external checkers rejected the one-sided results. An incompatible timeout change stayed blocked. A model can give a different answer on another run.

## Native editors and recovery, 27 December 2026

Ten independent T3 Codex agents on the Mac mini worked in separate Layer project roots. Their runs overlapped in batches. The assignments asked for native relative-path editing, strict compilation and no submissions or commits. Each started with the same TypeScript module and implemented one account operation, a SQLite migration and a handler registration. No agent received follow-up guidance. All ten changed only features.ts. The project directories had private Git indexes and branches, shared Git objects, and zero new Git worktrees. Registration through the Layer CLI was verified separately in the T3 project list on both hosts. Test projects were archived afterward.

All ten submissions launched together after editing stopped. Layer serialized acceptance. The Mac accepted all ten on the first attempt, with nine structural merges. Linux replayed the same ten files in another integration order and got the same result. T3 would not change the local child project from the parent thread. The Linux native edit check used a project-relative patch from this workspace. The ten live assignments ran only on the Mac.

The external checker ran strict compilation, applied each database migration twice and exercised 850 requests on each completed build. Of these, 846 exercised a local service dispatcher backed by SQLite, and four went through an ephemeral HTTP endpoint. Cases included tenant isolation, rejected credentials, role permissions, insufficient funds, replay, transfers and rollback. Token validation and the shared dependency were provided by the fixture. The test did not use a production account, database or external identity provider.

[Protocol](benchmark/ledger/README.md) · [Mac score](evidence/ledger/mac/score.json) · [Linux score](evidence/ledger/linux/score.json) · [Agent submissions](evidence/ledger/submissions)

Git's default automatic merge encountered conflicts on all 45 unordered pairs of original tips. This deliberately concentrated the work on the same declarations. This measures pairwise Git conflicts and two Layer integration orders. It does not show that worktrees fail to isolate edits or establish a general merge success rate.

For the 9,112,572-byte TypeScript compiler file in node_modules, all ten independent files shared source data on each host. Linux compared matching shared physical extents and the Mac compared APFS clone IDs. Separate cache tests wrote to dependency, output and cache files in one editor and checked the original and the second editor were unchanged. This measures data sharing for specific files. It does not imply zero metadata costs or deduplication of independently generated output.

[Linux storage probe](evidence/ledger/linux/storage.json) · [Mac storage probe](evidence/ledger/mac/storage.json)

In disposable repositories each host created a local branch, checked its parent and tree against the verified revision and generated the PR plan. No branch was pushed and no hosted PR was created. Process-kill tests covered edits and integration. SQLite's page limit and injected checkpoint errors exercised storage failures on both machines. Linux also ran out of space on an isolated 8 MiB tmpfs. The failed submission left the previous verified revision usable. After removing the filler, the original checkpoint passed a fresh submission. No power was cut to either machine.

[Linux disk-full log](evidence/ledger/linux/full-disk.log) · [Recovery](docs/recovery.md) · [Branch handoff](docs/delivery.md)

### Follow-up tests for 0.3.0

Both platforms passed 68 tests. Review caught four issues. The regression tests check a branch containing a force-added file and excluding a private file, reject stale verification after a local package changes, retain private dependencies and builds across commands, and exercise a protected tool followed by submission from its launcher. The live agent drafts stayed unchanged. After the cache key changed, we seeded the trial caches again from the clean originals and reran all 850 checks against each accepted revision.

A separate scripted TypeScript test used 12 writers on each host. Each run required 11 structural merges, passed strict compilation and 780 behavior checks, and left the source clean. The Linux pressure test initially hit a temporary filesystem quota while preparing its fixture. The rerun used a project-local temporary directory on Btrfs. That exposed a separate test harness issue. Git skipped archived patches when it found the parent repository. The audit now stops discovery at the temporary directory and reproduces all five recorded outcomes.

[Linux tests](evidence/ledger/linux/tested.log) · [Mac tests](evidence/ledger/mac/tested.log) · [Linux TypeScript](evidence/ledger/linux/registry.json) · [Mac TypeScript](evidence/ledger/mac/registry.json) · [Linux pressure](evidence/ledger/linux/pressure.log) · [Mac pressure](evidence/ledger/mac/pressure.log) · [Linux replay](evidence/ledger/linux/replay.log) · [Mac replay](evidence/ledger/mac/replay.log)

## Mac and TypeScript trial, 27 December 2026

Two fresh T3 Code agents on Linux and two on the Mac mini worked on the same initial CSV module in separate local trials. They had one submission each. Both agents on each machine had checkpointed their own edits before either submission was accepted. No messages, fixes or coordination came from the operator. All four first attempts passed.

Each pair appended two exported functions at the same spot. The [Linux journal](evidence/cross-platform/linux/journal.jsonl) and [Mac journal](evidence/cross-platform/mac/journal.jsonl) show the second submission used structural merging. Each exported result passed strict compilation and 69 CSV examples. In both arrival orders on each host, the exact tips conflicted under Git's default automatic merge and passed with Layer. Both pairs independently produced identical additions. These are repeated observations of one overlap pattern. A person or a custom Git merge driver could resolve the same conflict.

[Protocol](benchmark/CSV.md) · [Linux score](evidence/cross-platform/linux/score.json) · [Mac score](evidence/cross-platform/mac/score.json)

For a same-machine comparison, the old 0.1.0 merge routine and the 0.2.0 routine received those exact tips in both orders. The earlier routine returned an unresolved overlap four times across the two hosts. The new one combined the changes and passed the external checks four times. Only the merge routine of 0.1.0 was invoked on the Mac. That version had no Mac filesystem backend.

[Linux comparison](evidence/cross-platform/linux/comparison.log) · [Mac comparison](evidence/cross-platform/mac/comparison.log)

A separate scripted test used the full 81-file project tree, identical on both hosts. Two independent header functions at the end of the CSV module combined successfully. A competing implementation of one of those functions was rejected. The prior revision passed again and the original source stayed clean. The test exercised the CSV module, without building or deploying the rest of the application. The distribution omits the private source.

[Linux project check](evidence/cross-platform/linux/hub.log) · [Mac project check](evidence/cross-platform/mac/hub.log)

After the live trial, review and native testing exposed issues with competing class methods, signed numeric keys, tool selection and case changes in Mac paths. Regression tests cover the fixes. The final implementation also replayed the recorded TypeScript additions on both machines. The manifests beside each score describe the live build.

A second TypeScript test launched 12 scripted writers on each host, each adding a member to the same interface, a handler to the same object and a function at the same location. Each run required 11 structural merges. The combined result passed strict compilation and 780 behavior checks. A separate Python test ran 12 writers and 12 later readers on each platform. For the unchanged 8 MiB payload, the Mac checked matching APFS clone IDs across different file identities. Linux checked that no private upper directory contained that payload. Directory entries, changed blocks, Git objects and build outputs still use space. These checks do not measure total disk use or speed.

[Registry test](evidence/cross-platform/registry.py) · [Linux registry](evidence/cross-platform/linux/registry.log) · [Mac registry](evidence/cross-platform/mac/registry.log) · [Linux sharing](evidence/cross-platform/linux/pressure.log) · [Mac sharing](evidence/cross-platform/mac/pressure.log)

The Linux and macOS suites each passed 41 tests. These included an edit event observed before the command finished, private views, independent checks, failed-merge recovery, read-only source protection and TypeScript overlap cases. Linux checked ambiguous Mac names in isolation. The Mac exercised the conflicting-name sync and recovery through the CLI. Setup also refused a cross-volume Mac trial.

[Linux tests](evidence/cross-platform/linux/tests.log) · [Mac tests](evidence/cross-platform/mac/tests.log)

Both hosts also replayed the saved warehouse patches through all six merge orders. Each order passed in Layer and produced a conflict with default Git integration. Both hosts rejected a receipt that charged $1,900 for a $19 cart, retained the working revision, then verified the corrected code on 252 baskets. The historical audit reproduced the known standalone failure of the older receipt patch. These replays used archived changes and made no new model calls.

[Linux replay](evidence/cross-platform/linux/replay.log) · [Mac replay](evidence/cross-platform/mac/replay.log) · [Linux audit](evidence/cross-platform/linux/audit.json) · [Mac audit](evidence/cross-platform/mac/audit.json)

## Original Linux trials

27 December 2026 on Linux. T3 Code nightly 0.1.18-nightly.20261222.6627 ran the benchmark workers with Codex GPT-6.3 Astra, high reasoning and priority service. The harness assigned tasks once, fixed the checks before each launch and did not steer workers, repair submissions or communicate between agents during the runs. All workers used Layer through T3's terminal. The test did not change T3 defaults or use a custom fork. Workloads were purpose-built local fixtures.

## Warehouse

Three live workers started from the same commit and edited the same Python module and registry. The tasks covered expiring split reservations, reverse-order releases, partial shipments, returns to original lots and batch transfers with cycles. All three submitted once. The integrated ledger passed 1,279 balance checks across 13 traces including 527 rejected operations and 363 retries. Those are counted operations in the combined run, not independent test suites.

The initial journal records one checkpoint, one candidate and one acceptance for each agent and no blocks. The original scorer did not distinguish interrupted attempts. A later replay logged each attempt explicitly. Both the initial run and replay passed all six arrival orders. There were two structural reconciliations in the live order.

We applied the same patches in real Git worktrees and checked tree identity against the original submissions. Git's default automatic merge encountered content conflicts in all six orders. A person or a different merge driver could resolve them. This measures automatic integration of deliberately colliding Python edits, not the general success rate of either tool. One live run produced three patches. The six permutations are deterministic replays.

| Additional project files | Files | Logical bytes |
|---|---:|---:|
| Three private Layer overlays | 3 | 13,146 |
| Three Git worktrees, summed | 1,545 | 100,697,592 |

Each private overlay held only its modified ledger. The input included 512 unchanged historical files totalling 32 MiB to expose checkout duplication. These counts exclude shared snapshots, Git objects, state, filesystem compression, metadata and build caches. They do not measure free disk space or startup time. The source checkout stayed clean.

[Protocol](benchmark/PROTOCOL.md) · [Frozen initial inputs](evidence/trial-1/frozen.json) · [Journal](evidence/trial-1/events.jsonl) · [First score](evidence/trial-1/score.json) · [Rechecked score](evidence/replay/score.json) · [Combined ledger](evidence/trial-1/ledger.py)

## Retail, first run

The first pair of live agents changed the internal money unit and added receipts. The receipt agent received a Layer update, refreshed its view and corrected its draft before submitting. Both accepted states passed 252 baskets, with zero rejections in that live run. The same final submissions also integrated cleanly in Git.

**The original independence score was wrong.** It included a synced dependency in the receipt submission. On the original dollar-based store, the final receipt alone showed $0.19 for a $19 order. The combined app was correct. The original run therefore failed the independence requirement. The [corrected audit](evidence/retail/correction.json) supersedes that part of the [unaltered initial score](evidence/retail/score.json).

Separately, Git merged the pre-sync draft and the new price storage without any text conflict. That version printed $1,900 for a $19 cart. Layer rejected it in a forced replay using the external project check. The previous working revision still passed. Detection depends on what the project checks actually cover.

[Protocol](benchmark/units/PROTOCOL.md) · [Live journal](evidence/retail/events.jsonl) · [Replay rejection](evidence/retail/guard.log) · [Audit script](benchmark/units/audit.py)

## Retail, independent checks enabled

Two fresh T3 agents received the original assignments without a description of the failure. Layer tested the receipt patch against the initial code even after the receipt agent synced with pricing. The first receipt attempt passed in combination but failed on its own with a decimal formatting error. Layer rejected it. The agent adapted its code to both formats and resubmitted without operator input. The migration took one submission, the receipt took two. Both standalone changes and the integrated code passed all 252 baskets each. The original source stayed clean.

Git merged the first retail attempts cleanly and the combined checkout passed. This trial demonstrates an extra guarantee only for teams that need changes to work separately. The warehouse trial is the direct comparison for automatic conflict resolution.

[Corrected scorer output](evidence/strict/score.json) · [Attempt and acceptance journal](evidence/strict/events.jsonl) · [First error](evidence/strict/receipts.log) · [Second patch](evidence/strict/receipts-2.patch)

## Storage regression and release checks

A separate test found that a session starting after an integration could copy unchanged files. Layer now materializes only the difference between revisions and shares the accepted revision with late readers. In a separate process test, twelve writers added twelve routes to the same module. All twelve submissions were accepted. Twelve late readers saw every route with empty private file layers. These were scripted Linux processes, not twelve model runs.

The extracted release passed 28 tests, the process test, the retail correction audit, and a replay using the original warehouse agent patches in all six orders. The replay also checked the earlier retail failure and recovery. The live trials used the builds captured in their frozen manifests. Rerunning the archive exercises the final engine, without new model calls.

[Tests](evidence/release/final-tests.log) · [Pressure test](evidence/release/final-pressure.log) · [Offline replay](evidence/release/final-replay.log)

## What is still unknown

These fixtures cover selected Python and TypeScript changes, automated checks, isolation, native editor sessions and local branch delivery. They do not prove general semantic reconciliation, safety with hostile code, performance on huge repositories, or compatibility with every language, operating system, editor, live service or database. No customer deployment or permanent change to T3 was part of the trial.
