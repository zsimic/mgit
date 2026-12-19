# Git reads and invalidation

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
| `git cherry <base> <ref>` | `Cleanup` | each commit whose `merge-tree` conflicts |
| `git merge-base`, `git commit-tree`, `git cherry` | `Cleanup` | then, for one with more than one commit of its own: the squash check, its throwaway commit has fixed dates, the same object on every run |
| `git for-each-ref refs/heads` with `%(upstream:track)`, `%(ahead-behind:<base>)`, last commit date and subject | `BranchActivity` | first `branch.activity`: `mgit b` only (without `%(ahead-behind:)` before git 2.41) |

The `for-each-ref` format has `%(upstream)` (the tracking ref, for the lookup), plus
`%(upstream:remotename)` and `%(upstream:remoteref)`: remote deletion pushes to those.

## Invalidation: one rule

Every `Checkout` method that changes the checkout (fetch, checkout, pull, branch deletion) drops
the whole snapshot. The next access re-reads what it needs, freshness included.

This costs no extra git calls in the current flows. `groom` deletes branches after a pull, which
already dropped the worktree state, and only the final status line reads it again.

## Laziness stays

`main` and `pull` read refs, then change the checkout. `Cleanup` must not run for a snapshot that
is about to be dropped: `test_main` counts `--merged` calls in the `-v` output (one).

## Considered, not proposed

- Reading `Head` from `git status` (`# branch.head`) instead of `for-each-ref`: `mgit b` would then
  pay for a worktree scan, slow in large checkouts. See [choice 8](./decisions.md).
- `%(ahead-behind:<base>)` instead of `--merged`: needs git 2.41+, and saves one lazy call. `mgit b`
  uses it for distances only, and does without on older git.
