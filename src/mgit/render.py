"""Turns the model's answers into `rich` renderables, see docs/proposed/output.md

The model knows nothing about colors or symbols: they all live here, in `Style`.
Paths and git messages always go in `Text` objects: never formatted into markup, where `[` would be read as a tag.
"""

from __future__ import annotations

from typing import ClassVar, TYPE_CHECKING

from rich.console import Console, Group
from rich.table import Table
from rich.text import Text

from mgit.model import Change

if TYPE_CHECKING:
    from rich.console import RenderableType

    from mgit.model import Branch, MgitError, Report, Snapshot

WEEK = 7 * 24 * 60 * 60


class Style:
    """Colors and symbols, and the legend explaining them"""

    current = "bold"
    default = "green"
    cleanable = "green"
    cleanable_symbol = "✓"
    sync = "yellow"
    note = "dim"
    problem = "red"
    age = "yellow"
    old_age = "red"  # Past a week
    changes: ClassVar[dict[Change, tuple[str, str]]] = {  # In `Change` order: symbol, then color
        Change.ADDED: ("+", "green"),
        Change.MODIFIED: ("~", "yellow"),
        Change.DELETED: ("-", "red"),
        Change.UNTRACKED: ("?", "dim"),
        Change.CONFLICTED: ("!", "red"),
    }
    index_letter = "green"  # Status letters of the file lines, as git colors them
    worktree_letter = "red"

    @classmethod
    def legend(cls) -> Table:
        changes = Text(" ").join(Text(symbol, style=color) for symbol, color in cls.changes.values())
        rows = [
            (Text(cls.cleanable_symbol, style=cls.cleanable), "cleanable branch: merged, or squash-merged"),
            (Text.assemble("+1", (cls.cleanable_symbol, cls.cleanable), " +2"), "other local branches: cleanable, remaining"),
            (Text("↑1 ↓2", style=cls.sync), "commits ahead of, behind upstream"),
            (Text("↑gone", style=cls.sync), "upstream gone from the remote"),
            (changes, "files added, modified, deleted, untracked, conflicted"),
            (Text("@abc1234"), "detached HEAD, at that commit"),
            (Text("4w6d", style=cls.age), "time since the last fetch, when over 12h (red past a week)"),
            (Text("*"), "current branch, in the branch list"),
        ]
        table = Table.grid(padding=(0, 2))
        for symbols, meaning in rows:
            table.add_row(symbols, meaning)

        return table


def console(color: bool | None = None, width: int | None = None, stderr: bool = False) -> Console:
    """`color`: None to let `rich` decide (terminal, `NO_COLOR`, `FORCE_COLOR`), True or False to force"""
    return Console(
        highlight=False,  # `rich` would otherwise color numbers, paths and URLs on its own
        force_terminal=color is True,
        color_system=None if color is False else "auto",
        width=width,
        stderr=stderr,
        soft_wrap=True,  # Lines as they are, never wrapped or cut: tables still fit the width on their own
    )


def duration(seconds: float) -> str:
    """Compact age: the most significant unit, and the next one when not zero: `4w6d`, `13h`, `2d`, `5m30s`"""
    units = (("w", WEEK), ("d", 24 * 60 * 60), ("h", 60 * 60), ("m", 60), ("s", 1))
    seconds = int(seconds)
    for i, (unit, size) in enumerate(units):
        if seconds >= size:
            count, rest = divmod(seconds, size)
            text = f"{count}{unit}"
            if i + 1 < len(units):
                next_unit, next_size = units[i + 1]
                if rest // next_size:
                    text += f"{rest // next_size}{next_unit}"

            return text

    return "0s"


def branch_name(branch: Branch | None, name: str, *, is_current: bool) -> Text:
    """Branch name styled: current bold, default green"""
    style = []
    if is_current:
        style.append(Style.current)

    if branch and branch.is_default:
        style.append(Style.default)

    return Text().append(name, style=" ".join(style))  # Styled span, not base style: what gets appended stays as is


class StatusLine:
    """The segments of a checkout's status, each empty when there is nothing to say"""

    def __init__(self, snapshot: Snapshot, report: Report | None = None):
        self.snapshot = snapshot
        self.report = report

    @property
    def branch(self) -> Text:
        """Current branch, `✓` when cleanable, `@abc1234` when detached; then ahead, behind or gone"""
        refs = self.snapshot.refs
        head = refs.head
        if head.branch is None:
            return Text(f"@{(head.oid or '')[:7]}", style=Style.current)

        current = refs.current
        text = branch_name(current, head.branch, is_current=True)
        if current and current.cleanup:
            text.append(Style.cleanable_symbol, style=Style.cleanable)

        sync = self.sync
        if sync:
            text.append(" ")
            text.append_text(sync)

        return text

    @property
    def sync(self) -> Text:
        worktree = self.snapshot.worktree
        if worktree.gone:
            return Text("↑gone", style=Style.sync)

        parts = []
        if worktree.ahead:
            parts.append(f"↑{worktree.ahead}")

        if worktree.behind:
            parts.append(f"↓{worktree.behind}")

        return Text(" ".join(parts), style=Style.sync)

    @property
    def others(self) -> Text:
        """Local branches other than the current and default ones: `+1✓ +2`, cleanable then remaining"""
        others = [b for b in self.snapshot.refs.branches.values() if not b.is_current and not b.is_default]
        cleanable = sum(1 for b in others if b.cleanup)
        text = Text()
        if cleanable:
            text.append(f"+{cleanable}")
            text.append(Style.cleanable_symbol, style=Style.cleanable)

        if len(others) > cleanable:
            text.append(f"{' ' if cleanable else ''}+{len(others) - cleanable}")

        return text

    @property
    def changes(self) -> Text:
        counts = self.snapshot.worktree.counts
        return Text(" ").join(Text(f"{Style.changes[kind][0]}{n}", style=Style.changes[kind][1]) for kind, n in counts.items())

    @property
    def age(self) -> Text:
        """Time since the last fetch: only past 12h, and only for a branch with an upstream (what a fetch updates)"""
        current = self.snapshot.refs.current
        freshness = self.snapshot.freshness
        age = freshness.age
        if not current or not current.upstream or age is None or not freshness.is_stale:
            return Text()

        return Text(duration(age), style=Style.old_age if age > WEEK else Style.age)

    @property
    def notes(self) -> Text:
        notes = self.report.notes if self.report else []
        return Text("; ").join(Text(note, style=Style.note) for note in notes)

    @property
    def problems(self) -> Text:
        """Problems in their short form"""
        problems = self.report.problems if self.report else []
        return Text("; ").join(Text(problem.short, style=Style.problem) for problem in problems)

    @property
    def cells(self) -> list[Text]:
        """One per column of a workspace row: notes and problems share the last one"""
        remarks = Text("; ").join(text for text in (self.notes, self.problems) if text)
        return [self.branch, self.others, self.changes, self.age, remarks]

    def line(self, *, with_problems: bool = True) -> Text:
        """Status of one checkout as one line, segments separated by two spaces"""
        segments = [self.branch, self.others, self.changes, self.age, self.notes]
        if with_problems:
            segments.append(self.problems)

        return Text("  ").join(segment for segment in segments if segment)


def file_lines(snapshot: Snapshot, indent: str = "  ") -> list[Text]:
    """Pending changes, one per line, with git's short status letters"""
    result = []
    for change in snapshot.worktree.changes:
        line = Text(indent)
        if change.state == "??":
            line.append("??", style=Style.changes[Change.UNTRACKED][1])

        elif change.conflicted:
            line.append(change.state, style=Style.changes[Change.CONFLICTED][1])

        else:
            status = change.short_status
            line.append(status[0], style=Style.index_letter)
            line.append(status[1], style=Style.worktree_letter)

        line.append(" ")
        if change.origin:
            line.append(f"{change.origin} -> ")

        line.append(change.path)
        result.append(line)

    return result


def checkout_status(snapshot: Snapshot, report: Report | None = None) -> Group:
    """One checkout: the status line, pending files, then problems in full (git's whole message)"""
    status = StatusLine(snapshot, report)
    lines: list[RenderableType] = [status.line(with_problems=False), *file_lines(snapshot)]
    if report:
        lines.extend(Text(problem.full, style=Style.problem) for problem in report.problems)

    return Group(*lines)


def workspace_table(rows: list[tuple[str, list[Text]]]) -> Table:
    """One row per checkout, columns aligned: name, then `StatusLine.cells` (or an error message)"""
    table = Table.grid(padding=(0, 2), expand=True)
    table.add_column(justify="right", no_wrap=True)  # Name
    shown = [i for i in range(4) if any(cells[i] for _, cells in rows)]  # Branch, others, changes, age: when not all empty
    for _ in shown:
        table.add_column(no_wrap=True)

    table.add_column(no_wrap=True, overflow="ellipsis", ratio=1)  # Notes and problems: takes what's left, cut to fit
    for name, cells in rows:
        table.add_row(Text(name), *(cells[i] for i in shown), cells[4])

    return table


def error_cells(error: MgitError) -> list[Text]:
    """Cells for a checkout that couldn't be looked at, the error in the last column"""
    return [Text(), Text(), Text(), Text(), Text(error.message.splitlines()[0], style=Style.problem)]


def branch_table(snapshot: Snapshot, indent: str = "") -> Table:
    """Local branches: `*` for the current one, name, upstream (`↑gone` once gone), `✓` when cleanable"""
    refs = snapshot.refs
    table = Table.grid(padding=(0, 1))
    head = refs.head
    if head.branch is None:
        table.add_row(Text(f"{indent}*"), Text(f"@{(head.oid or '')[:7]}", style=Style.current), Text(), Text())

    elif not refs.current:  # Unborn: no ref yet
        table.add_row(Text(f"{indent}*"), Text(head.branch, style=Style.current), Text(), Text())

    for branch in refs.branches.values():
        upstream = Text()
        if branch.upstream:
            if branch.upstream.gone:
                upstream = Text("↑gone", style=Style.sync)

            elif branch.upstream.ref:
                upstream = Text(branch.upstream.ref.name, style=Style.note)

        cleanable = Text(Style.cleanable_symbol, style=Style.cleanable) if branch.cleanup else Text()
        name = branch_name(branch, branch.name, is_current=branch.is_current)
        table.add_row(Text(f"{indent}{'*' if branch.is_current else ' '}"), name, upstream, cleanable)

    return table
