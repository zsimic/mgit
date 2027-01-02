"""`mgit clone`: from a pasted link to the folder its repo goes in, per the config file, see docs/clone.md

Anything unclear (no rule matching, two rules as specific, a placeholder that can't be told, a folder holding another
repo) is an error: guessing would put a checkout in the wrong place.
"""

from __future__ import annotations

import contextlib
import enum
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from mgit.config import (
    CloneRule,
    Host,
    Layout,
    MgitConfig,
    NoKnownValue,
    Placement,
    Repo,
    UnnamedFolderError,
)
from mgit.git import CulpritError, Git, GitPrompted, GitRun, in_parallel, LOG, MgitError, short_path
from mgit.model import Checkout, existing_folder, LocalWork, plural, target_folder
from mgit.repo_arg import BaseName, clipped, Link, LocalPath, RepoArg, ShortName

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Iterator, Sequence


# What git says of a repo that isn't there: forges ask for credentials rather than tell, over https
RE_NO_REPO = re.compile(
    r"terminal prompts disabled|(repository|project)\b.* not found|could not be found|does not exist|does not appear to be a git repo",
    re.IGNORECASE,
)


def is_there(git: Git, url: str) -> tuple[bool, str | None]:
    """Runs in a worker thread: whether there is a repo at `url` (`git ls-remote <url> HEAD`, git never prompting), and why when
    that can't be told: only a clear answer counts as one, a host that's down or refuses us doesn't
    """
    try:
        run = git.run("ls-remote", url, "HEAD", env={"LC_ALL": "C"})

    except GitPrompted as e:
        run = e.run

    return run.ok, None if run.ok or RE_NO_REPO.search(run.stderr) else run.error


def remote_refs(git: Git, url: str) -> frozenset[str] | None:
    """Runs in a worker thread: the refs `url` serves (`git ls-remote`), `None` when it doesn't answer, or serves none"""
    try:
        run = git.run("ls-remote", url)

    except GitPrompted:
        return None

    return frozenset(run.output.splitlines()) if run.ok and run.output else None


class ShortNameError(MgitError):
    """`found` (`3 checkouts`, `No repo`) for the short name `name`, not the one thing it should mean: `hint` introduces
    what's `listed`, folders or URLs, the first ones and how many `more`. `render.problem()` colors it
    """

    shown = 5  # At most: one letter can match hundreds of checkouts

    def __init__(self, found: str, name: str, hint: str, listed: Sequence[Path | str]):
        self.found = found
        self.name = name
        self.hint = hint
        self.listed = listed[: self.shown]
        self.more = len(listed) - len(self.listed)
        lines = "".join(f"\n  {short_path(item) if isinstance(item, Path) else item}" for item in self.listed)
        more = f"\n+ {self.more} more" if self.more else ""
        super().__init__(f"{found} found for '{name}', {hint}:{lines}{more}")


class UnreachableError(MgitError):
    """Hosts that couldn't be asked for `name` (and why, by host), some others having one (`there`), maybe not the only one"""

    def __init__(self, name: str, hosts: dict[str, str], there: Collection[Repo]):
        lines = [f"Couldn't reach {host}, to look for '{name}': {why}" for host, why in sorted(hosts.items())]
        lines.extend(f"There's https://{repo}, give that URL if it's the one" for repo in there)
        super().__init__("\n".join(lines))


def ambiguous(what: str, name: str, found: Collection[Path | str]) -> ShortNameError:
    """Several `found` (`what`: checkouts, folders of them, or the URLs of repos) for the short name `name`"""
    return ShortNameError(f"{len(found)} {what}", name, "pick one", sorted(found, key=str))


def with_name(name: str, paths: Iterable[Path], exact: bool) -> list[Path]:
    """Those of `paths` named `name` (`exact`), or with `name` in their name, ignoring case"""
    name = name.casefold()
    return [path for path in paths if (path.name.casefold() == name if exact else name in path.name.casefold())]


def topmost(folders: list[Path]) -> list[Path]:
    """`folders` without those inside another"""
    return [folder for folder in folders if not any(other in folder.parents for other in folders)]


class Cloner:
    """What links and short names mean, per the rules of `config`: where a repo goes, which checkout or folder a name finds"""

    def __init__(self, config: MgitConfig):
        self.config = config

    def find(self, arg: RepoArg, offline=False) -> Path | CloneTarget:
        """The repo a `REPO` means, by the rules only: where it goes, or its checkout for a path, and for a name of one that's
        cloned. What else is cloned doesn't count, `search()` is for that. `offline`: no remote is asked, the rules must do.
        """
        if isinstance(arg, Link):
            return self.linked(arg)

        if isinstance(arg, LocalPath):
            folder = self.config.on_disk(existing_folder(arg.path))
            if Checkout.is_checkout(folder):
                return folder

            raise CulpritError("", folder, " is not a checkout")

        if isinstance(arg, (BaseName, ShortName)):
            return self.named(arg, *self.by_rules(arg), offline)

        raise NotImplementedError(f"a REPO given as {arg.kind}")

    def search(self, arg: RepoArg) -> Path | CheckoutsFolder | CloneTarget:
        """What a `REPO|WORD` means: the checkout, or the folder of checkouts, that a path or a name finds (`web/kit`, `runez`),
        no remote asked, or else what `find()` says.
        """
        if isinstance(arg, LocalPath):
            return self.at_path(arg.path)

        if isinstance(arg, BaseName):
            if found := self.loose_match(arg.name):
                return found

        elif isinstance(arg, ShortName):
            candidates, checkouts = self._short_name_lookup(arg, search=True)
            if checkouts:
                return self.named(arg, candidates, checkouts, offline=False)

        if isinstance(arg, (BaseName, ShortName)) and (folder := self.named_folder(arg)):
            return CheckoutsFolder(self.config, folder)

        return self.find(arg)

    def destination(self, found: Path | CloneTarget) -> Path | CloneTarget:
        """Where to go for what `find()` or `search()` found, with a warning when that's not obvious: where the repo of a checkout
        should be, or that very checkout when the rules can't tell
        """
        target = self.place_of(found) if isinstance(found, Path) else found
        if target is None:
            return found

        if not (target.cloned or target.problem):
            for path in target.misplaced:
                LOG.warning("%s is misplaced, it should be in %s", short_path(path), short_path(target.folder))

        return target

    def checkout_of(self, arg: RepoArg) -> Path:
        """The checkout of the repo a `REPO` means, for what needs one: an error when it isn't cloned. No remote is asked"""
        if isinstance(arg, (BaseName, ShortName)):
            candidates, checkouts = self.by_rules(arg)
            if not checkouts:
                raise self.not_cloned(arg, candidates)

            found = self.named(arg, candidates, checkouts, offline=True)

        else:
            found = self.find(arg)

        if isinstance(found, Path):
            return found

        found.check()
        if not found.cloned:
            raise CulpritError("", found.folder, f" is not cloned, `mgit clone https://{found.repo}` does that")

        return found.folder

    def not_cloned(self, arg: BaseName | ShortName, candidates: Collection[Repo]) -> MgitError:
        """None of `candidates`, the repos `arg` can stand for, is where the rules put it: the error says where that is"""
        if not candidates:
            return self.no_rule(arg)

        placeable = [repo for repo in candidates if self.folder_of(repo)]  # None of them: `place_for()` says why
        targets = [self.place_for(repo) for repo in placeable or candidates]
        for target in targets:
            if target.problem:
                return MgitError(f"{short_path(target.folder)}  {target.problem}")

        folders = dict.fromkeys(short_path(target.folder) for target in targets)  # Often the same: `~/github/{name}`
        what = "is not cloned" if len(folders) == 1 else "are not cloned"
        if isinstance(arg, BaseName):  # Maybe another one was meant, that is cloned: `psf/black`
            hint = f"that's where your rules put '{arg.name}'. To search for it: mgit info {arg.name}"

        else:
            hint = f"`mgit clone {arg.name}` does that"

        return CulpritError("", " and ".join(folders), f" {what}, {hint}")

    def no_rule(self, arg: BaseName | ShortName) -> CulpritError:
        """No rule gives a repo for `arg`"""
        config, name = short_path(self.config.path), f"'{clipped(arg.name, 80)}'"
        if isinstance(arg, BaseName):
            return CulpritError(f"No rule in {config} says whose repo ", name, " is, try `owner/name`, or its full URL")

        return CulpritError(f"No rule in {config} places a checkout at ", name)

    def by_rules(self, arg: BaseName | ShortName) -> tuple[dict[Repo, Path | None], dict[Path, Repo]]:
        """Each repo that `arg` can stand for, with the folder it would go to, and the checkouts of them that are there (several
        repos: an error listing them). For a base name, the rules are those that need only that.
        """
        if isinstance(arg, ShortName):
            return self._short_name_lookup(arg)

        candidates = {repo: self.folder_of(repo) for rule in self.config.rules if (repo := rule.repo_named(arg.name))}
        checkouts = {folder: repo for repo, folder in candidates.items() if folder and self.repo_there(folder) == repo}
        if len(checkouts) > 1:
            raise ambiguous("checkouts", arg.name, checkouts)

        return candidates, checkouts

    def named(
        self, arg: BaseName | ShortName, candidates: dict[Repo, Path | None], checkouts: dict[Path, Repo], offline: bool
    ) -> Path | CloneTarget:
        """The one checkout of what `arg` names, or where the one repo it stands for goes, see `one_repo()`"""
        if len(checkouts) == 1:
            return next(iter(checkouts))

        return self.place_for(self.one_repo(arg, candidates, checkouts, offline), checkouts)

    def place_for(self, repo: Repo, checkouts: Iterable[Path] = ()) -> CloneTarget:
        """Where `repo`, that a rule or an `origin` gave in full, goes"""
        return self.placed(self.config.unaliased([repo.host, *repo.path.split("/")]), checkouts, whole=True)

    def at_path(self, path: Path) -> Path | CheckoutsFolder:
        """The checkout at `path`, or the folder of checkouts, a level of a rule's folder above them"""
        folder = self.config.on_disk(existing_folder(path))
        if Checkout.is_checkout(folder):
            return folder

        if not self.config.covering(folder):
            raise CulpritError("", folder, f" is not a checkout, and no rule in {short_path(self.config.path)} places any in it")

        return CheckoutsFolder(self.config, folder)

    def named_folder(self, arg: BaseName | ShortName) -> Path | None:
        """The folder of checkouts `arg` names, when it's there: a level of a rule's folder above its checkouts (`astral-sh`:
        `~/src/astral-sh` with `~/src/{owner}/{name}`). Several: an error listing them. An `<owner>/<name>` that the rules know a
        repo for is that repo, not a folder.
        """
        if isinstance(arg, ShortName) and self.spelled(arg.parts):
            return None

        found = sorted(
            folder
            for folder in {rule.on_disk(rule.root.joinpath(*arg.parts)) for rule in self.config.rules}
            if folder.is_dir() and not (folder / ".git").exists() and any(rule.covers(folder) for rule in self.config.rules)
        )
        if len(found) > 1:
            raise ambiguous("folders", arg.name, found)

        return found[0] if found else None

    def _short_name_lookup(self, arg: ShortName, search=False) -> tuple[dict[Repo, Path | None], dict[Path, Repo]]:
        """Each repo that `arg` (`<owner>/<name>`) can stand for, with the folder it would go to, and the
        checkouts of them that are there, by their origin (several repos: an error listing them).

        The rules' patterns come first: `psf/requests` spells a repo in full, and a rule for that very owner settles it.
        Else it can also be a folder, that the rules put a repo at (`web/kit`: `acme/web-kit`). A checkout in such a folder
        only counts if it's of a repo the rules put there. `search`: also the end of such a folder (`sub/tool`:
        `~/src/group/sub/tool`).
        """
        parts = arg.parts
        spelled = self.spelled(parts)
        named = [repo for repo in spelled if self.owner_named(repo)]  # `github.com/zsimic/{name}` beats `gitlab.com/{owner}/{name}`
        placed = {repo: self.folder_of(repo) for repo in named or spelled}
        candidates: dict[Repo, Path | None] = {}
        checkouts: dict[Path, Repo] = {}
        for rule in self.config.rules:
            named_folder = rule.on_disk(rule.root.joinpath(*parts))
            for folder in (named_folder, *rule.spellings(named_folder), *(rule.checkouts_named(parts) if search else ())):
                if segments := rule.repo_at(folder):
                    repo = Repo(segments[0], segments[1:])
                    if folder == named_folder:
                        candidates.setdefault(repo, folder)

                    there = self.repo_there(folder)
                    if there and there == repo and (not named or repo in placed):
                        checkouts[folder] = there

        for repo, place in placed.items():  # `zsimic/mgit`, that a more specific rule places in `~/github/mgit`
            if place and (there := self.repo_there(place)) and there == repo:
                checkouts[place] = there

        if len(set(checkouts.values())) > 1:
            raise ambiguous("checkouts", arg.name, checkouts)

        if not named:
            placed.update((repo, folder) for repo, folder in candidates.items() if repo not in placed)

        return placed, checkouts

    def loose_match(self, name: str) -> Path | CheckoutsFolder | None:
        """What `name` names, in all the rules' folders: a checkout (`pickl`: `~/src/me/pickley`), or a folder above checkouts
        (`astral`: `~/src/astral-sh`). An exact name beats a partial one, then a checkout beats a folder. Several: an
        error listing them.
        """
        roots = [root for root in self.config.roots() if root.is_dir()]
        checkouts = {path: root for root in roots for path in self.config.layout_checkouts(root)}
        folders = {folder for path, root in checkouts.items() for folder in path.parents if root in folder.parents}
        for exact in (True, False):
            named = with_name(name, checkouts, exact)
            if exact:
                named.extend(path for path in self.of_one_repo(name) if path in checkouts and path not in named)

            if found := self.without_copies(named):
                if len(found) > 1:
                    raise ambiguous("checkouts", name, found)

                return found[0]

            if folder := self.folder_named(name, folders, exact):
                return CheckoutsFolder(self.config, folder)

        return None

    def of_one_repo(self, name: str) -> list[Path]:
        """The checkouts of a repo called `name` that has its own rule: its folder can have any name (`~/dots` for `me/dotfiles`)"""
        rules = [(rule, repo) for rule in self.config.rules if rule.is_for_one_repo and (repo := rule.repo_named(name))]
        folders = [(rule.on_disk(Path(*rule.folder_parts)), repo) for rule, repo in rules]
        return [folder for folder, repo in folders if self.repo_there(folder) == repo]

    @staticmethod
    def folder_named(name: str, folders: Iterable[Path], exact: bool) -> Path | None:
        """The one of `folders` that `name` names. Several: an error listing them"""
        found = topmost(with_name(name, folders, exact))
        if len(found) > 1:
            raise ambiguous("folders", name, found)

        return found[0] if found else None

    def without_copies(self, checkouts: list[Path]) -> list[Path]:
        """`checkouts`, or only one when they're all of the same repo: the one in its place, or any if none is. Unless some are
        linked worktrees, each its own place to go to, or in the same place but for its case.
        """
        if len({str(path).casefold() for path in checkouts}) < max(2, len(checkouts)):
            return checkouts

        first = self.repo_there(checkouts[0])  # Another repo ends it: one letter can match hundreds of checkouts, a git call each
        if not first or any(self.repo_there(path) != first for path in checkouts[1:]):
            return checkouts

        place = self.folder_of(first)
        if place in checkouts:
            return [place]

        return checkouts if any((path / ".git").is_file() for path in checkouts) else checkouts[:1]

    def place_of(self, checkout: Path) -> CloneTarget | None:
        """Where the repo of `checkout` goes: elsewhere when it's misplaced. None when the rules can't tell, or for a linked
        worktree, that isn't where they say on purpose
        """
        repo = None if (checkout / ".git").is_file() else self.repo_there(checkout)
        if not repo or not self.folder_of(repo):
            return None

        return self.place_for(repo, [checkout])

    def spelled(self, parts: list[str]) -> list[Repo]:
        """The repos of path `parts` that a rule's pattern matches, one per host at most (no telling which for `{host}/...`)"""
        hosts = dict.fromkeys(rule.segments[0] for rule in self.config.rules if "{" not in rule.segments[0])
        return [Repo(host, parts) for host in hosts if self.config.matching([host, *parts], whole=True)]

    def owner_named(self, repo: Repo) -> bool:
        """Whether a rule is for the repos of that very owner, on that host"""
        return any(rule.names_owner for rule in self.config.matching([repo.host, *repo.path.split("/")], whole=True))

    def folder_of(self, repo: Repo) -> Path | None:
        """Where the rules place `repo`, if they can tell (the command of its placeholder consulted, if it has one)"""
        try:
            return self.config.place([repo.host, *repo.path.split("/")], whole=True).folder

        except MgitError:
            return None

    def repo_there(self, folder: Path) -> Repo | None:
        """The repo the checkout in `folder` is of, if there's one, with a valid `origin`"""
        return self.config.checkout_repo(folder) if (folder / ".git").exists() else None

    def one_repo(self, arg: BaseName | ShortName, candidates: dict[Repo, Path | None], checkouts: dict[Path, Repo], offline: bool) -> Repo:
        """The repo `arg` stands for, one of `candidates` (with the folder each would go to)

        `checkouts` first, no network: they say which. Else the one that's there, see `only_one_there()`. `offline`: no host is
        asked, the only candidate is the repo, several are an error.
        """
        if checkouts:
            return next(iter(checkouts.values()))  # All of the same one

        if not candidates:
            raise self.no_rule(arg)

        if isinstance(arg, BaseName) and not arg.is_worth_asking:
            raise CulpritError(
                "Not asking hosts for ", f"'{clipped(arg.name)}'", ", it's too short, or long: try `owner/name`, or its full URL"
            )

        if offline:
            if len(candidates) > 1:
                urls = sorted(f"https://{repo}" for repo in candidates)
                raise ShortNameError(f"{len(urls)} possible repos", arg.name, "not checked, pick one", urls)

            return next(iter(candidates))

        if repo := self.only_one_there(arg.name, candidates):
            return repo

        raise ShortNameError("No repo", arg.name, "none of these answer", sorted(f"https://{repo}" for repo in candidates))

    def only_one_there(self, name: str, candidates: dict[Repo, Path | None]) -> Repo | None:
        """The one of `candidates` that is there, if any. Several are an error listing them, and so is a host that can't be
        reached: it could have that repo too. Those the rules place in the very folder they come with are asked first, the
        others (placed elsewhere, by a more specific rule or a fallback one) only when none of these answer.
        """
        git = Git(Path.cwd())

        with ThreadPoolExecutor(max_workers=8) as executor:

            def answering(repos: list[Repo]) -> set[Repo]:
                urls = [self.config.host(repo.host).fetch_url(repo) for repo in repos]
                answers = dict(zip(repos, executor.map(lambda url: is_there(git, url), urls), strict=True))
                there = {repo for repo, (ok, _) in answers.items() if ok}
                unclear = {repo.host: why for repo, (_, why) in answers.items() if why}
                if unclear and len(there) < 2:  # Two are too many already, whatever the others say
                    raise UnreachableError(name, unclear, there)

                return there

            placed = dict(zip(candidates, executor.map(lambda r: self.folder_of(r) == candidates[r], candidates), strict=True))
            there = [repo for repo, ok in placed.items() if ok]
            found = answering(there) or answering([repo for repo, ok in placed.items() if not ok])

        if len(found) > 1:
            raise ambiguous("repos", name, [f"https://{repo}" for repo in found])

        return next(iter(found), None)

    def linked(self, link: Link) -> CloneTarget:
        """Where the repo of `link` goes. When it's clear where the repo ends, a rule matching only its start won't do"""
        segments, whole = self.config.repo_segments(link)
        return self.placed(segments, whole=whole)

    def placed(self, segments: list[str], checkouts: Iterable[Path] = (), whole=False) -> CloneTarget:
        """Where the rules place `segments`, see `MgitConfig.place()`. There under several spellings: an error listing them"""
        placement = self.config.place(segments, whole)
        spellings = placement.rule.spellings(placement.folder)
        if len(spellings) > 1:
            raise ambiguous("folders", placement.repo.path, spellings)

        return self.target(placement, checkouts)

    def target(self, placement: Placement, checkouts: Iterable[Path] = ()) -> CloneTarget:
        """`checkouts`: those of that repo already known, wherever they are"""
        target = CloneTarget(self.config, placement, self.config.host(placement.repo.host).fetch_url(placement.repo))
        target.misplaced = [path for path in checkouts if path != target.folder]
        return target

    def listed(self, text: str) -> CloneTarget:
        """Where the repo of a line of `mgit clone -` goes: a link's only"""
        if len(text.split()) > 1:
            raise CulpritError("One link per line, not ", f"'{clipped(text, 80)}'")

        link = RepoArg.parse(text)
        if not isinstance(link, Link):
            raise CulpritError(f"A list takes only links, not {link.kind}: ", f"'{clipped(text)}'")

        target = self.linked(link)
        if target.problem:
            raise MgitError(f"{target.repo}: {short_path(target.folder)}  {target.problem}")

        return target

    def audit(self, folder: Path | None) -> FolderAudit:
        """`mgit upkeep audit-clones`: a checkout, or a folder of them, see `target_folder()` for the default"""
        folder = self.config.on_disk(target_folder(folder))
        checkout = folder if Checkout.is_checkout(folder) else None  # One checkout: judged within its folder
        folder = folder.parent if checkout else folder
        rules = self.config.covering(folder)
        if not rules:
            raise CulpritError(f"No rule in {short_path(self.config.path)} places checkouts in ", folder)

        return FolderAudit(self.config, folder, rules, only=checkout)

    def audit_all(self) -> list[FolderAudit]:
        """`mgit upkeep audit-clones --all`: every folder the rules place checkouts in, each with the rules it's audited against"""
        return [FolderAudit(self.config, root, self.config.covering(root)) for root in self.config.roots()]


def remove_empty(folders: list[Path]):
    """Remove `folders` (outermost first), the innermost first, leaving any that isn't empty"""
    for path in reversed(folders):
        with contextlib.suppress(OSError):
            path.rmdir()


class CheckoutsFolder:
    """A folder of checkouts a short name names, a level of a rule's folder above them (`astral-sh`: `~/src/astral-sh`,
    with `~/src/{owner}/{name}`), with the checkouts in it
    """

    def __init__(self, config: MgitConfig, folder: Path):
        self.config = config
        self.folder = folder
        self.checkouts = config.layout_checkouts(folder)

    @property
    def only_checkout(self) -> Path | None:
        """The one in it, unless there are several"""
        return self.checkouts[0] if len(self.checkouts) == 1 else None

    def repos(self) -> dict[Path, Repo | None]:
        """The repo each checkout is of, a git call each (`None`: no valid `origin`)"""
        return {path: self.config.checkout_repo(path) for path in self.checkouts}


class CloneTarget:
    """Where a link's repo goes, and what is there now"""

    def __init__(self, config: MgitConfig, placement: Placement, url: str):
        self.config = config
        self.placement = placement
        self.repo = placement.repo
        self.rule = placement.rule
        self.folder = placement.folder
        self.url = url
        self.cloned = False
        self.problem: str | None = None  # Why the repo can't go in `folder`
        self.misplaced: list[Path] = []  # Checkouts of the repo that a short name found elsewhere
        self._inspect()

    def _inspect(self):
        if not self.folder.exists():
            self.problem = self._blocked()
            return

        if not (self.folder / ".git").exists():
            self.problem = "already there, and not a git checkout"
            return

        url = self.config.remote_url(self.folder)
        if url is None:
            self.problem = "already there, a checkout with no origin"
            return

        try:
            origin = self.config.origin_repo(url)

        except MgitError:
            origin = None

        if origin and origin == self.repo:
            self.cloned = True
            self.repo = origin  # As it was cloned, its case can differ
            self.url = self.config.host(origin.host).fetch_url(origin)

        else:
            self.problem = f"already there, a checkout of {origin or url}"

    def _blocked(self) -> str | None:
        """Why `folder`, not there, can't be created: a file is in the way, or it would be inside another repo's checkout
        (`~/ws/ha`, with `~/ws/{name}` and `~/ws/ha/{name}`). Only below the rules' roots: those can be in a checkout.
        """
        roots = self.config.roots()
        for parent in self.folder.parents:
            if parent.is_file():
                return f"can't be created, {short_path(parent)} is a file"

            if (parent / ".git").exists() and any(root in parent.parents for root in roots):
                return f"would be inside {short_path(parent)}, a checkout"

        return None

    def check(self):
        """An error when the repo can't go in `folder`"""
        if self.problem:
            raise MgitError(f"{short_path(self.folder)}  {self.problem}")

    @property
    def clone_args(self) -> tuple[str, ...]:
        """The `git clone` that `clone()` runs, from the parent folder (shown by `mgit clone --dry-run`)"""
        return "clone", "--quiet", "--", self.url, str(self.folder)

    @property
    def push_url(self) -> str | None:
        """The push URL its host declares, set after cloning unless git already pushes there (`pushInsteadOf`...)"""
        return self.config.host(self.repo.host).push_url(self.repo)

    def clone(self) -> GitRun:
        """`git clone <url> <folder>`, nothing more (see docs/clone.md#behavior-to-keep): the parent folders it needs are
        created, and removed again when the clone fails (git removes the folder itself). A push URL the host declares is
        set as `mgit upkeep fix-origin` would, so that `audit-clones` finds the new checkout ok.
        """
        created = [path for path in reversed(self.folder.parents) if not path.exists()]  # Outermost first
        try:
            self.folder.parent.mkdir(parents=True, exist_ok=True)

        except OSError as e:
            remove_empty(created)
            raise MgitError(f"Can't create {short_path(self.folder.parent)}: {e.strerror}") from None

        try:
            run = Git(self.folder.parent).run(*self.clone_args)

        except BaseException:  # Interrupted (Ctrl-C), or git wanted to ask something
            remove_empty(created)
            raise

        if not run.ok:
            remove_empty(created)
            return run

        self.cloned = True
        repair = OriginRepair.needed(self.folder, self.config.host(self.repo.host), self.repo, self.url)
        push = OriginRepair(self.folder, None, repair.push, repair.pushurl) if repair and repair.push else None  # Fetch: as cloned
        if push and (why := push.run()):
            LOG.warning("%s: cloned, but its push URL isn't set: %s", short_path(self.folder), why)

        return run

    def clone_or_fail(self):
        """`clone()`, a failure being an error, with git's whole message"""
        run = self.clone()
        if not run.ok:
            raise MgitError(f"{short_path(self.folder)}  not cloned: {run.error}\n{run.detail or ''}".strip())


class RefusedLinks(MgitError):
    """What's wrong with the lines of `mgit clone -`, nothing cloned then: each problem, with the numbers of its lines"""

    shown = 5  # Line numbers at most, for one problem: a code search gives a link per file

    def __init__(self, problems: list[tuple[MgitError, list[int]]]):
        ordered = sorted(((sorted(lines), problem) for problem, lines in problems), key=lambda item: (item[0], item[1].message))
        self.problems = [(self.where(lines), problem) for lines, problem in ordered]
        self.hint = f"{plural(len(ordered), 'problem')}, nothing cloned"
        super().__init__("\n".join([*(f"{where}: {problem}" for where, problem in self.problems), self.hint]))

    @classmethod
    def where(cls, lines: list[int]) -> str:
        """`line 3`, `lines 3, 7`"""
        more = f" + {len(lines) - cls.shown} more" if len(lines) > cls.shown else ""
        return f"line{'s' if len(lines) > 1 else ''} {', '.join(map(str, lines[: cls.shown]))}{more}"


@dataclass(frozen=True)
class CloneFailure:
    """Why a repo of a list wasn't cloned"""

    why: str  # In a few words, for its row
    detail: str  # git's whole message

    def __str__(self):
        return self.why if self.why == self.detail else f"{self.why}\n{self.detail}"


class ListedRepo:
    """A repo of a `CloneList`: the lines with a link to it, where it goes, and what came of it"""

    def __init__(self, target: CloneTarget):
        self.target = target
        self.lines: list[int] = []
        self.was_there = target.cloned
        self.running = False
        self.failure: CloneFailure | None = None

    def __repr__(self):
        return f"ListedRepo({self.target.repo})"

    @property
    def is_done(self) -> bool:
        return self.target.cloned or self.failure is not None

    def clone(self) -> CloneFailure | None:
        """Runs in a worker thread. git wanting to ask something is a failure like any other: that's what a private repo, or
        one that isn't there, gives over https
        """
        self.running = True
        try:
            run = self.target.clone()

        except GitPrompted as e:
            run = e.run

        except MgitError as e:
            return CloneFailure(e.message, e.message)

        finally:
            self.running = False

        if run.ok:
            return None

        why = "needs credentials: private, or not there" if run.wants_credentials else run.error
        return CloneFailure(why or "", run.detail or "")


class CloneList:
    """`mgit clone -`: the repos that links, one per line, point to. All checked first (`check()`), then cloned side by side
    (`clone()`), see docs/clone-many.md
    """

    def __init__(self, cloner: Cloner, text: str):
        self.cloner = cloner
        lines = ((number, line.strip()) for number, line in enumerate(text.split("\n"), start=1))
        self.links = [(number, line) for number, line in lines if line and not line.startswith("#")]
        self.repos: list[ListedRepo] = []  # Once checked, in the order given, each once
        self._spellings: dict[str, Path] = {}  # By folder with its case ignored, see `_spelled()`

    def __repr__(self):
        return f"CloneList({len(self.links)} links)"

    @property
    def failed(self) -> list[ListedRepo]:
        return [repo for repo in self.repos if repo.failure]

    @property
    def missing(self) -> list[ListedRepo]:
        """Those still to clone"""
        return [repo for repo in self.repos if not repo.is_done]

    def check(self, workers=8):
        """Find where each repo goes, `workers` at a time: a placeholder's command can be slow. Anything wrong with any line
        raises `RefusedLinks`, telling all of it.
        """

        def look_at(link: tuple[int, str]) -> CloneTarget | MgitError:
            try:
                return self.cloner.listed(link[1])

            except MgitError as e:
                return e

        found = dict(in_parallel(look_at, self.links, workers))
        refused: dict[str, tuple[MgitError, list[int]]] = {}  # By message: the same problem is told once, with all its lines
        repos: dict[Repo, ListedRepo] = {}
        for index, (number, _) in enumerate(self.links):
            result = found[index]
            if isinstance(result, MgitError):
                refused.setdefault(result.message, (result, []))[1].append(number)

            else:
                repos.setdefault(result.repo, ListedRepo(result)).lines.append(number)

        self.repos = list(repos.values())
        problems = [*refused.values(), *self._collisions()]
        if problems:
            raise RefusedLinks(problems)

    def _spelled(self, folder: Path, root: Path) -> Path:
        """`folder`, under `root`, its levels as the first repo going there spells them: one folder per owner, whatever the
        case, as when cloning one by one (see `CloneRule.on_disk()`)
        """
        if folder == root:
            return folder

        folder = self._spelled(folder.parent, root) / folder.name
        return self._spellings.setdefault(str(folder).casefold(), folder)

    def _collisions(self) -> list[tuple[MgitError, list[int]]]:
        """Repos to clone in the same folder, or in one another: each problem, with its lines. Case is ignored, as macOS does"""
        problems: list[tuple[MgitError, list[int]]] = []
        folders: dict[tuple[str, ...], ListedRepo] = {}
        for repo in self.missing:
            target = repo.target
            target.folder = self._spelled(target.folder, target.rule.root)
            other = folders.setdefault(tuple(part.casefold() for part in target.folder.parts), repo)
            if other is not repo:
                both = f"{other.target.repo} and {target.repo} would both go to {short_path(target.folder)}"
                problems.append((MgitError(both), other.lines + repo.lines))

        for parts, repo in folders.items():
            for depth in range(1, len(parts)):
                if outer := folders.get(parts[:depth]):
                    where = f"{short_path(repo.target.folder)}, inside {outer.target.repo}'s {short_path(outer.target.folder)}"
                    problems.append((MgitError(f"{repo.target.repo} would go to {where}"), outer.lines + repo.lines))

        return problems

    def clone(self, workers: int):
        """Clone those `missing`, `workers` at a time, a failure stopping none of the others (Ctrl-C stops them all)

        The parent folders are all created first, those left empty removed at the end: a clone failing would else remove one
        that another is about to use.
        """
        missing = self.missing
        created = sorted({folder for repo in missing for folder in repo.target.folder.parents if not folder.exists()})  # Outermost first
        try:
            for folder in created:
                with contextlib.suppress(OSError):  # `CloneTarget.clone()` tries again, and says why
                    folder.mkdir(exist_ok=True)

            for index, failure in in_parallel(ListedRepo.clone, missing, workers):
                missing[index].failure = failure

        finally:
            remove_empty(created)


def rename_note(answers: bool | None, same: list[Repo]) -> str:
    """` (still answers, ...)`: what the rename check saw of an origin no rule matches, for `mgit upkeep audit-clones`"""
    if answers is None:
        return ""

    if not answers:
        return " (doesn't answer)"

    if same:
        return f" (still answers, as {' and '.join(map(repr, same))} do: can't tell)"

    return " (still answers, under a name its folder doesn't give)"


class Verdict(enum.Enum):
    """What `mgit upkeep audit-clones` makes of an entry of an audited folder, the worst first, see docs/audit.md"""

    # Label, plural label, severity, by who acts: `problem` (the rules can't tell where it goes), `manual` (they can, the
    # user acts: mgit moves and removes nothing), `fixable` (`mgit upkeep fix-origin` does it), `ok`
    NO_ORIGIN = ("no origin", "no origin", "problem")
    NO_RULE = ("origin matches no rule", "origin matches no rule", "problem")
    UNNAMED_FOLDER = ("rule needs a folder", "rule needs a folder", "problem")  # That `[folders]` doesn't name
    NOT_PLACEABLE = ("not placeable", "not placeable", "problem")
    MISPLACED = ("misplaced", "misplaced", "manual")
    DUPLICATE = ("duplicate", "duplicates", "manual")
    UNEXPECTED_FILE = ("unexpected file", "unexpected files", "manual")
    NOT_A_CHECKOUT = ("folder not a checkout", "folders not checkouts", "manual")
    NOT_CANONICAL = ("origin not canonical", "origin not canonical", "fixable")
    OK = ("ok", "ok", "ok")

    def __init__(self, label: str, plural: str, severity: str):
        self.label = label
        self.plural = plural
        self.severity = severity


class AuditEntry:
    """A checkout, file or folder found in an audited folder, and its verdict"""

    def __init__(self, path: Path, verdict: Verdict, detail: str | None = None, checkout=False):
        self.path = path
        self.verdict = verdict
        self.detail = detail  # Where it goes, what its origin is, why it can't be placed...
        self.checkout = checkout
        self.placement: Placement | None = None  # Where its `origin` says it goes, when the rules can tell
        self.repair: OriginRepair | None = None  # When its `origin` isn't canonical
        self.failure: NoKnownValue | None = None  # Not placeable since the command of a placeholder failed
        self.local_work: list[str] | None = None  # Misplaced, or no rule: what only this checkout has (empty: nothing)
        self.repo: Repo | None = None  # The repo its `origin` names (once resolved, renamed), when it could be read
        self.url: str | None = None  # Not placed: its repo's canonical clone URL, else its `origin` as is
        self.answers: bool | None = None  # No rule matching its `origin`: whether that URL still answers, when checked
        self.lookalikes: list[Repo] = []  # No rule matching its `origin`: the repos its folder gives serving the same refs
        self.root: str | None = None  # Its first commit (the smallest, when several), telling its history apart
        self.shares: list[str] = []  # Other checkouts with the same first commit, but another repo: forks, copies, renamed?

    @property
    def noncanonical(self) -> bool:
        return self.repair is not None


class FolderAudit:
    """`mgit upkeep audit-clones`: how far what's in `folder` is from what the rules would clone there

    Walks the levels of the rules' folders: a checkout anywhere is judged by its origin, a file or a folder that can't be
    a level of the layout is reported, and looked into once (for checkouts in it), never deeper.
    """

    def __init__(self, config: MgitConfig, folder: Path, rules: list[CloneRule], only: Path | None = None):
        self.config = config
        self.folder = folder
        self.only = only  # Just this checkout in `folder`
        self.rules = rules
        self.entries: list[AuditEntry] = []  # As they're judged during `scan()`, sorted by path once it's done
        self.checkouts: int | None = None  # How many checkouts `scan()` found, once it has walked `folder`
        self._doing: dict[Path, str] = {}  # What's being done for each checkout being judged, see `activity()`
        self._lock = threading.Lock()

    def __repr__(self):
        return f"FolderAudit({short_path(self.target)})"

    @property
    def target(self) -> Path:
        """What is audited: `folder`, or the one checkout in it"""
        return self.only or self.folder

    def scan(self, workers=8) -> FolderAudit:
        """Find and judge every entry, checkouts looked at `workers` at a time"""
        checkouts = [self.only] if self.only else self._find_checkouts() if self.folder.is_dir() else []
        self.checkouts = len(checkouts)
        with ThreadPoolExecutor(max_workers=workers) as executor:
            for entry in executor.map(self._checkout_entry, checkouts):
                self.entries.append(entry)

        self.entries.sort(key=lambda entry: entry.path)
        self._relate()
        return self

    def activity(self) -> list[tuple[str, str]]:
        """While `scan()` runs: the checkouts being judged (relative to `folder`), and what for, by name"""
        with self._lock:
            doing = list(self._doing.items())

        return sorted((str(path.relative_to(self.folder)), what) for path, what in doing)

    def _step(self, path: Path, what: str | None):
        with self._lock:
            if what:
                self._doing[path] = what

            else:
                self._doing.pop(path, None)

    def repaired(self, dry_run: bool, workers=8) -> Iterator[tuple[AuditEntry, OriginRepair, str | None]]:
        """Each entry needing a repair (`scan()` ran), in order, its repair, and why it wasn't done: `None` when done (to
        do, `dry_run`)
        """
        repairs = [(entry, repair) for entry in self.entries if (repair := entry.repair)]
        with ThreadPoolExecutor(max_workers=workers) as executor:
            problems = executor.map(lambda pair: None if dry_run else pair[1].run(), repairs)
            yield from ((entry, repair, problem) for (entry, repair), problem in zip(repairs, problems, strict=True))

    def _find_checkouts(self) -> list[Path]:
        """The checkouts along the rules' folders, and those one level into the folders off the layout (where they'd be,
        misplaced), sorted. What else is there goes in `entries`.
        """
        layout = Layout(self.folder, self.rules)
        checkouts = list(layout.checkouts)
        for path in layout.others:
            is_folder = path.is_dir()
            self.entries.append(AuditEntry(path, Verdict.NOT_A_CHECKOUT if is_folder else Verdict.UNEXPECTED_FILE))
            if is_folder and not path.name.startswith("."):
                checkouts.extend(sub for sub in path.iterdir() if sub.is_dir() and (sub / ".git").exists())

        return sorted(checkouts)

    def _checkout_entry(self, path: Path) -> AuditEntry:
        """Runs in a worker thread: where the origin of the checkout at `path` says it should be"""
        try:
            entry = self._judged(path)
            if not self.only:  # Its first commit tells what's related to it, see `_relate()`
                self._step(path, "reading its history")
                roots = Git(path).run("rev-list", "--max-parents=0", "HEAD")
                entry.root = min(roots.output.split(), default=None) if roots.ok else None

            return entry

        finally:
            self._step(path, None)

    def _relate(self):
        """Once all are judged: duplicates (checkouts of the same repo, the one in its place kept, else the first), and
        checkouts of different repos sharing their history (same first commit): forks, copies, or a rename gone unseen
        """
        clones = [entry for entry in self.entries if entry.checkout and (entry.path / ".git").is_dir()]  # Not worktrees
        copies: dict[Repo, list[AuditEntry]] = {}
        for entry in clones:
            if entry.repo:
                copies.setdefault(entry.repo, []).append(entry)

        for same in copies.values():
            kept = next((entry for entry in same if entry.verdict in (Verdict.OK, Verdict.NOT_CANONICAL)), same[0])
            for entry in same:
                if entry is not kept:
                    entry.verdict, entry.detail = Verdict.DUPLICATE, f"of {kept.path.relative_to(self.folder)}"
                    entry.local_work = LocalWork.lost(entry.path) if entry.local_work is None else entry.local_work

        histories: dict[str, list[AuditEntry]] = {}
        for entry in clones:
            if entry.root and entry.verdict is not Verdict.DUPLICATE:
                histories.setdefault(entry.root, []).append(entry)

        for related in histories.values():
            for entry in related:
                others = (other for other in related if other is not entry and (other.repo is None or other.repo != entry.repo))
                entry.shares = [str(other.path.relative_to(self.folder)) for other in others]

    def _renamed(self, path: Path, segments: list[str], url: str) -> tuple[bool | None, list[Repo]]:
        """Runs in a worker thread: whether `url`, the origin (`segments`) of the checkout at `path` that no rule matches,
        still answers (`None` when not checked: no candidate), and the candidates serving the very same refs

        The rules read back from `path` give the candidates, on the same host: the one serving the very same refs as `url`
        is the repo, renamed (forges keep serving a renamed repo under its old name). Only when exactly one does.
        """
        candidates = {tuple(repo) for rule in self.config.rules if (repo := rule.repo_at(path)) and repo[0] == segments[0]}
        if not candidates:
            return None, []

        git = Git(path)
        refs = remote_refs(git, url)
        if not refs:
            return False, []

        host = self.config.host(segments[0])
        repos = [Repo(repo[0], list(repo[1:])) for repo in candidates]
        return True, sorted((repo for repo in repos if remote_refs(git, host.fetch_url(repo)) == refs), key=repr)

    def _judged(self, path: Path) -> AuditEntry:
        self._step(path, "reading its origin")
        url = self.config.remote_url(path)
        if url is None:
            return AuditEntry(path, Verdict.NO_ORIGIN, checkout=True)

        try:
            segments = self.config.unaliased(Link.with_host(url).segments)

        except MgitError:
            entry = AuditEntry(path, Verdict.NO_RULE, url, checkout=True)
            entry.url = url
            return entry

        renamed = None
        matching = self.config.matching(segments, whole=True)
        if not matching and not self.config.matching(segments, whole=True, rules=self.config.unused_rules):
            self._step(path, "checking for a rename")
            answers, same = self._renamed(path, segments, url)
            if len(same) != 1:
                self._step(path, "looking for local work")
                entry = AuditEntry(path, Verdict.NO_RULE, f"{'/'.join(segments)}{rename_note(answers, same)}", checkout=True)
                entry.local_work = LocalWork.lost(path)
                entry.repo = Repo(segments[0], segments[1:])
                entry.url = self.config.host(entry.repo.host).fetch_url(entry.repo)
                entry.answers, entry.lookalikes = answers, same
                return entry

            renamed = same[0]
            segments = [renamed.host, *renamed.path.split("/")]
            matching = self.config.matching(segments, whole=True)

        command = matching[0].command if matching else None
        self._step(path, f"looking up its {command.name}" if command else "placing it")
        try:
            placement = self.config.place(segments, whole=True)

        except MgitError as e:
            if isinstance(e, UnnamedFolderError):
                entry = AuditEntry(path, Verdict.UNNAMED_FOLDER, e.needed, checkout=True)

            else:
                entry = AuditEntry(path, Verdict.NOT_PLACEABLE, str(e), checkout=True)
                entry.failure = e if isinstance(e, NoKnownValue) and e.failed else None

            entry.repo = Repo(segments[0], segments[1:])
            entry.url = self.config.host(entry.repo.host).fetch_url(entry.repo)
            return entry

        repo, folder = Repo(segments[0], segments[1:]), placement.folder  # Any case will do in `origin`: not `placement.repo`
        repair = OriginRepair.needed(path, self.config.host(repo.host), repo, url)
        notes = [f"renamed {repo}"] if renamed else []
        if placement.note:
            notes.append(placement.note)

        why = f" ({', '.join(notes)})" if notes else ""
        if folder != path:
            self._step(path, "looking for local work")
            entry = AuditEntry(path, Verdict.MISPLACED, f"-> {short_path(folder)}{why}", checkout=True)
            entry.local_work = LocalWork.lost(path)

        else:
            entry = AuditEntry(path, Verdict.NOT_CANONICAL if repair else Verdict.OK, why.strip() if renamed else None, checkout=True)

        entry.placement = placement
        entry.repo = repo
        entry.repair = repair
        return entry


class OriginRepair:
    """Setting a checkout's `origin` to its canonical URLs (`mgit upkeep fix-origin`), see docs/audit.md#fix-origin

    Each new URL must answer `git ls-remote` first, and `git remote get-url` must give them back after.
    """

    def __init__(self, path: Path, fetch: tuple[str, str] | None, push: tuple[str, str] | None, pushurl: bool):
        self.path = path
        self.fetch = fetch  # (current, canonical) fetch URL, when they differ
        self.push = push  # (current, canonical) push URL, when they differ and push is checked
        self.pushurl = pushurl  # Whether `remote.origin.pushurl` is set

    @classmethod
    def needed(cls, path: Path, host: Host, repo: Repo, url: str) -> OriginRepair | None:
        """Runs in a worker thread: the repair `origin` needs, if any (`url`: its current fetch URL)"""
        fetch = host.fetch_url(repo)
        fetch_fix = (url, fetch) if url != fetch else None
        push = host.push_url(repo)
        push_fix = None
        pushurl = False
        if push:
            git = Git(path)
            current = git.run("remote", "get-url", "--push", "origin").output
            pushurl = git.run("config", "--get", "remote.origin.pushurl").ok
            # Without a pushurl, changing the fetch URL can undo an already correct push destination.
            if current != push or (fetch_fix and not pushurl and fetch != push):
                push_fix = (current, push)

        return cls(path, fetch_fix, push_fix, pushurl) if fetch_fix or push_fix else None

    @property
    def commands(self) -> list[tuple[str, ...]]:
        """The git commands the repair runs: the push URL is only written when fixing the fetch URL won't do"""
        commands: list[tuple[str, ...]] = []
        if self.fetch:
            commands.append(("remote", "set-url", "origin", self.fetch[1]))

        if self.push and (self.pushurl or not self.fetch or self.push[1] != self.fetch[1]):
            commands.append(("remote", "set-url", "--push", "origin", self.push[1]))

        return commands

    def run(self) -> str | None:
        """Runs in a worker thread: the repair, `None` when done, else why it wasn't (nothing written then, unless said)"""
        git = Git(self.path)
        wanted = {fix[1] for fix in (self.fetch, self.push) if fix}
        for url in sorted(wanted):
            try:
                check = git.run("ls-remote", url, "HEAD")

            except GitPrompted:
                return f"{url} wants credentials"

            if not check.ok:
                return f"{url} doesn't answer: {check.error or check.exit_code}"

        for args in self.commands:
            run = git.run(*args)
            if not run.ok:
                return f"`git {' '.join(args)}` failed: {run.error}"

        fetch = git.run("remote", "get-url", "origin").output
        push = git.run("remote", "get-url", "--push", "origin").output
        if self.fetch and fetch != self.fetch[1]:
            return f"origin set, but git gives {fetch} back (an `insteadOf` rule?)"

        if self.push and push != self.push[1]:
            return f"push URL set, but git gives {push} back (a `pushInsteadOf` rule?)"

        return None
