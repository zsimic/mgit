"""Running git: the bottom layer, everything else builds on it (see docs/running-git.md)"""

from __future__ import annotations

import contextlib
import functools
import logging
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections import defaultdict
from concurrent.futures import as_completed, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar, TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

LOG = logging.getLogger("mgit")

type JsonObject = dict[str, object]  # Built for `--json`, or parsed: `object`, not `Any`, so that a value is checked before use


class MgitError(Exception):
    """Stops the current operation: `main()` prints the message to stderr and exits with `exit_code`"""

    def __init__(self, message: str, exit_code: int = 1):
        super().__init__(message)
        self.message = message
        self.exit_code = exit_code


class CulpritError(MgitError):
    """One thing is at fault, a folder or what was typed: `render.problem()` shows only that in red, not the words around it"""

    def __init__(self, before: str, culprit: Path | str, after: str = ""):
        self.before = before
        self.is_folder = isinstance(culprit, Path)
        self.culprit = short_path(culprit) if isinstance(culprit, Path) else culprit
        self.after = after
        super().__init__(f"{before}{self.culprit}{after}")


def required[T](value: T | None, message: str) -> T:
    """`value`, which only a bug in mgit can leave `None`: stops with `message` then (kept by `python -O`, unlike `assert`)"""
    if value is None:
        raise MgitError(f"internal error: {message}")

    return value


class GitPrompted(MgitError):
    """git wanted to ask something: never expected (docs/running-git.md), the whole command stops, even in a workspace"""

    def __init__(self, run: GitRun, path: Path):
        self.run = run
        command = f"git -C {short_path(path)} {run.command}"
        super().__init__(f"oops! git is asking questions, check with git directly:\n  {command}\n{run.detail}")


@functools.cache
def git_executable() -> str:
    """git as found on PATH, except for the macOS shim `/usr/bin/git`: what it would run instead, without its ~7 ms

    The shim runs `xcrun`, which runs git from the active developer dir: `DEVELOPER_DIR`, else what `xcode-select`
    chose, else the Command Line Tools. A git installed elsewhere (Homebrew, ...) and found first on PATH is kept.
    """
    found = shutil.which("git")
    if sys.platform == "darwin" and found == "/usr/bin/git":
        developer_dir = os.environ.get("DEVELOPER_DIR")
        if not developer_dir:
            with contextlib.suppress(OSError):
                developer_dir = os.readlink("/var/db/xcode_select_link")

        candidate = Path(developer_dir or "/Library/Developer/CommandLineTools") / "usr" / "bin" / "git"
        if os.access(candidate, os.X_OK):
            return str(candidate)

    return found or "git"


def short_path(path: Path | str) -> str:
    """`path` with the home folder shown as `~`"""
    path = Path(path)
    home = Path.home()
    if path == home:
        return "~"

    if path.is_relative_to(home):
        return f"~/{path.relative_to(home)}"

    return str(path)


def is_checkout(path: Path) -> bool:
    """`.git` is a folder in a main checkout, a file in a linked worktree or a submodule. No for a folder that can't be read:
    up to Python 3.13, `Path.exists()` raises
    """
    return os.path.exists(path / ".git")


class GitRun:
    """Outcome of one git command"""

    # What git and ssh say when they can't ask: credentials over https, confirming an unknown (or changed) host key
    no_login = "terminal prompts disabled"
    prompt_markers = (no_login, "Host key verification failed")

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
        """Non-empty lines of stdout, kept as git printed them

        Not `splitlines()`: it also cuts at form feeds, U+2028..., which a branch name or a path can hold.
        """
        return [line for line in self.stdout.split("\n") if line]

    @property
    def records(self) -> list[str]:
        """Non-empty NUL-ended entries of stdout (`-z`, or `%00` ending a format), for what holds free text: a subject or an
        author can have any line break in it, `\r` included
        """
        return [record for record in (entry.strip("\n") for entry in self.stdout.split("\0")) if record]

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

    @property
    def wants_credentials(self) -> bool:
        """Failed for lack of a login over https: what a private repo gives, and one that isn't there"""
        return not self.ok and self.no_login in self.stderr

    def checked(self) -> GitRun:
        """This run, raising `MgitError` if it failed: why on the first line, all that a workspace row shows

        Only the subcommand is named, some have very long arguments: `-vv` logs them.
        """
        if detail := self.detail:
            message = f"git {GitCall.subcommand(self.args)} failed: {self.error}"
            raise MgitError(f"{message}\n{detail}" if "\n" in detail else message)

        return self


@dataclass(frozen=True)
class GitCall:
    """One git command run: its subcommand, in which checkout, for how long, and whether it succeeded"""

    command: str
    path: Path
    seconds: float
    ok: bool

    @staticmethod
    def subcommand(args: tuple[str, ...]) -> str:
        """`log` for `-c core.quotePath=false log ...`: the options before the subcommand skipped, with their values"""
        i = 0
        while i < len(args) and args[i].startswith("-"):
            i += 2 if args[i] in ("-c", "-C") else 1

        return args[i] if i < len(args) else "?"


@dataclass(frozen=True)
class GitBucket:
    """The runs of one git subcommand"""

    command: str
    calls: list[GitCall]

    @property
    def seconds(self) -> float:
        return sum(call.seconds for call in self.calls)

    @property
    def slowest(self) -> GitCall:
        return max(self.calls, key=lambda call: call.seconds)

    @property
    def nonzero(self) -> int:
        """Runs exiting non-zero: not always a failure, `merge-tree` says "conflicts" that way"""
        return sum(not call.ok for call in self.calls)


class GitStats:
    """Every git command run while it is `Git.stats` (with `-v`), for the summary shown at the end"""

    def __init__(self):
        self.started = time.perf_counter()
        self.calls: list[GitCall] = []
        self._lock = threading.Lock()  # Workspace checkouts run git from worker threads

    def __repr__(self):
        return f"GitStats({len(self.calls)} calls)"

    def add(self, call: GitCall):
        with self._lock:
            self.calls.append(call)

    @property
    def wall(self) -> float:
        """Seconds since this started: less than the time spent in git when checkouts run in parallel"""
        return time.perf_counter() - self.started

    @property
    def seconds(self) -> float:
        return sum(call.seconds for call in self.calls)

    def buckets(self) -> list[GitBucket]:
        """Calls per subcommand, the one git spent the most time on first"""
        calls = defaultdict(list)
        for call in self.calls:
            calls[call.command].append(call)

        return sorted((GitBucket(command, runs) for command, runs in calls.items()), key=lambda b: -b.seconds)

    def checkouts(self) -> list[tuple[Path, float]]:
        """Time spent in git per checkout, the slowest first"""
        seconds: dict[Path, float] = defaultdict(float)
        for call in self.calls:
            seconds[call.path] += call.seconds

        return sorted(seconds.items(), key=lambda item: -item[1])


class Git:
    """Runs git commands in one checkout, logging each run at debug level (shown with `-vv`), timed in `stats`

    git never prompts (docs/running-git.md): no terminal, no askpass helper, nothing on stdin. A run that wanted to ask
    raises `GitPrompted`. ssh agents and git credential helpers work as usual.
    """

    # Which repo to work on, set by git for what it runs (a hook, an alias...): would win over the checkout's own `.git`
    # Those of `git rev-parse --local-env-vars`, but the config ones: `git -c` still applies
    repo_variables: ClassVar[frozenset[str]] = frozenset(
        {
            "GIT_ALTERNATE_OBJECT_DIRECTORIES",
            "GIT_COMMON_DIR",
            "GIT_DIR",
            "GIT_GRAFT_FILE",
            "GIT_IMPLICIT_WORK_TREE",
            "GIT_INDEX_FILE",
            "GIT_NO_REPLACE_OBJECTS",
            "GIT_OBJECT_DIRECTORY",
            "GIT_PREFIX",
            "GIT_REPLACE_REF_BASE",
            "GIT_SHALLOW_FILE",
            "GIT_WORK_TREE",
        }
    )

    _running: ClassVar[set[subprocess.Popen[bytes]]] = set()  # Across threads, see `interrupt_all()`
    _lock: ClassVar[threading.Lock] = threading.Lock()
    stats: ClassVar[GitStats | None] = None  # Set by `main()` with `-v`

    def __init__(self, path: Path, errors: str = "replace"):
        self.path = path
        self.errors = errors  # Bytes that aren't UTF-8 (a Latin-1 file in a patch): shown as `�` by default, never a crash

    def __repr__(self):
        return f"Git({short_path(self.path)})"

    def lossless(self) -> Git:
        """Same checkout, output decoded so it encodes back to the exact bytes git gave: for comparing, or piping back in"""
        return Git(self.path, errors="surrogateescape")

    @classmethod
    def env(cls) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if k != "SSH_ASKPASS" and k not in cls.repo_variables}
        env["GIT_ASKPASS"] = ""  # Set, but empty: git then skips `core.askPass` and `SSH_ASKPASS` too
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["GCM_INTERACTIVE"] = "never"  # Git Credential Manager
        env["SSH_ASKPASS_REQUIRE"] = "never"
        return env

    def run(self, *args: str, env: dict[str, str] | None = None, stdin: str | None = None) -> GitRun:
        """Run git with `args` (`env` on top of ours, `stdin` fed to it), failures are returned for the caller to report"""
        LOG.debug("git -C %s %s", short_path(self.path), " ".join(args))
        started = time.perf_counter()
        cmd = [git_executable(), "-C", str(self.path), *args]
        # A new session has no controlling terminal: ssh can't ask for anything either
        popen = subprocess.Popen(  # noqa: S603
            cmd,
            stdin=subprocess.DEVNULL if stdin is None else subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={**self.env(), **(env or {})},
            start_new_session=True,
        )
        with popen as proc, self._tracked(proc):
            try:
                stdout, stderr = proc.communicate(stdin.encode(errors=self.errors) if stdin is not None else None)

            except BaseException:  # Ctrl-C: in its own session, git didn't get it
                self._interrupt(proc)
                raise

        # Text mode changes CR and CRLF to LF, even inside patches and NUL-delimited filenames.
        run = GitRun(args, proc.returncode, stdout.decode(errors=self.errors), stderr.decode(errors="replace"))
        if self.stats:
            self.stats.add(GitCall(GitCall.subcommand(args), self.path, time.perf_counter() - started, run.ok))

        if run.prompted:
            raise GitPrompted(run, self.path)

        return run

    @classmethod
    @contextlib.contextmanager
    def _tracked(cls, proc: subprocess.Popen[bytes]):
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
    def _interrupt(proc: subprocess.Popen[bytes]):
        """What Ctrl-C would have done: SIGINT to git and its children (ssh, ...), git then removes its lock files"""
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGINT)

        try:
            proc.wait(timeout=5)

        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)

    def worktree_records(self) -> list[str]:
        """Porcelain fields, with literal paths on Git that supports NUL separators."""
        args = ("worktree", "list", "--porcelain")
        run = self.run(*args, "-z")
        if run.exit_code == 129:  # Git 2.34 doesn't know -z here
            return self.lines(*args)

        return run.checked().stdout.split("\0")

    def output(self, *args: str) -> str:
        """Stripped stdout of git with `args`, raising `MgitError` if it fails"""
        return self.run(*args).checked().output

    def lines(self, *args: str) -> list[str]:
        """Non-empty stdout lines of git with `args`, raising `MgitError` if it fails"""
        return self.run(*args).checked().lines


def in_parallel[I, T](fn: Callable[[I], T], items: Sequence[I], workers: int) -> Iterator[tuple[int, T]]:
    """`fn`, which runs git, applied to each of `items`, `workers` at a time, yielding `(index of the item, result)` as each one
    finishes. An exception, from `fn` or Ctrl-C, stops them all.
    """
    if not items:
        return

    with ThreadPoolExecutor(max_workers=min(workers, len(items))) as executor:
        futures = {executor.submit(fn, item): index for index, item in enumerate(items)}
        try:
            for future in as_completed(futures):
                yield futures[future], future.result()

        except BaseException:  # Stop everything still queued or running
            executor.shutdown(wait=False, cancel_futures=True)
            Git.interrupt_all()
            raise
