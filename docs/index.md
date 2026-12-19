# mgit internal docs

The *inside view* of the mgit repo, for people (and coding agents) working **on** it. Users want
the [README](../README.rst), which also says what each command does.

mgit is an argparse CLI with `rich` as its only runtime dependency. All of it lives in
`src/mgit/`, in layers, each importing only from the ones before it:

- `git.py` — `Git` runs git (never letting it prompt), `GitRun` is the outcome of one run,
  `MgitError` stops a command.
- `model.py` — what mgit knows about a checkout: `Checkout`, its `Snapshot` (refs, worktree,
  freshness, read lazily), cleanup verdicts, `Workspace`, `GroomPlan`. The object model and its
  git reads are described in [proposed/model.md](./proposed/model.md) and
  [proposed/git-reads.md](./proposed/git-reads.md) until they graduate.
- `render.py` — turns the model into `rich` output: `Style` holds every color and symbol.
- `cli.py` — the commands. Each one is a `CliCommand` subclass registered with `@cli_command`: its
  name comes from the class name, `short_name` is its alias, the docstring's first line its help.
  Start reading at `main()`: `normalized_cli_args()` is why a bare `mgit`, or `mgit <folder>`,
  means `status`; `find_target()` picks one checkout or a workspace folder.

Tests drive the CLI end to end against throwaway git repos created by the fixtures in
`tests/conftest.py`.

`tox.ini` is the hub: every check is a tox environment, and the GitHub workflows only call them.

## Pages

- [Contributing](./contributing.md) — local setup, running tests and checks.
- [Design notes](./design.md) — **stale**: the code before the rewrite, replaced by
  [proposed/git-reads.md](./proposed/git-reads.md) once it graduates.
- [Proposed redesign](./proposed/index.md) — the rewrite, implemented on this branch: object model,
  output, design choices, and the [plan](./proposed/plan.md) for what's left.
- [Type checker findings](./typecheck-findings.md) — what introducing multiple type checkers found
  and fixed, in the code before the rewrite (its names are gone, the lessons hold).
