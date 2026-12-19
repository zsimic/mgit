# Git reads and invalidation (proposed)

Every git read happens on first access to the class it feeds, and its result lives as long as the
`Snapshot` holding it.

| Read | Feeds | When |
| --- | --- | --- |
| mtime of `FETCH_HEAD` (own git dir, and common dir for a linked worktree) | `Freshness` | first `snapshot.freshness` |
| `git for-each-ref refs/heads refs/remotes` | `Refs`, `Head`, `Branch`, `Upstream` | first `snapshot.refs` |
| `git rev-parse --verify --quiet HEAD` | `Head` | only when `HEAD` is on no existing branch: the commit when detached |
| `git symbolic-ref --short HEAD` | `Head` | only when the above fails: the name of an unborn branch |
| `git status --porcelain=v2 --branch -z` | `Worktree` | first `snapshot.worktree` |
| `git for-each-ref --merged=<base>` | `Cleanup` | first cleanup verdict asked |
| `git merge-tree --write-tree` | `Cleanup` | each commit not listed by `--merged`, when asked about |

The `for-each-ref` format adds `%(upstream)` (the tracking ref, for the lookup) to today's fields,
and keeps `%(upstream:remotename)` and `%(upstream:remoteref)`: remote deletion pushes to those.

## Invalidation: one rule

Every `Checkout` method that changes the checkout (fetch, checkout, pull, branch deletion) drops
the whole snapshot. The next access re-reads what it needs, freshness included: no more `age = 0`.

This costs no extra git calls in the current flows. `groom` deletes branches after a pull, which
already dropped the worktree state, and only the final status line reads it again. The table in
[design.md](../design.md) shrinks to that one sentence.

## Laziness stays

`main` and `pull` read refs, then change the checkout. `Cleanup` must not run for a snapshot that
is about to be dropped: today's `test_main_only_evaluates_cleanability_for_reported_snapshot` checks
this by monkeypatching, the rewrite counts `--merged` calls in the `-v` output instead.

## Considered, not proposed

- Reading `Head` from `git status` (`# branch.head`) instead of `for-each-ref`: `mgit b` would then
  pay for a worktree scan, slow in large checkouts. See [choice 8](./decisions.md).
- `%(ahead-behind:<base>)` instead of `--merged`: needs git 2.41+, and saves one lazy call.
