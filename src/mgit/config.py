"""The config file, and what its sections describe: clone rules, hosts, commands, bots, see docs/config.md

Below the model: it knows of folders and URLs, and asks git no more than a checkout's remotes.
"""

from __future__ import annotations

import contextlib
import errno
import json
import os
import re
import shlex
import subprocess
import threading
from dataclasses import dataclass
from functools import cached_property
from itertools import takewhile
from pathlib import Path
from typing import ClassVar, TYPE_CHECKING

from mgit.git import CulpritError, Git, is_checkout, LOG, MgitError, required, short_path
from mgit.repo_arg import clipped, Link

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence

CONFIG_DOCS = "https://zsimic.github.io/mgit/config/"  # The user guide's page, from guide/config.md
FOLDERS_DOCS = "https://zsimic.github.io/mgit/rules/#share-rules-with-a-team"  # From guide/rules.md
CHANGELOG = "https://zsimic.github.io/mgit/changelog/"
BUILTIN_ALIASES = {  # Well-known other names of public hosts, on top of the config's, see docs/config.md#hosts
    "github.com": ["sourcegraph.com/github.com", "sourcegraph.com/r/github.com"],
    "gitlab.com": ["sourcegraph.com/gitlab.com", "sourcegraph.com/r/gitlab.com"],
}
RE_PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
COMMAND_TIMEOUT = 10  # Seconds a command of `[commands]` has to answer for one repo
COMMANDS_AT_ONCE = 8  # Side by side, each for its repo. One batch's worth of failures in a row: it's not run anymore.
DONT_ASK_AGAIN = 2  # Exit code of a command that can't answer for any repo now. Usage errors often have it too (`argparse`, `click`).
NAME_MAX = 255  # Characters a folder's name can have, on all usual disks
RE_VALUE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")  # What a command may answer: a plain folder name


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


def entries_in(folder: Path) -> list[Path]:
    """What's in `folder`, sorted. One that can't be read doesn't hide the checkouts elsewhere: a warning, and nothing in it"""
    try:
        return sorted(folder.iterdir())

    except PermissionError as e:
        LOG.warning("Can't look in %s: %s", short_path(folder), e.strerror)
        return []


def part_regex(part: str) -> re.Pattern[str]:
    """Regex for one level of a rule's folder: its placeholders match anything"""
    return re.compile(".+".join(re.escape(literal) for literal in RE_PLACEHOLDER.split(part)[::2]))


def starter_config(host: str) -> str:
    """A first `[clone]` rule, for the repos of `host`: shown when there's no config"""
    return f"[clone]\n{clipped(host, 100)}/{{owner}}/{{name}} = ~/src/{{owner}}/{{name}}"


def former_config(path: Path) -> str:
    """What to say of a config file that mgit 2 read, for those who upgrade"""
    return f"{short_path(path)} is from mgit 2, and not read anymore: see {CHANGELOG} to rewrite it as `mgit.ini`"


class NoConfigError(MgitError):
    """No config file at `path`: the message suggests a first rule to paste (`starter`), `render.problem()` colors it"""

    docs = CONFIG_DOCS

    def __init__(self, path: Path, starter: str, former: Path | None = None):
        self.path = path
        self.starter = starter
        self.note = former_config(former) if former else None
        example = "\n".join(f"  {line}" for line in starter.splitlines())
        end = f"More in {self.docs}" + (f"\n{self.note}" if self.note else "")
        super().__init__(f"No config file {short_path(path)}: it says where repos go, for example:\n\n{example}\n\n{end}")


class UnnamedFolderError(MgitError):
    """The rule for `repo` starts with a folder that `[folders]` doesn't name: `render.problem()` shows the line to add (`starter`)"""

    docs = FOLDERS_DOCS

    def __init__(self, repo: str, rule: CloneRule, path: Path):
        self.repo = repo
        self.rules_file = rule.line.path.name
        self.path = path
        self.starter = f"[folders]\n{rule.unnamed} = ~/{rule.unnamed}"
        self.needed = f"`{rule.unnamed} = <folder>` under [folders], in {short_path(path)}"
        super().__init__(f"No folder for {repo}: {self.rules_file} has a rule for it, that needs {self.needed}")


class Repo:
    """A repo as its canonical host and path (`github.com`, `psf/requests`): one name per repo, whatever the link was"""

    def __init__(self, host: str, path: list[str]):
        self.host = host.lower()
        self.path = "/".join(path)

    def __repr__(self):
        return f"{self.host}/{self.path}"

    def __eq__(self, other):
        return isinstance(other, Repo) and repr(self).casefold() == repr(other).casefold()  # Forges ignore case

    def __hash__(self):
        return hash(repr(self).casefold())


class RepoPaths:
    """How much of a web link names the repo. An unknown host needs an exact rule for the entire path."""

    def problem(self, _host: str, _levels: int, /) -> str | None:
        """Why no repo on this host has that many levels."""
        return None

    def levels_in(self, path: list[str], /) -> int:
        return len(path)


class GitHubPaths(RepoPaths):
    """Always `owner/name`, its pages come after"""

    def problem(self, host: str, levels: int, /) -> str | None:
        return None if levels == 2 else f"a repo on {host} is `owner/name`"

    def levels_in(self, _path: list[str], /) -> int:
        return 2


class GitLabPaths(RepoPaths):
    """A project can be in groups of groups, its pages come after a `/-/`. They didn't in old links: those to files are told by
    names that no project can have. Other suffixes (`/issues/3`) can be repo paths, so keep them.
    """

    def problem(self, host: str, levels: int, /) -> str | None:
        return None if levels >= 2 else f"a repo on {host} is `group/name`, or deeper"

    def levels_in(self, path: list[str], /) -> int:
        return next((i for i, name in enumerate(path) if i >= 2 and name in Link.file_views), len(path))


class Host:
    """A host repos are cloned from, the other names it goes by (a web UI host, a code search prefix), and the URLs a
    checkout's `origin` should use: its lines in `[aliases]`, `[forges]`, `[fetch]` and `[push]`, see docs/config.md#hosts
    """

    forges: ClassVar[dict[str, RepoPaths]] = {"github": GitHubPaths(), "gitlab": GitLabPaths()}
    public: ClassVar = {"github.com": "github", "gitlab.com": "gitlab"}

    default_fetch = "https://{host}/{path}.git"

    def __init__(self, name: str):
        self.name = name
        self.aliases: list[list[str]] = []  # Each as segments, `search.example.com/r/git.example.com` -> 3 segments
        self.forge: str | None = self.public.get(name.lower())
        self.fetch = self.default_fetch
        self.push: str | None = None  # `None`: push isn't checked, git pushes where it does (`pushInsteadOf`, `pushurl`, the fetch URL)

    @property
    def paths(self) -> RepoPaths:
        return self.forges[self.forge] if self.forge else RepoPaths()

    @classmethod
    def from_config(cls, config: ConfigFiles) -> dict[str, Host]:
        """The hosts that `[aliases]`, `[forges]`, `[fetch]` and `[push]` name"""
        aliases = {tuple(cls.segments(line, line.left.lower())): line for line in config.lines("aliases")}
        hosts: dict[str, Host] = {}

        def named(line: ConfigLine, text: str) -> Host:
            name, *path = cls.segments(line, text)
            if path:
                raise line.problem(f"'{text}' isn't a host alone, like `git.example.com`")

            if alias := aliases.get((name,)):
                raise line.problem(f"{name} is itself an alias, of {alias.right}")

            return hosts.setdefault(name, cls(name))

        for alias, line in aliases.items():
            named(line, line.right).aliases.append(list(alias))

        for line in config.lines("forges"):
            host = named(line, line.left)
            forge = line.right.lower()
            if forge not in cls.forges:
                raise line.problem("expected `github` or `gitlab`")

            if host.forge and host.forge != forge:
                raise line.problem(f"{host.name} already uses {host.forge}")

            host.forge = forge

        for line in config.lines("fetch"):
            named(line, line.left).fetch = cls.template(line)

        for line in config.lines("push"):
            named(line, line.left).push = cls.template(line)

        return hosts

    @staticmethod
    def segments(line: ConfigLine, text: str) -> list[str]:
        try:
            return Link.with_host(text).segments

        except MgitError:
            raise line.problem(f"'{text}' doesn't start with a host") from None

    @staticmethod
    def template(line: ConfigLine) -> str:
        if "{path}" not in line.right:
            raise line.problem("a URL with `{path}` goes on the right")

        return line.right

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


class NoKnownValue(MgitError):
    """The command of a rule's placeholder has no value fitting the repo: `MgitConfig.place()` tries the next rule, unless it `failed`"""

    def __init__(self, repo: Repo, name: str, why: str, failed=False, hint=""):
        said = ": ".join(part for part in ("failed" if failed else "", why, hint) if part)
        super().__init__(f"{repo}: no known {name} (its command {said})")
        self.name = name
        self.why = why
        self.failed = failed
        self.hint = hint

    @property
    def reason(self) -> str:
        """Why there's none: in the command's own words, if it had any"""
        return self.hint or f"its command {self.why}"

    @property
    def command_failure(self) -> str:
        """What's wrong with the command, whatever the repo: for when it failed"""
        return f"[commands] {self.name} failed: {self.why}"


@dataclass(frozen=True)
class CommandAnswer:
    """What a command said of a repo: a value, or why there's none. Having `failed`, it may well have one another time."""

    value: str | None = None
    why: str = ""
    failed: bool = False
    hint: str = ""  # What the command said on stderr, giving nothing


class PlaceholderCommand:
    """A line of `[commands]`, `group = nfty git group {url}`: run with the link of a repo, it prints what `{group}` is for it

    It can take the folder that has the groups too, as `{folder}`. Nothing printed, and exit code 0: there's none. Any other
    exit code, or something else than a plain folder name: it failed, for good with `DONT_ASK_AGAIN`. See docs/config.md#commands.
    """

    def __init__(self, line: ConfigLine):
        self.name = line.placeholder
        self.command = line.right  # As configured
        try:
            self.args = [os.path.expanduser(arg) for arg in shlex.split(self.command)]

        except ValueError as e:
            raise line.problem(f"can't split the command in words: {e}") from None

        if not any("{url}" in arg for arg in self.args):
            raise line.problem("the command needs a `{url}`: it's where the repo's link goes")

        self.needs_folder = any("{folder}" in arg for arg in self.args)
        self._answers: dict[tuple[Repo, Path | None], CommandAnswer] = {}  # This run's: it runs once per repo (and folder)
        self._pending: dict[tuple[Repo, Path | None], threading.Lock] = {}
        self._failures = 0  # In a row
        self._broken: str | None = None  # Why it's not run anymore
        self._lock = threading.Lock()  # `mgit upkeep audit-clones` asks from worker threads

    def __repr__(self):
        return f"{self.name} = {self.command}"

    def folder_in(self, parts: Sequence[str]) -> Path:
        """What `{folder}` is for a rule's folder, given as `parts`: what comes before the placeholder, `~/dev` in `~/dev/{group}/{name}`"""
        return Path(*takewhile(lambda part: f"{{{self.name}}}" not in part, parts))

    def lookup(self, repo: Repo, folder: Path) -> str:
        """The value of the placeholder for `repo`, `NoKnownValue` raised when there's none. `folder`: see `folder_in()`"""
        key = repo, folder if self.needs_folder else None
        with self._lock:
            lock = self._pending.setdefault(key, threading.Lock())

        with lock:  # Two clones of one repo can be audited at once. Other repos needn't wait.
            if key not in self._answers:
                self._answers[key] = CommandAnswer(why=self._broken, failed=True) if self._broken else self._ask(repo, folder)

            answer = self._answers[key]
        if answer.value is None:
            raise NoKnownValue(repo, self.name, answer.why, answer.failed, answer.hint)

        return answer.value

    def _ask(self, repo: Repo, folder: Path) -> CommandAnswer:
        """Run the command for `repo`. One that can't be run, says not to ask again, or keeps failing, is broken, even if it
        worked before: a warning, then it's not run anymore, and fails for every other repo. Each could else take
        `COMMAND_TIMEOUT`.
        """
        args = [arg.replace("{folder}", str(folder)).replace("{url}", f"https://{repo}") for arg in self.args]
        try:
            run = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=COMMAND_TIMEOUT, check=False)  # noqa: S603

        except (OSError, UnicodeError) as e:
            return self._failed(str(e), for_good=True)

        except subprocess.TimeoutExpired as e:
            return self._failed(f"timed out after {e.timeout}s")

        note = run.stderr.strip().splitlines()[-1].strip() if run.stderr.strip() else ""
        if run.returncode:
            return self._failed(note or f"exit code {run.returncode}", for_good=run.returncode == DONT_ASK_AGAIN)

        value = run.stdout.strip()
        if value and not RE_VALUE.fullmatch(value):
            return self._failed(f"it gave '{clipped(' '.join(value.split()))}', not a plain folder name")

        with self._lock:
            self._failures = 0

        return CommandAnswer(value) if value else CommandAnswer(why="gave nothing", hint=note)

    def _failed(self, why: str, for_good=False) -> CommandAnswer:
        """The answer when it failed: after too many in a row, don't run the command anymore, and warn once"""
        with self._lock:
            self._failures += 1
            if not self._broken and (for_good or self._failures >= COMMANDS_AT_ONCE):
                self._broken = why
                said = why if for_good else f"failed {self._failures} times in a row, last: {why}"
                LOG.warning("[commands] %s: %s: not running it anymore", self.name, said)

        return CommandAnswer(why=why, failed=True)


class NamedFolder:
    """A line of `[folders]`, `work = ~/dev`: what `{work}` is at the start of a rule's folder, see docs/config.md#folders"""

    def __init__(self, line: ConfigLine):
        self.name = line.placeholder
        self.folder = line.right.rstrip("/")
        if RE_PLACEHOLDER.search(self.folder) or not Path(os.path.expanduser(line.right)).is_absolute():
            raise line.problem("a folder goes on the right, like `~/dev`")

    def __repr__(self):
        return f"{self.name} = {self.folder}"


class Placement:
    """Where a rule places a repo, and what the command of its placeholder said, if it has one"""

    def __init__(self, rule: CloneRule, repo: Repo, folder: Path, value: str | None = None):
        self.rule = rule
        self.repo = repo
        self.folder = folder
        self.value = value
        self.unknown: NoKnownValue | None = None  # Why a more specific rule, that has a command, doesn't apply

    @property
    def note(self) -> str | None:
        """`group web from command`: what the folder owes to a command"""
        return f"{self.rule.command.name} {self.value} from command" if self.rule.command else None


class CloneRule:
    """A line of `[clone]`, `pattern = folder`: repos matching `pattern` go to `folder`, see docs/config.md

    `{placeholders}` match within one path segment, the folder uses their values. One of them can have a command, that
    tells its value: it's "bound" when it's in the pattern too, that must then match with that value. The folder can start
    with the name of another one.
    """

    def __init__(self, line: ConfigLine, commands: dict[str, PlaceholderCommand], folders: dict[str, NamedFolder]):
        self.line = line
        self.pattern = pattern = line.left
        self.segments = pattern.strip("/").split("/")
        self.specificity = len(RE_PLACEHOLDER.sub("", pattern))  # Literal characters: the most specific rule wins
        names = RE_PLACEHOLDER.findall(pattern)
        start, slash, rest = line.right.partition("/")
        named = m.group(1) if (m := RE_PLACEHOLDER.fullmatch(start)) and m.group(1) not in {*names, *commands} else None
        self.unnamed = named if named not in folders else None  # What its folder starts with, when `[folders]` doesn't name it
        self.folder = folder = f"{folders[named].folder}{slash}{rest}" if named in folders else line.right
        used = dict.fromkeys([*names, *RE_PLACEHOLDER.findall(folder)])
        looked_up = [commands[name] for name in used if name in commands]
        self.command = looked_up[0] if looked_up else None
        self.bound = bool(self.command and self.command.name in names)
        self.folder_parts = Path(os.path.expanduser(folder)).parts
        self.problem = "two placeholders with a command, only one is supported" if len(looked_up) > 1 else self._problem(names, folders)
        self._names: dict[Path, dict[str, list[str]]] = {}  # By folder, see `names_in()`

    def __repr__(self):
        return f"{self.pattern} -> {self.folder}"

    def _problem(self, names: list[str], folders: Collection[str]) -> str | None:
        """Why this rule can't be used, if it can't: reported when loading the config"""
        if self.pattern.startswith(("~", "/")):
            return "the repo goes on the left, its folder on the right"

        if not self._can_match():
            return "a repo is its host, then its path, like `github.com/{owner}/{name}`: no `https://`, `git@`, nor `.git`"

        if any(not name.isidentifier() for name in names):
            return "placeholders are `{name}`, a letter first, letters, digits or `_` after"

        if len(set(names)) < len(names):
            return "a placeholder appears twice"

        if any("}{" in segment for segment in self.segments):
            return "two placeholders in a row can't be told apart"

        used = set(RE_PLACEHOLDER.findall(self.folder))
        looked_up = {self.command.name} if self.command else set()
        if unknown := sorted(used - set(names) - looked_up):
            if unknown[0] in folders:
                return f"`{{{unknown[0]}}}` is a whole folder, it can only come first"

            return f"folder uses {', '.join(unknown)}, not in the pattern, [commands] or [folders]"

        if unused := set(names) - used:
            return f"folder doesn't use {', '.join(sorted(unused))}: different repos would get the same folder"

        if not Path(*self.folder_parts).is_absolute():
            return "folder must be absolute (or start with `~`)"

        command = self.command
        if command and command.needs_folder and RE_PLACEHOLDER.search(str(command.folder_in(self.folder_parts))):
            return f"no placeholder can come before {{{command.name}}}: that's the `{{folder}}` its command gets"

        return None

    def _can_match(self) -> bool:
        """Whether the pattern looks like the `segments` of a link: a pasted URL doesn't, its rule would never apply"""
        host, *path = self.segments
        is_host = bool(RE_PLACEHOLDER.search(host)) or Link.is_host(host)
        return is_host and bool(path) and all(path) and not path[-1].endswith(".git")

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

    def repo_named(self, name: str) -> Repo | None:
        """The repo this rule gives for a base name, if that's all it needs (`github.com/zsimic/{name}`), or if it's the name of
        the one repo it's for
        """
        host, *owners, pattern = self.segments
        if any(RE_PLACEHOLDER.search(part) for part in (host, *owners)):
            return None

        if self.segment_regex(pattern, greedy=False, value=None).fullmatch(name):
            return Repo(host, [*owners, name])

        return None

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
            names = ((folder, name) for folder in folders for same in self.names_in(folder).values() for name in same)
            folders = [folder / name for folder, name in names if regex.fullmatch(name)]

        found = (path for folder in folders for path in self.spellings(folder.joinpath(*parts)))
        return [folder for folder in found if is_checkout(folder) and self.repo_at(folder)]

    def segment_regex(self, segment: str, greedy: bool, value: str | None) -> re.Pattern[str]:
        """Regex for one pattern segment: `value` is the one its placeholder with a command has (`None`: anything). Case is
        ignored, as forges do
        """
        parts = []
        position = 0
        for m in RE_PLACEHOLDER.finditer(segment):
            parts.append(f"(?i:{re.escape(segment[position : m.start()])})")
            name = m.group(1)
            if self.command and name == self.command.name and value is not None:
                parts.append(f"(?P<{name}>(?i:{re.escape(value)}))")

            else:
                parts.append(f"(?P<{name}>.+{'' if greedy else '?'})")

            position = m.end()

        parts.append(f"(?i:{re.escape(segment[position:])})")
        return re.compile("".join(parts))

    def values(self, segments: list[str], greedy=False, value: str | None = None) -> dict[str, str] | None:
        """Placeholder values when this rule matches all of `segments`, `None` otherwise"""
        if len(segments) != len(self.segments):
            return None

        values: dict[str, str] = {}
        for pattern, segment in zip(self.segments, segments, strict=True):
            m = self.segment_regex(pattern, greedy, value).fullmatch(segment)
            if not m or len(segment) > NAME_MAX:  # Neither an owner nor a repo: no folder can have that name
                return None

            values.update(m.groupdict())

        return values

    def placement(self, segments: list[str]) -> Placement:
        """Where the repo `segments` point to goes: raises `MgitError` when a placeholder isn't clear (`NoKnownValue` when its
        command has no fitting value)
        """
        repo = Repo(segments[0], segments[1:])
        value = self.command.lookup(repo, self.command.folder_in(self.folder_parts)) if self.command else None
        known = value if self.bound else None
        values = self.values(segments, value=known)
        if values is None:
            raise NoKnownValue(repo, required(self.command, f"{self.pattern} stopped matching {repo}").name, f"gave {value}, not a fit")

        if values != self.values(segments, greedy=True, value=known):
            raise MgitError(f"{repo}: placeholders in '{self.pattern}' can be split in more than one way")

        path = RE_PLACEHOLDER.sub(lambda m: values[m.group(1)], self.pattern).strip("/").split("/")[1:]
        repo = Repo(repo.host, path)  # Spelled as the rule does, for what's literal in it
        if self.command and value:
            values[self.command.name] = value

        # Splitting a repo name like `..-kit` can produce a parent directory even when the link has none. One that the rule
        # spells out is fine.
        destination = RE_PLACEHOLDER.sub(lambda m: values[m.group(1)], self.folder)
        levels = zip(self.folder.split("/"), destination.split("/"), strict=True)  # No value has a `/`
        if any(part != level and part.lower() in (".", "..", ".git") for level, part in levels):
            raise MgitError(f"{repo}: unsafe checkout folder '{destination}'")

        folder = Path(destination).expanduser()
        return Placement(self, repo, self.on_disk(folder), value)


class ConfigLine:
    """A line of a config file, without its comment: `left = right`, or `text` alone in `[bots]`"""

    def __init__(self, path: Path, number: int, text: str):
        self.path = path
        self.number = number
        self.text = text
        left, _, right = text.partition("=")
        self.left = left.strip()
        self.right = right.strip()

    def __repr__(self):
        return f"{self.where}: {self.text}"

    @property
    def where(self) -> str:
        return f"{short_path(self.path)}:{self.number}"

    @property
    def placeholder(self) -> str:
        """Its left side, when that's the name of a placeholder"""
        if not self.left.isidentifier():
            raise self.problem(f"'{self.left}' can't be a placeholder: letters, digits and `_`, no digit first")

        return self.left

    def problem(self, message: str) -> MgitError:
        return MgitError(f"{self.where}: {message}\n  {self.text}")


class ConfigFile:
    """The lines of a config file, by section. What a line says is for its section's class to check."""

    examples: ClassVar = {  # Its sections, and what a line looks like in each
        "clone": "github.com/{owner}/{name} = ~/src/{owner}/{name}",
        "folders": "work = ~/dev",
        "aliases": "github.example.com = git.example.com",
        "forges": "git.example.com = gitlab",
        "fetch": "github.com = git@github.com:{path}.git",
        "push": "github.com = git@github.com:{path}.git",
        "commands": "group = ~/bin/repo-group {url}",
        "bots": "release-*",
    }
    re_comment = re.compile(r"(^|\s)#.*|^\s*;.*")  # `;` only for a whole line: it can be part of a command
    host_sections = ("aliases", "forges", "fetch", "push")  # A host on the left: its case doesn't matter

    def __init__(self, path: Path, text: str):
        self.path = path
        self.sections: dict[str, dict[str, ConfigLine]] = {name: {} for name in self.examples}  # By what's on the left
        section = None
        for number, content in enumerate(text.splitlines(), 1):
            line = ConfigLine(path, number, self.re_comment.sub("", content).strip())
            if line.text.startswith("["):
                section = self._section(line)

            elif line.text:
                if section is None:
                    raise line.problem("goes under a section, like [clone]")

                self._add(line, section)

    def __repr__(self):
        return f"ConfigFile({short_path(self.path)})"

    @classmethod
    def read(cls, path: Path) -> ConfigFile | None:
        """The file at `path`, `None` when it's not there, anything wrong in it an error"""
        if path.suffix == ".toml" and path.exists():  # Named by `$MGIT_CONFIG`
            raise MgitError(former_config(path))

        try:
            return cls(path, path.read_text(encoding="utf-8"))

        except FileNotFoundError:
            return None

        except (OSError, UnicodeError) as e:
            raise MgitError(f"{short_path(path)}: {e}") from None

    def _section(self, line: ConfigLine) -> str:
        name = line.text[1:-1].strip()
        if not line.text.endswith("]") or name not in self.examples:
            *others, last = [f"[{known}]" for known in self.examples]
            raise line.problem(f"not a section, those are {', '.join(others)} and {last}")

        return name

    def _add(self, line: ConfigLine, section: str):
        if self._is_quoted(line.left) or (section != "commands" and self._is_quoted(line.right)):
            raise line.problem("no quotes nor brackets needed")

        if section != "bots" and not (line.left and line.right):
            raise line.problem(f"expected something like `{self.examples[section]}`")

        key = line.text if section == "bots" else line.left.lower() if section in self.host_sections else line.left
        known = self.sections[section].setdefault(key, line)
        if known is not line:
            raise line.problem(f"already on line {known.number}")

    @staticmethod
    def _is_quoted(text: str) -> bool:
        return text.startswith(('"', "'", "["))


class ConfigFiles:
    """All config files: `mgit.ini`, then the other `.ini` files next to it, see docs/config.md#several-files"""

    def __init__(self, main: Path, others: Iterable[Path] = ()):
        self.main = main
        self.paths = [main, *others]

    def __repr__(self):
        return f"ConfigFiles({', '.join(map(short_path, self.paths))})"

    @classmethod
    def default(cls) -> ConfigFiles:
        """The one file that `$MGIT_CONFIG` names, or those in `mgit/`, in `$XDG_CONFIG_HOME` (`~/.config` by default)"""
        if path := os.environ.get("MGIT_CONFIG"):
            return cls(Path(path).expanduser())

        folder = Path(os.environ.get("XDG_CONFIG_HOME") or "~/.config").expanduser() / "mgit"
        main = folder / "mgit.ini"
        return cls(main, sorted(p for p in folder.glob("*.ini") if p != main and p.is_file() and not p.name.startswith(".")))

    @property
    def former(self) -> Path | None:
        """The `mgit.toml` that mgit 2 read, when there's no `mgit.ini` yet: its rules are missed, without a word of it"""
        path = self.main.parent / "mgit.toml"
        return path if path.is_file() and not self.main.exists() else None

    @cached_property
    def files(self) -> list[ConfigFile]:
        """Those that are there, `mgit.ini` first"""
        return [file for path in self.paths if (file := ConfigFile.read(path))]

    def lines(self, section: str) -> list[ConfigLine]:
        """What they all say in `section`. For the same left side, `mgit.ini` wins: the others may be maintained by a tool, and
        can't break it. Those have to agree: no order between them.
        """
        found: dict[str, ConfigLine] = {}
        for file in self.files:
            for key, line in file.sections[section].items():
                known = found.setdefault(key, line)
                if known.right != line.right and known.path != self.main:
                    raise line.problem(f"also in {known.where}, set differently")

        return list(found.values())

    def check_placeholders(self):
        """A placeholder is either in `[commands]` or in `[folders]`"""
        commands = {line.left: line for line in self.lines("commands")}
        for line in self.lines("folders"):
            if command := commands.get(line.left):
                raise line.problem(f"also in [commands], {command.where}")

    def texts(self) -> list[tuple[Path, str | None]]:
        """Those that are there, with their text as written (`None` when it can't be read): what `mgit config` shows, even when
        something in them is wrong (reported by `MgitConfig.load()`)
        """
        texts: list[tuple[Path, str | None]] = []
        for path in self.paths:
            try:
                texts.append((path, path.read_text(encoding="utf-8")))

            except FileNotFoundError:
                continue

            except (OSError, UnicodeError):
                texts.append((path, None))

        return texts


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
        for path in entries_in(folder):
            if path.is_dir() and is_checkout(path):
                self.checkouts.append(path)

            elif path.is_dir() and self._is_level(path):
                self._walk(path)

            elif path.name not in self.ignored_files:
                self.others.append(path)


class MgitConfig:
    """What the config files say, see docs/config.md"""

    def __init__(self, config: ConfigFiles):
        self.path = config.main
        self.former = config.former
        self.files = [file.path for file in config.files]
        self.hosts = Host.from_config(config)
        claimed = {tuple(alias) for host in self.hosts.values() for alias in host.aliases}
        for name, aliases in BUILTIN_ALIASES.items():  # Added to the config's, which wins for a prefix it claims
            builtin = [segments for alias in aliases if tuple(segments := Link.with_host(alias).segments) not in claimed]
            if builtin:
                self.hosts.setdefault(name, Host(name)).aliases.extend(builtin)

        config.check_placeholders()
        commands = {line.left: PlaceholderCommand(line) for line in config.lines("commands")}
        folders = {line.left: NamedFolder(line) for line in config.lines("folders")}
        self.rules: list[CloneRule] = []
        self.unused_rules: list[CloneRule] = []  # From other files than `mgit.ini`, starting with a folder that nobody named
        for line in config.lines("clone"):
            rule = CloneRule(line, commands, folders)
            if rule.unnamed and line.path != self.path:
                self.unused_rules.append(rule)
                continue

            if rule.problem:
                raise line.problem(rule.problem)

            if (segments := self.unaliased(rule.segments)) != rule.segments:  # Links lose their alias first: it would match none
                raise line.problem(f"starts with an alias, of {segments[0]}: use that one")

            if problem := self.host(segments[0]).paths.problem(segments[0], len(segments) - 1):
                raise line.problem(problem)

            self.rules.append(rule)

        self.bots = [re.compile(".*".join(map(re.escape, line.text.split("*"))), re.IGNORECASE) for line in config.lines("bots")]
        self._remote_urls: dict[tuple[Path, str], str | None] = {}  # By checkout and remote, see `remote_url()`

    @classmethod
    def load(cls, link: Link | None = None) -> MgitConfig:
        """The config. Without any, an error suggesting a first rule, for the host of `link` (what the command was given) if any.
        The same when only other files than `mgit.ini` are there, without a clone rule to use: one that a tool maintains, say.
        """
        config = cls.load_if_any()
        if not config.rules and config.path not in config.files:
            segments = config.repo_segments(link) if link else ["github.com"]
            if not config.matching(segments, config.unused_rules):  # Else `place()` says what that rule needs
                raise NoConfigError(config.path, starter_config(segments[0]), config.former)

        return config

    @classmethod
    def load_if_any(cls) -> MgitConfig:
        """The config, an empty one when there's none: for what works without. Anything wrong in it is an error."""
        return cls(ConfigFiles.default())

    def unaliased(self, segments: list[str]) -> list[str]:
        """`segments` with the longest alias at their start replaced by the host it stands for"""
        best: tuple[int, str] | None = None
        for host in self.hosts.values():
            for alias in host.aliases:
                matches = len(alias) <= len(segments) and [s.lower() for s in segments[: len(alias)]] == alias
                if matches and (best is None or len(alias) > best[0]):
                    best = (len(alias), host.name)

        return segments if best is None else [best[1], *segments[best[0] :]]

    def repo_segments(self, link: Link) -> list[str]:
        """Resolve aliases and page links before matching rules. Never shorten a repo to make a rule fit."""
        name, *path = self.unaliased(link.segments)
        host = self.host(name)
        if not link.is_whole:
            path = path[: host.paths.levels_in(path)]
            if not host.forge:
                for rule in self.rules:
                    depth = len(rule.segments) - 1
                    if depth < len(path) and rule.values([name, *path[:depth]]) is not None:
                        raise link.invalid(f"unclear where the repo ends on {name}: use a clone URL{self._forges_hint(name)}")

        if problem := host.paths.problem(name, len(path)):
            raise link.invalid(problem)

        return [name, *path]

    def _forges_hint(self, host: str) -> str:
        """The line `[forges]` could have for `host`: only what the rules for it agree with, it would else break the config"""
        levels = {len(rule.segments) - 1 for rule in self.rules if rule.segments[0].lower() == host}
        fitting = [forge for forge, paths in Host.forges.items() if not any(paths.problem(host, n) for n in levels)]
        if not fitting:
            return ""

        others = "".join(f" (or `{forge}`)" for forge in fitting[1:])
        return f", or add `{host} = {fitting[0]}`{others} under [forges]"

    def matching(self, segments: list[str], rules: list[CloneRule] | None = None) -> list[CloneRule]:
        """Rules matching this repo, most specific first."""
        choices = self.rules if rules is None else rules
        return sorted((rule for rule in choices if rule.values(segments) is not None), key=lambda r: -r.specificity)

    def place(self, segments: list[str]) -> Placement:
        """Try the next matching rule only if the placeholder command ran but had no fitting value."""
        unknown: NoKnownValue | None = None
        matching = self.matching(segments)
        while matching:
            rule = matching.pop(0)
            if matching and matching[0].specificity == rule.specificity:
                raise MgitError(f"{clipped('/'.join(segments), 80)} matches '{rule.pattern}' and '{matching[0].pattern}' equally")

            try:
                placement = rule.placement(segments)
                placement.unknown = unknown
                return placement

            except NoKnownValue as e:
                if e.failed:
                    raise

                unknown = unknown or e

        if unknown:
            raise unknown

        if unused := self.matching(segments, self.unused_rules):
            repo = "/".join(segments)
            raise UnnamedFolderError(clipped(repo, 80), unused[0], self.path)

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
        return self.hosts.get(name.lower()) or Host(name.lower())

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
        segments = self.unaliased(Link.with_host(url).segments)
        return Repo(segments[0], segments[1:])
