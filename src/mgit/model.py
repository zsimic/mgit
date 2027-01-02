"""Object model of a git checkout, see docs/model.md"""

from __future__ import annotations

import enum
import os
import time
from abc import ABC, abstractmethod
from collections import Counter
from dataclasses import astuple, dataclass, replace
from functools import cached_property
from itertools import groupby, islice
from pathlib import Path
from typing import ClassVar, TYPE_CHECKING

from mgit.config import former_config, is_too_long, MgitConfig
from mgit.git import CulpritError, Git, GitPrompted, in_parallel, LOG, MgitError, short_path
from mgit.repo_arg import clipped

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from mgit.git import GitRun

LOCAL_PREFIX = "refs/heads/"
REMOTE_PREFIX = "refs/remotes/"


@dataclass(frozen=True)
class Ref:
    """One local or remote-tracking branch ref, as `for-each-ref` saw it"""

    refname: str
    oid: str
    tree: str

    @property
    def is_local(self) -> bool:
        return self.refname.startswith(LOCAL_PREFIX)

    @property
    def name(self) -> str:
        """Short name: `main` for a local ref, `origin/main` for a remote one"""
        return self.refname.removeprefix(LOCAL_PREFIX).removeprefix(REMOTE_PREFIX)

    @property
    def remote(self) -> str | None:
        """Remote this ref was fetched from, None for a local ref"""
        if not self.is_local:
            return self.name.partition("/")[0]

    @property
    def branch(self) -> str:
        """Branch name on its side: `main` for both `refs/heads/main` and `refs/remotes/origin/main`"""
        if self.is_local:
            return self.name

        return self.name.partition("/")[2]


@dataclass(frozen=True)
class Upstream:
    """Configured upstream of a local branch, and the ref tracking it (None once gone from the remote)"""

    remote: str  # `.` for a local upstream
    branch: str  # Name of the branch on the remote side
    ref: Ref | None

    @property
    def gone(self) -> bool:
        return self.ref is None


@dataclass(frozen=True)
class Head:
    """What `HEAD` points to: a branch (possibly unborn), or a commit when detached"""

    branch: str | None  # None when detached
    oid: str | None  # None on an unborn branch

    @property
    def is_detached(self) -> bool:
        return self.branch is None

    @property
    def is_unborn(self) -> bool:
        return self.oid is None


class Absorbed(enum.Enum):
    """How a ref's commits made it into the cleanup base"""

    MERGED = "merged"  # Reachable from the base: `git branch -d` agrees
    SQUASHED = "squashed"  # Its changes are on the base under other commits: squash-merged, rebased, cherry-picked


@dataclass(frozen=True)
class Conflict:
    """The blobs of a regular file in a conflicted merge-tree, no `fork` when both sides added the file"""

    path: str
    fork: str | None
    base: str
    topic: str

    @classmethod
    def parse(cls, entries: list[str]) -> Conflict | None:
        """Require stages 1 to 3 (or 2 and 3, an add/add) at one path, all with the same regular file mode"""
        mode = entries[0].partition(" ")[0]
        path = entries[0].partition("\t")[2]
        stages = {}
        for entry in entries:
            info, _, name = entry.partition("\t")
            fields = info.split()
            if name != path or len(fields) != 3 or fields[0] != mode or fields[2] in stages:
                return None

            stages[fields[2]] = fields[1]

        if mode not in ("100644", "100755") or not path or list(stages) not in (["1", "2", "3"], ["2", "3"]):
            return None

        return cls(path, stages.get("1"), stages["2"], stages["3"])

    def extended(self, git: Git) -> bool:
        """The same edits, with extra lines inserted on the base, even inside a replacement"""
        # Require zero removed lines. Binary files report "-".
        stats = git.run("diff", "--no-ext-diff", "--no-textconv", "--numstat", self.topic, self.base)
        if not stats.ok or stats.stdout.split("\t")[1:2] != ["0"]:
            return False

        if not self.fork:
            return True  # Both sides added the file: the base has every line of the topic's, in order, and deleted nothing

        # Insertions alone could restore something the branch deleted. Check the edits at their original positions.
        topic = self._hunks(git, self.fork, self.topic)
        if not topic:
            return False

        base = self._hunks(git, self.fork, self.base)
        if topic == base or topic.keys() != base.keys():
            return False

        for region, lines in topic.items():
            if lines != base[region]:
                # A subsequence within the same old range. Consume each match once, including repeated lines.
                remaining = iter(base[region])
                if not lines or not all(line in remaining for line in lines):
                    return False

        return True

    @staticmethod
    def _hunks(git: Git, fork: str, tip: str) -> dict[str, list[str]]:
        """Added lines keyed by the exact range removed from `fork`, including zero-length ranges"""
        run = git.run("diff", "--no-ext-diff", "--no-textconv", "--no-color", "-U0", "--inter-hunk-context=0", fork, tip)
        hunks: dict[str, list[str]] = {}
        if run.ok:
            for chunk in run.stdout.split("\n@@ -")[1:]:
                header, *lines = chunk.rstrip("\n").split("\n")
                if not all(line.startswith(("+", "-")) for line in lines):  # Including a missing final newline
                    return {}

                hunks[header.partition(" ")[0]] = [line for line in lines if line.startswith("+")]

        return hunks


class Cleanup:
    """Which refs are absorbed into `base`: cached per commit and eligibility for the stale branch check"""

    def __init__(self, git: Git, base: Ref):
        self.git = git.lossless()  # Patches and paths compared byte for byte: `�` for two different bytes would match
        self.base = base
        self._verdicts: dict[tuple[str, bool], Absorbed | None] = {}

    def __repr__(self):
        return f"Cleanup({self.base.name})"

    @cached_property
    def merged(self) -> set[str]:
        """oids of every branch ref reachable from `base`, one `for-each-ref --merged` per snapshot"""
        fmt = "--format=%(objectname)"
        return set(self.git.lines("for-each-ref", f"--merged={self.base.refname}", fmt, LOCAL_PREFIX, REMOTE_PREFIX))

    def absorbed(self, ref: Ref, *, gone: bool = False) -> Absorbed | None:
        """How `ref` was absorbed into `base`, None if it brings something `base` doesn't have"""
        key = ref.oid, gone
        if key not in self._verdicts:
            self._verdicts[key] = self._verdict(ref, gone)

        return self._verdicts[key]

    literal: ClassVar[dict[str, str]] = {"GIT_LITERAL_PATHSPECS": "1"}  # Paths are paths, not patterns
    max_paths: ClassVar[int] = 1000  # Past this many, compare with every base commit: a command line has its limits
    max_squash_candidates: ClassVar[int] = 8  # Bound merge-tree calls for a branch touching one frequently edited file

    def _verdict(self, ref: Ref, gone: bool) -> Absorbed | None:
        if ref.oid in self.merged:
            return Absorbed.MERGED

        # Squash-merged: a merge that would leave the base's tree as it is
        run = self.git.run("merge-tree", "--write-tree", "--no-messages", self.base.refname, ref.refname)
        if run.ok:  # A clean merge changing the base's tree: `ref` brings something (or the base reverted it)
            return Absorbed.SQUASHED if run.lines == [self.base.tree] else None

        if run.exit_code != 1:  # 1: conflicts, anything else is an error
            return None

        # A stale local tip: another checkout may have added lines before squashing and deleting the upstream.
        conflicts = self._conflicts(self.base.tree, run) if gone else None
        if conflicts is not None and all(c.extended(self.git) for c in conflicts):
            return Absorbed.SQUASHED

        # The base may have changed the same lines since. Retry the insertion check in history only if
        # merging today would change nothing outside the conflicts (in particular, undo no clean revert).
        return self._landed(ref, retry_extensions=conflicts is not None)

    def _conflicts(self, base: str, merge: GitRun) -> list[Conflict] | None:
        """Regular file conflicts of `merge` into `base` (none for a clean one), None if anything else changes `base`"""
        if merge.exit_code not in (0, 1) or not merge.lines:
            return None

        tree, *entries = merge.lines
        conflicts = {}
        for path, group in groupby(entries, key=lambda entry: entry.partition("\t")[2]):
            conflict = Conflict.parse(list(group))
            if not conflict or path in conflicts:
                return None

            conflicts[path] = conflict

        diff = self.git.run("diff", "--name-only", "--no-renames", "--ignore-submodules=none", base, tree)
        return list(conflicts.values()) if diff.ok and set(diff.lines) == conflicts.keys() else None

    def _landed(self, ref: Ref, *, retry_extensions: bool) -> Absorbed | None:
        """`ref`'s commits each have an equivalent on the base (rebased, cherry-picked), or all of them as one commit
        (squash-merged): what `git cherry` tells, computing patch-ids only for base commits that may match

        An equivalent commit has the same patch, so it touches exactly the same files: on a branch that forked long ago,
        that's a handful of base commits instead of tens of thousands (`git cherry` took 2.5 s on one), or of a few
        hundred that touch some of the same files, giant ones included (another 4.5 s).
        """
        # `-c`: a merge has the files it left unlike any of its parents, none for most merges of the base into `ref`. It has no
        # patch-id, so with such files only the whole branch can match, which has what the merge did too.
        commits = self._files("-c", f"{self.base.refname}..{ref.refname}")
        paths = set().union(*commits.values())
        if not paths:
            return None

        pathspec = ("--", *sorted(paths)) if len(paths) <= self.max_paths else ()
        candidates = self._files("--no-merges", f"{ref.refname}..{self.base.refname}", *pathspec)
        candidate_sets = set(candidates.values())
        # Patch-ids only where one may match: a commit's equivalent touches the same files. Every commit needs one
        # for the per-commit check, the squash diff is read only if a base commit touches no file the branch didn't.
        per_commit = list(commits) if set(commits.values()) <= candidate_sets else []
        squash_files, squash = (None, "")
        if len(commits) > 1 and any(files <= paths for files in candidate_sets):  # A single commit is its own squash
            squash_files, squash = self._squash(ref)
            if squash_files not in candidate_sets:
                squash = ""

        wanted = {commits[commit] for commit in per_commit} | ({squash_files} if squash else set())
        matching = [commit for commit, files in candidates.items() if files in wanted]
        patch_ids = self._patch_ids(*per_commit, *matching, squash=squash) if matching else {}
        landed = {patch_ids[commit] for commit in matching if commit in patch_ids}
        if per_commit and all(patch_ids.get(commit) in landed for commit in per_commit):
            return Absorbed.SQUASHED  # Each commit made it: rebase-merged, or a squash-merge of a single commit

        if patch_ids.get(self.squash_key) in landed:
            return Absorbed.SQUASHED  # All of them as one commit

        if retry_extensions:
            # A squash finished elsewhere can touch extra files. Test the whole branch at one candidate at a time.
            earlier = (oid for oid, files in candidates.items() if oid != self.base.oid and paths <= files)
            for oid in islice(earlier, self.max_squash_candidates):
                merge = self.git.run("merge-tree", "--write-tree", "--no-messages", oid, ref.oid)
                conflicts = self._conflicts(oid, merge)  # A clean merge must leave that commit's tree as it is
                if conflicts is not None and all(c.extended(self.git) for c in conflicts):
                    return Absorbed.SQUASHED

        return None

    # Text diffs only, whatever the git config: patch-ids must come from what the commits change, never from a filter
    plain_diff: ClassVar[tuple[str, ...]] = ("--no-ext-diff", "--no-textconv", "--no-color", "--no-renames", "--full-index")
    squash_key: ClassVar[str] = "squash"  # The patch-id of `_squash()`'s patch, in `_patch_ids()`

    def _squash(self, ref: Ref) -> tuple[frozenset[str] | None, str]:
        """Files changed by `ref` since its fork point from the base, and the patch, as one squash commit would have it"""
        # `--raw` lists the files first, quoted as `_files()` does: `git patch-id` skips those lines
        run = self.git.run("-c", "core.quotePath=false", "diff", *self.plain_diff, "--raw", "-p", f"{self.base.refname}...{ref.refname}")
        files = frozenset(line.partition("\t")[2] for line in run.lines if line.startswith(":")) if run.ok else None
        return (files, run.stdout) if files else (None, "")

    def _files(self, *args: str) -> dict[str, frozenset[str]]:
        """Files touched by each commit `git log <args>` lists: all of them, even with a pathspec"""
        fmt = "--format=%x01%H"  # git quotes control characters in paths: \x01 only starts a commit
        args = ("log", "--no-show-signature", "--no-renames", "--full-diff", "--name-only", fmt, *args)
        run = self.git.run("-c", "core.quotePath=false", *args, env=self.literal)
        result = {}
        for chunk in run.stdout.split("\x01")[1:] if run.ok else ():
            commit, *files = chunk.split("\n")
            if any(files):  # An empty commit has no patch to compare
                result[commit] = frozenset(file for file in files if file)

        return result

    def _patch_ids(self, *commits: str, squash: str = "") -> dict[str, str]:
        """Patch-id of each of `commits`, by commit, and of `squash` (a patch of no commit) as `squash_key`: one run"""
        if not commits:
            return {}

        # `--full-index`: binary changes get their patch-id from the blob ids on the `index` line, never abbreviated
        log = self.git.run(
            "log",
            "--no-walk=unsorted",
            "--no-show-signature",
            *self.plain_diff,
            "-p",
            "--format=commit %H",
            "--stdin",
            stdin="\n".join(commits),
        )
        ids = self.git.run("patch-id", "--verbatim", stdin=squash + log.stdout) if log.ok else log
        result = {commit: patch_id for patch_id, commit in (line.split() for line in ids.lines)} if ids.ok else {}
        squash_id = result.pop("0" * len(commits[0]), None)  # `squash` went first: no `commit` line, the null oid
        if squash_id:
            result[self.squash_key] = squash_id

        return result


class Rewrite(enum.Enum):
    """How a branch and its upstream diverged, when both sides hold the same commits, rewritten on one side

    A rewrite (amend, rebase, ...) keeps each commit's author and author date, and gives it a new committer date: commits
    with the same author and author date on both sides are twins, the side with the newer committer date rewrote them.
    """

    AMENDED = "amended"  # Its last commit amended after it was pushed, nothing else changed
    REWRITTEN = "rewritten"  # Its commits rewritten after they were pushed: rebased, several amended, commits added...
    FORCE_PUSHED = "force-pushed"  # Its upstream rewritten (and force-pushed) after it was pulled
    TANGLED = "tangled"  # Rewritten on one side, while the other side got commits of its own on top of the originals

    @property
    def upstream_superseded(self) -> bool:
        """The upstream's commits are older versions of the branch's: a force-push replaces them"""
        return self in (Rewrite.AMENDED, Rewrite.REWRITTEN)

    @property
    def local_superseded(self) -> bool:
        """The branch's commits are older versions of the upstream's"""
        return self is Rewrite.FORCE_PUSHED

    @property
    def pull_blocker(self) -> str:
        """Why pulling won't help: the fix is a force-push, or a reset, mgit leaves that to the user"""
        if self is Rewrite.TANGLED:
            return "tangled: one side rewrote what the other built on"

        return "upstream force-pushed" if self is Rewrite.FORCE_PUSHED else f"{self.value} after push"

    @classmethod
    def detect(cls, records: list[str]) -> Rewrite | None:
        """From `git log --left-right` entries (`Branch.rewrite`): `<` for the branch's commits, `>` for its upstream's,
        then author date, committer date, parents and author email, tab separated; None when no commit has a twin
        """
        sides: dict[str, list[tuple[tuple[str, str], int, str]]] = {"<": [], ">": []}
        for record in records:
            side, authored, committed, parents, email = record.split("\t", 4)  # Email last: it may hold tabs
            sides[side].append(((email, authored), int(committed), parents))

        local, upstream = sides["<"], sides[">"]
        keys = Counter(key for key, *_ in local), Counter(key for key, *_ in upstream)  # Counted: same-second commits
        twins = keys[0].keys() & keys[1].keys()
        if not twins:
            return None

        local_newest = max(committed for key, committed, _ in local if key in twins)
        upstream_newest = max(committed for key, committed, _ in upstream if key in twins)
        if local_newest == upstream_newest:  # Rewritten within the same second: can't tell which side did it
            return None

        rewritten_here = local_newest > upstream_newest
        older, newer = (keys[1], keys[0]) if rewritten_here else keys
        if not older <= newer:  # The side that didn't rewrite got commits of its own: a force-push would drop them
            return cls.TANGLED

        if not rewritten_here:
            return cls.FORCE_PUSHED

        if len(local) == len(upstream) == 1 and local[0][2] == upstream[0][2]:
            return cls.AMENDED  # One commit on each side, same parents

        return cls.REWRITTEN


@dataclass(frozen=True)
class BranchCleanup:
    """What deleting a cleanable branch takes: its upstream (if still there), and the local branch"""

    name: str
    squashed: bool  # Its changes landed under other commits (`Absorbed.SQUASHED`), rather than merged
    upstream: Upstream | None  # Upstream to delete from its remote, None when gone or local

    @property
    def upstream_ref(self) -> Ref | None:
        """Ref tracking the upstream to delete, None when there isn't one"""
        return self.upstream.ref if self.upstream else None

    @property
    def remote_command(self) -> tuple[str, ...] | None:
        """Deletion of the upstream, refused by the remote if someone pushed to it since it was last fetched"""
        if self.upstream and self.upstream.ref:
            remote_ref = f"{LOCAL_PREFIX}{self.upstream.branch}"
            lease = f"--force-with-lease={remote_ref}:{self.upstream.ref.oid}"
            return ("push", lease, "--delete", self.upstream.remote, remote_ref)

    @property
    def local_command(self) -> tuple[str, ...]:
        """Always forced: mgit proved it absorbed into the base, `git branch -d` would check against `HEAD` instead,
        which may be behind the base, or another branch (`groom` deletes branches whichever one is checked out)
        """
        return ("branch", "--delete", "--force", "--", self.name)


@dataclass(frozen=True)
class BranchActivity:
    """What `mgit b` shows of a branch beyond its refs: last commit, sync with upstream, distance from the base"""

    committed_at: float  # Last commit, epoch seconds
    subject: str  # Last commit's subject line
    ahead: int = 0  # Commits not on its upstream
    behind: int = 0  # Upstream commits not on it
    unmerged: int | None = None  # Commits not on the cleanup base, None when unknown (no base, or git older than 2.41)
    base_behind: int | None = None  # Base commits not on it

    @classmethod
    def parse(cls, committed_at: str, track: str, ahead_behind: str, subject: str) -> BranchActivity:
        """From `for-each-ref` fields: `%(upstream:track)` reads like `[ahead 1, behind 2]`, `%(ahead-behind:)` `1 2`"""
        counts = {}
        for part in track.strip("[]").split(", "):
            word, _, count = part.partition(" ")
            if count:
                counts[word] = int(count)

        unmerged = base_behind = None
        if ahead_behind:
            unmerged, base_behind = (int(n) for n in ahead_behind.split())

        return cls(float(committed_at or 0), one_line(subject), counts.get("ahead", 0), counts.get("behind", 0), unmerged, base_behind)


class Branch:
    """A local branch, with its upstream already resolved"""

    def __init__(self, refs: Refs, ref: Ref, upstream: Upstream | None):
        self.refs = refs
        self.ref = ref
        self.upstream = upstream

    def __repr__(self):
        return f"Branch({self.name})"

    @property
    def name(self) -> str:
        return self.ref.branch

    @property
    def is_current(self) -> bool:
        return self.name == self.refs.head.branch

    @property
    def is_default(self) -> bool:
        return self.name == self.refs.default_branch

    @property
    def is_pushed(self) -> bool:
        """Its upstream is on a remote, and still there"""
        return bool(self.upstream and self.upstream.ref and not self.upstream.ref.is_local)

    @property
    def activity(self) -> BranchActivity | None:
        """Last commit and distances, read for all branches at once on first ask (`mgit b`, `mgit groom -n`)"""
        return self.refs.activity.get(self.name)

    @cached_property
    def rewrite(self) -> Rewrite | None:
        """Whether one side rewrote commits the other has, ask only when diverged (`↑1 ↓1`): one `git log`"""
        upstream = self.upstream
        if not upstream or not upstream.ref:
            return None

        fmt = "--format=%m%x09%at%x09%ct%x09%P%x09%ae"
        run = self.refs.git.run("log", "-z", "--left-right", fmt, f"{self.ref.refname}...{upstream.ref.refname}")
        return Rewrite.detect(run.records) if run.ok else None

    @property
    def upstream_blocker(self) -> str | None:
        """Why there's nothing to pull it from, None when there is"""
        if not self.upstream:
            return "no upstream"

        if self.upstream.gone:
            return "remote gone"

    def lead_blocker(self, ahead: int, behind: int) -> str | None:
        """Why pulling it could affect its own commits, given how it compares with its upstream, None when it can't"""
        if ahead:
            rewrite = self.rewrite if behind else None
            return rewrite.pull_blocker if rewrite else "local commits"

    @property
    def protected(self) -> bool:
        """Never cleaned up: the default branch, or a branch some remote's `HEAD` points to"""
        return self.is_default or self.name in self.refs.remote_heads.values()

    @property
    def cleanup(self) -> BranchCleanup | None:
        """How to delete this branch, None when it can't be: not protected, absorbed, upstream absorbed too"""
        cleanup = self.refs.cleanup
        if self.protected or not cleanup:
            return None

        upstream = self.upstream
        gone = bool(upstream and upstream.gone and upstream.remote == self.refs.remote and not cleanup.base.is_local)
        absorbed = cleanup.absorbed(self.ref, gone=gone)
        if not absorbed:
            return None

        if not upstream or not upstream.ref or upstream.ref.is_local:
            return BranchCleanup(self.name, absorbed is Absorbed.SQUASHED, None)  # Nothing to delete on a remote

        # An upstream still present goes too: it must be on the remote mgit works with, and absorbed as well. So must be the
        # other branches tracking it: one with work of its own still needs it.
        eligible = upstream.remote == self.refs.remote and upstream.branch != self.refs.default_branch and not cleanup.base.is_local
        tracking = (branch for branch in self.refs.branches.values() if branch.upstream == upstream)
        if eligible and cleanup.absorbed(upstream.ref) and all(not b.protected and cleanup.absorbed(b.ref) for b in tracking):
            return BranchCleanup(self.name, absorbed is Absorbed.SQUASHED, upstream)


class Refs:
    """Local and remote-tracking branches of a checkout, and `HEAD`, read with one `for-each-ref`"""

    remote = "origin"  # The one remote mgit works with: default branch, cleanup base, remote branch deletion
    fields = ("refname", "objectname", "tree", "HEAD", "symref", "upstream", "upstream:remotename", "upstream:remoteref")

    def __init__(self, git: Git):
        self.git = git
        self.refs: dict[str, Ref] = {}  # Every branch ref, by refname
        self.remote_heads: dict[str, str] = {}  # Branch each remote's `HEAD` points to, by remote name
        self.branches: dict[str, Branch] = {}  # Local branches, by name
        self.head = self._read()

    def __repr__(self):
        return f"Refs({short_path(self.git.path)})"

    def _read(self) -> Head:
        current = None
        local = []
        fmt = "%09".join(f"%({field})" for field in self.fields)
        for line in self.git.lines("for-each-ref", f"--format={fmt}", LOCAL_PREFIX, REMOTE_PREFIX):
            refname, oid, tree, head, symref, tracking, upstream_remote, upstream_branch = line.split("\t")
            if symref:
                remote, _, name = refname.removeprefix(REMOTE_PREFIX).partition("/")
                if name == "HEAD" and symref.startswith(f"{REMOTE_PREFIX}{remote}/"):
                    self.remote_heads[remote] = symref.removeprefix(f"{REMOTE_PREFIX}{remote}/")

                continue

            ref = Ref(refname, oid, tree)
            self.refs[refname] = ref
            if ref.is_local:
                local.append((ref, upstream_remote, upstream_branch.removeprefix(LOCAL_PREFIX), tracking))
                if head == "*":
                    current = ref

        # Upstreams are resolved once every ref is known: a missing tracking ref means the upstream is gone
        for ref, upstream_remote, upstream_branch, tracking in sorted(local, key=lambda x: x[0].branch):
            upstream = None
            if upstream_remote and upstream_branch:
                upstream = Upstream(upstream_remote, upstream_branch, self.refs.get(tracking))

            self.branches[ref.branch] = Branch(self, ref, upstream)

        if current:
            return Head(current.branch, current.oid)

        # Not on an existing branch: detached (common, one call), or on an unborn branch (rare, two calls)
        run = self.git.run("rev-parse", "--verify", "--quiet", "HEAD")
        if run.ok:
            return Head(None, run.output)

        return Head(self.git.output("symbolic-ref", "--short", "HEAD"), None)

    @cached_property
    def activity(self) -> dict[str, BranchActivity]:
        """`BranchActivity` of each local branch, by name: one more `for-each-ref`, only when asked for"""
        base = self.base
        distance = f"%(ahead-behind:{base.refname})" if base else ""  # git 2.41+
        run = self._activity_run(distance)
        if not run.ok and distance:  # Drop this retry when Git 2.41 is the minimum, along with the check-attr fallback
            run = self._activity_run("")

        result = {}
        for record in run.checked().records:
            refname, committed_at, track, ahead_behind, subject = record.split("\t", 4)  # Subject last: it may hold tabs
            result[refname.removeprefix(LOCAL_PREFIX)] = BranchActivity.parse(committed_at, track, ahead_behind, subject)

        return result

    def _activity_run(self, distance: str) -> GitRun:
        fmt = f"%(refname)%09%(committerdate:unix)%09%(upstream:track)%09{distance}%09%(subject)%00"
        return self.git.run("for-each-ref", f"--format={fmt}", LOCAL_PREFIX, env={"LC_ALL": "C"})

    def ref(self, refname: str) -> Ref | None:
        return self.refs.get(refname)

    def branch(self, name: str | None) -> Branch | None:
        """Local branch called `name`, if there is one"""
        return self.branches.get(name or "")

    @property
    def current(self) -> Branch | None:
        """Branch checked out, None when detached or unborn"""
        return self.branch(self.head.branch)

    def remote_ref(self, branch: str) -> Ref | None:
        """Ref tracking `branch` of the remote mgit works with"""
        return self.ref(f"{REMOTE_PREFIX}{self.remote}/{branch}")

    @cached_property
    def default_branch(self) -> str:
        """Branch the remote's `HEAD` points to, otherwise `main` or `master`, whichever exists"""
        branch = self.remote_heads.get(self.remote)
        if branch:
            return branch

        for name in ("main", "master"):
            if self.branch(name) or self.remote_ref(name):
                return name

        return "main"

    @property
    def base(self) -> Ref | None:
        """Ref branches get cleaned up against: the remote's default branch, the local one otherwise"""
        default = self.branch(self.default_branch)
        return self.remote_ref(self.default_branch) or (default.ref if default else None)

    @property
    def required_base(self) -> Ref:
        """`base`, for what makes no sense without one"""
        if base := self.base:
            return base

        raise CulpritError("No commits on a default branch in ", self.git.path)

    @cached_property
    def cleanup(self) -> Cleanup | None:
        """Cleanup verdicts against `base`, None without a base (no git call until a verdict is asked for)"""
        base = self.base
        return Cleanup(self.git, base) if base else None


class Change(enum.Enum):
    """Kind of a pending change, as shown in a status line"""

    ADDED = "added"
    MODIFIED = "modified"  # Copies and type changes included
    RENAMED = "renamed"  # Modified after the rename or not
    DELETED = "deleted"
    UNTRACKED = "untracked"
    CONFLICTED = "conflicted"


class Stage(enum.Enum):
    """Where a tracked change is: in the index (what the next commit gets), the worktree, or both"""

    STAGED = "staged"
    PARTIAL = "partial"  # Staged, with more changes on top: `MM`, `AM`, ...
    UNSTAGED = "unstaged"


@dataclass(frozen=True)
class FileChange:
    """One entry of `git status`: a path with pending changes"""

    path: str
    state: str  # git's two letters: index then worktree, `.` when unchanged, `??` when untracked
    origin: str | None = None  # Path it was renamed or copied from
    conflicted: bool = False  # Unmerged: `state` then says what each side did (`UU`, `AA`, `DU`, ...)

    @property
    def kind(self) -> Change:
        if self.conflicted:
            return Change.CONFLICTED

        if self.state == "??":
            return Change.UNTRACKED

        if "D" in self.state:
            return Change.DELETED

        if "A" in self.state:
            return Change.ADDED

        if "R" in self.state:
            return Change.RENAMED

        return Change.MODIFIED

    @property
    def stage(self) -> Stage | None:
        """None when untracked or conflicted: neither can be partly staged"""
        if self.conflicted or self.state == "??":
            return None

        index, worktree = self.state[0] != ".", self.state[1] != "."
        if index and worktree:
            return Stage.PARTIAL

        return Stage.STAGED if index else Stage.UNSTAGED


class Worktree:
    """Pending changes, and how the current branch compares with its upstream, from one `git status`

    Git leaves out what the user has it ignore in submodules (`submodule.<name>.ignore`), unless `all_submodules`.
    """

    def __init__(self, git: Git, *, all_submodules=False):
        self.git = git
        self.all_submodules = all_submodules
        self.changes: list[FileChange] = []
        self.upstream: str | None = None  # Short name of the upstream, when one is configured
        self.ahead_behind: tuple[int, int] | None = None  # Absent when there is no upstream, or it's gone
        self._read()

    def __repr__(self):
        return f"Worktree({short_path(self.git.path)})"

    def _read(self):
        # `-z`: paths come as they are (no quoting), each entry ends with NUL, a rename's origin is an entry of its own
        # Keep untracked files visible in status and audits, even though they don't block pull or groom.
        submodules = ("--ignore-submodules=none",) if self.all_submodules else ()
        args = ("status", "--porcelain=v2", "--branch", "--ahead-behind", "--untracked-files=normal", *submodules, "-z")
        entries = iter(self.git.run(*args).checked().stdout.split("\0"))
        for entry in entries:
            kind, _, rest = entry.partition(" ")
            if kind == "#":
                key, _, value = rest.partition(" ")
                if key == "branch.upstream":
                    self.upstream = value

                elif key == "branch.ab":
                    ahead, behind = value.split()
                    self.ahead_behind = (int(ahead), -int(behind))

            elif kind == "1":  # XY sub mH mI mW hH hI path
                fields = rest.split(" ", 7)
                # A submodule with nothing but untracked files in it: `git status --short` says ` ?` too
                state = "??" if fields[:2] == [".M", "S..U"] else fields[0]
                self.changes.append(FileChange(fields[7], state))

            elif kind == "2":  # XY sub mH mI mW hH hI Xscore path, then the origin path as the next entry
                fields = rest.split(" ", 8)
                self.changes.append(FileChange(fields[8], fields[0], origin=next(entries)))

            elif kind == "u":  # XY sub m1 m2 m3 mW h1 h2 h3 path
                fields = rest.split(" ", 9)
                self.changes.append(FileChange(fields[9], fields[0], conflicted=True))

            elif kind == "?":
                self.changes.append(FileChange(rest, "??"))

    @property
    def is_clean(self) -> bool:
        """No pending change of any kind, untracked files included"""
        return not self.changes

    @property
    def has_tracked_changes(self) -> bool:
        """Pull and groom leave untracked files to Git, which refuses a switch or update that would overwrite one."""
        return any(change.kind is not Change.UNTRACKED for change in self.changes)

    @property
    def counts(self) -> dict[Change, int]:
        """Number of changes of each kind present, in `Change` order"""
        kinds = [change.kind for change in self.changes]
        return {kind: kinds.count(kind) for kind in Change if kind in kinds}

    @property
    def ahead(self) -> int:
        return self.ahead_behind[0] if self.ahead_behind else 0

    @property
    def behind(self) -> int:
        return self.ahead_behind[1] if self.ahead_behind else 0

    @property
    def gone(self) -> bool:
        """Upstream configured, but no longer on the remote (git then can't count ahead/behind)"""
        return bool(self.upstream) and self.ahead_behind is None


@dataclass(frozen=True)
class Freshness:
    """When the checkout was last fetched: the mtime of its newest `FETCH_HEAD`, None if it never was"""

    fresh_for: ClassVar[float] = 12 * 60 * 60  # Ages past this show orange: a fetch (or a commit) that's getting old
    stale_after: ClassVar[float] = 4 * 7 * 24 * 60 * 60  # 4 weeks: a fetch this old is shown red, `mgit overview` counts it
    fetched_at: float | None
    is_empty: bool = False  # It brought nothing: `origin` failed, or there's no remote (nothing new still lists what's there)

    @classmethod
    def read(cls, git_dirs: list[Path]) -> Freshness:
        """A linked worktree has its own `FETCH_HEAD`, but shares remote refs: a fetch from any of them counts"""
        stats = [path.stat() for path in (d / "FETCH_HEAD" for d in git_dirs) if path.exists()]
        newest = max(stats, key=lambda stat: stat.st_mtime, default=None)
        return cls(newest.st_mtime, is_empty=not newest.st_size) if newest else cls(None)

    @property
    def age(self) -> float | None:
        """Seconds since the last fetch (attempt: a failed fetch touches `FETCH_HEAD` too)"""
        if self.fetched_at is not None:
            return time.time() - self.fetched_at

    @property
    def is_stale(self) -> bool:
        """Last fetched more than `stale_after` ago (never fetched isn't stale: there's no age to tell)"""
        age = self.age
        return age is not None and age > self.stale_after


class TuneStep(enum.Enum):
    """A speed-up git uses when it's there, doing exactly the same otherwise (docs/tune.md)"""

    PACK_REFS = enum.auto()
    COMMIT_GRAPH = enum.auto()
    UNTRACKED_CACHE = enum.auto()


class TuneAction(enum.Enum):
    """What one git command run by `mgit upkeep speed-up` does, and its arguments (the probe's are `TunePlan.probe`)"""

    PACK_REFS = ("pack-refs", "--all")
    WRITE_GRAPH = ("commit-graph", "write", "--reachable")
    PROBE_MTIMES = ()  # Can folder mtimes be trusted: the untracked cache relies on them
    CACHE_ON = ("config", "core.untrackedCache", "true")
    CACHE_OFF = ("config", "core.untrackedCache", "false")  # When they can't: no cache, as before, said in the config


def one_line(text: str) -> str:
    """A commit's subject as one line: git ends it at a newline only, other line breaks can be in it"""
    return " ".join(text.splitlines())


def plural(count: int, singular: str, plural: str | None = None) -> str:
    return f"{count:,} {singular if count == 1 else plural or f'{singular}s'}"


def git_bool(value: str | None) -> bool | None:
    """A git config value as a boolean, None when it isn't one (`keep`): a key without `=` means true"""
    if value is None:
        return True

    value = value.lower()
    if value in ("true", "yes", "on", "1"):
        return True

    if value in ("false", "no", "off", "0", ""):
        return False

    return None


@dataclass(frozen=True)
class Tuning:
    """Speed-ups git would use in a checkout, and that it doesn't have yet (docs/tune.md)

    Read from files in the git dir, plus one `git config` read in a big checkout only: no cost to a small one.
    """

    loose_refs: int  # Refs stored one per file, rather than in `packed-refs`
    refs: int  # Branch refs, local and remote
    files: int  # Tracked files, from the index header
    steps: tuple[TuneStep, ...]

    loose_refs_min: ClassVar[int] = 1_000  # Each one is a file `for-each-ref` opens: ~1 s for 12k of them
    graph_refs_min: ClassVar[int] = 1_000  # `for-each-ref --merged` walks history from each ref: a commit-graph speeds that up
    cache_files_min: ClassVar[int] = 10_000  # `status` lists every folder to find untracked files: ~0.7 s for 14k files
    settings = ("core.commitgraph", "core.untrackedcache", "feature.manyfiles")  # Read only for a big checkout

    @classmethod
    def read(cls, checkout: Checkout, refs: int) -> Tuning:
        common = checkout.git_dirs[-1]  # Refs and objects are shared by linked worktrees, the index isn't
        loose_refs = sum(len(files) for _, _, files in os.walk(common / "refs"))
        files = cls.index_entries(checkout.git_dir / "index")
        objects_info = common / "objects" / "info"
        has_graph = (objects_info / "commit-graph").exists() or (objects_info / "commit-graphs").exists()
        wants_graph = refs >= cls.graph_refs_min and not has_graph and not (common / "shallow").exists()
        wants_cache = files >= cls.cache_files_min
        settings = cls.read_settings(checkout.git) if wants_graph or wants_cache else {}
        steps = []
        if loose_refs >= cls.loose_refs_min:
            steps.append(TuneStep.PACK_REFS)

        if wants_graph and settings.get("core.commitgraph") is not False:  # Turned off on purpose: left alone
            steps.append(TuneStep.COMMIT_GRAPH)

        # `keep` (git's default) or unset only: `false` was set on purpose, `feature.manyFiles` turns it on already
        if wants_cache and settings.get("core.untrackedcache") is None and not settings.get("feature.manyfiles"):
            steps.append(TuneStep.UNTRACKED_CACHE)

        return cls(loose_refs, refs, files, tuple(steps))

    @staticmethod
    def index_entries(path: Path) -> int:
        """Entries in the index, from its header: `DIRC`, version, then the count (4 bytes each, big-endian)"""
        try:
            with path.open("rb") as fh:
                header = fh.read(12)

        except OSError:  # No index yet (no commit), ...
            return 0

        return int.from_bytes(header[8:12]) if len(header) == 12 and header.startswith(b"DIRC") else 0

    @classmethod
    def read_settings(cls, git: Git) -> dict[str, bool | None]:
        """The `settings` configured, from any config file: git lowercases their keys"""
        pattern = "^({})$".format("|".join(key.replace(".", r"\.") for key in cls.settings))
        result = {}
        for line in git.run("config", "--get-regexp", pattern).lines:  # Exits 1 when none is set
            key, _, value = line.partition(" ")
            result[key] = git_bool(value if " " in line else None)

        return result

    @property
    def reasons(self) -> list[str]:
        """Why each step pays, for `-v`"""
        reasons = {
            TuneStep.PACK_REFS: f"{self.loose_refs:,} loose refs",
            TuneStep.COMMIT_GRAPH: f"no commit-graph for {self.refs:,} refs",
            TuneStep.UNTRACKED_CACHE: f"no untracked cache for {self.files:,} files",
        }
        return [reasons[step] for step in self.steps]


class LocalWork:
    """What only this checkout has, besides its pending changes (`Worktree`): stashes, commits on no remote branch (as of
    the last fetch), other worktrees. Lost if the checkout were removed and cloned again.
    """

    listed = 30  # Unpushed commits listed, at most: the newest
    # HEAD may be unborn even when other branches have work. A detached HEAD can have work of its own.
    unpushed_range = ("--ignore-missing", "HEAD", "--branches", "--not", "--remotes", "--")

    def __init__(self, git: Git):
        self.git = git  # Each part is read on first access (`mgit overview` needs only the counts)

    @cached_property
    def stashes(self) -> list[str]:
        """`stash@{0} WIP on main: ...`"""
        return [one_line(record) for record in self.git.run("stash", "list", "-z", "--format=%gd %s").checked().records]

    @cached_property
    def unpushed_count(self) -> int:
        count = self.git.run("rev-list", "--count", *self.unpushed_range)
        return int(count.checked().output)

    @cached_property
    def unpushed(self) -> list[str]:
        """`ca8ad79 subject`, newest first, at most `listed`"""
        if not self.unpushed_count:
            return []

        log = self.git.run("log", "-z", f"--max-count={self.listed}", "--format=%h %s", *self.unpushed_range)
        return [one_line(record) for record in log.checked().records]

    @cached_property
    def other_worktrees(self) -> list[str]:
        worktrees = self.git.worktree_records()
        return [line.partition(" ")[2] for line in worktrees if line.startswith("worktree ")][1:]

    def __repr__(self):
        return f"LocalWork({len(self.stashes)} stashes, {self.unpushed_count} unpushed, {len(self.other_worktrees)} worktrees)"

    @classmethod
    def lost(cls, path: Path) -> list[str]:
        """Counts of local work at `path` that a fresh clone would lose. Excludes ignored files and local-only tags."""
        git = Git(path)
        work = cls(git)
        counts = (
            (len(Worktree(git, all_submodules=True).changes), "uncommitted change", None),
            (len(work.stashes), "stash", "stashes"),
            (work.unpushed_count, "unpushed commit", None),
            (len(work.other_worktrees), "other worktree", None),
        )
        return [plural(count, singular, plural_form) for count, singular, plural_form in counts if count]


class Snapshot:
    """One moment of a checkout: each part is read on first access, and lives as long as the snapshot"""

    def __init__(self, checkout: Checkout):
        self.checkout = checkout

    def __repr__(self):
        return f"Snapshot({self.checkout.name})"

    @cached_property
    def freshness(self) -> Freshness:
        return Freshness.read(self.checkout.git_dirs)

    @cached_property
    def as_of(self) -> float | None:
        """When the remote refs were last brought up to date, epoch seconds: by a fetch, or by the clone if there was none
        since (the first line of the reflog then says when). None when there's nothing to tell.
        """
        if self.freshness.fetched_at is not None:
            return self.freshness.fetched_at

        reflog = self.checkout.git_dirs[-1] / "logs" / "HEAD"
        if reflog.is_file():
            with reflog.open(errors="replace") as f:
                who, _, what = f.readline().partition("\t")  # `<old> <new> <name> <<address>> <epoch> <zone>`

            fields = who.split()
            if what.startswith("clone: ") and len(fields) > 2 and fields[-2].isdigit():
                return float(fields[-2])

    @property
    def is_fresh(self) -> bool:
        """Whether the remote refs can be taken for what's on the remote now: brought up to date less than 12h ago"""
        return self.as_of is not None and not self.freshness.is_empty and time.time() - self.as_of <= Freshness.fresh_for

    @property
    def is_shallow(self) -> bool:
        """The history stops early (`git clone --depth`)"""
        return (self.checkout.git_dirs[-1] / "shallow").exists()

    @property
    def shallow_commits(self) -> set[str]:
        """Where it stops: git takes these for first commits, that added every file"""
        return set((self.checkout.git_dirs[-1] / "shallow").read_text().split()) if self.is_shallow else set()

    @property
    def is_partial(self) -> bool:
        """Cloned without all file contents (`git clone --filter`): git downloads those it needs, one by one"""
        return self.checkout.git.run("config", "--get-regexp", r"^remote\..*\.partialclonefilter$").ok

    @cached_property
    def refs(self) -> Refs:
        return Refs(self.checkout.git)

    @cached_property
    def worktree(self) -> Worktree:
        return Worktree(self.checkout.git)

    @cached_property
    def local_work(self) -> LocalWork:
        return LocalWork(self.checkout.git)

    @cached_property
    def tuning(self) -> Tuning:
        return Tuning.read(self.checkout, len(self.refs.refs))

    # Marker git leaves in the git dir while an operation waits for the user, and the operation's name
    operation_markers = (
        ("MERGE_HEAD", "merge"),
        ("rebase-merge", "rebase"),
        ("rebase-apply", "rebase"),
        ("CHERRY_PICK_HEAD", "cherry-pick"),
        ("REVERT_HEAD", "revert"),
    )

    @cached_property
    def operation(self) -> str | None:
        """Operation in progress (merge, rebase, ...), waiting for the user to finish it"""
        git_dir = self.checkout.git_dir
        return next((name for marker, name in self.operation_markers if (git_dir / marker).exists()), None)

    @property
    def detached_from(self) -> str | None:
        """Branch that a rebase or a bisect detached `HEAD` from, to go back to it once done"""
        for name in ("rebase-merge/head-name", "rebase-apply/head-name", "BISECT_START"):
            marker = self.checkout.git_dir / name
            if marker.exists():
                return marker.read_text().strip().removeprefix(LOCAL_PREFIX)

    @cached_property
    def used_branches(self) -> dict[str, Path]:
        """Folder of the worktree using each branch, by name, this one included: checked out there, being rebased or bisected.
        git refuses to delete such a branch, or to check it out in another worktree. Asked only by `mgit groom`.
        """
        result = {}
        folder = self.checkout.path
        for line in self.checkout.git.worktree_records():
            key, _, value = line.partition(" ")
            if key == "worktree":
                folder = Path(value)
                if Checkout.is_checkout(folder):  # Not when bare, nor when its folder was removed: git still lists those
                    detached_from = Checkout(folder).snapshot.detached_from
                    if detached_from:
                        result[detached_from] = folder

            elif key == "branch":
                result[value.removeprefix(LOCAL_PREFIX)] = folder

        return result

    @property
    def pull_blocker(self) -> str | None:
        """Why mgit won't attempt a pull (docs/safety.md). Git checks for untracked file collisions."""
        refs = self.refs
        current = refs.current
        if refs.head.is_detached:
            return "HEAD detached"

        if not current:
            return "no commits yet"

        if current.upstream_blocker:
            return current.upstream_blocker

        if self.operation:  # Says more than "pending changes", which usually come with it
            return f"{self.operation} in progress"

        if self.worktree.has_tracked_changes:
            return "pending changes"

        return current.lead_blocker(self.worktree.ahead, self.worktree.behind)


class Checkout:
    """A git working tree (main, linked worktree, or submodule), and the current snapshot of its state

    Every method changing the checkout drops the snapshot, whether git succeeded or not: the next access re-reads.
    """

    def __init__(self, path: Path, name: str | None = None):
        self.path = path
        self.name = name or path.name  # As shown in a workspace: its path in it, when deeper than one level
        self.git = Git(path)
        self._snapshot: Snapshot | None = None

    def __repr__(self):
        return f"Checkout({short_path(self.path)})"

    @staticmethod
    def is_checkout(path: Path) -> bool:
        """`.git` is a folder in a main checkout, a file in a linked worktree or a submodule"""
        return (path / ".git").exists()

    @classmethod
    def containing(cls, path: Path) -> Checkout | None:
        """The innermost checkout `path` is in, if any"""
        for candidate in (path, *path.parents):
            if cls.is_checkout(candidate):
                return cls(candidate)

    @cached_property
    def git_dir(self) -> Path:
        """`.git` itself, or the folder a `.git` file points to: read on first use, so a broken one fails only its checkout"""
        dot_git = self.path / ".git"
        if dot_git.is_dir():
            return dot_git

        if dot_git.is_file():
            key, _, value = dot_git.read_text().partition(":")
            if key == "gitdir" and value.strip():
                return (self.path / value.strip()).resolve()

        raise CulpritError("Not a git checkout: ", self.path)

    @property
    def git_dirs(self) -> list[Path]:
        """Its own git dir, then the one it shares refs with (for a linked worktree)"""
        commondir = self.git_dir / "commondir"
        if commondir.is_file():
            return [self.git_dir, (self.git_dir / commondir.read_text().strip()).resolve()]

        return [self.git_dir]

    @property
    def snapshot(self) -> Snapshot:
        if self._snapshot is None:
            self._snapshot = Snapshot(self)

        return self._snapshot

    def _change(self, *args: str) -> GitRun:
        self._snapshot = None
        return self.git.run(*args)

    def fetch(self) -> GitRun:
        return self._change("fetch", "--all", "--prune")

    def checkout(self, branch: str) -> GitRun:
        return self._change("switch", "--", branch)  # Never interpret a missing branch as a file to restore

    def pull(self) -> GitRun:
        """Fast-forward only: stops with nothing touched when the branch diverged from its upstream"""
        return self._change("pull", "--ff-only")

    def safe_pull(self, report: Report, switched_to: str | None = None) -> bool:
        """Pull only when nothing local can be affected (docs/safety.md), telling whether it did; why not goes in `report`

        `switched_to`: the branch just checked out (by `groom`), for the note to say so
        """
        blocker = self.snapshot.pull_blocker
        if blocker:
            report.problem("can't pull", blocker)
            return False

        before = self.snapshot.refs.head.oid
        run = self.pull()
        if not run.ok:
            # The pull's own fetch can reveal a divergence: `--ff-only` then stops, with nothing touched
            reason = "diverged" if "Not possible to fast-forward" in run.stderr else run.error
            report.problem("can't pull", reason, run.detail)
            return False

        after = self.snapshot.refs.head.oid
        commits = int(self.git.output("rev-list", "--count", f"{before}..{after}")) if after != before else 0
        report.note(Pulled(commits, switched_to))

        return True

    def optimize(self, *args: str) -> GitRun:
        """Run a git command making git faster here, and changing nothing of what it does (docs/tune.md)"""
        return self._change(*args)

    def delete(self, cleanup: BranchCleanup) -> GitRun:
        """Delete the upstream first, then the local branch: a refused remote deletion keeps the local branch too"""
        remote_command = cleanup.remote_command
        if remote_command:
            run = self._change(*remote_command)
            if not run.ok:
                return run

        return self._change(*cleanup.local_command)


class Workspace:
    """The checkouts directly inside a folder, or along the clone rules' folders under it: commands handle them in parallel"""

    def __init__(self, path: Path, checkouts: list[Checkout]):
        self.path = path
        self.checkouts = checkouts  # Sorted by name

    def __repr__(self):
        return f"Workspace({short_path(self.path)})"

    @classmethod
    def scan(cls, path: Path, *, allow_empty=False) -> Workspace:
        """Every checkout directly inside `path`, and those along the levels of the clone rules' folders under it
        (`~/projects/{group}/{name}` for `~/projects`, `~/ws/ha/{name}` for `~/ws`), named by their path in it, hidden
        folders excepted: a layout can mix depths, checkouts deeper than the rules say aren't looked for
        """
        children = sorted(path.iterdir(), key=lambda x: x.name)
        direct = [child for child in children if not child.name.startswith(".") and Checkout.is_checkout(child)]
        try:
            config = MgitConfig.load_if_any()
            if config.former:  # Else, checkouts that were shown until then would be missing, without a word
                LOG.warning("%s", former_config(config.former))

            laid_out = config.layout_checkouts(path)

        except MgitError as e:
            if not direct:
                raise

            LOG.warning("%s", e.message)  # A broken config doesn't hide the checkouts directly inside
            laid_out = []

        found = set(direct)
        for checkout in laid_out:
            name = checkout.relative_to(path)
            if checkout not in found and not any(part.startswith(".") for part in name.parts):
                found.add(checkout)

        checkouts = [Checkout(child, str(child.relative_to(path))) for child in sorted(found, key=lambda x: x.relative_to(path).parts)]

        if not checkouts and not allow_empty:
            raise CulpritError("No git checkouts in ", path)

        return cls(path, checkouts)

    def run[T](self, fn: Callable[[Checkout], T], workers: int = 8) -> Iterator[T | MgitError]:
        """`fn` applied to each checkout in parallel (see `completed()`), results yielded in checkout order"""
        done: dict[int, T | MgitError] = {}  # Finished ahead of an earlier checkout, waiting for their turn
        next_index = 0
        for index, result in self.completed(fn, workers):
            done[index] = result
            while next_index in done:
                yield done.pop(next_index)
                next_index += 1

    def completed[T](self, fn: Callable[[Checkout], T], workers: int = 8) -> Iterator[tuple[int, T | MgitError]]:
        """`fn` applied to each checkout in parallel, `workers` at a time, yielding `(index of the checkout, result)` as each
        one finishes

        An `MgitError` raised by `fn` stops only its checkout: it is yielded in place of the result.
        `GitPrompted` (or Ctrl-C) stops them all.
        """

        def guarded(checkout: Checkout) -> T | MgitError:
            try:
                return fn(checkout)

            except GitPrompted:
                raise

            except MgitError as e:
                return e

        yield from in_parallel(guarded, self.checkouts, workers)


@dataclass
class Tally:
    """What `mgit overview` counts in a checkout, added up for several: only local reads, nothing fetched"""

    checkouts: int = 0
    changes: int = 0  # Checkouts with uncommitted changes, untracked files included
    unpushed: int = 0  # Checkouts with commits on no remote branch
    groomable: int = 0  # Branches `groom` would delete (`†`)
    stashes: int = 0
    stale: int = 0  # Checkouts whose current branch has an upstream, last fetched long ago (red in `mgit status`)

    def __add__(self, other: Tally) -> Tally:
        return Tally(*(a + b for a, b in zip(astuple(self), astuple(other), strict=True)))

    @classmethod
    def read(cls, checkout: Checkout) -> Tally:
        """Runs in a worker thread: `git status`, refs, stashes and unpushed commits, as `mgit` and `mgit pending` read them"""
        snapshot = checkout.snapshot
        work = snapshot.local_work
        current = snapshot.refs.current
        return cls(
            checkouts=1,
            changes=int(not snapshot.worktree.is_clean),
            unpushed=int(work.unpushed_count > 0),
            groomable=sum(1 for branch in snapshot.refs.branches.values() if branch.cleanup),
            stashes=len(work.stashes),
            stale=int(bool(current and current.upstream and snapshot.freshness.is_stale)),
        )

    @property
    def pending(self) -> int:
        """What could be forgotten work, or cleanup: a stale fetch aside (it says nothing about local work)"""
        return self.changes + self.unpushed + self.groomable + self.stashes


class Overview:
    """`mgit overview`: the checkouts of a workspace tallied per first level in it (a `{group}`, or a checkout itself)"""

    def __init__(self, workspace: Workspace):
        self.workspace = workspace
        self.groups: dict[str, Tally] = {}
        self.problems: list[tuple[Checkout, MgitError]] = []  # Checkouts that couldn't be read

    def add(self, checkout: Checkout, result: Tally | MgitError):
        if isinstance(result, MgitError):
            self.problems.append((checkout, result))
            return

        group = Path(checkout.name).parts[0]
        self.groups[group] = self.groups.get(group, Tally()) + result

    @property
    def total(self) -> Tally:
        return sum(self.groups.values(), Tally())

    def ranked(self) -> list[tuple[str, Tally]]:
        """The groups, the ones with the most pending first, then the biggest"""
        return sorted(self.groups.items(), key=lambda item: (-item[1].pending, -item[1].checkouts, item[0]))


def target_folder(folder: Path | None) -> Path:
    """`folder`, when none is given the checkout we're in, else the current folder"""
    if folder is None:
        cwd = Path.cwd()
        checkout = Checkout.containing(cwd)
        return checkout.path if checkout else cwd

    if is_too_long(folder.absolute()):
        raise CulpritError("Folder ", clipped(str(folder)), " does not exist")

    return folder.absolute()  # `~` expanded by the CLI already, see `cli.user_path()`


def existing_folder(folder: Path | None) -> Path:
    """`target_folder()`, an error when it's not there"""
    folder = target_folder(folder)
    if folder.is_dir():
        return folder

    raise CulpritError("", folder, " is not a folder") if folder.exists() else CulpritError("Folder ", folder, " does not exist")


def find_target(folder: Path | None) -> Checkout | Workspace:
    """What a command applies to: `existing_folder()`, as a checkout or a workspace"""
    folder = existing_folder(folder)
    if Checkout.is_checkout(folder):
        return Checkout(folder)

    return Workspace.scan(folder)


@dataclass(frozen=True)
class Problem:
    """Something that went wrong for a checkout: `what` failed, `reason` says why in a few words, `detail` in full"""

    what: str  # "fetch failed", "can't pull", ...
    reason: str | None = None  # "pending changes", or git's line saying why (`GitRun.error`)
    detail: str | None = None  # git's own message, unabridged

    @property
    def short(self) -> str:
        """For a workspace row"""
        return f"{self.what}: {self.reason}" if self.reason else self.what

    @property
    def full(self) -> str:
        """For one checkout: the short form, then git's whole message when there is one"""
        if self.detail:
            return f"{self.short}\n{self.detail}"

        return self.short


@dataclass(frozen=True)
class Pulled:
    """Note of a pull that brought `commits` in (none when already up to date), right after switching to a branch or not"""

    commits: int
    switched_to: str | None = None
    dry_run: bool = False  # It would


@dataclass(frozen=True)
class DeletedBranch:
    """A branch `groom` deleted, or would: locally, and from the remote too when `upstream`"""

    name: str
    local: bool  # False when only its upstream could go (the local deletion failed, a problem says why)
    upstream: Ref | None  # Its upstream, when it was still on the remote, and got deleted

    @property
    def renamed_upstream(self) -> str | None:
        """`origin/other`, when its upstream isn't called as it is: its name alone would say the wrong one"""
        return self.upstream.name if self.upstream and self.upstream.branch != self.name else None


@dataclass(frozen=True)
class Deleted:
    """Note of what `groom` deleted"""

    branches: tuple[DeletedBranch, ...]
    dry_run: bool = False  # It would


Note = str | Pulled | Deleted


class Report:
    """What a command has to say about a checkout, beyond its status: notes, and problems (docs/model.md)"""

    def __init__(self) -> None:
        self.notes: list[Note] = []  # In the order added
        self.problems: list[Problem] = []

    def __repr__(self):
        return f"Report({len(self.notes)} notes, {len(self.problems)} problems)"

    def note(self, note: Note):
        self.notes.append(note)

    def problem(self, what: str, reason: str | None = None, detail: str | None = None):
        self.problems.append(Problem(what, reason, detail))

    def failed(self, what: str, run: GitRun) -> bool:
        """Record a problem if `run` failed, telling whether it did"""
        if not run.ok:
            self.problem(what, run.error, run.detail)

        return not run.ok


class GroomPlan(ABC):
    """`mgit groom` on one checkout: what it decides, and in which order (see docs/safety.md). Subclasses say what becomes of
    each step: all abstract, one added here can't be carried out by a dry run that doesn't know about it.
    """

    dry_run = False

    def __init__(self, checkout: Checkout):
        self.checkout = checkout

    def __repr__(self):
        return f"{type(self).__name__}({self.checkout.name})"

    @abstractmethod
    def switch(self, default: str, report: Report) -> bool:
        """Get on the `default` branch and pull it, telling whether deletions can go on"""

    @abstractmethod
    def pull(self, report: Report):
        """Pull the default branch, already checked out, with nothing local in the way"""

    @abstractmethod
    def delete(self, cleanup: BranchCleanup, report: Report, /) -> DeletedBranch | None:
        """Delete a branch, its upstream first, None when neither could be"""

    def blocker(self, branch: str) -> str | None:
        """Why `branch` can't be deleted, nor checked out if it's not the current one: it's in use. None when it isn't."""
        snapshot = self.checkout.snapshot
        if branch == snapshot.detached_from:  # First: a bisect that just started hasn't detached `HEAD` yet
            return f"{snapshot.operation or 'bisect'} in progress"

        if branch == snapshot.refs.head.branch:
            if snapshot.operation:
                return f"{snapshot.operation} in progress"

            return "pending changes" if snapshot.worktree.has_tracked_changes else None

        folder = snapshot.used_branches.get(branch)
        return f"used by worktree at {short_path(folder)}" if folder else None

    def cleanups(self, report: Report) -> list[BranchCleanup]:
        """Branches to delete, the current one first: those in use are kept, here and on the remote (reason in `report`).
        An upstream that several track goes with the last one, or stays with those kept.
        """
        refs = self.checkout.snapshot.refs
        result = []
        kept = set()
        for branch in refs.branches.values():
            cleanup = branch.cleanup
            blocker = self.blocker(branch.name) if cleanup else None
            if cleanup and blocker:
                report.problem(f"can't groom {branch.name}", blocker)
                kept.add(cleanup.upstream)

            elif cleanup:
                result.append(cleanup)

        result.sort(key=lambda cleanup: cleanup.name != refs.head.branch)
        last = {cleanup.upstream: cleanup for cleanup in result if cleanup.upstream not in kept}
        return [cleanup if last.get(cleanup.upstream) is cleanup else replace(cleanup, upstream=None) for cleanup in result]

    def run(self, report: Report):
        """Fetch, get on the default branch if the current one goes, pull it, then delete each groomable branch"""
        checkout = self.checkout
        if report.failed("fetch failed", checkout.fetch()):  # A dry run fetches too: else, it could list other branches
            return

        refs = checkout.snapshot.refs
        default = refs.default_branch
        cleanups = self.cleanups(report)
        if cleanups and cleanups[0].name == refs.head.branch:
            blocker = self.blocker(default)
            if blocker:
                report.problem(f"can't switch to {default}", blocker)
                return

            if not self.switch(default, report):
                return

        elif refs.head.branch == default and not checkout.snapshot.pull_blocker:
            self.pull(report)  # Already there: pulled when nothing local is in the way, deletions don't depend on it

        branches = tuple(branch for cleanup in cleanups if (branch := self.delete(cleanup, report)))
        if branches:
            report.note(Deleted(branches, self.dry_run))

        elif not report.notes and not report.problems:
            report.note("nothing to groom")


class GroomRun(GroomPlan):
    """`mgit groom`: each step is carried out"""

    def switch(self, default: str, report: Report) -> bool:
        if report.failed(f"can't switch to {default}", self.checkout.checkout(default)):
            return False

        if not self.checkout.safe_pull(report, switched_to=default):  # Local commits on the default branch stop it here
            report.note(f"switched to {default}")  # Said only then: a successful pull says it in its own note
            return False

        return True

    def pull(self, report: Report):
        self.checkout.safe_pull(report)

    def delete(self, cleanup: BranchCleanup, report: Report) -> DeletedBranch | None:
        run = self.checkout.delete(cleanup)
        upstream = cleanup.upstream_ref
        if upstream and run.args == cleanup.remote_command:
            # Refused: someone pushed since the fetch, the local branch stays
            report.problem(f"can't delete {upstream.name}", run.error, run.detail)
            return None

        local = not report.failed(f"can't delete {cleanup.name}", run)
        return DeletedBranch(cleanup.name, local, upstream) if local or upstream else None


class GroomPreview(GroomPlan):
    """`mgit groom --dry-run`: each step is foretold from what the fetch brought, with what would stop it. Only git or the
    remote can still refuse one (a protected branch, a push in between).
    """

    dry_run = True

    def switch(self, default: str, report: Report) -> bool:
        behind = 0
        branch = self.checkout.snapshot.refs.branch(default)  # None: git creates it from the remote's, up to date
        if branch and branch.activity:
            behind = branch.activity.behind
            # Only Git can tell whether an untracked file will collide during the actual switch or pull.
            blocker = branch.upstream_blocker or branch.lead_blocker(branch.activity.ahead, behind)
            if blocker:
                report.problem(f"can't pull {default}", blocker)
                report.note(f"would switch to {default}")
                return False

        report.note(Pulled(behind, switched_to=default, dry_run=True))
        return True

    def pull(self, report: Report):
        behind = self.checkout.snapshot.worktree.behind
        if behind:
            report.note(Pulled(behind, dry_run=True))

    def delete(self, cleanup: BranchCleanup, _report: Report, /) -> DeletedBranch | None:
        return DeletedBranch(cleanup.name, True, cleanup.upstream_ref)


class TuneCall:
    """One git command `mgit upkeep speed-up` runs in a checkout, and its outcome once `run()`"""

    def __init__(self, checkout: Checkout, action: TuneAction, args: tuple[str, ...]):
        self.checkout = checkout
        self.action = action
        self.args = args
        self.result: GitRun | None = None

    def __repr__(self):
        return f"TuneCall({self.checkout.name}: git {' '.join(self.args)})"

    def run(self):
        checkout = self.checkout
        probe = self.action is TuneAction.PROBE_MTIMES  # Changes nothing: creates then removes a folder in the worktree
        self.result = checkout.git.run(*self.args) if probe else checkout.optimize(*self.args)

    @property
    def ok(self) -> bool:
        return bool(self.result and self.result.ok)

    @property
    def failed(self) -> bool:
        """Ran, and failed: a failed probe isn't a failure, it tells the untracked cache can't be used here"""
        return bool(self.result) and not self.ok and self.action is not TuneAction.PROBE_MTIMES


class TunePlan:
    """`mgit upkeep speed-up` on one checkout: the git commands adding the speed-ups git would use (see docs/tune.md)"""

    # git checks that it can trust folder mtimes, which the untracked cache relies on (not on some network drives): ~6 s
    probe = ("update-index", "--test-untracked-cache")

    def __init__(self, checkout: Checkout):
        self.checkout = checkout
        self.tuning = checkout.snapshot.tuning  # As it was before tuning: what the report counts

    def __repr__(self):
        return f"TunePlan({self.checkout.name})"

    def calls(self) -> Iterator[TuneCall]:
        """Each git command to run, in turn: the caller runs each one before asking for the next, which can depend on it"""
        actions = {TuneStep.PACK_REFS: TuneAction.PACK_REFS, TuneStep.COMMIT_GRAPH: TuneAction.WRITE_GRAPH}
        for step in self.tuning.steps:
            if step is TuneStep.UNTRACKED_CACHE:
                probe = TuneCall(self.checkout, TuneAction.PROBE_MTIMES, self.probe)
                yield probe
                action = TuneAction.CACHE_ON if probe.ok else TuneAction.CACHE_OFF
                yield TuneCall(self.checkout, action, action.value)

            else:
                yield TuneCall(self.checkout, actions[step], actions[step].value)

    def run(self) -> list[TuneCall]:
        """Run every call"""
        result = []
        for call in self.calls():
            call.run()
            result.append(call)

        return result
