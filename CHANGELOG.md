# Changelog

## 2.6.0

- New `mgit commands`: all commands at a glance, by category, with what each accepts
- New `mgit upkeep` command group, for what's run once in a while. Renamed, the old names are gone:
    - `mgit clone audit` is now `mgit upkeep audit-clones`
    - `mgit clone repair` is now `mgit upkeep fix-origin`
    - `mgit tune` is now `mgit upkeep speed-up`
- `mgit clone` only clones: no more `mgit clone get`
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
