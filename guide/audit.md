# Tidy up old clones

You can skip this page until you have lots of clones made by hand or by another tool, some misplaced,
some from repos that moved since. `mgit clone audit` shows how far they are from what `mgit clone` would
have done. It changes nothing.

```console
$ mgit clone audit ~/projects
~/projects  7 checkouts, 2 ok
  rule git.example.com/acme/{group}-{name} -> ~/projects/{group}/{name}
  no origin               1  web/none
  origin matches no rule  1  old/plato
  misplaced               1  web/ui-kit
  same history            2  web/kit, web/kit-fork
```

With no folder, it audits every folder your rules place checkouts in. `--list` gives one line per
checkout that isn't ok, with what's wrong. The exit code is 1 when anything isn't ok.

## Verdicts

| Verdict                 | Means                                                                  |
|-------------------------|------------------------------------------------------------------------|
| no origin               | a checkout with no `origin` remote                                     |
| origin matches no rule  | no rule says where its `origin` goes                                   |
| not placeable           | a rule matches, but can't tell the folder (see [more rules](rules.md#folders-not-in-the-link)) |
| misplaced               | its `origin` belongs in another folder                                 |
| duplicate               | a second checkout of the same repo                                     |
| unexpected file         | a file where only checkouts should be                                  |
| folder not a checkout   | a folder where a checkout should be                                    |
| origin not canonical    | the right repo, through another URL than your [host's](rules.md#the-url-in-origin) (ssh instead of https, an old name...) |
| ok                      | where its `origin` says it goes                                        |

`same history` is a hint, not a verdict: different repos sharing their first commit, like forks or
copies.

## Move, or clone again?

mgit moves and deletes nothing: moving a checkout breaks what holds its path (a `.venv`, worktrees,
IDE settings). Cloning it again in the right place is safe, unless it holds work found nowhere else,
so `audit` says which, for each misplaced or duplicate checkout:

- `nothing local: safe to re-clone` (or `safe to remove`)
- `local work:` uncommitted changes, stashes, unpushed commits, other worktrees

## Renamed repos

Forges keep serving a renamed repo under its old name, so an old checkout's `origin` may name it by
a path no rule matches anymore. When the folder tells what the repo should be called, and that repo
serves the very same branches and tags, `audit` knows it's the same repo with an outdated `origin`,
and `repair` sets the new name.

## Repair

```console
$ mgit clone repair -n ~/github
mgit   $ git remote set-url origin https://github.com/zsimic/mgit.git  was git@github.com:zsimic/mgit.git
1 to repair; left as is: 1 misplaced (see `mgit clone audit --list`)
```

`mgit clone repair <folder>` fixes the one verdict that has a fix: an `origin` that isn't the
canonical URL. It checks the new URL answers before setting it, and shows the old one, to revert by
hand. `-n` shows what it would do. Nothing else changes: a misplaced checkout stays where it is.
