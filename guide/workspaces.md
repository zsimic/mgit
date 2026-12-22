# Folders of checkouts

Most commands take a folder: `mgit ~/projects`, `mgit groom ~/projects`. With none, they work on
the checkout you're in, or on the current folder when you're not in one.

## Where mgit looks

mgit doesn't search your disk: it expects checkouts where you'd keep them, in a known layout.

1. **A checkout**: the folder is a repo (or you're anywhere inside one): that one.
2. **A folder of checkouts**: the checkouts directly in it, one level down. Hidden folders are
   skipped, worktrees count.
3. **A folder laid out by your clone rules**: when no checkout sits directly in the folder, and
   your [config](config.md) has a rule like `~/src/{owner}/{name}`, mgit follows that layout:
   `mgit ~/src` shows `psf/requests`, `astral-sh/uv`..., each named by its path in the folder.
   It works partway down too: `mgit ~/src/astral-sh`.

<pre class="mgit-term"><code><span class="p">$</span> mgit ~/src
astral-sh/ruff         <span class="default">main</span>
  astral-sh/uv     <span class="pushed">↓12</span> <span class="default">main</span>
  psf/requests  <span class="mod">Δ1</span>     <span class="local">fix-retry</span>
</code></pre>

That's all: checkouts deeper than that, or off the layout, aren't looked for. Walking a whole tree
would be slow (think of a `node_modules`), and would turn up checkouts that don't belong in the
list (vendored copies, submodules of other checkouts).

!!! tip "Repos at mixed depths?"

    Run mgit on each folder that holds them (`mgit ~/work/clients`), or give them a layout:
    [clone rules](config.md) place every repo in a folder of its own, `mgit clone audit` finds the
    ones that aren't where they should be.

## One line each

On a folder, each checkout gets one row, checked in parallel (8 at a time), the markers lined up in
columns: the same symbols as for [one checkout](status.md), without the file list. `mgit pending`
lists, for each checkout, what it holds that exists nowhere else.

Every command that changes something (`fetch`, `pull`, `groom`, `main`, `tune`) runs on each
checkout of the folder, and says what it did on its row, or what stopped it: one checkout failing
doesn't stop the others.
