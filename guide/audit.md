# Tidy up old clones

`mgit upkeep audit-clones` compares existing checkouts with your [clone rules](config.md).
It leaves checkouts in place and keeps their URLs unchanged.

<pre class="mgit-term"><code><span class="p">$</span> mgit upkeep audit-clones ~/projects
<b>~/projects  5 checkouts, </b><span class="default">2 ok</span>
  <span class="dim">rule git.example.com/acme/{group}-{name} -> ~/projects/{group}/{name}</span>
  <span class="problem">no origin</span>               1  <span class="dim">web/none</span>
  <span class="problem">origin matches no rule</span>  1  <span class="dim">old/plato</span>
  <span class="manual">misplaced</span>               1  <span class="dim">web/ui-kit</span>
  <span class="manual">same history</span>            2  <span class="dim">web/kit, web/kit-fork</span>
</code></pre>

Without a folder, it audits the checkout you're in, or else the current folder. Use `--all`
to audit every folder your rules place checkouts in. Add `--list` for details
on flagged entries. The exit code is 1 if anything fails the audit. `same history` alone is a hint about
possible forks or copies and doesn't affect the exit code.

## Verdicts

| Verdict | Means |
| --- | --- |
| `no origin` | There's no remote named `origin` |
| `origin matches no rule` | No rule covers its host and full repo path (GitLab subgroups need [their own rule](config.md#more-hosts)) |
| `rule needs a folder` | A [shared rule](rules.md#share-rules-with-a-team) covers it, once you say which folder to use |
| `not placeable` | Two rules tie, or the command of a [placeholder](rules.md#folders-not-in-the-link) has no answer |
| `misplaced` | Your rules put this repo in another folder |
| `duplicate` | Another checkout has the same repo |
| `unexpected file` or `folder not a checkout` | It doesn't fit the layout your rules describe |
| `origin not canonical` | The fetch or push URL differs from your [host settings](rules.md#the-url-in-origin) |

Before removing a clone, check for local work. `--list` can flag changes, stashes, unpushed
commits and other worktrees. `no local work found` relies on your last fetch for remote
branches. `can't tell its local work` means Git couldn't read that clone: look into it before
removing anything. Check ignored files such as `.env` and local-only tags yourself.

## Fix origins

Preview the proposed URL changes first.

```sh
mgit upkeep fix-origin -n ~/projects
```

Check that each new URL names the right repo.

Audit and preview can contact remotes to infer a rename when the old URL matches no rule.
Identical refs can also mean a copy.

Run `mgit upkeep fix-origin ~/projects` to apply the changes. It checks that new URLs answer first.
It can update `origin` even for misplaced checkouts. It never moves or deletes them.

The exit code is 1 if a URL couldn't be fixed, or if the command of a
[placeholder](rules.md#folders-not-in-the-link) failed. The other checkouts are still fixed.
