"""`mgit groom` keeps every guarantee listed in docs/proposed/groom.md"""

import pytest

from mgit.model import Checkout


def stdout_lines(cli) -> list[str]:
    return [line.rstrip() for line in str(cli.logged.stdout).splitlines()]


def make_stale_tracked_branch(work, branch="stale", merged=True):
    work.checkout("-b", branch)
    if not merged:
        work.commit_file(f"{branch}.txt", "still in progress", f"{branch} work")

    work.push("-u", "origin", branch)
    work.checkout("main")
    work.push("origin", "--delete", branch)
    work.checkout(branch)


def make_cleanable_remote_branch(work, branch="published", squash=False):
    work.checkout("-b", branch)
    work.commit_file(f"{branch}.txt", "completed", f"{branch} work")
    work.push("-u", "origin", branch)
    work.checkout("main")
    if squash:
        work.run_git("merge", "--squash", branch)
        work.commit(f"squash {branch}")

    else:
        work.run_git("merge", "--no-ff", branch, "-m", f"merge {branch}")

    work.push("origin", "main")
    work.checkout(branch)


def test_groom_only_deletes_the_branch_being_groomed(cli, git):
    work = git.seeded("work")
    make_stale_tracked_branch(work, branch="leave-me")
    work.checkout("main")
    make_stale_tracked_branch(work, branch="clean-me")

    cli.run("g work")
    assert cli.succeeded
    assert stdout_lines(cli) == ["main (+1†)  checked out main; up to date; deleted clean-me"]
    assert work.current_branch == "main"
    assert not work.has_branch("clean-me")
    assert work.has_branch("leave-me")

    cli.run("g work")
    assert cli.succeeded
    assert stdout_lines(cli) == ["main (+1†)  already on default branch"]
    assert work.has_branch("leave-me")


def test_groom_deletes_cleanable_local_only_current_branch(cli, git):
    work = git.seeded("work")
    work.checkout("-b", "local-only")

    cli.run("g work")
    assert cli.succeeded
    assert "deleted local-only" in cli.logged.stdout
    assert not work.has_branch("local-only")


def test_groom_on_default_branch_only_fetches_and_reports(cli, git):
    work = git.seeded("work")
    work.write_file("scratch.txt", "pending")

    cli.run("-v g work")
    assert cli.succeeded
    assert stdout_lines(cli)[0] == "main  ?1  already on default branch"
    assert "fetch --all --prune" in cli.logged.stderr
    assert work.current_branch == "main"


@pytest.mark.parametrize("squash", [False, True])
def test_groom_deletes_cleanable_current_remote_branch(cli, git, squash):
    work = git.seeded(f"work-{squash}")
    make_cleanable_remote_branch(work, squash=squash)

    cli.run(f"g {work.cwd.name}")
    assert cli.succeeded
    assert stdout_lines(cli) == ["main  checked out main; up to date; deleted origin/published; deleted published"]
    assert work.current_branch == "main"
    assert not work.has_branch("published")
    assert not work.run_git("ls-remote", "--heads", "origin", "refs/heads/published")


def make_absorbed_branch_that_main_changed_since(work, how, gone=False):
    """Branch `topic`, 2 commits, landed on main `how`, then main changed the same lines: `merge-tree` conflicts"""
    work.checkout("-b", "topic")
    work.commit_file("topic.txt", "first", "topic 1")
    work.commit_file("topic.txt", "second", "topic 2")
    work.push("-u", "origin", "topic")
    work.checkout("main")
    if how == "squash":
        work.run_git("merge", "--squash", "topic")
        work.commit("squash topic")

    else:  # Each commit, as a rebase-merge would; "partial": only the first one
        work.run_git("cherry-pick", "topic~1")
        if how != "partial":
            work.run_git("cherry-pick", "topic")

    work.commit_file("topic.txt", "revised", "revise topic")
    work.push("origin", "main")
    if gone:
        work.push("origin", "--delete", "topic")

    work.checkout("topic")


def loose_objects(work) -> str:
    return work.run_git("count-objects").split(",")[0]


@pytest.mark.parametrize("gone", [False, True])
def test_groom_deletes_squashed_branch_that_main_changed_since(cli, git, gone):
    work = git.seeded(f"work-{gone}")
    make_absorbed_branch_that_main_changed_since(work, "squash", gone=gone)

    cli.run(f"-v s {work.cwd.name}")
    assert cli.succeeded
    assert stdout_lines(cli) == ["topic †"]  # No `↑gone` when cleanable, the `†` says it all
    assert " commit-tree " in str(cli.logged)  # Squash check, with a throwaway commit...
    objects = loose_objects(work)
    cli.run(f"s {work.cwd.name}")
    assert loose_objects(work) == objects  # ... the same one on every run

    cli.run(f"g {work.cwd.name}")
    assert cli.succeeded
    deleted = "deleted topic" if gone else "deleted origin/topic; deleted topic"
    assert stdout_lines(cli) == [f"main  checked out main; up to date; {deleted}"]
    assert not work.has_branch("topic")
    assert not work.run_git("ls-remote", "--heads", "origin", "refs/heads/topic")


def test_groom_deletes_rebased_branch_that_main_changed_since(cli, git):
    work = git.seeded("work")
    make_absorbed_branch_that_main_changed_since(work, "rebase", gone=True)

    cli.run(f"-v s {work.cwd.name}")
    assert cli.succeeded
    assert stdout_lines(cli) == ["topic †"]
    assert " commit-tree " not in str(cli.logged)  # Each commit has its equivalent: no squash check needed

    cli.run(f"g {work.cwd.name}")
    assert cli.succeeded
    assert not work.has_branch("topic")


def test_groom_keeps_squashed_branch_that_main_reverted(cli, git):
    # The squash commit is on main, its revert too: a clean merge that brings the changes back, nothing to groom
    work = git.seeded("work")
    make_cleanable_remote_branch(work, branch="topic", squash=True)
    work.checkout("main")
    work.run_git("revert", "--no-edit", "HEAD")
    work.push("origin", "main")
    work.push("origin", "--delete", "topic")
    work.checkout("topic")

    cli.run(f"-v s {work.cwd.name}")
    assert cli.succeeded
    assert stdout_lines(cli) == ["topic ↑gone"]
    assert " cherry " not in str(cli.logged)  # No conflicts: `merge-tree` alone tells


def test_groom_keeps_partially_landed_branch(cli, git):
    work = git.seeded("work")
    make_absorbed_branch_that_main_changed_since(work, "partial", gone=True)

    cli.run(f"s {work.cwd.name}")
    assert cli.succeeded
    assert stdout_lines(cli) == ["topic ↑gone"]

    cli.run(f"g {work.cwd.name}")
    assert cli.failed
    assert work.has_branch("topic")


def test_groom_does_not_delete_remote_branch_that_advanced_after_fetch(cli, git, monkeypatch):
    repos = git.seeded_set("work")
    work = repos.work
    make_cleanable_remote_branch(work)
    racer = git.clone(repos.remote_url, "racer")
    racer.checkout("-b", "published", "origin/published")
    checkout = Checkout.checkout

    def advance_remote_after_checkout(self, branch):
        run = checkout(self, branch)
        racer.commit_file("late.txt", "not merged", "advance published")
        racer.push("origin", "published")
        return run

    monkeypatch.setattr(Checkout, "checkout", advance_remote_after_checkout)
    cli.run("g work")
    assert cli.failed
    assert "can't delete origin/published: ! [rejected] (delete) -> published (stale info)" in stdout_lines(cli)
    assert work.has_branch("published")
    assert work.run_git("ls-remote", "--heads", "origin", "refs/heads/published")


def test_groom_refuses_published_branch_with_unmerged_remote_work(cli, git):
    repos = git.seeded_set("work")
    work = repos.work
    work.checkout("-b", "published")
    work.push("-u", "origin", "published")
    racer = git.clone(repos.remote_url, "racer")
    racer.checkout("-b", "published", "origin/published")
    racer.commit_file("remote-only.txt", "not merged", "advance published")
    racer.push("origin", "published")

    cli.run("g work")
    assert cli.failed
    assert stdout_lines(cli)[-1] == "can't groom: origin/published can't be cleaned"
    assert work.current_branch == "published"
    assert work.has_branch("published")
    assert work.run_git("ls-remote", "--heads", "origin", "refs/heads/published")


def test_groom_refuses_pending_changes(cli, git):
    work = git.seeded("work")
    make_stale_tracked_branch(work)
    work.write_file("scratch.txt", "pending")

    cli.run("groom work")
    assert cli.failed
    assert stdout_lines(cli)[-1] == "can't groom: pending changes"
    assert work.current_branch == "stale"
    assert work.has_branch("stale")


def test_groom_refuses_uncleanable_current_branch(cli, git):
    work = git.seeded("work")
    make_stale_tracked_branch(work, branch="unmerged", merged=False)

    cli.run("g work")
    assert cli.failed
    assert stdout_lines(cli)[-1] == "can't groom: unmerged isn't merged"
    assert work.current_branch == "unmerged"
    assert work.has_branch("unmerged")

    work.checkout("--detach")
    cli.run("g work")
    assert cli.failed
    assert stdout_lines(cli)[-1] == "can't groom: not on a branch"


def test_groom_stops_on_local_commits_on_default_branch(cli, git):
    # The pull is conservative (choice 14): local commits on the default branch stop groom before any deletion
    work = git.seeded("work")
    work.commit_file("local.txt", "local", "Local work on main")
    work.checkout("--no-track", "-b", "done", "origin/main")

    cli.run("g work")
    assert cli.failed
    assert stdout_lines(cli)[-1] == "can't pull: local commits"
    assert work.current_branch == "main"
    assert work.has_branch("done")


def test_groom_stops_when_fetch_fails(cli, git):
    work = git.seeded("work")
    make_stale_tracked_branch(work)
    work.remote("set-url", "origin", "missing.git")

    cli.run("g work")
    assert cli.failed
    assert "fetch failed: 'missing.git' does not appear to be a git repository" in stdout_lines(cli)
    assert work.current_branch == "stale"
    assert work.has_branch("stale")
