# `mgit report ignored [folder]`

What git ignores in a checkout, or in every checkout of a workspace (`mgit r i`): files committed
though ignored, and the disk ignored files take. All of git's ignore sources count: `.gitignore`
files, `.git/info/exclude` and the global `core.excludesFile` (`--exclude-standard`).

```console
$ mgit report ignored ~/projects/api
tracked, though ignored  2,566 files
  .gitignore:75  .env           2  api/.env, worker/.env
  .gitignore:7   .venv*/    2,563  .venv/bin/activate, .venv/bin/Activate.ps1 ⋯
  .gitignore:3   .*             1  .gitignore
on disk  326 MB in 7 ignored folders and files
  .tox/            190 MB  3w
  .venv/           135 MB  1d
  __pycache__/ ×4    1 MB  1d
```

## Tracked, though ignored

`git ls-files -z --cached --ignored --exclude-standard`, then one `git check-ignore -z -v --no-index
--stdin` for the rule matching each (without `--no-index`, git never calls a tracked file ignored).
Grouped by rule, most files first. Either a file committed by mistake (a whole venv, a `.env`) or a
rule too broad (`.*` matching the `.gitignore` itself): mgit shows both alike. On a 585-checkout
workspace (2026-12-22), 91 checkouts had some.

**Possible secrets first**, in red: a name like `.env*`, `*.pem`, `*.key`, `id_rsa*`, `*token*` or
`*secret*`, with a note that `git rm --cached` doesn't take it out of the history.

## On disk

`git ls-files -z --others --ignored --exclude-standard --directory`: each ignored folder once, not
its files. 0.02 s on a checkout where `git status --ignored` takes 7 s (2026-12-22): its default
mode walks into every ignored folder.

Then each entry's size (`lstat().st_blocks`, symlinks not followed, a hard-linked file once) and
last change (its newest `mtime`), entries of the same name adding up on one row. That walk is the
cost: 4.3 million files, 225 GB, in 93 s on 8 threads for the same workspace, so a workspace gets a
progress display, as `overview` does.

## A workspace

One row per checkout with something to say, biggest first: files tracked though ignored (possible
secrets marked), size on disk, the biggest entry. Then the totals by entry name across the
workspace (`dist/ 122 GB, .tox/ 75 GB ⋯`).

## Tests

One cached template checkout: a tracked file under an ignored folder, a too-broad rule, a
secret-looking name, a hard link. Sizes asserted loosely (file systems round to blocks), and the
`git status --ignored` trap pinned by counting git calls.
