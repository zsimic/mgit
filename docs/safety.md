# What `pull` and `groom` guarantee

Start at `Snapshot.pull_blocker` and `GroomPlan` in `src/mgit/model.py`.
See `test_pull_refusals` in `tests/test_cli.py` and the histories in `tests/test_groom.py`.

## Pull

`Checkout.safe_pull()` checks the current branch, commits, upstream, operation markers,
worktree (including untracked files) and local lead before pulling. An operation explains
pending changes, so report it first. A [rewrite](./model.md#divergence) can explain a lead.

A refusal here skips the pull entirely. A later `git pull --ff-only` failure on divergence
leaves the local branch in place, though the fetch can already have updated remote-tracking refs.

## Which branches qualify

**All** of a branch's work must be found on the base. If only part of it landed, the branch stays
(`test_groom_keeps_partially_landed_branch`). When in doubt, keep it.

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
   and have a remote base. An absent, gone or local upstream needs no remote deletion.

## Ordering matters

- If the current branch qualifies but has pending changes, keep it, report a problem and
  continue with other candidates. A detached HEAD or unrelated branch needn't move.
- To delete the current branch, first switch to the default and pull it. Failure of either
  stops all deletions in that checkout. A successful switch stays in effect even if pull fails.
  If already on the default, a pull is optional and ordinary pull errors don't block deletion.
- Delete the tracked upstream first, using `--force-with-lease` with its observed oid. A
  refusal keeps the local branch. The race test advances the upstream between fetch and push.
- Then use `git branch -D`. Git's `-d` tests against HEAD or the upstream, which can differ
  from the base. The local deletion has no equivalent lease. If it fails (for example in
  another worktree), the upstream can already be gone. `DeletedBranch` records each outcome.
  There's no rollback across branches or checkouts.
