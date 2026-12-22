# Object model

All in `src/mgit/model.py`, on top of `Git` (`git.py`):

```text
Workspace ─> Checkout ─┬─> Git ─> GitRun         (runs git commands)
                       └─> Snapshot ─┬─> Freshness
                                     ├─> LocalWork (lazy: stashes, unpushed commits, other worktrees)
                                     ├─> Tuning ─> TuneStep
                                     ├─> Worktree ─> FileChange
                                     └─> Refs ─┬─> Head
                                               ├─> Ref (all, by refname)
                                               ├─> Branch ─┬─> Upstream ─> Ref
                                               │           ├─> BranchActivity (lazy, `mgit b`)
                                               │           ├─> Rewrite (lazy, when diverged)
                                               │           └─> BranchCleanup (lazy)
                                               └─> Cleanup (lazy) ─> Absorbed (per commit)
GroomPlan(Checkout)    Report ─┬─> notes: str, Pulled, Deleted ─> DeletedBranch
TunePlan(Checkout) ─> TuneCall └─> Problem
Overview(Workspace) ─> Tally (per first level: `{group}`, or a checkout)
```

- `Checkout` is a working tree: main, linked worktree or submodule. Its git dir comes from `.git`,
  a folder or a file with a `gitdir:` line, read without calling git. Every method changing it
  (`fetch()`, `checkout()`, `pull()`, `delete()`, `optimize()`) returns its `GitRun` and drops the snapshot,
  whether git succeeded or not.
- `Snapshot` is one moment of a checkout: `freshness`, `refs`, `worktree` and `operation` are each
  read on first access, see [git reads](./git-reads.md). `pull_blocker` is the rule of
  [pull](./safety.md).
- `Refs` builds each `Branch` with its upstream resolved: `%(upstream)` names the tracking ref,
  looked up in the refname index, its absence means the upstream is gone. Remote refs nobody tracks
  stay plain `Ref`s. `Refs.remote` is `origin`, the one remote mgit works with: default branch,
  cleanup base, remote deletion. The base is `origin/<default>`, the local default branch without it.
- `Branch.cleanup` (a `BranchCleanup`, or None) asks `refs.cleanup.absorbed()` about the local
  ref, then about the upstream ref when that one must go too (on `origin`, not the default branch,
  base on `origin`). A branch and a live upstream at the same commit share a cached verdict.
  A gone upstream on `origin` can qualify for an [extra check](./git-reads.md#a-squash-finished-in-another-checkout),
  so that verdict is cached separately.
  `Absorbed.SQUASHED` (squash, rebase or cherry-pick) shows as "squash-merged" in `mgit b`,
  `MERGED` as "merged".
- `Branch.rewrite` explains a divergence (`↑1 ↓1`) where both sides hold the same commits, one
  side having rewritten them: amend and rebase keep a commit's author and author date, and give it a
  new committer date. Matching author and author date make twins, the newer committer date tells
  who rewrote: `AMENDED` (one commit each side, same parents) or `REWRITTEN` here, `FORCE_PUSHED`
  upstream. `TANGLED` when the side that didn't rewrite also got commits without a twin: a
  force-push would drop them. Twins are counted (same-second commits). None without any twin (a
  plain divergence), or when same-second committer dates can't tell a side. Callers ask only when
  both `↑` and `↓` are non-zero: its `git log` costs nothing to an undiverged branch.
- `LocalWork` is what a checkout has besides its pending changes, lost if it were cloned again:
  `mgit pending` lists it, `LocalWork.lost()` counts it (uncommitted changes included) for
  [audit](./audit.md). Each part is read on first access: `mgit overview` needs only two.
- `Overview` adds up a `Tally` per checkout of a workspace (`Tally.read()`, in a worker thread: the
  reads of `mgit` and `mgit pending`, nothing fetched), by first level in it. `mgit overview` with
  no folder recaps each of `CloneConfig.roots()`, the folders `clone audit` audits too.
- `Report` collects what a command says beyond the status: notes in the order added (plain text,
  or `Pulled` and `Deleted`, which name branches for the renderer to color), and `Problem`s, each
  with a `short` form (a workspace row) and a `full` one (git's whole message, for one checkout).
  A command fails (exit code 1) when any checkout had a problem.
- `GroomPlan` holds `groom`'s steps, so the CLI command is one line. `TunePlan` turns the
  `TuneStep`s `Snapshot.tuning` found missing into `TuneCall`s, each a git command
  ([tune](./tune.md)): `calls()` hands them out one at a time, the caller running each before
  asking for the next, so one checkout shows a command before it runs, and the probe's outcome
  picks the next one. No `Report`: `tune` shows what it ran, not the status.

## Errors

Reads use `Git.output()`/`.lines()` (or `run().checked()`), which raise `MgitError` on failure;
changes return the `GitRun` for the caller to report. `Cleanup` is the exception past its
`--merged` read: the others use `Git.run()`, and a failure means "not absorbed", the branch is
kept (see [safety](./safety.md)).

`main()` prints an `MgitError` to stderr and exits with its `exit_code`, no `sys.exit()` deeper
down: tests call the model without catching `SystemExit`.
