# Speed

`mgit f` exists because fetching is slow: plain `mgit` shows what the last fetch saw, and the
stale note (`⌛` past 12h) only warns that nobody fetched in a while, so the picture may be old.
Ideally, plain `mgit` would just show current information.

## Measured

On `~/dev/nfpy` (71 checkouts). Today every workspace command handles one checkout after the
other.

| Command | Time | Git calls |
| --- | --- | --- |
| `mgit` | 3.8 s | 172: 91 `for-each-ref`, 71 `status`, 10 `merge-tree` |
| `mgit f` | ~60 s | the above, plus 71 `fetch`: ~0.85 s each, nearly all network wait |

## Options

1. **Parallel workspace runs**: a thread pool running each checkout's git commands (subprocesses,
   so threads suffice), rows printed in name order. Fetch should drop to a few seconds, bounded by
   the slowest remote; status well under a second. Needs a concurrency cap (8? 16?) to stay polite
   with the git server and ssh connection limits.
2. **Plain `mgit` fetches what's stale**: in parallel, only checkouts whose last fetch is older than
   a threshold, within a time budget; a checkout that didn't make it shows its old data, marked as
   such. `mgit f` becomes "fetch everything now" instead of a necessity.
3. **Background fetch**: plain `mgit` answers at once and leaves detached `git fetch` processes
   behind for stale checkouts, so the *next* run is fresh (async shell prompts do this). Never
   waits, but its output lags one run, and processes outlive the command.

Suggested: 1 first (no behavior change), then 2 with a short budget ([choice 15](./decisions.md),
still open).

## Constraints on any automatic fetch

- It must never prompt: `GIT_TERMINAL_PROMPT=0`, plus ssh `BatchMode=yes` without clobbering a
  user's own `GIT_SSH_COMMAND` or `core.sshCommand`.
- A timeout per fetch stops it with SIGTERM, not SIGKILL: git removes its ref lock files on the
  former only.
- A fetch holds ref locks: a `git pull` the user runs at the same moment can fail on one. More
  likely with option 3.
- The model allows threads as is: `Checkout` and `Snapshot` share nothing across checkouts. Only
  printing is shared: render on the main thread, prefix `-v` lines with the checkout name.
