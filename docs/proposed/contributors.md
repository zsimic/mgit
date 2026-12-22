# `mgit report contributors`

`mgit report contributors [folder] [--since 1y] [--top 10 | --all] [--bots]` (`mgit r c`): who
wrote the commits on the default branch, most commits first, identities merged as
[report](./report.md#who-is-who) says. Same target as `status`: a checkout, or a workspace.

## One checkout

One git call: `git log --no-merges --use-mailmap --format=%aN%x00%aE%x00%at <default>`, the default
branch as `Refs.default_branch` knows it (on `origin` when there is one). Not `HEAD`: a feature
branch would skew it. Sketch:

```console
$ mgit report contributors
1,204 commits by 37 people since 2019-03, 3 wrote half of them
Jane Doe      512  43%  2d
jdoe          201  17%  3w
Sam Lee        98   8%  5mo
⋯ 34 more, --all to see them
```

Name, commits, share, last commit (mgit's ages). The header's "3 wrote half" is the usual bus
factor (a count: low is risky), the busiest's share is the first row.

## A workspace

One row per person across the checkouts of the folder given: commits, repos committed to, last
commit. The target decides the grouping: `mgit report contributors ~/projects` counts all of its
checkouts together, `mgit report contributors ~/projects/api` that one repo. Each checkout's log is
read in the worker threads (`Workspace.completed()`), identities merged once all are in.

## Gotchas

- Reads what git already has, as `status` does: up to date as of the last fetch.
- A shallow clone's history stops early: the header says so (`git rev-parse
  --is-shallow-repository`), its counts are a sample.
- Commits, not lines changed: `--numstat` is far slower, and in a partial (blobless) clone makes
  git download blobs. Rejected.

## Tests

Commits authored through `GIT_AUTHOR_NAME`/`GIT_AUTHOR_EMAIL` in one cached template repo
(`tests/conftest.py`): one CLI test covering mailmap, noreply, domain, name merging and bots, one
on a workspace.
