# What's ignored, and why?

Missing a file in `git status`? Run `mgit report ignored` (`mgit r i`) inside a checkout or
give it a path.

<pre class="mgit-term"><code><span class="p">$</span> mgit report ignored ~/src/acme/api
<b>~/src/acme/api</b>  8 ignored, by 5 rules
  <span class="dim u">rule</span>                    <span class="dim u">pattern</span>        <span class="dim u">ignored</span>
  <span class="dim">.gitignore:3</span>            __pycache__/   src/api/__pycache__/, tests/__pycache__/
  <span class="dim">.gitignore:7</span>            *.log          debug.log, logs/web.log, logs/worker.log
  <span class="dim">.gitignore:12</span>           build/         build/
  <span class="dim">web/.gitignore:1</span>        dist/          web/dist/
  <span class="dim">~/.config/git/ignore:2</span>  node_modules/  web/node_modules/

<b>worth a look</b>
  <span class="problem">committed, not ignored</span>  <span class="problem">deploy/server.key</span>  may hold a private key, to revoke if it was pushed
  <span class="manual">committed, but ignored</span>  docs/build/api.md, docs/build/index.md  <span class="dim">.gitignore:12 build/</span>
  <span class="manual">ignored only for you</span>    web/node_modules/  <span class="dim">~/.config/git/ignore:2 node_modules/</span>
</code></pre>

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

<pre class="mgit-term"><code><span class="p">$</span> mgit r i ~/src
<b>acme/api</b>
  <span class="problem">committed, not ignored</span>   <span class="problem">deploy/server.key</span>  may hold a private key, to revoke if it was pushed
<b>acme/web</b>
  <span class="manual">missing from .gitignore</span>  node_modules/  <span class="dim">(package.json)</span>
<span class="dim">nothing worth a look in 14 other checkouts</span>
</code></pre>

## For other tools

`--json` includes every ignored entry and hint, by checkout, even if there's only one. To list repos
missing a rule, use `jq`.

```console
$ mgit r i --json ~/src | jq -r '.checkouts[] | select(any(.hints[]?; .kind == "missing")) | .name'
acme/web
```
