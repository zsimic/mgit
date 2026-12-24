# `mgit maintain`

**Proposal.** The commands one runs once in a while move to a group of their own, and `clone` becomes a
plain command. **The group's name isn't settled**, `maintain` stands for it below.

| Today | Would be |
| --- | --- |
| `mgit clone [get] REPO` | `mgit clone REPO` |
| `mgit clone audit [FOLDER]` or `--all` | `mgit maintain audit [FOLDER]` or `--all` |
| `mgit clone repair [FOLDER]` | `mgit maintain fix-origin [FOLDER]` |
| `mgit tune [FOLDER]` | `mgit maintain tune [FOLDER]` |

- `clone` has two jobs today: getting a repo, and looking after those already there.
- `mgit commands` shows it: `c audit` and `c repair` are the widest of its first column. Without them,
  short names are 1 letter, or 2 in `report` (`r c`).
- `clone` is the only group with a default subcommand. That mechanism could go.

## Decided

- **No short names**, for the group nor for what's in it: rarely typed, and two of them write to the git
  config.
- **`repair` becomes `fix-origin`**: `repair` only made sense under `clone`, the new name says what it
  changes.
- **`groom` stays at the top level**: it's upkeep too, but a daily one.

## Open: the name

It has to cover checking (`audit`) and changing (`fix-origin`, `tune`), whether clone rules are involved
or not (`tune` doesn't use them).

- `maintain`: says it best so far. A bit long, and `git maintenance` is something else.
- `upkeep`: shorter, same meaning, no git command close to it.
- `rules`: only fits `audit` and `fix-origin`.
- `doctor`: known from other tools, where it's one command that checks everything, not a group.

## Open: the old names

Few people use mgit, so they could go with no transition. The errors would then be puzzling:
`mgit clone audit` would look for a repo called `audit`, and `mgit tune` for a folder called `tune`.

## What it touches

- `src/mgit/cli.py`: `default_subcommand` and what `CommandGroup.normalized_args()` does with it go
  away, `CloneCommand` is what `GetCommand` is now. `mgit commands` no longer has a `clone [get]` to
  show.
- Options before the link (`mgit clone -n <link>`) keep working: argparse takes them, once `clone` has
  its own parser.
- What users are told to run: the `⎈` legend and hint, `mgit clone audit --list` at the end of a repair.
- The guide ([commands](../../guide/commands.md), [audit](../../guide/audit.md),
  [status](../../guide/status.md)), and [audit](../audit.md), [tune](../tune.md) and
  [index](../index.md) here.
- [`mgit clone -`](./clone-many.md): its gotcha about `normalized_args()` changes, as there's no `get`
  to insert.
