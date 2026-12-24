# TODO

## Model GitLab namespaces

GitLab support is partial, but workable: a clone rule matches a fixed number of groups, so it takes
[one rule per depth](../guide/config.md#more-hosts). mgit has no model for a namespace with an
arbitrary number of subgroups. See also the
[workspace layout discussion](https://github.com/zsimic/mgit/issues/8) for background
on checkouts at different depths.

### Pasted links can lose the project name

With only the rule below, `mgit clone -n https://gitlab.com/group/sub/repo.git` proposes to
clone `https://gitlab.com/group/sub.git`. A link to an issue of that repo does the same.

```toml
[clone]
"~/src/{owner}/{name}" = "gitlab.com/{owner}/{name}"
```

An existing `origin` has no such problem: a rule must match all of it, see
[clone](./clone.md#from-a-link-to-a-checkout).

### Old links can gain a level

With a rule per depth, the reverse happens: `https://gitlab.com/group/repo/issues/3`, an old link
without `/-/`, is taken for the repo `group/repo/issues`, as the deepest rule that fits wins.

### Where to start

- `link_segments()` drops what says where the repo ends: GitLab's `/-/`, a final `.git`, an
  SSH URL. When a link has one, `Cloner.find()` could place it with `whole=True` too.
- A plain `https://gitlab.com/group/sub/repo` page has none of these, and looks like
  `https://github.com/owner/name/pulls`. Only the host could tell them apart.
- Decide how rules should capture nested namespaces and map them back from folders.
- Add the link forms to `LINKS` in `tests/test_clone.py`.
