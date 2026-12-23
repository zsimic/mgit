# `mgit clone` with several links

`mgit clone <link>...`, or `-` to read them from stdin, one per line: whatever lists repos (a code
search, `gh repo list`, `rg -o` over notes) pipes into the rules. Today it's one link per run
([clone](../clone.md#subcommands)).

```console
$ gh repo list pallets --json url --jq '.[].url' | mgit clone -
~/src/pallets/click      cloned
~/src/pallets/flask      already cloned
~/src/pallets/jinja      cloned
~/src/pallets/gone       not cloned: repository not found
4 repos: 2 cloned, 1 already there, 1 failed
```

One link keeps today's output exactly (the spinner, then `clone_details()`): only several get the
table.

## Reading `-`

- A line is a link, trimmed; blank lines and `#` comments skipped. No hunting for links in free text:
  that's the job of whatever feeds it.
- `-` with a terminal on stdin is an error: waiting for typed input would be a prompt, and mgit
  never prompts.
- Gotcha: `split_global_args()` takes any argument starting with `-` for an option, so a bare `-`
  ends up a global one and `CommandGroup.normalized_args()` never inserts `get`. `-` must count as
  an argument there.

## Resolve all, then clone

1. **Resolve every link first**, the config loaded once, short names' `git ls-remote` in parallel
   (as for one). A link that doesn't resolve is a failed row, never a stop.
2. **One clone per repo**: two links to the same repo (a pull request and a file of it) clone it
   once. Two repos for the same folder: both failed rows, neither cloned, as the folder taken by
   another repo is an error today.
3. **Clone, 4 at a time**: clones are bandwidth-bound, and several to one host at once is what a
   forge throttles first. Rows appear as each one ends, as on a workspace (`WorkspaceProgress`),
   sorted by folder; git's whole message for each failure after the table, as `groom` does.
4. A short name finding a folder of checkouts (`astral-sh`): a row, nothing to clone.

The exit code is non-zero when any row failed. Ctrl-C stops the clones running (`Git.interrupt_all()`,
see [running git](../running-git.md#ctrl-c)), each one's folder removed as for a failed clone, and
starts no other.

## Options

- `-n`: every row says `would clone`, `-v` lists the git commands.
- `--print-folder`: each folder cloned or already there, absolute, one per line, in input order:
  `... | mgit clone --print-folder - | xargs -n1 mgit pending`. Failures go to stderr, the exit code
  says there were some.

## Tests

The fake ssh of `tests/test_clone.py` (`local_ssh()`): one CLI run with three links on stdin, two of
them to the same repo and one failing; `-` refused from a terminal; `-n`; `--print-folder` keeping
the order. The one-link output is already pinned.
