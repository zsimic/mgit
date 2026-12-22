# `mgit report`

A `CommandGroup` (as `clone`), alias `r`, for overviews that **read** a checkout's history (and,
for `health`, a little of its forge): they never change a checkout, and nothing they compute shows
in `status`. Two subcommands to start: [contributors](./contributors.md) and [health](./health.md).

## Why a group

- They're occasional: the top level stays the daily loop (`status`, `fetch`, `pull`, `groom`,
  `clone`), and `mgit --help` doesn't grow by one line per report.
- Room for more later without a naming fight at the top level.
- The cost, two words to type, is taken back by subcommand aliases (`mgit r c`, `mgit r h`):
  `CommandGroup.normalized_args()` already accepts a subcommand's `short_name`. No default
  subcommand: neither is the obvious one.

Considered: flat `mgit contributors` / `mgit health` (two more top-level commands for rare uses);
`stats` (says numbers only) and `insights` (GitHub's name, long to type) for the group.

## Who is who

The same person commits under several names and addresses: counting raw author emails splits them.
Identities merge, in this order:

1. `.mailmap`, through `git log --use-mailmap`: git's own answer, the repo maintainers' call.
2. Forge noreply addresses, `<id>+<login>@users.noreply.github.com` (and a GitHub Enterprise
   host's): the `login`.
3. Addresses at a configured domain merge by local part: `jdoe@example.com` and `jdoe@example.net`
   are `jdoe`, an organization's people.
4. Otherwise, the same address (any case), or the same name of two words or more (`root`, `ubuntu`
   stay apart), is the same person, shown under their most used name.

**Authors, not committers**: `%aN`/`%aE`, never `%cN`. A pull request squash-merged or rebased on
a forge's web UI has the forge as its committer.

**Bots**: `[bot]` in the name or address (dependabot, renovate, github-actions...), plus the
configured ones. Left out by default, shares count people only; `--bots` lists them too, dim.

## Config

A new `[report]` table, optional (without it: no merging by domain, `[bot]` ones only). Unknown
keys are an error, as in the other tables (`ConfigFile`):

```toml
[report]
domains = ["example.com", "example.net"]  # Addresses grouped by local part
bots = ["release-robot", "deploy@example.com"]  # Names or addresses, besides `[bot]` ones
```

## Code

A `report.py` layer between `clone.py` (`link_segments()` and hosts for `origin`, finding a
workspace's checkouts) and `render.py`: `Identities` (the merging rules, from the config),
`Contributor` (one person: names, addresses, commits, first and last commit), `Contributors` (a log
aggregated, the share of the busiest, how many wrote half), `Forge` (the API client) and
`ProjectHealth`.

## Names

`report` for the group; `contributors` (GitHub's word) over `committers` (git's committer is the
wrong field, see above) or `authors` (exact, but less familiar); `health` over `friction` (says what
is measured, where friction is one way to read it).

## Open questions

- `health`'s two forge calls: on by default with `--offline` to skip them (as proposed), or off by
  default with an option asking for them?
