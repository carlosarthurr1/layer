# Prepare a local branch for review

After you submit the sessions you want to include, run these commands from the original project root.

```sh
layer diff
layer branch review/cart -m 'fix(cart): keep receipt totals in sync'
layer pr review/cart
```

Use a new branch name. Keep the original checkout clean and at the commit you used for `layer init`. If the source has moved, use `layer diff` to review the changes against the original base before adapting them to the new source.

`layer branch` locks integration and reruns the project check on the current accepted revision. It prints the new commit ID. The local branch contains one commit by Layer with the verified tree and the original base as its parent. Private checkpoints stay in Layer. The command leaves the current branch, working files, and index in place.

If the command stops, repeat it with the same name and message. Layer checks the revision again and returns the same commit if the branch already points to it. Choose a new name if the message, branch tip, or accepted revision changed. Layer refuses to overwrite a branch or use a name checked out in another worktree.

`layer pr` prints a proposed title, a summary of the local Git diff, and the verification result recorded at branch creation. It requires the branch to match the current accepted revision. Run the printed `git diff` command to review the full patch. Redirect its output to a file outside the project to share a patch that includes binary changes.

Neither command contacts a remote. The printed push instruction assumes a remote named `origin` and names the exact reviewed commit. Confirm the remote and target branch before an approved push or pull request.
