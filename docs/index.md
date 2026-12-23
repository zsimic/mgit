# mgit internal docs

The *inside view* of the mgit repo, for people (and coding agents) working **on** it. Users want the
[README](../README.md), which also says what each command does, and the user [guide](../guide/index.md)
(`guide/`, published to <https://zsimic.github.io/mgit/>, see `zensical.toml`).

mgit is an argparse CLI with `rich` as its only runtime dependency. All of it lives in `src/mgit/`,
in layers, each importing only from the ones below it (a group of classes gets its own module when
it forms a layer, not to cap a file's length):

```text
              cli                 parses arguments, asks the layers below, prints
               │
            render                the only one that knows about colors and symbols
     ┌─────────┼─────────┐
  health    ignored    clone      one per feature
  ┌──┴───┐     │         │
people  forge  │         │
  └──────┴── model ──────┘        a checkout, a workspace
               │
             config               the config file: hosts, clone rules, placeholders, bots
               │
              git                 imports no other mgit module
```

A line means "builds on what's below", any layer further down is fair game too. An import going up is a
sign that something lives in the wrong layer: move it down, rather than hide the import in a function.
From the bottom:

- `git.py` — `Git` runs git, never letting it prompt, see [running git](./running-git.md).
- `config.py` — `MgitConfig`, what the config file says, and `Repo`, one name per repo whatever its URL,
  see [config](./config.md). Below the model, which finds a workspace's checkouts along the clone rules'
  folders.
- `model.py` — what mgit knows about a checkout, see the [object model](./model.md) and the
  [git reads](./git-reads.md) feeding it.
- `clone.py` — `Cloner`: from a pasted link (or a short name) to the folder its repo goes in, per the
  config, see [clone](./clone.md), and how far a folder of checkouts is from that, see
  [audit](./audit.md).
- `people.py` — who wrote the commits of a checkout, see [contributors](./contributors.md) and
  [who is who](./who-is-who.md).
- `forge.py` — `Forge`, GitHub's API: mgit's one HTTP client, and the one place with a secret, see
  [health](./health.md#the-token-goes-to-its-host-only).
- `health.py` — a repo's health: people behind it, pace, license, see [health](./health.md).
- `ignored.py` — what git ignores, and why, see [ignored](./ignored.md).
- `render.py` — turns the model into `rich` output, see [output](./output.md).
- `cli.py` — the commands. Each one is a `CliCommand` subclass registered with `@cli_command`: its
  name comes from the class name, `short_name` is its alias, the docstring's first line its help.
  Start reading at `main()`: `normalized_cli_args()` is why a bare `mgit`, or `mgit <folder>`,
  means `status`; `find_target()` picks one checkout or a workspace: the checkouts directly in a
  folder, else along the clone rules' folders under it. A command parses arguments, asks the
  model, prints. Most are a `FolderTargetCommand` overriding `act()`: what to
  do to a checkout before its status is shown, run in the worker threads on a workspace. A
  `CommandGroup` (`clone`, `report`) has subcommands instead, and maybe a default one.

## What drives the design

- **One checkout first**: its output and speed come first. A workspace overview
  (`mgit ~/projects`) is rarer: it runs the same model in parallel, never at the expense of the
  single checkout.
- **One owner per concept**: a class holds what was parsed from git and answers questions about
  it; callers ask it rather than reach into its fields.
- **The model knows nothing about colors or symbols**: they all live in `render.Style`.
- **One snapshot of a checkout at a time**, dropped whole by any change made to the checkout.
- **git never prompts**: a run that would ask for anything fails at once.
- **mgit never changes what git does**: `tune` adds only speed-ups git uses on its own, see
  [tune](./tune.md).
- **`--json` where mgit adds something other tools can use**: what it worked out beyond git's own
  answers (who is who and who is a bot, a repo's health, what's ignored by mistake, in `mgit report`).
  Not for what's mgit's own view, or what git tells just as well (`status`, `fetch`, where checkouts
  go). See [how it's done](./contributors.md#--json).

Not in scope: a git library (GitPython, pygit2, ...), caching what git says between runs (only what's
asked to GitHub, or to a placeholder's command, is), remotes other than `origin`.

Tests drive the CLI end to end (the `cli` fixture) against throwaway git repos (the `git` one), see
`tests/conftest.py`, counting git calls from the `-vv` output. Model tests (`tests/test_model.py`)
cover answers the CLI output is too coarse for. `tox.ini` is the hub: every check is a tox
environment, and the GitHub workflows only call them.

## Pages

- [Contributing](./contributing.md) — local setup, running tests and checks.
- [Object model](./model.md) — the classes, what each one owns, how they collaborate.
- [Git reads](./git-reads.md) — which git command feeds which class, laziness, invalidation.
- [Running git](./running-git.md) — no prompts ever, Ctrl-C, error summaries, `-v`.
- [Pull and groom](./safety.md) — the guarantees of the commands that change a checkout.
- [Output](./output.md) — what the renderer draws, and why it looks that way.
- [Speed](./speed.md) — checkouts in parallel, few and cheap git calls.
- [Tune](./tune.md) — what `mgit tune` may change in a checkout (nothing of what git does), and why.
- [Clone](./clone.md) — `mgit clone <link>`: from any pasted link to a checkout in the right
  folder, and `mgit info`: where a repo goes.
- [Audit and repair](./audit.md) — `mgit clone audit` and `repair`: how far a folder of checkouts is
  from what the rules would clone, and fixing `origin` URLs.
- [Config](./config.md) — the config file, and the clone rules in it.
- [Report](./report.md) — the `mgit report` group: what belongs in it, how to add one.
- [Contributors](./contributors.md) — `mgit report contributors`: reading the log, shares, `--lines`,
  `--json`.
- [Health](./health.md) — `mgit report health`: its rows, fetching first, GitHub's API and its token.
- [Ignored](./ignored.md) — `mgit report ignored`: reading the rules, which files are worth a hint.
- [Who is who](./who-is-who.md) — which authors are one person, which are bots, and how to change these
  rules.
- [Proposed](./proposed/index.md) — designs for what isn't written yet.
