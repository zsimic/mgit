from __future__ import annotations

import contextlib
import http.server
import io
import logging
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import ClassVar

import pytest

from mgit.cli import main
from mgit.forge import Token
from mgit.git import git_executable

GIT_PATH = git_executable()  # Skips the macOS shim: the suite runs ~25% faster
# Branch tables show commit ages from 1 minute on: templates are rebuilt before their commits get that old
TEMPLATE_MAX_AGE = 30
# The only git config tests see, besides each repo's own: the user's could change what they check
GIT_CONFIG = """
[user]
    name = Test User
    email = tester@example.com
[maintenance]
    auto = false  # Else each commit, fetch and merge runs one more git, to find there is nothing to do
"""


class TempGitRepo:
    _templates: ClassVar[dict[tuple[object, ...], tuple[Path, float]]] = {}  # Key -> (folder, when it was built)
    has_distances: ClassVar[bool]
    has_merge_tree: ClassVar[bool]
    has_verbatim: ClassVar[bool]
    template_root: ClassVar[Path]  # Set by the `_git_templates` fixture

    def __init__(self, relative_path: str):
        cwd = Path.cwd().resolve()
        # Ensure this fixture is used together with `cli` fixture, which ensures we're in a temp folder
        # We can reconsider this later... but git operations here assume we're working in a temp folder
        assert cwd.is_relative_to(Path(tempfile.gettempdir()).resolve())
        self.cwd = cwd / relative_path

    @classmethod
    def clone(cls, remote_url: str, relative_path: str) -> TempGitRepo:
        cls.ensure_parent(relative_path)
        cls.run_git_command("clone", remote_url, relative_path)
        repo = cls(relative_path)
        return repo

    @classmethod
    def init(cls, relative_path: str, initial_branch="main", include_readme=True) -> TempGitRepo:
        def build(folder: Path):
            args = [f"--initial-branch={initial_branch}"] if initial_branch else []
            cls.run_git_command("init", *args, str(folder / "repo"))
            repo = cls(str(folder / "repo"))
            if include_readme:
                repo.add_file("README.md", "# README")
                repo.commit("Initial commit")

        template = cls.template(("init", initial_branch, include_readme), build)
        shutil.copytree(template / "repo", relative_path, symlinks=True)
        return cls(relative_path)

    @classmethod
    def template(cls, key: tuple[object, ...], build) -> Path:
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
        path = self.cwd / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents + "\n")


class SeededRepoSet:
    """Set of 3 repos: a bare remote, a seed and a work repo, both cloned from it"""

    def __init__(self, relative_path: str):
        template = TempGitRepo.template(("seeded",), self.build)
        for suffix in ("-bare.git", "-seed", ""):
            shutil.copytree(template / f"x{suffix}", f"{relative_path}{suffix}", symlinks=True)

        self.remote = TempGitRepo(f"{relative_path}-bare.git")
        self.seed = TempGitRepo(f"{relative_path}-seed")
        self.work = TempGitRepo(relative_path)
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
def _git_config(tmp_path_factory):
    path = tmp_path_factory.mktemp("config") / "gitconfig"
    path.write_text(GIT_CONFIG)
    with pytest.MonkeyPatch.context() as m:
        m.setenv("GIT_CONFIG_GLOBAL", str(path))
        m.setenv("GIT_CONFIG_NOSYSTEM", "1")
        yield


@pytest.fixture(scope="session", autouse=True)
def _git_templates(tmp_path_factory):
    TempGitRepo.template_root = tmp_path_factory.mktemp("templates").resolve()
    version = TempGitRepo.run_git_command("--version").split()[2]
    TempGitRepo.has_distances = tuple(map(int, version.split(".")[:2])) >= (2, 41)
    TempGitRepo.has_merge_tree = "--write-tree" in TempGitRepo.run_git_command("merge-tree", "-h", check=False)
    TempGitRepo.has_verbatim = "--verbatim" in TempGitRepo.run_git_command("patch-id", "-h", check=False)


@pytest.fixture(autouse=True)
def _no_user_config(monkeypatch, tmp_path_factory):
    """No test sees the user's config file, nor their global git ignores (git looks for them there too)"""
    monkeypatch.delenv("MGIT_CONFIG", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path_factory.mktemp("no-config")))


@pytest.fixture(autouse=True)
def _no_forge(monkeypatch, tmp_path_factory):
    """No test asks the real one, nor sees the user's token, nor what it answered them (`mgit`'s caches)"""

    def refuse(request, _timeout):
        raise AssertionError(f"{request.full_url}: tests reach no network")

    monkeypatch.setattr("mgit.forge.send", refuse)
    for variable in Token.variables:
        monkeypatch.delenv(variable, raising=False)

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path_factory.mktemp("cache")))


@pytest.fixture(autouse=True)
def _reset_logging():
    """`main()` sets the `mgit` logger up for `-v`: put it back as it was, for `caplog` in the next test"""
    yield
    log = logging.getLogger("mgit")
    for handler in list(log.handlers):
        log.removeHandler(handler)

    log.propagate = True
    log.setLevel(logging.NOTSET)


class Logged:
    """What came of one `cli.run()`: what it printed, and its exit code"""

    def __init__(self, stdout: str, stderr: str, exit_code: int):
        self.stdout = stdout
        self.stderr = stderr
        self.exit_code = exit_code

    def __repr__(self):
        return f"stdout: {self.stdout}\nstderr: {self.stderr}"

    def __contains__(self, text: str) -> bool:
        return text in self.stdout or text in self.stderr


class CliRunner:
    """Runs `mgit` in this process, as its command line would: an exception `main()` lets through fails the test"""

    _logged: Logged | None = None

    def run(self, *args: str):
        """Run with `args`, or with the words of a single string"""
        if len(args) == 1:
            args = tuple(args[0].split())

        self._logged = None
        stdout, stderr, exit_code = io.StringIO(), io.StringIO(), 0
        with pytest.MonkeyPatch.context() as m, contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            m.setattr(sys, "argv", ["mgit", *args])
            try:
                main()

            except SystemExit as e:
                exit_code = 1 if isinstance(e.code, str) else e.code or 0

        self._logged = Logged(stdout.getvalue(), stderr.getvalue(), exit_code)
        print(f"mgit {' '.join(args)}: exit {exit_code}\n{self._logged}")

    @property
    def logged(self) -> Logged:
        """The last run"""
        assert self._logged, "no `cli.run()` to check yet"
        return self._logged

    @property
    def exit_code(self) -> int:
        return self.logged.exit_code

    @property
    def succeeded(self) -> bool:
        return self.exit_code == 0

    @property
    def failed(self) -> bool:
        return self.exit_code != 0


@pytest.fixture
def cli(tmp_path, monkeypatch) -> CliRunner:
    """Runs `mgit` from the test's own temp folder"""
    monkeypatch.chdir(tmp_path)
    return CliRunner()


@pytest.fixture
def git() -> type[TempGitRepo]:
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
    # `shutdown()` waits for the next poll: every 0.5 s by default
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/repo.git"
    server.shutdown()
