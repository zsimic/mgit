# Changelog

## 2.4.1

### Fixed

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
