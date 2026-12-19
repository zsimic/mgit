# Output with `rich`

A first take, to revise as the rewrite goes: what looks good on a real terminal wins. Symbols come
from [symbols](./symbols.md). `mgit fetch` shows exactly what `mgit` shows, after fetching.

## One checkout

A summary line, then the pending files with git's own short status letters, then problems in full:

```text
feature ↑1 ↓3  +1✓ +2  ~2 ?1  4w6d
  M  src/mgit/model.py
  ?? notes.txt
can't pull: pending changes
```

Segments, in order, each shown only when there is something to say: branch (`@abc1234` when
detached, `✓` when cleanable), sync with upstream (`↑1 ↓3`, `↑gone`), other branches (`+1✓ +2`),
changes (`+2 ~3 -1 ?4`), fetch age. A problem with a git error shows the error below, unabridged.

## A workspace

One line per checkout, as a borderless `rich` table so columns line up; problems in red, short:

```text
   mgit  main
pickley  main            +1✓         4w6d
  runez  feature ✓             ~1
 legacy  feature ↑gone                      can't pull: remote gone
 detach  @abc1234
```

The problem column takes the short form only ("can't pull: diverged", "fetch failed") and ends
with an ellipsis when too long: `rich` truncates, no hand-made character cap.

## Colors, to try

Current branch bold, default branch green. `✓` green. `↑↓` yellow. Changes: staged green, modified
yellow, deleted red, untracked dim. Fetch age hidden under 12 h, yellow past it, red past a week.
Problems red.

## Ideas, not adopted yet

- **Branch list as a table**: columns for local, upstream, `✓`, default/current; could also show
  ahead/behind per branch and the last commit date (`%(committerdate)`, one more field).
- **Progress on workspaces**: a `rich` progress line while checkouts are fetched or pulled, see
  [speed](./speed.md).
- **Legend as a table**: symbol, meaning.
- **Workspace `groom`**: groom every checkout sitting on a cleanable branch, report the others.
- **`-v` timing**: each git command's duration, to spot the slow checkout.

## Gotchas

- `rich` highlights numbers, paths, URLs on its own: create the console with `highlight=False`.
- File paths can contain `[`, read as markup by `rich`: build `Text` objects, don't format markup
  strings with paths in them.
- `--color auto|always|never` maps to the `Console` (`force_terminal`, `no_color`); `rich` also
  honors `NO_COLOR` and `FORCE_COLOR` on its own.
