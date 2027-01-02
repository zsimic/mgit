"""`mgit report contributors`: who wrote the commits of a checkout, see docs/contributors.md

The same person commits under several names and addresses, and some authors aren't people: `Bots` tells which, `Identities`
links what's left into people.
"""

from __future__ import annotations

import math
import re
import time
import unicodedata
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, UTC
from functools import cached_property
from itertools import zip_longest
from typing import ClassVar, NamedTuple, TYPE_CHECKING

from mgit.git import CulpritError, in_parallel, MgitError
from mgit.model import one_line

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from mgit.git import JsonObject
    from mgit.model import Checkout

DAY = 24 * 60 * 60


def iso_date(epoch: float | None) -> str | None:
    """For `--json`: `2026-01-31T12:00:00Z`"""
    return None if epoch is None else f"{datetime.fromtimestamp(epoch, UTC):%Y-%m-%dT%H:%M:%SZ}"


@dataclass(frozen=True)
class Since:
    """`--since`: a duration (`90d`, `26w`, `1y`, the units ages are shown in), a date (`2026-01-31`), or `start`: all of it

    Not for git to parse: it guesses, and never fails (`90d` is 1990 to it), see `History.read()`.
    """

    units: ClassVar[dict[str, int]] = {"d": DAY, "w": 7 * DAY, "y": 365 * DAY}
    duration: int | None = None  # Seconds
    date: float | None = None  # Epoch seconds, midnight local time

    @classmethod
    def parse(cls, text: str) -> Since:
        """Raises `ValueError` for anything else, or nothing to look at (`0d`, a date to come)"""
        if text == "start":
            return cls(date=0)

        if m := re.fullmatch(r"([0-9]{1,6})([dwy])", text):
            if duration := int(m[1]) * cls.units[m[2]]:
                return cls(duration=duration)

        elif re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
            date = datetime.fromisoformat(text).astimezone().timestamp()
            if date < time.time():
                return cls(date=date)

        raise ValueError(text)

    @property
    def length(self) -> str | None:
        """The duration in the largest unit it's a whole number of: `90d`, `1y`, None for a date"""
        if self.duration:
            unit, size = next((unit, size) for unit, size in reversed(self.units.items()) if self.duration % size == 0)
            return f"{self.duration // size}{unit}"

    def start(self, end: float) -> float:
        """Where the window starts, epoch seconds: a duration counts back from `end`"""
        if self.date is not None and self.date > end:
            raise MgitError(f"--since is after the last fetch ({iso_date(end)}). Fetch again or choose an earlier date.")

        return self.date if self.date is not None else max(0, end - (self.duration or 0))


@dataclass(frozen=True)
class Author:
    """A name and address commits were made with, `.mailmap` applied: one person can have several"""

    name: str
    address: str

    # Private addresses: `<id>+<login>@` on GitHub, `<id>-<login>@` on a GitLab, only `<login>@` for the older ones
    noreply: ClassVar = re.compile(
        r"(?:(?P<id>[0-9]+)\+)?(?P<login>[^@+]+)@users\.noreply\.github\.com"
        r"|(?:(?P<gitlab_id>[0-9]+)-)?(?P<gitlab_login>[^@+]+)@users\.noreply\.(?P<gitlab>(?!github\.com$)[^@]+)",
        re.IGNORECASE,
    )

    # No one in particular: tutorials, git with nothing configured, imported histories. Two people can share these
    nobody_names: ClassVar = frozenset(
        {
            "(no author)",
            "first last",
            "firstname lastname",
            "john doe",
            "test user",
            "unknown author",
            "your full name",
            "your name",
        }
    )
    nobody_addresses: ClassVar = frozenset(
        {
            "email@example.com",
            "me@example.com",
            "name@example.com",
            "test@example.com",
            "test@test.com",
            "user@example.com",
            "you@email.com",
            "you@example.com",
            "your.email@example.com",
            "your@email.com",
            "your_email@example.com",
        }
    )
    nobody_domains: ClassVar = re.compile(r"localhost|none|.*\.(?:local|localdomain|localhost|\(none\))", re.IGNORECASE)

    # Before the `@`, what the address is for, not who has it
    roles: ClassVar = frozenset({"admin", "contact", "dev", "git", "github", "hello", "hi", "info", "mail", "me", "root", "test", "user"})

    made_up: ClassVar = re.compile(r"(?=.{5})(?=.*[^\W\d_])(?:.*[a-z][A-Z]|.*[0-9]).*")  # `AlCalzone`, `trag1c`: no one else's by chance

    @cached_property
    def login(self) -> str | None:
        """Login on the forge, when the address is one of its private ones"""
        m = self.noreply.fullmatch(self.address)
        return (m["login"] or m["gitlab_login"]).lower() if m else None

    @cached_property
    def account(self) -> tuple[str, str, str] | None:
        """The forge's number for the account, in most private addresses: it stays when the login changes"""
        m = self.noreply.fullmatch(self.address)
        number = m and (m["id"] or m["gitlab_id"])
        return ("account", (m["gitlab"] or "github.com").lower(), number) if m and number else None

    @cached_property
    def handle(self) -> str:
        """What names them in the address: the login, else what's before the `@`"""
        return self.login or self.address.partition("@")[0].lower()

    @cached_property
    def contact(self) -> tuple[str, str] | None:
        """What the address says of who it is: a forge login, or the address itself. None for no one's, or not an address."""
        if self.login:
            return "login", self.login

        address = self.address.lower()
        local, _, domain = address.rpartition("@")
        if not local or not domain or " " in address or address in self.nobody_addresses or self.nobody_domains.fullmatch(domain):
            return None

        return "address", address

    @cached_property
    def plain_name(self) -> str:
        """The name to compare: case, accents and extra spaces aside. Empty for no one's, or an address given as the name."""
        letters = unicodedata.normalize("NFKD", self.name.casefold())
        name = " ".join("".join(c for c in letters if not unicodedata.combining(c)).split())
        return "" if "@" in name or name in self.nobody_names else name


class Agents:
    """Coding agents, told by how they sign: a forge login, else an address. Not by name, Claude and Devin are people's too."""

    # No domain on its own: people work at anthropic.com and openai.com
    known: ClassVar[dict[str, re.Pattern[str]]] = {
        name: re.compile(pattern, re.IGNORECASE)
        for name, pattern in {
            "Aider": r"(?:aider|noreply)@aider\.chat",
            "Amp": r"amp@ampcode\.com",
            "Claude": r"claude(?:\[bot\])?|(?:noreply|claude(?:-[^@]+)?)@anthropic\.(?:com|ai)|claude-bot@bun\.sh",
            "CodeRabbit": r"coderabbitai\[bot\]|noreply@coderabbit\.ai",
            "Codex": r"chatgpt-codex-connector\[bot\]|(?:noreply|codex|gpt-[^@]+)@openai\.com",
            "Copilot": r"copilot(?:-swe-agent\[bot\])?|copilot@github\.com",  # The login goes with several ids
            "Cursor": r"cursor\[bot\]|(?:cursoragent|cursor|composer)@cursor\.com",
            "Devin": r"devin-ai-integration\[bot\]|noreply@cognition\.ai",
            "Gemini": r"gemini-code-assist(?:\[bot\])?|noreply@google\.com",
            "Jules": r"google-labs-jules\[bot\]",
            "Junie": r"junie@jetbrains\.com|noreply@jb\.gg",
            "OpenCode": r"opencode(?:@.*)?",
            "robobun": r"robobun(?:@.*)?",
        }.items()
    }
    word = re.compile("|".join(known), re.IGNORECASE)  # In `Assisted-by: Claude Code (Opus)`
    names: ClassVar[dict[str, str]] = {name.lower(): name for name in known}
    other = "other"
    trailers = ("Co-authored-by", "Assisted-by")
    signature = re.compile(r"\s*(.*?)\s*<([^>]*)>\s*")  # Name, address

    @classmethod
    def named(cls, author: Author) -> str | None:
        signed = author.login or author.address
        return next((name for name, pattern in cls.known.items() if pattern.fullmatch(signed)), None)

    @classmethod
    def in_trailers(cls, trailers: Iterable[str]) -> set[str]:
        """Those a commit's `trailers` (`Co-authored-by: Claude <noreply@anthropic.com>`) give credit to, once each"""
        found: set[str | None] = set()
        for trailer in trailers:
            key, _, value = trailer.partition(":")
            m = cls.signature.fullmatch(value)
            name = cls.named(Author(m[1], m[2])) if m else None
            if not name and key.strip().lower() == "assisted-by" and value.strip():  # Free text, only used for agents
                word = cls.word.search(value)
                name = cls.names[word[0].lower()] if word else cls.other

            found.add(name)

        return {name for name in found if name}


@dataclass(frozen=True)
class Lines:
    """Added and removed by commits, a changed line counts as both"""

    added: int = 0
    removed: int = 0

    def __add__(self, other: Lines) -> Lines:
        return Lines(self.added + other.added, self.removed + other.removed)

    def as_json(self, prefix="") -> JsonObject:
        return {f"{prefix}added_line_count": self.added, f"{prefix}removed_line_count": self.removed}


class Credit(NamedTuple):
    """Who a commit is from: its author, and the coding agents that signed it too (`--agents`)"""

    author: Author
    agents: frozenset[str] = frozenset()


@dataclass(frozen=True)
class CommitStats:
    """What there is to say about some commits, None: not counted"""

    commits: int = 0
    last_commit: float = 0  # Epoch seconds
    lines: Lines | None = None  # See `Contributors.count_lines()`
    trend: Trend | None = None  # See `Contributors.count_trends()`

    def __add__(self, other: CommitStats) -> CommitStats:
        lines = self.lines + other.lines if self.lines and other.lines else self.lines or other.lines
        trend = self.trend + other.trend if self.trend and other.trend else self.trend or other.trend
        return CommitStats(self.commits + other.commits, max(self.last_commit, other.last_commit), lines, trend)

    def lines_json(self, prefix="") -> JsonObject:
        return self.lines.as_json(prefix) if self.lines else {}


@dataclass(frozen=True)
class AgentUse:
    """`--agents`: what coding agents signed, all together and each: a commit can have several"""

    total: CommitStats = CommitStats()
    by_agent: dict[str, CommitStats] = field(default_factory=dict)

    @classmethod
    def of(cls, agents: Iterable[str], signed: CommitStats) -> AgentUse:
        return cls(signed, dict.fromkeys(agents, signed))

    def __add__(self, other: AgentUse) -> AgentUse:
        by_agent = dict(self.by_agent)
        for name, signed in other.by_agent.items():
            by_agent[name] = by_agent.get(name, CommitStats()) + signed

        return AgentUse(self.total + other.total, by_agent)

    @property
    def ranked(self) -> list[tuple[str, CommitStats]]:
        """Those with the most commits first"""
        return sorted(self.by_agent.items(), key=lambda item: (-item[1].commits, item[0]))

    def as_json(self, people: Counter[str] | None = None) -> JsonObject:
        """`people`: how many use each. The trend of them all goes with the one of the commits they're part of"""
        agents: list[JsonObject] = []
        for name, signed in self.ranked:
            agent: JsonObject = {"name": name, "commit_count": signed.commits, "last_commit": iso_date(signed.last_commit)}
            agent |= signed.lines_json() | trend_json(commits=signed.trend)
            if people is not None:
                agent["people_count"] = people[name]

            agents.append(agent)

        return {"agent_commit_count": self.total.commits, **self.total.lines_json("agent_"), "agents": agents}


class Bots:
    """Which authors aren't people: the ones named so, the known ones, and those of the config (`[bots]`)"""

    # Without GitHub's `[bot]`, besides `Agents`
    known_addresses = frozenset({"action@github.com", "actions@github.com", "github-actions@github.com"})
    known_names = frozenset(
        {
            "dependabot",
            "dependabot-preview",
            "fossabot",
            "github action",
            "github actions",
            "github-actions",
            "giteabot",
            "renovate",
            "robobun",  # Bun's coding agent, whatever the address
        }
    )

    word = re.compile(r"(?:.*[\s_-])?bot", re.IGNORECASE)  # `StepSecurity Bot`, `logistic-bot`: Cabot and Rabot are surnames
    camel_case = re.compile(r".*[a-z0-9]Bot")  # `BrewTestBot`
    machine = re.compile(r".*[\s_-](?:(?i:agent|automator|robot)|CI)")  # `Travis CI`, names only: `robot@` can be a person's

    def __init__(self, patterns: Iterable[re.Pattern[str]] = ()):
        self.patterns = tuple(patterns)  # Each to match a whole name, or a whole address

    def __contains__(self, author: Author) -> bool:
        name, address = author.name.strip(), author.address.lower()
        if "[bot]" in name.lower() or "[bot]" in address:
            return True

        if address in self.known_addresses or name.lower() in self.known_names or Agents.named(author):
            return True

        if self.word.fullmatch(author.handle) or any(r.fullmatch(name) for r in (self.word, self.camel_case, self.machine)):
            return True

        if name.lower().endswith("bot") and name.lower() == author.handle:  # `ansibot <ansibot@...>`
            return True

        return any(pattern.fullmatch(name) or pattern.fullmatch(author.address) for pattern in self.patterns)


class Periods:
    """Back to back, each from its start to the next one's, the last one still open"""

    def __init__(self, starts: list[float]):
        """`starts`: epoch seconds, sorted"""
        self.starts = starts

    @classmethod
    def even(cls, start: float, end: float, count: int = 12) -> Periods:
        return cls([start + i * (end - start) / count for i in range(count)])

    def trend(self, times: Iterable[float]) -> Trend:
        """How many of `times` in each period, those before the first one are counted in it"""
        counts = [0] * len(self.starts)
        for when in times:
            counts[max(0, bisect_right(self.starts, when) - 1)] += 1

        return Trend(tuple(counts))


@dataclass(frozen=True)
class Trend:
    """Commits in each of some `Periods`"""

    counts: tuple[int, ...] = ()

    def __add__(self, other: Trend) -> Trend:
        return Trend(tuple(a + b for a, b in zip_longest(self.counts, other.counts, fillvalue=0)))


def trend_json(**counted: Trend | None) -> JsonObject:
    """`{"trend": {"commits": [0, 2, ...]}}`, of what was `counted`: the same wherever there's a trend. Nothing without `--trend`"""
    trends = {what: trend.counts for what, trend in counted.items() if trend}
    return {"trend": trends} if trends else {}


class LineCounter:
    """`--lines`: the lines added and removed, by who is credited for them, in files people write, see docs/contributors.md#--lines"""

    chunk = 400  # Commits per `git log`
    workers = 6  # At once: they're busy computing, not waiting

    lock_files = re.compile(
        r"(?:.*/)?(?:[^/]+\.(?:lock|lockfile|min\.js|min\.css)|(?:package-lock|npm-shrinkwrap|packages\.lock)\.json|pnpm-lock\.yaml|go\.sum)",
        re.IGNORECASE,
    )
    vendored = re.compile(r"(?:.*/)?(?:_?vendor|vendored|node_modules|third[_-]party)/.*", re.IGNORECASE | re.DOTALL)
    attributes = ("linguist-generated", "linguist-vendored")  # What GitHub leaves out of its statistics

    def __init__(self, checkout: Checkout, source: str):
        """`source`: the branch to read `.gitattributes` from"""
        if checkout.snapshot.is_partial:
            raise CulpritError("", checkout.path, " is a partial clone: git would download every version of every file for --lines")

        self.checkout = checkout
        self.source = source

    def by_credit(self, commits: dict[str, Credit]) -> dict[Credit, Lines]:
        """`commits`: who each is from, by hash"""
        shallow = self.checkout.snapshot.shallow_commits
        hashes = [commit for commit in commits if commit not in shallow]
        chunks = [hashes[i : i + self.chunk] for i in range(0, len(hashes), self.chunk)]
        changes: defaultdict[tuple[str, Credit], Lines] = defaultdict(Lines)  # By path
        for _, counted in in_parallel(lambda chunk: self._changes(chunk, commits), chunks, self.workers):
            for key, lines in counted.items():
                changes[key] += lines

        skipped = self._not_written({path for path, _ in changes})
        result: defaultdict[Credit, Lines] = defaultdict(Lines)
        for (path, credit), lines in changes.items():
            if path not in skipped:
                result[credit] += lines

        return result

    def _changes(self, hashes: list[str], commits: dict[str, Credit]) -> dict[tuple[str, Credit], Lines]:
        """Runs in a worker thread. A file moved counts for the lines changed on the way (`-M`), whatever the git config."""
        diff = ("--numstat", "-M", "--no-ext-diff", "--no-textconv")
        args = ("-c", "log.showRoot=true", "log", "--no-walk=unsorted", "--stdin", "-z", *diff, "--no-show-signature", "--format=%x01%H")
        records = iter(self.checkout.git.run(*args, stdin="\n".join(hashes)).checked().records)
        found: defaultdict[tuple[str, Credit], Lines] = defaultdict(Lines)
        credit = None
        for record in records:
            if record.startswith("\x01"):
                credit = commits[record[1:]]
                continue

            added, removed, path = record.split("\t", 2)
            if not path:  # Moved: the old path, then the new one, come next
                next(records)
                path = next(records)

            if credit and added != "-":  # `-` for a binary file
                found[path, credit] += Lines(int(added), int(removed))

        return found

    def _not_written(self, paths: set[str]) -> set[str]:
        """The paths of generated and vendored files: as `.gitattributes` says, else by their usual names"""
        result = {path for path in paths if self.lock_files.fullmatch(path) or self.vendored.fullmatch(path)}
        if not paths:
            return result

        stdin = "\0".join(sorted(paths))  # Folder by folder: git reads each one's `.gitattributes` again when coming back to it
        args = ("check-attr", "--stdin", "-z")
        run = self.checkout.git.run(*args, f"--source={self.source}", *self.attributes, stdin=stdin)
        if not run.ok:  # Before git 2.40: as of the branch checked out
            run = self.checkout.git.run(*args, *self.attributes, stdin=stdin).checked()

        fields = run.stdout.split("\0")
        verdicts: defaultdict[str, set[str]] = defaultdict(set)
        for path, value in zip(fields[::3], fields[2::3], strict=False):  # Path, attribute, value
            verdicts[path].add(value)

        for path, values in verdicts.items():
            if values & {"set", "true"}:
                result.add(path)

            elif values & {"unset", "false"}:  # `vendor/** -linguist-vendored`: theirs after all
                result.discard(path)

        return result


class Contributor:
    """One person (or bot): the authors they committed as, and how much"""

    address_as_name = re.compile(r"([^\s<>@]+)@[^\s<>@]+")

    def __init__(self, is_bot=False) -> None:
        self.is_bot = is_bot
        self.id = ""  # No one else's in the report, see `Contributors.set_ids()`
        self.authors: Counter[Author] = Counter()  # Commits made as each
        self.logins: Counter[str] = Counter()  # Forge logins, also by commits: only those surely theirs
        self.last_commit = 0.0  # Epoch seconds
        self.lines: Lines | None = None  # Once counted, see `Contributors.count_lines()`
        self.trend: Trend | None = None  # Same, see `Contributors.count_trends()`
        self.agents: AgentUse | None = None  # `--agents`, people only

    def __repr__(self):
        return f"Contributor({self.name}, {self.commits} commits)"

    def as_json(self, with_emails=False) -> JsonObject:
        """For `--json`: no address in it, only how many, unless `with_emails`: also the way to see why they were linked"""
        result: JsonObject = {
            "id": self.id,
            "name": self.name,
            "commit_count": self.commits,
            "last_commit": iso_date(self.last_commit),
            "names": self.by_commits(self.names),
            "logins": self.by_commits(self.logins),
            "address_count": len({author.address.lower() for author in self.authors if author.address}),
        }
        if self.lines:
            result |= self.lines.as_json()

        result |= trend_json(commits=self.trend, agents=self.agents.total.trend if self.agents else None)
        if self.agents:
            result |= self.agents.as_json()

        if with_emails:
            authors = self.authors.most_common()
            result["authors"] = [{"name": author.name, "address": author.address, "commit_count": n} for author, n in authors]

        return result

    def add(self, author: Author, commits: int, last_commit: float, own_contact: bool):
        """`own_contact`: False when the address isn't surely theirs (a slip, a shared one)"""
        self.authors[author] += commits
        self.last_commit = max(self.last_commit, last_commit)
        if own_contact and author.login:
            self.logins[author.login] += commits

    @staticmethod
    def by_commits(counts: Counter[str]) -> list[str]:
        return sorted(counts, key=lambda text: (-counts[text], text))

    @classmethod
    def shown_name(cls, author: Author) -> str:
        """On one line, and never an address: what's before the `@` when it's given as the name, or there's no name"""
        return cls.address_as_name.sub(r"\1", one_line(author.name).strip()) or one_line(author.handle).strip() or "unknown"

    @cached_property
    def commits(self) -> int:
        return self.authors.total()

    @cached_property
    def names(self) -> Counter[str]:
        """Commits made under each name"""
        names: Counter[str] = Counter()
        for author, commits in self.authors.items():
            names[self.shown_name(author)] += commits

        return names

    @cached_property
    def name(self) -> str:
        """The name most used, a full one if they ever gave it: `David Peter` over `sharkdp`. Not for bots, known by their own."""
        full_names = {self.shown_name(author) for author in self.authors if " " in author.plain_name and not self.is_bot}
        names = self.by_commits(self.names)
        return next((name for name in names if name in full_names), names[0])


class Identities:
    """Authors linked into people: those with the same address, forge account or login, or the same full name, and so on from
    link to link. One wrong link merges two people and all their commits, so some don't count, see docs/who-is-who.md.
    """

    shared_by = 3  # Names with nothing in common on one address: a team's, a mailing list. Two can be one person, renamed
    shared_by_any = 6  # The same with names of one word too, one person can have a few: 4 at most in 43 repos, a placeholder had 14
    stray = 5  # A name and address seen together that many times less than each with others: a slip, in one commit or two

    def __init__(self, commits: Counter[Author], any_name=False):
        """`any_name`: names of one word link too (a bot's name is its own, `root` or `alex` say too little)"""
        self.commits = commits
        self.any_name = any_name
        # Logins that say who it is wherever they're seen, as a name or before the `@`: not `tomer`, with a `Tomer Cohen` around
        in_full_names = {word for author in commits if " " in author.plain_name for word in self.words(author.plain_name)}
        self.logins = {author.login for author in commits if author.login} - Author.roles - in_full_names
        self.names: defaultdict[tuple[str, str], Counter[str]] = defaultdict(Counter)  # Full ones by contact, how often each goes with it
        self.contacts: defaultdict[str, Counter[tuple[str, str]]] = defaultdict(Counter)  # The other way around, for any name that links
        for author, count in commits.items():
            if author.contact and self.links_by_name(author):
                self.contacts[author.plain_name][author.contact] += count
                if self.any_name or " " in author.plain_name:
                    self.names[author.contact][author.plain_name] += count

        any_names: defaultdict[tuple[str, str], set[str]] = defaultdict(set)
        for author in commits:
            if author.contact and author.plain_name:
                any_names[author.contact].add(author.plain_name)

        self.shared = {contact for contact, names in self.names.items() if self.unrelated(names) >= self.shared_by}
        self.shared |= {contact for contact, names in any_names.items() if self.unrelated(names) >= self.shared_by_any}
        self.same = self.with_logins()  # Names and addresses that go with a login
        self._parents: dict[object, object] = {}  # Author or link -> another one of the same person, itself for one of them

    def links_by_name(self, author: Author) -> bool:
        """Whether the name says who it is: a full one, someone's login (`johnthagen`), or one word with a digit or capital in it"""
        name = author.plain_name
        return bool(name) and (self.any_name or " " in name or name in self.logins or bool(author.made_up.fullmatch(author.name.strip())))

    def with_logins(self) -> set[tuple[object, tuple[str, str]]]:
        """A login used as a name, or before the `@` of another address: the same person, unless full names there and on the login
        have no word in common. Those full names count for the login too: they tell who's a stray on it.
        """
        full_names = {contact: [name for name in names if " " in name] for contact, names in self.names.items()}
        claims: defaultdict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
        same: set[tuple[object, tuple[str, str]]] = set()
        for author in self.commits:
            here = full_names.get(author.contact, []) if author.contact else []
            for handle, node in ((author.plain_name, author.plain_name), (author.handle, author.contact)):
                login = ("login", handle)
                if handle not in self.logins or not node or login == author.contact:
                    continue

                if author.contact:
                    claims[login].add(author.contact)

                there = full_names.get(login, [])
                if not here or not there or any(self.words(a) & self.words(b) for a in here for b in there):
                    same.add((node, login))

        found = {contact: Counter(names) for contact, names in self.names.items()}
        for login, contacts in claims.items():
            for contact in contacts:
                self.names[login].update(found.get(contact, {}))

        return same

    @staticmethod
    def words(name: str) -> set[str]:
        return {word for word in re.findall(r"\w+", name) if len(word) > 1}

    @classmethod
    def unrelated(cls, names: Iterable[str]) -> int:
        """How many groups `names` make, those with a word in common together: `Jane Doe` and `Jane Roe` are one"""
        groups: list[set[str]] = []
        for name in names:
            words = cls.words(name)
            related = [group for group in groups if group & words]
            groups = [group for group in groups if not group & words]
            groups.append(words.union(*related))

        return len(groups)

    def is_stray(self, author: Author) -> bool:
        """Someone's name on someone else's address, once or twice: both usually go with others"""
        if not author.contact or not self.links_by_name(author) or author.plain_name == author.login:
            return False

        together = self.contacts[author.plain_name][author.contact]
        words = self.words(author.plain_name)
        others = max((n for name, n in self.names[author.contact].items() if not words & self.words(name)), default=0)
        elsewhere = max((n for contact, n in self.contacts[author.plain_name].items() if contact != author.contact), default=0)
        return min(others, elsewhere) >= self.stray * together

    def _root(self, node: object) -> object:
        self._parents.setdefault(node, node)
        while (parent := self._parents[node]) != node:
            self._parents[node] = self._parents[parent]  # Halves the path for the next time
            node = parent

        return node

    def _link(self, one: object, other: object):
        self._parents[self._root(other)] = self._root(one)

    def people(self, last_commits: dict[Author, float]) -> list[Contributor]:
        """Those with the most commits first"""
        own_contact = {a for a in self.commits if a.contact and a.contact not in self.shared and not self.is_stray(a)}
        for author in self.commits:
            if author in own_contact:
                self._link(author, author.contact)
                if author.account:
                    self._link(author, author.account)

            if self.links_by_name(author):
                self._link(author, author.plain_name)

        for node, login in self.same:
            if node not in self.shared and login not in self.shared:
                self._link(node, login)

        people: defaultdict[object, Contributor] = defaultdict(lambda: Contributor(is_bot=self.any_name))
        for author, count in self.commits.items():
            people[self._root(author)].add(author, count, last_commits[author], author in own_contact)

        return sorted(people.values(), key=lambda person: (-person.commits, person.name))


class History:
    """The commits of a checkout's default branch, merges left out: one `git log` reads them all, to look at one window or more"""

    def __init__(self, records: list[str], bots: Bots, with_agents=False):
        """`records`: see `Contributors`"""
        self.records = records
        self.bots = bots
        self.with_agents = with_agents

    def __repr__(self):
        return f"History({len(self.records)} commits)"

    @classmethod
    def read(cls, checkout: Checkout, bots: Bots, agents=False) -> History:
        """As of the last fetch"""
        base = checkout.snapshot.refs.required_base
        # git reads `.mailmap` from the branch checked out: the default branch's too
        mailmap = f"mailmap.blob={base.refname}:.mailmap"
        # No `--since`: git stops at the first older commit, one with a wrong date would hide all those before it
        fields = "%H%x09%ct%x09%aE%x09%aN"
        if agents:
            keys = ",".join(f"key={key}" for key in Agents.trailers)
            fields += f"%x01%(trailers:{keys},unfold,separator=%x01)"

        args = ("log", "-z", "--no-merges", "--no-show-signature", f"--format={fields}", base.refname, "--")
        return cls(checkout.git.run("-c", mailmap, *args).checked().records, bots, with_agents=agents)

    @cached_property
    def first_commit(self) -> float | None:
        """Epoch seconds, None without any commit"""
        return min((float(record.split("\t", 2)[1]) for record in self.records), default=None)

    def contributors(self, start: float = 0, end: float = math.inf) -> Contributors:
        """Of the commits from `start` to `end`, epoch seconds"""
        return Contributors(self.records, self.bots, start, end, with_agents=self.with_agents)


class Contributors:
    """Who wrote the commits of a checkout's default branch, merges left out: people, and bots apart"""

    def __init__(self, records: Iterable[str], bots: Bots, start: float = 0, end: float = math.inf, with_agents=False):
        """`records`: `git log` entries, hash, committer date, author address and name, tab separated; those before `start`, or
        from `end` on (epoch seconds), are left out. `with_agents`: the trailers naming agents come after the name, each after
        a `\\x01`.
        """
        agents: defaultdict[Author, AgentUse] = defaultdict(AgentUse)
        self.credits: dict[str, Credit] = {}  # Of each commit, by hash
        self.commit_times: defaultdict[Credit, list[float]] = defaultdict(list)  # Epoch seconds
        commits: tuple[Counter[Author], Counter[Author]] = Counter(), Counter()  # People's, bots'
        last_commits: dict[Author, float] = {}
        verdicts: dict[Author, bool] = {}
        self.first_commit: float | None = None  # People's or not, epoch seconds
        for record in records:
            commit, committed, address, name = record.split("\t", 3)  # Name last: it may hold tabs
            trailers: list[str] = []
            if with_agents:
                name, *trailers = name.split("\x01")

            committed_at = float(committed)
            if not start <= committed_at < end:
                continue

            author = Author(name, address)
            if author not in verdicts:
                verdicts[author] = author in bots

            self.credits[commit] = credit = Credit(author, frozenset(Agents.in_trailers(trailers)))
            self.commit_times[credit].append(committed_at)
            if credit.agents:
                agents[author] += AgentUse.of(credit.agents, CommitStats(1, committed_at))

            commits[verdicts[author]][author] += 1
            last_commits[author] = max(last_commits.get(author, 0), committed_at)
            self.first_commit = min(self.first_commit or committed_at, committed_at)

        self.people = Identities(commits[False]).people(last_commits)
        self.bots = Identities(commits[True], any_name=True).people(last_commits)
        self.commits = commits[False].total()  # People's only
        self.bot_commits = commits[True].total()
        self.lines: Lines | None = None  # People's only, once counted
        self.bot_lines: Lines | None = None
        self.periods: Periods | None = None  # Of the trends, once counted
        self.trend: Trend | None = None  # People's only
        self.bot_trend: Trend | None = None
        self.agents: AgentUse | None = None  # People's only
        if with_agents:
            self.add_agents(agents)

        self.set_ids()

    def __repr__(self):
        return f"Contributors({self.commits} commits, {len(self.people)} people, {len(self.bots)} bots)"

    def set_ids(self):
        """The login most used, else the name, `Alex#2` for the second one: logins first, no one else gets theirs"""
        taken: set[str] = set()
        for who in sorted([*self.people, *self.bots], key=lambda who: not who.logins):
            wanted = who.by_commits(who.logins)[0] if who.logins else who.name
            who.id = wanted
            count = 1
            while who.id in taken:
                count += 1
                who.id = f"{wanted}#{count}"

            taken.add(who.id)

    def count_lines(self, counter: LineCounter):
        """`--lines`: how many each one added and removed, takes a few seconds on a long history"""
        counted = counter.by_credit(self.credits)
        stats = {credit: CommitStats(lines=counted.get(credit, Lines())) for credit in self.commit_times}
        by_author = self.credited(stats, CommitStats(lines=Lines()))
        for who in (*self.people, *self.bots):
            who.lines = sum((by_author[author].lines or Lines() for author in who.authors), Lines())

        self.lines = sum((who.lines or Lines() for who in self.people), Lines())
        self.bot_lines = sum((who.lines or Lines() for who in self.bots), Lines())

    def count_trends(self, periods: Periods):
        """`--trend`: how many commits in each period"""
        none = periods.trend(())  # A count for each period, even when there's no one
        stats = {credit: CommitStats(trend=periods.trend(times)) for credit, times in self.commit_times.items()}
        by_author = self.credited(stats, CommitStats(trend=none))
        for who in (*self.people, *self.bots):
            who.trend = sum((by_author[author].trend or Trend() for author in who.authors), Trend())

        self.periods = periods
        self.trend = sum((who.trend or Trend() for who in self.people), none)
        self.bot_trend = sum((who.trend or Trend() for who in self.bots), none)

    @property
    def people_trend(self) -> Trend:
        """How many people made commits in each period, once `count_trends()` ran"""
        trends = [who.trend.counts for who in self.people if who.trend]
        return Trend(tuple(sum(map(bool, counts)) for counts in zip(*trends, strict=True))) if trends else self.trend or Trend()

    def credited(self, counted: Mapping[Credit, CommitStats], empty: CommitStats) -> dict[Author, CommitStats]:
        """What was `counted`, by author, also added to what agents signed"""
        by_author: defaultdict[Author, CommitStats] = defaultdict(CommitStats)
        agents: defaultdict[Author, AgentUse] = defaultdict(AgentUse)
        for credit, tally in counted.items():
            by_author[credit.author] += tally
            if credit.agents:
                agents[credit.author] += AgentUse.of(credit.agents, tally)

        if self.agents:
            self.add_agents(agents, empty)

        return by_author

    def add_agents(self, by_author: Mapping[Author, AgentUse], empty: CommitStats = CommitStats()):
        """`--agents`: include zeroes for counts requested even when no agent signed a commit."""
        zero = AgentUse(empty)
        total = (self.agents or AgentUse()) + zero
        for person in self.people:
            signed = sum((by_author[author] for author in person.authors if author in by_author), zero)
            person.agents = person.agents + signed if person.agents else signed
            total += signed

        self.agents = total

    @property
    def agent_people(self) -> Counter[str]:
        """How many people use each agent"""
        return Counter(name for person in self.people if person.agents for name in person.agents.by_agent)

    @classmethod
    def read(cls, checkout: Checkout, bots: Bots, start: float | None = None, lines=False, agents=False) -> Contributors:
        """From the default branch, as of the last fetch: the commits since `start` (epoch seconds), all by default"""
        base = checkout.snapshot.refs.required_base
        counter = LineCounter(checkout, base.refname) if lines else None  # First: it can refuse
        found = History.read(checkout, bots, agents).contributors(start or 0)
        if counter:
            found.count_lines(counter)

        return found

    def trend_json(self, periods: Periods) -> JsonObject:
        """Once `count_trends()` ran: when each of the `periods` starts, and what there was in it"""
        agents = self.agents.total.trend if self.agents else None
        counted = {"commits": self.trend, "people": self.people_trend, "bots": self.bot_trend, "agents": agents}
        starts = [iso_date(start) for start in periods.starts]
        return {"starts": starts, **{what: trend.counts for what, trend in counted.items() if trend}}

    def as_json(self, with_emails=False) -> JsonObject:
        """For `--json`: everyone, bots included, nothing cut"""
        lines = self.lines.as_json() | self.bot_lines.as_json("bot_") if self.lines and self.bot_lines else {}
        return {
            "commit_count": self.commits,
            "bot_commit_count": self.bot_commits,
            **lines,
            **({"trend": self.trend_json(self.periods)} if self.periods else {}),
            **(self.agents.as_json(self.agent_people) if self.agents else {}),
            "first_commit": iso_date(self.first_commit),
            "wrote_half_count": self.wrote_half,
            "people": [person.as_json(with_emails) for person in self.people],
            "bots": [bot.as_json(with_emails) for bot in self.bots],
        }

    @property
    def wrote_half(self) -> int:
        """How many people, the busiest first, it takes to reach half of the commits: the "bus factor" """
        reached = 0
        for count, person in enumerate(self.people, start=1):
            reached += person.commits
            if reached * 2 >= self.commits:
                return count

        return 0
