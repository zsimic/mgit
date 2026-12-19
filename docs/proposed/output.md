# Output with `rich`

What `src/mgit/render.py` draws: what looks good on a real terminal wins. Symbols come from
[symbols](./symbols.md), colors and symbols all live in `render.Style`. `mgit fetch` shows exactly
what `mgit` shows, after fetching.

## One checkout

A summary line, then the pending files with git's own short status letters, then problems in full:

```text
feature (+3†) ↑1 ↓3  +1 ~1 ?1  4w  up to date
   M README.md
  A  my file.txt
  ?? notes.txt
fetch failed:
git@github.com: Permission denied (publickey).
fatal: Could not read from remote repository.
```

Each part shown only when there is something to say. First the branch part, one space apart:
the branch (colored by where it stands, see below, `@abc1234` when detached), its `†` when
cleanable, other local branches dim in parentheses (`(+3)`, `(+3†)` when some can be groomed: `mgit
b` tells which), sync with upstream (`↑1 ↓3`, `↑gone`, not shown when cleanable: the `†` says it).
Then, two spaces apart: changes (`+2 ~3 -1 ?4 !1`), fetch age, notes. The fetch age shows for a
branch with an upstream, not under a minute (right after a fetch), and not for a checkout never
fetched (a fresh clone). A renamed file shows as `R  old -> new`. A problem shows below in full:
what failed, then git's own message.

## A workspace

One line per checkout, as a borderless `rich` table so columns line up; problems in red, short:

```text
   mgit                main
pickley       5w   ↑1↓3 main +1†
  runez  ~1           † feature
 legacy      32w  ↑gone feature  can't pull: remote gone
 detach                @abc1234
```

Each kind of marker has a column of its own, right-aligned, so they line up: changes, fetch age,
then the branch's `†`, or else its sync, compact (`↑1↓3`): a branch that can be groomed has nothing
left to sync. The `†` is a space away from the name: a double-click selects the name alone. Then the
branch, its other local branches following it, dim (`+2`, `+2†`). A column empty on every row is
left out. When the row is too wide, only checkout and branch names get cut, with an ellipsis
(markers can't wrap, so `rich` shrinks only the columns that may). The last column holds notes and
problems (short form, `GitRun.error` for git failures), takes the width left and ends with an
ellipsis when too long: `rich` truncates, no hand-made character cap. A checkout that couldn't be
looked at at all shows the first line of its error there. Rows are built in `Workspace.run()`'s
workers (`StatusLine(snapshot, report).cells`), the main thread prints the table.

## Branch list

`mgit b`: one row per local branch, columns aligned:

- its name colored like in the status line, underlined for the current one, its `†` a space away;
- the sync with its upstream (`↑1 ↓2`), `↑gone` once gone; the upstream itself, dim, only
  when it isn't the usual `origin/<same name>` (`origin/main ↑1`, a local `main`);
- how it stands against the base: `merged` or `squash-merged` (orange) when it can be groomed,
  else `3 unmerged, 12 behind` (commits not on the base, base commits not on it), dim;
- the age of its last commit (`5m`, `2d`, `3w`), colored like the fetch age, and its subject, dim.

A detached `HEAD` (`detached`) or an unborn branch (`no commits yet`) gets a row of its own, first.
Only the subject gets cut to fit, a column empty on every row is left out.

```text
main           ↓6                             1w  Search: ignore unmapped columns
fix-typing †   ↑gone  squash-merged          8w  Fail security scan activities…
stable-urls    ↑1     6 unmerged, 13 behind  2w  tests: make add_file a fixture
```

## Legend

`mgit legend`: a two-column table, symbol and meaning, kept next to the symbols in `Style`.

## Colors

Branch names say where the branch stands (`render.branch_style()`), first match wins: the default
branch bold green, a branch that can be groomed orange, one pushed to the remote teal (its upstream
is there), one not pushed purple (no upstream, a local one, or gone from the remote; an unborn
branch too). `rich`'s 256-color names: `dark_orange`, `turquoise4` (`rich` has no "teal") and
`purple`, downgraded on terminals with fewer colors. The current branch is underlined in the branch
list. `†` orange, like the branches it marks. Sync: ahead `↑1` dim purple (local state, like a
branch not pushed), behind `↓3` and `↑gone` dim teal (remote state, like a pushed branch). Changes:
added green, modified yellow, deleted red, untracked dim, conflicted red. File lines: index letter
green, worktree letter red, as git colors them. Fetch and commit ages, their most significant unit
only (`13h`, `4w`, `4y`), none under a minute, always dim: gray while fresh (under 12 h), orange past
it, red past 4 weeks. Notes dim, problems red.

## Ideas, not adopted yet

- **Progress on workspaces**: a `rich` progress line while checkouts are fetched or pulled, see
  [speed](./speed.md).
- **`-v` timing**: each git command's duration, to spot the slow checkout.

## Gotchas

- `rich` highlights numbers, paths, URLs on its own: create the console with `highlight=False`.
- File paths can contain `[`, read as markup by `rich`: build `Text` objects, don't format markup
  strings with paths in them.
- `--color auto|always|never` maps to the `Console` (`render.console()`): `force_terminal` must stay
  `None` in auto mode, or `rich` stops looking whether stdout is a terminal. `rich` also honors
  `NO_COLOR` and `FORCE_COLOR`, the latter only in auto mode (the tests use it to stand for a tty).
- A `Text` created with `style=` applies it to everything appended later: build styled spans
  (`Text().append(..., style=)`) when parts need their own colors (`(+3†)`, its `†` orange).
- `rich` strips trailing spaces in table columns that may wrap: pad with a leading space instead.
