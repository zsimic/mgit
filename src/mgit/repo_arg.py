"""What's given for a `REPO` on the command line, see docs/clone.md#what-a-repo-can-be

Only the text counts: nothing is looked for here, on disk nor on any host.
"""

from __future__ import annotations

import os
import re
from abc import ABC, abstractmethod
from pathlib import Path
from typing import ClassVar

from mgit.git import CulpritError


def clipped(text: str, width=40) -> str:
    """`text` on one line, short enough to be shown in an error: anything can be pasted"""
    text = " ".join(text.split())
    return text if len(text) <= width else f"{text[: width - 1]}…"


class RepoArg(ABC):
    """What a `REPO` can be: a `LocalPath`, a `Link`, a `ShortName` or a `BaseName`

    Creating one checks nothing: `parse()` gives a valid one, or says what's wrong.
    """

    kind: ClassVar[str]  # What to call it in a message
    max_length: ClassVar[int]  # Of its `str()`: what counts of the text given
    can_have_spaces: ClassVar[bool] = False

    def __init__(self, text: str):
        self.text = text  # As given

    @staticmethod
    def parse(text: str) -> RepoArg:
        """What `text` is, from how it's written: the first that it looks like, an error when it isn't a valid one"""
        text = text.strip()
        kinds: tuple[type[RepoArg], ...] = (LocalPath, Link, ShortName, BaseName)  # The last one takes what's left
        arg = next(kind(text) for kind in kinds if kind.looks_like(text))
        arg.validate()
        return arg

    @classmethod
    @abstractmethod
    def looks_like(cls, text: str) -> bool:
        """Whether `text` is meant as one of these, valid or not"""

    def validate(self):
        """Raise `CulpritError` when this can't be what it looks like. Strict: what a short form can't say, a full URL can"""
        if not self.text:
            raise self.invalid("it's empty")

        if not self.can_have_spaces and len(self.text.split()) > 1:
            raise self.invalid("it has spaces")

        if len(str(self)) > self.max_length:
            raise self.invalid(f"too long, {self.max_length:,} characters at most")

    def invalid(self, why: str) -> CulpritError:
        return CulpritError("Not a repo: ", f"'{clipped(self.text)}'", f", {why}")


class LocalPath(RepoArg):
    """`./web/kit`, `~/src/web`, `/src/web`, `.`: a folder, there or not"""

    kind = "a path"
    max_length = 4096  # On Linux, less on macOS: `is_too_long()` asks the OS
    can_have_spaces = True

    def __init__(self, text: str):
        super().__init__(text)
        self.path = Path(os.path.abspath(os.path.expanduser(text)))  # `..` resolved: rules compare folders level by level

    def __repr__(self):
        return str(self.path)

    @classmethod
    def looks_like(cls, text: str) -> bool:
        return text in (".", "..", "~") or text.startswith(("/", "./", "../", "~/"))


class Link(RepoArg):
    """`https://github.com/psf/requests/pull/12`, `git@github.com:psf/requests.git`, `github.com/psf/requests`: a web link, or a
    clone URL, as its `segments`, `[host, *path]`: no scheme, user, port, query, fragment, nor `.git`

    `is_whole`: the link says where the repo ends, all of `segments` is its path. A clone URL does (a `.git`, ssh), as do the
    web paths of GitLab and code search, that go past the repo with `/-/`. Else, there can be more after the repo (`/pull/12`).
    """

    kind = "a link"
    max_length = 4096  # A link to a file has its path
    schemes = ("https", "http", "ssh", "git", "git+https", "git+http", "git+ssh")
    re_host = re.compile(r"[A-Za-z0-9][\w.-]*")
    re_scp_like = re.compile(r"^(?:[^@/]+@)?([^:/]+):(.*)$")  # `git@host:owner/repo`, how ssh clone URLs are often written
    file_views = ("blame", "blob", "commits", "edit", "raw", "tree")  # What follows is in the repo, where a folder can be `x.git`

    def __init__(self, text: str):
        super().__init__(text)
        address = self._address(text)
        scheme, separator, rest = address.partition("://")
        self.scheme = scheme.lower() if separator else None
        is_ssh = self.scheme in ("ssh", "git+ssh")
        if separator:
            authority, _, path = rest.partition("/")
            host = authority.rpartition("@")[2].partition(":")[0]

        elif m := self.re_scp_like.match(address):
            host, path = m.group(1), m.group(2)
            is_ssh = True

        else:
            host, _, path = address.partition("/")

        path, past_repo, _ = path.partition("/-/")
        parts = path.strip("/").split("/")
        ends = is_ssh or bool(past_repo) or self.scheme in ("git", "git+https", "git+http")
        last = self._last(parts, ends)
        self.is_whole = last is not None
        parts = parts if last is None else parts[: last + 1]
        names = [part.partition("@")[0] for part in parts]  # `@rev` dropped: `@` is in no owner or repo name
        self.host = host.lower()
        self.segments = [self.host, *filter(None, [*names[:-1], names[-1].removesuffix(".git")])]

    def __repr__(self):
        return "/".join(self.segments)

    @classmethod
    def looks_like(cls, text: str) -> bool:
        """A dot before the first `/` makes it a host: `github.com/psf`, not `matter.js`"""
        address = cls._address(text)
        first, slash, _ = address.partition("/")
        return "://" in address or bool(cls.re_scp_like.match(address)) or ("." in first and bool(slash))

    @classmethod
    def is_host(cls, text: str) -> bool:
        return "." in text and bool(cls.re_host.fullmatch(text))

    @classmethod
    def with_host(cls, text: str) -> Link:
        """The link for what git or the config gives, an `origin` or an alias: an error only if it says no host"""
        link = cls(text)
        link.validate_host()
        return link

    def validate(self):
        super().validate()
        if self.scheme is not None and self.scheme not in self.schemes:
            raise self.invalid("a URL starts with `https://`, `ssh://`, `git@`... or its host")

        self.validate_host()
        if len(self.segments) < 2:
            raise self.invalid("only a host")

    def validate_host(self):
        if not self.is_host(self.host) or any(name in (".", "..") for name in self.segments):
            raise CulpritError("Can't resolve a repo URL from ", f"'{clipped(self.text)}'")

    @staticmethod
    def _address(text: str) -> str:
        """`text` without its query and fragment"""
        return re.split(r"[?#]", text.strip(), maxsplit=1)[0]

    @classmethod
    def _last(cls, parts: list[str], ends: bool) -> int | None:
        """Which of `parts` is the repo's name, when that's clear: the one in `.git`, or the last one when they're known to end
        with the repo (`ends`), at a revision or not (`requests@v2`, `requests@feature/x`)
        """
        for i, part in enumerate(parts):
            if not ends and i >= 2 and part in cls.file_views:
                return None  # A file inside the repo can itself end in .git

            if part.partition("@")[0].endswith(".git") or (ends and "@" in part):
                return i

        return len(parts) - 1 if ends else None


class ShortName(RepoArg):
    """`psf/requests`, `group/sub/tool`: a repo without its host, or the end of a checkout's folder"""

    kind = "a short name"
    max_length = 255  # In all, for groups in groups: less than a path can have
    max_owner = 39  # GitHub's limit, on each level
    re_owner = re.compile(r"~?[A-Za-z0-9]+([_-][A-Za-z0-9]+)*")  # As on GitHub: `_` for those a company manages, `~me` on sr.ht

    def __init__(self, text: str):
        super().__init__(text)
        self.name = text.removesuffix("/").removesuffix(".git")
        self.parts = self.name.split("/")

    def __repr__(self):
        return self.name

    @classmethod
    def looks_like(cls, text: str) -> bool:
        return "/" in text.removesuffix("/")

    def validate(self):
        super().validate()
        *namespace, name = self.parts
        if why := BaseName.problem(name):
            raise self.invalid(f"'{clipped(name)}' can't be a repo's name: {why}")

        for owner in namespace:
            if not self.re_owner.fullmatch(owner) or len(owner) > self.max_owner:
                raise self.invalid(f"'{clipped(owner)}' can't be an owner's name, try the full URL if it is")


class BaseName(RepoArg):
    """`requests`, `matter.js`: a repo's name, without its owner. It can also be part of the name of a checkout (`reque`), or of
    a folder of them (`psf`)
    """

    kind = "a name"
    max_length = 100  # GitHub's limit, and its characters
    asked_length = range(2, 30)  # One letter is likely a failed paste: `v`, for CMD+v
    re_name = re.compile(rf"[A-Za-z0-9._-]{{1,{max_length}}}")
    re_shape = re.compile(r"(?!.*--)\.?[A-Za-z0-9](.*[A-Za-z0-9])?")  # Stricter than GitHub: others are likely typos

    def __init__(self, text: str):
        super().__init__(text)
        self.name = text.removesuffix("/").removesuffix(".git")
        self.parts = [self.name]

    def __repr__(self):
        return self.name

    @classmethod
    def looks_like(cls, text: str) -> bool:  # noqa: ARG003
        """Anything else"""
        return True

    def validate(self):
        super().validate()
        if why := self.problem(self.name):
            raise self.invalid(why)

    @classmethod
    def problem(cls, name: str) -> str | None:
        """Why `name` isn't taken for a repo's, on its own or in a `ShortName`"""
        if not cls.re_name.fullmatch(name):
            return f"letters, digits, `.`, `-` and `_` only, {cls.max_length} at most"

        if not cls.re_shape.fullmatch(name):
            return "it should start (after a `.` or not) and end with a letter or digit, with no `--`, try the full URL if it's right"

        return None

    @property
    def is_worth_asking(self) -> bool:
        """Whether to ask hosts for a repo of that name: not a typo, nor a paste gone wrong (a token, say)"""
        return len(self.name) in self.asked_length
