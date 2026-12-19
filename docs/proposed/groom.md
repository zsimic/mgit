# What `groom` guarantees

`mgit groom` is the one command that deletes things, so the rewrite keeps its behavior. Today it
lives in `GroomCommand.run_single()` (`src/mgit/cli.py`), and `tests/test_groom.py` pins it: those
tests carry over, adapted to the new names and output.

1. It always fetches first (`git fetch --all --prune`), and stops if that fails.
2. On the default branch it does nothing more: it reports "already on default branch", pending
   changes allowed.
3. Everything is checked before anything changes. It refuses, leaving the checkout as it was, when:
   - there are pending changes, untracked files included;
   - the current branch can't be cleaned (detached `HEAD` included);
   - the branch's upstream still exists but can't be cleaned too: it must be on `origin`, not be
     the default branch, and be merged like the local one.
4. "Cleanable" means absorbed into the base, `origin/<default>` when it exists, the local default
   branch otherwise: either merged (deleted with `git branch -d`), or squash-merged, recognized by a
   `git merge-tree` that would leave the base's tree unchanged (deleted with `-D`). The default
   branch, and any branch a remote's `HEAD` points to, is never cleanable.
5. Then, in order: checkout the default branch, pull it (stop on failure), delete the remote
   branch, delete the local one, print the status line. The pull follows `mgit pull`'s rules, now
   conservative ([choice 14](./decisions.md)): local commits on the default branch stop `groom`
   before any deletion.
6. The remote deletion uses `--force-with-lease=refs/heads/<branch>:<oid seen at fetch>`: if
   someone pushed to that branch since the fetch, the push fails and nothing is lost (the local
   branch is kept too).
7. Only the branch being groomed is deleted, other cleanable branches are left alone.
8. An upstream already gone from the remote is fine: only the local branch gets deleted.

## Open

- The race test (6.) monkeypatches `GitDir.checkout_default_branch` to push in between: the rewrite
  needs an equivalent seam, `Checkout.checkout()` presumably. `test_checkout_delete` already covers
  the lease at the model level, pushing between the snapshot and `Checkout.delete()`.
- `groom` applies to one checkout at a time, a workspace is refused: grooming several at once may
  come later, not part of the rewrite.
