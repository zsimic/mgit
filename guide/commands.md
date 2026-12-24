# Commands

## Day to day

Start with `mgit` for the current checkout or `mgit ~/projects` for a [folder of repos](workspaces.md).
These five commands work either way: `mgit f ~/projects` fetches each repo. With no path, they use
the checkout you're in, or the current folder outside a checkout.

| Command | Short | What it does |
| --- | --- | --- |
| `mgit` or `mgit status` | `s` | Show [local status](status.md) |
| `mgit fetch` | `f` | Fetch all remotes with pruning, then show status |
| `mgit groom` | `g` | Fetch and [clean up merged branches](groom.md) locally and on `origin` |
| `mgit branches` | `b` | List local branches and [cleanup candidates](groom.md) |
| `mgit pending` | | List edits, stashes and unpushed commits |

## One checkout only

| Command | Short | What it does |
| --- | --- | --- |
| `mgit main` | `m` | Switch to the default branch |
| `mgit report health` | `r h` | Show [project activity](health.md), license and releases. May fetch and query GitHub |
| `mgit report contributors` | `r c` | Show [commit authors](contributors.md) and their shares |

## Find and organize repos

| Command | Short | What it does |
| --- | --- | --- |
| `mgit clone <link>` | `c` | [Clone](clone.md) a repo using your rules. Also accepts a short name |
| `mgit info [link]` | `i` | Locate a repo by link, short name or path. Defaults to the current checkout |
| `mgit overview [folder]` | | [Summarize work](workspaces.md#hundreds-of-checkouts) by folder |
| `mgit legend` | `l` | Explain status symbols and colors |

## Occasionally useful

`pull`, `tune` and `report ignored` take the same paths as the day-to-day commands.

| Command | Short | What it does |
| --- | --- | --- |
| `mgit pull [folder]` | `p` | [Fast-forward](groom.md#pull-fetch-main) the current branch when safe. Show commits pulled per checkout |
| `mgit config` | | Show your [config](config.md) and any errors |
| `mgit tune [folder]` | | Apply [Git speed-ups](status.md#speed-up-git) where status shows `⎈` |
| `mgit report ignored` | `r i` | Explain [ignore rules](ignored.md) or show hints across repos |
| `mgit clone audit [folder]` | | [Check existing clones](audit.md) against your rules |
| `mgit clone repair <folder>` | | [Update origin URLs](audit.md#repair). Preview with `-n` |

## Common options

- `mgit --help` lists commands. `mgit <command> --help` shows options.
- All three `report` commands accept `--json`.
- `-v` summarizes Git commands and timings. `-vv` also logs each command as it starts.
- `--color` takes `auto` (default), `always` or `never`. `--no-color` means `--color never`.

mgit disables interactive Git prompts. If a command needs credentials, try Git directly first.
