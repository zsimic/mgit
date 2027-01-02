# What `pull` and `groom` guarantee

Start at `Snapshot.pull_blocker` and `GroomPlan` in `src/mgit/model.py`. `GroomPlan` decides what to do
and in which order, `GroomRun` does it, and `GroomPreview` (`--dry-run`) only says it.
See `test_pull_refusals` in `tests/test_cli.py` and the histories in `tests/test_groom.py`.

## Pull

`Checkout.safe_pull()` checks the current branch, commits, upstream, operation markers,
worktree and local lead before pulling. Ask Git explicitly for untracked files and ahead/behind counts
even if the user hides them in ordinary status. Changes that the user has Git ignore in a submodule
(`submodule.<name>.ignore`) don't block: a plain `git pull` goes through too. Only an
[audit](./audit.md) counts them, they'd be lost with the checkout. An operation explains
pending changes, so report it first. A [rewrite](./model.md#divergence) can explain a lead.

**Untracked files are allowed by design.** A personal `TODO.md` shouldn't prevent an unrelated
fast-forward or branch cleanup. Use `Worktree.has_tracked_changes` for `pull`, `clone --pull` and
`groom`. Reserve `is_clean` for reporting, where untracked files count. A submodule with nothing but
untracked files in it is untracked too, as in `git status --short`. Let Git decide whether a
switch or pull would overwrite an untracked file. Keep its error and the user's file. Don't try to
predict collisions from the last fetch. Ignored files follow Git's usual rules.
See `test_pull_with_untracked_files` and `test_groom_stops_before_deletion_on_untracked_collision`.

A refusal here skips the pull entirely. A later `git pull --ff-only` failure on divergence
leaves the local branch in place, though the fetch can already have updated remote-tracking refs.

## Which branches qualify

**All** of a branch's work must be found on the base. If only part of it landed, the branch stays
(`test_groom_keeps_partially_landed_branch`). When in doubt, keep it. Past that, the goal is the most
convenience: once the work is proven to be on the base, clean up. Don't refuse for far-fetched cases.

One `groom` cleans up both the local branch and its eligible upstream on `origin` automatically.
The checks below and the lease make that convenient default possible. Remote-only branches stay.

After a successful `git fetch --all --prune`, `Branch.cleanup` checks local branches against
[the base](./model.md). Protect the default branch and names pointed to by known remote HEADs.

1. A tip reachable from the base qualifies, even if a later commit reverted it.
2. Otherwise a clean `merge-tree` must leave the base tree unchanged. A clean change ends
   the check, including a squash whose changes were subsequently reverted.
3. On conflicts, [Cleanup](./git-reads.md) can recognize equivalent patches or a squash
   finished elsewhere. These are historical signals. The base may have changed since.
   A failed initial `--merged` read aborts planning. A failed individual check supplies no
   evidence, but another check can still succeed.
4. A live remote upstream must itself qualify, be on `origin`, differ from the default branch
   and have a remote base. If several local branches track it, all must qualify: one with work of its
   own still needs it. `GroomPlan.cleanups()` deletes it once, with the last of them. If one is in use,
   it stays with that one, and the others go locally. See `test_groom_shared_upstream`. An absent, gone
   or local upstream needs no remote deletion.

## Ordering matters

- If the current branch qualifies but has tracked changes or an operation in progress, keep it, report a
  problem and continue with other candidates. A detached HEAD or unrelated branch needn't move.
- Same for a branch in use: checked out in another worktree, or being rebased or bisected in any of
  them (HEAD is detached then, and `git worktree list` doesn't name the branch). Git would refuse the
  local deletion, with the upstream already gone. See `Snapshot.used_branches`.
- To delete the current branch, first switch to the default and pull it. Use `git switch` here
  and in `mgit main`. With no such branch, `checkout` can restore a file instead. Failure of either
  stops all deletions in that checkout. A successful switch stays in effect even if pull fails.
  If already on the default, a pull is optional and ordinary pull errors don't block deletion.
- Delete the tracked upstream first, using `--force-with-lease` with its observed oid. A
  refusal keeps the local branch. The race test advances the upstream between fetch and push.
- Then use `git branch -D`. Git's `-d` tests against HEAD or the upstream, which can differ
  from the base. The local deletion has no equivalent lease. If it still fails, the upstream can
  already be gone. `DeletedBranch` records each outcome. There's no rollback across branches or
  checkouts.

## What a dry run can tell

- It fetches, as the real run does, however fresh the last fetch is. Otherwise, the real run could
  delete other branches than those shown. Nothing else changes: no branch, no file, nothing on `origin`.
- It shows what would stop the real run, including tracked changes, a default branch that can't be
  pulled, a branch in use. Each is a problem there too, with the same exit code.
- It can't foretell what only Git or the remote decides: an untracked file in the way,
  a protected branch or a push in between.
