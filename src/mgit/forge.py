"""What only the forge knows of a repo, asked to GitHub's API, see docs/health.md#forge-api

mgit's one HTTP client, and its one secret: the token goes to `Forge.api` and nowhere else, and is never shown.
"""

from __future__ import annotations

import contextlib
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import ClassVar, TYPE_CHECKING
from urllib.parse import quote, unquote_plus, urlencode, urljoin

from mgit.config import cache_path, write_cache
from mgit.git import LOG, MgitError, short_path
from mgit.model import Freshness, one_line

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from mgit.config import Repo
    from mgit.git import JsonObject


class ForgeError(MgitError):
    """The forge gave no answer, or not a usable one: the message says why, starting with its host"""

    def __init__(self, why: str):
        super().__init__(f"{Forge.host}: {why}")
        self.why = why


class NotAsked(ForgeError):
    """`--offline`, with no answer kept from before: not a failure"""

    def __init__(self) -> None:
        super().__init__("not asked")


@dataclass(frozen=True)
class Response:
    """What came back from one request, whatever its status"""

    status: int
    headers: Mapping[str, str]  # By lowercase name
    body: bytes


class NoRedirects(urllib.request.HTTPRedirectHandler):
    """Redirects are answers like any other: `urllib` would follow them with every header, the token included, to any host"""

    def redirect_request(self, *_args: object, **_kwargs: object) -> None:
        return None


def send(request: urllib.request.Request, timeout: float) -> Response:
    """The only place talking to the network: tests replace it"""
    try:
        answer = urllib.request.build_opener(NoRedirects).open(request, timeout=timeout)
        status = answer.status

    except urllib.error.HTTPError as e:  # Any status but 2xx
        answer = e
        status = e.code

    with answer:
        return Response(status, {name.lower(): value for name, value in answer.headers.items()}, answer.read())


class Token:
    """A GitHub token from the environment: raises the limits, shows private repos. Never in a message, a log or a `repr()`"""

    variables = ("GH_TOKEN", "GITHUB_TOKEN")  # The order `gh` looks at them

    def __init__(self, variable: str, secret: str):
        self.variable = variable
        self._secret = secret

    def __repr__(self):
        return f"Token({self.variable})"

    @classmethod
    def from_env(cls) -> Token | None:
        for variable in cls.variables:
            if secret := os.environ.get(variable, "").strip():
                if not re.fullmatch(r"[\x21-\x7e]+", secret):  # `http.client` would refuse it, showing it in the error
                    raise ForgeError(f"${variable} isn't a token")

                return cls(variable, secret)

        return None

    def authorize(self, request: urllib.request.Request):
        request.add_header("Authorization", f"Bearer {self._secret}")


@dataclass(frozen=True)
class ForgeRepo:
    """A repo as the forge describes it"""

    asked_as: str  # `owner/name`, as in the `origin` of its checkout
    name: str  # Its current one, another when it was renamed
    is_archived: bool
    stars: int
    has_issues: bool


@dataclass(frozen=True)
class IssueCounts:
    """Issues, pull requests left out"""

    days: ClassVar[int] = 90  # Long enough to see whether anyone answers

    open: int
    opened: int  # Over the last `days`
    closed: int  # Of those opened


class Answer:
    """A JSON object from the forge, or its cache: what's read from it is checked, and noted in `used`, all that's worth keeping"""

    def __init__(self, found: JsonObject):
        self.found = found
        self.used: JsonObject = {}

    def __repr__(self):
        return f"Answer({', '.join(self.found)})"

    def value[T](self, key: str, kind: type[T]) -> T:
        value = self.found.get(key)
        if not isinstance(value, kind):
            raise ForgeError(f"unexpected answer, no usable '{key}'")

        self.used[key] = value
        return value


class ForgeCache:
    """What the forge answered, kept between runs for as long as a fetch counts as fresh: it limits how much it can be asked.
    A folder per repo, a file per question, as old as its last change. Answers only: no refusal, and nothing of the token.
    """

    def __init__(self) -> None:
        self.folder = cache_path("forge", Forge.host)

    def __repr__(self):
        return f"ForgeCache({short_path(self.folder)})"

    def path(self, name: str, question: str) -> Path:
        """`name`: a repo's, checked (`Forge.checked_name()`), GitHub ignores its case"""
        return self.folder / name.lower() / f"{question}.json"

    def get(self, name: str, question: str) -> JsonObject | None:
        """None when there's nothing, it's too old, or it can't be read"""
        path = self.path(name, question)
        try:
            if 0 <= time.time() - path.stat().st_mtime <= Freshness.fresh_for:
                answer = json.loads(path.read_text())
                return answer if isinstance(answer, dict) else None

        except (OSError, ValueError):
            pass

        return None

    def put(self, name: str, question: str, answer: JsonObject):
        write_cache(self.path(name, question), answer)


class Forge:
    """GitHub's API, read-only: each question a method, raising `ForgeError` when there's no answer"""

    host = "github.com"
    api: ClassVar[str] = "https://api.github.com"
    timeout = 10  # Seconds without any news, no retry
    max_redirects = 3  # One is usual: a renamed repo
    segment: ClassVar = re.compile(r"(?!\.\.?$)[A-Za-z0-9._-]+")  # An owner, or a repo's name

    def __init__(
        self,
        token: Token | None = None,
        transport: Callable[[urllib.request.Request, float], Response] | None = None,
        cache: ForgeCache | None = None,
        offline=False,
        progress: Callable[[str], None] | None = None,
    ):
        """`offline`: only what's in `cache`, `NotAsked` for the rest. `progress`: told of each request before it's sent"""
        self.token = token
        self.transport = transport or send
        self.cache = cache
        self.offline = offline
        self.progress = progress

    def __repr__(self):
        return f"Forge({self.api}, {self.token})"

    def repo(self, repo: Repo) -> ForgeRepo:
        path = self.checked_name(repo.path)

        def read(answer: Answer) -> ForgeRepo:
            return ForgeRepo(
                asked_as=path,
                name=self.checked_name(answer.value("full_name", str)),
                is_archived=answer.value("archived", bool),
                stars=answer.value("stargazers_count", int),
                has_issues=answer.value("has_issues", bool),
            )

        return self._answer(path, "repo", f"/repos/{quote(path)}", read, missing=f"{path} not found")

    def issue_counts(self, repo: ForgeRepo) -> IssueCounts:
        """Three searches at most: `open_issues_count`, in what `repo()` gets, has the pull requests too"""
        start = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - IssueCounts.days * 24 * 60 * 60))
        recent, days = f"created:>={start}", f"{IssueCounts.days}d"
        opened = self._count(repo, f"issues-opened-{days}", recent)
        closed = self._count(repo, f"issues-opened-closed-{days}", f"is:closed {recent}") if opened else 0  # Searches are limited the most
        return IssueCounts(self._count(repo, "issues-open", "is:open"), opened, closed)

    def _count(self, repo: ForgeRepo, question: str, query: str) -> int:
        """By its current name: the search knows no other, it refuses a renamed repo's old one"""
        path = f"/search/issues?{urlencode({'q': f'repo:{repo.name} is:issue {query}', 'per_page': 1})}"
        return self._answer(repo.asked_as, question, path, lambda answer: answer.value("total_count", int))

    @classmethod
    def checked_name(cls, path: str) -> str:
        """`path` as `owner/name`: it comes from an `origin`, or from the forge, and goes in a URL"""
        segments = path.split("/")
        if len(segments) != 2 or not all(cls.segment.fullmatch(segment) for segment in segments):
            raise ForgeError(f"'{one_line(path)}' can't be a repo there")

        return path

    def _answer[T](self, name: str, question: str, path: str, read: Callable[[Answer], T], missing: str | None = None) -> T:
        """What `read` makes of the answer at `path`: from the cache if it can, asked to the forge and kept there otherwise, as
        `question` on the repo `name`: the same whenever it's asked, `path` can have a date in it
        """
        cached = self.cache.get(name, question) if self.cache else None
        if cached is not None:
            with contextlib.suppress(ForgeError):  # Not usable, another version of mgit can have kept it: asked again
                result = read(Answer(cached))
                LOG.debug("%s/%s: %s already asked", self.host, name, question)
                return result

        if self.offline:
            raise NotAsked

        found = self._get(path, missing)
        if found.get("incomplete_results"):
            raise ForgeError("the search for issues timed out there")

        answer = Answer(found)
        result = read(answer)
        if self.cache:
            self.cache.put(name, question, answer.used)

        return result

    def _get(self, path: str, missing: str | None = None) -> JsonObject:
        """The JSON object at `path`, `missing` says what a 404 means"""
        url = f"{self.api}{path}"
        response = self._send(url)
        for _ in range(self.max_redirects):
            if response.status not in (301, 302, 307, 308):
                break

            url = urljoin(url, response.headers.get("location", ""))
            response = self._send(url)

        if response.status != 200:
            raise ForgeError(self._refusal(response, missing))

        try:
            found = json.loads(response.body)

        except ValueError:
            found = None

        if not isinstance(found, dict):
            raise ForgeError("unexpected answer, not a JSON object")

        return found

    def _send(self, url: str) -> Response:
        """The one place the token is added, and redirects come back here: `url` is checked first, whatever built it"""
        if not url.startswith(f"{self.api}/"):  # Scheme and whole host, up to the slash ending it
            raise ForgeError("redirected somewhere else, not followed")

        headers = {"Accept": "application/vnd.github+json", "User-Agent": "mgit"}  # Refused without a user agent
        request = urllib.request.Request(url, headers=headers)  # noqa: S310, https only: see above
        if self.token:
            self.token.authorize(request)

        LOG.debug("GET %s", url)
        if self.progress:
            self.progress(f"GET {unquote_plus(url)}")

        try:
            return self.transport(request, self.timeout)

        except TimeoutError:
            raise ForgeError("timed out") from None

        except (OSError, http.client.HTTPException) as e:
            reason = getattr(e, "reason", None) or e  # `URLError` wraps the actual one
            if isinstance(reason, TimeoutError):
                raise ForgeError("timed out") from None

            said = getattr(reason, "strerror", None) or str(reason)  # `Connection refused`, without its `[Errno 61]`
            raise ForgeError(one_line(said) or type(reason).__name__) from None

    def _refusal(self, response: Response, missing: str | None) -> str:
        """Why there's no answer"""
        hint = "" if self.token else f", set {Token.variables[0]} "
        if response.status == 401 and self.token:
            return f"${self.token.variable} refused"

        if response.status in (403, 429):
            wait = response.headers.get("retry-after", "")
            reset = response.headers.get("x-ratelimit-reset", "") if response.headers.get("x-ratelimit-remaining") == "0" else ""
            until = time.time() + int(wait) if wait.isdecimal() else int(reset) if reset.isdecimal() else None
            if until:
                return f"rate limited until {time.strftime('%H:%M', time.localtime(until))}{hint and f'{hint}to raise the limit'}"

        if response.status == 404 and missing:
            return f"{missing}{hint and f'{hint}if it is private'}"

        message = None
        with contextlib.suppress(ValueError, AttributeError):  # Not JSON, or not an object
            message = json.loads(response.body).get("message")

        return f"error {response.status}{f', {one_line(message)[:200]}' if isinstance(message, str) and message else ''}"
