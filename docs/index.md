# mgit internal docs

For maintainers. See the [README](../README.md) for a first run, the [guide](../guide/index.md)
for usage and the [changelog](../CHANGELOG.md) for release history.

## Follow a command

Start at `main()` in `src/mgit/cli.py`. `normalized_cli_args()` inserts `status` for a bare `mgit` or a
folder, and `get` for `clone <link>`. Top-level `CliCommand` subclasses are listed in `COMMANDS`, in the
order the help shows them. Groups own their subcommands. See [reports](./report.md) for an example.

`FolderTargetCommand` asks `find_target()` for one checkout or a workspace. The common path
runs `act()` before showing status. Commands with different output override `run_single()`
and, unless `single_only`, `run_multi()`. In a workspace, read the lazy model **in the worker**.
Leaving reads to the main thread serializes Git calls.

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
                git
```

- **Presentation** — `cli.py` parses and orchestrates. `render.py` owns Rich, terminal safety,
  colors and layout. See [output](./output.md).
- **Features** — [clone and info](./clone.md), [audit and repair](./audit.md),
  [ignored files](./ignored.md), [health](./health.md) (including the GitHub client in
  `forge.py`) and [contributors](./contributors.md) with [identity rules](./who-is-who.md).
- **Checkouts** — the [object model](./model.md), [Git reads](./git-reads.md),
  [pull and groom](./safety.md), [tune](./tune.md) and [parallelism](./speed.md).
- **Configuration** — [config](./config.md) sits below the model because workspace discovery
  uses the same layouts as cloning.
- **Git** — [running Git](./running-git.md) covers prompts, errors, interruption and tracing.
  `git.py` imports no other mgit module.

## Decisions

- **mgit never changes what Git does.** See [tune](./tune.md) before writing to a checkout.
- It runs plain `git` commands, with no Git library (GitPython, pygit2).
- It caches nothing Git says between runs, only answers from GitHub and
  [placeholder commands](./config.md#placeholders).
- The default branch, cleanup and clone rules look at `origin` only.
- `--json` is for what mgit works out itself, in [reports](./report.md). Status commands
  have none, as Git tells that just as well.

Start with [contributing](./contributing.md) for tests and checks. The CLI fixtures use
throwaway repos. Keep experiments that change checkouts there too.
See [TODO](./todo.md) for known gaps and [proposals](./proposed/index.md) for design drafts.
