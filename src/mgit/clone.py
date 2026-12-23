"""`mgit clone`: from a pasted link to the folder its repo goes in, per the config file, see docs/clone.md

Anything unclear (no rule matching, two rules as specific, a placeholder with more than one possible value, a folder
holding another repo) is an error: guessing would put a checkout in the wrong place.
"""

from __future__ import annotations

import contextlib
import enum
import itertools
import json
import os
import re
import shlex
import subprocess
import threading
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

from mgit.git import Git, GitPrompted, GitRun, LOG, MgitError, required, short_path
from mgit.model import LocalWork

if TYPE_CHECKING:
    from collections.abc import Iterator

CONFIG_DOCS = "https://zsimic.github.io/mgit/config/"  # The user guide's page, from guide/config.md
BUILTIN_ALIASES = {  # Well-known other names of public hosts, on top of the config's, see docs/config.md#hosts
    "github.com": ["sourcegraph.com/github.com", "sourcegraph.com/r/github.com"],
    "gitlab.com": ["sourcegraph.com/gitlab.com", "sourcegraph.com/r/gitlab.com"],
}
RE_PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
RE_SHORT_NAME = re.compile(r"~?\w[\w-]*(/[\w.~-]+)*/?")  # `web/kit`, `runez`: no host (its first segment has no dot)
RE_SCP_LIKE = re.compile(r"^(?:[^@/]+@)?([^:/]+):(.*)$")  # `git@host:owner/repo`, how ssh clone URLs are often written
COMMAND_TIMEOUT = 10  # Seconds a placeholder's command has to answer for one repo
GIVE_UP_AFTER = 3  # A placeholder's command failing that many times first, never working: it's broken
RE_VALUE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")  # A value a placeholder's command may give: a plain folder name
IGNORED_FILES = {".DS_Store"}  # Not worth an `mgit clone audit` mention


def part_regex(part: str) -> re.Pattern[str]:
    """Regex for one level of a rule's folder: its placeholders match anything"""
    return re.compile(".+".join(re.escape(literal) for literal in RE_PLACEHOLDER.split(part)[::2]))


def answers(git: Git, url: str) -> bool:
    """Runs in a worker thread: whether there is a repo at `url` (`git ls-remote <url> HEAD`, git never prompting)"""
    try:
        return git.run("ls-remote", url, "HEAD").ok

    except GitPrompted:
        return False


def remote_refs(git: Git, url: str) -> frozenset[str] | None:
    """Runs in a worker thread: the refs `url` serves (`git ls-remote`), `None` when it doesn't answer, or serves none"""
    try:
        run = git.run("ls-remote", url)

    except GitPrompted:
        return None

    return frozenset(run.output.splitlines()) if run.ok and run.output else None


def config_path() -> Path:
    """`$MGIT_CONFIG`, or `mgit/mgit.toml` in `$XDG_CONFIG_HOME` (`~/.config` by default)"""
    if path := os.environ.get("MGIT_CONFIG"):
        return Path(path).expanduser()

    return Path(os.environ.get("XDG_CONFIG_HOME") or "~/.config").expanduser() / "mgit" / "mgit.toml"


def starter_config(link: str | None) -> str:
    """A first `[clone]` rule, for the host of `link` when it has one (github.com otherwise): shown when there's no config"""
    host = "github.com"
    if link and not RE_SHORT_NAME.fullmatch(link.strip()):
        with contextlib.suppress(MgitError):
            host = link_segments(link)[0]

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
    text = re.split(r"[?#]", text.strip(), maxsplit=1)[0]
    if "://" in text:
        authority, _, path = text.partition("://")[2].partition("/")
        host = authority.rpartition("@")[2].partition(":")[0]

    elif m := RE_SCP_LIKE.match(text):
        host, path = m.group(1), m.group(2)

    else:
        host, _, path = text.partition("/")

    if "." not in host:
        raise MgitError(f"No host in '{text}'")

    path = path.partition("/-/")[0].strip("/").removesuffix(".git")
    return [host.lower(), *(segment.partition("@")[0] for segment in path.split("/") if segment.partition("@")[0])]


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
    def from_config(cls, name: str, settings: object) -> Host | str:
        """The host a `[hosts."<name>"]` table describes, or what's wrong with it"""
        if not isinstance(settings, dict) or set(settings) - {"aliases", "canonical"}:
            return "takes `aliases` and `canonical`, nothing else"

        aliases = settings.get("aliases", [])
        if not isinstance(aliases, list) or not all(isinstance(alias, str) for alias in aliases):
            return "aliases: a list of strings"

        canonical = settings.get("canonical", {})
        canonical = {"fetch": canonical, "push": canonical} if isinstance(canonical, str) else canonical
        if not isinstance(canonical, dict) or set(canonical) - {"fetch", "push"}:
            return "canonical: a URL, or a table with `fetch` and `push`"

        if not all(isinstance(url, str) and "{path}" in url for url in canonical.values()):
            return "canonical: URLs using {path}"

        return cls(
            name.lower(), [link_segments(alias) for alias in aliases], canonical.get("fetch", cls.default_fetch), canonical.get("push")
        )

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
        self._lock = threading.Lock()  # `mgit clone audit` asks from worker threads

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
        self._lock = threading.Lock()  # `mgit clone audit` asks from worker threads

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
    """A rule's declared placeholder has no value fitting the repo: `CloneConfig.place()` may fall back to another rule"""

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

    def covers(self, folder: Path) -> bool:
        """Whether `folder` holds checkouts this rule places, at some depth (`folder` itself not being one of them)"""
        parts = folder.parts
        return len(parts) < len(self.folder_parts) and all(
            part_regex(pattern).fullmatch(part) for pattern, part in zip(self.folder_parts, parts, strict=False)
        )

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

        found = (folder.joinpath(*parts) for folder in folders)
        return [folder for folder in found if (folder / ".git").exists() and self.repo_at(folder)]

    def folder_root(self, declared: Placeholder) -> Path:
        """The folder holding the known values of `declared` (this rule's declared placeholder), as folders"""
        parts = self.folder.split("/")
        return Path("/".join(parts[: parts.index(declared.token)])).expanduser()

    def known_values(self) -> list[str]:
        """Values the declared placeholder can be, longest first: the folders already in `folder_root()`, checkouts aside
        Read once per run: `mgit clone audit` asks for each checkout.
        """
        if self._known is None:
            known = []  # Assigned once complete: worker threads may be reading it
            if self.declared and self.declared.folders and (root := self.folder_root(self.declared)).is_dir():
                paths = (p for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))
                known = sorted((path.name for path in paths if not (path / ".git").exists()), key=lambda name: (-len(name), name))

            self._known = known

        return self._known

    def segment_regex(self, segment: str, greedy: bool, known: list[str] | None) -> re.Pattern[str]:
        """Regex for one pattern segment: `known` constrains the declared placeholder (`None`: anything)"""
        parts = []
        position = 0
        for m in RE_PLACEHOLDER.finditer(segment):
            parts.append(re.escape(segment[position : m.start()]))
            name = m.group(1)
            if self.declared and name == self.declared.name and known is not None:
                parts.append(f"(?P<{name}>{'|'.join(map(re.escape, known)) or '(?!)'})")  # Alternatives tried in order

            else:
                parts.append(f"(?P<{name}>.+{'' if greedy else '?'})")

            position = m.end()

        parts.append(re.escape(segment[position:]))
        return re.compile("".join(parts))

    def values(self, segments: list[str], greedy=False, known: list[str] | None = None) -> dict[str, str] | None:
        """Placeholder values when this rule matches the start of `segments`, `None` otherwise"""
        if len(segments) < len(self.segments):
            return None

        values: dict[str, str] = {}
        for pattern, segment in zip(self.segments, segments, strict=False):
            m = self.segment_regex(pattern, greedy, known).fullmatch(segment)
            if not m:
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

        if declared and self.bound and not value:
            value, source = values[declared.name], "folder"
            origin = short_path(self.folder_root(declared) / value)

        elif declared:
            values[declared.name] = value or ""

        placement = Placement(self, repo, self.folder_with(values), value, source, origin)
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
                return Path(RE_PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), "/".join(parts[: level + 1]))).expanduser()

            return self.folder_with(values)

        for level_only in (False, True):
            there = [candidate for candidate in candidates if folder(candidate, level_only).is_dir()]
            if len(there) == 1:
                return there[0], None

            if there:
                return there[0], there

        return candidates[0], candidates


class ConfigFile:
    """One file of the config: the main one, or one its `include` names, see docs/config.md#include"""

    def __init__(self, path: Path, data: dict, include: list[Path]):
        self.path = path
        self.data = data
        self.include = include  # The files it names (only the main one can), relative to its folder

    @classmethod
    def read(cls, path: Path, included=False) -> ConfigFile | None:
        """The file at `path`, `None` when it's not there, anything wrong in it an error"""
        try:
            data = tomllib.loads(path.read_text())

        except FileNotFoundError:
            return None

        except (OSError, tomllib.TOMLDecodeError) as e:
            raise MgitError(f"{short_path(path)}: {e}") from None

        file = cls(path, data, [])
        include = data.pop("include", [])
        if included and include:
            raise file.problem("include: only in the main config file")

        include = [include] if isinstance(include, str) else include
        if not isinstance(include, list) or not all(isinstance(name, str) for name in include):
            raise file.problem("include: a file, or a list of files")

        unknown = set(data) - {"hosts", "clone", "placeholders", "report"}
        if unknown:
            raise file.problem(f"unknown table {', '.join(sorted(unknown))}")

        file.include = [path.parent / Path(name).expanduser() for name in include]
        return file

    @classmethod
    def texts(cls, path: Path) -> list[tuple[Path, str | None]]:
        """The main config file at `path`, then each file its `include` names, with their text as written (`None` when not
        there): what `mgit config` shows, even when something in them is wrong (reported by `CloneConfig.load()`)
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

    def problem(self, message: str) -> MgitError:
        return MgitError(f"{short_path(self.path)}: {message}")

    @staticmethod
    def declared(files: list[ConfigFile], table: str) -> dict[str, tuple[ConfigFile, object]]:
        """The `[<table>.<name>]` settings of `files`, by name, with the file declaring them: the same name in two files
        is an error, unless both say the same
        """
        seen: dict[str, tuple[ConfigFile, object]] = {}
        for file in files:
            for name, settings in file.data.get(table, {}).items():
                key = name.lower() if table == "hosts" else name  # Host names ignore case
                if key in seen and seen[key][1] != settings:
                    raise file.problem(f'[{table}."{name}"] also in {short_path(seen[key][0].path)}, set differently')

                seen.setdefault(key, (file, settings))

        return seen

    def placeholder(self, name: str, settings: object) -> Placeholder:
        """The placeholder a `[placeholders.<name>]` table of this file describes"""
        if not name.isidentifier() or not isinstance(settings, dict) or set(settings) - {"folders", "command", "cached"}:
            raise self.problem(f"[placeholders.{name}] takes `folders`, `command` and `cached`, nothing else")

        folders = settings.get("folders", False)
        command = settings.get("command")
        cached = settings.get("cached", False)
        if not isinstance(folders, bool) or not isinstance(cached, bool):
            raise self.problem(f"[placeholders.{name}] folders, cached: true or false")

        if command is not None and (not isinstance(command, str) or "{path}" not in command):
            raise self.problem(f"[placeholders.{name}] command: a string using {{path}}")

        if not folders and not command:
            raise self.problem(f"[placeholders.{name}] needs `folders = true`, a `command`, or both")

        if cached and not command:
            LOG.warning("%s: [placeholders.%s] cached = true does nothing without a `command`", short_path(self.path), name)

        return Placeholder(name, folders, command, cached)

    def rules(self, placeholders: dict[str, Placeholder]) -> Iterator[CloneRule]:
        """The rules of this file's `[clone]` table, `placeholders` those declared in all the files"""
        for folder, patterns in self.data.get("clone", {}).items():
            patterns = [patterns] if isinstance(patterns, str) else patterns
            if not isinstance(patterns, list) or not patterns or not all(isinstance(p, str) for p in patterns):
                raise self.problem(f"[clone] '{folder}': a pattern, or a list of patterns")

            for pattern in patterns:
                rule = CloneRule(folder, pattern, placeholders)
                if rule.problem:
                    raise self.problem(f"[clone] '{folder}' = '{pattern}': {rule.problem}")

                yield rule

    def bots(self) -> list[re.Pattern[str]]:
        """The `bots` of this file's `[report]` table: authors that aren't people, see docs/who-is-who.md#bots"""
        settings = self.data.get("report", {})
        if not isinstance(settings, dict) or set(settings) - {"bots"}:
            raise self.problem("[report] takes `bots`, nothing else")

        bots = settings.get("bots", [])
        if not isinstance(bots, list) or not all(isinstance(bot, str) for bot in bots):
            raise self.problem("[report] bots: a list of regexes")

        patterns = []
        for bot in bots:
            try:
                patterns.append(re.compile(bot, re.IGNORECASE))

            except re.error as e:
                raise self.problem(f"[report] bots: '{bot}': {e}") from None

        return patterns


class CloneConfig:
    """The config file, see docs/config.md: its `[hosts]`, `[clone]` and `[placeholders]` tables, and the bots of `[report]`"""

    def __init__(self, path: Path, hosts: list[Host], rules: list[CloneRule], included: list[tuple[Path, bool]] | None = None):
        self.path = path
        self.bots: list[re.Pattern[str]] = []
        self.included = included or []  # The files `include` names, and whether each was there (a missing one is skipped)
        self.hosts = {host.name: host for host in hosts}
        self.rules = rules
        claimed = {tuple(alias) for host in hosts for alias in host.aliases}
        for name, aliases in BUILTIN_ALIASES.items():  # Added to the config's, which wins for a prefix it claims
            builtin = [segments for segments in map(link_segments, aliases) if tuple(segments) not in claimed]
            if builtin:
                self.hosts.setdefault(name, Host(name, [])).aliases.extend(builtin)

    @classmethod
    def load(cls, path: Path | None = None, link: str | None = None) -> CloneConfig:
        """The config file at `path` (`config_path()` by default), with the files its `include` names that are there, a
        missing one an error suggesting a first rule for the host of `link` (what the command was given), if any

        The files' tables add up, in no particular order: the same host, placeholder or pattern in two of them is an error,
        unless both say the same.
        """
        path = path or config_path()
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

        hosts = []
        for name, (file, settings) in ConfigFile.declared(files, "hosts").items():
            host = Host.from_config(name, settings)
            if isinstance(host, str):
                raise file.problem(f'[hosts."{name}"] {host}')

            hosts.append(host)

        placeholders = {}
        for name, (file, settings) in ConfigFile.declared(files, "placeholders").items():
            placeholders[name] = file.placeholder(name, settings)

        rules: dict[str, tuple[ConfigFile, CloneRule]] = {}
        for file in files:
            for rule in file.rules(placeholders):
                if rule.pattern in rules:
                    seen, known = rules[rule.pattern]
                    if seen is not file and known.folder == rule.folder:
                        continue  # The same rule in another file

                    also = "" if seen is file else f", also in {short_path(seen.path)}"
                    raise file.problem(f"[clone] '{rule.pattern}' appears twice{also}")

                rules[rule.pattern] = (file, rule)

        config = cls(path, hosts, [rule for _, rule in rules.values()], included)
        config.bots = [bot for file in files for bot in file.bots()]
        return config

    @classmethod
    def load_if_any(cls) -> CloneConfig:
        """The config file, an empty config when there's none: for what works without. Anything wrong in it is an error."""
        path = config_path()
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

    def matching(self, segments: list[str]) -> list[CloneRule]:
        """Rules matching `segments`, the most specific first"""
        return sorted((rule for rule in self.rules if rule.values(segments) is not None), key=lambda r: -r.specificity)

    def renamed(self, path: Path, segments: list[str], url: str) -> tuple[bool | None, list[Repo]]:
        """Runs in a worker thread: whether `url`, the origin (`segments`) of the checkout at `path` that no rule matches,
        still answers (`None` when not checked: no candidate), and the candidates serving the very same refs

        The rules read back from `path` give the candidates, on the same host: the one serving the very same refs as `url`
        is the repo, renamed (forges keep serving a renamed repo under its old name). Only when exactly one does.
        """
        candidates = {tuple(repo) for rule in self.rules if (repo := rule.repo_at(path)) and repo[0] == segments[0]}
        if not candidates:
            return None, []

        git = Git(path)
        refs = remote_refs(git, url)
        if not refs:
            return False, []

        host = self.host(segments[0])
        repos = [Repo(repo[0], list(repo[1:])) for repo in candidates]
        return True, sorted((repo for repo in repos if remote_refs(git, host.fetch_url(repo)) == refs), key=repr)

    def place(self, segments: list[str]) -> Placement:
        """Where the most specific rule matching `segments` places them

        When its declared placeholder has no fitting value, the next rule takes over if it looks that placeholder up
        (in its folder only): `acme/{group}-{name}`, then `acme/{name}`, both to `~/projects/{group}/{name}`.
        """
        matching = self.matching(segments)
        if len(matching) > 1 and matching[0].specificity == matching[1].specificity:
            raise MgitError(f"{'/'.join(segments)} matches '{matching[0].pattern}' and '{matching[1].pattern}' equally")

        first: NoKnownValue | None = None
        for rule, fallback in itertools.zip_longest(matching, matching[1:]):  # Each rule, and the next one (or `None`)
            try:
                return rule.placement(segments)

            except NoKnownValue as e:
                first = first or e
                if not (fallback and rule.bound and fallback.declared is rule.declared and not fallback.bound):
                    raise first from None  # The last rule has no fallback: the loop ends here, unless no rule matched

        raise MgitError(f"No rule in {short_path(self.path)} matches {'/'.join(segments)}")

    def resolve(self, text: str) -> CloneTarget | CheckoutsFolder:
        """Where the repo `text` points to goes: a link, or a short name (`web/kit`, `runez`), see `short_name()`; or the
        folder of checkouts it names, when it names no checkout (`astral-sh`, see `named_folder()`)
        """
        text = text.strip()
        if not RE_SHORT_NAME.fullmatch(text):
            folder = self.named_folder(text)
            return CheckoutsFolder(self, folder) if folder else self.target(self.place(self.unaliased(link_segments(text))))

        candidates, checkouts = self._short_name_lookup(text)
        if not checkouts and (folder := self.named_folder(text)):  # Checkouts first, then folders, no network for either
            return CheckoutsFolder(self, folder)

        return self.target(self.place(self.unaliased(self.short_name(text, candidates, checkouts))))

    def named_folder(self, text: str) -> Path | None:
        """The folder of checkouts `text` names, when it's there: a level of a rule's folder above its checkouts, as a
        short name (`astral-sh`: `~/src/astral-sh` with `~/src/{owner}/{name}`) or a path. Several: an error listing them.
        """
        folders = {Path(os.path.expanduser(text)).absolute()}
        if RE_SHORT_NAME.fullmatch(text):
            folders.update(rule.root.joinpath(*text.strip("/").split("/")) for rule in self.rules)

        found = sorted(
            folder
            for folder in folders
            if folder.is_dir() and not (folder / ".git").exists() and any(rule.covers(folder) for rule in self.rules)
        )
        if len(found) > 1:
            listed = "".join(f"\n  {short_path(folder)}" for folder in found)
            raise MgitError(f"{len(found)} folders found for '{text}', pick one:{listed}")

        return found[0] if found else None

    def checkout_repo(self, path: Path, remote: str = "origin") -> Repo | None:
        """The repo the checkout at `path` is of, per its `origin` (or another `remote`), if it has a valid one"""
        run = Git(path).run("remote", "get-url", remote)
        with contextlib.suppress(MgitError):
            return self.origin_repo(run.output) if run.ok else None

        return None

    def forked_from(self, path: Path) -> tuple[Repo, Repo] | None:
        """The repo the checkout at `path` is of, and the one it's a fork of, when a remote called `upstream` says so (what
        `gh repo fork --clone` sets up)
        """
        upstream = self.checkout_repo(path, "upstream")
        origin = self.checkout_repo(path) if upstream else None
        return (origin, upstream) if origin and upstream and origin != upstream else None

    def _short_name_lookup(self, name: str) -> tuple[dict[Repo, Path], dict[Path, Repo]]:
        """Each repo the rules would put at the short name `name` (with the folder it would go to), and the checkouts
        found there, by their origin (several repos: an error listing them)
        """
        parts = name.strip("/").split("/")
        if any(part in (".", "..") for part in parts):
            raise MgitError(f"No rule in {short_path(self.path)} places a checkout at '{name}'")

        candidates: dict[Repo, Path] = {}
        folders: list[Path] = []  # Where a checkout of `name` could already be
        for rule in self.rules:
            folder = rule.root.joinpath(*parts)
            if segments := rule.repo_at(folder):
                candidates.setdefault(Repo(segments[0], segments[1:]), folder)
                folders.append(folder)

            folders.extend(rule.checkouts_named(parts))

        checkouts: dict[Path, Repo] = {}
        for folder in dict.fromkeys(folders):
            if (folder / ".git").exists() and (repo := self.checkout_repo(folder)):
                checkouts[folder] = repo

        if len(set(checkouts.values())) > 1:
            listed = "".join(f"\n  {short_path(folder)}" for folder in sorted(checkouts))
            raise MgitError(f"{len(checkouts)} checkouts found for '{name}', pick one:{listed}")

        return candidates, checkouts

    def named_checkout(self, text: str) -> Path | None:
        """The one checkout `text` names, when it's a short name finding one (see `short_name()`): `mgit info` judges it
        as it would its folder. None for a link, no checkout, or several of the same repo
        """
        text = text.strip()
        if not RE_SHORT_NAME.fullmatch(text):
            return None

        checkouts = self._short_name_lookup(text)[1]
        return next(iter(checkouts)) if len(checkouts) == 1 else None

    def goes_to(self, repo: Repo, folder: Path) -> bool:
        """Whether the rules place `repo` in `folder` (a placeholder's command consulted, if declared)"""
        try:
            return self.place([repo.host, *repo.path.split("/")]).folder == folder

        except MgitError:
            return False

    def short_name(self, name: str, candidates: dict[Repo, Path], checkouts: dict[Path, Repo]) -> list[str]:
        """The repo a short name stands for: the folder it names under a rule's root (`psf/requests`: `~/src/psf/requests`)

        Checkouts first, no network: the one checkout in such a folder, levels above it left out found by looking
        (`requests`: `~/src/*/requests`), says which. Else the rules read back from the folder give the candidates: the
        one answering `git ls-remote` is the repo, among those the rules place in that very folder (not elsewhere, through
        a fallback rule), if any. Several, or none: an error listing them. `candidates` and `checkouts`: from
        `_short_name_lookup()`.
        """
        found = set(checkouts.values())
        if not found and not candidates:
            raise MgitError(f"No rule in {short_path(self.path)} places a checkout at '{name}', and no checkout found")

        if not found:
            git = Git(Path.cwd())

            with ThreadPoolExecutor(max_workers=8) as executor:
                there = [
                    repo
                    for repo, ok in zip(candidates, executor.map(lambda r: self.goes_to(r, candidates[r]), candidates), strict=True)
                    if ok
                ]
                candidates = {repo: candidates[repo] for repo in there} or candidates  # Those placed elsewhere: only if no other
                urls = [self.host(repo.host).fetch_url(repo) for repo in candidates]
                found = {repo for repo, ok in zip(candidates, executor.map(lambda url: answers(git, url), urls), strict=True) if ok}

        if len(found) == 1:
            repo = found.pop()
            return [repo.host, *repo.path.split("/")]

        listed = "".join(f"\n  https://{repo}" for repo in sorted(found or candidates, key=repr))
        if found:
            raise MgitError(f"{len(found)} repos found for '{name}', pick one:{listed}")

        raise MgitError(f"No repo found for '{name}', none of these answer:{listed}")

    def target(self, placement: Placement) -> CloneTarget:
        return CloneTarget(self, placement, self.host(placement.repo.host).fetch_url(placement.repo))

    def host(self, name: str) -> Host:
        return self.hosts.get(name) or Host(name, [])

    def audits(self, folder: Path | None) -> list[FolderAudit]:
        """`mgit clone audit`: `folder`, or every folder the rules place checkouts in, each holding the rules it audits"""
        if folder is not None:
            folder = folder.absolute()  # `~` expanded by the CLI already
            checkout = folder if (folder / ".git").exists() else None  # One checkout: judged within its folder
            folder = folder.parent if checkout else folder
            rules = self.covering(folder)
            if not rules:
                raise MgitError(f"No rule in {short_path(self.path)} places checkouts in {short_path(folder)}")

            return [FolderAudit(self, folder, rules, only=checkout)]

        return [FolderAudit(self, root, self.covering(root)) for root in self.roots()]

    def roots(self) -> list[Path]:
        """Every folder the rules place checkouts in, sorted: the topmost ones (`~/a` covers `~/a/b`)"""
        roots = sorted({rule.root for rule in self.rules})
        return [root for root in roots if not any(other in root.parents for other in roots)]

    def covering(self, folder: Path) -> list[CloneRule]:
        """The rules placing checkouts somewhere under `folder`"""
        return [rule for rule in self.rules if rule.covers(folder)]

    def layout_checkouts(self, folder: Path) -> list[Path]:
        """The checkouts in `folder` along the levels of the rules' folders under it (none when no rule places checkouts
        under it): in a workspace, with those directly in it (`~/projects/{group}/{name}`, `~/ws/ha/{name}`)
        """
        rules = self.covering(folder)
        return FolderAudit(self, folder, rules).find_checkouts(peek=False) if rules else []

    def origin_repo(self, url: str) -> Repo:
        """The repo an `origin` URL points to: all of its path, a clone URL has nothing past the repo"""
        segments = self.unaliased(link_segments(url))
        return Repo(segments[0], segments[1:])


def remove_empty(folders: list[Path]):
    """Remove `folders` (outermost first), the innermost first, leaving any that isn't empty"""
    for path in reversed(folders):
        with contextlib.suppress(OSError):
            path.rmdir()


class CheckoutsFolder:
    """A folder of checkouts a short name names, a level of a rule's folder above them (`astral-sh`: `~/src/astral-sh`,
    with `~/src/{owner}/{name}`), with the checkouts in it and the repo each is of (`None`: no valid `origin`)
    """

    def __init__(self, config: CloneConfig, folder: Path):
        self.folder = folder
        self.checkouts = {path: config.checkout_repo(path) for path in config.layout_checkouts(folder)}


class CloneTarget:
    """Where a link's repo goes, and what is there now"""

    def __init__(self, config: CloneConfig, placement: Placement, url: str):
        self.config = config
        self.placement = placement
        self.repo = placement.repo
        self.rule = placement.rule
        self.folder = placement.folder
        self.url = url
        self.cloned = False
        self.problem: str | None = None  # Why the repo can't go in `folder`
        self._inspect()

    def _inspect(self):
        if not self.folder.exists():
            return

        if not (self.folder / ".git").exists():
            self.problem = "already there, and not a git checkout"
            return

        run = Git(self.folder).run("remote", "get-url", "origin")
        if not run.ok:
            self.problem = "already there, a checkout with no origin"
            return

        try:
            origin = self.config.origin_repo(run.output)

        except MgitError:
            origin = None

        if origin == self.repo:
            self.cloned = True

        else:
            self.problem = f"already there, a checkout of {origin or run.output}"

    @property
    def clone_args(self) -> tuple[str, ...]:
        """The `git clone` that `clone()` runs, from the parent folder (shown by `mgit clone get --dry-run`)"""
        return "clone", "--quiet", "--", self.url, str(self.folder)

    @property
    def push_url(self) -> str | None:
        """The push URL its host declares, set after cloning unless git already pushes there (`pushInsteadOf`...)"""
        return self.config.host(self.repo.host).push_url(self.repo)

    def clone(self) -> GitRun:
        """`git clone <url> <folder>`, nothing more (see docs/clone.md#behavior-to-keep): the parent folders it needs are
        created, and removed again when the clone fails (git removes the folder itself). A push URL the host declares is
        set as `mgit clone repair` would, so that `audit` finds the new checkout ok.
        """
        created = [path for path in reversed(self.folder.parents) if not path.exists()]  # Outermost first
        self.folder.parent.mkdir(parents=True, exist_ok=True)
        try:
            run = Git(self.folder.parent).run(*self.clone_args)

        except BaseException:  # Interrupted (Ctrl-C), or git wanted to ask something
            remove_empty(created)
            raise

        if not run.ok:
            remove_empty(created)
            return run

        self.cloned = True
        repair = OriginRepair.needed(self.folder, self.config.host(self.repo.host), self.repo, self.url)
        push = OriginRepair(self.folder, None, repair.push, repair.pushurl) if repair and repair.push else None  # Fetch: as cloned
        if push and (why := push.run()):
            LOG.warning("%s: cloned, but its push URL isn't set: %s", short_path(self.folder), why)

        return run


def rename_note(answers: bool | None, same: list[Repo]) -> str:
    """` (still answers, ...)`: what the rename check saw of an origin no rule matches, for `mgit clone audit`"""
    if answers is None:
        return ""

    if not answers:
        return " (doesn't answer)"

    if same:
        return f" (still answers, as {' and '.join(map(repr, same))} do: can't tell)"

    return " (still answers, under a name its folder doesn't give)"


class Verdict(enum.Enum):
    """What `mgit clone audit` makes of an entry of an audited folder, the worst first, see docs/clone.md#audit"""

    # Label, plural label, severity, by who acts: `problem` (the rules can't tell where it goes), `manual` (they can, the
    # user acts: mgit moves and removes nothing), `fixable` (`mgit clone repair` does it), `ok`
    NO_ORIGIN = ("no origin", "no origin", "problem")
    NO_RULE = ("origin matches no rule", "origin matches no rule", "problem")
    NOT_PLACEABLE = ("not placeable", "not placeable", "problem")
    MISPLACED = ("misplaced", "misplaced", "manual")
    DUPLICATE = ("duplicate", "duplicates", "manual")
    UNEXPECTED_FILE = ("unexpected file", "unexpected files", "manual")
    NOT_A_CHECKOUT = ("folder not a checkout", "folders not checkouts", "manual")
    NOT_CANONICAL = ("origin not canonical", "origin not canonical", "fixable")
    OK = ("ok", "ok", "ok")

    def __init__(self, label: str, plural: str, severity: str):
        self.label = label
        self.plural = plural
        self.severity = severity


class AuditEntry:
    """A checkout, file or folder found in an audited folder, and its verdict"""

    def __init__(self, path: Path, verdict: Verdict, detail: str | None = None, checkout=False):
        self.path = path
        self.verdict = verdict
        self.detail = detail  # Where it goes, what its origin is, why it can't be placed...
        self.checkout = checkout
        self.placement: Placement | None = None  # Where its `origin` says it goes, when the rules can tell
        self.repair: OriginRepair | None = None  # When its `origin` isn't canonical
        self.failure: tuple[str, str] | None = None  # Not placeable since a placeholder's command failed: which, why
        self.local_work: list[str] | None = None  # Misplaced, or no rule: what only this checkout has (empty: nothing)
        self.repo: Repo | None = None  # The repo its `origin` names (once resolved, renamed), when it could be read
        self.url: str | None = None  # Not placed: its repo's canonical clone URL, else its `origin` as is
        self.answers: bool | None = None  # No rule matching its `origin`: whether that URL still answers, when checked
        self.lookalikes: list[Repo] = []  # No rule matching its `origin`: the repos its folder gives serving the same refs
        self.root: str | None = None  # Its first commit (the smallest, when several), telling its history apart
        self.shares: list[str] = []  # Other checkouts with the same first commit, but another repo: forks, copies, renamed?

    @property
    def noncanonical(self) -> bool:
        return self.repair is not None


class FolderAudit:
    """`mgit clone audit <folder>`: how far what's in `folder` is from what the rules would clone there

    Walks the levels of the rules' folders: a checkout anywhere is judged by its origin, a file or a folder that can't be
    a level of the layout is reported, and looked into once (for checkouts in it), never deeper.
    """

    def __init__(self, config: CloneConfig, folder: Path, rules: list[CloneRule], only: Path | None = None):
        self.config = config
        self.folder = folder
        self.only = only  # Just this checkout in `folder`
        self.rules = rules
        depth = len(folder.parts)
        self.shapes = [[part_regex(part) for part in rule.folder_parts[depth:]] for rule in rules]  # Levels below `folder`
        self.entries: list[AuditEntry] = []  # As they're judged during `scan()`, sorted by path once it's done
        self.checkouts: int | None = None  # How many checkouts `scan()` found, once it has walked `folder`
        self._doing: dict[Path, str] = {}  # What's being done for each checkout being judged, see `activity()`
        self._lock = threading.Lock()

    def __repr__(self):
        return f"FolderAudit({short_path(self.target)})"

    @property
    def target(self) -> Path:
        """What is audited: `folder`, or the one checkout in it"""
        return self.only or self.folder

    def scan(self, workers=8) -> FolderAudit:
        """Find and judge every entry, checkouts looked at `workers` at a time"""
        checkouts = [self.only] if self.only else self.find_checkouts() if self.folder.is_dir() else []
        self.checkouts = len(checkouts)
        with ThreadPoolExecutor(max_workers=workers) as executor:
            for entry in executor.map(self._checkout_entry, checkouts):
                self.entries.append(entry)

        self.entries.sort(key=lambda entry: entry.path)
        self._relate()
        return self

    def activity(self) -> list[tuple[str, str]]:
        """While `scan()` runs: the checkouts being judged (relative to `folder`), and what for, by name"""
        with self._lock:
            doing = list(self._doing.items())

        return sorted((str(path.relative_to(self.folder)), what) for path, what in doing)

    def _step(self, path: Path, what: str | None):
        with self._lock:
            if what:
                self._doing[path] = what

            else:
                self._doing.pop(path, None)

    def repaired(self, dry_run: bool, workers=8) -> Iterator[tuple[AuditEntry, OriginRepair, str | None]]:
        """Each entry needing a repair (`scan()` ran), in order, its repair, and why it wasn't done: `None` when done (to
        do, `dry_run`)
        """
        repairs = [(entry, repair) for entry in self.entries if (repair := entry.repair)]
        with ThreadPoolExecutor(max_workers=workers) as executor:
            problems = executor.map(lambda pair: None if dry_run else pair[1].run(), repairs)
            yield from ((entry, repair, problem) for (entry, repair), problem in zip(repairs, problems, strict=True))

    def _is_level(self, path: Path) -> bool:
        """Whether `path` (not a checkout) can hold checkouts, as a level of a rule's folder"""
        names = path.relative_to(self.folder).parts
        return not path.name.startswith(".") and any(
            len(names) < len(shape) and all(regex.fullmatch(name) for regex, name in zip(shape, names, strict=False))
            for shape in self.shapes
        )

    def find_checkouts(self, peek=True) -> list[Path]:
        """The checkouts along the levels of the rules' folders, sorted, noting what else is there in `entries`
        `peek`: look for checkouts in folders off the layout too, one level in (where they'd be, misplaced)
        """
        checkouts: list[Path] = []
        self._walk(self.folder, checkouts, peek)
        return checkouts

    def _walk(self, folder: Path, checkouts: list[Path], peek: bool):
        for path in sorted(folder.iterdir()):
            if path.name in IGNORED_FILES:
                continue

            if not path.is_dir():
                self.entries.append(AuditEntry(path, Verdict.UNEXPECTED_FILE))

            elif (path / ".git").exists():
                checkouts.append(path)

            elif self._is_level(path):
                self._walk(path, checkouts, peek)

            else:
                self.entries.append(AuditEntry(path, Verdict.NOT_A_CHECKOUT))
                if peek and not path.name.startswith("."):
                    checkouts.extend(sub for sub in sorted(path.iterdir()) if sub.is_dir() and (sub / ".git").exists())

    def _checkout_entry(self, path: Path) -> AuditEntry:
        """Runs in a worker thread: where the origin of the checkout at `path` says it should be"""
        try:
            entry = self._judged(path)
            self._step(path, "reading its history")
            roots = Git(path).run("rev-list", "--max-parents=0", "HEAD")
            entry.root = min(roots.output.split(), default=None) if roots.ok else None
            return entry

        finally:
            self._step(path, None)

    def _relate(self):
        """Once all are judged: duplicates (checkouts of the same repo, the one in its place kept, else the first), and
        checkouts of different repos sharing their history (same first commit): forks, copies, or a rename gone unseen
        """
        clones = [entry for entry in self.entries if entry.checkout and (entry.path / ".git").is_dir()]  # Not worktrees
        copies: dict[Repo, list[AuditEntry]] = {}
        for entry in clones:
            if entry.repo:
                copies.setdefault(entry.repo, []).append(entry)

        for same in copies.values():
            kept = next((entry for entry in same if entry.verdict in (Verdict.OK, Verdict.NOT_CANONICAL)), same[0])
            for entry in same:
                if entry is not kept:
                    entry.verdict, entry.detail = Verdict.DUPLICATE, f"of {kept.path.relative_to(self.folder)}"
                    entry.local_work = LocalWork.lost(entry.path) if entry.local_work is None else entry.local_work

        histories: dict[str, list[AuditEntry]] = {}
        for entry in clones:
            if entry.root and entry.verdict is not Verdict.DUPLICATE:
                histories.setdefault(entry.root, []).append(entry)

        for related in histories.values():
            for entry in related:
                others = (other for other in related if other is not entry and (other.repo is None or other.repo != entry.repo))
                entry.shares = [str(other.path.relative_to(self.folder)) for other in others]

    def _judged(self, path: Path) -> AuditEntry:
        self._step(path, "reading its origin")
        run = Git(path).run("remote", "get-url", "origin")
        if not run.ok:
            return AuditEntry(path, Verdict.NO_ORIGIN, checkout=True)

        url = run.output
        try:
            segments = self.config.unaliased(link_segments(url))

        except MgitError:
            entry = AuditEntry(path, Verdict.NO_RULE, url, checkout=True)
            entry.url = url
            return entry

        renamed = None
        if not (matching := self.config.matching(segments)):
            self._step(path, "checking for a rename")
            answers, same = self.config.renamed(path, segments, url)
            if len(same) != 1:
                self._step(path, "looking for local work")
                entry = AuditEntry(path, Verdict.NO_RULE, f"{'/'.join(segments)}{rename_note(answers, same)}", checkout=True)
                entry.local_work = LocalWork.lost(path)
                entry.repo = Repo(segments[0], segments[1:])
                entry.url = self.config.host(entry.repo.host).fetch_url(entry.repo)
                entry.answers, entry.lookalikes = answers, same
                return entry

            renamed = same[0]
            segments = [renamed.host, *renamed.path.split("/")]
            matching = self.config.matching(segments)

        declared = matching[0].declared if matching else None
        self._step(path, f"looking up its {declared.name}" if declared and declared.command else "placing it")
        try:
            placement = self.config.place(segments)

        except MgitError as e:
            entry = AuditEntry(path, Verdict.NOT_PLACEABLE, str(e), checkout=True)
            entry.failure = e.failure if isinstance(e, NoKnownValue) else None
            entry.repo = Repo(segments[0], segments[1:])
            entry.url = self.config.host(entry.repo.host).fetch_url(entry.repo)
            return entry

        repo, folder = placement.repo, placement.folder
        repair = OriginRepair.needed(path, self.config.host(repo.host), repo, url)
        notes = [f"renamed {repo}"] if renamed else []
        if placement.declared_source:
            notes.append(placement.declared_source)

        why = f" ({', '.join(notes)})" if notes else ""
        if folder != path:
            self._step(path, "looking for local work")
            entry = AuditEntry(path, Verdict.MISPLACED, f"-> {short_path(folder)}{why}", checkout=True)
            entry.local_work = LocalWork.lost(path)

        else:
            entry = AuditEntry(path, Verdict.NOT_CANONICAL if repair else Verdict.OK, why.strip() if renamed else None, checkout=True)

        entry.placement = placement
        entry.repo = repo
        entry.repair = repair
        return entry


class OriginRepair:
    """Setting a checkout's `origin` to its canonical URLs (`mgit clone repair`), see docs/clone.md#repair

    Each new URL must answer `git ls-remote` first, and `git remote get-url` must give them back after.
    """

    def __init__(self, path: Path, fetch: tuple[str, str] | None, push: tuple[str, str] | None, pushurl: bool):
        self.path = path
        self.fetch = fetch  # (current, canonical) fetch URL, when they differ
        self.push = push  # (current, canonical) push URL, when they differ and push is checked
        self.pushurl = pushurl  # Whether `remote.origin.pushurl` is set

    @classmethod
    def needed(cls, path: Path, host: Host, repo: Repo, url: str) -> OriginRepair | None:
        """Runs in a worker thread: the repair `origin` needs, if any (`url`: its current fetch URL)"""
        fetch = host.fetch_url(repo)
        fetch_fix = (url, fetch) if url != fetch else None
        push = host.push_url(repo)
        push_fix = None
        pushurl = False
        if push:
            git = Git(path)
            current = git.run("remote", "get-url", "--push", "origin").output
            push_fix = (current, push) if current != push else None
            pushurl = git.run("config", "--get", "remote.origin.pushurl").ok

        return cls(path, fetch_fix, push_fix, pushurl) if fetch_fix or push_fix else None

    @property
    def commands(self) -> list[tuple[str, ...]]:
        """The git commands the repair runs: the push URL is only written when fixing the fetch URL won't do"""
        commands: list[tuple[str, ...]] = []
        if self.fetch:
            commands.append(("remote", "set-url", "origin", self.fetch[1]))

        if self.push and (self.pushurl or not self.fetch or self.push[1] != self.fetch[1]):
            commands.append(("remote", "set-url", "--push", "origin", self.push[1]))

        return commands

    def run(self) -> str | None:
        """Runs in a worker thread: the repair, `None` when done, else why it wasn't (nothing written then, unless said)"""
        git = Git(self.path)
        wanted = {fix[1] for fix in (self.fetch, self.push) if fix}
        for url in sorted(wanted):
            try:
                check = git.run("ls-remote", url, "HEAD")

            except GitPrompted:
                return f"{url} wants credentials"

            if not check.ok:
                return f"{url} doesn't answer: {check.error or check.exit_code}"

        for args in self.commands:
            run = git.run(*args)
            if not run.ok:
                return f"`git {' '.join(args)}` failed: {run.error}"

        fetch = git.run("remote", "get-url", "origin").output
        push = git.run("remote", "get-url", "--push", "origin").output
        if self.fetch and fetch != self.fetch[1]:
            return f"origin set, but git gives {fetch} back (an `insteadOf` rule?)"

        if self.push and push != self.push[1]:
            return f"push URL set, but git gives {push} back (a `pushInsteadOf` rule?)"

        return None
