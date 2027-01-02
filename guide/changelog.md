# Changelog

## 3.0.0

### Added

- [`[forges]`](https://zsimic.github.io/mgit/config/#links-to-a-page) for page links on self-hosted
  GitHub and GitLab servers. For ambiguous links on other hosts use an SSH or `.git` clone URL.
- [`[folders]`](https://zsimic.github.io/mgit/rules/#share-rules-with-a-team) in the config: a team can
  share rules, and each person says where the repos go
- `mgit guide`: what [coding agents](https://zsimic.github.io/mgit/commands/#coding-agents) should know
  before using mgit. A skill that points to it comes with the package.
- `mgit find-or-clone`: goes with a
    [`ccd` function](https://zsimic.github.io/mgit/clone/#cd-there-in-one-go) for your shell, that takes
    you to a repo and clones it first if needed
- `mgit clone --pull`: if the repo is already there, updates it as `mgit pull` does
- `mgit fetch --if-old` skips
    [recent fetches and clones](https://zsimic.github.io/mgit/status/#fetch-age)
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
- A rule that can't match any repo is an error: `github.com/{name}`, or one that starts with `https://`
- `mgit clone` accepts links and [exact repo names](https://zsimic.github.io/mgit/clone/#short-names)
  such as `psf/requests`. For a folder use `mgit info ./requests` or `mgit pull ./requests`.
  `mgit info` and `mgit find-or-clone` still search by folder name.
- Untracked files no longer block `mgit pull` or `mgit groom`. Git checks for collisions.
- `mgit clone --print` is gone. If your `ccd` function uses it, replace `mgit clone --print=checkout` or
  `mgit clone --print=any` with `mgit find-or-clone`.
- `mgit report health api` looks for a repo called `api`, by your rules. For the folder, use `./api`.
  Same for `mgit report contributors`.
- `--json` is now alike in all reports:
    - Totals in `contributors` and `health` end in `_count`, including `commit_count`,
        `bot_commit_count` and `wrote_half_count`. Lists such as `trend.commits` stay plural.
    - `contributors`: `trend_starts`, `trend`, `bot_trend` and `agent_trend` are now in `trend`, as
        `starts`, `commits`, `bots` and `agents`. A person's `trend` has `commits` too. `repo` is new.
    - `health` now uses `release_count`, `forge.star_count` and `forge.issues.open_count`
    - `ignored`: one checkout is in a `checkouts` list too, as for a folder of them. Hint kinds
        `committed` and `committed-ignored` are now `tracked` and `tracked-ignored`, since they
        include newly staged files.
- Options must be given in full: `--dry` isn't taken for `--dry-run` anymore
- `mgit groom` names the branch it deletes on `origin`, when it's not called like the local one
- `mgit main` says `switched to main`, as `mgit groom` does

### Fixed

- `mgit main` could discard edits to a file named `main` when the branch was missing
- `mgit groom` distinguishes changes that differ only in whitespace. It keeps an upstream that another
  local branch with unmerged work tracks, and the current branch during a Git operation.
- `mgit pending` finds unpushed commits on other branches even before the current one's first commit
- `mgit upkeep fix-origin` preserves a configured push destination when changing the fetch URL
- `mgit overview --all` continues past an empty folder
- `mgit upkeep audit-clones` and `mgit upkeep fix-origin` continue past a checkout Git can't read
- `mgit upkeep fix-origin` exits with 1 (not 0) when the command of a placeholder
  failed, and says why
- The command of a placeholder isn't run anymore after 8 failures in a row, even if it worked before, or
  once it [exits with 2](https://zsimic.github.io/mgit/rules/#folders-not-in-the-link). An audit could
  wait 10 seconds for each remaining repo. `mgit clone -` tells such a failure once.
- A web link to `gitlab.com/group/sub/repo` is never taken for `group/sub`, when you have no rule for
  subgroups
- `mgit groom ""` cleaned up all the checkouts of the current folder, easy to run by mistake in a script
  (`"$dir"` with `dir` not set). An empty folder name is now refused.
- `mgit groom` deleted a branch on `origin`, then failed to delete the local one, if it was in use: in
  another worktree, or being rebased or bisected. It now keeps both.
- Run from a git hook or alias in a linked worktree, mgit could read or change that repo instead of the
  folder it was given
- Crash on a branch that diverged, with signed commits and git's `log.showSignature`. `mgit pending`
    showed the signature instead of the commit.
- `mgit groom` recognizes squashed and rebased branches with git's `log.follow` too
- A folder that can't be read doesn't stop mgit from showing the checkouts next to it
- `mgit nosuch` says there's no such command or folder, instead of showing the help of `mgit status`
- `mgit --short` works, as `mgit status --short` does
- An unknown option shows the usage of the command it was given to, not the one of `mgit`

## 2.7.0

### Added

- `mgit clone -`: clones the repos of a list of links, one per line on stdin, side by side. The whole
    list is checked first. `--workers N` sets how many are cloned at once (default: 8).

### Changed

- `mgit info` and `mgit clone` take `src/other` for a repo, never for a folder: that's `./src/other`
- They say what's wrong with what they can't read, and with a folder that isn't there. Text before a URL
  (`see https://...`) is refused, not ignored.
- They ask hosts for names of 2 letters too (`uv`), it took 4. A repo's name must start (after a dot or
  not: `.github`) and end with a letter or digit, without `--`: else, give its full URL.
- `mgit clone` refuses to put a checkout inside another repo's, and says so when a file is in the way

### Fixed

- A clone URL is never taken for another repo. With a rule for `gitlab.com/{owner}/{name}` only,
    `gitlab.com/group/sub/repo.git` was cloned as `group/sub`. Now no rule matches it, nor its SSH URL,
    nor links with `/-/`.
- `mgit info ../other` works

## 2.6.0

### Added

- `mgit commands`: all commands at a glance, by category, with what each accepts
- `mgit status --short` and `mgit fetch --short`: one line for a checkout, without its files
- `mgit clone` and `mgit info` find a checkout by part of its name (`ccd pickl` goes to `pickley`), or
  else by part of the name of a folder above it. With any local match, they ask no remote.

### Changed

- `mgit upkeep` groups what's run once in a while. The old names are gone:
    - `mgit clone audit` is now `mgit upkeep audit-clones`
    - `mgit clone repair` is now `mgit upkeep fix-origin`
    - `mgit tune` is now `mgit upkeep speed-up`
- `mgit clone` only clones: no more `mgit clone get`
- `mgit clone -n` doesn't use the network anymore: it shows what your rules say, `mgit info` asks the
    hosts
- `mgit overview`, `mgit upkeep audit-clones` and `mgit upkeep fix-origin` apply to where you are by
  default, as other commands do. For every folder of your clone rules, as `overview` and the audit did:
  use `--all`.
- `mgit report contributors --all` is now `--top all`: `--all` means every folder of your clone rules
- A short name is only taken for a repo when all the hosts that could have it answered: `mgit clone` and
  `mgit info` stop if one can't be reached. They ask for words of 4 to 29 characters only.
- `owner/name` only means the repo of the rule for that very owner, if there is one, not of the same
    name on other hosts
- Case is ignored, as forges do: `nixos/nix` finds `~/src/NixOS/nix`, on Linux too, and a link to
  `Me/tool` follows the rule for `me`. A new clone keeps the case it's given in.
- `mgit --help` shows commands by category too, and tells apart what they take: `CHECKOUT`, `WORKSPACE`,
  `FOLDER` (either one) or `REPO`
- `--color` and `--no-color` apply to `--help` too
- Clearer errors on config mistakes, and on checkouts git can't read: a folder's rows now say why
- `mgit branches --legend` is gone: use `mgit legend`

### Fixed

- `mgit clone repair` (now `mgit upkeep fix-origin`) set `origin` to another repo, when a clone rule
  matched only the start of its URL (repos in GitLab subgroups)
- A checkout named in another case on macOS was called misplaced, and safe to re-clone
- Short names with a dot (`mgit info my.site`), and `owner/name` of repos that a more specific rule
    places elsewhere, were not found
- `owner/name` stood for another repo, when a checkout of that one was in its folder
- `mgit clone me/tool.git` and `...tool.git@v1` links cloned into a folder called `tool.git`
- Crash on folders where git can't read any of the checkouts
- Crash with Python 3.13 when given something huge (a paste gone wrong). Errors show only the start of
    it.

## 2.5.0

### Added

- `mgit report`, a group of commands:
    - `contributors`: overview of contributors (people, agents, bots)
    - `health`: overview of a repo's health (people behind it, pace, license)
    - `ignored`: what git ignores and why, and what looks like a mistake

### Fixed

- Crashes on unusual characters in commits or branch names, and on leaving `mgit ... | less` early

## 2.4.0

### Added

- [User guide](https://zsimic.github.io/mgit/)
- `mgit overview`: where you have work pending, across your workspaces
- `mgit config`: your config, and where it's coming from
- Checkouts can be at different depths in a folder, following your clone rules
  ([#8](https://github.com/zsimic/mgit/issues/8))

### Changed

- `-v` is now a short summary of the git commands run, `-vv` lists them all
