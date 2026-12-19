"""Object model of a git checkout, see docs/proposed/model.md"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

LOG = logging.getLogger("mgit")


class MgitError(Exception):
    """Stops the current operation: `main()` prints the message to stderr and exits with `exit_code`"""

    def __init__(self, message: str, exit_code: int = 1):
        super().__init__(message)
        self.message = message
        self.exit_code = exit_code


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

    def __init__(self, args: tuple[str, ...], proc: subprocess.CompletedProcess[str]):
        self.args = args
        self.exit_code = proc.returncode
        self.stdout = proc.stdout
        self.stderr = proc.stderr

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
        """One-line summary of a failure, short enough for a status line"""
        detail = self.detail
        if detail is None:
            return None

        lines = [line.strip().rstrip(".") for line in detail.splitlines() if line.strip()]
        for line in lines:
            prefix, separator, message = line.partition(":")
            if separator and prefix in ("git", "error", "fatal"):
                return message.strip()

        return lines[0]

    def checked(self) -> GitRun:
        """This run, raising `MgitError` if it failed"""
        if not self.ok:
            raise MgitError(f"git {self.command} failed:\n{self.detail}")

        return self


class Git:
    """Runs git commands in one checkout, logging each run at debug level (shown with `-v`)"""

    def __init__(self, path: Path):
        self.path = path

    def __repr__(self):
        return f"Git({short_path(self.path)})"

    def run(self, *args: str) -> GitRun:
        """Run git with `args`, failures are returned for the caller to report"""
        LOG.debug("git -C %s %s", short_path(self.path), " ".join(args))
        cmd = ["git", "-C", str(self.path), *args]
        proc = subprocess.run(cmd, check=False, capture_output=True, text=True)  # noqa: S603
        return GitRun(args, proc)

    def output(self, *args: str) -> str:
        """Stripped stdout of git with `args`, raising `MgitError` if it fails"""
        return self.run(*args).checked().output

    def lines(self, *args: str) -> list[str]:
        """Non-empty stdout lines of git with `args`, raising `MgitError` if it fails"""
        return self.run(*args).checked().lines
