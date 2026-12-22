<div class="mgit-hero" markdown>

# Pick up where you left off

<p class="mgit-tagline">See where every git checkout stands, at a glance: unpushed commits, forgotten
edits, stale fetches. Then sweep up the branches you're done with.</p>

[Get started](start.md){ .md-button .md-button--primary }
[Clone from any link](clone.md){ .md-button }

</div>

<pre class="mgit-term"><code><span class="p">$</span> mgit ~/projects
    api               <span class="default">main</span>
    cli  <span class="mod">Δ2</span> <span class="dim">?1</span>     <span class="local">↑1</span> <span class="pushed">retry-logic</span>
   docs             <span class="groom">† fix-typo</span>
 legacy        <span class="old">11w</span>    <span class="default">main</span>
website            <span class="pushed">↓3</span> <span class="default">main</span> <span class="dim">+1</span><span class="groom">†</span>
</code></pre>

One line per repo, quiet when there's nothing to say: `cli` has a commit to push and edits not
committed yet, `legacy` wasn't fetched in **11 weeks**, `website` is 3 commits behind, and
`fix-typo` (marked `†`) was merged: it can go.

## Where it helps

<div class="grid cards mgit-cards" markdown>

-   :material-history:{ .lg .middle } **Back on a project after a while**

    ---

    That fix you never pushed, a file you meant to commit, a branch whose PR got squash-merged
    weeks ago: one `mgit`, no five git commands.

    [:octicons-arrow-right-24: Read the status](status.md)

-   :material-folder-multiple-outline:{ .lg .middle } **A folder full of repos**

    ---

    Point it at `~/projects`: every checkout in one table, checked in parallel, so you see which
    ones need you.

    [:octicons-arrow-right-24: Folders of checkouts](workspaces.md)

-   :material-broom:{ .lg .middle } **Branches that never leave**

    ---

    `git branch -d` doesn't see a squash-merged branch as merged. `mgit groom` does, and deletes
    it, locally and on the remote, carefully.

    [:octicons-arrow-right-24: Sweep up branches](groom.md)

-   :material-link-variant:{ .lg .middle } **A link someone sent you**

    ---

    A file, a pull request, a code search result: `mgit clone <link>` works out the repo and clones
    it into the folder your rules give it.

    [:octicons-arrow-right-24: Clone from any link](clone.md)

</div>

## What it isn't

Not a git replacement, nor a wrapper you have to go through: it reads what git already knows, and
runs plain git commands when you ask it to change something. Plain `mgit` never fetches, never
writes. Your checkouts stay ordinary git checkouts, whatever tool you use next.

```console
$ uvx mgit
```

That's it, inside any repo ([uv](https://docs.astral.sh/uv/) fetches mgit and the Python it
needs). Next: [get started](start.md).
