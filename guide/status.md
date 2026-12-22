# Read the status

mgit stays quiet about what's fine: each part of a status line shows only when there's something
to say. `mgit legend` (`mgit l`) lists every symbol in your terminal's colors.

## Branches

The color of a branch name says where it stands:

| Looks like                                        | Means                                                  |
|---------------------------------------------------|--------------------------------------------------------|
| <span class="mgit-c default">main</span>          | the default branch, whatever it's called               |
| <span class="mgit-c local">my-branch</span>       | a local branch, not pushed (or its upstream is gone)   |
| <span class="mgit-c pushed">my-branch</span>      | a branch pushed to the remote                          |
| <span class="mgit-c groom">my-branch †</span>     | done: merged, squash-merged or rebased, `groom` can delete it |
| `(+3†)`                                           | other branches, some of them groomable                 |
| `@abc1234`                                        | detached `HEAD`, at that commit                        |

## Commits

| Looks like            | Means                                                                  |
|-----------------------|------------------------------------------------------------------------|
| `↑1`                  | 1 commit to push                                                       |
| `↓2`                  | 2 commits to pull                                                      |
| `↑1 ↓1 amended`       | you amended (or rebased) a commit you had already pushed               |
| `↑1 ↓1 force-pushed`  | someone rewrote the upstream branch                                    |
| `tangled`             | rewritten on one side, new commits on the other: careful               |
| `↑gone`               | the upstream branch was deleted from the remote                        |

## Files

The symbols are git's short status letters: `+` added, `Δ` modified, `→` renamed, `-` deleted, `?`
untracked, `!` conflicted. On the status line they're counts (`Δ2 ?1`), below it one line per file,
its symbol colored as git colors its letters:

<pre class="mgit-term"><code><span class="add">Δ</span> staged
<span class="mod">Δ</span> partially staged
<span class="del">Δ</span> not staged
</code></pre>

Thousands of changed files show a sample of each kind, not the whole list.

## Time since the last fetch

`13h`, `4w`: how long ago this checkout last fetched, so how old the `↓` count may be. Gray while
fresh, orange past 12 hours, red past 4 weeks. `mgit fetch` refreshes it.

## And `⎈`

A big repo where git could run faster: `mgit tune` packs its refs, writes a commit-graph and turns
on the untracked cache, things git picks up on its own. It changes nothing of what git does: every
branch, local or remote, stays as it was. `mgit -v` says why a checkout gets a `⎈`.

## More detail

- `mgit branches` (`mgit b`): every local branch, how it stands against the default one, its last
  commit.
- `mgit pending`: what each checkout holds that exists nowhere else: changes, stashes, unpushed
  commits.
- `-v` summarizes the git commands mgit ran and how long they took, `-vv` lists each one too.
