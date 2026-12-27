# Warehouse trial

Freeze the engine, seed and external checks before issuing any task. Start all three sessions on the same initial commit. Give each T3 Codex agent its assignment and the same public specification. Agent work is limited to its Layer session. Each can test locally, then gets a single submission. No hints, hand-edits, outside communication, coordinating the implementation during the run, or replacing a failed trial. The checker sits outside the view. This is a cooperative protocol, not a sandbox against an adversarial worker.

A pass requires all three first submissions accepted, five new commands combined in one Python file, no other project edits, isolated checks passing, all six arrival orders passing the external checks at each step, the original project unchanged, and no copies of the unchanged historical payload under the private overlays. Record the first failure if any. Changes may be tested in another trial after the original is scored.

Replay each exact patch on an ordinary detached Git worktree at the initial commit. Verify matching Git trees, then test Git's default automatic three-way integration for all six orders with git merge-tree. Make no manual conflict resolutions. A clean merge is only a textual success. Record file counts and logical bytes inside each checked-out tree versus each private upper directory, excluding Git internals, shared base, journals and metadata. No inference about physical storage, human performance or elapsed time from these counts.

Run python3 benchmark/trial.py prepare .lab/RUN and use bin/layer --home "$PWD/.lab/RUN/state" run ROLE -- COMMAND with holds, shipping and transfers. Each agent runs submit ROLE once. Once the three have finished, run python3 benchmark/trial.py score .lab/RUN. Use a fresh directory per run. Only use trusted code. The scoring program creates and removes its own temporary Git worktrees and preserves patches and evidence.

On macOS, the scorer compares APFS clone IDs for each historical file in the source and each private view. The files must also have distinct identities. This measures sharing of those files only. The Linux upper-directory measurement is omitted on macOS.
