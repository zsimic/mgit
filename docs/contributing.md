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

`.venv/bin/pytest` for quick iterations (`-n 8` runs tests in parallel, as `tox` does), `tox` for
the whole thing (CI calls its environments). Its `envlist` tests on the Python tox runs on (`py`):
with `uvx --with tox-uv tox`, the one uv picks, newest first; `uvx --python 3.13 ...` or
`tox -e py313` for another one. `tox -l` lists every environment, and `tox.ini` is the authority on
what each one does.

Plain `tox` reports coverage too (`tox -e py313,py315,coverage` for several versions), in full in
`.tox/test-reports/htmlcov/index.html`.

`tox -e slowtrace` reports the tests that wait the longest, and the line each one waits on most, with
[pytest-slowtrace](https://github.com/thatch/pytest-slowtrace). Most of the suite's time goes to running
git: what's worth fixing is a wait for a timeout, or repos set up with more git calls than needed.

## Before you open a PR

Plain `tox` must pass. The workflows name the environments they run: `py` on each Python version,
`all-linters` once, both again before a release. A new linter goes in `all-linters`, a new environment
that must pass goes in the workflows too. `tox -e reformat` applies the mechanical fixes for `style` and
`docs`.

`tox -e all-linters` is for quick iterations: `style`, `docs` (links and markdown, with
[rumdl](https://github.com/rvben/rumdl)) and the type checkers, no tests, a few seconds. Only
`basedpyright` is left out, too noisy: a second opinion, to run on its own when working on types.

`tox -e links` checks all links, with [lychee](https://github.com/lycheeverse/lychee): run it now and
then, and before a release. CI runs it with `-- --offline`, without those on the web: what's left is
mostly the README's links to the guide, checked against the guide as built from the same commit, so a
heading renamed there can't break them unnoticed.

A fixture's type is declared once, as what it returns: no `cli: CliRunner` in each test. `zuban` works
out the parameters of the tests from there, the other checkers don't look into what a test does with
them. It takes a fixture that yields for an iterator: leave these without a return type.

Ruff and rumdl run their default rules, plus a few more (`extend-select`, `extend-enable`). The defaults
grow across releases, so `style` or `docs` can start failing with no change here: fix what's useful,
turn off a rule that's noise (`ignore` for ruff, `disable` for rumdl).

Markdown is wrapped at 104 characters, tables and code aside: `tox -e reformat` wraps what's too long.

## Let type checkers nudge the design

An error from a type checker is a question about the design first, an annotation to fix second. Before
silencing one, see whether it points at something the code doesn't say:

- `dict[str, object]` checked by hand in several places is a missing class, one that checks what it
  gives: `ConfigTable` and `Answer` came from there, and so did a crash on `hosts = "x"` in the config
  file.
- Attributes always set together belong to one object (`Logged` in `tests/conftest.py`).
- A type spelled out all over deserves a name saying what it's for, easier to search too (`JsonObject`).
- What comes from outside (a file, the network) is `object`, not `Any`: `Any` turns the checking off,
  and would have kept that crash hidden.

Not every error leads somewhere: `basedpyright` is strict, run it now and then for ideas, not to get to
zero.
