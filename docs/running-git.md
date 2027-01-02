# Running Git

`Git.run()` in `src/mgit/git.py` owns the subprocess boundary. It returns a `GitRun`.
Use `checked()` for required reads and inspect results for expected nonzero outcomes such as
merge conflicts. `detail` keeps Git's full message. `error` skips generic noise for a short row.

## Which Git

Prefer the executable on PATH. On macOS only, `git_executable()` resolves the `/usr/bin/git`
shim to the active developer installation. Respect `DEVELOPER_DIR` and `xcode-select` ahead of
the Command Line Tools. Bypassing the shim took calls from 14.5 to 7.8 ms, saving roughly 15%
on workspace status and 20% on tests.

## Whatever the environment and the config

- Git tells what it runs (a hook, an alias, `rebase --exec`) which repo it's for, with `GIT_DIR` and
  such, mostly in a linked worktree. These win over `-C`: `mgit main ../other` once switched the branch
  of the worktree it ran from. `Git.env()` drops them. See `test_run_by_git`.
- A user's settings can change what `git log` prints or looks at. Give it `--no-show-signature`, and
  `--no-follow` with paths. The tests see none of the user's config: to try a setting on all of them,
  use `GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=log.follow GIT_CONFIG_VALUE_0=true pytest`.

## Prompts

Parallel prompts would interleave. Git runs in its own session with no controlling terminal,
stdin closed to user input and interactive authentication disabled. Keep `GIT_ASKPASS` set
to the empty string to suppress configured helpers such as IDE askpass. SSH agents and Git
credential helpers can still supply credentials.

Recognized prompt failures raise `GitPrompted`. That interrupts a workspace, but clone discovery probes
can treat it as an unanswered URL, and [a list of clones](./clone-many.md) as one failure. An
unavailable encrypted key can look like ordinary permission denial. `test_fetch` uses a local server
requiring credentials.

## Ctrl-C

A detached session misses the terminal's SIGINT. Forward it to the entire Git process group
so Git can clean up lock files and SSH stops too. Escalate only after five seconds.
`in_parallel()` calls `Git.interrupt_all()` for active workers. `main()` exits with 130.

## Decoding

- Default decoding replaces invalid bytes for display. `Git.lossless()` uses surrogate escapes
  for patches and paths passed back to Git. Replacement could make different bytes compare
  equal. Decode bytes explicitly so CR and CRLF survive both ways.
- Split lines at newline only. `splitlines()` also splits on characters allowed in branch
  names. Free text can contain a carriage return. Use NUL-ended records, free text last,
  then `one_line()` for display. See `test_hostile_content`.

## `-v` and `-vv`

`GitStats` aggregates calls under a lock by subcommand, skipping `-c` options. Nonzero exits
aren't necessarily failures. Summed times across workers can exceed wall time. `-vv` logs
each invocation before launch so a hang is visible. Keep `render.LogHandler` lines unwrapped
on stderr for grep and the call counts in `tests/test_cli.py`.
