# `mgit clone -`

`mgit clone -` reads links from stdin, one per line, and clones each repo where the rules put it. A
convenience on top of [clone](../clone.md), for a handful of repos some other tool lists, not a mass
cloner:

```console
$ gh repo list zsimic --source --limit 10 --json url --jq '.[].url' | mgit clone -
~/github/mgit     already cloned
~/github/pickley  cloned
~/github/runez    cloned
~/github/secret   not cloned: needs credentials
4 repos: 2 cloned, 1 already cloned, 1 failed
```

- One's own repos on a new machine, an organization's few.
- The repos a code search finds, to try a change on all of them (a new Python version, say) before
  asking anyone to make it. That list can be long, and works the same.

`... | xargs -n1 mgit clone` does the job today, one repo at a time. What `-` adds: the whole list is
checked before anything is cloned, clones run side by side, one summary. Nice to have: it comes last.

## One argument, still

`mgit clone` keeps its one argument, a link or `-`. Not `mgit clone <link>...`: `mgit clone <url>
<folder>` is a git habit, an error today and it should stay one, rather than `<folder>` being taken for
another repo.

Gotcha: `split_global_args()` takes any argument starting with `-` for an option, so a bare `-` ends up
a global one and `CommandGroup.normalized_args()` never inserts `get`. `-` must count as an argument
there. With a terminal on stdin, `-` is an error: waiting for typed input would be a prompt, and mgit
never prompts.

## Links only

A line is a link with its host: `https://github.com/zsimic/runez`, `git@github.com:zsimic/runez.git`,
`github.com/zsimic/runez`, a link to a file in it. Trimmed, blank lines and `#` comments skipped.

**No short names**, `runez` nor `zsimic/runez`. For one repo, `mgit clone runez` is forgiving: whoever
typed it sees at once what it took it for. Nobody looks at each line of a list. And `zsimic/runez`
isn't an owner and a name to mgit but [a folder](../clone.md#short-names): with rules for
`~/src/{owner}/{name}` and `~/projects/{group}/{name}`, `web/kit` is `github.com/web/kit` or
`git.example.com/acme/web-kit`, and only the network can tell. Tools that list repos can all give
links. Accepting `owner/name` later would break nothing, the other way around would.

So a line goes to `link_segments()` then `CloneConfig.place()`, not through `resolve()`, which also
takes short names and folders.

## All clear, or nothing cloned

Every line is checked first, in worker threads (a placeholder's command can take 10 s). Any problem
stops the run before the first clone, all of them listed with their line number, not just the first:

- not a link, no rule for it, or two rules matching as specifically
- a placeholder's command giving several values, none of them settled by a folder already there
  (`Placement.arbitrary_note`): a warning for one repo, too vague for a list
- the folder is taken: by something else on disk, or by another repo of the list (compared ignoring
  case, as macOS does)
- one repo's folder inside another's: with `~/ws/{name}` and `~/ws/ha/{name}`, a repo called `ha` and
  any of `ha/`'s. It goes unnoticed today, one link at a time: `ha`, then `ha/core`, puts a checkout
  inside the other. `CloneTarget` should refuse it for one link too.

**The same repo twice is fine**, cloned once: nothing is ambiguous about it, and it's what a code search
gives, a link per file found. `sort -u` can't help there, the links differ. An already cloned repo is
fine too: running the same list again picks up where it stopped, with no state to keep.

## Clones side by side

4 at a time to start with, to be measured as [speed](../speed.md) did for fetches: several clones from
one host at once is what a forge throttles first. Past this point a failure is a row, the others go on.
`CloneTarget.clone()` was written for one at a time:

- **Parent folders**: a failed clone removes the empty parents it created, maybe just before another
  clone uses them. Seen in a test (1 of 75 clones: `cannot change to '.../src/pal'`). Here all the
  parents are created first, those left empty removed once, at the end.
- **`GitPrompted` must be a failed row**, not stop them all as it stops a workspace: with no
  credential helper, GitHub asks for a login for any repo that's private, or not there. `answers()`
  already catches it.
- **Ctrl-C** stops the clones running (`Git.interrupt_all()`, see
  [running git](../running-git.md#ctrl-c)) and starts no other. What got cloned is still listed.

## Output

- Meanwhile, on a terminal: how many are done, the failures so far, and the clones running, as
  `AuditProgress` does.
- At the end, the table sorted by folder, then git's whole message for each failure, then the totals.
  The exit code is non-zero when any row failed.
- `-n`: the same checks, then every row says `would be cloned`.
- `--print-folder`: each folder cloned or already there, absolute, one per line, once each, in input
  order: `... | mgit clone --print-folder - | while read -r folder; do ...; done`, to run something in
  each. Failures go to stderr.

One link as an argument keeps today's output exactly.

## Tests

The fake ssh of `tests/test_clone.py` (`local_ssh()`). One run with links on stdin, two of them to the
same repo, one failing next to one that works in the same new parent folder, one asking for
credentials (`auth_url`): the others still cloned. One with every kind of refused line, all reported,
nothing cloned. `-` refused from a terminal, `-n`, `--print-folder` keeping the order, `mgit clone <url>
<folder>` still an error.
