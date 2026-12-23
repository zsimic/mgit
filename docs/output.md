# Output

What `src/mgit/render.py` draws, from plain values the model returns. Colors and symbols all live
in `render.Style`, the legend (`mgit legend`) right next to them. What looks good on a real
terminal wins: check changes there, not only in tests.

## Symbols

- **Show what needs attention, quiet otherwise**: a clean, up-to-date checkout is its branch name
  and a slightly dim fetch age; each segment shows only when there is something to say.
- **One-cell text symbols colored by `rich`**, no emoji: emoji width varies across terminals,
  worst with a variation selector (`☁️`, `✏️`).
- **Borrow known conventions**: git's short status letters (`+ - ?` for `A D ??`, `!` for
  conflicts; `Δ` for `M`, the math sign of change, `→` for `R`), on the status line and each file.
  Each file's symbol is colored as git colors its letters: green staged, red not staged, yellow
  partially staged (`MM`, `AM`), `↑ ↓` from shell prompts like starship, `@abc1234` for a detached
  `HEAD`. `†` marks a branch `groom` would delete, a space away from the name so a double-click
  selects the name alone; in `groom`'s notes, `↥` after it says the branch got deleted from the
  remote too. `⎈` (dim, after the age; first marker on a workspace row) says `mgit tune` would make
  git faster there: nice to have, never urgent. A pull's note says how many commits it brought (`pulled ↓3`), `↓-` for none.
- A word explains a divergence that is a rewrite (`Rewrite`): `↑1 ↓1 amended` (or `rewritten`) in
  purple, rewritten here, `force-pushed` in teal, rewritten upstream, the count of the commits
  replaced dim (`↓1` after `amended`): what doesn't really count. `tangled` in red, nothing dim,
  when both sides hold commits that matter. After the sync on one checkout and in `mgit b`, first
  of the remarks on a workspace row (its sync column stays compact). A plain divergence, no word:
  `↑1 ↓1` says it all.
- Ages show their most significant unit only (`13h`, `4w`), nothing under a minute; the fetch age
  only for a branch with an upstream (what a fetch updates).

## Layouts

- **One checkout** (`checkout_status()`): the status line, the pending files with the same symbols,
  then each problem in full (git's whole message). The files are an overview, not `git status`:
  grouped by kind, in status line order, and a kind with more than `MAX_FILES` files shows only its
  first `SAMPLE_FILES`, then `⋯✂︎⋯ + 12,573 deletions not shown`, dim but for the count, in the
  kind's color. Every count gets thousands separators: changes, `↑`/`↓`, etc. A command that can
  be slow (`FolderTargetCommand.doing`: fetch, pull, groom) shows a spinner meanwhile, on a terminal,
  as `mgit clone` does (`render.spinner()`): git's output is captured, nothing else would show.
- **A workspace** (`workspace_table()`): a borderless table, one row per checkout, each kind of
  marker in a right-aligned column of its own so they line up. The `†` replaces the sync (a
  groomable branch has nothing left to sync). When too wide, `WorkspaceTable` (sized at render
  time, knowing the width) cuts the longer of checkout and branch names first, until notes and
  short problems get 20 cells; they take what's left and end with an ellipsis. Bolting a
  `min_width` on the `rich` column instead overflows the width: `rich` won't shrink a name without
  spaces. On an interactive terminal (`WorkspaceProgress`), a `rich` `Live` shows the table while
  checkouts are looked at: every name from the start, a dim spinner in the branch column until its
  row is done. It is erased at the end and the final table printed, so scrollback holds what a
  pipe gets. Not with `-vv` (its stderr lines would garble it), nor on a pipe colored with
  `--color always`: `render.console()` ties `is_interactive` to a real tty. Taller than the
  terminal, it shows the rows that fit.
- **Tune report** (`tune_command()`, `tune_outcome()`): instead of the status, each git command
  run (`$ git pack-refs --all`), then a `└` line saying what came of it, its key word bold green
  (`packed`, `on`), orange when a speed-up can't be used here (`off`). One checkout prints the
  command before running it (the probe takes ~6 s); a workspace prints a block per checkout tuned,
  in name order, then how many had nothing to tune (dim): counted, not listed.
- **Repo info** (`clone_details()`, `mgit info`, and `mgit clone` through `clone_outcome()`): the
  folder first, bold and alone on its line when cloned (`clone` says `cloned`, `already cloned`...),
  to paste into a `cd`; then the clone URL, a hyperlink where the terminal supports
  them (GitHub redirects it to the repo's page); then the details, dim labels, the most actionable
  first: the checkout's verdict, the declared placeholder's value and where it came from, the rule,
  the repo.
- **Branch list** (`branch_table()`): pending changes on the `HEAD` row, only the subject gets
  cut. Columns empty on every row are left out, in all tables.

## Colors

Each color's meaning is next to it in `render.Style`. Two choices hold them together: local state
is purple (not pushed, ahead), remote state teal (pushed, behind, `↑gone`); ages are fixed grays
and muted colors rather than `dim`, terminals having a single dim level. `rich`'s 256-color names
(`dark_orange`, `turquoise4`, `purple`) get downgraded on terminals with fewer colors. The sync
isn't dim: it stands out better.

## Gotchas

- `rich` highlights numbers, paths, URLs on its own: `render.console()` sets `highlight=False`.
- **Text from a repo is not trusted**: whoever can push picks commit subjects, branch and file names,
  and `rich` lets their escape sequences through to the terminal. `render.console()` gives a
  `SafeConsole`, which drops control characters from all it prints: nothing to do for new output, as
  long as it goes through it. The exception is a link (`url_text()`), part of a style, not of the
  text: put it through `printable()`. The model keeps what git gave, it's what git commands need.
- Paths can contain `[`, read as markup: build `Text` objects, never format markup strings.
- `--color auto` must leave `force_terminal` at `None`, or `rich` stops checking whether stdout is
  a terminal. `rich` honors `NO_COLOR`, and `FORCE_COLOR` in auto mode only (tests use it for a tty).
- A `Text` created with `style=` applies it to everything appended later: append styled spans
  instead when parts need their own colors (`(+3†)`, its `†` orange).
- `rich` strips trailing spaces in table columns that may wrap: pad with a leading space instead.
