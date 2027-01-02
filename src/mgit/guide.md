# mgit, for coding agents

What `mgit --help` doesn't tell. `mgit commands --long` recaps all commands with their options, and
`mgit legend` explains the symbols they show.

## Get the code of another repo

- `mgit clone --pull <link>` clones a repo where the user wants it, or updates it if it's already there:
  no need to guess a path, nor to clone elsewhere. The first line it shows is the folder, and `cloned`
  or `already cloned`. `mgit info <link>` only says where it is, or would go (`not cloned`).
- These two take a link, in quotes if it has a `?` or a `&`. So do `mgit report health` and
  `mgit report contributors`, for a repo that's cloned already. The others are about what's on this
  machine, and take a folder.
- `mgit clone` takes a link or an exact repo name like `owner/name`. A single word works when the
  rules supply the owner. For a local folder use `mgit info ./owner/name` or `mgit pull ./owner/name`.
- `mgit info <word>` searches what's cloned, by any part of a name: `flask` can find `flask-login`. Once
  you know which repo it is, use `owner/name`. `mgit find-or-clone` searches too, but it's for the
  user's shell: it can settle for another repo than the one you mean.
- A link to a branch, a file or a pull request stands for its repo: nothing gets checked out for it. In
  a checkout that was already there, leave the branch as it is, and check which one it is: that's the
  one that gets updated. `git show <revision>:<file>` reads another.
- Links and names follow the rules in the user's config. If there's none, or none for that link, ask the
  user where the repo should go, rather than write a rule yourself.

## When `mgit pull` refuses

`mgit pull <folder>` and `mgit clone --pull <link>` only fast-forward. Tracked changes or commits to
push block a pull. Untracked files are fine unless Git would overwrite one. On failure, don't stash,
reset or switch branches to get past it. Read the checkout as it is and tell the user why it may be
out of date.

`mgit fetch <folder>` shows how far behind it is, and leaves local branches and files alone. Plain
`mgit <folder>` only knows what the last fetch saw.

## What changes something

- **Nothing**: `mgit`, `mgit branches`, `mgit pending`, `mgit overview`, `mgit info`, `mgit config`,
  `mgit report contributors`, `mgit report ignored`, `mgit upkeep audit-clones`.
- **Only what's known of the remotes**: `mgit fetch`, `mgit groom -n`, and `mgit report health` when the
  last fetch is old. That one asks GitHub too, `mgit report health --offline` does neither.
- **New checkouts**: `mgit clone` and `mgit find-or-clone` can create one. `mgit clone -n` previews it.
- **Existing checkouts**: `mgit pull`, `mgit clone --pull`, `mgit main` (switches to the default),
  `mgit upkeep speed-up` (git's settings and caches), `mgit upkeep fix-origin` (the URLs of `origin`,
  `mgit upkeep fix-origin -n` previews that).
- **Deletes branches**: `mgit groom` deletes eligible local branches **and their upstreams on `origin`**
  without prompting. Only run it if the user asked for that. `mgit groom -n` fetches, then shows which
  ones would go (`†` locally, `↥` on `origin`), and what would stop it.

Commands that take a `FOLDER` default to the current checkout. Outside one, they apply to **all the
checkouts in the current folder**, `mgit groom` too.

## Good to know

- The exit code is 1 when anything is wrong, even in one checkout of many, or when `mgit info` finds a
  checkout in the wrong place. Read the output before calling it a failure.
- To choose between projects, `mgit report health <link>` shows who's behind one, its pace and its
  license. It doesn't clone: `mgit clone --pull <link>` first. `mgit report health --json` has all the
  numbers.

The [guide for people](https://zsimic.github.io/mgit/) has more, such as how to write
[the config](https://zsimic.github.io/mgit/config/).
