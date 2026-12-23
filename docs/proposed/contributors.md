# `mgit report contributors`

`mgit report contributors [checkout] [--since 1y] [--top 10 | --all] [--bots]` (`mgit r c`): who
wrote the commits on the default branch, most commits first, identities linked and bots set apart as
[report](./report.md#who-is-who) says. One checkout (`single_only`), the current one by default,
its whole history unless `--since` is given.

One git call for the history: `git log -z --no-merges --format=%ct%x09%aE%x09%aN <default>`, the
default branch as `Refs.default_branch` knows it (on `origin` when there is one). Not `HEAD`: a
feature branch would skew it. 0.16 s for ruff's 19,230 commits. Sketch:

```console
$ mgit report contributors
1,204 commits by 37 people since 2019-03, 2 wrote half of them
Jane Doe      512  43%  2d
Alex Roe      201  17%  3w
Sam Lee        98   8%  21w
⋯ 34 more, --all to see them
312 more commits by 3 bots, --bots to see them
```

Name, commits, share of people's commits, last commit (mgit's ages). The header's "2 wrote half" is
the usual bus factor (a count: low is risky), the busiest's share is the first row.

With `--bots`, bots get rows of their own after the people, dim, with commits and last commit but no
share: the header's numbers stay about people. A history with only bots in the window says so.

## Gotchas

- Reads what git already has, as `status` does, and doesn't fetch: a few missing days change little
  in years of history. The header gives the last fetch's age once it's orange (12h). `--since` counts
  back from the last fetch, as in [health](./health.md#fresh-or-nothing).
- It reports on `origin`, a fork included, with a [warning](./report.md#forks) then.
- A shallow clone's history stops early: the header says so (`git rev-parse
  --is-shallow-repository`), its counts are a sample.
- Commits, not lines changed: `--numstat` is far slower, and in a partial (blobless) clone makes
  git download blobs. Rejected.
- A pull request squashed into one commit counts once, for its author: `Co-authored-by` trailers
  aren't read.

## Not now: a workspace

One row per person across a folder's checkouts. Useful on a team's repos, less so on a folder of
open source clones, where it ranks people from unrelated projects (one organization's repos, as
`~/src/pypa`, being the fun exception). If it comes back: count each commit once, by its hash, or
linked worktrees and forks of the same repo count twice.

## Tests

Commits authored through `GIT_AUTHOR_NAME`/`GIT_AUTHOR_EMAIL` in one cached template repo
(`tests/conftest.py`): one CLI test covering `.mailmap` (from the default branch, another one
checked out), both noreply forms, links, junk, bots and an escape sequence in a name; one on
`--since` (units, a date, refused values). The bot and link rules also get a table of (name,
address) cases, extended by the [tuning](./report.md#tuning-on-real-histories).
