# Who wrote it

`mgit report contributors` (`mgit r c`) ranks authors by commits on the default branch.
It uses the history you already have. Run `mgit fetch` first for a fresh view.

Run it inside a clone. From anywhere else, give it a link, a [short name](clone.md#short-names), or a
path like `./api`. [Clone the repo](clone.md) first if you don't have it yet.

<pre class="mgit-term"><code><span class="p">$</span> mgit report contributors --top 3 ~/src/acme/api
<b>1,204 commits</b> by 37 people since 2019-03, 2 wrote half of them
<span class="dim u">author</span>    <span class="dim u">commits</span>  <span class="dim u">share</span>  <span class="dim u">last commit</span>
Jane Doe      512    <span class="dim">43%</span>           <span class="stale">2d</span>
Alex Roe      201    <span class="dim">17%</span>           <span class="stale">3w</span>
Sam Lee        98     <span class="dim">8%</span>          <span class="old">21w</span>
<span class="dim">⋯ 34 more people, --top all to see them</span>
<span class="dim">312 more commits by 3 bots, 21% of all, --bots to see them</span>
</code></pre>

Here Jane and Alex together wrote at least half of the 1,204 commits by people. Merge commits
are excluded. A squashed pull request counts once for its author. Bot shares are separate.

By default you see the top ten people over the available history. Use `--top all` to see everyone
and `--bots` to list bots. In a fork, the report follows `origin`, even if you have an
`upstream` remote for the original project.

## Who's active now?

<pre class="mgit-term"><code><span class="p">$</span> mgit r c --trend --since 1y --top 3 ~/src/acme/api
<b>310 commits</b> by 12 people since 2025-12-22, 2 wrote half of them
<span class="dim u">author</span>    <span class="dim u">commits</span>  <span class="dim u">share</span>         <span class="dim u">trend</span>  <span class="dim u">last commit</span>
Alex Roe      120    <span class="dim">39%</span>  ▂▄▆█▆▅▃▂▁▁▁·           <span class="old">5w</span>
Jane Doe       94    <span class="dim">30%</span>  ▅▆▄▅▇▅▆█▅▆▅▆           <span class="stale">2d</span>
Kim Poe        31    <span class="dim">10%</span>  ········▁▂▅█           <span class="stale">4d</span>
<span class="dim">⋯ 9 more people, --top all to see them</span>
<span class="dim">41 more commits by 3 bots, 12% of all, --bots to see them</span>
</code></pre>

Alex's activity tailed off while Kim's picked up. Each row has its own scale. The bars show
12 equal periods, oldest first. A `·` means no commits.

`--since` accepts a duration (`90d`, `26w`, `1y`), a date (`2025-01-31`) or `start`.
Durations count back from the last fetch or clone when known.

## Agents and lines of code

- `--agents` shows how often people's commits credit a coding agent in `Co-authored-by` or
    `Assisted-by` trailers. Uncredited assistance won't show up. A commit can credit several
    agents and still counts once for its author.
- `--lines` shows additions, deletions and each author's share of additions. Reformatting
    counts. mgit skips common lock files and vendored code, and respects `linguist-generated`
    and `linguist-vendored`. It uses the default branch's `.gitattributes` when Git supports
    it, otherwise the checked-out copy. Partial clones made with `--filter` don't support `--lines`.

## How people are counted

Git applies the project's [`.mailmap`](https://git-scm.com/docs/gitmailmap). mgit then groups
authors using addresses, logins and names. People with the same full name can end up together.
To inspect a row, include the author addresses explicitly.

```sh
mgit r c --json --emails | jq '.people[] | select(.name == "Jane Doe").authors'
```

`--json` includes everyone, bots included. Each person has a `commit_count` and an `address_count`.
Use `--emails` for the addresses themselves.
An `id` is unique within one report and can change between reports. With `--trend`, `.trend.starts` has
the start of each period, and every `.trend.commits` the commits in each, for the project or a person.
With `--agents`, the corresponding `.trend.agents` counts commits signed by agents, including zeroes.
If your `--since` date is later than the last fetch, fetch again or choose an earlier date.

## Bots

To count another bot separately, add its full name or email address to your [config](config.md). `*`
stands for anything, and case doesn't matter.

```ini
[bots]
release-*
deploy@example.com
```
