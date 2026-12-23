# Tidy up old clones

`mgit clone audit` compares existing checkouts with your [clone rules](config.md).
It leaves checkouts in place and keeps their URLs unchanged.

```console
$ mgit clone audit ~/projects
~/projects  5 checkouts, 2 ok
  rule git.example.com/acme/{group}-{name} -> ~/projects/{group}/{name}
  no origin               1  web/none
  origin matches no rule  1  old/plato
  misplaced               1  web/ui-kit
  same history            2  web/kit, web/kit-fork
```

Omit the folder to check all configured roots. Add `--list` for details on flagged entries.
The exit code is 1 if anything fails the audit. `same history` alone is a hint about possible
forks or copies and doesn't affect the exit code.

## Verdicts

| Verdict | Means |
| --- | --- |
| `no origin` | There's no remote named `origin` |
| `origin matches no rule` | No rule covers its host and repo path |
| `not placeable` | Two rules tie, or a [placeholder](rules.md#folders-not-in-the-link) has no clear value |
| `misplaced` | Your rules put this repo in another folder |
| `duplicate` | Another checkout has the same repo |
| `unexpected file` or `folder not a checkout` | It doesn't fit the layout your rules describe |
| `origin not canonical` | The fetch or push URL differs from your [host settings](rules.md#the-url-in-origin) |

Before removing a clone, check for local work. `--list` can flag changes, stashes, unpushed
commits and other worktrees. Even `nothing local` excludes ignored files such as `.env` and
relies on your last fetch for remote branches.

## Repair

Preview the proposed URL changes first.

```sh
mgit clone repair -n ~/projects
```

Check that each new URL names the right repo.

!!! warning "GitLab subgroups"

    With a rule like `gitlab.com/{owner}/{name}`, a repo in a subgroup (`group/sub/repo`) gets the
    wrong URL, `group/sub`. If the preview shows one, repair the other checkouts one by one instead.

Audit and preview can contact remotes to infer a rename when the old URL matches no rule.
Identical refs can also mean a copy.

Run `mgit clone repair ~/projects` to apply the changes. It checks that new URLs answer first.
It can update `origin` even for misplaced checkouts. It never moves or deletes them.
