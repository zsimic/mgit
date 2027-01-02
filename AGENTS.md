# mgit — repo context

mgit is a small Python CLI showing the state of one git checkout, or of every checkout in a
workspace folder, and cleaning up merged branches.

## Docs — read before diving into the code

- **[`docs/`](./docs/index.md)** — how the repo works inside. Users read [`README.md`](./README.md)
  and the [`guide/`](./guide/index.md): update the guide too when changing what users see (a
  command, an option, the output, the config file), `tox -e guide` checks it builds.
- **[`src/mgit/guide.md`](./src/mgit/guide.md)** — what `mgit guide` tells the coding agents that use
  mgit, from any repo. Update it when changing what a command does to a checkout, or when it refuses to.
  Keep it to about a screen.

## Working notes

- The repo is intentionally small: keep changes scoped, and add no new dependency without asking.
- Run tests with `.venv/bin/pytest`, or through tox (`tox.ini` is the hub, CI just calls its
  environments). Prefer exercising the CLI in tests over unit-testing internals.
- Before silencing a type checker, or writing `Any`, read
  [`docs/contributing.md`](./docs/contributing.md#let-type-checkers-nudge-the-design): its errors are
  nudges towards a better design.
- Tests are for behavior, and must stay fast: good coverage from few of them, not one per detail. None
  for presentation (colors, spinners, layout) nor for what a library does (`rich`): fixed if it ever
  breaks.
- `fetch`, `pull`, `main`, `clone --pull`, `groom`, `upkeep fix-origin`, `upkeep speed-up` and
  `report health` (it fetches) change the checkout they run in (`groom` deletes branches, local and
  remote): don't point them at real checkouts while experimenting, the tests use temp repos.
- Before adding anything that writes to a checkout, read [`docs/tune.md`](./docs/tune.md): mgit
  never changes what git does.
- Before working on `mgit clone`, `mgit info` or the config file, read
  [`docs/clone.md`](./docs/clone.md) and [`docs/config.md`](./docs/config.md): what a link resolves to,
  and the guarantees a clone keeps.
- Before changing who counts as one person or as a bot in `mgit report`, read
  [`docs/who-is-who.md`](./docs/who-is-who.md): one wrong link merges two people, try it on real
  histories.
- Before changing what `mgit report health` asks GitHub, or adding any HTTP request, read
  [`docs/health.md`](./docs/health.md): the token goes to its host only.
- Before changing which files `mgit report ignored` hints at, read
  [`docs/ignored.md`](./docs/ignored.md): try it on many real repos, it has to stay quiet.
- Before changing `pull` or `groom`, read [`docs/safety.md`](./docs/safety.md): the guarantees
  they keep, pinned by the tests.
