# Ignored

`Ignored` in `src/mgit/ignored.py` joins Git's path lists to rules, then derives optional
[review hints](../guide/ignored.md). Workspace text shows hints only. JSON keeps every entry and hint
per checkout, in the same `checkouts` list for a single one. Hint names feed the public `kind` strings.
Hints alone leave exit status zero.

## What Git reports

- `ls-files --others --ignored --directory` counts entire ignored directories once. On one
  checkout this took 0.02 s versus 7 s for `status --ignored`. Separate index reads find
  tracked paths and the subset that matches ignore rules. The "committed" label includes
  newly staged files.
- Batch `check-ignore -v --no-index` so tracked files get rules too. Keep NUL delimiters and
  [lossless paths](./running-git.md#decoding). Filter paths behind symlinks first. One such
  path can abort the whole batch. A final negated rule means the path isn't ignored.
- A directory containing only ignored files may have no rule of its own. Omit that directory
  but keep unmatched files. Conversely, a self-ignoring directory can appear alongside its
  contents. Keep just the directory.

## Keep hints quiet

Hints are a convenience: a heads-up on the most egregious `.gitignore` issues. They aren't a security
scanner, nor exhaustive, and don't advise what to ignore by language or IDE.

Compare `mgit r i <folder>` before and after any change on many real repos. Use
`tests/test_ignored.py` to preserve cases the comparison turns up.

- `KnownFiles` recognizes a few high-confidence names. Check private key headers in candidate
  PEM and key files and look for `pyvenv.cfg` to distinguish ambiguous environment folders
  from source modules. Public certificate bundles and typeshed's `venv` caused false positives.
- Test, benchmark, example, documentation and dependency trees often carry fixtures. Keep
  Gradle's camel-case test names distinct from `latest`. A root rule can still flag tracked
  test files, while rules inside fixture directories are usually intentional.
- Personal files and self-ignoring folders don't need the "only for you" hint. `Tooling`
  uses tracked root project files and probes hypothetical files against the root `.gitignore`.
  That catches self-ignoring `.venv/` folders too. Avoid another hint for an already flagged folder.

## Rejected

- Broad secret names, `.env` and token patterns produce noise in dependencies and frontend
  settings. In a 59-checkout trial some flagged keys belonged to benchmarks. This report
  can't establish whether secrets are present.
- All five lock-file warnings in a trial were intentional. Checking for similar tracked
  neighbors found nothing. A fresh clone often lacks the ignored files altogether.
- Size and deletion require walking ignored directories, which can contain worktrees or real
  work. Hard links and copy-on-write make apparent size a poor estimate of reclaimed space.
  A Python walk would also need its own interrupt handling.
