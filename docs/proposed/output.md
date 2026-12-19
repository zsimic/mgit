# Output with `rich`

What `src/mgit/render.py` draws, to revise as the rewrite goes: what looks good on a real terminal
wins. Symbols come from [symbols](./symbols.md), colors and symbols all live in `render.Style`.
`mgit fetch` shows exactly what `mgit` shows, after fetching.

## One checkout

A summary line, then the pending files with git's own short status letters, then problems in full:

```text
feature ↑1 ↓3  +1✓ +2  +1 ~1 ?1  4w6d  up to date
   M README.md
  A  my file.txt
  ?? notes.txt
fetch failed:
git@github.com: Permission denied (publickey).
fatal: Could not read from remote repository.
```

Segments, in order, each shown only when there is something to say: branch (bold, green when the
default one, `@abc1234` when detached, `✓` when cleanable), sync with upstream (`↑1 ↓3`, `↑gone`),
other branches (`+1✓ +2`), changes (`+2 ~3 -1 ?4 !1`), fetch age, notes. The fetch age shows past
12 h, for a branch with an upstream, and not for a checkout never fetched (a fresh clone). A
renamed file shows as `R  old -> new`. A problem shows below in full: what failed, then git's own
message.

## A workspace

One line per checkout, as a borderless `rich` table so columns line up; problems in red, short:

```text
   mgit  main
pickley  main            +1✓         4w6d
  runez  feature✓              ~1
 legacy  feature ↑gone                      can't pull: remote gone
 detach  @abc1234
```

A column empty on every row is left out. The last column holds notes and problems (short form,
`GitRun.error` for git failures), takes the width left and ends with an ellipsis when too long:
`rich` truncates, no hand-made character cap. A checkout that couldn't be looked at at all shows
the first line of its error there. Rows are built in `Workspace.run()`'s workers
(`StatusLine(snapshot, report).cells`), the main thread prints the table.

## Branch list

`mgit b`: one row per local branch, `*` for the current one, its name styled like in the status
line, its upstream (`↑gone` once gone), `✓` when cleanable. A detached `HEAD` or an unborn branch
gets a row of its own, first.

```text
  main    origin/main
* topic   ↑gone       ✓
```

## Legend

`mgit legend`: a two-column table, symbol and meaning, kept next to the symbols in `Style`.

## Colors

Current branch bold, default branch green. `✓` green. `↑↓` yellow. Changes: added green, modified
yellow, deleted red, untracked dim, conflicted red. File lines: index letter green, worktree letter
red, as git colors them. Fetch age hidden under 12 h, yellow past it, red past a week. Notes dim,
problems red. To try on a few terminals.

## Ideas, not adopted yet

- **Branch list, more columns**: ahead/behind per branch (`%(upstream:track)`, costs a count per
  branch) and the last commit date (`%(committerdate)`, one more field).
- **Progress on workspaces**: a `rich` progress line while checkouts are fetched or pulled, see
  [speed](./speed.md).
- **`-v` timing**: each git command's duration, to spot the slow checkout.

## Gotchas

- `rich` highlights numbers, paths, URLs on its own: create the console with `highlight=False`.
- File paths can contain `[`, read as markup by `rich`: build `Text` objects, don't format markup
  strings with paths in them.
- `--color auto|always|never` maps to the `Console` (`force_terminal`, `no_color`); `rich` also
  honors `NO_COLOR` and `FORCE_COLOR` on its own.
