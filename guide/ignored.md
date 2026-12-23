# What's ignored, and why?

A file doesn't show in `git status`, and you wonder why? `mgit report ignored` (`mgit r i`) lists what
git ignores, and the rule behind each:

```console
$ mgit report ignored ~/src/acme/api
~/src/acme/api  8 ignored, by 5 rules
  rule                    pattern        ignored
  .gitignore:3            __pycache__/   src/api/__pycache__/, tests/__pycache__/
  .gitignore:7            *.log          debug.log, logs/web.log, logs/worker.log
  .gitignore:12           build/         build/
  web/.gitignore:1        dist/          web/dist/
  ~/.config/git/ignore:2  node_modules/  web/node_modules/

worth a look
  committed, not ignored  deploy/server.key  may hold a private key, to revoke if it was pushed
  committed, but ignored  docs/build/api.md, docs/build/index.md  .gitignore:12 build/
  ignored only for you    web/node_modules/  ~/.config/git/ignore:2 node_modules/
```

Each row is a rule: its file and line, its pattern, and some of what it ignores. A folder ignored as a
whole counts as one. Rules that ignore nothing aren't listed.

Rules come from the repo's `.gitignore` files, then from two places only you have: `.git/info/exclude`,
for this checkout, and your own ignore file, for all of them (`~/.config/git/ignore`, unless you set
`core.excludesFile`).

## Worth a look

These are hints, mgit can't know what you meant. There's no such part when there's nothing to say.

- **committed, not ignored**, or **untracked, not ignored**: files nobody means to commit, like
    `node_modules/`, `__pycache__/` or a private key. An untracked one is a `git add .` away from being
    committed
- **missing from .gitignore**: what your project's tools will leave there one day, going by its
    `pyproject.toml`, `package.json`, `Cargo.toml`, `pom.xml` or `build.gradle`. Said even when a folder
    ignores itself, as the `.venv/` made by `uv venv` does
- **committed, but ignored**: committed by mistake, or a rule that ignores more than it should. git
    still follows changes to these files, but a new one next to them would go unnoticed
- **ignored only for you**: your own rules hide it, the repo's `.gitignore` doesn't. Anyone else could
    commit it. Not said of `.DS_Store` and the like, your own rules are the right place for them, nor of
    a folder that ignores itself, as `uv venv` makes them

Private keys come first, in red, going by their usual names: this is no security scanner.
**If one was pushed, make a new one**, and revoke the old one. Deleting the file, even from the history,
doesn't take it back from those who have it.

Files in folders of tests, examples and docs aren't looked at for the first and last of these: their
keys are usually made up.

!!! warning "Before you clean up"

    `git clean -dfX` deletes everything ignored, your `.env` included. Try it with `-n` instead of `-f`
    first: it only lists what would go.

## All your checkouts

Point it at a folder of checkouts to see only what's worth a look, in those that have something:

```console
$ mgit r i ~/src
acme/api
  committed, not ignored   deploy/server.key  may hold a private key, to revoke if it was pushed
acme/web
  missing from .gitignore  node_modules/  (package.json)
nothing worth a look in 14 other checkouts
```

## For other tools

`--json` has every file, not only some, with its rule:

```console
$ mgit r i --json ~/src | jq -r '.checkouts[] | select(any(.hints[]?; .kind == "missing")) | .name'
acme/web
```
