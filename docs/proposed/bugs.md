# Bugs and scratch cases

Found with git 2.54, in scratch repos under `_tmp/` (git-ignored, so not shared). The rewrite fixes
the bugs, and each case below becomes a test before the PR: the `tests/conftest.py` fixtures
(`git.seeded()`, `git.seeded_set()`, `git.clone()`) cover every setup.

## Bugs

1. **Paths with spaces are cut** in status details: a staged `my file.txt` shows as `file.txt`.
   `GitStatus` splits each porcelain line on spaces and keeps the last field. Fix: split each entry
   type into its known number of fields, or read `git status -z`. Fixed in the model: `Worktree`
   reads `-z` (no quoting of unusual paths either) and splits each entry type into its fields.
2. **Linked worktrees and submodules aren't recognized**: their `.git` is a file, and
   `FolderTargetCommand.current_checkout()`, `.target()` and `ProjectDir.scan()` all check
   `.git` with `is_dir()`. `GitDir._current_age()` reads `.git/FETCH_HEAD`, but a linked worktree
   has its own git dir (`.git/worktrees/<name>`), with its own `FETCH_HEAD`, written only by fetches
   run from it. Fixed in the model: `Checkout` follows the `gitdir:` line of a `.git` file (no
   git call), and `Freshness` takes the newest `FETCH_HEAD` of the worktree's git dir and the common
   dir (remote refs are shared). `Checkout.containing()` and `Workspace.scan()` accept a `.git`
   file (`test_workspace` reproduces the scratch case, plus a submodule).
3. **A gone upstream doesn't show in status**, though the README lists "ahead/behind/gone tracking
   state" among what status shows. Only `pull` notices it ("remote branch gone"). Fix: `↑gone`
   ([symbols](./symbols.md)). Known in the model: `Worktree.gone`, `Upstream.gone`.
4. **An orphan branch shows as detached** when other branches exist: `GitRefs` asks
   `git symbolic-ref` only when there are no local branches at all, so after
   `git checkout --orphan fresh` in a repo with `main`, status says `HEAD 👻`. Fixed in the model:
   `Head` asks whenever `HEAD` is on no existing branch (`test_refs_without_remote`).

## Scratch cases

- **Spaces and gone upstream** (bugs 1, 3): in a seeded clone, `checkout -b topic`, `push -u origin
  topic`, `push origin --delete topic`, `fetch --prune`; then stage `my file.txt`, leave `other
  new.txt` untracked. `mgit` printed `topic 🪦 🆕2`, then `A  file.txt` and `? other new.txt`: the
  path is cut, nothing says gone. What git reports there: `git status --porcelain=v2 --branch` has
  `# branch.upstream origin/topic` and no `# branch.ab` line; `for-each-ref` gives
  `%(upstream)` = `refs/remotes/origin/topic` and `%(upstream:track)` = `[gone]`.
- **Worktree inside another checkout** (bug 2): from a clone, `git worktree add -b wt-branch
  <path>`, with `<path>` inside another repo's working tree. `mgit` run in the worktree reported
  the outer repo (`main`) instead of `wt-branch`, and `mgit <parent folder>` listed only the clone,
  skipping the worktrees.
- **Fetch shows behind** ([choice 7](./decisions.md)): a second clone pushes 3 commits to `main`;
  `mgit f` in the first prints `main ✅ 3 behind`. Handy baseline for "fetch shows the refreshed
  status", and for `↑ ↓` rendering.
- **When `FETCH_HEAD` is touched** ([choice 13](./decisions.md)): `git fetch --all --prune` with
  nothing new touches it (exit 0); in a repo without remotes it creates an empty one (exit 0); with
  `origin` set to a nonexistent path it fails (exit 128) and touches it anyway. Not checked yet:
  what a failed fetch leaves inside `FETCH_HEAD`, alone and next to a working remote.
