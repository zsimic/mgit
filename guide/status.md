# Read the status

`mgit legend` (`mgit l`) explains the symbols, in your terminal's colors.

<pre class="mgit-term"><code><span class="p">$</span> mgit legend
<span class="default">main</span>          default branch
<span class="local">my-branch</span>     local branch, not pushed
<span class="pushed">my-branch</span>     branch pushed to the remote
<span class="groom">my-branch †</span>   can be groomed: merged, squash-merged or rebased
<span class="groom">my-branch †</span><span class="pushed">↥</span>  groomed, from the remote too
<span class="dim">(+3</span><span class="groom">†</span><span class="dim">)</span>         other branches, some groomable
<span class="local">↑1</span> <span class="pushed">↓2</span>         commits ahead of, behind upstream
<span class="local">amended</span>       amended or rewritten after push, or force-pushed upstream
<span class="del">tangled</span>       rewritten on one side, new commits on the other
<span class="pushed">↑gone</span>         upstream gone from the remote
<span class="add">+</span> <span class="mod">Δ</span> <span class="ren">→</span> <span class="del">-</span> <span class="dim">?</span> <b class="del">!</b>   files added, modified, renamed, deleted, untracked, conflicted
<span class="add">Δ</span> <span class="mod">Δ</span> <span class="del">Δ</span>         per file: staged, partially staged, not staged
@abc1234      detached HEAD, at that commit
<span class="dim">⎈</span>             git would be faster after `mgit upkeep speed-up` (-v says why)
<span class="stale">4w</span>            time since the last fetch (orange <span class="stale">past 12h</span>, red <span class="old">past 4w</span>)
<span class="u">my-branch</span>     current branch is underlined
</code></pre>

## Branches

The default branch is green, whatever it's called. Purple means no live remote upstream:
none was set, or it's gone from the remote. A branch marked `†` is a [cleanup candidate](groom.md).

`(+3†)` means three other local branches besides the default, at least one of them marked `†`.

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
The status line shows counts (`Δ2 ?1`). Below it, each file's symbol is
green when staged, yellow when partially staged and red when not staged.

For more than 30 files of one kind, mgit shows a sample. Use `git status` for the full list.

## Fetch age

On a branch with an upstream, `13h` means the last fetch attempt was 13 hours ago. Even a failed
fetch can reset this clock.

Ages turn orange after 12 hours and red after four weeks. Ages under
a minute and unknown ages stay hidden. Use `mgit fetch` to refresh remote information,
or `mgit fetch --if-old` to skip repos fetched or cloned in the last 12 hours.
It fetches if the age is unknown or the last fetch left an empty `FETCH_HEAD`.

## Speed up Git

`⎈` flags a checkout where `mgit upkeep speed-up` may help. Run `mgit -v` to see why. Depending on the
checkout, `speed-up` packs refs, writes a commit-graph or tests the filesystem and sets Git's
untracked cache on or off. It leaves branch tips alone.
