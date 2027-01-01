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

```toml
[clone]
"~/src/{owner}/{name}" = "gitlab.com/{owner}/{name}"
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
  GitLab). To decide: a setting in `[hosts]`.

## Clean up what's left behind on `origin`

`mgit groom` starts from local branches, and deletes the upstream of those that go. A merged branch
without a local one stays on `origin`: it was deleted locally by other means, or it's from somebody
else. These pile up, unless GitHub is told to delete a branch once it's merged.

- An option such as `mgit groom --remote`, never the default: these can be other people's branches.
- Same evidence as for local ones, and deleted with the same lease, see [safety](./safety.md).
- To decide: what must stay, although all of its work is on the default branch? A long-lived branch
  (`develop`, `release/1.x`), or a new one without any commit yet.
- To decide: all of them, or only those whose last commit is mine?

## Fewer traps in `mgit guide`

`mgit guide` has to warn about each of these. Once one is done, remove its warning from
`src/mgit/guide.md`, and update the [guide](../guide/commands.md).

### Take links in more commands

Only `clone` and `info` do. The others take a link for a folder:
`mgit pull https://github.com/psf/black` says that `.../https:/github.com/psf/black` does not exist. For
a repo that's cloned, `mgit <link>`, `mgit pull <link>` or `mgit report health <link>` could go to its
checkout.

- Go through all commands, and pick which ones: those that work on one checkout, not `overview` for
  example. `mgit commands` and `--help` must then tell them apart: `FOLDER` and `CHECKOUT` don't say it.
- `add_folder_argument()` makes it a `Path` right away, which turns `https://` into `https:/`: look for
  a link before that.
- Without a scheme, `my.projects/api` is a link for `Link.looks_like()`, and can be a folder too. Only
  take `https://...` and `git@...`, or let an existing folder win.
- To decide: what if the repo isn't cloned? An error that says to run `mgit clone <link>`, or clone it.

### Fetch in `mgit clone` when the repo is already there

It says `already cloned`, however old the last fetch is.

- Only when that's old: `Snapshot.is_fresh` tells, as for `mgit report health`. `ccd` to a checkout is
  instant today, and would otherwise wait for the network each time.
- Offline, or if the fetch fails: a warning, `--print` must still give the folder. No fetch with `-n`.
- To decide: is a fetch enough? The files stay as they were, so whoever reads the code still reads the
  old one. `Checkout.safe_pull()` would update them, and refuses when there's local work.
- To decide: the same for each repo of a list (`mgit clone -`)?
