# Repo health report

Adopting a tool or a library, you also sign up for what comes with it: the people behind it, its pace,
its license. `mgit report health` (`mgit r h`) shows these side by side. Hesitating between two? Clone
both, and compare:

```console
$ mgit report health ~/src/acme/api
github.com/acme/api  fetched 2h ago
  started   2019-03
  carried   2 people wrote half, the busiest 39%
  license   MIT
  activity  310 commits in 1y by 12 people (402 the year before), last 2d ago
  stars     5,214
  bots      41 more commits, 12% of all
  issues    118 open; 36 opened in 90d, 21 of them closed
  releases  9 in 1y, last 3w ago (v4.2.0)
```

```console
$ mgit report health ~/src/solo/api
github.com/solo/api  fetched 2h ago
  started   2021-06
  carried   1 person wrote 98%
  license   AGPL-3.0
  activity  1,310 commits in 1y by 9 people (1,120 the year before), last 1d ago
  stars     1,870
  bots      none
  issues    52 open; 40 opened in 90d, 33 of them closed
  releases  21 in 1y, last 2w ago (v0.9.3)
```

Both are doing well. But the second is one person's work, however many contributed, under a license not
every company accepts. That can be fine, better to know it going in.

There's no score: which row matters is your call.

- **carried**: how many people it really rests on. `mgit report contributors` says
    [who they are](contributors.md)
- **license**: what you may do with it. `unknown` comes with the file to go and read,
    `no license file` means you may not have the right to use it
- **activity**, **releases**: its pace, so how much there is to keep up with. A lot less than the year
    before? It may be fading
- **issues**: what to expect if you open one, going by the last 90 days. Pull requests aren't counted
- **The first line** says so when a project is `archived` (its owners say it's over), or had
    `no commit in 1y` (bots don't count)

`--since` looks at another time than the last year: `--since 90d` for a busy project, a date, or `start`
for all of it.

!!! tip "Look where the code is"

    Some projects have their code in another repo than the one with their name, docs and issues:
    `carried` and `activity` are only about the one you give.

## Growing, or fading?

`--trend` adds 12 bars, for as many equal parts of the time looked at, oldest first: months, over a
year.

```console
$ mgit r h --trend ~/src/acme/api
github.com/acme/api  fetched 2h ago
  started                 2019-03
  carried   █▅▇▄▅▂▃▃▃▃▃▂  2 people wrote half, the busiest 39%
  license                 MIT
  activity  ▂▂▂▃▃▂▂▄▃▃▄█  310 commits in 1y by 12 people (402 the year before), last 2d ago
  stars                   5,214
  bots      ▁▁▂▁▃▂▇█▆▂▁▁  41 more commits, 12% of all
  issues                  118 open; 36 opened in 90d, 21 of them closed
  releases  ▁▃▂▂▁·▃▁▂▂▁▁  9 in 1y, last 3w ago (v4.2.0)
```

The bars on `carried` are how many people made commits. Here there are more and more commits, by fewer
and fewer people: the totals don't show it. As in
[`contributors`](contributors.md#whos-arriving-who-left), compare shapes, not heights, a `·` is none.
`--json` has the counts.

## Fetch, or not

In an old clone, any project looks like no one works on it anymore, so it fetches first when your last
fetch is more than 12 hours old. Nothing else changes in your checkout.

`--offline` uses no network at all: you get the rows as of your last fetch, and what GitHub answered in
the last 12 hours, if you asked. What isn't known shows as `unknown`.

## What comes from GitHub

Whether it's archived, the stars and the issues, for a repo on github.com. The rest comes from your
clone, on any host.

mgit keeps the answers for 12 hours, so running it again asks nothing. To ask again, delete the repo's
folder: `rm -rf ~/.cache/mgit/forge/github.com/acme/api`.

With that and the fetch, a report can be about a day behind. It's a convenience, to get an idea of a
project over months, not to follow it by the hour.

GitHub limits how much it answers: about 3 new reports a minute. For more, or for a private repo, put a
token in `GH_TOKEN` (or `GITHUB_TOKEN`): it is only ever sent to `api.github.com`. When GitHub doesn't
answer, you still get all the other rows, these say why (`timed out`, `rate limited until 15:40`), and a
non-zero exit code.

## For other tools

`--json` has the same numbers, with the time looked at (`window`) and as long `before`:

```console
$ mgit r h --json ~/src/acme/api | jq '.window.wrote_half, .licenses[].id, .forge.issues.open'
2
"MIT"
118
```
