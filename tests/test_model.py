from __future__ import annotations

import logging
import os
import shutil
import signal
import sys
import threading
import time
from pathlib import Path

import pytest

from mgit.git import Git, git_executable, GitPrompted, GitRun, MgitError, required, short_path
from mgit.model import (
    Absorbed,
    BranchActivity,
    Change,
    Checkout,
    FileChange,
    find_target,
    Freshness,
    Head,
    Refs,
    Stage,
    Upstream,
    Workspace,
    Worktree,
)


def test_short_path():
    home = Path.home()
    assert short_path(home) == "~"
    assert short_path(home / "projects" / "mgit") == "~/projects/mgit"
    assert short_path("/not/home") == "/not/home"


def test_required():
    assert required("", "never raised") == ""  # Only `None` stops: an internal error, in place of an `assert`
    with pytest.raises(MgitError, match="internal error: no foo"):
        required(None, "no foo")


def test_git_executable(tmp_path, monkeypatch):
    # Elsewhere than macOS, or a git found on PATH other than the shim: as found
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(shutil, "which", lambda _: "/usr/bin/git")
    assert uncached_git_executable() == "/usr/bin/git"
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(shutil, "which", lambda _: "/opt/homebrew/bin/git")
    assert uncached_git_executable() == "/opt/homebrew/bin/git"

    # The macOS shim: the git of the active developer dir, when it's there
    monkeypatch.setattr(shutil, "which", lambda _: "/usr/bin/git")
    monkeypatch.setenv("DEVELOPER_DIR", str(tmp_path))
    assert uncached_git_executable() == "/usr/bin/git"
    git_path = tmp_path / "usr" / "bin" / "git"
    git_path.parent.mkdir(parents=True)
    git_path.write_text("#!/bin/sh\n")
    git_path.chmod(0o755)
    assert uncached_git_executable() == str(git_path)


def uncached_git_executable() -> str:
    git_executable.cache_clear()
    try:
        return git_executable()

    finally:
        git_executable.cache_clear()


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


def error_of(stderr: str) -> str | None:
    return GitRun(("fetch",), 128, "", stderr).error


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

    # The short form is the line saying why, rather than git's generic "something failed" lines
    remote_failure = (
        "fatal: Could not read from remote repository.\n\nPlease make sure you have the correct access rights\nand the repository exists.\n"
    )
    assert error_of(f"git@github.com: Permission denied (publickey).\n{remote_failure}") == "git@github.com: Permission denied (publickey)"
    assert error_of(f"ssh: Could not resolve hostname nowhere: nodename nor servname provided\n{remote_failure}") == (
        "Could not resolve hostname nowhere: nodename nor servname provided"
    )
    assert error_of(remote_failure) == "Could not read from remote repository"  # Nothing better to say
    not_found = "remote: Repository not found.\nfatal: repository 'https://x/y.git/' not found\n"
    assert error_of(not_found) == "repository 'https://x/y.git/' not found"

    with pytest.raises(MgitError) as exc:
        g.output("rev-parse", "--verify", "no-such-ref")
    assert exc.value.exit_code == 1
    assert exc.value.message == "git rev-parse --verify no-such-ref failed:\nfatal: Needed a single revision"

    with pytest.raises(MgitError, match="not a git repository"):
        Git(repo.cwd.parent).lines("status")


def git_calls(caplog) -> list[str]:
    """git commands run so far (from the debug log `-vv` shows), without the `git -C <path>` prefix"""
    return [r.getMessage().split(" ", 3)[3] for r in caplog.records if r.getMessage().startswith("git -C ")]


def test_refs_seeded_clone(cli, git, caplog):  # noqa: ARG001
    repos = git.seeded_set()
    repos.seed.checkout("-b", "feature/x")
    repos.seed.commit_file("x.txt", "x", "Add x")
    repos.seed.push("origin", "feature/x")
    work = repos.work
    work.run_git("fetch")
    work.checkout("-b", "topic")
    work.push("-u", "origin", "topic")
    work.push("origin", "--delete", "topic")
    work.run_git("fetch", "--prune")
    work.branch("local-only")
    work.branch("-u", "main", "local-only")

    caplog.set_level(logging.DEBUG, logger="mgit")
    refs = Refs(Git(work.cwd))
    assert git_calls(caplog) == [f"for-each-ref --format={'%09'.join(f'%({f})' for f in Refs.fields)} refs/heads/ refs/remotes/"]
    assert refs.head == Head("topic", refs.refs["refs/heads/topic"].oid)
    assert not refs.head.is_detached
    assert not refs.head.is_unborn
    assert refs.remote_heads == {"origin": "main"}
    assert refs.default_branch == "main"
    assert refs.base == refs.ref("refs/remotes/origin/main")
    assert list(refs.branches) == ["local-only", "main", "topic"]
    assert refs.current is refs.branch("topic")
    assert refs.branch(None) is None
    assert refs.branch("feature/x") is None  # Remote refs nobody tracks stay plain refs
    assert sorted(refs.refs) == [
        "refs/heads/local-only",
        "refs/heads/main",
        "refs/heads/topic",
        "refs/remotes/origin/feature/x",
        "refs/remotes/origin/main",
    ]

    feature = refs.remote_ref("feature/x")
    assert feature
    assert (feature.name, feature.remote, feature.branch, feature.is_local) == ("origin/feature/x", "origin", "feature/x", False)

    main = refs.branch("main")
    assert main
    assert (main.ref.name, main.ref.remote, main.ref.branch, main.ref.is_local) == ("main", None, "main", True)
    assert main.is_default
    assert main.protected
    assert not main.is_current
    assert main.upstream
    assert main.upstream == Upstream("origin", "main", refs.remote_ref("main"))
    assert not main.upstream.gone

    topic = refs.branch("topic")
    assert topic
    assert topic.is_current
    assert not topic.is_default
    assert not topic.protected
    assert topic.upstream
    assert topic.upstream == Upstream("origin", "topic", None)
    assert topic.upstream.gone

    # Upstream on a local branch: remote `.`, tracked by the local ref
    local_only = refs.branch("local-only")
    assert local_only
    assert local_only.upstream == Upstream(".", "main", main.ref)


def test_refs_without_remote(cli, git, caplog):  # noqa: ARG001
    repo = git.init("repo", initial_branch="master")
    repo.branch("topic")
    refs = Refs(Git(repo.cwd))
    assert refs.remote_heads == {}
    assert refs.default_branch == "master"
    master = refs.branch("master")
    assert master
    assert master.upstream is None
    assert master.protected
    assert refs.base == master.ref
    assert refs.remote_ref("master") is None

    # Detached `HEAD`: one more git call, for the commit
    repo.checkout("--detach")
    caplog.set_level(logging.DEBUG, logger="mgit")
    caplog.clear()
    refs = Refs(Git(repo.cwd))
    assert git_calls(caplog)[1:] == ["rev-parse --verify --quiet HEAD"]
    assert refs.head == Head(None, master.ref.oid)
    assert refs.head.is_detached
    assert refs.current is None

    # Orphan branch: unborn, while other branches exist
    caplog.clear()
    repo.checkout("--orphan", "fresh")
    refs = Refs(Git(repo.cwd))
    assert git_calls(caplog)[1:] == ["rev-parse --verify --quiet HEAD", "symbolic-ref --short HEAD"]
    assert refs.head == Head("fresh", None)
    assert refs.head.is_unborn
    assert refs.current is None
    assert list(refs.branches) == ["master", "topic"]


def test_refs_empty_repo(cli, git):  # noqa: ARG001
    repo = git.init("repo", initial_branch="trunk", include_readme=False)
    refs = Refs(Git(repo.cwd))
    assert refs.head == Head("trunk", None)
    assert refs.branches == {}
    assert refs.refs == {}
    assert refs.default_branch == "main"
    assert refs.base is None


def test_branch_activity(cli, git, monkeypatch):  # noqa: ARG001
    assert BranchActivity.parse("10", "[ahead 1, behind 2]", "3 4", "a\tb") == BranchActivity(10, "a\tb", 1, 2, 3, 4)
    assert BranchActivity.parse("10", "[gone]", "", "subject") == BranchActivity(10, "subject")
    assert BranchActivity.parse("10", "[behind 5]", "0 5", "") == BranchActivity(10, "", 0, 5, 0, 5)

    work = git.seeded("work")
    work.checkout("-b", "topic")
    work.commit_file("topic.txt", "topic", "Topic\twork")
    refs = Refs(Git(work.cwd))
    topic = refs.branch("topic")
    assert topic
    assert topic.activity
    assert topic.activity.subject == "Topic\twork"
    assert (topic.activity.ahead, topic.activity.unmerged, topic.activity.base_behind) == (0, 1, 0)

    # Older git, without `%(ahead-behind:)`: no distance from the base, the rest still shows
    real = Refs._activity_run
    monkeypatch.setattr(Refs, "_activity_run", lambda self, distance: real(self, "%(no-such-atom)" if distance else ""))
    refs = Refs(Git(work.cwd))
    topic = refs.branch("topic")
    assert topic
    assert topic.activity
    assert topic.activity.subject == "Topic\twork"
    assert topic.activity.unmerged is None


def cleanup_state(refs: Refs) -> dict[str, str]:
    """Compact view of each local branch's cleanup: `merged` or `squashed`, plus `+upstream` when the upstream goes too"""
    result = {}
    for name, branch in refs.branches.items():
        cleanup = branch.cleanup
        if cleanup is None:
            result[name] = "keep"

        else:
            state = "squashed" if cleanup.squashed else "merged"
            if cleanup.upstream:
                state += f" +{cleanup.upstream.remote}/{cleanup.upstream.branch}"

            result[name] = state

    return result


def test_cleanup(cli, git, caplog):  # noqa: ARG001
    repos = git.seeded_set()
    seed, work = repos.seed, repos.work

    # `merged`: merged with a merge commit, `squashed`: squash-merged, `ahead`: someone pushed more after the squash
    for name in ("merged", "squashed", "ahead", "open", "gone"):
        work.checkout("-b", name, "main")
        work.commit_file(f"{name}.txt", name, f"Add {name}")
        work.push("-u", "origin", name)

    seed.run_git("fetch")
    seed.run_git("merge", "--no-ff", "-m", "Merge merged", "origin/merged")
    for name in ("squashed", "ahead", "gone"):
        seed.run_git("merge", "--squash", f"origin/{name}")
        seed.commit(f"Squash {name}")

    seed.push("origin", "main")
    seed.push("origin", "--delete", "gone")
    seed.checkout("-b", "ahead", "origin/ahead")
    seed.commit_file("ahead2.txt", "more", "More on ahead")
    seed.push("origin", "ahead")

    # `fresh`: no commit of its own, `tracks-main`: upstream is the default branch, `local-up`: upstream is local `main`
    work.checkout("main")
    work.run_git("pull")
    work.run_git("fetch", "--prune")
    work.branch("fresh")
    work.branch("--track", "tracks-main", "origin/main")
    work.branch("--track", "local-up", "main")
    work.checkout("open")

    caplog.set_level(logging.DEBUG, logger="mgit")
    caplog.clear()
    refs = Refs(Git(work.cwd))
    assert refs.cleanup
    assert refs.cleanup.base == refs.remote_ref("main")
    assert len(git_calls(caplog)) == 1  # Verdicts are computed only when asked for

    assert cleanup_state(refs) == {
        "ahead": "keep",  # Local is squashed, but the remote got more commits since
        "fresh": "merged",
        "gone": "squashed",  # Upstream already deleted: only the local branch goes
        "local-up": "merged",  # A local upstream isn't deleted
        "main": "keep",  # Protected
        "merged": "merged +origin/merged",
        "open": "keep",
        "squashed": "squashed +origin/squashed",
        "tracks-main": "keep",  # Upstream is the default branch: never deleted, so the branch is kept
    }

    # One `--merged`, one `merge-tree` per distinct commit it didn't list: `squashed` and its upstream share theirs
    calls = git_calls(caplog)[1:]
    assert calls[0] == "for-each-ref --merged=refs/remotes/origin/main --format=%(objectname) refs/heads/ refs/remotes/"
    by_command: dict[str, list[str]] = {}
    for call in calls[1:]:
        by_command.setdefault(call.split()[0], []).append(call.split()[-1])

    assert sorted(by_command["merge-tree"]) == [
        "refs/heads/ahead",
        "refs/heads/gone",
        "refs/heads/open",
        "refs/heads/squashed",
        "refs/remotes/origin/ahead",
    ]
    assert list(by_command) == ["merge-tree"]  # No conflicts: no `git cherry` needed

    # Verdicts are cached: asking again runs nothing
    caplog.clear()
    assert cleanup_state(refs)["squashed"] == "squashed +origin/squashed"
    assert git_calls(caplog) == []

    squashed = refs.branch("squashed")
    assert squashed
    assert refs.cleanup.absorbed(squashed.ref) is Absorbed.SQUASHED
    merged = refs.branch("merged")
    assert merged
    assert refs.cleanup.absorbed(merged.ref) is Absorbed.MERGED

    # Remote deletion leased on the oid seen at fetch time
    assert squashed.cleanup
    upstream_ref = refs.remote_ref("squashed")
    assert upstream_ref
    oid = upstream_ref.oid
    assert squashed.cleanup.remote_command == (
        "push",
        f"--force-with-lease=refs/heads/squashed:{oid}",
        "--delete",
        "origin",
        "refs/heads/squashed",
    )
    assert squashed.cleanup.local_command == ("branch", "--delete", "--force", "squashed")
    fresh = refs.branch("fresh")
    assert fresh
    assert fresh.cleanup
    assert fresh.cleanup.remote_command is None
    assert fresh.cleanup.local_command == ("branch", "--delete", "--force", "fresh")


def test_cleanup_without_remote(cli, git):  # noqa: ARG001
    repo = git.init("repo")
    repo.checkout("-b", "topic")
    repo.commit_file("t.txt", "t", "Add t")
    repo.checkout("main")
    repo.branch("fresh")
    refs = Refs(Git(repo.cwd))
    assert refs.cleanup
    assert refs.cleanup.base == refs.ref("refs/heads/main")  # The local default branch, without `origin`
    assert cleanup_state(refs) == {"fresh": "merged", "main": "keep", "topic": "keep"}

    repo.run_git("merge", "--squash", "topic")
    repo.commit("Squash topic")
    assert cleanup_state(Refs(Git(repo.cwd))) == {"fresh": "merged", "main": "keep", "topic": "squashed"}

    # Without a base, nothing is cleanable
    empty = git.init("empty", include_readme=False)
    refs = Refs(Git(empty.cwd))
    assert refs.cleanup is None


def test_worktree_gone_upstream_and_spaces(cli, git, caplog):  # noqa: ARG001
    # Scratch case for bugs 1 and 3: paths with spaces were cut, a gone upstream didn't show
    work = git.seeded()
    work.checkout("-b", "topic")
    work.push("-u", "origin", "topic")
    work.push("origin", "--delete", "topic")
    work.run_git("fetch", "--prune")
    work.add_file("my file.txt", "staged")
    work.write_file("other new.txt", "untracked")

    caplog.set_level(logging.DEBUG, logger="mgit")
    caplog.clear()
    worktree = Worktree(Git(work.cwd))
    assert git_calls(caplog) == ["status --porcelain=v2 --branch -z"]
    assert worktree.changes == [FileChange("my file.txt", "A."), FileChange("other new.txt", "??")]
    assert worktree.counts == {Change.ADDED: 1, Change.UNTRACKED: 1}
    assert not worktree.is_clean
    assert worktree.upstream == "origin/topic"
    assert worktree.gone
    assert worktree.ahead_behind is None
    assert (worktree.ahead, worktree.behind) == (0, 0)


def test_worktree_changes(cli, git):  # noqa: ARG001
    repo = git.init("repo")
    for name in ("conflict.txt", "edited.txt", "gone.txt", "old name.txt", "staged then gone.txt"):
        repo.add_file(name, name)

    repo.commit("Add files")
    repo.checkout("-b", "other")
    repo.commit_file("conflict.txt", "other side", "Other side")
    repo.checkout("main")
    repo.commit_file("conflict.txt", "main side", "Main side")
    repo.run_git("merge", "other", check=False)

    repo.write_file("edited.txt", "edited")
    (repo.cwd / "gone.txt").unlink()
    repo.run_git("mv", "old name.txt", "new name.txt")
    repo.write_file("staged then gone.txt", "edited")
    repo.add("staged then gone.txt")
    (repo.cwd / "staged then gone.txt").unlink()
    repo.add_file("café [x].txt", "added")
    repo.write_file("café [x].txt", "added, then edited")
    repo.write_file("new dir/a.txt", "untracked")

    worktree = Worktree(Git(repo.cwd))
    assert sorted(worktree.changes, key=lambda c: c.path) == [
        FileChange("café [x].txt", "AM"),
        FileChange("conflict.txt", "UU", conflicted=True),
        FileChange("edited.txt", ".M"),
        FileChange("gone.txt", ".D"),
        FileChange("new dir/", "??"),
        FileChange("new name.txt", "R.", origin="old name.txt"),
        FileChange("staged then gone.txt", "MD"),
    ]
    assert {c.path: c.kind for c in worktree.changes} == {
        "café [x].txt": Change.ADDED,
        "conflict.txt": Change.CONFLICTED,
        "edited.txt": Change.MODIFIED,
        "gone.txt": Change.DELETED,
        "new dir/": Change.UNTRACKED,
        "new name.txt": Change.RENAMED,
        "staged then gone.txt": Change.DELETED,
    }
    assert {c.path: c.stage for c in worktree.changes} == {
        "café [x].txt": Stage.PARTIAL,  # Added, then edited
        "conflict.txt": None,
        "edited.txt": Stage.UNSTAGED,
        "gone.txt": Stage.UNSTAGED,
        "new dir/": None,
        "new name.txt": Stage.STAGED,
        "staged then gone.txt": Stage.PARTIAL,
    }
    assert list(worktree.counts.items()) == [
        (Change.ADDED, 1),
        (Change.MODIFIED, 1),
        (Change.RENAMED, 1),
        (Change.DELETED, 2),
        (Change.UNTRACKED, 1),
        (Change.CONFLICTED, 1),
    ]
    assert worktree.upstream is None
    assert not worktree.gone


def test_worktree_unborn(cli, git):  # noqa: ARG001
    repo = git.init("repo", include_readme=False)
    repo.write_file("README.md", "hello")
    worktree = Worktree(Git(repo.cwd))
    assert worktree.changes == [FileChange("README.md", "??")]
    assert worktree.upstream is None


def test_checkout_snapshot(cli, git, caplog):  # noqa: ARG001
    repos = git.seeded_set()
    checkout = Checkout(repos.work.cwd)
    assert checkout.name == "work"
    assert checkout.git_dirs == [repos.work.cwd / ".git"]

    # Parts are read on first access, once per snapshot
    caplog.set_level(logging.DEBUG, logger="mgit")
    caplog.clear()
    snapshot = checkout.snapshot
    assert git_calls(caplog) == []
    assert snapshot.freshness == Freshness(None)  # A fresh clone has no `FETCH_HEAD`
    assert snapshot.freshness.age is None
    assert snapshot.refs is snapshot.refs
    assert snapshot.worktree is snapshot.worktree
    assert checkout.snapshot is snapshot
    assert [c.split()[0] for c in git_calls(caplog)] == ["for-each-ref", "status"]
    assert snapshot.worktree.behind == 0

    # Scratch case "fetch shows behind": a fetch drops the snapshot, the next one sees what it brought
    for i in range(3):
        repos.seed.commit_file(f"s{i}.txt", "s", f"Seed {i}")

    repos.seed.push()
    run = checkout.fetch()
    assert run.ok
    assert checkout.snapshot is not snapshot
    snapshot = checkout.snapshot
    assert snapshot.worktree.behind == 3
    assert snapshot.freshness.age is not None
    assert snapshot.freshness.age < 60

    # A failed fetch drops the snapshot too, and still touches `FETCH_HEAD` (docs/git-reads.md)
    repos.work.remote("set-url", "origin", str(repos.work.cwd.parent / "no-such-repo"))
    fetch_head = repos.work.cwd / ".git" / "FETCH_HEAD"
    os.utime(fetch_head, (1000, 1000))
    run = checkout.fetch()
    assert not run.ok
    assert "does not appear to be a git repository" in str(run.error)
    assert checkout.snapshot is not snapshot
    assert checkout.snapshot.freshness.fetched_at != 1000
    repos.work.remote("set-url", "origin", repos.remote_url)

    # Freshness is re-read with each snapshot
    long_ago = time.time() - 13 * 3600
    os.utime(fetch_head, (long_ago, long_ago))
    assert checkout.snapshot.freshness.fetched_at != fetch_head.stat().st_mtime  # Still the old snapshot
    checkout.checkout("main")
    freshness = checkout.snapshot.freshness
    assert freshness.fetched_at == fetch_head.stat().st_mtime
    assert freshness.age
    assert freshness.age > 13 * 3600 - 60

    # Pull fast-forwards, and drops the snapshot
    snapshot = checkout.snapshot
    assert checkout.pull().ok
    assert checkout.snapshot is not snapshot
    assert checkout.snapshot.worktree.ahead_behind == (0, 0)

    # A diverged branch isn't pulled: nothing is touched
    repos.seed.commit_file("s.txt", "s", "Seed again")
    repos.seed.push()
    repos.work.commit_file("w.txt", "w", "Work")
    checkout.fetch()
    head = checkout.snapshot.refs.head
    run = checkout.pull()
    assert not run.ok
    assert "Not possible to fast-forward" in str(run.detail)
    assert checkout.snapshot.refs.head == head
    assert checkout.snapshot.worktree.ahead_behind == (1, 1)

    # Checking out a branch that doesn't exist fails, and drops the snapshot all the same
    snapshot = checkout.snapshot
    run = checkout.checkout("no-such-branch")
    assert not run.ok
    assert checkout.snapshot is not snapshot


def test_checkout_delete(cli, git):  # noqa: ARG001
    repos = git.seeded_set()
    seed, work = repos.seed, repos.work
    for name in ("raced", "squashed"):
        work.checkout("-b", name, "main")
        work.commit_file(f"{name}.txt", name, f"Add {name}")
        work.push("-u", "origin", name)
        seed.run_git("fetch")
        seed.run_git("merge", "--squash", f"origin/{name}")
        seed.commit(f"Squash {name}")

    seed.push("origin", "main")
    work.checkout("main")
    checkout = Checkout(work.cwd)
    checkout.fetch()

    # Upstream deleted first, then the local branch
    refs = checkout.snapshot.refs
    squashed = refs.branch("squashed")
    assert squashed
    assert squashed.cleanup
    run = checkout.delete(squashed.cleanup)
    assert run.ok
    assert run.args == ("branch", "--delete", "--force", "squashed")
    assert not work.has_branch("squashed")
    assert not repos.remote.run_git("branch", "--list", "squashed")
    assert checkout.snapshot.refs.branch("squashed") is None

    # Someone pushed to `raced` since the fetch: the lease refuses the remote deletion, the local branch stays
    raced = checkout.snapshot.refs.branch("raced")
    assert raced
    cleanup = raced.cleanup
    assert cleanup
    assert cleanup.upstream
    seed.checkout("-b", "raced", "origin/raced")
    seed.commit_file("more.txt", "more", "More")
    seed.push("origin", "raced")
    run = checkout.delete(cleanup)
    assert not run.ok
    assert run.args[0] == "push"
    assert run.error == "! [rejected] (delete) -> raced (stale info)"
    assert "failed to push some refs" in str(run.detail)
    assert work.has_branch("raced")
    assert repos.remote.run_git("branch", "--list", "raced")


def test_checkout_linked_worktree(cli, git):  # noqa: ARG001
    work = git.seeded()
    wt_path = work.cwd.parent / "wt"
    work.run_git("worktree", "add", "-b", "wt-branch", str(wt_path))
    main_checkout = Checkout(work.cwd)
    checkout = Checkout(wt_path)
    git_dir = (work.cwd / ".git").resolve()
    assert checkout.git_dir == git_dir / "worktrees" / "wt"
    assert checkout.git_dirs == [git_dir / "worktrees" / "wt", git_dir]
    assert checkout.snapshot.refs.head.branch == "wt-branch"
    assert checkout.snapshot.freshness.fetched_at is None

    # Remote refs are shared: a fetch from the main checkout makes the linked worktree fresh too
    assert main_checkout.fetch().ok
    assert Checkout(wt_path).snapshot.freshness.fetched_at == (git_dir / "FETCH_HEAD").stat().st_mtime

    # A broken `.git` file fails on first use
    (work.cwd.parent / "broken").mkdir()
    (work.cwd.parent / "broken" / ".git").write_text("not a gitdir line")
    broken = Checkout(work.cwd.parent / "broken")
    with pytest.raises(MgitError, match="broken: not a git checkout"):
        _ = broken.git_dir


def test_workspace(cli, git, monkeypatch):  # noqa: ARG001
    repos = git.seeded_set("ws/work")
    ws = repos.work.cwd.parent
    git.init("ws/other")
    (ws / ".hidden").mkdir()
    (ws / ".hidden" / ".git").mkdir()
    (ws / "plain-folder").mkdir()
    (ws / "some-file").write_text("not a checkout")

    # Scratch case for bug 2: a linked worktree inside another checkout, and one directly in the workspace
    outer = git.init("outer")
    repos.work.run_git("worktree", "add", "-b", "wt-branch", str(outer.cwd / "wt"))
    repos.work.run_git("worktree", "add", "-b", "linked", str(ws / "linked"))
    (outer.cwd / "wt" / "sub").mkdir()
    monkeypatch.chdir(outer.cwd / "wt" / "sub")
    target = find_target(None)
    assert isinstance(target, Checkout)
    assert target.path == outer.cwd / "wt"
    assert target.snapshot.refs.head.branch == "wt-branch"

    # A submodule is recognized too
    outer.run_git("-c", "protocol.file.allow=always", "submodule", "add", repos.remote_url, "sub")
    monkeypatch.chdir(outer.cwd / "sub")
    target = find_target(None)
    assert isinstance(target, Checkout)
    assert target.path == outer.cwd / "sub"
    assert target.git_dir == (outer.cwd / ".git" / "modules" / "sub").resolve()
    assert target.snapshot.refs.head.branch == "main"

    # Outside of any checkout: the current folder is the workspace
    monkeypatch.chdir(ws)
    target = find_target(None)
    assert isinstance(target, Workspace)
    assert [c.name for c in target.checkouts] == ["linked", "other", "work", "work-seed"]
    target = find_target(Path("work"))
    assert isinstance(target, Checkout)
    assert target.path == ws / "work"
    assert isinstance(find_target(ws.parent / "ws"), Workspace)

    with pytest.raises(MgitError, match="No folder"):
        find_target(Path("no-such-folder"))

    with pytest.raises(MgitError, match="plain-folder: no git checkouts"):
        find_target(Path("plain-folder"))


def test_workspace_run(cli, git):  # noqa: ARG001
    for name in ("c", "a", "b"):
        git.init(f"ws/{name}", initial_branch=f"branch-{name}")

    (Path("ws") / "broken").mkdir()
    (Path("ws") / "broken" / ".git").write_text("garbage")
    workspace = Workspace.scan(Path("ws").absolute())
    assert [c.name for c in workspace.checkouts] == ["a", "b", "broken", "c"]

    # Checkouts are handled at the same time: each waits for all others to have started
    barrier = threading.Barrier(len(workspace.checkouts), timeout=10)

    def current_branch(checkout: Checkout) -> str | None:
        barrier.wait()
        return checkout.snapshot.refs.head.branch

    results = list(workspace.run(current_branch))
    assert results[0] == "branch-a"
    assert results[1] == "branch-b"
    assert isinstance(results[2], MgitError)
    assert "invalid gitfile format" in results[2].message  # git's own error, for this checkout only
    assert results[3] == "branch-c"

    # `completed()` yields each result as soon as it's there: `a` waits for another one to be yielded first
    released = threading.Event()

    def held_a(checkout: Checkout) -> str:
        if checkout.name == "a":
            assert released.wait(10)

        return checkout.name

    order = []
    for index, _ in workspace.completed(held_a):
        order.append(index)
        released.set()

    assert order[0] != 0
    assert sorted(order) == [0, 1, 2, 3]


def test_git_never_prompts(cli, git, monkeypatch, auth_url):  # noqa: ARG001
    repo = git.init("repo")
    g = Git(repo.cwd)

    # No askpass helper (an IDE's terminal sets them), terminal prompts disabled
    monkeypatch.setenv("GIT_ASKPASS", "/bin/false")
    monkeypatch.setenv("SSH_ASKPASS", "/bin/false")
    env = dict(line.split("=", 1) for line in g.lines("-c", "alias.env=!env", "env") if "=" in line)
    assert env["GIT_ASKPASS"] == ""
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["SSH_ASKPASS_REQUIRE"] == "never"
    assert "SSH_ASKPASS" not in env

    # Nothing on stdin, no controlling terminal for ssh (or anything else) to ask through
    assert g.run("-c", "alias.stdin=!cat", "stdin").output == ""
    assert not g.run("-c", "alias.tty=!: </dev/tty", "tty").ok

    # A server asking for credentials: git can't ask, mgit stops right away
    with pytest.raises(GitPrompted) as exc:
        g.run("-c", "credential.helper=", "ls-remote", auth_url)

    assert exc.value.message.startswith("oops! git is asking questions, check with git directly:\n")
    assert f"ls-remote {auth_url}" in exc.value.message
    assert "terminal prompts disabled" in exc.value.message

    # ssh can't confirm an unknown host key without a terminal
    run = GitRun(("fetch",), 128, "", "Host key verification failed.\nfatal: Could not read from remote repository.\n")
    assert run.prompted
    assert not GitRun(("fetch",), 128, "", "git@github.com: Permission denied (publickey).\n").prompted


def test_git_interrupted(cli, git):  # noqa: ARG001
    # Ctrl-C reaches mgit only (git runs in its own session): git and its children are interrupted, as Ctrl-C would
    repo = git.init("repo")
    pid_file = repo.cwd.parent / "pid"

    def ctrl_c(*_):
        raise KeyboardInterrupt

    previous = signal.signal(signal.SIGALRM, ctrl_c)
    signal.setitimer(signal.ITIMER_REAL, 0.5)
    started = time.time()
    try:
        with pytest.raises(KeyboardInterrupt):
            Git(repo.cwd).run("-c", f"alias.slow=!echo $$ > {pid_file}; exec sleep 30", "slow")

    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)

    assert time.time() - started < 10
    pid = int(pid_file.read_text())
    for _ in range(50):
        try:
            os.kill(pid, 0)
            time.sleep(0.1)

        except ProcessLookupError:
            break

    else:
        pytest.fail("sleep wasn't interrupted")


def test_workspace_stops_on_prompt(cli, git):  # noqa: ARG001
    for name in ("a", "b", "c"):
        git.init(f"ws/{name}")

    workspace = Workspace.scan(Path("ws").absolute())

    def fn(checkout: Checkout) -> str:
        if checkout.name == "b":
            raise GitPrompted(GitRun(("fetch",), 128, "", "fatal: terminal prompts disabled"), checkout.path)

        return checkout.name

    with pytest.raises(GitPrompted, match="oops! git is asking questions"):
        list(workspace.run(fn))
