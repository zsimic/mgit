# How status is obtained today

What a bare `mgit` does on one checkout, `GitDir.status_line()` in `src/mgit/git.py`:

1. `GitDir.__init__` reads the mtime of `.git/FETCH_HEAD` (or `.git/HEAD`) as `age`.
2. `lazy_refs` builds `GitRefs`: one `git for-each-ref` with 7 tab-separated fields (plus
   `git symbolic-ref` on an unborn branch). Each local ref becomes a `BranchInfo`, then each remote
   ref is matched against every local branch's upstream (`tracks()`, `attach_remote()`), which only
   works because `--sort=refname` lists local refs first.
3. `lazy_status` builds `GitStatus` from `git status --porcelain=v2 --branch`: ahead/behind, and
   changed files.
4. Counting cleanable branches reads `BranchInfo.cleanable` → `local_cleanup`, which calls back
   into `GitRefs.evaluate_cleanability()`: one `for-each-ref --merged`, then
   `BranchInfo.evaluate_cleanability()` on every branch, which runs `git merge-tree` through
   `self.parent.parent` and writes its results into 6 fields of each `BranchInfo`.
5. `status_line()` assembles colored fragments from all of the above, plus a `GitRunReport`.

## What gets in the way

- **`BranchInfo` is a bag of 17 fields.** `local_ref/oid/tree` and `remote_ref/oid/tree` are two
  copies of a missing `Ref` class. `local_merged`, `remote_equivalent`, ... are intermediate
  results written in from outside, `None` until something triggers the evaluation.
- **The cleanup proof is spread over three classes**: `GitRefs` triggers it, `BranchInfo` computes
  it, `GitDir` runs `merge-tree`, and `BranchInfo` properties call up into their parent to start it.
- **Rendering lives in the model.** `GitDir` has 7 display methods, `GitRefs.represented_branch()`,
  `GitStatus.upstream_delta()` and `.dirty_note` return colored strings. `Reporter` mixes colors,
  icons, the legend, aborting and logging.
- **Strings stand in for objects.** `GitStatus.modified` holds `"XY path"` strings, sliced again
  (`item[0:2]`, `item[3:]`) to count and to display; untracked entries are `" ? path"`.
- **Ad-hoc keys.** `all_branches` mixes local names, `origin/topic` for untracked remote refs, and
  a `remote:` prefix on collision. `remote_branch()` scans every entry, and parsing is quadratic in
  the number of branches (each remote ref re-sorts the local ones).
- **Invalidation by hand.** 5 methods reset `_status`/`_refs`, `fetch_now()`/`pull()` also force
  `age = 0`, and [design.md](../design.md) needs a table to explain which does what.
- **`groom` is model logic in the CLI.** `GroomCommand.run_single()` reaches into refs and
  `BranchInfo.upstream`, helped by two groom-only methods on `GitDir`.
- **`GitRunReport`** has a `<`/`>` prefix mini-language for ordering; its only user is `"<can't …"`.
- **`runez` is used for little**: colors, joining fragments, durations, `~` paths, `plural`, logging
  setup for `-v`, `abort`. Each is either `rich`'s job or a few lines of Python.
- **Tests pin internals**: `tests/test_cli.py` asserts `BranchInfo` fields and the `__dict__`
  caching of `protected`, and monkeypatches `GitRefs.evaluate_cleanability`; `tests/test_groom.py`
  monkeypatches `GitDir.checkout_default_branch`. Any reshaping breaks them.
