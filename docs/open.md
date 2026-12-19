# Open

What the rewrite left for later.

## README

`README.rst` still shows the output of the code before the rewrite (emoji, `[+1🪦]`, `💾☁️`), and
says `mgit p` pulls with rebase: it now pulls `--ff-only`, under [stricter rules](./safety.md).
Its samples, symbols and command list need redoing from real runs (`mgit legend` for the symbols).

## Speed

`mgit f` exists because fetching is slow: plain `mgit` shows what the last fetch saw, and the
orange fetch age only warns that the picture may be old. Ideally plain `mgit` would show current
information. Measured on a 71-checkout workspace (`-v` counts the git calls):

| Command | Before the rewrite (one checkout after the other) | Now ([in parallel](./model.md), 8 at a time) |
| --- | --- | --- |
| `mgit` | 3.8 s, 172 calls | 0.9 s, 193 calls |
| `mgit f` | ~60 s, 71 fetches of ~0.85 s, nearly all network wait | not measured yet |
| `mgit p` | | 5.5 s, 364 calls, 57 pulls (14 checkouts refused) |

Options, after measuring:

1. **Plain `mgit` fetches what's stale**: in parallel, only checkouts whose last fetch is older
   than a threshold, within a short time budget; one that didn't make it shows its old data, marked
   as such. `mgit f` becomes "fetch everything now" instead of a necessity. The preferred one.
2. **Background fetch**: plain `mgit` answers at once and leaves detached `git fetch` processes
   behind, so the *next* run is fresh (async shell prompts do this). Never waits, but its output
   lags one run, and processes outlive the command.

Constraints: a timeout per fetch must stop git with SIGINT, like `Git._interrupt()`, for git to
remove its ref lock files. A fetch holds ref locks: a `git pull` the user runs at that moment can
fail on one, more likely with option 2.

## Smaller ideas

- **Progress on workspaces**: a `rich` progress line while checkouts are fetched or pulled.
- **`-v` timing**: each git command's duration, to spot the slow checkout.
- **Flag a failed last fetch**: with `origin` as the only remote, a failed fetch still touches
  `FETCH_HEAD` (the age looks fresh) but leaves it empty (git 2.54), so later runs could say so.
  But no remotes, or an empty remote, leave it empty too.
- **Symbols on more terminals**: worth a look in macOS Terminal, iTerm2, VS Code, tmux.
