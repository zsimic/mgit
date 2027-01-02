# Clone

See the [guide](../guide/clone.md) for usage and [config](./config.md) for placement. One argument keeps
an accidental `git clone <url> <folder>` invocation an error. It can be `-`, for
[a list of links](./clone-many.md).

The point of rules is per-owner placement. A fixed `<root>/<host>/<path>` layout like
`ghq get` adds unwanted levels, and cloning into the current directory leaves the user to
decide where every repo goes.

## What a `REPO` can be

`RepoArg.parse()` in `src/mgit/repo_arg.py` decides, for each command that takes a `REPO` and each line
of a list, from the text alone. It asks each kind of `RepoArg` whether the text looks like one, then the
first that does to `validate()` itself. What a name stands for comes [next](#names).

- **A repo comes first**: `src/other` is a short name even when there's such a folder, `./src/other` is
  the folder. Looking on disk to tell would make the same command mean different things in different
  places.
- **Strict on purpose**: names follow GitHub's limits. A repo's name also starts (after a dot or not:
  `.github`) and ends with a letter or digit, without `--`. GitHub allows others, but they're rare, and
  more likely typos. Whatever a short name can't say (a GitLab group with a dot, an odd owner), a full
  URL can. GitHub documents the owner's limits for
  [Enterprise](https://docs.github.com/en/enterprise-server@3.23/admin/managing-iam/iam-configuration-reference/username-considerations-for-external-authentication),
  those of a repo's name are only [collected by others](https://github.com/dead-claudia/github-limits).
- A valid `BaseName` isn't always `is_worth_asking` hosts for: a pasted token shouldn't be sent to each
  of them.
- An `origin`, and the aliases of the config, aren't typed: `Link.with_host()` only checks that they
  have a host.

## From a link to a checkout

`Link` normalizes HTTPS, SSH and bare host paths. That strips the port, query, fragment, GitLab's `/-/`
tail, a trailing `.git` and revision suffixes before `MgitConfig.unaliased()` replaces the longest alias
prefix. Add new link forms to `LINKS` in `tests/test_clone.py`.

Anything can be pasted: check `is_too_long()` before looking on disk for a path that was given, and show
it `clipped()` in errors. In a link, only the owner and the repo's name have to fit on disk.

A link needs a dotted host and a repo path. `CloneTarget._inspect()` compares the **whole** existing
origin via `origin_repo()`. A taken destination without a matching origin blocks cloning.

### Where the repo ends

An `origin` or a short name gives the **whole** repo path, so pass `whole=True` to `place()`: a
rule matching only its start would name another repo. `fix-origin` once proposed `group/sub` for a
GitLab checkout of `group/sub/repo`. For a link, `MgitConfig.repo_segments()` tells, from:

- **The link itself** (`Link.is_whole`): with a `.git`, over SSH, or going past the repo with `/-/`. Not
  a `.git` after `/tree/`, `/blob/`...: that's a folder in the repo (libgit2 has
  `tests/resources/testrepo.git`).
- **Its host**, once [unaliased](./config.md#hosts) (`RepoPaths`). On github.com, a repo is always
  `owner/name`. On gitlab.com, it's the whole path: a page has a `/-/`. Old links don't, so stop at
  `/tree/`, `/blob/`..., names that [no project can have](https://docs.gitlab.com/user/reserved_names/).
  Others, like `/issues/3`, can be a repo's path: no rule matches them, rather than a guess.

On other hosts nothing tells, and `place()` matches a **prefix**: such a link
[can name another repo](./todo.md#know-where-a-repo-ends-on-other-hosts).

## Case

Forges ignore case, so mgit does too, on any disk: `Repo` equality, patterns, and `CloneRule.on_disk()`
for folders. What's there wins, level by level: with `~/ext/psf/`, `PSF/black` goes in it. Else what's
literal in a rule is spelled as the rule does, and the rest as given, in the folder and the URL. An
existing checkout is shown as its `origin` spells it, and any case there is canonical.

`on_disk()` reads folder listings: on macOS, `Path.exists()` says yes to any case, and the checkout then
looked misplaced, "safe to re-clone". A case-sensitive disk can have both `psf/black` and `PSF/black`:
`Cloner.placed()` stops and lists them, and `audit-clones` reports a duplicate.

Nothing is lowercased: some hosts (sr.ht, git.kernel.org) only answer to the exact case. Two repos there
that differ only by case are taken for one.

## Names

`Cloner` has two ways to read one, and the help of a command says which it uses:

- **`REPO`: `find()`, by the rules only.** What else is cloned never changes the answer: `black` isn't
  `~/src/psf/black` because that's the only one here, and another repo on another machine.
- **`REPO|WORD`: `search()`**, then `find()` when nothing matches. For `info`, and `find-or-clone`,
  which says where to `cd`. So `clone black` and `find-or-clone black` can be two repos.

A base name can have a dot (`my.site`). With a `/` after it, it's a host.

### By the rules

**A base name** can be any of the repos of rules that need only that name (`CloneRule.repo_named()`).
`BaseName.is_worth_asking` keeps typos and pastes gone wrong from being asked for.

**`owner/name` is what the rules say**, disk only helps. It can be a repo's path, that a rule's pattern
matches (`Cloner.spelled()`), or a folder under a rule's root: only the latter works for layouts such
as `{group}/{name}` for `acme/{group}-{name}`.

- A rule for that very owner (`CloneRule.names_owner`) settles it: with `github.com/zsimic/{name}`,
  `zsimic/foo` is that repo, never one on another host. Rules for any owner don't tell hosts apart, all
  are candidates.
- A folder of checkouts never hides a repo the rules know.

Either way, that can leave several candidates:

- A checkout of one, where the rules place it or in the folder named, settles it with no network. One of
  another repo doesn't count.
- **Else, exactly one must be there** (`only_one_there()`), and all must answer clearly. The first one
  in the config doesn't win: nobody would know that there was another. Those that the rules place in
  another folder than the one named are asked only if none of the others is there.

Asking is `git ls-remote <url> HEAD`. `RE_NO_REPO` has the clear ways to say no, anything else counts as
unreachable, and is an error: that host could have the repo. Over https, forges ask for credentials
rather than tell a private repo from a missing one: that's a no. `clone -n` asks no remote, several
candidates are an error.

[Reports](./report.md) use `checkout_of()`: by the rules, and no remote is asked. They never clone, a
repo that isn't there is an error saying where it would be.

### Search

`loose_match()` looks among the folder names of checkouts, and of the folders above them, and the repo's
name when it has its own rule (`~/dots` for `me/dotfiles`). An exact name beats a partial one, then a
checkout beats a folder: `pi` finds `pypa/pip`, never all of `anthropics/`. Any local match, even
several, and no remote is asked. `sub/tool` also finds `~/src/group/sub/tool`, by the end of its folder.

`find-or-clone` and `info` find the same, except that the former takes a folder of checkouts with only
one in it for that checkout: most owners in `~/ext/{owner}/{name}` have a single repo there.

**`find-or-clone` goes where the repo should be.** A misplaced checkout only tells which repo its name
means (`Cloner.destination()`): it's cloned in its place, with a warning, and the misplaced one is left
for `audit-clones` to report as a duplicate. It still goes to a checkout the rules can't place (no
`origin`, say), and to a linked worktree, that is elsewhere on purpose.

`info` shows the misplaced checkout instead, but only finds it by its folder's name: with `owner/name`,
it says the repo isn't cloned. Neither finds a checkout with no `origin` by `owner/name`.

`info` on an actual checkout (including a unique named checkout) runs a single-entry
[audit](./audit.md) within a configured layout. A link instead shows the target inspection.
That difference explains why an existing checkout with a noncanonical URL can fail `info`
by path and succeed by link.

## Behavior to keep

- Ordinary full clone, no depth or filter. On failure remove only empty parents created for it.
  A failed follow-up push URL setup warns and leaves the clone in place.
- A checkout that's already there is left alone, however old it is: it can hold work in progress.
  `--pull` is for coding agents, who would read old code without noticing. It's `mgit pull` on that
  folder, with the same [refusals](./safety.md#pull) and exit code. A fetch wouldn't do, the files stay
  as they were.
- `find-or-clone` reserves stdout for the path. All the rest goes to stderr, for the
  [shell function](../guide/clone.md#cd-there-in-one-go).
- `find-or-clone` doesn't fetch, the function does so once it's in the folder. After a Ctrl-C during
  `folder=$(mgit ...)`, zsh drops the rest of the function, even if mgit printed the folder and exited
  with 0: one couldn't skip a slow fetch and still get there.
- No forge API in the cloner. Git can contact remotes, and the [commands](./config.md#commands) of the
  config can run. Tests use `local_ssh()` and local bare repos. See [running Git](./running-git.md).
