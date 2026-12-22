# More rules

What the [first rules](config.md) don't cover: several config files, hosts known by several names,
and folders whose name isn't in the link.

## Several files

One config for every machine, another for work machines only, each from its own dotfiles: the main
file lists the others.

```toml
include = ["work.toml", "home.toml"]  # Next to this file, `~` works too

[clone]
"~/src/{owner}/{name}" = "github.com/{owner}/{name}"
```

- A file that isn't there is skipped: each machine has the ones it needs.
- All the files add up, as if they were one. The same host or rule in two of them is an error,
  unless set the same in both.
- Only the main file includes others.

`mgit info` lists the files it read, and says which ones aren't there.

## Hosts

A forge often goes by several names: a web UI host, a code search prefix. Tell mgit, and links
through any of them find the same repo:

```toml
[hosts."git.example.com"]
aliases = ["github.example.com", "search.example.com/r/git.example.com"]
```

`github.example.com/acme/api/pull/12` and
`search.example.com/r/git.example.com/acme/api/-/blob/main/x.py` are now both
`git.example.com/acme/api`. Public hosts come with their well-known aliases built in, like
sourcegraph.com links to github.com and gitlab.com repos.

### The URL in `origin`

Repos get cloned from `https://<host>/<path>.git`. Prefer ssh to push? Say so, and every clone sets
its push URL:

```toml
[hosts."github.com"]
canonical.fetch = "https://github.com/{path}.git"  # The default
canonical.push = "git@github.com:{path}.git"
```

`canonical = "..."` sets both at once. [Audit](audit.md) reports checkouts whose `origin` isn't
these URLs, `repair` fixes them.

## Folders not in the link

Some hosts put most repos under one owner, named `<group>-<name>` (`acme/billing-api`), and you'd
like them in `~/projects/<group>/<name>`. Splitting at the first `-` fails for a group like
`web-ui`: declare where the `{group}` values come from instead.

```toml
[clone]
"~/projects/{group}/{name}" = "git.example.com/acme/{group}-{name}"

[placeholders.group]
folders = true
```

With `folders = true`, the folders already in `~/projects` are the known groups: with
`~/projects/web/` and `~/projects/web-ui/`, `acme/web-ui-kit` goes to `~/projects/web-ui/kit`, the
longest group that fits.

A command can know better (repo topics, your team's naming conventions):

```toml
[placeholders.group]
command = "~/bin/repo-group {path}"  # Prints the group(s) of a repo, one per line
cached = true                        # Ask once per repo, keep the answers
folders = true                       # When the command doesn't know
```

`{path}` (and `{host}`) get the repo's. The command runs at most once per repo and run, 10 seconds
at most; with `cached = true`, its answers are kept in `~/.cache/mgit/placeholders/group.json`
(delete it to forget them). `mgit info` says where a value came from.

!!! info "One pattern, two shapes"

    A declared placeholder can be in the folder only:
    `"~/projects/{group}/{name}" = ["git.example.com/acme/{group}-{name}", "git.example.com/acme/{name}"]`
    sends `acme/tools` to `~/projects/misc/tools` when the command says `misc`. See the
    [config reference](https://github.com/zsimic/mgit/blob/main/docs/config.md#placeholders) for
    every detail.
