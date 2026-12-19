# Proposed object model

```text
Workspace ─> Checkout ─┬─> Git ─> GitRun         (runs git commands)
                       └─> Snapshot ─┬─> Freshness
                                     ├─> Worktree ─> FileChange
                                     └─> Refs ─┬─> Head
                                               ├─> Ref (all, by refname)
                                               ├─> Branch ─> Upstream ─> Ref
                                               └─> Cleanup (lazy) ─> BranchCleanup
GroomPlan(Checkout)    Report    render (rich): Style, status line, branch list, legend
```

| Class | Owns | Answers |
| --- | --- | --- |
| `Git` | path, subprocess calls, debug log of each run | `run()`, checked `output()` and `lines()` |
| `GitRun` | args, exit code, stdout, stderr of one run | `ok`, `lines`, short `error`, full `detail` |
| `Checkout` (was `GitDir`) | its `Git`, the current `Snapshot` | `fetch()`, `checkout()`, `pull()`, `delete()`: each drops the snapshot |
| `Snapshot` | lazily built parts, one moment of the checkout | `freshness`, `worktree`, `refs` |
| `Freshness` | fetch age | fresh, not fresh, stale |
| `Worktree` (was `GitStatus`) | `FileChange`s, ahead/behind, upstream set or not | `is_clean`, counts by kind |
| `FileChange` | index and worktree state, path | kind: edit, delete, new |
| `Refs` (was `GitRefs`) | every `Ref` by refname, `Head`, local `Branch`es | `default_branch`, cleanup `base`, `branch(name)` |
| `Ref` | refname, oid, tree | short name, remote |
| `Branch` (was `BranchInfo`) | local `Ref`, optional `Upstream` | `is_default`, `is_current`, `protected`, `cleanup` |
| `Upstream` | remote, remote-side branch, tracking `Ref` or none | `gone` |
| `Cleanup` | base `Ref`, merged refnames, verdict per ref | `absorbed(ref)`: merged, squashed, or not |
| `BranchCleanup` | local deletion (forced or not), remote deletion with its lease oid | what `groom` executes |
| `GroomPlan` | a `Checkout` and the `BranchCleanup` decided before acting | `check()`, `run()` |
| `Workspace` (was `ProjectDir`) | the `Checkout`s directly inside a folder | |
| `Report` (was `GitRunReport`) | headline, problems, progress, notes | |

## How they collaborate

- `Refs` builds each `Branch` with its upstream already resolved: `%(upstream)` names the tracking
  ref, so a lookup in the refname index replaces `tracks()`/`attach_remote()` and the reliance on
  sort order. Its absence from the index means the upstream is gone. Remote refs nobody tracks stay
  plain `Ref`s instead of fake branches keyed `origin/x`.
- `Branch.cleanup` asks `refs.cleanup.absorbed()` about its local ref, then about its upstream ref
  when that one may be deleted (on `origin`, not the default branch). Verdicts are computed on first
  ask and cached per ref: `--merged` runs once per snapshot, `merge-tree` only for refs it didn't
  list. Nothing gets written back into `Branch`, there is no fan-out over all branches.
- `Cleanup` gets the `Git` it needs passed in, instead of reaching it through `parent.parent`.
- The model returns plain values (strings, counts, enums), `render` turns them into `rich`
  renderables. `Style` holds the colors and icons, the legend stays next to the icons.
- The model raises one exception type when it must stop, `main()` prints it and exits.
- A command reads like: `snapshot = checkout.snapshot`, then
  `console.print(render.status_line(snapshot, report))`.
