# More rules

Extend your [first rule](config.md) as needed. These examples are independent.

## Several files

To share a config across machines, list optional files before the first table.

```toml
include = ["work.toml", "home.toml"]  # Next to this file, `~` works too

[clone]
"~/src/{owner}/{name}" = "github.com/{owner}/{name}"
```

Only the main file can include others. Missing files are skipped. Repeated host, placeholder
or rule definitions across files must agree. `mgit config` shows which files were found.

## Hosts

Give a Git host aliases so web and code search links find the same repo.

```toml
[hosts."git.example.com"]
aliases = ["github.example.com", "search.example.com/r/git.example.com"]
```

`github.example.com/acme/api/pull/12` and
`search.example.com/r/git.example.com/acme/api/-/blob/main/x.py` are now both
`git.example.com/acme/api`. Public hosts come with their well-known aliases built in, like
sourcegraph.com links to github.com and gitlab.com repos.

### The URL in `origin`

By default mgit clones over HTTPS and lets Git choose where to push. To use SSH for pushes,
set a separate push URL. mgit sets it on new clones if Git doesn't already push there.

```toml
[hosts."github.com"]
canonical.fetch = "https://github.com/{path}.git"  # The default
canonical.push = "git@github.com:{path}.git"
```

A single `canonical = "git@github.com:{path}.git"` sets both. Existing checkouts keep their
URLs unless you [fix them](audit.md#fix-origins).

## Folders not in the link

To split `acme/web-ui-kit` into a group and a repo, tell mgit which groups exist.

```toml
[clone]
"~/projects/{group}/{name}" = "git.example.com/acme/{group}-{name}"

[placeholders.group]
folders = true
```

`folders = true` uses existing, visible folders under `~/projects`, excluding checkouts.
Create a group folder first. If `web/` and `web-ui/` both exist, the longest match wins,
so `acme/web-ui-kit` goes to `~/projects/web-ui/kit`.

If a script knows your groups, replace the `[placeholders.group]` section with this one.

```toml
[placeholders.group]
command = "~/bin/repo-group {path}"  # Prints the group(s) of a repo, one per line
cached = true                        # Ask once per repo, keep the answers
folders = true                       # When the command doesn't know
```

mgit substitutes the repo path for `{path}` and the host for `{host}`. The command times out
after 10 seconds. It can run even during previews.

If several groups fit, mgit prefers an existing checkout folder, then an existing group folder. It warns
and picks the first in sorted order if there's still a tie.

`mgit info` shows the source. With `cached = true`, nonempty answers persist in
`~/.cache/mgit/placeholders/group.json` (under `$XDG_CACHE_HOME` if set).

## Repos without a group prefix

With the command above, you can replace the clone rule with two patterns for the same folder.

```toml
[clone]
"~/projects/{group}/{name}" = ["git.example.com/acme/{group}-{name}", "git.example.com/acme/{name}"]
```

The second pattern puts `acme/tools` in `~/projects/misc/tools` if the command returns `misc`.
Here only the command can supply `{group}`.
