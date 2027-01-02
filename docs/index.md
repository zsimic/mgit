# mgit internal docs

For maintainers. See the [README](../README.md) for a first run, the [guide](../guide/index.md)
for usage and the [changelog](../guide/changelog.md) for release history.

## Follow a command

Start at `main()` in `src/mgit/cli.py`. `EarlyArguments` inserts `status` for a bare `mgit` or a folder,
and refuses a word that's neither a command nor a folder. Top-level `CliCommand` subclasses are listed
in `COMMAND_CATEGORIES`, by what one uses them for, the most used first. `mgit commands` and
`mgit --help` show these categories, and the [guide](../guide/commands.md) has the same ones. What a
command accepts (one checkout only, say) isn't a category: its arguments tell. Groups own their
subcommands. See [reports](./report.md) for an example.

`FolderTargetCommand` asks `find_target()` for one checkout or a workspace. The common path runs `act()`
before showing status. Commands with different output override `run_single()` and, unless `single_only`,
`run_multi()`. `RepoReportCommand` is for a [report about a project](./report.md#adding-a-report). In a
workspace, read the lazy model **in the worker**. Leaving reads to the main thread serializes Git calls.

## Where changes belong

The main dependencies run down the diagram. Imports may skip layers. Keep the
single-checkout path cheap and put each decision on the object holding its evidence.

```text
                cli
                 │
               render
       ┌─────────┼─────────┐
     health   ignored    clone
   ┌───┴──┐      │         │
people  forge    │         │
   └──────┴────model───────┘
                 │
               config
                 │
             repo_arg
                 │
                git
```

- **Presentation** — `cli.py` parses and orchestrates. `render.py` owns Rich, terminal safety,
  colors and layout. See [output](./output.md).
- **Features** — [clone and info](./clone.md), [clone a list](./clone-many.md),
  [audit and origin fixes](./audit.md),
  [ignored files](./ignored.md), [health](./health.md) (including the GitHub client in
  `forge.py`) and [contributors](./contributors.md) with [identity rules](./who-is-who.md).
- **Checkouts** — the [object model](./model.md), [Git reads](./git-reads.md),
  [pull and groom](./safety.md), [Git speed-ups](./tune.md) and [parallelism](./speed.md).
- **Configuration** — [config](./config.md) sits below the model because workspace discovery
  uses the same layouts as cloning. `repo_arg.py` only reads
  [what's given for a `REPO`](./clone.md#what-a-repo-can-be).
- **Git** — [running Git](./running-git.md) covers prompts, errors, interruption and tracing.
  `git.py` imports no other mgit module.

## Decisions

- **mgit never changes what Git does.** See [speeding up Git](./tune.md) before writing to a checkout.
- It runs plain `git` commands, with no Git library (GitPython, pygit2).
- It caches nothing Git says between runs, only answers from GitHub.
- **A command wins over a folder with the same name**, so a new command can have any name. `mgit status`
  is the command, even next to a folder named `status`: `mgit s status` is for that one. Leaving out
  `status` is a shortcut for plain `mgit`, and for paths such as `mgit ~/github`.
- **Only commands about a project take a link**. These are `clone`, `find-or-clone`, `info`,
  `report health` and `report contributors`. The others are about what's local, and take a folder:
  `mgit status <link>` would read as the state of the project, and `mgit groom <link>` as a cleanup of
  it on its host.
- **`clone` takes a link or an exact repo name** (`LINK|NAME`). Other project commands accept a
  checkout path too (`REPO`). Only `info` and `find-or-clone` search by folder or partial name.
  See [names](./clone.md#names).
- **Only `clone` and `find-or-clone` clone.** Any other command given a repo that isn't cloned says so.
- The default branch, cleanup and clone rules look at `origin` only.
- **What coding agents need beyond `--help` is in the package**, `mgit guide` prints it: it's always
  about the version that runs. The skill in `src/mgit/.agents/skills/` has no text of its own, since
  people copy it, and a copy isn't updated with mgit.
- `--json` is for what mgit works out itself, in [reports](./report.md). Status commands
  have none, as Git tells that just as well.

Start with [contributing](./contributing.md) for tests and checks. The CLI fixtures use
throwaway repos. Keep experiments that change checkouts there too.
See [TODO](./todo.md) for known gaps.
