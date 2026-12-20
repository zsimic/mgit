# What `pull` and `groom` guarantee

The two commands that change more than remote refs. Read this before changing either:
`tests/test_groom.py` pins every `groom` guarantee below, `test_pull_refusals` the pull rules.

## `pull` is conservative

It pulls only when nothing local can be affected, the user tidies up first otherwise.
`Snapshot.pull_blocker` checks, before running anything: on a branch, with commits, with an
upstream (which covers "no remotes") still present, no merge, rebase, cherry-pick or revert in
progress (said before "pending changes", which come with it), no pending change (untracked
included), no local commits ahead (said "amended after push", "rewritten after push", "upstream
force-pushed" or "tangled: ..." when a `Rewrite` explains the divergence: a pull isn't the fix).
Then `git pull --ff-only` (`Checkout.safe_pull()`): if the pull's own fetch reveals a divergence,
it stops with nothing touched ("can't pull: diverged").

## `groom`

It lives in `GroomPlan` (`src/mgit/model.py`), and runs on a workspace too, one checkout per
worker. What it did shows as notes on the status line ("switched to main ↓3; deleted x †↥, y †",
`↥` when its upstream went too), what stopped it as a problem below.

1. It always fetches first (`git fetch --all --prune`), and stops if that fails.
2. Then it deletes every groomable branch (the `†` ones), wherever `HEAD` is. A branch with
   anything not on the base is left alone, and a current branch that isn't groomable (or a
   detached `HEAD`) is no reason to fail.
3. "Groomable" means absorbed into the base, `origin/<default>` (the local default branch without
   it). A clean `git merge-tree` must leave the base's tree unchanged. A change means the branch
   brings something or would undo a revert. For conflicts there are two ways to show the work landed.
   With a gone `origin` upstream and a remote base, another checkout may have added lines before
   squashing. Every conflict must preserve the local edits with only extra lines inserted (in a
   file both sides added: only lines inserted into the local version), either at the current tip
   or at [one earlier base commit](./git-reads.md#a-squash-finished-in-another-checkout).
   Merging the other files must leave the base unchanged, now and at that commit. Base edits since
   then, in the conflicted files, don't keep the branch: the work landed once, as the patch-id
   checks below already accept a squash whose lines the base changed since. A clean revert of any
   other file does keep it.
   Otherwise mgit checks patch-ids for equivalent commits on the base, individually (rebase,
   cherry-pick) or as one (squash). A branch with only part of its changes on the base stays. When
   one of these per-branch reads fails, the verdict is "not absorbed": the branch stays. A failed
   `for-each-ref --merged` fails the whole checkout instead, before any deletion. The default
   branch, and any a remote's `HEAD` points to, never go.
4. Its upstream goes too when it still exists: then it must be on `origin`, not be the default
   branch, and be absorbed as well, or the branch stays.
5. A groomable current branch is left first: check out the default branch, then pull it following
   `pull`'s rules. A failure there stops `groom` before any deletion (local commits on the default
   branch, for one). With pending changes, the current branch is kept (a problem), the others go.
   Already on the default branch, it gets pulled too when nothing local is in the way (no
   `pull_blocker`): that pull is a bonus, deletions don't wait on it.
6. Each deletion is remote first, then local. The remote one uses
   `--force-with-lease=refs/heads/<branch>:<oid seen at fetch>`: if someone pushed to it since, the
   push fails, nothing is lost, and the local branch is kept too. The race test monkeypatches
   `Checkout.checkout()` to push in between.
7. The local deletion is always `git branch -D`: mgit's verdict is against the base, where
   `git branch -d` checks `HEAD` (or the upstream, gone by then), which may be behind the base, or
   another branch altogether.
8. An upstream already gone from the remote is fine: only the local branch gets deleted.
