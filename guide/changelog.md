# Changelog

## 3.0.0

### Added

- `mgit guide`: what [coding agents](https://zsimic.github.io/mgit/commands/#coding-agents) should know
  before using mgit. A skill that points to it comes with the package.
- `mgit groom --dry-run` (`-n`): shows which branches would go, and what would stop it

### Changed

- Options must be given in full: `--dry` isn't taken for `--dry-run` anymore
- `mgit groom` names the branch it deletes on `origin`, when it's not called like the local one

### Fixed

- `mgit groom ""` cleaned up all the checkouts of the current folder, easy to run by mistake in a script
  (`"$dir"` with `dir` not set). An empty folder name is now refused.
- `mgit groom` deleted a branch on `origin`, then failed to delete the local one, if it was in use: in
  another worktree, or being rebased or bisected. It now keeps both.
- `mgit nosuch` says there's no such command or folder, instead of showing the help of `mgit status`
- `mgit --short` works, as `mgit status --short` does
- An unknown option shows the usage of the command it was given to, not the one of `mgit`
