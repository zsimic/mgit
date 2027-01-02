# Git reads and invalidation

`mgit -vv` shows which reads a [snapshot](./model.md) actually needed. `test_verbose` and
`test_main` in `tests/test_cli.py` guard call counts. Don't request cleanup on a snapshot that
a switch, fetch or pull is about to discard.

- `Refs` gets HEAD and tracking data from one `for-each-ref`. A detached or unborn HEAD needs
  extra calls. This keeps the worktree scan separate. `Worktree` reads porcelain v2 with
  `-z` for literal paths and a rename's separate source.
- Only `branches` asks for `BranchActivity`, and `groom --dry-run` when it would switch branch. On Git
  without `%(ahead-behind:)` it retries without distances to the base. The [cleanup](./safety.md) test
  uses `--merged` independently.
- `Cleanup` shares verdicts by tip oid **and** eligibility for the gone-upstream check. It
  reads reachable tips once, then uses `merge-tree --write-tree` as needed. This can create
  Git objects without changing refs or working files. Git 2.34 lacks this form of `merge-tree`.
  Branches then need a reachable tip to qualify.

Git 2.34 also needs the line-based fallback in `Git.worktree_records()`. When Git 2.41 becomes
the minimum, drop that fallback, the branch distance retry and the `check-attr` retry without
`--source` in the contributors report.

## A squash finished in another checkout

The last push may never have reached this clone. With a gone `origin` upstream and remote
base, `Cleanup._conflicts()` checks that merging changes only regular files in conflict.
`Conflict.extended()` first compares blobs with `--numstat`. It rejects deletions and binary
data before comparing the added lines.

If both sides added a file, insertions suffice. Otherwise they might restore a deletion.
Require identical ancestor ranges and preserve local additions in order within each range,
consuming repeated lines once. See `test_groom_stale_branch_finished_elsewhere`.

Later edits can hide this evidence. After patch matching fails, retry only when no other
files would change today. Try up to eight earlier candidate commits touching all the branch's
paths. One tree must account for the **whole** branch at once.

## Patch-ids without `git cherry`

On conflicts `_landed()` skips base merges. A merge in the topic, such as GitHub's "Update branch",
counts only for the files it left unlike all its parents (`git log -c`). Usually there are none.
Otherwise it can contain work of its own, and has no patch-id: only the whole branch can match then, as
a squash. See `test_groom_keeps_merge_resolution`. For ordinary commits, equivalent patches
touch the same files. Filter by paths where possible, using literal pathspecs and `--full-diff`
to retain changes outside them. Only read a potential squash diff if some candidate touches
a subset of the topic's paths. Its raw headers give the exact set.

One `log -p` and one `patch-id --verbatim` cover remaining candidates. Spaces can change
a string literal or indentation. Every nonempty topic commit needs a match unless the
whole squash matches or an earlier tree accounts for the branch. The squash patch goes
first, identified by the null oid. Disable external diffs, text conversion, color and renames.
Full blob IDs matter for binary changes. See [decoding](./running-git.md#decoding).

On an old branch `git cherry` took 2.5 s for 28,469 base commits. Filtering by any shared file
still read 64 MB in 4.5 s. Exact sets took 0.6 s with unchanged verdicts across 90 checkouts.
A branch adding then deleting 11,521 files went from 226 MB and a decoding crash to 0.1 s.

## Freshness is the `FETCH_HEAD` mtime

Git 2.54 touched it even on a failed fetch. A linked worktree considers the newest of its own and the
common file. A fresh clone can lack both. Status then omits the age. For history reports
`Snapshot.as_of` also tries the initial clone reflog entry. [Health](./health.md) and `fetch --if-old`
treat an empty `FETCH_HEAD` as suspect even when recent.
