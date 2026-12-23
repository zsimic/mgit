# Who wrote it

About to depend on a project, or new to one? `mgit report contributors` (`mgit r c`) says who wrote
the commits on its default branch:

```console
$ mgit report contributors ~/src/acme/api
1,204 commits by 37 people since 2019-03, 2 wrote half of them
author    commits  share  last commit
Jane Doe      512    43%           2d
Alex Roe      201    17%           3w
Sam Lee        98     8%          21w
⋯ 34 more people, --all to see them
312 more commits by 3 bots, 21% of all, --bots to see them
```

**2 wrote half of them** is the number to look at: if it's 1, and their last commit is 2 years old, you
know what you're getting into. The [repo health report](health.md) has the rest: pace, issues, license.

It reads what git already has: `mgit fetch` first if your last fetch is old (it says so).

- `--since 1y` for who's there these days (or `90d`, `26w`, `2026-01-31`), the default is the whole
    history
- `--top 20` or `--all` for more people, `--bots` to list the bots too

## Who's arriving, who left

`--trend` shows when each one's commits were made:

```console
$ mgit r c --trend --since 1y --top 3 ~/src/acme/api
310 commits by 12 people since 2025-12-22, 2 wrote half of them
author    commits  share         trend  last commit
Alex Roe      120    39%  ▂▄▆█▆▅▃▂▁▁▁·           3w
Jane Doe       94    30%  ▅▆▄▅▇▅▆█▅▆▅▆           2d
Kim Poe        31    10%  ········▁▂▅█           1d
⋯ 9 more people, --all to see them
41 more commits by 3 bots, 12% of all, --bots to see them
```

Alex is leaving, Jane is steady, Kim is new. The 12 bars are equal parts of the time looked at, oldest
first: months with `--since 1y`. Each row has its own scale, so compare shapes, not heights. A `·` means
no commits.

## With a coding agent

`--agents` tells how many of people's commits a coding agent signed too:

```console
$ mgit r c --agents --since 1y --top 2 ~/src/acme/api
310 commits by 12 people since 2025-12-22, 2 wrote half of them
author    commits  share  last commit  agents
Alex Roe      120    39%           3w     52%
Jane Doe       94    30%           2d     12%
⋯ 10 more people, --all to see them

96 of people's commits with a coding agent, 31%, by 7 people
agent     commits  share  last commit  people
Claude         81    84%           2d       6
Copilot        17    18%           3w       2

41 more commits by 3 bots, 12% of all, --bots to see them
```

These stay their author's commits: Alex wrote 120, 52% of them with an agent. It reads the
`Co-authored-by` and `Assisted-by` lines agents leave in commit messages. Not all of them do, so it's a
lower bound. Commits an agent made on its own are with the bots.

## Lines too

`--lines` adds the lines each one added and removed, and their share of the lines added. It's a rough
signal: a big import or a reformatting counts as written.

Lock files and vendored code are left out. If another generated file skews it all, mark it
`linguist-generated` in the repo's `.gitattributes`, as for GitHub (it counts once on the default
branch). It needs a full clone, not one made with `git clone --filter`.

## One row per person

People commit under several names and addresses. mgit puts them together when they share an address,
a GitHub or GitLab login, or a full name. It's a best guess: a
[`.mailmap`](https://git-scm.com/docs/gitmailmap) in the project settles it, for everyone:

```text
Jane Doe <jane@example.com> <jd@old-job.example.com>
Jane R. Doe <janer@example.com>
```

The first line gives Jane's old address to her usual one, the second tells another Jane Doe apart. To
see which names and addresses made one row:

```console
$ mgit r c --json --emails | jq '.people[] | select(.name == "Jane Doe").authors'
```

## Bots

dependabot, renovate and the like are counted apart. For one mgit doesn't recognize, add it to your
[config](config.md), as a regular expression matching a whole name or a whole address:

```toml
[report]
bots = ["release-.*", "deploy@example\\.com"]
```

## For other tools

`--json` has everyone, bots included:

```console
$ mgit r c --json | jq '.people[0]'
{
  "id": "jdoe",
  "name": "Jane Doe",
  "commits": 512,
  "last_commit": "2026-12-20T09:12:45Z",
  "names": ["Jane Doe", "jd"],
  "logins": ["jdoe"],
  "addresses": 3
}
```

Don't store the `id`: it's unique within a report, but someone's can change from one day to the next.
Email addresses are only counted, unless you ask for them with `--emails`.

## Forks

It reports on `origin`. In a clone of your fork, that's your fork (mgit warns about it when there's an
`upstream` remote): run it on a clone of the project itself instead.
