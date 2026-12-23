# Tune

**mgit never changes what git does.** Every git operation works as it did before mgit ran:
checking out any remote branch (`git switch <branch>`), `groom` seeing every remote branch, a fetch
bringing everything in. Allowed: speed-ups git uses on its own when it finds them, and maintenance
git would have done eventually anyway (`gc --auto`). Read this before adding a step to `mgit tune`.

The one other write to a checkout's config, `mgit clone repair`, keeps that: it points `origin` at
the same repo through its canonical URL, after checking the URL answers, see
[repair](./audit.md#repair).

## What `tune` adds

`Tuning.read()` (`src/mgit/model.py`) says which steps a checkout lacks, `TunePlan` runs them. The
thresholds are on `Tuning`: below them a step gains too little to be worth a `⎈`.

- **Packed refs** (`git pack-refs --all`): refs move from one file each into `packed-refs`, which is
  what `git gc` does. Automatic gc never ran in the checkout that prompted this: `gc --auto` counts
  loose objects (15 there), not refs (11,960). `for-each-ref` went from 1.02 s to 0.04 s.
- **Commit-graph** (`git commit-graph write --reachable`): a cache of the history, written by gc too;
  commits made after it are read the usual way. `for-each-ref --merged` (the `†` markers) went from 0.90
  s to 0.28 s.
- **Untracked cache** (`core.untrackedCache true`): `status` skips listing folders whose mtime
  didn't change, 0.7 s to 0.14 s for 14k files in 16k folders. It relies on folder mtimes, which
  `TunePlan.probe` checks first (~6 s). If the probe fails (some network drives), `tune`
  sets the option to `false` instead: no cache, as before, and the `⎈` goes away.

A setting already configured (`core.untrackedCache false`, `core.commitGraph false`,
`feature.manyFiles`) is left alone.

## Detection costs nothing to a small checkout

`Snapshot.tuning` counts the files under `refs/`, reads the index header (file count) and checks
for a commit-graph or `shallow` file. Only a big checkout pays for one `git config --get-regexp`
(exit code 1 when nothing is set, shown as "non-zero" in `-v`). With `-v`, a hint line on stderr
per `⎈` says why it shows (`FolderTargetCommand.add_tune_hints()`).

## Rejected, and why

- Narrowing the fetch refspec, or deleting remote-tracking refs: the biggest win (12.5k remote
  branches in that checkout), but `git switch <branch>` and `groom` would stop seeing them.
- `core.fsmonitor`: starts a background daemon per checkout.
- `scalar register`, `git maintenance start`: schedule background jobs on the machine.
- `gc --aggressive`, `--prune=now`: slow, and drop objects git would keep recoverable for a while.
