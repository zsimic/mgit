from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

GITIGNORE = """# The repo's own
*.log
!keep.log
build/
*.gen
/vendor.d/"""
PRIVATE = "-----BEGIN {}-----\nc2VjcmV0"  # Filled in here: no real-looking key in this repo


@pytest.fixture
def work(git, tmp_path):
    """`work`: rules in every place git looks for them. `tmp_path/ignore` is the user's own file."""

    def build(folder: Path):
        repo = git.init(str(folder / "work"))
        committed = {
            ".gitignore": GITIGNORE,
            "pkg/.gitignore": "*.tmp\n!*.gen",
            "build/index.md": "ignored, but committed",
            "build/api.md": "ignored, but committed",
            "deploy.gen": "ignored, but committed",
            "pyproject.toml": "",
            "api/id_rsa": "",
            "api/server.pem": "a certificate\n" + PRIVATE.format("RSA PRIVATE KEY"),
            "api/__pycache__/a.pyc": "",
            "api/__pycache__/b.pyc": "",
            "linked/x.log": "its folder becomes a link",
            # Quiet
            "api/id_rsa.pub": "",
            "api/.env": "often public settings, and the job of security tools",
            "api/ca.pem": PRIVATE.format("CERTIFICATE"),
            "api/venv/__init__.py": "a module",
            "tests/id_rsa": "",
            "src/javaRestTest/id_rsa": "",
            "tests/data/.gitignore": "*.py",
            "tests/data/a.py": "a fixture",
            "empty/.gitignore": "*",
            "build/.gitkeep": "",
        }
        for path, contents in committed.items():
            repo.write_file(path, contents)

        repo.run_git("add", "--force", ".")
        repo.commit("Add files")
        for path in (
            *("a.log", "keep.log", "pkg/b.log", "pkg/c.tmp", "pkg/d.gen", "e.gen"),
            *("only/deep/f", "logs/deep/o.log", "build.log/g", "vendor.d/deep/h", "notes/i"),
            *("cli/id_rsa", "cli/node_modules/j.js", "cli/node_modules/k.js", ".DS_Store", ".tox/l", "tests/.tox/m"),
            *("env/pyvenv.cfg", "env/bin/python"),
        ):
            repo.write_file(path, "")

        repo.write_file("only/.gitignore", "*\n!*/")
        repo.write_file("own/.gitignore", "*")
        repo.write_file("own/n", "")
        repo.write_file(".venv/.gitignore", "*")  # As `uv venv` does
        repo.write_file(".venv/bin/python", "")
        repo.write_file(".git/info/exclude", "notes/\n/cli/id_rsa")

    shutil.copytree(git.template(("ignored",), build) / "work", "work", symlinks=True)
    repo = git("work")
    Path("ignore").write_text(".DS_Store\n.tox/\n.venv/\n")
    repo.run_git("config", "core.excludesFile", str(tmp_path / "ignore"))
    (repo.cwd / "linked").rename("elsewhere")
    (repo.cwd / "linked").symlink_to("../elsewhere")
    return repo


def by_rule(found: list[dict[str, Any]]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for entry in found:
        rule = entry["rule"]
        result.setdefault(f"{Path(rule['file']).name if rule['scope'] == 'user' else rule['file']}:{rule['line']}", []).append(
            entry["path"]
        )

    return result


def test_ignored(cli, work):
    cli.run("report", "ignored", "work", "--json", "-vv")
    assert cli.succeeded
    assert "git -C" in cli.logged.stderr
    assert " status" not in cli.logged.stderr  # It would walk into every ignored folder
    (report,) = json.loads(cli.logged.stdout)["checkouts"]  # As for a folder of them
    assert report["name"] == "work"
    assert report["ignored"][0].keys() == {"path", "rule"}
    assert by_rule(report["ignored"]) == {
        # Not `keep.log`, nor `logs/`: no rule is about it
        ".gitignore:2": ["a.log", "build.log/", "logs/deep/o.log", "pkg/b.log"],
        ".gitignore:5": ["e.gen"],  # Not `pkg/d.gen`: the last rule matching wins
        ".gitignore:6": ["vendor.d/"],
        "only/.gitignore:1": ["only/.gitignore", "only/deep/f"],  # Its `!*/` is about `only/`: not to ignore it
        "own/.gitignore:1": ["own/"],  # One entry, though git lists what's in it too
        "pkg/.gitignore:1": ["pkg/c.tmp"],
        ".git/info/exclude:1": ["notes/"],
        ".git/info/exclude:2": ["cli/id_rsa"],
        "ignore:1": [".DS_Store"],
        "ignore:2": [".tox/", "tests/.tox/"],
        "ignore:3": [".venv/"],
    }

    hints = [(hint["kind"], hint["secret"], hint["paths"], hint["rule"] and hint["rule"]["pattern"]) for hint in report["hints"]]
    assert hints == [
        ("tracked", True, ["api/id_rsa", "api/server.pem"], None),
        ("only-you", True, ["cli/id_rsa"], "/cli/id_rsa"),
        ("tracked", False, ["api/__pycache__/"], None),
        ("untracked", False, ["cli/node_modules/", "env/"], None),
        ("missing", False, [".venv/"], None),  # It ignores itself. Not `__pycache__/`: there's a hint about one already
        ("tracked-ignored", False, ["build/api.md", "build/index.md"], "build/"),  # The most files first
        ("tracked-ignored", False, ["deploy.gen"], "*.gen"),
        ("only-you", False, [".tox/"], ".tox/"),
    ]

    # Committed though ignored, a secret is one still
    with (work.cwd / ".gitignore").open("a") as f:
        f.write("id_rsa\n")

    cli.run("r", "i", "work")
    assert cli.succeeded  # Hints aren't verdicts
    lines = [" ".join(line.split()) for line in cli.logged.stdout.splitlines()]
    assert lines[0].endswith("work 16 ignored, by 11 rules")
    assert ".gitignore:2 *.log a.log, build.log/, logs/deep/o.log +1 more" in lines
    assert (
        lines.index(".gitignore:5 *.gen e.gen")
        < lines.index("pkg/.gitignore:1 *.tmp pkg/c.tmp")
        < lines.index(".git/info/exclude:1 notes/ notes/")
    )
    assert "tracked, but ignored api/id_rsa .gitignore:7 id_rsa may hold a private key, to revoke if it was pushed" in lines
    assert sum("api/id_rsa" in line for line in lines) == 1
    assert "c2VjcmV0" not in cli.logged


def test_nothing_ignored(cli, git):
    repo = git.init("work")
    cli.run("report ignored work")
    assert cli.succeeded
    assert cli.logged.stdout.split() == [cli.logged.stdout.split()[0], "nothing", "ignored"]

    repo.write_file(".gitignore", "*.log")
    repo.write_file("\nodd\r.log", "")
    repo.add_file(".DS_Store", "staged only")
    cli.run("report ignored work --json")
    (report,) = json.loads(cli.logged.stdout)["checkouts"]
    assert report["ignored"][0]["path"] == "\nodd\r.log"
    assert report["hints"][0]["kind"] == "tracked"


def test_ignored_workspace(cli, git):
    for name, gitignore in {"all": None, "linked": "*.py[co]", "none": "*.pyc\n.venv"}.items():
        repo = git.init(name)
        repo.commit_file("pyproject.toml", "", "Add project")
        if gitignore:
            repo.commit_file(".gitignore", gitignore, "Ignore")

    Path("elsewhere").mkdir()
    Path("linked/.venv").symlink_to("../elsewhere")  # `.venv/` wouldn't match it: not a word about it
    git.init("other")
    cli.run("r i .")
    assert cli.succeeded
    lines = [" ".join(line.split()) for line in cli.logged.stdout.splitlines()]
    assert lines == ["all", "missing from .gitignore .venv/, __pycache__/ (pyproject.toml)", "nothing worth a look in 3 other checkouts"]

    Path("broken").mkdir()
    Path("broken/.git").write_text("nothing")
    cli.run("r i . --json")
    assert cli.failed
    found = {checkout.pop("name"): checkout for checkout in json.loads(cli.logged.stdout)["checkouts"]}
    assert list(found) == ["all", "broken", "linked", "none", "other"]
    assert found["all"]["hints"][0]["project_file"] == "pyproject.toml"
    assert found["none"] == {"ignored": [], "hints": []}
    assert "error" in found["broken"]

    cli.run("r i .")
    assert cli.failed
    assert "nothing worth a look in 3 other checkouts" in cli.logged
