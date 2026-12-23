# `mgit report health [checkout]`

What depending on an open source project could cost: is it alive, how many people carry it. Signals
side by side, **no score**: an average hides the one that matters, a project can look great on every
row but one and be a single person away from abandoned.

A **cloned** repo only, one per run (`single_only`, as `main`): clone it first (`mgit clone ty`),
then `mgit report health ~/src/astral-sh/ty`. The path is taken as given, no config needed; the
current checkout by default. Most rows come from the checkout itself.

## Rows

Sketch, in the layout of `clone_details()` (close to ruff's numbers on 2026-12-22):

```console
$ mgit report health ~/src/astral-sh/ruff
github.com/astral-sh/ruff  active  fetched 2h ago
  activity  5,091 commits in 1y by 352 people (3,851 the year before), last 4h ago
   carried  3 people wrote half, the busiest 27%
      bots  834 more commits, 14% of all
  releases  46 in 1y, last 5d ago (0.17.8)
    issues  1,738 open; 216 opened in 90d, 111 of them closed
     stars  52,142
   license  MIT
   started  2022-08
```

`active` gives way to `archived` or `no commit in 1y` (by a person). Exact numbers, not ballparks:
they're read once, not pasted into a report that should stay true for months. `--json` has them all,
with the forge's rows absent, and why, when there's no answer.

| Rows                    | Source                                                                |
|-------------------------|-----------------------------------------------------------------------|
| activity, carried, bots | `git log` on the default branch, with the [rules](../who-is-who.md) of `contributors`: people only, bots apart |
| releases                | tags in the window (`git for-each-ref --sort=-creatordate refs/tags`) |
| started                 | the oldest commit: unlike the forge's creation date, it survives a move |
| license                 | a license file at the root, see [below](#license)                     |
| archived, stars, fork (a [warning](../contributors.md#forks)) | forge API: `GET /repos/{owner}/{name}`                                |
| issues                  | forge API: three searches, for their counts only                      |

- **1 year by default**, `--since` to change it, `start` included (see
  [contributors](../contributors.md#--since)). 90 days suits a project as busy as ruff, but had flask
  at 7 commits by one person, and requests at none by a person.
- **The window before**, of the same length, tells growing from fading. One `git log` of the whole
  history gives both, and `started`: `Contributors.read()` reads it all anyway, then keeps what's after
  `start`: it has to be split first, for its records to make one `Contributors` per window. Left out when the project
  is younger than that.
- **Issues** keep a window of 90 days, long enough to see whether anyone answers. Not
  `open_issues_count` from `GET /repos`: it counts pull requests (2,360 for ruff, 1,738 without). Not
  the time to close of the last 100 closed either: that list mixes pull requests in (95 of 100 for
  ruff) and can't be sorted by closing date. No row when the repo has issues turned off.

## Over time

To try: a row per month, which shows what one number for the year hides. matter.js (real numbers), where agents
took over in two months:

```console
month     commits  people  agents  bots
2026-02        72       5     36%   46%
2026-03       287       5     65%   18%
2026-04        76       5     82%   43%
```

It's about the project, so here rather than in `contributors`, whose [`--trend`](../contributors.md#--trend) is
about each person. To reuse from it: `Periods`, given the first of each month, and `Contributors.trend`,
`bot_trend` and `agents.total.trend`, once `count_trends()` ran. Missing: people per period, to count from
`Contributors.commit_times`. `render.sparkline()` would fit the `activity` row. An option, or `--json` only: 12 more
rows are a lot next to 8.

## Fresh or nothing

An old fetch looks like a dead project: a year without one reads `no commit in 1y`.

- Last fetched more than 12h ago (where ages turn orange, `FRESH` in `render.py`, to move to
  `Freshness`): `health` fetches first, with a spinner. A fetch that fails is an error, suggesting
  `--offline`.
- `--offline`: no fetch, no forge. Windows then end at the last fetch, not now, the heading shows its
  age, and `no commit in 1y` is never said.
- Never fetched: a fresh clone has no `FETCH_HEAD`, `Snapshot.as_of` gives the clone's time then.
  Neither one there: fetch.
- A failed fetch touches `FETCH_HEAD` too, leaving it empty (a successful one, with nothing new,
  doesn't): empty means not fresh, whatever its age.

**Only here, not in plain `mgit`.** `health` takes one checkout, is run rarely, uses the network
anyway, and gives wrong answers on old data. `mgit` is run all the time, answers from what's local in
a fraction of a second, already shows the fetch's age, and `mgit f` is one letter away. Fetching for
one checkout but not for a workspace (900 of them would take a while) would make the same command
fast or slow, online or not, depending on the folder it's given.

A shallow clone's history stops early: said in the heading, its counts are a sample.

## License

Best effort, from the checkout only, no network call: a file at the root named `LICENSE*`,
`LICENCE*`, `COPYING*` or `UNLICENSE*`, matched against a few well-known headers. The exact license,
not its family: AGPL-3.0 isn't GPL-3.0, and the ones that aren't open source (BUSL-1.1, SSPL-1.0,
Elastic-2.0) matter most. Several files (`LICENSE-MIT`, `LICENSE-APACHE`) are all named. Anything else
is `unknown`. Detection can be refined later, it's not what the report is about.

## Forge API

For what only the forge knows, on by default: `archived` matters most, and git can't tell.

- github.com only, at `https://api.github.com`, for an `origin` that `link_segments()` (and the
  host aliases, built-in or from the config when there is one) says is there. Any other host: the
  local rows only, saying why. GitLab when someone asks, GitHub Enterprise maybe later: this is for
  open source projects.
- **Never in the way of the local rows**: rate limited, timed out, refused, the forge's rows are
  replaced by one line saying why (`github.com: rate limited until 15:40, set GH_TOKEN to raise the
  limit`), and the exit code is non-zero. Never rows of `?`, they'd read like a dead project.
- Unauthenticated, github.com allows 60 calls an hour per IP, and 10 searches a minute: enough for a
  few reports. No `GET /rate_limit` first, each response's `x-ratelimit-*` headers tell.
- `urllib.request` and `json`: no new dependency. `User-Agent: mgit` (GitHub refuses requests
  without one), a timeout, no retry.

## The token goes to its host only

`GH_TOKEN`, else `GITHUB_TOKEN` (gh's order), is optional: it raises the limits. mgit's first secret,
so these are guarantees, each pinned by a test:

- Sent to `https://api.github.com` and nowhere else: exact host, https, checked where the header is
  added, not where the URL is built.
- **Redirects are not left to `urllib`**: it copies every header, `Authorization` included, to
  whatever host the redirect names. They do happen, a renamed repo answers 301 to
  `/repositories/<id>`. Ours follows one only to that same scheme and host, a few at most, anything
  else is an error.
- `origin` is input, not to be trusted: exactly two path segments, `owner` and `name`, made of
  letters, digits, `.`, `_` and `-` (neither being `.` or `..`), quoted in the URL and in searches.
- Never shown: not in `-v` or `-vv`, not in an error, not in a `repr()`.
- Only read from these two variables: mgit runs no `gh auth token`, reads no credential store, and
  never prompts. A token GitHub refuses (401) is said so, not retried without it.

## Plan

1. Split `Contributors.read()`, for [two windows](#rows) from one `git log`.
2. The rows read from the checkout, in a `health.py` after `people.py`: `ProjectHealth`. With
   [fetching](#fresh-or-nothing), `--json`, and a guide page: useful as is.
3. The forge's rows, with `Forge`, the API client: mgit's first HTTP client, the costliest part.
   [Config](../config.md), [clone](../clone.md) and `guide/commands.md` (`report` only reads) say mgit calls no
   forge API, or changes nothing: to update then. What a forge returns is
   whatever its users typed: safe to show as long as it goes through `render.console()`, which drops
   control characters (see [output](../output.md#gotchas)).

## Not in scope

Repos not cloned, hand-maintained facts (who backs a project, editor support), package registries
(per language), a cache between runs, several repos per run.

## Tests

A cached template checkout with tags and a `LICENSE`, commits dated on both sides of the window. A
`Forge` taking a transport: tests give it canned JSON, never the network. The token's guarantees run
against the real redirect handling, with local servers (as `auth_url` does): a redirect to another
host must fail, and that host see no request. Freshness: old, empty and missing `FETCH_HEAD`,
`--offline`, a fetch that fails.
