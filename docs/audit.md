# Audit and repair

`mgit clone audit [folder]` changes nothing, like [`mgit info`](./clone.md): it shows how far a folder
of checkouts is from holding only what `mgit clone` would put there, the way to find (and fix by
hand) checkouts placed by hand or by another tool. With no folder, it audits every folder the rules
place checkouts in (`FolderAudit` in `clone.py`, `CloneConfig.audits()`).

It walks the levels of the rules' folders (`~/projects/{group}/{name}`: two), and gives each entry a
verdict, the worst first, colored by who acts: red when the rules can't tell where it goes,
orange when they can but it's up to the user (mgit moves and removes nothing), yellow when `repair`
does it:

| Verdict                  | For                                                                    |
|--------------------------|------------------------------------------------------------------------|
| no origin                | a checkout with no `origin` remote                                     |
| origin matches no rule   | an `origin` no rule matches, and isn't a [renamed](#renamed-repos) repo either |
| not placeable            | a declared placeholder with no known value fitting, two rules as specific |
| misplaced                | the `origin` resolves to another folder: with what's only in this checkout (see below) |
| duplicate                | a second checkout of the same repo (the one in its place is kept, else the first by path), with what's only in it (`safe to remove` when nothing); linked worktrees aren't duplicates |
| unexpected file          | a file anywhere in the layout (`.DS_Store` aside)                      |
| folder not a checkout    | a folder where a checkout should be, or that can't be a level of the layout: looked into once, for checkouts, never deeper |
| origin not canonical     | the `origin` isn't the host's [canonical](./config.md#hosts) URL (an alias host, ssh, no `.git`, a [renamed](#renamed-repos) repo's old name), or its push URL when one is declared; also counted for misplaced checkouts |
| ok                       | a checkout where its `origin` says it goes, through its clone URL       |

A checkout found above its expected level is judged by its origin like any other (misplaced, at
best).

Moving a checkout isn't safe in general (a `.venv` or `.tox` holds absolute paths, so do
worktrees, IDE settings...): removing it and cloning it again is, unless it holds work found nowhere
else. For each misplaced one (and duplicate, and origin matching no rule), `audit` says which
(`LocalWork.lost()` in `model.py`, as of the last fetch): `nothing local: safe to re-clone` (or `to
remove`), or `local work:` uncommitted changes (untracked files included, ignored ones aside),
stashes, unpushed commits (on no remote branch), other worktrees.

Declared placeholders get their values as for `info` (see [placeholders](./config.md#placeholders)):
their command runs once per checkout it hasn't answered for (a first audit takes a while, `cached =
true` makes the next ones quick); the checkouts it failed for are counted under "not placeable",
with the first failure.

The summary gives a line per verdict with the first names; `--list` gives a line per entry that
isn't ok, with what's wrong.

Checkouts of different repos with the same first commit (`git rev-list --max-parents=0 HEAD`, the
smallest when several) get a heads-up, `same history`: forks, copies, a repo renamed under a name
its rules don't tell apart. It's no verdict (the exit code ignores it), just a hint at what to
clean up; `--list` shows them, ok ones included:

```console
$ mgit clone audit ~/projects
~/projects  7 checkouts, 2 ok
  rule git.example.com/acme/{group}-{name} -> ~/projects/{group}/{name}
  no origin               1  web/none
  origin matches no rule  1  old/plato
  misplaced               1  web/ui-kit
  same history            2  web/kit, web/kit-fork
$ mgit clone audit ~/projects --list
...
  old/plato     origin matches no rule git.example.com/oldie/plato
  web/kit       ok, same history as web/kit-fork
  web/kit-fork  ok, same history as web/kit
  web/ui-kit    misplaced -> ~/projects/web-ui/kit
```

The exit code is 1 when anything isn't ok. Origins are read in parallel (`git remote get-url`,
8 at a time, with their first commit): a few seconds for a thousand checkouts, more with origins
no rule matches (each is checked for a rename, over the network). On a terminal, a live view shows
meanwhile how many are done, the verdicts so far, and what each checkout in flight waits on
(`AuditProgress` in `render.py`), erased once the report prints; `repair` shows it too, while
auditing.

## Renamed repos

Forges keep serving a renamed (or transferred) repo under its old name, so an old checkout's
`origin` can name it by a path no rule matches anymore (`oldie/plato`, now `acme/old-plato`). The
checkout's folder tells what it should be: the rules read backwards from `~/projects/old/plato`
give `git.example.com/acme/old-plato` and `git.example.com/acme/plato`, on the origin's host. A
candidate serving the very same refs as the old URL (`git ls-remote`: every branch and tag at the
same commit) is the same repo. When exactly one does, the origin is outdated, not unknown: `origin
not canonical (renamed git.example.com/acme/old-plato)`, or misplaced if that name goes to another
folder, and `repair` sets the new name. None, or more than one: `origin matches no rule`, mgit
doesn't guess, and says what it saw: the old URL `still answers, under a name its folder doesn't
give` (renamed to a name only the forge knows: `oldie/atlas`, now `acme/atlas-maps`, say), or
`doesn't answer` (deleted, or no access). These say whether they hold local work too, as
misplaced ones do (`nothing local: safe to remove`). No forge API: only the rules, and git.

## Repair

`mgit clone repair <folder>` (a checkout, or a folder of them, as `audit` takes) fixes the one
verdict that has a fix: `origin not canonical`, misplaced checkouts included. Nothing else moves:
a misplaced checkout stays where it is, for the user to move or remove. `-n` (`--dry-run`) shows
the git commands and runs none:

```console
$ mgit clone repair -n ~/github
mgit   $ git remote set-url origin https://github.com/zsimic/mgit.git  was git@github.com:zsimic/mgit.git
1 to repair; left as is: 1 misplaced (see `mgit clone audit --list`)
```

For each checkout (`OriginRepair` in `clone.py`, 8 at a time):

1. Each new URL must answer `git ls-remote <url> HEAD` (network, git never prompts): a URL that
   doesn't, or wants credentials, leaves the checkout untouched, said `not repaired`.
2. `git remote set-url origin <fetch>`, then `git remote set-url --push origin <push>` when a push
   URL is declared and fixing the fetch URL won't do (a `pushurl` already set, or another URL).
   With no push URL declared, push is left alone.
3. `git remote get-url` must give the canonical URLs back: an `insteadOf` rule rewriting them is
   reported, not taken for done.

The old URL is shown on each line, to revert by hand. The exit code is 1 when a repair failed.
This writes to the checkout's config, nothing else: git talks to the same repo, through the URL
the config declares, see [tune](./tune.md).
