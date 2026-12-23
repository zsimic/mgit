# mgit — repo context

mgit is a small Python CLI showing the state of one git checkout, or of every checkout in a
workspace folder, and cleaning up merged branches.

## Docs — read before diving into the code

- **[`docs/`](./docs/index.md)** — how the repo works inside. Users read [`README.md`](./README.md)
  and the [`guide/`](./guide/index.md): update the guide too when changing what users see (a
  command, an option, the output, the config file), `tox -e guide` checks it builds.

## Working notes

- The repo is intentionally small: keep changes scoped, and add no new dependency without asking.
- Run tests with `.venv/bin/pytest`, or through tox (`tox.ini` is the hub, CI just calls its
  environments). Prefer exercising the CLI in tests over unit-testing internals.
- `fetch`, `pull`, `groom` and `tune` change the checkout they run in (`groom` deletes branches,
  local and remote): don't point them at real checkouts while experimenting, the tests use temp repos.
- Before adding anything that writes to a checkout, read [`docs/tune.md`](./docs/tune.md): mgit
  never changes what git does.
- Before working on `mgit clone`, `mgit info` or the config file, read [`docs/clone.md`](./docs/clone.md) and
  [`docs/config.md`](./docs/config.md): what a link resolves to, and the guarantees a clone keeps.
- Before changing who counts as one person or as a bot in `mgit report contributors`, read
  [`docs/who-is-who.md`](./docs/who-is-who.md): one wrong link merges two people, try it on real histories.
- Before changing `pull` or `groom`, read [`docs/safety.md`](./docs/safety.md): the guarantees
  they keep, pinned by the tests.
