"""Object model of a git checkout, see docs/proposed/model.md"""

from __future__ import annotations

import contextlib
import enum
import logging
import os
import signal
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import ClassVar, TYPE_CHECKING, TypeVar

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

LOG = logging.getLogger("mgit")
T = TypeVar("T")
LOCAL_PREFIX = "refs/heads/"
REMOTE_PREFIX = "refs/remotes/"


class MgitError(Exception):
    """Stops the current operation: `main()` prints the message to stderr and exits with `exit_code`"""

    def __init__(self, message: str, exit_code: int = 1):
        super().__init__(message)
        self.message = message
        self.exit_code = exit_code


class GitPrompted(MgitError):
    """git wanted to ask something: never expected (choice 18), the whole command stops, even in a workspace"""

    def __init__(self, run: GitRun, path: Path):
        command = f"git -C {short_path(path)} {run.command}"
        super().__init__(f"oops! git is asking questions, check with git directly:\n  {command}\n{run.detail}")


def short_path(path: Path | str) -> str:
    """`path` with the home folder shown as `~`"""
    path = Path(path)
    home = Path.home()
    if path == home:
        return "~"

    if path.is_relative_to(home):
        return f"~/{path.relative_to(home)}"

    return str(path)


class GitRun:
    """Outcome of one git command"""

    # What git and ssh say when they can't ask: credentials over https, confirming an unknown (or changed) host key
    prompt_markers = ("terminal prompts disabled", "Host key verification failed")

    # Lines that only say something failed, when another line says why (push header, git's generic remote failures)
    noise = (
        "To ",
        "and the repository exists",
        "error: failed to push some refs",
        "fatal: Could not read from remote repository",
        "Please make sure you have the correct access rights",
    )

    def __init__(self, args: tuple[str, ...], exit_code: int, stdout: str, stderr: str):
        self.args = args
        self.exit_code = exit_code
        self.stdout = stdout
        self.stderr = stderr

    def __repr__(self):
        return f"git {self.command}: exit {self.exit_code}"

    @property
    def command(self) -> str:
        return " ".join(self.args)

    @property
    def ok(self) -> bool:
        return self.exit_code == 0

    @property
    def output(self) -> str:
        return self.stdout.strip()

    @property
    def lines(self) -> list[str]:
        """Non-empty lines of stdout, kept as git printed them"""
        return [line for line in self.stdout.splitlines() if line]

    @property
    def detail(self) -> str | None:
        """git's own explanation of a failure, unabridged"""
        if not self.ok:
            return (self.stderr or self.stdout).strip() or f"git exited with code {self.exit_code}"

    @property
    def error(self) -> str | None:
        """One-line summary of a failure, the line saying why: short enough for a workspace row (render caps it)"""
        detail = self.detail
        if detail is None:
            return None

        lines = [" ".join(line.split()).rstrip(".") for line in detail.splitlines() if line.strip()]
        lines = [line for line in lines if not line.startswith(self.noise)] or lines
        for line in lines:
            prefix, separator, message = line.partition(":")
            if separator and prefix in ("error", "fatal", "git", "ssh"):
                return message.strip()

        return lines[0]

    @property
    def prompted(self) -> bool:
        """Failed because git (or ssh) wanted to ask something

        A key needing a passphrase isn't recognizable: ssh skips it, and fails like for any denied access.
        """
        return not self.ok and any(marker in self.stderr for marker in self.prompt_markers)

    def checked(self) -> GitRun:
        """This run, raising `MgitError` if it failed"""
        if not self.ok:
            raise MgitError(f"git {self.command} failed:\n{self.detail}")

        return self


class Git:
    """Runs git commands in one checkout, logging each run at debug level (shown with `-v`)

    git never prompts (choice 18): no terminal, no askpass helper, nothing on stdin. A run that wanted to ask
    raises `GitPrompted`. ssh agents and git credential helpers work as usual.
    """

    _running: ClassVar[set[subprocess.Popen[str]]] = set()  # Across threads, see `interrupt_all()`
    _lock: ClassVar[threading.Lock] = threading.Lock()

    def __init__(self, path: Path):
        self.path = path

    def __repr__(self):
        return f"Git({short_path(self.path)})"

    @staticmethod
    def env() -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if k != "SSH_ASKPASS"}
        env["GIT_ASKPASS"] = ""  # Set, but empty: git then skips `core.askPass` and `SSH_ASKPASS` too
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["GCM_INTERACTIVE"] = "never"  # Git Credential Manager
        env["SSH_ASKPASS_REQUIRE"] = "never"
        return env

    def run(self, *args: str) -> GitRun:
        """Run git with `args`, failures are returned for the caller to report"""
        LOG.debug("git -C %s %s", short_path(self.path), " ".join(args))
        cmd = ["git", "-C", str(self.path), *args]
        # A new session has no controlling terminal: ssh can't ask for anything either
        popen = subprocess.Popen(  # noqa: S603
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=self.env(),
            start_new_session=True,
        )
        with popen as proc, self._tracked(proc):
            try:
                stdout, stderr = proc.communicate()

            except BaseException:  # Ctrl-C: in its own session, git didn't get it
                self._interrupt(proc)
                raise

        run = GitRun(args, proc.returncode, stdout, stderr)
        if run.prompted:
            raise GitPrompted(run, self.path)

        return run

    @classmethod
    @contextlib.contextmanager
    def _tracked(cls, proc: subprocess.Popen[str]):
        with cls._lock:
            cls._running.add(proc)

        try:
            yield

        finally:
            with cls._lock:
                cls._running.discard(proc)

    @classmethod
    def interrupt_all(cls):
        """Interrupt every git still running, from any thread"""
        with cls._lock:
            running = list(cls._running)

        for proc in running:
            cls._interrupt(proc)

    @staticmethod
    def _interrupt(proc: subprocess.Popen[str]):
        """What Ctrl-C would have done: SIGINT to git and its children (ssh, ...), git then removes its lock files"""
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGINT)

        try:
            proc.wait(timeout=5)

        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)

    def output(self, *args: str) -> str:
        """Stripped stdout of git with `args`, raising `MgitError` if it fails"""
        return self.run(*args).checked().output

    def lines(self, *args: str) -> list[str]:
        """Non-empty stdout lines of git with `args`, raising `MgitError` if it fails"""
        return self.run(*args).checked().lines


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
    SQUASHED = "squashed"  # Merging it into the base would change nothing: squash-merged (or cherry-picked)


class Cleanup:
    """Which refs are absorbed into `base`: computed on first ask, cached per commit"""

    def __init__(self, git: Git, base: Ref):
        self.git = git
        self.base = base
        self._verdicts: dict[str, Absorbed | None] = {}  # By oid: a ref and its upstream often point to the same commit

    def __repr__(self):
        return f"Cleanup({self.base.name})"

    @cached_property
    def merged(self) -> set[str]:
        """oids of every branch ref reachable from `base`, one `for-each-ref --merged` per snapshot"""
        fmt = "--format=%(objectname)"
        return set(self.git.lines("for-each-ref", f"--merged={self.base.refname}", fmt, LOCAL_PREFIX, REMOTE_PREFIX))

    def absorbed(self, ref: Ref) -> Absorbed | None:
        """How `ref` was absorbed into `base`, None if it brings something `base` doesn't have"""
        if ref.oid not in self._verdicts:
            self._verdicts[ref.oid] = self._verdict(ref)

        return self._verdicts[ref.oid]

    def _verdict(self, ref: Ref) -> Absorbed | None:
        if ref.oid in self.merged:
            return Absorbed.MERGED

        # Squash-merged: a merge that would leave the base's tree as it is (exit 1 on conflicts)
        run = self.git.run("merge-tree", "--write-tree", "--no-messages", self.base.refname, ref.refname)
        if run.ok and run.lines == [self.base.tree]:
            return Absorbed.SQUASHED


@dataclass(frozen=True)
class BranchCleanup:
    """What deleting a cleanable branch takes: its upstream (if still there), and the local branch"""

    name: str
    force: bool  # Squash-merged: git can't tell it's merged, `git branch -D` is needed
    upstream: Upstream | None  # Upstream to delete from its remote, None when gone or local

    @property
    def remote_command(self) -> tuple[str, ...] | None:
        """Deletion of the upstream, refused by the remote if someone pushed to it since it was last fetched"""
        if self.upstream and self.upstream.ref:
            remote_ref = f"{LOCAL_PREFIX}{self.upstream.branch}"
            lease = f"--force-with-lease={remote_ref}:{self.upstream.ref.oid}"
            return ("push", lease, "--delete", self.upstream.remote, remote_ref)

    @property
    def local_command(self) -> tuple[str, ...]:
        return ("branch", "--delete", "--force", self.name) if self.force else ("branch", "--delete", self.name)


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
    def protected(self) -> bool:
        """Never cleaned up: the default branch, or a branch some remote's `HEAD` points to"""
        return self.is_default or self.name in self.refs.remote_heads.values()

    @property
    def cleanup(self) -> BranchCleanup | None:
        """How to delete this branch, None when it can't be: not protected, absorbed, upstream absorbed too"""
        cleanup = self.refs.cleanup
        if self.protected or not cleanup:
            return None

        absorbed = cleanup.absorbed(self.ref)
        if not absorbed:
            return None

        upstream = self.upstream
        if not upstream or not upstream.ref or upstream.ref.is_local:
            return BranchCleanup(self.name, absorbed is Absorbed.SQUASHED, None)  # Nothing to delete on a remote

        # An upstream still present goes too: it must be on the remote mgit works with, and absorbed as well
        eligible = upstream.remote == self.refs.remote and upstream.branch != self.refs.default_branch and not cleanup.base.is_local
        if eligible and cleanup.absorbed(upstream.ref):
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

    @cached_property
    def cleanup(self) -> Cleanup | None:
        """Cleanup verdicts against `base`, None without a base (no git call until a verdict is asked for)"""
        base = self.base
        return Cleanup(self.git, base) if base else None


class Change(enum.Enum):
    """Kind of a pending change, as shown in a status line"""

    ADDED = "added"
    MODIFIED = "modified"  # Renames, copies and type changes included
    DELETED = "deleted"
    UNTRACKED = "untracked"
    CONFLICTED = "conflicted"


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

        return Change.MODIFIED

    @property
    def short_status(self) -> str:
        """Status letters as `git status --short` shows them: `M `, ` M`, `??`, ..."""
        return self.state.replace(".", " ")


class Worktree:
    """Pending changes, and how the current branch compares with its upstream, from one `git status`"""

    def __init__(self, git: Git):
        self.git = git
        self.changes: list[FileChange] = []
        self.upstream: str | None = None  # Short name of the upstream, when one is configured
        self.ahead_behind: tuple[int, int] | None = None  # Absent when there is no upstream, or it's gone
        self._read()

    def __repr__(self):
        return f"Worktree({short_path(self.git.path)})"

    def _read(self):
        # `-z`: paths come as they are (no quoting), each entry ends with NUL, a rename's origin is an entry of its own
        args = ("status", "--porcelain=v2", "--branch", "-z")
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
                self.changes.append(FileChange(fields[7], fields[0]))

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

    fetched_at: float | None
    stale_after: ClassVar[int] = 12 * 60 * 60  # Seconds

    @classmethod
    def read(cls, git_dirs: list[Path]) -> Freshness:
        """A linked worktree has its own `FETCH_HEAD`, but shares remote refs: a fetch from any of them counts"""
        mtimes = [path.stat().st_mtime for path in (d / "FETCH_HEAD" for d in git_dirs) if path.exists()]
        return cls(max(mtimes, default=None))

    @property
    def age(self) -> float | None:
        """Seconds since the last fetch (attempt: a failed fetch touches `FETCH_HEAD` too)"""
        if self.fetched_at is not None:
            return time.time() - self.fetched_at

    @property
    def is_stale(self) -> bool:
        """Not fetched in a while, or never (a fresh clone has no `FETCH_HEAD` yet)"""
        age = self.age
        return age is None or age > self.stale_after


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
    def refs(self) -> Refs:
        return Refs(self.checkout.git)

    @cached_property
    def worktree(self) -> Worktree:
        return Worktree(self.checkout.git)


class Checkout:
    """A git working tree (main, linked worktree, or submodule), and the current snapshot of its state

    Every method changing the checkout drops the snapshot, whether git succeeded or not: the next access re-reads.
    """

    def __init__(self, path: Path):
        self.path = path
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

        raise MgitError(f"{short_path(self.path)}: not a git checkout")

    @property
    def name(self) -> str:
        return self.path.name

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
        return self._change("checkout", branch)

    def pull(self) -> GitRun:
        """Fast-forward only: stops with nothing touched when the branch diverged from its upstream"""
        return self._change("pull", "--ff-only")

    def delete(self, cleanup: BranchCleanup) -> GitRun:
        """Delete the upstream first, then the local branch: a refused remote deletion keeps the local branch too"""
        remote_command = cleanup.remote_command
        if remote_command:
            run = self._change(*remote_command)
            if not run.ok:
                return run

        return self._change(*cleanup.local_command)


class Workspace:
    """The checkouts directly inside a folder, which commands handle in parallel"""

    max_workers: ClassVar[int] = 8  # Polite with git servers and ssh connection limits when fetching

    def __init__(self, path: Path, checkouts: list[Checkout]):
        self.path = path
        self.checkouts = checkouts  # Sorted by name

    def __repr__(self):
        return f"Workspace({short_path(self.path)})"

    @classmethod
    def scan(cls, path: Path) -> Workspace:
        """Every checkout directly inside `path`, hidden folders excepted"""
        children = sorted(path.iterdir(), key=lambda x: x.name)
        checkouts = [Checkout(child) for child in children if not child.name.startswith(".") and Checkout.is_checkout(child)]
        if not checkouts:
            raise MgitError(f"{short_path(path)}: no git checkouts")

        return cls(path, checkouts)

    def run(self, fn: Callable[[Checkout], T]) -> Iterator[T | MgitError]:
        """`fn` applied to each checkout in parallel, results yielded in checkout order as soon as available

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

        with ThreadPoolExecutor(max_workers=min(self.max_workers, len(self.checkouts))) as executor:
            try:
                yield from executor.map(guarded, self.checkouts)

            except BaseException:  # `GitPrompted`, Ctrl-C, ...: stop everything still queued or running
                executor.shutdown(wait=False, cancel_futures=True)
                Git.interrupt_all()
                raise


def find_target(folder: Path | None) -> Checkout | Workspace:
    """What a command applies to: the checkout we're in when no folder is given, else `folder` as a checkout or workspace"""
    if folder is None:
        cwd = Path.cwd()
        checkout = Checkout.containing(cwd)
        if checkout:
            return checkout

        folder = cwd

    folder = folder.expanduser().absolute()
    if not folder.is_dir():
        raise MgitError(f"No folder '{short_path(folder)}'")

    if Checkout.is_checkout(folder):
        return Checkout(folder)

    return Workspace.scan(folder)
