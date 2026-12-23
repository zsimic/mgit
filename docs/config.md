# Config

[`mgit clone`](./clone.md) and `mgit info` read a config file, loaded by `MgitConfig.load()` in
`src/mgit/config.py`. Every other command works with no config file. `mgit report` reads its own table
when there is one, and given a folder, the others use it to find checkouts along the rules' folders
under it as well as those directly inside (`mgit pending ~/projects` goes through
`~/projects/{group}/{name}`, `~/ws` through `~/ws/{name}` and `~/ws/ha/{name}`): `Workspace.scan()`
calls `MgitConfig.layout_checkouts()`. A broken config is then only a warning when the folder has
checkouts directly inside.

## The file

- `$XDG_CONFIG_HOME/mgit/mgit.toml`, so `~/.config/mgit/mgit.toml` by default (macOS included, as
  most CLI tools do). `$MGIT_CONFIG` points elsewhere: tests use it to stay off the user's file.
  A missing file is an error for `clone` and `info`, there is no fallback: the error suggests a first
  rule for the given link's host (`starter_config()`), to paste: a `NoConfigError`, which
  `render.problem()` shows in color, linking to the guide's config page (`CONFIG_DOCS`).
- TOML, read with `tomllib` (stdlib), so no new dependency. Four tables: `[hosts]`, `[clone]`,
  `[placeholders]` and `[report]` (see [bots](./who-is-who.md#bots)), and a list of other files to
  [include](#include).
- Read only by the commands that need it, and only once per run. Anything wrong in it (an
  unknown table or key, a rule that can't work) is an error before any link is looked at.
- `mgit config` shows each file as written (`ConfigFile.texts()`), highlighted by `rich`'s `Syntax`
  (pygments, which `rich` depends on), then loads them: a problem is reported after the files.

## Include

The config can come in several files: one for every machine, another for work machines only, each
from its own dotfiles. The main file names the others, read when they're there:

```toml
include = ["work.toml", "home.toml"]  # Relative to this file's folder, `~` works too

[clone]
"~/src/{owner}/{name}" = "github.com/{owner}/{name}"
```

- A file that isn't there is skipped: `mgit info` lists the files, those not there said so.
- The tables of all the files add up, in no particular order, as if in one file: the same host, or
  placeholder, in two files is an error unless set the same in both, the same pattern unless for the
  same folder. A placeholder declared in one file serves the rules of all.
- Only the main file can include others, an included one can't.
- Problems are reported with the file and the table they're in. `MgitConfig.load()` reads each file
  through `ConfigFile`, and every setting through a `ConfigTable`, both in `src/mgit/config.py`: it
  checks what it gives, read new settings with its methods rather than from `settings`, which is
  unchecked.

## Hosts

Which other hosts or URL prefixes mean a host, and the URLs a checkout's `origin` should use. Only
needed for a host with aliases, or whose canonical URL isn't `https://{host}/{path}.git`:

```toml
[hosts."git.example.com"]
aliases = ["github.example.com", "search.example.com/r/git.example.com"]
canonical = "https://git.example.com/{path}.git"  # The default, written out
```

A code search link (`search.example.com/r/git.example.com/acme/api/-/blob/...`) and a web UI link
(`github.example.com/acme/api/pull/12`) both become `git.example.com/acme/api`.

Public hosts come with their well-known aliases built in (`BUILTIN_ALIASES` in `config.py`): the
`sourcegraph.com/github.com` and `sourcegraph.com/r/github.com` prefixes for `github.com`, the same
for `gitlab.com`. A config's aliases add to them, and win for a prefix they claim for another host.
There's no turning a built-in one off: a link starting with that prefix can't mean anything else.

`canonical` is the URL repos get cloned from, and the one `mgit clone audit` expects in `origin`
(`git remote get-url origin`, so after git's `insteadOf` rewrites). A string is for fetch and push,
a table sets them apart:

```toml
[hosts."github.com"]
canonical.fetch = "https://github.com/{path}.git"  # The default
canonical.push = "git@github.com:{path}.git"
```

With no push URL declared, push isn't checked: git pushes where it does (a `pushInsteadOf` rule,
a `pushurl`, the fetch URL). `mgit clone repair` sets `origin` to these URLs, see
[repair](./audit.md#repair).

## Clone rules

Each key of `[clone]` is a folder, its value the pattern (or list of patterns) of the repos going
there. The simplest config, for someone cloning only from github.com:

```toml
[clone]
"~/projects/{owner}/{name}" = "github.com/{owner}/{name}"
```

A pattern matches the start of `host/path` on whole path segments, `{placeholders}` match within
one segment, and the folder uses their values: every placeholder of a pattern (one left out would
put different repos in the same folder), no more, unless it's [declared](#placeholders) with a
`command` to look it up. Several patterns can share a folder, and a location can hold several
folders. The most specific pattern matching (most literal characters) wins, so the order in the
file doesn't matter:

```toml
[clone]
"~/github/{name}" = ["github.com/zsimic/{name}", "github.com/codrsquad/{name}"]
"~/src/{owner}/{name}" = "github.com/{owner}/{name}"
"~/projects/acme/{name}" = "git.example.com/acme/{name}"
```

Two patterns matching a link as specifically, the same pattern twice, a placeholder splitting a
name in more than one way (`{group}-{name}` on `web-ui-kit`): errors, see
[placeholders](#placeholders) for the way out of that last one.

Rules list what's wanted, not what's already there: a link no rule matches is an error, even when
some checkout holds that repo (with an outdated URL, say). New ones get the host's clone URL.

## Placeholders

Some hosts put most repos under one owner as `<group>-<name>`, the checkout going to
`<root>/<group>/<name>`: splitting at the first `-` fails for a group like `web-ui`. A placeholder
declared in `[placeholders]` only takes the values its table gives (a rule uses at most one such
placeholder), and nothing in mgit is specific to `group`:

```toml
[placeholders.group]
folders = true
command = "~/bin/repo-group {path}"
cached = true
```

- `command`, the authority: run with `{path}` (and `{host}`) replaced by the repo's, it prints the
  possible values, one per line, or nothing when it can't tell (the last line of its stderr then says
  why, if it wants). A line that isn't a plain folder name (letters, digits, `.`, `_`, `-`, no space) is
  dropped, with a warning. mgit sorts them, and picks one (see below). mgit itself asks no forge where a
  repo goes, a command can (repo topics, a team's naming conventions...). It runs at most once per repo
  and run. Failing for a repo (a non-zero exit, no answer within 10 seconds) gives no value for that
  repo, the run goes on: the audit counts these failures. A command that can't be run, or fails the
  first 3 times and never worked (offline, say), isn't run anymore in that run, with a warning: the
  cache and folders still give values.
- `cached = true`: the command's answers are kept in
  `$XDG_CACHE_HOME/mgit/placeholders/<name>.json` (`~/.cache` by default), and the command isn't
  run again for a repo it answered. Nothing is kept for a repo it says nothing about: it's asked
  again next time. The file is `{"command": ..., "values": {"<host>/<path>": ["<value>", ...]}}`,
  ignored when its command isn't the configured one: delete it (or edit it) to forget answers.
  Without a `command`, `cached` does nothing, with a warning.
- `folders = true`, when the command says nothing (or there is none): the folders already where
  the placeholder sits in a rule's folder (here in `~/projects`) are its known values, the longest
  one followed by what the pattern has next wins: with `~/projects/web/` and `~/projects/web-ui/`,
  `acme/web-ui-kit` goes to `~/projects/web-ui/kit`. The layout decides, a folder that isn't a
  group is fixed by removing it. It must be a whole folder level, with no other placeholder before.

Among several values the command gives (`folders` gives one, the longest fitting), the pick is
deterministic, the same values and folders giving the same pick: the one whose folder for the repo
is already there (`~/projects/web/algo`), else the one whose own folder is (`~/projects/web`), else
the first. Two or more there (or none at all): the first of those, an arbitrary pick, said in orange
by `mgit info`, with a warning by `get`.

`mgit info` tells where the value came from (`from command: ~/bin/repo-group {path} (cached)`,
`from folder: ~/projects/web`). A declared placeholder can be in the pattern, its value then has to
fit the repo name, or only in the folder, then only its command can give it:

```toml
[clone]
"~/projects/{group}/{name}" = ["git.example.com/acme/{group}-{name}", "git.example.com/acme/{name}"]
```

- `acme/billing-api` matches the first pattern, the most specific: with `~/projects/billing/`, it
  goes to `~/projects/billing/api` (unless the command says otherwise)
- `acme/zz-api` goes to `~/projects/zz/api` if the command says `zz`
- a value not fitting the first pattern (none, or one that isn't the start of the repo name) hands
  over to the next pattern, when it's for the same folder with the placeholder only in the
  folder: `acme/tools` goes to `~/projects/misc/tools` if the command says `misc`, is an error if
  it says nothing
- no other fallback: the next pattern for another folder isn't tried
