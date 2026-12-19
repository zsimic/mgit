# Symbols

Neutral symbols replace today's emoji. The principles behind the picks:

- **Show what needs attention, nothing otherwise**: a fresh, clean, up-to-date checkout is just its
  name and branch.
- **One-cell text symbols colored by `rich`**, no emoji: their width varies across terminals, worst
  for those with a variation selector (`☁️`, `☑️`, `✏️`, `🗑️`).
- **Borrow known conventions** (git's short status letters, shell prompts like starship), so most
  symbols read without the legend. `mgit legend` stays.

| Meaning | Today | New |
| --- | --- | --- |
| fetched within 30 s | `✅` | nothing |
| fetched more than 30 s ago | `☑️` | nothing |
| fetched more than 12 h ago | `⌛4w 6d` | age as compact text, `4w6d`, yellow then red as it grows |
| ahead, behind | `3 ahead 2 behind` | `↑3 ↓2` |
| upstream gone | not shown ([bug 3](./bugs.md)) | `↑gone` |
| added, modified, deleted, untracked | `✏️` `🗑️` `🆕` counts | `+2 ~3 -1 ?4`, following git's `A M D ??` |
| conflicted | counted as modified | `!1`, red |
| cleanable branch | `🪦` | `✓`, green |
| other branches: cleanable, remaining | `[+1🪦+2]` | `+1✓ +2` |
| detached `HEAD` | `HEAD 👻` | `@abc1234`, the short commit id |
| branch present locally / upstream present | `💾` `☁️` | columns of the [branch table](./output.md) |

All are single-cell characters outside the emoji ranges (arrows, `✓`, ASCII). Worth a look on a
few terminals once implemented: macOS Terminal, iTerm2, VS Code, tmux.
