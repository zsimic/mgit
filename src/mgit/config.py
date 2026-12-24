"""The config file, and what its tables describe: hosts, clone rules, placeholders, bots, see docs/config.md

Below the model: it knows of folders and URLs, and asks git no more than a checkout's remotes.
"""

from __future__ import annotations

import contextlib
import errno
import itertools
import json
import os
import re
import shlex
import subprocess
import threading
import tomllib
from pathlib import Path
from typing import ClassVar, TYPE_CHECKING

from mgit.git import CulpritError, Git, LOG, MgitError, required, short_path

if TYPE_CHECKING:
    from collections.abc import Iterator

CONFIG_DOCS = "https://zsimic.github.io/mgit/config/"  # The user guide's page, from guide/config.md
BUILTIN_ALIASES = {  # Well-known other names of public hosts, on top of the config's, see docs/config.md#hosts
    "github.com": ["sourcegraph.com/github.com", "sourcegraph.com/r/github.com"],
    "gitlab.com": ["sourcegraph.com/gitlab.com", "sourcegraph.com/r/gitlab.com"],
}
RE_PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
RE_SHORT_NAME = re.compile(r"~?\w[\w-]*(/[\w.~-]+)*/?|\w[\w.~-]*/?")  # `web/kit` (a dot in `web` makes it a host), `runez`, `my.site`
RE_SCP_LIKE = re.compile(r"^(?:[^@/]+@)?([^:/]+):(.*)$")  # `git@host:owner/repo`, how ssh clone URLs are often written
COMMAND_TIMEOUT = 10  # Seconds a placeholder's command has to answer for one repo
GIVE_UP_AFTER = 3  # A placeholder's command failing that many times first, never working: it's broken
NAME_MAX = 255  # Characters a folder's name can have, on all usual disks
RE_VALUE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")  # A value a placeholder's command may give: a plain folder name


def clipped(text: str, width=40) -> str:
    """`text` on one line, short enough to be shown in an error: anything can be pasted"""
    text = " ".join(text.split())
    return text if len(text) <= width else f"{text[: width - 1]}…"


def is_too_long(path: Path) -> bool:
    """Whether `path` is too long to exist: anything can be pasted. To check before looking for what the user gave: up to
    Python 3.13, `Path.exists()` and the like raise for such a path
    """
    if any(len(part) > NAME_MAX for part in path.parts):
        return True

    try:
        path.stat()
        return False

    except OSError as e:  # The whole path can be too long too, or a name once encoded: the OS knows
        return e.errno == errno.ENAMETOOLONG


def part_regex(part: str) -> re.Pattern[str]:
    """Regex for one level of a rule's folder: its placeholders match anything"""
    return re.compile(".+".join(re.escape(literal) for literal in RE_PLACEHOLDER.split(part)[::2]))


def starter_config(link: str | None) -> str:
    """A first `[clone]` rule, for the host of `link` when it has one (github.com otherwise): shown when there's no config"""
    host = "github.com"
    if link and not RE_SHORT_NAME.fullmatch(link.strip()):
        with contextlib.suppress(MgitError):
            host = clipped(link_segments(link)[0], 100)

    return f'[clone]\n"~/src/{{owner}}/{{name}}" = "{host}/{{owner}}/{{name}}"'


class NoConfigError(MgitError):
    """No config file at `path`: the message suggests a first rule to paste (`starter`), `render.problem()` colors it"""

    def __init__(self, path: Path, starter: str):
        self.path = path
        self.starter = starter
        example = "\n".join(f"  {line}" for line in starter.splitlines())
        super().__init__(f"No config file {short_path(path)}: it says where repos go, for example:\n\n{example}\n\nMore in {CONFIG_DOCS}")


def link_segments(text: str) -> list[str]:
    """`text` (a web link, a clone URL) as `[host, *path]`: no scheme, user, port, query, fragment, nor `.git` suffix
    Cut at `/-/`, where GitLab and code search web paths go past the repo, and `@rev` (code search links at a revision:
    `psf/requests@v2.31.0`) dropped, `@` being in no owner or repo name.
    """
    given, text = text, re.split(r"[?#]", text.strip(), maxsplit=1)[0]
    if "://" in text:
        authority, _, path = text.partition("://")[2].partition("/")
        host = authority.rpartition("@")[2].partition(":")[0]

    elif m := RE_SCP_LIKE.match(text):
        host, path = m.group(1), m.group(2)

    else:
        host, _, path = text.partition("/")

    if "." not in host:
        raise CulpritError("Can't resolve a repo URL from ", f"'{clipped(given)}'")

    path = path.partition("/-/")[0].strip("/")
    segments = [name for segment in path.split("/") if (name := segment.partition("@")[0])]
    return [host.lower(), *segments[:-1], *(name.removesuffix(".git") for name in segments[-1:])]


class Repo:
    """A repo as its canonical host and path (`github.com`, `psf/requests`): one name per repo, whatever the link was"""

    def __init__(self, host: str, path: list[str]):
        self.host = host
        self.path = "/".join(path)

    def __repr__(self):
        return f"{self.host}/{self.path}"

    def __eq__(self, other):
        return isinstance(other, Repo) and repr(self).casefold() == repr(other).casefold()  # Forges ignore case

    def __hash__(self):
        return hash(repr(self).casefold())


class Host:
    """A host repos are cloned from, the other names it goes by (a web UI host, a code search prefix), and the URLs a
    checkout's `origin` should use: `canonical` in the config, see docs/config.md#hosts
    """

    default_fetch = "https://{host}/{path}.git"

    def __init__(self, name: str, aliases: list[list[str]], fetch: str = default_fetch, push: str | None = None):
        self.name = name
        self.aliases = aliases  # Each as segments, `search.example.com/r/git.example.com` -> 3 segments
        self.fetch = fetch
        self.push = push  # `None`: push isn't checked, git pushes where it does (`pushInsteadOf`, `pushurl`, the fetch URL)

    @classmethod
    def from_config(cls, name: str, table: ConfigTable) -> Host:
        """The host a `[hosts."<name>"]` table describes"""
        table.only("aliases", "canonical")
        aliases = table.strings("aliases", "a list of strings")
        canonical = table.settings.get("canonical", {})
        fetch: str | None
        push: str | None
        if isinstance(canonical, str):
            fetch = push = canonical

        elif isinstance(canonical, dict):
            urls = table.subtable("canonical")
            urls.only("fetch", "push")
            fetch, push = urls.string("fetch"), urls.string("push")

        else:
            raise table.problem("canonical: a URL, or a table with `fetch` and `push`")

        if not all("{path}" in url for url in (fetch, push) if url is not None):
            raise table.problem("canonical: URLs using {path}")

        prefixes = []
        for alias in aliases:
            try:
                prefixes.append(link_segments(alias))

            except MgitError:
                raise table.problem(f"aliases: '{alias}' doesn't start with a host") from None

        return cls(name.lower(), prefixes, fetch or cls.default_fetch, push)

    @staticmethod
    def url(template: str, repo: Repo) -> str:
        return template.replace("{host}", repo.host).replace("{path}", repo.path)

    def fetch_url(self, repo: Repo) -> str:
        return self.url(self.fetch, repo)

    def push_url(self, repo: Repo) -> str | None:
        return self.push and self.url(self.push, repo)


def cache_path(*parts: str) -> Path:
    """`mgit/<parts>` in `$XDG_CACHE_HOME` (`~/.cache` by default)"""
    return Path(os.environ.get("XDG_CACHE_HOME") or "~/.cache").expanduser().joinpath("mgit", *parts)


def write_cache(path: Path, data: object):
    """Whole or not at all, another run may be reading it. Only a warning when it can't be written: mgit works without"""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}")
        temp.write_text(json.dumps(data, indent=2) + "\n")
        temp.replace(path)

    except OSError as e:
        LOG.warning("Can't write %s: %s", short_path(path), e)


class PlaceholderCache:
    """What a placeholder's command answered (its possible values), by repo, kept between runs: `cached = true`, see
    docs/config.md#placeholders

    Read on first use, written on each new answer (merged with what another run may have written since). Answers from
    another command than the configured one are ignored, a file that can't be read is an empty cache.
    """

    def __init__(self, name: str, command: str):
        self.name = name
        self.command = command
        self.path = cache_path("placeholders", f"{name}.json")
        self._values: dict[str, list[str]] | None = None
        self._lock = threading.Lock()  # `mgit upkeep audit-clones` asks from worker threads

    def __repr__(self):
        return f"PlaceholderCache({short_path(self.path)})"

    def _read(self) -> dict[str, list[str]]:
        try:
            data = json.loads(self.path.read_text())

        except (OSError, ValueError):
            return {}

        values = data.get("values") if isinstance(data, dict) and data.get("command") == self.command else None
        if not isinstance(values, dict):
            return {}

        result = {}
        for key, value in values.items():
            listed = [value] if isinstance(value, str) else value if isinstance(value, list) else []  # One value: as written before
            if isinstance(key, str) and (usable := sorted({v for v in listed if isinstance(v, str) and RE_VALUE.match(v)})):
                result[key] = usable

        return result

    def get(self, repo: Repo) -> list[str] | None:
        if self._values is None:
            with self._lock:
                if self._values is None:
                    self._values = self._read()

        return self._values.get(repr(repo))

    def put(self, repo: Repo, value: list[str]):
        with self._lock:
            values = {**self._read(), repr(repo): value}
            self._values = {**(self._values or {}), **values}
            write_cache(self.path, {"command": self.command, "values": dict(sorted(values.items()))})


class Placeholder:
    """`[placeholders.<name>]`: where the values of `{name}` come from, instead of anything within one path segment

    `command`, the authority: prints the possible values for the repo it's given (`{host}`, `{path}`), one per line, or
    nothing; its answers are kept with `cached = true`, the rule picks among several (`CloneRule.pick()`). `folders`, when
    the command says nothing: the folders already where `{name}` sits in a rule's folder, the longest fitting one wins.
    See docs/config.md#placeholders.
    """

    def __init__(self, name: str, folders: bool, command: str | None, cached=False):
        self.name = name
        self.token = f"{{{name}}}"  # As written in patterns and folders
        self.folders = folders
        self.command = command
        self.cache = PlaceholderCache(name, command) if cached and command else None
        self.failures: dict[Repo, str] = {}  # This run's: why the command failed, by repo
        self._answers: dict[Repo, tuple[list[str], str | None]] = {}  # This run's (values, note): it runs once per repo
        self._worked = False  # It ran fine at least once
        self._broken: str | None = None  # Why it's not run anymore
        self._lock = threading.Lock()  # `mgit upkeep audit-clones` asks from worker threads

    @classmethod
    def from_config(cls, name: str, table: ConfigTable) -> Placeholder:
        """The placeholder a `[placeholders.<name>]` table describes"""
        table.only("folders", "command", "cached")
        if not name.isidentifier():
            raise table.problem("its name: letters, digits and `_`, no digit first")

        folders, command, cached = table.flag("folders"), table.string("command"), table.flag("cached")
        if command is not None and "{path}" not in command:
            raise table.problem("command: a string using {path}")

        if not folders and not command:
            raise table.problem("needs `folders = true`, a `command`, or both")

        if cached and not command:
            LOG.warning("%s cached = true does nothing without a `command`", table.where)

        return cls(name, folders, command, cached)

    def lookup(self, repo: Repo) -> tuple[list[str], str]:
        """The possible values of `{name}` for `repo` (sorted), from the cache, else from the command, and where they came
        from (`cache`, `command`), or why there are none
        """
        if not (command := self.command):
            return [], ""

        if self.cache and (values := self.cache.get(repo)):
            return values, "cache"

        if repo not in self._answers:
            self._answers[repo] = answer = self.ask(command, repo)
            if answer[0] and self.cache:
                self.cache.put(repo, answer[0])

        values, note = self._answers[repo]
        if values:
            return values, "command"

        if failure := self.failures.get(repo):
            return [], f"its command failed: {failure}"

        return [], f"its command gave nothing: {note}" if note else "its command gave nothing"

    def ask(self, command: str, repo: Repo) -> tuple[list[str], str | None]:
        """What `command` (the configured one) says `{name}` can be for `repo` (sorted), and the last line of its stderr.
        A line that isn't a plain folder name (`RE_VALUE`: no space, no `/`...) is dropped, with a warning.

        A failure for `repo` is noted in `failures`, the run goes on. A command that can't be run, or fails the first few
        times, is broken (offline, say): a warning, then it's not run anymore, its failure noted for every repo it's asked.
        """
        if self._broken:
            self.failures[repo] = self._broken
            return [], None

        args = [arg.replace("{host}", repo.host).replace("{path}", repo.path) for arg in shlex.split(command)]
        args[0] = os.path.expanduser(args[0])
        try:
            run = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=COMMAND_TIMEOUT, check=False)  # noqa: S603

        except OSError as e:
            self._broke(repo, str(e))
            return [], None

        except subprocess.TimeoutExpired as e:
            failure = f"timed out after {e.timeout}s"

        else:
            note = run.stderr.strip().splitlines()[-1].strip() if run.stderr.strip() else None
            if not run.returncode:
                self._worked = True
                return self.usable(repo, run.stdout), note

            failure = note or f"exit code {run.returncode}"

        self.failures[repo] = failure
        if not self._worked and len(self.failures) >= GIVE_UP_AFTER:
            self._broke(repo, f"failed the first {GIVE_UP_AFTER} times, last: {failure}")

        return [], None

    def usable(self, repo: Repo, output: str) -> list[str]:
        """The values in a command's `output`, one per line, sorted: the ones that aren't plain folder names dropped"""
        values = set()
        for line in filter(None, (line.strip() for line in output.splitlines())):
            if RE_VALUE.match(line):
                values.add(line)

            else:
                LOG.warning("[placeholders.%s] command gave '%s' for %s: not a plain folder name, dropped", self.name, line, repo)

        return sorted(values)

    def _broke(self, repo: Repo, why: str):
        """Don't run the command anymore: warn once, why"""
        with self._lock:
            self.failures[repo] = why
            if not self._broken:
                self._broken = f"not run, {why}"
                LOG.warning("[placeholders.%s] command %s: not running it anymore", self.name, why)


class NoKnownValue(MgitError):
    """A rule's declared placeholder has no value fitting the repo: `MgitConfig.place()` may fall back to another rule"""

    def __init__(self, message: str, failure: tuple[str, str] | None = None):
        super().__init__(message)
        self.failure = failure  # The placeholder whose command failed, and why, if it did


class Placement:
    """Where a rule places a repo, and the value of its declared placeholder (and where that came from), if any"""

    def __init__(self, rule: CloneRule, repo: Repo, folder: Path, value: str | None = None, source: str | None = None, origin=""):
        self.rule = rule
        self.repo = repo
        self.folder = folder
        self.value = value
        self.source = source  # Where `value` came from: `cache` (the command's earlier answer), `command`, `folder`
        self.origin = origin  # Which command (as configured), or folder (`~/projects/web`)
        self.arbitrary: list[str] | None = None  # The values `value` was picked among, arbitrarily, see `CloneRule.pick()`

    @property
    def arbitrary_note(self) -> str | None:
        return f"picked arbitrarily among {', '.join(self.arbitrary)}" if self.arbitrary else None

    def source_text(self, full=False) -> str:
        """`from command`, `from folder`: where the declared placeholder's value came from. `full` (`mgit info`) says
        which command (as configured, `(cached)` when its answer was kept from an earlier run) or folder
        """
        kind = "folder" if self.source == "folder" else "command"
        if not full:
            return f"from {kind}"

        return f"from {kind}: {self.origin}{' (cached)' if self.source == 'cache' else ''}"

    @property
    def declared_source(self) -> str | None:
        """`group web from command`: the value of the declared placeholder, where it came from, and how it was picked"""
        declared = self.rule.declared
        if not declared or not self.value:
            return None

        return ", ".join(filter(None, [f"{declared.name} {self.value} {self.source_text()}", self.arbitrary_note]))


class CloneRule:
    """One `folder = pattern` of the `[clone]` table: repos matching `pattern` go to `folder`, see docs/config.md

    `{placeholders}` match within one path segment, the folder uses their values. A declared placeholder (at most one
    per rule) only matches the values its `[placeholders.<name>]` table gives, see `Placeholder`. One with a command can
    be in the folder only: "bound" in the pattern or not, its value is looked up.
    """

    def __init__(self, folder: str, pattern: str, placeholders: dict[str, Placeholder]):
        self.folder = folder
        self.pattern = pattern
        self.segments = pattern.strip("/").split("/")
        self.specificity = len(RE_PLACEHOLDER.sub("", pattern))  # Literal characters: the most specific rule wins
        names = RE_PLACEHOLDER.findall(pattern)
        used = dict.fromkeys([*names, *RE_PLACEHOLDER.findall(folder)])
        declared = [placeholders[name] for name in used if name in placeholders]
        self.declared = declared[0] if declared else None
        self.bound = bool(self.declared and self.declared.name in names)  # Matched in the URL, or looked up only
        self.problem = "two declared placeholders, only one is supported" if len(declared) > 1 else self._problem(names)
        self.folder_parts = Path(folder).expanduser().parts
        self._known: list[str] | None = None
        self._names: dict[Path, dict[str, list[str]]] = {}  # By folder, see `names_in()`

    def __repr__(self):
        return f"{self.pattern} -> {self.folder}"

    def _problem(self, names: list[str]) -> str | None:
        """Why this rule can't be used, if it can't: reported when loading the config"""
        if any(not name.isidentifier() for name in names):
            return "placeholders are `{name}`, a letter first, letters, digits or `_` after"

        if len(set(names)) < len(names):
            return "a placeholder appears twice"

        if any("}{" in segment for segment in self.segments):
            return "two placeholders in a row can't be told apart"

        used = set(RE_PLACEHOLDER.findall(self.folder))
        looked_up = {self.declared.name} if self.declared and self.declared.command else set()
        if unknown := used - set(names) - looked_up:
            return f"folder uses {', '.join(sorted(unknown))}, not in the pattern (nor declared with a command)"

        if unused := set(names) - used:
            return f"folder doesn't use {', '.join(sorted(unused))}: different repos would get the same folder"

        if not Path(self.folder).expanduser().is_absolute():
            return "folder must be absolute (or start with `~`)"

        if self.declared and self.declared.folders:
            token = self.declared.token
            parts = self.folder.split("/")
            if token not in parts:
                return f"`{token}` must be a whole folder level, like `~/projects/{token}/{{name}}`"

            if RE_PLACEHOLDER.search("/".join(parts[: parts.index(token)])):
                return f"`{token}` must come before any other placeholder in the folder"

        return None

    @property
    def root(self) -> Path:
        """The folder this rule's checkouts all go under: its folder up to the first placeholder"""
        parts = self.folder_parts
        first = next((i for i, part in enumerate(parts) if RE_PLACEHOLDER.search(part)), len(parts) - 1)
        return Path(*parts[:first])

    @property
    def names_owner(self) -> bool:
        """Whether the pattern is for one owner's repos (`github.com/zsimic/{name}`), not any owner's (`{owner}/{name}`)"""
        return len(self.segments) > 2 and not RE_PLACEHOLDER.search(self.segments[1])  # Host, owner, ..., name

    @property
    def is_for_one_repo(self) -> bool:
        """Whether the pattern is one repo's (`github.com/me/dotfiles`), no placeholder in it"""
        return not RE_PLACEHOLDER.search(self.pattern)

    def covers(self, folder: Path) -> bool:
        """Whether `folder` holds checkouts this rule places, at some depth (`folder` itself not being one of them)"""
        parts = folder.parts
        return len(parts) < len(self.folder_parts) and all(
            part_regex(pattern).fullmatch(part) for pattern, part in zip(self.folder_parts, parts, strict=False)
        )

    def names_in(self, folder: Path) -> dict[str, list[str]]:
        """What's in `folder`, by name with its case ignored. Read once per run: many checkouts can be asked for"""
        if folder not in self._names:
            names: dict[str, list[str]] = {}
            with contextlib.suppress(OSError):  # Not there, or not a folder
                for name in sorted(os.listdir(folder)):
                    names.setdefault(name.casefold(), []).append(name)

            self._names[folder] = names

        return self._names[folder]

    def spellings(self, folder: Path) -> list[Path]:
        """`folder`, under `root`, as spelled on disk, if it's there: forges ignore case, so its case may differ. That very
        spelling first, several on a case-sensitive disk only.
        """
        found = [self.root]
        for part in folder.parts[len(self.root.parts) :]:
            found = [path / name for path in found for name in self.names_in(path).get(part.casefold(), [])]

        if len(found) < 2:
            return found

        distinct: dict[Path, Path] = {}  # One can be a link to the other
        for path in sorted(found, key=lambda path: (path != folder, path)):
            distinct.setdefault(path.resolve(), path)

        return list(distinct.values())

    def on_disk(self, folder: Path) -> Path:
        """`folder`, under `root`, the levels that are there spelled as they are on disk: one folder per repo, whatever the case"""
        if folder == self.root:
            return folder

        there = self.spellings(folder)
        return there[0] if there else self.on_disk(folder.parent) / folder.name

    def repo_at(self, path: Path) -> list[str] | None:
        """The repo this rule would put at `path`, read back from its folder: the pattern with the values of the folder's
        placeholders (`None` if `path` isn't one of its folders, or can be read more than one way)
        """
        if len(path.parts) != len(self.folder_parts):
            return None

        values: dict[str, str] = {}
        for pattern, part in zip(self.folder_parts, path.parts, strict=True):
            literals = [re.escape(literal) for literal in RE_PLACEHOLDER.split(pattern)[::2]]
            lazy, greedy = re.fullmatch("(.+?)".join(literals), part), re.fullmatch("(.+)".join(literals), part)
            if not lazy or not greedy or lazy.groups() != greedy.groups():
                return None

            for name, value in zip(RE_PLACEHOLDER.findall(pattern), lazy.groups(), strict=True):
                if values.setdefault(name, value) != value:
                    return None

        if any(name not in values for name in RE_PLACEHOLDER.findall(self.pattern)):
            return None

        return RE_PLACEHOLDER.sub(lambda m: values[m.group(1)], self.pattern).strip("/").split("/")

    def repo_named(self, word: str) -> Repo | None:
        """The repo this rule gives for a single word, if that's all it needs (`github.com/zsimic/{name}`), or if it's the name of
        the one repo it's for
        """
        placeholders = RE_PLACEHOLDER.findall(self.pattern)
        if len(placeholders) > 1 or RE_PLACEHOLDER.search(self.segments[0]):
            return None

        host, *path = RE_PLACEHOLDER.sub(lambda _: word, self.pattern).strip("/").split("/")
        return Repo(host, path) if placeholders or path[-1].casefold() == word.casefold() else None

    def checkouts_named(self, parts: list[str]) -> list[Path]:
        """The checkouts already in this rule's folders ending with `parts`, the levels above them found by looking:
        `~/projects/*/kit` for `kit` (none when `parts` fill the folder, or more)
        """
        levels = self.folder_parts[len(self.root.parts) :]
        free = len(levels) - len(parts)
        if free <= 0:
            return []

        folders = [self.root]
        for pattern in levels[:free]:
            regex = part_regex(pattern)
            folders = [sub for folder in folders if folder.is_dir() for sub in sorted(folder.iterdir()) if regex.fullmatch(sub.name)]

        found = (path for folder in folders for path in self.spellings(folder.joinpath(*parts)))
        return [folder for folder in found if (folder / ".git").exists() and self.repo_at(folder)]

    def folder_root(self, declared: Placeholder) -> Path:
        """The folder holding the known values of `declared` (this rule's declared placeholder), as folders"""
        parts = self.folder.split("/")
        return Path("/".join(parts[: parts.index(declared.token)])).expanduser()

    def known_values(self) -> list[str]:
        """Values the declared placeholder can be, longest first: the folders already in `folder_root()`, checkouts aside
        Read once per run: `mgit upkeep audit-clones` asks for each checkout.
        """
        if self._known is None:
            known = []  # Assigned once complete: worker threads may be reading it
            if self.declared and self.declared.folders and (root := self.folder_root(self.declared)).is_dir():
                paths = (p for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))
                known = sorted((path.name for path in paths if not (path / ".git").exists()), key=lambda name: (-len(name), name))

            self._known = known

        return self._known

    def segment_regex(self, segment: str, greedy: bool, known: list[str] | None) -> re.Pattern[str]:
        """Regex for one pattern segment: `known` constrains the declared placeholder (`None`: anything). Case is ignored, as
        forges do
        """
        parts = []
        position = 0
        for m in RE_PLACEHOLDER.finditer(segment):
            parts.append(f"(?i:{re.escape(segment[position : m.start()])})")
            name = m.group(1)
            if self.declared and name == self.declared.name and known is not None:
                parts.append(f"(?P<{name}>(?i:{'|'.join(map(re.escape, known)) or '(?!)'}))")  # Alternatives tried in order

            else:
                parts.append(f"(?P<{name}>.+{'' if greedy else '?'})")

            position = m.end()

        parts.append(f"(?i:{re.escape(segment[position:])})")
        return re.compile("".join(parts))

    def values(self, segments: list[str], greedy=False, known: list[str] | None = None) -> dict[str, str] | None:
        """Placeholder values when this rule matches the start of `segments`, `None` otherwise"""
        if len(segments) < len(self.segments):
            return None

        values: dict[str, str] = {}
        for pattern, segment in zip(self.segments, segments, strict=False):
            m = self.segment_regex(pattern, greedy, known).fullmatch(segment)
            if not m or len(segment) > NAME_MAX:  # Neither an owner nor a repo: no folder can have that name
                return None

            values.update(m.groupdict())

        return values

    def placement(self, segments: list[str]) -> Placement:
        """Where the repo `segments` point to goes: raises `MgitError` when a placeholder isn't clear (`NoKnownValue`
        when the declared one has no fitting value)
        """
        repo = Repo(segments[0], segments[1 : len(self.segments)])
        value, source, origin, known, arbitrary = None, None, "", None, None
        if declared := self.declared:
            candidates, how = declared.lookup(repo)
            fitting = [c for c in candidates if self.values(segments, known=[c])] if self.bound else candidates
            failure = (declared.name, declared.failures[repo]) if repo in declared.failures else None
            if fitting:
                value, arbitrary = self.pick(declared, segments, fitting)
                source, origin, known = how, declared.command or "", [value]

            elif not self.bound:
                raise NoKnownValue(f"{repo}: no known {declared.name} ({how or 'no command'})", failure)

            elif candidates:  # The command is the authority: the next rule may take its answer, folders don't
                raise NoKnownValue(f"{repo}: no known {declared.name} (its command gave {', '.join(candidates)}, not a fit)", failure)

            else:
                known = self.known_values()
                if not self.values(segments, known=known):
                    why = [how] if how else []
                    if declared.folders:
                        why.insert(0, f"no fitting folder in {short_path(self.folder_root(declared))}")

                    raise NoKnownValue(f"{repo}: no known {declared.name} ({', '.join(why)})", failure)

        values = required(self.values(segments, known=known if self.bound else None), f"{self.pattern} stopped matching {repo}")
        if values != self.values(segments, greedy=True, known=known):
            raise MgitError(f"{repo}: placeholders in '{self.pattern}' can be split in more than one way")

        path = RE_PLACEHOLDER.sub(lambda m: values[m.group(1)], self.pattern).strip("/").split("/")[1:]
        repo = Repo(repo.host, path)  # Spelled as the rule does, for what's literal in it
        if declared and self.bound and not value:
            value, source = values[declared.name], "folder"
            if known and value not in known:  # As the folder is spelled
                value = next(name for name in known if name.casefold() == value.casefold())
                values[declared.name] = value

            origin = short_path(self.folder_root(declared) / value)

        elif declared:
            values[declared.name] = value or ""

        placement = Placement(self, repo, self.on_disk(self.folder_with(values)), value, source, origin)
        placement.arbitrary = arbitrary
        return placement

    def folder_with(self, values: dict[str, str]) -> Path:
        return Path(RE_PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), self.folder)).expanduser()

    def pick(self, declared: Placeholder, segments: list[str], candidates: list[str]) -> tuple[str, list[str] | None]:
        """The value of the declared placeholder, among `candidates` (sorted, fitting `segments`), and the ones it was
        picked among arbitrarily, if it was: the one whose folder for the repo is already there, else the one whose own
        folder is (the group's), else the first. Deterministic: the same candidates and folders, the same pick.
        """
        if len(candidates) == 1:
            return candidates[0], None

        parts = self.folder.split("/")
        level = next(i for i, part in enumerate(parts) if declared.token in part)

        def folder(candidate: str, level_only: bool) -> Path:
            values = {**(self.values(segments, known=[candidate] if self.bound else None) or {}), declared.name: candidate}
            if level_only:  # The folder named after the candidate, not deeper (`~/projects/web` for `~/projects/{group}/{name}`)
                path = RE_PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), "/".join(parts[: level + 1]))
                return self.on_disk(Path(path).expanduser())

            return self.on_disk(self.folder_with(values))

        for level_only in (False, True):
            there = [candidate for candidate in candidates if folder(candidate, level_only).is_dir()]
            if len(there) == 1:
                return there[0], None

            if there:
                return there[0], there

        return candidates[0], candidates


class ConfigTable:
    """A table of a config file, `name` as in its `[<name>]` (empty: the top of the file). What its methods give is
    checked, anything wrong an error saying where. `settings` is as written, unchecked.
    """

    def __init__(self, path: Path, name: str, settings: object):
        self.path = path
        self.name = name
        if not isinstance(settings, dict):
            raise self.problem("must be a table")

        self.settings: dict[str, object] = settings

    def __repr__(self):
        return f"ConfigTable({self.where})"

    @property
    def where(self) -> str:
        return f"{short_path(self.path)}:{f' [{self.name}]' if self.name else ''}"

    def problem(self, message: str) -> MgitError:
        return MgitError(f"{self.where} {message}")

    def only(self, *keys: str):
        """Refuse any other key"""
        if set(self.settings) - set(keys):
            *others, last = [f"`{key}`" for key in keys]
            raise self.problem(f"takes {f'{", ".join(others)} and ' if others else ''}{last}, nothing else")

    def subtable(self, key: str) -> ConfigTable:
        """The `[<name>.<key>]` table, empty when not there, `key` quoted when TOML wants it to be"""
        quoted = key if re.fullmatch(r"[A-Za-z0-9_-]+", key) else f'"{key}"'
        return ConfigTable(self.path, f"{self.name}.{quoted}", self.settings.get(key, {}))

    def flag(self, key: str) -> bool:
        """False when not there"""
        value = self.settings.get(key, False)
        if not isinstance(value, bool):
            raise self.problem(f"{key}: true or false")

        return value

    def string(self, key: str) -> str | None:
        value = self.settings.get(key)
        if value is not None and not isinstance(value, str):
            raise self.problem(f"{key}: a string")

        return value

    def strings(self, key: str, expected: str, or_one=False) -> list[str]:
        """Empty when not there. `expected`: what it should be, for the error. `or_one`: a string can stand for a list of one"""
        value = self.settings.get(key, [])
        value = [value] if or_one and isinstance(value, str) else value
        if not isinstance(value, list) or not all(isinstance(one, str) for one in value):
            raise self.problem(f"{key}: {expected}")

        return value


class ConfigFile:
    """One file of the config: the main one, or one its `include` names, see docs/config.md#include"""

    def __init__(self, path: Path, data: dict[str, object], include: list[Path]):
        self.path = path
        self.data = data
        self.include = include  # The files it names (only the main one can), relative to its folder

    @staticmethod
    def default_path() -> Path:
        """`$MGIT_CONFIG`, or `mgit/mgit.toml` in `$XDG_CONFIG_HOME` (`~/.config` by default)"""
        if path := os.environ.get("MGIT_CONFIG"):
            return Path(path).expanduser()

        return Path(os.environ.get("XDG_CONFIG_HOME") or "~/.config").expanduser() / "mgit" / "mgit.toml"

    @classmethod
    def read(cls, path: Path, included=False) -> ConfigFile | None:
        """The file at `path`, `None` when it's not there, anything wrong in it an error"""
        try:
            data = tomllib.loads(path.read_text())

        except FileNotFoundError:
            return None

        except (OSError, tomllib.TOMLDecodeError) as e:
            raise MgitError(f"{short_path(path)}: {e}") from None

        top = ConfigTable(path, "", data)
        include = top.strings("include", "a file, or a list of files", or_one=True)
        if included and include:
            raise top.problem("include: only in the main config file")

        unknown = set(data) - {"include", "hosts", "clone", "placeholders", "report"}
        if unknown:
            raise top.problem(f"unknown table {', '.join(sorted(unknown))}")

        return cls(path, data, [path.parent / Path(name).expanduser() for name in include])

    @classmethod
    def texts(cls, path: Path) -> list[tuple[Path, str | None]]:
        """The main config file at `path`, then each file its `include` names, with their text as written (`None` when not
        there): what `mgit config` shows, even when something in them is wrong (reported by `MgitConfig.load()`)
        """
        try:
            main = cls.read(path)

        except MgitError:
            main = None  # Its includes can't be told: shown alone

        texts: list[tuple[Path, str | None]] = []
        for file in (path, *(main.include if main else ())):
            try:
                texts.append((file, file.read_text()))

            except OSError:
                texts.append((file, None))

        return texts

    def table(self, name: str) -> ConfigTable:
        """The `[<name>]` table of this file, empty when not there"""
        return ConfigTable(self.path, name, self.data.get(name, {}))

    @staticmethod
    def declared(files: list[ConfigFile], name: str) -> dict[str, ConfigTable]:
        """The `[<name>.<key>]` tables of `files`, by key: the same key in two files is an error, unless both say the same"""
        seen: dict[str, ConfigTable] = {}
        for file in files:
            tables = file.table(name)
            for key in tables.settings:
                table = tables.subtable(key)
                known = seen.setdefault(key.lower() if name == "hosts" else key, table)  # Host names ignore case
                if known.settings != table.settings:
                    raise table.problem(f"also in {short_path(known.path)}, set differently")

        return seen

    def rules(self, placeholders: dict[str, Placeholder]) -> Iterator[CloneRule]:
        """The rules of this file's `[clone]` table, `placeholders` those declared in all the files"""
        table = self.table("clone")
        for folder in table.settings:
            expected = "a pattern, or a list of patterns"
            patterns = table.strings(folder, expected, or_one=True)
            if not patterns:
                raise table.problem(f"{folder}: {expected}")

            for pattern in patterns:
                rule = CloneRule(folder, pattern, placeholders)
                if rule.problem:
                    raise table.problem(f"'{folder}' = '{pattern}': {rule.problem}")

                yield rule

    def bots(self) -> list[re.Pattern[str]]:
        """The `bots` of this file's `[report]` table: authors that aren't people, see docs/who-is-who.md#bots"""
        table = self.table("report")
        table.only("bots")
        patterns = []
        for bot in table.strings("bots", "a list of regexes"):
            try:
                patterns.append(re.compile(bot, re.IGNORECASE))

            except re.error as e:
                raise table.problem(f"bots: '{bot}': {e}") from None

        return patterns


class Layout:
    """What's in `folder` along the levels of the rules' folders under it: the checkouts, and all that's neither one nor a level"""

    ignored_files: ClassVar = {".DS_Store"}  # Not worth a mention

    def __init__(self, folder: Path, rules: list[CloneRule]):
        self.folder = folder
        depth = len(folder.parts)
        self.shapes = [[part_regex(part) for part in rule.folder_parts[depth:]] for rule in rules]  # Levels below `folder`
        self.checkouts: list[Path] = []  # Sorted
        self.others: list[Path] = []  # Files, and folders not looked into
        self._walk(folder)

    def _is_level(self, path: Path) -> bool:
        """Whether `path` (not a checkout) can hold checkouts, as a level of a rule's folder"""
        names = path.relative_to(self.folder).parts
        return not path.name.startswith(".") and any(
            len(names) < len(shape) and all(regex.fullmatch(name) for regex, name in zip(shape, names, strict=False))
            for shape in self.shapes
        )

    def _walk(self, folder: Path):
        for path in sorted(folder.iterdir()):
            if path.is_dir() and (path / ".git").exists():
                self.checkouts.append(path)

            elif path.is_dir() and self._is_level(path):
                self._walk(path)

            elif path.name not in self.ignored_files:
                self.others.append(path)


class MgitConfig:
    """The config file, see docs/config.md: its `[hosts]`, `[clone]` and `[placeholders]` tables, and the bots of `[report]`"""

    def __init__(self, path: Path, hosts: list[Host], rules: list[CloneRule], included: list[tuple[Path, bool]] | None = None):
        self.path = path
        self.bots: list[re.Pattern[str]] = []
        self.included = included or []  # The files `include` names, and whether each was there (a missing one is skipped)
        self.hosts = {host.name: host for host in hosts}
        self.rules = rules
        self._remote_urls: dict[tuple[Path, str], str | None] = {}  # By checkout and remote, see `remote_url()`
        claimed = {tuple(alias) for host in hosts for alias in host.aliases}
        for name, aliases in BUILTIN_ALIASES.items():  # Added to the config's, which wins for a prefix it claims
            builtin = [segments for segments in map(link_segments, aliases) if tuple(segments) not in claimed]
            if builtin:
                self.hosts.setdefault(name, Host(name, [])).aliases.extend(builtin)

    @classmethod
    def load(cls, path: Path | None = None, link: str | None = None) -> MgitConfig:
        """The config file at `path` (`ConfigFile.default_path()` by default), with the files its `include` names that are there, a
        missing one an error suggesting a first rule for the host of `link` (what the command was given), if any

        The files' tables add up, in no particular order: the same host, placeholder or pattern in two of them is an error,
        unless both say the same.
        """
        path = path or ConfigFile.default_path()
        main = ConfigFile.read(path)
        if main is None:
            raise NoConfigError(path, starter_config(link))

        files = [main]
        included = []
        for other in main.include:
            file = ConfigFile.read(other, included=True)
            included.append((other, file is not None))  # Not there (not on this machine): skipped
            if file:
                files.append(file)

        hosts = [Host.from_config(name, table) for name, table in ConfigFile.declared(files, "hosts").items()]
        placeholders = {name: Placeholder.from_config(name, table) for name, table in ConfigFile.declared(files, "placeholders").items()}

        rules: dict[str, tuple[ConfigFile, CloneRule]] = {}
        for file in files:
            for rule in file.rules(placeholders):
                if rule.pattern in rules:
                    seen, known = rules[rule.pattern]
                    if seen is not file and known.folder == rule.folder:
                        continue  # The same rule in another file

                    also = "" if seen is file else f", also in {short_path(seen.path)}"
                    raise file.table("clone").problem(f"'{rule.pattern}' appears twice{also}")

                rules[rule.pattern] = (file, rule)

        config = cls(path, hosts, [rule for _, rule in rules.values()], included)
        config.bots = [bot for file in files for bot in file.bots()]
        return config

    @classmethod
    def load_if_any(cls) -> MgitConfig:
        """The config file, an empty config when there's none: for what works without. Anything wrong in it is an error."""
        path = ConfigFile.default_path()
        return cls.load(path) if path.is_file() else cls(path, [], [])

    def unaliased(self, segments: list[str]) -> list[str]:
        """`segments` with the longest alias at their start replaced by the host it stands for"""
        best: tuple[int, str] | None = None
        for host in self.hosts.values():
            for alias in host.aliases:
                matches = len(alias) <= len(segments) and [s.lower() for s in segments[: len(alias)]] == alias
                if matches and (best is None or len(alias) > best[0]):
                    best = (len(alias), host.name)

        return segments if best is None else [best[1], *segments[best[0] :]]

    def matching(self, segments: list[str], whole=False) -> list[CloneRule]:
        """Rules matching `segments`, the most specific first. `whole`: they're a repo's and nothing more (an `origin`), a rule
        matching only their start would take it for another repo (`group/sub` for `group/sub/repo`, on a GitLab).
        """
        rules = (rule for rule in self.rules if not whole or len(rule.segments) == len(segments))
        return sorted((rule for rule in rules if rule.values(segments) is not None), key=lambda r: -r.specificity)

    def place(self, segments: list[str], whole=False) -> Placement:
        """Where the most specific rule matching `segments` places them: a link's, which can go on past the repo, unless `whole`

        When its declared placeholder has no fitting value, the next rule takes over if it looks that placeholder up
        (in its folder only): `acme/{group}-{name}`, then `acme/{name}`, both to `~/projects/{group}/{name}`.
        """
        matching = self.matching(segments, whole)
        if len(matching) > 1 and matching[0].specificity == matching[1].specificity:
            raise MgitError(f"{clipped('/'.join(segments), 80)} matches '{matching[0].pattern}' and '{matching[1].pattern}' equally")

        first: NoKnownValue | None = None
        for rule, fallback in itertools.zip_longest(matching, matching[1:]):  # Each rule, and the next one (or `None`)
            try:
                return rule.placement(segments)

            except NoKnownValue as e:
                first = first or e
                if not (fallback and rule.bound and fallback.declared is rule.declared and not fallback.bound):
                    raise first from None  # The last rule has no fallback: the loop ends here, unless no rule matched

        raise CulpritError(f"No rule in {short_path(self.path)} matches ", clipped("/".join(segments), 80))

    def remote_url(self, path: Path, remote: str = "origin") -> str | None:
        """The fetch URL of the checkout at `path`, `None` without that remote. Read once per run: finding a checkout, judging
        it, then showing it all ask. What changes it (`OriginRepair`) reads it back from git.
        """
        key = path, remote
        if key not in self._remote_urls:
            run = Git(path).run("remote", "get-url", remote)
            self._remote_urls[key] = run.output if run.ok else None

        return self._remote_urls[key]

    def checkout_repo(self, path: Path, remote: str = "origin") -> Repo | None:
        """The repo the checkout at `path` is of, per its `origin` (or another `remote`), if it has a valid one"""
        url = self.remote_url(path, remote)
        with contextlib.suppress(MgitError):
            return None if url is None else self.origin_repo(url)

        return None

    def forked_from(self, path: Path) -> tuple[Repo, Repo] | None:
        """The repo the checkout at `path` is of, and the one it's a fork of, when a remote called `upstream` says so (what
        `gh repo fork --clone` sets up)
        """
        upstream = self.checkout_repo(path, "upstream")
        origin = self.checkout_repo(path) if upstream else None
        return (origin, upstream) if origin and upstream and origin != upstream else None

    def host(self, name: str) -> Host:
        return self.hosts.get(name) or Host(name, [])

    def roots(self) -> list[Path]:
        """Every folder the rules place checkouts in, sorted: the topmost ones (`~/a` covers `~/a/b`), an error if none"""
        if not self.rules:
            raise CulpritError("No clone rules in ", self.path)

        roots = sorted({rule.root for rule in self.rules})
        return [root for root in roots if not any(other in root.parents for other in roots)]

    def covering(self, folder: Path) -> list[CloneRule]:
        """The rules placing checkouts somewhere under `folder`"""
        return [rule for rule in self.rules if rule.covers(folder)]

    def on_disk(self, path: Path) -> Path:
        """`path`, given by the user, spelled as on disk if it's in a rule's folder: macOS opens `~/SRC/Foo` for `~/src/foo`"""
        for root in dict.fromkeys(rule.root for rule in self.rules):
            above = Path(*path.parts[: len(root.parts)])
            if str(above).casefold() == str(root).casefold() and above.exists() and root.exists() and above.samefile(root):
                rule = next(rule for rule in self.rules if rule.root == root)
                return rule.on_disk(root.joinpath(*path.parts[len(root.parts) :]))

        return path

    def layout_checkouts(self, folder: Path) -> list[Path]:
        """The checkouts in `folder` along the levels of the rules' folders under it (none when no rule places checkouts
        under it): in a workspace, with those directly in it (`~/projects/{group}/{name}`, `~/ws/ha/{name}`)
        """
        rules = self.covering(folder)
        return Layout(folder, rules).checkouts if rules else []

    def origin_repo(self, url: str) -> Repo:
        """The repo an `origin` URL points to: all of its path, a clone URL has nothing past the repo"""
        segments = self.unaliased(link_segments(url))
        return Repo(segments[0], segments[1:])
