# Proposed: a rewrite around a simple object model

Working notes for rewriting `src/mgit/` around a small model of classes, to iterate on across
sessions. **Implemented**: the pages describe the code as it is, except [today](./today.md) (the
code before the rewrite), [speed](./speed.md) (measured on the old code, still open) and the ideas
not adopted yet in [output](./output.md). What's left is in the [plan](./plan.md).

## Goals

- The main use case is one checkout: its output and speed come first. An overview of a workspace
  (`mgit ~/dev/nfpy`) is the rarer case, it must work well without driving the design.
- One owner per concept: a class holds what was parsed from git and answers questions about it.
  Callers ask it, they don't reach into its fields.
- The model knows nothing about colors or icons: rendering is a layer of its own, built on `rich`.
- `runez` leaves the runtime (tests keep it): `rich` for output, plain Python elsewhere.
- One snapshot of the checkout at a time, dropped whole by any change made to the checkout.
- git never prompts: a run that would ask for anything fails at once, reported like any failure.
- CLI commands parse arguments, ask the model, print. `groom`'s checks live in a plan object.
- [`groom` keeps its guarantees](./groom.md). The other commands and the output are open to
  improvement: see [output](./output.md).

Not in scope: a git library (GitPython, pygit2, ...), caching between runs.

## Graduating

Once a piece is implemented, its page leaves `proposed/`: rewrite it to describe the code as it
then is (per the repo docs conventions: where to look, what is surprising), move it to `docs/`,
link it from [index](../index.md), and delete what it replaces (for instance
[design.md](../design.md)). Check its box in the [plan](./plan.md). This folder is gone when the
plan is done.

## Pages

- [Today](./today.md) — how status is obtained now, and what makes the code hard to work on.
- [Model](./model.md) — the proposed classes, what each one owns, how they collaborate.
- [Git reads](./git-reads.md) — which git command feeds which class, laziness, invalidation.
- [Groom](./groom.md) — the guarantees the rewrite keeps.
- [Output](./output.md) — what `rich` makes possible, ideas to pick from.
- [Symbols](./symbols.md) — the neutral symbols that replaced the emoji.
- [Speed](./speed.md) — measurements, and how plain `mgit` could show current information.
- [Design choices](./decisions.md) — the current answer to each design question.
- [Bugs](./bugs.md) — misbehavior found in today's code, and the scratch cases to turn into tests.
- [Plan](./plan.md) — the rewrite as a checklist.
