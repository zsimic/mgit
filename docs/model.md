# Object model

All in `src/mgit/model.py`, on top of `Git` (`git.py`):

```text
Workspace ─> Checkout ─┬─> Git ─> GitRun         (runs git commands)
                       └─> Snapshot ─┬─> Freshness
                                     ├─> Worktree ─> FileChange
                                     └─> Refs ─┬─> Head
                                               ├─> Ref (all, by refname)
                                               ├─> Branch ─┬─> Upstream ─> Ref
                                               │           ├─> BranchActivity (lazy, `mgit b`)
                                               │           └─> BranchCleanup (lazy)
                                               └─> Cleanup (lazy) ─> Absorbed (per commit)
GroomPlan(Checkout)    Report ─┬─> notes: str, Pulled, Deleted ─> DeletedBranch
                               └─> Problem
```

- `Checkout` is a working tree: main, linked worktree or submodule. Its git dir comes from `.git`,
  a folder or a file with a `gitdir:` line, read without calling git. Every method changing it
  (`fetch()`, `checkout()`, `pull()`, `delete()`) returns its `GitRun` and drops the snapshot,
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
  base on `origin`). Verdicts are computed on first ask and cached per commit, so a branch and its
  upstream at the same commit cost one check; nothing is written back into `Branch`.
  `Absorbed.SQUASHED` (squash, rebase or cherry-pick) shows as "squash-merged" in `mgit b`,
  `MERGED` as "merged".
- `Report` collects what a command says beyond the status: notes in the order added (plain text,
  or `Pulled` and `Deleted`, which name branches for the renderer to color), and `Problem`s, each
  with a `short` form (a workspace row) and a `full` one (git's whole message, for one checkout).
  A command fails (exit code 1) when any checkout had a problem.
- `GroomPlan` holds `groom`'s steps, so the CLI command is one line.

## Errors

Reads use `Git.output()`/`.lines()` (or `run().checked()`), which raise `MgitError` on failure;
changes return the `GitRun` for the caller to report. `Cleanup` is the exception past its
`--merged` read: the others use `Git.run()`, and a failure means "not absorbed", the branch is
kept (see [safety](./safety.md)).

`main()` prints an `MgitError` to stderr and exits with its `exit_code`, no `sys.exit()` deeper
down: tests call the model without catching `SystemExit`.
