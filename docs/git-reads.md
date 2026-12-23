# Git reads and invalidation

Every read happens on first access to the class it feeds, and its result lives as long as the
`Snapshot` holding it. `mgit -vv` lists the git commands run: on a clean checkout, plain `mgit` runs
`for-each-ref`, `for-each-ref --merged` (for the `†` markers), `status`; `mgit b` adds the
`BranchActivity` read (`test_verbose` pins both).

| Read | Feeds | When |
| --- | --- | --- |
| mtime of `FETCH_HEAD` (own git dir, and common dir for a linked worktree) | `Freshness` | first `snapshot.freshness` |
| marker files in the git dir (`MERGE_HEAD`, `rebase-merge`, ...) | `Snapshot.operation` | before a pull (`pull`, `groom`) |
| files under `refs/`, index header, commit-graph and `shallow` files | `Tuning` | first `snapshot.tuning` (the `⎈`) |
| `git config --get-regexp` | `Tuning` | then, only for a checkout with many refs or files, see [tune](./tune.md) |
| `git for-each-ref refs/heads refs/remotes` | `Refs`, `Head`, `Branch`, `Upstream` | first `snapshot.refs` |
| `git rev-parse --verify --quiet HEAD` | `Head` | only when `HEAD` is on no existing branch: the commit when detached |
| `git symbolic-ref --short HEAD` | `Head` | only when the above fails: the name of an unborn branch |
| `git status --porcelain=v2 --branch -z` | `Worktree` | first `snapshot.worktree` |
| `git for-each-ref --merged=<base>` | `Cleanup` | first cleanup verdict asked |
| `git merge-tree --write-tree` | `Cleanup` | each branch (or upstream) tip not listed by `--merged`, when asked about |
| `git diff --name-only`, then blob diffs | `Cleanup`, `Conflict` | conflicts on a local branch whose upstream on `origin` is gone, with a remote base |
| `git log --name-only` (twice), `git diff --raw -p <base>...<ref>`, `git log -p` + one `git patch-id` | `Cleanup` | conflicts still unresolved after the above: the per-commit and squash checks (no `diff` for a single commit) |
| `git merge-tree` at earlier base commits, then the same diffs | `Cleanup`, `Conflict` | then, for a gone upstream as above: up to `max_squash_candidates` of them |
| `git for-each-ref refs/heads` with `%(upstream:track)`, `%(ahead-behind:<base>)`, last commit | `BranchActivity` | first `branch.activity`: `mgit b` only |
| `git log --left-right <branch>...<upstream>`, dates, parents, author | `Rewrite` | first `branch.rewrite`, asked only when `↑` and `↓` are both non-zero |
| first line of `logs/HEAD` | `Snapshot.as_of` | `mgit report`, for a clone with no `FETCH_HEAD` |
| `git log -z --no-merges <base>`, author and date | `History` | `mgit report` |
| `git for-each-ref refs/tags` | `Release` | `mgit report health` |
| `git ls-tree <base>`, `git cat-file` on its license files | `License` | `mgit report health` |
| `git ls-files --others --ignored --directory`, `--cached`, `--cached --ignored`, then `git check-ignore` | `Ignored` | `mgit report ignored` |
| `git ls-files --others` | `Ignored.hints` | `mgit report ignored` |
| `git log --numstat` on those commits, by chunks, then `git check-attr` on their paths | `LineCounter` | `mgit report contributors --lines` |
| `git rev-list --count <before>..<after>` | `Pulled` note | after a pull that moved `HEAD`, for `pulled ↓3` (or `switched to main ↓3`) |

- `Head` comes from `%(HEAD)` in `for-each-ref`, not from `git status`, a worktree scan, slow in
  large checkouts: only what shows pending changes pays for it (`mgit b` does, on the `HEAD` row).
- `%(ahead-behind:)` needs git 2.41+: on older git, `Refs.activity` retries without it, and
  `mgit b` shows no distance from the base. It is not used instead of `--merged` for that reason.
- `status -z` gives paths as they are (no quoting, spaces kept), and a rename's origin as an entry
  of its own: each entry type is split into its known number of fields.
- The squash check writes nothing: `git diff <base>...<ref>` is the patch a squash commit would
  have (diffed from the fork point, as `git merge-base` would pick it), and gets the same patch-id.
  Its `--raw` lines name the files, quoted like `git log --name-only`'s, and `git patch-id` skips
  them. The patch goes first into the one `git patch-id` run, which then gives it the null oid.
- Patch reads pass `--no-ext-diff --no-textconv --no-color` (`Cleanup.plain_diff`): a diff driver,
  text filter or forced color in the user's config would change the patches, and their patch-ids.

## A squash finished in another checkout

The last push may never have been fetched here. The squash can touch more files than the local
tip, and even an insertion among the local lines can make `merge-tree` conflict. `Cleanup._conflicts`
compares the conflicted tree with the base to catch any other file the branch would change.
`Conflict` uses the blobs from Git's merge stages. Insertions alone could restore a local
deletion, so both diffs against the ancestor must edit the same line ranges. Each range must keep
the local additions in order, including repeats. A file both sides added has no ancestor (stages 2
and 3 only): the base's version must then only insert lines into the local one. `--numstat` goes
first for each conflict: it compares bytes (the hunk reads go through text mode, which folds line
endings), and rejects the common case in one call.

Later edits on the base can hide that evidence. If merging today changes only the conflicted
files, `Cleanup._landed` repeats the check at earlier base commits touching every path the branch
touched: a clean merge there must leave that commit's tree as it is, a conflicted one must pass the
same check. The branch's work must be in that one commit's tree, which need not be the commit that
brought it. Only the first eight matches in `git log` order are tried (`max_squash_candidates`), to
bound the cost for a branch touching a busy file. It comes last: the squash check below is
already paid for by then.

## Patch-ids without `git cherry`

The per-commit patch-id check in `Cleanup._landed()` answers what `git cherry <base> <ref>` would,
faster. `git cherry` computes a patch-id for every base commit the branch doesn't have: 28,469 for
a branch forked 19 months ago in a large repo, 2.5 s. An equivalent commit touches exactly the same
files, so `_landed()` lists the files of the base commits touching any of the branch's
(`--full-diff --name-only`, cheap: no diff content), and computes patch-ids only where one may
match. The per-commit check needs every branch commit to find a base commit with its file set,
else none of the branch's patches are read. The squash diff is read only when a base commit
touches nothing outside the branch's files, its patch-id computed only when one has the squash's
exact file set. One `git log -p` and one `git patch-id` cover what's left; often nothing is, and
neither runs. Only listing them was not enough: 198 commits there touched some of the same files,
giant ones included, 64 MB of patches, 4.5 s. Now 0.6 s, same verdicts on 90 checkouts. And a
branch adding 11,521 files in one commit, then removing them in another, piped 226 MB of patches
through for nothing: 4.8 s, then a crash on a Latin-1 byte. Now 0.1 s, and no file set matches.
Binary changes are safe: `git patch-id` hashes the blob ids on the `index` line
(`test_groom_keeps_branch_with_another_binary_change`).

## Freshness is the `FETCH_HEAD` mtime

Checked with git 2.54: `git fetch --all --prune` touches `FETCH_HEAD` when nothing is new, creates an
empty one when there are no remotes, and **touches it even when it fails** (exit 128): the mtime says
when a fetch was last *attempted* (with `origin` alone failing, it leaves the file empty:
`Freshness.is_empty`, never the case after a fetch that worked and found nothing new). A fresh clone has
none until its first fetch: no age shown (`HEAD`'s mtime is no fallback, it changes with every
checkout). A linked worktree has its own `FETCH_HEAD`, but shares remote refs, so the newest of its own
and the main one counts.

## Invalidation: one rule

Every `Checkout` method that changes the checkout drops the whole snapshot, freshness included.
The next access re-reads only what it needs. Laziness matters because `main`, `pull` and `groom`
read refs, then change the checkout: `Cleanup` must not run for a snapshot about to be dropped.
`test_main` and `test_verbose` count the git calls.
