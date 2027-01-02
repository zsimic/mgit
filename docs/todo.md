# TODO

## Model GitLab namespaces

A clone rule matches a fixed number of groups, so a GitLab takes
[one rule per depth](../guide/config.md#more-hosts). mgit has no model for a namespace with an arbitrary
number of subgroups. To decide: how a rule captures them, and maps them back from folders. See also the
[workspace layout discussion](https://github.com/zsimic/mgit/issues/8) for background on checkouts at
different depths.

## Know where a repo ends on other hosts

github.com and gitlab.com are [known](./clone.md#where-the-repo-ends). On another host,
`https://git.example.com/group/sub/repo` can be a repo on someone's own GitLab, or the page of one on a
GitHub Enterprise, so the rules decide:

- With a rule for two levels only, it's taken for `group/sub`. In a list (`mgit clone -`), all the repos
  of `group/sub` are taken for that one.
- With a rule per depth, `https://git.example.com/group/repo/issues` is taken for a repo called
  `issues`.

A link that tells where the repo ends (`.git`, SSH, `/-/`) has no such problem, nor does an `origin`.

To decide: how the config says which kind a host is, with a section such as `[forges]`. `RepoPaths` in
`src/mgit/config.py` has the two kinds already. It would break nothing for those who don't use it.

## Clean up what's left behind on `origin`

`mgit groom` starts from local branches, and deletes the upstream of those that go. A merged branch
without a local one stays on `origin`: it was deleted locally by other means, or it's from somebody
else. These pile up, unless GitHub is told to delete a branch once it's merged.

- An option such as `mgit groom --remote`, never the default: these can be other people's branches.
- Same evidence as for local ones, and deleted with the same lease, see [safety](./safety.md).
- To decide: what must stay, although all of its work is on the default branch? A long-lived branch
  (`develop`, `release/1.x`), or a new one without any commit yet.
- To decide: all of them, or only those whose last commit is mine?
