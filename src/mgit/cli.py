from __future__ import annotations

import argparse
import logging
import re
import sys
from abc import ABC, abstractmethod
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING

from rich.text import Text

from mgit import render
from mgit.git import Git, GitStats, LOG, MgitError
from mgit.model import Checkout, find_target, GroomPlan, Report, TuneCall, TunePlan

if TYPE_CHECKING:
    from rich.console import Console

    from mgit.model import Workspace


def command_name_from_class(cls: type) -> str:
    name = cls.__name__.removesuffix("Command")
    return re.sub(r"(?<!^)(?=[A-Z])", "-", name).lower()


class CliCommand(ABC):
    """API for all CLI commands."""

    short_name: str | None = None
    verbosity = 0  # How many `-v`: set by `main()`
    hints: tuple[Text, ...] = ()  # Shown with `-v`, on stderr before the git summary

    @classmethod
    def command_name(cls) -> str:
        return command_name_from_class(cls)

    @classmethod
    def summary(cls) -> str:
        """Every command class must have a summary (intentional crash otherwise)"""
        assert cls.__doc__  # noqa: S101, internal error
        return cls.__doc__.splitlines()[0]

    # Hooks take their argument positionally (`/`): named `_parser` here (unused), `parser` in overrides
    @classmethod  # noqa: B027 - optional hook
    def add_arguments(cls, _parser: argparse.ArgumentParser, /):
        """Add command-specific arguments."""

    @classmethod
    @abstractmethod
    def from_namespace(cls, _namespace: argparse.Namespace, /) -> CliCommand:
        """Create a command from parsed CLI arguments."""

    @abstractmethod
    def run(self, console: Console) -> bool:
        """Run the command, telling whether everything went well (the exit code is non-zero otherwise)"""


class FolderTargetCommand(CliCommand, ABC):
    """A command applying to one checkout, or to every checkout of a workspace"""

    single_only = False  # Refuse workspaces
    workers = 8  # Checkouts handled at once in a workspace

    def __init__(self, folder: Path | None):
        self.folder = folder

    @classmethod
    def add_arguments(cls, parser: argparse.ArgumentParser):
        parser.add_argument("folder", nargs="?", type=Path)

    @classmethod
    def from_namespace(cls, namespace: argparse.Namespace) -> FolderTargetCommand:
        return cls(folder=namespace.folder)

    def run(self, console: Console) -> bool:
        target = find_target(self.folder)
        if isinstance(target, Checkout):
            return self.run_single(console, target)

        if self.single_only:
            raise MgitError(f"{self.command_name()} only supports one git checkout")

        if self.verbosity == 1:
            LOG.setLevel(logging.INFO)  # A line per git command run would drown a workspace: `-vv` for those, the summary tells

        return self.run_multi(console, target)

    def act(self, checkout: Checkout, report: Report):
        """What the command does to `checkout` before its status is shown (nothing, by default)"""

    def run_single(self, console: Console, checkout: Checkout) -> bool:
        report = Report()
        self.act(checkout, report)
        console.print(render.checkout_status(checkout.snapshot, report))
        self.add_tune_hints([checkout])
        return not report.problems

    def add_tune_hints(self, checkouts: list[Checkout]):
        """`-v`: why `⎈` shows, their snapshot already read"""
        if self.verbosity:
            tunings = ((checkout.name, checkout.snapshot.tuning) for checkout in checkouts)
            self.hints = tuple(render.tune_hint(name, tuning) for name, tuning in tunings if tuning.steps)

    def run_multi(self, console: Console, workspace: Workspace) -> bool:
        def row(checkout: Checkout) -> tuple[list[Text], bool]:
            # Runs in a worker thread: acting, and reading the snapshot to build the row's cells (docs/speed.md)
            report = Report()
            self.act(checkout, report)
            return render.StatusLine(checkout.snapshot, report).cells, not report.problems

        ok = True
        shown = []  # Checkouts whose row could be built
        progress = render.WorkspaceProgress(console, [checkout.name for checkout in workspace.checkouts])
        live = console.is_interactive and not LOG.isEnabledFor(logging.DEBUG)  # `-v` lines would garble it
        with progress.shown(live):
            for index, result in workspace.completed(row, self.workers):
                if isinstance(result, MgitError):
                    progress.cells[index] = render.error_cells(result)
                    ok = False

                else:
                    progress.cells[index] = result[0]
                    ok = ok and result[1]
                    shown.append(workspace.checkouts[index])

        console.print(progress.table())
        self.add_tune_hints(sorted(shown, key=lambda checkout: checkout.name))
        return ok


COMMANDS: list[type[CliCommand]] = []
COMMAND_BY_TOKEN: dict[str, type[CliCommand]] = {}


def register_cli_command(name: str | None, command: type[CliCommand]):
    assert name  # noqa: S101, this would be an internal error, detected at test time
    assert name not in COMMAND_BY_TOKEN  # noqa: S101
    COMMAND_BY_TOKEN[name] = command


def cli_command[C: CliCommand](command: type[C]) -> type[C]:
    COMMANDS.append(command)
    register_cli_command(command.command_name(), command)
    if command.short_name:
        register_cli_command(command.short_name, command)
    return command


@cli_command
class StatusCommand(FolderTargetCommand):
    """Show repo or workspace status."""

    short_name = "s"


@cli_command
class FetchCommand(FolderTargetCommand):
    """Fetch remotes, then show status."""

    short_name = "f"
    workers = 16  # Fetches are mostly network wait (docs/speed.md)

    def act(self, checkout: Checkout, report: Report):
        report.failed("fetch failed", checkout.fetch())


@cli_command
class PullCommand(FolderTargetCommand):
    """Pull (fast-forward only) when nothing local can be affected, then show status."""

    short_name = "p"
    workers = 16

    def act(self, checkout: Checkout, report: Report):
        checkout.safe_pull(report)


@cli_command
class MainCommand(FolderTargetCommand):
    """Checkout the default branch."""

    short_name = "m"
    single_only = True

    def act(self, checkout: Checkout, report: Report):
        refs = checkout.snapshot.refs
        default = refs.default_branch
        if refs.head.branch == default:
            report.note("already on default branch")

        elif not report.failed(f"can't check out {default}", checkout.checkout(default)):
            report.note(f"checked out {default}")


@cli_command
class BranchesCommand(FolderTargetCommand):
    """Show local branches and their cleanup state."""

    short_name = "b"

    def __init__(self, folder: Path | None, with_legend=False):
        super().__init__(folder)
        self.with_legend = with_legend

    @classmethod
    def add_arguments(cls, parser: argparse.ArgumentParser):
        parser.add_argument("-l", "--legend", action="store_true", help="Show symbol legend below the branch list.")
        super().add_arguments(parser)

    @classmethod
    def from_namespace(cls, namespace: argparse.Namespace) -> FolderTargetCommand:
        return cls(folder=namespace.folder, with_legend=namespace.legend)

    def print_legend(self, console: Console):
        if self.with_legend:
            console.print()
            console.print(render.Style.legend())

    def run_single(self, console: Console, checkout: Checkout) -> bool:
        console.print(render.branch_table(checkout.snapshot))
        self.print_legend(console)
        return True

    def run_multi(self, console: Console, workspace: Workspace) -> bool:
        ok = True
        tables = workspace.run(lambda checkout: render.branch_table(checkout.snapshot, indent="  "))
        for checkout, table in zip(workspace.checkouts, tables, strict=True):
            console.print(Text(f"{checkout.name}:", style=render.Style.heading))
            if isinstance(table, MgitError):
                console.print(Text(f"  {table.message.splitlines()[0]}", style=render.Style.problem))
                ok = False

            else:
                console.print(table)

        self.print_legend(console)
        return ok


@cli_command
class LegendCommand(CliCommand):
    """Explain status and branch symbols."""

    short_name = "l"

    @classmethod
    def from_namespace(cls, _namespace: argparse.Namespace) -> LegendCommand:
        return cls()

    def run(self, console: Console) -> bool:
        console.print(render.Style.legend())
        return True


@cli_command
class GroomCommand(FolderTargetCommand):
    """Fetch, then delete every merged branch, local and remote."""

    short_name = "g"
    workers = 8  # Deletes remote branches with `git push`: over ssh, sshd drops connections past 10 being set up at once

    def act(self, checkout: Checkout, report: Report):
        GroomPlan(checkout).run(report)


@cli_command
class TuneCommand(FolderTargetCommand):
    """Make git faster where it would gain (`⎈`), changing nothing of what it does."""

    # No `short_name`: rare, typed in full. Shows the git commands run and what came of each, rather than the status

    def run_single(self, console: Console, checkout: Checkout) -> bool:
        plan = TunePlan(checkout)
        calls: list[TuneCall] = []
        for call in plan.calls():  # Each command shown before it runs: the untracked cache probe takes ~6 s
            console.print(render.tune_command(call))
            call.run()
            calls.append(call)
            for line in render.tune_outcome(call, plan.tuning):
                console.print(line)

        if not calls:
            console.print(render.nothing_to_tune())

        return not any(call.failed for call in calls)

    def run_multi(self, console: Console, workspace: Workspace) -> bool:
        def tune(checkout: Checkout) -> tuple[TunePlan, list[TuneCall]]:
            plan = TunePlan(checkout)
            return plan, plan.run()

        ok = True
        untouched = 0  # Checkouts with nothing to tune: counted, not listed
        for checkout, result in zip(workspace.checkouts, workspace.run(tune), strict=True):  # In name order, as each is done
            if isinstance(result, MgitError):
                console.print(Text(f"{checkout.name}: ", style=render.Style.heading).append(result.message, style=render.Style.problem))
                ok = False

            elif result[1]:
                plan, calls = result
                console.print(render.tune_report(checkout.name, plan.tuning, calls))
                ok = ok and not any(call.failed for call in calls)

            else:
                untouched += 1

        if untouched:
            console.print(render.nothing_to_tune(untouched))

        return ok


class CommandHelpFormatter(argparse.HelpFormatter):
    """Show subcommands as a compact command list."""

    def _format_action(self, action: argparse.Action) -> str:
        if isinstance(action, argparse._SubParsersAction):
            return "".join(self._format_action(choice_action) for choice_action in action._get_subactions())

        return super()._format_action(action)


def add_global_arguments(parser: argparse.ArgumentParser, with_defaults: bool):
    """Options accepted before the command, and after it: there without defaults, not to override those given before it"""
    verbose, color = (0, "auto") if with_defaults else (argparse.SUPPRESS, argparse.SUPPRESS)
    parser.add_argument(
        "-v", "--verbose", action="count", default=verbose, help="Summarize the git commands run, list each for one checkout (-vv: always)."
    )
    parser.add_argument("--color", choices=("auto", "always", "never"), default=color, help="Control ANSI color output.")
    parser.add_argument(
        "--no-color", action="store_const", const="never", dest="color", default=argparse.SUPPRESS, help="Same as `--color never`."
    )


def add_command_parser(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    command: type[CliCommand],
    global_options: argparse.ArgumentParser,
):
    aliases = [command.short_name] if command.short_name else []
    parser = subparsers.add_parser(
        command.command_name(),
        aliases=aliases,
        description=command.summary(),
        formatter_class=CommandHelpFormatter,
        help=command.summary(),
        parents=[global_options],
        prog=f"mgit {command.command_name()}",
    )
    parser._action_groups[0].title = "Arguments"
    command.add_arguments(parser)
    parser.set_defaults(command_type=command)


def split_global_args(args: list[str]) -> tuple[list[str], list[str]]:
    global_args = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in {"--help", "-v", "-vv", "--verbose", "--version", "--no-color"}:
            global_args.append(arg)
            i += 1
            continue

        if arg == "--color":
            global_args.append(arg)
            i += 1
            if i < len(args):
                global_args.append(args[i])
                i += 1
            continue

        if arg.startswith("--color="):
            global_args.append(arg)
            i += 1
            continue

        if arg.startswith("-"):
            global_args.append(arg)
            i += 1

        break

    return global_args, args[i:]


def normalized_cli_args(args: list[str]) -> list[str]:
    global_args, command_args = split_global_args(args)
    if global_args and global_args[-1] == "--color":
        return global_args

    if command_args:
        command = COMMAND_BY_TOKEN.get(command_args[0])
        if command:
            command_args[0] = command.command_name()

        else:
            command_args.insert(0, StatusCommand.command_name())

    else:
        command_args.append(StatusCommand.command_name())

    return global_args + command_args


def setup_logging(verbose: bool):
    """`-v` shows each git command run (docs/running-git.md), on stderr: plain lines, never wrapped, easy to grep
    A workspace shows them only with `-vv` (`FolderTargetCommand.run()`)
    """
    for handler in list(LOG.handlers):
        LOG.removeHandler(handler)

    if verbose:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        LOG.addHandler(handler)

    LOG.propagate = not verbose  # Shown once, by the handler above
    LOG.setLevel(logging.DEBUG if verbose else logging.WARNING)


def main():
    parser = argparse.ArgumentParser(
        prog="mgit",
        usage="mgit [GLOBAL_OPTIONS] [COMMAND] [ARGS...]",
        description="Inspect and update git checkouts.",
        formatter_class=CommandHelpFormatter,
    )
    add_global_arguments(parser, with_defaults=True)
    parser.add_argument("--version", action="version", version=f"mgit {version('mgit')}")
    global_options = argparse.ArgumentParser(add_help=False)
    add_global_arguments(global_options, with_defaults=False)
    subparsers = parser.add_subparsers(dest="command", title="Commands", metavar="COMMAND")
    subparsers.required = True
    for command in COMMANDS:
        add_command_parser(subparsers, command, global_options)

    namespace = parser.parse_args(normalized_cli_args(sys.argv[1:]))
    command = namespace.command_type.from_namespace(namespace)
    color = None if namespace.color == "auto" else namespace.color == "always"
    setup_logging(namespace.verbose > 0)
    command.verbosity = namespace.verbose
    stats = Git.stats = GitStats() if namespace.verbose else None
    try:
        if not command.run(render.console(color)):
            sys.exit(1)

    except MgitError as e:
        render.console(color, stderr=True).print(Text(e.message, style=render.Style.problem))
        sys.exit(e.exit_code)

    finally:
        Git.stats = None
        if stats and stats.calls:  # Last on stderr, after any error
            stderr = render.console(color, stderr=True)
            for hint in command.hints:
                stderr.print(hint)

            stderr.print(render.git_summary(stats))
