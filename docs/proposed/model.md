# Object model

```text
Workspace ─> Checkout ─┬─> Git ─> GitRun         (runs git commands)
                       └─> Snapshot ─┬─> Freshness
                                     ├─> Worktree ─> FileChange
                                     └─> Refs ─┬─> Head
                                               ├─> Ref (all, by refname)
                                               ├─> Branch ─┬─> Upstream ─> Ref
                                               │           └─> BranchActivity (lazy, `mgit b`)
                                               └─> Cleanup (lazy) ─> BranchCleanup
GroomPlan(Checkout)    Report ─> Problem    render (rich): Style, StatusLine, file lines, tables, legend
```

| Class | Owns | Answers |
| --- | --- | --- |
| `Git` | path, subprocess calls (never prompting), debug log of each run | `run()`, checked `output()` and `lines()`, `interrupt_all()` |
| `GitRun` | args, exit code, stdout, stderr of one run | `ok`, `lines`, short `error` (the line saying why), full `detail`, `prompted` |
| `Checkout` (was `GitDir`) | path, its `Git`, git dirs (read from `.git`, dir or file, on first use), the current `Snapshot` | `containing(path)`; `fetch()`, `checkout()`, `pull()`, `delete()`: each returns its `GitRun` and drops the snapshot; `safe_pull(report)` (14) |
| `Snapshot` | lazily built parts, one moment of the checkout | `freshness`, `worktree`, `refs`, `operation` in progress, `pull_blocker` (14) |
| `Freshness` | mtime of the newest `FETCH_HEAD`, none if never fetched | `age`, none when never fetched |
| `Worktree` (was `GitStatus`) | `FileChange`s, upstream name, ahead/behind | `is_clean`, `counts` by `Change`, `ahead`, `behind`, `gone` |
| `FileChange` | path, git's two status letters, rename origin, conflicted or not | `kind`: a `Change` (added, modified, deleted, untracked, conflicted), `short_status` |
| `Refs` (was `GitRefs`) | every `Ref` by refname, `Head`, local `Branch`es, remote `HEAD`s | `default_branch`, cleanup `base`, `branch(name)`, `current`, `remote_ref(branch)` |
| `Head` | current branch name (none when detached), commit (none when unborn) | `is_detached`, `is_unborn` |
| `Ref` | refname, oid, tree | short `name`, `remote`, `branch` |
| `Branch` (was `BranchInfo`) | local `Ref`, optional `Upstream` | `is_default`, `is_current`, `is_pushed`, `protected`, `cleanup`, `activity` |
| `Upstream` | remote (`.` when local), remote-side branch, tracking `Ref` or none | `gone` |
| `BranchActivity` | last commit date and subject, ahead/behind its upstream, unmerged/behind the base | read for all branches at once by `Refs.activity`, `branch.activity`: what `mgit b` shows |
| `Cleanup` | base `Ref`, oids merged into it, verdict per commit | `absorbed(ref)`: `Absorbed.MERGED`, `.SQUASHED` (changes landed under other commits), or none |
| `BranchCleanup` | local branch name, forced or not, the `Upstream` to delete (none when gone or local) | `remote_command` (leased), `local_command`: run by `Checkout.delete()`, remote first |
| `GroomPlan` | a `Checkout` | `check(report)`: the `BranchCleanup`, or why not; `run(report)` |
| `Workspace` (was `ProjectDir`) | the `Checkout`s directly inside a folder, by name | `scan(path)`, `run(fn)`: in parallel, results in order, an `MgitError` stops only its checkout |
| `Report` (was `GitRunReport`) | notes in the order added, `Problem`s | `failed(what, run)`: records a failed `GitRun` |
| `Problem` | what failed, short reason, git's full message | `short` (workspace row), `full` (one checkout) |

## How they collaborate

- `Refs` builds each `Branch` with its upstream already resolved: `%(upstream)` names the tracking
  ref, so a lookup in the refname index replaces `tracks()`/`attach_remote()` and the reliance on
  sort order. Its absence from the index means the upstream is gone. Remote refs nobody tracks stay
  plain `Ref`s instead of fake branches keyed `origin/x`.
- `Branch.cleanup` asks `refs.cleanup.absorbed()` about its local ref, then about its upstream ref
  when that one may be deleted (on `origin`, not the default branch, against an `origin` base). An
  upstream still present that can't go keeps the branch; a gone or local upstream has nothing to
  delete. Verdicts are computed on first ask and cached per commit, so a branch and an upstream at
  the same commit cost one check: `--merged` runs once per snapshot, `merge-tree` only for commits
  it didn't list, `git cherry` (and the squash check, see [git reads](./git-reads.md)) only for those
  whose `merge-tree` conflicts. Squash-merged, rebase-merged and cherry-picked all give `SQUASHED`
  (deleted with `-D`), `mgit b` calls them all "squash-merged". Nothing gets written back
  into `Branch`, there is no fan-out over all branches.
- `Cleanup` gets the `Git` it needs passed in, instead of reaching it through `parent.parent`.
- The model returns plain values (strings, counts, enums), `render` turns them into `rich`
  renderables. `Style` holds the colors and icons, the legend stays next to the icons.
- The model raises one exception type when it must stop, `main()` prints it and exits. Its subclass
  `GitPrompted` stops a whole workspace run, where any other `MgitError` stops only its checkout.
- `find_target(folder)` picks what a command applies to: the innermost checkout around the current
  folder when none is given, otherwise `folder` as a checkout, or as a workspace.
- A command reads like: `checkout.safe_pull(report)`, then
  `console.print(render.checkout_status(checkout.snapshot, report))`.
