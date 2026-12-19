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
6. **`-v`** logs each git command run, which documents what each operation does: stdlib `logging`
   with `rich.logging.RichHandler` (~9 ms more to import), leaving room for more `LOG.debug()`
   lines beyond git runs. `-v` sets the level to debug.
7. **`fetch`** shows exactly what `mgit` shows, freshly fetched. A failed fetch is a problem of that
   checkout ("fetch failed").
8. **`Head` lives in `Refs`** (`%(HEAD)`, `symbolic-ref` on an unborn branch), so `mgit b` never
   runs `git status`.
9. **`Report`**: notes in the order added, and problems, each with a short form ("can't pull:
   remote gone") and an optional detail (git's error). One checkout shows problems on their own
   lines, detail included; a workspace shows the short form in red on the checkout's line. The
   exit code is non-zero when any checkout had a problem.
10. **One remote**: `origin`, a constant on `Refs` (default branch, cleanup base, remote cleanup
    eligibility). No multi-remote support.
11. **Modules**: `git.py` (`Git`), `model.py` (`Checkout` … `Workspace`, `GroomPlan`), `render.py`,
    `cli.py`, an empty `__init__.py`. Split `model.py` if it grows past ~400 lines.
12. **Tests**: CLI-level, git calls counted from the `-v` output; direct tests of the model's public
    answers (`Refs.branch()`, `Branch.cleanup`) where CLI output is too coarse.
13. **Freshness** is the `FETCH_HEAD` mtime, re-read with each snapshot. With git 2.54,
    `git fetch --all --prune` touches `FETCH_HEAD` when nothing is new, creates an empty one when
    there are no remotes, and **touches it even when it fails** (exit 128): the mtime says when a
    fetch was last attempted, not that it worked. Fetch age shows only for checkouts with an
    upstream, and the failing run reports "fetch failed". To check: whether a failed fetch leaves
    `FETCH_HEAD` empty, which would let later runs flag it too.
14. **`pull` is conservative**: it pulls only when nothing local can be affected, the user tidies
    up first otherwise. Checked from the snapshot before running anything: on a branch, upstream
    configured and present (covers "no remotes"), no pending change (staged, modified, untracked,
    conflicted), no merge, rebase, cherry-pick or revert in progress (marker files in the git dir),
    no local commits ahead. Then `git pull --ff-only`: if the pull's own fetch reveals a divergence,
    it stops with nothing touched ("can't pull: diverged").
15. **Speed**: still open. Parallel workspace runs, then plain `mgit` fetching what's stale within
    a time budget? See [speed](./speed.md) for measurements and options.
16. **Symbols**: the neutral set in [symbols](./symbols.md).
