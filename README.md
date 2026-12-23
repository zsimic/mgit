# mgit

[![Version on PyPI](https://img.shields.io/pypi/v/mgit.svg)](https://pypi.org/project/mgit/)
[![Tested with GitHub Actions](https://github.com/zsimic/mgit/actions/workflows/tests.yml/badge.svg)](https://github.com/zsimic/mgit/actions)
[![Python versions tested](https://img.shields.io/pypi/pyversions/mgit.svg)](https://pypi.org/project/mgit/)

**Pick up where you left off.** mgit is a small command-line tool that shows where all your git
checkouts stand: unpushed commits, forgotten edits, stale fetches. Then it sweeps up the branches
you're done with.

It's not a git replacement: it reads what git already knows, and runs plain git commands when you ask
it to change something. The [guide](https://zsimic.github.io/mgit/) has all the details.


## Try it

With [uv](https://docs.astral.sh/uv/), there's nothing to install or set up. Inside any repo:

```console
$ uvx mgit
retry-logic ↑1  Δ2 ?1
 Δ README.md
 Δ retry.py
 ? notes.txt
```

One commit still to push (`↑1`), two modified files (`Δ2`), one untracked (`?1`). Plain `mgit` never
fetches, never changes anything.

Point it at a folder to see every repo in it, one line each:

```console
$ mgit ~/projects
    api               main
    cli  Δ2 ?1     ↑1 retry-logic
   docs             † fix-typo
 legacy        11w    main
website            ↓3 main +1†
```

`website` is 3 commits behind (`↓3`), `legacy` was last fetched 11 weeks ago, and `fix-typo` got
merged (`†`): it can go. A clean, up-to-date repo is just its branch name.

To keep it: `uv tool install mgit`.


## Sweep up merged branches

```console
$ mgit groom ~/projects
    api        main         pulled ↓-
    cli  Δ2 ?1 retry-logic  nothing to groom
   docs        main         switched to main ↓3; deleted fix-typo †↥
 legacy        main         pulled ↓-
website        main         pulled ↓3; deleted old-banner †
```

`groom` fetches, then deletes the branches whose work landed on the default branch, locally and on
`origin` (`↥`). Squash-merged and rebased ones too, which `git branch -d` doesn't recognize.

It's [a careful broom](https://zsimic.github.io/mgit/groom/#a-careful-broom): a branch with anything not on the
default branch stays, and so does one someone pushed to since the fetch.


## Clone from any link

A file, a pull request, a code search result: paste the link as is, mgit finds the repo, and clones
it into the folder your rules give it.

```console
$ mgit clone https://github.com/psf/requests/blob/main/src/requests/api.py#L14
~/src/psf/requests  cloned
https://github.com/psf/requests.git
  rule  github.com/{owner}/{name} -> ~/src/{owner}/{name}
  repo  github.com/psf/requests
```

It takes a [two-line config](https://zsimic.github.io/mgit/config/) to start. More on
[cloning](https://zsimic.github.io/mgit/clone/).


## Size up a project

Before you adopt a tool or a library, see who is behind it, its pace, its license:

```console
$ mgit report health ~/src/acme/api
github.com/acme/api  fetched 2h ago
  started   2019-03
  carried   2 people wrote half, the busiest 39%
  license   MIT
  activity  310 commits in 1y by 12 people (402 the year before), last 2d ago
  stars     5,214
  bots      41 more commits, 12% of all
  issues    118 open; 36 opened in 90d, 21 of them closed
  releases  9 in 1y, last 3w ago (v4.2.0)
```

More on the [repo health report](https://zsimic.github.io/mgit/health/), on [who wrote it](https://zsimic.github.io/mgit/contributors/),
and on [what git ignores, and why](https://zsimic.github.io/mgit/ignored/).


## Commands

Most take a folder: one repo, or a folder full of them (the current one by default). `mgit g` is
`mgit groom`, and so on.

| Command    |     | Does                                                         |
|------------|-----|--------------------------------------------------------------|
| `mgit`     | `s` | status, read-only                                            |
| `fetch`    | `f` | fetch, then status                                           |
| `groom`    | `g` | fetch, delete merged branches (local and remote), pull       |
| `pull`     | `p` | fast-forward pull when nothing local is in the way, handy on a folder |
| `clone`    | `c` | clone a repo from any link to it, into its folder            |
| `info`     | `i` | where a repo is, or would be, cloned                         |
| `report health` | `r h` | repo health: the people behind it, its pace, its license |
| `report contributors` | `r c` | who wrote the commits, one row per person, bots apart |
| `report ignored` | `r i` | what git ignores and which rule says so, likely mistakes |
| `branches` | `b` | local branches, and how each stands against the default one  |
| `pending`  |     | what each checkout has pending: changes, stashes, unpushed   |
| `overview` |     | where work is pending, per folder: a recap of many checkouts |
| `main`     | `m` | check out the default branch, whatever it's called           |
| `legend`   | `l` | every symbol and color, explained                            |
| `config`   |     | the config file, and the files it includes                   |
| `tune`     |     | make git faster where it would gain (`⎈`)                    |

To work on mgit itself, see [contributing](https://github.com/zsimic/mgit/blob/main/docs/contributing.md).
