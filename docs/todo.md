# TODO

## Model GitLab namespaces

A clone rule matches a fixed number of groups, so a GitLab takes
[one rule per depth](../guide/config.md#more-hosts). mgit has no model for a namespace with an arbitrary
number of subgroups. To decide: how a rule captures them, and maps them back from folders. See also the
[workspace layout discussion](https://github.com/zsimic/mgit/issues/8) for background on checkouts at
different depths.

## Clean up what's left behind on `origin`

`mgit groom` starts from local branches, and deletes the upstream of those that go. A merged branch
without a local one stays on `origin`: it was deleted locally by other means, or it's from somebody
else. These pile up, unless GitHub is told to delete a branch once it's merged.

- An option such as `mgit groom --remote`, never the default: these can be other people's branches.
- Same evidence as for local ones, and deleted with the same lease, see [safety](./safety.md).
- To decide: what must stay, although all of its work is on the default branch? A long-lived branch
  (`develop`, `release/1.x`), or a new one without any commit yet.
- To decide: all of them, or only those whose last commit is mine?
