# Speed

`mgit f` exists because fetching is slow: plain `mgit` shows what the last fetch saw, and the
fetch age (orange past 12h) only warns that nobody fetched in a while, so the picture may be old.
Ideally, plain `mgit` would just show current information.

## Measured

On `~/dev/nfpy` (71 checkouts), with the code before the rewrite, which handled one checkout after
the other. Workspace runs are parallel now (option 1): to measure again.

| Command | Time | Git calls |
| --- | --- | --- |
| `mgit` | 3.8 s | 172: 91 `for-each-ref`, 71 `status`, 10 `merge-tree` |
| `mgit f` | ~60 s | the above, plus 71 `fetch`: ~0.85 s each, nearly all network wait |

## Options

1. **Parallel workspace runs**: a thread pool running each checkout's git commands (subprocesses,
   so threads suffice), rows printed in name order. Fetch should drop to a few seconds, bounded by
   the slowest remote; status well under a second. Needs a concurrency cap to stay polite with the
   git server and ssh connection limits: `Workspace.run()` does this, 8 at a time
   (`Workspace.max_workers`). Done, to measure.
2. **Plain `mgit` fetches what's stale**: in parallel, only checkouts whose last fetch is older than
   a threshold, within a time budget; a checkout that didn't make it shows its old data, marked as
   such. `mgit f` becomes "fetch everything now" instead of a necessity.
3. **Background fetch**: plain `mgit` answers at once and leaves detached `git fetch` processes
   behind for stale checkouts, so the *next* run is fresh (async shell prompts do this). Never
   waits, but its output lags one run, and processes outlive the command.

Suggested: 1 first (no behavior change, done), then 2 with a short budget
([choice 15](./decisions.md), still open).

One checkout is the main use case ([choice 17](./decisions.md)): workspace speed matters, but
second.

## Constraints on parallel and automatic fetch

- Nothing may prompt: settled for every git run, not only fetches ([choice 18](./decisions.md)).
  With 8 fetches at once, prompts would interleave on the terminal; now each turns into a failed
  fetch of its checkout, shown on its row.
- A timeout per fetch stops it with SIGTERM, not SIGKILL: git removes its ref lock files on the
  former only.
- A fetch holds ref locks: a `git pull` the user runs at the same moment can fail on one. More
  likely with option 3.
- The model allows threads as is: `Checkout` and `Snapshot` share nothing across checkouts. Only
  printing is shared, and `-v` lines already name the checkout (`git -C <path> ...`).
- **Read snapshots in the worker, not on the main thread.** Snapshot parts are read on first
  access: a main thread rendering rows from untouched snapshots would run every `for-each-ref`,
  `status` and `merge-tree` itself, one checkout after the other. The function given to
  `Workspace.run()` builds the checkout's row (fetching first for `mgit f`), a `rich` `Text` built
  off the main thread is fine; the main thread only prints rows, in order.
