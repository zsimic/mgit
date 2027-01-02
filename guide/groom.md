# Sweep up branches

**`mgit groom` deletes eligible local branches and their upstreams on `origin` without prompting.**
A branch on `origin` that no local branch tracks stays there. Start with one checkout.

## See what can go

Run `mgit groom -n` (`--dry-run`). It fetches, then shows what `mgit groom` would do. It deletes nothing
and leaves your files alone.

<pre class="mgit-term"><code><span class="p">$</span> mgit groom -n
<span class="groom">fix-typo †</span>  <span class="dim">would switch to</span> <span class="default dim">main</span> <span class="pushed">↓3</span>; <span class="dim">would delete</span> <span class="groom">fix-typo †</span><span class="pushed">↥</span>
</code></pre>

You're on `fix-typo`, so mgit would switch to `main` and pull three commits (`↓3`). Then it would delete
`fix-typo` locally (`†`) and on `origin` (`↥`). `†` alone means local deletion only.

It also tells what would stop the cleanup, such as edits to tracked files or a branch in use
in another worktree. Git can still refuse a switch or pull that would overwrite an untracked file,
and `origin` can refuse to delete a protected branch.

## Why a branch can go

After a fetch, `mgit branches` (`mgit b`) shows how each branch landed.

<pre class="mgit-term"><code><span class="p">$</span> mgit branches
<span class="groom"><span class="u">fix-typo</span> †</span>      <span class="groom">squash-merged</span>  <span class="stale">3d</span>  Fix typo in quickstart
<span class="default">main</span>        <span class="pushed">↓3</span>                 <span class="stale">2w</span>  Start the guide
</code></pre>

The current branch is underlined. `†` means mgit found evidence that the work landed on the
default branch, usually `origin/main`. Here `main` is three commits behind its
upstream, the branch it tracks on `origin`.

mgit protects the default branch itself. It checks `origin/HEAD` first, then looks for
`main` or `master`. Without a remote copy it compares against the local default branch.

- `merged` means the branch tip is in the default branch's history.
- `squash-merged` can also mean a rebase, a cherry-pick or a merge that would change nothing.

mgit looks for evidence in Git history that the whole branch landed. Later edits and reverts
can leave that evidence intact. Conversely, an edited squash can leave a merged branch without
a `†`. Review the preview if you still need a branch, even if its pull request was merged.

## What groom does

Run `mgit groom` (`mgit g`) when you're ready. It acts on **all eligible local branches** in
the checkout. `mgit groom ~/projects` does this across [a folder of repos](workspaces.md).

<pre class="mgit-term"><code><span class="p">$</span> mgit groom
<span class="default">main</span>  <span class="dim">switched to</span> <span class="default dim">main</span> <span class="pushed">↓3</span>; <span class="dim">deleted</span> <span class="groom">fix-typo †</span><span class="pushed">↥</span>
</code></pre>

Step by step:

1. It fetches again and recalculates the candidates. A failed fetch stops that checkout.
2. If the current branch can go, mgit switches to the default branch and tries to pull it.
    A failed switch or pull stops deletion. Tracked changes keep the current branch, but
    other candidates can still go. A branch in use stays too: checked out in another worktree, or in the
    middle of a rebase or a bisect. An operation in progress keeps the current branch.
3. For each candidate with a live remote upstream, that upstream must also qualify and be on
    `origin`. mgit deletes the upstream first, showing its name when it differs
    (`topic †↥ origin/other`). If it moved since the fetch, deletion fails and the local branch stays.
4. If several local branches track the same upstream, it goes with the last of them. One with unmerged
    work keeps them all. If one is only in use, the upstream stays with it and the others go.

A remote deletion can succeed even if Git then refuses the local one. The result then shows `↥` alone.

## Pull, fetch, main

- `mgit fetch` (`f`) runs `git fetch --all --prune` and shows status.
- `mgit pull` (`p`) fast-forwards the current branch only. It requires a live upstream, no local
    commits ahead, no staged or modified tracked files and no merge, rebase, cherry-pick or revert
    in progress.
- `mgit main` (`m`) switches one checkout to its default branch,
    [whatever its name](commands.md#why-mgit-main). It doesn't pull.

**Untracked files are fine.** Leave your `TODO.md` in place. If a switch or fast-forward would
overwrite it, Git will refuse and mgit will show why. This also applies to `clone --pull` and `groom`.

If you're already on the default branch, `groom` also tries a pull when those checks pass.
In this case, a skipped or failed pull can still leave branches eligible for deletion.
`pulled ↓-` means no new commits.
