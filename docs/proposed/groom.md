# What `groom` guarantees

`mgit groom` is the one command that deletes things, so the rewrite keeps its behavior. It lives
in `GroomPlan` (`src/mgit/model.py`), and `tests/test_groom.py` pins it. The race test (6.)
monkeypatches `Checkout.checkout()` to push in between; `test_checkout_delete` covers the lease at
the model level too. What it did shows as notes on the final status line ("checked out main; up to
date; deleted origin/x; deleted x"), what stopped it as a problem below, in full.

1. It always fetches first (`git fetch --all --prune`), and stops if that fails.
2. On the default branch it does nothing more: it reports "already on default branch", pending
   changes allowed.
3. Everything is checked before anything changes. It refuses, leaving the checkout as it was, when:
   - there are pending changes, untracked files included;
   - the current branch can't be cleaned (detached `HEAD` included);
   - the branch's upstream still exists but can't be cleaned too: it must be on `origin`, not be
     the default branch, and be merged like the local one.
4. "Cleanable" means absorbed into the base, `origin/<default>` when it exists, the local default
   branch otherwise: either merged (deleted with `git branch -d`), or its changes landed under other
   commits (deleted with `-D`). Those are recognized, cheapest first: a `git merge-tree` that would
   leave the base's tree unchanged (a clean merge that changes it means the branch brings something,
   or the base reverted it: kept); else, when the merge conflicts (the base changed the same lines
   again since), `git cherry` patch-ids: every commit of the branch has an equivalent on
   the base (rebase-merged, cherry-picked), or all its changes since its fork point, as one commit,
   do (squash-merged). A branch with only part of its changes on the base stays. The default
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

- `groom` applies to one checkout at a time, a workspace is refused: grooming several at once may
  come later, not part of the rewrite.
