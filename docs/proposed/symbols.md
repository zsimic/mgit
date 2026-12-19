# Symbols

Neutral symbols replace today's emoji. The principles behind the picks:

- **Show what needs attention, quietly otherwise**: a clean, up-to-date checkout is its name, its
  branch, and its fetch age, dim gray while fresh.
- **One-cell text symbols colored by `rich`**, no emoji: their width varies across terminals, worst
  for those with a variation selector (`☁️`, `☑️`, `✏️`, `🗑️`).
- **Borrow known conventions** (git's short status letters, shell prompts like starship), so most
  symbols read without the legend. `mgit legend` stays.

| Meaning | Today | New |
| --- | --- | --- |
| fetched within 30 s, or a minute | `✅` | nothing |
| fetched a while ago | `☑️`, then `⌛4w 6d` past 12 h | age, most significant unit only (`13h`, `4w`, `4y`), dim: gray, orange past 12 h, red past 4 weeks |
| ahead, behind | `3 ahead 2 behind` | `↑3 ↓2` |
| upstream gone | not shown ([bug 3](./bugs.md)) | `↑gone` |
| added, modified, deleted, untracked | `✏️` `🗑️` `🆕` counts | `+2 ~3 -1 ?4`, following git's `A M D ??` |
| conflicted | counted as modified | `!1`, red |
| cleanable branch | `🪦` | `†`, orange, a space away from the name: a dead branch, single-cell unlike `🪦` |
| other branches, some cleanable | `[+1🪦+2]` | `(+3†)`, dim, its `†` orange (`+3†` on a workspace row) |
| detached `HEAD` | `HEAD 👻` | `@abc1234`, the short commit id |
| branch present locally / upstream present | `💾` `☁️` | columns of the [branch table](./output.md) |

All are single-cell characters outside the emoji ranges (arrows, `†`, ASCII). Worth a look on a
few terminals: macOS Terminal, iTerm2, VS Code, tmux.
