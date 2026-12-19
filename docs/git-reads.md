# Git reads and invalidation

Every read happens on first access to the class it feeds, and its result lives as long as the
`Snapshot` holding it. `mgit -v` lists the git commands run: on a clean checkout, plain `mgit` runs
`for-each-ref`, `for-each-ref --merged` (for the `†` markers), `status`; `mgit b` swaps `status`
for the `BranchActivity` read (`test_verbose` pins both).

| Read | Feeds | When |
| --- | --- | --- |
| mtime of `FETCH_HEAD` (own git dir, and common dir for a linked worktree) | `Freshness` | first `snapshot.freshness` |
| marker files in the git dir (`MERGE_HEAD`, `rebase-merge`, ...) | `Snapshot.operation` | before a pull (`pull`, `groom`) |
| `git for-each-ref refs/heads refs/remotes` | `Refs`, `Head`, `Branch`, `Upstream` | first `snapshot.refs` |
| `git rev-parse --verify --quiet HEAD` | `Head` | only when `HEAD` is on no existing branch: the commit when detached |
| `git symbolic-ref --short HEAD` | `Head` | only when the above fails: the name of an unborn branch |
| `git status --porcelain=v2 --branch -z` | `Worktree` | first `snapshot.worktree` |
| `git for-each-ref --merged=<base>` | `Cleanup` | first cleanup verdict asked |
| `git merge-tree --write-tree` | `Cleanup` | each commit not listed by `--merged`, when asked about |
| `git cherry <base> <ref>` | `Cleanup` | each commit whose `merge-tree` conflicts |
| `git merge-base`, `git commit-tree`, `git cherry` | `Cleanup` | then, for one with more than one commit of its own: the squash check |
| `git for-each-ref refs/heads` with `%(upstream:track)`, `%(ahead-behind:<base>)`, last commit | `BranchActivity` | first `branch.activity`: `mgit b` only |

- `Head` comes from `%(HEAD)` in `for-each-ref`, not from `git status`: `mgit b` never pays for a
  worktree scan, slow in large checkouts.
- `%(ahead-behind:)` needs git 2.41+: on older git, `Refs.activity` retries without it, and
  `mgit b` shows no distance from the base. It is not used instead of `--merged` for that reason.
- `status -z` gives paths as they are (no quoting, spaces kept), and a rename's origin as an entry
  of its own: each entry type is split into its known number of fields.
- The squash check's throwaway commit has fixed author, committer and dates
  (`Cleanup.squash_env`): the same object on every run, not a new dangling one each time.

## Freshness is the `FETCH_HEAD` mtime

Checked with git 2.54: `git fetch --all --prune` touches `FETCH_HEAD` when nothing is new, creates
an empty one when there are no remotes, and **touches it even when it fails** (exit 128): the
mtime says when a fetch was last *attempted* (with `origin` alone failing, it leaves the file
empty). A fresh clone has none until its first fetch: no age shown (`HEAD`'s mtime is no fallback,
it changes with every checkout). A linked worktree has its own `FETCH_HEAD`, but shares remote
refs, so the newest of its own and the main one counts.

## Invalidation: one rule

Every `Checkout` method that changes the checkout drops the whole snapshot, freshness included.
The next access re-reads only what it needs. Laziness matters because `main`, `pull` and `groom`
read refs, then change the checkout: `Cleanup` must not run for a snapshot about to be dropped.
`test_main` and `test_verbose` count the git calls.
