from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from mgit.people import Agents, Author, Bots, Contributors, Identities, Since

if TYPE_CHECKING:
    from mgit.git import JsonObject

DAY = 24 * 60 * 60


def people(*commits: tuple[int, str, str]) -> list[set[tuple[str, str]]]:
    """Who is who among `(commits, name, address)`, the busiest first"""
    counts = Counter({Author(name, address): count for count, name, address in commits})
    return [{(a.name, a.address) for a in person.authors} for person in Identities(counts).people(dict.fromkeys(counts, 0.0))]


@pytest.mark.parametrize(
    "same",
    [
        # Any chain of links: a full name, then a login, whatever the address's form
        [("Jane Doe", "jane@example.net"), ("Jane Doe", "12+jdoe@users.noreply.github.com"), ("jd", "JDoe@users.noreply.github.com")],
        [("Jane Doe", "jane@example.net"), ("jane", "Jane@Example.net")],  # Same address, case aside
        [("Zoé  Müller", "zoe@example.net"), ("zoe muller", "zm@example.org")],  # Accents, spaces aside
        [("Jane Doe", "jane@example.net"), ("Robin Roe", "jane@example.net")],  # Renamed: two names can be one person
        [("sam-r", "7+sam-r@users.noreply.github.com"), ("sam-r", "sam@example.net")],  # One word, but their login
        [("Sam Roe", "7+samr@users.noreply.github.com"), ("samr", "sam@example.net"), ("samr", "unknown")],
        [("Sam", "7+samr@users.noreply.github.com"), ("Sam", "SamR@example.net")],  # Their login before the `@`
        [("Sam", "7+samr@users.noreply.github.com"), ("Roe", "7+roe-s@users.noreply.github.com")],  # Login changed, not the id
        [("Sam", "7-samr@users.noreply.gitlab.example.net"), ("samr", "sam@example.net")],
        [("AcmeFan", "a@example.net"), ("AcmeFan", "b@example.net")],  # One word, but no one else's by chance
        [("acme77", "a@example.net"), ("acme77", "b@example.net")],
    ],
)
def test_same_person(same: list[tuple[str, str]]):
    assert people(*((1, *author) for author in same)) == [set(same)]


@pytest.mark.parametrize(
    "apart",
    [
        [("root", "a@example.net"), ("root", "b@example.net")],  # One word says too little
        [("ann", "root@localhost"), ("bob", "root@localhost")],
        [("ann", "x@mac.local"), ("bob", "x@mac.local"), ("cat", "x@pc.(none)"), ("dan", "x@pc.(none)")],
        [("ann", "none@none"), ("bob", "none@none")],
        [("ann", "you@example.com"), ("bob", "You@Example.com")],
        [("ann", "empty"), ("bob", "empty"), ("cat", "@"), ("dan", "@"), ("eve", ""), ("fay", "")],
        [("Your Name", "a@example.net"), ("Your Name", "b@example.net")],
        [("a@example.net", "b@example.net"), ("a@example.net", "c@example.net")],
        [("Kim Poe", "7+kim@users.noreply.github.com"), ("Kim", "kim@example.net")],  # A login, but a first name too
        [("Jane Doe", "7+acme-x@users.noreply.github.com"), ("Robin Roe", "acme-x@example.net")],
        [("jd", "7+admin@users.noreply.github.com"), ("rr", "admin@example.net")],
        [("Sam", "7+samr@users.noreply.github.com"), ("Kim", "7-kimp@users.noreply.gitlab.example.net")],  # Ids of two forges
        [("Jane", "a@example.net"), ("Jane", "b@example.net"), ("JD", "c@example.net"), ("JD", "d@example.net")],
    ],
)
def test_different_people(apart: list[tuple[str, str]]):
    assert len(people(*((1, *author) for author in apart))) == len(apart)


def test_wrong_links():
    """What real histories hold: linked as they come, thousands of commits end up with someone else"""
    jane, robin = ("Jane Doe", "jane@example.net"), ("Robin Roe", "robin@example.net")
    slip = ("Jane Doe", "robin@example.net")  # One commit of Jane's, with Robin's address
    assert people((900, *jane), (500, *robin), (1, *slip)) == [{jane, slip}, {robin}]
    assert people((900, *jane), (4, *robin), (1, *slip)) == [{jane, slip, robin}]  # Too few to call it a slip

    # The same slip, on the login of someone who mostly uses it as a name
    robin, handle = ("Robin Roe", "robin@example.net"), ("rroe", "robin@example.net")
    slip = ("Jane Doe", "7+rroe@users.noreply.github.com")
    login = ("rroe", "7+rroe@users.noreply.github.com")
    found = people((900, *jane), (500, *robin), (50, *handle), (20, *login), (1, *slip))
    assert found == [{jane, slip}, {robin, handle, login}]
    own = ("Robin Roe", "7+rroe@users.noreply.github.com")
    assert people((900, *handle), (500, "Robin Roe", "rr@example.org"), (10, *own)) == [{handle, ("Robin Roe", "rr@example.org"), own}]

    # One person's many names, only one of them a full one: not a shared address
    names = [("Jane Doe", "jane@example.net"), ("JaneD", "jane@example.net"), ("DoeRay", "jane@example.net"), ("jd-77", "jane@example.net")]
    assert people(*((1, *author) for author in names)) == [set(names)]

    # A placeholder of some tool's: handles only, but too many of them for one person
    handles = [(name, "import@example.net") for name in ("ann", "bob", "cat", "dan", "eve", "fay")]
    assert len(people(*((1, *author) for author in handles))) == 6
    assert len(people(*((1, *author) for author in handles[:4]))) == 1

    # A mailing list: three names with nothing in common. The names still link
    team = "team@example.net"
    found = people((90, "Jane Doe", team), (6, "Robin Roe", team), (3, "Kim Poe", team), (2, *robin))
    assert found == [{("Jane Doe", team)}, {("Robin Roe", team), robin}, {("Kim Poe", team)}]
    assert len(people((9, "Jane Doe", team), (6, "Jane Roe", team), (3, "J. Roe-Poe", team), (1, "Kim Poe", team))) == 1


def report(*commits: tuple[int, str, str]) -> list[JsonObject]:
    """Everyone in the JSON for `(commits, name, address)`, bots last"""
    found = Contributors((f"{name}{address}{i}\t0\t{address}\t{name}" for count, name, address in commits for i in range(count)), Bots())
    return [who.as_json() for who in (*found.people, *found.bots)]


def test_ids_and_names():
    jane = report((9, "jd", "7+JDoe@users.noreply.github.com"), (2, "Jane Doe", "jane@example.net"), (1, "jdoe", "Jane@example.net"))
    assert len(jane) == 1
    assert jane[0]["id"] == "jdoe"
    assert jane[0]["name"] == "Jane Doe"  # The full name, however rarely used
    assert jane[0]["names"] == ["jd", "Jane Doe", "jdoe"]
    assert jane[0]["logins"] == ["jdoe"]
    assert jane[0]["address_count"] == 2

    # No one else has the same id: a login goes to its owner, whoever wrote more
    found = report((9, "alex", "a@example.net"), (8, "alex", "b@example.net"), (7, "Kim Alex", "7+alex@users.noreply.github.com"))
    assert [(who["id"], who["name"]) for who in found] == [("alex#2", "alex"), ("alex#3", "alex"), ("alex", "Kim Alex")]

    # A login used by mistake isn't theirs
    robin = (20, "Robin Roe", "7+rroe@users.noreply.github.com")
    found = report((30, "Jane Doe", "jane@example.net"), robin, (1, "Jane Doe", robin[2]))
    assert [(who["id"], who["logins"], who["address_count"]) for who in found] == [("Jane Doe", [], 2), ("rroe", ["rroe"], 1)]

    # A bot is known by the name it uses most
    found = report(
        (3, "acme[bot]", "7+acme[bot]@users.noreply.github.com"), (1, "Acme Release Bot", "7+acme[bot]@users.noreply.github.com")
    )
    assert [(who["id"], who["name"]) for who in found] == [("acme[bot]", "acme[bot]")]

    # Never an address, for want of a name or in place of it
    found = report(
        (4, "jane@example.net", "x@example.org"), (3, "", "robin@example.net"), (2, "Kim <kim@example.net>", "k@example.net"), (1, "", "")
    )
    assert [who["name"] for who in found] == ["jane", "robin", "Kim <kim>", "unknown"]
    assert "@" not in json.dumps(found)
    assert report((1, "@jdoe", "x@example.net"))[0]["name"] == "@jdoe"
    assert report((1, "Jane @ Acme", "x@example.net"))[0]["name"] == "Jane @ Acme"


def test_bots():
    for name, address in (
        ("dependabot[bot]", "49+dependabot[bot]@users.noreply.github.com"),
        ("Some App", "9+some-app[bot]@users.noreply.github.com"),
        ("Claude", "noreply@anthropic.com"),
        ("Copilot", "198982749+Copilot@users.noreply.github.com"),
        ("GitHub Actions", "ci@example.net"),
        ("Release Bot", "x@example.net"),
        ("AcmeTestBot", "x@example.net"),
        ("Acme", "acme-bot@example.net"),
        ("Acme", "3+acme_bot@users.noreply.github.com"),
        ("acmebot", "AcmeBot@example.net"),
        ("Travis CI", "x@example.net"),
        ("Jane's GitHub Automator", "x@example.net"),
        ("Acme Translation Robot", "x@example.net"),
        ("Acme Agent", "x@example.net"),
        ("robobun", "x@example.net"),
    ):
        assert Author(name, address) in Bots(), name

    for name, address in (
        ("Jane Cabot", "jane@example.net"),
        ("Rabot", "jrabot@example.net"),
        ("Claude Doe", "claude@example.net"),
        ("Devin Roe", "devin@example.net"),
        ("Bot Doe", "bdoe@example.net"),
        ("Botany Lab", "jane@botanic.example.net"),
        ("Jane Doe", "jane@acmebot.example.net"),
        ("Jane Doe", "robot@example.net"),
        ("Jane Ci", "jane@example.net"),
        ("Travis Doe", "travis@example.net"),
    ):
        assert Author(name, address) not in Bots(), name

    bots = Bots([re.compile("release-.*", re.IGNORECASE), re.compile(r"deploy@example\.net", re.IGNORECASE)])
    assert Author("Release-Train", "x@example.net") in bots
    assert Author("Jane Doe", "deploy@example.net") in bots
    assert Author("my release-train", "xdeploy@example.net") not in bots  # The whole name, or address


def test_agents():
    """Who signs besides the author: agents by address or login, people called the same aren't, nor are other bots"""
    for signature, agent in (
        ("Co-authored-by: Claude Opus 9 (1M context) <noreply@anthropic.com>", "Claude"),
        ("Co-Authored-By: claude[bot] <7+claude[bot]@users.noreply.github.com>", "Claude"),
        ("Co-authored-by: Copilot <8+Copilot@users.noreply.github.com>", "Copilot"),  # Several ids, one login
        ("co-authored-by: copilot-swe-agent[bot] <9+Copilot@users.noreply.github.com>", "Copilot"),
        ("Co-authored-by: Codex <noreply@openai.com>", "Codex"),
        ("Co-authored-by: Grok <cursoragent@cursor.com>", "Cursor"),
        ("Assisted-by: ClaudeCode:claude-9", "Claude"),
        ("Assisted-by: GitHub Copilot CLI (GPT-9)", "Copilot"),
        ("Assisted-by: Claude Fable 9 <noreply@anthropic.com>", "Claude"),
        ("Assisted-by: LLM", "other"),
        ("Co-authored-by: Claude Doe <claude@example.net>", None),
        ("Co-authored-by: Jane Doe <jane@anthropic.com>", None),
        ("Co-authored-by: Claudette Roe <claudette@anthropic.com>", None),
        ("Co-authored-by: Devin", None),
        ("Co-authored-by: renovate[bot] <7+renovate[bot]@users.noreply.github.com>", None),
        ("Assisted-by: ", None),
    ):
        assert Agents.in_trailers([signature]) == ({agent} if agent else set()), signature

    for address in ("noreply@openai.com", "12345+Copilot@users.noreply.github.com"):
        assert Author("x", address) in Bots()

    assert Author("Jane Doe", "jane@openai.com") not in Bots()


def test_agents_report(cli, git):
    repo = git.init("work", include_readme=False)
    cli.run("r c --agents ./work")
    assert cli.failed  # No commits yet
    claude = "Co-Authored-By: Claude <noreply@anthropic.com>"
    jane, robin = "Jane Doe <jane@example.net>", "Robin Roe <robin@example.net>"
    commit(repo, jane, 1, "-m", f"{claude}\nCo-authored-by: Claude Opus 9 <noreply@anthropic.com>")  # Once per commit
    commit(repo, jane, 14, "-m", f"Assisted-by: Copilot\n{claude}\nAssisted-by: Codex")
    commit(repo, robin, 1, "-m", claude)
    commit(repo, jane, 1, "-m", "Co-authored-by: Robin Roe <robin@example.net>")
    commit(repo, jane, 1, "-m", "Not a trailer: Claude <noreply@anthropic.com> in a sentence")
    commit(repo, robin, 1)
    commit(repo, "acme[bot] <acme@example.net>", 1, "-m", claude)

    cli.run("r c --agents --bots ./work")
    assert output(cli)[1:] == [
        "author     commits  share  last commit  agents",
        "Jane Doe         4    67%           1d     50%",
        "Robin Roe        2    33%           1d     50%",
        "",
        "3 of people's commits with a coding agent, 50%, by 2 people",  # The bot's isn't one of them
        "agent      commits  share  last commit  people",
        "Claude           3   100%           1d       2",
        "Codex            1    33%           2w       1",
        "Copilot          1    33%           2w       1",  # As many commits: by name
        "",
        "1 more commit by 1 bot, 14% of all",
        "acme[bot]        1   100%           1d",
    ]

    cli.run("r c --agents --json ./work")
    found = json.loads(cli.logged.stdout)
    assert found["agent_commit_count"] == 3
    assert [(agent["name"], agent["commit_count"], agent["people_count"]) for agent in found["agents"]] == [
        ("Claude", 3, 2),
        ("Codex", 1, 1),
        ("Copilot", 1, 1),
    ]
    robin_json = found["people"][1]
    assert robin_json["agent_commit_count"] == 1
    assert robin_json["agents"] == [{"name": "Claude", "commit_count": 1, "last_commit": found["agents"][0]["last_commit"]}]
    assert found["agents"][0]["last_commit"] > found["agents"][1]["last_commit"]
    assert "agents" not in found["bots"][0]

    repo.commit_file("a.txt", "1", "One agent\n\nAssisted-by: Claude")  # With `--lines`, the columns still line up
    cli.run("r c --agents --lines ./work")
    lines = output(cli)
    assert "  lines  added  removed  last commit  agents" in lines[1]
    start = lines.index(next(line for line in lines if line.startswith("agent ")))
    assert lines[start].endswith("last commit  people")
    assert len(lines[start]) == len(lines[1])
    assert lines[-2:] == ["", "1 more commit by 1 bot, 12% of all, 0% of lines, --bots to see them"]

    repo.commit_file("b.txt", "1\n2\n3", "By hand")
    repo.commit_file("a.txt", "2", f"Two agents\n\n{claude}\nAssisted-by: Codex")
    cli.run("r c --agents --lines ./work")
    lines = [re.sub(r" +(\d+s )?", " ", line) for line in output(cli)]  # Without the age of a commit made just now
    assert "5 of people's commits with a coding agent, 56%, 40% of lines, by 3 people" in lines  # 2 of the 5 added
    assert "Claude 5 100% 100% +2 -1 3" in lines
    assert "Codex 2 40% 50% +1 -1 2" in lines
    cli.run("r c --agents --lines --json ./work")
    found = json.loads(cli.logged.stdout)
    assert (found["agent_added_line_count"], found["agent_removed_line_count"]) == (2, 1)
    assert [(agent["name"], agent["added_line_count"], agent["removed_line_count"]) for agent in found["agents"]] == [
        ("Claude", 2, 1),
        ("Codex", 1, 1),
        ("Copilot", 0, 0),
    ]
    assert sorted(who["agent_added_line_count"] for who in found["people"]) == [0, 0, 2]

    cli.run("r c --json ./work")
    assert "agent" not in cli.logged.stdout

    other = git.init("other", include_readme=False)
    commit(other, robin, 1)
    cli.run("r c --agents ./other")
    assert output(cli)[-1] == "none of people's commits signed by a coding agent"
    cli.run("r c --agents --trend --lines --json ./other")
    found = json.loads(cli.logged.stdout)
    for counts in (found, found["people"][0]):
        assert counts["agent_added_line_count"] == counts["agent_removed_line_count"] == 0
        assert counts["trend"]["agents"] == [0] * 12


def test_trend(cli, git):
    """12 bars, up to the last fetch: a step for each commit up to 8, then the busiest one is the tallest"""
    repo = git.init("work", include_readme=False)
    cli.run("r c --trend ./work")
    assert cli.failed
    jane, robin = "Jane Doe <jane@example.net>", "Robin Roe <robin@example.net>"
    for days_ago in (115, 15, 1, 1):  # 10 days each
        commit(repo, jane, days_ago)

    for _ in range(16):
        commit(repo, robin, 45)

    commit(repo, robin, 25, "-m", "Co-authored-by: Claude <noreply@anthropic.com>")
    commit(repo, "acme[bot] <acme@example.net>", 65)
    cli.run("r c --since 120d --trend --agents --bots ./work")
    assert output(cli)[1:] == [
        "author     commits  share         trend  last commit  agents",
        "Robin Roe       17    81%  ·······█·▁··           3w      6%",
        "Jane Doe         4    19%  ▁·········▁▂           1d",
        "",
        "1 of people's commits with a coding agent, 5%, by 1 person",
        "agent      commits  share         trend  last commit  people",
        "Claude           1   100%  ·········▁··           3w       1",
        "",
        "1 more commit by 1 bot, 5% of all",
        "acme[bot]        1   100%  ·····▁······           9w",
    ]

    cli.run("r c --since 120d --trend --agents --json ./work")
    found = json.loads(cli.logged.stdout)
    by_claude = [0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0]
    starts = found["trend"].pop("starts")
    assert found["trend"] == {
        "commits": [1, 0, 0, 0, 0, 0, 0, 16, 0, 1, 1, 2],
        "people": [1, 0, 0, 0, 0, 0, 0, 1, 0, 1, 1, 1],
        "bots": [0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0],
        "agents": by_claude,
    }
    robin_json, jane_json = found["people"]
    assert robin_json["trend"]["agents"] == found["agents"][0]["trend"]["commits"] == by_claude
    assert jane_json["trend"]["agents"] == [0] * 12
    assert jane_json["trend"]["commits"] == [1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 2]
    assert len(starts) == 12
    assert starts[0] == found["since"]

    cli.run("r c --trend --json ./work")  # All of it: from the first commit
    found = json.loads(cli.logged.stdout)
    assert found["trend"]["starts"][0] == found["first_commit"]
    assert sum(found["trend"]["commits"]) == found["commit_count"]
    cli.run("r c --json ./work")
    assert "trend" not in cli.logged.stdout

    fetch = repo.cwd / ".git/FETCH_HEAD"
    fetch.touch()
    os.utime(fetch, (1, 1))
    cli.run("r c --since 2026-01-31 --trend ./work")
    assert cli.failed
    assert "--since is after the last fetch" in cli.logged.stderr


def test_since():
    now = time.time()
    assert Since.parse("90d").start(now) == now - 90 * DAY
    assert Since.parse("2w").start(now) == now - 14 * DAY
    assert Since.parse("1y").start(now) == now - 365 * DAY
    assert Since.parse("999999y").start(now) == 0
    assert time.localtime(Since.parse("2026-01-31").start(now))[:5] == (2026, 1, 31, 0, 0)
    assert Since.parse("start").start(now) == 0
    for refused in ("", "90", "d", "0d", "-1d", "90 d", "90days", "1m", "yesterday", "2026-13-01", "2026-1-1", "20260131", "2999-01-01"):
        with pytest.raises(ValueError):  # noqa: PT011, no message: the command line has its own
            Since.parse(refused)


def test_no_commits():
    found = Contributors([], Bots())
    assert not found.people
    assert found.wrote_half == 0
    assert found.first_commit is None


def commit(repo, author: str, days_ago: float, *args: str):
    with pytest.MonkeyPatch.context() as m:
        m.setenv("GIT_COMMITTER_DATE", f"@{int(time.time() - days_ago * DAY)} +0000")
        repo.run_git("commit", "--allow-empty", "-m", "x", f"--author={author}", *args)


def output(cli) -> list[str]:
    assert cli.succeeded
    return [line.rstrip() for line in cli.logged.stdout.splitlines()]


@pytest.fixture
def project(cli, git, monkeypatch) -> Path:  # noqa: ARG001, `cli` runs the test in a temp folder
    """A clone, on a branch of its own, of a project with an old history"""
    monkeypatch.setenv("MGIT_CONFIG", str(Path("mgit.ini").absolute()))

    def build(folder: Path):
        seed = git.init(str(folder / "seed"), include_readme=False)
        for days in (800, 700, 600, 20):
            commit(seed, "Jane Doe <jane@example.net>", days)

        commit(seed, "jdoe <7+jdoe@users.noreply.github.com>", 10)
        commit(seed, "Jane Doe <7+jdoe@users.noreply.github.com>", 9)
        for days in (500, 8):
            commit(seed, "Robin\x1b[2J Roe <robin@example.net>", days)

        commit(seed, "Old Name <kim@example.net>", 400)
        seed.add_file(".mailmap", "Kim Poe <kim@example.net>")
        commit(seed, "dependabot[bot] <49+dependabot[bot]@users.noreply.github.com>", 2)
        git.clone(str(folder / "seed"), str(folder / "project"))

    folder = git.template(("project",), build)
    project = git.clone(str(folder / "project"), "project")
    project.run_git("remote", "set-url", "origin", "https://github.com/acme/project.git")
    project.checkout("-b", "topic", "HEAD~1")  # No `.mailmap` there, nor its own commit counted
    commit(project, "Someone Else <else@example.net>", 1)
    return project.cwd


def test_contributors(cli, git, project):
    since = time.strftime("%Y-%m", time.localtime(time.time() - 800 * DAY))
    cli.run("r c ./project")
    assert output(cli) == [
        f"9 commits by 3 people since {since}, 1 wrote half of them",
        "author        commits  share  last commit",
        "Jane Doe            6    67%           1w",
        "Robin[2J Roe        2    22%           1w",
        "Kim Poe             1    11%           1y",  # Named by the `.mailmap` of the default branch
        "1 more commit by 1 bot, 10% of all, --bots to see them",
    ]
    assert not cli.logged.stderr

    cli.run("report contributors --bots --top 1 ./project")
    assert output(cli)[1:] == [
        "author           commits  share  last commit",
        "Jane Doe               6    67%           1w",
        "⋯ 2 more people, --top all to see them",
        "",
        "1 more commit by 1 bot, 10% of all",
        "dependabot[bot]        1   100%           2d",  # Of the bots' commits
    ]

    everything = cli.logged.stdout
    cli.run("r c --top all ./project")
    assert "Jane Doe" in cli.logged.stdout
    assert "more people" not in cli.logged.stdout
    cli.run("report contributors --bots --top 1 --since start ./project")
    assert cli.logged.stdout == everything

    # Counted back from when the clone was made, or fetched, not from now: what's missing since says nothing
    day = time.strftime("%Y-%m-%d", time.localtime(time.time() - 15 * DAY))
    cli.run("r c --since 15d ./project")
    assert output(cli)[0] == f"3 commits by 2 people since {day}, 1 wrote half of them"
    cli.run(f"r c --since {day} --top all ./project")
    assert output(cli)[0] == f"3 commits by 2 people since {day}, 1 wrote half of them"
    reflog = project / ".git/logs/HEAD"
    cloned, _, rest = reflog.read_text().partition("\n")
    reflog.write_text(re.sub(r"> \d+ ", f"> {int(time.time() - 100 * DAY)} ", cloned) + "\n" + rest)
    cli.run("r c --since 1w ./project")
    day = time.strftime("%Y-%m-%d", time.localtime(time.time() - 107 * DAY))
    assert output(cli)[0].startswith(f"4 commits by 2 people since {day}")
    assert output(cli)[0].endswith("  fetched 14w ago")

    (project / ".git/FETCH_HEAD").touch()
    cli.run("r c --since 5d ./project")
    day = time.strftime("%Y-%m-%d", time.localtime(time.time() - 5 * DAY))
    assert output(cli) == [f"no commits by people since {day}", "1 commit by 1 bot, --bots to see them"]
    cli.run("r c --since 5d --bots ./project")
    assert output(cli)[1:] == [
        "",
        "1 commit by 1 bot",
        "author           commits  share  last commit",
        "dependabot[bot]        1   100%           2d",
    ]

    for refused in ("--since 90days", "--since 0d", "--top 0", "--top x", "--all"):
        cli.run(f"r c {refused} ./project")
        assert cli.exit_code == 2

    git.init("empty", include_readme=False)
    cli.run("r c ./empty")
    assert cli.failed
    assert "No commits on a default branch in " in cli.logged.stderr

    os.mkdir("workspace")
    git.init("workspace/one")
    cli.run("r c ./workspace")
    assert cli.failed
    assert "/workspace is not a checkout" in cli.logged.stderr


@pytest.mark.usefixtures("project")
def test_contributors_json(cli, git):
    cli.run("r c --json --top 1 ./project")  # All of it regardless
    assert cli.succeeded
    assert "\x1b" not in cli.logged.stdout
    found = json.loads(cli.logged.stdout)
    people, bots = found.pop("people"), found.pop("bots")
    assert [(who["name"], who["commit_count"]) for who in people] == [("Jane Doe", 6), ("Robin\x1b[2J Roe", 2), ("Kim Poe", 1)]
    assert "@" not in cli.logged.stdout  # How many addresses, not which
    assert people[0] == {
        "id": "jdoe",
        "name": "Jane Doe",
        "commit_count": 6,
        "last_commit": people[0]["last_commit"],
        "names": ["Jane Doe", "jdoe"],
        "logins": ["jdoe"],
        "address_count": 2,
    }
    assert [(bot["id"], bot["name"]) for bot in bots] == [("dependabot[bot]", "dependabot[bot]")]

    cli.run("r c --json --emails ./project")
    everyone = json.loads(cli.logged.stdout)
    assert {key: value for key, value in everyone["people"][0].items() if key != "authors"} == people[0]
    assert everyone["bots"][0]["authors"] == [
        {"name": "dependabot[bot]", "address": "49+dependabot[bot]@users.noreply.github.com", "commit_count": 1}
    ]
    assert everyone["people"][0]["authors"] == [
        {"name": "Jane Doe", "address": "jane@example.net", "commit_count": 4},
        {"name": "Jane Doe", "address": "7+jdoe@users.noreply.github.com", "commit_count": 1},
        {"name": "jdoe", "address": "7+jdoe@users.noreply.github.com", "commit_count": 1},
    ]
    cli.run("r c --emails ./project")
    assert cli.exit_code == 2
    assert "--emails goes with --json" in cli.logged.stderr

    dates = [found.pop("as_of"), found.pop("first_commit"), people[0]["last_commit"]]
    assert all(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", date) for date in dates)
    assert found == {
        "repo": "github.com/acme/project",
        "since": None,
        "shallow": False,
        "commit_count": 9,
        "bot_commit_count": 1,
        "wrote_half_count": 1,
    }

    git.init("empty", include_readme=False)
    cli.run("r c --json ./empty")
    assert cli.failed
    assert not cli.logged.stdout


def test_lines(cli, git):
    """`--lines`: what people write, not what tools do, nor files only moved"""
    repo = git.init("work", include_readme=False)

    def commit_files(author: str, files: dict[str, str | bytes]):
        for name, contents in files.items():
            path = repo.cwd / name.replace("__", "/")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents.encode() if isinstance(contents, str) else contents)

        repo.add(".")
        commit(repo, author, 1)

    jane, robin = "Jane Doe <jane@example.net>", "Robin Roe <robin@example.net>"
    ten = "".join(f"line {i}\n" for i in range(10))
    attributes = "made.txt linguist-generated\nlib/** linguist-vendored=true\nthird_party/** -linguist-vendored\n"
    commit_files(
        jane, {".gitattributes": attributes, "made.txt": ten, "lib__a.c": ten, "vendor__b.c": ten, "uv.lock": ten, 'é "q.txt': ten}
    )
    commit_files(robin, {"third_party__own.c": "1\n2\n", "x.bin": b"\0\1", "web__package-lock.json": ten, "app.min.js": ten})
    commit_files("acme[bot] <acme@example.net>", {"uv.lock": "changed\n", "vendoring.md": "1\n2\n3\n4\n5\n"})
    os.mkdir(repo.cwd / "docs")
    repo.run_git("mv", 'é "q.txt', "docs/moved.txt")
    (repo.cwd / "docs/moved.txt").write_text(ten.replace("line 3", "changed"))
    repo.add(".")
    commit(repo, robin, 1)
    git.run_git_command("config", "diff.renames", "false", cwd=repo.cwd)  # Theirs doesn't change the count
    git.run_git_command("config", "log.showRoot", "false", cwd=repo.cwd)

    cli.run("r c --lines --bots ./work")
    assert output(cli)[1:] == [
        "author     commits  share  lines  added  removed  last commit",
        "Robin Roe        2    67%    19%     +3       -1           1d",
        "Jane Doe         1    33%    81%    +13       -0           1d",
        "",
        "1 more commit by 1 bot, 25% of all, 24% of lines",
        "acme[bot]        1   100%   100%     +5       -0           1d",
    ]

    cli.run("r c --lines --json ./work")
    found = json.loads(cli.logged.stdout)
    assert [found[key] for key in ("added_line_count", "removed_line_count", "bot_added_line_count", "bot_removed_line_count")] == [
        16,
        1,
        5,
        0,
    ]
    assert [(who["added_line_count"], who["removed_line_count"]) for who in found["people"]] == [(3, 1), (13, 0)]
    cli.run("r c --json ./work")
    assert "lines" not in cli.logged.stdout

    # The oldest commit of a shallow clone would have written everything
    git.run_git_command("clone", "--depth=2", f"file://{repo.cwd}", "shallow")
    cli.run("r c --lines --json ./shallow")
    found = json.loads(cli.logged.stdout)
    assert (found["commit_count"], found["added_line_count"], found["bot_added_line_count"]) == (1, 1, 0)

    repo.run_git("config", "uploadpack.allowFilter", "true")
    git.run_git_command("clone", "--filter=blob:none", "--no-checkout", f"file://{repo.cwd}", "partial")
    cli.run("r c --lines ./partial")
    assert cli.failed
    assert "partial is a partial clone: git would download every version" in cli.logged.stderr
    cli.run("r c ./partial")
    assert cli.succeeded


@pytest.mark.usefixtures("project")
@pytest.mark.parametrize("args", ["r c ./project", "r c --json ./project"])
def test_closed_pipe(args):
    """`mgit ... | less`, left before the end: no traceback, nor a complaint from Python when it exits"""
    read, write = os.pipe()
    os.close(read)
    code = f"import sys; from mgit.cli import main; sys.argv[1:] = {args.split()}; main()"
    try:
        proc = subprocess.run([sys.executable, "-c", code], stdout=write, stderr=subprocess.PIPE, text=True, check=False)  # noqa: S603
    finally:
        os.close(write)

    assert proc.returncode == 1
    assert not proc.stderr


def test_contributors_setup(cli, git, project):
    """What the config, the remotes and the kind of clone change"""
    config = Path("mgit.ini")
    config.write_text("[bots]\nrobin*\nKim@example.net\n")
    cli.run("r c ./project")
    assert output(cli)[0].startswith("6 commits by 1 person since ")
    assert output(cli)[-1] == "4 more commits by 3 bots, 40% of all, --bots to see them"

    for text, is_bot in (("ROBIN*", True), ("*@example.net", True), ("rob", False), ("[r]obin*", None), ("robin.*", False)):
        config.write_text(f"[bots]\n{text}\n")  # A whole name or address, where only `*` is special
        cli.run("r c ./project --json")
        if is_bot is None:
            assert "not a section" in cli.logged.stderr
            continue

        names = [bot["name"] for bot in json.loads(cli.logged.stdout)["bots"]]
        assert any(name.startswith("Robin") for name in names) == is_bot, text

    config.unlink()
    git.run_git_command("remote", "add", "upstream", "git@github.com:someone/project.git", cwd=project)
    cli.run("r c ./project")
    assert cli.logged.stderr == "WARNING reporting on a fork, github.com/acme/project, not on github.com/someone/project\n"
    git.run_git_command("remote", "set-url", "upstream", "git@github.com:Acme/project.git", cwd=project)
    cli.run("r c ./project")
    assert not cli.logged.stderr  # The same repo

    git.run_git_command("clone", "--depth=2", f"file://{project}", "shallow")
    cli.run("r c ./shallow")
    assert "  shallow clone, its history stops early" in output(cli)[0]
