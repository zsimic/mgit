# Who wrote it

`mgit report contributors` (`mgit r c`) ranks authors by commits on the default branch.
It uses the history you already have. Run `mgit fetch` first for a fresh view.

```console
$ mgit report contributors --top 3 ~/src/acme/api
1,204 commits by 37 people since 2019-03, 2 wrote half of them
author    commits  share  last commit
Jane Doe      512    43%           2d
Alex Roe      201    17%           3w
Sam Lee        98     8%          21w
⋯ 34 more people, --top all to see them
312 more commits by 3 bots, 21% of all, --bots to see them
```

Here Jane and Alex together wrote at least half of the 1,204 commits by people. Merge commits
are excluded. A squashed pull request counts once for its author. Bot shares are separate.

By default you see the top ten people over the available history. Use `--top all` to see everyone
and `--bots` to list bots. In a fork, the report follows `origin`, even if you have an
`upstream` remote for the original project.

## Who's active now?

```console
$ mgit r c --trend --since 1y --top 3 ~/src/acme/api
310 commits by 12 people since 2025-12-22, 2 wrote half of them
author    commits  share         trend  last commit
Alex Roe      120    39%  ▂▄▆█▆▅▃▂▁▁▁·           5w
Jane Doe       94    30%  ▅▆▄▅▇▅▆█▅▆▅▆           2d
Kim Poe        31    10%  ········▁▂▅█           4d
⋯ 9 more people, --top all to see them
41 more commits by 3 bots, 12% of all, --bots to see them
```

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

`--json` includes everyone, bots included. Addresses are counted unless you request `--emails`.
An `id` is unique within one report and can change between reports.

## Bots

To count another bot separately, add case-insensitive regular expressions matching its full
name or email address to your [config](config.md).

```toml
[report]
bots = ["release-.*", "deploy@example\\.com"]
```
