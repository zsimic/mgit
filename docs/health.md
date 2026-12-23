# Health

`mgit report health` (`mgit r h`): **what one signs up for by adopting a project**: who is behind it,
its pace, its license. Made to choose between tools (`ty` or `pyrefly`?), and candidates usually all
have recent commits: who carries them and their license tell more, so these two rows are near the top.
Signals side by side, **no score**: an average hides the one that matters, a project can look great on
every row but one and be a single person away from abandoned. What users see is in the
[guide](../guide/health.md).

`ProjectHealth` (`src/mgit/health.py`) holds the answers, most of them read from the checkout; its
`ask_forge()` gets the rest from GitHub, through `Forge` (`src/mgit/forge.py`: `repo()` is `GET /repos`,
`issue_counts()` the searches); `render.HealthReport` words the rows.

## The rows

- **Two windows from one `git log`**: `History` reads it all, `History.contributors()` makes a
  `Contributors` of the window, and one of as long before (growing, or fading?), left out when the
  project is younger than that.
- **The same numbers as `mgit report contributors --since 1y`**: people only, and windows ending at the
  last fetch.
- 1 year by default: 90 days suits a project as busy as ruff, but had flask at 7 commits by one person.
- **Releases are tags with a digit in them**: `nightly` or `canary` only move along. Pre-releases count
  (over a thousand a year for codex). A fetch only brings the tags of commits on some branch, `--depth`
  none: `unknown` then, while a full clone without any says `no tags`.
- **Started** is the oldest commit: unlike the forge's creation date, it survives a move.
- **Always the same rows**, a dim `unknown` for what there's no answer to: `HealthReport.rows()`. With
  `--json`, the same keys, null (`trend` only has the known ones).
- **`--trend` is 12 equal parts of the window**, as [`contributors`](./contributors.md#--trend) does it
  (`Periods`), and tells what totals hide: over a year, bun went from 80 to 579 commits a month, with 22
  people then 5. The bars on `carried` are the people of each part. Not for stars nor issues: a request
  per hundred stars, or a search per part.
- **Every other row has a trend**: bars right on top of each other are hard to read. Keep it so when
  adding a row.
- **The heading has a state only when it settles the question**: `archived`, or `no commit in 1y`. A
  green `active` came first in every report, and only meant one commit by a person in the window.
  `--json` has the `state` either way.

## Fresh or nothing

With an old fetch, any project looks abandoned: a year without one would read `no commit in 1y`. So
`health` fetches first unless `Snapshot.is_fresh` (12h, where ages turn orange), and a fetch that fails
is an error, with no report at all. An empty `FETCH_HEAD` isn't fresh, see
[git reads](./git-reads.md#freshness-is-the-fetch_head-mtime).

`--offline` takes what's there: no fetch, and from GitHub only what the [cache](#asked-once) has. With
an old fetch, the `state` is then null (unless archived): nothing tells what happened since.

Only here, not in plain `mgit`: that one is run all the time, answers in a fraction of a second, and
already shows the fetch's age. Fetching for one checkout but not for a workspace would make the same
command fast or slow, online or not, depending on the folder it's given.

## License

Best effort, `License.known` against the start of each license file at the root of the default branch
(not of the working tree: `health` fetches, it doesn't pull). Tried on 44 repos: it knows 40, 2 are
`unknown`, 2 have none.

- The exact license, not its family: AGPL-3.0 isn't GPL-3.0, and those that aren't open source (BUSL,
  SSPL...) matter most. `-only` and `-or-later` aren't told apart: the text is the same.
- **Only near the top**: further down, it's a text about which part has which license (bun, GitLab's
  `ee/`). Prose naming a license doesn't count either. Both are `unknown`, with the file to go and read.

## Forge API

For what only the forge knows: archived (git can't tell), stars and issues.

- github.com only: any other host gets one line saying so, not a failure. GitLab when someone asks.
- **Never in the way of the local rows**: `ask_forge()` stops at the first `ForgeError`, which the
  `issues` and `stars` rows then show in place of an answer, and the exit code is 1.
- **No request is wasted** (`test_no_request_wasted`): one `GET /repos` gives all but the issues,
  archived included, and a fork is told by the [`upstream` remote](./contributors.md#forks), as for
  `contributors`.
- **Issues are three searches at most**, for their counts only: `open_issues_count` in `GET /repos` has
  the pull requests too (2,388 for ruff, 1,738 without). The search refuses (422) the old name of a
  renamed repo, which `GET /repos` redirects: it gets the `full_name` that one gave.
- Without a token, GitHub allows 60 calls an hour, and 10 searches a minute: 3 reports.

## Asked once

GitHub's answers are kept 12h (`Freshness.fresh_for`, as a fetch): trying things out hits its limits
fast. With the fetch's own 12h, a report can be **about a day behind** the project, on purpose: it's a
convenience, about months.

`ForgeCache` has a folder per repo, `$XDG_CACHE_HOME/mgit/forge/github.com/<owner>/<name>/`, and a file
per question in it, as old as its last change:

- Each expires on its own, a refusal halfway leaves less to ask the next time, and runs in parallel
  don't lose each other's.
- The file is named after the question (`issues-opened-90d`), not its URL, whose date changes all the
  time. Another window would be another file.
- The folder has the name in `origin`, all of it there even when the repo was renamed: `rm -rf` it to
  ask again. No option for that until someone needs one.
- **Answers only**: a refusal is asked again, setting `GH_TOKEN` or waiting may have changed it.
- Only the fields used, their types checked when read back: a file from another version of mgit, or a
  damaged one, is as good as none. Expired ones stay, a few hundred bytes per repo.

## The token goes to its host only

`GH_TOKEN`, else `GITHUB_TOKEN`, is mgit's one secret. Each of these is pinned by a test in
`tests/test_health.py`:

- **Sent to `Forge.api` and nowhere else**: `Forge._send()` checks the URL's start right where the token
  is added, and every request goes through it.
- **`urllib` doesn't follow redirects** (`NoRedirects`): it would copy `Authorization` to whatever host
  one names. `Forge._get()` does, through the same check: to any other host is an error, nothing is sent
  there.
- **`origin` isn't trusted**, nor the names the forge gives: `Forge.checked_name()` before any goes in a
  URL.
- **Never shown**: not with `-vv`, not in an error or a `repr()`. A token with a line break in it is
  refused before `http.client` sees it, whose error would quote it.
- Only read from these two variables: no `gh auth token`, no credential store, no prompt. One that
  GitHub refuses is said so, not dropped for a retry without it.

Tests can't reach the network: `_no_forge` (`tests/conftest.py`) replaces `send()`, the function in
`forge.py` that opens connections, and hides the user's token.

## Not in scope

Code kept in another repo than the project's own (`ty`'s is in ruff's): the report is about the repo
given, the guide says so.

Repos not cloned, hand-maintained facts (who backs a project), package registries (one per language),
several repos per run.
