# `mgit report`

A `CommandGroup` (as `clone`), alias `r`, for overviews that **read** a checkout's history (and,
for `health`, a little of its forge): nothing they compute shows in `status`, and the most they do
to a checkout is fetch it (`health` only). Three subcommands to start:
[contributors](./contributors.md) and [health](./health.md), both on one checkout (`single_only`,
as `main`), made for open source projects; and [ignored](./ignored.md), on a checkout or a
workspace, made for one's own.

## Plan

1. `mgit report contributors`, with who is who and the bots.
2. [Tune those rules](#tuning-on-real-histories) on many real repos, before `health` relies on them.
3. `mgit report health`, rows read from the checkout only.
4. Its forge rows, github.com only: mgit's first HTTP client, the costliest part. `docs/config.md`
   says mgit calls no forge API: to update then.

`ignored` shares none of that (no history, no forge, no people): it can come at any point.

## Why a group

- They're occasional: the top level stays the daily loop (`status`, `fetch`, `pull`, `groom`,
  `clone`), and `mgit --help` doesn't grow by one line per report.
- Room for more later without a naming fight at the top level.
- The cost, two words to type, is taken back by subcommand aliases (`mgit r c`, `mgit r h`,
  `mgit r i`), from each one's `short_name`. No default subcommand: none is the obvious one.

Considered: flat `mgit contributors` / `mgit health` (two more top-level commands for rare uses);
`stats` (says numbers only) and `insights` (GitHub's name, long to type) for the group.

## Who is who

The same person commits under several names and addresses: counting raw author emails splits them.

**Authors, not committers**: `%aN`/`%aE`, never `%cN`. A pull request squash-merged or rebased on
a forge's web UI has the forge as its committer.

`.mailmap` goes first, git's own answer and the maintainers' call: `%aN`/`%aE` apply it. Git reads
it from the working tree, so from whatever branch is checked out:
`-c mailmap.blob=<default>:.mailmap` adds the default branch's (ignored by git when there's none).

Then each distinct (name, address) pair is a node, bots taken out, and pairs are **linked** when
they share any of:

- the address, in any case
- the GitHub login of a noreply address: `<id>+<login>@users.noreply.github.com`, or the older
  `<login>@users.noreply.github.com`
- a name of two words or more, in any case (`root`, `ubuntu` stay apart)

A person is a connected group of pairs, shown under their most used name. Links add up, no rule
wins over another: `Jane Doe <jane@example.com>` and `Jane Doe <123+jdoe@users.noreply.github.com>`
share a name, the second and `jdoe <jdoe@users.noreply.github.com>` a login, all three are one
person. Keeping only the first rule that matches would split her in two. A rough version of both on
ruff's whole history (2026-12-22): 2 people wrote half with links, 4 without.

Linking has a cost: one wrong link merges two people, and everyone linked to them. So junk never
links:

- not an address: no `@`, or nothing on one side of it (`empty`, `baz`, `@`, all seen)
- an address of no one in particular: `root@localhost`, `you@example.com`, `*.local`...
- a placeholder name: `Your Name`, `Unknown`...
- a name that is an address (`jane@example.com <jane@example.com>`) counts as that address, not as
  a name

Two people with the same full name get merged: accepted within one repo, `.mailmap` can't undo it.

## Forks

A report is about the checkout it's given, so about its `origin`: picking the right repo is up to
whoever runs it, and someone asking about their fork may well mean their fork. Never follow
`upstream` instead, that would answer another question, silently. Only a warning, on stderr, the
report itself unchanged:

```console
WARNING reporting on a fork, github.com/jdoe/ruff, not on github.com/astral-sh/ruff
```

A fork is told by a remote called `upstream` for another repo than `origin` (what `gh repo fork
--clone` sets up; no network, so for both reports), or by the forge saying so (`health`, which then
names its parent even with no such remote). One warning, not two.

## Bots

People only by default, in every count, share and "last commit": what says a project is alive is
someone working on it. On 2026-12-22, psf/requests' last commit was 19 days old, the last one by a
person 4 months old (merges left out). Bots are never dropped silently: the output says how many
commits they made, `--bots` lists them too, dim.

`Bots` decides for a (name, address) pair, before any linking, so that a bot committing with
someone's address doesn't merge with them. A pair is a bot when any of these says so, case ignored
unless said otherwise:

1. `[bot]` in the name or address, GitHub's mark for apps: dependabot, renovate, pre-commit-ci,
   github-actions, copilot-swe-agent... By far the most common.
2. A built-in list of known ones without the mark, **by address** for coding agents
   (`noreply@anthropic.com`, `codex@openai.com`, `198982749+Copilot@users.noreply.github.com`):
   Claude and Devin are also people's first names.
3. `bot` as a word of its own ending the name, or the address's login or local part:
   `StepSecurity Bot`, `logistic-bot@`, and `BrewTestBot` (a capital `Bot` after a lowercase letter).
4. A one-word name ending in `bot`, the same as its login or local part: `ansibot`, `zaniebot`.
5. The config's `bots`.

`bot` just ending a word isn't enough: Cabot, Rabot, Ribot and Guilbot are surnames. Tried on 14
repos (2026-12-22, 182,401 commits, 16,408 pairs): rules 2 to 4 found 11 pairs that `[bot]` misses,
`BrewTestBot` and its 3,372 commits the biggest, and no person among them.

## Tuning on real histories

Synthetic tests can't tell what junk is out there. Once `contributors` works, and before `health`:

- Run it on many repos: pypa's (many small ones, the same people across them), old ones with
  imported histories (setuptools, ansible), big ones, ones full of bots (prettier, Homebrew), some
  not in English, some not from GitHub.
- Clone them for that in `_tmp/`, commits only: `git clone --no-checkout --filter=tree:0` takes 21 MB
  for ruff. `.mailmap` then gets downloaded when git asks for it.
- A throwaway script lists what to look at: names or addresses that look automated but weren't
  caught, bots caught by rules 3 and 4 only, the people with the most names (wrong links), similar
  names left apart (missing links), what counted as junk.
- What it teaches goes into the rules, the built-in list and a table of cases in the tests, with
  made-up names and addresses: no real person's address in the repo.

Look again then at whether a "these are people" config key is needed, for a bot rule getting
someone wrong.

## `--since`

`--since 90d`, `26w`, `1y` (the units mgit shows ages in), or a date, `2026-01-31`. mgit parses it
and gives git a full date (`--since=2026-09-23T23:32:55Z`), anything else is an error. **Never pass
the user's text to git**: it guesses, and never fails. On 2026-12-22, git took `90d` for 1990-12-22
and `1y` for 2026-12-01.

Git filters on the committer date, so ages shown come from it too (`%ct`, not `%at`).

## Config

A new `[report]` table, optional: `mgit report` works with no config file. A config file that's
there but broken is an error, as for the other commands reading it.

```toml
[report]
bots = ["release-.*", "deploy@example\\.com"]  # Besides those mgit knows
```

Each entry is a regex that must match a whole name or a whole address, any case. One that doesn't
compile is an error, unknown keys too, as in the other tables (`ConfigFile`). With several files
(`include`), their lists add up.

Left out for now: merging addresses by local part across an organization's domains, only useful
for internal repos.

## Untrusted text

Names and addresses are whatever a commit's author typed, what a forge returns whatever its users
did. Showing them is safe as long as it goes through `render.console()`, which drops control
characters (see [output](../output.md#gotchas)). Reading them takes NUL-ended entries, `git log -z` and
`GitRun.records` (see [running git](../running-git.md#lines-and-records)).

## Code

- `people.py`, a layer between `clone.py` (the config) and `render.py`: `Bots` (is this pair a bot),
  `Identities` (the linking), `Contributor` (one person: names, addresses, commits, last commit),
  `Contributors` (a log aggregated: people, bots, the busiest's share, how many wrote half).
- `health.py` after it: `ProjectHealth`, and `Forge` (the API client).
- No class called `Report`: `model.py` has one, what a command says about a checkout.

## Names

`report` for the group; `contributors` (GitHub's word) over `committers` (git's committer is the
wrong field, see above) or `authors` (exact, but less familiar); `health` over `friction` (says what
is measured, where friction is one way to read it). `ignored` over `disk` (also reports tracked
files, which take no extra disk) or `junk` (not all of it is).
