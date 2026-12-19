# Git reads and invalidation

Every read happens on first access to the class it feeds, and its result lives as long as the
`Snapshot` holding it. `mgit -v` lists the git commands run: on a clean checkout, plain `mgit` runs
`for-each-ref`, `for-each-ref --merged` (for the `†` markers), `status`; `mgit b` adds the
`BranchActivity` read (`test_verbose` pins both).

| Read | Feeds | When |
| --- | --- | --- |
| mtime of `FETCH_HEAD` (own git dir, and common dir for a linked worktree) | `Freshness` | first `snapshot.freshness` |
| marker files in the git dir (`MERGE_HEAD`, `rebase-merge`, ...) | `Snapshot.operation` | before a pull (`pull`, `groom`) |
| `git for-each-ref refs/heads refs/remotes` | `Refs`, `Head`, `Branch`, `Upstream` | first `snapshot.refs` |
| `git rev-parse --verify --quiet HEAD` | `Head` | only when `HEAD` is on no existing branch: the commit when detached |
| `git symbolic-ref --short HEAD` | `Head` | only when the above fails: the name of an unborn branch |
| `git status --porcelain=v2 --branch -z` | `Worktree` | first `snapshot.worktree` |
| `git for-each-ref --merged=<base>` | `Cleanup` | first cleanup verdict asked |
| `git merge-tree --write-tree` | `Cleanup` | each branch (or upstream) tip not listed by `--merged`, when asked about |
| `git diff --name-only`, then blob diffs | `Cleanup`, `Conflict` | conflicts on a local branch whose upstream on `origin` is gone, with a remote base |
| `git log --name-only` (twice), `git log -p` + `git patch-id` | `Cleanup` | conflicts still unresolved after the above |
| `git merge-base`, `git commit-tree`, then the same | `Cleanup` | then, for one with more than one commit of its own (per the first `git log`): the squash check |
| `git for-each-ref refs/heads` with `%(upstream:track)`, `%(ahead-behind:<base>)`, last commit | `BranchActivity` | first `branch.activity`: `mgit b` only |
| `git log --left-right <branch>...<upstream>`, author, dates, parents | `Rewrite` | first `branch.rewrite`, asked only when `↑` and `↓` are both non-zero |
| `git rev-list --count <before>..<after>` | `Pulled` note | after a pull that moved `HEAD`, for `pulled ↓3` (or `switched to main ↓3`) |

- `Head` comes from `%(HEAD)` in `for-each-ref`, not from `git status`, a worktree scan, slow in
  large checkouts: only what shows pending changes pays for it (`mgit b` does, on the `HEAD` row).
- `%(ahead-behind:)` needs git 2.41+: on older git, `Refs.activity` retries without it, and
  `mgit b` shows no distance from the base. It is not used instead of `--merged` for that reason.
- `status -z` gives paths as they are (no quoting, spaces kept), and a rename's origin as an entry
  of its own: each entry type is split into its known number of fields.
- The squash check's throwaway commit has fixed author, committer and dates
  (`Cleanup.squash_env`): the same object on every run, not a new dangling one each time.

## A squash finished in another checkout

The last push may never have been fetched here. The squash can touch more files than the local
tip, and even an insertion among the local lines can make `merge-tree` conflict. `Cleanup._conflicts`
compares the conflicted tree with the base to catch any other file the branch would change.
`Conflict` uses the three blobs from Git's merge stages. Insertions alone could restore a local
deletion, so both diffs against the ancestor must edit the same line ranges. Each range must keep
the local additions in order, including repeats.

Later edits on the base can hide that evidence. If merging today changes only the conflicted
files, `Cleanup._landed` can repeat the check at earlier commits touching every path the branch
touched. One commit must account for the whole branch. Only the first eight matches in `git log`
order are tried (`max_squash_candidates`), to bound the cost for a branch touching a busy file.

## Patch-ids without `git cherry`

The per-commit patch-id check in `Cleanup._landed()` speeds up `git cherry <base> <ref>`'s
comparison. `git cherry` computes a
patch-id for every base commit the branch doesn't have: 28,469 for a branch forked 19 months ago
in a large repo, 2.5 s, run twice by the squash check. An equivalent commit touches exactly the
same files, so `_landed()` lists the files of the base commits touching any of the branch's
(`--full-diff --name-only`, cheap: no diff content), and computes patch-ids only for those whose
file set matches. Only listing them was not enough: 198 commits there touched some of the same
files, giant ones included, 64 MB of patches, 4.5 s. Now 0.6 s, same verdicts on 90 checkouts.
Binary changes are safe: `git patch-id` hashes the blob ids on the `index` line
(`test_groom_keeps_branch_with_another_binary_change`).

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
