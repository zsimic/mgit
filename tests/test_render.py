from __future__ import annotations

import os
import time

from rich.text import Text

from mgit import render
from mgit.git import GitRun, MgitError
from mgit.model import Checkout, Report
from mgit.render import duration, StatusLine, Style


def rendered(renderable, width=100, color=False) -> str:
    console = render.console(color=color, width=width)
    with console.capture() as capture:
        console.print(renderable)

    return capture.get()


def lines_of(renderable, width=100) -> list[str]:
    return [line.rstrip() for line in rendered(renderable, width=width).splitlines()]


def test_duration():
    assert duration(0) == "0s"
    assert duration(330) == "5m30s"
    assert duration(13 * 3600 + 59) == "13h"
    assert duration(2 * 86400 + 180) == "2d"  # The next unit only, when not zero
    assert duration(34 * 86400 + 7200) == "4w6d"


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
        "feature ↑1 ↓3  +1✓ +1  +1 ~1 ?1  4w6d",
        "   M README.md",
        "  A  my file.txt",
        "  ?? notes [x].txt",
    ]

    # Problems: short on the line (workspace), in full below (one checkout), notes after the segments
    report = Report()
    report.note("up to date")
    run = GitRun(("fetch",), 128, "", "git@github.com: Permission denied (publickey).\nfatal: Could not read from remote repository.\n")
    assert report.failed("fetch failed", run)
    status = StatusLine(checkout.snapshot, report)
    line = "feature ↑1 ↓3  +1✓ +1  +1 ~1 ?1  4w6d  up to date"
    assert str(status.line()) == f"{line}  fetch failed: git@github.com: Permission denied (publickey)"
    assert lines_of(render.checkout_status(checkout.snapshot, report))[0] == "feature ↑1 ↓3  +1✓ +1  +1 ~1 ?1  4w6d  up to date"
    assert lines_of(render.checkout_status(checkout.snapshot, report))[-3:] == [
        "fetch failed: git@github.com: Permission denied (publickey)",
        "git@github.com: Permission denied (publickey).",
        "fatal: Could not read from remote repository.",
    ]

    # Branch table: current marked, default green, upstream shown, `✓` for cleanable
    assert lines_of(render.branch_table(checkout.snapshot)) == [
        "* feature origin/main",
        "  fresh               ✓",
        "  main    origin/main",
        "  open",
    ]

    # In color: problems red, cleanable green, current bold
    colored = rendered(status.line(), color=True)
    assert "\x1b[31mfetch failed" in colored
    assert "\x1b[32m✓" in colored
    assert "\x1b[1mfeature" in colored


def test_status_detached_gone_unborn(cli, git):  # noqa: ARG001
    work = git.seeded()
    work.checkout("-b", "topic")
    work.push("-u", "origin", "topic")
    work.push("origin", "--delete", "topic")
    work.run_git("fetch", "--prune")
    checkout = Checkout(work.cwd)
    assert str(StatusLine(checkout.snapshot).line()) == "topic✓ ↑gone"  # Cleanable: nothing of its own
    assert lines_of(render.branch_table(checkout.snapshot)) == ["  main  origin/main", "* topic ↑gone       ✓"]

    oid = work.run_git("rev-parse", "HEAD")
    work.checkout("--detach")
    checkout = Checkout(work.cwd)
    assert str(StatusLine(checkout.snapshot).line()) == f"@{oid[:7]}  +1✓"
    assert lines_of(render.branch_table(checkout.snapshot))[0] == f"* @{oid[:7]}"

    empty = git.init("empty", include_readme=False)
    checkout = Checkout(empty.cwd)
    assert str(StatusLine(checkout.snapshot).line()) == "main"
    assert lines_of(render.branch_table(checkout.snapshot)) == ["* main"]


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
        "  AA conflict.txt",  # Added on both sides
        "  R  old name.txt -> new name.txt",
    ]
    assert str(StatusLine(checkout.snapshot).changes) == "~1 !1"


def test_workspace_table(cli, git):  # noqa: ARG001
    # Rows come from each checkout's snapshot, or from the error that stopped a checkout
    mgit = Checkout(git.init("ws/mgit").cwd)
    runez = git.init("ws/runez")
    runez.write_file("README.md", "modified")
    report = Report()
    report.problem("can't pull", "remote gone, and a reason long enough to be cut to fit the width")
    rows = [
        ("mgit", StatusLine(mgit.snapshot).cells),
        ("runez", StatusLine(Checkout(runez.cwd).snapshot, report).cells),
        ("broken", render.error_cells(MgitError("git status failed:\nfatal: not a git repository"))),
    ]
    assert lines_of(render.workspace_table(rows), width=60) == [
        "  mgit  main",
        " runez  main  ~1  can't pull: remote gone, and a reason lon…",
        "broken            git status failed:",
    ]


def test_legend():
    lines = lines_of(Style.legend())
    assert lines[0] == "✓          cleanable branch: merged, or squash-merged"
    assert "+ ~ - ? !  files added, modified, deleted, untracked, conflicted" in lines


def test_markup_is_not_interpreted():
    assert rendered(Text("[bold]not bold[/bold]")) == "[bold]not bold[/bold]\n"
