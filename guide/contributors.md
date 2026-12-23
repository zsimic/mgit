# Who wrote it

About to depend on a project, or new to one? `mgit report contributors` (`mgit r c`) says who wrote
the commits on its default branch, in the checkout you're in or the one you name:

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

The last column is how long ago their last commit was. **2 wrote half of them** is the number to
look at: if it's 1, and their last commit is 2 years old, you know what you're getting into.
[`mgit report health`](health.md) has the project's other signs of life.

It reads what git already has, as of your last fetch: `mgit fetch` first if it's old (it says so).

- `--since 1y` for a shorter window (`90d`, `26w`, or a date: `2026-01-31`), to see who's there these
  days. The default is the whole history, `--since start` spells it out
- `--top 20` or `--all` for more people, `--bots` to list the bots too

## Lines too

`--lines` counts the lines each one added and removed, in a few seconds on a long history:

```console
$ mgit r c --lines --top 2 ~/src/acme/api
1,204 commits by 37 people since 2019-03, 2 wrote half of them
author    commits  share  lines    added  removed  last commit
Jane Doe      512    43%    31%  +18,204   -9,120           2d
Alex Roe      201    17%    40%  +23,511   -4,002           3w
⋯ 35 more people, --all to see them
312 more commits by 3 bots, 21% of all, 2% of lines, --bots to see them
```

`lines` is the share of lines added. It's a rough signal: a big import or a reformatting counts as written. Lock files and vendored code are left
out, and so is what the repo's `.gitattributes` marks as `linguist-generated` or `linguist-vendored`, as on
GitHub. If one generated file skews it all, that's where to mark it (it counts once on the default branch).

It needs a full clone: one made with `git clone --filter` is refused, git would download every version of
every file.

## With a coding agent

`--agents` tells how many of the people's commits a coding agent signed too, which agents, and how many people
use each:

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

These stay their author's commits: Alex wrote 120, 52% of them with an agent. The agents' shares are of the 96,
and can add up to more than 100%: some commits have two. Add `--lines` for the lines of these commits, whoever
of the two wrote them. It reads the `Co-authored-by` and
`Assisted-by` lines agents leave in commit messages, so it's a lower bound: not all of them do. Commits an agent
made on its own are with the bots.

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

Alex is leaving, Jane is steady, Kim is new. The 12 bars are equal parts of the time looked at, oldest first:
months with `--since 1y`, longer on a whole history. Each row has its own scale, so compare shapes, not heights:
the tallest bar is that person's busiest time. A `·` means no commits.

## One row per person

People commit under several names and addresses. mgit puts them together when they share an address,
a GitHub or GitLab login, or a full name, and shows the full name if they ever gave one.

It's a best guess. Someone still there twice, or two people in one row? A
[`.mailmap`](https://git-scm.com/docs/gitmailmap) in the project settles it, for everyone:

```text
Jane Doe <jane@example.com> <jd@old-job.example.com>
Jane R. Doe <janer@example.com>
```

The first line gives Jane's old address to her usual one, the second tells another Jane Doe apart. To see which
names and addresses made one row:

```console
$ mgit r c --json --emails | jq '.people[] | select(.name == "Jane Doe").authors'
```

## Bots

dependabot, renovate and the like are counted apart: people's shares are about people, bots' are among
bots. For one mgit doesn't recognize, add it to your [config](config.md):

```toml
[report]
bots = ["release-.*", "deploy@example\\.com"]
```

Each is a regular expression, matching a whole name or a whole address.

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

The `id` is unique within a report, don't store it: someone's can change from one day to the next. Email addresses are only counted, unless you ask for them with
`--emails`.

## Forks

It reports on `origin`. In a clone of your fork, that's your fork: mgit warns about it when there's an
`upstream` remote. Run it on a clone of the project itself instead.
