# Changelog

## 2.5.0

### Added

- `mgit report contributors` (`mgit r c`): who wrote the commits on the default branch, one row per
  person whatever the names and addresses they used, bots apart. `--since 90d` for a shorter window,
  `--lines` to count the lines they added and removed too, `--agents` for how many of their commits a
  coding agent signed (`Co-authored-by`, `Assisted-by`), `--trend` for when they made them, `--json` for other tools (`--emails` to have the
  addresses people used in it)
- `mgit report health` (`mgit r h`): whether a project is alive and how many people carry it: activity, releases,
  license, and from GitHub whether it's archived, its issues and stars. Fetches first when the last fetch is more than 12h
  old, and keeps GitHub's answers as long. `--offline` to use no network,
  `--trend` for how it went over the year
- `mgit report ignored` (`mgit r i`): what git ignores in a checkout and which rule says so, then what's worth a look: files
  committed that shouldn't be (private keys first), committed though ignored, or ignored by your own rules only, and
  what's missing from the `.gitignore`, like `.venv/` in a Python project. On a folder of checkouts, only what's worth a
  look. `--json` for other tools

### Fixed

- `mgit ... | less`, left before the end, could show a traceback
- Text from a repo (commit subjects, branch and file names, git's messages) can't send escape
  sequences to the terminal anymore
- A commit subject, branch name or author email with an unusual line break in it (a form feed, U+2028...)
  made `mgit` or `mgit b` crash

### Changed

- Warnings start with `WARNING`, in orange on a terminal, and the git commands `-vv` lists are dim

## 2.4.0

### Added

- A user guide: <https://zsimic.github.io/mgit/>
- `mgit overview`: where work is pending across many checkouts (changes, unpushed commits,
  groomable branches, stashes, stale fetches), per folder
- `mgit config`: the config file and the files it includes, and anything wrong in them;
  `--path` prints just its path

### Changed

- A folder shows the checkouts directly in it and those along your clone rules' layout, so a
  layout can mix depths ([#8](https://github.com/zsimic/mgit/issues/8))
- `-v` only summarizes the git commands run, after the output; `-vv` lists each one as it runs
- No config file yet? The message shows a first rule to start from, in color
