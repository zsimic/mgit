# Get started

You'll need Git and Python 3.13 or newer. [uv](https://docs.astral.sh/uv/) can get Python for you.
No mgit config is needed to inspect your repos. Git 2.34 works, though it omits branch distances
to the default branch and only recognizes merges where the original commits are in its history.

## Try it in a repo

With uv, run `uvx mgit` from anywhere inside a Git checkout.

<pre class="mgit-term"><code><span class="p">$</span> uvx mgit
<span class="pushed">retry-logic</span> <span class="local">↑1</span>  <span class="mod">Δ2</span> <span class="dim">?1</span>  <span class="age">2h</span>
 <span class="del">Δ</span> README.md
 <span class="del">Δ</span> retry.py
 <span class="dim">?</span> notes.txt
</code></pre>

Here `retry-logic` is one commit ahead of the branch it tracks (`↑1`). You have two modified files
(`Δ2`) and one untracked file (`?1`). The last fetch was two hours ago.

## Install the command

Choose one way to install [mgit](https://pypi.org/project/mgit/). For a one-off run, keep using
`uvx mgit` wherever the guide says `mgit`.

=== "uv"

    ```sh
    uv tool install mgit
    ```

=== "pipx"

    ```sh
    pipx install mgit
    ```

## Find your work

| Run | What you'll see |
| --- | --- |
| `mgit` | Your current branch and changed files |
| `mgit legend` | [Symbols and colors](status.md) in your terminal |
| `mgit ~/projects` | One line per [checkout in that folder](workspaces.md) |
| `mgit pending ~/projects` | Changes, stashes and unpushed commits across those repos |

These commands use local information. Run `mgit fetch` in a checkout to update remote information
and see the new status. Your working files stay as they are.

Next, [review merged branches](groom.md), [clone a repo](clone.md) or browse
[all commands](commands.md).
