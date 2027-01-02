# Repo health report

Run `mgit report health` (`mgit r h`) inside a clone. From anywhere else, give it a link, a
[short name](clone.md#short-names), or a path like `./api`. [Clone the repo](clone.md) first if you
don't have it yet. The report may fetch and contact GitHub. Use `--offline` to skip both.

<pre class="mgit-term"><code><span class="p">$</span> mgit report health ~/src/acme/api
<b>github.com/acme/api</b>  <span class="dim">fetched</span> <span class="age">2h</span> <span class="dim">ago</span>
  <span class="dim">started</span>   2019-03
  <span class="dim">carried</span>   2 people wrote half, the busiest 39%
  <span class="dim">license</span>   MIT
  <span class="dim">activity</span>  310 commits in 1y by 12 people (402 the year before), last 2d ago
  <span class="dim">stars</span>     5,214
  <span class="dim">bots</span>      41 more commits, 12% of all
  <span class="dim">issues</span>    118 open; 36 opened in 90d, 21 of them closed
  <span class="dim">releases</span>  9 in 1y, last 3w ago (v4.2.0)
</code></pre>

## Read the numbers

- **Carried** — of the 12 people who contributed in the past year, the two busiest wrote at least
    half the commits. [See who they are](contributors.md).
- **Activity** — commits by people on the default branch, excluding merges. Bots have their
    own row. The comparison appears when the history covers the previous period too.
- **License** — mgit recognizes common license texts in files at the root of the default branch.
    Read the files for terms and exceptions.
- **Releases** — local tags containing a digit, including pre-releases. A shallow clone may
    have incomplete history and tags.
- **Issues** — 21 of the 36 issues opened in the last 90 days are now closed. Pull requests
    are excluded. This period stays fixed even with `--since`.

## Change the time period

`mgit r h --since 90d --trend` looks at 90 days instead of a year. You can also give a date
(`2025-01-31`) or `start` for all available history.

`--trend` splits the period into 12 equal parts, oldest first. Each row has its own scale.
The bars on `carried` count people with commits in each part. A `·` means zero.

## How fresh is it?

mgit uses the last fetch time, or the clone time when available. It fetches if that's unknown,
over 12 hours old, or the last fetch left an empty `FETCH_HEAD`. If the fetch fails, try
`mgit r h --offline` to use local history and any recent GitHub answers. Choose a `--since` date
no later than the last fetch. To skip [configured commands](rules.md#folders-not-in-the-link)
that resolve names, give the checkout's path.

For github.com repos, mgit asks GitHub for archive status, stars and issues. It caches each answer for
12 hours: delete `~/.cache/mgit/forge` to ask again sooner. For private repos or higher limits, it uses
`GH_TOKEN` or, as a fallback, `GITHUB_TOKEN`. An API error leaves the local results visible and returns
a nonzero exit code.

## For other tools

```sh
mgit r h --json ~/src/acme/api | jq '.window.wrote_half_count, .licenses[].id, .forge.issues.open_count'
```
