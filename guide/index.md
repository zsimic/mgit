<div class="mgit-hero" markdown>

# Pick up where you left off

<p class="mgit-tagline">mgit is a small command-line tool that shows where all your git checkouts stand:
unpushed commits, forgotten edits, stale fetches. Then it sweeps up the branches you're done with.</p>

[Get started](start.md){ .md-button .md-button--primary }
[All commands](commands.md){ .md-button }

</div>

<pre class="mgit-term"><code><span class="p">$</span> mgit ~/projects
    api               <span class="default">main</span>
    cli  <span class="mod">Δ2</span> <span class="dim">?1</span>     <span class="local">↑1</span> <span class="pushed">retry-logic</span>
   docs             <span class="groom">† fix-typo</span>
 legacy        <span class="old">11w</span>    <span class="default">main</span>
website            <span class="pushed">↓3</span> <span class="default">main</span> <span class="dim">+1</span><span class="groom">†</span>
</code></pre>

One line per repo, quiet when there's nothing to say:

- `cli` has a commit to push (`↑1`), and edits not committed yet
- `docs` is on a branch that got merged (`†`): it can go
- `legacy` wasn't fetched in 11 weeks, `website` is 3 commits behind (`↓3`)

Try it inside any repo, with [uv](https://docs.astral.sh/uv/), there's nothing to install or set up:

```console
$ uvx mgit
```

## What it can do

<div class="grid cards mgit-cards" markdown>

-   :material-history:{ .lg .middle } **Show where you left off**

    ---

    The fix you never pushed, the file you meant to commit: one `mgit`, not five git commands.

    [:octicons-arrow-right-24: Read the status](status.md)

-   :material-folder-multiple-outline:{ .lg .middle } **Look at all your repos at once**

    ---

    `mgit ~/projects` checks them in parallel, and shows which ones need you.

    [:octicons-arrow-right-24: Folders of checkouts](workspaces.md)

-   :material-broom:{ .lg .middle } **Delete merged branches**

    ---

    Squash-merged ones too, which `git branch -d` doesn't recognize. `mgit groom` does, carefully.

    [:octicons-arrow-right-24: Sweep up branches](groom.md)

-   :material-link-variant:{ .lg .middle } **Clone from any link**

    ---

    A file, a pull request, a code search result: `mgit clone <link>` finds the repo, and puts it in
    the right folder.

    [:octicons-arrow-right-24: Clone from any link](clone.md)

-   :material-heart-pulse:{ .lg .middle } **Size up a project**

    ---

    Before you adopt it, `mgit report` shows what you sign up for: the people behind it, its pace, its
    license.

    [:octicons-arrow-right-24: Repo health report](health.md) · [Who wrote it](contributors.md)

-   :material-eye-off-outline:{ .lg .middle } **Explain what's ignored**

    ---

    Which rule hides that file, and what's missing from your `.gitignore`.

    [:octicons-arrow-right-24: What's ignored, and why](ignored.md)

</div>

## What it isn't

Not a git replacement: it reads what git already knows, and runs plain git commands when you ask it to
change something. Plain `mgit` never fetches, never writes, and your checkouts stay ordinary git
checkouts.
