from __future__ import annotations

import argparse
import inspect
import json
import logging
import os
import re
import sys
import time
from abc import ABC, abstractmethod
from contextlib import contextmanager
from dataclasses import dataclass
from importlib.metadata import version
from importlib.resources import files
from pathlib import Path
from typing import NoReturn, TYPE_CHECKING

from rich.text import Text

from mgit import render
from mgit.clone import CheckoutsFolder, CloneList, Cloner, CloneTarget
from mgit.config import ConfigFiles, MgitConfig
from mgit.git import CulpritError, Git, GitStats, is_checkout, LOG, MgitError, required, short_path
from mgit.health import ProjectHealth
from mgit.ignored import Ignored
from mgit.model import (
    Checkout,
    find_target,
    GroomPreview,
    GroomRun,
    Overview,
    plural,
    Report,
    Tally,
    target_folder,
    TuneCall,
    TunePlan,
    Workspace,
)
from mgit.people import Bots, Contributors, iso_date, Periods, Since
from mgit.repo_arg import BaseName, clipped, Link, LocalPath, RepoArg, ShortName

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable
    from contextlib import AbstractContextManager

    from rich.console import Console, RenderableType

    from mgit.config import CloneRule
    from mgit.git import JsonObject
    from mgit.ignored import Hint


def command_name_from_class(cls: type) -> str:
    name = cls.__name__.removesuffix("Command")
    return re.sub(r"(?<!^)(?=[A-Z])", "-", name).lower()


def user_path(value: str) -> Path:
    """`value` from the command line, `~` expanded on the string: `./~jzhan` stays a folder (pathlib would drop `./`)"""
    if not value:  # `mgit groom "$dir"` without a `$dir`: for pathlib, that's the current folder
        raise argparse.ArgumentTypeError("it's empty")

    return Path(os.path.expanduser(value))


FOLDER_KINDS = {  # What the folder given to a command can be, as its help names it
    "CHECKOUT": "A checkout",
    "WORKSPACE": "A folder of checkouts",
    "FOLDER": "A checkout, or a folder of them",
}


def add_folder_argument(parser: argparse.ArgumentParser, kind: str = "FOLDER", or_all: bool = False):
    """The optional folder most commands take, `or_all`: `--all` can be given instead"""
    target = parser.add_mutually_exclusive_group() if or_all else parser
    target.add_argument("folder", nargs="?", type=user_path, metavar=kind, help=f"{FOLDER_KINDS[kind]} (default: the current one)")
    if or_all:
        target.add_argument("--all", action="store_true", dest="all_folders", help="Every folder the clone rules place checkouts in.")


def current_checkout() -> Checkout:
    """The one we're in, for a command given no `REPO`"""
    if checkout := Checkout.containing(Path.cwd()):
        return checkout

    raise MgitError("Not in a checkout: give a link, a short name, or a checkout's folder")


class CliCommand(ABC):
    """API for all CLI commands."""

    short_name: str | None = None
    verbosity = 0  # How many `-v`: set by `main()`
    color: bool | None = None  # As `render.console()` takes it, for a command that needs one on stderr: set by `main()`
    hints: tuple[Text, ...] = ()  # Shown with `-v`, on stderr before the git summary

    @classmethod
    def command_name(cls) -> str:
        return command_name_from_class(cls)

    @classmethod
    def summary(cls) -> str:
        """Every command class must have a summary (stops otherwise, on every run: the parser asks them all)"""
        return cls.description().splitlines()[0]

    @classmethod
    def description(cls) -> str:
        """What its own `--help` says: the summary, then what the docstring adds to it"""
        return inspect.cleandoc(required(cls.__doc__, f"{cls.__name__} has no docstring"))

    # Hooks take their argument positionally (`/`): an override not using it names it `_parser`
    @classmethod
    @abstractmethod
    def add_arguments(cls, parser: argparse.ArgumentParser, /):
        """Add command-specific arguments (a group's subcommands get theirs: the group's own is never called)."""

    @classmethod
    @abstractmethod
    def from_namespace(cls, _namespace: argparse.Namespace, /) -> CliCommand:
        """Create a command from parsed CLI arguments."""

    @abstractmethod
    def run(self, console: Console, /) -> bool:
        """Run the command, telling whether everything went well (the exit code is non-zero otherwise)"""


class FolderTargetCommand(CliCommand, ABC):
    """A command applying to one checkout, or to every checkout of a workspace"""

    single_only = False  # Refuse workspaces
    workers = 8  # Checkouts handled at once in a workspace
    doing: str | None = None  # What `act()` is doing, for a spinner on one checkout (`fetching`): worth it when it can be slow

    def __init__(self, folder: Path | None):
        self.folder = folder

    @classmethod
    def add_arguments(cls, parser: argparse.ArgumentParser):
        add_folder_argument(parser, "CHECKOUT" if cls.single_only else "FOLDER")

    @classmethod
    def from_namespace(cls, namespace: argparse.Namespace) -> FolderTargetCommand:
        return cls(folder=namespace.folder)

    def run(self, console: Console) -> bool:
        target = find_target(self.folder)
        if isinstance(target, Checkout):
            return self.run_single(console, target)

        if self.single_only:
            raise MgitError(f"{self.command_name()} only supports one git checkout")

        return self.run_multi(console, target)

    def needs_act(self, _checkout: Checkout, /) -> bool:
        """Whether there's anything for `act()` to do"""
        return True

    def act(self, checkout: Checkout, report: Report):
        """What the command does to `checkout` before its status is shown (nothing, by default)"""

    def run_single(self, console: Console, checkout: Checkout) -> bool:
        report = Report()
        if self.needs_act(checkout):
            with render.spinner(console, f"{self.doing} {short_path(checkout.path)}", bool(self.doing) and live_view(console)):
                self.act(checkout, report)

        console.print(self.shown(checkout, report))
        self.add_tune_hints([checkout])
        return not report.problems

    def shown(self, checkout: Checkout, report: Report) -> RenderableType:
        """What's shown of the one `checkout`, once acted on"""
        return render.checkout_status(checkout.snapshot, report)

    def add_tune_hints(self, checkouts: list[Checkout]):
        """`-v`: why `⎈` shows, their snapshot already read"""
        if self.verbosity:
            tunings = ((checkout.name, checkout.snapshot.tuning) for checkout in checkouts)
            self.hints = tuple(render.tune_hint(name, tuning) for name, tuning in tunings if tuning.steps)

    def run_multi(self, console: Console, workspace: Workspace) -> bool:
        def row(checkout: Checkout) -> tuple[list[Text], bool]:
            # Runs in a worker thread: acting, and reading the snapshot to build the row's cells (docs/speed.md)
            report = Report()
            if self.needs_act(checkout):
                self.act(checkout, report)

            return render.StatusLine(checkout.snapshot, report).cells, not report.problems

        ok = True
        shown = []  # Checkouts whose row could be built
        progress = render.WorkspaceProgress(console, [checkout.name for checkout in workspace.checkouts])
        with progress.shown(live_view(console)):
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


class RepoReportCommand(CliCommand, ABC):
    """A report about a repo, read from its checkout: one must be there, nothing is cloned for it"""

    def __init__(self, repo: str | None):
        self.repo = repo

    @classmethod
    def add_arguments(cls, parser: argparse.ArgumentParser):
        what = "A link (web page, clone URL...), a short name (`psf/requests`), or a path (`./requests`, default: this checkout)."
        parser.add_argument("repo", nargs="?", metavar="REPO", help=f"{what} It must be cloned already.")

    def run(self, console: Console) -> bool:
        arg = None if self.repo is None else RepoArg.parse(self.repo)
        if arg is None or isinstance(arg, LocalPath):  # No rule needed to find it
            config = MgitConfig.load_if_any()

        else:
            config = MgitConfig.load(link=arg if isinstance(arg, Link) else None)

        checkout = Checkout(Cloner(config).checkout_of(arg)) if arg else current_checkout()
        return self.report_on(console, checkout, config)

    @abstractmethod
    def report_on(self, console: Console, checkout: Checkout, config: MgitConfig) -> bool:
        """Show the report, telling whether everything went well"""


def live_view(console: Console) -> bool:
    """Whether to show progress drawn in place: on a real terminal, and not with `-vv` (its lines would garble it)"""
    return console.is_interactive and not LOG.isEnabledFor(logging.DEBUG)


def clone_spinner(console: Console, target: CloneTarget) -> AbstractContextManager[object]:
    return render.spinner(console, f"cloning {target.url} into {short_path(target.folder)}", live_view(console))


class CommandGroup(CliCommand, ABC):
    """A command made of subcommands, `mgit <group> <subcommand> ...`: parsing yields the subcommand, never the group"""

    subcommands: tuple[type[CliCommand], ...] = ()  # `from_namespace()` and `run()` stay abstract: never instantiated


class StatusCommand(FolderTargetCommand):
    """Show repo or workspace status."""

    short_name = "s"

    def __init__(self, folder: Path | None, short=False):
        super().__init__(folder)
        self.short = short

    @classmethod
    def add_arguments(cls, parser: argparse.ArgumentParser):
        super().add_arguments(parser)
        parser.add_argument("-s", "--short", action="store_true", help="One line for a checkout too, as in a workspace: no files listed.")

    @classmethod
    def from_namespace(cls, namespace: argparse.Namespace) -> StatusCommand:
        return cls(namespace.folder, namespace.short)

    def shown(self, checkout: Checkout, report: Report) -> RenderableType:
        return render.StatusLine(checkout.snapshot, report).line() if self.short else super().shown(checkout, report)


class FetchCommand(StatusCommand):
    """Fetch remotes, then show status."""

    short_name = "f"
    workers = 16  # Fetches are mostly network wait (docs/speed.md)
    doing = "fetching"

    def __init__(self, folder: Path | None, short=False, if_old=False):
        super().__init__(folder, short)
        self.if_old = if_old

    @classmethod
    def add_arguments(cls, parser: argparse.ArgumentParser):
        super().add_arguments(parser)
        parser.add_argument("--if-old", action="store_true", help="Don't fetch again what was fetched, or cloned, in the last 12 hours.")

    @classmethod
    def from_namespace(cls, namespace: argparse.Namespace) -> FetchCommand:
        return cls(namespace.folder, namespace.short, namespace.if_old)

    def needs_act(self, checkout: Checkout) -> bool:
        return not (self.if_old and checkout.snapshot.is_fresh)

    def act(self, checkout: Checkout, report: Report):
        report.failed("fetch failed", checkout.fetch())


class PullCommand(FolderTargetCommand):
    """Fast-forward with no tracked edits or local lead. Git checks untracked files for collisions."""

    short_name = "p"
    workers = 16
    doing = "pulling"

    def act(self, checkout: Checkout, report: Report):
        checkout.safe_pull(report)


class MainCommand(FolderTargetCommand):
    """Switch to the default branch, whatever its name (`main`, `master`...)."""

    short_name = "m"
    single_only = True

    def act(self, checkout: Checkout, report: Report):
        refs = checkout.snapshot.refs
        default = refs.default_branch
        if refs.head.branch == default:
            report.note("already on default branch")

        elif not report.failed(f"can't switch to {default}", checkout.checkout(default)):
            report.note(f"switched to {default}")


class BranchesCommand(FolderTargetCommand):
    """Show local branches and their cleanup state."""

    short_name = "b"

    def run_single(self, console: Console, checkout: Checkout) -> bool:
        console.print(render.branch_table(checkout.snapshot))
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

        return ok


class PendingCommand(FolderTargetCommand):
    """Show what each checkout has pending: changes, stashes, unpushed commits."""

    @staticmethod
    def lines(checkout: Checkout, indent: str) -> list[Text]:
        """Runs in a worker thread for a workspace: pending files, stashes, then unpushed commits"""
        return [*render.file_lines(checkout.snapshot, indent), *render.local_work_lines(checkout.snapshot, indent)]

    def run_single(self, console: Console, checkout: Checkout) -> bool:
        lines = self.lines(checkout, " ") or [Text("nothing pending", style=render.Style.note)]
        console.print(*lines, sep="\n")
        return True

    def run_multi(self, console: Console, workspace: Workspace) -> bool:
        ok = True
        listed = 0
        results = workspace.run(lambda checkout: self.lines(checkout, "  "))
        for checkout, lines in zip(workspace.checkouts, results, strict=True):
            if isinstance(lines, MgitError):
                console.print(Text(f"{checkout.name}:", style=render.Style.heading))
                console.print(Text(f"  {lines.message.splitlines()[0]}", style=render.Style.problem))
                ok = False

            elif lines:
                listed += 1
                console.print(Text(f"{checkout.name}:", style=render.Style.heading))
                console.print(*lines, sep="\n")

        if not listed and ok:
            console.print(Text(f"nothing pending in {len(workspace.checkouts)} checkouts", style=render.Style.note))

        return ok


class LegendCommand(CliCommand):
    """Explain status and branch symbols."""

    short_name = "l"

    @classmethod
    def add_arguments(cls, _parser: argparse.ArgumentParser, /):
        """No arguments."""

    @classmethod
    def from_namespace(cls, _namespace: argparse.Namespace) -> LegendCommand:
        return cls()

    def run(self, console: Console) -> bool:
        console.print(render.Style.legend())
        return True


class GroomCommand(FolderTargetCommand):
    """Fetch, then delete eligible local branches and their upstreams on origin. Doesn't ask first."""

    short_name = "g"
    doing = "grooming"
    workers = 8  # Deletes remote branches with `git push`: over ssh, sshd drops connections past 10 being set up at once

    def __init__(self, folder: Path | None, dry_run: bool):
        super().__init__(folder)
        self.dry_run = dry_run
        if dry_run:
            self.doing = FetchCommand.doing

    @classmethod
    def add_arguments(cls, parser: argparse.ArgumentParser):
        super().add_arguments(parser)
        parser.add_argument("-n", "--dry-run", action="store_true", help="Only fetch, then show what would be deleted.")

    @classmethod
    def from_namespace(cls, namespace: argparse.Namespace) -> GroomCommand:
        return cls(namespace.folder, namespace.dry_run)

    def act(self, checkout: Checkout, report: Report):
        plan = GroomPreview(checkout) if self.dry_run else GroomRun(checkout)
        plan.run(report)


class InfoCommand(CliCommand):
    """Show where a repo is, or would be, cloned."""

    short_name = "i"

    def __init__(self, repo: str | None):
        self.repo = repo

    @classmethod
    def add_arguments(cls, parser: argparse.ArgumentParser):
        what = "A link (web page, clone URL...), a short name (`psf/requests`), a path (`./requests`, default: this checkout), or a word"
        what = f"{what} to search your checkouts for (`reque`), or the folders they're in (`psf`)."
        parser.add_argument("repo", nargs="?", metavar="REPO|WORD", help=what)

    @classmethod
    def from_namespace(cls, namespace: argparse.Namespace) -> InfoCommand:
        return cls(namespace.repo)

    def run(self, console: Console) -> bool:
        arg = None if self.repo is None else RepoArg.parse(self.repo)
        cloner = Cloner(MgitConfig.load(link=arg if isinstance(arg, Link) else None))
        if arg is None:
            path = current_checkout().path

        else:
            found = cloner.search(arg)
            if isinstance(found, CheckoutsFolder):
                console.print(render.checkouts_folder(found))
                return True

            if isinstance(found, CloneTarget):  # A link, or a short name finding nothing local
                console.print(render.clone_details(found, config=cloner.config))
                return not found.problem

            path = found  # A path, or a short name finding a checkout: judged as its folder

        entry = cloner.audit(path).scan().entries[0]  # A checkout: as `mgit upkeep audit-clones` sees it
        if not entry.placement:
            console.print(render.unplaced_details(entry))
            return False

        console.print(render.clone_details(cloner.target(entry.placement), entry, config=cloner.config))
        return entry.verdict.severity == "ok"


def workers_option(value: str) -> int:
    """`--workers`: how many at once"""
    if value.isdecimal() and int(value):
        return int(value)

    raise argparse.ArgumentTypeError(f"'{value}' isn't a count, 1 or more")


class CloneCommand(CliCommand):
    """Clone by link or repo name into the configured folder, unless already there.

    With `-`, clones all the repos that links piped in point to, once every one of them is clear.
    """

    short_name = "c"
    default_workers = 8  # Repos of a list cloned at once (docs/speed.md)

    def __init__(self, link: str, dry_run: bool, pull=False, workers: int | None = None):
        self.link = link
        self.dry_run = dry_run
        self.pull = pull
        self.workers = workers or self.default_workers

    @classmethod
    def add_arguments(cls, parser: argparse.ArgumentParser):
        what = "A link (web page, clone URL, code search result...), a short name (`psf/requests`), or `-`: links from stdin, one per line"
        parser.add_argument("link", metavar="LINK|NAME", help=what)
        what = "Show the clone commands without cloning or probing remotes. Configured commands can run."
        parser.add_argument("-n", "--dry-run", action="store_true", help=what)
        parser.add_argument("--pull", action="store_true", help="If the repo is already there, update it as `mgit pull` does.")
        what = f"With `-`: how many repos to clone at once (default: {cls.default_workers})."
        parser.add_argument("--workers", type=workers_option, metavar="N", help=what)

    @classmethod
    def from_namespace(cls, namespace: argparse.Namespace) -> CloneCommand:
        if namespace.workers and namespace.link != "-":
            raise MgitError("--workers goes with `-`: one repo is cloned otherwise", exit_code=2)

        if namespace.pull and namespace.link == "-":
            raise MgitError("--pull is for one repo: after cloning a list, run `mgit pull <folder>`", exit_code=2)

        return cls(namespace.link, namespace.dry_run, namespace.pull, namespace.workers)

    def run_list(self, console: Console) -> bool:
        """`-`: links from stdin, all checked, then cloned. Interrupted, what got cloned is still shown"""
        if sys.stdin is None or sys.stdin.isatty():
            raise MgitError("`mgit clone -` reads links from stdin, one per line: pipe them in")

        links = CloneList(Cloner(MgitConfig.load()), sys.stdin.buffer.read().decode(errors="replace"))
        if not links.links:
            raise MgitError("No links on stdin")

        with render.spinner(console, f"checking {plural(len(links.links), 'link')}", live_view(console)):
            links.check()

        try:
            if not self.dry_run:
                with render.CloneListProgress(console, links).shown(live_view(console)):
                    links.clone(self.workers)

        finally:
            console.print(render.clone_list(links, self.dry_run))

        return not links.failed

    def run(self, console: Console) -> bool:
        if self.link == "-":
            return self.run_list(console)

        arg = RepoArg.parse(self.link)
        if not isinstance(arg, (Link, BaseName, ShortName)):
            raise arg.invalid("clone takes a link or repo name. For an existing folder use `mgit pull` or `mgit info`")

        cloner = Cloner(MgitConfig.load(link=arg if isinstance(arg, Link) else None))
        target = cloner.clone_target(arg, offline=self.dry_run)

        if target.problem or target.cloned:
            console.print(render.clone_outcome(target))
            return not target.problem and self.update(console, target.folder)

        if self.dry_run:
            console.print(render.clone_outcome(target, dry_run=True))
            return True

        with clone_spinner(console, target):
            run = target.clone()

        console.print(render.clone_outcome(target, run))
        return run.ok

    def update(self, console: Console, folder: Path) -> bool:
        """What `--pull` adds for a checkout that was already there: all that `mgit pull` does, shows, and refuses"""
        if self.pull and self.dry_run:
            console.print(render.git_command(["pull", "--ff-only"], "unless something local is in the way"))

        elif self.pull:
            return PullCommand(folder).run_single(console, Checkout(folder))

        return True


class FindOrCloneCommand(CliCommand):
    """For a shell function that goes to a repo: print its folder, cloned first if it's not there.

    Only the folder is on stdout, for the function to `cd` into. See `ccd` in https://zsimic.github.io/mgit/clone/
    """

    def __init__(self, repo: str):
        self.repo = repo

    @classmethod
    def add_arguments(cls, parser: argparse.ArgumentParser):
        what = "A link (web page, clone URL...), a short name (`psf/requests`), a path (`./requests`), or a word to search your"
        parser.add_argument("repo", metavar="REPO|WORD", help=f"{what} checkouts for (`reque`), or the folders they're in (`psf`).")

    @classmethod
    def from_namespace(cls, namespace: argparse.Namespace) -> FindOrCloneCommand:
        return cls(namespace.repo)

    def run(self, _console: Console) -> bool:
        arg = RepoArg.parse(self.repo)
        cloner = Cloner(MgitConfig.load(link=arg if isinstance(arg, Link) else None))
        found = cloner.search(arg)
        if isinstance(found, CheckoutsFolder):
            found = found.only_checkout or found

        folder = found.folder if isinstance(found, CheckoutsFolder) else self.checkout_folder(cloner, found)
        print(folder.absolute())  # Alone on stdout, and plain: no wrapping, no `~`, no color
        return True

    def checkout_folder(self, cloner: Cloner, found: Path | CloneTarget) -> Path:
        """The folder to go to for what was `found`, cloned if need be: telling so on stderr, stdout is for the shell function"""
        stderr = render.console(self.color, stderr=True)
        target = cloner.destination(found)
        if isinstance(target, Path):
            stderr.print(render.found_or_cloned(cloner.config.remote_url(target)))
            return target

        target.check()
        was_there = target.cloned
        if not was_there:
            with clone_spinner(stderr, target):
                target.clone_or_fail()

        stderr.print(render.found_or_cloned(target.url, was_there))
        return target.folder


class OverviewCommand(CliCommand):
    """Show where work is pending, per folder: a recap of many checkouts."""

    workers = 8  # Checkouts read at once

    def __init__(self, folder: Path | None, all_folders: bool):
        self.folder = folder
        self.all_folders = all_folders

    @classmethod
    def add_arguments(cls, parser: argparse.ArgumentParser):
        add_folder_argument(parser, "WORKSPACE", or_all=True)

    @classmethod
    def from_namespace(cls, namespace: argparse.Namespace) -> OverviewCommand:
        return cls(namespace.folder, namespace.all_folders)

    def folders(self) -> list[tuple[Path, list[CloneRule]]]:
        """The folders to recap, each with the rules placing checkouts in it"""
        if self.all_folders:
            config = MgitConfig.load()
            return [(root, config.covering(root)) for root in config.roots()]

        folder = target_folder(self.folder)
        if is_checkout(folder):
            raise CulpritError("", folder, " is a checkout: `mgit overview` recaps a folder of them, or all of yours with `--all`")

        try:
            return [(folder, MgitConfig.load_if_any().covering(folder))]

        except MgitError:
            return [(folder, [])]  # `Workspace.scan()` warns about the config

    def run(self, console: Console) -> bool:
        ok = True
        for index, (folder, rules) in enumerate(self.folders()):
            if index:
                console.print()

            if not folder.is_dir():
                console.print(Text(short_path(folder), style=render.Style.heading).append("  not there yet", style=render.Style.note))
                continue

            workspace = Workspace.scan(folder, allow_empty=self.all_folders)
            found = Overview(workspace)
            progress = render.OverviewProgress(console, folder, len(workspace.checkouts))
            with progress.shown(live_view(console)):
                for checkout_index, result in workspace.completed(Tally.read, self.workers):
                    found.add(workspace.checkouts[checkout_index], result)
                    progress.done += 1

            console.print(render.overview(found, rules))
            ok = ok and not found.problems

        return ok


def since_option(value: str) -> Since:
    """`--since` from the command line: a full error, rather than argparse's `invalid ... value`"""
    try:
        return Since.parse(value)

    except ValueError:
        raise argparse.ArgumentTypeError(f"'{value}' isn't a duration (90d, 26w, 1y), a past date (2026-01-31), or `start`") from None


def top_option(value: str) -> int | None:
    """`--top` from the command line, None for `all`"""
    if value == "all":
        return None

    if value.isdecimal() and int(value):
        return int(value)

    raise argparse.ArgumentTypeError(f"'{value}' isn't a count, 1 or more, or `all`")


class ReportCommand(CommandGroup, ABC):
    """Report on a checkout: who wrote it, how healthy the project is, what git ignores."""

    short_name = "r"

    class ContributorsCommand(RepoReportCommand):
        """Show who wrote the commits on the default branch."""

        short_name = "c"

        def __init__(self, namespace: argparse.Namespace):
            super().__init__(namespace.repo)
            self.since: Since | None = namespace.since
            self.top: int | None = namespace.top  # None: all of them
            self.bots: bool = namespace.bots
            self.lines: bool = namespace.lines
            self.agents: bool = namespace.agents
            self.trend: bool = namespace.trend
            self.as_json: bool = namespace.as_json
            self.emails: bool = namespace.emails  # In the JSON

        @classmethod
        def add_arguments(cls, parser: argparse.ArgumentParser):
            super().add_arguments(parser)
            what = "A duration, up to the last fetch (90d, 26w, 1y), a date (2026-01-31), or `start` (the default)."
            parser.add_argument("--since", type=since_option, metavar="WHEN", help=what)
            what = "How many people to list, or `all` (default: 10)."
            parser.add_argument("--top", type=top_option, default=10, metavar="N|all", help=what)
            parser.add_argument("--bots", action="store_true", help="List the bots too, after the people.")
            what = "Count the lines each one added and removed too, lock files and vendored ones left out (takes a few seconds)."
            parser.add_argument("--lines", action="store_true", help=what)
            what = "Tell how many of the people's commits a coding agent signed too (`Co-authored-by`, `Assisted-by`)."
            parser.add_argument("--agents", action="store_true", help=what)
            what = "Show when each one's commits were made: 12 bars, for as many equal parts of the time looked at (`--since`)."
            parser.add_argument("--trend", action="store_true", help=what)
            what = "Print it all as JSON, whatever `--top` and `--bots`: everyone, with the names and logins they used."
            parser.add_argument("--json", action="store_true", dest="as_json", help=what)
            parser.add_argument("--emails", action="store_true", help="With `--json`: the addresses they used too, not only how many.")

        @classmethod
        def from_namespace(cls, namespace: argparse.Namespace) -> ReportCommand.ContributorsCommand:
            if namespace.emails and not namespace.as_json:
                raise MgitError("--emails goes with --json", exit_code=2)

            return cls(namespace)

        def report_on(self, console: Console, checkout: Checkout, config: MgitConfig) -> bool:
            if fork := config.forked_from(checkout.path):
                LOG.warning("reporting on a fork, %s, not on %s", *fork)

            snapshot = checkout.snapshot
            end = snapshot.as_of or time.time()
            start = self.since.start(end) or None if self.since else None
            with render.spinner(console, "counting lines", self.lines and not self.as_json and live_view(console)):
                found = Contributors.read(checkout, Bots(config.bots), start, self.lines, self.agents)

            first = start if start is not None else found.first_commit
            if self.trend and first is not None:
                found.count_trends(Periods.even(first, end))

            if self.as_json:
                repo = config.checkout_repo(checkout.path)
                about: JsonObject = {
                    "repo": str(repo) if repo else None,
                    "since": iso_date(start),
                    "as_of": iso_date(snapshot.as_of),
                    "shallow": snapshot.is_shallow,
                }
                print(json.dumps(about | found.as_json(self.emails), indent=2))  # Plain, ASCII: control characters escaped
                return True

            console.print(render.ContributorsReport(found, snapshot, start, self.top, self.bots).parts())
            return True

    class HealthCommand(RepoReportCommand):
        """Show a repo's health: people behind it, pace, license.

        Can fetch and query GitHub. Use --offline to skip both.
        """

        short_name = "h"

        def __init__(self, namespace: argparse.Namespace):
            super().__init__(namespace.repo)
            self.since: Since = namespace.since
            self.offline: bool = namespace.offline
            self.trend: bool = namespace.trend
            self.as_json: bool = namespace.as_json

        @classmethod
        def add_arguments(cls, parser: argparse.ArgumentParser):
            super().add_arguments(parser)
            what = "The time to look at: a duration (90d, 26w), a date (2026-01-31), or `start` (default: 1y)."
            parser.add_argument("--since", type=since_option, default=Since.parse("1y"), metavar="WHEN", help=what)
            what = "Skip the fetch and GitHub requests. Use local history and any answers cached in the last 12h."
            parser.add_argument("--offline", action="store_true", help=what)
            what = "Show how commits, people, bots and releases went: 12 bars, for as many equal parts of the time looked at."
            parser.add_argument("--trend", action="store_true", help=what)
            parser.add_argument("--json", action="store_true", dest="as_json", help="Print it all as JSON.")

        @classmethod
        def from_namespace(cls, namespace: argparse.Namespace) -> ReportCommand.HealthCommand:
            return cls(namespace)

        def report_on(self, console: Console, checkout: Checkout, config: MgitConfig) -> bool:
            if not self.offline and not checkout.snapshot.is_fresh:
                with render.spinner(console, f"fetching {short_path(checkout.path)}", not self.as_json and live_view(console)):
                    run = checkout.fetch()

                if not run.ok:
                    raise MgitError(f"{short_path(checkout.path)}: fetch failed, use --offline to do without\n{run.detail}")

            health = ProjectHealth(checkout, config, self.since, self.offline)
            if self.trend:
                health.count_trends()

            with render.spinner(console, "asking the forge", not self.as_json and live_view(console)) as progress:
                health.ask_forge(progress)

            if fork := config.forked_from(checkout.path):
                LOG.warning("reporting on a fork, %s, not on %s", *fork)

            if self.as_json:
                print(json.dumps(health.as_json(), indent=2))  # Plain, ASCII: control characters escaped

            else:
                console.print(render.HealthReport(health).parts())

            return not health.forge_error

    class IgnoredCommand(FolderTargetCommand):
        """Show what git ignores and why, and what looks like a mistake.

        For a workspace, shows only what looks like a mistake: ignored and shouldn't be, or the other way around.
        """

        short_name = "i"

        def __init__(self, namespace: argparse.Namespace):
            super().__init__(namespace.folder)
            self.as_json: bool = namespace.as_json

        @classmethod
        def add_arguments(cls, parser: argparse.ArgumentParser):
            super().add_arguments(parser)
            parser.add_argument("--json", action="store_true", dest="as_json", help="Print it all as JSON: every file, with its rule.")

        @classmethod
        def from_namespace(cls, namespace: argparse.Namespace) -> ReportCommand.IgnoredCommand:
            return cls(namespace)

        @staticmethod
        def print_json(found: Iterable[tuple[str, JsonObject]]):
            """What was `found` in each checkout, by name. The same for one as for a folder of them: a script needn't know which"""
            checkouts = [{"name": name} | what for name, what in found]
            print(json.dumps({"checkouts": checkouts}, indent=2))  # Plain, ASCII: control characters escaped

        def run_single(self, console: Console, checkout: Checkout) -> bool:
            ignored = Ignored(checkout)
            if self.as_json:
                self.print_json([(checkout.name, ignored.as_json())])

            else:
                console.print(render.IgnoredReport(ignored).parts())

            return True  # Hints aren't verdicts

        def run_multi(self, console: Console, workspace: Workspace) -> bool:
            def look_at(checkout: Checkout) -> tuple[list[Hint], JsonObject]:
                ignored = Ignored(checkout)  # Not kept: it has the paths of every tracked file
                return ignored.hints, ignored.as_json() if self.as_json else {}

            names = [checkout.name for checkout in workspace.checkouts]
            results: dict[int, tuple[list[Hint], JsonObject] | MgitError] = {}
            progress = render.OverviewProgress(console, workspace.path, len(names))
            with progress.shown(live_view(console) and not self.as_json):
                for index, result in workspace.completed(look_at, self.workers):
                    results[index] = result
                    progress.done += 1

            found = [(name, results[index]) for index, name in enumerate(names)]
            if self.as_json:
                self.print_json((name, {"error": r.message} if isinstance(r, MgitError) else r[1]) for name, r in found)

            else:
                console.print(render.IgnoredReport.overview([(name, r if isinstance(r, MgitError) else r[0]) for name, r in found]))

            return not any(isinstance(result, MgitError) for result in results.values())

    subcommands = (ContributorsCommand, HealthCommand, IgnoredCommand)


class UpkeepCommand(CommandGroup, ABC):
    """Look after your clones, once in a while: where they are, their `origin`, git's speed."""

    # No short names, for the group nor its subcommands: rare, typed in full

    class AuditClonesCommand(CliCommand):
        """Audit a folder of checkouts against the clone rules."""

        def __init__(self, folder: Path | None, all_folders: bool, listed: bool):
            self.folder = folder
            self.all_folders = all_folders
            self.listed = listed

        @classmethod
        def add_arguments(cls, parser: argparse.ArgumentParser):
            add_folder_argument(parser, or_all=True)
            parser.add_argument("--list", action="store_true", dest="listed", help="List each entry that isn't ok.")

        @classmethod
        def from_namespace(cls, namespace: argparse.Namespace) -> UpkeepCommand.AuditClonesCommand:
            return cls(namespace.folder, namespace.all_folders, namespace.listed)

        def run(self, console: Console) -> bool:
            ok = True
            cloner = Cloner(MgitConfig.load())
            for index, audit in enumerate(cloner.audit_all() if self.all_folders else [cloner.audit(self.folder)]):
                if index:
                    console.print()

                with render.AuditProgress(console, audit).shown(live_view(console)):
                    audit.scan()

                console.print(render.clone_audit(audit, self.listed))
                ok = ok and all(entry.verdict.severity == "ok" for entry in audit.entries)

            return ok

    class FixOriginCommand(CliCommand):
        """Set the `origin` of checkouts to their canonical URLs, after checking each answers."""

        workers = 8  # Checkouts fixed at once: each new URL is checked over the network first

        def __init__(self, folder: Path | None, dry_run: bool):
            self.folder = folder
            self.dry_run = dry_run

        @classmethod
        def add_arguments(cls, parser: argparse.ArgumentParser):
            add_folder_argument(parser)
            parser.add_argument("-n", "--dry-run", action="store_true", help="Preview URL changes. Rename checks can contact remotes.")

        @classmethod
        def from_namespace(cls, namespace: argparse.Namespace) -> UpkeepCommand.FixOriginCommand:
            return cls(namespace.folder, namespace.dry_run)

        def run(self, console: Console) -> bool:
            audit = Cloner(MgitConfig.load()).audit(self.folder)
            with render.AuditProgress(console, audit).shown(live_view(console)):
                audit.scan()

            entries = [entry for entry in audit.entries if entry.repair]
            width = min(max((len(render.audit_name(audit, entry)) for entry in entries), default=0), 40)
            failed = 0
            for entry, repair, problem in audit.repaired(self.dry_run, self.workers):
                failed += bool(problem)
                for line in render.repair_lines(repair, render.audit_name(audit, entry), width, problem, self.dry_run):
                    console.print(line)

            console.print(render.repair_summary(audit, len(entries) - failed, failed, self.dry_run))
            return not failed and not any(entry.failure for entry in audit.entries)  # Can't tell what those needed

    class SpeedUpCommand(FolderTargetCommand):
        """Make git faster where it would gain (`⎈`), changing nothing of what it does."""

        # Shows the git commands run and what came of each, rather than the status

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
            untouched = 0  # Checkouts with nothing to speed up: counted, not listed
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

    subcommands = (AuditClonesCommand, FixOriginCommand, SpeedUpCommand)


class ConfigCommand(CliCommand):
    """Show the config files."""

    def __init__(self, path_only=False):
        self.path_only = path_only

    @classmethod
    def add_arguments(cls, parser: argparse.ArgumentParser):
        what = "Only print the path of the main config file (absolute), there or not: `$EDITOR $(mgit config --path)`."
        parser.add_argument("--path", action="store_true", dest="path_only", help=what)

    @classmethod
    def from_namespace(cls, namespace: argparse.Namespace) -> ConfigCommand:
        return cls(namespace.path_only)

    def run(self, console: Console) -> bool:
        files = ConfigFiles.default()
        if self.path_only:
            print(files.main.absolute())  # Plain: no wrapping, no `~`, no color
            return True

        if texts := files.texts():
            origin = "$MGIT_CONFIG" if os.environ.get("MGIT_CONFIG") else None
            console.print(render.config_files(texts, origin))

        config = MgitConfig(files) if texts else MgitConfig.load()  # Show unused team rules even without mgit.ini
        if unused := render.unused_rules(config):
            console.print(Text(), *unused, sep="\n")

        return True


class CommandsCommand(CliCommand):
    """Recap all commands, and what each accepts."""

    def __init__(self, with_summaries=False):
        self.with_summaries = with_summaries

    @classmethod
    def add_arguments(cls, parser: argparse.ArgumentParser):
        parser.add_argument("--long", action="store_true", dest="with_summaries", help="Say what each command does too.")

    @classmethod
    def from_namespace(cls, namespace: argparse.Namespace) -> CommandsCommand:
        return cls(namespace.with_summaries)

    def run(self, console: Console) -> bool:
        recap = render.CommandRecap(main_parser(), self.with_summaries)
        for category in COMMAND_CATEGORIES:
            recap.start_section(category.name)
            for command in category.commands:
                if issubclass(command, CommandGroup):
                    for subcommand in command.subcommands:
                        self.add_to(recap, subcommand, group=command)

                else:
                    self.add_to(recap, command, command is StatusCommand)  # See `EarlyArguments`

        console.print(recap.parts())
        return True

    @staticmethod
    def add_to(recap: render.CommandRecap, command: type[CliCommand], default: bool = False, group: type[CommandGroup] | None = None):
        name = command.command_name()
        shortest = command.short_name or name
        if group:
            name = f"{group.command_name()} {name}"
            group_token = group.short_name or group.command_name()
            shortest = f"{group_token} {shortest}"

        parser = argparse.ArgumentParser(add_help=False)  # Only the command's own arguments
        command.add_arguments(parser)
        recap.add(name, shortest, parser, command.summary(), default)


class GuideCommand(CliCommand):
    """For coding agents: what to know before using mgit."""

    @classmethod
    def add_arguments(cls, _parser: argparse.ArgumentParser, /):
        """No arguments."""

    @classmethod
    def from_namespace(cls, _namespace: argparse.Namespace) -> GuideCommand:
        return cls()

    def run(self, console: Console) -> bool:
        text = files("mgit").joinpath("guide.md").read_text(encoding="utf-8")
        console.print(Text(text), end="")  # The markdown as it is, in a terminal too
        return True


@dataclass(frozen=True)
class CommandCategory:
    """Commands one uses for the same purpose, the most used first"""

    name: str
    commands: tuple[type[CliCommand], ...]


COMMAND_CATEGORIES = (  # In the order `mgit --help` and `mgit commands` show them, as guide/commands.md does
    CommandCategory(
        "Day to day",
        (StatusCommand, FetchCommand, GroomCommand, BranchesCommand, PendingCommand, PullCommand, MainCommand),
    ),
    CommandCategory("Find and organize repos", (CloneCommand, InfoCommand, OverviewCommand, FindOrCloneCommand)),
    CommandCategory("Insights", (ReportCommand,)),
    CommandCategory("Occasional upkeep", (UpkeepCommand,)),
    CommandCategory("About mgit", (ConfigCommand, LegendCommand, CommandsCommand, GuideCommand)),
)
COMMANDS = tuple(command for category in COMMAND_CATEGORIES for command in category.commands)
# Two commands with the same name or alias: argparse refuses it, on every run
COMMAND_TOKENS = {token for command in COMMANDS for token in (command.command_name(), command.short_name) if token}


class CommandHelpFormatter(argparse.HelpFormatter):
    """Show subcommands as a compact command list, in the colors of `mgit commands`, as flags mentioned in help texts"""

    def _format_action_invocation(self, action: argparse.Action) -> str:
        theme = getattr(self, "_theme", None)  # Python 3.13 has no colors, `reset` is empty when they're off
        if theme and theme.reset and isinstance(action, argparse._SubParsersAction._ChoicesPseudoAction):
            name, _, short = str(action.metavar).partition(" ")  # `status (s)`
            text = render.ansi(name, render.Style.command)
            return f"{text} {render.ansi(short, render.Style.short_command)}" if short else text

        return super()._format_action_invocation(action)

    def _expand_help(self, action: argparse.Action) -> str:
        text = super()._expand_help(action)
        theme = getattr(self, "_theme", None)
        if theme and theme.reset:  # Python 3.15 gives the same color to all that's in backticks
            flag = re.escape(theme.prog_extra) + r"(--[^\x1b]+)" + re.escape(theme.reset)
            return re.sub(flag, lambda m: render.ansi(m.group(1), render.Style.long_flag), text)

        return text

    def _format_action(self, action: argparse.Action) -> str:
        if isinstance(action, argparse._SubParsersAction):
            return "".join(self._format_action(choice_action) for choice_action in action._get_subactions())

        return super()._format_action(action)


class MainHelpFormatter(CommandHelpFormatter):
    """`mgit --help`: commands shown by category"""

    def _format_action(self, action: argparse.Action) -> str:
        if not isinstance(action, argparse._SubParsersAction):
            return super()._format_action(action)

        theme = getattr(self, "_theme", None)
        by_name = {choice.dest: choice for choice in action._get_subactions()}
        parts = []
        for category in COMMAND_CATEGORIES:
            title = f"⋯{category.name}⋯"
            title = render.ansi(title, render.Style.note) if theme and theme.reset else title
            parts.append(f"{' ' * self._current_indent}{title}\n")
            parts.extend(self._format_action(by_name[command.command_name()]) for command in category.commands)

        return "".join(parts)


def add_global_arguments(parser: argparse.ArgumentParser, with_defaults: bool):
    """Options accepted before the command, and after it: there without defaults, not to override those given before it"""
    verbose, color = (0, "auto") if with_defaults else (argparse.SUPPRESS, argparse.SUPPRESS)
    parser.add_argument(
        "-v", "--verbose", action="count", default=verbose, help="Summarize the git commands run (-vv: list each one as it runs)."
    )
    parser.add_argument("--color", choices=("auto", "always", "never"), default=color, help="Control ANSI color output.")
    parser.add_argument(
        "--no-color", action="store_const", const="never", dest="color", default=argparse.SUPPRESS, help="Same as `--color never`."
    )


def add_command_parser(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    command: type[CliCommand],
    global_options: argparse.ArgumentParser,
    prog: str = "mgit",
):
    aliases = [command.short_name] if command.short_name else []
    prog = f"{prog} {command.command_name()}"
    parser = subparsers.add_parser(
        command.command_name(),
        aliases=aliases,
        allow_abbrev=False,
        description=command.description(),
        formatter_class=CommandHelpFormatter,
        help=command.summary(),
        parents=[global_options],
        prog=prog,
    )
    if issubclass(command, CommandGroup):
        group_subparsers = parser.add_subparsers(title="Commands", metavar="COMMAND", required=True)
        for subcommand in command.subcommands:
            add_command_parser(group_subparsers, subcommand, global_options, prog)

        return

    parser._action_groups[0].title = "Arguments"
    command.add_arguments(parser)
    parser.set_defaults(command_type=command, command_parser=parser)


def setup_logging(verbose: bool, color: bool | None = None):
    """Warnings go to stderr, and with `-vv` each git command run (docs/running-git.md): one line each, easy to grep
    (`-v` only summarizes them at the end)
    """
    for handler in list(LOG.handlers):
        LOG.removeHandler(handler)

    LOG.addHandler(render.LogHandler(color))
    LOG.propagate = False  # Shown once, by the handler above
    LOG.setLevel(logging.DEBUG if verbose else logging.WARNING)


def is_cwd_gone() -> bool:
    """Was the folder we're in deleted? (a shell can still be in it)"""
    try:
        os.getcwd()
        return False

    except FileNotFoundError:
        return True


def forced_color(choice: str) -> bool | None:
    """`--color`, as `render.console()` takes it: None for `auto`"""
    return None if choice == "auto" else choice == "always"


class EarlyArguments:
    """What `args` say wherever the command is in them, before they're parsed for good (that tells what's wrong with them)"""

    def __init__(self, args: list[str]):
        self.args = args
        self.color: bool | None = None
        self.about_mgit = False  # `--help` or `--version`, of `mgit` itself when there's no `word`
        self.word: str | None = None  # The first that isn't an option, nor the value of a global one: a command, or a folder
        self.is_misplaced = False  # An option that isn't a global one comes before `word`: `mgit --json report health`
        parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False, exit_on_error=False)
        add_global_arguments(parser, with_defaults=True)
        parser.add_argument("-h", "--help", "--version", action="store_true", dest="about_mgit")
        try:
            namespace, others = parser.parse_known_args(args)

        except argparse.ArgumentError:
            self.about_mgit = True  # `mgit` itself has these options too, and will say what's wrong
            return

        self.color = forced_color(namespace.color)
        self.about_mgit = namespace.about_mgit
        self.word = next((arg for arg in others if not arg.startswith("-")), None)
        self.is_misplaced = self.word is not None and others[0] not in (self.word, "--")

    @property
    def unknown_word(self) -> str | None:
        """`word`, when it's neither a command nor a folder. With a `/`, it's meant as a folder, there or not."""
        word = self.word
        return word if word and word not in COMMAND_TOKENS and "/" not in word and not user_path(word).exists() else None

    def with_command(self) -> list[str]:
        """`args`, with the `status` that can be left out: for `mgit`, `mgit --short`, or `mgit <folder>`"""
        if self.word in COMMAND_TOKENS or (self.word is None and self.about_mgit):
            return self.args

        return [StatusCommand.command_name(), *self.args]


@contextmanager
def argparse_color(color: bool | None) -> Generator[None]:
    """`argparse` shows help and errors while parsing, in colors it decides on by itself: `PYTHON_COLORS` is how to tell it
    Only meanwhile: what mgit runs later doesn't inherit it.
    """
    before = os.environ.get("PYTHON_COLORS")
    if color is not None:
        os.environ["PYTHON_COLORS"] = "1" if color else "0"

    try:
        yield

    finally:
        if before is not None:
            os.environ["PYTHON_COLORS"] = before

        else:
            os.environ.pop("PYTHON_COLORS", None)


class ArgumentParser(argparse.ArgumentParser):
    """Its errors repeat what was given: only the start of it, a whole page can be pasted (each of its words an argument)"""

    def error(self, message: str) -> NoReturn:
        super().error(clipped(message, 200))


def main_parser() -> argparse.ArgumentParser:
    """Takes what goes before the command, `main()` adds the commands"""
    parser = ArgumentParser(
        prog="mgit",
        usage="mgit [GLOBAL_OPTIONS] [COMMAND] [ARGS...]",
        allow_abbrev=False,  # `--dry` in a script would break with the next option that starts the same
        description="Inspect and update git checkouts.",
        formatter_class=MainHelpFormatter,
    )
    add_global_arguments(parser, with_defaults=True)
    parser.add_argument("--version", action="version", version=f"mgit {version('mgit')}")
    return parser


def main():
    parser = main_parser()
    global_options = argparse.ArgumentParser(add_help=False)
    add_global_arguments(global_options, with_defaults=False)
    subparsers = parser.add_subparsers(dest="command", title="Commands", metavar="COMMAND")
    subparsers.required = True
    for command_type in COMMANDS:
        add_command_parser(subparsers, command_type, global_options)

    early = EarlyArguments(sys.argv[1:])
    with argparse_color(early.color):
        if unknown := early.unknown_word:
            parser.error(f"no such command `{clipped(unknown)}`, nor a folder with that name")

        namespace, unknown_args = parser.parse_known_args(early.with_command())
        if unknown_args:  # With the usage of the command, unless that shows the very option as a valid one
            (parser if early.is_misplaced else namespace.command_parser).error(f"unrecognized arguments: {' '.join(unknown_args)}")

    color = forced_color(namespace.color)
    setup_logging(namespace.verbose > 1, color)
    stats = Git.stats = GitStats() if namespace.verbose else None
    command = None
    try:
        command = namespace.command_type.from_namespace(namespace)
        command.verbosity = namespace.verbose
        command.color = color
        ok = command.run(render.console(color))
        sys.stdout.flush()  # Here, not at exit: what was printed can be too short to have met a closed pipe yet
        if not ok:
            sys.exit(1)

    except MgitError as e:
        render.console(color, stderr=True).print(render.problem(e))
        sys.exit(e.exit_code)

    except FileNotFoundError:  # Not checked upfront: `mgit <absolute folder>`, `mgit config`... work without a current folder
        if not is_cwd_gone():
            raise

        render.console(color, stderr=True).print(render.problem(MgitError("The current folder no longer exists, `cd` to another one")))
        sys.exit(1)

    except PermissionError as e:  # A folder or file that isn't the user's: nothing wrong in mgit
        if not e.filename:
            raise

        render.console(color, stderr=True).print(render.problem(CulpritError(f"{e.strerror}: ", Path(e.filename))))
        sys.exit(1)

    except BrokenPipeError:  # `mgit ... | less`, left before the end: nobody reads the rest, `rich` exits the same way
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())  # Or Python complains when it flushes at exit
        sys.exit(1)

    except KeyboardInterrupt:  # Ctrl-C: git was interrupted too (see `Git.run()`), no traceback
        render.console(color, stderr=True).print(Text("Interrupted", style=render.Style.problem))
        sys.exit(130)  # 128 + SIGINT, as shells report it

    finally:
        Git.stats = None
        if command and stats and stats.calls:  # Last on stderr, after any error
            stderr = render.console(color, stderr=True)
            stderr.print(render.verbose_separator())
            for hint in command.hints:
                stderr.print(hint)

            stderr.print(render.git_summary(stats))
