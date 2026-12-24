from __future__ import annotations

import io
import logging
import os
import sys
import time

from rich.console import Console
from rich.table import Table
from rich.text import Text

from mgit import render
from mgit.git import GitRun, MgitError
from mgit.model import Checkout, Report, Tuning
from mgit.render import duration, StatusLine


def rendered(renderable, width=100) -> str:
    console = render.console(color=False, width=width)
    with console.capture() as capture:
        console.print(renderable)

    return capture.get()


def lines_of(renderable, width=100) -> list[str]:
    return [line.rstrip() for line in rendered(renderable, width=width).splitlines()]


def test_duration():
    assert duration(0) == "0s"
    assert duration(330) == "5m"  # The most significant unit only
    assert duration(13 * 3600 + 59) == "13h"
    assert duration(2 * 86400 + 180) == "2d"
    assert duration(34 * 86400 + 7200) == "4w"
    assert duration(230 * 7 * 86400) == "4y"

    # Fetch and commit ages: nothing under a minute
    assert render.age_text(59).plain == ""
    assert render.age_text(3600).plain == "1h"


def test_status(cli, git):  # noqa: ARG001
    repos = git.seeded_set()
    work = repos.work
    work.branch("fresh")
    work.checkout("-b", "open")
    work.commit_file("open.txt", "open", "Open")
    work.checkout("-b", "feature", "--track", "origin/main")
    work.commit_file("feature.txt", "feature", "Feature")
    for i in range(3):
        repos.seed.commit_file(f"s{i}.txt", "s", f"Seed {i}")

    repos.seed.push()
    work.run_git("fetch")
    four_weeks_six_days = time.time() - (34 * 86400 + 3600)
    os.utime(work.cwd / ".git" / "FETCH_HEAD", (four_weeks_six_days, four_weeks_six_days))
    work.add_file("my file.txt", "staged")
    work.write_file("README.md", "modified")
    work.write_file("notes [x].txt", "untracked, with brackets `rich` must not read as markup")

    checkout = Checkout(work.cwd)
    assert lines_of(render.checkout_status(checkout.snapshot)) == [
        "feature (+2†) ↑1 ↓3  +1 Δ1 ?1  4w",
        " + my file.txt",  # Grouped by kind, in status line order
        " Δ README.md",
        " ? notes [x].txt",
    ]
    # Workspace row: compact sync in the `†` column (either-or)
    assert [cell.plain for cell in StatusLine(checkout.snapshot).cells] == ["", "+1 Δ1 ?1", "4w", "↑1↓3", "feature +2†", ""]

    # Problems: short on the line (workspace), in full below (one checkout), notes after the segments
    report = Report()
    report.note("up to date")
    run = GitRun(("fetch",), 128, "", "git@github.com: Permission denied (publickey).\nfatal: Could not read from remote repository.\n")
    assert report.failed("fetch failed", run)
    status = StatusLine(checkout.snapshot, report)
    line = "feature (+2†) ↑1 ↓3  +1 Δ1 ?1  4w  up to date"
    assert str(status.line()) == f"{line}  fetch failed: git@github.com: Permission denied (publickey)"
    assert lines_of(render.checkout_status(checkout.snapshot, report))[0] == "feature (+2†) ↑1 ↓3  +1 Δ1 ?1  4w  up to date"
    assert lines_of(render.checkout_status(checkout.snapshot, report))[-3:] == [
        "fetch failed: git@github.com: Permission denied (publickey)",
        "git@github.com: Permission denied (publickey).",
        "fatal: Could not read from remote repository.",
    ]

    # Branch table: current marked, upstream and sync with it, standing against the base, last commit
    assert lines_of(render.branch_table(checkout.snapshot)) == [
        "feature  +1 Δ1 ?1  origin/main ↑1 ↓3  main ↑1 ↓3  Feature",  # Pending changes, upstream named, base pair too
        "fresh †                               merged      Initial commit",
        "main               ↓3                             Initial commit",
        "open                                  ↑1 ↓3       Open",
    ]


def test_status_detached_gone_unborn(cli, git):  # noqa: ARG001
    work = git.seeded()
    work.checkout("-b", "topic")
    work.push("-u", "origin", "topic")
    work.push("origin", "--delete", "topic")
    work.run_git("fetch", "--prune")
    checkout = Checkout(work.cwd)
    assert str(StatusLine(checkout.snapshot).line()) == "topic †"  # Cleanable: nothing of its own, no `↑gone` needed
    assert lines_of(render.branch_table(checkout.snapshot)) == [
        "main                    Initial commit",
        "topic †  ↑gone  merged  Initial commit",
    ]

    oid = work.run_git("rev-parse", "HEAD")
    work.checkout("--detach")
    checkout = Checkout(work.cwd)
    assert str(StatusLine(checkout.snapshot).line()) == f"@{oid[:7]} (+1†)"
    assert lines_of(render.branch_table(checkout.snapshot))[0].split() == [f"@{oid[:7]}", "detached"]

    empty = git.init("empty", include_readme=False)
    checkout = Checkout(empty.cwd)
    assert str(StatusLine(checkout.snapshot).line()) == "main"
    assert lines_of(render.branch_table(checkout.snapshot)) == ["main  no commits yet"]


def test_file_lines(cli, git):  # noqa: ARG001
    repo = git.init("repo")
    repo.commit_file("old name.txt", "old", "Add old")
    repo.checkout("-b", "other")
    repo.commit_file("conflict.txt", "other", "Other")
    repo.checkout("main")
    repo.commit_file("conflict.txt", "main", "Main")
    repo.run_git("merge", "other", check=False)
    repo.run_git("mv", "old name.txt", "new name.txt")
    checkout = Checkout(repo.cwd)
    assert sorted(str(line) for line in render.file_lines(checkout.snapshot)) == [
        " ! conflict.txt",  # Added on both sides
        " → old name.txt -> new name.txt",
    ]
    assert str(StatusLine(checkout.snapshot).changes) == "→1 !1"  # The rename: not counted as modified


def test_workspace_table(cli, git, monkeypatch):  # noqa: ARG001
    # Rows come from each checkout's snapshot, or from the error that stopped a checkout
    monkeypatch.setattr(Tuning, "loose_refs_min", 2)  # `done` has two branches: `⎈`
    mgit = Checkout(git.init("ws/mgit").cwd)
    runez = git.init("ws/runez")
    runez.write_file("README.md", "modified")
    done = git.init("ws/done")
    done.checkout("-b", "done")  # Nothing of its own: cleanable
    done.write_file("README.md", "modified")
    report = Report()
    report.problem("can't pull", "remote gone, and a reason long enough to be cut to fit the width")
    rows = [
        ("mgit", StatusLine(mgit.snapshot).cells),
        ("runez", StatusLine(Checkout(runez.cwd).snapshot, report).cells),
        ("done", StatusLine(Checkout(done.cwd).snapshot).cells),
        ("broken", render.error_cells(MgitError("git status failed: dubious ownership\nfatal: dubious ownership\nTo add an exception..."))),
    ]
    assert lines_of(render.workspace_table(rows), width=60) == [
        "  mgit         main",  # Each kind of marker in its column: `⎈`, changes, (age, sync,) `†`
        " runez    Δ1   main  can't pull: remote gone, and a reason …",
        "  done  ⎈ Δ1 † done",
        "broken               git status failed: dubious ownership",
    ]

    # Long names get cut, the longest first, so that notes and problems stay readable
    long_branch = Text("bulk-upgrade-campaign-3342-final")
    rows = [("acme-integration-test-containers", [Text(), Text(), Text(), Text(), long_branch, Text("can't pull: remote gone")])]
    assert lines_of(render.workspace_table(rows), width=60) == ["acme-integration-t…  bulk-upgrade-camp…  can't pull: remote…"]


def test_workspace_progress(cli, git):  # noqa: ARG001
    repo = Checkout(git.init("ws/repo").cwd)
    progress = render.WorkspaceProgress(render.console(color=False), ["repo", "waiting"])
    progress.cells[0] = StatusLine(repo.snapshot).cells
    lines = lines_of(progress.table())
    assert lines[0] == "   repo  main"
    assert lines[1][:-1] == "waiting  "
    assert lines[1][-1] in render.WorkspaceProgress.spinner

    # Drawn in place on an interactive terminal, then erased: the caller prints the final table
    buffer = io.StringIO()
    console = Console(file=buffer, force_terminal=True, force_interactive=True, width=60, color_system=None)
    with render.WorkspaceProgress(console, ["repo", "waiting"]).shown(live=True):
        pass

    assert "waiting" in buffer.getvalue()
    assert not render.console(color=True).is_interactive  # Not a real terminal, even with color forced


def test_log_handler(monkeypatch):
    def record(level: int) -> logging.LogRecord:
        return logging.LogRecord("mgit", level, "", 0, "%s [bold] happened, %s", ("this", "x" * 200), None)

    stderr = io.StringIO()
    monkeypatch.setattr(sys, "stderr", stderr)
    handler = render.LogHandler(color=False)
    handler.handle(record(logging.WARNING))
    assert stderr.getvalue() == f"WARNING this [bold] happened, {'x' * 200}\n"  # One line, no markup, never wrapped

    # Only the level is colored, but for debug lines: dim to their end
    handler = render.LogHandler(color=True)
    for level, end in ((logging.WARNING, "x\n"), (logging.ERROR, "x\n"), (logging.DEBUG, "x\x1b[0m\n")):
        stderr.seek(0)
        stderr.truncate()
        handler.handle(record(level))
        assert stderr.getvalue().startswith("\x1b[")
        assert stderr.getvalue().endswith(end)

    # Through `sys.stderr` as it is by then: `rich` replaces it during a live view, to show such lines above it
    drawn = io.StringIO()
    console = Console(file=drawn, force_terminal=True, force_interactive=True, width=60, color_system=None)
    stderr.seek(0)
    stderr.truncate()
    with render.WorkspaceProgress(console, ["repo"]).shown(live=True):
        render.LogHandler(color=False).handle(record(logging.ERROR))

    assert "ERROR this [bold] happened" in drawn.getvalue()
    assert not stderr.getvalue()


def test_control_characters():
    """What a terminal would obey is never shown, wherever the text came from: only `rich`'s own colors get through"""
    hostile = "a\x1b[2Jb\x1b]0;title\x07c\x9b31md\x00\x7f\te\nf"
    shown = "a[2Jb]0;titlec31md      e\nf\n"
    assert rendered(Text(hostile)) == shown
    assert rendered(hostile) == shown  # Not only in a `Text`
    assert rendered(render.problem(MgitError(hostile))) == shown

    table = Table.grid(padding=(0, 1))
    table.add_row(Text("\x1b[31mred"), "x")
    table.add_row(Text("[31mred"), "x")
    assert len(set(lines_of(table))) == 1  # Still aligned

    console = render.console(color=True)
    with console.capture() as capture:
        console.print(Text("\x1b[2Jred", style="red"), render.url_text("https://example.com/\x1b[2J"))

    assert "\x1b[2J" not in capture.get()
    assert "\x1b[31m[2Jred\x1b[0m" in capture.get()


def test_markup_is_not_interpreted():
    assert rendered(Text("[bold]not bold[/bold]")) == "[bold]not bold[/bold]\n"
