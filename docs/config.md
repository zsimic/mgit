# Config

User examples live in [config](../guide/config.md) and [more rules](../guide/rules.md).
In `src/mgit/config.py`, `ConfigFile` owns paths, TOML and includes. Read settings through
`ConfigTable` for type checks and errors naming the file and table.

## Include

`MgitConfig.load()` collects the main file and its present includes before constructing rules. This lets
a placeholder in one file serve another. Includes are relative to the main file, one level only.
Identical declarations can recur across files. A repeated pattern within one file fails.
[Bot patterns](./who-is-who.md#bots) accumulate.

`clone`, `info`, `upkeep audit-clones`, `upkeep fix-origin` and `overview --all` require a file, as does
a report given a link or a short name.
`NoConfigError` carries a suggested rule for the supplied host. `config` displays the source texts
before full validation. Elsewhere `load_if_any()` treats an absent file as empty. A broken one normally
fails, but `Workspace.scan()` warns and keeps direct checkouts if there are any.

## Hosts

`unaliased()` uses the longest prefix. Explicit claims override the same built-in Sourcegraph
alias. `canonical` as a string declares both URLs. Without a declared push URL, Git decides
where to push. [Audit](./audit.md) compares effective URLs after Git rewrites.

## Clone rules

`CloneRule.values()` matches whole segments at the start of a link (all of it with
`place(whole=True)`, for an `origin`). `MgitConfig.place()` ranks
by literal character count and refuses a tie at the top. Comparing greedy and lazy captures
detects ambiguous splits. Every pattern variable must be in the folder, but different patterns
can still collide. [Clone](./clone.md) checks the destination.

`Layout` walks only possible intermediate levels and stops at a checkout. It is shared by
workspace discovery and audit. The former adds direct checkouts and filters hidden paths.
The latter also reports unexpected entries. `roots()` drops nested roots to avoid repeat scans.

## Placeholders

One declared variable per rule. `Placeholder.lookup()` consults the optional cache before a
command. `CloneRule.pick()` prefers an existing destination, then an existing group directory,
then sorted order. A tie at the chosen level produces an arbitrary pick with a warning.

- With no answer, `folders = true` tries the longest fitting visible non-checkout folder.
  This requires a whole folder level before other variables. A nonempty but incompatible
  command answer blocks that fallback.
- `NoKnownValue` allows the next matching pattern only if the first binds the declared variable
  and the next looks up that same variable solely for its folder. The folders can differ.
- Commands run as arguments without a shell. Timeouts or failures yield no values. After an
  execution error or repeated initial failures the command is disabled for this run. Audit
  can still use cache or folder matches.
- `PlaceholderCache` keeps nonempty answers per repo under the XDG cache root. Changing the
  command invalidates them. In-memory reuse is per placeholder instance. Parallel workers
  can race on an uncached repo.
