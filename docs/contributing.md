# Contributing

Contributions are welcome. Versions come from Git tags via `setuptools-scm`.
In a checkout, run the following to install mgit in editable mode and try it.

```sh
uv sync
.venv/bin/mgit --help
.venv/bin/pytest -n 8 tests
```

## Testing changes

Prefer the `cli` and `git` fixtures in `tests/conftest.py`. They isolate configuration and
use throwaway checkouts. Leave pytest's temporary directory outside the mgit checkout so
the fixtures can verify their location and discovery tests don't find an enclosing repo.
If color assertions fail, check whether the shell exports `NO_COLOR`.

[Main command tests](../tests/test_cli.py) count Git calls using `-vv`.
`tests/test_model.py` covers distinctions that don't show in the CLI.
`tox -e slowtrace` lists the tests that wait longest, and where: in `tests/conftest.py`, it's mostly
the Git setup of the test itself, in `src/mgit/`, what mgit runs or a timeout.

## Before you open a PR

Run `tox` for tests, coverage and linters. `tox list` shows additional environments too.
See `tox.ini` for commands and `.tox/test-reports/htmlcov/index.html` for local coverage.

- `tox -e all-linters` skips tests. Add mandatory linters there and reflect new required
  environments in CI. `basedpyright` runs separately as a second opinion.
- `tox -e reformat` applies Ruff and rumdl fixes. Markdown wraps at 104 characters outside
  tables and code. Defaults change over time, so check new warnings before disabling rules.
- `tox -e guide` builds the [guide](../guide/index.md) strictly. Append `-- serve` to preview.
  It's published with each release, the changelog too: `CHANGELOG.md` is a symlink to its page there.
- `tox -e links -- --offline` checks local links, including README links to the built guide.
  Drop `-- --offline` to check external sites too, especially before releases.

## Let type checkers nudge the design

Before silencing a checker, look for what the code could express more clearly.

- Repeated dictionary checks suggest a class that validates its inputs, like `ConfigTable`
  and `Answer`. Type external input as `object` so the checker demands that validation.
  `Any` could mask crashes such as `hosts = "x"` in the config.
- Group attributes that are always set together, like `Logged` in `tests/conftest.py`.
  Give recurring types a searchable name such as `JsonObject`.
- Annotate a returning fixture once at its definition. Zuban infers test arguments from it.
  Leave yielding fixtures unannotated because it treats those as iterators.
