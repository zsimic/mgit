# mgit

[![Version on PyPI](https://img.shields.io/pypi/v/mgit.svg)](https://pypi.org/project/mgit/)
[![Tested with GitHub Actions](https://github.com/zsimic/mgit/workflows/Tests/badge.svg)](https://github.com/zsimic/mgit/actions)
[![Python versions tested](https://img.shields.io/pypi/pyversions/mgit.svg)](https://pypi.org/project/mgit/)

**Pick up where you left off.** Spot unpushed commits, forgotten edits and stale fetches in one
git repo or a whole folder of them, then clean up the branches you're done with.

Back on a project after a while? There's that fix you never pushed, a file you meant to commit,
and branches whose PRs got squash-merged weeks ago (`git branch -d` doesn't see those as merged,
so they never leave). `mgit` shows it all at a glance. It's not a git replacement, just the
answer without typing five git commands in every repo.


## Try it

With [uv](https://docs.astral.sh/uv/), run it inside any repo:

```console
$ uvx mgit
retry-logic ↑1  Δ2 ?1
 Δ README.md
 Δ retry.py
 ? notes.txt
```

One commit still to push (`↑1`), two modified files (`Δ2`), one untracked (`?1`). Plain `mgit`
only uses what git already knows: it never fetches or changes anything.

Point it at a folder to see every repo in it, one line each:

```console
$ uvx mgit ~/dev
    api               main
    cli  Δ2 ?1     ↑1 retry-logic
   docs             † fix-typo
 legacy        11w    main
website            ↓3 main +1†
```

`website` is 3 commits behind (`↓3`), `legacy` was last fetched **11 weeks ago**, and a clean,
up-to-date repo is just its branch name. That `†` next to `fix-typo`? A branch you can retire:

```console
$ uvx mgit branches ~/dev/docs
fix-typo †      squash-merged  3d  Fix typo in quickstart
main        ↓3                 2w  Start the guide
```

`mgit` recognizes work that landed on the default branch, even after a squash or a rebase.
`uvx mgit legend` explains every symbol and color.


## Sweep up

```console
$ uvx mgit groom ~/dev
    api        main         pulled ↓-
    cli  Δ2 ?1 retry-logic  nothing to groom
   docs        main         switched to main ↓3; deleted fix-typo †↥
 legacy        main         pulled ↓-
website        main         pulled ↓1; deleted old-banner †
```

`groom` fetches, then deletes every branch whose work landed on the default branch, locally and
on `origin` (`↥`), merged, squash-merged or rebased alike. On the way it pulls the default branch
(`↓-`: nothing new).

It's a careful broom:

- a branch with anything not on the default branch stays
- so does one someone pushed to since the fetch
- pulls are fast-forward only, skipped when anything local is in the way
- git never prompts, a run that would ask for anything fails instead


## Commands

Each takes a folder: one repo, or a folder full of them (the current directory by default).

| Command    |     | Does                                                         |
|------------|-----|--------------------------------------------------------------|
| `mgit`     | `s` | status, read-only                                            |
| `fetch`    | `f` | fetch, then status                                           |
| `pull`     | `p` | fast-forward pull when nothing local is in the way           |
| `groom`    | `g` | fetch, delete merged branches (local and remote), pull       |
| `branches` | `b` | local branches, and how each stands against the default one  |
| `main`     | `m` | check out the default branch, whatever it's called           |
| `legend`   | `l` | every symbol and color, explained                            |
| `tune`     |     | make git faster where it would gain (`⎈`)                    |

The one-letter forms are for terminal dwellers: `mgit g` is `mgit groom`. A `⎈` marks a big repo
git could handle faster: `mgit tune` packs its refs, writes a commit-graph and turns on the
untracked cache, what git uses when it's there. Nothing else changes: every branch, local or
remote, stays as it was. Add `-v` for a summary
of the git commands run, and how long they took: each one is listed too on a single checkout, on a
workspace with `-vv`.


## Keeping it

Run `uv tool install mgit` to drop the `uvx`.

To work on mgit itself, see [contributing](https://github.com/zsimic/mgit/blob/main/docs/contributing.md).
