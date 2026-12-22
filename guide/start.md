# Get started

## Install

mgit is on [PyPI](https://pypi.org/project/mgit/), and needs Python 3.13 or newer. With
[uv](https://docs.astral.sh/uv/), which fetches that Python too if needed:

=== "Try it"

    ```console
    $ uvx mgit
    ```

=== "Keep it"

    ```console
    $ uv tool install mgit
    $ mgit
    ```

=== "pipx"

    ```console
    $ pipx install mgit
    ```

## First run

Inside any repo, plain `mgit` shows where it stands:

<pre class="mgit-term"><code><span class="p">$</span> mgit
<span class="pushed">retry-logic</span> <span class="local">↑1</span>  <span class="mod">Δ2</span> <span class="dim">?1</span>  <span class="age">2h</span>
 <span class="del">Δ</span> README.md
 <span class="del">Δ</span> retry.py
 <span class="dim">?</span> notes.txt
</code></pre>

On branch `retry-logic`, one commit still to push (`↑1`), two files modified (`Δ2`), one untracked
(`?1`), last fetched 2 hours ago. Then the files, each with its own symbol. A clean, up-to-date repo
is just its branch name.

Plain `mgit` only uses what git already knows: it doesn't fetch, nor change anything. `mgit fetch`
(`mgit f`) fetches first, for a fresh look at what's behind.

## A folder of repos

Give it a folder instead, and it shows every repo in it, one line each, see
[folders of checkouts](workspaces.md):

```console
$ mgit ~/projects
```

## What next

- Every symbol and color: [read the status](status.md), or `mgit legend`.
- Clean up merged branches: [sweep up](groom.md).
- Clone repos from links, each into its own folder: [clone from any link](clone.md).
- All the commands, and their one-letter forms: [commands](commands.md).

!!! tip "One letter is enough"

    Each common command has a one-letter form: `mgit f` is `mgit fetch`, `mgit g` is `mgit groom`.
