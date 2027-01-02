from __future__ import annotations

import io
import os
from pathlib import Path

import pytest
from rich.console import Console

from mgit import render
from mgit.clone import Cloner, CloneTarget
from mgit.config import MgitConfig
from mgit.git import Git, MgitError, short_path
from mgit.repo_arg import RepoArg

CONFIG = """
[clone]
local.example.com/acme/{name} = {root}/local/{name}
github.com/zsimic/{name} = {root}/github/{name}
github.com/codrsquad/{name} = {root}/github/{name}
github.com/{owner}/{name} = {root}/src/{owner}/{name}
gitlab.com/{owner}/{name} = {root}/gitlab/{owner}/{name}
git.example.com/acme/{group}-{name} = {root}/projects/{group}/{name}
git.example.com/acme/{name} = {root}/projects/{group}/{name}

[forges]
git.example.com = github
local.example.com = github

[aliases]
github.example.com = git.example.com
search.example.com/r/github.example.com = git.example.com

[fetch]
local.example.com = local.example.com:{path}.git  # Reached over a fake ssh, see `local_ssh()`

[push]
local.example.com = local.example.com:push/{path}.git

[commands]
group = '{root}/group.sh' {url}
"""
GROUP_SCRIPT = """#!/bin/sh
echo "$1" >> "$(dirname "$0")/asked.txt"
case "$1" in
  https://git.example.com/acme/web-ui-*) echo web-ui;; */web-old) echo legacy;; */web-*) echo web;; */zz-*) echo zz;;
  */tool) echo misc;; */odd) echo 'has space';; */two) printf 'web\nweb-ui\n';;
  */gone-*) echo "repo ${1##*/} not found" >&2; exit 1;; *) echo "no topics for $1" >&2;;
esac
"""


@pytest.fixture
def config(cli, monkeypatch):  # noqa: ARG001, `cli` runs the test in a temp folder
    """Config file in the test's temp folder, its rules placing repos under it, with a command that tells groups"""
    root = Path.cwd()
    path = root / "mgit.ini"
    path.write_text(CONFIG.replace("{root}", str(root)))
    script = root / "group.sh"
    script.write_text(GROUP_SCRIPT)
    script.chmod(0o755)
    monkeypatch.setenv("MGIT_CONFIG", str(path))
    for group in ("web", "web-ui"):
        (root / "projects" / group).mkdir(parents=True)

    return path


def shown_raw(cli, link: str) -> str:
    """`mgit info <link>` output, the command having failed (a misplaced checkout, say)"""
    cli.run("info", link)
    assert cli.failed
    return cli.logged.stdout


def shown(cli, link: str) -> dict[str, str]:
    """`mgit info <link>` output, as label -> value: the folder and the URL come first, unlabeled"""
    cli.run("info", link)
    assert cli.succeeded, cli.logged
    folder, url, *details = cli.logged.stdout.replace(str(Path.cwd()), "<root>").splitlines()
    info = {"folder": folder.strip(), "url": url.strip()}
    for line in details:
        label, value = line.split(maxsplit=1)
        info[label] = value.strip()

    return info


LINKS = {  # Each form of link a forge (or code search) shows, and the repo it points to
    "github.com/psf/requests": [
        "https://github.com/psf/requests",
        "https://github.com/psf/requests?tab=readme-ov-file#readme",
        "https://github.com/psf/requests/blob/main/src/requests/api.py#L14",
        "https://github.com/psf/requests/tree/main/src",
        "https://github.com/psf/requests/pull/12/files",
        "https://github.com/psf/requests/commit/0e322af8",
        "https://github.com/psf/requests/issues/7",
        "https://github.com/psf/requests/releases/tag/v2.31.0",
        "https://github.com/psf/requests.git",
        "git@github.com:psf/requests.git",
        "ssh://git@github.com:22/psf/requests",
        "github.com/psf/requests",
        "https://sourcegraph.com/github.com/psf/requests/-/blob/pyproject.toml",  # Built-in alias, no config needed
        "https://sourcegraph.com/r/github.com/psf/requests@v2.31.0/-/blob/pyproject.toml",  # At a revision
        "https://sourcegraph.com/github.com/psf/requests@feature/x/-/blob/pyproject.toml",
        "git+https://github.com/psf/requests.git@feature/x",
        "git+https://github.com/psf/requests@feature/x",
        "https://github.com/psf/requests.git/info/refs",
        "https://github.com/psf/requests/tree/main/tests/testrepo.git",  # A folder of the repo, not a repo
        "https://sourcegraph.com/github.com/psf/requests",
    ],
    "gitlab.com/group/repo": [
        "https://gitlab.com/group/repo",
        "https://gitlab.com/group/repo/tree/main/docs",  # Old links have no `/-/`
        "https://gitlab.com/group/repo/-/blob/main/x.py",
        "https://gitlab.com/group/repo/-/merge_requests/3",
        "git@gitlab.com:group/repo.git",
        "git+https://gitlab.com/group/repo@feature/x",
        "https://sourcegraph.com/gitlab.com/group/repo/-/blob/x.py",
    ],
    "git.example.com/acme/web-ui-kit": [
        "https://github.example.com/acme/web-ui-kit/pull/3",  # The web UI host, an alias
        "https://search.example.com/r/github.example.com/acme/web-ui-kit/-/blob/x.py?L4",
        "https://search.example.com/r/github.example.com/acme/web-ui-kit@main/-/blob/x.py",
    ],
}


ARGS = {  # What a `REPO` is taken for, from its text only
    "BaseName requests": ["requests", "requests/", "requests.git", " requests "],
    "BaseName my.site": ["my.site"],
    "BaseName 2048": ["2048"],
    "BaseName .github": [".github"],
    "BaseName a-b_c-2.x": ["a-b_c-2.x"],
    "ShortName psf/requests": ["psf/requests", "psf/requests.git", "psf/requests/"],
    "ShortName group/sub/tool": ["group/sub/tool"],
    "ShortName ~me/tool": ["~me/tool"],  # sr.ht
    "ShortName joe_acme/.github": ["joe_acme/.github"],
    "Link github.com/psf/requests": [
        "HTTPS://github.com/psf/requests",
        "github.com/psf/requests/?x=https://y",
        "git@github.com:psf/requests",
    ],
    "LocalPath /src/web": ["/src/web", "/src/web/", "/src/other/../web", "/src/./web"],
    "it's empty": ["", " "],
    "it has spaces": ["see https://github.com/psf/requests", "https://github.com/psf/requests python", "some words"],
    "a URL starts with": ["foo-https://github.com/psf/requests", "://github.com/psf/requests", "ftp://github.com/psf/requests"],
    "only a host": ["https://github.com", "github.com/"],
    "Can't resolve a repo URL": ["https://localhost/a/b", "foo:bar", "https://github.com/../a", ".github/a"],
    "letters, digits": ["caf\u00e9s", "me/tool!", "me/tool@v1", "...?"],
    "and end with a letter or digit": ["_x", "-x", "..x", ".-x", "a--b", "a-", "a.", "a_", "me/..", "me/-x", "me/a--b", "me/a-.git"],
    "can't be an owner's name": ["a--b/c", "-a/c", "a-/c", "x" * 40 + "/c", "@types/node", "a//c", "a/../c"],
    "too long, 100": ["x" * 101],
    "too long, 255": ["a/" * 200 + "b"],
    "too long, 4,096": ["./" + "x" * 5000, "https://github.com/psf/" + "x" * 5000],
}


def test_repo_arg(monkeypatch, tmp_path):
    def taken_for(text: str) -> str:
        try:
            arg = RepoArg.parse(text)
            return f"{type(arg).__name__} {arg}"

        except MgitError as e:
            return next((why for why in ARGS if why in e.message), e.message)

    seen = {text: taken_for(text) for texts in ARGS.values() for text in texts}
    assert seen == {text: what for what, texts in ARGS.items() for text in texts}

    monkeypatch.chdir(tmp_path)
    paths = {"./a/b": "a/b", "../x": "../x", ".": "", "~/x": str(Path.home() / "x"), "./~x": "~x"}
    assert {text: str(RepoArg.parse(text)) for text in paths} == {text: os.path.normpath(tmp_path / path) for text, path in paths.items()}


def test_repo_or_path(cli, git, config, monkeypatch):
    """`src/me/kit` is a repo, `./src/me/kit` a folder, whatever is there"""
    git.init("src/me/kit", include_readme=False).remote("add", "origin", "https://github.com/me/kit.git")
    Path("elsewhere").mkdir()
    Path("notes.txt").touch()
    for path, problem in (
        ("./a/b", f"Folder {config.parent}/a/b does not exist\n"),
        ("./notes.txt", f"{config.parent}/notes.txt is not a folder\n"),
        ("./elsewhere", f"{config.parent}/elsewhere is not a checkout"),
    ):
        cli.run("info", path)
        assert cli.failed
        assert cli.logged.stderr.startswith(problem)

    for path in ("./a/b", "./src/me/kit", "../kit", "~/kit", str(config.parent / "src/me/kit"), "."):
        cli.run("clone", path)
        assert cli.failed
        assert "clone takes a link or repo name" in cli.logged.stderr

    assert shown(cli, "./src/me/kit")["repo"] == "github.com/me/kit"
    cli.run("info", "src/me/kit")
    assert cli.failed
    assert " matches the repo name 'src/me/kit'" in cli.logged.stderr
    monkeypatch.chdir("elsewhere")
    assert "/src/me/kit" in shown(cli, "../src/me/kit")["folder"]
    cli.run("find-or-clone", "../src/me")  # The only checkout in it
    assert cli.logged.stdout == f"{config.parent}/src/me/kit\n"


def test_report_repo(cli, git, config, monkeypatch):
    """Reports are on the repo that the rules say, never on another one found by its name, and nothing is cloned for them"""
    git.init("src/pallets/flask").remote("add", "origin", "git@github.com:pallets/flask.git")
    git.init("github/tool").remote("add", "origin", "https://github.com/codrsquad/tool.git")
    for repo in (
        "https://github.com/Pallets/flask/pull/12?x=1",
        "pallets/flask",
        "tool",  # A rule needs only that name
        "./src/pallets/flask",
    ):
        cli.run("report", "contributors", repo)
        assert cli.succeeded
        assert cli.logged.stdout.startswith("1 commit by 1 person")
        assert not cli.logged.stderr

    (config.parent / "src/pallets/click").mkdir()
    git.init("github/taken").remote("add", "origin", "https://github.com/someone/taken.git")
    places = f"{config.parent}/local/flask and {config.parent}/github/flask are not cloned, that's where your rules put 'flask'"
    for repo, problem in (
        ("https://github.com/psf/black", "/src/psf/black is not cloned, `mgit clone https://github.com/psf/black` does that\n"),
        ("https://github.com/pallets/click", "/src/pallets/click  already there, and not a git checkout\n"),
        ("https://example.org/psf/black", " matches example.org/psf/black\n"),
        ("psf/black", "/src/psf/black and {root}/gitlab/psf/black are not cloned, `mgit clone psf/black` does that\n"),
        ("flask", f"{places}. To search for it: mgit info flask\n"),  # Though `pallets/flask` is
        ("taken", "/github/taken  already there, a checkout of github.com/someone/taken\n"),
        ("a/b/c/d", " matches the repo name 'a/b/c/d'\n"),
        ("./src/pallets", "/src/pallets is not a checkout\n"),  # Not the only one in it
    ):
        for report in ("contributors", "health"):
            cli.run("-vv", "report", report, repo)
            assert cli.failed
            assert not cli.logged.stdout
            assert problem.replace("{root}", str(config.parent)) in cli.logged.stderr
            assert " clone --quiet" not in cli.logged.stderr
            assert "ls-remote" not in cli.logged.stderr

    cli.run("report contributors")
    assert cli.failed
    assert "Not in a checkout" in cli.logged.stderr

    # Without a config, paths still work
    monkeypatch.delenv("MGIT_CONFIG")
    cli.run("report contributors ./src/pallets/flask")
    assert cli.succeeded
    cli.run("report contributors https://github.com/pallets/flask")
    assert cli.failed
    assert "No config file" in cli.logged.stderr


def test_forges(cli, config, monkeypatch):
    rules = "[clone]\nlab.example.com/{group}/{name} = ~/lab/{group}/{name}\n"
    subgroups = "lab.example.com/{group}/{sub}/{name} = ~/lab/{group}/{sub}/{name}\n"
    link = "https://lab.example.com/acme/sub/tool"
    top_level = "lab.example.com/{name} = ~/lab/{name}\n"
    for extra, hint in (  # Only what the rules agree with: no forge has repos without an owner
        (top_level, ""),
        ("", ", or add `lab.example.com = github` (or `gitlab`) under [forges]"),
        (subgroups, ", or add `lab.example.com = gitlab` under [forges]"),
    ):
        config.write_text(rules + extra)
        cli.run("clone", "-n", link)
        assert cli.failed
        assert cli.logged.stderr == f"Not a repo: '{link}', unclear where the repo ends on lab.example.com: use a clone URL{hint}\n"
        assert not cli.logged.stdout

    run_list(cli, monkeypatch, "-n", links=[link, link + ".git"])
    assert cli.failed
    assert "1 problem, nothing cloned" in cli.logged.stderr
    assert shown(cli, link + ".git")["repo"] == "lab.example.com/acme/sub/tool"

    config.write_text(rules + subgroups + "[forges]\nLAB.example.com = gitlab\n")
    for suffix in ("", "/-/issues/3", "/blob/main/readme"):
        assert shown(cli, link + suffix)["repo"] == "lab.example.com/acme/sub/tool"


def test_link_forms(cli, config):
    seen = {link: shown(cli, link)["repo"] for links in LINKS.values() for link in links}
    assert seen == {link: repo for repo, links in LINKS.items() for link in links}

    # A built-in alias claimed by the config for another host: the config wins
    config.write_text("[aliases]\nSourcegraph.com/GitHub.com = a.com\n[clone]\na.com/b/{x} = ~/a/{x}\n")
    assert shown(cli, "https://sourcegraph.com/github.com/b/c/-/blob/x.py")["repo"] == "a.com/b/c"
    cli.run("info", "https://sourcegraph.com/r/github.com/b/c")  # The other built-in one stays: per prefix
    assert "No rule in " in cli.logged.stderr
    assert " matches github.com/b/c" in cli.logged.stderr

    # GitLab has groups in groups: with a rule for each depth, none takes a page of a repo for a deeper one
    depths = ("{a}/{name}", "{a}/{b}/{name}", "{a}/{b}/{c}/{name}")
    config.write_text("\n".join(["[clone]", *(f"gitlab.com/{depth} = ~/lab/{depth}" for depth in depths)]))
    assert shown(cli, "git@gitlab.com:group/sub/tree")["repo"] == "gitlab.com/group/sub/tree"
    assert shown(cli, "gitlab.com/group/sub/tree/-/issues/2")["repo"] == "gitlab.com/group/sub/tree"
    for repo in ("group/repo", "group/sub/repo", "group/sub/deeper/repo"):
        for page in ("", "/", ".git", "/-/issues/3", "/blob/main/x.py"):
            assert shown(cli, f"https://gitlab.com/{repo}{page}")["repo"] == f"gitlab.com/{repo}"


@pytest.mark.usefixtures("config")
def test_link_past_a_rule(cli, monkeypatch):
    """A link telling where its repo ends is never taken for the repo that a shorter rule sees at its start"""
    links = [
        "https://gitlab.com/group/sub/a.git",
        "git@gitlab.com:group/sub/a",
        "ssh://git@gitlab.com/group/sub/a",
        "https://gitlab.com/group/sub/a/-/issues/3",
        "https://gitlab.com/group/sub/a",  # On that host, a page of `group/sub` would have a `/-/`
    ]
    for link in links:
        cli.run("clone", "-n", link)
        assert cli.failed
        assert not cli.logged.stdout
        assert " matches gitlab.com/group/sub/a\n" in cli.logged.stderr

    run_list(cli, monkeypatch, links=links)
    assert "lines 1, 2, 3, 4, 5: No rule in " in cli.logged.stderr
    assert "\n1 problem, nothing cloned\n" in cli.logged.stderr

    for link, problem in (
        ("https://github.com/group/sub/a.git", "a repo on github.com is `owner/name`"),
        ("git@github.com:a.git", "a repo on github.com is `owner/name`"),
        ("https://github.com/psf", "a repo on github.com is `owner/name`"),
        ("https://gitlab.com/group", "a repo on gitlab.com is `group/name`, or deeper"),
    ):
        cli.run("clone", "-n", link)
        assert cli.failed
        assert cli.logged.stderr == f"Not a repo: '{link}', {problem}\n"


@pytest.mark.usefixtures("config")
def test_info(cli):
    assert shown(cli, "https://github.com/psf/requests/blob/main/src/api.py#L14") == {
        "repo": "github.com/psf/requests",
        "url": "https://github.com/psf/requests.git",
        "rule": "github.com/{owner}/{name} -> <root>/src/{owner}/{name}",
        "folder": "<root>/src/psf/requests  not cloned",
    }

    assert shown(cli, "https://github.com/zsimic/mgit/pull/3")["folder"] == "<root>/github/mgit  not cloned"

    # Aliases are rewritten to their host, before asking the group command
    info = shown(cli, "https://search.example.com/r/github.example.com/acme/web-ui-kit/-/blob/x.py?L4")
    assert info["repo"] == "git.example.com/acme/web-ui-kit"
    assert info["url"] == "https://git.example.com/acme/web-ui-kit.git"
    assert info["folder"] == "<root>/projects/web-ui/kit  not cloned"
    assert info["group"] == "web-ui  from command: '<root>/group.sh' {url}"
    assert shown(cli, "github.example.com/acme/web-kit")["folder"] == "<root>/projects/web/kit  not cloned"
    assert shown(cli, "github.com/codrsquad/pickley")["folder"] == "<root>/github/pickley  not cloned"

    # The command's answer isn't a prefix of the name: the next rule takes over, without asking again
    asked = Path("asked.txt")
    asked.unlink()
    assert shown(cli, "github.example.com/acme/web-old")["folder"] == "<root>/projects/legacy/web-old  not cloned"
    assert shown(cli, "https://github.example.com/acme/tool")["folder"] == "<root>/projects/misc/tool  not cloned"
    assert asked.read_text().split() == ["https://git.example.com/acme/web-old", "https://git.example.com/acme/tool"]


def test_unknown_group(cli, config):
    """No group: the next rule that matches says where the repo goes. The command failing: nothing does."""
    root = Path.cwd()
    fallback = f"git.example.com/{{owner}}/{{name}} = {root}/projects/{{owner}}/{{name}}"
    config.write_text(config.read_text().replace("[clone]", f"[clone]\n{fallback}"))
    info = shown(cli, "git.example.com/acme/xx-tool")
    assert info["folder"] == "<root>/projects/acme/xx-tool  not cloned"
    assert info["rule"] == "git.example.com/{owner}/{name} -> <root>/projects/{owner}/{name}"
    assert info["group"] == "none: no topics for https://git.example.com/acme/xx-tool"

    for name, why in (
        ("gone-tool", "repo gone-tool not found"),
        ("odd", "it gave 'has space', not a plain folder name"),
    ):
        cli.run("info", f"git.example.com/acme/{name}")
        assert cli.failed
        assert f"acme/{name}: no known group (its command failed: {why})" in cli.logged.stderr

    # Without the fallback the missing group is reported.
    config.write_text(config.read_text().replace("git.example.com/{owner}/{name} =", "elsewhere.example.com/{owner}/{name} ="))
    cli.run("info", "git.example.com/acme/xx-tool")
    assert cli.failed
    why = "its command gave nothing: no topics for https://git.example.com/acme/xx-tool"
    assert f"acme/xx-tool: no known group ({why})" in cli.logged.stderr


def test_config_files(cli, monkeypatch):
    """`mgit.ini` and the other `.ini` files next to it, for the default folder"""
    root = Path.cwd()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(root))
    folder = root / "mgit"
    folder.mkdir()
    main, team, work = (folder / f"{name}.ini" for name in ("mgit", "team", "work"))
    for name in (".hidden.ini", "mgit.ini.bak"):
        (folder / name).write_text("[not read")

    # Only a file some tool maintains, without any rule: a first one is suggested
    team.write_text("[aliases]\ngithub.example.com = git.example.com\n[commands]\nx = basename {folder} {url}\n")
    cli.run("info", "github.example.com/acme/api")
    assert cli.failed
    assert f"No config file {short_path(main)}: " in cli.logged.stderr
    assert "  [clone]\n  git.example.com/{owner}/{name} = ~/src/" in cli.logged.stderr  # Not for the alias: it would match nothing

    # The command in one file serves the rules of all. `{folder}`: what comes before `{x}`
    main.write_text(f"[clone]\ngit.example.com/acme/{{name}} = {root}/dev/{{x}}/{{name}}\n")
    info = shown(cli, "github.example.com/acme/api")
    assert info["folder"] == "<root>/dev/dev/api  not cloned"
    assert info["config"] == "<root>/mgit/mgit.ini, team.ini"

    # `mgit.ini` wins, the others have to agree
    work.write_text(f"[aliases]\ngithub.example.com = git.example.com\n[clone]\ngit.example.com/acme/{{name}} = {root}/work/{{name}}\n")
    assert shown(cli, "github.example.com/acme/api")["folder"] == "<root>/dev/dev/api  not cloned"
    work.write_text("[aliases]\nGitHub.example.com = x.com\n")
    cli.run("info", "git.example.com/acme/api")
    assert cli.failed
    assert f"work.ini:2: also in {short_path(team)}:2, set differently\n  GitHub.example.com = x.com\n" in cli.logged.stderr

    cli.run("config")  # The files are shown, each under its path, then what's wrong in them
    assert cli.failed
    lines = cli.logged.stdout.replace(str(root), "<root>").splitlines()
    assert [line for line in lines if line.startswith("<root>")] == [f"<root>/mgit/{name}.ini" for name in ("mgit", "team", "work")]
    assert "  github.example.com = git.example.com" in lines
    assert "set differently" in cli.logged.stderr

    monkeypatch.setenv("MGIT_CONFIG", str(main))  # That file alone
    cli.run("info", "git.example.com/acme/api")
    assert "mgit.ini:2: folder uses x, not in the pattern, [commands] or [folders]" in cli.logged.stderr
    main.write_text("[clone]\na.com/{name} = ~/a/{name}\n")
    cli.run("config")
    assert cli.succeeded
    assert cli.logged.stdout.replace(str(root), "<root>").splitlines()[0] == "<root>/mgit/mgit.ini  from $MGIT_CONFIG"
    assert "team.ini" not in cli.logged.stdout


def test_former_config(cli, git, monkeypatch):
    """Someone upgrading from mgit 2 is told that their `mgit.toml` isn't read, until they have an `mgit.ini`"""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(Path.cwd()))
    git.init("src/one")
    git.init("src/me/two")
    former = Path.cwd() / "mgit/mgit.toml"
    former.parent.mkdir()
    former.write_text('[clone]\n"~/src/{owner}/{name}" = "github.com/{owner}/{name}"\n')
    told = f"{short_path(former)} is from mgit 2, and not read anymore"
    cli.run("src")  # Works without a config, but doesn't find `me/two`
    assert cli.succeeded
    assert cli.logged.stderr.startswith(f"WARNING {told}")
    cli.run("config")
    assert cli.failed
    assert "No config file " in cli.logged.stderr
    assert told in cli.logged.stderr

    monkeypatch.setenv("MGIT_CONFIG", str(former))
    cli.run("info", "github.com/me/two")
    assert cli.logged.stderr.startswith(told)
    monkeypatch.delenv("MGIT_CONFIG")
    former.with_suffix(".ini").write_text(f"[clone]\ngithub.com/{{owner}}/{{name}} = {Path.cwd()}/src/{{owner}}/{{name}}\n")
    cli.run("src")
    assert "me/two" in cli.logged.stdout
    assert not cli.logged.stderr


def test_named_folders(cli, git, monkeypatch):
    """Rules shared by a team, each one says where their repos go: until then, these rules aren't used"""
    root = Path.cwd()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(root))
    main, team = root / "mgit/mgit.ini", root / "mgit/team.ini"
    main.parent.mkdir()
    rules = "git.example.com/acme/{x}-{name} = {work}/{x}/{name}\ngit.example.com/{owner}/{name} = {work}/{owner}/{name}\n"
    hosts = "[forges]\ngit.example.com = github\n[aliases]\ngithub.example.com = git.example.com"
    team.write_text(f"{hosts}\n[clone]\n{rules}[commands]\nx = basename {{folder}} {{url}}\n")

    link = "https://github.example.com/acme/dev-kit/pull/3"
    own = f"[clone]\ngithub.com/{{owner}}/{{name}} = {root}/src/{{owner}}/{{name}}\n"
    for text in (None, own):  # Without a `mgit.ini` too
        if text:
            main.write_text(text)

        cli.run("info", link)
        assert cli.failed
        needed = f"team.ini has a rule for it, once you say where in {short_path(main)}, for example:\n\n  [folders]\n  work = ~/work\n"
        assert f"No folder for git.example.com/acme/dev-kit: {needed}" in cli.logged.stderr
        assert "More in https://zsimic.github.io/mgit/rules/#share-rules-with-a-team\n" in cli.logged.stderr

        cli.run("config")
        assert cli.succeeded
        assert cli.logged.stdout.endswith("\n\n2 rules in team.ini not used: no `work` in [folders]\n")

    assert shown(cli, "github.com/psf/requests")["folder"] == "<root>/src/psf/requests  not cloned"

    # A checkout of such a repo isn't one that no rule knows, nor "safe to remove"
    git.init("src/acme/dev-kit").remote("add", "origin", "https://git.example.com/acme/dev-kit.git")
    needed = f"`work = <folder>` under [folders], in {short_path(main)}"
    cli.run("upkeep", "audit-clones", "--list", "src")
    assert cli.failed
    assert f"acme/dev-kit  rule needs a folder {needed}\n" in cli.logged.stdout
    cli.run("info", "./src/acme/dev-kit")
    assert cli.failed
    assert cli.logged.stdout.endswith(f"/src/acme/dev-kit  rule needs a folder\n  needs     {needed}\n")

    # One's own rule does without the team's, its aliases still apply
    main.write_text(f"[clone]\ngit.example.com/{{owner}}/{{name}} = {root}/all/{{owner}}/{{name}}\n")
    assert shown(cli, link)["folder"] == "<root>/all/acme/dev-kit  not cloned"

    # Once named, all of them do, except those that `mgit.ini` has too
    named = f"[folders]\nwork = {root}/dev\n"
    main.write_text(named)
    info = shown(cli, link)
    assert info["folder"] == "<root>/dev/dev/kit  not cloned"
    assert info["x"] == "dev  from command: basename {folder} {url}"
    assert info["rule"] == "git.example.com/acme/{x}-{name} -> <root>/dev/{x}/{name}"
    main.write_text(f"{named}[clone]\ngit.example.com/acme/{{x}}-{{name}} = {{work}}/{{x}}/{{x}}-{{name}}\n")
    assert shown(cli, link)["folder"] == "<root>/dev/dev/dev-kit  not cloned"
    assert shown(cli, "git.example.com/other/tool")["folder"] == "<root>/dev/other/tool  not cloned"


def test_clone_split_name(cli, config):
    config.write_text("[clone]\na.com/{x}-{y} = ~/src/{x}/{y}\n")
    cli.run("clone -n a.com/..-kit")
    assert cli.failed
    assert "unsafe checkout folder" in cli.logged

    config.write_text("[clone]\na.com/{x}-{y} = ~/dev/../src/{x}/{y}\n")  # What the rule itself spells out is fine
    cli.run("clone -n a.com/web-kit")
    assert cli.succeeded
    cli.run("clone -n a.com/..-kit")
    assert cli.failed

    config.write_text("[clone]\na.com/me/lib-{name} = ~/src/{name}\n")
    cli.run("clone -n foo")
    assert cli.failed
    cli.run("clone -n lib-foo")
    assert "https://a.com/me/lib-foo.git" in cli.logged.stdout


def test_info_errors(cli, config, monkeypatch):
    cli.run("info", "https://localhost/psf/requests")
    assert cli.failed
    assert "Can't resolve a repo URL from 'https://localhost/psf/requests'" in cli.logged

    cli.run("info")
    assert cli.failed
    assert "Not in a checkout: give a link, a short name, or a checkout's folder" in cli.logged

    cli.run("info", "a/b/c/d")  # A short name no rule's folder takes: no network involved
    assert cli.failed
    assert "matches the repo name 'a/b/c/d'" in cli.logged

    cli.run("info", "https://bitbucket.org/group/repo")
    assert cli.failed
    assert "matches bitbucket.org/group/repo" in cli.logged

    config.write_text("[clone]\na.com/{y} = ~/a/{x}/{y}\n[commands]\nx = ~/no/such/command {url}\n")
    cli.run("info", "a.com/b")
    assert cli.failed
    assert "[commands] x: [Errno 2] No such file or directory: " in cli.logged.stderr  # A warning, then the error
    assert ": not running it anymore\n" in cli.logged.stderr
    assert "'~/no" not in cli.logged.stderr  # Expanded: there's no shell to do it
    assert "a.com/b: no known x (its command failed: [Errno 2] No such file or directory" in cli.logged.stderr
    config.write_text(CONFIG.replace("{root}", str(Path.cwd())))

    cli.run("info", "https://github.example.com/someone/tool")
    assert cli.failed
    assert "matches git.example.com/someone/tool" in cli.logged

    # Problems in the config file are reported before any link is looked at, with the line at fault
    for rules, problem in (
        ("a.com/{x} = ~/a/{x}\na.com/{y} = ~/b/{y}", "matches 'a.com/{x}' and 'a.com/{y}' equally"),
        ("a.com/{x}-{y} = ~/{x}/{y}", "can be split in more than one way"),
        ("a.com/{x} = ~/{y}", "mgit.ini:2: folder uses y, not in the pattern, [commands] or [folders]\n  a.com/{x} = ~/{y}\n"),
        ("a.com/{x} = ~/a", "folder doesn't use x: different repos would get the same folder"),
        ("a.com/{x} = ~/a/{x}\n# Again\na.com/{x} = ~/b/{x}", "mgit.ini:4: already on line 2"),
        ("a.com/{x} = a/{x}", "folder must be absolute"),
        ("~/a/{x} = a.com/{x}", "the repo goes on the left, its folder on the right"),
        ("https://a.com/{x} = ~/a/{x}", "mgit.ini:2: a repo is its host, then its path, like `github.com/{owner}/{name}`: no `https://`"),
        ("git@a.com:b/{x} = ~/a/{x}", "a repo is its host, then its path"),
        ("a.com/{x}.git = ~/a/{x}", "a repo is its host, then its path"),
        ("a.com = ~/a", "a repo is its host, then its path"),
        ("github.com/{x} = ~/a/{x}", "mgit.ini:2: a repo on github.com is `owner/name`\n"),
        ("sourcegraph.com/a.com/{x} = ~/a/{x}\n; github.com/x = ~/x\ngitlab.com/{x} = ~/b/{x}", "mgit.ini:4: a repo on gitlab.com is "),
        ("b.com/{x} = ~/b/{x}\n[aliases]\nb.com = a.com", "mgit.ini:2: starts with an alias, of a.com: use that one"),
        ('"a.com/{x}" = "~/a/{x}"', "no quotes nor brackets needed"),
        ("a.com/{x}", "expected something like `github.com/{owner}/{name} = ~/src/{owner}/{name}`"),
        ("[hosts.x]", "not a section, those are [clone], [folders], [aliases], [forges], [fetch], [push], [commands] and [bots]"),
        ("[forges]\na.com = unknown", "expected `github` or `gitlab`"),
        ("[forges]\ngithub.com = gitlab", "github.com already uses github"),
        ("[forges]\na.com = github\n[clone]\na.com/{name} = ~/a/{name}", "a repo on a.com is `owner/name`"),
        ("[aliases]\nfoo = a.com", "'foo' doesn't start with a host"),
        ("[aliases]\na.com = b.com/r/a.com", "'b.com/r/a.com' isn't a host alone, like `git.example.com`"),
        ("[aliases]\nc.com = b.com\nb.com = a.com", "mgit.ini:3: b.com is itself an alias, of a.com"),
        ("a.com/{x} = {work}/{x}", "folder uses work, not in the pattern, [commands] or [folders]"),
        ("a.com/{x} = ~/{work}/{x}\n[folders]\nwork = ~/w", "`{work}` is a whole folder, it can only come first"),
        ("[folders]\nwork = dev", "a folder goes on the right, like `~/dev`"),
        ("[folders]\nx = ~/w\n[commands]\nx = echo {url}", "mgit.ini:3: also in [commands], "),
        ("[fetch]\na.com = https://a.com/x", "a URL with `{path}` goes on the right"),
        ("[commands]\nx = echo", "the command needs a `{url}`"),
        ("[commands]\nx = echo 'a {url}", "can't split the command in words: No closing quotation"),
        ("[commands]\nx-y = echo {url}", "'x-y' can't be a placeholder"),
        (
            "a.com/{y}-{x}-{z} = ~/{y}/{x}/{z}\n[commands]\nx = echo {url} {folder}",
            "no placeholder can come before {x}: that's the `{folder}`",
        ),
    ):
        config.write_text(f"[clone]\n{rules}\n")
        cli.run("info", "a.com/b-c-d")
        assert cli.failed
        assert problem in cli.logged

    config.write_text("github.com/{x} = ~/{x}")
    cli.run("config")
    assert cli.failed
    assert "mgit.ini:1: goes under a section, like [clone]\n  github.com/{x} = ~/{x}\n" in cli.logged.stderr

    monkeypatch.setenv("MGIT_CONFIG", "no-such-file.ini")  # A first rule suggested, for the host of the link given
    cli.run("clone", "-n", "https://gitlab.com/group/repo/-/blob/main/x.py")
    assert cli.failed
    starter = "No config file no-such-file.ini: it says where repos go, for example:\n\n  [clone]\n  gitlab.com/{owner}/{name} = ~/src/"
    assert starter in cli.logged.stderr
    cli.run("config")
    assert cli.failed
    assert "No config file no-such-file.ini" in cli.logged.stderr
    cli.run("config", "--path")  # Where it goes, there or not
    assert cli.succeeded
    assert cli.logged.stdout.strip() == str(Path("no-such-file.ini").absolute())


@pytest.mark.usefixtures("config")
def test_audit_clones(cli, git, monkeypatch):
    for path, url in (
        ("projects/web/kit", "https://git.example.com/acme/web-kit.git"),
        ("projects/web/ui-kit", "https://git.example.com/acme/web-ui-kit.git"),
        ("projects/web/kit2", "git@github.example.com:acme/web-kit2"),  # In its place, through another URL
        ("projects/web/kit-copy", "git@github.example.com:acme/web-kit"),  # Same repo as `web/kit`
        ("projects/old/plato", "https://elsewhere.example.com/plato.git"),  # No rule for that host
        ("projects/acme/zz-tool", "https://git.example.com/acme/zz-tool.git"),  # Only the group command knows `zz`
        ("projects/acme/gone-tool", "https://git.example.com/acme/gone-tool.git"),  # The group command fails for it
    ):
        git.init(path, include_readme=False).remote("add", "origin", url)

    git.init("projects/web/none", include_readme=False)
    Path("projects/web/ui-kit/wip.txt").write_text("")  # Work that would be lost, were it cloned again in its place
    Path("projects/notes.txt").write_text("")
    Path("projects/web/stray").mkdir()
    cli.run("upkeep", "audit-clones", "projects")
    assert cli.failed
    lines = [line.rstrip() for line in cli.logged.stdout.replace(str(Path.cwd()), "<root>").splitlines()]
    assert lines == [
        "<root>/projects  8 checkouts, 1 ok",
        "  rule git.example.com/acme/{group}-{name} -> <root>/projects/{group}/{name}",
        "  rule git.example.com/acme/{name} -> <root>/projects/{group}/{name}",
        "  no origin               1  web/none",
        "  origin matches no rule  1  old/plato",
        "  not placeable           1  acme/gone-tool",
        "    1 as [commands] group failed: repo gone-tool not found",  # The audit goes on
        "  misplaced               2  acme/zz-tool, web/ui-kit",
        "  duplicate               1  web/kit-copy",
        "  unexpected file         1  notes.txt",
        "  folder not a checkout   1  web/stray",
        "  origin not canonical    2  web/kit-copy, web/kit2",
    ]

    assert Path("asked.txt").read_text().splitlines().count("https://git.example.com/acme/web-kit") == 1
    cli.run("upkeep", "audit-clones", "--list", "projects")
    stdout = cli.logged.stdout.replace(str(Path.cwd()), "<root>")
    assert "acme/zz-tool    misplaced -> <root>/projects/zz/tool (group zz from command), no local work found" in stdout
    assert "web/ui-kit      misplaced -> <root>/projects/web-ui/kit (group web-ui from command), local work: 1 uncommitted" in stdout

    lines = [line.rstrip() for line in shown_raw(cli, "./projects/web/ui-kit").replace(str(Path.cwd()), "<root>").splitlines()]
    assert lines[:3] == [  # A checkout: where it should be, and what `audit-clones` makes of it
        "<root>/projects/web-ui/kit  not cloned",
        "https://git.example.com/acme/web-ui-kit.git",
        "  checkout  <root>/projects/web/ui-kit  misplaced, local work: 1 uncommitted change",
    ]
    root = Path.cwd()
    monkeypatch.chdir("projects/web/kit/.git")  # `i` is short for `info`, on the current checkout by default
    cli.run("i")
    assert cli.succeeded
    assert cli.logged.stdout.replace(str(root), "<root>").startswith("<root>/projects/web/kit\nhttps://")
    monkeypatch.chdir(root)
    cli.run("info", "./projects/web/kit2")
    assert cli.failed
    assert "  origin  git@github.example.com:acme/web-kit2  not canonical" in cli.logged.stdout
    cli.run("info", "./projects/web/none")
    assert cli.failed
    assert "no folder: the rules can't tell where it goes\n  checkout  " in cli.logged.stdout
    assert "projects/web/none  no origin\n" in cli.logged.stdout  # No URL line: no origin to show
    cli.run("info", "./projects/old/plato")
    assert cli.failed
    assert "\nhttps://elsewhere.example.com/plato.git\n" in cli.logged.stdout  # What's known is shown, laid out the same
    assert "projects/old/plato  origin matches no rule, no local work found" in cli.logged.stdout
    assert "web/kit2        origin not canonical git@github.example.com:acme/web-kit2" in stdout
    assert "web/kit-copy    duplicate of web/kit, no local work found, origin not canonical" in stdout

    oldie = git.init("projects/web/oldie")  # Misplaced (it goes to `legacy/web-old`), with work found nowhere else
    oldie.remote("add", "origin", "https://git.example.com/acme/web-old.git")
    Path("projects/web/oldie/README.md").write_text("changed")
    git.run_git_command("-C", "projects/web/oldie", "stash", "-q")
    git.run_git_command("-C", "projects/web/oldie", "worktree", "add", "-q", "../oldie-wt")
    assert "misplaced, local work: 1 stash, 1 unpushed commit, 1 other worktree" in shown_raw(cli, "./projects/web/oldie")
    git.init("projects/web/fork").remote("add", "origin", "https://git.example.com/acme/web-fork.git")  # Same first commit
    cli.run("upkeep", "audit-clones", "projects")
    assert "  same history            2  web/fork, web/oldie\n" in cli.logged.stdout  # Its worktree isn't a duplicate
    cli.run("upkeep", "audit-clones", "--list", "projects")
    assert "web/fork        ok, same history as web/oldie\n" in cli.logged.stdout

    cli.run("upkeep", "audit-clones", "github")  # A rule's folder, not created yet
    assert "github  not there yet" in cli.logged

    monkeypatch.chdir("projects")  # The current folder by default
    cli.run("upkeep", "audit-clones")
    assert "/projects  " in cli.logged.stdout.splitlines()[0]
    assert "github" not in cli.logged.stdout
    cli.run("upkeep", "audit-clones", "--all")  # Every folder of the rules, wherever we are
    assert "/projects  " in cli.logged.stdout
    assert "github  not there yet" in cli.logged.stdout
    monkeypatch.chdir(root)

    cli.run("upkeep", "audit-clones", "elsewhere")
    assert cli.failed
    assert "places checkouts in" in cli.logged


def test_layout_workspace(cli, git, config, monkeypatch):
    # A folder's checkouts along the levels of the rules' folders under it, with those directly inside
    for path in ("projects/web/kit", "projects/web-ui/kit", "projects/stray/deep/tool"):
        git.init(path, include_readme=False)

    Path("projects/web/kit/notes.txt").write_text("")
    cli.run("status projects")
    assert cli.succeeded
    assert [line.split()[0] for line in cli.logged.stdout.splitlines()] == ["web/kit", "web-ui/kit"]  # Off-layout aside
    cli.run("pending projects")
    assert cli.logged.stdout.splitlines() == ["web/kit:", "  ? notes.txt"]
    cli.run("overview projects")  # Tallied per first level: `web/kit` has an untracked file
    assert cli.succeeded
    lines = cli.logged.stdout.replace(str(Path.cwd()), "<root>").splitlines()
    assert lines[0] == "<root>/projects  2 checkouts"
    rows = [line.split() for line in lines[lines.index("") + 1 :]]
    assert rows == [
        ["checkouts", "changes", "unpushed", "groomable", "stashes", "stale", "fetch"],
        ["web", "1", "1", "·", "·", "·", "·"],
        ["web-ui", "1", "·", "·", "·", "·", "·"],
        ["total", "2", "1", "·", "·", "·", "·"],
    ]
    root = Path.cwd()
    monkeypatch.chdir("projects")
    cli.run("overview")  # The current folder
    assert cli.logged.stdout.replace(str(root), "<root>").splitlines() == lines
    monkeypatch.chdir("web/kit/.git")
    cli.run("overview")  # In a checkout: not a folder of them
    assert cli.failed
    assert "web/kit is a checkout: " in cli.logged.stderr
    monkeypatch.chdir(root)
    cli.run("overview --all projects")
    assert cli.failed
    assert "not allowed with argument" in cli.logged.stderr
    Path("gitlab").mkdir()
    cli.run("overview --all")  # Every folder the rules place checkouts in
    assert "<root>/projects  2 checkouts" in cli.logged.stdout.replace(str(Path.cwd()), "<root>")
    assert cli.succeeded
    assert "gitlab  0 checkouts" in cli.logged.stdout
    assert "github  not there yet" in cli.logged.stdout
    cli.run("overview projects/web/kit")
    assert cli.failed
    assert "is a checkout: `mgit overview` recaps a folder of them" in cli.logged.stderr

    cli.run("status projects/web")  # Directly inside, and along the layout: shown once
    assert cli.logged.stdout.split() == ["kit", "?1", "main"]

    monkeypatch.setenv("MGIT_CONFIG", str(config.parent / "no-such.ini"))  # No config file: only direct checkouts
    cli.run("status projects")
    assert cli.failed
    assert f"No git checkouts in {short_path(Path('projects').absolute())}\n" in cli.logged
    cli.run("overview --all")
    assert cli.failed
    assert "No config file" in cli.logged.stderr
    Path("empty.ini").write_text("")
    monkeypatch.setenv("MGIT_CONFIG", str(root / "empty.ini"))
    cli.run("overview --all")
    assert cli.failed
    assert "No clone rules in" in cli.logged.stderr

    git.init("projects/solo", include_readme=False)  # Mixed depths: directly inside, and along the layout
    cli.run("status projects")
    assert [line.split()[0] for line in cli.logged.stdout.splitlines()] == ["solo"]
    monkeypatch.setenv("MGIT_CONFIG", str(config))
    cli.run("status projects")
    assert [line.split()[0] for line in cli.logged.stdout.splitlines()] == ["solo", "web/kit", "web-ui/kit"]
    config.write_text("[clone")  # A broken config doesn't hide the checkouts directly inside
    cli.run("status projects")
    assert cli.succeeded
    assert "mgit.ini:1: not a section, those are [clone], " in cli.logged.stderr
    assert [line.split()[0] for line in cli.logged.stdout.splitlines()] == ["solo"]


@pytest.mark.usefixtures("config")
def test_audit_goes_on_past_broken_checkout(cli, git):
    git.init("projects/web/kit").remote("add", "origin", "https://git.example.com/acme/web-kit.git")
    broken = git.init("projects/web/broken")
    broken.remote("add", "origin", "https://git.example.com/acme/web-tool.git")
    oid = broken.run_git("rev-parse", "HEAD")
    broken.commit_file("file", "x", "second")
    (broken.cwd / ".git" / "objects" / oid[:2] / oid[2:]).unlink()
    cli.run("upkeep audit-clones --list projects")
    assert cli.failed
    assert "2 checkouts, 1 ok" in cli.logged.stdout
    assert "web/broken  misplaced -> " in cli.logged.stdout
    assert ", can't tell its local work: git rev-list failed: " in cli.logged.stdout  # Not `no local work found`


@pytest.mark.usefixtures("config")
def test_audit_progress():
    """Drawn in place on an interactive terminal: other tests have none"""
    audit = Cloner(MgitConfig.load()).audit(Path("projects"))
    Path("projects/web/kit/.git").mkdir(parents=True)
    audit.scan()
    audit._step(Path.cwd() / "projects/web/kit", "reading its origin")  # As a worker thread would, while judging it
    drawn = io.StringIO()
    console = Console(file=drawn, force_terminal=True, force_interactive=True, width=60, color_system=None)
    with render.AuditProgress(console, audit).shown(live=True):
        pass

    assert "web/kit  reading its origin" in drawn.getvalue()


def local_ssh(monkeypatch, git, *repos: str):
    """Bare repos `remotes/<repo>.git` and `remotes/push/<repo>.git`, `local.example.com:<path>` URLs reaching them
    through a fake ssh running git there. `down.example.com` can't be reached.
    """
    root = Path.cwd()
    for repo in repos:
        for folder in ("remotes", "remotes/push"):
            git.run_git_command("init", "--bare", "-q", str(root / folder / f"{repo}.git"))

    down = 'case "$1" in down.*) echo "ssh: connect to host $1 port 22: Operation timed out" >&2; exit 255;; esac'
    script = root / "ssh.sh"
    script.write_text(f'#!/bin/sh\n{down}\nfor last; do :; done\ncd "{root}/remotes" && eval "git ${{last#git-}}"\n')
    script.chmod(0o755)
    monkeypatch.setenv("GIT_SSH_COMMAND", str(script))
    monkeypatch.setenv("GIT_SSH_VARIANT", "simple")


def test_clone_short_names(cli, git, monkeypatch):
    root = Path.cwd()  # Every rule on the fake ssh host: candidates are checked with no network
    Path("mgit.ini").write_text(f"""
[clone]
local.example.com/acme/{{group}}-{{name}} = {root}/apps/{{group}}/{{name}}
local.example.com/{{owner}}/{{name}} = {root}/src/{{owner}}/{{name}}
local.example.com/me/{{name}} = {root}/mine/{{name}}
local.example.com/team/{{name}} = {root}/mine/{{name}}
local.example.com/kit/{{kind}}-{{name}} = {root}/tools/{{kind}}/{{name}}
local.example.com/kit/{{name}} = {root}/tools/{{kind}}/{{name}}

[fetch]
local.example.com = local.example.com:{{path}}.git

[commands]
kind = '{root}/kind.sh' {{url}}
""")
    Path("kind.sh").write_text('#!/bin/sh\ncase "$1" in */kit/web-*) echo web;; *) echo cli;; esac\n')
    Path("kind.sh").chmod(0o755)
    monkeypatch.setenv("MGIT_CONFIG", str(root / "mgit.ini"))
    local_ssh(monkeypatch, git, "acme/web-kit", "me/tool", "team/tool", "kit/web-lint", "kit/lint")
    # `web/lint` (in `tools/`) read back gives `kit/web-lint` and `kit/lint`, both answering: `kit/lint` goes to `tools/cli/lint`
    cli.run("clone", "-n", "web/lint")  # A repo name never stands for a folder layout in clone
    assert "local.example.com:web/lint.git" in cli.logged.stdout
    assert shown(cli, "web/lint")["repo"] == "local.example.com/kit/web-lint"
    assert shown(cli, "web/kit")["repo"] == "local.example.com/acme/web-kit"  # Not `web/kit` (`src/web/kit`): no such repo
    assert shown(cli, "web/kit")["folder"] == "<root>/apps/web/kit  not cloned"

    for command in ("info", "clone"):
        cli.run(command, "tool")
        assert cli.failed
        listed = "\n  https://local.example.com/me/tool\n  https://local.example.com/team/tool\n"
        assert f"2 repos found for 'tool', pick one:{listed}" in cli.logged.stderr

    git.init("mine/tool", include_readme=False).remote("add", "origin", "local.example.com:team/tool.git")
    assert shown(cli, "tool")["folder"] == "<root>/mine/tool"  # The checkout there says which
    git.init("mine/gadget", include_readme=False).remote("add", "origin", "local.example.com:acme/web-gadget.git")
    stdout = shown_raw(cli, "gadget").replace(str(root), "<root>")  # Judged as its folder would be: misplaced
    assert "  checkout  <root>/mine/gadget  misplaced, no local work found" in stdout

    git.init("apps/web/kit", include_readme=False).remote("add", "origin", "local.example.com:acme/web-kit.git")
    assert shown(cli, "kit")["folder"] == "<root>/apps/web/kit"  # Found looking in `apps/*/kit`, no network
    git.init("src/other/kit", include_readme=False).remote("add", "origin", "local.example.com:other/kit.git")
    cli.run("info", "kit")
    assert cli.failed
    stderr = cli.logged.stderr.replace(str(root), "<root>")
    assert "2 checkouts found for 'kit', pick one:\n  <root>/apps/web/kit\n  <root>/src/other/kit\n" in stderr

    cli.run("info", "nope")
    assert cli.failed
    owners = "".join(f"\n  https://local.example.com/{owner}/nope" for owner in ("kit", "me", "team"))
    assert f"No repo found for 'nope', none of these answer:{owners}\n" in cli.logged.stderr  # All that take only a name

    # No checkout by that name, but a folder of checkouts (a level above them, `{group}` here): no network
    cli.run("info", "web")
    assert cli.succeeded
    assert cli.logged.stdout.replace(str(root), "<root>") == "<root>/apps/web  1 checkout\n  kit  local.example.com/acme/web-kit\n"

    git.init("src/other/bare", include_readme=False)
    git.init("apps/other/app", include_readme=False)
    cli.run("info", "other")  # Two such folders: pick one, by its path
    assert cli.failed
    assert "2 folders found for 'other', pick one:\n  <root>/apps/other\n  <root>/src/other\n" in cli.logged.stderr.replace(
        str(root), "<root>"
    )
    cli.run("info", "./src/other")
    assert cli.succeeded
    assert "src/other  2 checkouts\n  bare  no valid origin\n  kit   local.example.com/other/kit\n" in cli.logged.stdout


def test_clone_loose_names(cli, git, monkeypatch):
    """Part of the name of a checkout, or of a folder above it, finds it, no remote asked"""
    root = Path.cwd()
    Path("mgit.ini").write_text(f"""
[clone]
local.example.com/me/{{name}} = {root}/mine/{{name}}
local.example.com/{{owner}}/{{name}} = {root}/src/{{owner}}/{{name}}
lab.example.com/{{owner}}/{{name}} = {root}/lab/{{owner}}/{{name}}

[fetch]
local.example.com = local.example.com:{{path}}.git
lab.example.com = local.example.com:lab/{{path}}.git
""")
    monkeypatch.setenv("MGIT_CONFIG", str(root / "mgit.ini"))
    local_ssh(monkeypatch, git, "me/tool", "me/pick", "pypa/moved")
    for folder in ("mine/Pickley", "mine/my.site", "src/pypa/pip", "src/pypa/pipx", "src/pip-utils/pipfile", "src/solo/kit"):
        repo = folder.replace("mine/", "me/").removeprefix("src/")
        git.init(folder, include_readme=False).remote("add", "origin", f"local.example.com:{repo}.git")

    git.init("mine/scratch", include_readme=False)  # No origin: still somewhere to go
    git.init("mine/moved", include_readme=False).remote("add", "origin", "local.example.com:pypa/moved.git")

    def goes_to(name: str) -> str:
        cli.run("find-or-clone", name)
        assert cli.succeeded, cli.logged
        return cli.logged.stdout.strip().replace(str(root), "<root>")

    assert goes_to("pickl") == "<root>/mine/Pickley"
    assert goes_to("pip") == "<root>/src/pypa/pip"  # Its exact name, though part of others
    assert goes_to("PIP").lower() == "<root>/src/pypa/pip"  # As typed, where the file system ignores case
    for name in ("pyp", "pypa", str(root / "src/pypa")):  # A folder above checkouts, when no checkout matches
        assert goes_to(name) == "<root>/src/pypa"

    for name in ("solo", "sol", str(root / "src/solo")):  # Or the only checkout in it
        assert goes_to(name) == "<root>/src/solo/kit"

    git.init("src/lone/lonely", include_readme=False).remote("add", "origin", "local.example.com:lone/lonely.git")
    git.init("src/lone/other", include_readme=False)
    assert goes_to("lone") == "<root>/src/lone"  # The exact name of a folder beats part of a checkout's
    assert goes_to("lonel") == "<root>/src/lone/lonely"
    assert goes_to("my.site") == "<root>/mine/my.site"  # A dot, but no `/`: no host
    assert goes_to("scratch") == "<root>/mine/scratch"

    # Misplaced: its repo is what counts, cloned where it should be. The other one is left alone, and ignored from then on.
    assert goes_to("move") == "<root>/src/pypa/moved"
    assert "mine/moved is misplaced, it should be in " in cli.logged.stderr
    assert Path("src/pypa/moved/.git").is_dir()
    for name in ("moved", "move", "pypa/moved"):
        assert goes_to(name) == "<root>/src/pypa/moved"
        assert cli.logged.stderr == "already there  local.example.com:pypa/moved.git\n"

    Path("mine/Pickley/f").touch()
    git.run_git_command("-C", "mine/Pickley", "add", "f")
    git.run_git_command("-C", "mine/Pickley", "commit", "-qm", "f")
    git.run_git_command("-C", "mine/Pickley", "worktree", "add", "-q", str(root / "mine/wt"))
    assert goes_to("wt") == "<root>/mine/wt"  # A worktree isn't misplaced, though its repo goes elsewhere

    cli.run("find-or-clone", "ip")  # Checkouts match: `pip-utils/` isn't considered
    assert cli.failed
    assert not cli.logged.stdout
    listed = "3 checkouts found for 'ip', pick one:\n  <root>/src/pip-utils/pipfile\n  <root>/src/pypa/pip\n  <root>/src/pypa/pipx\n"
    assert listed in cli.logged.stderr.replace(str(root), "<root>")

    git.init("src/pypy/one", include_readme=False)
    cli.run("find-or-clone", "pyp")
    assert cli.failed
    assert "2 folders found for 'pyp', pick one:\n  <root>/src/pypa\n  <root>/src/pypy\n" in cli.logged.stderr.replace(str(root), "<root>")

    cli.run("-vv", "find-or-clone", "i")  # Many: the first ones, and no git call for each
    stderr = cli.logged.stderr.replace(str(root), "<root>")
    assert "6 checkouts found for 'i', pick one:\n" in stderr
    assert stderr.count("\n  <root>/") == 5
    assert "\n+ 1 more\n" in stderr
    assert stderr.count("DEBUG git -C ") == 2

    assert shown(cli, "pickl")["folder"] == "<root>/mine/Pickley"
    assert goes_to("pick") == "<root>/mine/Pickley"  # Any local match will do
    for name in ("pick", "me/pick"):  # `clone` takes it for that very repo
        cli.run("clone", "-n", name)
        assert cli.logged.stdout.replace(str(root), "<root>").startswith("<root>/mine/pick  would be cloned\n")

    for name in ("pip", "pypa"):  # A checkout, and a folder of them: no rule says it's that one
        cli.run("clone", name)
        assert cli.failed
        assert f"No repo found for '{name}', none of these answer:\n  https://local.example.com/me/{name}\n" in cli.logged.stderr

    def git_calls() -> list[str]:
        return [line.split(" ", 4)[-1] for line in cli.logged.stderr.splitlines() if "DEBUG git -C " in line]

    # `src/me/tool` and `lab/me/tool` fit, but a rule is for `me` on one host: the other isn't asked
    assert shown(cli, "me/tool")["folder"] == "<root>/mine/tool  not cloned"
    cli.run("-vv", "info", "me/nope")
    assert cli.failed
    assert git_calls() == ["ls-remote local.example.com:me/nope.git HEAD"]
    assert "none of these answer:\n  https://local.example.com/me/nope\n" in cli.logged.stderr
    cli.run("info", "you/nope")  # No rule for `you`: both are
    listed = "\n  https://lab.example.com/you/nope\n  https://local.example.com/you/nope\n"
    assert f"none of these answer:{listed}" in cli.logged.stderr

    # A dry run asks no remote: the rules say, or can't tell
    cli.run("-vv", "clone", "-n", "me/nope")
    assert cli.succeeded
    assert cli.logged.stdout.startswith(f"{root}/mine/nope  would be cloned\n")
    assert not git_calls()
    cli.run("-vv", "clone", "-n", "you/nope")
    assert cli.failed
    assert f"2 possible repos found for 'you/nope', not checked, pick one:{listed}" in cli.logged.stderr
    assert not git_calls()

    assert goes_to("tool") == "<root>/mine/tool"  # Nothing local by that name: cloned
    assert cli.logged.stderr == "cloned  local.example.com:me/tool.git\n"
    assert Path("mine/tool/.git").is_dir()

    # Cloned there, it settles what `me/tool` is: `lab` isn't asked. One git call, whatever finds the checkout.
    for name in ("me/tool", "tool", "too"):
        cli.run("-vv", "info", name)
        assert cli.succeeded
        assert cli.logged.stdout.startswith(f"{root}/mine/tool\n")
        assert git_calls() == ["remote get-url origin"]


def test_clone_owner_rule(cli, git, monkeypatch):
    """A rule for one owner says what `<owner>/<name>` is, whatever its folder looks like: no other rule is needed for its host"""
    root = Path.cwd()
    Path("mgit.ini").write_text(f"""
[clone]
local.example.com/me/{{name}} = {root}/mine/{{name}}
local.example.com/team/{{name}} = {root}/mine/{{name}}
lab.example.com/{{owner}}/{{name}} = {root}/lab/{{owner}}/{{name}}
flat.example.com/{{owner}}/{{name}} = {root}/flat/{{owner}}-{{name}}

[fetch]
local.example.com = local.example.com:{{path}}.git
lab.example.com = local.example.com:lab/{{path}}.git
flat.example.com = local.example.com:flat/{{path}}.git
""")
    monkeypatch.setenv("MGIT_CONFIG", str(root / "mgit.ini"))
    local_ssh(monkeypatch, git, "me/tool", "lab/me/tool", "flat/you/app")
    assert shown(cli, "me/tool")["folder"] == "<root>/mine/tool  not cloned"  # Though `lab` has a `me/tool` too
    cli.run("clone", "-n", "team/nope")
    assert cli.succeeded
    assert cli.logged.stdout.startswith(f"{root}/mine/nope  would be cloned\n")
    assert shown(cli, "you/app")["folder"] == "<root>/flat/you-app  not cloned"  # Any owner's: the pattern tells too

    git.init("lab/me/tool", include_readme=False).remote("add", "origin", "https://lab.example.com/me/tool.git")
    assert shown(cli, "me/tool")["folder"] == "<root>/mine/tool  not cloned"  # Another repo, there or not
    cli.run("find-or-clone", "me/tool")
    assert cli.logged.stdout == f"{root}/mine/tool\n"
    assert Path("mine/tool/.git").is_dir()
    assert shown(cli, "me/tool")["folder"] == "<root>/mine/tool"
    cli.run("clone", "-n", "team/tool")  # Same folder, another owner
    assert cli.failed
    assert "already there, a checkout of local.example.com/me/tool" in cli.logged.stdout


def test_clone_rules_decide(cli, git, monkeypatch):
    """`<owner>/<name>` is the repo the rules say, whatever is on disk: checkouts there only help when they agree"""
    root = Path.cwd()
    Path("mgit.ini").write_text(f"""
[clone]
local.example.com/me/{{name}} = {root}/mine/{{name}}
local.example.com/{{owner}}/{{name}} = {root}/src/{{owner}}/{{name}}
local.example.com/{{owner}}/ha-{{name}} = {root}/ha/{{owner}}/{{name}}
lab.example.com/{{owner}}/{{name}} = {root}/lab/{{owner}}/{{name}}
deep.example.com/{{a}}/{{b}}/{{name}} = {root}/deep/{{a}}/{{b}}/{{name}}

[fetch]
local.example.com = local.example.com:{{path}}.git
lab.example.com = local.example.com:lab/{{path}}.git
""")
    monkeypatch.setenv("MGIT_CONFIG", str(root / "mgit.ini"))
    local_ssh(monkeypatch, git, "me/tool", "foo/bar", "foo/ha-z", "lab/foo/ha-z", "g/s")

    def checkout(folder: str, repo: str | None):
        git.init(folder, include_readme=False)
        if repo:
            git.run_git_command("-C", folder, "remote", "add", "origin", f"local.example.com:{repo}.git")

    def output(*args: str) -> str:
        cli.run(*args)
        return (cli.logged.stdout + cli.logged.stderr).replace(str(root), "<root>")

    for name in (
        "me/tool",
        "Me/tool",
        "me/tool.git",
        "tool.git",
        "local.example.com/ME/tool",
        "git+https://local.example.com/me/tool.git@v1",
    ):
        assert output("clone", "-n", name).startswith("<root>/mine/tool  would be cloned\n"), name

    checkout("src/foo/bar", "x/y")  # Another repo is in its folder: a problem, not what `foo/bar` means
    assert "<root>/src/foo/bar  already there, a checkout of local.example.com/x/y\n" in output("clone", "foo/bar")
    assert cli.failed

    checkout("deep/g/s/k", None)  # Nor does it mean a folder of checkouts, there's a repo to clone
    assert output("clone", "g/s").startswith("<root>/src/g/s  cloned\n")
    assert output("find-or-clone", "g/s").startswith("<root>/src/g/s\n")

    # On two hosts: both asked, though the most specific rule isn't the one that `foo/ha-z` looks like a folder of
    assert "2 repos found for 'foo/ha-z', pick one:\n" in output("info", "foo/ha-z")

    git.init("deep/x/y/z", include_readme=False).remote("add", "origin", "https://deep.example.com/x/y/z.git")
    assert output("find-or-clone", "y/z").startswith("<root>/deep/x/y/z\n")  # Found by the end of its folder
    assert " possible repos found for 'y/z', not checked, pick one:\n" in output("clone", "-n", "y/z")  # Not what the rules say

    checkout("mine/dup", None)
    checkout("src/a/dup", "a/dup")
    for name in ("dup", "du"):  # With no `origin`, it's still a checkout of that name
        assert "2 checkouts found for 'dup', pick one:\n"[:18] in output("find-or-clone", name)

    checkout("mine/one", "x/z")
    checkout("src/z/one", "x/z")
    for name in ("one", "on"):  # Both of the same repo, misplaced: one place to go
        assert "<root>/src/x/z  not cloned: " in output("find-or-clone", name)


def test_clone_ignores_case(cli, git, monkeypatch):
    """One folder per repo, whatever the case it's given in: spelled as on disk, else as the rule does, else as given"""
    root = Path.cwd()
    Path("mgit.ini").write_text(f"""
[clone]
github.com/me/{{name}} = {root}/mine/{{name}}
github.com/{{owner}}/{{name}} = {root}/src/{{owner}}/{{name}}
github.com/acme/{{team}}-{{name}} = {root}/teams/{{team}}/{{name}}
""")
    monkeypatch.setenv("MGIT_CONFIG", str(root / "mgit.ini"))
    for path, repo in (("mine/tool", "me/tool"), ("src/NixOS/nix", "NixOS/nix"), ("src/gnome/glib", "GNOME/glib")):
        git.init(path, include_readme=False).remote("add", "origin", f"https://github.com/{repo}.git")

    Path("teams/Web").mkdir(parents=True)
    cli.run("upkeep", "audit-clones", "src")
    assert "2 checkouts, 2 ok" in cli.logged

    there = {"nix": "src/NixOS/nix", "tool": "mine/tool", "glib": "src/gnome/glib"}
    repos = {"nix": "NixOS/nix", "tool": "me/tool", "glib": "GNOME/glib"}
    for text in ("NixOS/nix", "nixos/NIX", "https://github.com/nixos/nix", "Nix", "Me/Tool", "https://github.com/ME/tool", "Gnome/GLIB"):
        name = text.rpartition("/")[2].lower()
        details = shown(cli, text)
        assert details["folder"] == f"<root>/{there[name]}"
        assert details["repo"] == f"github.com/{repos[name]}"  # As cloned
        assert "misplaced" not in cli.logged
        cli.run("find-or-clone", text)
        assert cli.logged.stdout == f"{root}/{there[name]}\n"

    for text, folder, repo in (
        ("https://github.com/nixos/Patchelf", "src/NixOS/Patchelf", "nixos/Patchelf"),  # Next to `nix`
        ("https://github.com/Me/New", "mine/New", "me/New"),
        ("https://github.com/TryGhost/Ghost", "src/TryGhost/Ghost", "TryGhost/Ghost"),
        ("https://github.com/Acme/web-Kit", "teams/Web/Kit", "acme/web-Kit"),
    ):
        details = shown(cli, text)
        assert details["folder"] == f"<root>/{folder}  not cloned"
        assert details["repo"] == f"github.com/{repo}"

    if Path("SRC").exists():  # macOS: a path opens whatever its case
        cli.run("info", "./SRC/nixos/Nix")
        assert cli.succeeded
        assert "misplaced" not in cli.logged
        return

    git.init("src/nixos/nix", include_readme=False).remote("add", "origin", "https://github.com/NixOS/nix.git")
    for text in ("nix", "nixos/nix", "NixOS/nix", "https://github.com/nixos/Nix"):
        cli.run("find-or-clone", text)
        assert cli.failed
        assert "pick one:\n" in cli.logged.stderr
        assert f"{root}/src/NixOS/nix\n" in cli.logged.stderr
        assert f"{root}/src/nixos/nix\n" in cli.logged.stderr

    cli.run("info", "./src/nixos/nix")  # A path says which: the copy that isn't spelled as its origin
    assert f"checkout  {root}/src/nixos/nix  misplaced" in cli.logged.stdout


def test_clone_only_when_sure(cli, git, monkeypatch):
    """A name is a repo only if every host that could have it answered, and it's worth asking them for"""
    root = Path.cwd()
    Path("mgit.ini").write_text(f"""
[clone]
local.example.com/me/{{name}} = {root}/mine/{{name}}
local.example.com/me/dotfiles = {root}/dots
local.example.com/{{owner}}/{{name}} = {root}/src/{{owner}}/{{name}}
down.example.com/{{owner}}/{{name}} = {root}/down/{{owner}}/{{name}}

[fetch]
local.example.com = local.example.com:{{path}}.git
down.example.com = down.example.com:{{path}}.git
""")
    monkeypatch.setenv("MGIT_CONFIG", str(root / "mgit.ini"))
    local_ssh(monkeypatch, git, "me/tool", "me/dotfiles", "foo/bar")
    cli.run("clone", "foo/bar")
    assert cli.failed
    assert "Couldn't reach down.example.com, to look for 'foo/bar': connect to host down.example.com port 22" in cli.logged.stderr
    assert "There's https://local.example.com/foo/bar, give that URL if it's the one\n" in cli.logged.stderr
    assert not Path("src").exists()

    cli.run("find-or-clone", "me/tool")  # No need for it: the rule for `me` tells which host
    assert cli.logged.stdout == f"{root}/mine/tool\n"
    for word in ("tool", "too", "o"):  # A local match: no remote asked, for any command
        for args in (("info",), ("find-or-clone",)):
            cli.run("-vv", *args, word)
            assert cli.succeeded
            assert f"{root}/mine/tool" in cli.logged.stdout
            assert "ls-remote" not in cli.logged.stderr

    cli.run("-vv", "clone", "tool")  # Cloned where the rule puts it: nothing to ask either
    assert cli.logged.stdout.startswith(f"{root}/mine/tool  already cloned\n")
    assert "ls-remote" not in cli.logged.stderr
    cli.run("clone", "too")
    assert "No repo found for 'too'" in cli.logged.stderr

    assert shown(cli, "dotfiles")["folder"] == "<root>/dots  not cloned"  # The one repo of a rule, by its name
    cli.run("clone", "me/dotfiles")
    git.init("src/foo/dotfiles-old", include_readme=False)
    cli.run("-vv", "find-or-clone", "DotFiles")  # Local too, though its folder has another name
    assert cli.logged.stdout == f"{root}/dots\n"
    assert "ls-remote" not in cli.logged.stderr
    cli.run("-vv", "clone", "uv")  # Short, but worth asking for
    assert cli.failed
    assert "No repo found for 'uv'" in cli.logged.stderr
    assert "ls-remote" in cli.logged.stderr
    for word in ("v", "x" * 30):
        cli.run("-vv", "clone", word)
        assert cli.failed
        assert "Not asking hosts for '" in cli.logged.stderr
        assert "ls-remote" not in cli.logged.stderr
        assert len(cli.logged.stderr) < 250

    # With two rules for a name alone: a checkout settles which it is, else both hosts must answer
    config = Path("mgit.ini")
    config.write_text(config.read_text().replace("[clone]\n", f"[clone]\ndown.example.com/me/{{name}} = {root}/other/{{name}}\n"))
    cli.run("clone", "tool")
    assert cli.logged.stdout.startswith(f"{root}/mine/tool  already cloned\n")
    cli.run("clone", "uv")
    assert "Couldn't reach down.example.com, to look for 'uv'" in cli.logged.stderr
    git.init("other/tool", include_readme=False).remote("add", "origin", "down.example.com:me/tool.git")
    for command in ("clone tool", "report health tool"):
        cli.run(command)
        assert cli.failed
        assert f"2 checkouts found for 'tool', pick one:\n  {root}/mine/tool\n  {root}/other/tool\n" in cli.logged.stderr


@pytest.mark.usefixtures("config")
def test_huge_paste(cli):
    """Too long to be a folder or a repo: an error like any other, that doesn't repeat it all"""
    huge = "y" * 5000
    for args, problem in (
        (("status", huge), "Folder yyy"),
        (("upkeep", "audit-clones", f"/{huge}"), "Folder /yyy"),
        (("info", f"./{huge}"), "too long, 4,096"),
        (("info", f"./{huge[:300]}"), " does not exist"),  # Only too long for a folder's name
        (("info", f"psf/{huge}"), "Not a repo: 'psf/yyy"),
        (("clone", f"https://github.com/psf/{huge}"), "too long, 4,096"),
        (("clone", f"https://github.com/psf/{huge[:300]}"), " matches github.com/psf/yyy"),
        (("find-or-clone", *["word"] * 1000), "unrecognized arguments: word word"),  # Not quoted
    ):
        cli.run(*args)
        assert cli.failed
        assert not cli.logged.stdout
        assert problem in cli.logged.stderr
        assert "…" in cli.logged.stderr
        assert len(cli.logged.stderr) < 600

    assert shown(cli, f"https://github.com/psf/requests/issues?q={huge}")["repo"] == "github.com/psf/requests"  # Only the repo counts


@pytest.mark.usefixtures("config")
def test_clone_get(cli, git, monkeypatch):
    local_ssh(monkeypatch, git, "acme/tool")
    cli.run("clone", "-n", "local.example.com/acme/tool")  # Shows what a clone would run
    assert cli.succeeded
    stdout = cli.logged.stdout.replace(str(Path.cwd()), "<root>")
    assert stdout.startswith("<root>/local/tool  would be cloned\nlocal.example.com:acme/tool.git\n")  # Laid out as `info`
    assert "\n  $ git clone --quiet -- local.example.com:acme/tool.git <root>/local/tool\n" in stdout
    assert "$ git remote set-url --push origin local.example.com:push/acme/tool.git  unless git already pushes there" in stdout
    assert not Path("local").exists()

    def ctrl_c(*_args, **_kwargs):
        raise KeyboardInterrupt

    with monkeypatch.context() as patched:  # Ctrl-C during the clone: no traceback, the folders created for it are gone
        patched.setattr(Git, "run", ctrl_c)
        cli.run("clone", "local.example.com/acme/tool")
        assert cli.exit_code == 130
        assert cli.logged.stderr == "Interrupted\n"
        assert not Path("local").exists()

    cli.run("clone", "local.example.com:acme/nope.git")
    assert cli.failed
    assert "local/nope  not cloned: 'acme/nope.git' does not appear to be a git repository" in cli.logged.stdout
    assert not Path("local").exists()  # The parent folders created for the clone are gone with it

    cli.run("clone", "https://local.example.com/acme/tool/blob/main/x.py")
    assert cli.succeeded
    assert "local/tool  cloned" in cli.logged.stdout
    origin = Git(Path("local/tool"))
    assert origin.output("remote", "get-url", "origin") == "local.example.com:acme/tool.git"
    assert origin.output("remote", "get-url", "--push", "origin") == "local.example.com:push/acme/tool.git"  # As declared
    cli.run("upkeep", "audit-clones", "local")
    assert cli.succeeded  # In its place, through its canonical URLs

    cli.run("clone", "local.example.com/acme/tool")
    assert cli.succeeded
    assert "local/tool  already cloned" in cli.logged.stdout

    # For a shell function to `cd` into: the absolute folder alone on stdout, errors on stderr only
    root = Path.cwd()
    for name in ("local.example.com/acme/tool", "tool"):
        cli.run("find-or-clone", name)
        assert cli.succeeded
        assert cli.logged.stdout == f"{root}/local/tool\n"

    Path("local/nope").mkdir()
    for link, problem in (
        ("local.example.com/acme/nope", "already there, and not a git checkout"),
        ("local.example.com/acme/x", "not cloned: "),
    ):
        cli.run("find-or-clone", link)
        assert cli.failed
        assert not cli.logged.stdout
        assert problem in cli.logged.stderr


def test_clone_pull(cli, git, monkeypatch, config):
    """`--pull`: as `mgit pull`, for a repo that's already there"""
    local_ssh(monkeypatch, git, "acme/tool")
    git.run_git_command("-C", "remotes/acme/tool.git", "symbolic-ref", "HEAD", "refs/heads/main")
    seed = git.init("seed")
    seed.remote("add", "origin", str(config.parent / "remotes/acme/tool.git"))
    seed.push("-u", "origin", "main")
    repo = git("local/tool")

    def clone(*args: str) -> tuple[str, str]:
        """What it says of the folder, and its last line"""
        cli.run("-vv", "clone", *args, "local.example.com/acme/tool")
        lines = cli.logged.stdout.splitlines()
        assert lines[0].startswith(f"{config.parent}/local/tool  ")
        return lines[0].rpartition("  ")[2], lines[-1]

    assert clone("--pull")[0] == "cloned"
    assert " pull --ff-only" not in cli.logged.stderr  # Nothing to update
    seed.commit_file("next.txt", "next", "Next")
    seed.push()
    assert clone()[0] == "already cloned"
    assert clone("-n", "--pull") == ("already cloned", "  $ git pull --ff-only  unless something local is in the way")
    assert not (repo.cwd / "next.txt").exists()
    assert clone("--pull") == ("already cloned", "main  pulled ↓1")
    assert cli.succeeded
    assert (repo.cwd / "next.txt").exists()

    repo.write_file("scratch.txt", "pending")
    assert clone("--pull") == ("already cloned", " ? scratch.txt")
    assert cli.succeeded
    repo.add("scratch.txt")
    assert clone("--pull") == ("already cloned", "can't pull: pending changes")
    assert cli.failed
    cli.run("clone", "--pull", "./local/tool")
    assert cli.failed
    assert "mgit pull" in cli.logged.stderr


def run_list(cli, monkeypatch, *args: str, links: list[str]):
    """`mgit clone <args> -`, `links` piped in"""
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO("\n".join(links).encode())))
    cli.run("clone", *args, "-")


def test_clone_list(cli, git, monkeypatch, auth_url):
    root = Path.cwd()
    Path("mgit.ini").write_text(f"""
[clone]
local.example.com/{{owner}}/{{name}} = {root}/src/{{owner}}/{{name}}
auth.example.com/{{owner}}/{{name}} = {root}/src/{{owner}}/{{name}}

[forges]
local.example.com = github

[fetch]
local.example.com = local.example.com:{{path}}.git
auth.example.com = {auth_url.removesuffix("/repo.git")}/{{path}}.git
""")
    monkeypatch.setenv("MGIT_CONFIG", str(root / "mgit.ini"))
    local_ssh(monkeypatch, git, "me/tool", "me/kit", "Pal/app", "pal/lib")
    git.init("src/me/kit", include_readme=False).remote("add", "origin", "local.example.com:me/kit.git")
    links = [
        "# Tools",
        "https://local.example.com/pal/nope",
        "  https://local.example.com/me/tool/blob/main/x.py#L3  ",
        "",
        "local.example.com:me/tool.git",  # The same repo
        "local.example.com/Pal/app",  # In the folder of `pal/nope`, whatever the case
        "local.example.com/pal/lib",
        "https://auth.example.com/you/secret",
        "local.example.com/me/kit",
    ]
    run_list(cli, monkeypatch, "-n", links=links)
    assert cli.succeeded
    assert "/src/me/tool     would be cloned\n" in cli.logged.stdout
    assert cli.logged.stdout.endswith("\n6 repos: 5 would be cloned, 1 already cloned\n")
    assert not Path("src/pal").exists()

    run_list(cli, monkeypatch, links=links)
    assert cli.failed
    lines = cli.logged.stdout.replace(str(root), "<root>").splitlines()
    assert lines[:6] == [  # A failure stops none of the others, those in the same new folder included
        "<root>/src/me/kit      already cloned",
        "<root>/src/me/tool     cloned",
        "<root>/src/pal/app     cloned",
        "<root>/src/pal/lib     cloned",
        "<root>/src/pal/nope    not cloned: 'pal/nope.git' does not appear to be a git repository",
        "<root>/src/you/secret  not cloned: needs credentials: private, or not there",
    ]
    assert "fatal: 'pal/nope.git' does not appear to be a git repository" in lines  # git's own words
    assert any("terminal prompts disabled" in line for line in lines)
    assert lines[-1] == "6 repos: 3 cloned, 1 already cloned, 2 failed"
    assert [path.name for path in Path("src").iterdir() if path.name in ("pal", "Pal", "you")] == ["pal"]  # `you` is gone, empty


def test_command_down(cli, git, monkeypatch, config):
    """A command that stops working partway (offline, say) isn't run for each of the other repos, and is the one problem told"""
    script = config.parent / "group.sh"
    links = [f"https://git.example.com/acme/{name}" for name in ("web-kit", *(f"x{i}" for i in range(40)))]
    for code, said, most in (  # Times it's run at most: those already running when mgit gives up count too
        (2, "offline", 9),  # Its way to say not to ask again
        (3, "failed 8 times in a row, last: offline", 30),
    ):
        down = f"*/web-*) echo web;; */x*) echo offline >&2; exit {code};;"
        script.write_text(GROUP_SCRIPT.replace("*/web-*) echo web;;", down))
        run_list(cli, monkeypatch, links=links)
        assert cli.failed
        assert not cli.logged.stdout
        assert cli.logged.stderr.splitlines() == [
            f"WARNING [commands] group: {said}: not running it anymore",
            "lines 2, 3, 4, 5, 6 + 35 more: [commands] group failed: offline",
            "1 problem, nothing cloned",
        ]
        asked = Path("asked.txt")
        assert len(asked.read_text().splitlines()) <= most
        asked.unlink()

    for path in ("web/kit", "misc/x1", "misc/x2"):  # Upkeep does what it can for the others
        name = path.replace("misc/", "").replace("/", "-")
        git.init(f"projects/{path}", include_readme=False).remote("add", "origin", f"git@github.example.com:acme/{name}")

    cli.run("upkeep", "fix-origin", "-n", "projects")
    assert cli.failed
    assert cli.logged.stdout.splitlines()[-2:] == [
        "1 to fix; left as is: 2 not placeable (see `mgit upkeep audit-clones --list`)",
        "    2 as [commands] group failed: offline",
    ]


def test_clone_list_interrupted(cli, git, monkeypatch, config):
    """Ctrl-C: what got cloned is still listed, and no folder is left behind"""
    local_ssh(monkeypatch, git, "acme/tool")
    clone = CloneTarget.clone

    def interrupted(target):
        if target.repo.path == "acme/tool":
            return clone(target)

        raise KeyboardInterrupt

    monkeypatch.setattr(CloneTarget, "clone", interrupted)
    run_list(cli, monkeypatch, "--workers", "1", links=["local.example.com/acme/tool", "github.com/a/b", "github.com/a/c"])
    assert cli.exit_code == 130
    assert cli.logged.stdout == f"{config.parent}/local/tool  cloned\n3 repos: 1 cloned, 2 not cloned\n"
    assert not Path("src").exists()


def test_clone_list_refused(cli, git, monkeypatch, config):
    """Anything unclear stops it all before the first clone, every problem told"""
    root = Path.cwd()
    text = config.read_text().replace(
        "[clone]\n",
        f"""[clone]
ws.example.com/me/{{name}} = {root}/ws/{{name}}
ws.example.com/pal/{{name}} = {root}/ws/{{name}}
ws.example.com/ha/{{name}} = {root}/ws/ha/{{name}}
tie.example.com/{{name}}/x = {root}/tie/{{name}}
tie.example.com/x/{{owner}} = {root}/tie/{{owner}}
""",
    )
    config.write_text(text)
    Path("github/taken").mkdir(parents=True)
    Path("src").mkdir()
    Path("src/file").touch()
    git.init("ws/top", include_readme=False)
    run_list(
        cli,
        monkeypatch,
        links=[
            "https://github.com/psf/requests",  # Fine
            "runez",
            "zsimic/runez",
            "https://github.com/psf/black  python formatter",
            "https://nope.example.com/a/b",
            "https://nope.example.com/a/b",
            "https://tie.example.com/x/x",
            "https://github.example.com/acme/two",
            "https://github.com/zsimic/taken",
            "https://github.com/file/x",
            "https://ws.example.com/me/app",
            "https://ws.example.com/pal/App",
            "https://ws.example.com/ha/core",
            "https://ws.example.com/me/HA",
        ],
    )
    assert cli.failed
    assert not cli.logged.stdout
    lines = cli.logged.stderr.replace(str(root), "<root>").splitlines()
    assert lines == [
        "line 2: A list takes only links, not a name: 'runez'",
        "line 3: A list takes only links, not a short name: 'zsimic/runez'",
        "line 4: One link per line, not 'https://github.com/psf/black python formatter'",
        "lines 5, 6: No rule in <root>/mgit.ini matches nope.example.com/a/b",
        "line 7: tie.example.com/x/x matches 'tie.example.com/{name}/x' and 'tie.example.com/x/{owner}' equally",
        "line 8: git.example.com/acme/two: no known group (its command failed: it gave 'web web-ui', not a plain folder name)",
        "line 9: github.com/zsimic/taken: <root>/github/taken  already there, and not a git checkout",
        "line 10: github.com/file/x: <root>/src/file/x  can't be created, <root>/src/file is a file",
        "lines 11, 12: ws.example.com/me/app and ws.example.com/pal/App would both go to <root>/ws/app",
        "lines 13, 14: ws.example.com/ha/core would go to <root>/ws/ha/core, inside ws.example.com/me/HA's <root>/ws/HA",
        "10 problems, nothing cloned",
    ]
    assert not Path("src/psf").exists()

    # One link at a time: a checkout inside another is refused too
    git.init("ws/ha", include_readme=False).remote("add", "origin", "https://ws.example.com/me/ha.git")
    cli.run("clone", "https://ws.example.com/ha/core")
    assert cli.failed
    assert "/ws/ha/core  would be inside " in cli.logged.stdout

    Path("locked").mkdir(mode=0o555)
    config.write_text(config.read_text().replace(f"{root}/tie/{{owner}}", f"{root}/locked/{{owner}}/x"))
    run_list(cli, monkeypatch, links=["https://tie.example.com/x/y"])
    assert cli.failed
    assert cli.logged.stdout.count(": Can't create ") == 1

    run_list(cli, monkeypatch, links=["# Nothing", ""])
    assert cli.failed
    assert "No links on stdin" in cli.logged.stderr

    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    for args, problem in (
        (("-",), "reads links from stdin, one per line: pipe them in"),  # No prompt
        (("--workers=2", "github.com/psf/black"), "--workers goes with `-`"),
        (("--pull", "-"), "--pull is for one repo"),
        (("--workers=0", "-"), "'0' isn't a count, 1 or more"),
        (("https://github.com/psf/black", "black"), "unrecognized arguments: black"),  # A git habit
    ):
        cli.run("clone", *args)
        assert cli.failed
        assert problem in cli.logged.stderr


@pytest.mark.usefixtures("config")
def test_fix_origin(cli, git, monkeypatch):
    local_ssh(monkeypatch, git, "acme/tool", "acme/kit")
    tool = git.init("local/tool", include_readme=False)
    tool.remote("add", "origin", "https://local.example.com/acme/tool.git")
    git.init("local/gone", include_readme=False).remote("add", "origin", "https://local.example.com/acme/gone")
    kit = git.init("local/kit")  # Renamed from `oldie/kit`: still served under its old name too
    kit.remote("add", "origin", "local.example.com:oldie/kit.git")
    git.run_git_command("-C", "local/kit", "push", "-q", str(Path("remotes/acme/kit.git").absolute()), "HEAD:main")
    Path("remotes/oldie").mkdir()
    Path("remotes/oldie/kit.git").symlink_to(Path("remotes/acme/kit.git").absolute())
    Path("remotes/oldie/other.git").symlink_to(Path("remotes/acme/kit.git").absolute())  # Renamed to some other name
    git.init("local/other", include_readme=False).remote("add", "origin", "local.example.com:oldie/other.git")
    git.init("local/lost", include_readme=False).remote("add", "origin", "local.example.com:oldie/lost.git")
    cli.run("upkeep", "audit-clones", "--list", "local")
    assert "lost   origin matches no rule local.example.com/oldie/lost (doesn't answer), no local work found" in cli.logged
    assert "other  origin matches no rule local.example.com/oldie/other (still answers, under a name its folder doesn't give)" in cli.logged
    assert "tool   origin not canonical https://local.example.com/acme/tool.git push https://local.example.com/acme/tool.git" in cli.logged
    assert "kit    origin not canonical (renamed local.example.com/acme/kit) local.example.com:oldie/kit.git" in cli.logged
    cli.run("info", "./local/lost")
    assert cli.failed
    assert "local.example.com:oldie/lost.git  doesn't answer\n" in cli.logged.stdout

    cli.run("upkeep", "fix-origin", "--dry-run", "local")
    assert cli.succeeded
    assert "set-url --push origin local.example.com:push/acme/tool.git  was https://local.example.com/acme/tool.git" in cli.logged
    assert "3 to fix" in cli.logged
    assert tool.remote("get-url", "origin") == "https://local.example.com/acme/tool.git"  # Nothing changed

    cli.run("upkeep", "fix-origin", "local")
    assert cli.failed
    assert "gone  not fixed: local.example.com:acme/gone.git doesn't answer" in cli.logged
    assert "2 fixed, 1 not fixed" in cli.logged
    assert tool.remote("get-url", "origin") == "local.example.com:acme/tool.git"
    assert tool.remote("get-url", "--push", "origin") == "local.example.com:push/acme/tool.git"
    assert kit.remote("get-url", "origin") == "local.example.com:acme/kit.git"
    assert git.run_git_command("-C", "local/gone", "remote", "get-url", "origin") == "https://local.example.com/acme/gone"

    cli.run("upkeep", "fix-origin", "local/tool")
    assert cli.succeeded
    assert "nothing to fix" in cli.logged

    tool.remote("set-url", "origin", "https://local.example.com/acme/tool.git")
    monkeypatch.chdir("local/tool/.git")  # The checkout we're in by default, not those next to it
    cli.run("upkeep", "fix-origin")
    assert cli.succeeded
    assert "1 fixed" in cli.logged
    assert "gone" not in cli.logged


def test_fix_inherited_push_url(cli, git, monkeypatch, config):
    local_ssh(monkeypatch, git, "acme/tool")
    config.write_text(config.read_text().replace("local.example.com:push/", "git@local.example.com:"))
    tool = git.init("local/tool")
    push = "git@local.example.com:acme/tool.git"
    tool.remote("add", "origin", push)
    cli.run("upkeep fix-origin local")
    assert cli.succeeded
    assert tool.remote("get-url", "origin") == "local.example.com:acme/tool.git"
    assert tool.remote("get-url", "--push", "origin") == push


@pytest.mark.usefixtures("config")
def test_origin_past_a_rule(cli, git, monkeypatch):
    """A rule matching only the start of an `origin` (a GitLab subgroup's repo) says nothing of it, even when that start is a repo"""
    local_ssh(monkeypatch, git, "acme/kit", "acme/kit/nested")
    nested = git.init("local/nested", include_readme=False)
    nested.remote("add", "origin", "local.example.com:acme/kit/nested.git")
    cli.run("upkeep", "audit-clones", "--list", "local")
    assert cli.failed
    assert "nested  origin matches no rule local.example.com/acme/kit/nested" in cli.logged

    cli.run("upkeep", "fix-origin", "--dry-run", "local")
    assert "nothing to fix" in cli.logged
    cli.run("upkeep", "fix-origin", "local")
    assert "nothing to fix" in cli.logged
    assert nested.remote("get-url", "origin") == "local.example.com:acme/kit/nested.git"

    cli.run("clone", "./local/nested")
    assert cli.failed
    assert "clone takes a link or repo name" in cli.logged.stderr
    assert not Path("local/kit").exists()

    assert shown(cli, "https://local.example.com/acme/kit/pull/12")["repo"] == "local.example.com/acme/kit"  # A link can go on
