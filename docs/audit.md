# Audit clones, fix origins

`mgit upkeep audit-clones` and `mgit upkeep fix-origin`.
Read the [guide](../guide/audit.md) for verdicts and [config](./config.md) for the layout.
`Cloner.audit()` in `src/mgit/clone.py` scopes a `FolderAudit` to a folder the rules cover, or to
one checkout in such a folder. `info` uses that last path too. `audit_all()` (`--all`) takes each
of `MgitConfig.roots()`.

## What the scan can tell

- `Layout` stops at a checkout. Audit also looks one level into unexpected visible directories
  to catch misplaced clones. Unlike workspace status it can report hidden entries.
- Workers read the effective `origin`, try placement and record a possible `OriginRepair`
  separately from the verdict. A misplaced or duplicate checkout can still need a URL fix.
- `_relate()` compares clones within this audit, excluding linked worktrees. For a repeated repo
  it prefers a correctly placed copy, otherwise the first by path. Among remaining clones,
  a shared root commit (smallest oid if several) is a hint only. `--list` includes these even
  when the verdict is OK. Only non-OK verdicts affect audit's exit status.
- `LocalWork.lost()` checks changes (those ignored in submodules too), stashes, commits absent from
  remote-tracking refs and additional worktrees for misplaced, duplicate and some unmatched clones.
  Its "no local work found" message excludes ignored files and local-only tags. Stale refs can
  mislead. When Git can't read a checkout, its entry says so and the audit goes on: never take a
  failed read for no work. Moving a clone can break absolute paths in virtual environments,
  worktrees and IDE settings, so mgit neither moves nor removes it.

## Renamed repos

When an origin parses but matches no rule, `_renamed()` reads rules backwards from the path.
Only candidates on the same host qualify. Without candidates it skips the network. Otherwise
exactly one must serve the same nonempty set of `ls-remote` lines as the old URL. This handles
redirects after a transfer. An identical mirror can look the same. With no unique match the
verdict remains `origin matches no rule`.

## Fix origin

`fix-origin -n` runs the audit, including rename probes and placeholder commands, then prints
planned writes. Without `-n`, it checks proposed URLs with `ls-remote <url> HEAD` before writing.
That only shows a repo is there, not that it's the same one: placement has to
[match the whole origin](./clone.md#from-a-link-to-a-checkout).

`OriginRepair.commands` sets fetch first, adding a push URL only when needed. If the current fetch URL
doubles as the desired push URL, preserve it with an explicit `pushurl` when fetch changes. Re-reading
effective URLs catches `insteadOf` surprises. A later error doesn't roll back earlier writes. Its exit
status reflects failed fixes, and [commands](./config.md#commands) that failed: what those checkouts
need isn't known, the others are still fixed. Run the audit again to find remaining verdicts.
