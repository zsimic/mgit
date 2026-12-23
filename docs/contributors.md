# Contributors

`mgit report contributors` (`mgit r c`): who wrote the commits on a checkout's default branch, most
commits first, people only, bots counted apart. Read-only, no network. What users see is in the
[guide](../guide/contributors.md), the rules telling people and bots apart in [who is who](./who-is-who.md).

The code is in `src/mgit/people.py`, a layer between `clone.py` (the config) and `render.py`:
`Contributors` reads the log, `Bots` sets bots apart, `Identities` links the remaining `Author`s (a name
and an address) into `Contributor`s, each a person. `LineCounter` is `--lines`, `Agents` is `--agents`, `Periods` is `--trend`.

## Reading the log

One `git log -z --no-merges` on `Refs.base` (`origin/<default>`, not `HEAD`: a feature branch would skew
it), 0.2 s for ruff's 19,230 commits.

- **Authors, not committers**: a pull request squash-merged or rebased on a forge's web UI has the
  forge as its committer. Dates are the committer's though: when it landed.
- `.mailmap` applies, the maintainers' own call on who is who. git reads it from the working tree, so
  from whatever branch is checked out: `-c mailmap.blob=<base>:.mailmap` adds the default branch's.
- A pull request squashed into one commit counts once, for its author. `Co-authored-by` gives no one a
  commit, only [`--agents`](#--agents) reads it.
- A shallow clone's history stops early, the header says so.

## Shares

- **People's are of people's commits**, with or without `--bots`: it's how much the project depends on
  each. "2 wrote half" is the usual bus factor (a count: low is risky).
- **Bots' are of bots' commits**, in a part of their own: in the same column, `renovate[bot] 62%` would look
  like more than `Charlie Marsh 37%`, with fewer than half the commits (uv).
- Bots are never dropped silently: how much of all commits they made is always said, 67% for authelia.

## `--since`

`90d`, `26w`, `1y` (the units ages are shown in), a date, `2026-01-31`, or `start`: the whole history,
the default, in a word. Parsed by `Since`, git gets none of it, for two reasons:

- It guesses at what it doesn't know, and never fails: on 2026-12-22, `--since=90d` meant 1990-12-22,
  `1y` 2026-12-01.
- Even with a proper date, `git log --since` stops walking at the first older commit: one with a wrong
  date hides all those before it (`test_contributors` has one). Reading everything costs little.

A duration counts back from `Snapshot.as_of`, the last fetch (or the clone, if never fetched), not
from now: 5 months without a fetch would read as 5 months without a commit. The header gives that
age once it's orange (12h). `contributors` doesn't fetch, `mgit fetch` does.

## `--lines`

A rough signal next to the commits, not a better one: the two together say more, many commits and few
lines is a dependency bot. `lines` is the share of lines added. The order, and "wrote half", stay by commits.

- **Lines added over the whole history**, not those still there: `git blame` on every file would say that,
  for over a minute on ruff (estimated from 60 files). Reformatting a file counts, moving it doesn't (`-M`).
- **Files people don't write are left out**: those `.gitattributes` marks `linguist-generated` or
  `linguist-vendored`, as GitHub does, else by their usual names (lock files, `vendor/`...).
  `-linguist-vendored` brings files back. Read from the default branch, not the working tree. No list of names is complete: pip's `get-pip.py`, marked as nothing,
  gives 55% of its lines to someone with 7% of its commits.
- **Not in a shallow clone's oldest commits**: git has them add every file there was.
- **An error in a partial clone**: git would download every version of every file.

It's `git log --numstat` on the commits already read, by chunks, several at a time: one git uses a single
core for it. 2 s for uv, 12 s for home-assistant/core (125,000 commits, on 12 cores), ten times the rest, so
not the default. `git check-attr` gets its paths sorted: in any order, it took 20 s instead of 2 on bun.

Lines are counted by `Credit` (author and agents), in one go for both tables. To check a change to it: with nothing left out, the total is a plain `git log --no-merges --numstat -M`'s.

## `--agents`

A commit made with a coding agent is its author's, in every count and share: `--agents` only tells how many of
people's commits an agent signed too. Those an agent is the author of are already [bots](./who-is-who.md#bots)',
so an agent can be in both tables (robobun in bun): moving it would make the bots' share depend on the option.

Agents get a table between people and bots. Its shares are of the commits signed by any agent, and add up to more
than 100% when some have several. Its last column is how many people use each, under the people's own `agents`
column (the share of their commits). With `--lines`, a commit's lines count in full for each agent that signed it:
nothing tells which ones it wrote.

- **`Co-authored-by`**, for the agents of `Agents.known` only: most bots there aren't agents (renovate,
  autofix-ci). Told by login or address, never by name (Claude and Devin are people's), nor by domain
  (people work at `openai.com`). Copilot's login goes with several ids.
- **`Assisted-by`**, whatever it says: in 43 repos (2026-12-22, over 600 of them) it always named an agent. One
  mgit doesn't know counts as `other`.
- **A lower bound**: many agents don't sign, or are told not to. Only the trailers at the end of a message are
  read, a squash can leave some in the middle: about 2% more in these repos.

It costs nothing much (0.1 s on home-assistant/core), an option because most repos have little to say. On a long
history, `--since 1y` says more: agents are recent.

## `--trend`

When each one's commits were made, as 12 bars: who is arriving, who left. Agents and bots have theirs too.

- **Equal parts of the time looked at**, from `--since` (else the first commit) to the last fetch, as `--since`
  does: up to now, a checkout not fetched for months would look abandoned. Months for `--since 1y`, over a year
  each for a project from 2013.
- **A shape, not a size**: each row has its own scale, the busiest period is the tallest. Up to 8 commits a step
  is one commit, for a single one not to look like a surge.
- **`·` for none**, not a space: `rich` strips those at the end of a cell, which shifted the bars to the right.

`Periods` only knows when each one starts, so it can take calendar months too, for
[`health`](./proposed/health.md#over-time). With `--json`, `trend_starts` has these starts, and `trend` the
counts, for charts.

## `--json`

For other tools: the numbers of the report, and everyone in it, bots included, whatever `--top` and
`--bots`: `jq` cuts better than options would. Printed as is, not through the console: `json.dumps()`
escapes control characters. `--lines`, `--agents` and `--trend` add their own keys. The keys are an interface once released: add some, don't rename them.

- `id`: no one else's in the report, people and bots together. The login they commit most with, else the
  name. When it's taken, `alex#2`: only for within one report, `#2` can be someone else the next day.
- `logins`: from the forges' private addresses only, so many people have none. One used by
  [mistake](./who-is-who.md#what-doesnt-link) isn't listed.
- `addresses` is how many. **Which ones takes `--emails`**: anyone with a clone can read them, but a report
  gets passed around, and most uses don't need them. A name that is an address is cut at the `@`, in the
  table too.
- `--emails` adds `authors`, each name and address with its commits: to match people with those of an
  internal tool, and to see why two ended up as one. Another key, for `addresses` to always be a number.
- No `is_bot`: `people` and `bots` are two lists, a flat one would have every reader filter it to count people.

## Forks

The report is about `origin`, a fork included: picking the right repo is up to whoever runs it. A
remote called `upstream` for another repo (what `gh repo fork --clone` sets up) only gets a warning on
stderr (`CloneConfig.forked_from()`). Following it instead would answer another question, silently.

## Rejected, or not now

- **A workspace**: one row per person across checkouts ranks people from unrelated projects. If it
  comes back, count each commit once, by its hash: worktrees and forks share them.
