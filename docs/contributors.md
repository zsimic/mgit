# Contributors

`History.read()` in `src/mgit/people.py` reads non-merge commits on [the base](./model.md)
once. `Contributors` selects a time window and resolves [identities](./who-is-who.md)
**within that window**. [Health](./health.md) reuses the same history for two windows.

Use the author for credit (a forge can be the committer) and the committer timestamp for
chronology. Add the base's `.mailmap` via `mailmap.blob` because the working copy can be on a
feature branch. A squash counts once. People and bots have separate share denominators.
"Wrote half" measures commit concentration, which needn't reflect maintenance responsibilities.

## `--since` and `--trend`

`Since` parses dates locally and durations relative to `Snapshot.as_of`, falling back to now.
Git can interpret `90d` as a year and its `--since` walk can stop at an out-of-order commit.
Reading the full log took 0.2 s for 19,230 commits in ruff.

`Periods.even()` splits the interval into 12 equal parts, independent of calendar months.
Each row scales to its own peak with a minimum scale of eight so one commit stays small.
A dot for zero avoids Rich stripping trailing spaces and shifting the trend.

## `--lines`

`LineCounter` counts added and removed lines for the selected commits. Ranking stays by commits.
`-M` avoids charging pure moves. Skip binaries and shallow boundary commits (Git would count the
whole tree). Refuse partial clones before Git starts downloading historical blobs.

Chunk `log --numstat` across workers. Sort paths before `check-attr` to avoid rereading attributes
per directory (20 s to 2 s on bun). Prefer the base's attributes, falling back to the checkout
when `--source` fails. Explicit generated or vendored settings override filename heuristics.
With no exclusions, check totals against `git log --no-merges --numstat -M` on the same base.

## `--agents`

`Credit` holds an author and the set of agents credited in trailers. A human commit retains
full credit and contributes once to each named agent, including all its lines. Agent shares
can sum above 100%. Agent-authored commits remain in the bot totals.

Recognize `Co-authored-by` agents by known address or login. Treat nonempty `Assisted-by` as
agent credit, using `other` when unknown. In a 43-repo sample these always named agents.
Only final trailers count. Looking inside messages found about 2% more after squashes.

## `--json`

Keep keys stable and additive, and the same as in the other reports: `repo`, `as_of`, `shallow`, and
`trend`, an object of counts per period (`commits`, `people`, `bots`, `agents`) wherever there's one,
its `starts` only at the top. Include everyone regardless of display limits. `id` is unique only within
a report, preferring logins over names. `address_count` gives the number of addresses. `--emails` adds
the raw author breakdown after mailmap. See the [guide](../guide/contributors.md).

## Forks

`MgitConfig.forked_from()` warns when a distinct `upstream` repo suggests a fork. Silently
following it would change the question. A future multi-repo report would need to deduplicate
commits shared by forks and worktrees.
