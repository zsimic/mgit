"""`mgit clone`: from a pasted link to the folder its repo goes in, per the config file, see docs/clone.md

Anything unclear (no rule matching, two rules as specific, a placeholder with more than one possible value, a folder
holding another repo) is an error: guessing would put a checkout in the wrong place.
"""

from __future__ import annotations

import contextlib
import enum
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

from mgit.config import CloneRule, Host, Layout, link_segments, MgitConfig, NoKnownValue, Placement, RE_SHORT_NAME, Repo
from mgit.git import CulpritError, Git, GitPrompted, GitRun, LOG, MgitError, short_path
from mgit.model import Checkout, LocalWork, target_folder

if TYPE_CHECKING:
    from collections.abc import Iterator


def answers(git: Git, url: str) -> bool:
    """Runs in a worker thread: whether there is a repo at `url` (`git ls-remote <url> HEAD`, git never prompting)"""
    try:
        return git.run("ls-remote", url, "HEAD").ok

    except GitPrompted:
        return False


def remote_refs(git: Git, url: str) -> frozenset[str] | None:
    """Runs in a worker thread: the refs `url` serves (`git ls-remote`), `None` when it doesn't answer, or serves none"""
    try:
        run = git.run("ls-remote", url)

    except GitPrompted:
        return None

    return frozenset(run.output.splitlines()) if run.ok and run.output else None


class Cloner:
    """What links and short names mean, per the rules of `config`: where a repo goes, which checkout or folder a name finds"""

    def __init__(self, config: MgitConfig):
        self.config = config

    def resolve(self, text: str) -> CloneTarget | CheckoutsFolder:
        """Where the repo `text` points to goes: a link, or a short name (`web/kit`, `runez`), see `short_name()`; or the
        folder of checkouts it names, when it names no checkout (`astral-sh`, see `named_folder()`)
        """
        text = text.strip()
        if not RE_SHORT_NAME.fullmatch(text):
            if folder := self.named_folder(text):
                return CheckoutsFolder(self.config, folder)

            return self.target(self.config.place(self.config.unaliased(link_segments(text))))

        candidates, checkouts = self._short_name_lookup(text)
        if not checkouts and (folder := self.named_folder(text)):  # Checkouts first, then folders, no network for either
            return CheckoutsFolder(self.config, folder)

        return self.target(self.config.place(self.config.unaliased(self.short_name(text, candidates, checkouts)), whole=True))

    def named_folder(self, text: str) -> Path | None:
        """The folder of checkouts `text` names, when it's there: a level of a rule's folder above its checkouts, as a
        short name (`astral-sh`: `~/src/astral-sh` with `~/src/{owner}/{name}`) or a path. Several: an error listing them.
        """
        folders = {Path(os.path.expanduser(text)).absolute()}
        if RE_SHORT_NAME.fullmatch(text):
            folders.update(rule.root.joinpath(*text.strip("/").split("/")) for rule in self.config.rules)

        found = sorted(
            folder
            for folder in folders
            if folder.is_dir() and not (folder / ".git").exists() and any(rule.covers(folder) for rule in self.config.rules)
        )
        if len(found) > 1:
            listed = "".join(f"\n  {short_path(folder)}" for folder in found)
            raise MgitError(f"{len(found)} folders found for '{text}', pick one:{listed}")

        return found[0] if found else None

    def _short_name_lookup(self, name: str) -> tuple[dict[Repo, Path], dict[Path, Repo]]:
        """Each repo the rules would put at the short name `name` (with the folder it would go to), and the checkouts
        found there, by their origin (several repos: an error listing them)
        """
        parts = name.strip("/").split("/")
        if any(part in (".", "..") for part in parts):
            raise CulpritError(f"No rule in {short_path(self.config.path)} places a checkout at ", f"'{name}'")

        candidates: dict[Repo, Path] = {}
        folders: list[Path] = []  # Where a checkout of `name` could already be
        for rule in self.config.rules:
            folder = rule.root.joinpath(*parts)
            if segments := rule.repo_at(folder):
                candidates.setdefault(Repo(segments[0], segments[1:]), folder)
                folders.append(folder)

            folders.extend(rule.checkouts_named(parts))

        checkouts: dict[Path, Repo] = {}
        for folder in dict.fromkeys(folders):
            if (folder / ".git").exists() and (repo := self.config.checkout_repo(folder)):
                checkouts[folder] = repo

        if len(set(checkouts.values())) > 1:
            listed = "".join(f"\n  {short_path(folder)}" for folder in sorted(checkouts))
            raise MgitError(f"{len(checkouts)} checkouts found for '{name}', pick one:{listed}")

        return candidates, checkouts

    def named_checkout(self, text: str) -> Path | None:
        """The one checkout `text` names, when it's a short name finding one (see `short_name()`): `mgit info` judges it
        as it would its folder. None for a link, no checkout, or several of the same repo
        """
        text = text.strip()
        if not RE_SHORT_NAME.fullmatch(text):
            return None

        checkouts = self._short_name_lookup(text)[1]
        return next(iter(checkouts)) if len(checkouts) == 1 else None

    def goes_to(self, repo: Repo, folder: Path) -> bool:
        """Whether the rules place `repo` in `folder` (a placeholder's command consulted, if declared)"""
        try:
            return self.config.place([repo.host, *repo.path.split("/")], whole=True).folder == folder

        except MgitError:
            return False

    def short_name(self, name: str, candidates: dict[Repo, Path], checkouts: dict[Path, Repo]) -> list[str]:
        """The repo a short name stands for: the folder it names under a rule's root (`psf/requests`: `~/src/psf/requests`)

        Checkouts first, no network: the one checkout in such a folder, levels above it left out found by looking
        (`requests`: `~/src/*/requests`), says which. Else the rules read back from the folder give the candidates: the
        one answering `git ls-remote` is the repo, among those the rules place in that very folder (not elsewhere, through
        a fallback rule), if any. Several, or none: an error listing them. `candidates` and `checkouts`: from
        `_short_name_lookup()`.
        """
        found = set(checkouts.values())
        if not found and not candidates:
            raise CulpritError(f"No rule in {short_path(self.config.path)} places a checkout at ", f"'{name}'", ", and no checkout found")

        if not found:
            git = Git(Path.cwd())

            with ThreadPoolExecutor(max_workers=8) as executor:
                there = [
                    repo
                    for repo, ok in zip(candidates, executor.map(lambda r: self.goes_to(r, candidates[r]), candidates), strict=True)
                    if ok
                ]
                candidates = {repo: candidates[repo] for repo in there} or candidates  # Those placed elsewhere: only if no other
                urls = [self.config.host(repo.host).fetch_url(repo) for repo in candidates]
                found = {repo for repo, ok in zip(candidates, executor.map(lambda url: answers(git, url), urls), strict=True) if ok}

        if len(found) == 1:
            repo = found.pop()
            return [repo.host, *repo.path.split("/")]

        listed = "".join(f"\n  https://{repo}" for repo in sorted(found or candidates, key=repr))
        if found:
            raise MgitError(f"{len(found)} repos found for '{name}', pick one:{listed}")

        raise MgitError(f"No repo found for '{name}', none of these answer:{listed}")

    def target(self, placement: Placement) -> CloneTarget:
        return CloneTarget(self.config, placement, self.config.host(placement.repo.host).fetch_url(placement.repo))

    def audit(self, folder: Path | None) -> FolderAudit:
        """`mgit upkeep audit-clones`: a checkout, or a folder of them, see `target_folder()` for the default"""
        folder = target_folder(folder)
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
    with `~/src/{owner}/{name}`), with the checkouts in it and the repo each is of (`None`: no valid `origin`)
    """

    def __init__(self, config: MgitConfig, folder: Path):
        self.folder = folder
        self.checkouts = {path: config.checkout_repo(path) for path in config.layout_checkouts(folder)}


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
        self._inspect()

    def _inspect(self):
        if not self.folder.exists():
            return

        if not (self.folder / ".git").exists():
            self.problem = "already there, and not a git checkout"
            return

        run = Git(self.folder).run("remote", "get-url", "origin")
        if not run.ok:
            self.problem = "already there, a checkout with no origin"
            return

        try:
            origin = self.config.origin_repo(run.output)

        except MgitError:
            origin = None

        if origin == self.repo:
            self.cloned = True

        else:
            self.problem = f"already there, a checkout of {origin or run.output}"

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
        self.folder.parent.mkdir(parents=True, exist_ok=True)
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
        self.failure: tuple[str, str] | None = None  # Not placeable since a placeholder's command failed: which, why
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
        run = Git(path).run("remote", "get-url", "origin")
        if not run.ok:
            return AuditEntry(path, Verdict.NO_ORIGIN, checkout=True)

        url = run.output
        try:
            segments = self.config.unaliased(link_segments(url))

        except MgitError:
            entry = AuditEntry(path, Verdict.NO_RULE, url, checkout=True)
            entry.url = url
            return entry

        renamed = None
        if not (matching := self.config.matching(segments, whole=True)):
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

        declared = matching[0].declared if matching else None
        self._step(path, f"looking up its {declared.name}" if declared and declared.command else "placing it")
        try:
            placement = self.config.place(segments, whole=True)

        except MgitError as e:
            entry = AuditEntry(path, Verdict.NOT_PLACEABLE, str(e), checkout=True)
            entry.failure = e.failure if isinstance(e, NoKnownValue) else None
            entry.repo = Repo(segments[0], segments[1:])
            entry.url = self.config.host(entry.repo.host).fetch_url(entry.repo)
            return entry

        repo, folder = placement.repo, placement.folder
        repair = OriginRepair.needed(path, self.config.host(repo.host), repo, url)
        notes = [f"renamed {repo}"] if renamed else []
        if placement.declared_source:
            notes.append(placement.declared_source)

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
            push_fix = (current, push) if current != push else None
            pushurl = git.run("config", "--get", "remote.origin.pushurl").ok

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
