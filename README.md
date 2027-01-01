# mgit

[![Version on PyPI](https://img.shields.io/pypi/v/mgit.svg)](https://pypi.org/project/mgit/)
[![Tested with GitHub Actions](https://github.com/zsimic/mgit/actions/workflows/tests.yml/badge.svg)](https://github.com/zsimic/mgit/actions)
[![Python versions tested](https://img.shields.io/pypi/pyversions/mgit.svg)](https://pypi.org/project/mgit/)

**Pick up where you left off.** mgit is a command-line tool that shows uncommitted files,
unpushed commits and merged branches in one Git checkout or a whole folder of them.

## Try it

With Git and [uv](https://docs.astral.sh/uv/) installed, run `uvx mgit` inside a repo.
No configuration needed.

```console
$ uvx mgit
retry-logic ↑1  Δ2 ?1
 Δ README.md
 Δ retry.py
 ? notes.txt
```

You're on `retry-logic`, one commit ahead of the branch it tracks (`↑1`), with two modified files (`Δ2`)
and one untracked file (`?1`). Plain `mgit` reads local Git data. It leaves your branches and
working files alone.

To keep the `mgit` command, run `uv tool install mgit`. uv can get the required Python 3.13+
for you.

## Check a folder of repos

mgit finds checkouts directly inside the folder. For deeper layouts, it also follows
[your clone rules](https://zsimic.github.io/mgit/workspaces/).

```console
$ mgit ~/projects
    api               main
    cli  Δ2 ?1     ↑1 retry-logic
   docs             † fix-typo
 legacy        11w    main
website            ↓3 main +1†
```

- `cli` has the work from the first example.
- `docs` is on a branch marked for cleanup (`†`).
- `legacy` last tried to fetch 11 weeks ago.
- `website` is three commits behind (`↓3`) and has one other branch marked for cleanup (`+1†`).

Run `mgit legend` to [decode the symbols](https://zsimic.github.io/mgit/status/).
`mgit fetch ~/projects` refreshes the remote information before showing
[the folder](https://zsimic.github.io/mgit/workspaces/) again.

## Clean up merged branches

Preview with `mgit groom -n` first: it fetches, then shows which branches would go. A `†` means Git
history suggests the work landed on the default branch. mgit can recognize squash merges and rebases
too.

**`mgit groom` cleans up merged branches without prompting, locally and on `origin`.** It deletes a
branch only when it finds all of its work on the default branch. It fetches first, so the list can
change. Read [how cleanup works](https://zsimic.github.io/mgit/groom/) before running it.

## More to try

| To… | Run |
| --- | --- |
| Find edits, stashes and unpushed commits | `mgit pending ~/projects` |
| [Clone from a file or pull request link](https://zsimic.github.io/mgit/clone/) | `mgit clone <link>` after [setting a rule](https://zsimic.github.io/mgit/config/) |
| [Check activity, license and releases](https://zsimic.github.io/mgit/health/) | `mgit report health` (may fetch and query GitHub) |
| [See who wrote the commits](https://zsimic.github.io/mgit/contributors/) | `mgit report contributors` |
| [Find which rule hides a file](https://zsimic.github.io/mgit/ignored/) | `mgit report ignored` |
| [Have a coding agent use it](https://zsimic.github.io/mgit/commands/#coding-agents) | `mgit guide` |

[Get started](https://zsimic.github.io/mgit/start/) ·
[All commands and shortcuts](https://zsimic.github.io/mgit/commands/) ·
[Contributing](https://github.com/zsimic/mgit/blob/main/docs/contributing.md)
