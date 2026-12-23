# Clone

`mgit clone <link>` (`c`) takes whatever link someone shared (a file on a forge's web UI, a pull
request, a code search result, a clone URL), works out which repo it points to, and clones it into
the folder the [config](./config.md) assigns to it, unless it's already there. Either way the
folder comes first, ready to `cd` into, then the clone URL and how the rules placed it (the layout
is `clone_details()` in `render.py`, see [output](./output.md#layouts)):

```console
$ mgit clone https://github.com/psf/requests/blob/main/src/requests/api.py#L14
~/src/psf/requests  cloned
https://github.com/psf/requests.git
  rule  github.com/{owner}/{name} -> ~/src/{owner}/{name}
  repo  github.com/psf/requests
```

Run again, with this link or any other to the same repo, it says `already cloned`. `--print-folder`
prints only the folder, absolute, once cloned or already there (`-n`: where it would go), anything else
going to stderr, nothing on stdout when it fails: for a shell function to `cd` into it, see the
[guide](../guide/clone.md#cd-there-in-one-go). The resolving (`Cloner`) lives in `src/mgit/clone.py`,
the rules in `config.py`, the commands in `cli.py`; `audit` and `repair` have their own
[page](./audit.md).

Made for someone who clones lots of repos to reproduce what others report: paste the link as
given, no editing it down to a clone URL, no deciding where it goes.

## `mgit info`

`mgit info [link]` (`i`) says where a link, a short name or a checkout (the current one by default)
goes, changing nothing, in the same layout (`not cloned` when it isn't): the way to debug a config,
and what most tests drive.

Given a checkout (its folder, a [short name](#short-names) finding one, or nothing from inside
one), it judges it as [`audit`](./audit.md) does, from its `origin`: a `checkout` row for one away
from its folder (`misplaced, nothing local: safe to re-clone`), an `origin` row for a URL `repair`
would fix. One the rules can't place (`unplaced_details()` in `render.py`) gets the same layout,
with what's known in place of the folder: its origin's URL, whether it still answers and which
repos serve the same refs when it was checked for a [rename](./audit.md#renamed-repos).

## Subcommands

`clone` is a `CommandGroup` (`cli.py`): `get`, `audit` and `repair` (see [audit](./audit.md)).
`mgit clone <link>` is short for `mgit clone get <link>`:
`CommandGroup.normalized_args()` inserts the default subcommand when the first argument (options
aside) isn't a subcommand: a link has a `/`, a [short name](#short-names) named like a subcommand
(`audit`) needs `get` spelled out. It runs inside `normalized_cli_args()`, which also makes a bare
`mgit` mean `status`. Options before the link go after the inserted `get` (`mgit clone -n <link>`
is `mgit clone get -n <link>`: the git commands a clone would run). A bare `mgit clone` gets no
default: argparse asks for a subcommand. One link per run.

## From pasted text to a folder

1. **Normalize** (`link_segments()`): `git@host:path` becomes `host/path`; scheme, user, port,
   query and `#fragment` go; the host is lowercased.
2. **Canonical host**: an alias (a web UI host, a code search prefix: configured, or built in for
   public hosts) is rewritten to the host repos are cloned from, see [hosts](./config.md#hosts).
3. **Trim**: drop everything from `/-/` on (GitLab and code search web paths), a `@rev` (code
   search links at a revision), and a `.git` suffix. `LINKS` in `tests/test_clone.py` lists the
   link forms known to work, one row each: add a row for any new one.
4. **Place**: the most specific [clone rule](./config.md#clone-rules) matching `host/path` gives
   the repo path (what the pattern matched: `/pull/12`, `/blob/...` past it are ignored) and the
   folder, a [declared placeholder](./config.md#placeholders) taking a known value.

The same steps run on the `origin` of an existing folder (all of its path being the repo): the repo
is cloned when the folder exists **and** its origin resolves to the same repo, whatever form the
origin URL takes (ssh, https, an alias host, another case).

### Short names

Text with no host (its first segment has no `.`: `psf/requests`, `requests`) is a short name: the
folder it is, or would be, cloned to, under a rule's root (`Cloner.short_name()`). With
`~/src/{owner}/{name}` for `github.com/{owner}/{name}` and `~/github/{name}` for
`github.com/zsimic/{name}` and `github.com/codrsquad/{name}`:

1. **Checkouts first**, no network: a checkout in such a folder (`~/src/psf/requests`,
   `~/github/requests`); a name shorter than a rule's folder gets the levels above it found by
   looking (`~/src/*/requests` for `requests`).
   One found (or several of the same repo): its `origin` is the repo.
2. **Else a folder of checkouts**, no network either: a level of a rule's folder above its checkouts
   (`astral-sh` for `~/src/astral-sh`, a `{group}` folder), or a path to one. `info` lists the
   checkouts in it and their repo, `clone` has nothing to clone (`--print-folder` prints it, to `cd`
   into): `CheckoutsFolder`. Two such folders (`~/src/acme`, `~/projects/acme`): an error listing
   them, their path picks one. A vague name finds what's there rather than asking the network about
   a repo by that name, a link or `owner/name` doesn't guess.
3. **Else the candidates** the rules give, read back from the folder as for
   [renamed repos](./audit.md#renamed-repos): `requests` is `zsimic/requests` or `codrsquad/requests`,
   as `~/github/requests`. The one answering `git ls-remote <url> HEAD` (in parallel, git never
   prompts) is the repo, among those the rules place in that very folder if any: a fallback pattern
   may send a candidate elsewhere (`acme/coder` to `~/projects/data/coder`, its group being `data`),
   and `zsimic/mgit` still finds `~/github/mgit` through `~/src/{owner}/{name}`.

Several, or none answering, is an error listing them, to pick one explicitly:

```console
$ mgit info requests
2 checkouts found for 'requests', pick one:
  ~/src/psf/requests
  ~/src/someone/requests
$ mgit info tool
2 repos found for 'tool', pick one:
  https://github.com/codrsquad/tool
  https://github.com/zsimic/tool
$ mgit info nope
No repo found for 'nope', none of these answer:
  https://github.com/codrsquad/nope
  https://github.com/zsimic/nope
```

A short name is a folder, not an `owner/repo` with the host left out: `psf/requests` works because
`~/src/{owner}/{name}` puts it there. Read as `owner/repo`, it would match the `{owner}/{name}` of
any host, and couldn't tell a fork from its upstream.

## Errors, not guesses

Anything unclear stops with an error, rather than a guess that would clone into the wrong folder:

- a link that no rule matches (an outdated owner, say), a [short name](#short-names) no repo
  or several answer to
- two rules matching as specifically (most literal characters)
- a placeholder with more than one possible value (`{a}-{b}` on `x-y-z`), or a declared one
  with no known value fitting (the one fallback: to the next pattern for the same folder, see
  [placeholders](./config.md#placeholders))
- the folder already there: not a checkout, no origin, or a checkout of another repo

## Behavior to keep

- The clone is a plain `git clone <url> <folder>` (`CloneTarget.clone()`): no `--depth`, no filter,
  so every other mgit command (and git) works on it as on any clone. The one thing set in the
  checkout is a push URL the host [declares](./config.md#hosts), as `repair` would: `audit` finds a
  new checkout ok. Parent folders are created, and removed again when the clone fails.
- git's output is captured (its progress needs a terminal it doesn't get): a spinner shows meanwhile,
  on a terminal, and git's whole message when it fails.
- git never prompts, as everywhere in mgit: a clone needing credentials git can't find fails.
- `clone` and `info` call no forge API ([`health`](./health.md#forge-api) alone does): no tokens, no
  network beyond git itself (`git clone`, and `git ls-remote` for [short names](#short-names),
  [renamed repos](./audit.md#renamed-repos) and [repair](./audit.md#repair)). Tests reach no network:
  they clone over a fake ssh into local bare repos (`local_ssh()` in `tests/test_clone.py`), or set
  `GIT_ALLOW_PROTOCOL=file` for a clone that must fail at once.

## Known gaps

- **GitLab subgroups** (`gitlab.com/group/sub/repo`): a placeholder matches one path segment, so
  `gitlab.com/{owner}/{name}` takes `group/sub` for the repo. Only the `/-/` of web links tells
  where the repo path ends, clone URLs and repo pages don't: a greedy placeholder for such hosts,
  if GitLab users show up. Repos with no subgroup work, through a rule for `gitlab.com`.
- **Links with no repo path** (a CI job page) can't be resolved: there's nothing to place.

## Prior art

`ghq get` clones under a configurable root, always as `<root>/<host>/<path>`: deeper paths than
wanted here, no per-owner placement. `gh repo clone` covers one forge, into the current folder.
