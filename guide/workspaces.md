# Folders of checkouts

`mgit ~/projects` checks repos in parallel and prints one line per checkout. Use
`mgit pending ~/projects` to list changes, stashes and unpushed commits across repos.

The unpushed count covers `HEAD` and all local branches, compared with all remote-tracking
branches. mgit lists up to 30 of the newest such commits per checkout.

## Where mgit looks

- **No path** — mgit uses the checkout you're in, even from a subfolder. Outside a checkout,
    it looks in the current folder.
- **An explicit path** — give the checkout root or a folder containing checkouts. mgit looks
    directly inside that folder, skipping hidden folders. Linked worktrees count.
- **With [clone rules](config.md)** — mgit also follows the configured layout. With
    `~/src/{owner}/{name}`, you can run `mgit ~/src` or narrow it to `mgit ~/src/astral-sh`.

<pre class="mgit-term"><code><span class="p">$</span> mgit ~/src
astral-sh/ruff         <span class="default">main</span>
  astral-sh/uv     <span class="pushed">↓12</span> <span class="default">main</span>
  psf/requests  <span class="mod">Δ1</span>     <span class="local">fix-retry</span>
</code></pre>

mgit stops at a checkout and only descends through folders that fit a configured layout.
If a folder has the same name as a command, use a path like `mgit ./groom`.
Typing `mgit groom` runs the cleanup command.

## Repos at mixed depths

These rules put your repos directly in `~/workspace` and two organizations' repos under `ha/`. One repo
can have its own rule, for a folder with another name.

```ini
[clone]
github.com/me/{name} = ~/workspace/{name}
github.com/home-assistant/{name} = ~/workspace/ha/{name}
github.com/matter-js/{name} = ~/workspace/ha/{name}

# My dotfiles go to a special folder
github.com/me/dotfiles = ~/dots
```

<pre class="mgit-term"><code><span class="p">$</span> mgit ~/workspace
           ha/core     <span class="pushed">↓4</span> <span class="default">dev</span>
ha/matterjs-server        <span class="default">main</span>
           my-repo  <span class="mod">Δ1</span>    <span class="default">main</span>
</code></pre>

## Update a folder

`fetch`, `pull`, `groom` and `upkeep` work across a folder. Check the scope with plain `mgit` first, and
preview with `mgit groom -n` before [cleaning up branches](groom.md). `mgit main` takes a single
checkout.

Most errors affect only one checkout. If Git tries to prompt for credentials, mgit can stop
the whole run. Changes already made remain in place.

## Hundreds of checkouts

`mgit overview` groups checkouts by the first folder in their path. Groups with the most
pending work come first. The remaining groups can share a summary row.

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

- **Changes** and **unpushed** count checkouts with pending files (including untracked files)
    and unpushed commits, respectively.
- **Groomable** counts branches marked `†`. **Stashes** counts individual stashes.
- **Stale fetch** counts checkouts with an upstream and a known fetch age over four weeks.

With no path, `overview` uses the current folder. Inside a checkout, give it a folder or `--all`: every
folder your [clone rules](config.md) place checkouts in. It doesn't fetch. Use
`mgit pending ~/projects/team` to inspect a group.
