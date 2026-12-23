# Commands

Most commands take a folder: one checkout, or a [folder of them](workspaces.md) (the current one
by default). `clone` and `info` take a link or a short name instead. `mgit <command> --help` has
each one's options.

| Command               |     | Does                                                         |
|-----------------------|-----|--------------------------------------------------------------|
| `mgit`                | `s` | [status](status.md), read-only                               |
| `mgit fetch`          | `f` | fetch, then status                                           |
| `mgit pull`           | `p` | fast-forward pull, when nothing local is in the way          |
| `mgit groom`          | `g` | fetch, delete merged branches (local and remote), pull: [sweep up](groom.md) |
| `mgit branches`       | `b` | local branches, how each stands against the default one      |
| `mgit pending`        |     | what each checkout has pending: changes, stashes, unpushed   |
| `mgit overview`       |     | [where work is pending](workspaces.md#hundreds-of-checkouts), per folder |
| `mgit main`           | `m` | check out the default branch, whatever it's called           |
| `mgit legend`         | `l` | every symbol and color, explained                            |
| `mgit clone <link>`   | `c` | [clone a repo](clone.md) from any link, into its folder      |
| `mgit info [link]`    | `i` | where a repo is, or would be, cloned                         |
| `mgit report contributors` | `r c` | [who wrote it](contributors.md): one row per person, bots apart |
| `mgit report health`  | `r h` | [is a project alive](health.md), and how many people carry it |
| `mgit report ignored` | `r i` | [what git ignores, and why](ignored.md), with what looks like a mistake |
| `mgit config`         |     | [your config](config.md): its files, what's in them, what's wrong |
| `mgit clone audit`    |     | [how far folders are](audit.md) from what the rules say      |
| `mgit clone repair`   |     | set `origin` to the canonical URLs                           |
| `mgit tune`           |     | make git faster where it would gain (`⎈`)                    |

`mgit <folder>` is `mgit status <folder>`.

## Options for all

| Option              | Does                                                            |
|---------------------|-----------------------------------------------------------------|
| `-v`                | summarize the git commands run and their time, at the end       |
| `-vv`               | list each git command too, as it runs                           |
| `--color`, `--no-color` | `auto` (the default), `always`, `never`                     |

## Safe by design

- Plain `mgit`, `branches`, `pending`, `overview`, `legend`, `info`, `config`, `report` and `clone audit` only
  read: they change nothing in your checkouts. The one exception, `report health` fetches when your last fetch is old.
- git never prompts: a command that would need a password fails instead of waiting.
- Nothing changes what git does: `tune` only adds speed-ups git uses on its own, `repair` only
  rewrites `origin` URLs to the same repo.
