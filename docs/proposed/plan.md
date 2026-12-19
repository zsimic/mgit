# Plan

The direction in `docs/proposed/` is settled enough to build on: it is the current proposal, not a
record of how it was reached, and it keeps converging as the code gets written. When you spot a
simpler design, a better output, or a gap, suggest it, and update the pages to say what the
proposal now is (no history to keep).

The rewrite as a checklist: check a box when the step is merged, and [graduate](./index.md) its
docs at the same time. Numbers in parentheses point to [design choices](./decisions.md).

## Next step: docs and README

The commands run on the model now, the old code is gone: `src/mgit/git.py` (`Git`, the bottom
layer), `model.py`, `render.py`, `cli.py`. Boxes get checked once merged.

[design.md](../design.md) and [today](./today.md) still describe the deleted code, and the README
shows the old output: next is the wrap up below (README, docs graduated), with the
[output](./output.md) ideas picked along the way. [Speed](./speed.md) comes after, measured on the
new code.

## Before switching the commands over

- [ ] CLI tests rewritten for the new output, git calls counted from `-v`, a seam for the
      [groom](./groom.md) race test (12). Done: `tests/test_cli.py`, `tests/test_groom.py`.

## Model

- [ ] `Git`: runs commands, error summary, debug log of each run (6). In progress: `Git`, `GitRun`
      (outcome of one run: output, short `error`, full `detail`) and `MgitError` are in `model.py`,
      tested in `tests/test_model.py`. git never prompts, `GitPrompted` stops everything, Ctrl-C
      passed on to git (18).
- [ ] `Refs`, `Ref`, `Head`, `Branch`, `Upstream` (8, 10): one `for-each-ref`, upstream resolved
      through `%(upstream)`. In progress: in `model.py`, tested in `tests/test_model.py`
      ([bug 4](./bugs.md) fixed).
- [ ] `Cleanup`, `BranchCleanup`: verdict per ref, cached, `--merged` once per snapshot. In progress:
      in `model.py`, tested in `tests/test_model.py`.
- [ ] `Worktree`, `FileChange`: typed entries, paths with spaces intact ([bug 1](./bugs.md)), gone
      upstream known ([bug 3](./bugs.md)). In progress: in `model.py`, tested in
      `tests/test_model.py`.
- [ ] `Freshness`, `Snapshot`, `Checkout`: one invalidation rule (13). In progress: in `model.py`,
      tested in `tests/test_model.py`.
- [ ] `Workspace`: linked worktrees and submodules recognized ([bug 2](./bugs.md)), checkouts run
      in parallel ([speed](./speed.md), 15). In progress: in `model.py`, tested in
      `tests/test_model.py`.

## Output and commands

- [ ] Rendering with `rich` (3, 9, 16): `Style`, status line, branch list, legend, `Report`.
      Done: `render.py` (tested in `tests/test_render.py`), `Report` and `Problem` in `model.py`.
- [ ] Thin commands, `--color` and `-v` wired to the console (6, 7); conservative `pull` (14).
      Workspace rows built inside `Workspace.run()`'s workers, printed by the main thread
      ([speed](./speed.md)). A failed fetch always in red: full for one checkout, short on a
      workspace row (7). `main()` prints `MgitError` in red and exits (4). Done: `cli.py`, the
      old code deleted, `Git` moved to `git.py`.
- [ ] `GroomPlan`, keeping every [groom](./groom.md) guarantee. Done, in `model.py`.
- [ ] Pick the [output](./output.md) ideas to adopt, and adopt them.
- [ ] Settle [speed](./speed.md) (15): measure, then decide on an automatic fetch of stale
      checkouts.

## Wrap up

- [ ] Dependencies in `pyproject.toml`: `runez` moved to the `test` group (5), `rich` in; type
      checkers pass. Done.
- [ ] Every [scratch case](./bugs.md) reproduced as a test, no `_tmp/` mention left in the docs.
- [ ] README: output samples, symbols, commands.
- [ ] Docs graduated: object model page, `design.md` replaced, `docs/proposed/` deleted.
