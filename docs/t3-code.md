# Use Layer with T3 Code

Give each writer a private project folder. Use T3 Code’s local mode to open that folder and Layer to combine the work. This uses the installed T3 CLI without changing its defaults or patching an agent.

## 1. Check the tools

[Install Layer](../README.md#install) on the machine that runs T3. In a terminal there, run `layer --help` and `t3 project add --help`. The latter should accept a path and `--title`. We tested T3 Code nightly 0.1.18-nightly.20261222.6627. If your T3 version lacks that command, use `layer open cart` without `--t3` below and add the printed directory manually as a local project.

Use a filesystem that supports native copy-on-write clones. On Linux, a successful terminal demo alone does not establish reflink support. Layer stops if it cannot clone an editor folder. On macOS, keep the source and the state directory together on APFS.

## 2. Choose the acceptance check

Start at the root of a clean Git project. Commit or save any local work first. Pick a command that fails when the combined feature is wrong. For a Python project with discoverable unit tests, for example, run the following.

```sh
layer init . -- python3 -B -m unittest
layer verify
```

Check the output for the tests you expected. A command that discovers zero tests can still return success. For multiple checks, give Layer an absolute path to a trusted executable script outside the project. Have it run your build, type checks and behavior tests and return a nonzero exit code on failure. Use disposable databases and distinct ports.

Init creates a sibling directory, such as `shop.layer` beside `shop`. Run init once for this group of sessions. For a new group on a new base, choose a fresh state directory. See [state and independent checks](../GUIDE.md#start).

**For Node projects**, install the compiler in Layer itself first. In the application, if the root has a trusted, idle, ignored `node_modules` directory, you can seed it with `layer cache deps node_modules` after init and before verify. Use `layer init . -- npm test` in place of the Python example if that’s your check. A dependency tree with links outside the cache directory, including some monorepo workspace layouts, may be rejected. Your check must be able to prepare missing dependencies. [Cache requirements](../GUIDE.md#shared-dependencies-and-builds)

## 3. Give each agent a project

Run these commands from the original project root before running any terminal edits through Layer.

```sh
layer start cart "Calculate discounts in cents"
layer start receipt "Show discounts on receipts"
layer open cart --t3
layer open receipt --t3
layer brief cart
layer brief receipt
```

In T3, select **Layer · cart** and start a local thread. Paste the output of `layer brief cart` and your requirements. Repeat with **Layer · receipt** and its own brief. Use one writer per folder. Selecting T3’s worktree option here would create another checkout. Starting two threads in the original project would give them the same working files.

The brief includes absolute Layer commands, which help when the T3 process has a different PATH. Agents can use normal relative file edits, tests and Git commands. The private folder has its own Git index. Commits are optional. Wait for writes to finish before submitting. Layer captures the file state, including uncommitted changes.

## 4. Share progress

Inside either editor folder the agent can run these commands without a session name.

```sh
layer checkpoint
layer inbox
```

A checkpoint records a draft without accepting it. It also gives peers a chance to see file changes made by native editors. From the original project you can send an explicit message or inspect the group.

```sh
layer send cart receipt "Discount amounts are integers in cents"
layer status
layer events
```

Have the receipt agent run `layer inbox` in its own folder. Reading another session’s inbox marks the updates as read for that agent. Use `layer events` to observe without consuming updates.

T3 registration does not inject every keystroke into another model’s context. Ask agents to check the inbox before editing shared files and again before submitting. Wrapped terminal commands can surface notices at command boundaries. [Optional hooks and file watching](../GUIDE.md#if-sessions-overlap)

## 5. Submit and review

The printed brief tells the agent to run `layer submit` in its editor folder when done. If you want to review the individual changes first, tell both agents to checkpoint and stop instead. Then, from the original project, inspect and submit them yourself.

```sh
layer diff cart
layer diff receipt
layer submit cart
layer submit receipt
```

A submission can finish while the other agent is still working. Each editor keeps its own starting point. For a blocked receipt draft, inspect `layer events`, compare `layer diff receipt` with `layer diff`, then correct the private draft and resubmit. To test a proposed combination, use `layer candidate receipt -- python3 -B -m unittest`. If a conflict prevents building the candidate, inspect accepted files with `layer preview -- cat PATH` and edit the private draft first. Accepted sessions are sealed. Start a new session for follow-up edits.

After the intended changes are accepted, run the following in the original project.

```sh
layer status
layer verify
layer diff
layer branch review/discounts -m "Calculate and display discounts in cents"
layer pr review/discounts
```

The branch is local. The last command prints a review plan. It does not open a GitHub PR. Verify that every wanted session is included before sharing the branch. [Branch delivery](delivery.md)

## 6. Finish safely

Archive the temporary editor projects in T3 when finished. Keep the Layer state directory while you need any drafts, history or recovery. Verify the branch or export independently before removing any state. T3 registration does not restrict a full-access agent’s permissions. For protected foreground tools, see [protected commands](../GUIDE.md#native-editors-and-t3-code). For interrupted work, see [recovery](recovery.md).
