# Plan

The direction in `docs/proposed/` is settled enough to build on: it is the current proposal, not a
record of how it was reached, and it keeps converging as the code gets written. When you spot a
simpler design, a better output, or a gap, suggest it, and update the pages to say what the
proposal now is (no history to keep).

The rewrite as a checklist: check a box when the step is merged, and [graduate](./index.md) its
docs at the same time. Numbers in parentheses point to [design choices](./decisions.md).

## Where things stand

Everything below marked "Done" is implemented on the `reviewed-design` branch, with tests: the
commands run on the model, the old code is gone. Boxes get checked once merged. The output was
fine-tuned on real checkouts since: `†` for groomable branches, columns on workspace rows, a richer
`mgit b`, single-unit ages (see [output](./output.md)).

Next: the wrap up below (scratch cases checked against the tests, README, docs graduated). [design.md](../design.md) and [today](./today.md)
still describe the deleted code, and the README shows the old output. [Speed](./speed.md) comes
after, measured on the new code.

## Model

- [ ] `Git`, `GitRun`, `MgitError` in `git.py`: git never prompts, `GitPrompted` stops everything,
      Ctrl-C passed on to git (6, 18). Done.
- [ ] `Refs`, `Ref`, `Head`, `Branch`, `Upstream` (8, 10): one `for-each-ref`, upstream resolved
      through `%(upstream)` ([bug 4](./bugs.md) fixed). `BranchActivity` for `mgit b`. Done.
- [ ] `Cleanup`, `BranchCleanup`: verdict per ref, cached, `--merged` once per snapshot, squash and
      rebase merges recognized even when the base changed the same lines since (`git cherry`). Done.
- [ ] `Worktree`, `FileChange`: paths with spaces intact ([bug 1](./bugs.md)), gone upstream known
      ([bug 3](./bugs.md)). Done.
- [ ] `Freshness`, `Snapshot`, `Checkout`: one invalidation rule (13). Done.
- [ ] `Workspace`: linked worktrees and submodules recognized ([bug 2](./bugs.md)), checkouts run
      in parallel ([speed](./speed.md), 15). Done.

## Output and commands

- [ ] Rendering with `rich` (3, 9, 16): `Style`, status line, workspace table, branch list, legend.
      Done: `render.py`.
- [ ] Thin commands, `--color` and `-v` wired to the console (6, 7); conservative `pull` (14); CLI
      tests counting git calls from `-v` (12). Done: `cli.py`, `tests/test_cli.py`.
- [ ] `GroomPlan`, keeping every [groom](./groom.md) guarantee, the race test included. Done.
- [ ] Pick the [output](./output.md) ideas to adopt, and adopt them. Mostly done: two ideas left.
- [ ] Settle [speed](./speed.md) (15): measure, then decide on an automatic fetch of stale
      checkouts.

## Wrap up

- [ ] Dependencies in `pyproject.toml`: `runez` moved to the `test` group (5), `rich` in; type
      checkers pass. Done.
- [ ] Every [scratch case](./bugs.md) reproduced as a test, no `_tmp/` mention left in the docs.
- [ ] README: output samples, symbols, commands.
- [ ] Docs graduated: object model page, `design.md` replaced, `docs/proposed/` deleted.
