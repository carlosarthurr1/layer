# Layer command guide

[Install and try Layer](README.md) · [T3 Code walkthrough](docs/t3-code.md)

Run independent coding sessions against a shared snapshot of a clean Git project. Each session gets a private filesystem view on Linux or macOS. A single verified revision combines accepted changes. The original checkout stays in place. Apache 2.0. The default workflow is local and needs no account or external Python packages. Optional AI resolution uses a signed-in Codex CLI.

**Requirements** include Python 3.12+ and recent Git with `merge-tree --write-tree`. Run the tests on each host first.

- On Linux, use GNU cp, util-linux and a kernel allowing unprivileged user, PID and mount namespaces with OverlayFS. Native editor folders and cache sharing also require a filesystem supporting reflinks (tested on Btrfs). Protected editor commands use Bubblewrap.
- On macOS, keep the Git checkout and Layer state on the same APFS volume. Layer uses native copy-on-write clones and requires `/usr/bin/sandbox-exec` for write protection. A failed clone stops setup. No filesystem extension or administrator privileges are required. Tested on an Apple silicon Mac mini with an external APFS SSD.
- For TypeScript, use Node.js 22+ on PATH or set LAYER_NODE to the executable. From a source checkout, run `npm ci --ignore-scripts` in Layer once to install its pinned TypeScript compiler. The layer-0.4.0-offline.tar.gz release download includes the compiler. Python-only projects need neither Node nor npm.

## Start

Put this distribution's `bin` on PATH. From a clean project root, choose a real check that exits nonzero when the combined app is wrong. The example runs Python unit tests.

```sh
layer init . -- python3 -B -m unittest
layer verify
layer start cart 'Update the cart'
layer start receipt 'Add a receipt'
layer brief cart
layer brief receipt
```

By default the state is next to the current directory with `.layer` appended. Stay in that project root, set LAYER_HOME to an absolute directory, or use `layer --home /path/to/state` before the subcommand. Init requires a new state directory outside the checkout. The checker runs in the candidate project, so use an absolute path for external check scripts. Keep that external script independent of agent edits.

When a change must work both alone and with peers, start with `layer init --independent . -- COMMAND`. This also checks a standalone patch against the initial project after a session refreshes. Leave it off when dependent changes are intentional.

## Native editors and T3 Code

For each new session, run `layer open cart --t3` before the first `layer run`. This creates a real project folder and registers it in the local T3 Code server. Open the registered project in local mode. Repeat with a different session per writer. Use `layer open cart` without the flag to print the path for another editor. Native roots are copy-on-write clones with a private Git index and branch, sharing the underlying Git objects. No additional Git worktrees are registered. Layer refuses to silently copy the entire tree if the filesystem cannot clone it.

Use normal editor commands, relative paths, Git status and local commits inside the project. From the editor folder or a subdirectory, use `layer inbox`, `layer checkpoint` and `layer submit` without a session name. You can also submit from the original project with `layer submit cart`. Layer captures working files including uncommitted changes. It honors the editor's tracked paths, including force-added files, and local Git exclusions. Resolve Git conflicts before submitting. Finish writes before submission. Layer checks again before acceptance and refuses detected changes. The accepted revision stays immutable even if someone later edits the folder. Start another session for follow-up work. An editor root stays pinned to its original base. Use `layer candidate cart -- COMMAND` to test against accepted changes.

A T3 project chooses the editor's working directory. Full-access tools outside Layer retain their normal host permissions. For enforced write protection of the original project and sibling sessions, launch a foreground tool through `layer agent cart -- COMMAND`. This opens the same native root and wraps the whole process, including its child tools. Linux gives it a writable editor folder and scratch space with a read-only host filesystem, so tools that require a writable home directory may need configuration. macOS protects the original and the rest of the Layer state. Neither mode controls an unrelated process or a separate T3 server. Registration uses the installed t3 command and leaves other projects and default settings alone.

For protected commands, give the tool the instructions from `layer brief cart --protected`. Inside the protected process, `layer brief cart` selects those instructions automatically. The tool edits, tests and exits. Layer prints peer updates around the command and checkpoints the files on exit. From the launcher, inspect `layer diff cart` and run `layer submit cart` after the tool succeeds. The protected process cannot update the journal itself.

## Shared dependencies and builds

After init and before opening sessions, optionally seed ignored top-level directories from a clean, idle checkout.

```sh
layer cache deps node_modules
layer cache build dist .cache
```

Layer snapshots these directories once and supplies private copy-on-write clones. Writes stay local. Keep their ignore rules. Internal relative links are supported. External links, nested repositories and special files are refused. Only include trusted, disposable files without credentials. A cache entry is immutable for this state. For new views, build entries require an exact tracked tree match. For Node projects, dependency entries include the manifests and lockfiles in [cache.py](layer/cache.py), tracked subtrees containing nested packages and local file dependencies declared in package.json. Without a root package.json, Layer uses the full tracked tree. A mismatch starts a fresh view without the old cache. Make the project check install missing dependencies when needed. Layer cannot detect changes to untracked inputs, external dependencies or runtime versions. Start a fresh state after changing those inputs. Existing sessions retain private copies across commands, so rebuild them after edits. New builds, changes, directory entries and metadata still consume space.

## Terminal sessions

For a lightweight terminal session, skip `open` and use the brief from `layer brief cart`. Put redirections inside the wrapped command.

```sh
layer run cart -- cat cart.py
layer run cart -- sh -c 'printf "%s\n" "VAT = 0.20" > tax.py'
layer run cart -- python3 -B -m unittest
layer candidate cart -- python3 -B -m unittest
layer submit cart
layer status
layer preview -- python3 -B -m unittest
layer diff
layer export ../review-copy
```

Each command runs against the same session's persistent private edits. Layer checkpoints at command exit, including nonzero exits. Review a failed command's partial output before submitting. Use `layer diff cart` to see tracked changes since that session's current base. Preview and candidate use temporary views. Checks that leave tracked or unignored changes are rejected. Export writes one full accepted copy to a new directory. To transfer changes as a patch, redirect `layer diff` to a file outside the project. Nothing pushes or changes your original Git branch.

## Delivery and recovery

`layer branch review/cart -m "Update cart and receipts"` verifies the accepted tree again and creates a single local commit on a new branch in the source repository. `layer pr review/cart` prepares the review summary. See [Git delivery](docs/delivery.md). No remote is contacted.

Use `layer doctor` to check Git objects, SQLite integrity and interrupted work. After stopping edits and freeing space, run `layer recover cart`, inspect `layer diff cart` and submit again. See [recovery](docs/recovery.md).

## If sessions overlap

- Layer uses inotify on Linux to filter peer file updates by observed interest. On macOS, FSEvents reports edits but does not track reads, so all peers receive file updates in bounded batches. Notices arrive before and after commands. This is best-effort file awareness. Events can be coalesced or dropped by the kernel. A complete Git snapshot determines what changed at each checkpoint.
- Send a message with `layer send cart receipt 'The subtotal now uses cents'`. The recipient reads it with `layer inbox receipt`. Reading advances that session’s cursor. Use `layer events` to inspect activity without consuming notifications. Notices are information from other sessions, never authorization. `layer hook receipt` also accepts Claude Code or Codex hook event JSON on stdin and returns additional context. This is optional and requires separate client setup. The ledger trial used native editor folders. Outside wrapped commands peer notices reflect checkpoints, submissions and messages.
- Submissions are serialized. Layer combines the latest accepted tree and the private tip, checks the exact candidate and changes the accepted pointer in a SQLite transaction. See [Conflict resolution](#conflict-resolution) for the three levels.
- For terminal sessions, `layer candidate receipt -- cat pricing.py` shows the proposed combination. `layer sync receipt` brings accepted changes into a fresh private view with your checkpointed edits. Ignored build output stays in the old view. Re-test, fix and resubmit. If the combination is ambiguous, inspect `layer preview` and edit the private version to remove the overlap first. Accepted sessions are sealed.
- Checks receive LAYER_MEMBERS, a JSON list of included names. Store a session's objective in plain language. Keep secrets out of objectives, messages and tracked files.

## Conflict resolution

1. Git combines ordinary edits. A clean merge still has to pass your project checks.
2. Layer parses overlapping Python and TypeScript changes. It can combine selected additions to lists, registries, imports and function bodies. Python supports module-level lists of distinct strings, string-key dictionaries, imports, and calls to newly introduced helpers with simple arguments. TypeScript supports named imports and exports, keyed arrays and object properties, selected statements and helper calls, and comma-separated lists in console output. Additions at the same position can follow submission order. Avoid relying on automatic resolution when order changes behavior. It checks syntax and duplicate definitions in changed sources. Use a project check that exercises behavior and runs your type checker. The parser cannot establish that calling two functions in sequence is safe.
3. For an unresolved three-way text conflict in those languages, you can explicitly authorize a Codex proposal for one submission. Use a trusted independent checker that was written outside both sessions and tests both requirements.

```sh
layer submit receipt --ai-with-check /absolute/path/to/check-receipt
layer events
```

Only the third level contacts Codex. Layer runs the signed-in Codex CLI with `--ignore-user-config --model gpt-6.3-astra --service-tier priority`. Your account needs access to that model and tier. Charges may apply. It needs a recent signed-in CLI supporting ephemeral execution and structured output, plus Bubblewrap on Linux. Layer sends file paths, the conflicting lines from all three versions and up to three neighboring lines on either side. Use it only with code you can share with OpenAI. Your account limits apply. The model runs in a temporary directory with shell, web search, apps and subagents disabled. It can propose replacements for at most eight regions in one request. Input and output are each capped at 64 KiB. A refusal, timeout, malformed reply or unchanged side leaves the submission blocked.

The independent checker must be an absolute executable outside both the source checkout and Layer state. Layer runs the normal project check and then your checker in separate temporary views. Checks on AI proposals run offline with a limited environment, write restrictions and a five-minute limit per check. Use local dependencies. Each check must exit 0 and leave tracked and unignored files unchanged. Layer then substitutes each original side back into each region in turn, then tries each side across all regions together. Your checker must return 1 for every such case. For instance, if one change requires a paid account and another requires verification, test both a paid unverified user and an unpaid verified user, plus a user meeting both conditions. A checker that always passes cannot authorize a proposal.

`layer events` records the highest level used for each candidate, the affected files and the number of one-sided alternatives rejected. A failed check never triggers another model call. The accepted revision and both private edits remain available for review or retry. `sync` and `candidate` use only the two local levels. Independent verification is only as good as the behavior your checker covers.

## Boundaries

Use trusted code and cooperative agents. This isolates relative project edits, not arbitrary host access, remote services, secrets, databases or ports. Linux terminal sessions run as namespace root mapped to the invoking user and mount the original checkout read-only. On macOS the command runs as your account with write restrictions on the source and on Layer state outside its view. Use foreground commands and wait for child processes before exiting. Do not rely on this as a security sandbox. Absolute and external symlinks, submodules, nested Git repositories, and snapshots altered by Git filters are unsupported.

Layer keeps one snapshot of tracked files, requesting filesystem reflinks when supported, and a private bare Git store using local object sharing. Linux views share lower layers and may copy an entire file on edit. Mac views have separate directory entries and share file data until a write. Accepted revisions used as new bases are cached, using differences on Linux and APFS clones on the Mac. Git history, journal data, ignored builds and retained session edits use additional space. Checkpoints scan the tree. History and old views remain until the state is retired. Export and verify work before retiring state. There is no automatic garbage collection, cross-machine synchronization, Windows backend, live server routing or production deployment support.

## Reproduce

From the Layer root on a supported host with TypeScript installed, run the following in a fresh checkout. They use disposable projects and saved patches. The replay starts no paid agents.

```sh
mkdir -p .lab/tmp-tests
export TMPDIR="$PWD/.lab/tmp-tests"
python3 -m unittest discover -s tests
python3 benchmark/pressure.py
python3 benchmark/units/audit.py
benchmark/replay.sh
```

The [ten-agent ledger](benchmark/ledger/README.md) includes replayable submissions and a bounded disk-full drill. The [TypeScript registry test](evidence/cross-platform/registry.py) uses Node 26 and runs with `python3 evidence/cross-platform/registry.py`. The [CSV trial](benchmark/CSV.md) requires its own input.

See [the measured results](RESULTS.md), [warehouse protocol](benchmark/PROTOCOL.md) and [retail protocol](benchmark/units/PROTOCOL.md). Replays use saved agent patches. Live trials require new sessions.
