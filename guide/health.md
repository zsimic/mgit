# Is it alive?

About to depend on a project? Clone it, then `mgit report health` (`mgit r h`) says whether it's alive, and how many
people carry it:

```console
$ mgit report health ~/src/acme/api
github.com/acme/api  active  fetched 2h ago
  activity  310 commits in 1y by 12 people (402 the year before), last 2d ago
  carried   2 people wrote half, the busiest 39%
  bots      41 more commits, 12% of all
  releases  9 in 1y, last 3w ago (v4.2.0)
  issues    118 open; 36 opened in 90d, 21 of them closed
  stars     5,214
  license   MIT
  started   2019-03
```

There's no score: one bad row can be the one that matters. Worth a look:

- **The first line**: `active`, or `no commit in 1y` (bots don't count), or `archived`: its owners say it's over
- **activity**: a lot less than the year before? It may be fading
- **carried**: if one person wrote most of it, it depends on them. `mgit report contributors` says
  [who they are](contributors.md)
- **issues**: whether anyone answers, over the last 90 days. Pull requests aren't counted
- **license**: `unknown` comes with the file to go and read, `no license file` means you may not have the right to use it

`--since` looks at another time than the last year: `--since 90d` for a busy project, a date, or `start` for all of it.

## Growing, or fading?

`--trend` adds 12 bars, for as many equal parts of the time looked at, oldest first: months, over a year.

```console
$ mgit r h --trend ~/src/acme/api
github.com/acme/api  active  fetched 2h ago
  activity  ▂▂▂▃▃▂▂▄▃▃▄█  310 commits in 1y by 12 people (402 the year before), last 2d ago
  carried   █▅▇▄▅▂▃▃▃▃▃▂  2 people wrote half, the busiest 39%
  bots      ▁▁▂▁▃▂▇█▆▂▁▁  41 more commits, 12% of all
  releases  ▁▃▂▂▁·▃▁▂▂▁▁  9 in 1y, last 3w ago (v4.2.0)
...
```

The bars on `carried` are how many people made commits. Here there are more and more commits, by fewer and fewer people:
the totals don't show it. As in [`contributors`](contributors.md#whos-arriving-who-left), compare shapes, not heights, a
`·` is none. `--json` has the counts.

## Fetch, or not

An old clone would look like a dead project, so it fetches first when your last fetch is more than 12 hours old.
Nothing else changes in your checkout.

`--offline` uses no network at all: you get the rows as of your last fetch, and what GitHub answered in the last 12
hours, if you asked. What isn't known shows as `unknown`.

## What comes from GitHub

Whether it's archived, the stars and the issues, for a repo on github.com. The rest comes from your clone, on any host.

mgit keeps the answers for 12 hours, so running it again asks nothing. To ask again, delete the repo's folder:
`rm -rf ~/.cache/mgit/forge/github.com/acme/api`.

With that and the fetch, a report can be about a day behind. It's a convenience, to get an idea of a project over months,
not to follow it by the hour.

GitHub limits how much it answers: about 3 new reports a minute. For more, or for a private repo, put a token in
`GH_TOKEN` (or `GITHUB_TOKEN`): it is only ever sent to `api.github.com`. When GitHub doesn't answer, you still get all
the other rows, these say why (`timed out`, `rate limited until 15:40`), and a non-zero exit code.

## For other tools

`--json` has the same numbers, with the time looked at (`window`) and as long `before`:

```console
$ mgit r h --json ~/src/acme/api | jq '.state, .window.wrote_half, .forge.issues.open'
"active"
2
118
```
