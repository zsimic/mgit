# Clone

See the [guide](../guide/clone.md) for usage and [config](./config.md) for placement. One link per run
keeps an accidental `git clone <url> <folder>` invocation an error. See the
[stdin proposal](./proposed/clone-many.md).

The point of rules is per-owner placement. A fixed `<root>/<host>/<path>` layout like
`ghq get` adds unwanted levels, and cloning into the current directory leaves the user to
decide where every repo goes.

## From a link to a checkout

`Cloner.find()` in `src/mgit/clone.py` uses `link_segments()` to normalize HTTPS, SSH and
bare host paths. That strips the port, query, fragment, GitLab's `/-/` tail, a trailing `.git`
and revision suffixes before `MgitConfig.unaliased()` replaces the longest alias prefix.
Add new link forms to `LINKS` in `tests/test_clone.py`.

Anything can be pasted: check `is_too_long()` before looking on disk for what was given, and show it
`clipped()` in errors. In a link, only the owner and the repo's name have to fit on disk.

`MgitConfig.place()` matches a **prefix** so file and PR links work. A link needs a dotted
host and a repo path. `CloneTarget._inspect()` compares the **whole** existing origin via
`origin_repo()`. A taken destination without a matching origin blocks cloning.

An `origin` or a short name gives the **whole** repo path, so pass `whole=True` to `place()`: a
rule matching only its start would name another repo. `fix-origin` once proposed `group/sub` for a
GitLab checkout of `group/sub/repo`. Pasted links [still have this gap](./todo.md).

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

## Short names

`Cloner.find()` gives the one meaning of a name, the same for `info`, `clone` and `--cd-to`, or an error
listing what it could be. A word with a dot (`my.site`) is a short name too. With a `/` after it, it's a
host.

**A single word is looked for locally** (`loose_match()`), among the folder names of checkouts, and of
the folders above them, and the repo's name when it has its own rule (`~/dots` for `me/dotfiles`). An
exact name beats a partial one, then a checkout beats a folder: `pi` finds `pypa/pip`, never all of
`anthropics/`. With `--cd-to=checkout`, any checkout beats a folder, and a folder stands for the only
checkout in it. Any local match, even several, and no remote is asked. So with only `flask-foo` there,
`mgit clone flask` finds that one: `pallets/flask` is how to get the other.

Without a match, the candidates are the repos of rules that need only that word
(`CloneRule.repo_named()`). `RE_REMOTE_WORD` keeps typos and pastes gone wrong (`ccd v`) from being
asked for.

**`owner/name` is what the rules say**, disk only helps. It can be a repo's path, that a rule's pattern
matches (`Cloner.spelled()`), or a folder under a rule's root: only the latter works for layouts such
as `{group}/{name}` for `acme/{group}-{name}`.

- A rule for that very owner (`CloneRule.names_owner`) settles it: with `github.com/zsimic/{name}`,
  `zsimic/foo` is that repo, never one on another host. Rules for any owner don't tell hosts apart, all
  are candidates.
- A checkout of a candidate, where the rules place it or in the folder named, settles it with no
  network. One of another repo doesn't count, and a folder of checkouts never hides a repo the rules
  know.

**Exactly one candidate must be there**, per `git ls-remote <url> HEAD`, and all must answer clearly:
with a host down, a repo found on another may not be the only one. `RE_NO_REPO` has the clear ways to
say no, anything else counts as unreachable. Over https, forges ask for credentials rather than tell a
private repo from a missing one: that's a no. `clone -n` asks no remote, several candidates are an
error. Those that the rules place in another folder than the one named are asked only if none of the
others is there.

**`clone` goes where the repo should be**, `--cd-to` included. A misplaced checkout only tells which
repo its name means (`place_of()`): it's cloned in its place, with a warning, and the misplaced one is
left for `audit-clones` to report as a duplicate. `--cd-to` still goes to a checkout the rules can't
place (no `origin`, say), and to a linked worktree, that is elsewhere on purpose.

`info` shows the misplaced checkout instead, but only finds it by its folder's name: with `owner/name`,
it says the repo isn't cloned. Neither finds a checkout with no `origin` by `owner/name`.

`info` on an actual checkout (including a unique named checkout) runs a single-entry
[audit](./audit.md) within a configured layout. A link instead shows the target inspection.
That difference explains why an existing checkout with a noncanonical URL can fail `info`
by path and succeed by link.

## Behavior to keep

- Ordinary full clone, no depth or filter. On failure remove only empty parents created for it.
  A failed follow-up push URL setup warns and leaves the clone in place.
- `--cd-to` reserves stdout for the path, including a projected path with `-n`.
  Errors go to stderr for the [shell function](../guide/clone.md#cd-there-in-one-go).
- No forge API in the cloner. Git can contact remotes and configured placeholder commands can
  run. Tests use `local_ssh()` and local bare repos. See [running Git](./running-git.md).
