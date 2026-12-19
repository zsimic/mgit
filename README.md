# mgit

A small companion for tidy git checkouts.

[![Version on pypi](https://img.shields.io/pypi/v/mgit.svg)](https://pypi.org/project/mgit/)
[![Tested with Github Actions](https://github.com/zsimic/mgit/workflows/Tests/badge.svg)](https://github.com/zsimic/mgit/actions)
[![Python versions tested](https://img.shields.io/pypi/pyversions/mgit.svg)](https://pypi.org/project/mgit/)

`mgit` answers "what did I leave here?" for one checkout, or every checkout in a folder, one
short line each: pending changes, commits not pushed or not pulled, how old the last fetch is,
and which branches are done. `mgit groom` then cleans those up, squash-merged and rebased ones
included, which `git branch -d` doesn't recognize as merged.

Handy when:

- you come back to a project, or to `~/dev`, after a while
- your PRs get squash-merged, and local branches pile up
- many checkouts or worktrees, yours or coding agents', leave branches behind

Plain `mgit` only reads: it never fetches or changes anything. It's not a git replacement, just
the answer without typing five git commands.

```
uv tool install mgit
```


## At a glance

```
$ mgit
retry-logic  Δ2 ?1
 Δ README.md
 Δ retry.py
 ? notes.txt

$ mgit ~/dev
    api               main
    cli  Δ2 ?1        retry-logic
   docs             † fix-typo
 legacy        11w    main
website            ↓3 main +1†
```

- `Δ2 ?1`: 2 modified files, 1 untracked; each file below in green when staged, red when not
- `↑1 ↓3`: commits ahead of, behind the upstream
- `11w`: time since the last fetch, orange past 12 hours, red past 4 weeks
- `†`: the branch's work landed on the default branch, `mgit groom` will delete it

`mgit legend` explains every symbol and color.


## Tidy up

```
$ mgit groom ~/dev
    api        main         pulled ↓-
    cli  Δ2 ?1 retry-logic  nothing to groom
   docs        main         switched to main ↓3; deleted fix-typo †↥
 legacy        main         pulled ↓-
website        main         pulled ↓1; deleted old-banner †
```

`groom` fetches, then deletes each branch whose work landed on the default branch, locally and on
`origin` (`↥`), pulling the default branch on the way (`↓-`: nothing new). It stays careful: a
branch with anything not on the default branch stays, so does one someone pushed to since the fetch,
pulls are fast-forward only and skipped when anything local is in the way, and git never prompts.


## Commands

- `mgit [FOLDER]`: status, of the checkout you're in by default
- `fetch`, `pull`, `groom`, then status
- `branches`, and how each stands against the default branch
- `main`: check out the default branch
- `legend`, and `-v` to show each git command run

For those who live in a terminal, each command has a one-letter form: `mgit g` for `mgit groom`.

To work on mgit itself, see [contributing](https://github.com/zsimic/mgit/blob/main/docs/contributing.md).
