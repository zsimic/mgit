# Ignored

`mgit report ignored` (`mgit r i`): what git ignores in a checkout, **which rule says so**, and what
looks like a mistake. No network, nothing changed. What users see is in the
[guide](../guide/ignored.md).

`Ignored` (`src/mgit/ignored.py`) has the entries, each with its `Rule`, and the `Hint`s; `KnownFiles`
tells the files nobody means to commit, `Tooling` what a kind of project should ignore;
`render.IgnoredReport` words the rows. On a workspace, only the hints (`IgnoredReport.overview()`): the
rules mean little side by side.

## What's ignored, and why

- **Not `git status --ignored`**: it walks into every ignored folder, 7 s on a checkout where
  `git ls-files --directory` takes 0.02 s, a folder ignored as a whole being one entry.
- `git check-ignore` gets all the paths at once. `--no-index`, or it says nothing of committed files.
- `ls-files` also lists folders that only hold ignored files: they have no rule, and are left out. A
  file without one (`check-ignore` didn't recognize its name) is shown as such, never dropped.
- `check-ignore -v` gives the last rule matching, **even one saying not to ignore** (`!*/`): no rule,
  then.
- **A folder with a `*` in its own `.gitignore`** (`uv venv` makes them) is listed by git along with all
  it holds: one entry here.
- `check-ignore` **stops at a committed file whose folder is now a symbolic link**, with no answer for
  the ones after: these are left out before.
- Rules matching nothing aren't listed: a `.gitignore` made from a template has dozens.

## Hints

Not verdicts: mgit can't know what was meant, so the exit code stays 0. `HintKind` has them.

**The point is to help see what's wrong with a `.gitignore`**, like a `.venv/` missing from it. It's not
a security scanner, others do that far better: a private key gets a heads-up, no more. When in doubt,
stay quiet.

- **Few well-known names, and quiet folders** (tests, examples, docs, dependencies), both in
  `KnownFiles`: what's in there is made up, or someone else's, even a real key gets no hint. For
  *committed, but ignored*, any name counts, in any folder.
- **A look inside when the name isn't enough**: `*.pem` and `*.key` only count when they hold a private
  key, `venv/` when it has a `pyvenv.cfg`. By name alone, a certificate bundle, a public key and
  typeshed's `venv` module were all found, wrongly.
- **Not `.env`**: frontend projects commit theirs, with public settings (`VITE_SITE_URL`), telling them
  apart is a scanner's job. Nor `*token*` or `*secret*`: hundreds of files in the venvs of one machine,
  `token.py` first.
- **Committed, but ignored** leaves out a `.gitkeep`, a `.gitignore` ignored by the `*` next to it, and
  whatever a `.gitignore` in a folder of tests ignores: it's a fixture (7 rows for black). Rules at the
  root do count for tests.
- **Ignored only for you** leaves out `.DS_Store` and the like (`is_personal`): the user's own file is
  the right place for them. And a folder that ignores itself: it's ignored for everyone, though its row
  can show the user's rule, which git looks at first.
- **Missing from `.gitignore`** asks git about files that may not exist, for the few folders a project
  file at the root implies (`Tooling.known`): there's no list of what to ignore per language or editor,
  an editor's files belong in each user's own file. Only the root's `.gitignore` counts, so a `.venv/`
  that ignores itself is still said to be missing: harmless, but it's what the `.gitignore` is for.
  Asked with a file in the folder: `*.pyc` does as well as `__pycache__/`. On 66 checkouts, 13 of 37
  Python projects lack `.venv/`, 3 `__pycache__/`; none of the Node, Rust, Maven and Gradle ones (4 to
  10 of each, 2 for Maven) lacks its own.
- For a private key, the advice is to revoke it: once pushed, neither `git rm --cached` nor rewriting
  the history is any help.

Before changing a name or a folder, compare `mgit r i <folder>` before and after, on many real repos. On
59 checkouts (2026-12-22), 3 had private keys: a signing one, others made for tests or benchmarks.
Benchmarks became quiet since, a folder called `suites` didn't: it can be a product's. Gradle's
`javaRestTest` and the like are quiet, in camel case only (not `latest`): elasticsearch had 25 keys in
them.

## `--json`

Every entry with its rule, and every hint with all its paths, for a workspace too (`checkouts`, by
name). An interface once released, as for [`contributors`](./contributors.md#--json): add keys, don't
rename them, nor the values of `kind` (`committed-ignored`), made from `HintKind`'s names: renaming one
there changes the JSON, rewording the text shown doesn't.

## Rejected, or not now

- **"Ignored, but maybe shouldn't be"**. Lock files: the 5 checkouts it found all ignore `uv.lock` on
  purpose. A file of a kind its folder has committed ones of: found nothing, and a fresh clone can't
  tell, what its authors ignore isn't in it. *Committed, but ignored* shows the rules that are too
  broad, once they hit a committed file.
- **Sizes** (`--size`): the one slow part, and not what the command is for. If it's ever done: a
  copy-on-write clone (APFS) or a hard-linked file reports its full size, deleting it frees less; a
  folder can hold real work (linked worktrees, nested repos); and the walk has to stop on Ctrl-C by
  itself, `in_parallel()` only interrupts git.
- **Deleting any of it**: `git clean -dfX` does, and takes `.env` too, which the guide warns about.
