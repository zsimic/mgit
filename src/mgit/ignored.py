"""`mgit report ignored`: what git ignores in a checkout, which rule says so, and what's worth a look, see docs/ignored.md"""

from __future__ import annotations

import enum
import re
from collections import defaultdict
from dataclasses import dataclass
from functools import cached_property
from itertools import batched
from pathlib import Path, PurePosixPath
from typing import ClassVar, TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

    from mgit.git import JsonObject
    from mgit.model import Checkout


def readable(path: str) -> str:
    """`path` as read by `Git.lossless()`, with `�` for the bytes that aren't UTF-8: what can be printed"""
    return path.encode(errors="surrogateescape").decode(errors="replace")


class Scope(enum.Enum):
    """Who the rules of a file apply to, in the order they're listed"""

    REPO = "repo"  # Everyone: a `.gitignore`
    CHECKOUT = "checkout"  # This checkout only: `.git/info/exclude`
    USER = "user"  # This user only, in all their checkouts: git's `core.excludesFile`


@dataclass(frozen=True)
class Rule:
    """A line of an ignore file"""

    file: str  # As git says it: relative to the checkout for its own files, else absolute
    line: int
    pattern: str

    @property
    def scope(self) -> Scope:
        if self.file.endswith("/info/exclude"):  # Absolute in a linked worktree
            return Scope.CHECKOUT

        return Scope.REPO if self.folder is not None else Scope.USER

    @property
    def folder(self) -> str | None:
        """Where a `.gitignore` of the repo is, ending with `/` (empty at the root). None for the other files."""
        folder, _, name = self.file.rpartition("/")
        if name != ".gitignore" or self.file.startswith("/"):
            return None

        return f"{folder}/" if folder else ""

    @property
    def order(self) -> tuple[int, tuple[str, ...], int]:
        """As one reads them: by file, the root's `.gitignore` first, then by line"""
        return list(Scope).index(self.scope), PurePosixPath(self.folder or "").parts, self.line

    def as_json(self) -> JsonObject:
        return {"scope": self.scope.value, "file": readable(self.file), "line": self.line, "pattern": readable(self.pattern)}


def rule_json(rule: Rule | None) -> JsonObject | None:
    return rule.as_json() if rule else None


@dataclass(frozen=True)
class IgnoredEntry:
    """A file, or a folder ignored as a whole (ending with `/`)"""

    path: str
    rule: Rule | None  # None when git didn't tell

    def as_json(self) -> JsonObject:
        return {"path": readable(self.path), "rule": rule_json(self.rule)}


@dataclass(frozen=True)
class KnownFile:
    """What nobody means to commit: `path` is the whole folder (ending with `/`) for a file in a generated one"""

    path: str
    is_secret: bool = False
    is_personal: bool = False  # Comes from the user's system, not from the project: ignoring it is up to each one


class KnownFiles:
    """Finds them by name, with a look at the file when its name isn't enough. Few names, tried on real repos: see docs/ignored.md"""

    generated_folders: ClassVar = re.compile(
        r"__pycache__|node_modules|\.(?:venv|tox|nox|mypy_cache|pytest_cache|ruff_cache|ipynb_checkpoints|gradle|terraform)"
    )
    venv_folders: ClassVar = re.compile(r"\.?v?env")  # Only with a `pyvenv.cfg`: also the name of modules, and of folders of settings
    generated_files: ClassVar = re.compile(r".*\.py[co]", re.DOTALL)
    personal_files: ClassVar = re.compile(r"\.DS_Store|Thumbs\.db")
    private_keys: ClassVar = re.compile(r"id_(?:rsa|dsa|ecdsa|ed25519)(?:_sk)?")
    maybe_keys: ClassVar = re.compile(r".*\.(?:pem|key)", re.DOTALL)
    private_key: ClassVar = re.compile(rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----")
    looked_at = 64 * 1024  # Bytes: a key can come after the certificates it goes with

    # What's in there is made up, or someone else's
    quiet_folders: ClassVar = re.compile(
        r"(?:.*[-_.])?(?:tests?|testing|testdata|specs?|fixtures?|bench|benchmarks?|examples?|samples?|demos?|docs?)(?:[-_.].*)?"
        r"|(?-i:.*[a-z0-9]Tests?|tests?[A-Z].*)"  # Gradle's `integrationTest`, `testFixtures`: not `latest`
        r"|_?vendor|vendored|third[-_]party|site-packages",
        re.IGNORECASE | re.DOTALL,
    )

    def __init__(self, root: Path):
        self.root = root
        self._folders: dict[str, KnownFile | bool] = {"": True}

    def __repr__(self):
        return f"KnownFiles({self.root})"

    def find(self, path: str) -> KnownFile | None:
        folder, slash, name = path.rpartition("/")
        found = self._folder(folder + slash)
        if isinstance(found, KnownFile):
            return found

        if not found or not name:
            return None

        if self.personal_files.fullmatch(name):
            return KnownFile(path, is_personal=True)

        if self.generated_files.fullmatch(name):
            return KnownFile(path)

        if self.private_keys.fullmatch(name) or (self.maybe_keys.fullmatch(name) and self._holds_private_key(path)):
            return KnownFile(path, is_secret=True)

        return None

    def is_quiet(self, folder: str) -> bool:
        """Whether `folder` (ending with `/`, empty for the root) is one of tests, docs..., or is in one"""
        return self._folder(folder) is False

    def _folder(self, folder: str) -> KnownFile | bool:
        """The generated folder that `folder` is, or is in. Else whether to look at its files."""
        found = self._folders.get(folder)
        if found is None:
            parent, slash, name = folder[:-1].rpartition("/")
            found = self._folder(parent + slash)
            if found is True:
                if self.generated_folders.fullmatch(name) or (self.venv_folders.fullmatch(name) and self._is_file(f"{folder}pyvenv.cfg")):
                    found = KnownFile(folder)

                else:
                    found = not self.quiet_folders.fullmatch(name)

            self._folders[folder] = found

        return found

    def _is_file(self, path: str) -> bool:
        try:
            return (self.root / path).is_file()

        except OSError:
            return False

    def _holds_private_key(self, path: str) -> bool:
        """No when it can't be read, or isn't there: a file deleted here, but still committed"""
        try:
            if not self._is_file(path):  # A pipe would block
                return False

            with (self.root / path).open("rb") as f:
                return bool(self.private_key.search(f.read(self.looked_at)))

        except OSError:
            return False


@dataclass(frozen=True)
class Tooling:
    """What the tools of a kind of project leave in its checkout. Few, and tried on real repos: see docs/ignored.md"""

    project_files: tuple[str, ...]  # Any of them at the root says it's such a project
    leaves: dict[str, str]  # Folder -> a file it would have: `*.pyc` does as well as `__pycache__/`

    known: ClassVar[list[Tooling]]

    def project_file(self, committed: Collection[str]) -> str | None:
        return next((name for name in self.project_files if name in committed), None)


Tooling.known = [
    Tooling(("pyproject.toml", "setup.py"), {".venv/": "pyvenv.cfg", "__pycache__/": "a.pyc"}),
    Tooling(("package.json",), {"node_modules/": "a"}),
    Tooling(("Cargo.toml",), {"target/": "a"}),
    Tooling(("pom.xml",), {"target/": "a"}),
    Tooling(("build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"), {".gradle/": "a", "build/": "a"}),
]


class HintKind(enum.Enum):
    """In the order they're shown"""

    COMMITTED = "committed, not ignored"
    UNTRACKED = "untracked, not ignored"  # One `git add .` away from being committed
    MISSING = "missing from .gitignore"  # There or not: what the project's tools will leave
    COMMITTED_IGNORED = "committed, but ignored"
    ONLY_YOU = "ignored only for you"


@dataclass(frozen=True)
class Hint:
    """Files that may be ignored, or not, by mistake: mgit can't know what was meant"""

    kind: HintKind
    paths: list[str]
    rule: Rule | None = None  # The one ignoring them
    is_secret: bool = False
    project_file: str | None = None  # Why they're expected in the `.gitignore`

    @property
    def order(self) -> tuple[bool, int, int, int]:
        """Secrets first. For files committed though ignored, a rule of the user's own last (a matter of taste, not the repo's mistake),
        and the one with the most files first.
        """
        scope = list(Scope).index(self.rule.scope) if self.rule else 0
        return not self.is_secret, list(HintKind).index(self.kind), scope, -len(self.paths)

    def as_json(self) -> JsonObject:
        paths = [readable(path) for path in self.paths]
        return {
            "kind": self.kind.name.lower().replace("_", "-"),
            "secret": self.is_secret,
            "paths": paths,
            "rule": rule_json(self.rule),
            "project_file": self.project_file,
        }


class Ignored:
    """What git ignores in a checkout, as of now, with a hint for what looks like a mistake"""

    def __init__(self, checkout: Checkout):
        self.checkout = checkout
        self.git = checkout.git.lossless()  # Paths are piped back in
        self.known = KnownFiles(checkout.path)
        listed = self._list("--others", "--ignored", "--directory")  # A folder ignored as a whole is one entry, never walked into
        self._committed = set(self._list("--cached"))
        self._committed_ignored = self._list("--cached", "--ignored")
        self._expected = [
            (project_file, folder, f"{folder}{file}")
            for tooling in Tooling.known
            if (project_file := tooling.project_file(self._committed))
            for folder, file in tooling.leaves.items()
        ]
        paths = [*listed, *self._committed_ignored, *(path for _, _, path in self._expected)]
        self._rules = self._read_rules([path for path in paths if not self._is_behind_link(path)])
        self.entries = self._read_entries(listed)

    def __repr__(self):
        return f"Ignored({self.checkout}, {len(self.entries)} entries)"

    def _list(self, *args: str) -> list[str]:
        """Each path once: git repeats those in conflict"""
        return list(dict.fromkeys(self.git.run("ls-files", "-z", *args, "--exclude-standard").checked().records))

    def _is_behind_link(self, path: str) -> bool:
        """In a folder replaced by a symbolic link (a committed one, or `.venv`): `check-ignore` stops at the first one"""
        return any((self.checkout.path / parent).is_symlink() for parent in PurePosixPath(path).parents if parent.name)

    def _read_rules(self, paths: list[str]) -> dict[str, Rule]:
        """The rule ignoring each of `paths`: the last one matching, as git has it"""
        if not paths:
            return {}

        # `--no-index`: committed files too. Exits with 1 when no rule matches.
        run = self.git.run("check-ignore", "-z", "-v", "--no-index", "--stdin", stdin="".join(f"{path}\0" for path in paths))
        if run.exit_code != 1:
            run.checked()

        fields = run.stdout.split("\0")[:-1]  # Not `records`: they come 4 by 4
        return {
            path: Rule(file, int(line), pattern)
            for file, line, pattern, path in batched(fields, 4, strict=True)
            if not pattern.startswith("!")  # Not ignored itself: a folder listed for the files in it, `!*/` in its own `.gitignore`
        }

    def _read_entries(self, listed: list[str]) -> list[IgnoredEntry]:
        """Without the folders that only hold ignored files, they have no rule of their own. Without what's in a folder that has one:
        git lists both when the rule is in that folder, `*` in `.venv/.gitignore`.
        """
        entries: list[IgnoredEntry] = []
        for path in listed:  # Sorted: a folder comes right before what's in it
            within = entries[-1].path if entries else ""
            if within.endswith("/") and path.startswith(within):
                continue

            rule = self._rules.get(path)
            if rule or not path.endswith("/"):
                entries.append(IgnoredEntry(path, rule))

        return entries

    @cached_property
    def by_rule(self) -> list[tuple[Rule | None, list[str]]]:
        """In the order of the rules, then what git gave no rule for"""
        found: dict[Rule | None, list[str]] = defaultdict(list)
        for entry in self.entries:
            found[entry.rule].append(entry.path)

        return sorted(found.items(), key=lambda item: (item[0] is None, item[0].order if item[0] else ()))

    @cached_property
    def hints(self) -> list[Hint]:
        found: dict[tuple[HintKind, Rule | None, bool], dict[str, None]] = defaultdict(dict)  # Paths in order, each once
        ignored = set(self._committed_ignored)
        committed = sorted(self._committed - ignored)

        def add(kind: HintKind, path: str, rule: Rule | None = None, is_secret=False):
            found[kind, rule, is_secret][path] = None

        for path in self._committed_ignored:
            if self._is_behind_link(path):
                continue

            rule = self._rules.get(path)
            known = self.known.find(path)
            is_secret = bool(known and known.is_secret)
            if is_secret or not self._is_on_purpose(path, rule):
                add(HintKind.COMMITTED_IGNORED, path, rule, is_secret)

        for kind, files in ((HintKind.COMMITTED, committed), (HintKind.UNTRACKED, self._list("--others"))):
            for known in self._find_known(files):
                add(kind, known.path, is_secret=known.is_secret)

        for entry in self.entries:
            if entry.rule and entry.rule.scope is not Scope.REPO:
                known = self.known.find(entry.path)
                if known and not known.is_personal and not self._ignores_itself(entry.path):
                    add(HintKind.ONLY_YOU, entry.path, entry.rule, known.is_secret)

        hints = [Hint(kind, list(paths), rule, is_secret) for (kind, rule, is_secret), paths in found.items()]
        return sorted([*hints, *self._missing(hints)], key=lambda hint: hint.order)

    def _missing(self, others: list[Hint]) -> list[Hint]:
        """What the `.gitignore` at the root should have, not said when one of the `others` is about such a folder already"""
        said = [f"/{path}" for hint in others if hint.kind is not HintKind.COMMITTED_IGNORED for path in hint.paths]
        found: dict[str, list[str]] = defaultdict(list)
        for project_file, folder, path in self._expected:
            rule = self._rules.get(path)
            in_root_file = rule is not None and rule.folder == ""  # Not the user's own rule, nor `*` in `.venv/.gitignore`
            if not in_root_file and not self._is_behind_link(path) and not any(other.endswith(f"/{folder}") for other in said):
                found[project_file].append(folder)

        return [Hint(HintKind.MISSING, folders, project_file=project_file) for project_file, folders in found.items()]

    def as_json(self) -> JsonObject:
        return {"ignored": [entry.as_json() for entry in self.entries], "hints": [hint.as_json() for hint in self.hints]}

    def _find_known(self, paths: Iterable[str]) -> Iterable[KnownFile]:
        return (known for path in paths if (known := self.known.find(path)))

    def _is_on_purpose(self, path: str, rule: Rule | None) -> bool:
        """Committed though ignored: a file there to have its folder committed, or anything a `.gitignore` made for tests ignores"""
        folder, slash, name = path.rpartition("/")
        if name == ".gitkeep":
            return True

        if rule is None or rule.folder is None:
            return False

        if name == ".gitignore" and rule.pattern in ("*", "/*") and rule.folder == folder + slash:
            return True

        return self.known.is_quiet(rule.folder)

    def _ignores_itself(self, path: str) -> bool:
        """A folder made with a `*` in its own `.gitignore`, as `uv venv` does: ignored for everyone"""
        try:
            return path.endswith("/") and "*" in (self.checkout.path / path / ".gitignore").read_text(errors="replace").split()

        except OSError:
            return False
