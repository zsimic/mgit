# mgit, for coding agents

What `mgit --help` doesn't tell. `mgit commands --long` recaps all commands with their options, and
`mgit legend` explains the symbols they show.

## Get the code of another repo

- `mgit clone --print=checkout <link>` prints the absolute path of the user's checkout of that repo, and
  clones it first if it isn't there. That's where the user wants it: no need to guess a path, nor to
  clone elsewhere. `mgit info <link>` only says where it is, or would go (`not cloned`).
- These two are the only ones that take a link, in quotes if it has a `?` or a `&`. The others take a
  folder.
- `owner/name` works too. With a single word, part of a name is enough: `flask` can find `flask-login`.
- A link to a branch, a file or a pull request stands for its repo: nothing gets checked out for it. In
  a checkout that was already there, leave the branch as it is: `git show <revision>:<file>` reads
  another.
- A checkout that was already there isn't updated: `mgit pull <folder>` does that.
- Both follow the rules in the user's config. If there's none, or none for that link, ask the user where
  the repo should go, rather than write a rule yourself.

## When `mgit pull` refuses

`mgit pull <folder>` only fast-forwards, and refuses when there's local work: changes, untracked files,
commits to push. Don't stash, reset or switch branches to get past that. Read the checkout as it is, and
tell the user that it may be out of date, and why.

`mgit fetch <folder>` shows how far behind it is, and leaves local branches and files alone. Plain
`mgit <folder>` only knows what the last fetch saw.

## What changes something

- **Nothing**: `mgit`, `mgit branches`, `mgit pending`, `mgit overview`, `mgit info`, `mgit config`,
  `mgit report contributors`, `mgit report ignored`, `mgit upkeep audit-clones`.
- **Only what's known of the remotes**: `mgit fetch`, `mgit groom -n`, and `mgit report health` when the
  last fetch is old. That one asks GitHub too, `mgit report health --offline` does neither.
- **The checkout**: `mgit pull`, `mgit main` (switches to the default branch), `mgit upkeep speed-up`
  (git's settings and caches), `mgit upkeep fix-origin` (the URLs of `origin`,
  `mgit upkeep fix-origin -n` previews that).
- **Deletes branches**: `mgit groom` deletes all those already merged, locally **and on `origin`**. It
  doesn't ask first: only run it if the user asked for that. `mgit groom -n` fetches, then shows which
  ones would go (`†` locally, `↥` on `origin`), and what would stop it.

Without a folder, a command applies to the checkout you're in. Anywhere else, it applies to **all the
checkouts in the current folder**, `mgit groom` too.

## Good to know

- The exit code is 1 when anything is wrong, even in one checkout of many, or when `mgit info` finds a
  checkout in the wrong place. Read the output before calling it a failure.
- To choose between projects, `mgit report health <folder>` shows who's behind one, its pace and its
  license. It needs a checkout: clone it first. `mgit report health --json` has all the numbers.

The [guide for people](https://zsimic.github.io/mgit/) has more, such as how to write
[the config](https://zsimic.github.io/mgit/config/).
