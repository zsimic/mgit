# Report

`mgit report` (`mgit r`) is a `CommandGroup` (as `clone`) for occasional overviews that **read** a
checkout: nothing they compute shows in `status`, and the most one may ever do to a checkout is fetch
it. All on one checkout (`single_only`) but `ignored`, whose hints make sense across many. All with a
[`--json`](./contributors.md#--json).

- [`contributors`](./contributors.md) — who wrote it, and [who is who](./who-is-who.md).
- [`health`](./health.md) — the repo's health: people behind it, pace, license. The one that fetches,
  and asks GitHub.
- [`ignored`](./ignored.md) — what git ignores and which rule says so, files committed or ignored by
  mistake.

A new one is a `FolderTargetCommand` in `ReportCommand.subcommands` (`cli.py`), overriding
`run_single()`, and `run_multi()` if it takes a workspace (not `act()`, which comes before a status),
its `short_name` a letter free in the group. Don't call a class `Report`: `model.py` has one, what a
command says about a checkout.

## Why a group

- The top level stays the daily loop (`status`, `fetch`, `pull`, `groom`, `clone`), and `mgit --help`
  doesn't grow by one line per report.
- Room for more later without a naming fight at the top level.
- Two words to type, taken back by the aliases (`mgit r c`). No default subcommand: none is the obvious
  one.

## Names

- `report`, over `stats` (says numbers only) and `insights` (GitHub's name, long to type).
- `contributors` (GitHub's word), over `committers` (git's committer is the wrong field, a forge's for a
  squash-merge) and `authors` (exact, but less familiar).
- `health`, over `friction`: the first says what is measured, the second why: what adopting a project
  signs one up for. That's still the point of it, more than whether the project is alive.
- `ignored`, over `gitignore`: the file is only one of the places rules come from.
