# Sweep up branches

**`mgit groom` can delete local branches and their upstreams on `origin` without prompting.**
Start with one checkout. An upstream is the branch your local branch tracks.

## See what can go

Run `mgit fetch` to refresh remote information, then `mgit branches` (`mgit b`).

<pre class="mgit-term"><code><span class="p">$</span> mgit branches
<span class="groom"><span class="u">fix-typo</span> †</span>      <span class="groom">squash-merged</span>  <span class="stale">3d</span>  Fix typo in quickstart
<span class="default">main</span>        <span class="pushed">↓3</span>                 <span class="stale">2w</span>  Start the guide
</code></pre>

The current branch is underlined. `†` means mgit found evidence that the work landed on the
default branch, usually `origin/main`. Here `main` is three commits behind its upstream.

mgit protects the default branch itself. It checks `origin/HEAD` first, then looks for
`main` or `master`. Without a remote copy it compares against the local default branch.

- `merged` means the branch tip is in the default branch's history.
- `squash-merged` can also mean a rebase, a cherry-pick or a merge that would change nothing.

**A branch goes only if mgit finds all of its work on the default branch.** If any part is missing,
even a single line, the branch stays.

mgit reads Git history, not pull requests. A branch whose squash was edited elsewhere can stay
without a `†`. Work that landed can still count after the default branch changed or reverted it.

## What groom does

Run `mgit groom` (`mgit g`) when you're ready. It acts on **all eligible local branches** in
the checkout. `mgit groom ~/projects` does this across [a folder of repos](workspaces.md).

1. It fetches again and recalculates the candidates. A failed fetch stops that checkout.
2. If the current branch can go, mgit switches to the default branch and tries to pull it.
    A failed switch or pull stops deletion. Uncommitted changes keep the current branch, but
    other candidates can still go.
3. For each candidate with a live remote upstream, that upstream must also qualify and be on
    `origin`. mgit deletes it first, even if its name differs. If it moved since the fetch,
    deletion fails and the local branch stays.

In the result, `deleted fix-typo †↥` means both deletions succeeded. `†` alone means local
deletion only. A remote deletion can succeed even if Git then refuses the local one.

## Pull, fetch, main

- `mgit fetch` (`f`) runs `git fetch --all --prune` and shows status.
- `mgit pull` (`p`) fast-forwards the current branch only. It requires a live upstream, no local
    commits ahead, a clean checkout (including untracked files) and no merge, rebase, cherry-pick
    or revert in progress.
- `mgit main` (`m`) switches one checkout to its default branch. It doesn't pull.

If you're already on the default branch, `groom` also tries a pull when those checks pass.
In this case, a skipped or failed pull can still leave branches eligible for deletion.
`pulled ↓-` means no new commits.
