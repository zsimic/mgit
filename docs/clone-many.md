# Clone a list

`mgit clone -` reads links from stdin, one per line: see the [guide](../guide/clone.md#clone-a-list) for
usage. `CloneCommand.run_list()` drives it. `CloneList` in `src/mgit/clone.py` checks the lines, then
clones with the same `CloneTarget` as [one link](./clone.md). There's no state to keep: a repo already
cloned is fine, so running the same list again picks up where it stopped.

## One argument, still

Not `mgit clone <link>...`: `mgit clone <url> <folder>` is a git habit. It's an error, and should stay
one, rather than `<folder>` being taken for another repo. With a terminal on stdin, `-` is an error too:
waiting for typed input would be a prompt, and mgit never prompts.

## Stricter than one link

Whoever types a link sees at once what mgit took it for. Nobody looks at each line of a list, so
`Cloner.listed()` refuses anything but links. `zsimic/runez` only says which repo it is when a rule is
for that very owner. Else, only a checkout already there, or the network, can tell. Accepting
`owner/name` later would break nothing, the other way around would.

Any problem stops the run before the first clone, and `RefusedLinks` tells them all. `_collisions()`
adds what only a list can have: two repos going to the same folder, or one inside the other's. A
checkout already there is `CloneTarget`'s to see, for one link too: `ha` then `ha/core`, with
`~/ws/{name}` and `~/ws/ha/{name}`, used to put a checkout inside the other.

A repo whose [command](./config.md#commands) failed stops it all too: without its folder, collisions
can't be ruled out. That failure is told once, whatever the number of repos.

The same repo twice is fine, cloned once. A code search gives a link per file. Apply the same
[repo path checks](./clone.md#where-the-repo-ends) before deduplication as for a single link.
Otherwise a whole subgroup could be mistaken for one repo.

## Side by side

- **Parent folders** are all created first, and those left empty removed once, at the end. `CloneTarget`
  removes the ones it created when a clone fails, maybe just before another clone uses them (seen in 1
  of 75 clones).
- **Case**: new folders don't exist yet when the lines are checked, so `on_disk()` can't tell that
  `NixOS/nix` and `nixos/nixpkgs` share one. The first spelling in the list wins, see `_spelled()`.
- **`GitPrompted` is a failed row**, it doesn't stop the others: over https, GitHub asks for a login for
  any repo that's private, or not there.
- **Ctrl-C** stops the clones running and starts no other. What got cloned is still listed.
- **No `--pull`** with a list: `mgit pull <folder>` does as much, for all the checkouts in a folder.
- 8 at a time by default (`--workers`), [as measured](./speed.md#checkouts-in-parallel). Checking the
  lines isn't concerned: it clones nothing.
