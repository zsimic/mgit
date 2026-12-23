# Who is who

Which authors of a history are one person, and which aren't people: the rules behind
[`mgit report contributors`](./contributors.md), in `src/mgit/people.py`. All best effort: there are more ways
to write one's name than rules for it. A repo's `.mailmap` comes first, git applies it.

## What links

The same person commits under several names and addresses. Two authors are linked when they share:

- the address, or what's in a private one, GitHub's `<id>+<login>@users.noreply.github.com` (the older
  ones have no id) or a GitLab's `<id>-<login>@users.noreply.<host>`: the login, or the id, which stays
  when the login changes
- a login seen in one of those: as the name (`johnthagen`), or before the `@` of another address
  (`johnthagen@gmail.com`)
- the full name, two words or more, case and accents aside
- a name of one word made up enough: 5 characters or more, with a digit or an inner capital (`trag1c`,
  `AlCalzone`). Others (`root`, `alex`) say too little

A person is everyone linked, directly or not: `Jane Doe <jane@...>`, `Jane Doe <12+jdoe@users.noreply...>` and
`jd <jdoe@users.noreply...>` are one. They go by the full name they used most, if they ever gave one, however
rarely (`Alex Zhu` over `afc163`, in ant-design), else by the name used most. A bot always by the latter.

## What doesn't link

**One wrong link merges two people and all their commits**, much worse than a missing one, which
leaves a second row. So these don't link:

- **A slip**: someone's name on someone else's address, once or twice, when both are seen with others at
  least `stray` (5) times as often. In ruff, one commit each with a maintainer's name and a colleague's address made one
  person of four of the busiest, with 44% of the commits instead of 29%.
- **A shared address**: used with `shared_by` (3) full names that have no word in common, a mailing list
  (setuptools' early years) or a team. With two such names, it's most often one person who changed
  names, or wrote it in another alphabet: linked. Handles say less, one person had 4 on an address: with those,
  it takes `shared_by_any` (6). hg's `none@none` made one person of 14 in setuptools.
- **A login that's also a first or last name**: a word of any full name in the same history. `Tomer` isn't
  `Tomer Cohen <tomer@users.noreply...>`.
- **A login that's a role**: `admin`, `info`... say what an address is for, not whose it is.
- **A login before the `@`, or as a name, when full names disagree**: both sides have some, with no word
  in common.
- **No one's**: an address that isn't one (`empty`, `@`), `root@localhost`, `*.local`, `you@example.com`,
  a name like `Your Name`, or an address given as the name.

Known limits: two people with the same full name are merged. A full name written without a space
(Chinese, Japanese) counts as one word.

## Bots

`Bots` decides before any linking. An author is a bot, case ignored unless said otherwise, with:

1. `[bot]` in the name or address, GitHub's mark for apps: by far the most common
2. a known name or address without it (`known_names`, `known_addresses`), or a coding agent's login or
   address (`Agents.known`, also for [`--agents`](./contributors.md#--agents)): not by name, Claude and Devin
   are people's too
3. `bot` as a word of its own ending the name, login or local part (`Release Bot`, `acme-bot@`), or
   `Bot` after a lowercase letter (`BrewTestBot`)
4. a one-word name ending in `bot`, the same as the login or local part (`zaniebot`)
5. a name ending in `Agent`, `Automator`, `Robot`, or `CI` in capitals, as a word of its own (`Travis CI`).
   Names only: a person had `robot@` as address
6. a match in the config

`bot` just ending a word isn't enough: Cabot, Rabot and Ribot are surnames.

A coding agent can go by a name that says nothing: `robobun` wrote 16% of bun's commits. Known ones are
in the list, the config is for the others.

```toml
[report]
bots = ["release-.*", "deploy@example\\.com"]  # Besides those mgit knows
```

Each is a regex, any case, to match a whole name or a whole address. The lists of
[included files](./config.md#include) add up. The config file is optional here
(`CloneConfig.load_if_any()`), but one with a mistake in it is an error, as elsewhere.

## Changing the rules

Made-up tests can't tell what real histories hold: try any change on real ones. These were tried on 14
(2026-12-22: cargo, ansible, Homebrew, prettier and others), then on 43 (pypa's, Home Assistant, ruff, bun,
ant-design, nacos, gitea, nix, glib and others, some 435,000 commits). A clone of the commits alone is
enough: `git clone --no-checkout --filter=tree:0`, 21 MB for ruff (but not for `--lines`).

- Compare `mgit r c --json --emails` before and after, and read every merge and every split.
- For wrong links, look at people whose names have nothing in common, **handles too**: comparing full names
  only, the 14 people behind `none@none` went unseen.
- For missing ones, at names that are someone's login. For bots, at names that sound automated.
- Then add the case to `tests/test_people.py`, with made-up names and addresses.

## Rejected

- **Merging addresses by local part** (`matt@...` twice): mostly different people, unless it's a login. Across
  one organization's domains it could work, for internal repos only.
- **The same words in another order** (`Doe Jane`): 8 pairs in 43 repos, one of them (`Yang Liu`, `Liu Yang`)
  most likely two people.
- **A "these are people" config key**, for a `Jan Bot`: no person was taken for a bot in 43 repos.
