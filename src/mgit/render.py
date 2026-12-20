"""Turns the model's answers into `rich` renderables, see docs/output.md

The model knows nothing about colors or symbols: they all live here, in `Style`.
Paths and git messages always go in `Text` objects: never formatted into markup, where `[` would be read as a tag.
"""

from __future__ import annotations

import contextlib
import sys
import time
from typing import ClassVar, TYPE_CHECKING

from rich.console import Console, Group
from rich.live import Live
from rich.table import Table
from rich.text import Text

from mgit.model import Change, Deleted, Pulled, Rewrite, Stage, TuneAction

if TYPE_CHECKING:
    from collections.abc import Collection, Generator

    from rich.console import ConsoleOptions, RenderableType, RenderResult

    from mgit.git import GitStats
    from mgit.model import Branch, MgitError, Note, Report, Snapshot, TuneCall, Tuning, Worktree

DAY = 24 * 60 * 60
WEEK = 7 * DAY
YEAR = 365 * DAY
FRESH = 12 * 60 * 60  # Ages past this show orange: a fetch (or a commit) that's getting old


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
    ahead = "purple"  # Local commits not on the upstream: local state, like a not-pushed branch
    behind = "turquoise4"  # Upstream commits not here, or the upstream gone: remote state, like a pushed branch
    note = "dim"
    tunable_symbol = "⎈"  # git would be faster in this checkout after `mgit tune`
    tunable = "dim"  # Nice to have, never urgent
    tuned = "bold green"  # `mgit tune`: what a speed-up became, `on`
    untuned = "dark_orange"  # `mgit tune`: a speed-up that can't be used here, `off`
    problem = "red"
    git_command = "cyan"  # `-v` summary: a git subcommand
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
        groomed = Text(f"topic {cls.cleanable_symbol}", style=cls.cleanable).append(cls.remote_symbol, style=cls.remote)
        rows: list[tuple[Text, str | Text]] = [
            (Text("main", style=cls.default), "default branch"),
            (Text("topic", style=cls.local), "local branch, not pushed"),
            (Text("topic", style=cls.pushed), "branch pushed to the remote"),
            (Text(f"topic {cls.cleanable_symbol}", style=cls.cleanable), "can be groomed: merged, squash-merged or rebased"),
            (groomed, "groomed, from the remote too"),
            (Text.assemble(("(+3", cls.note), (cls.cleanable_symbol, cls.cleanable), (")", cls.note)), "other branches, some groomable"),
            (sync_text(1, 2), "commits ahead of, behind upstream"),
            (rewrite_text(Rewrite.AMENDED), "amended or rewritten after push, or force-pushed upstream"),
            (rewrite_text(Rewrite.TANGLED), "rewritten on one side, new commits on the other"),
            (sync_text(gone=True), "upstream gone from the remote"),
            (changes, "files added, modified, renamed, deleted, untracked, conflicted"),
            (stages, "per file: staged, partially staged, not staged"),
            (Text("@abc1234"), "detached HEAD, at that commit"),
            (Text(cls.tunable_symbol, style=cls.tunable), "git would be faster after `mgit tune` (-v says why)"),
            (Text("4w", style=cls.older_age), fetch_age),
            (Text("topic", style=cls.current), "current branch is underlined"),
        ]
        table = Table.grid(padding=(0, 2))
        for symbols, meaning in rows:
            table.add_row(symbols, meaning)

        return table


def console(color: bool | None = None, width: int | None = None, stderr: bool = False) -> Console:
    """`color`: None to let `rich` decide (terminal, `NO_COLOR`, `FORCE_COLOR`), True or False to force"""
    result = Console(
        highlight=False,  # `rich` would otherwise color numbers, paths and URLs on its own
        force_terminal=True if color else None,  # None: `rich` looks whether output is a terminal
        color_system=None if color is False else "auto",
        width=width,
        stderr=stderr,
        soft_wrap=True,  # Lines as they are, never wrapped or cut: tables still fit the width on their own
    )
    # Live displays only on a real terminal: not on a pipe colored with `--color always` (or `FORCE_COLOR`)
    result.is_interactive = result.is_interactive and (sys.stderr if stderr else sys.stdout).isatty()
    return result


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

    style = Style.old_age if seconds > 4 * WEEK else Style.older_age if seconds > FRESH else Style.age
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
        """`⎈` when `mgit tune` would make git faster here"""
        return Text(Style.tunable_symbol, style=Style.tunable) if self.snapshot.tuning.steps else Text()

    @property
    def notes(self) -> Text:
        notes = self.report.notes if self.report else []
        return Text("; ").join(self._note(note) for note in notes)

    def _note(self, note: Note) -> Text:
        """`deleted topic †↥, other †`: branches in their color, `↥` when deleted from the remote too; and `Pulled`"""
        if isinstance(note, Pulled):
            return self._pulled(note)

        if isinstance(note, Deleted):
            branches = []
            for branch in note.branches:
                text = Text().append(f"{branch.name} ", style=Style.cleanable)
                if branch.local:
                    text.append(Style.cleanable_symbol, style=Style.cleanable)

                if branch.remote:
                    text.append(Style.remote_symbol, style=Style.remote)

                branches.append(text)

            return Text().append("deleted ", style=Style.note).append_text(Text(", ").join(branches))  # Only the word dim

        return Text(note, style=Style.note)

    def _pulled(self, note: Pulled) -> Text:
        """Dim but for the sync: `pulled ↓3`, `↓-` when up to date; `switched to main ↓3` after `groom` switched branch"""
        text = Text().append("switched to " if note.switched_to else "pulled ", style=Style.note)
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
            cells = [Text(" ").append_text(cell) if cell and i in (remarks, shown[0]) else cell for i, cell in enumerate(cells)]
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


def git_summary(stats: GitStats) -> Group:
    """`-v`: the git commands run per subcommand, the most time spent first, and the slowest checkouts of a workspace"""
    checkouts = stats.checkouts()
    multi = len(checkouts) > 1
    title = Text.assemble((f"git: {len(stats.calls):,} calls", Style.heading), f" in {len(checkouts):,} checkouts" if multi else "")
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


def tune_hint(name: str, tuning: Tuning) -> Text:
    """`-v`, for a checkout showing `⎈`: what `mgit tune` would add, and why"""
    text = Text(f"{Style.tunable_symbol} ", style=Style.tunable).append("mgit tune", style=Style.git_command)
    return text.append(f" would help {name}: ").append(", ".join(tuning.reasons), style=Style.note)


def tune_command(call: TuneCall, indent: str = "") -> Text:
    """`$ git pack-refs --all`: a git command `mgit tune` runs, shown before it runs (it can take seconds)"""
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
    """`nothing to tune` for one checkout; on a workspace, how many had nothing, listed no further: they were looked at"""
    if checkouts is None:
        return Text("nothing to tune", style=Style.note)

    return Text(f"{checkouts:,} checkout{'' if checkouts == 1 else 's'} had nothing to tune", style=Style.note)


def tune_report(name: str, tuning: Tuning, calls: list[TuneCall]) -> Group:
    """One checkout of a workspace `mgit tune` with something to tune: its name, then each git command run and its outcome"""
    lines: list[RenderableType] = [Text(f"{name}:", style=Style.heading)]
    for call in calls:
        lines.append(tune_command(call, indent="  "))
        lines.extend(tune_outcome(call, tuning, indent="  "))

    return Group(*lines)
