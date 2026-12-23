# TODO

## Model GitLab namespaces and preserve the full repo path in `clone repair`

GitLab support is partial. Clone rules can match a fixed number of groups, but mgit has
no model for a namespace with an arbitrary number of subgroups. See also the
[workspace layout discussion](https://github.com/zsimic/mgit/issues/8) for background
on checkouts at different depths.

### Reproduced with a throwaway checkout

With the rule below, give a throwaway checkout at `~/src/group/repo` the origin
`https://gitlab.com/group/sub/repo.git`. Run `mgit clone repair -n ~/src/group/repo`.

```toml
[clone]
"~/src/{owner}/{name}" = "gitlab.com/{owner}/{name}"
```

The preview proposes `https://gitlab.com/group/sub.git`, dropping the project name.
If the shorter URL answers, repair can redirect `origin` to a different repo.
Only the preview was run.

### Where to start

- [Clone](./clone.md) accepts prefixes so pasted links can include file and review paths.
  GitLab's `/-/` marks that boundary on web links. A Git remote URL already names the full repo.
- `FolderAudit._judged()` passes the origin through `MgitConfig.place()`. `CloneRule.placement()`
  takes only the matched prefix. Compare `CloneTarget._inspect()`, which uses `origin_repo()`
  for the whole path. [Repair](./audit.md#repair) checks reachability with `ls-remote`.
- Decide how rules should capture nested namespaces and map them back from folders.
  A rule that leaves part of an origin unmatched should never authorize a URL rewrite.
- Cover this in `tests/test_clone.py` using `local_ssh()` with both repos reachable. Check
  audit, preview and actual repair, plus ordinary GitLab links and intentional URL changes.
- Then drop the warnings in the [audit guide](../guide/audit.md#repair) and in [tune](./tune.md).
