"""`mgit groom` keeps every guarantee listed in docs/safety.md"""

import pytest

from mgit.git import short_path
from mgit.model import Checkout


def stdout_lines(cli) -> list[str]:
    return [line.rstrip() for line in cli.logged.stdout.splitlines()]


def dry_run_lines(cli, work) -> list[str]:
    """What `groom -n` says, having checked that it changes no branch, here or on the remote"""

    def state() -> tuple[str, ...]:
        return work.current_branch, work.run_git("for-each-ref", "refs/heads"), work.run_git("ls-remote", "origin")

    before = state()
    cli.run(f"g -n {work.cwd.name}")
    assert state() == before
    return stdout_lines(cli)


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


def test_groom_deletes_every_groomable_branch(cli, git):
    work = git.seeded("work")
    make_stale_tracked_branch(work, branch="unmerged", merged=False)
    work.checkout("main")
    make_stale_tracked_branch(work, branch="other")
    work.checkout("main")
    make_stale_tracked_branch(work, branch="current")

    cli.run("g work")
    assert cli.succeeded
    assert stdout_lines(cli) == ["main (+1)  switched to main ↓-; deleted current †, other †"]
    assert work.current_branch == "main"
    assert not work.has_branch("current")
    assert not work.has_branch("other")
    assert work.has_branch("unmerged")

    cli.run("g work")
    assert cli.succeeded
    assert stdout_lines(cli) == ["main (+1)  pulled ↓-"]


@pytest.mark.parametrize("other", ["merged", "unmerged", "in use"])
def test_groom_shared_upstream(cli, git, other):
    work = git.seeded("work")
    make_cleanable_remote_branch(work)
    work.checkout("--track", "-b", "other", "origin/published")
    if other == "unmerged":
        work.commit_file("more", "x", "more work")

    work.checkout("main")
    if other == "in use":
        work.run_git("worktree", "add", "../linked", "other")

    preview = dry_run_lines(cli, work)
    cli.run("g work")
    assert cli.succeeded is (other != "in use")
    if other == "merged":  # Deleted once on the remote, with the last branch tracking it
        assert preview == ["main (+2†)  would delete other †, published †↥"]
        assert stdout_lines(cli) == ["main  pulled ↓-; deleted other †, published †↥"]

    elif other == "unmerged":
        assert preview == ["main (+2)  nothing to groom"]

    else:
        assert stdout_lines(cli)[0] == "main (+1†)  pulled ↓-; deleted published †"
        assert "can't groom other: used by worktree" in stdout_lines(cli)[-1]

    assert work.has_branch("other") is (other != "merged")
    assert work.has_branch("published") is (other == "unmerged")
    assert bool(work.run_git("ls-remote", "origin", "refs/heads/published")) is (other != "merged")


def test_groom_on_default_branch(cli, git):
    # `published` was merged on `origin/main` only, local `main` is behind: `git branch -d` would refuse it
    # Pending changes are in the way of a pull, not of deletions
    work = git.seeded("work")
    make_cleanable_remote_branch(work)
    work.checkout("main")
    work.run_git("reset", "--hard", "HEAD~1")
    work.add_file("scratch.txt", "pending")

    cli.run("-vv g work")
    assert cli.succeeded
    assert stdout_lines(cli)[0] == "main ↓2  +1  deleted published †↥"
    assert "fetch --all --prune" in cli.logged.stderr
    assert "pull" not in cli.logged.stderr
    assert work.current_branch == "main"
    assert not work.has_branch("published")

    # Nothing in the way: already on the default branch, it gets pulled
    work.run_git("rm", "-f", "scratch.txt")
    cli.run("g work")
    assert cli.succeeded
    assert stdout_lines(cli) == ["main  pulled ↓2"]


@pytest.mark.parametrize("squash", [False, True])
def test_groom_deletes_cleanable_current_remote_branch(cli, git, squash):
    work = git.seeded(f"work-{squash}")
    make_cleanable_remote_branch(work, squash=squash)
    work.run_git("branch", "--force", "main", "main~1")  # Local `main` behind: pulled once checked out

    work.write_file("TODO.md", "keep me")
    preview = dry_run_lines(cli, work)
    if squash and not git.has_merge_tree:
        assert "nothing to groom" in preview[0]
        cli.run(f"g {work.cwd.name}")
        assert cli.succeeded
        assert work.current_branch == "published"
        assert work.run_git("ls-remote", "origin", "refs/heads/published")
        return

    assert "would delete published †↥" in preview[0]
    cli.run(f"g {work.cwd.name}")
    assert cli.succeeded
    assert (work.cwd / "TODO.md").read_text() == "keep me\n"
    pulled = 1 if squash else 2  # The squash commit, or the branch's commit and the merge
    assert stdout_lines(cli) == [f"main  ?1  switched to main ↓{pulled}; deleted published †↥", " ? TODO.md"]
    assert work.current_branch == "main"
    assert not work.has_branch("published")
    assert not work.run_git("ls-remote", "--heads", "origin", "refs/heads/published")


def test_groom_stops_before_deletion_on_untracked_collision(cli, git):
    repos = git.seeded_set("work")
    work = repos.work
    make_cleanable_remote_branch(work)
    repos.seed.run_git("pull", "--ff-only")
    repos.seed.commit_file("TODO.md", "theirs", "Collision")
    repos.seed.push()
    work.write_file("TODO.md", "mine")

    cli.run("g work")
    assert cli.failed
    assert "would be overwritten" in cli.logged.stdout
    assert (work.cwd / "TODO.md").read_text() == "mine\n"
    assert work.has_branch("published")
    assert work.run_git("ls-remote", "origin", "refs/heads/published")


def make_absorbed_branch_that_main_changed_since(work, how, gone=False):
    """Branch `topic`, 2 commits, landed on main `how`, then main changed the same lines: `merge-tree` conflicts"""
    work.checkout("-b", "topic")
    for index, word in enumerate(("first", "second"), 1):
        (work.cwd / "topic.txt").write_bytes(f"{word} café\n".encode("latin-1"))  # Not UTF-8: patches are read as bytes
        work.add("topic.txt")
        work.commit(f"topic {index}")

    work.push("-u", "origin", "topic")
    work.checkout("main")
    if how == "squash":
        work.run_git("merge", "--squash", "topic")
        work.commit("squash topic")

    else:  # Each commit, as a rebase-merge would; "partial": only the first one
        # `-x` notes where each one comes from: new commits, even within the same second (else `--merged` sees them)
        work.run_git("cherry-pick", "-x", "topic~1")
        if how != "partial":
            work.run_git("cherry-pick", "-x", "topic")

    work.commit_file("topic.txt", "revised", "revise topic")
    work.push("origin", "main")
    if gone:
        work.push("origin", "--delete", "topic")

    work.checkout("topic")


@pytest.mark.parametrize("gone", [False, True])
def test_groom_deletes_squashed_branch_that_main_changed_since(cli, git, gone):
    work = git.seeded(f"work-{gone}")
    make_absorbed_branch_that_main_changed_since(work, "squash", gone=gone)

    cli.run(f"-vv s {work.cwd.name}")
    assert cli.succeeded
    if not (git.has_merge_tree and git.has_verbatim):
        assert stdout_lines(cli) == ["topic ↑gone" if gone else "topic"]
        return

    assert stdout_lines(cli) == ["topic †"]  # No `↑gone` when cleanable, the `†` says it all
    # Squash check: the branch's changes since its fork point, as one patch, all patch-ids in one run
    assert "refs/remotes/origin/main...refs/heads/topic" in cli.logged.stderr
    assert cli.logged.stderr.count(" patch-id --verbatim") == 1
    assert cli.logged.stderr.count(" merge-tree --write-tree") == 1  # Found before any retry at earlier commits

    cli.run(f"g {work.cwd.name}")
    assert cli.succeeded
    deleted = "topic †" if gone else "topic †↥"
    assert stdout_lines(cli) == [f"main  switched to main ↓-; deleted {deleted}"]
    assert not work.has_branch("topic")
    assert not work.run_git("ls-remote", "--heads", "origin", "refs/heads/topic")


def test_groom_deletes_rebased_branch_that_main_changed_since(cli, git):
    work = git.seeded("work")
    make_absorbed_branch_that_main_changed_since(work, "rebase", gone=True)

    cli.run(f"-vv s {work.cwd.name}")
    assert cli.succeeded
    if not (git.has_merge_tree and git.has_verbatim):
        assert stdout_lines(cli) == ["topic ↑gone"]
        return

    assert stdout_lines(cli) == ["topic †"]
    assert " patch-id " in cli.logged  # Recognized by patch-ids, not by `--merged`
    assert cli.logged.stderr.count(" patch-id --verbatim") == 1  # Each commit has its equivalent

    cli.run(f"g {work.cwd.name}")
    assert cli.succeeded
    assert not work.has_branch("topic")


@pytest.mark.parametrize("how", ["squash", "rebase"])
def test_groom_deletes_updated_branch_that_main_changed_since(cli, git, how):
    # GitHub's "Update branch": main was merged into the branch before it landed
    work = git.init("work")
    work.commit_file("file", "1\n2\n3\n4\n5", "base")
    work.checkout("-b", "topic")
    work.commit_file("file", "one\n2\n3\n4\n5", "topic 1")
    work.commit_file("extra", "x", "topic 2")
    work.checkout("main")
    if how == "squash":
        work.commit_file("file", "1\n2\n3\n4\nfive", "same file")  # The merge combines both sides

    else:
        work.commit_file("other", "x", "another file")

    work.checkout("topic")
    work.run_git("merge", "--no-edit", "main")
    work.checkout("main")
    if how == "squash":
        work.run_git("merge", "--squash", "topic")
        work.commit("squash topic")

    else:
        work.run_git("cherry-pick", "-x", "topic~2", "topic~1")

    work.commit_file("file", "revised", "revise")
    cli.run("g work")
    assert cli.succeeded
    assert work.has_branch("topic") is not (git.has_merge_tree and git.has_verbatim)


def test_groom_keeps_squashed_branch_that_main_reverted(cli, git):
    # The squash commit is on main, its revert too: a clean merge that brings the changes back, nothing to groom
    work = git.seeded("work")
    make_cleanable_remote_branch(work, branch="topic", squash=True)
    work.checkout("main")
    work.run_git("revert", "--no-edit", "HEAD")
    work.push("origin", "main")
    work.push("origin", "--delete", "topic")
    work.checkout("topic")

    cli.run(f"-vv s {work.cwd.name}")
    assert cli.succeeded
    assert stdout_lines(cli) == ["topic ↑gone"]
    assert " patch-id " not in cli.logged  # No conflicts: `merge-tree` alone tells


@pytest.mark.parametrize("case", ["inserted", "revised", "clean-squash", "partial-revert", "restored", "unpublished", "still-published"])
def test_groom_stale_branch_finished_elsewhere(cli, git, case):
    repos = git.seeded_set()
    work, other = repos.work, repos.seed
    work.checkout("-b", "topic")
    work.add_file("guide.md", "reviewed")
    work.commit_file("README.md", "first\nsecond", "review docs")
    work.push("-u", "origin", "topic")

    # The second machine pushes one more commit. The first never fetches it before the squash and deletion.
    other.run_git("fetch")
    other.checkout("topic")
    other.add_file("extra.txt", "more work")
    if case != "clean-squash":
        other.add_file("guide.md", "reviewed\nmore")  # An add/add conflict: no common ancestor blob
        # "restored" contains both new lines but lost the local deletion
        other.add_file("README.md", "first\n# README\nsecond" if case == "restored" else "first\nextra\nsecond")

    other.commit("finish review")
    other.push("origin", "topic")
    other.checkout("main")
    other.run_git("merge", "--squash", "topic")
    other.commit("squash topic")
    if case in ("revised", "clean-squash", "partial-revert"):
        if case == "partial-revert":
            other.run_git("rm", "guide.md")  # Merging topic would cleanly restore the removed file

        other.commit_file("README.md", "first\nextra\nrevised", "edit docs after squash")

    other.push("origin", "main")
    if case != "still-published":
        other.push("origin", "--delete", "topic")

    if case == "unpublished":
        work.commit_file("local.txt", "mine", "local work merges cleanly but changes the base")

    cli.run("-vv g work")
    assert cli.succeeded
    if git.has_merge_tree and case in ("inserted", "revised", "clean-squash"):
        assert " diff --name-only " in cli.logged.stderr  # merge-tree conflicted despite the shared lines
        pulled = 1 if case == "inserted" else 2
        assert stdout_lines(cli) == [f"main  switched to main ↓{pulled}; deleted topic †"]
        assert not work.has_branch("topic")

    elif case == "still-published":
        assert work.current_branch == "topic"
        assert work.run_git("ls-remote", "--heads", "origin", "refs/heads/topic")

    else:
        assert stdout_lines(cli) == ["topic ↑gone  nothing to groom"]
        assert work.current_branch == "topic"


def test_groom_keeps_partially_landed_branch(cli, git):
    work = git.seeded("work")
    make_absorbed_branch_that_main_changed_since(work, "partial", gone=True)

    cli.run(f"s {work.cwd.name}")
    assert cli.succeeded
    assert stdout_lines(cli) == ["topic ↑gone"]

    cli.run(f"g {work.cwd.name}")
    assert cli.succeeded
    assert stdout_lines(cli) == ["topic ↑gone  nothing to groom"]
    assert work.has_branch("topic")


def test_groom_keeps_merge_resolution(cli, git):
    work = git.init("work")
    work.checkout("-b", "topic")
    work.commit_file("file", "topic", "topic")
    work.checkout("main")
    work.commit_file("other", "main", "other")
    work.checkout("topic")
    work.run_git("merge", "--no-commit", "main")
    work.commit_file("file", "only in the merge", "resolve")
    work.checkout("main")
    work.run_git("cherry-pick", "topic^1")
    work.commit_file("file", "revised", "revise")
    cli.run("g work")
    assert cli.succeeded
    assert work.has_branch("topic")


@pytest.mark.parametrize("contents", ["a b", "ab\r"])
def test_groom_keeps_distinct_text(cli, git, contents):
    work = git.init("work")
    work.checkout("-b", "topic")
    work.commit_file("file", contents, "topic")
    work.checkout("main")
    work.commit_file("file", "ab", "different")
    cli.run("g work")
    assert cli.succeeded
    assert work.has_branch("topic")


def test_groom_keeps_branch_with_another_binary_change(cli, git):
    # Main changed the same binary file differently: `git log -p` says "Binary files differ" for both, patch-ids differ
    # nonetheless, `git patch-id` hashes the blob ids on the `index` line
    work = git.seeded("work")
    work.run_git("rm", "-q", "README.md")
    (work.cwd / "logo.bin").write_bytes(b"\0original")
    work.add("logo.bin")
    work.commit("Add logo")
    work.push("origin", "main")
    work.checkout("-b", "topic")
    (work.cwd / "logo.bin").write_bytes(b"\0topic")
    work.run_git("commit", "-qam", "Topic logo")
    work.push("-u", "origin", "topic")
    work.checkout("main")
    (work.cwd / "logo.bin").write_bytes(b"\0main")
    work.run_git("commit", "-qam", "Main logo")
    work.push("origin", "main")
    work.checkout("topic")

    cli.run(f"-vv s {work.cwd.name}")
    assert cli.succeeded
    assert stdout_lines(cli) == ["topic"]
    if git.has_merge_tree:
        assert " patch-id " in cli.logged  # `merge-tree` conflicts: patch-ids decide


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


def test_groom_keeps_published_branch_with_unmerged_remote_work(cli, git):
    repos = git.seeded_set("work")
    work = repos.work
    work.checkout("-b", "published")
    work.push("-u", "origin", "published")
    racer = git.clone(repos.remote_url, "racer")
    racer.checkout("-b", "published", "origin/published")
    racer.commit_file("remote-only.txt", "not merged", "advance published")
    racer.push("origin", "published")

    cli.run("g work")
    assert cli.succeeded
    assert stdout_lines(cli) == ["published ↓1  nothing to groom"]
    assert work.current_branch == "published"
    assert work.has_branch("published")
    assert work.run_git("ls-remote", "--heads", "origin", "refs/heads/published")


def test_groom_keeps_current_branch_with_pending_changes(cli, git):
    work = git.seeded("work")
    work.branch("other")
    make_stale_tracked_branch(work)
    work.add_file("scratch.txt", "pending")
    kept = [" + scratch.txt", "can't groom stale: pending changes"]
    assert dry_run_lines(cli, work) == ["stale † (+1†)  +1  would delete other †", *kept]
    assert cli.failed

    cli.run("groom work")
    assert cli.failed
    assert stdout_lines(cli) == ["stale †  +1  deleted other †", *kept]
    assert work.current_branch == "stale"
    assert work.has_branch("stale")
    assert not work.has_branch("other")


def test_groom_on_unmerged_branch_or_detached_head(cli, git):
    work = git.seeded("work")
    work.branch("done")
    make_stale_tracked_branch(work, branch="unmerged", merged=False)

    cli.run("g work")
    assert cli.succeeded
    assert stdout_lines(cli) == ["unmerged ↑gone  deleted done †"]
    assert work.current_branch == "unmerged"
    assert not work.has_branch("done")

    work.checkout("--detach")
    cli.run("g work")
    assert cli.succeeded
    assert stdout_lines(cli)[0].endswith(" (+1)  nothing to groom")
    assert work.has_branch("unmerged")


def test_groom_stops_on_local_commits_on_default_branch(cli, git):
    # The pull is conservative (docs/safety.md): local commits on the default branch stop groom before any deletion
    work = git.seeded("work")
    work.commit_file("local.txt", "local", "Local work on main")
    work.checkout("--no-track", "-b", "done", "origin/main")
    assert dry_run_lines(cli, work) == ["done †  would switch to main", "can't pull main: local commits"]
    assert cli.failed

    cli.run("g work")
    assert cli.failed
    assert stdout_lines(cli)[-1] == "can't pull: local commits"
    assert work.current_branch == "main"
    assert work.has_branch("done")


@pytest.mark.parametrize("command", ["g", "g -n"])
def test_groom_stops_when_fetch_fails(cli, git, command):
    work = git.seeded("work")
    make_stale_tracked_branch(work)
    work.remote("set-url", "origin", "missing.git")

    cli.run(f"{command} work")
    assert cli.failed
    assert "delete" not in cli.logged.stdout
    assert "fetch failed: 'missing.git' does not appear to be a git repository" in stdout_lines(cli)
    assert work.current_branch == "stale"
    assert work.has_branch("stale")


def test_groom_dry_run(cli, git):
    repos = git.seeded_set("work")
    work, other = repos.work, repos.seed
    work.checkout("-b", "renamed")
    work.push("-u", "origin", "renamed:elsewhere")
    work.checkout("-b", "published")
    work.commit_file("published.txt", "completed", "published work")
    work.push("-u", "origin", "published")

    # Merged from another machine: only a fetch can tell
    other.run_git("fetch")
    other.run_git("merge", "--no-ff", "origin/published", "-m", "merge published")
    other.push("origin", "main")

    expected = "would switch to main ↓2; would delete published †↥, renamed †↥ origin/elsewhere"
    assert dry_run_lines(cli, work) == [f"published † (+1†)  {expected}"]
    assert cli.succeeded
    cli.run("g work")
    assert cli.succeeded
    assert stdout_lines(cli) == ["main  switched to main ↓2; deleted published †↥, renamed †↥ origin/elsewhere"]
    assert dry_run_lines(cli, work) == ["main  nothing to groom"]

    # Already on the default branch
    work.branch("done")
    other.commit_file("more.txt", "more", "more work")
    other.push("origin", "main")
    assert dry_run_lines(cli, work) == ["main (+1†) ↓1  would pull ↓1; would delete done †"]


@pytest.mark.parametrize("operation", [None, "rebase", "bisect"])
def test_groom_keeps_branch_used_by_another_worktree(cli, git, operation):
    # git would refuse to delete it, once it's gone from the remote
    work, linked = git.seeded("work"), git("linked")
    work.commit_file("base", "base", "base")
    make_cleanable_remote_branch(work, branch="topic")
    work.checkout("main")
    work.commit_file("topic.txt", "revised", "revise topic")
    work.push("origin", "main")
    work.branch("other")
    work.run_git("worktree", "add", str(linked.cwd), "topic")
    if operation == "rebase":  # Both detach `HEAD`: no worktree is on the branch then
        linked.run_git("rebase", "--onto", "main", "topic~1", check=False)  # Stops on a conflict

    elif operation == "bisect":
        linked.run_git("bisect", "start", "HEAD", "HEAD~2")

    kept = f"can't groom topic: used by worktree at {short_path(linked.cwd)}"
    assert dry_run_lines(cli, work) == ["main (+2†)  would delete other †", kept]
    assert cli.failed
    cli.run("g work")
    assert cli.failed
    assert stdout_lines(cli) == ["main (+1†)  pulled ↓-; deleted other †", kept]

    # From that worktree
    reason = f"can't switch to main: used by worktree at {short_path(work.cwd)}"
    if operation:
        reason = f"can't groom topic: {operation} in progress"

    assert dry_run_lines(cli, linked)[-1] == reason
    cli.run("g linked")
    assert cli.failed
    assert stdout_lines(cli)[-1] == reason
    assert work.has_branch("topic")
    assert work.run_git("ls-remote", "--heads", "origin", "refs/heads/topic")


def test_groom_workspace(cli, git):
    repos = git.seeded_set("ws/a")
    repos.work.checkout("-b", "done")

    cli.run("g ws")
    assert cli.succeeded
    assert stdout_lines(cli) == [
        "     a  main  switched to main ↓-; deleted done †",
        "a-seed  main  pulled ↓-",
    ]
    assert repos.work.current_branch == "main"
    assert not repos.work.has_branch("done")
