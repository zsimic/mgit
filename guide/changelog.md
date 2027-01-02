# Changelog

## 3.0.0

### Added

- [`[folders]`](https://zsimic.github.io/mgit/rules/#share-rules-with-a-team) in the config: a team can
  share rules, and each person says where the repos go
- `mgit guide`: what [coding agents](https://zsimic.github.io/mgit/commands/#coding-agents) should know
  before using mgit. A skill that points to it comes with the package.
- `mgit find-or-clone`: goes with a
    [`ccd` function](https://zsimic.github.io/mgit/clone/#cd-there-in-one-go) for your shell, that takes
    you to a repo and clones it first if needed
- `mgit clone --pull`: if the repo is already there, updates it as `mgit pull` does
- `mgit fetch --if-old`: doesn't fetch again what was fetched in the last 12 hours
- `mgit groom --dry-run` (`-n`): shows which branches would go, and what would stop it
- `-s` is short for `--short`, in `mgit status` and `mgit fetch`
- `mgit report health` and `mgit report contributors` take a link or a short name, for a repo that's
  already cloned

### Changed

- The config file is now `mgit.ini`, next to the former `mgit.toml`, which isn't read anymore.
    [Rewrite your rules](https://zsimic.github.io/mgit/config/) with the repo first, and no quotes:
    `github.com/me/{name} = ~/github/{name}`. `[hosts]` is split in `[aliases]`, `[fetch]` and `[push]`.
- `include` is gone: mgit reads [all `.ini` files](https://zsimic.github.io/mgit/rules/#several-files)
    next to `mgit.ini`
- `[placeholders]` is now
    [`[commands]`](https://zsimic.github.io/mgit/rules/#folders-not-in-the-link). The command gets the
    repo's `{url}` and prints one folder name. If it prints nothing, the next rule that matches applies.
    `cached` and `folders` are gone: the command can do both, and takes your folder as `{folder}`.
- `[bots]` has names and addresses, one per line, with `*` for anything, instead of regular expressions
- `mgit clone requests` goes by your [clone rules](https://zsimic.github.io/mgit/clone/#short-names)
    only, instead of settling for any clone with that in its name. `mgit info` still searches.
- `mgit clone --print` is gone. If your `ccd` function uses it, replace `mgit clone --print=checkout` or
    `mgit clone --print=any` with `mgit find-or-clone`.
- `mgit report health api` looks for a repo called `api`, by your rules. For the folder, use `./api`.
    Same for `mgit report contributors`.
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
