from __future__ import annotations

import http.client
import http.server
import json
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

import mgit.forge
from mgit.config import Repo
from mgit.forge import Forge, ForgeCache, ForgeError, IssueCounts, Response, Token
from mgit.health import License
from mgit.people import Since

DAY = 24 * 60 * 60
SECRET = "ghp_s3cr3t"  # noqa: S105
ACME = Repo("github.com", ["acme", "api"])
REAL_SEND = mgit.forge.send  # Before `_no_forge` replaces it

MIT = """Copyright (c) 2020 Jane Doe

Permission is hereby granted, free of charge, to any person obtaining a copy of this software, subject to the following conditions:
The above copyright notice and this permission notice shall be included in all copies.
"""
BSD = "Copyright 2020, Jane Doe\n\nRedistribution and use in source and binary forms, with or without\nmodification, are permitted"


class FakeGitHub:
    """Canned answers, in place of `send()`: `refusals` maps the start of a path to what it gets instead"""

    def __init__(self, refusals: dict[str, Response | Exception] | None = None, **repo: object):
        self.requests: list[str] = []
        self.tokens: set[str | None] = set()
        self.refusals = refusals or {}
        self.repo = {"full_name": "acme/api", "archived": False, "stargazers_count": 1234, "has_issues": True, **repo}
        self.opened = 20

    def forget(self):
        """Nothing asked yet: neither here, nor in mgit's cache"""
        self.requests.clear()
        shutil.rmtree(ForgeCache().folder, ignore_errors=True)

    def __call__(self, request: urllib.request.Request, _timeout) -> Response:
        assert request.full_url.startswith("https://api.github.com/")
        url = urlsplit(request.full_url)
        self.requests.append(url.path)
        self.tokens.add(request.get_header("Authorization"))
        for start, refusal in self.refusals.items():
            if url.path.startswith(start):
                if isinstance(refusal, Exception):
                    raise refusal

                return refusal

        if url.path != "/search/issues":
            return answer(self.repo)

        query = parse_qs(url.query)["q"][0]
        assert query.startswith(f"repo:{self.repo['full_name']} is:issue ")
        count = 1500 if "is:open" in query else 7 if "is:closed" in query else self.opened
        return answer({"total_count": count, "incomplete_results": False})


def answer(body: object, status=200, **headers: str) -> Response:
    return Response(status, {name.replace("_", "-"): value for name, value in headers.items()}, json.dumps(body).encode())


@pytest.fixture
def github(monkeypatch) -> FakeGitHub:
    fake = FakeGitHub()
    monkeypatch.setattr("mgit.forge.send", fake)
    return fake


def commit(repo, author: str, days_ago: float, tag: str | None = None):
    with pytest.MonkeyPatch.context() as m:
        m.setenv("GIT_COMMITTER_DATE", f"@{int(time.time() - days_ago * DAY)} +0000")
        repo.run_git("commit", "--allow-empty", "-m", "x", f"--author={author}")

    if tag:
        repo.run_git("tag", tag)


@pytest.fixture
def api(cli, git, monkeypatch) -> Path:  # noqa: ARG001, `cli` runs the test in a temp folder
    """A clone of a project on github.com, reached through a fake ssh: its remote is `project/seed`"""

    def build(folder: Path):
        seed = git.init(str(folder / "seed"), include_readme=False)
        seed.add_file("LICENSE", MIT)
        jane, robin = "Jane Doe <jane@example.net>", "Robin Roe <robin@example.net>"
        commit(seed, jane, 800)
        for days in (600, 500, 450):
            commit(seed, robin, days, tag=f"v0.{days}")

        commit(seed, jane, 18)  # Away from the edge of any window tested
        commit(seed, jane, 17, tag="v1.0")
        commit(seed, robin, 5, tag="nightly")  # Moves along, not a release
        commit(seed, "dependabot[bot] <49+dependabot[bot]@users.noreply.github.com>", 3)
        git.clone(str(folder / "seed"), str(folder / "api"))

    monkeypatch.setenv("MGIT_CONFIG", str(Path("mgit.toml").absolute()))
    project = Path("project")
    git.run_git_command("clone", "-q", "--mirror", str(git.template(("health",), build) / "seed"), str(project / "seed"))
    git.clone(str(project / "seed"), "api")
    git.run_git_command("remote", "set-url", "origin", "git@github.com:acme/api.git", cwd="api")
    script = Path("ssh.sh")
    script.write_text(f"#!/bin/sh\nexec git upload-pack '{project.absolute() / 'seed'}'\n")
    script.chmod(0o755)
    monkeypatch.setenv("GIT_SSH_COMMAND", str(script.absolute()))
    monkeypatch.setenv("GIT_SSH_VARIANT", "simple")
    return Path("api").absolute()


def output(cli) -> list[str]:
    return [line.rstrip() for line in cli.logged.stdout.splitlines()]


def test_health(cli, git, api, github):
    started = time.strftime("%Y-%m", time.localtime(time.time() - 800 * DAY))
    git.run_git_command("checkout", "-q", "-b", "topic", "HEAD~3", cwd=api)  # What's checked out doesn't matter
    (api / "LICENSE").unlink()
    cli.run("report health api")
    assert cli.succeeded
    rows = [
        f"  started   {started}",
        "  carried   1 person wrote 67%",
        "  license   MIT",
        "  activity  3 commits in 1y by 2 people (3 the year before), last 5d ago",
        "  stars     1,234",
        "  bots      1 more commit, 25% of all",
        "  issues    1,500 open; 20 opened in 90d, 7 of them closed",
        "  releases  1 in 1y, last 2w ago (v1.0)",
    ]
    assert output(cli) == ["github.com/acme/api  fetched just now", *rows]
    assert github.requests == ["/repos/acme/api", *["/search/issues"] * 3]
    assert github.tokens == {None}

    cli.run("r h --offline api")
    assert output(cli) == ["github.com/acme/api  fetched just now", *rows]
    assert len(github.requests) == 4

    cli.run("r h --offline --since 10d api")
    assert output(cli)[2:7] == [
        "  carried   1 person wrote it all",
        "  license   MIT",
        "  activity  1 commit in 10d by 1 person (2 the 10d before), last 5d ago",
        "  stars     1,234",
        "  bots      1 more commit, 50% of all",
    ]
    cli.run("r h --offline --since start api")
    assert output(cli)[4] == f"  activity  7 commits since {started} by 2 people, last 5d ago"
    assert output(cli)[2] == "  carried   1 person wrote 57%"
    day = time.strftime("%Y-%m-%d", time.localtime(time.time() - 3 * DAY))
    cli.run(f"r h --since {day} api")
    assert output(cli) == [
        f"github.com/acme/api  no commit since {day}  fetched just now",
        rows[0],
        "  carried   no one",
        "  license   MIT",
        f"  activity  no commits by people since {day} (1 in as long before), last 5d ago",
        rows[4],
        "  bots      1 commit, 100% of all",
        rows[6],
        f"  releases  none since {day}, last 2w ago (v1.0)",
    ]

    github.repo |= {"archived": True, "has_issues": False}
    github.forget()
    cli.run("r h api")
    assert output(cli) == ["github.com/acme/api  archived  fetched just now", *rows[:6], "  issues    turned off", rows[7]]
    archived = output(cli)
    cli.run("r h --offline api")
    assert output(cli) == archived

    Path("workspace").mkdir()
    git.init("workspace/one")
    cli.run("r h workspace")
    assert cli.failed
    assert "health only supports one git checkout" in cli.logged.stderr


def test_health_json(cli, api, github):
    cli.run("r h --json api")
    assert cli.succeeded
    found = json.loads(cli.logged.stdout)
    dates = [found.pop("as_of"), found.pop("started"), found.pop("last_commit"), found["last_release"].pop("date")]
    dates += [found["window"].pop("since"), found["before"].pop("since")]
    assert all(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", date) for date in dates)
    issues = {"open": 1500, "days": 90, "opened": 20, "closed": 7}
    assert found == {
        "repo": "github.com/acme/api",
        "state": "active",
        "shallow": False,
        "window": {"commits": 3, "bot_commits": 1, "people_count": 2, "wrote_half": 1, "busiest_commits": 2},
        "before": {"commits": 3, "bot_commits": 0, "people_count": 1, "wrote_half": 1, "busiest_commits": 3},
        "releases": 1,
        "last_release": {"name": "v1.0"},
        "licenses": [{"file": "LICENSE", "id": "MIT"}],
        "forge": {"name": "acme/api", "archived": False, "stars": 1234, "has_issues": True, "issues": issues, "missing": None},
    }

    unknown = {"name": None, "archived": None, "stars": None, "has_issues": None, "issues": None}
    github.forget()
    github.refusals["/repos"] = answer({}, 500)
    cli.run("r h --json api")
    assert cli.failed
    assert json.loads(cli.logged.stdout)["forge"] == {**unknown, "missing": "github.com: error 500"}

    cli.run("r h --json --offline api")
    assert cli.succeeded
    assert json.loads(cli.logged.stdout)["forge"] == {**unknown, "missing": None}
    assert api.is_dir()


@pytest.mark.usefixtures("api", "github")
def test_health_trend(cli, git):
    cli.run("r h --trend --since 480d --json api")  # Parts of 40 days
    trend = json.loads(cli.logged.stdout)["trend"]
    assert len(trend.pop("starts")) == 12
    none = [0] * 10
    assert trend == {"commits": [1, *none, 3], "people": [1, *none, 2], "bots": [0, *none, 1], "releases": [1, *none, 1]}

    cli.run("r h --trend --since 480d api")
    assert "  bots      ···········▁  1 more commit" in cli.logged.stdout

    git.init("quiet")  # No bots, no releases
    cli.run("r h --trend --json quiet")
    trend = json.loads(cli.logged.stdout)["trend"]
    assert (trend["people"], trend["bots"], trend["releases"]) == ([0, *none, 1], [0] * 12, [0] * 12)
    git.run_git_command("clone", "-q", "--depth=1", f"file://{Path('quiet').absolute()}", "shallow")
    cli.run("r h --trend --json shallow")
    assert "releases" not in json.loads(cli.logged.stdout)["trend"]


@pytest.mark.usefixtures("api")
def test_forge_never_in_the_way(cli, git, github):
    """Without an answer from the forge, the rows from the checkout are there, and its own say why"""
    cli.run("r h api")
    everything = output(cli)
    for refused, rows in (("/search", ["issues"]), ("/repos", ["issues", "stars"])):  # What came before a refusal stays
        github.refusals = {refused: answer({}, 502)}
        github.forget()
        cli.run("r h api")
        assert cli.exit_code == 1
        assert output(cli) == [f"  {line.split()[0]:<8}  error 502" if line.split()[0] in rows else line for line in everything]

    # Not a failure: nothing to ask there
    git.run_git_command("remote", "set-url", "origin", "https://gitlab.com/acme/api.git", cwd="api")
    cli.run("r h api")
    assert cli.succeeded
    assert output(cli)[-1].startswith("gitlab.com: whether it's archived")


def test_forge_refusals():
    reset = int(time.time()) + 600
    limit = f"rate limited until {time.strftime('%H:%M', time.localtime(reset))}, set GH_TOKEN to raise the limit"
    for refusal, why in (
        (answer({}, 403, x_ratelimit_remaining="0", x_ratelimit_reset=str(reset)), limit),
        (answer({}, 429, retry_after="600"), "rate limited until "),
        (answer({"message": "Not Found"}, 404), "acme/api not found, set GH_TOKEN if it is private"),
        (answer({"message": "No\nway"}, 403), "error 403, No way"),
        (Response(502, {}, b"<html>"), "error 502"),
        (Response(200, {}, b"<html>"), "unexpected answer, not a JSON object"),
        (answer({"full_name": "acme/api"}), "unexpected answer, no usable 'archived'"),
        (TimeoutError(), "timed out"),
        (urllib.error.URLError(TimeoutError()), "timed out"),
        (urllib.error.URLError(ConnectionRefusedError(61, "Connection refused")), "Connection refused"),
        (http.client.RemoteDisconnected("closed"), "closed"),
    ):
        with pytest.raises(ForgeError) as refused:
            Forge(transport=FakeGitHub({"/repos": refusal})).repo(ACME)

        assert refused.value.why.startswith(why)


@pytest.mark.usefixtures("api")
def test_no_request_wasted(cli, git, github):
    """GitHub limits them: one for the repo, then a search per number that isn't known already"""
    repo, search = "/repos/acme/api", "/search/issues"

    def requests(args: str) -> list[str]:
        github.forget()
        cli.run(f"r h {args}")
        return list(github.requests)

    assert requests("api") == [repo, search, search, search]
    github.opened = 0  # None of them closed then
    assert requests("api") == [repo, search, search]
    assert "  issues    1,500 open; none opened in 90d" in output(cli)
    github.repo["has_issues"] = False
    assert requests("api") == [repo]
    assert requests("--offline api") == []
    assert requests("no-such-folder") == []
    assert requests("github.com/acme/api") == []  # A checkout, not a link

    github.repo["has_issues"] = True
    github.refusals = {search: answer({}, 500)}  # The next ones would get the same
    assert requests("api") == [repo, search]
    git.run_git_command("remote", "set-url", "origin", "https://gitlab.com/acme/api.git", cwd="api")
    assert requests("api") == []


@pytest.mark.usefixtures("api")
def test_forge_cache(cli, github):
    """An answer is good for 12h, as a fetch is"""
    repo, search = "/repos/acme/api", "/search/issues"

    def requests(args="api") -> list[str]:
        github.requests.clear()
        cli.run(f"r h {args}")
        return list(github.requests)

    folder = ForgeCache().folder / "acme/api"
    names = ["issues-open.json", "issues-opened-90d.json", "issues-opened-closed-90d.json", "repo.json"]

    def kept() -> list[str]:
        return sorted(path.name for path in folder.iterdir())

    assert requests("--offline api") == []
    assert cli.succeeded
    assert output(cli)[0] == "github.com/acme/api  fetched just now"
    assert output(cli)[5:8:2] == ["  stars     unknown", "  issues    unknown"]
    assert output(cli)[-1].startswith("  releases")  # Nothing to explain: as asked
    assert not folder.exists()

    assert requests() == [repo, search, search, search]
    everything = output(cli)
    assert kept() == names
    assert json.loads((folder / "issues-open.json").read_text()) == {"total_count": 1500}  # Only what's used
    github.repo["stargazers_count"] = 1
    for name in names:
        aged(folder / name, 11.9)

    for args in ("api", "--offline api", "--since 90d api"):
        assert requests(args) == []
        assert output(cli)[5:8:2] == everything[5:8:2]

    # Each one expires on its own
    aged(folder / "issues-open.json", 12.1)
    assert requests("--offline api") == []
    assert output(cli)[5:8:2] == ["  stars     1,234", "  issues    unknown"]
    assert requests() == [search]
    assert output(cli) == everything
    aged(folder / "repo.json", 12.1)
    assert requests() == [repo]
    assert "  stars     1" in output(cli)
    aged(folder / "repo.json", -1)  # A clock set back: not good forever
    assert requests() == [repo]

    # Refused halfway: only what's missing gets asked the next time. The refusal itself isn't kept
    github.forget()
    github.refusals = {search: answer({}, 500)}
    assert requests() == [repo, search]
    assert kept() == ["repo.json"]
    github.refusals = {}
    assert requests() == [search, search, search]
    assert cli.succeeded

    # Damaged, or from an mgit keeping something else: as if it wasn't there
    for text in ("{", "[]", "{}", '{"full_name": "acme/api", "stargazers_count": "many"}'):
        (folder / "repo.json").write_text(text)
        assert requests() == [repo]

    shutil.rmtree(folder)
    folder.write_text("")  # Can't be written
    assert requests() == [repo, search, search, search]
    assert cli.succeeded
    assert "WARNING Can't write" in cli.logged.stderr
    folder.unlink()


@pytest.mark.usefixtures("api")
def test_health_fork(cli, git, github):
    """As the remotes say: nothing asked to the forge for it"""
    cli.run("r h api")
    assert not cli.logged.stderr
    github.forget()
    git.run_git_command("remote", "add", "upstream", "git@github.com:upstream-org/api.git", cwd="api")
    cli.run("r h --offline api")
    assert cli.logged.stderr == "WARNING reporting on a fork, github.com/acme/api, not on github.com/upstream-org/api\n"
    assert not github.requests


def aged(path: Path, hours: float):
    when = time.time() - hours * 60 * 60
    os.utime(path, (when, when))


def test_health_fetches(cli, git, api, github):
    """Fresh or nothing: an old fetch would look like a project no one works on"""
    fetch_head = api / ".git/FETCH_HEAD"
    cli.run("-vv r h api")
    assert " fetch " not in cli.logged.stderr  # Just cloned
    assert not fetch_head.exists()

    reflog = api / ".git/logs/HEAD"
    cloned = reflog.read_text()
    reflog.write_text(re.sub(r"> \d+ ", f"> {int(time.time() - 13 * 60 * 60)} ", cloned))
    cli.run("-vv r h --offline api")
    assert " fetch " not in cli.logged.stderr
    assert output(cli)[0] == "github.com/acme/api  fetched 13h ago"

    pushed = git.clone(str(Path("project/seed").absolute()), "pushed")
    commit(pushed, "Kim Poe <kim@example.net>", 0)
    pushed.push("origin", "main")
    cli.run("-vv r h api")
    assert " fetch --all --prune" in cli.logged.stderr
    assert output(cli)[0] == "github.com/acme/api  fetched just now"
    assert output(cli)[4] == "  activity  4 commits in 1y by 3 people (3 the year before), last just now"

    aged(fetch_head, 11)
    cli.run("-vv r h api")
    assert " fetch " not in cli.logged.stderr
    assert output(cli)[0] == "github.com/acme/api  fetched 11h ago"
    aged(fetch_head, 13)
    cli.run("-vv r h api")
    assert " fetch " in cli.logged.stderr

    reflog.unlink()  # Nothing to tell when it was cloned, and never fetched since
    fetch_head.unlink()
    cli.run("-vv r h --offline api")
    assert output(cli)[0] == "github.com/acme/api  no telling when it was fetched"
    cli.run("-vv r h api")
    assert " fetch " in cli.logged.stderr

    # A failed fetch is an error, and doesn't count as one the next time
    Path("project/seed").rename("project/gone")
    aged(fetch_head, 13)
    github.requests.clear()
    for _ in range(2):
        cli.run("r h api")
        assert cli.failed
        assert not cli.logged.stdout
        assert "api: fetch failed, use --offline to do without" in cli.logged.stderr
        assert fetch_head.stat().st_size == 0

    assert not github.requests
    aged(fetch_head, 2)
    cli.run("r h --offline api")
    assert cli.succeeded
    assert output(cli)[0] == "github.com/acme/api  the last fetch failed, 2h ago"


@pytest.mark.usefixtures("github")
def test_health_partial_history(cli, git, api):
    """What a checkout doesn't have isn't taken for something the project lacks"""
    git.run_git_command("clone", "-q", "--depth=2", f"file://{Path('project/seed').absolute()}", "shallow")
    cli.run("r h --offline shallow")
    assert output(cli) == [
        f"{Path('shallow').absolute()}  shallow clone, its history stops early  fetched just now",
        "  started   unknown",
        "  carried   1 person wrote it all",
        "  license   MIT",
        "  activity  1 commit in 1y by 1 person, last 5d ago",
        "  stars     unknown",
        "  bots      1 more commit, 50% of all",
        "  issues    unknown",
        "  releases  unknown",
        "no origin: whether it's archived, its stars and issues are only known for github.com",
    ]

    repo = git.init("bare-bones")
    cli.run("r h bare-bones")  # No remote: nothing to fetch, nor to ask
    assert cli.succeeded
    assert output(cli)[2:4] == ["  carried   1 person wrote it all", "  license   no license file"]
    assert output(cli)[6:9:2] == ["  bots      none", "  releases  no tags"]

    repo.add_file("COPYING.txt", "All rights reserved")
    repo.add_file("licenseCheck.sh", "echo not a license")
    repo.add_file("LICENSE-BSD", BSD)
    repo.add_file("texts/mit.txt", MIT)
    (repo.cwd / "LICENSE").symlink_to("texts/mit.txt")
    repo.add(".")
    repo.commit("licenses")
    cli.run("r h bare-bones")
    assert "  license   MIT, BSD-2-Clause, unknown (COPYING.txt)" in output(cli)

    git.init("empty", include_readme=False)
    cli.run("r h empty")
    assert cli.failed
    assert "empty: no commits on a default branch" in cli.logged.stderr
    assert api.is_dir()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (MIT, "MIT"),
        (MIT.partition("The above")[0], "MIT-0"),
        (BSD, "BSD-2-Clause"),
        (f"{BSD} ... Neither the name of X nor its\ncontributors may be used to endorse or promote products", "BSD-3-Clause"),
        ("Permission to use, copy, modify, and/or distribute this software for any purpose is hereby granted.", "0BSD"),
        ("Permission to use, copy, modify, and distribute this software is granted, provided that the above copyright", "ISC"),
        ("# Apache License\n_Version 2.0, January 2004_\n", "Apache-2.0"),  # In Markdown
        ("GNU AFFERO GENERAL PUBLIC LICENSE\nVersion 3, 19 November 2007\n The GNU General Public License", "AGPL-3.0"),
        ("GNU GENERAL PUBLIC LICENSE\n Version 2, June 1991", "GPL-2.0"),
        ("GNU LESSER GENERAL PUBLIC LICENSE\nVersion 3, 29 June 2007 ... version 3 of the GNU General Public License", "LGPL-3.0"),
        ("Business Source License 1.1\n\nLicensor: Acme\nChange License: Apache License, Version 2.0, January 2004", "BUSL-1.1"),
        ("“Commons Clause” License Condition v1.0\n\nLicense: Apache License Version 2.0, January 2004", "Commons-Clause"),
        ("Server Side Public License\nVERSION 1, OCTOBER 16, 2018", "SSPL-1.0"),
        ("Elastic License 2.0\n\nURL: https://www.elastic.co/licensing/elastic-license", "Elastic-2.0"),
        # Prose, or parts under different licenses
        ("Dual licensed under the Apache License, Version 2.0, or the MIT license", None),
        (f"{'The ee/ folder has its own license, not this one. ' * 12}\n{MIT}", None),
        ("© Acme. All rights reserved.", None),
        ("", None),
    ],
)
def test_license(text, expected):
    assert License.identify(text) == expected


def test_window_length():
    for text, length in (("90d", "90d"), ("26w", "26w"), ("14d", "2w"), ("365d", "1y"), ("start", None), ("2026-01-31", None)):
        assert Since.parse(text).length == length


def test_token(cli, api, github, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "other")
    monkeypatch.setenv("GH_TOKEN", "")  # Empty is as good as not there, as for `gh`
    assert repr(Token.from_env()) == "Token(GITHUB_TOKEN)"
    monkeypatch.setenv("GH_TOKEN", f"{SECRET}\n")
    cli.run("-vv r h api")
    assert cli.succeeded
    assert github.tokens == {f"Bearer {SECRET}"}
    assert "GET https://api.github.com/repos/acme/api" in cli.logged
    assert SECRET not in cli.logged

    kept = [path.read_text() for path in ForgeCache().folder.rglob("*.json")]
    assert len(kept) == 4
    assert SECRET not in "".join(kept)

    github.refusals = {"/repos": answer({"message": "Bad credentials"}, 401)}
    github.forget()
    cli.run("-vv r h api")
    assert cli.failed
    assert output(cli)[5] == "  stars     $GH_TOKEN refused"
    assert github.requests == ["/repos/acme/api"]  # Not tried again without it
    assert SECRET not in cli.logged

    github.requests.clear()
    monkeypatch.setenv("GH_TOKEN", f"{SECRET}\nX-Header: x")
    cli.run("-vv r h api")
    assert output(cli)[5] == "  stars     $GH_TOKEN isn't a token"
    assert SECRET not in cli.logged
    assert not github.requests
    assert SECRET not in repr(Forge(Token("GH_TOKEN", SECRET)))
    assert api.is_dir()


@pytest.mark.parametrize(
    "location",
    [
        "http://api.github.com/repositories/7",  # Not encrypted
        "https://api.github.com.example.net/repositories/7",
        "https://api.github.com@example.net/repositories/7",
        "https://api.github.com:8443/repositories/7",
        "https://uploads.github.com/repositories/7",
        "//example.net/repositories/7",
        "file:///etc/hosts",
        "https://api.github.com\\@example.net/",
    ],
)
def test_redirected_elsewhere(location):
    asked = []

    def transport(request, _timeout):
        asked.append(request.full_url)
        return answer({}, 301, location=location)

    with pytest.raises(ForgeError, match="redirected somewhere else, not followed"):
        Forge(Token("GH_TOKEN", SECRET), transport).repo(ACME)

    assert asked == ["https://api.github.com/repos/acme/api"]


@pytest.mark.parametrize(
    "path", ["acme", "acme/api/x", "acme/..", "./api", "acme/a b", "acme/api?x", "acme/api\n", "acme/%2e", "acme/é", "/"]
)
def test_not_a_repo(path):
    with pytest.raises(ForgeError, match="can't be a repo there"):
        Forge(transport=FakeGitHub()).repo(Repo("github.com", [path]))


def test_renamed():
    """The search refuses the old name: it gets the one the forge gave"""
    github = FakeGitHub({"/repos/": answer({}, 301, location="https://api.github.com/repositories/7")}, full_name="new-org/api")
    forge = Forge(transport=github)
    repo = forge.repo(ACME)
    assert repo.name == "new-org/api"
    assert forge.issue_counts(repo) == IssueCounts(1500, 20, 7)
    assert github.requests == ["/repos/acme/api", "/repositories/7", *["/search/issues"] * 3]

    said: list[str] = []
    cached = Forge(transport=github, cache=ForgeCache(), progress=said.append)
    assert cached.issue_counts(cached.repo(Repo("github.com", ["Acme", "API"]))) == IssueCounts(1500, 20, 7)
    assert [path.name for path in ForgeCache().folder.iterdir()] == ["acme"]  # One folder to delete, whatever its new name
    assert len(list((ForgeCache().folder / "acme/api").iterdir())) == 4
    assert said[:2] == ["GET https://api.github.com/repos/Acme/API", "GET https://api.github.com/repositories/7"]
    assert said[3].startswith("GET https://api.github.com/search/issues?q=repo:new-org/api is:issue is:closed created:>=")
    github.requests.clear()
    said.clear()
    assert cached.issue_counts(cached.repo(ACME)) == IssueCounts(1500, 20, 7)
    assert not github.requests
    assert not said

    around = FakeGitHub({"/": answer({}, 302, location="/repos/acme/api")})
    with pytest.raises(ForgeError, match="error 302"):
        Forge(transport=around).repo(ACME)

    assert len(around.requests) == 1 + Forge.max_redirects
    with pytest.raises(ForgeError, match="can't be a repo there"):  # What the forge says isn't trusted either
        Forge(transport=FakeGitHub(full_name="x/y is:pr")).repo(ACME)

    partial = FakeGitHub({"/search": answer({"total_count": 3, "incomplete_results": True})})
    with pytest.raises(ForgeError, match="timed out there"):
        Forge(transport=partial).issue_counts(repo)


class RedirectingServer(http.server.BaseHTTPRequestHandler):
    """Redirects `/repos/...` to its server's `location`, anything else is a repo"""

    def do_GET(self):
        server = self.server
        assert isinstance(server, LocalServer)
        server.seen.append((self.path, self.headers.get("Authorization")))
        body = json.dumps(FakeGitHub().repo).encode()
        self.send_response(301 if self.path.startswith("/repos/") else 200)
        self.send_header("Location", server.location)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object):  # noqa: A002, quiet
        pass


class LocalServer(http.server.ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), RedirectingServer)
        self.seen: list[tuple[str, str | None]] = []
        self.location = ""
        self.url = f"http://127.0.0.1:{self.server_address[1]}"
        threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()


def test_token_stays_there(monkeypatch):
    """With the actual HTTP client: `urllib` on its own would hand the token over to the second server"""
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    forge_server, elsewhere = LocalServer(), LocalServer()
    try:
        monkeypatch.setattr(Forge, "api", forge_server.url)
        forge = Forge(Token("GH_TOKEN", SECRET), REAL_SEND)
        forge_server.location = f"{elsewhere.url}/repositories/7"
        with pytest.raises(ForgeError, match="redirected somewhere else, not followed"):
            forge.repo(ACME)

        assert forge_server.seen == [("/repos/acme/api", f"Bearer {SECRET}")]
        assert not elsewhere.seen

        forge_server.location = "/repositories/7"
        assert forge.repo(ACME).stars == 1234
        assert forge_server.seen[1:] == [("/repos/acme/api", f"Bearer {SECRET}"), ("/repositories/7", f"Bearer {SECRET}")]

    finally:
        for server in (forge_server, elsewhere):
            server.shutdown()
            server.server_close()

    with pytest.raises(ForgeError, match="Connection refused"):  # Nobody there anymore
        forge.repo(ACME)
