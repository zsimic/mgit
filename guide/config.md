# Write your config

The config file says where repos go: `mgit clone` and `mgit info` need it, the other commands use
it to find checkouts in [folders laid out by it](workspaces.md#where-mgit-looks).

## The file

`~/.config/mgit/mgit.toml` (`$XDG_CONFIG_HOME/mgit/mgit.toml` when that's set, on macOS too).
`$MGIT_CONFIG` points elsewhere. It's [TOML](https://toml.io): plain text, comments start with `#`.

`mgit config` shows it: where it is, what's in it (and in the files it [includes](rules.md#several-files)),
and anything wrong in it. No config yet? It says where it goes, with a first rule to start from.
`mgit config --path` prints only its path, there or not: `$EDITOR $(mgit config --path)`.

## Your first rule

```toml
[clone]
"~/src/{owner}/{name}" = "github.com/{owner}/{name}"
```

Each line of `[clone]` is a rule: **a folder** = **the repos going there**. This one sends every
github.com repo to `~/src/<owner>/<repo>`: `github.com/psf/requests` to `~/src/psf/requests`.

Check it with `mgit info <link>`, nothing gets cloned:

```console
$ mgit info https://github.com/psf/requests
~/src/psf/requests  not cloned
https://github.com/psf/requests.git
  rule  github.com/{owner}/{name} -> ~/src/{owner}/{name}
  repo  github.com/psf/requests
```

## Your own repos apart

```toml
[clone]
"~/src/{owner}/{name}" = "github.com/{owner}/{name}"
"~/github/{name}" = ["github.com/me/{name}", "github.com/my-org/{name}"]
```

Your repos, and your org's, go to `~/github/<repo>`, everyone else's under `~/src/<owner>`.

- **The most specific rule wins**: `github.com/me/{name}` has more fixed text than
  `github.com/{owner}/{name}`, so it wins for your repos. The order in the file doesn't matter.
- **A list** sends several kinds of repos to the same folder.
- **Placeholders** (`{owner}`, `{name}`, any name you like) match one part of the path, between two
  `/`. The folder uses every placeholder of its patterns, so two repos never land in the same folder.
- **The pattern matches the start of the link**: whatever comes after the repo (`/pull/12`,
  `/blob/main/...`) is ignored.

## More hosts

One rule per host, the same folder if you like:

```toml
[clone]
"~/src/{owner}/{name}" = ["github.com/{owner}/{name}", "gitlab.com/{owner}/{name}"]
"~/work/{name}" = "git.example.com/team/{name}"
```

## When it can't tell

mgit never guesses where a repo goes: anything unclear stops with an error, before any clone.

- A link no rule matches: `No rule in ~/.config/mgit/mgit.toml matches gitlab.com/foo/bar`.
- Two rules matching as specifically: make one of them more specific.
- A folder already there that isn't a checkout of that repo.

Mistakes in the file itself (an unknown key, a rule that can't work) are reported when it's read,
before any link is looked at.

## Next

- Work and home machines, hosts known by several names, folders looked up by a command:
  [more rules](rules.md).
- Later, with hundreds of old clones to sort out: [tidy up old clones](audit.md).
