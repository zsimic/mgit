# Sweep up branches

A branch whose pull request got squash-merged never leaves on its own: `git branch -d` compares
commits, and a squash made new ones. mgit compares what the branch changes with what landed on the
default branch, so it recognizes work that got merged, squash-merged, rebased or cherry-picked.
Those branches get a `†`.

## See what can go

<pre class="mgit-term"><code><span class="p">$</span> mgit branches ~/projects/docs
<span class="groom">fix-typo †</span>      squash-merged  <span class="age">3d</span>  Fix typo in quickstart
<span class="default">main</span>        <span class="pushed">↓3</span>                 <span class="age">2w</span>  Start the guide
</code></pre>

`mgit branches` (`mgit b`) lists every local branch: how it stands against the default branch, how
old its last commit is, and that commit's message.

## Groom

<pre class="mgit-term"><code><span class="p">$</span> mgit groom ~/projects
    api        <span class="default">main</span>         <span class="dim">pulled ↓-</span>
    cli  <span class="mod">Δ2</span> <span class="dim">?1</span> <span class="pushed">retry-logic</span>  <span class="dim">nothing to groom</span>
   docs        <span class="default">main</span>         <span class="dim">switched to main ↓3; deleted </span><span class="groom">fix-typo †</span><span class="pushed">↥</span>
 legacy        <span class="default">main</span>         <span class="dim">pulled ↓-</span>
website        <span class="default">main</span>         <span class="dim">pulled ↓3; deleted </span><span class="groom">old-banner †</span>
</code></pre>

`mgit groom` (`mgit g`) fetches, then deletes every `†` branch, locally and on `origin` (`↥` says
the remote one went too). On the way it pulls the default branch (`↓-`: nothing new). On the
groomed branch? It switches to the default branch first.

## A careful broom

- A branch with anything not on the default branch stays, even a single line.
- So does a branch someone pushed to since the fetch: the remote deletion only goes through if the
  branch is still where mgit saw it.
- The default branch never goes.
- Pulls are fast-forward only, and skipped when anything local could be affected.
- git never prompts: a run that would ask for anything (a password, say) fails instead.

## Pull, fetch, main

| Command          | Does                                                                     |
|------------------|--------------------------------------------------------------------------|
| `mgit fetch` (`f`) | fetches, then shows the status                                        |
| `mgit pull` (`p`)  | a fast-forward pull, only when nothing local is in the way: no pending changes, no local commits, no merge or rebase in progress. Otherwise it says why, and touches nothing |
| `mgit main` (`m`)  | checks out the default branch, whatever it's called                   |

All of them work on [a folder of checkouts](workspaces.md) too: `mgit p ~/projects` pulls every
checkout that can be, and says why for the others.
