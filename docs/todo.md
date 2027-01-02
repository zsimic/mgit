# TODO

## Model GitLab namespaces

GitLab support is partial, but workable: a clone rule matches a fixed number of groups, so it takes
[one rule per depth](../guide/config.md#more-hosts). mgit has no model for a namespace with an
arbitrary number of subgroups. See also the
[workspace layout discussion](https://github.com/zsimic/mgit/issues/8) for background
on checkouts at different depths.

### Pasted links can lose the project name

With only the rule below, `mgit clone -n https://gitlab.com/group/sub/repo` proposes to clone
`https://gitlab.com/group/sub.git`. In a list (`mgit clone -`), all the repos of `group/sub` are taken
for that one.

```ini
[clone]
gitlab.com/{owner}/{name} = ~/src/{owner}/{name}
```

An existing `origin` has no such problem, nor a link that tells where the repo ends (`.git`, SSH,
`/-/`): a rule must match all of it, see [clone](./clone.md#from-a-link-to-a-checkout).

### Old links can gain a level

With a rule per depth, the reverse happens: `https://gitlab.com/group/repo/issues/3`, an old link
without `/-/`, is taken for the repo `group/repo/issues`, as the deepest rule that fits wins.

### Where to start

- Know where the repo ends in a link, [per host](#know-where-a-repo-ends-per-host): it closes most of
  both gaps above.
- Decide how rules should capture nested namespaces and map them back from folders.
- Add the link forms to `LINKS` in `tests/test_clone.py`.

## Know where a repo ends, per host

A plain `https://gitlab.com/group/sub/repo` page looks like `https://github.com/owner/name/pulls`: only
the host tells them apart. `Link` could know that:

- **github.com**: a repo is always `owner/name`. What follows is a page, and with a `.git` or over SSH,
  any other number of levels is no GitHub repo: an error saying so, rather than "no rule matches".
- **gitlab.com**: a repo is all that comes before `/-/`, and the whole path without one. Old links have
  no `/-/`: stop at the names [no project can have](https://docs.gitlab.com/user/reserved_names/)
  (`tree`, `blob`...). `issues` isn't one of them, `/issues/3` stays a guess.
- **Other hosts**: as now, unless the config says which kind they are (a GitHub Enterprise, one's own
  GitLab). To decide: a section such as `[forges]`.

## Clean up what's left behind on `origin`

`mgit groom` starts from local branches, and deletes the upstream of those that go. A merged branch
without a local one stays on `origin`: it was deleted locally by other means, or it's from somebody
else. These pile up, unless GitHub is told to delete a branch once it's merged.

- An option such as `mgit groom --remote`, never the default: these can be other people's branches.
- Same evidence as for local ones, and deleted with the same lease, see [safety](./safety.md).
- To decide: what must stay, although all of its work is on the default branch? A long-lived branch
  (`develop`, `release/1.x`), or a new one without any commit yet.
- To decide: all of them, or only those whose last commit is mine?
