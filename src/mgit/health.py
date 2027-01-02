"""`mgit report health`: what depending on a project could cost, signals side by side and no score, see docs/health.md"""

from __future__ import annotations

import enum
import posixpath
import re
import time
from dataclasses import dataclass
from functools import cached_property
from typing import ClassVar, TYPE_CHECKING

from mgit.forge import Forge, ForgeCache, ForgeError, IssueCounts, NotAsked, Token
from mgit.people import Bots, History, iso_date, Periods

if TYPE_CHECKING:
    from collections.abc import Callable

    from mgit.config import MgitConfig, Repo
    from mgit.forge import ForgeRepo
    from mgit.git import Git, JsonObject
    from mgit.model import Checkout
    from mgit.people import Contributors, Since, Trend


@dataclass(frozen=True)
class License:
    """A license file at the root, and the license it holds: by its SPDX id, None when it isn't a well-known one"""

    file: str
    id: str | None

    files: ClassVar = re.compile(r"(?:licen[cs]e|copying|unlicense)(?:[-._].*)?", re.IGNORECASE)  # Not `licenseCheck.sh`

    # What each starts with, once `plain()`. The first one found wins, so those that quote another, or only add to it, are told apart
    known: ClassVar[dict[str, re.Pattern[str]]] = {
        spdx: re.compile(pattern)
        for spdx, pattern in {
            # Not open source, whatever license comes with it
            "BUSL-1.1": r"business source license 1\.1",
            "Commons-Clause": r"commons clause license condition",
            "Elastic-2.0": r"elastic license 2\.0",
            "FSL-1.1": r"functional source license version 1\.1",
            "SSPL-1.0": r"server side public license version 1",
            # Open source
            "AGPL-3.0": r"gnu affero general public license version 3",
            "Apache-2.0": r"apache license version 2\.0 january 2004",
            "BSL-1.0": r"boost software license version 1\.0",
            "CC0-1.0": r"cc0 1\.0 universal",
            "EPL-2.0": r"eclipse public license v 2\.0",
            "GPL-2.0": r"gnu general public license version 2 june 1991",
            "GPL-3.0": r"gnu general public license version 3 29 june 2007",
            "LGPL-2.1": r"gnu lesser general public license version 2\.1",
            "LGPL-3.0": r"gnu lesser general public license version 3",
            "MPL-2.0": r"mozilla public license version 2\.0",
            "Unlicense": r"this is free and unencumbered software released into the public domain",
            "Zlib": r"this software is provided as is without any express or implied warranty in no event",
            # Same first words, told apart by a condition further down
            "BSD-3-Clause": r"redistribution and use in source and binary forms(?=.{1,1200} (?:endorse|promote) )",
            "BSD-2-Clause": r"redistribution and use in source and binary forms",
            "ISC": r"permission to use copy modify and(?: or)? distribute this software(?=.{1,200} provided that the above copyright)",
            "0BSD": r"permission to use copy modify and(?: or)? distribute this software",
            "MIT": r"permission is hereby granted free of charge(?=.{1,700} above copyright notice)",
            "MIT-0": r"permission is hereby granted free of charge",
        }.items()
    }
    near_top = 500  # Characters a title and the copyright holders take: past them, it's a text about licenses (which part has which)

    @staticmethod
    def plain(text: str) -> str:
        """Lowercase words with one space between them: no line breaks, quotes, nor Markdown"""
        return " ".join(re.findall(r"[a-z0-9]+(?:\.[0-9]+)*", text.lower()))

    @classmethod
    def identify(cls, text: str) -> str | None:
        """The one starting first in `text`"""
        words = cls.plain(text[:10_000])
        found = [(m.start(), i, spdx) for i, (spdx, pattern) in enumerate(cls.known.items()) if (m := pattern.search(words))]
        start, _, spdx = min(found, default=(0, 0, None))
        return spdx if start <= cls.near_top else None

    @classmethod
    def read_all(cls, git: Git, ref: str) -> list[License]:
        """Those of the branch `ref`, not of the working tree: another branch can be checked out, or it wasn't pulled. The
        recognized ones first."""
        found = []
        for entry in git.run("ls-tree", "-z", ref).checked().records:
            details, _, name = entry.partition("\t")
            mode, kind, oid = details.split()
            if kind == "blob" and cls.files.fullmatch(name):
                text = cls._text(git, oid)
                if mode == "120000":  # A link: its text is the path it leads to
                    text = cls._text(git, f"{ref}:{posixpath.normpath(text)}")

                found.append(cls(name, cls.identify(text)))

        return sorted(found, key=lambda one: one.id is None)

    @staticmethod
    def _text(git: Git, blob: str) -> str:
        """Empty when it can't be read: a partial clone may not have it, git would download it"""
        run = git.run("cat-file", "blob", blob, env={"GIT_NO_LAZY_FETCH": "1"})
        return run.stdout if run.ok else ""


@dataclass(frozen=True)
class Release:
    """A tag, as far as git knows: a release's name always has a number, `nightly` or `latest` only move along"""

    name: str
    date: float  # Epoch seconds

    @classmethod
    def read_all(cls, git: Git) -> list[Release]:
        """The latest first"""
        lines = git.lines("for-each-ref", "--sort=-creatordate", "--format=%(creatordate:unix)%09%(refname:strip=2)", "refs/tags")
        tags = (line.partition("\t") for line in lines)  # No date for a tag that isn't on a commit
        return [cls(name, float(date)) for date, _, name in tags if date and re.search(r"[0-9]", name)]


class State(enum.Enum):
    """Whether anyone still works on it. The report only tells when no one does."""

    ACTIVE = "active"
    INACTIVE = "inactive"  # No commit by a person in the time looked at
    ARCHIVED = "archived"


class ProjectHealth:
    """The state of a project, from its checkout as last fetched, and from its forge once `ask_forge()` ran"""

    def __init__(self, checkout: Checkout, config: MgitConfig, since: Since, offline=False):
        """`offline`: the checkout may be old, and `ask_forge()` only looks at what it answered before"""
        snapshot = self.snapshot = checkout.snapshot
        base = snapshot.refs.required_base
        self.repo: Repo | None = config.checkout_repo(checkout.path)
        self.since = since
        self.offline = offline
        self.end = snapshot.as_of or time.time()  # The last fetch, as `mgit report contributors` does: the same numbers in both
        self.start = since.start(self.end)
        self.history = History.read(checkout, Bots(config.bots))
        self.window = self.history.contributors(self.start)
        self.before: Contributors | None = None  # Over as long before, None when the project is younger than that
        self.before_start = self.start - (self.end - self.start)
        if self.start and self.history.first_commit is not None and self.history.first_commit <= self.before_start:
            self.before = self.history.contributors(self.before_start, self.start)

        self.releases = Release.read_all(checkout.git)
        self.licenses = License.read_all(checkout.git, base.refname)
        self.periods: Periods | None = None  # Of the trends, once counted
        self.trends: dict[str, Trend] = {}  # `commits`, `people`, `bots`, and `releases` when they're known
        self.forge_repo: ForgeRepo | None = None
        self.issues: IssueCounts | None = None
        self.not_there: str | None = None  # Why there's no forge to ask
        self.forge_error: ForgeError | None = None  # Why it didn't answer, or not everything

    def __repr__(self):
        return f"ProjectHealth({self.repo or self.snapshot.checkout})"

    def count_trends(self):
        """`--trend`: how many commits, people and so on in each part of the time looked at. Nothing from the forge: it would
        take a request per part, or per hundred stars.
        """
        found = self.window
        periods = self.periods = Periods.even(self.start or self.history.first_commit or 0, self.end)
        found.count_trends(periods)
        if found.trend and found.bot_trend:
            self.trends = {"commits": found.trend, "people": found.people_trend, "bots": found.bot_trend}

        if self.recent_releases is not None:
            self.trends["releases"] = periods.trend(release.date for release in self.releases if release.date >= self.start)

    def ask_forge(self, progress: Callable[[str], None] | None = None):
        """Stops at the first question without an answer, keeping what it got before. `progress`: see `Forge`"""
        if self.repo is None or self.repo.host != Forge.host:
            where = self.repo.host if self.repo else "no origin"
            self.not_there = f"{where}: whether it's archived, its stars and issues are only known for {Forge.host}"
            return

        try:
            forge = Forge(None if self.offline else Token.from_env(), cache=ForgeCache(), offline=self.offline, progress=progress)
            self.forge_repo = forge.repo(self.repo)
            if self.forge_repo.has_issues:
                self.issues = forge.issue_counts(self.forge_repo)

        except NotAsked:  # What `--offline` is for: nothing to explain
            pass

        except ForgeError as e:
            self.forge_error = e

    @property
    def state(self) -> State | None:
        """None when offline with an old fetch: commits may have come since"""
        if self.forge_repo and self.forge_repo.is_archived:
            return State.ARCHIVED

        if self.offline and not self.snapshot.is_fresh:
            return None

        return State.ACTIVE if self.window.commits else State.INACTIVE

    @cached_property
    def last_commit(self) -> float | None:
        """A person's, epoch seconds: before the time looked at when there's none in it"""
        found = self.window if self.window.people else self.history.contributors()
        return max((person.last_commit for person in found.people), default=None)

    @property
    def started(self) -> float | None:
        """Not known in a shallow clone"""
        return None if self.snapshot.is_shallow else self.history.first_commit

    @property
    def recent_releases(self) -> int | None:
        """Not known in a shallow clone without any tag: `git clone --depth` leaves them out"""
        if self.snapshot.is_shallow and not self.releases:
            return None

        return sum(release.date >= self.start for release in self.releases)

    @staticmethod
    def window_json(found: Contributors, start: float) -> JsonObject:
        return {
            "since": iso_date(start or None),
            "commit_count": found.commits,
            "bot_commit_count": found.bot_commits,
            "people_count": len(found.people),
            "wrote_half_count": found.wrote_half,
            "busiest_commit_count": found.people[0].commits if found.people else 0,
        }

    def forge_json(self) -> JsonObject:
        """The same keys whatever it answered, None for what isn't known, and `missing` says why"""
        repo, issues = self.forge_repo, self.issues
        return {
            "name": repo.name if repo else None,
            "archived": repo.is_archived if repo else None,
            "star_count": repo.stars if repo else None,
            "has_issues": repo.has_issues if repo else None,
            "issues": {"open_count": issues.open, "window_days": issues.days, "opened_count": issues.opened, "closed_count": issues.closed}
            if issues
            else None,
            "missing": self.forge_error.message if self.forge_error else self.not_there,
        }

    def trend_json(self, periods: Periods) -> JsonObject:
        releases = self.trends.get("releases")
        return self.window.trend_json(periods) | ({"releases": releases.counts} if releases else {})

    def as_json(self) -> JsonObject:
        latest = self.releases[0] if self.releases else None
        return {
            "repo": str(self.repo) if self.repo else None,
            "state": self.state.value if self.state else None,
            "as_of": iso_date(self.snapshot.as_of),
            "shallow": self.snapshot.is_shallow,
            "started": iso_date(self.started),
            "last_commit": iso_date(self.last_commit),
            "window": self.window_json(self.window, self.start),
            "before": self.window_json(self.before, self.before_start) if self.before else None,
            "release_count": self.recent_releases,
            "last_release": {"name": latest.name, "date": iso_date(latest.date)} if latest else None,
            "licenses": [{"file": one.file, "id": one.id} for one in self.licenses],
            "forge": self.forge_json(),
            **({"trend": self.trend_json(self.periods)} if self.periods else {}),
        }
