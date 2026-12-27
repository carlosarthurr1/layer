# Recover interrupted work

Stop editing the affected session. If the disk filled up, free space outside the Layer state directory. Keep the whole directory together, including SQLite's journal files, Git objects, and private views.

Run these commands from the original project root. If you used a custom state directory, set `LAYER_HOME` to that directory first. Replace `cart` with your session name.

```sh
layer doctor
layer recover cart
layer diff cart
layer doctor
layer verify
```

- `doctor` checks SQLite integrity, compares the project head and accepted sessions with the journal, and checks Git objects and retained revisions. It exits with an error for busy sessions, pending checkpoints, interrupted submissions, or damage. It leaves project and session revisions in place.
- If a command is still running, wait for it to finish. Keep the lock files in place.
- `recover` checkpoints the files left by an interrupted command. It never replays that command. For a native editor session, run it even if the doctor reports a healthy store. Direct editor writes can exist without a pending command.
- An interrupted submission leaves the previous head in place unless acceptance already committed. Recovery records the interruption and keeps the private changes. Accepted sessions stay sealed. Repeating recovery on unchanged files preserves the same revisions.
- `verify` runs the project checks against the current head. To save that revision separately, use `layer export ../recovered-head` with a new destination.

Inspect the diff for incomplete writes. Layer can only save bytes that reached the private view. Correct any partial edits and run your session tests. When ready, run `layer submit cart` to check a fresh candidate against the current head.

If a checkpoint fails again, preserve the private files and resolve the reported error before retrying. If SQLite, Git, or the journal fails an integrity check, stop writing to the state directory. Save a copy before restoring a known good backup. Layer never guesses a replacement head from an unfinished candidate.
