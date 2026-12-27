# Layer

**Run coding agents in parallel on one codebase. Give each a private view. Bring back one tested Git branch.**

[Install](#install) · [Try it in a minute](#try-it-in-a-minute) · [T3 Code](docs/t3-code.md) · [How it works](#how-it-works) · [Benchmarks](RESULTS.md) · [Command guide](GUIDE.md)

My Mac mini was filling up fast. At one point the internal drive was 99% full, with just 5.5 GiB free. I set T3 Code to put all new [Git worktrees](https://git-scm.com/docs/git-worktree) on an external SSD.

I had more room, but I was still copying the same files over and over. Worktrees share Git history, but even an agent changing one line got a checkout of the whole project. That’s why I built Layer.

Layer tracks active sessions in SQLite and stores file revisions in Git. T3 Code still opens a real folder for each agent, and the filesystem shares unchanged file data underneath. From the original project, you can run `layer status` to see where each job stands. When an agent submits a draft, Layer tries to merge it with the work that’s already passed, then runs your tests on the result. Your original checkout stays untouched.

In [one test on a Mac mini](RESULTS.md#native-editors-and-recovery-27-december-2026), ten agents independently updated `features.ts`. We deliberately gave them jobs that touched the same registries. Git's default merge conflicted on all 45 pairs of those edits. Layer accepted all ten in sequence and checked the combined code after each one.

[![10 agents. 1 file. Download the Layer launch film](docs/media/launch.png)](https://github.com/carlosarthurr1/layer/releases/download/v0.4.0/layer.mp4)

[Download the 34-second launch film (MP4)](https://github.com/carlosarthurr1/layer/releases/download/v0.4.0/layer.mp4)

| | Git worktrees | Layer |
| --- | --- | --- |
| Starting a job | Check out another working tree | Start from the latest accepted snapshot |
| Unchanged files | Each populated checkout has its own files | Views share backing data where supported |
| Two agents edit the same file | Reconcile their branches in Git | Submit each draft against the latest accepted code |
| Seeing other work | Inspect branches or coordinate separately | Read objectives, checkpoints, messages and acceptance events |
| Finishing | Use your own integration workflow | Run your check on the combined tree and create a local branch for review |

Use Layer when several agents are contributing to **one result**. Keep worktrees when you need independent long-lived branches, separate PR histories or a filesystem Layer doesn’t support. You can use both in the same repository.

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

1. **Snapshot once.** Layer records the clean starting commit and a shared file snapshot. Linux terminal sessions use OverlayFS. Native editor folders use copy-on-write clones on Linux and macOS. You still see a complete directory. Unchanged data can occupy the same storage until a write.
2. **Work in parallel.** Git stores file versions. SQLite tracks session bases, private tips, objectives, events and the accepted revision. `layer status` shows the group. `layer inbox` shows peer activity. A checkpoint records progress without publishing the draft.
3. **Submit one change at a time.** Layer combines the private draft with the latest accepted revision and runs the check you chose. A failure leaves the accepted code in place and the draft available for another attempt. The next agent can keep working throughout.
4. **Return to Git.** Review the diff, create a local branch, or export the files. A branch contains one verified commit based on the original project commit. [Delivery guide](docs/delivery.md)

### When two agents edit the same line

Layer tries Git’s three-way merge first. For overlaps it understands in Python and TypeScript, it can combine structures such as distinct list entries, imports and registry keys. A clean merge still has to pass your checks. Order can matter. Test the behavior you care about.

When the intent is ambiguous, Layer stops. You can fix the draft yourself or explicitly request a Codex proposal for that submission. This sends file paths, conflict snippets and nearby lines through the signed-in Codex CLI to OpenAI’s GPT-6.3 Astra on the priority tier. It ignores local model preferences. Account limits and charges may apply. It requires a separate checker outside the project that rejects each one-sided answer. [Read exactly what gets sent and checked](GUIDE.md#conflict-resolution).

### What we measured

- **Ten agents, one TypeScript file.** All ten changes landed. Layer used nine structural merges and the combined service passed 850 requests. Git’s default merge conflicted on all 45 pairs of those original edits. The test deliberately put every writer in the same declarations. [Replay it](benchmark/ledger/README.md)
- **Shared storage.** On Linux and macOS, ten private editor folders shared the backing data for the same 9.1 MB TypeScript compiler file. In a separate Linux test, three overlays contained three changed files totaling 13,146 bytes. Three populated worktrees contained 1,545 files totaling 100,697,592 bytes. Those are logical file sizes excluding shared state, metadata and caches. [Measurement details](RESULTS.md#warehouse)
- **A real project replay.** Two historical changes to a 4,903-file app passed 635 checks in either submission order on Linux and macOS. The application code matched across orders. Two test scripts differed in ordering. [What we ran](RESULTS.md#release-rehearsal)

Layer works with trusted projects and cooperative agents. It cannot isolate a shared database, port, credential or external service. Checks can miss bugs. Views, changed files, retained history and build output still take space. There is no automatic garbage collection or cross-machine sync. See [limits](GUIDE.md#boundaries) and [recovery](docs/recovery.md).

[Contribute](CONTRIBUTING.md) · [Report a bug](https://github.com/carlosarthurr1/layer/issues) · [Apache 2.0](LICENSE)
