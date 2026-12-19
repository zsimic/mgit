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
from pathlib import Path
from typing import ClassVar

LOG = logging.getLogger("mgit")


class MgitError(Exception):
    """Stops the current operation: `main()` prints the message to stderr and exits with `exit_code`"""

    def __init__(self, message: str, exit_code: int = 1):
        super().__init__(message)
        self.message = message
        self.exit_code = exit_code


class GitPrompted(MgitError):
    """git wanted to ask something: never expected (docs/running-git.md), the whole command stops, even in a workspace"""

    def __init__(self, run: GitRun, path: Path):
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

    git never prompts (docs/running-git.md): no terminal, no askpass helper, nothing on stdin. A run that wanted to ask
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

    def run(self, *args: str, env: dict[str, str] | None = None, input: str | None = None) -> GitRun:  # noqa: A002
        """Run git with `args` (and `env` on top of ours, `input` on stdin), failures are returned for the caller to report"""
        LOG.debug("git -C %s %s", short_path(self.path), " ".join(args))
        cmd = [git_executable(), "-C", str(self.path), *args]
        # A new session has no controlling terminal: ssh can't ask for anything either
        popen = subprocess.Popen(  # noqa: S603
            cmd,
            stdin=subprocess.DEVNULL if input is None else subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env={**self.env(), **(env or {})},
            start_new_session=True,
        )
        with popen as proc, self._tracked(proc):
            try:
                stdout, stderr = proc.communicate(input)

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
