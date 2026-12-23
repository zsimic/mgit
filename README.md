# mgit

[![Version on PyPI](https://img.shields.io/pypi/v/mgit.svg)](https://pypi.org/project/mgit/)
[![Tested with GitHub Actions](https://github.com/zsimic/mgit/actions/workflows/tests.yml/badge.svg)](https://github.com/zsimic/mgit/actions)
[![Python versions tested](https://img.shields.io/pypi/pyversions/mgit.svg)](https://pypi.org/project/mgit/)

**Pick up where you left off.** Spot unpushed commits, forgotten edits and stale fetches in one
git repo or a whole folder of them, then clean up the branches you're done with.

Back on a project after a while? There's that fix you never pushed, a file you meant to commit,
and branches whose PRs got squash-merged weeks ago (`git branch -d` doesn't see those as merged,
so they never leave). `mgit` shows it all at a glance. It's not a git replacement, just the
answer without typing five git commands in every repo.

The [guide](https://zsimic.github.io/mgit/) has it all, from a first run to cloning from any link.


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
$ uvx mgit ~/projects
    api               main
    cli  Δ2 ?1     ↑1 retry-logic
   docs             † fix-typo
 legacy        11w    main
website            ↓3 main +1†
```

`website` is 3 commits behind (`↓3`), `legacy` was last fetched **11 weeks ago**, and a clean,
up-to-date repo is just its branch name. That `†` next to `fix-typo`? A branch you can retire:

```console
$ uvx mgit branches ~/projects/docs
fix-typo †      squash-merged  3d  Fix typo in quickstart
main        ↓3                 2w  Start the guide
```

`mgit` recognizes work that landed on the default branch, even after a squash or a rebase.
`uvx mgit legend` explains every symbol and color.


## Sweep up

```console
$ uvx mgit groom ~/projects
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


## Clone from any link

Someone sent a link to a file, a pull request, a code search result? Paste it as is: `mgit clone`
works out the repo, and clones it into the folder your rules give it:

```console
$ uvx mgit clone https://github.com/psf/requests/blob/main/src/requests/api.py#L14
~/src/psf/requests  cloned
https://github.com/psf/requests.git
  rule  github.com/{owner}/{name} -> ~/src/{owner}/{name}
  repo  github.com/psf/requests
```

The rules live in `~/.config/mgit/mgit.toml`, the most specific one matching wins:

```toml
[clone]
"~/src/{owner}/{name}" = "github.com/{owner}/{name}"
"~/github/{name}" = "github.com/me/{name}"
```

Your own repos go to `~/github`, everyone else's under `~/src/<owner>`. No config yet? `mgit clone`
prints one to start from. The first line is the folder, ready for a `cd`; cloning again says
`already cloned`, and `-n` shows the `git clone` it would run. `mgit info` (`i`) tells the same
without cloning, for a link, a checkout, or a short name (a checkout's folder under a rule's root,
`requests` or `psf/requests`):

```console
$ uvx mgit i requests
~/src/psf/requests
https://github.com/psf/requests.git
  rule  github.com/{owner}/{name} -> ~/src/{owner}/{name}
  repo  github.com/psf/requests
```

A program can't change its shell's folder, a shell function can: with `--print-folder`, `mgit clone`
prints only the folder (nothing when it fails, the error going to stderr), so this one clones and
goes there, or just goes there when a short name finds a checkout:

```zsh
ccd() { local folder; folder=$(mgit clone --print-folder "$@") && cd "$folder"; }
```

Folders filled by hand or by another tool? `mgit clone audit` lists what isn't where the rules
say (misplaced checkouts, outdated origins), `mgit clone repair` fixes the origin URLs. The rules
can do more, like hosts known under several names, part of a folder looked up by a command, or a
work machine's own rules in a file of their own: see the [config](https://github.com/zsimic/mgit/blob/main/docs/config.md).


## Commands

Most take a folder: one repo, or a folder full of them (the current directory by default). A
folder laid out by clone rules (`~/src/{owner}/{name}`) counts as one: its checkouts are found
along the layout, named by their path in it (`psf/requests`). `clone` and `info` take a link or a
short name instead.

| Command    |     | Does                                                         |
|------------|-----|--------------------------------------------------------------|
| `mgit`     | `s` | status, read-only                                            |
| `fetch`    | `f` | fetch, then status                                           |
| `pull`     | `p` | fast-forward pull when nothing local is in the way           |
| `groom`    | `g` | fetch, delete merged branches (local and remote), pull       |
| `branches` | `b` | local branches, and how each stands against the default one  |
| `pending`  |     | what each checkout has pending: changes, stashes, unpushed   |
| `overview` |     | where work is pending, per folder: a recap of many checkouts |
| `main`     | `m` | check out the default branch, whatever it's called           |
| `legend`   | `l` | every symbol and color, explained                            |
| `clone`    | `c` | clone a repo from any link to it, into its folder            |
| `info`     | `i` | where a repo is, or would be, cloned                         |
| `report contributors` | `r c` | who wrote the commits, one row per person, bots apart |
| `report health` | `r h` | is a project alive, and how many people carry it       |
| `report ignored` | `r i` | what git ignores and which rule says so, likely mistakes |
| `config`   |     | the config file, and the files it includes                   |
| `tune`     |     | make git faster where it would gain (`⎈`)                    |

The one-letter forms are for terminal dwellers: `mgit g` is `mgit groom`.

A `⎈` marks a big repo git could handle faster: `mgit tune` packs its refs, writes a commit-graph
and turns on the untracked cache, all things git picks up on its own. Nothing else changes: every
branch, local or remote, stays as it was.

Add `-v` for a summary of the git commands run and how long they took, `-vv` to also list each
one as it runs.


## Keeping it

Run `uv tool install mgit` to drop the `uvx`.

To work on mgit itself, see [contributing](https://github.com/zsimic/mgit/blob/main/docs/contributing.md).
