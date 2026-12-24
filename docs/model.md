# Object model

The checkout model in `src/mgit/model.py` separates reads at a point in time from actions.
`Checkout` owns a path, [Git](./running-git.md) and a lazy `Snapshot`. Each `_change()`
drops the snapshot before invoking Git, even if Git fails. Keep observations needed for
later steps (such as a deletion lease) on the plan.

```text
Workspace → Checkout ┬→ Git → GitRun
                     └→ Snapshot ┬→ Freshness, LocalWork, Tuning
                                 ├→ Worktree → FileChange
                                 └→ Refs ┬→ Head, Ref
                                         ├→ Branch → Upstream, BranchActivity, Rewrite, BranchCleanup
                                         └→ Cleanup → Absorbed
```

## From a folder to a snapshot

- Without a folder, `target_folder()` first walks up to the innermost checkout. With an explicit
  path `find_target()` checks that exact directory, then tries `Workspace.scan()`. Scanning combines
  direct children **and** [configured layouts](./config.md#clone-rules), skipping hidden paths.
- A `.git` file can identify a linked worktree or submodule. Operation markers and index
  belong to the individual checkout. Linked worktrees share refs, objects and stashes.
- `Snapshot` reads refs, worktree, freshness, local work and [tuning](./tune.md) independently
  on demand. See [Git reads](./git-reads.md) for costs and exceptions.

## Branches and base

`Refs` indexes local and remote-tracking refs before resolving each `Branch` and `Upstream`.
Missing tracking refs mean “gone”. `Head` also represents detached and unborn states.

The default name comes from `origin/HEAD`, then an existing `main` or `master` (in that order),
finally `main`. `Refs.base` prefers `origin/<default>`, falling back to the local default.
[Cleanup](./safety.md) needs a base to offer deletions. History reports require one to run.

## Divergence

Only ask `Branch.rewrite` when both ahead and behind. `Rewrite.detect()` pairs commits by
author email and author timestamp, counting repeats. Newer committer times suggest which side
rewrote history. A tie or no matching pairs leaves the direction unknown.
Unmatched work on the older side yields `TANGLED`. One local replacement with the same parents
suggests `AMENDED`. This inference explains status and pull refusals, never deletion eligibility.

## Results

`Report` keeps ordered notes and `Problem` objects for [rendering](./output.md). A problem
fails the command. `TunePlan` instead yields each call before it runs so the CLI can show it
and the probe can choose the next step.

`LocalWork` serves `pending`, [audit](./audit.md) and `overview`. Unpushed commits are reachable
from HEAD or local branches and absent from **all** remote-tracking refs. `Tally` counts
checkouts with changes or unpushed work, individual stashes and cleanup candidates. `Overview`
groups by first path component and excludes stale fetches from the pending ranking.
