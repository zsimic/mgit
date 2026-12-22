# Folders of checkouts

Most commands take a folder: `mgit ~/projects`, `mgit groom ~/projects`. With none, they work on
the checkout you're in, or on the current folder when you're not in one.

## Where mgit looks

mgit doesn't search your disk: it expects checkouts where you'd keep them, in a known layout.

1. **A checkout**: the folder is a repo (or you're anywhere inside one): that one.
2. **A folder of checkouts**: the checkouts directly in it, one level down. Hidden folders are
   skipped, worktrees count.
3. **Along your clone rules' layout**: when your [config](config.md) has a rule like
   `~/src/{owner}/{name}`, mgit follows that layout too: `mgit ~/src` shows `psf/requests`,
   `astral-sh/uv`..., each named by its path in the folder. It works partway down too: `mgit
   ~/src/astral-sh`.

<pre class="mgit-term"><code><span class="p">$</span> mgit ~/src
astral-sh/ruff         <span class="default">main</span>
  astral-sh/uv     <span class="pushed">↓12</span> <span class="default">main</span>
  psf/requests  <span class="mod">Δ1</span>     <span class="local">fix-retry</span>
</code></pre>

That's all: checkouts deeper than that, or off the layout, aren't looked for. Walking a whole tree
would be slow (think of a `node_modules`), and would turn up checkouts that don't belong in the
list (vendored copies, submodules of other checkouts).

## Repos at mixed depths

Your own repos directly in `~/workspace`, the ones of a project tucked in a folder of their own?
Say so with clone rules, and mgit follows that layout:

```toml
[clone]
"~/workspace/{name}" = "github.com/me/{name}"
"~/workspace/ha/{name}" = ["github.com/home-assistant/{name}", "github.com/matter-js/{name}"]
```

<pre class="mgit-term"><code><span class="p">$</span> mgit ~/workspace
           ha/core     <span class="pushed">↓4</span> <span class="default">dev</span>
ha/matterjs-server        <span class="default">main</span>
           my-repo  <span class="mod">Δ1</span>    <span class="default">main</span>
</code></pre>

The same rules tell `mgit clone` where new repos go, and `mgit clone audit` which checkouts aren't
where they should be.

## One line each

On a folder, each checkout gets one row, checked in parallel (8 at a time), the markers lined up in
columns: the same symbols as for [one checkout](status.md), without the file list. `mgit pending`
lists, for each checkout, what it holds that exists nowhere else.

Every command that changes something (`fetch`, `pull`, `groom`, `main`, `tune`) runs on each
checkout of the folder, and says what it did on its row, or what stopped it: one checkout failing
doesn't stop the others.

## Hundreds of checkouts

One line each gets long. `mgit overview` recaps instead, a row per folder in it (a `{group}`), the
ones with the most pending first: where's work you may have forgotten about?

<pre class="mgit-term"><code><span class="p">$</span> mgit overview ~/projects
<b>~/projects</b>  <span class="dim">604 checkouts in 186 folders</span>
  <span class="dim">rule</span>  git.example.com/acme/{group}-{name} -> ~/projects/{group}/{name}

              <span class="dim">checkouts  changes  unpushed  groomable  stashes  stale fetch</span>
  team               71        <span class="mod">2</span>         <span class="local">6</span>         <span class="groom">12</span>       <span class="local">10</span>            <span class="dim">·</span>
  old-team           54       <span class="mod">13</span>         <span class="local">4</span>          <span class="groom">2</span>        <span class="local">1</span>           <span class="old">48</span>
  data               20        <span class="mod">7</span>         <span class="dim">·</span>          <span class="dim">·</span>        <span class="dim">·</span>            <span class="old">9</span>
  infra              10        <span class="mod">7</span>         <span class="dim">·</span>          <span class="dim">·</span>        <span class="dim">·</span>            <span class="old">5</span>
  ml                 10        <span class="mod">3</span>         <span class="dim">·</span>          <span class="groom">2</span>        <span class="dim">·</span>            <span class="dim">·</span>
  <span class="dim">⋯ 181 more</span>        439      <span class="mod">114</span>         <span class="local">3</span>          <span class="groom">7</span>        <span class="local">8</span>          <span class="old">215</span>
  <b>total</b>             604      <span class="mod">146</span>        <span class="local">13</span>         <span class="groom">23</span>       <span class="local">19</span>          <span class="old">277</span>
</code></pre>

- **changes**: checkouts with uncommitted changes, untracked files included
- **unpushed**: checkouts with commits on no remote branch
- **groomable**: branches `mgit groom` would delete (`†`)
- **stashes**: stashes, all checkouts added up
- **stale fetch**: checkouts last fetched more than 4 weeks ago

It reads only what's local, like plain `mgit`: nothing fetched, nothing changed. With no folder,
it recaps every folder your [clone rules](config.md) place checkouts in. Then `mgit ~/projects/team`
shows that folder's checkouts one line each, `mgit pending ~/projects/team` what they hold.
