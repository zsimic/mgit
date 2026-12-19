# Speed

mgit spends its time waiting on git: it stays fast by running git on many checkouts at once, and
as few, cheap git commands as possible on each. On a 71-checkout workspace, going parallel took
plain `mgit` from 3.8 s to 0.8 s, and `mgit f` from ~60 s (nearly all network wait) to ~3 s.

## Checkouts in parallel

`Workspace.completed(fn, workers)` applies `fn` to each checkout in a thread pool, yielding
`(index, result)` as each one finishes, for the [live table](./output.md); `Workspace.run(fn)`
yields the same results in name order. Threads suffice (the work is subprocesses), and checkouts
share nothing. An `MgitError` stops only its checkout, yielded in place of the result;
`GitPrompted` or Ctrl-C stops them all and interrupts every git still running.

Each command says how many at once (`FolderTargetCommand.workers`):

- 16 for `fetch` and `pull`, mostly network wait: with every checkout fetching from one host,
  going from 8 to 16 saved 2 s out of 5.
- 8 otherwise, `groom` included: it deletes remote branches with `git push`, possibly over ssh,
  where sshd's default `MaxStartups 10:30:100` drops connections past 10 being set up at once.

`fn` must **read the snapshot in the worker**: parts are read on first access, so a main thread
rendering untouched snapshots would run every `for-each-ref` and `status` itself, one checkout
after the other. The commands build each row (`render.StatusLine(...).cells`) or branch table in
`fn`, the main thread only prints.

## Few, cheap git calls

- Each read runs on first need, once per snapshot: a command pays only for what it shows, see
  [git reads](./git-reads.md) (`test_verbose` counts the calls).
- Expensive git commands get a cheaper equivalent: `Head` from `for-each-ref` rather than a
  worktree scan, [patch-ids without `git cherry`](./git-reads.md#patch-ids-without-git-cherry).
- On macOS, mgit [skips the `/usr/bin/git` shim](./running-git.md#which-git), halving the cost of
  each call.
