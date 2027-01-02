# Commands

`mgit --help` shows these same categories in your terminal. `mgit commands` adds the `report` and
`upkeep` subcommands, and the options each command accepts.

A command's help says what it takes: `CHECKOUT` for one checkout, `WORKSPACE` for a folder of checkouts,
`FOLDER` for either, and `REPO` for a link, a [short name](clone.md#short-names), or a path starting
with `./`, `../`, `~/` or `/`. `LINK|NAME` excludes paths. `mgit info` and `mgit find-or-clone`
also take a `WORD` to
[search your clones](clone.md#find-a-clone).

## Day to day

Start with `mgit` for the current checkout or `mgit ~/projects` for a [folder of repos](workspaces.md).
All but `mgit main` work either way: `mgit f ~/projects` fetches each repo. With no path, they use
the checkout you're in, or the current folder outside a checkout.

| Command | Short | What it does |
| --- | --- | --- |
| `mgit` or `mgit status` | `s` | Show [local status](status.md). `--short` (`-s`): one line, no files |
| `mgit fetch` | `f` | Fetch all remotes with pruning, then show status. Also takes `-s`. `--if-old` skips [recent fetches and clones](status.md) |
| `mgit groom` | `g` | Fetch and [clean up merged branches](groom.md) locally and on `origin`. Preview with `-n` |
| `mgit branches` | `b` | List local branches and [cleanup candidates](groom.md) |
| `mgit pending` | | List edits, stashes and unpushed commits |
| `mgit pull` | `p` | [Fast-forward](groom.md#pull-fetch-main) the current branch when safe. Show commits pulled per checkout |
| `mgit main` | `m` | [Switch to the default branch](#why-mgit-main), in one checkout |

### Why `mgit main`?

You're working on a branch, and need to go back to the default one for a moment. `git switch main`
does it, except in the repos where that branch is called `master`, or something else. With many
repos, `mgit m` saves you from looking up which name each one uses.

## Find and organize repos

| Command | Short | What it does |
| --- | --- | --- |
| `mgit clone LINK\|NAME` | `c` | [Clone](clone.md) by link or exact repo name. Use `-` for [a list of links](clone.md#clone-a-list). `--pull`: update it if it's already there |
| `mgit info [REPO\|WORD]` | `i` | Locate a repo by link, short name or path, or [search for it](clone.md#find-a-clone). Defaults to the current checkout |
| `mgit overview [WORKSPACE]` or `--all` | | [Summarize work](workspaces.md#hundreds-of-checkouts) by folder |
| `mgit find-or-clone REPO\|WORD` | | Print a repo's folder, cloned first if needed: for a [shell function](clone.md#cd-there-in-one-go) that goes there |

## Insights

| Command | Short | What it does |
| --- | --- | --- |
| `mgit report contributors [REPO]` | `r c` | Show [commit authors](contributors.md) and their shares |
| `mgit report health [REPO]` | `r h` | Show [project activity](health.md), license and releases. May fetch and query GitHub |
| `mgit report ignored [FOLDER]` | `r i` | Explain [ignore rules](ignored.md) or show hints across repos |

`contributors` and `health` are about a project: give them a link to it, once it's cloned. `ignored` is
about the files you have, in one checkout or a folder of them.

## Occasional upkeep

To look after your clones, once in a while. `audit-clones` and `fix-origin` need a [config](config.md)
with rules covering the folder. `speed-up` works on any checkout or folder of them.

| Command | Short | What it does |
| --- | --- | --- |
| `mgit upkeep audit-clones [FOLDER]` or `--all` | | [Check existing clones](audit.md) against your rules |
| `mgit upkeep fix-origin [FOLDER]` | | [Update origin URLs](audit.md#fix-origins). Preview with `-n` |
| `mgit upkeep speed-up [FOLDER]` | | Apply [Git speed-ups](status.md#speed-up-git) where status shows `⎈` |

## About mgit

| Command | Short | What it does |
| --- | --- | --- |
| `mgit config` | | Show your [config](config.md) and any errors |
| `mgit legend` | `l` | Explain status symbols and colors |
| `mgit commands` | | Recap all commands with their options, `--long` adds what each one does |
| `mgit guide` | | Tell [coding agents](#coding-agents) what to know before using mgit |

### Coding agents

`mgit guide` prints a page for coding agents, with what `--help` doesn't tell them: how to find or clone
a repo where you want it, what to do when `mgit pull` refuses, and which commands change something.

For yours to use mgit without being told each time, do one of these:

- Add a line to its instructions, such as `~/.claude/CLAUDE.md` for Claude Code: "To get the code of
    another repo, use mgit. Run `mgit guide` first."
- Copy the
    [mgit skill](https://github.com/zsimic/mgit/blob/main/src/mgit/.agents/skills/mgit/SKILL.md) to a
    folder where it looks for skills, such as `~/.claude/skills/mgit/`. It only says when to use mgit,
    and to run `mgit guide`: you won't have to update it.

## Common options

- `mgit --help` lists commands. `mgit <command> --help` explains its options.
- `overview` and `upkeep audit-clones` accept `--all`, instead of a folder: every folder your clone
    rules place checkouts in.
- All three `report` commands accept `--json`.
- `-v` summarizes Git commands and timings. `-vv` also logs each command as it starts.
- `--color` takes `auto` (default), `always` or `never`. `--no-color` means `--color never`.

mgit disables interactive Git prompts. If a command needs credentials, try Git directly first.
