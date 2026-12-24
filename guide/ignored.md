# What's ignored, and why?

Missing a file in `git status`? Run `mgit report ignored` (`mgit r i`) inside a checkout or
give it a path.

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

Each row shows a rule, its location and up to three examples. A whole ignored directory counts
as one entry. Rules can come from `.gitignore` files, `.git/info/exclude` in this checkout or
your personal ignore file (usually `~/.config/git/ignore`).

## Worth a look

These hints don't change files or make the command fail.

| Hint | Means |
| --- | --- |
| `committed, not ignored` | Git tracks a file nobody means to commit: generated, `.DS_Store`, a private key |
| `untracked, not ignored` | The same, not tracked yet: `git add .` would add it |
| `missing from .gitignore` | The root `.gitignore` lacks what your project's tools create, such as `node_modules/` |
| `committed, but ignored` | Git tracks a file that a rule ignores. New files like it would go unnoticed |
| `ignored only for you` | Only your own rules hide it, so someone else could commit it |

Here `committed` includes newly staged files.

**If a private key was pushed, replace it and revoke the old one.** Deleting the file, even from
the history, doesn't take it back from anyone who has it.

mgit checks a few key filenames and looks inside `.pem` and `.key` files for private key headers.
It skips many test, example and documentation folders. A quiet report can't rule out secrets.

!!! warning "Before you clean up"

    `git clean -dfX` can delete ignored files, including `.env`. Preview with `git clean -ndX`.

## All your checkouts

On a [folder of checkouts](workspaces.md), mgit shows just the hints.

```console
$ mgit r i ~/src
acme/api
  committed, not ignored   deploy/server.key  may hold a private key, to revoke if it was pushed
acme/web
  missing from .gitignore  node_modules/  (package.json)
nothing worth a look in 14 other checkouts
```

## For other tools

`--json` includes every ignored entry and hint. To list repos missing a rule, use `jq`.

```console
$ mgit r i --json ~/src | jq -r '.checkouts[] | select(any(.hints[]?; .kind == "missing")) | .name'
acme/web
```
