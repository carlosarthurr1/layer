# Layer

Layer is an alternative to Git worktrees for coding agents. Give each agent a private folder without duplicating unchanged files. Layer combines their edits, runs your tests and lets you review the result on one Git branch.

[Install](#install) · [Try it in a minute](#try-it-in-a-minute) · [T3 Code](docs/t3-code.md) · [How it works](#how-it-works) · [Benchmarks](RESULTS.md) · [Command guide](GUIDE.md)

## Why I built Layer

My Mac mini was filling up fast. At one point the internal drive was 99% full, with just 5.5 GiB free. I set T3 Code to put all new [Git worktrees](https://git-scm.com/docs/git-worktree) on an external SSD.

That gave me more room, but I was still copying the same files over and over. Worktrees share Git history. Even an agent changing one line got a full checkout.

I liked being able to give an agent a folder, let it make a mess and carry on working in mine. But when I split one feature across ten agents, I wanted to review that feature once, without merging ten branches myself. That’s why I built Layer.

## What changes when you use Layer

**Less duplication.** T3 Code still opens a real folder for each agent. The folders share unchanged data on disk. When one agent saves a file, the others keep their own versions.

In [a Linux test on Btrfs](RESULTS.md#one-tracked-file-across-ten-editor-folders), I put the same 32 MiB file in ten worktrees and ten Layer folders. The worktrees used **320 MiB of extra storage for that file**. Layer shared the original until I changed 16 bytes in one folder. That cost **4 KiB**. The database, folder metadata and builds still take space.

**One place to see the work.** Run `layer status` from your original project to see each agent’s task and whether it’s active, accepted or blocked. Use `layer diff search` to inspect one agent’s edits or `layer diff` to review everything accepted so far.

**Tests on the combined change.** Two agents can each pass their own tests and still break the app together. Layer runs your checks on each new change combined with everything that’s already passed.

## Two agents change the same line

In the [runnable example](#try-it-in-a-minute), both agents start with the same Python list. One adds search and the other adds export.

| Version of `routes.py` | Contents |
| --- | --- |
| Your checkout | `routes = ["home"]` |
| Search agent’s draft | `routes = ["home", "search"]` |
| Export agent’s draft | `routes = ["home", "export"]` |
| What Layer tests when export submits second | `routes = ["home", "search", "export"]` |

Git’s default merge flagged a conflict on this line. Layer recognized two distinct additions to the list and kept both. Neither agent had to redo its work.

When I deliberately replaced `export` with `typo`, the test failed. Layer kept the working search route and left the failed draft with the export agent. I fixed the typo and resubmitted just that draft. The review branch had both routes. My checkout still had only `home`.

## Layer or Git worktrees?

**Use Layer** when the jobs belong in one pull request. You get one local commit to review. If Layer can’t resolve an overlap, it stops and leaves the draft available to fix.

**Keep worktrees** for unrelated jobs that need their own branches, commit histories or pull requests. They come with Git and work on systems Layer doesn’t support. You can use both in the same repository.

<a href="https://github.com/carlosarthurr1/layer/releases/download/v0.4.0/comparison.mp4"><img src="docs/media/worktrees-vs-layer.png" width="480" alt="Git worktrees vs Layer. Two agents add Search and Export to the same project."></a>

[Download Git worktrees vs Layer (44 seconds, MP4)](https://github.com/carlosarthurr1/layer/releases/download/v0.4.0/comparison.mp4)

## Install

Free under [Apache 2.0](LICENSE). The local workflow needs no Layer account, server or model subscription.

- **Both platforms** need Python 3.12+ and a recent Git with `git merge-tree --write-tree`. Use a clean Git repository with at least one commit.
- **Linux** needs GNU coreutils, util-linux and unprivileged user, PID and mount namespaces with OverlayFS. Native editor folders and shared caches also need reflinks, tested on Btrfs. Install Bubblewrap for protected commands and optional AI checks.
- **macOS** needs APFS and `/usr/bin/sandbox-exec`. Keep the project and its Layer state on the same APFS volume.
- **TypeScript** needs Node.js 22+ and the pinned compiler. Python-only projects can skip npm.

Clone the release into a new directory. Keep this terminal open for the example.

```sh
git clone --branch v0.4.0 --depth 1 https://github.com/carlosarthurr1/layer.git
cd layer
export PATH="$PWD/bin:$PATH"
layer --help
```

For TypeScript, run `npm ci --ignore-scripts` in the Layer directory. To keep the command available, add the same absolute `bin` directory to your shell’s PATH. The [offline package](https://github.com/carlosarthurr1/layer/releases/tag/v0.4.0) includes the compiler. Extract it and add its `bin` directory to PATH instead.

## Try it in a minute

Two agents start from the same line in a Python file. One adds search, the other adds export. Run this from the Layer directory. These commands play both roles in a disposable repository. You can run them without an AI account.

```sh
mkdir -p .lab
cd "$(mktemp -d "$PWD/.lab/demo.XXXXXXXX")" || exit 1
git init -q -b main demo
cd demo
printf 'routes = ["home"]\n' > routes.py
git add routes.py
git -c user.name=Demo -c user.email=demo@example.org commit -qm "Start with home"

layer init . -- python3 -B -c '
import json, os
from routes import routes
expected = ["home"] + json.loads(os.environ["LAYER_MEMBERS"])
assert sorted(routes) == sorted(expected), (routes, expected)'
layer verify
layer start search "Add search"
layer start export "Add export"

layer run search -- sh -c 'echo "routes = [\"home\", \"search\"]" > routes.py'
layer run export -- sh -c 'echo "routes = [\"home\", \"export\"]" > routes.py'
layer submit search
layer submit export
layer preview -- cat routes.py
cat routes.py
```

The first line below is the accepted version. The second is your original file.

```python
routes = ["home", "search", "export"]
routes = ["home"]
```

Inspect the combined change and turn it into a local branch.

```sh
layer diff
layer branch review/routes -m "Add search and export"
git show review/routes:routes.py
```

Layer checks the combined code again before creating the branch. You stay on `main`. Nothing gets pushed.

## Use it with T3 Code

In a fresh, clean project, replace the example test command with one that exercises your application. Run it from the project root.

```sh
layer init . -- python3 -B -m unittest
layer verify
layer start cart "Calculate discounts in cents"
layer start receipt "Show discounts on receipts"
layer open cart --t3
layer open receipt --t3
layer brief cart
layer brief receipt
```

Open **Layer · cart** and **Layer · receipt** as local projects in T3 Code. Give each agent its own printed brief. The flag registers projects through the T3 CLI. It leaves the global worktree setting alone. [Follow the walkthrough](docs/t3-code.md) for checkpoints, messages, blocked submissions and review.

## How it works

Layer keeps one snapshot of your clean checkout. Each agent starts a session from the latest accepted version. In T3 Code, that session looks like a normal folder with its own Git index. Native folders use copy-on-write on supported Linux and macOS filesystems. In a Linux terminal, Layer can use OverlayFS to put a private set of edits over the shared files.

Git stores the file versions. **SQLite keeps track of the work.** It records which version each agent started from, what it’s trying to do, its latest checkpoint and which changes passed together. That’s why you can stay in your original directory and ask Layer about every job.

| From your project root | What you can see |
| --- | --- |
| `layer status` | Which jobs are still in progress, accepted or blocked |
| `layer diff search` | What the search agent changed since its starting point |
| `layer events` | What other agents have checkpointed, submitted or sent |
| `layer diff` | The combined change you would put on a branch |

In an editor folder, run `layer checkpoint` to record a draft and `layer inbox` to read peer updates. Agents don’t see each other’s unfinished edits in their files. [How to share progress in T3](docs/t3-code.md#4-share-progress)

When two agents finish together, Layer processes their submissions one at a time. If the first change passes, the second has to work with it. You decide what counts as passing when you run `layer init`. A test that only checks whether the app starts won’t catch a missing route.

Once you’re happy with the diff, `layer branch` runs the check again and creates one local commit based on the original project commit. You can also export the files. [Review and delivery](docs/delivery.md)

### When two agents edit the same line

Layer tries Git’s three-way merge first. For overlaps it understands in Python and TypeScript, it can combine structures such as distinct list entries, imports and registry keys. A clean merge still has to pass your checks. Order can matter. Test the behavior you care about.

When the intent is ambiguous, Layer stops. You can fix the draft yourself or explicitly request a Codex proposal for that submission. This sends file paths, conflict snippets and nearby lines through the signed-in Codex CLI to OpenAI’s GPT-6.3 Astra on the priority tier. It ignores local model preferences. Account limits and charges may apply. It requires a separate checker outside the project that rejects each one-sided answer. [Read exactly what gets sent and checked](GUIDE.md#conflict-resolution).

### What we measured

**Ten agents editing one TypeScript file.** We gave each agent a different account operation to implement in `features.ts`. All ten had to add entries to the same registries. Git’s default merge reported a conflict for every pair of edits we tried, 45 out of 45. Layer accepted all ten changes in sequence, combining nine overlaps automatically. The result passed 850 requests. We picked a hard case on purpose. Your conflict rate will depend on the edits. [Replay the test](benchmark/ledger/README.md)

**Shared dependencies.** With [dependency caching](GUIDE.md#shared-dependencies-and-builds) enabled, all ten editor folders shared the same 9.1 MB TypeScript compiler file on [Linux](evidence/ledger/linux/storage.json) and [macOS](evidence/ledger/mac/storage.json). Separately generated builds can still take space in every folder.

**Two features in an existing app.** We replayed two historical changes to a 4,903-file app on Linux and macOS. Both submission orders passed 635 checks. The application code matched across orders. Two test scripts differed in ordering. [What we ran](RESULTS.md#release-rehearsal)

### Limits

Layer works with trusted projects and cooperative agents. It cannot isolate a shared database, port, credential or external service. Checks can miss bugs. Views, changed files, retained history and build output still take space. There is no automatic garbage collection or cross-machine sync. See [limits](GUIDE.md#boundaries) and [recovery](docs/recovery.md).

[Contribute](CONTRIBUTING.md) · [Report a bug](https://github.com/carlosarthurr1/layer/issues) · [Apache 2.0](LICENSE)
