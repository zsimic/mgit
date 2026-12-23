# `mgit report ignored [checkout]`

What git ignores in a checkout, **and which rule says so** (`mgit r i`): to understand one's
`.gitignore`, and to spot what's ignored but shouldn't be, or isn't but should. A first version to
iterate on. One checkout (`single_only`), the current one by default, no network, nothing changed.

Sketch, the first part being this repo's on 2026-12-22, the second made up:

```console
$ mgit report ignored
~/github/mgit  10 ignored, by 8 rules
  .gitignore:5             .*cache       .mypy_cache/, .pytest_cache/
  .gitignore:7             *.lock        uv.lock
  .gitignore:9             .idea/        .idea/
  .gitignore:12            __pycache__/  src/mgit/__pycache__/, tests/__pycache__/
  .gitignore:14            *.egg*        src/mgit.egg-info/
  .gitignore:15            .tox/         .tox/
  .gitignore:16            .venv*/       .venv/
  ~/.config/git/ignore:1   _tmp/         _tmp/

worth a look
  committed, not ignored   api/.env  may hold secrets: if it was pushed, revoke them
  committed, but ignored   docs/build/index.md, docs/build/api.md  .gitignore:21 build/
  ignored only for you     .env  ~/.config/git/ignore:2 .env
```

## What's ignored, and why

- `git ls-files -z --others --ignored --exclude-standard --directory` lists the entries, a folder
  ignored as a whole being one entry: 0.01 s here. Not `git status --ignored`, which walks into every
  ignored folder: 7 s on a checkout where this takes 0.02 s.
- `git check-ignore -z -v --no-index --stdin`, given them all at once, says which rule ignores each:
  its file, line and pattern. The last rule matching wins, as git has it.
- **An entry with no rule of its own is left out when it's a folder**: `ls-files` also lists the
  folders that only hold ignored files. With `*.pyc`, it gives `pkg/`, `pkg/__pycache__/` and
  `pkg/__pycache__/c.pyc`, only the last one has a rule. A file with no rule found (a `\r` in its name,
  which text mode changes) is shown without one, never dropped.
- One row per rule, in the order of its file, as one reads a `.gitignore`: the repo's own files, then
  `.git/info/exclude`, then the global `core.excludesFile`, which only applies to this user. A few
  entries per rule, then `+3 more`.

Rules matching nothing aren't listed: a `.gitignore` made from a template has dozens. `--json` has every
entry, with its rule.

## Worth a look

Hints, not verdicts: mgit can't know what was meant. The section is left out when there's nothing,
and the exit code stays 0. Each is a kind of its own, the likely secrets first, in red:

1. **Not ignored, but should be**: files committed, or untracked and one `git add .` away from it
   (`git ls-files -z --cached --others --exclude-standard`), with a [well-known name](#well-known-names).
2. **Committed, but ignored** (`git ls-files -z --cached --ignored --exclude-standard`, then
   `check-ignore` as above): a file committed by mistake, or a rule too broad. Shown by rule, most
   files first, the global rules last: a matter of the user's own taste, not the repo's mistake.
   Left out: a `.gitignore` or `.gitkeep` matched by its own folder's `*` or `/*`, a common idiom.
3. **Ignored only for you**: a well-known name ignored by the global file or `.git/info/exclude` alone.
   Anyone else's `git add .` takes it, the repo's `.gitignore` should have it.
4. **Ignored, but maybe shouldn't be**: the hardest to tell. To try: a file of a kind its folder has
   committed ones of (`lib/` ignored for a build, hiding `src/lib/util.py`), a lock file (`uv.lock`
   above, caught by `*.lock`: meant here, often not elsewhere). Kept only if it proves quiet on real
   repos.

### Well-known names

- **Secrets**: `.env` and `.env.<name>`, but for `.env.example`, `.sample`, `.template`, `.dist` and
  `.defaults`; `id_rsa` and the like; `*.pem` and `*.key` **only when they hold a `PRIVATE KEY`** (the
  first lines are read, never shown).
- **Generated**: `__pycache__/`, `*.pyc`, `.venv/`, `.tox/`, `node_modules/`, `.DS_Store`... `venv/` only
  with a `pyvenv.cfg` in it.
- Neither in a folder of tests, fixtures, examples or docs, nor inside a dependency folder.

Tried by name on the committed files of 14 public repos (2026-12-22, some 36,000 files): the folders
of tests and docs left out, 3 were left, all wrong, and all gone with the two checks above (a
certificate bundle, a public key, typeshed's `venv` module). **Not `*token*` nor `*secret*`**: with
`*.pem`, `*.key` and `.env*`, they matched 387 files in the venvs of this machine, `token.py` and
`_tokenizer.py` first.

For a secret, the advice is to revoke it: once pushed, `git rm --cached` is no help, nor is rewriting
the history.

## Later, maybe: sizes

What ignored folders take on disk, with an option (`--size`): handy, but not what the command is
for, and the one slow part. Found while looking into it:

- "Up to": a copy-on-write clone (APFS) reports its full size, as does a file hard-linked from
  elsewhere (a package cache). Deleting it frees less.
- A folder can hold real work: linked worktrees and nested repos, found by their `.git`, to be marked
  as such.
- Ages are the last change, not the last use: a venv used daily doesn't change.
- The walk has to stop on Ctrl-C by itself: `in_parallel()` interrupts git, not Python code (4 s
  to come back in a test, however long the walk takes in general). It skips what it can't read,
  saying so, and stays on one file system.
- mgit never deletes any of it. The guide should warn about `git clean -dfX`, which takes `.env` too.

## Later, maybe: a workspace

Made for one checkout. Across a workspace, the rules mean little side by side, only the "worth a
look" part could: one row per checkout that has any. To think over once it works on one.

## Tests

One cached template checkout, one CLI test: rules from a nested `.gitignore`, `.git/info/exclude` and
a global file, a rule overridden by a later one, a folder holding only ignored files, and each kind of
hint with a look-alike that must stay quiet (`.env.example`, a certificate, a `.env` in `tests/`). No
real-looking key in the repo: the test writes the `PRIVATE KEY` line itself. No `git status` run.
