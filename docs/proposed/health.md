# `mgit report health [checkout]`

What depending on a project could cost: is it alive, how many people carry it, under which license.
Signals side by side, **no score**: an average hides the one that matters, a project can look
great on every row but one and be a single person away from abandoned.

A **cloned** repo only, one per run (`single_only`, as `main`): clone it first (`mgit clone ty`),
then `mgit report health ~/src/astral-sh/ty`. The path is taken as given, no config needed; the
current checkout by default. Most rows come from the checkout itself: few network calls.

## Rows

Sketch, in the layout of `clone_details()` (numbers illustrative):

```console
$ mgit report health ~/src/astral-sh/ruff
github.com/astral-sh/ruff  active  fetched 2d ago
   license  MIT
  activity  1,882 commits in 90d by 120 people, last 4h ago
   carried  3 people wrote half, the busiest 29%
  releases  11 in 90d, last 5d ago (0.17.8)
    issues  closed in 4d (median of the last 100), 1,234 open
     stars  41,203
   created  2022-08
```

`active` gives way to `archived`, `fork of <repo>` or `no commit in 1y`. Exact numbers, not
ballparks: they're read once, not pasted into a report that should stay true for months.

| Rows                              | Source                                                          |
|-----------------------------------|-----------------------------------------------------------------|
| activity, carried                 | `git log --since` on the default branch, with the rules of [contributors](./contributors.md) |
| releases                          | tags in the window (`git for-each-ref --sort=-creatordate refs/tags`) |
| license                           | the `LICENSE*` file at the root, matched against a few known headers (MIT, Apache-2.0, BSD, GPL family, MPL-2.0); else the forge's |
| archived, fork, stars, created    | forge API: `GET /repos/{owner}/{name}`                          |
| issues                            | forge API: the last 100 closed, minus pull requests (in the same list, they close faster) |

## Local first

- The checkout is as fresh as its last fetch: the heading says how old (`Freshness`), red past
  four weeks as in `status`. `health` doesn't fetch, `mgit fetch` does.
- History from git, never from the API: GitHub pages commits by 100, and astral-sh/ruff made
  1,882 in 90 days (2026-12-22), so a share computed on one page says who committed this week.
- A shallow clone's history stops early: said in the heading, its counts are a sample.
- `--since 1y` widens the window (90 days by default).

## Forge API

Two calls, for what only the forge knows. `--offline` skips them (and their rows).

- The repo is `origin`'s URL, through `link_segments()`; the config, when there is one, only adds
  host aliases and the `forge` of a host.
- github.com at `https://api.github.com`; a GitHub Enterprise host at `https://{host}/api/v3`,
  declared with a new `forge = "github"` key in its `[hosts]` entry. GitLab later. Any other host:
  the local rows only, saying why.
- Unauthenticated, github.com allows 60 calls an hour per IP: `GET /rate_limit` (free) is checked
  first, too few left is an error giving the reset time, rather than rows of `?` that read like a
  dead project. `GH_TOKEN` or `GITHUB_TOKEN` for github.com, `GH_ENTERPRISE_TOKEN` for others
  (gh's conventions) raise it to 5,000, each sent only to its host. Nothing ever prompts.
- `urllib.request` and `json`: no new dependency. `User-Agent: mgit` (GitHub refuses requests
  without one), a timeout, no retry.

## Not in scope

Repos not cloned (a `--bare --filter=tree:0 --shallow-since` clone would do: 1s and 3MB for ruff's
90 days, if ever wanted), hand-maintained facts (who backs a project, editor support), package
registries (per language), a cache between runs, several repos per run.

## Tests

A cached template checkout with tags and a `LICENSE`, and a `Forge` taking a transport: tests give
it canned JSON, never the network.
