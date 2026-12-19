# Design choices

The current answer to each design question. Other pages refer to them by number. Revisit any of
them when the code shows a better way, and add new ones as they come up.

1. **Names**: the classes in [model](./model.md): `Checkout`, `Snapshot`, `Worktree`, `Refs`,
   `Branch`, `Ref`, `Workspace`, ...
2. **Rewrite**, not a migration. Behavior stays close, strictly so for [groom](./groom.md); the
   output may improve.
3. **Output with `rich`**, in a rendering layer separate from the model, see [output](./output.md).
   `rich` brings `markdown-it-py`, `mdurl` and `pygments` along. Importing `rich.console` and
   `rich.table` takes ~20 ms, `runez` ~45 ms.
4. **Errors**: plain `raise` or `sys.exit()`, no `runez.abort()`. The model raises one exception
   type (message, exit code), `main()` prints it to stderr and exits; tests call the model without
   catching `SystemExit`.
5. **`runez` is test-only**: in the `test` dependency group of `pyproject.toml`, tests keep its
   `cli` fixture. The runtime has small helpers instead (paths shown with `~`, durations like
   `4w6d`, plural).
6. **`-v`** logs each git command run, which documents what each operation does: stdlib `logging`,
   a plain handler on stderr (`DEBUG git -C <path> <args>`), leaving room for more `LOG.debug()`
   lines beyond git runs. Not `RichHandler`: it wraps long lines at the terminal width, which breaks
   grepping them and counting them in tests.
7. **`fetch`** shows exactly what `mgit` shows, freshly fetched. A failed fetch is a problem of that
   checkout, always in red: git's message in full for one checkout, the short form on its row in a
   workspace. The short form (`GitRun.error`) is git's line saying why ("git@github.com: Permission
   denied (publickey)"), skipping its generic "Could not read from remote repository" and "failed
   to push some refs": an unknown error just gets its first meaningful line, capped by `rich`.
8. **`Head` lives in `Refs`** (`%(HEAD)`, `symbolic-ref` on an unborn branch), so `mgit b` never
   runs `git status`.
9. **`Report`**: notes in the order added, and problems (`Problem`: what failed, a short reason,
   git's full message if any), each with a short form ("can't pull: remote gone") and a full one. One checkout shows problems on their own
   lines, detail included; a workspace shows the short form in red on the checkout's line. The
   exit code is non-zero when any checkout had a problem.
10. **One remote**: `origin`, a constant on `Refs` (default branch, cleanup base, remote cleanup
    eligibility). No multi-remote support.
11. **Modules**: `git.py` (`Git`), `model.py` (`Checkout` … `Workspace`, `GroomPlan`), `render.py`,
    `cli.py`, an empty `__init__.py`. Modules follow the model's layering: each imports only from
    the layers below it (no circular imports), and a group of classes gets its own module when it
    forms a layer of its own, not to keep a file under some line count.
12. **Tests**: CLI-level, git calls counted from the `-v` output; direct tests of the model's public
    answers (`Refs.branch()`, `Branch.cleanup`) where CLI output is too coarse.
13. **Freshness** is the `FETCH_HEAD` mtime, re-read with each snapshot. With git 2.54,
    `git fetch --all --prune` touches `FETCH_HEAD` when nothing is new, creates an empty one when
    there are no remotes, and **touches it even when it fails** (exit 128): the mtime says when a
    fetch was last attempted, not that it worked. Fetch age shows only for checkouts with an
    upstream, and the failing run reports "fetch failed". To check: whether a failed fetch leaves
    `FETCH_HEAD` empty, which would let later runs flag it too. A clone has no `FETCH_HEAD` until
    its first fetch: "never fetched" counts as stale (today's fallback to `HEAD`'s mtime is gone, it
    changes with every checkout). A linked worktree counts fetches run from the main checkout too.
14. **`pull` is conservative**: it pulls only when nothing local can be affected, the user tidies
    up first otherwise. Checked from the snapshot before running anything (`Snapshot.pull_blocker`),
    in order: on a branch ("HEAD detached"), with commits, upstream configured ("no upstream",
    covers "no remotes") and present ("remote gone"), no merge, rebase, cherry-pick or revert in
    progress (marker files in the git dir, "merge in progress" says more than the pending changes
    that come with it), no pending change ("pending changes", untracked included), no local commits
    ahead ("local commits"). Then `git pull --ff-only` (`Checkout.safe_pull()`): if the pull's own
    fetch reveals a divergence, it stops with nothing touched ("can't pull: diverged"). Notes
    "pulled" or "up to date".
15. **Speed**: still open. Parallel workspace runs, then plain `mgit` fetching what's stale within
    a time budget? See [speed](./speed.md) for measurements and options.
16. **Symbols**: the neutral set in [symbols](./symbols.md).
17. **One checkout first**: the main use case. A workspace overview is rarer: it gets the same
    model, run in parallel, but never at the expense of the single-checkout output or speed.
18. **git never prompts**, in any command: there is no use case for it, a prompt means something's
    up, to check with `git` directly. `Git.run()` takes care of it for every command: no controlling
    terminal (`start_new_session=True`, so ssh can't ask either, without touching the user's ssh
    config), stdin from `/dev/null`, `GIT_TERMINAL_PROMPT=0`, `GIT_ASKPASS` set but empty (git then
    skips `core.askPass` and `SSH_ASKPASS` too: an IDE's terminal sets them), `SSH_ASKPASS` removed,
    `SSH_ASKPASS_REQUIRE=never`, `GCM_INTERACTIVE=never`. ssh agents and credential helpers work as
    usual. A run that wanted to ask ("terminal prompts disabled" from git, "Host key verification
    failed" from ssh) raises `GitPrompted`, which stops the whole command, workspace included:
    "oops! git is asking questions, check with git directly:", the command, git's message. A key
    needing a passphrase can't be told apart (ssh skips it, then reports "Permission denied"): that
    one is an ordinary failure of its checkout. Running in its own session, git doesn't get Ctrl-C:
    `Git.run()` sends SIGINT to git's process group (git and its ssh, ...) as the terminal would
    have, git removes its lock files on it (not on SIGKILL, used only if git is still there 5 s
    later). `Workspace.run()` does the same for every git still running, from any thread.
