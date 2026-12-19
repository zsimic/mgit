from __future__ import annotations

import http.server
import logging
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import ClassVar

import pytest
import runez
from runez.conftest import cli, ClickRunner  # noqa: F401, fixtures

from mgit.cli import main
from mgit.git import git_executable

ClickRunner.default_main = main
GIT_PATH = git_executable()  # Skips the macOS shim: the suite runs ~25% faster
# Branch tables show commit ages from 1 minute on: templates are rebuilt before their commits get that old
TEMPLATE_MAX_AGE = 30


class TempGitRepo:
    _templates: ClassVar[dict[tuple, tuple[Path, float]]] = {}  # Key -> (folder, when it was built)
    template_root: ClassVar[Path]  # Set by the `_git_templates` fixture

    def __init__(self, relative_path: str, configure=True):
        cwd = Path.cwd().resolve()
        # Ensure this fixture is used together with `cli` fixture, which ensures we're in a temp folder
        # We can reconsider this later... but git operations here assume we're working in a temp folder
        assert cwd.is_relative_to(Path(tempfile.gettempdir()).resolve())
        self.cwd = cwd / relative_path
        if configure:
            self.run_git("config", "user.email", "tester@example.com")
            self.run_git("config", "user.name", "Test User")

    @classmethod
    def clone(cls, remote_url: str, relative_path: str) -> TempGitRepo:
        cls.ensure_parent(relative_path)
        cls.run_git_command("clone", remote_url, relative_path)
        repo = cls(relative_path)
        return repo

    @classmethod
    def init(cls, relative_path: str, configure=True, initial_branch="main", include_readme=True) -> TempGitRepo:
        def build(folder: Path):
            args = [f"--initial-branch={initial_branch}"] if initial_branch else []
            cls.run_git_command("init", *args, str(folder / "repo"))
            repo = cls(str(folder / "repo"), configure=configure)
            if include_readme:
                repo.add_file("README.md", "# README")
                repo.commit("Initial commit")

        template = cls.template(("init", configure, initial_branch, include_readme), build)
        shutil.copytree(template / "repo", relative_path, symlinks=True)
        return cls(relative_path, configure=False)

    @classmethod
    def template(cls, key: tuple, build) -> Path:
        """Folder with the repos `build(folder)` makes: built once, then copied by each test, much faster than git"""
        built = cls._templates.get(key)
        if built is None or time.time() - built[1] > TEMPLATE_MAX_AGE:
            folder = Path(tempfile.mkdtemp(dir=cls.template_root))
            build(folder)
            built = cls._templates[key] = (folder, time.time())

        return built[0]

    @staticmethod
    def ensure_parent(relative_path: str):
        parent = Path(relative_path).parent
        if parent != Path("."):
            parent.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def run_git_command(*args, check=True, cwd=None) -> str:
        if cwd:
            args = ("-C", str(cwd), *args)

        assert GIT_PATH
        proc = subprocess.run([GIT_PATH, *args], check=check, capture_output=True, text=True)  # noqa: S603
        return proc.stdout.strip()

    @classmethod
    def seeded(cls, relative_path="work") -> TempGitRepo:
        """Repo seeded with a remote"""
        return cls.seeded_set(relative_path).work

    @classmethod
    def seeded_set(cls, relative_path="work") -> SeededRepoSet:
        """Set of 3 repos, one remote, one seed and one work repo"""
        return SeededRepoSet(relative_path)

    def run_git(self, *args, check=True) -> str:
        return self.run_git_command(*args, check=check, cwd=self.cwd)

    def add(self, relative_path: str) -> str:
        return self.run_git("add", relative_path)

    def add_file(self, relative_path: str, contents: str):
        self.write_file(relative_path, contents)
        self.add(relative_path)

    def branch(self, *args) -> str:
        return self.run_git("branch", *args)

    def commit_file(self, relative_path: str, contents: str, message: str):
        self.add_file(relative_path, contents)
        self.commit(message)

    def checkout(self, *args) -> str:
        return self.run_git("checkout", *args)

    def commit(self, message="Initial commit") -> str:
        return self.run_git("commit", "-m", message)

    def push(self, *args) -> str:
        return self.run_git("push", *args)

    def remote(self, *args) -> str:
        return self.run_git("remote", *args)

    @property
    def current_branch(self) -> str:
        return self.branch("--show-current")

    def has_branch(self, name: str) -> bool:
        return bool(self.branch("--list", name))

    def write_file(self, relative_path: str, contents: str):
        runez.write(self.cwd / relative_path, contents + "\n", logger=None)


class SeededRepoSet:
    """Set of 3 repos: a bare remote, a seed and a work repo, both cloned from it"""

    def __init__(self, relative_path: str):
        template = TempGitRepo.template(("seeded",), self.build)
        for suffix in ("-bare.git", "-seed", ""):
            shutil.copytree(template / f"x{suffix}", f"{relative_path}{suffix}", symlinks=True)

        self.remote = TempGitRepo(f"{relative_path}-bare.git", configure=False)
        self.seed = TempGitRepo(f"{relative_path}-seed", configure=False)
        self.work = TempGitRepo(relative_path, configure=False)
        for repo in (self.seed, self.work):  # Point `origin` to this copy of the remote
            config = repo.cwd / ".git" / "config"
            config.write_text(config.read_text().replace(str(template / "x-bare.git"), self.remote_url))

    @staticmethod
    def build(folder: Path):
        remote_url = str(folder / "x-bare.git")
        TempGitRepo.run_git_command("init", "--bare", "--initial-branch=main", remote_url)
        seed = TempGitRepo.init(str(folder / "x-seed"))
        seed.remote("add", "origin", remote_url)
        seed.push("-u", "origin", "main")
        TempGitRepo.clone(remote_url, str(folder / "x"))

    @property
    def remote_url(self):
        return str(self.remote.cwd)


@pytest.fixture(scope="session", autouse=True)
def _git_templates(tmp_path_factory):
    TempGitRepo.template_root = tmp_path_factory.mktemp("templates").resolve()


@pytest.fixture(autouse=True)
def _reset_logging():
    """`main()` sets the `mgit` logger up for `-v`: put it back as it was, for `caplog` in the next test"""
    yield
    log = logging.getLogger("mgit")
    for handler in list(log.handlers):
        log.removeHandler(handler)

    log.propagate = True
    log.setLevel(logging.NOTSET)


@pytest.fixture
def git():
    return TempGitRepo


class AuthRequired(http.server.BaseHTTPRequestHandler):
    """Answers every request with a demand for credentials, which git would want to prompt for"""

    def do_GET(self):
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="mgit-test"')
        self.end_headers()

    def log_message(self, format: str, *args: object):  # noqa: A002, quiet
        pass


@pytest.fixture
def auth_url():
    """URL of a git repo over http that asks for credentials"""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), AuthRequired)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/repo.git"
    server.shutdown()
