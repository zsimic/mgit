# Read the status

`mgit legend` (`mgit l`) shows the symbols in your terminal's colors.

## Branches

| Looks like | Means |
| --- | --- |
| <span class="mgit-c default">main</span> | the default branch, whatever it's called |
| <span class="mgit-c local">my-branch</span> | no live remote upstream |
| <span class="mgit-c pushed">my-branch</span> | tracks a remote branch |
| <span class="mgit-c groom">my-branch †</span> | a [cleanup candidate](groom.md) |
| `(+3†)` | three other local branches besides the default, at least one marked `†` |
| `@abc1234` | detached `HEAD`, at that commit |

## Commits

`↑1 ↓2` means one commit ahead of the branch you track (your **upstream**) and two behind.
`↑gone` means Git can no longer find the configured upstream locally.

When both sides have commits, mgit uses commit dates and authors to suggest what happened.

| Label | Likely explanation |
| --- | --- |
| `amended` or `rewritten` | You changed history locally after pushing |
| `force-pushed` | History changed upstream |
| `tangled` | One side rewrote commits and the other has new work too |

## Files

`+` added, `Δ` modified, `→` renamed, `-` deleted, `?` untracked, `!` conflicted.
The status line shows counts (`Δ2 ?1`). Below it, each file's symbol shows its staging state.

<pre class="mgit-term"><code><span class="add">Δ</span> staged
<span class="mod">Δ</span> partially staged
<span class="del">Δ</span> not staged
</code></pre>

For more than 30 files of one kind, mgit shows a sample. Use `git status` for the full list.

## Fetch age

On a branch with an upstream, `13h` means the last fetch attempt was 13 hours ago. Even a failed
fetch can reset this clock.

Ages turn orange after 12 hours and red after four weeks. Ages under
a minute and unknown ages stay hidden. Use `mgit fetch` to refresh remote information.

## Speed up Git

`⎈` flags a checkout where `mgit tune` may help. Run `mgit -v` to see why. Depending on the
checkout, `tune` packs refs, writes a commit-graph or tests the filesystem and sets Git's
untracked cache on or off. It leaves branch tips alone.
