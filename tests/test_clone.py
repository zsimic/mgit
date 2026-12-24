from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from rich.console import Console

from mgit import render
from mgit.clone import Cloner
from mgit.config import MgitConfig
from mgit.git import Git, short_path

CONFIG = """
[hosts."git.example.com"]
aliases = ["github.example.com", "search.example.com/r/github.example.com"]

[hosts."local.example.com"]  # Reached over a fake ssh, see `local_ssh()`
canonical.fetch = "local.example.com:{path}.git"
canonical.push = "local.example.com:push/{path}.git"

[clone]
"{root}/local/{name}" = "local.example.com/acme/{name}"
"{root}/github/{name}" = ["github.com/zsimic/{name}", "github.com/codrsquad/{name}"]
"{root}/src/{owner}/{name}" = "github.com/{owner}/{name}"
"{root}/gitlab/{owner}/{name}" = "gitlab.com/{owner}/{name}"
"{root}/projects/{group}/{name}" = ["git.example.com/acme/{group}-{name}", "git.example.com/acme/{name}"]

[placeholders.group]
folders = true
command = "'{root}/group.sh' {path}"
cached = true
"""
GROUP_SCRIPT = """#!/bin/sh
case "$1" in
  acme/zz-*) echo zz;; acme/web-old) echo legacy;; acme/tool) echo misc;;
  acme/xx-*) echo "no topics for $1" >&2;; acme/gone-*) echo "repo $1 not found" >&2; exit 1;;
  acme/algo) printf 'zz\nweb-ui\nweb\n';; acme/solo) printf 'qq\nweb-ui\n';; acme/odd) printf 'has space\n..\nzz\n';;
esac
"""


@pytest.fixture
def config(cli, monkeypatch):  # noqa: ARG001, `cli` runs the test in a temp folder
    """Config file in the test's temp folder, its rules placing repos under it, with known groups `web` and `web-ui`
    Its group command knows `zz`, `misc` and `legacy`, its answers cached in the temp folder.
    """
    root = Path.cwd()
    monkeypatch.setenv("XDG_CACHE_HOME", str(root / "cache"))
    path = root / "mgit.toml"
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
    ],
    "gitlab.com/group/repo": [
        "https://gitlab.com/group/repo/-/blob/main/x.py",
        "https://gitlab.com/group/repo/-/merge_requests/3",
        "git@gitlab.com:group/repo.git",
        "https://sourcegraph.com/gitlab.com/group/repo/-/blob/x.py",
    ],
    "git.example.com/acme/web-ui-kit": [
        "https://github.example.com/acme/web-ui-kit/pull/3",  # The web UI host, an alias
        "https://search.example.com/r/github.example.com/acme/web-ui-kit/-/blob/x.py?L4",
        "https://search.example.com/r/github.example.com/acme/web-ui-kit@main/-/blob/x.py",
    ],
}


def test_link_forms(cli, config):
    seen = {link: shown(cli, link)["repo"] for links in LINKS.values() for link in links}
    assert seen == {link: repo for repo, links in LINKS.items() for link in links}

    # A built-in alias claimed by the config for another host: the config wins
    config.write_text('[hosts."a.com"]\naliases = ["sourcegraph.com/github.com"]\n[clone]\n"~/a/{x}" = "a.com/b/{x}"\n')
    assert shown(cli, "https://sourcegraph.com/github.com/b/c/-/blob/x.py")["repo"] == "a.com/b/c"
    cli.run("info", "https://sourcegraph.com/r/github.com/b/c")  # The other built-in one stays: per prefix
    assert "No rule in " in cli.logged.stderr
    assert " matches github.com/b/c" in cli.logged.stderr


@pytest.mark.usefixtures("config")
def test_info(cli, monkeypatch):
    assert shown(cli, "https://github.com/psf/requests/blob/main/src/api.py#L14") == {
        "repo": "github.com/psf/requests",
        "url": "https://github.com/psf/requests.git",
        "rule": "github.com/{owner}/{name} -> <root>/src/{owner}/{name}",
        "folder": "<root>/src/psf/requests  not cloned",
    }

    assert shown(cli, "https://github.com/zsimic/mgit/pull/3")["folder"] == "<root>/github/mgit  not cloned"

    # Aliases are rewritten to their host; the longest known group wins
    info = shown(cli, "https://search.example.com/r/github.example.com/acme/web-ui-kit/-/blob/x.py?L4")
    assert info["repo"] == "git.example.com/acme/web-ui-kit"
    assert info["url"] == "https://git.example.com/acme/web-ui-kit.git"
    assert info["folder"] == "<root>/projects/web-ui/kit  not cloned"
    assert info["group"] == "web-ui  from folder: <root>/projects/web-ui"
    assert shown(cli, "github.example.com/acme/web-kit")["folder"] == "<root>/projects/web/kit  not cloned"
    assert shown(cli, "github.com/codrsquad/pickley")["folder"] == "<root>/github/pickley  not cloned"

    # The group command is the authority: it tells groups no folder shows yet, and wins over folders
    info = shown(cli, "github.example.com/acme/zz-tool")
    assert info["folder"] == "<root>/projects/zz/tool  not cloned"
    assert info["group"] == "zz  from command: '<root>/group.sh' {path}"
    assert shown(cli, "github.example.com/acme/zz-tool")["group"] == "zz  from command: '<root>/group.sh' {path} (cached)"
    cache = json.loads(Path("cache/mgit/placeholders/group.json").read_text())
    assert cache["values"] == {"git.example.com/acme/zz-tool": ["zz"]}

    # Its answer isn't a prefix of the name, or the name has no `-`: the rule looking the group up takes over
    assert shown(cli, "github.example.com/acme/web-old")["folder"] == "<root>/projects/legacy/web-old  not cloned"
    assert shown(cli, "https://github.example.com/acme/tool")["folder"] == "<root>/projects/misc/tool  not cloned"

    # Several possible groups (sorted): the one already a folder, else the first, said to be an arbitrary pick
    assert shown(cli, "github.example.com/acme/solo")["group"].startswith("web-ui  from command: ")
    assert shown(cli, "github.example.com/acme/algo")["group"].endswith(" {path}, picked arbitrarily among web, web-ui")
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")  # The clone fails at once: no network
    cli.run("clone", "github.example.com/acme/algo")
    assert "WARNING git.example.com/acme/algo: group web from command, picked arbitrarily among web, web-ui" in cli.logged.stderr
    assert "projects/web/algo  not cloned: transport 'https' not allowed" in cli.logged.stdout
    Path("projects/web-ui/algo").mkdir()  # Already there (a folder, not yet a checkout here): that one, every time
    assert "projects/web-ui/algo  already there, and not a git checkout" in shown_raw(cli, "github.example.com/acme/algo")

    # Values that aren't plain folder names are dropped, with a warning
    assert shown(cli, "github.example.com/acme/odd")["group"].startswith("zz  from command: ")
    assert "command gave 'has space' for git.example.com/acme/odd: not a plain folder name, dropped" in cli.logged.stderr
    assert "command gave '..' for" in cli.logged.stderr


def test_config_include(cli, monkeypatch):
    root = Path.cwd()
    monkeypatch.setenv("MGIT_CONFIG", str(root / "mgit.toml"))
    main = Path("mgit.toml")
    ext = f'"{root}/src/{{owner}}/{{name}}" = "github.com/{{owner}}/{{name}}"'
    # The same rule in two files is fine, a placeholder declared in one file serves the rules of all
    host = '[hosts."git.example.com"]\naliases = ["github.example.com"]\n'
    work = Path("work.toml")
    work.write_text(f'{host}[clone]\n{ext}\n"{root}/work/{{x}}/{{name}}" = "git.example.com/acme/{{x}}-{{name}}"\n')
    main.write_text(f'include = ["work.toml", "home.toml"]\n[placeholders.x]\nfolders = true\n[clone]\n{ext}\n')
    Path("work/web").mkdir(parents=True)
    info = shown(cli, "github.example.com/acme/web-api")
    assert info["folder"] == "<root>/work/web/api  not cloned"
    assert info["config"] == "<root>/mgit.toml, work.toml, home.toml (not there)"
    assert shown(cli, "github.com/psf/requests")["folder"] == "<root>/src/psf/requests  not cloned"

    # `mgit config`: each file under its path, as written
    cli.run("config")
    assert cli.succeeded
    lines = cli.logged.stdout.replace(str(root), "<root>").splitlines()
    assert lines[:3] == ["<root>/mgit.toml  from $MGIT_CONFIG", '  include = ["work.toml", "home.toml"]', "  [placeholders.x]"]
    assert "<root>/work.toml" in lines
    assert '  aliases = ["github.example.com"]' in lines
    assert lines[-1] == "<root>/home.toml  not there"

    for main_text, work_text, problem in (
        ("include = 1", "", "mgit.toml: include: a file, or a list of files"),
        ('include = "work.toml"', 'include = ["x.toml"]', "work.toml: include: only in the main config file"),
        ('include = "work.toml"', "[clone", "work.toml: Expected ']'"),
        (f'include = "work.toml"\n{host}', host.replace('github.example.com"', 'x.com"'), '[hosts."git.example.com"] also in '),
        (f'include = "work.toml"\n[clone]\n{ext}', "[clone]\n" + ext.replace(f"{root}/src", "~/x"), "appears twice, also in "),
    ):
        main.write_text(main_text)
        work.write_text(work_text)
        cli.run("info", "github.com/psf/requests")
        assert cli.failed
        assert problem in cli.logged.stderr

    cli.run("config")  # The files are shown, then what's wrong in them
    assert cli.failed
    assert "  [clone]" in cli.logged.stdout
    assert "appears twice, also in " in cli.logged.stderr


@pytest.mark.usefixtures("config")
def test_info_folder_state(cli, git):
    repo = git.init("src/psf/requests")
    repo.remote("add", "origin", "git@github.com:PSF/requests.git")  # Same repo: another form of URL, case aside
    assert shown(cli, "https://github.com/psf/requests")["folder"] == "<root>/src/psf/requests"  # Cloned: nothing more
    cli.run("clone", "https://github.com/psf/requests/issues/1")
    assert cli.succeeded
    assert "src/psf/requests  already cloned\nhttps://github.com/PSF/requests.git\n" in cli.logged.stdout

    repo.remote("set-url", "origin", "https://github.com/someone/requests.git")
    cli.run("info", "https://github.com/psf/requests")
    assert cli.failed
    assert "already there, a checkout of github.com/someone/requests" in cli.logged

    Path("src/pallets/flask").mkdir(parents=True)
    cli.run("info", "https://github.com/pallets/flask")
    assert cli.failed
    assert "not a git checkout" in cli.logged


def test_info_errors(cli, config, monkeypatch):
    cli.run("info", "https://localhost/psf/requests")
    assert cli.failed
    assert "Can't resolve a repo URL from 'https://localhost/psf/requests'" in cli.logged

    cli.run("info")
    assert cli.failed
    assert "Not in a checkout: give a link, a short name, or a checkout's folder" in cli.logged

    cli.run("info", "a/b/c/d")  # A short name no rule's folder takes: no network involved
    assert cli.failed
    assert "places a checkout at 'a/b/c/d'" in cli.logged

    cli.run("info", "https://bitbucket.org/group/repo")
    assert cli.failed
    assert "matches bitbucket.org/group/repo" in cli.logged

    cli.run("info", "https://github.example.com/acme/xx-tool")
    assert cli.failed
    assert "acme/xx-tool: no known group (no fitting folder in " in cli.logged
    assert "/projects, its command gave nothing: no topics for acme/xx-tool)" in cli.logged

    cli.run("info", "https://github.example.com/acme/gone-tool")
    assert cli.failed
    assert "its command failed: repo acme/gone-tool not found)" in cli.logged

    config.write_text('[clone]\n"~/a/{y}" = "a.com/{y}"\n[placeholders.x]\nfolders = true\ncached = true\n')
    cli.run("info", "a.com/b")
    assert cli.succeeded
    assert "cached = true does nothing without a `command`" in cli.logged.stderr

    config.write_text('[clone]\n"~/a/{x}/{y}" = "a.com/{y}"\n[placeholders.x]\ncommand = "/no/such/command {path}"\n')
    cli.run("info", "a.com/b")
    assert cli.failed
    assert "not running it anymore" in cli.logged.stderr  # A warning, then the error: no value for the repo
    assert "a.com/b: no known x (its command failed: [Errno 2] No such file or directory" in cli.logged.stderr
    config.write_text(CONFIG.replace("{root}", str(Path.cwd())))

    cli.run("info", "https://github.example.com/someone/tool")
    assert cli.failed
    assert "matches git.example.com/someone/tool" in cli.logged

    # Problems in the config file are reported before any link is looked at
    group = "\n[placeholders.group]\nfolders = true"
    for rules, problem in (
        ('"~/a/{x}" = "a.com/{x}"\n"~/b/{y}" = ["b.com/{y}", "a.com/{y}"]', "matches 'a.com/{x}' and 'a.com/{y}' equally"),
        ('"~/{x}/{y}" = "a.com/{x}-{y}"', "can be split in more than one way"),
        ('"~/{y}" = "a.com/{x}"', "folder uses y, not in the pattern"),
        ('"~/a" = "a.com/{x}"', "folder doesn't use x: different repos would get the same folder"),
        ('"~/a/{x}" = "a.com/{x}"\n"~/b/{x}" = "a.com/{x}"', "'a.com/{x}' appears twice"),
        (f'"~/projects-{{group}}" = "a.com/{{group}}"{group}', "must be a whole folder level"),
        ('"~/a" = 1', "a pattern, or a list of patterns"),
        ("[placeholders.x]\nfolders = false", "needs `folders = true`, a `command`, or both"),
        ('[hosts."a.com"]\ncanonical.fetch = "https://a.com/x"', "canonical: URLs using {path}"),
        ('[hosts."a.com"]\ncanonical.fetch = 1', '[hosts."a.com".canonical] fetch: a string'),
        ("[hosts.x]\naliases = 1", "[hosts.x] aliases: a list of strings"),
        ("[hosts.x]\naliases = ['foo']", "[hosts.x] aliases: 'foo' doesn't start with a host"),
        ("[placeholders.x]\nfolder = true", "[placeholders.x] takes `folders`, `command` and `cached`, nothing else"),
        ("[placeholders.x]\ncached = 1", "[placeholders.x] cached: true or false"),
        ("[placeholders]\nx = 1", "[placeholders.x] must be a table"),
    ):
        config.write_text(f"[clone]\n{rules}\n")
        cli.run("info", "a.com/b-c-d")
        assert cli.failed
        assert problem in cli.logged

    for table in ("clone", "hosts", "placeholders"):
        config.write_text(f'{table} = "a.com"\n')
        cli.run("config")
        assert cli.failed
        assert f"[{table}] must be a table" in cli.logged.stderr

    monkeypatch.setenv("MGIT_CONFIG", "no-such-file.toml")  # A first rule suggested, for the host of the link given
    cli.run("clone", "-n", "https://gitlab.com/group/repo/-/blob/main/x.py")
    assert cli.failed
    starter = 'No config file no-such-file.toml: it says where repos go, for example:\n\n  [clone]\n  "~/src/{owner}/{name}" = "gitlab.com/'
    assert starter in cli.logged.stderr
    cli.run("config")
    assert cli.failed
    assert "No config file no-such-file.toml" in cli.logged.stderr
    cli.run("config", "--path")  # Where it goes, there or not
    assert cli.succeeded
    assert cli.logged.stdout.strip() == str(Path("no-such-file.toml").absolute())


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
        "    1 as [placeholders.group] command failed: repo acme/gone-tool not found",  # The audit goes on
        "  misplaced               2  acme/zz-tool, web/ui-kit",
        "  duplicate               1  web/kit-copy",
        "  unexpected file         1  notes.txt",
        "  folder not a checkout   1  web/stray",
        "  origin not canonical    2  web/kit-copy, web/kit2",
    ]

    cli.run("upkeep", "audit-clones", "--list", "projects")  # What the command said is cached
    stdout = cli.logged.stdout.replace(str(Path.cwd()), "<root>")
    assert "acme/zz-tool    misplaced -> <root>/projects/zz/tool (group zz from command), nothing local" in stdout
    assert "web/ui-kit      misplaced -> <root>/projects/web-ui/kit (group web-ui from folder), local work: 1 uncommitted" in stdout

    lines = [line.rstrip() for line in shown_raw(cli, "projects/web/ui-kit").replace(str(Path.cwd()), "<root>").splitlines()]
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
    cli.run("info", "projects/web/kit2")
    assert cli.failed
    assert "  origin  git@github.example.com:acme/web-kit2  not canonical" in cli.logged.stdout
    cli.run("info", "projects/web/none")
    assert cli.failed
    assert "no folder: the rules can't tell where it goes\n  checkout  " in cli.logged.stdout
    assert "projects/web/none  no origin\n" in cli.logged.stdout  # No URL line: no origin to show
    cli.run("info", "projects/old/plato")
    assert cli.failed
    assert "\nhttps://elsewhere.example.com/plato.git\n" in cli.logged.stdout  # What's known is shown, laid out the same
    assert "projects/old/plato  origin matches no rule, nothing local: safe to remove" in cli.logged.stdout
    assert "web/kit2        origin not canonical git@github.example.com:acme/web-kit2" in stdout
    assert "web/kit-copy    duplicate of web/kit, nothing local: safe to remove, origin not canonical" in stdout

    Path("group.sh").write_text("#!/bin/sh\necho oops >&2; exit 3\n")  # Failing every time (offline, say): not run anymore
    cli.run("upkeep", "audit-clones", "projects")
    assert "[placeholders.group] command failed the first 3 times, last: oops: not running it anymore" in cli.logged.stderr
    assert cli.logged.stderr.count("not running it anymore") == 1
    assert "  misplaced               2  acme/zz-tool, web/ui-kit\n" in cli.logged.stdout  # Cache and folders still used

    oldie = git.init("projects/web/oldie")  # Misplaced (it goes to `web/old`), with work found nowhere else
    oldie.remote("add", "origin", "https://git.example.com/acme/web-old.git")
    Path("projects/web/oldie/README.md").write_text("changed")
    git.run_git_command("-C", "projects/web/oldie", "stash", "-q")
    git.run_git_command("-C", "projects/web/oldie", "worktree", "add", "-q", "../oldie-wt")
    assert "misplaced, local work: 1 stash, 1 unpushed commit, 1 other worktree" in shown_raw(cli, "projects/web/oldie")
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
    cli.run("overview --all")  # Every folder the rules place checkouts in
    assert "<root>/projects  2 checkouts" in cli.logged.stdout.replace(str(Path.cwd()), "<root>")
    assert "github  not there yet" in cli.logged.stdout
    cli.run("overview projects/web/kit")
    assert cli.failed
    assert "is a checkout: `mgit overview` recaps a folder of them" in cli.logged.stderr

    cli.run("status projects/web")  # Directly inside, and along the layout: shown once
    assert cli.logged.stdout.split() == ["kit", "?1", "main"]

    monkeypatch.setenv("MGIT_CONFIG", str(config.parent / "no-such.toml"))  # No config file: only direct checkouts
    cli.run("status projects")
    assert cli.failed
    assert f"No git checkouts in {short_path(Path('projects').absolute())}\n" in cli.logged
    cli.run("overview --all")
    assert cli.failed
    assert "No config file" in cli.logged.stderr
    Path("empty.toml").write_text("")
    monkeypatch.setenv("MGIT_CONFIG", str(root / "empty.toml"))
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
    assert "Expected ']'" in cli.logged.stderr
    assert [line.split()[0] for line in cli.logged.stdout.splitlines()] == ["solo"]


def test_audit_progress(config):
    audit = Cloner(MgitConfig.load(config)).audit(Path("projects"))
    buffer = io.StringIO()
    console = Console(file=buffer, width=300, color_system=None)
    progress = render.AuditProgress(console, audit)

    def view() -> list[str]:
        buffer.seek(0)
        buffer.truncate()
        console.print(progress.view())
        return [line[2:].rstrip() for line in buffer.getvalue().replace(str(Path.cwd()), "<root>").splitlines()]  # No spinner

    assert view() == ["<root>/projects  looking for checkouts"]
    git_dir = Path("projects/web/kit/.git")
    git_dir.mkdir(parents=True)
    audit.scan()
    lines = view()
    assert lines[0].startswith("<root>/projects  ━")  # A progress bar
    assert lines[0].endswith("  1/1 checkouts, 0 ok")
    assert lines[1] == "1 no origin"

    audit._step(Path.cwd() / "projects/web/kit", "reading its origin")  # As a worker thread would, while judging it
    assert view()[2] == "web/kit  reading its origin"

    # Drawn in place on an interactive terminal, then erased: the caller prints the report
    drawn = io.StringIO()
    live = Console(file=drawn, force_terminal=True, force_interactive=True, width=60, color_system=None)
    with render.AuditProgress(live, audit).shown(live=True):
        pass

    assert "web/kit" in drawn.getvalue()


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
    Path("mgit.toml").write_text(f"""
[hosts."local.example.com"]
canonical.fetch = "local.example.com:{{path}}.git"

[clone]
"{root}/apps/{{group}}/{{name}}" = "local.example.com/acme/{{group}}-{{name}}"
"{root}/src/{{owner}}/{{name}}" = "local.example.com/{{owner}}/{{name}}"
"{root}/mine/{{name}}" = ["local.example.com/me/{{name}}", "local.example.com/team/{{name}}"]
"{root}/tools/{{kind}}/{{name}}" = ["local.example.com/kit/{{kind}}-{{name}}", "local.example.com/kit/{{name}}"]

[placeholders.kind]
command = "'{root}/kind.sh' {{path}}"
""")
    Path("kind.sh").write_text('#!/bin/sh\ncase "$1" in kit/web-*) echo web;; *) echo cli;; esac\n')
    Path("kind.sh").chmod(0o755)
    monkeypatch.setenv("MGIT_CONFIG", str(root / "mgit.toml"))
    local_ssh(monkeypatch, git, "acme/web-kit", "me/tool", "team/tool", "kit/web-lint", "kit/lint")
    # `web/lint` (in `tools/`) read back gives `kit/web-lint` and `kit/lint`, both answering: `kit/lint` goes to `tools/cli/lint`
    assert shown(cli, "web/lint")["repo"] == "local.example.com/kit/web-lint"
    assert shown(cli, "web/kit")["repo"] == "local.example.com/acme/web-kit"  # Not `web/kit` (`src/web/kit`): no such repo
    assert shown(cli, "web/kit")["folder"] == "<root>/apps/web/kit  not cloned"

    cli.run("info", "tool")
    assert cli.failed
    assert "2 repos found for 'tool', pick one:\n  https://local.example.com/me/tool\n" in cli.logged.stderr

    git.init("mine/tool", include_readme=False).remote("add", "origin", "local.example.com:team/tool.git")
    assert shown(cli, "tool")["folder"] == "<root>/mine/tool"  # The checkout there says which
    git.init("mine/gadget", include_readme=False).remote("add", "origin", "local.example.com:acme/web-gadget.git")
    stdout = shown_raw(cli, "gadget").replace(str(root), "<root>")  # Judged as its folder would be: misplaced
    assert "  checkout  <root>/mine/gadget  misplaced, nothing local: safe to re-clone" in stdout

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
    cli.run("clone", "--cd-to=any", "web")  # Nothing to clone: the folder, to `cd` into
    assert cli.logged.stdout == f"{root}/apps/web\n"

    git.init("src/other/bare", include_readme=False)
    git.init("apps/other/app", include_readme=False)
    cli.run("info", "other")  # Two such folders: pick one, by its path
    assert cli.failed
    assert "2 folders found for 'other', pick one:\n  <root>/apps/other\n  <root>/src/other\n" in cli.logged.stderr.replace(
        str(root), "<root>"
    )
    cli.run("info", "src/other")
    assert cli.succeeded
    assert "src/other  2 checkouts\n  bare  no valid origin\n  kit   local.example.com/other/kit\n" in cli.logged.stdout


def test_clone_loose_names(cli, git, monkeypatch):
    """Part of the name of a checkout, or of a folder above it, finds it, no remote asked"""
    root = Path.cwd()
    Path("mgit.toml").write_text(f"""
[hosts."local.example.com"]
canonical.fetch = "local.example.com:{{path}}.git"

[clone]
"{root}/mine/{{name}}" = "local.example.com/me/{{name}}"
"{root}/src/{{owner}}/{{name}}" = "local.example.com/{{owner}}/{{name}}"
"{root}/lab/{{owner}}/{{name}}" = "lab.example.com/{{owner}}/{{name}}"

[hosts."lab.example.com"]
canonical.fetch = "local.example.com:lab/{{path}}.git"
""")
    monkeypatch.setenv("MGIT_CONFIG", str(root / "mgit.toml"))
    local_ssh(monkeypatch, git, "me/tool", "me/pick", "pypa/moved")
    for folder in ("mine/Pickley", "mine/my.site", "src/pypa/pip", "src/pypa/pipx", "src/pip-utils/pipfile", "src/solo/kit"):
        repo = folder.replace("mine/", "me/").removeprefix("src/")
        git.init(folder, include_readme=False).remote("add", "origin", f"local.example.com:{repo}.git")

    git.init("mine/scratch", include_readme=False)  # No origin: still somewhere to go
    git.init("mine/moved", include_readme=False).remote("add", "origin", "local.example.com:pypa/moved.git")

    def goes_to(name: str, cd_to="any") -> str:
        cli.run("clone", f"--cd-to={cd_to}", name)
        assert cli.succeeded, cli.logged
        return cli.logged.stdout.strip().replace(str(root), "<root>")

    assert goes_to("pickl") == "<root>/mine/Pickley"
    assert goes_to("pip") == "<root>/src/pypa/pip"  # Its exact name, though part of others
    assert goes_to("PIP").lower() == "<root>/src/pypa/pip"  # As typed, where the file system ignores case
    assert goes_to("pyp") == goes_to("pypa") == "<root>/src/pypa"  # A folder above checkouts, when no checkout matches
    assert goes_to("solo") == "<root>/src/solo"
    for name in ("solo", "sol", str(root / "src/solo")):  # Or the only checkout in it
        assert goes_to(name, "checkout") == "<root>/src/solo/kit"

    assert goes_to("pickl", "checkout") == "<root>/mine/Pickley"
    git.init("src/lone/lonely", include_readme=False).remote("add", "origin", "local.example.com:lone/lonely.git")
    assert goes_to("lone") == "<root>/src/lone"  # The exact name of a folder beats part of a checkout's
    assert goes_to("lone", "checkout") == goes_to("lonel") == "<root>/src/lone/lonely"  # Unless a checkout is wanted
    for name in ("pypa", str(root / "src/pypa")):
        cli.run("clone", "--cd-to=checkout", name)
        assert cli.failed
        assert not cli.logged.stdout
        stderr = cli.logged.stderr.replace(str(root), "<root>")
        assert "2 checkouts found for '" in stderr
        assert "', pick one:\n  <root>/src/pypa/pip\n  <root>/src/pypa/pipx\n" in stderr

    assert goes_to("my.site") == "<root>/mine/my.site"  # One word with a dot: no host
    assert goes_to("scratch") == "<root>/mine/scratch"

    # Misplaced: its repo is what counts, cloned where it should be. The other one is left alone, and ignored from then on.
    assert goes_to("move") == "<root>/src/pypa/moved"
    assert "mine/moved is misplaced, it should be in " in cli.logged.stderr
    assert Path("src/pypa/moved/.git").is_dir()
    for name in ("moved", "move", "pypa/moved"):
        assert goes_to(name, "checkout") == "<root>/src/pypa/moved"
        assert not cli.logged.stderr

    Path("mine/Pickley/f").touch()
    git.run_git_command("-C", "mine/Pickley", "add", "f")
    git.run_git_command("-C", "mine/Pickley", "commit", "-qm", "f")
    git.run_git_command("-C", "mine/Pickley", "worktree", "add", "-q", str(root / "mine/wt"))
    assert goes_to("wt") == "<root>/mine/wt"  # A worktree isn't misplaced, though its repo goes elsewhere

    cli.run("clone", "--cd-to=any", "ip")  # Checkouts match: `pip-utils/` isn't considered
    assert cli.failed
    assert not cli.logged.stdout
    listed = "3 checkouts found for 'ip', pick one:\n  <root>/src/pip-utils/pipfile\n  <root>/src/pypa/pip\n  <root>/src/pypa/pipx\n"
    assert listed in cli.logged.stderr.replace(str(root), "<root>")

    git.init("src/pypy/one", include_readme=False)
    cli.run("clone", "--cd-to=any", "pyp")
    assert cli.failed
    assert "2 folders found for 'pyp', pick one:\n  <root>/src/pypa\n  <root>/src/pypy\n" in cli.logged.stderr.replace(str(root), "<root>")
    cli.run("clone", "--cd-to=checkout", "pyp")  # The checkouts of both
    assert "4 checkouts found for 'pyp', pick one:\n" in cli.logged.stderr

    cli.run("-vv", "clone", "--cd-to=any", "i")  # Many: the first ones, and no git call for each
    stderr = cli.logged.stderr.replace(str(root), "<root>")
    assert "6 checkouts found for 'i', pick one:\n" in stderr
    assert stderr.count("\n  <root>/") == 5
    assert "\n+ 1 more\n" in stderr
    assert stderr.count("DEBUG git -C ") == 2

    assert shown(cli, "pickl")["folder"] == "<root>/mine/Pickley"
    cli.run("clone", "pick")  # Any local match will do, `me/pick` is that very repo
    assert cli.logged.stdout.replace(str(root), "<root>").startswith("<root>/mine/Pickley  already cloned\n")
    cli.run("clone", "-n", "me/pick")
    assert cli.logged.stdout.replace(str(root), "<root>").startswith("<root>/mine/pick  would be cloned\n")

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
    cli.run("-vv", "clone", "-n", "--cd-to=checkout", "me/nope")
    assert cli.succeeded
    assert cli.logged.stdout == f"{root}/mine/nope\n"
    assert not git_calls()
    cli.run("-vv", "clone", "-n", "you/nope")
    assert cli.failed
    assert f"2 possible repos found for 'you/nope', not checked, pick one:{listed}" in cli.logged.stderr
    assert not git_calls()

    assert goes_to("tool") == "<root>/mine/tool"  # Nothing local by that name: cloned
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
    Path("mgit.toml").write_text(f"""
[clone]
"{root}/mine/{{name}}" = ["local.example.com/me/{{name}}", "local.example.com/team/{{name}}"]
"{root}/lab/{{owner}}/{{name}}" = "lab.example.com/{{owner}}/{{name}}"
"{root}/flat/{{owner}}-{{name}}" = "flat.example.com/{{owner}}/{{name}}"

[hosts."local.example.com"]
canonical.fetch = "local.example.com:{{path}}.git"
[hosts."lab.example.com"]
canonical.fetch = "local.example.com:lab/{{path}}.git"
[hosts."flat.example.com"]
canonical.fetch = "local.example.com:flat/{{path}}.git"
""")
    monkeypatch.setenv("MGIT_CONFIG", str(root / "mgit.toml"))
    local_ssh(monkeypatch, git, "me/tool", "lab/me/tool", "flat/you/app")
    assert shown(cli, "me/tool")["folder"] == "<root>/mine/tool  not cloned"  # Though `lab` has a `me/tool` too
    cli.run("clone", "-n", "team/nope")
    assert cli.succeeded
    assert cli.logged.stdout.startswith(f"{root}/mine/nope  would be cloned\n")
    assert shown(cli, "you/app")["folder"] == "<root>/flat/you-app  not cloned"  # Any owner's: the pattern tells too

    git.init("lab/me/tool", include_readme=False).remote("add", "origin", "https://lab.example.com/me/tool.git")
    assert shown(cli, "me/tool")["folder"] == "<root>/mine/tool  not cloned"  # Another repo, there or not
    cli.run("clone", "--cd-to=checkout", "me/tool")
    assert cli.logged.stdout == f"{root}/mine/tool\n"
    assert Path("mine/tool/.git").is_dir()
    assert shown(cli, "me/tool")["folder"] == "<root>/mine/tool"
    cli.run("clone", "-n", "team/tool")  # Same folder, another owner
    assert cli.failed
    assert "already there, a checkout of local.example.com/me/tool" in cli.logged.stdout


def test_clone_rules_decide(cli, git, monkeypatch):
    """`<owner>/<name>` is the repo the rules say, whatever is on disk: checkouts there only help when they agree"""
    root = Path.cwd()
    Path("mgit.toml").write_text(f"""
[clone]
"{root}/mine/{{name}}" = "local.example.com/me/{{name}}"
"{root}/src/{{owner}}/{{name}}" = "local.example.com/{{owner}}/{{name}}"
"{root}/ha/{{owner}}/{{name}}" = "local.example.com/{{owner}}/ha-{{name}}"
"{root}/lab/{{owner}}/{{name}}" = "lab.example.com/{{owner}}/{{name}}"
"{root}/deep/{{a}}/{{b}}/{{name}}" = "deep.example.com/{{a}}/{{b}}/{{name}}"

[hosts."local.example.com"]
canonical.fetch = "local.example.com:{{path}}.git"
[hosts."lab.example.com"]
canonical.fetch = "local.example.com:lab/{{path}}.git"
""")
    monkeypatch.setenv("MGIT_CONFIG", str(root / "mgit.toml"))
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
    assert output("clone", "--cd-to=any", "g/s") == "<root>/src/g/s\n"

    # On two hosts: both asked, though the most specific rule isn't the one that `foo/ha-z` looks like a folder of
    assert "2 repos found for 'foo/ha-z', pick one:\n" in output("info", "foo/ha-z")

    checkout("mine/dup", None)
    checkout("src/a/dup", "a/dup")
    for name in ("dup", "du"):  # With no `origin`, it's still a checkout of that name
        assert "2 checkouts found for 'dup', pick one:\n"[:18] in output("clone", "--cd-to=checkout", name)

    checkout("mine/one", "x/z")
    checkout("src/z/one", "x/z")
    for name in ("one", "on"):  # Both of the same repo, misplaced: one place to go
        assert output("clone", "-n", "--cd-to=checkout", name).startswith("<root>/src/x/z\n")


def test_clone_ignores_case(cli, git, monkeypatch):
    """One folder per repo, whatever the case it's given in: spelled as on disk, else as the rule does, else as given"""
    root = Path.cwd()
    Path("mgit.toml").write_text(f"""
[clone]
"{root}/mine/{{name}}" = "github.com/me/{{name}}"
"{root}/src/{{owner}}/{{name}}" = "github.com/{{owner}}/{{name}}"
"{root}/teams/{{team}}/{{name}}" = "github.com/acme/{{team}}-{{name}}"

[placeholders.team]
folders = true
""")
    monkeypatch.setenv("MGIT_CONFIG", str(root / "mgit.toml"))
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
        cli.run("clone", "--cd-to=checkout", text)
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
        cli.run("info", "SRC/nixos/Nix")
        assert cli.succeeded
        assert "misplaced" not in cli.logged
        return

    git.init("src/nixos/nix", include_readme=False).remote("add", "origin", "https://github.com/NixOS/nix.git")
    for text in ("nix", "nixos/nix", "NixOS/nix", "https://github.com/nixos/Nix"):
        cli.run("clone", "--cd-to=checkout", text)
        assert cli.failed
        assert "pick one:\n" in cli.logged.stderr
        assert f"{root}/src/NixOS/nix\n" in cli.logged.stderr
        assert f"{root}/src/nixos/nix\n" in cli.logged.stderr

    cli.run("info", "src/nixos/nix")  # A path says which: the copy that isn't spelled as its origin
    assert f"checkout  {root}/src/nixos/nix  misplaced" in cli.logged.stdout


def test_clone_only_when_sure(cli, git, monkeypatch):
    """A name is a repo only if every host that could have it answered, and a word is worth asking them for"""
    root = Path.cwd()
    Path("mgit.toml").write_text(f"""
[clone]
"{root}/mine/{{name}}" = "local.example.com/me/{{name}}"
"{root}/dots" = "local.example.com/me/dotfiles"
"{root}/src/{{owner}}/{{name}}" = "local.example.com/{{owner}}/{{name}}"
"{root}/down/{{owner}}/{{name}}" = "down.example.com/{{owner}}/{{name}}"

[hosts."local.example.com"]
canonical.fetch = "local.example.com:{{path}}.git"
[hosts."down.example.com"]
canonical.fetch = "down.example.com:{{path}}.git"
""")
    monkeypatch.setenv("MGIT_CONFIG", str(root / "mgit.toml"))
    local_ssh(monkeypatch, git, "me/tool", "me/dotfiles", "foo/bar")
    cli.run("clone", "foo/bar")
    assert cli.failed
    assert "Couldn't reach down.example.com, to look for 'foo/bar': connect to host down.example.com port 22" in cli.logged.stderr
    assert "There's https://local.example.com/foo/bar, give that URL if it's the one\n" in cli.logged.stderr
    assert not Path("src").exists()

    cli.run("clone", "--cd-to=checkout", "me/tool")  # No need for it: the rule for `me` tells which host
    assert cli.logged.stdout == f"{root}/mine/tool\n"
    for word in ("tool", "too", "o"):  # A local match: no remote asked, for any command
        for args in (("info",), ("clone",), ("clone", "--cd-to=any")):
            cli.run("-vv", *args, word)
            assert cli.succeeded
            assert f"{root}/mine/tool" in cli.logged.stdout
            assert "ls-remote" not in cli.logged.stderr

    assert shown(cli, "dotfiles")["folder"] == "<root>/dots  not cloned"  # The one repo of a rule, by its name
    cli.run("clone", "me/dotfiles")
    git.init("src/foo/dotfiles-old", include_readme=False)
    cli.run("-vv", "clone", "--cd-to=checkout", "DotFiles")  # Local too, though its folder has another name
    assert cli.logged.stdout == f"{root}/dots\n"
    assert "ls-remote" not in cli.logged.stderr
    for word in ("v", "abc", "x" * 30, "y" * 5000, "some words, pasted", "caf\u00e9s"):
        cli.run("-vv", "clone", word)
        assert cli.failed
        assert "No local match for '" in cli.logged.stderr
        assert "not usable as a remote repo's name: try its full URL\n" in cli.logged.stderr
        assert "ls-remote" not in cli.logged.stderr
        assert len(cli.logged.stderr) < 250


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

    # `--cd-to`: the absolute folder alone on stdout, for a shell function to `cd` into, errors on stderr only
    root = Path.cwd()
    for args in (["local.example.com/acme/tool"], ["tool"], ["-n", "local.example.com/acme/other"]):
        cli.run("clone", "--cd-to=any", *args)
        assert cli.succeeded
        assert cli.logged.stdout == f"{root}/local/{args[-1].split('/')[-1]}\n"

    Path("local/nope").mkdir()
    for link, problem in (
        ("local.example.com/acme/nope", "already there, and not a git checkout"),
        ("local.example.com/acme/x", "not cloned: "),
    ):
        cli.run("clone", "--cd-to=any", link)
        assert cli.failed
        assert not cli.logged.stdout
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
    assert "lost   origin matches no rule local.example.com/oldie/lost (doesn't answer), nothing local: safe to remove" in cli.logged
    assert "other  origin matches no rule local.example.com/oldie/other (still answers, under a name its folder doesn't give)" in cli.logged
    assert "tool   origin not canonical https://local.example.com/acme/tool.git push https://local.example.com/acme/tool.git" in cli.logged
    assert "kit    origin not canonical (renamed local.example.com/acme/kit) local.example.com:oldie/kit.git" in cli.logged
    cli.run("info", "local/lost")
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

    cli.run("clone", "nested")  # A short name finding that checkout: not `acme/kit` either
    assert cli.succeeded
    assert cli.logged.stdout == f"{nested.cwd}  already there\n"
    assert not Path("local/kit").exists()

    assert shown(cli, "https://local.example.com/acme/kit/pull/12")["repo"] == "local.example.com/acme/kit"  # A link can go on
