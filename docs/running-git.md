# Running git

Every git command goes through `Git.run()` in `src/mgit/git.py`.

## Which git

`git_executable()`: the git found on PATH, except for `/usr/bin/git` on macOS, a shim running
`xcrun`, which runs the git of the active developer dir. mgit runs that one directly, resolved like
the shim (`DEVELOPER_DIR`, the `xcode-select` link, then the Command Line Tools): 7.8 ms per call
instead of 14.5 ms, ~15% off a workspace `mgit`, ~20% off the test suite (`tests/conftest.py` uses
it too). A git found first on PATH (Homebrew, ...) is kept: the user chose it.

## git never prompts

There is no use case for a prompt: one means something's up, to check with `git` directly. With 16
fetches running at once, prompts would also interleave on the terminal. So `Git.run()` gives git:

- no controlling terminal (`start_new_session=True`): ssh can't ask either, without touching the
  user's ssh config; stdin from `/dev/null`;
- `GIT_TERMINAL_PROMPT=0`, `GCM_INTERACTIVE=never`, `SSH_ASKPASS_REQUIRE=never`;
- `GIT_ASKPASS` set but empty, `SSH_ASKPASS` removed: git then skips `core.askPass` and
  `SSH_ASKPASS` too, which an IDE's terminal sets.

ssh agents and credential helpers work as usual. A run that wanted to ask ("terminal prompts
disabled" from git, "Host key verification failed" from ssh) raises `GitPrompted`, which stops the
whole command, workspace included. A key needing a passphrase can't be told apart (ssh skips it,
then says "Permission denied"): that one is an ordinary failure of its checkout.
`test_git_never_prompts` runs against a local http server asking for credentials (`auth_url`).

## Ctrl-C

In its own session, git doesn't get the terminal's SIGINT. `Git.run()` sends it to git's process
group (git and its ssh) as the terminal would have: git removes its lock files on SIGINT, not on
SIGKILL, used only if git is still there 5 s later. `Git.interrupt_all()` does the same for every
git still running, from any thread: `Workspace.completed()` calls it. `main()` then says `Interrupted`, no
traceback, and exits with 130 (128 + SIGINT, as shells report it).

## Failures

`GitRun.detail` is git's message in full, shown for one checkout. `GitRun.error` is the line
saying why, for a workspace row ("Permission denied (publickey)"): it skips git's generic "Could
not read from remote repository", "failed to push some refs" and the like (`GitRun.noise`), and
falls back to the first meaningful line. `rich` cuts it to the row's width, no character cap.

## Decoding

Output that isn't UTF-8 (a Latin-1 file in a patch, a commit subject) never stops mgit: `Git`
decodes it with `errors="replace"`, shown as `�`. `Cleanup` reads with `Git.lossless()` instead
(`surrogateescape`): it compares patches and paths, and pipes patches back into `git patch-id`,
where `�` standing for two different bytes would make them match. The squash, rebase and partial
groom tests commit Latin-1 content.

## Lines and records

`GitRun.lines` splits at newlines only, never `splitlines()`: that also cuts at form feeds, U+2028
and others, allowed in a branch name. Free text (a subject, an author) can hold anything but NUL, `\r`
included, which text mode turns into a newline: ask git for NUL-ended entries (`-z`, or `%00` ending a
`for-each-ref` format), read them with `GitRun.records`, free text as the last field. `one_line()`
then makes a subject one line to show. `test_hostile_content` has them all.

## `-v` and `-vv`

Ends with a summary on stderr (`render.git_summary()`), after a hint for each `⎈` shown
([tune](./tune.md)): calls and time spent per git subcommand,
the most time first, the slowest call of each, and on a workspace the time it took overall
(`wall`) and its slowest checkouts. `Git.run()` times every run into `Git.stats`, a `GitStats`
set by `main()`, behind a lock: workspace checkouts run git from worker threads. A bucket is the
subcommand alone (`GitCall.subcommand()` skips `-c key=value`), so `log` covers several reads.
Exiting non-zero shows as such, not as a failure: `merge-tree` reports conflicts that way.

`-vv` also logs each run, before it starts (a hanging one shows), as
`DEBUG git -C <path> <args>` on stderr, with stdlib `logging` and `render.LogHandler`: debug lines
dim, to stay behind the actual output, for others only the level is colored (`WARNING` orange,
`ERROR` red). Not `RichHandler`: it wraps long lines at the terminal width, which breaks grepping
them, and counting them in tests (`git_calls()` in `tests/test_cli.py`). Warnings show through it
without `-vv` too. Debug lines keep live views off (`live_view()`), they'd garble them. `-v` only summarizes, the same for every command:
a long one (`overview` of hundreds of checkouts) keeps its live view, and ends with the summary.
