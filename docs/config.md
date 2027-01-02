# Config

User examples live in [config](../guide/config.md) and [more rules](../guide/rules.md).
In `src/mgit/config.py`, `ConfigFile` sorts the lines of a file by section. What a line means is for the
class that its section describes: `CloneRule`, `NamedFolder`, `Host`, `PlaceholderCommand`. Each
`ConfigLine` knows its file and number: raise its `problem()` for anything wrong with it.

## The format

- **Each line stands on its own**: one thing on the left, one on the right, no quotes. Two patterns for
  the same folder are two lines. Keep it that way for a new setting: no lists, no nesting. `[bots]` has
  one pattern per line.
- **The pattern is on the left** because it's the key: two rules can share a folder, not a pattern.
- It looks like INI, but isn't read with `configparser`: that one takes an indented line for the rest of
  the value above, without a word, and doesn't tell the line of what it read.
- TOML needs quotes around everything here, and forgetting them gives an error that doesn't say so.
- mgit 2 read an `mgit.toml`. When it's there without an `mgit.ini`, `ConfigFiles.former` has
  `NoConfigError` and `Workspace.scan()` say so: the latter works without rules, and would only find
  fewer checkouts.

## Several files

`ConfigFiles` reads `mgit.ini`, then the other `.ini` files next to it: personal dotfiles, work ones and
tools can each have a file, without editing a shared one. All are read before any rule is made, so a
command in one file serves the rules of another. [Bot patterns](./who-is-who.md#bots) accumulate.

- **`mgit.ini` wins, the others have to agree** when they have the same left side. A file that a tool
  maintains can't break what the user wrote, and there's no order to know between the others.
- **`$MGIT_CONFIG` is that file alone**: it can be in a project's folder, next to a `tox.ini`.
- **Hidden files are skipped**: a tool can write one, then rename it.

`clone`, `find-or-clone`, `info`, `upkeep audit-clones`, `upkeep fix-origin` and `overview --all` need a
config, as does a report given a link or a short name. Without an `mgit.ini`, nor a clone rule in
another file, `load()` raises `NoConfigError`, with a suggested rule for the supplied host. `config`
displays the source texts before full validation. Elsewhere `load_if_any()` takes an absent config as an
empty one. A broken one normally fails, but `Workspace.scan()` warns and keeps direct checkouts if there
are any.

## Folders

`[folders]` is for rules that several people share: a tool's file says `{work}/{group}/{name}`, and each
one's `mgit.ini` says what `{work}` is. `CloneRule` puts it in place right away: past that, no code has
to know about it.

- **Not named, the rule isn't used**, when it's in another file than `mgit.ini` (`unused_rules`). In
  `mgit.ini` it's an error, more likely a typo. When only such a rule matches, `place()` raises
  `UnnamedFolderError`, with the line to add. An audit reports `rule needs a folder` for these
  checkouts. Even without a main file, `mgit config` shows which shared rules need a folder.
- **A shared file shouldn't name the folder itself.** Its rules can be more specific than those someone
  already has: their repos would go somewhere else from one day to the next.

## Hosts

`unaliased()` uses the longest prefix, once: an alias of an alias is an error. `[aliases]` wins over the
same built-in Sourcegraph alias. Without a `[push]` URL, Git decides where to push.
[Audit](./audit.md) compares effective URLs after Git rewrites.

`[forges]` tells `Host.paths` [where the repo ends](./clone.md#where-the-repo-ends) in page links
on a self-hosted GitHub or GitLab. Use the canonical host after alias resolution. This setting
has no bearing on the GitHub API or [where to send a token](./health.md).

## Clone rules

`CloneRule.values()` matches the whole repo path. `MgitConfig.place()` ranks rules
by literal character count and refuses a tie at the top. Comparing greedy and lazy captures
detects ambiguous splits. Every pattern variable must be in the folder, but different patterns
can still collide. [Clone](./clone.md) checks the destination. A pattern that no link could match is an
error: a pasted URL, one that starts with an alias, or `github.com/{name}`
([no repo has such a path](./clone.md#where-the-repo-ends)).

`Layout` walks only possible intermediate levels and stops at a checkout. It is shared by
workspace discovery and audit. The former adds direct checkouts and filters hidden paths.
The latter also reports unexpected entries. `roots()` drops nested roots to avoid repeat scans.
A level that can't be read is a warning, the checkouts elsewhere still show.

## Commands

`PlaceholderCommand` asks a command for the value of a placeholder, at most one per rule. With
`{group}-{name}`, the answer also has to start the repo's name.

- **No answer, or one that doesn't fit**: `place()` tries the next rule that matches, but only of the
  same depth. A shorter one would be for another repo: `gitlab.com/{group}/{name}` for `group/sub/repo`.
  `Placement.unknown` keeps why, `mgit info` shows it.
- **A failure stops there** (an exit code, a timeout, an answer that isn't a plain folder name): the
  next rule would put the repo in the wrong folder because of a network problem.
- **`{folder}` comes from the rule**: what's before the placeholder, `~/dev` for `~/dev/{group}/{name}`.
  A command line can then be shared by people who don't have the same folders. It can't have a
  placeholder itself, whose value could depend on the answer.
- **When it isn't run anymore**, until mgit's next run: it can't be executed, it exits with 2, or it
  failed `COMMANDS_AT_ONCE` times in a row, even if it worked before. Each of hundreds of repos could
  else take its 10 seconds.
    - Only the command can tell that it's in no state to answer for any repo: that's exit code 2.
      `argparse` and `click` exit with it too, when called with the wrong arguments.
    - The count is for what it can't tell, timeouts mostly. One batch's worth: as many run side by side,
      so a lower count would save a few calls and no time, and take a few slow answers for an outage.
- mgit doesn't retry a failure: the command knows better which ones are worth it.
- It runs as arguments, without a shell: mgit expands `~`.
- mgit keeps no answer between runs, and doesn't look at the folders already there to guess one. The
  command knows better what its answers depend on, and for how long they hold.
  An audit runs it once per repo (and `{folder}`, if it takes it).
