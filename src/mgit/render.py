"""Turns the model's answers into `rich` renderables, see docs/output.md

The model knows nothing about colors or symbols: they all live here, in `Style`.
Paths and git messages always go in `Text` objects: never formatted into markup, where `[` would be read as a tag.
"""

from __future__ import annotations

import contextlib
import logging
import re
import sys
import time
from collections import Counter
from typing import ClassVar, TYPE_CHECKING

from rich.color import ColorSystem
from rich.console import Console, Group
from rich.live import Live
from rich.padding import Padding
from rich.progress_bar import ProgressBar
from rich.segment import Segment
from rich.style import Style as RichStyle
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text

from mgit.clone import RefusedLinks, ShortNameError, Verdict
from mgit.config import NoConfigError, UnnamedFolderError
from mgit.git import CulpritError, short_path
from mgit.health import State
from mgit.ignored import HintKind, readable
from mgit.model import Change, Deleted, Freshness, one_line, plural, Pulled, Rewrite, Stage, Tally, TuneAction

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable, Collection, Generator, Iterable, Sequence
    from pathlib import Path

    from rich.console import ConsoleOptions, RenderableType, RenderResult

    from mgit.clone import AuditEntry, CheckoutsFolder, CloneList, CloneTarget, FolderAudit, ListedRepo, OriginRepair
    from mgit.config import CloneRule, MgitConfig
    from mgit.git import GitRun, GitStats, MgitError
    from mgit.health import ProjectHealth
    from mgit.ignored import Hint, Ignored, Rule
    from mgit.model import Branch, Note, Overview, Report, Snapshot, TuneCall, Tuning, Worktree
    from mgit.people import AgentUse, CommitStats, Contributor, Contributors, Lines, Trend

DAY = 24 * 60 * 60
WEEK = 7 * DAY
YEAR = 365 * DAY
RE_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")  # Every control character but tab and newline


def printable(text: str) -> str:
    """`text` without what a terminal would obey rather than show: escape sequences lose the character starting them"""
    return RE_CONTROL.sub("", text)


class SafeConsole(Console):
    """Shows any text as plain characters, wherever it came from: a commit subject, a branch or file name, an error from
    git... can hold escape sequences, which `rich` lets through (it only drops a few, like the bell). Done here, on
    whatever gets printed, so that no caller has to remember it. The colors are `rich`'s own, added after this.
    """

    def render(self, renderable: RenderableType, options: ConsoleOptions | None = None) -> Iterable[Segment]:
        for segment in super().render(renderable, options):
            if segment.control or not RE_CONTROL.search(segment.text):  # `control`: `rich` moving the cursor (live views)
                yield segment

            else:
                yield Segment(printable(segment.text), segment.style)


class Style:
    """Colors and symbols, and the legend explaining them"""

    # Branch names: their color says where the branch stands
    default = "bold green"
    local = "purple"  # Not pushed: no upstream, a local one, or gone from the remote
    pushed = "turquoise4"  # Teal
    cleanable = "dark_orange"  # Can be groomed, its symbol too
    heading = "bold"
    current = "underline"  # Current branch, in the branch list
    cleanable_symbol = "†"  # A dead branch, ready to be cleaned up
    remote_symbol = "↥"  # After a groomed branch: its upstream was on the remote, and got deleted too
    remote = "turquoise4"  # Teal, like a pushed branch
    url = "turquoise4"  # `mgit info`: a repo's clone URL, teal like what's on the remote
    config_file = "bold blue"  # `mgit config`: the path of each file, above its text
    link = "blue"  # A web page, clickable in terminals that can
    ahead = "purple"  # Local commits not on the upstream: local state, like a not-pushed branch
    behind = "turquoise4"  # Upstream commits not here, or the upstream gone: remote state, like a pushed branch
    note = "dim"
    title = "dim underline"  # `mgit report`: a column's title
    tunable_symbol = "⎈"  # git would be faster in this checkout after `mgit upkeep speed-up`
    tunable = "dim"  # Nice to have, never urgent
    tuned = "bold green"  # `mgit upkeep speed-up`: what a speed-up became, `on`
    untuned = "dark_orange"  # `mgit upkeep speed-up`: a speed-up that can't be used here, `off`
    problem = "red"
    unclear = "bold red"  # What was typed, that doesn't say which checkout or repo
    pick = "bold dark_orange"  # What to pick instead: the name of each checkout or folder it can mean
    log_levels: ClassVar[dict[int, str]] = {logging.DEBUG: "dim", logging.WARNING: "dark_orange", logging.ERROR: "red"}
    severities: ClassVar[dict[str, str]] = {"problem": "red", "manual": "dark_orange", "fixable": "yellow", "ok": "green"}
    # `mgit commands`, and `mgit --help` for commands (see `CommandHelpFormatter`): what else it shows has `argparse`'s own
    # colors, the same as these (in Python's `_colorize.py`)
    command = "bold green"
    argument = "green"
    short_flag = "green"  # `-n`
    long_flag = "cyan"  # `--dry-run`
    flag_value = "yellow"  # The `WHEN` of `--since WHEN`
    short_command = "blue"  # The shortest way to type a command: not in `argparse`'s
    git_command = "cyan"  # `-v` summary: a git subcommand
    dry_run_command = "dim bold"  # `mgit clone -n`: stands out a bit from the note next to it (a few terminals do only one of the two)
    slow = "dark_orange"  # `-v` summary: a second or more spent in git
    # Fetch or commit age: slightly dim, a notch above `dim` (terminals have one dim level: fixed colors instead)
    age = "grey62"  # Gray while fresh (under 12h), #9e9e9e
    older_age = "dark_goldenrod"  # Stale: past 12h, #af8700, `orange3`'s hue, muted
    old_age = "color(124)"  # Past 4 weeks, #af0000 (the name `red3` is ambiguous, `rich` picks the brighter #d70000)
    changes: ClassVar[dict[Change, tuple[str, str]]] = {  # In `Change` order: symbol, then color
        Change.ADDED: ("+", "green"),
        Change.MODIFIED: ("Δ", "yellow"),
        Change.RENAMED: ("→", "blue"),
        Change.DELETED: ("-", "red"),
        Change.UNTRACKED: ("?", "dim"),
        Change.CONFLICTED: ("!", "bold red"),  # Bold: needs attention, unlike a deletion
    }
    rewrites: ClassVar[dict[Rewrite, str]] = {  # After `↑1 ↓1`: which side rewrote, local purple, remote teal
        Rewrite.AMENDED: ahead,
        Rewrite.REWRITTEN: ahead,
        Rewrite.FORCE_PUSHED: behind,
        Rewrite.TANGLED: problem,  # Red: a force-push would drop someone's commits
    }
    superseded = "dim"  # The count of commits a rewrite replaced: `↓1` after `amended`
    stages: ClassVar[dict[Stage, str]] = {  # Symbol color in the file lines, as git colors its letters
        Stage.STAGED: "green",
        Stage.PARTIAL: "yellow",
        Stage.UNSTAGED: "red",
    }

    @classmethod
    def legend(cls) -> Table:
        changes = Text(" ").join(Text(symbol, style=color) for symbol, color in cls.changes.values())
        fetch_age = Text.assemble(
            "time since the last fetch (orange ", ("past 12h", cls.older_age), ", red ", ("past 4w", cls.old_age), ")"
        )
        stages = Text(" ").join(Text(cls.changes[Change.MODIFIED][0], style=color) for color in cls.stages.values())
        branch = "my-branch"  # An example branch name
        groomed = Text(f"{branch} {cls.cleanable_symbol}", style=cls.cleanable).append(cls.remote_symbol, style=cls.remote)
        rows: list[tuple[Text, str | Text]] = [
            (Text("main", style=cls.default), "default branch"),
            (Text(branch, style=cls.local), "local branch, not pushed"),
            (Text(branch, style=cls.pushed), "branch pushed to the remote"),
            (Text(f"{branch} {cls.cleanable_symbol}", style=cls.cleanable), "can be groomed: merged, squash-merged or rebased"),
            (groomed, "groomed, from the remote too"),
            (Text.assemble(("(+3", cls.note), (cls.cleanable_symbol, cls.cleanable), (")", cls.note)), "other branches, some groomable"),
            (sync_text(1, 2), "commits ahead of, behind upstream"),
            (rewrite_text(Rewrite.AMENDED), "amended or rewritten after push, or force-pushed upstream"),
            (rewrite_text(Rewrite.TANGLED), "rewritten on one side, new commits on the other"),
            (sync_text(gone=True), "upstream gone from the remote"),
            (changes, "files added, modified, renamed, deleted, untracked, conflicted"),
            (stages, "per file: staged, partially staged, not staged"),
            (Text("@abc1234"), "detached HEAD, at that commit"),
            (Text(cls.tunable_symbol, style=cls.tunable), "git would be faster after `mgit upkeep speed-up` (-v says why)"),
            (Text("4w", style=cls.older_age), fetch_age),
            (Text(branch, style=cls.current), "current branch is underlined"),
        ]
        table = Table.grid(padding=(0, 2))
        for symbols, meaning in rows:
            table.add_row(symbols, meaning)

        return table


def console(color: bool | None = None, width: int | None = None, stderr: bool = False) -> Console:
    """`color`: None to let `rich` decide (terminal, `NO_COLOR`, `FORCE_COLOR`), True or False to force"""
    result = SafeConsole(
        highlight=False,  # `rich` would otherwise color numbers, paths and URLs on its own
        force_terminal=True if color else None,  # None: `rich` looks whether output is a terminal
        no_color=False if color else None,  # An explicit --color always overrides NO_COLOR
        color_system=None if color is False else "auto",
        width=width,
        stderr=stderr,
        soft_wrap=True,  # Lines as they are, never wrapped or cut: tables still fit the width on their own
    )
    # Live displays only on a real terminal: not on a pipe colored with `--color always` (or `FORCE_COLOR`)
    result.is_interactive = result.is_interactive and (sys.stderr if stderr else sys.stdout).isatty()
    return result


def ansi(text: str, style: str) -> str:
    """`text` with the escape sequences of `style`, for what `rich` doesn't print: `argparse`'s help"""
    return RichStyle.parse(style).render(text, color_system=ColorSystem.STANDARD)


class LogHandler(logging.Handler):
    """Shows log lines on stderr as `LEVEL message`, the level in its color, never wrapped

    Debug lines are dim throughout: there are many with `-vv`, they stay behind the actual output.
    """

    def __init__(self, color: bool | None = None):
        super().__init__()
        self.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        self.console = console(color, stderr=True)

    def emit(self, record: logging.LogRecord):
        try:
            text = Text(self.format(record))
            colored = None if record.levelno == logging.DEBUG else len(record.levelname)  # None: up to the end
            text.stylize(Style.log_levels.get(record.levelno, ""), 0, colored)
            with self.console.capture() as capture:
                self.console.print(text)

            # Not printed by `self.console`: it would bypass the `sys.stderr` a live view sets, and garble that view
            sys.stderr.write(capture.get())

        except Exception:  # noqa: BLE001, as stdlib handlers do: a bad log line must not stop the program
            self.handleError(record)


def duration(seconds: float) -> str:
    """Compact age, in its most significant unit only: `4y`, `4w`, `13h`, `2d`, `5m`, `30s`"""
    units = (("y", YEAR), ("w", WEEK), ("d", DAY), ("h", 60 * 60), ("m", 60))
    seconds = int(seconds)
    for unit, size in units:
        if seconds >= size:
            return f"{seconds // size}{unit}"

    return f"{seconds}s"


def age_text(seconds: float) -> Text:
    """Age of a fetch or a commit, slightly dim: gray while fresh, orange past 12h, red past 4 weeks; nothing under a minute"""
    if seconds < 60:
        return Text()

    style = Style.old_age if seconds > Freshness.stale_after else Style.older_age if seconds > Freshness.fresh_for else Style.age
    return Text(duration(seconds), style=style)


def rewrite_text(rewrite: Rewrite | None) -> Text:
    """`amended` purple (rewritten here), `force-pushed` teal (rewritten upstream), `tangled` red, after the `↑1 ↓1` they explain"""
    return Text(rewrite.value, style=Style.rewrites[rewrite]) if rewrite else Text()


def sync_text(ahead: int = 0, behind: int = 0, gone: bool = False, sep: str = " ", rewrite: Rewrite | None = None) -> Text:
    """`↑1 ↓3`: ahead purple (local state), behind teal (remote state), dim when a `rewrite` superseded them; `↑gone` teal"""
    if gone:
        return Text("↑gone", style=Style.behind)

    parts = []
    if ahead:
        local_superseded = rewrite and rewrite.local_superseded
        parts.append(Text(f"↑{ahead:,}", style=Style.superseded if local_superseded else Style.ahead))

    if behind:
        upstream_superseded = rewrite and rewrite.upstream_superseded
        parts.append(Text(f"↓{behind:,}", style=Style.superseded if upstream_superseded else Style.behind))

    return Text(sep).join(parts)


def branch_style(branch: Branch | None) -> str:
    """Default bold green, then: can be groomed orange, pushed teal, local purple (unborn included)"""
    if branch and branch.is_default:
        return Style.default

    if branch and branch.cleanup:
        return Style.cleanable

    if branch and branch.is_pushed:
        return Style.pushed

    return Style.local


def changes_text(worktree: Worktree, kinds: Collection[Change] = tuple(Change)) -> Text:
    """Pending changes counted by kind (only `kinds`): `+1 Δ2 ?1,024`, empty when clean"""
    counts = {kind: n for kind, n in worktree.counts.items() if kind in kinds}
    return Text(" ").join(Text(f"{Style.changes[kind][0]}{n:,}", style=Style.changes[kind][1]) for kind, n in counts.items())


def branch_mark(branch: Branch | None) -> Text:
    """Icon of a branch: `†` when cleanable, empty otherwise"""
    return Text(Style.cleanable_symbol, style=Style.cleanable) if branch and branch.cleanup else Text()


class StatusLine:
    """The segments of a checkout's status, each empty when there is nothing to say"""

    def __init__(self, snapshot: Snapshot, report: Report | None = None):
        self.snapshot = snapshot
        self.report = report

    @property
    def branch(self) -> Text:
        """Single checkout: `topic † (+2†) ↑1 ↓3`, the branch, its `†`, other branches, ahead, behind or gone, `amended`"""
        others = self.others
        if others:
            others = Text().append("(", style=Style.note).append_text(others).append(")", style=Style.note)

        mark = branch_mark(self.snapshot.refs.current)
        return Text(" ").join(text for text in (self.head, mark, others, self.sync, self.rewrite) if text)

    @property
    def head(self) -> Text:
        """Current branch in its color, `@abc1234` when detached"""
        refs = self.snapshot.refs
        if refs.head.branch is None:
            return Text(f"@{(refs.head.oid or '')[:7]}")

        return Text(refs.head.branch, style=branch_style(refs.current))

    @property
    def sync(self) -> Text:
        return self._sync(" ")

    def _sync(self, sep: str) -> Text:
        worktree = self.snapshot.worktree
        if worktree.gone:
            current = self.snapshot.refs.current
            if current and current.cleanup:
                return Text()  # Its `†` says it all

        return sync_text(worktree.ahead, worktree.behind, worktree.gone, sep, self._rewrite)

    @property
    def _rewrite(self) -> Rewrite | None:
        """Asked only when diverged: it costs a `git log`"""
        worktree = self.snapshot.worktree
        current = self.snapshot.refs.current
        if current and worktree.ahead and worktree.behind:
            return current.rewrite

    @property
    def rewrite(self) -> Text:
        """`amended` when diverged because one side rewrote commits the other has"""
        return rewrite_text(self._rewrite)

    @property
    def others(self) -> Text:
        """Local branches other than the current and default ones: `+2`, `+2†` when some can be groomed (`mgit b`)"""
        others = [b for b in self.snapshot.refs.branches.values() if not b.is_current and not b.is_default]
        if not others:
            return Text()

        text = Text().append(f"+{len(others):,}", style=Style.note)  # Styled span: the `†` keeps its own color
        if any(b.cleanup for b in others):
            text.append(Style.cleanable_symbol, style=Style.cleanable)

        return text

    @property
    def changes(self) -> Text:
        return changes_text(self.snapshot.worktree)

    @property
    def age(self) -> Text:
        """Time since the last fetch, for a branch with an upstream (what a fetch updates), when fetched at all"""
        current = self.snapshot.refs.current
        age = self.snapshot.freshness.age
        if not current or not current.upstream or age is None:
            return Text()

        return age_text(age)

    @property
    def tunable(self) -> Text:
        """`⎈` when `mgit upkeep speed-up` would make git faster here"""
        return Text(Style.tunable_symbol, style=Style.tunable) if self.snapshot.tuning.steps else Text()

    @property
    def notes(self) -> Text:
        notes = self.report.notes if self.report else []
        return Text("; ").join(self._note(note) for note in notes)

    def _note(self, note: Note) -> Text:
        """`deleted topic †↥, other †`: branches in their color, `↥` when deleted from the remote too, with the upstream if
        it has another name; and `Pulled`
        """
        if isinstance(note, Pulled):
            return self._pulled(note)

        if isinstance(note, Deleted):
            branches = []
            for branch in note.branches:
                text = Text().append(f"{branch.name} ", style=Style.cleanable)
                if branch.local:
                    text.append(Style.cleanable_symbol, style=Style.cleanable)

                if branch.upstream:
                    text.append(Style.remote_symbol, style=Style.remote)

                if branch.renamed_upstream:
                    text.append(f" {branch.renamed_upstream}", style=Style.remote)

                branches.append(text)

            verb = "would delete " if note.dry_run else "deleted "
            return Text().append(verb, style=Style.note).append_text(Text(", ").join(branches))  # Only the verb dim

        return Text(note, style=Style.note)

    def _pulled(self, note: Pulled) -> Text:
        """Dim but for the sync: `pulled ↓3`, `↓-` when up to date; `switched to main ↓3` after `groom` switched branch

        `would pull ↓3`, `would switch to main ↓3` in a dry run
        """
        if note.dry_run:
            verb = "would switch to " if note.switched_to else "would pull "

        else:
            verb = "switched to " if note.switched_to else "pulled "

        text = Text().append(verb, style=Style.note)
        if note.switched_to:
            style = f"{branch_style(self.snapshot.refs.branch(note.switched_to))} {Style.note}"
            text.append(note.switched_to, style=style).append(" ")

        return text.append(f"↓{note.commits:,}" if note.commits else "↓-", style=Style.behind)

    @property
    def problems(self) -> Text:
        """Problems in their short form"""
        problems = self.report.problems if self.report else []
        return Text("; ").join(Text(problem.short, style=Style.problem) for problem in problems)

    @property
    def cells(self) -> list[Text]:
        """One per column of a workspace row: `⎈`, changes, age, `†` or else sync (`↑1↓3`), branch, then notes and problems"""
        remarks = Text("; ").join(text for text in (self.rewrite, self.notes, self.problems) if text)
        head = Text(" ").join(text for text in (self.head, self.others) if text)
        state = branch_mark(self.snapshot.refs.current) or self._sync("")  # Compact: `↑1↓3`
        return [self.tunable, self.changes, self.age, state, head, remarks]

    def line(self, *, with_problems: bool = True) -> Text:
        """Status of one checkout as one line, segments separated by two spaces"""
        segments = [self.branch, self.changes, self.age, self.tunable, self.notes]
        if with_problems:
            segments.append(self.problems)

        return Text("  ").join(segment for segment in segments if segment)


MAX_FILES = 30  # Files listed per kind of change, at most: an overview, `git status` lists them all
SAMPLE_FILES = 6  # Files listed of a kind past `MAX_FILES`: what they look like
CHANGE_NOUNS: dict[Change, str] = {  # For "⋯✂︎⋯ + 167,573 deletions not shown"
    Change.ADDED: "additions",
    Change.MODIFIED: "changes",
    Change.RENAMED: "renames",
    Change.DELETED: "deletions",
    Change.UNTRACKED: "untracked files",
    Change.CONFLICTED: "conflicts",
}


def file_lines(snapshot: Snapshot, indent: str = " ") -> list[Text]:
    """Pending changes, one per line: `Δ README.md`, the symbol of their kind (as counted on the status line),
    colored by stage like git does: green staged, red not staged, yellow partially staged

    Grouped by kind, in status line order. A kind with more than `MAX_FILES` files shows only its first `SAMPLE_FILES`,
    then how many more there are: thousands would flood the terminal.
    """
    result = []
    for kind, count in snapshot.worktree.counts.items():
        changes = [change for change in snapshot.worktree.changes if change.kind is kind]
        shown = changes if count <= MAX_FILES else changes[:SAMPLE_FILES]
        for change in shown:
            symbol, color = Style.changes[kind]
            stage = change.stage
            line = Text(indent).append(symbol, style=Style.stages[stage] if stage else color).append(" ")
            if change.origin:
                line.append(f"{change.origin} -> ")

            line.append(change.path)
            result.append(line)

        if len(shown) < count:  # Dim, but the count in the color of its kind
            line = Text().append(f"{indent}⋯✂︎⋯ + ", style=Style.note)
            line.append(f"{count - len(shown):,} {CHANGE_NOUNS[kind]}", style=Style.changes[kind][1])
            result.append(line.append(" not shown", style=Style.note))

    return result


def local_work_lines(snapshot: Snapshot, indent: str = " ") -> list[Text]:
    """Stashes, then commits on no remote branch (`↑ ca8ad79 subject`, the newest first): `mgit pending`, past the files"""
    work = snapshot.local_work
    lines = [Text(indent).append(stash, style=Style.note) for stash in work.stashes]
    for commit in work.unpushed:
        oid, _, subject = commit.partition(" ")
        lines.append(Text(indent).append("↑", style=Style.ahead).append(f" {oid} ", style=Style.note).append(subject))

    if len(work.unpushed) < work.unpushed_count:
        more = work.unpushed_count - len(work.unpushed)
        lines.append(Text(f"{indent}⋯✂︎⋯ + {more:,} more unpushed commit{'' if more == 1 else 's'}", style=Style.note))

    return lines


def checkout_status(snapshot: Snapshot, report: Report | None = None) -> Group:
    """One checkout: the status line, pending files, then problems in full (git's whole message)"""
    status = StatusLine(snapshot, report)
    lines: list[RenderableType] = [status.line(with_problems=False), *file_lines(snapshot)]
    if report:
        lines.extend(Text(problem.full, style=Style.problem) for problem in report.problems)

    return Group(*lines)


def workspace_table(rows: list[tuple[str, list[Text]]]) -> WorkspaceTable:
    """One row per checkout, each kind of marker in a column of its own so they line up (`StatusLine.cells`):

    name, `⎈`, changes, fetch age, `†` or sync, branch (and its other branches), then notes and problems (or an error)
    """
    return WorkspaceTable(rows)


class WorkspaceTable:
    """The table of `workspace_table()`, sized when rendered: names get cut so that notes stay readable"""

    branch = 4  # Index of the branch cell in a row's cells, after the markers: the notes and problems come last
    notes_min = 20  # Room kept for notes and problems (when there are any), before names get cut
    name_min = 8  # Names aren't cut shorter than this

    def __init__(self, rows: list[tuple[str, list[Text]]]):
        self.rows = rows

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        yield self.table(options.max_width)

    def table(self, width: int) -> Table:
        branch, remarks = self.branch, self.branch + 1
        shown = [i for i in range(remarks) if any(cells[i] for _, cells in self.rows)]  # Columns empty on every row left out
        rows = []
        for name, cells in self.rows:
            # Two spaces past the checkout name and past the branch, one around markers
            cells = [Text(" ").append_text(cell) if cell and i in (remarks, *shown[:1]) else cell for i, cell in enumerate(cells)]
            rows.append([Text(name), *(cells[i] for i in shown), cells[remarks]])

        # Columns are one space apart: cut the longer of checkout and branch names until notes get their room
        widths = [max(row[c].cell_len for row in rows) for c in range(len(rows[0]))]
        cut = [0] + ([1 + shown.index(branch)] if branch in shown else [])  # Checkout and branch name columns
        excess = sum(widths[:-1]) + len(widths) - 1 + min(widths[-1], self.notes_min) - width
        while excess > 0 and any(widths[c] > self.name_min for c in cut):
            widest = max(cut, key=lambda c: widths[c])
            widths[widest] -= 1
            excess -= 1

        table = Table.grid(padding=(0, 1), expand=True)
        table.add_column(justify="right", no_wrap=True, overflow="ellipsis", max_width=widths[0])  # Checkout name
        for c, i in enumerate(shown, start=1):
            if i < branch:  # Markers: right-aligned towards the branch name
                table.add_column(justify="right", no_wrap=True)

            else:
                table.add_column(no_wrap=True, overflow="ellipsis", max_width=widths[c])

        table.add_column(no_wrap=True, overflow="ellipsis", ratio=1)  # Notes and problems: takes what's left, cut to fit
        for row in rows:
            table.add_row(*row)

        return table


class WorkspaceProgress:
    """The workspace table while its checkouts are looked at: a row fills in as soon as its checkout is done,
    the ones still waiting show a spinner
    """

    spinner = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

    def __init__(self, console: Console, names: list[str]):
        self.console = console
        self.names = names
        self.cells: list[list[Text] | None] = [None] * len(names)  # Filled in by the caller, as results come in

    def table(self) -> WorkspaceTable:
        frame = self.spinner[int(self.console.get_time() * 10) % len(self.spinner)]
        waiting = [Text() for _ in range(WorkspaceTable.branch + 2)]
        waiting[WorkspaceTable.branch] = Text(frame, style=Style.note)  # In the branch column
        return workspace_table([(name, cells or waiting) for name, cells in zip(self.names, self.cells, strict=True)])

    @contextlib.contextmanager
    def shown(self, live: bool) -> Generator[None]:
        """Redraw the table in place while in this context, when `live`: erased at the end, for the final print"""
        if not live:
            yield
            return

        with Live(console=self.console, transient=True, refresh_per_second=10, get_renderable=self.table):
            yield


class AuditProgress:
    """`mgit upkeep audit-clones` (and `fix-origin`) while checkouts are judged: how many are done, the verdicts so far, and what is
    being done for the ones in flight (an origin to read, a placeholder command, a rename to check over the network)
    """

    def __init__(self, console: Console, audit: FolderAudit):
        self.console = console
        self.audit = audit

    def view(self) -> Group:
        audit = self.audit
        frame = WorkspaceProgress.spinner[int(self.console.get_time() * 10) % len(WorkspaceProgress.spinner)]
        target = Text(f"{frame} ", style=Style.note).append(short_path(audit.target), style=Style.heading)
        if audit.checkouts is None:
            return Group(target.append("  looking for checkouts", style=Style.note))

        entries = list(audit.entries)
        done = sum(1 for entry in entries if entry.checkout)
        counts = Counter(entry.verdict for entry in entries)
        count = Text(f"{done}/{audit.checkouts} checkouts, ").append(f"{counts[Verdict.OK]} ok", style=Style.severities["ok"])
        head = Table.grid(padding=(0, 2))
        head.add_row(target, ProgressBar(total=audit.checkouts or 1, completed=done, width=30), count)
        lines: list[Table | Text] = [head]
        issues = [(verdict, n) for verdict in Verdict if verdict is not Verdict.OK and (n := counts[verdict])]
        if issues:
            tally = Text("  ", no_wrap=True, overflow="ellipsis")
            for index, (verdict, n) in enumerate(issues):
                label = verdict.label if n == 1 else verdict.plural
                tally.append("  " if index else "").append(f"{n} {label}", style=Style.severities[verdict.severity])

            lines.append(tally)

        activity = audit.activity()
        width = min(max((len(name) for name, _ in activity), default=0), 40)
        for name, what in activity:
            lines.append(Text(f"  {name:<{width}}  ", no_wrap=True, overflow="ellipsis").append(what, style=Style.note))
        return Group(*lines)

    @contextlib.contextmanager
    def shown(self, live: bool) -> Generator[None]:
        """Redraw the view in place while in this context, when `live`: erased at the end, for the report"""
        if not live:
            yield
            return

        with Live(console=self.console, transient=True, refresh_per_second=10, get_renderable=self.view):
            yield


class OverviewProgress:
    """`mgit overview`, or a report, while checkouts are read: how many are done"""

    def __init__(self, console: Console, folder: Path, total: int):
        self.console = console
        self.folder = folder
        self.total = total
        self.done = 0  # Counted by the caller, as results come in

    def view(self) -> Table:
        frame = WorkspaceProgress.spinner[int(self.console.get_time() * 10) % len(WorkspaceProgress.spinner)]
        head = Table.grid(padding=(0, 2))
        target = Text(f"{frame} ", style=Style.note).append(short_path(self.folder), style=Style.heading)
        bar = ProgressBar(total=self.total, completed=self.done, width=30)
        head.add_row(target, bar, Text(f"{self.done:,}/{self.total:,} checkouts", style=Style.note))
        return head

    @contextlib.contextmanager
    def shown(self, live: bool) -> Generator[None]:
        """Redraw the view in place while in this context, when `live`: erased at the end, for the overview"""
        if not live:
            yield
            return

        with Live(console=self.console, transient=True, refresh_per_second=10, get_renderable=self.view):
            yield


class CloneListProgress:
    """`mgit clone -` while repos are cloned: how many are done, the failures so far, and the clones running"""

    def __init__(self, console: Console, links: CloneList):
        self.console = console
        self.links = links

    def view(self) -> Group:
        repos = self.links.repos
        done = sum(repo.is_done for repo in repos)
        frame = WorkspaceProgress.spinner[int(self.console.get_time() * 10) % len(WorkspaceProgress.spinner)]
        count = Text(f"{done:,}/{len(repos):,} repos", style=Style.note)
        if failed := len(self.links.failed):
            count.append(", ").append(f"{failed:,} failed", style=Style.problem)

        head = Table.grid(padding=(0, 2))
        head.add_row(Text(f"{frame} cloning", style=Style.note), ProgressBar(total=len(repos) or 1, completed=done, width=30), count)
        running = [short_path(repo.target.folder) for repo in repos if repo.running]
        return Group(head, *(Text(f"  {folder}", style=Style.note, no_wrap=True, overflow="ellipsis") for folder in running))

    @contextlib.contextmanager
    def shown(self, live: bool) -> Generator[None]:
        """Redraw the view in place while in this context, when `live`: erased at the end, for the table"""
        if not live:
            yield
            return

        with Live(console=self.console, transient=True, refresh_per_second=10, get_renderable=self.view):
            yield


def overview(found: Overview, rules: Sequence[CloneRule], shown: int = 5) -> Group:
    """`mgit overview`: the folder and the rules placing checkouts in it, then a row per first level in it (a `{group}`),
    the ones with the most pending first, the others added up on one row, then the total
    """
    total = found.total
    groups = found.ranked()
    head = Text().append(short_path(found.workspace.path), style=Style.heading)
    count = f"  {total.checkouts:,} checkout{'' if total.checkouts == 1 else 's'}"
    if len(groups) != total.checkouts:  # Some levels hold several checkouts (`{group}/{name}`)
        count += f" in {len(groups):,} folders"

    head.append(count, style=Style.note)
    lines: list[RenderableType] = [head]
    if rules:
        lines.extend(detail_lines([("rule", Text(repr(rule))) for rule in rules]))

    if not found.workspace.checkouts:
        return Group(*lines)

    table = Table.grid(padding=(0, 2))
    table.add_column(no_wrap=True, overflow="ellipsis", max_width=40)  # The one cut when the terminal is too narrow
    for _ in OVERVIEW_COLUMNS:
        table.add_column(justify="right", no_wrap=True)

    table.add_row(Text(), *(Text(label, style=Style.note) for label, _ in OVERVIEW_COLUMNS))
    others = groups[shown:] if len(groups) > shown + 1 else []  # Hiding a single row saves nothing
    for name, tally in groups[: len(groups) - len(others)]:
        table.add_row(Text(name), *tally_cells(tally))

    if others:
        rest = sum((tally for _, tally in others), Tally())
        table.add_row(Text(f"⋯ {len(others):,} more", style=Style.note), *tally_cells(rest))

    if len(groups) > 1:
        table.add_row(Text("total", style=Style.heading), *tally_cells(total))

    lines.extend((Text(), Padding(table, (0, 0, 0, 2), expand=False)))
    for checkout, error in found.problems:
        lines.append(Text(f"  {checkout.name}: ", style=Style.heading).append(error.message.splitlines()[0], style=Style.problem))

    return Group(*lines)


# `mgit overview` columns: label, and the color of a count (a zero shows as a dim `·`)
OVERVIEW_COLUMNS = (
    ("checkouts", ""),
    ("changes", Style.changes[Change.MODIFIED][1]),
    ("unpushed", Style.ahead),
    ("groomable", Style.cleanable),
    ("stashes", Style.ahead),
    ("stale fetch", Style.old_age),  # Over 4 weeks ago, see `Freshness.stale_after`
)


def tally_cells(tally: Tally) -> list[Text]:
    counts = (tally.checkouts, tally.changes, tally.unpushed, tally.groomable, tally.stashes, tally.stale)
    return [
        Text(f"{n:,}", style=style) if n else Text("·", style=Style.note) for n, (_, style) in zip(counts, OVERVIEW_COLUMNS, strict=True)
    ]


def error_cells(error: MgitError) -> list[Text]:
    """Cells for a checkout that couldn't be looked at, the error in the last column"""
    return [*(Text() for _ in range(WorkspaceTable.branch + 1)), Text(error.message.splitlines()[0], style=Style.problem)]


def branch_table(snapshot: Snapshot, indent: str = "") -> Table:
    """Local branches, one per row: name (underlined when current, `†` when cleanable), pending changes (on the `HEAD` row),
    sync with its upstream, how it stands against the base (`squash-merged`, `↑3 ↓12`), age of its last commit, its subject
    """
    refs = snapshot.refs
    head = refs.head
    changes = changes_text(snapshot.worktree)
    rows: list[list[Text]] = []
    if head.branch is None:
        name = Text(indent).append(f"@{(head.oid or '')[:7]}", style=Style.current)
        rows.append([name, changes, Text(), Text("detached", style=Style.note), Text(), Text()])

    elif not refs.current:  # Unborn: no ref yet
        name = Text(indent).append(head.branch, style=f"{branch_style(None)} {Style.current}")
        rows.append([name, changes, Text(), Text("no commits yet", style=Style.note), Text(), Text()])

    now = time.time()
    for branch in refs.branches.values():
        activity = branch.activity
        style = f"{branch_style(branch)} {Style.current}" if branch.is_current else branch_style(branch)
        name = Text(indent).append(branch.name, style=style)
        mark = branch_mark(branch)
        if mark:
            name.append(" ").append_text(mark)

        age = age_text(now - activity.committed_at) if activity else Text()
        subject = Text(activity.subject, style=Style.note) if activity else Text()
        pending = changes if branch.is_current else Text()
        rows.append([name, pending, BranchRow.upstream(branch), BranchRow.standing(branch), age, subject])

    table = Table.grid(padding=(0, 2), expand=True)
    shown = [i for i in range(5) if any(row[i] for row in rows)]  # Columns empty on every row are left out
    for i in shown:  # Only the subject gets cut when the terminal is narrow
        table.add_column(no_wrap=True, min_width=max(row[i].cell_len for row in rows))

    table.add_column(no_wrap=True, overflow="ellipsis", ratio=1)  # Subject: takes what's left, cut to fit
    for row in rows:
        table.add_row(*(row[i] for i in shown), row[5])

    return table


class BranchRow:
    """Cells of `branch_table()` that say something about a branch's relations"""

    @staticmethod
    def upstream(branch: Branch) -> Text:
        """`↑1 ↓2`, `↑gone` once gone from the remote; the upstream dim first when unusual: `main ↑1`"""
        upstream = branch.upstream
        if not upstream:
            return Text()

        if upstream.gone:
            return sync_text(gone=True)

        text = Text()
        if upstream.ref and (upstream.remote != branch.refs.remote or upstream.branch != branch.name):
            text.append(upstream.ref.name, style=Style.note)  # Not the usual `origin/<same name>`

        activity = branch.activity
        rewrite = branch.rewrite if activity and activity.ahead and activity.behind else None
        sync = sync_text(activity.ahead, activity.behind, rewrite=rewrite) if activity else Text()
        return Text(" ").join(part for part in (text, sync, rewrite_text(rewrite)) if part)

    @staticmethod
    def standing(branch: Branch) -> Text:
        """Against the base: how it was absorbed when it can be groomed, else `↑1 ↓12`, commits not on the base and behind it,
        `main ↑1 ↓12` when the upstream cell has its own `↑ ↓`
        """
        cleanup = branch.cleanup
        if cleanup:
            return Text("squash-merged" if cleanup.squashed else "merged", style=Style.cleanable)

        activity = branch.activity
        if branch.is_default or not activity or activity.unmerged is None:
            return Text()

        sync = sync_text(activity.unmerged, activity.base_behind or 0)
        if sync and activity.ahead + activity.behind:  # The upstream cell shows a pair too: say which one this is
            return Text().append(branch.refs.default_branch, style=Style.note).append(" ").append_text(sync)

        return sync


def elapsed(seconds: float) -> Text:
    """Time spent in git: dim under 100 ms, orange from a second on"""
    text = f"{seconds * 1000:.0f} ms" if seconds < 1 else f"{seconds:.1f} s" if seconds < 10 else f"{seconds:.0f} s"
    return Text(text, style=Style.note if seconds < 0.1 else Style.slow if seconds >= 1 else "")


def verbose_separator() -> Text:
    """`-v`: between the command's output and what `-v` adds at the end (hints, the git summary)"""
    return Text("⋯⋯⋯", style=Style.note)


def git_summary(stats: GitStats) -> Group:
    """`-v`: the git commands run per subcommand, the most time spent first, and the slowest checkouts of a workspace"""
    checkouts = stats.checkouts()
    multi = len(checkouts) > 1
    title = Text.assemble(("git stats: ", Style.note), (f"{len(stats.calls):,} calls", Style.heading))
    title.append(f" in {len(checkouts):,} checkouts" if multi else "")
    title.append(", ").append_text(elapsed(stats.seconds))
    if multi:
        title.append(" (").append_text(elapsed(stats.wall)).append(" wall)")

    rows = []
    for bucket in stats.buckets():
        row = [Text.assemble("  ", (bucket.command, Style.git_command)), Text(f"{len(bucket.calls):,}x"), elapsed(bucket.seconds)]
        slowest = bucket.slowest if len(bucket.calls) > 1 else None
        row.append(Text("slowest", style=Style.note) if slowest else Text())
        row.append(elapsed(slowest.seconds) if slowest else Text())
        row.append(Text(slowest.path.name, style=Style.note) if slowest and multi else Text())
        row.append(Text(f"{bucket.nonzero:,} non-zero", style=Style.note) if bucket.nonzero else Text())
        rows.append(row)

    table = Table.grid(padding=(0, 1))
    shown = [index for index in range(len(rows[0])) if any(row[index] for row in rows)]  # Columns empty on every row left out
    for index in shown:
        table.add_column(justify="right" if index in (1, 2, 4) else "left")

    for row in rows:
        table.add_row(*(row[index] for index in shown))

    lines: list[RenderableType] = [title, table]
    if multi:
        slow = Text("slowest checkouts: ", style=Style.note)
        for index, (path, seconds) in enumerate(checkouts[:3]):
            slow.append(", " if index else "").append(path.name).append(" ").append_text(elapsed(seconds))

        lines.append(slow)

    return Group(*lines)


class CommandRecap:
    """`mgit commands`: a row per command, with what it accepts as its `argparse` parser has it (nothing to keep in sync)"""

    def __init__(self, global_flags: argparse.ArgumentParser, with_summaries: bool = False):
        self.global_flags = global_flags
        self.with_summaries = with_summaries
        # Titles, and their rows: shortest way to type it, name, arguments, summary
        self.sections: list[tuple[str, list[tuple[Text, Text, Text, Text]]]] = []

    def start_section(self, title: str):
        """What's added next goes under `title`"""
        self.sections.append((title, []))

    def add(self, name: str, shortest: str, parser: argparse.ArgumentParser, summary: str, default: bool = False):
        """`default`: `name` can be left out, `[status]`"""
        *group, last = name.split()
        full = Text(" ").join([*(Text(word, style=Style.command) for word in group), self.word(Text(last, style=Style.command), default)])
        short = Text("" if shortest == name else shortest, style=Style.short_command)
        self.sections[-1][1].append((short, full, self.accepted(parser), Text(summary, style=Style.note)))

    def parts(self) -> Group:
        """The flags any command takes, then the commands"""
        flags = Table.grid(padding=(0, 1))
        flags.add_column(no_wrap=True)
        flags.add_row(Text("global flags:", style=Style.note), self.accepted(self.global_flags))
        rows = [row for _, section in self.sections for row in section]
        short_width = max(short.cell_len for short, _, _, _ in rows)
        name_width = max(name.cell_len for _, name, _, _ in rows)
        parts: list[RenderableType] = [flags]
        for title, section in self.sections:
            table = Table.grid(padding=(0, 2))  # One per section: titles don't widen the first column
            table.add_column(no_wrap=True, min_width=short_width)
            for short, name, accepted, summary in section:
                line = Table.grid(padding=(0, 2))
                line.add_column(no_wrap=True, min_width=name_width)
                line.add_column()  # Wraps in its column when the terminal is narrow
                line.add_row(name, accepted)
                table.add_row(short, Group(line, summary) if self.with_summaries else line)  # The summary starts under the name

            parts += ["", Text(f"⋯⋯⋯ {title} ⋯⋯⋯", style=Style.note), table]

        return Group(*parts)

    @staticmethod
    def word(text: Text, optional: bool) -> Text:
        return Text.assemble(("[", Style.note), text, ("]", Style.note)) if optional else text

    @staticmethod
    def separator(text: str) -> Text:
        """To `join()` with: dim as a span, a style on the whole `Text` would dim what's joined too"""
        return Text().append(text, style=Style.note)

    @classmethod
    def accepted(cls, parser: argparse.ArgumentParser) -> Text:
        """`[FOLDER|--all] [--since WHEN --json]`: positional arguments (and what can replace them), then all options in one
        pair of brackets
        """
        exclusive = {action: group._group_actions for group in parser._mutually_exclusive_groups for action in group._group_actions}
        parts = []
        options = []
        for action in parser._actions:
            alternatives = exclusive.get(action, [action])
            if action is not alternatives[0]:
                continue  # Shown with the first

            text = cls.separator("|").join(cls.argument(alternative) for alternative in alternatives)
            if all(alternative.option_strings for alternative in alternatives):
                options.append(text)

            else:
                parts.append(cls.word(text, optional=len(alternatives) > 1 or action.nargs in ("?", "*")))

        if options:
            parts.append(cls.word(Text(" ").join(options), optional=True))

        return Text(" ").join(parts)

    @classmethod
    def argument(cls, action: argparse.Action) -> Text:
        """`FOLDER`, `-n/--dry-run`, `--since WHEN`"""
        if not action.option_strings:
            return Text(cls.value_name(action), style=Style.argument)

        flags = ((flag, Style.long_flag if flag.startswith("--") else Style.short_flag) for flag in action.option_strings)
        text = cls.separator("/").join(Text(flag, style=style) for flag, style in flags)
        return text if action.nargs == 0 else Text(" ").join([text, Text(cls.value_name(action), style=Style.flag_value)])

    @staticmethod
    def value_name(action: argparse.Action) -> str:
        """As `--help` names it"""
        if isinstance(action.metavar, str):
            return action.metavar

        if action.choices:
            return f"{{{','.join(map(str, action.choices))}}}"

        return action.dest.upper() if action.option_strings else action.dest


def tune_hint(name: str, tuning: Tuning) -> Text:
    """`-v`, for a checkout showing `⎈`: what `mgit upkeep speed-up` would add, and why"""
    text = Text(f"{Style.tunable_symbol} ", style=Style.tunable).append("mgit upkeep speed-up", style=Style.git_command)
    return text.append(f" would help {name}: ").append(", ".join(tuning.reasons), style=Style.note)


def tune_command(call: TuneCall, indent: str = "") -> Text:
    """`$ git pack-refs --all`: a git command `mgit upkeep speed-up` runs, shown before it runs (it can take seconds)"""
    subcommand, *args = call.args
    text = Text(indent).append("$ git ", style=Style.note).append(subcommand, style=Style.git_command)
    return text.append("".join(f" {arg}" for arg in args))


def tune_outcome(call: TuneCall, tuning: Tuning, indent: str = "") -> list[Text]:
    """`└ 11,960 loose refs packed`: what came of a call, its key word bold green, orange when the speed-up can't be used"""
    text = Text(f"{indent}  └ ", style=Style.note)
    result = call.result
    if call.failed and result:  # The line saying why, then git's whole message
        detail = [Text(f"{indent}    {line}", style=Style.problem) for line in (result.detail or "").splitlines()]
        return [text.append(f"failed: {result.error}", style=Style.problem), *detail]

    action = call.action
    if action is TuneAction.PACK_REFS:
        return [text.append(f"{tuning.loose_refs:,} loose refs ").append("packed", style=Style.tuned)]

    if action is TuneAction.WRITE_GRAPH:
        text.append("commit-graph ").append("written", style=Style.tuned)
        return [text.append(f", for {tuning.refs:,} refs", style=Style.note)]

    if action is TuneAction.PROBE_MTIMES:
        return [text.append("folder mtimes ").append(*("reliable", Style.tuned) if call.ok else ("unreliable", Style.untuned))]

    if action is TuneAction.CACHE_ON:
        text.append("untracked cache ").append("on", style=Style.tuned)
        return [text.append(f", for {tuning.files:,} files", style=Style.note)]

    return [text.append("untracked cache ").append("off", style=Style.untuned)]


def nothing_to_tune(checkouts: int | None = None) -> Text:
    """`nothing to speed up` for one checkout; on a workspace, how many had nothing, listed no further: they were looked at"""
    if checkouts is None:
        return Text("nothing to speed up", style=Style.note)

    return Text(f"{checkouts:,} checkout{'' if checkouts == 1 else 's'} had nothing to speed up", style=Style.note)


def tune_report(name: str, tuning: Tuning, calls: list[TuneCall]) -> Group:
    """One checkout of a workspace `mgit upkeep speed-up` with something to speed up: its name, then each git command run and its outcome"""
    lines: list[RenderableType] = [Text(f"{name}:", style=Style.heading)]
    for call in calls:
        lines.append(tune_command(call, indent="  "))
        lines.extend(tune_outcome(call, tuning, indent="  "))

    return Group(*lines)


def contributors_header(found: Contributors, snapshot: Snapshot, since: float | None) -> Text:
    """How many commits by how many people, and what makes the report partial or old"""
    now = time.time()
    start = since if since is not None else found.first_commit
    day = "%Y-%m-%d" if since is not None else "%Y-%m"
    window = f" since {time.strftime(day, time.localtime(start))}" if start is not None else ""
    header = Text()
    if found.people:
        header.append(plural(found.commits, "commit"), style=Style.heading)
        header.append(f" by {plural(len(found.people), 'person', 'people')}{window}")
        if len(found.people) > 1:
            header.append(f", {found.wrote_half:,} wrote half of them")

    else:
        header.append(f"no commits by people{window}")

    if snapshot.is_shallow:
        header.append_text(shallow_text())

    if snapshot.as_of is not None and now - snapshot.as_of > Freshness.fresh_for:
        header.append("  fetched ", style=Style.note).append_text(age_text(now - snapshot.as_of)).append(" ago", style=Style.note)

    return header


def shallow_text() -> Text:
    return Text("  shallow clone, its history stops early", style=Style.severities["manual"])


def share(part: int, total: int) -> str:
    return f"{part / total if total else 0:.0%}"


def sparkline(trend: Trend) -> str:
    """A bar per period, the busiest one the tallest: a shape, not a size. Up to 8 commits, one step each: 1 isn't a surge"""
    bars = "▁▂▃▄▅▆▇█"  # Never a space for none: `rich` strips those at the end, moving the others to the right
    most = max(*trend.counts, len(bars))
    return "".join(bars[(n * len(bars) - 1) // most] if n else "·" for n in trend.counts)


class ContributorsReport:
    """`mgit report contributors`: how many people, how many wrote half; then the `top` ones (None: all), a row each. Then the
    agents they use (`--agents`), and the bots, only counted unless `with_bots`. Each part's shares are of its own commits.
    """

    def __init__(self, found: Contributors, snapshot: Snapshot, since: float | None, top: int | None, with_bots: bool):
        self.found = found
        self.now = time.time()
        self.header = contributors_header(found, snapshot, since)
        self.listed = found.people[:top]
        self.people = [self.contributor_row(person, found.commits, found.lines) for person in self.listed]
        self.agents = self.agent_rows()
        self.bots = [self.contributor_row(bot, found.bot_commits, found.bot_lines, Style.note) for bot in found.bots] if with_bots else []
        if self.people or self.bots:  # Titles once, on the first of the two
            (self.people or self.bots).insert(0, self.titles("author", "agents"))

        rows = (*self.people, *self.agents, *self.bots)
        self.widths = [max(row[i].cell_len for row in rows) for i in range(len(rows[0]))] if rows else []

    def titles(self, first: str, last: str) -> list[Text]:
        """`last`: the column there's only with `--agents`"""
        names = [first, "commits", "share"]
        if self.found.lines:
            names += ["lines", "added", "removed"]

        if self.found.trend:
            names.append("trend")

        names.append("last commit")
        if self.found.agents:
            names.append(last)

        return [Text().append(name, style=Style.title) for name in names]

    def cells(self, name: str, who: Contributor | CommitStats, commits: int, lines: Lines | None, style: str = "") -> list[Text]:
        """All but the last column, `commits` and `lines` are what the shares are of"""
        row = [Text(name, style=style), Text(f"{who.commits:,}", style=style), Text(share(who.commits, commits), style=Style.note)]
        if who.lines and lines:
            row.append(Text(share(who.lines.added, lines.added), style=Style.note))
            row.append(Text(f"+{who.lines.added:,}", style=style))
            row.append(Text(f"-{who.lines.removed:,}", style=style))

        if who.trend:
            row.append(Text(sparkline(who.trend), style=style))

        return [*row, age_text(self.now - who.last_commit)]

    def contributor_row(self, who: Contributor, commits: int, lines: Lines | None, style: str = "") -> list[Text]:
        row = self.cells(who.name, who, commits, lines, style)
        if self.found.agents:
            signed = who.agents.total.commits if who.agents else 0
            row.append(Text(share(signed, who.commits) if signed else "", style=Style.note))

        return row

    def agent_rows(self) -> list[list[Text]]:
        """Titles first: the last column is how many people use each"""
        agents = self.found.agents
        if not agents or not agents.by_agent:
            return []

        rows = [self.titles("agent", "people")]
        people = self.found.agent_people
        for name, signed in agents.ranked:
            rows.append([*self.cells(name, signed, agents.total.commits, agents.total.lines), Text(f"{people[name]:,}")])

        return rows

    def table(self, rows: list[list[Text]]) -> Table:
        """Each part has its own, the columns at the same place in all"""
        grid = Table.grid(padding=(0, 2))
        grid.add_column(no_wrap=True, overflow="ellipsis", width=self.widths[0])  # Only the name gets cut when the terminal is narrow
        for width in self.widths[1:]:
            grid.add_column(no_wrap=True, justify="right", min_width=width)

        for row in rows:
            grid.add_row(*row)

        return grid

    def agents_heading(self, agents: AgentUse) -> Text:
        if not agents.by_agent:
            return Text("none of people's commits signed by a coding agent", style=Style.note)

        found = self.found
        users = plural(sum(1 for person in found.people if person.agents and person.agents.by_agent), "person", "people")
        text = f"\n{agents.total.commits:,} of people's commits with a coding agent, {share(agents.total.commits, found.commits)}"
        if found.lines and agents.total.lines:
            text += f", {share(agents.total.lines.added, found.lines.added)} of lines"

        return Text(f"{text}, by {users}")

    def bots_heading(self) -> str:
        found = self.found
        text = f"{plural(found.bot_commits, 'more commit' if found.people else 'commit')} by {plural(len(found.bots), 'bot')}"
        if found.people:
            text += f", {share(found.bot_commits, found.commits + found.bot_commits)} of all"
            if found.lines and found.bot_lines:
                text += f", {share(found.bot_lines.added, found.lines.added + found.bot_lines.added)} of lines"

        return text

    def parts(self) -> Group:
        parts: list[RenderableType] = [self.header]
        if self.people:
            parts.append(self.table(self.people))

        if more := len(self.found.people) - len(self.listed):
            parts.append(Text(f"⋯ {more:,} more people, --top all to see them", style=Style.note))

        if self.found.agents and self.found.people:
            parts.append(self.agents_heading(self.found.agents))
            if self.agents:
                parts.append(self.table(self.agents))

        if self.bots:
            parts += [Text(f"\n{self.bots_heading()}"), self.table(self.bots)]

        elif self.found.bots:
            gap = "\n" if self.agents else ""  # Not to read as one more agent
            parts.append(Text(f"{gap}{self.bots_heading()}, --bots to see them", style=Style.note))

        return Group(*parts)


class HealthReport:
    """`mgit report health`: the repo, how old the answer is, then a row per signal, laid out as `mgit info`.
    Its state comes with the heading only when it settles the question: having recent commits says little.
    """

    state_styles: ClassVar[dict[State, str]] = {
        State.INACTIVE: Style.severities["manual"],
        State.ARCHIVED: Style.severities["problem"],
    }
    trends: ClassVar[dict[str, str]] = {"activity": "commits", "carried": "people", "bots": "bots", "releases": "releases"}  # By row

    def __init__(self, health: ProjectHealth):
        self.health = health
        self.now = time.time()
        self.length = health.since.length  # `1y`, None since a date, or since the start
        if self.length:
            self.window = f"in {self.length}"

        else:  # `start` is said as the month of the first commit
            start = health.start or health.history.first_commit
            self.window = f"since {time.strftime('%Y-%m-%d' if health.start else '%Y-%m', time.localtime(start))}"

    def ago(self, when: float) -> str:
        """Not in the colors of an age: a release from last month isn't late"""
        seconds = self.now - when
        return f"{duration(seconds)} ago" if seconds >= 60 else "just now"

    @staticmethod
    def count(count: int) -> str:
        return f"{count:,}" if count else "none"

    def heading(self) -> Text:
        health, snapshot = self.health, self.health.snapshot
        heading = Text().append(repr(health.repo) if health.repo else short_path(snapshot.checkout.path), style=Style.heading)
        if (state := health.state) in self.state_styles:
            text = f"no commit {self.window}" if state is State.INACTIVE else state.value
            heading.append("  ").append(text, style=self.state_styles[state])

        if snapshot.is_shallow:
            heading.append_text(shallow_text())

        if snapshot.as_of is None:
            return heading.append("  no telling when it was fetched", style=Style.severities["manual"])

        age = self.now - snapshot.as_of
        if health.repo and snapshot.freshness.is_empty:
            return heading.append(f"  the last fetch failed, {self.ago(snapshot.as_of)}", style=Style.severities["manual"])

        if age < 60:
            return heading.append("  fetched just now", style=Style.note)

        return heading.append("  fetched ", style=Style.note).append_text(age_text(age)).append(" ago", style=Style.note)

    def activity(self) -> str:
        health, found = self.health, self.health.window
        text = f"{plural(found.commits, 'commit')} {self.window} by {plural(len(found.people), 'person', 'people')}"
        if not found.commits:
            text = f"no commits by people {self.window}"

        if health.before:
            before = "the year before" if self.length == "1y" else f"the {self.length} before" if self.length else "in as long before"
            text += f" ({self.count(health.before.commits)} {before})"

        return f"{text}, last {self.ago(health.last_commit)}" if health.last_commit is not None else text

    def carried(self) -> str:
        found = self.health.window
        if not found.people:
            return "no one"

        busiest = share(found.people[0].commits, found.commits)
        if len(found.people) == 1:
            return "1 person wrote it all"

        return f"1 person wrote {busiest}" if found.wrote_half == 1 else f"{found.wrote_half:,} people wrote half, the busiest {busiest}"

    def bots(self) -> str:
        found = self.health.window
        if not found.bot_commits:
            return "none"

        more = "more commit" if found.commits else "commit"
        return f"{plural(found.bot_commits, more)}, {share(found.bot_commits, found.commits + found.bot_commits)} of all"

    def releases(self) -> str | None:
        recent = self.health.recent_releases
        if recent is None:
            return None

        if not self.health.releases:
            return "no tags"

        latest = self.health.releases[0]
        return f"{self.count(recent)} {self.window}, last {self.ago(latest.date)} ({latest.name})"

    def issues(self) -> str | None:
        repo, issues = self.health.forge_repo, self.health.issues
        if repo and not repo.has_issues:
            return "turned off"

        if not issues:
            return None

        text = f"{issues.open:,} open; {self.count(issues.opened)} opened in {issues.days}d"
        return f"{text}, {issues.closed:,} of them closed" if issues.opened else text

    def stars(self) -> str | None:
        return f"{self.health.forge_repo.stars:,}" if self.health.forge_repo else None

    def license(self) -> str:
        """Those not recognized are named by their file, to go and read"""
        found = self.health.licenses
        return ", ".join(dict.fromkeys(one.id or f"unknown ({one.file})" for one in found)) or "no license file"

    def started(self) -> str | None:
        started = self.health.started
        return time.strftime("%Y-%m", time.localtime(started)) if started is not None else None

    def bars(self, row: str) -> Text:
        """`--trend`: a column of its own before the text, blank for the rows without one"""
        if not self.health.periods:
            return Text()

        trend = self.health.trends.get(self.trends.get(row, ""))
        return Text(f"{sparkline(trend) if trend else '':<{len(self.health.periods.starts)}}  ")

    def rows(self) -> list[tuple[str, Text]]:
        """What sets projects apart near the top, every other row with a trend: bars right on top of each other are hard to read.
        Always the same rows, whatever is known. Those the forge refused say why.
        """
        signals = (self.started, self.carried, self.license, self.activity, self.stars, self.bots, self.issues, self.releases)
        unknown = Text("unknown", style=Style.note)
        error = self.health.forge_error
        refused = Text(error.why, style=Style.severities["manual"]) if error else unknown
        rows = []
        for signal in signals:
            text = signal()
            missing = refused if signal in (self.issues, self.stars) else unknown
            rows.append((signal.__name__, self.bars(signal.__name__).append_text(missing if text is None else Text(text))))

        return rows

    def parts(self) -> Group:
        parts: list[Text] = [self.heading(), *detail_lines(self.rows())]
        if note := self.health.not_there:
            parts.append(Text(note, style=Style.note))

        return Group(*parts)


class IgnoredReport:
    """`mgit report ignored`: a row per rule, with some of what it ignores, then what's worth a look. Lines, not a table: a long one
    wraps in the terminal, none is cut in a pipe.
    """

    listed = 3  # Paths per row
    widest = 40  # Cells: past that, a column doesn't push the next one away on every row

    def __init__(self, ignored: Ignored):
        self.ignored = ignored

    def heading(self) -> Text:
        heading = Text().append(short_path(self.ignored.checkout.path), style=Style.heading)
        if not self.ignored.entries:
            return heading.append("  nothing ignored", style=Style.note)

        rules = sum(rule is not None for rule, _ in self.ignored.by_rule)
        return heading.append(f"  {len(self.ignored.entries):,} ignored, by {plural(rules, 'rule')}")

    @staticmethod
    def where(rule: Rule) -> str:
        return one_line(f"{short_path(readable(rule.file))}:{rule.line}")

    @classmethod
    def paths(cls, paths: list[str], style: str = "") -> Text:
        text = Text().append(", ".join(one_line(readable(path)) for path in paths[: cls.listed]), style=style)
        if len(paths) > cls.listed:
            text.append(f" +{len(paths) - cls.listed:,} more", style=Style.note)

        return text

    @classmethod
    def aligned(cls, rows: list[list[Text]]) -> list[Text]:
        """Every column padded but the last"""
        widths = [min(max(cell.cell_len for cell in column), cls.widest) for column in zip(*(row[:-1] for row in rows), strict=True)]
        lines = []
        for row in rows:
            line = Text("  ")
            for cell, width in zip(row, widths, strict=False):
                line.append_text(cell).append(" " * (max(width - cell.cell_len, 0) + 2))

            lines.append(line.append_text(row[-1]))

        return lines

    def rule_row(self, rule: Rule | None, paths: list[str]) -> list[Text]:
        if rule is None:
            return [Text("no rule found", style=Style.note), Text(), self.paths(paths)]

        return [Text(self.where(rule), style=Style.note), Text(one_line(readable(rule.pattern))), self.paths(paths)]

    @classmethod
    def hint_row(cls, hint: Hint) -> list[Text]:
        text = cls.paths(hint.paths, Style.problem if hint.is_secret else "")
        if hint.rule:
            text.append(f"  {cls.where(hint.rule)} {one_line(readable(hint.rule.pattern))}", style=Style.note)

        if hint.project_file:
            text.append(f"  ({hint.project_file})", style=Style.note)

        if hint.is_secret:
            tracked = hint.kind in (HintKind.TRACKED, HintKind.TRACKED_IGNORED)
            text.append("  may hold a private key" + (", to revoke if it was pushed" if tracked else ""))

        return [Text(hint.kind.value, style=Style.problem if hint.is_secret else Style.severities["manual"]), text]

    def parts(self) -> Group:
        parts = [self.heading()]
        if self.ignored.by_rule:
            titles = [Text().append(name, style=Style.title) for name in ("rule", "pattern", "ignored")]
            parts += self.aligned([titles, *(self.rule_row(rule, paths) for rule, paths in self.ignored.by_rule)])

        if self.ignored.hints:
            parts += [Text("\nworth a look", style=Style.heading), *self.aligned([self.hint_row(hint) for hint in self.ignored.hints])]

        return Group(*parts)

    @classmethod
    def overview(cls, results: list[tuple[str, list[Hint] | MgitError]]) -> Group:
        """A workspace, by checkout name: only the hints, the rules mean little side by side. Those with none are counted, not listed."""
        shown = [(name, result) for name, result in results if result]  # An error is one too
        rows = [cls.hint_row(hint) for _, result in shown if isinstance(result, list) for hint in result]
        lines = iter(cls.aligned(rows) if rows else [])  # Aligned across checkouts
        parts: list[Text] = []
        for name, result in shown:
            heading = Text().append(name, style=Style.heading)
            if isinstance(result, list):
                parts += [heading, *(next(lines) for _ in result)]

            else:
                parts.append(heading.append(f"  {result.message.splitlines()[0]}", style=Style.problem))

        if quiet := len(results) - len(shown):
            text = f"nothing worth a look in {plural(quiet, 'other checkout' if shown else 'checkout')}"
            parts.append(Text(text, style=Style.note))

        return Group(*parts)


def git_command(args: list[str], note: str | None = None) -> Text:
    """A command that a dry run of `mgit clone` didn't run, `note`: when the real one wouldn't either"""
    text = Text().append("  $ ", style=Style.note).append(" ".join(["git", *args]), style=Style.dry_run_command)
    return text.append(f"  {note}", style=Style.note) if note else text


def clone_outcome(target: CloneTarget, run: GitRun | None = None, dry_run=False) -> Group:
    """`mgit clone`, laid out as `mgit info`: the folder's state says what came of it (`run`: the clone, when it ran),
    the git commands a clone would run (`dry_run`), or git's whole message when the clone failed, come last
    """
    after: list[Text] = []
    if target.problem:
        state = Text(target.problem, style=Style.problem)

    elif target.cloned and run is None:
        state = Text("already cloned", style=Style.note)

    elif dry_run:
        state = Text("would be cloned", style=Style.note)
        args = [short_path(arg) if arg == str(target.folder) else arg for arg in target.clone_args]
        commands: list[tuple[list[str], str | None]] = [(args, None)]
        if target.push_url:
            commands.append((["remote", "set-url", "--push", "origin", target.push_url], "unless git already pushes there"))

        after.extend(git_command(args, note) for args, note in commands)

    elif run and run.ok:
        state = Text("cloned", style=Style.tuned)

    else:
        state = Text(f"not cloned: {run.error if run else '?'}", style=Style.problem)
        after.append(Text(run.detail or "" if run else ""))

    return clone_details(target, state=state, after=after)


def found_or_cloned(url: str | None, was_there=True) -> Text:
    """`mgit find-or-clone`, next to the folder: what came of it, and the clone URL (None: no `origin`)"""
    state = Text("already there", style=Style.note) if was_there else Text("cloned", style=Style.tuned)
    return state.append("  ").append_text(url_text(url)) if url else state


def clone_list(links: CloneList, dry_run=False) -> Group:
    """`mgit clone -`: what came of each repo, by folder, git's whole message for each failure, then the totals. Interrupted
    (Ctrl-C): those not cloned are only counted.
    """
    repos = sorted(links.repos, key=lambda repo: repo.target.folder)
    listed = [repo for repo in repos if repo.is_done or dry_run]
    width = max((len(short_path(repo.target.folder)) for repo in listed), default=0)
    counts: Counter[str] = Counter()
    lines = []
    for repo in repos:
        count, state = clone_state(repo, dry_run)
        counts[count] += 1
        if repo.is_done or dry_run:
            lines.append(Text().append(f"{short_path(repo.target.folder):<{width}}", style=Style.heading).append("  ").append_text(state))

    for repo in listed:
        if repo.failure:
            lines += [Text(), Text(short_path(repo.target.folder), style=Style.heading), Text(repo.failure.detail)]

    if links.failed:
        lines.append(Text())

    order = ("cloned", "would be cloned", "already cloned", "failed", "not cloned")
    totals = ", ".join(f"{counts[count]:,} {count}" for count in order if counts[count])
    return Group(*lines, Text(f"{plural(len(repos), 'repo')}: {totals}", style=Style.note))


def clone_state(repo: ListedRepo, dry_run: bool) -> tuple[str, Text]:
    """What `repo`, of a list, counts as in the totals, and what its row says"""
    if repo.failure:
        return "failed", Text(f"not cloned: {repo.failure.why}", style=Style.problem)

    if repo.was_there:
        return "already cloned", Text("already cloned", style=Style.note)

    if repo.target.cloned:
        return "cloned", Text("cloned", style=Style.tuned)

    state = "would be cloned" if dry_run else "not cloned"
    return state, Text(state, style=Style.note)


@contextlib.contextmanager
def spinner(console: Console, what: str, live: bool) -> Generator[Callable[[str], None]]:
    """A spinner saying `what` is being done, while git runs with its output captured (a clone, a fetch...). Gives a function
    to say something else, shown at the next frame.
    """

    def line(what: str) -> Text:
        text = Text(what, style=Style.note)
        text.truncate(console.width - 3, overflow="ellipsis")  # Next to the spinner, on one line
        return text

    if not live:
        yield lambda _: None
        return

    with console.status(line(what)) as status:
        yield lambda what: status.update(line(what))


def clone_details(
    target: CloneTarget,
    checkout: AuditEntry | None = None,
    state: Text | None = None,
    after: Sequence[Text] = (),
    config: MgitConfig | None = None,
) -> Group:
    """`mgit info`: the folder first (ready to `cd` into, its state only when not cloned, or `state`), the clone URL (a
    link to follow), then the details: what `mgit upkeep audit-clones` makes of `checkout`, what the command of its placeholder
    said, the rule, the repo, the files of `config` when there are several; `after` last
    """
    there = checkout is not None and checkout.path == target.folder  # The checkout `info` was pointed at is in its place
    folder = Text().append(short_path(target.folder), style=Style.heading)
    if state is not None:
        folder.append("  ").append_text(state)

    elif target.problem and not there:
        folder.append("  ").append(target.problem, style=Style.problem)

    elif not (target.cloned or there):
        folder.append("  not cloned", style=Style.note)

    rows: list[tuple[str, Text]] = []
    if checkout and not there:
        rows.append(("checkout", checkout_text(checkout)))

    elif checkout and checkout.repair:
        fixable = Style.severities["fixable"]
        if checkout.repair.fetch:
            rows.append(("origin", Text(checkout.repair.fetch[0]).append("  not canonical", style=fixable)))

        if checkout.repair.push:
            rows.append(("push", Text(checkout.repair.push[0]).append("  not canonical", style=fixable)))

    placement = target.placement
    if (command := placement.rule.command) and placement.value:
        rows.append((command.name, Text(placement.value).append(f"  from command: {command.command}", style=Style.note)))

    elif placement.unknown:
        rows.append((placement.unknown.name, Text("none").append(f": {placement.unknown.reason}", style=Style.note)))

    rows.append(("rule", Text(repr(target.rule))))
    rows.append(("repo", Text(repr(target.repo))))
    if config and len(config.files) > 1:
        rows.append(("config", config_files_text(config)))

    return Group(folder, url_text(target.url), *detail_lines(rows), *after)


def config_files_text(config: MgitConfig) -> Text:
    """The config files that are there: the first one's path, then the names of those next to it"""
    first, *others = config.files
    return Text(", ").join(Text(text) for text in (short_path(first), *(path.name for path in others)))


class IniText:
    """The text of a config file, highlighted in the terminal's own colors (any background), indented: a long line wraps, indented too
    `Syntax.highlight()` rather than `Syntax` itself, and no `Padding`: both pad every line to the terminal's width
    """

    indent = 2

    def __init__(self, text: str):
        ini = Syntax("", "ini", theme="ansi_dark", background_color="default")
        self.lines = ini.highlight(text.strip("\n")).split("\n")

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        width = max(options.max_width - self.indent, 20)
        for line in self.lines:
            for part in line.wrap(console, width, no_wrap=False) if line.plain else [line]:
                part.rstrip()  # A line wrapped at a space keeps it
                yield Text(" " * self.indent).append_text(part) if part.plain else part


def problem_text(error: MgitError) -> Text:
    """The message of `error`: in red, or only its culprit when it has one"""
    if isinstance(error, CulpritError):
        style = Style.problem if error.is_folder else Style.unclear
        return Text(error.before).append(error.culprit, style=style).append(error.after)

    return Text(error.message, style=Style.problem)


def problem(error: MgitError) -> RenderableType:
    """What stopped a command, as `main()` shows it on stderr: its `problem_text()`, but what a short name can mean as a list
    to pick from, a list's problems one per line, a missing config file (or folder in it) with a first line to paste
    """
    if isinstance(error, ShortNameError):
        text = Text().append(error.found, style=Style.problem).append(" found for ")
        text.append(f"'{error.name}'", style=Style.unclear).append(f", {error.hint}:")
        for item in error.listed:
            text.append("\n  ").append_text(url_text(item) if isinstance(item, str) else named_path_text(item))

        if error.more:
            text.append(f"\n+ {error.more:,} more", style=Style.note)

        return text

    if isinstance(error, RefusedLinks):
        lines = [Text().append(f"{where}: ", style=Style.note).append_text(problem_text(what)) for where, what in error.problems]
        return Group(*lines, Text(error.hint))

    if isinstance(error, NoConfigError):
        before, after = Text("No config file ", style=Style.problem), ": it says where repos go, for example:"

    elif isinstance(error, UnnamedFolderError):
        before = Text.assemble(("No folder", Style.problem), " for ", (error.repo, Style.unclear))
        before.append(f": {error.rules_file} has a rule for it, once you say where in ")
        after = ", for example:"

    else:
        return problem_text(error)

    header = Text().append_text(before).append(short_path(error.path), style=Style.config_file).append(after)
    docs = Text().append("More in ", style=Style.note).append(error.docs, style=f"{Style.link} link {error.docs}")
    note = [Text(error.note, style=Style.severities["manual"])] if isinstance(error, NoConfigError) and error.note else []
    return Group(header, Text(), IniText(error.starter), Text(), docs, *note)


def unused_rules(config: MgitConfig) -> list[Text]:
    """`mgit config`: the rules set aside, since they start with a folder that `[folders]` doesn't name"""
    counts = Counter((rule.line.path.name, rule.unnamed) for rule in config.unused_rules)
    lines = [f"{plural(n, 'rule')} in {file} not used: no `{name}` in [folders]" for (file, name), n in counts.items()]
    return [Text(line, style=Style.note) for line in lines]


def config_files(texts: list[tuple[Path, str | None]], origin: str | None = None) -> Group:
    """`mgit config`: each config file, its path then its text as written, highlighted in the terminal's own colors.
    `origin`: where the path came from, if not the default
    """
    parts: list[RenderableType] = []
    for path, text in texts:
        header = Text().append(short_path(path), style=Style.config_file)
        if origin and not parts:
            header.append(f"  from {origin}", style=Style.note)

        if text is None:
            header.append("  can't be read", style=Style.problem)

        if parts:
            parts.append(Text())

        parts.append(header)
        if text and text.strip():
            parts.append(IniText(text))

    return Group(*parts)


def checkouts_folder(found: CheckoutsFolder) -> Group:
    """`mgit info` on a folder of checkouts (`astral-sh`): the folder, then each checkout in it and the repo it is of"""
    count = len(found.checkouts)
    folder = Text().append(short_path(found.folder), style=Style.heading)
    folder.append(f"  {count} checkout{'' if count == 1 else 's'}", style=Style.note)
    rows = [
        (str(path.relative_to(found.folder)), Text(repr(repo)) if repo else Text("no valid origin", style=Style.note))
        for path, repo in found.repos().items()
    ]
    return Group(folder, *(detail_lines(rows) if rows else ()))


def unplaced_details(entry: AuditEntry) -> Group:
    """`mgit info` on a checkout the rules can't place: what's known of it, laid out as `clone_details()` does"""
    lines = [Text("no folder: the rules can't tell where it goes", style=Style.problem)]
    if entry.url:
        url = url_text(entry.url)
        if entry.answers is not None:  # Its origin no rule matches was checked for a rename
            url.append("  still answers" if entry.answers else "  doesn't answer", style=Style.note)

        lines.append(url)

    rows = [("checkout", checkout_text(entry))]
    if entry.verdict.name == "NOT_PLACEABLE" and entry.detail:
        rows.append(("reason", Text(entry.detail.removeprefix(f"{entry.repo}: "))))

    elif entry.verdict.name == "UNNAMED_FOLDER" and entry.detail:
        rows.append(("needs", Text(entry.detail)))

    rows.extend(("same refs" if not i else "", Text(repr(repo))) for i, repo in enumerate(entry.lookalikes))
    return Group(*lines, *detail_lines(rows))


def named_path_text(path: Path) -> Text:
    """`~/src/psf/requests`, its last level standing out: the name to pick it by"""
    parent, separator, name = short_path(path).rpartition("/")
    return Text(f"{parent}{separator}").append(name, style=Style.pick)


def url_text(url: str) -> Text:
    """A clone URL, clickable in terminals supporting hyperlinks"""
    url = printable(url)  # Its link is a style: not text, `SafeConsole` doesn't see it
    link = f" link {url}" if url.startswith(("https://", "http://")) else ""
    return Text().append(url, style=f"{Style.url}{link}")


def detail_lines(rows: list[tuple[str, Text]]) -> list[Text]:
    """`mgit info`'s details: indented, dim labels aligned"""
    width = max(len(label) for label, _ in rows)
    return [Text().append(f"  {label:<{width}}  ", style=Style.note).append(value) for label, value in rows]


def checkout_text(entry: AuditEntry) -> Text:
    """`~/a/b  misplaced, no local work found`: a checkout `mgit info` was pointed at, away from its folder
    (or with none)
    """
    text = Text(short_path(entry.path)).append("  ")
    text.append(entry.verdict.label, style=Style.severities[entry.verdict.severity]).append_text(local_work_text(entry))
    if entry.repair:
        text.append(", origin not canonical", style=Style.severities["fixable"])

    if entry.repair and entry.repair.fetch:
        text.append(f" {entry.repair.fetch[0]}", style=Style.note)

    return text


def audit_entry(entry: AuditEntry, name: str, width: int) -> Text:
    """`--list`: one line per entry that isn't ok, or shares its history with another"""
    text = Text(f"  {name:<{width}}  ").append(entry.verdict.label, style=Style.severities[entry.verdict.severity])
    if entry.detail:
        text.append(f" {entry.detail}", style=Style.note)

    text.append_text(local_work_text(entry))

    if entry.repair and entry.verdict.name != "NOT_CANONICAL":
        text.append(", origin not canonical", style=Style.severities["fixable"])

    if entry.repair and entry.repair.fetch:
        text.append(f" {entry.repair.fetch[0]}", style=Style.note)

    if entry.repair and entry.repair.push:
        text.append(f" push {entry.repair.push[0]}", style=Style.note)

    if entry.shares:
        text.append(", same history as ", style=Style.severities["manual"]).append(", ".join(entry.shares), style=Style.note)

    return text


def local_work_text(entry: AuditEntry) -> Text:
    """What LocalWork.lost() found. Ignored files and local-only tags are outside the scan."""
    if entry.unreadable:
        return Text(", ").append(f"can't tell its local work: {entry.unreadable}", style=Style.problem)

    if entry.local_work is None:
        return Text()

    if not entry.local_work:
        return Text(", no local work found", style=Style.note)

    return Text(", ").append(f"local work: {', '.join(entry.local_work)}", style=Style.severities["manual"])


def audit_name(audit: FolderAudit, entry: AuditEntry) -> str:
    return str(entry.path.relative_to(audit.folder))


def repair_lines(repair: OriginRepair, name: str, width: int, problem: str | None, dry_run: bool) -> list[Text]:
    """`mgit upkeep fix-origin`: the git commands run (or to run) for a checkout, with the URL each replaced, or why not"""
    if problem:
        return [Text(f"{name:<{width}}  ").append(f"not fixed: {problem}", style=Style.problem)]

    lines: list[Text] = []
    for args in repair.commands:
        was = repair.push if "--push" in args else repair.fetch
        text = Text(f"{name if not lines else '':<{width}}  ").append("$ git " if dry_run else "git ", style=Style.note)
        text.append(args[0], style=Style.git_command).append("".join(f" {arg}" for arg in args[1:]))
        lines.append(text.append(f"  was {was[0] if was else '?'}", style=Style.note))

    return lines


def command_failures(entries: list[AuditEntry]) -> list[Text]:
    """`24 as [commands] group failed: offline`: for each placeholder, how many entries its command failed for, and a reason"""
    failures: dict[str, list[str]] = {}
    for entry in entries:
        if entry.failure:
            failures.setdefault(entry.failure.name, []).append(entry.failure.why)

    lines = []
    for name, whys in failures.items():
        text = Text(f"    {len(whys)} as [commands] {name} failed: ", no_wrap=True, overflow="ellipsis")
        lines.append(text.append(whys[0], style=Style.note))

    return lines


def repair_summary(audit: FolderAudit, repaired: int, failed: int, dry_run: bool) -> Group:
    """`7 fixed, 1 not fixed; left as is: 1 misplaced`: what `fix-origin` did, and what it can't do"""
    text = Text()
    if not repaired and not failed:
        text.append("nothing to fix", style=Style.note)

    if repaired:
        text.append(f"{repaired} {'to fix' if dry_run else 'fixed'}", style=Style.severities["ok"])

    if failed:
        text.append(", " if text else "").append(f"{failed} not fixed", style=Style.problem)

    left = Counter(entry.verdict for entry in audit.entries if entry.verdict not in (Verdict.OK, Verdict.NOT_CANONICAL))
    if left:
        counts = ", ".join(f"{count} {verdict.label if count == 1 else verdict.plural}" for verdict, count in left.items())
        text.append(f"; left as is: {counts} (see `mgit upkeep audit-clones --list`)", style=Style.note)

    return Group(text, *command_failures(audit.entries))


def clone_audit(audit: FolderAudit, listed: bool) -> Group:
    """`mgit upkeep audit-clones`: counts, the rules audited, then a line per verdict with sample names (each entry with `--list`)"""
    head = Text(short_path(audit.target), style=Style.heading)
    lines = [head, *(Text(f"  rule {rule!r}", style=Style.note) for rule in audit.rules)]
    if not audit.folder.is_dir():
        head.append("  not there yet", style=Style.note)
        return Group(*lines)

    checkouts = sum(1 for entry in audit.entries if entry.checkout)
    ok = sum(1 for entry in audit.entries if entry.verdict is Verdict.OK)
    head.append(f"  {checkouts} checkout{'' if checkouts == 1 else 's'}, ").append(f"{ok} ok", style=Style.severities["ok"])
    flagged = [entry for entry in audit.entries if entry.verdict is not Verdict.OK]
    if listed:
        shown = [entry for entry in audit.entries if entry.verdict is not Verdict.OK or entry.shares]
        names = [str(entry.path.relative_to(audit.folder)) for entry in shown]
        width = min(max((len(name) for name in names), default=0), 40)
        lines.extend(audit_entry(entry, name, width) for entry, name in zip(shown, names, strict=True))
        return Group(*lines)

    issues = []  # Verdict, entries: worst first; `origin not canonical` counts misplaced checkouts too
    for verdict in Verdict:
        if verdict is Verdict.NOT_CANONICAL:
            entries = [entry for entry in audit.entries if entry.noncanonical]

        else:
            entries = [entry for entry in flagged if entry.verdict is verdict]

        if entries:
            issues.append((verdict, entries))

    labels = [verdict.label if len(entries) == 1 else verdict.plural for verdict, entries in issues]
    shared = [entry for entry in audit.entries if entry.shares]  # A heads-up only: forks, copies, renamed repos?
    width = max((len(label) for label in [*labels, "same history" if shared else ""]), default=0)
    digits = max((len(str(len(entries))) for _, entries in [*issues, (None, shared)]), default=0)
    for label, (verdict, entries) in zip(labels, issues, strict=True):
        line = Text(no_wrap=True, overflow="ellipsis").append(f"  {label:<{width}}", style=Style.severities[verdict.severity])
        sample = ", ".join(str(entry.path.relative_to(audit.folder)) for entry in entries)
        lines.append(line.append(f"  {len(entries):>{digits}}  ").append(sample, style=Style.note))
        lines.extend(command_failures(entries))

    if shared:
        line = Text(no_wrap=True, overflow="ellipsis").append(f"  {'same history':<{width}}", style=Style.severities["manual"])
        sample = ", ".join(str(entry.path.relative_to(audit.folder)) for entry in shared)
        lines.append(line.append(f"  {len(shared):>{digits}}  ").append(sample, style=Style.note))

    return Group(*lines)
