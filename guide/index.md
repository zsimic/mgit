<div class="mgit-hero" markdown>

# Pick up where you left off

<p class="mgit-tagline">mgit is a command-line tool that shows uncommitted files,
unpushed commits and merged branches in one Git checkout or a whole folder of them.</p>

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

- `cli` has one commit to push (`↑1`), two modified files and one untracked file.
- `docs` is on a branch marked for cleanup (`†`).
- `legacy` last tried to fetch 11 weeks ago.
- `website` is three commits behind (`↓3`). It has another branch, also marked for cleanup (`+1†`).

Clean up `docs` and `website` with `mgit groom` (`mgit g`).

<pre class="mgit-term"><code>
<span class="p">$</span> mgit g ~/projects/docs
<span class="default">main</span>  <span class="dim">switched to</span> <span class="default dim">main</span> <span class="pushed">↓3</span>; <span class="dim">deleted</span> <span class="groom">fix-typo †</span><span class="pushed">↥</span>

<span class="p">$</span> mgit g ~/projects/website
<span class="default">main</span>  <span class="dim">pulled</span> <span class="pushed">↓3</span>; <span class="dim">deleted</span> <span class="groom">old-nav †</span>
</code></pre>

- `docs` was on `fix-typo`. mgit switched to `main`, pulled three commits, then deleted the branch
  locally (`†`) and on `origin` (`↥`).
- `website` was already on `main`. mgit pulled it, then deleted `old-nav`, which was only left locally.

Both are now on an up-to-date `main`. `groom` cleans up without prompting, so
[preview with `mgit groom -n`](groom.md) before your first run.

Plain `mgit` uses local Git data and leaves your branches and working files alone.
With [uv](https://docs.astral.sh/uv/), try it inside a repo.

```sh
uvx mgit
```

## What it can do

<div class="grid cards mgit-cards" markdown>

-   :material-history:{ .lg .middle } **Show where you left off**

    ---

    Read the branch, file counts and fetch age in a single line.

    [:octicons-arrow-right-24: Read the status](status.md)

-   :material-folder-multiple-outline:{ .lg .middle } **Check a folder of repos**

    ---

    Check direct subfolders and the deeper layouts in your clone rules.

    [:octicons-arrow-right-24: Folders of checkouts](workspaces.md)

-   :material-broom:{ .lg .middle } **Clean up merged branches**

    ---

    Review candidates before `mgit groom` cleans them up locally and on `origin`.

    [:octicons-arrow-right-24: Sweep up branches](groom.md)

-   :material-link-variant:{ .lg .middle } **Clone from a link**

    ---

    Set a folder rule, then give `mgit clone` a file or pull request link.

    [:octicons-arrow-right-24: Clone from a link](clone.md)

-   :material-heart-pulse:{ .lg .middle } **Size up a project**

    ---

    Check the people, pace and license of a project with `mgit report health`.

    [:octicons-arrow-right-24: Repo health report](health.md) · [Who wrote it](contributors.md)

-   :material-eye-off-outline:{ .lg .middle } **Explain what's ignored**

    ---

    Find the rule hiding a file with `mgit report ignored`.

    [:octicons-arrow-right-24: What's ignored, and why](ignored.md)

</div>
