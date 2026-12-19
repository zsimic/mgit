from __future__ import annotations

import logging
from pathlib import Path

import pytest

from mgit.model import Git, MgitError, short_path


def test_short_path():
    home = Path.home()
    assert short_path(home) == "~"
    assert short_path(home / "dev" / "mgit") == "~/dev/mgit"
    assert short_path("/not/home") == "/not/home"


def test_git_run(cli, git, caplog):  # noqa: ARG001, `cli` runs the test in a temp folder
    repo = git.init("repo")
    g = Git(repo.cwd)
    caplog.set_level(logging.DEBUG, logger="mgit")

    run = g.run("rev-parse", "--abbrev-ref", "HEAD")
    assert run.ok
    assert run.output == "main"
    assert run.lines == ["main"]
    assert run.error is None
    assert run.detail is None
    assert run.checked() is run
    assert repr(run) == "git rev-parse --abbrev-ref HEAD: exit 0"
    assert g.output("rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert g.lines("branch", "--format=%(refname)") == ["refs/heads/main"]

    # Each run is logged at debug level, one line per git command: `-v` shows (and tests count) them
    prefix = f"git -C {short_path(repo.cwd)}"
    assert [r.getMessage() for r in caplog.records] == [
        f"{prefix} rev-parse --abbrev-ref HEAD",
        f"{prefix} rev-parse --abbrev-ref HEAD",
        f"{prefix} branch --format=%(refname)",
    ]


def test_git_failures(cli, git):  # noqa: ARG001
    repo = git.init("repo")
    g = Git(repo.cwd)

    # Failures are returned to the caller, with a short form for status lines, and git's full message
    run = g.run("checkout", "no-such-branch")
    assert not run.ok
    assert run.exit_code == 1
    assert run.error == "pathspec 'no-such-branch' did not match any file(s) known to git"
    assert run.detail == "error: pathspec 'no-such-branch' did not match any file(s) known to git"

    # A failure git doesn't explain gets a generic message
    repo.commit_file("a.txt", "a", "Second commit")
    run = g.run("merge-base", "--is-ancestor", "HEAD", "HEAD~1")
    assert run.exit_code == 1
    assert run.detail == "git exited with code 1"
    assert run.error == "git exited with code 1"

    with pytest.raises(MgitError) as exc:
        g.output("rev-parse", "--verify", "no-such-ref")
    assert exc.value.exit_code == 1
    assert exc.value.message == "git rev-parse --verify no-such-ref failed:\nfatal: Needed a single revision"

    with pytest.raises(MgitError, match="not a git repository"):
        Git(repo.cwd.parent).lines("status")
