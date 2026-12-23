# Changelog

The highlights of each version, the [guide](https://zsimic.github.io/mgit/) has the details.

## 2.5.1

- Fixed crashes when the current folder was deleted, and on a config file with a plain value where a
  table belongs (`hosts = "x"`): both are now a clear error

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
