# Clone

See the [guide](../guide/clone.md) for usage and [config](./config.md) for placement.
In `cli.py`, `clone` defaults to `get` only when given an argument. A short name colliding
with a subcommand needs `mgit clone get audit`. One link per run keeps an accidental
`git clone <url> <folder>` invocation an error. See the [stdin proposal](./proposed/clone-many.md).

The point of rules is per-owner placement. A fixed `<root>/<host>/<path>` layout like
`ghq get` adds unwanted levels, and cloning into the current directory leaves the user to
decide where every repo goes.

## From a link to a checkout

`Cloner.resolve()` in `src/mgit/clone.py` uses `link_segments()` to normalize HTTPS, SSH and
bare host paths. That strips the port, query, fragment, GitLab's `/-/` tail, a trailing `.git`
and revision suffixes before `MgitConfig.unaliased()` replaces the longest alias prefix.
Add new link forms to `LINKS` in `tests/test_clone.py`.

`MgitConfig.place()` matches a **prefix** so file and PR links work. A link needs a dotted
host and a repo path. `CloneTarget._inspect()` compares the **whole** existing origin via
`origin_repo()`. `Repo` equality ignores case. A taken destination without a matching origin
blocks cloning.

An `origin` or a short name gives the **whole** repo path, so pass `whole=True` to `place()`: a
rule matching only its start would name another repo. `repair` once proposed `group/sub` for a
GitLab checkout of `group/sub/repo`. Pasted links [still have this gap](./todo.md).

## Short names

`psf/requests` describes a folder under a rule root. Treating it as an owner and repo would
miss layouts such as `{group}/{name}` for `acme/{group}-{name}`.

1. `_short_name_lookup()` searches existing checkouts first, filling missing leading levels
   from disk. Multiple distinct origins are ambiguous. Several copies of one repo agree.
2. A matching folder of checkouts comes next. `CheckoutsFolder` lists it or supplies its path
   to `--print-folder`. More than one folder requires an explicit path.
3. Otherwise `CloneRule.repo_at()` reads rules backwards. Prefer candidates that place back in
   the requested folder, keeping the rest only if none do. Exactly one must answer
   `git ls-remote <url> HEAD`. This can use the network even with `info` or `-n`.

`info` on an actual checkout (including a unique named checkout) runs a single-entry
[audit](./audit.md) within a configured layout. A link instead shows the target inspection.
That difference explains why an existing checkout with a noncanonical URL can fail `info`
by path and succeed by link.

## Behavior to keep

- Ordinary full clone, no depth or filter. On failure remove only empty parents created for it.
  A failed follow-up push URL setup warns and leaves the clone in place.
- `--print-folder` reserves stdout for the path, including a projected path with `-n`.
  Errors go to stderr for the [shell function](../guide/clone.md#cd-there-in-one-go).
- No forge API in the cloner. Git can contact remotes and configured placeholder commands can
  run. Tests use `local_ssh()` and local bare repos. See [running Git](./running-git.md).
