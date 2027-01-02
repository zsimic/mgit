from __future__ import annotations

import os
import re
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

from mgit.git import short_path
from mgit.model import LocalWork, TunePlan, Tuning


def stdout_lines(cli) -> list[str]:
    return [line.rstrip() for line in cli.logged.stdout.splitlines()]


def git_calls(cli) -> list[str]:
    """git commands shown by `-vv`, without the `DEBUG git -C <path>` prefix"""
    return [line.split(" ", 4)[4] for line in cli.logged.stderr.splitlines() if line.startswith("DEBUG git -C ")]


def git_summary(cli) -> dict[str, int]:
    """Calls per git subcommand, from the summary `-v` shows at the end"""
    rows = (line.split() for line in cli.logged.stderr.splitlines() if line.startswith("  "))
    return {row[0]: int(row[1].removesuffix("x")) for row in rows if len(row) > 1 and row[1].endswith("x")}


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


@contextmanager
def minutes_later(monkeypatch, minutes):
    """Commits made in this context are dated `minutes` from now: mgit tells commits, and rewrites, apart by their dates"""
    with monkeypatch.context() as m:
        date = f"@{int(time.time()) + minutes * 60} +0000"
        m.setenv("GIT_AUTHOR_DATE", date)  # `--amend` keeps the original's author date regardless
        m.setenv("GIT_COMMITTER_DATE", date)
        yield


def test_command_help(cli):
    cli.run("--help")
    assert cli.succeeded
    assert "Commands:" in cli.logged
    assert "status (s)" in cli.logged
    assert "legend (l)" in cli.logged
    assert "⋯Day to day⋯\n" in cli.logged.stdout  # By category

    cli.run("s --help")
    assert cli.succeeded
    assert "usage: mgit status" in cli.logged
    assert "Show repo or workspace status." in cli.logged
    assert "[FOLDER]" in cli.logged


def test_commands(cli):
    cli.run("commands")
    assert cli.succeeded
    recap = " ".join(cli.logged.stdout.split())  # However it's aligned and wrapped
    assert "s [status] [FOLDER] [-s/--short]" in recap  # A checkout or a workspace
    assert "c clone LINK|NAME [-n/--dry-run --pull --workers N]" in recap
    assert " upkeep fix-origin [FOLDER] [-n/--dry-run]" in recap  # Groups expanded
    assert "r h report health [REPO] [--since WHEN --offline --trend --json]" in recap
    assert "i info [REPO|WORD]" in recap
    assert "overview [WORKSPACE|--all]" in recap  # No short name
    assert "[REPO] [--since WHEN --top N|all --bots " in recap
    assert "Fetch remotes" not in cli.logged

    cli.run("commands --long")
    assert cli.succeeded
    assert "Fetch remotes, then show status." in cli.logged


def test_guide(cli):
    cli.run("guide")
    assert cli.succeeded
    guide = cli.logged.stdout
    mentioned = set(re.findall(r"`mgit\b([^`]*)`", guide))
    assert " groom" in mentioned
    assert "`-" not in guide  # An option goes with its command: else, it's not checked below
    for args in mentioned:  # Agents run what it says: it must exist
        name = re.match(r"(?: [a-z][a-z-]*)*", args)
        assert name
        cli.run(f"{name[0]} --help")
        assert f"usage: mgit{name[0]} [" in cli.logged.stdout
        for option in re.findall(r" (--?[a-z][a-z-]*)", args):
            assert re.search(rf"{option}\b", cli.logged.stdout), f"mgit{args}"


def test_help_color(cli, monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("FORCE_COLOR", "1")
    cli.run("--help")
    colored = cli.logged.stdout  # Not with Python 3.13: its `argparse` has no colors
    for args in ("--no-color --help", "--help --color never", "upkeep audit-clones --help --no-color"):
        cli.run(args)
        assert cli.succeeded
        assert "usage: mgit" in cli.logged.stdout
        assert "\x1b" not in cli.logged.stdout

    cli.run("--no-color status --nope")
    assert cli.failed
    assert "\x1b" not in cli.logged.stderr
    assert "PYTHON_COLORS" not in os.environ

    monkeypatch.delenv("FORCE_COLOR")
    cli.run("--color always --help")
    assert cli.logged.stdout == colored


def test_help_beyond_summary(cli):
    cli.run("report --help")
    assert "Can fetch and query GitHub" not in cli.logged
    cli.run("report health --help")
    assert "Can fetch and query GitHub. Use --offline to skip both." in " ".join(cli.logged.stdout.split())


def test_errors(cli, git):
    cli.run("--color")
    assert cli.failed
    assert "argument --color: expected one argument" in cli.logged.stderr

    cli.run("-z")
    assert cli.failed
    assert "error: unrecognized arguments: -z" in cli.logged.stderr

    for args, usage, unknown in (
        ("pull -n", "mgit pull [-h]", "-n"),  # The command's own
        ("report health --nope", "mgit report health [-h]", "--nope"),
        ("--json report health", "mgit [GLOBAL_OPTIONS]", "--json"),  # `health` has it, but it comes too early
        ("clone --dry nosuch", "mgit clone [-h]", "--dry"),  # Not short for `--dry-run`
        ("--verb status", "mgit [GLOBAL_OPTIONS]", "--verb"),
    ):
        cli.run(args)
        assert cli.exit_code == 2
        assert cli.logged.stderr.startswith(f"usage: {usage}")
        assert cli.logged.stderr.endswith(f"error: unrecognized arguments: {unknown}\n")

    for args in ("nosuch", "nosuch --help", "--help nosuch", "--color never nosuch", "-v nosuch --short"):
        cli.run(args)
        assert cli.exit_code == 2
        assert "error: no such command `nosuch`, nor a folder with that name\n" in cli.logged.stderr

    cli.run("--color never ./missing")  # Can't be a command
    assert cli.failed
    assert f"Folder {short_path(Path('missing').absolute())} does not exist\n" in cli.logged.stderr  # Not wrapped

    for before in ("--no-color", "groom"):  # `mgit groom "$unset"`: not the current folder
        cli.run(before, "")
        assert cli.exit_code == 2
        assert "argument FOLDER: it's empty" in cli.logged.stderr

    Path("folder").mkdir()
    cli.run("folder")
    assert cli.failed
    assert f"No git checkouts in {short_path(Path('folder').absolute())}\n" in cli.logged.stderr

    Path("broken/repo").mkdir(parents=True)
    Path("broken/repo/.git").write_text("not a gitdir line")
    cli.run("broken")  # Not a single checkout to show the status of
    assert cli.failed
    assert "repo  git status failed: invalid gitfile format" in cli.logged.stdout

    git.init("-dash")
    cli.run("-- -dash")
    assert cli.succeeded

    git.init("folder/repo")
    cli.run("main folder")
    assert cli.failed
    assert "main only supports one git checkout" in cli.logged.stderr


def test_deleted_cwd(cli, git, monkeypatch):
    git.init("repo")
    repo = Path("repo").absolute()
    config = Path("mgit.ini").absolute()  # `info` needs one
    config.write_text("[clone]\ngithub.com/{owner}/{name} = ~/src/{owner}/{name}\n")
    monkeypatch.setenv("MGIT_CONFIG", str(config))
    gone = Path("gone").absolute()
    gone.mkdir()
    monkeypatch.chdir(gone)
    gone.rmdir()
    for args in ("", "info", "../repo"):
        cli.run(args)
        assert cli.failed
        assert "The current folder no longer exists" in cli.logged.stderr

    cli.run(str(repo))  # Doesn't need the current folder
    assert cli.succeeded


def test_run_by_git(cli, git, monkeypatch):
    """In a hook or an alias, git can say which repo it's for (in a linked worktree, it does): not the one mgit was asked about"""
    mine, other = git.seeded("mine"), git.seeded("other")
    for repo in (mine, other):
        repo.checkout("-b", "topic")

    with monkeypatch.context() as m:
        m.setenv("GIT_DIR", str(mine.cwd / ".git"))
        m.setenv("GIT_INDEX_FILE", str(mine.cwd / ".git" / "index"))
        cli.run("main other")

    assert cli.succeeded
    assert mine.current_branch == "topic"
    assert other.current_branch == "main"


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read any folder")
def test_unreadable_folder(cli, git, monkeypatch):
    git.init("ws/one")
    locked = Path("ws/locked")
    locked.mkdir()
    config = Path("mgit.ini")
    monkeypatch.setenv("MGIT_CONFIG", str(config.absolute()))
    locked.chmod(0)
    try:
        cli.run("ws")
        assert cli.succeeded
        assert stdout_lines(cli) == ["one  main"]

        config.write_text(f"[clone]\ngithub.com/{{owner}}/{{name}} = {Path('ws').absolute()}/{{owner}}/{{name}}\n")
        cli.run("ws")  # A level of a rule's folder: checkouts could be in there
        assert cli.succeeded
        assert stdout_lines(cli) == ["one  main"]
        assert re.fullmatch(r"WARNING Can't look in .*/ws/locked: Permission denied\n", cli.logged.stderr)

        cli.run("ws/locked")
        assert cli.failed
        assert re.fullmatch(r"Permission denied: .*/ws/locked\n", cli.logged.stderr)

    finally:
        locked.chmod(0o755)


def test_status_single(cli, git):
    repo = git.init("repo")
    repo.write_file("README.md", "changed")
    repo.write_file("new file.txt", "new")

    cli.run("repo")
    assert cli.succeeded
    assert stdout_lines(cli) == ["main  Δ1 ?1", " Δ README.md", " ? new file.txt"]

    # Without a folder: the checkout we're in, from any of its subfolders
    (repo.cwd / "sub").mkdir()
    os.chdir(repo.cwd / "sub")
    cli.run()
    assert cli.succeeded
    assert stdout_lines(cli)[0] == "main  Δ1 ?1"

    for args in ("--short", "-v --short", "-vs"):  # `status` can be left out with its options too
        cli.run(args)
        assert stdout_lines(cli) == ["main  Δ1 ?1"]

    cli.run(".")
    assert cli.failed
    assert f"No git checkouts in {short_path(repo.cwd / 'sub')}\n" in cli.logged.stderr

    # Too many files of one kind: a sample of them, then how many more, the others listed in full
    for i in range(1000):
        (repo.cwd / f"file{i}.txt").touch()

    cli.run(str(repo.cwd))
    lines = stdout_lines(cli)
    assert lines[:3] == ["main  Δ1 ?1,001", " Δ README.md", " ? file0.txt"]
    assert len(lines) == 9
    assert lines[-1] == " ⋯✂︎⋯ + 995 untracked files not shown"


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
    cli.run("b repo")
    assert "↑gone" in stdout_lines(cli)[1]  # After `bar`


def test_verbose(cli, git):
    repo = git.seeded("repo")
    for branch in ("done-a", "done-b"):
        repo.branch(branch)

    cli.run("repo")
    assert cli.succeeded
    assert "DEBUG" not in cli.logged

    cli.run("-v repo")  # A summary of the git commands run, per subcommand
    assert cli.succeeded
    assert not git_calls(cli)
    assert "⋯⋯⋯\ngit stats: 3 calls, " in cli.logged.stderr  # After a separator
    assert git_summary(cli) == {"for-each-ref": 2, "status": 1}

    # `-vv`: each one too, as it runs: one `for-each-ref`, one `--merged` for all cleanup verdicts, one `status`
    cli.run("-vv repo")
    assert cli.succeeded
    assert [call.split()[0] for call in git_calls(cli)] == ["for-each-ref", "for-each-ref", "status"]
    assert git_calls(cli)[1].startswith("for-each-ref --merged=refs/remotes/origin/main ")

    cli.run("-vv b repo")
    assert cli.succeeded
    # One more `for-each-ref` for last commits and distances, `status` for the current branch's pending changes
    # Git before 2.41 needs one retry without distances.
    assert [call.split()[0] for call in git_calls(cli)] == ["for-each-ref", "status"] + ["for-each-ref"] * (2 if git.has_distances else 3)
    assert "%(ahead-behind:refs/remotes/origin/main)" in git_calls(cli)[2]


def test_legend(cli):
    cli.run("legend")
    assert cli.succeeded
    assert "main          default branch" in stdout_lines(cli)
    assert "my-branch †   can be groomed: merged, squash-merged or rebased" in stdout_lines(cli)
    assert "↑gone         upstream gone from the remote" in stdout_lines(cli)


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
        "done †       merged  done work",
        "local-work   ↑1      local work" if git.has_distances else "local-work           local work",
        "main                 merge done",
        "remote-work  ↑1      remote work" if git.has_distances else "remote-work          remote work",
    ]


def test_hostile_content(cli, git, monkeypatch):
    """Whoever can push a commit or a branch chooses its subject, author and name: shown harmless, breaking nothing"""
    breaks = "\x0b\x0c\x1c\x85\u2028\r"  # Line breaks for Python, not for git
    subject = "Fix\x1b[2J " + "".join(f"{c}{i}" for i, c in enumerate(breaks))
    shown = "Fix[2J  0 1 2 3 4 5"
    repo = git.seeded("repo")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "a\tb\rc@example.com")
    repo.checkout("-b", "odd\u2028\x9b2Jname", "--track", "origin/main")
    repo.run_git("commit", "--allow-empty", "--cleanup=verbatim", "-m", subject)
    repo.push("origin", "HEAD:main")
    repo.run_git("commit", "--amend", "--allow-empty", "--cleanup=verbatim", "-m", subject, "--date=@1 +0000")
    repo.write_file("file\x1b[31m.txt", "")

    def run(command: str) -> str:
        cli.run(f"{command} --color never repo")
        assert cli.succeeded
        assert not any(c in cli.logged.stdout for c in breaks[:-2] + "\x1b\x9b")
        return cli.logged.stdout

    status = run("status")
    assert "2Jname" in status
    assert " ? file[31m.txt" in status

    branches = run("branches")
    assert shown in branches
    assert "↑1 ↓1" in branches

    repo.run_git("stash", "push", "--include-untracked", "-m", subject)
    pending = run("pending").splitlines()
    assert len(pending) == 2  # One line each: the stash, the commit
    assert all(line.endswith(shown) for line in pending)


def test_branches_workspace_and_unborn(cli, git, monkeypatch):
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
        "  main       Initial commit" if git.has_distances else "  main   Initial commit",
        "  topic  ↑1  topic work" if git.has_distances else "  topic  topic work",
    ]
    # `-v` only summarizes (a line per git command would drown a workspace), `-vv` lists them
    assert not git_calls(cli)
    assert " calls in 2 checkouts, " in cli.logged.stderr
    assert git_summary(cli)["symbolic-ref"] == 1  # Unborn branch

    cli.run("-vv branches workspace")
    assert cli.succeeded
    assert "symbolic-ref --short HEAD" in git_calls(cli)

    cli.run("pending workspace/one")
    assert cli.succeeded
    git.init("~odd", include_readme=False)  # A folder named like a home `~user`, given as `./~odd`: not expanded
    cli.run("pending ./~odd")
    assert cli.succeeded
    assert stdout_lines(cli) == ["nothing pending"]
    cli.run("pending workspace/two")  # No remote: all its commits are unpushed
    assert [line.split(" ", 3)[1::2] for line in stdout_lines(cli)] == [["↑", "topic work"], ["↑", "Initial commit"]]

    # Only the checkouts having something pending: files, stashes, then unpushed commits
    Path("workspace/one/notes.txt").write_text("")
    Path("workspace/two/topic.txt").write_text("more")
    two.run_git("stash", "-q")
    cli.run("pending workspace")
    assert cli.succeeded
    lines = stdout_lines(cli)
    assert lines[:3] == ["one:", "  ? notes.txt", "two:"]
    assert lines[3].startswith("  stash@{0} WIP on topic: ")
    assert lines[4].split(" ", 4)[2::2] == ["↑", "topic work"]

    monkeypatch.setattr(LocalWork, "listed", 1)  # Only the newest unpushed commits are listed
    cli.run("pending workspace/two")
    assert stdout_lines(cli)[-1] == " ⋯✂︎⋯ + 1 more unpushed commit"


def test_color_option(cli, git, monkeypatch):
    # Whether there is color at all, not which colors: those get tweaked
    git.init("repo")
    cli.run("repo")
    assert "\x1b[" not in cli.logged.stdout  # Not a terminal
    cli.run("--color=always repo")
    assert "\x1b[" in cli.logged.stdout

    # `--color auto` (the default) colors on a terminal: `rich` honors FORCE_COLOR only in auto mode
    monkeypatch.setenv("FORCE_COLOR", "1")
    cli.run("repo")
    assert "\x1b[" in cli.logged.stdout
    cli.run("repo --color never")  # Global options are accepted after the command too
    assert "\x1b[" not in cli.logged.stdout
    cli.run("--no-color repo")
    assert "\x1b[" not in cli.logged.stdout

    # Log lines too, on stderr
    cli.run("-vv --color always repo")
    assert "\x1b[" in next(line for line in cli.logged.stderr.splitlines() if "DEBUG git -C " in line)
    cli.run("-vv --color never repo")
    assert git_calls(cli)
    assert "\x1b[" not in cli.logged.stderr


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

    # `--if-old`: not again within 12 hours
    for hours, folder, is_old in ((11, "repo", False), (11, ".", False), (13, "repo", True), (13, ".", True)):
        fetched_at = time.time() - hours * 3600
        os.utime("repo/.git/FETCH_HEAD", (fetched_at, fetched_at))
        cli.run(f"-vv f --if-old {folder}")
        assert cli.succeeded
        assert ("/repo fetch --all --prune\n" in cli.logged.stderr) == is_old

    # A failed fetch: in full for one checkout, short on a workspace row, exit code 1
    repos.work.remote("set-url", "origin", "missing.git")
    cli.run("f repo")
    assert cli.failed
    assert stdout_lines(cli)[:2] == ["main ↓3", "fetch failed: 'missing.git' does not appear to be a git repository"]
    assert "fatal: 'missing.git' does not appear to be a git repository" in stdout_lines(cli)
    assert "Please make sure you have the correct access rights" in stdout_lines(cli)

    Path("repo/new.txt").touch()
    cli.run("f --short --if-old repo")  # One line, for a checkout too. Tried again, though it was just now: that one failed.
    assert cli.failed
    assert stdout_lines(cli) == ["main ↓3  ?1  fetch failed: 'missing.git' does not appear to be a git repository"]
    cli.run("status --short repo")
    assert cli.succeeded
    assert stdout_lines(cli) == ["main ↓3  ?1"]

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
    assert lines[0] == "  bar-baz  main      pulled ↓-"
    assert lines[1].startswith(" detached  @")
    assert lines[1].endswith("can't pull: HEAD detached")
    assert lines[2] == "      foo  main      pulled ↓1"
    assert lines[3] == "no-remote  main      can't pull: no upstream"  # No upstream: no fetch age
    assert foo.run_git("rev-parse", "HEAD") == foo.run_git("rev-parse", "origin/main")
    assert detached.current_branch == ""


def test_pull_with_untracked_files(cli, git):
    repos = git.seeded_set("repo")
    repo = repos.work
    repo.run_git("config", "status.showUntrackedFiles", "no")
    repo.write_file("TODO.md", "mine")
    repos.seed.commit_file("other", "theirs", "Unrelated")
    repos.seed.push()
    cli.run("pull repo")
    assert cli.succeeded
    assert stdout_lines(cli) == ["main  ?1  pulled ↓1", " ? TODO.md"]
    assert (repo.cwd / "other").exists()

    head = repo.run_git("rev-parse", "HEAD")
    repos.seed.commit_file("TODO.md", "theirs", "Collision")
    repos.seed.push()
    cli.run("pull repo")
    assert cli.failed
    assert "would be overwritten" in cli.logged.stdout
    assert repo.run_git("rev-parse", "HEAD") == head
    assert (repo.cwd / "TODO.md").read_text() == "mine\n"


def test_pull_with_changes_in_submodule(cli, git):
    repos = git.seeded_set("repo")
    repo = repos.work
    repo.run_git("-c", "protocol.file.allow=always", "submodule", "add", repos.remote_url, "sub")
    repo.commit("Add sub")
    repo.push()
    repos.seed.run_git("pull", "--ff-only")
    repos.seed.commit_file("other", "theirs", "Unrelated")
    repos.seed.push()
    repo.write_file("sub/tags", "generated")
    cli.run("pull repo")
    assert cli.succeeded
    assert stdout_lines(cli) == ["main  ?1  pulled ↓1", " ? sub"]  # As `git status --short` shows it

    repo.write_file("sub/README.md", "edited")
    cli.run("pull repo")
    assert cli.failed
    assert stdout_lines(cli)[-1] == "can't pull: pending changes"

    repo.run_git("config", "submodule.sub.ignore", "dirty")  # The user's choice, followed as `git status` and `git pull` do
    cli.run("pull repo")
    assert cli.succeeded
    assert LocalWork.lost(repo.cwd) == ["1 uncommitted change"]  # Still there to lose, were the checkout removed


def test_pull_refusals(cli, git, monkeypatch):
    repos = git.seeded_set("repo")
    repo = repos.work
    repo.add_file("scratch.txt", "pending")
    cli.run("pull repo")
    assert cli.failed
    assert stdout_lines(cli)[-1] == "can't pull: pending changes"

    repo.run_git("rm", "-f", "scratch.txt")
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
    with minutes_later(monkeypatch, 1):
        repos.seed.run_git("commit", "--amend", "-m", "Rewritten")

    repos.seed.push("--force")
    cli.run("pull repo")
    assert cli.failed
    assert "can't pull: diverged" in stdout_lines(cli)
    assert "fatal: Not possible to fast-forward, aborting." in stdout_lines(cli)
    assert repo.run_git("rev-parse", "HEAD") == head

    # The pull fetched: now `mgit` knows the branch diverged, the same commit on both sides, rewritten upstream
    cli.run("pull repo")
    assert cli.failed
    assert stdout_lines(cli) == ["main (+2) ↑1 ↓1 force-pushed", "can't pull: upstream force-pushed"]


def test_rewrites(cli, git, monkeypatch):
    repos = git.seeded_set("repo")
    repo = repos.work

    # Pushed, then amended: rewritten here
    repo.commit_file("fix.txt", "fix", "Fix")
    repo.push()
    repo.add_file("fix.txt", "better fix")
    with minutes_later(monkeypatch, 1):
        repo.run_git("commit", "--amend", "--no-edit")

    cli.run("pull repo")
    assert cli.failed
    assert stdout_lines(cli) == ["main ↑1 ↓1 amended", "can't pull: amended after push"]

    # More than an amend
    with minutes_later(monkeypatch, 2):
        repo.commit_file("more.txt", "more", "More")

    cli.run("b repo")
    assert stdout_lines(cli)[0].startswith("main  ↑2 ↓1 rewritten")

    # Someone pushed on top of the original: a force-push would drop their commit
    repos.seed.run_git("pull")
    with minutes_later(monkeypatch, 3):
        repos.seed.commit_file("other.txt", "other", "Other")

    repos.seed.push()
    repo.run_git("fetch")
    cli.run("pull repo")
    assert cli.failed
    assert stdout_lines(cli) == ["main ↑2 ↓2 tangled", "can't pull: tangled: one side rewrote what the other built on"]

    # Diverged with no rewrite: no word
    repo.run_git("reset", "--hard", "origin/main")
    with minutes_later(monkeypatch, 4):
        repo.commit_file("local.txt", "local", "Local")

    with minutes_later(monkeypatch, 5):
        repos.seed.commit_file("upstream.txt", "upstream", "Upstream")

    repos.seed.push()
    repo.run_git("fetch")
    cli.run("pull repo")
    assert cli.failed
    assert stdout_lines(cli) == ["main ↑1 ↓1", "can't pull: local commits"]

    # Upstream force-pushed after a local commit on top of the original: tangled the other way
    repo.run_git("reset", "--hard", "origin/main")
    with minutes_later(monkeypatch, 6):
        repo.commit_file("local.txt", "local", "Local")

    with minutes_later(monkeypatch, 7):
        repos.seed.run_git("commit", "--amend", "-m", "Upstream, reworded")

    repos.seed.push("--force")
    repo.run_git("fetch")
    cli.run("repo")
    assert stdout_lines(cli) == ["main ↑2 ↓1 tangled"]


def test_signed_commits(cli, git, monkeypatch):
    """With `log.showSignature`, `git log` says what it makes of each signature, in the middle of what mgit reads"""
    signer = Path("sign.sh").absolute()  # Called to sign, then to verify: shown is what it says on stderr
    signer.write_text("#!/bin/sh\ncat > /dev/null\necho '[GNUPG:] SIG_CREATED ' >&2\necho '-----BEGIN PGP SIGNATURE-----'\n")
    signer.chmod(0o755)
    repo = git.seeded("repo")
    for key, value in (("gpg.program", signer), ("commit.gpgsign", "true"), ("log.showSignature", "true")):
        repo.run_git("config", key, str(value))

    repo.commit_file("fix.txt", "fix", "Fix")
    repo.push()
    with minutes_later(monkeypatch, 1):
        repo.run_git("commit", "--amend", "--no-edit")

    assert repo.run_git("log", "-1") != repo.run_git("log", "-1", "--no-show-signature")
    cli.run("repo")
    assert cli.succeeded
    assert stdout_lines(cli) == ["main ↑1 ↓1 amended"]

    repo.write_file("fix.txt", "later")
    repo.run_git("stash", "push", "-m", "Later")
    cli.run("pending repo")
    oid = repo.run_git("rev-parse", "--short", "HEAD")
    assert stdout_lines(cli) == [" stash@{0} On main: Later", f" ↑ {oid} Fix"]


def test_main(cli, git):
    repo = git.seeded("repo")
    repo.branch("master")
    repo.push("origin", "master")
    repo.run_git("remote", "set-head", "origin", "--delete")  # Without `origin/HEAD`: `main` over `master`
    repo.checkout("-b", "feature")

    # Cleanup verdicts are computed only for the snapshot shown, after the checkout
    cli.run("-vv m repo")
    assert cli.succeeded
    assert stdout_lines(cli) == ["main (+2†)  switched to main"]
    assert repo.current_branch == "main"
    assert sum("--merged=" in call for call in git_calls(cli)) == 1

    cli.run("m repo")
    assert cli.succeeded
    assert stdout_lines(cli) == ["main (+2†)  already on default branch"]

    # A file with the fallback name is never a branch, even when git checkout would restore it.
    other = git.init("other", initial_branch="dev")
    other.commit_file("main", "original", "Add main")
    other.write_file("main", "mine")
    cli.run("m other")
    assert cli.failed
    assert (other.cwd / "main").read_text() == "mine\n"

    other.checkout("--orphan", "fresh")
    cli.run("pending other")
    assert "Add main" in cli.logged  # Unborn HEAD doesn't hide the work on dev


def test_speed_up(cli, git, monkeypatch):
    # Thresholds made tiny: a few branches and one file make a checkout worth speeding up
    monkeypatch.setattr(Tuning, "loose_refs_min", 4)
    monkeypatch.setattr(Tuning, "graph_refs_min", 4)
    monkeypatch.setattr(Tuning, "cache_files_min", 1)
    monkeypatch.setattr(TunePlan, "probe", ("--version",))  # The real one takes ~6 s
    repo = git.seeded("repo")  # `repo-seed` next to it: 2 refs, 1 file
    for branch in ("a", "b", "c"):
        repo.branch(branch)

    git_dir = repo.cwd / ".git"
    repo.run_git("config", "core.untrackedCache", "false")  # Turned off on purpose: left alone
    cli.run("-v repo")
    assert cli.succeeded
    assert stdout_lines(cli) == ["main (+3†)  ⎈"]
    assert "⎈ mgit upkeep speed-up would help repo: 5 loose refs, no commit-graph for 5 refs\n" in cli.logged.stderr

    repo.run_git("config", "--unset", "core.untrackedCache")
    cli.run("-v .")  # A workspace: a hint for each checkout showing `⎈`
    assert cli.succeeded
    assert stdout_lines(cli) == ["     repo  ⎈ main +3†", "repo-seed  ⎈ main"]
    hints = [line for line in cli.logged.stderr.splitlines() if line.startswith("⎈")]
    assert hints == [
        "⎈ mgit upkeep speed-up would help repo: 5 loose refs, no commit-graph for 5 refs, no untracked cache for 1 files",
        "⎈ mgit upkeep speed-up would help repo-seed: no untracked cache for 1 files",
    ]

    cli.run("upkeep speed-up .")  # A workspace: a report per checkout, in name order
    assert cli.succeeded
    assert stdout_lines(cli) == [
        "repo:",
        "  $ git pack-refs --all",
        "    └ 5 loose refs packed",
        "  $ git commit-graph write --reachable",
        "    └ commit-graph written, for 5 refs",
        "  $ git --version",  # The probe, `update-index --test-untracked-cache` for real
        "    └ folder mtimes reliable",
        "  $ git config core.untrackedCache true",
        "    └ untracked cache on, for 1 files",
        "repo-seed:",
        "  $ git --version",
        "    └ folder mtimes reliable",
        "  $ git config core.untrackedCache true",
        "    └ untracked cache on, for 1 files",
    ]
    assert not list((git_dir / "refs" / "heads").iterdir())
    assert (git_dir / "objects" / "info" / "commit-graph").exists()
    assert repo.run_git("config", "core.untrackedCache") == "true"
    for branch in ("main", "a", "b", "c"):  # Every branch still there
        assert repo.has_branch(branch)

    cli.run("repo")
    assert stdout_lines(cli) == ["main (+3†)"]  # No more `⎈`
    assert b"UNTR" in (git_dir / "index").read_bytes()  # The untracked cache, built by `status`

    cli.run("upkeep speed-up .")  # Checkouts with nothing to speed up: only counted
    assert cli.succeeded
    assert stdout_lines(cli) == ["2 checkouts had nothing to speed up"]

    # Folder mtimes can't be trusted: the untracked cache gets turned off, the `⎈` goes
    repo.run_git("config", "--unset", "core.untrackedCache")
    monkeypatch.setattr(TunePlan, "probe", ("rev-parse", "--verify", "--quiet", "nope"))
    cli.run("upkeep speed-up repo")
    assert cli.succeeded
    assert stdout_lines(cli) == [
        "$ git rev-parse --verify --quiet nope",
        "  └ folder mtimes unreliable",
        "$ git config core.untrackedCache false",
        "  └ untracked cache off",
    ]
    assert repo.run_git("config", "core.untrackedCache") == "false"

    cli.run("upkeep speed-up repo")
    assert cli.succeeded
    assert stdout_lines(cli) == ["nothing to speed up"]

    # A failing command: said, with git's message, and the exit code tells
    for branch in ("d", "e", "f", "g"):
        repo.branch(branch)

    repo.run_git("config", "core.packedRefsTimeout", "0")  # Else git waits 1 s for the lock
    lock = git_dir / "packed-refs.lock"
    lock.touch()
    cli.run("upkeep speed-up repo")
    assert cli.failed
    assert stdout_lines(cli)[:2] == ["$ git pack-refs --all", f"  └ failed: Unable to create '{lock}': File exists"]
