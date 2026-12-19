from __future__ import annotations

import os
import time
from pathlib import Path

from mgit.cli import normalized_cli_args


def stdout_lines(cli) -> list[str]:
    return [line.rstrip() for line in str(cli.logged.stdout).splitlines()]


def git_calls(cli) -> list[str]:
    """git commands shown by `-v`, without the `DEBUG git -C <path>` prefix"""
    return [line.split(" ", 4)[4] for line in str(cli.logged.stderr).splitlines() if line.startswith("DEBUG git -C ")]


def make_fetched(repo, hours_ago=0.0):
    """Give `repo` a `FETCH_HEAD`, dated `hours_ago`"""
    repo.run_git("fetch")
    when = time.time() - hours_ago * 3600
    os.utime(repo.cwd / ".git" / "FETCH_HEAD", (when, when))


def make_gone_branch(repo, branch, merged=True):
    """A branch pushed then deleted from the remote: cleanable when it has nothing of its own"""
    repo.checkout("-b", branch, "main")
    if not merged:
        repo.commit_file(f"{branch}.txt", "in progress", f"{branch} work")

    repo.push("-u", "origin", branch)
    repo.push("origin", "--delete", branch)
    repo.checkout("main")


def test_command_help(cli):
    cli.run("--help")
    assert cli.succeeded
    assert "Commands:" in cli.logged
    assert "status (s)" in cli.logged
    assert "legend (l)" in cli.logged

    cli.run("s --help")
    assert cli.succeeded
    assert "usage: mgit status" in cli.logged
    assert "Show repo or workspace status." in cli.logged
    assert "folder" in cli.logged


def test_cli_arg_normalization():
    assert normalized_cli_args([]) == ["status"]
    assert normalized_cli_args(["workspace"]) == ["status", "workspace"]
    assert normalized_cli_args(["f", "workspace"]) == ["fetch", "workspace"]
    assert normalized_cli_args(["--color=always", "g", "checkout"]) == ["--color=always", "groom", "checkout"]
    assert normalized_cli_args(["l"]) == ["legend"]


def test_errors(cli, git):
    cli.run("--color")
    assert cli.failed
    assert "argument --color: expected one argument" in cli.logged.stderr

    cli.run("-z")
    assert cli.failed
    assert "error: unrecognized arguments: -z" in cli.logged.stderr

    cli.run("--color never missing")
    assert cli.failed
    assert "No folder '" in cli.logged.stderr
    assert "missing'" in cli.logged.stderr  # Not wrapped

    Path("folder").mkdir()
    cli.run("folder")
    assert cli.failed
    assert "folder: no git checkouts" in cli.logged.stderr

    git.init("folder/repo")
    cli.run("main folder")
    assert cli.failed
    assert "main only supports one git checkout" in cli.logged.stderr

    cli.run("groom folder")
    assert cli.failed
    assert "groom only supports one git checkout" in cli.logged.stderr


def test_status_single(cli, git):
    repo = git.init("repo")
    repo.write_file("README.md", "changed")
    repo.write_file("new file.txt", "new")

    cli.run("repo")
    assert cli.succeeded
    assert stdout_lines(cli) == ["main  ~1 ?1", "   M README.md", "  ?? new file.txt"]

    # Without a folder: the checkout we're in, from any of its subfolders
    (repo.cwd / "sub").mkdir()
    os.chdir(repo.cwd / "sub")
    cli.run()
    assert cli.succeeded
    assert stdout_lines(cli)[0] == "main  ~1 ?1"

    cli.run(".")
    assert cli.failed
    assert "repo/sub: no git checkouts" in cli.logged.stderr


def test_status_branches_and_age(cli, git):
    repo = git.seeded("repo")
    make_gone_branch(repo, "foo")
    make_gone_branch(repo, "bar")
    make_gone_branch(repo, "baz", merged=False)
    make_fetched(repo, hours_ago=13.01)

    cli.run("repo")
    assert cli.succeeded
    assert stdout_lines(cli) == ["main (+3†)  13h"]

    repo.checkout("foo")
    repo.write_file("scratch.txt", "pending")
    cli.run("repo")
    assert cli.succeeded
    assert stdout_lines(cli)[0] == "foo † (+2†)  ?1  13h"  # No `↑gone` when cleanable

    repo.checkout("baz")
    cli.run("repo")
    assert stdout_lines(cli)[0] == "baz (+2†) ↑gone  ?1  13h"  # Unmerged: not cleanable


def test_verbose(cli, git):
    repo = git.seeded("repo")
    for branch in ("done-a", "done-b"):
        repo.branch(branch)

    cli.run("repo")
    assert cli.succeeded
    assert "DEBUG" not in cli.logged

    # Each git command run is shown: one `for-each-ref`, one `--merged` for all cleanup verdicts, one `status`
    cli.run("-v repo")
    assert cli.succeeded
    assert [call.split()[0] for call in git_calls(cli)] == ["for-each-ref", "for-each-ref", "status"]
    assert git_calls(cli)[1].startswith("for-each-ref --merged=refs/remotes/origin/main ")

    cli.run("-v b repo")
    assert cli.succeeded
    # No `git status` for the branch list (choice 8), one more `for-each-ref` for last commits and distances
    assert [call.split()[0] for call in git_calls(cli)] == ["for-each-ref", "for-each-ref", "for-each-ref"]
    assert "%(ahead-behind:refs/remotes/origin/main)" in git_calls(cli)[1]


def test_legend(cli):
    cli.run("legend")
    assert cli.succeeded
    assert "main       default branch" in stdout_lines(cli)
    assert "topic †    can be groomed: merged, squash-merged or rebased" in stdout_lines(cli)
    assert "↑gone      upstream gone from the remote" in stdout_lines(cli)


def test_branches(cli, git):
    repo = git.seeded("repo")
    repo.checkout("-b", "done")
    repo.commit_file("done.txt", "complete", "done work")
    repo.push("-u", "origin", "done")
    repo.checkout("main")
    repo.run_git("merge", "--no-ff", "done", "-m", "merge done")
    repo.push("origin", "main")
    repo.checkout("-b", "remote-work", "main")
    repo.commit_file("remote.txt", "in progress", "remote work")
    repo.push("-u", "origin", "remote-work")
    repo.checkout("-b", "remote-only", "main")
    repo.commit_file("remote-only.txt", "published", "remote only")
    repo.push("-u", "origin", "remote-only")
    repo.checkout("-b", "local-work", "main")
    repo.branch("-D", "remote-only")
    repo.commit_file("local.txt", "not pushed", "local work")

    cli.run("branches repo")
    assert cli.succeeded
    assert stdout_lines(cli) == [
        "done †       merged      done work",
        "local-work   1 unmerged  local work",
        "main                     merge done",
        "remote-work  1 unmerged  remote work",
    ]

    cli.run("b -l repo")
    assert cli.succeeded
    assert stdout_lines(cli)[4:6] == ["", "main       default branch"]


def test_branches_workspace_and_unborn(cli, git):
    git.init("workspace/one", include_readme=False)
    two = git.init("workspace/two")
    two.checkout("-b", "topic")
    two.commit_file("topic.txt", "in progress", "topic work")

    cli.run("-v branches workspace")
    assert cli.succeeded
    assert stdout_lines(cli) == [
        "one:",
        "  main  no commits yet",
        "two:",
        "  main               Initial commit",
        "  topic  1 unmerged  topic work",
    ]
    assert "symbolic-ref --short HEAD" in git_calls(cli)  # Unborn branch


def test_color_option(cli, git, monkeypatch):
    # Whether there is color at all, not which colors: those get tweaked
    git.init("repo")
    cli.run("repo")
    assert "\x1b[" not in cli.logged.stdout  # Not a terminal
    cli.run("--color always repo")
    assert "\x1b[" in cli.logged.stdout

    # `--color auto` (the default) colors on a terminal: `rich` honors FORCE_COLOR only in auto mode
    monkeypatch.setenv("FORCE_COLOR", "1")
    cli.run("repo")
    assert "\x1b[" in cli.logged.stdout
    cli.run("--color never repo")
    assert "\x1b[" not in cli.logged.stdout


def test_fetch(cli, git, auth_url):
    # Scratch case "fetch shows behind": `mgit f` shows what `mgit` shows, freshly fetched
    repos = git.seeded_set("repo")
    for i in range(3):
        repos.seed.commit_file(f"s{i}.txt", "s", f"Seed {i}")

    repos.seed.push()
    cli.run("repo")
    assert stdout_lines(cli) == ["main"]

    cli.run("f repo")
    assert cli.succeeded
    assert stdout_lines(cli) == ["main ↓3"]

    # A failed fetch: in full for one checkout, short on a workspace row, exit code 1
    repos.work.remote("set-url", "origin", "missing.git")
    cli.run("f repo")
    assert cli.failed
    assert stdout_lines(cli)[:2] == ["main ↓3", "fetch failed: 'missing.git' does not appear to be a git repository"]
    assert "fatal: 'missing.git' does not appear to be a git repository" in stdout_lines(cli)
    assert "Please make sure you have the correct access rights" in stdout_lines(cli)

    cli.run("f .")
    assert cli.failed
    assert "fetch failed: 'missing.git' does not appear" in cli.logged.stdout
    assert "Please make sure" not in cli.logged.stdout

    # git asking questions stops everything
    repos.work.remote("set-url", "origin", auth_url)
    repos.work.run_git("config", "credential.helper", "")
    cli.run("f repo")
    assert cli.failed
    assert "oops! git is asking questions, check with git directly:" in cli.logged.stderr
    assert "terminal prompts disabled" in cli.logged.stderr


def test_pull(cli, git):
    foo_source = git.seeded_set("foo-source")
    bar_source = git.seeded_set("bar-source")
    foo = git.clone(foo_source.remote_url, "workspace/foo")
    git.clone(bar_source.remote_url, "workspace/bar-baz")
    detached = git.clone(foo_source.remote_url, "workspace/detached")
    detached.checkout("--detach", "HEAD")
    git.init("workspace/no-remote")
    foo_source.seed.commit_file("next.txt", "next", "next")
    foo_source.seed.push()
    foo.run_git("fetch")

    cli.run("workspace")
    assert cli.succeeded
    assert stdout_lines(cli)[2] == "      foo  ↓1 main"

    # Problems: short, on the checkout's row, and the exit code says something went wrong
    cli.run("pull workspace")
    assert cli.failed
    lines = stdout_lines(cli)
    assert lines[0] == "  bar-baz  main      up to date"
    assert lines[1].startswith(" detached  @")
    assert lines[1].endswith("can't pull: HEAD detached")
    assert lines[2] == "      foo  main      pulled"
    assert lines[3] == "no-remote  main      can't pull: no upstream"  # No upstream: no fetch age
    assert foo.run_git("rev-parse", "HEAD") == foo.run_git("rev-parse", "origin/main")
    assert detached.current_branch == ""


def test_pull_refusals(cli, git):
    repos = git.seeded_set("repo")
    repo = repos.work
    repo.write_file("scratch.txt", "pending")
    cli.run("pull repo")
    assert cli.failed
    assert stdout_lines(cli)[-1] == "can't pull: pending changes"

    (repo.cwd / "scratch.txt").unlink()
    repo.commit_file("local.txt", "local", "Local work")
    cli.run("pull repo")
    assert cli.failed
    assert stdout_lines(cli) == ["main ↑1", "can't pull: local commits"]

    # A cherry-pick that turned out empty waits for the user, the worktree clean
    repo.run_git("reset", "--hard", "origin/main")
    repo.checkout("-b", "other")
    repo.commit_file("x.txt", "x", "Add x")
    repo.checkout("main")
    repo.commit_file("x.txt", "x", "Add x again")
    repo.run_git("cherry-pick", "other", check=False)
    cli.run("pull repo")
    assert cli.failed
    assert stdout_lines(cli)[-1] == "can't pull: cherry-pick in progress"
    repo.run_git("cherry-pick", "--abort")

    make_gone_branch(repo, "gone")
    repo.checkout("gone")
    cli.run("pull repo")
    assert cli.failed
    assert stdout_lines(cli)[-1] == "can't pull: remote gone"

    # Upstream rewritten: only the pull's own fetch can tell, `--ff-only` stops with nothing touched
    repo.checkout("main")
    repo.run_git("reset", "--hard", "origin/main")
    head = repo.run_git("rev-parse", "HEAD")
    repos.seed.run_git("pull")
    repos.seed.run_git("commit", "--amend", "-m", "Rewritten")
    repos.seed.push("--force")
    cli.run("pull repo")
    assert cli.failed
    assert "can't pull: diverged" in stdout_lines(cli)
    assert "fatal: Not possible to fast-forward, aborting." in stdout_lines(cli)
    assert repo.run_git("rev-parse", "HEAD") == head

    # The pull fetched: now `mgit` knows the branch diverged
    cli.run("pull repo")
    assert cli.failed
    assert stdout_lines(cli) == ["main (+2) ↑1 ↓1", "can't pull: local commits"]


def test_main(cli, git):
    repo = git.seeded("repo")
    repo.branch("master")
    repo.push("origin", "master")
    repo.run_git("remote", "set-head", "origin", "--delete")  # Without `origin/HEAD`: `main` over `master`
    repo.checkout("-b", "feature")

    # Cleanup verdicts are computed only for the snapshot shown, after the checkout
    cli.run("-v m repo")
    assert cli.succeeded
    assert stdout_lines(cli) == ["main (+2†)  checked out main"]
    assert repo.current_branch == "main"
    assert sum("--merged=" in call for call in git_calls(cli)) == 1

    cli.run("m repo")
    assert cli.succeeded
    assert stdout_lines(cli) == ["main (+2†)  already on default branch"]
