# Changelog

## 2.7.0

- New `mgit clone -`: clones the repos of a list of links, one per line on stdin, side by side. The
  whole list is checked first. `--workers N` sets how many are cloned at once (default: 8).
- A clone URL is never taken for another repo: with a rule for `gitlab.com/{owner}/{name}` only,
  `gitlab.com/group/sub/repo.git` was cloned as `group/sub`. Now no rule matches it, nor its SSH URL,
  nor links with `/-/`.
- `mgit info` and `mgit clone` take `src/other` for a repo, never for a folder: that's `./src/other`
- `mgit info` and `mgit clone` say what's wrong with what they can't read, and with a folder that isn't
  there. Text before a URL (`see https://...`) is refused, not ignored.
- `mgit info` and `mgit clone` ask hosts for names of 2 letters too (`uv`), it took 4. A repo's name
  must start (after a dot or not: `.github`) and end with a letter or digit, without `--`: else, give
  its full URL.
- Fixed `mgit info ../other`
- `mgit clone` refuses to put a checkout inside another repo's, and says so when a file is in the way

## 2.6.0

- New `mgit commands`: all commands at a glance, by category, with what each accepts
- New `mgit upkeep` command group, for what's run once in a while. Renamed, the old names are gone:
    - `mgit clone audit` is now `mgit upkeep audit-clones`
    - `mgit clone repair` is now `mgit upkeep fix-origin`
    - `mgit tune` is now `mgit upkeep speed-up`
- `mgit clone` only clones: no more `mgit clone get`
- `mgit clone` and `mgit info` find a checkout by part of its name (`ccd pickl` goes to `pickley`), or
  else by part of the name of a folder above it. With any local match, they ask no remote.
- A short name is only taken for a repo when all the hosts that could have it answered: `mgit clone` and
  `mgit info` stop if one can't be reached. They ask for words of 4 to 29 characters only.
- `mgit status --short` and `mgit fetch --short`: one line for a checkout, without its files
- Fixed short names with a dot (`mgit info my.site`), and `owner/name` of repos that a more specific
  rule places elsewhere: they were not found
- `owner/name` only means the repo of the rule for that very owner, if there is one, not of the same
  name on other hosts
- Case is ignored, as forges do: `nixos/nix` finds `~/src/NixOS/nix`, on Linux too, and a link to
  `Me/tool` follows the rule for `me`. A new clone keeps the case it's given in.
- Fixed a checkout called misplaced, and safe to re-clone, when named in another case on macOS
- Fixed `owner/name` standing for another repo, when a checkout of that one was in its folder
- Fixed `mgit clone me/tool.git` and `...tool.git@v1` links cloning into a folder called `tool.git`
- `mgit clone -n` doesn't use the network anymore: it shows what your rules say, `mgit info` asks the
  hosts
- Removed `mgit branches --legend`: use `mgit legend`
- `mgit --help` shows commands by category too
- Help tells apart what commands take: `CHECKOUT`, `WORKSPACE`, `FOLDER` (either one) or `REPO`
- `mgit overview`, `mgit upkeep audit-clones` and `mgit upkeep fix-origin` apply to where you are by
  default, as other commands do. For every folder of your clone rules, as `overview` and the audit did:
  use `--all`.
- `mgit report contributors --all` is now `--top all`: `--all` means every folder of your clone rules
- `--color` and `--no-color` apply to `--help` too
- Clearer errors on config mistakes, and on checkouts git can't read: a folder's rows now say why
- Fixed a crash on folders where git can't read any of the checkouts
- Fixed `mgit clone repair` (now `mgit upkeep fix-origin`) setting `origin` to another repo, when a
  clone rule matched only the start of its URL (repos in GitLab subgroups)
- Fixed a crash with Python 3.13 when given something huge (a paste gone wrong). Errors show only the
  start of it.
- Internal redesign

## 2.5.0

- New `mgit report` command group:
    - `contributors`: overview of contributors (people, agents, bots)
    - `health`: overview of a repo's health (people behind it, pace, license)
    - `ignored`: what git ignores and why, and what looks like a mistake
- Fixed crashes on unusual characters in commits or branch names, and on leaving `mgit ... | less` early

## 2.4.0

- New [user guide](https://zsimic.github.io/mgit/)
- New `mgit overview`: where you have work pending, across your workspaces
- New `mgit config`: your config, and where it's coming from
- Checkouts can be at different depths in a folder, following your clone rules
  ([#8](https://github.com/zsimic/mgit/issues/8))
- `-v` is now a short summary of the git commands run, `-vv` lists them all
