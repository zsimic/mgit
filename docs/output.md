# Output

What `src/mgit/render.py` draws, from plain values the model returns. Colors and symbols all live
in `render.Style`, the legend (`mgit legend`) right next to them. What looks good on a real
terminal wins: check changes there, not only in tests.

## Symbols

- **Show what needs attention, quiet otherwise**: a clean, up-to-date checkout is its branch name
  and a slightly dim fetch age; each segment shows only when there is something to say.
- **One-cell text symbols colored by `rich`**, no emoji: emoji width varies across terminals,
  worst with a variation selector (`☁️`, `✏️`), which the code before the rewrite used.
- **Borrow known conventions**: git's short status letters (`+ - ?` for `A D ??`, `!` for
  conflicts; `Δ` for `M`, the math sign of change, `→` for `R`), on the status line and each file.
  Each file's symbol is colored as git colors its letters: green staged, red not staged, yellow
  partially staged (`MM`, `AM`), `↑ ↓` from shell prompts like starship, `@abc1234` for a detached `HEAD`. `†` marks a
  branch `groom` would delete, a space away from the name so a double-click selects the name alone;
  in `groom`'s notes, `↥` after it says the branch got deleted from the remote too. A pull's note
  says how many commits it brought (`pulled ↓3`), `↓-` for none.
- Ages show their most significant unit only (`13h`, `4w`), nothing under a minute; the fetch age
  only for a branch with an upstream (what a fetch updates).

## Layouts

- **One checkout** (`checkout_status()`): the status line, the pending files with the same symbols,
  then each problem in full (git's whole message).
- **A workspace** (`workspace_table()`): a borderless table, one row per checkout, each kind of
  marker in a right-aligned column of its own so they line up. The `†` replaces the sync (a
  groomable branch has nothing left to sync). When too wide, `WorkspaceTable` (sized at render time,
  knowing the width) cuts the longer of checkout and branch names first, until notes and short
  problems get 20 cells; they take what's left and end with an ellipsis. Bolting a `min_width` on
  the `rich` column instead overflows the width: `rich` won't shrink a name without spaces. On an interactive terminal
  (`WorkspaceProgress`), a `rich` `Live` shows the table while checkouts are looked at: every name
  from the start, a dim spinner in the branch column until its row is done. It is erased at the
  end and the final table printed, so scrollback holds what a pipe gets. Not with `-v` (its stderr
  lines would garble it), nor on a pipe colored with `--color always`: `render.console()` ties
  `is_interactive` to a real tty. Taller than the terminal, it shows the rows that fit.
- **Branch list** (`branch_table()`): pending changes on the `HEAD` row, only the subject gets
  cut. Columns empty on every row are left out, in all tables.

## Colors

Branch names say where the branch stands (`branch_style()`): default bold green, groomable orange,
pushed teal, not pushed purple. Sync follows, not dim (it stands out better): ahead purple (local
state), behind and `↑gone` teal (remote state). In `mgit b`, the base pair gets the default branch's
name (`main ↑1 ↓3`) when the upstream's own pair shows on the same row. Ages slightly dim (fixed
grays and muted colors, terminals having a single `dim` level), orange past 12 h, red past 4 weeks.
`rich`'s 256-color names (`dark_orange`, `turquoise4`, `purple`) get downgraded on terminals with
fewer colors.

## Gotchas

- `rich` highlights numbers, paths, URLs on its own: `render.console()` sets `highlight=False`.
- Paths can contain `[`, read as markup: build `Text` objects, never format markup strings.
- `--color auto` must leave `force_terminal` at `None`, or `rich` stops checking whether stdout is
  a terminal. `rich` honors `NO_COLOR`, and `FORCE_COLOR` in auto mode only (tests use it for a tty).
- A `Text` created with `style=` applies it to everything appended later: append styled spans
  instead when parts need their own colors (`(+3†)`, its `†` orange).
- `rich` strips trailing spaces in table columns that may wrap: pad with a leading space instead.
