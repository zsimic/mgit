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

`CloneRule.values()` always matches the **whole** repo path. An `origin` or an exact name gives
it directly. Never shorten the path to fit a rule. `fix-origin` once proposed `group/sub` for a
GitLab checkout of `group/sub/repo`.

For a link, `MgitConfig.repo_segments()` first resolves [aliases](./config.md#hosts).

- `Link.is_whole` recognizes SSH, clone URLs ending in `.git` and GitLab's `/-/` separator.
  A `.git` under `/tree/` or `/blob/` can belong to a folder inside the repo.
- `Host.paths` knows the public hosts and the ones in `[forges]`. GitHub uses `owner/name`.
  GitLab keeps the whole path up to `/-/`. For older GitLab links, stop only at markers like
  `/tree/` and `/blob/` that [no project can have](https://docs.gitlab.com/user/reserved_names/).
- Else use the whole path. If a shorter rule also fits the start of the link, refuse it even if a
  deeper rule matches. It could be a page on the shorter repo. Ask for a clone URL, or
  the `[forges]` line that the rules for that host agree with, if there is one.

## Case

Forges ignore case, so mgit does too, on any disk: `Repo` equality, patterns, and `CloneRule.on_disk()`
for folders. What's there wins, level by level: with `~/ext/psf/`, `PSF/black` goes in it. Else what's
literal in a rule is spelled as the rule does, and the rest as given, in the folder and the URL. An
existing checkout is shown as its `origin` spells it, and any case there is canonical.

`on_disk()` reads folder listings: on macOS, `Path.exists()` says yes to any case, and the checkout then
looked misplaced, "safe to re-clone". A case-sensitive disk can have both `psf/black` and `PSF/black`:
`Cloner.placed()` stops and lists them, and `audit-clones` reports a duplicate.

Keep the case of repo paths: some hosts (sr.ht, git.kernel.org) only answer to the exact case. Two repos
there that differ only by case are taken for one.

## Names

`Cloner.clone_target()` takes a link or an exact repo name. `CloneCommand` rejects local paths,
even with `--pull`. A name must resolve to one repo and one placement, just as a link does.
`info` and `find-or-clone` use `search()` and can also read folders and partial names.

### By the rules

`by_repo_name()` reads the repo side of a rule only.

- A base name needs a literal host and owner path (`CloneRule.repo_named()`). For `me/lib-{name}`,
  type `lib-foo`, even if the folder is called `foo`. `BaseName.is_worth_asking` keeps likely
  typos and pastes from being sent to hosts. A name can have a dot (`my.site`). With a `/`
  after it, it's a host.
- `owner/name` names that exact path (`Cloner.spelled()`). Rules naming that owner take
  precedence over rules for any owner.

A single matching checkout in its configured folder settles the choice without a remote check.
Multiple checkouts are an error. Otherwise `only_one_there()` requires exactly one positive answer
and no unreachable host. Rule order never breaks a tie.

Asking is `git ls-remote <url> HEAD`. `RE_NO_REPO` has the clear ways to say no, anything else counts as
unreachable, and is an error: that host could have the repo. Over https, forges ask for credentials
rather than tell a private repo from a missing one: that's a no. `clone -n` asks no remote, several
candidates are an error.

[Reports](./report.md) use `checkout_of()`: by the rules, and no remote is asked. They never clone, a
repo that isn't there is an error saying where it would be.

### Search

Only search reads a layout backwards. `web/kit` can mean `acme/web-kit` under a rule mapping
`acme/{group}-{name}` to `~/src/{group}/{name}`. Candidates placed at the named folder are asked
first, others only if none of those is there.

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
