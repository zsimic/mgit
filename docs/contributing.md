# Contributing

Contributions are welcome. [tox](https://github.com/tox-dev/tox) drives the full test run,
packaging metadata lives in `pyproject.toml`, and versions come from git tags via `setuptools-scm`.

## Get going locally

```shell
git clone https://github.com/zsimic/mgit.git  # or your own fork
cd mgit
uv sync  # creates ./.venv, with mgit installed in editable mode
.venv/bin/mgit --help
```

## Running the tests

`.venv/bin/pytest` for quick iterations, `tox` for the whole thing (CI calls its environments).
Its `envlist` tests on the Python tox runs on (`py`): with `uvx --with tox-uv tox`, the one uv
picks, newest first; `uvx --python 3.13 ...` or `tox -e py313` for another one. `tox -l` lists
every environment, and `tox.ini` is the authority on what each one does.

For coverage, run `tox -e py,coverage` (or several versions: `tox -e py313,py315,coverage`), then
open `.tox/test-reports/htmlcov/index.html`.

## Before you open a PR

Plain `tox` must pass: its `envlist` is what both workflows run, so to make a check gate, or stop
gating, edit `envlist` only. `tox -e reformat` applies the mechanical fixes for `style`. Type
checkers left out of `envlist` are a second opinion (`tox -e <typechecker>`).

Ruff rules are listed with `select`, not `extend-select`: that one adds to ruff's default rules,
which grow across ruff releases, and once failed `style` on a rule nobody had added.
