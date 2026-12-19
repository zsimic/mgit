# Plan

The direction in `docs/proposed/` is settled enough to build on: it is the current proposal, not a
record of how it was reached, and it keeps converging as the code gets written. When you spot a
simpler design, a better output, or a gap, suggest it, and update the pages to say what the
proposal now is (no history to keep).

The rewrite as a checklist: check a box when the step is merged, and [graduate](./index.md) its
docs at the same time. Numbers in parentheses point to [design choices](./decisions.md).

## Next step: start with `model.py`

New code goes in `src/mgit/model.py`, alongside today's code: `cli.py` and the current tests keep
working untouched until the commands switch over to the model, then the old code is deleted in one
go. `Git` lives in `model.py` until then, and moves to `git.py` once the old one is gone
(choice 11). Each class comes with tests driving it against throwaway repos (the
`tests/conftest.py` fixtures), the [groom](./groom.md) guarantees among the first. Order: the boxes
of the Model section below, top to bottom.

## Before switching the commands over

- [ ] Settle [speed](./speed.md) (15), pick the [output](./output.md) ideas to adopt.
- [ ] CLI tests rewritten for the new output, git calls counted from `-v`, a seam for the
      [groom](./groom.md) race test (12).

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
- [ ] Errors: `main()` prints `MgitError` and exits (4); the exception type itself came with `Git`,
      whose checked runs raise it.

## Output and commands

- [ ] Rendering with `rich` (3, 9, 16): `Style`, status line, branch list, legend, `Report`.
- [ ] Thin commands, `--color` and `-v` wired to the console (6, 7); conservative `pull` (14).
      Workspace rows built inside `Workspace.run()`'s workers, printed by the main thread
      ([speed](./speed.md)). A failed fetch always in red: full for one checkout, short on a
      workspace row (7).
- [ ] `GroomPlan`, keeping every [groom](./groom.md) guarantee.
- [ ] Adopted [output](./output.md) ideas, automatic fetch of stale checkouts if adopted (15).

## Wrap up

- [ ] Dependencies in `pyproject.toml`: `rich` in, `runez` moved to the `test` group (5); type
      checkers pass.
- [ ] Every [scratch case](./bugs.md) reproduced as a test, no `_tmp/` mention left in the docs.
- [ ] README: output samples, symbols, commands.
- [ ] Docs graduated: object model page, `design.md` replaced, `docs/proposed/` deleted.
