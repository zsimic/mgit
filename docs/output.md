# Output

`src/mgit/render.py` owns Rich formatting. Keep symbols, colors and `Style.legend()` together.
The [status guide](../guide/status.md) explains the conventions and shows a copy of `mgit legend`:
update it too. Check on actual terminals, particularly narrow ones, and through pipes.

## Layouts

- `StatusLine` builds one checkout's line or a workspace row. The workspace uses the sync
  column for `†` when eligible and moves rewrite labels into remarks. The other-branch
  count omits both current and default branches. `+3†` says at least one qualifies.
- `file_lines()` groups changes in status order and samples large groups. Each group has
  its own cap, so thousands of deletions don't hide the one modified file.
- `WorkspaceTable` measures at render time. Shrink the longer of checkout and branch names
  first to reserve space for problems. Rich's minimum width alone can overflow on a long
  name without spaces. `branch_table()` instead reserves space for everything but the subject.
- `WorkspaceProgress` starts with all names, updates rows [as workers finish](./speed.md)
  and erases the live view before printing the final table for scrollback. Keep progress on
  real terminals only, even with forced colors. `-vv` disables it to protect debug output.
- `clone_details()` shares the folder-first layout between `info` and `clone`. The machine path for
  `find-or-clone` bypasses Rich so it stays absolute, unwrapped and uncolored.

## Terminal pitfalls

- Treat every repo string as untrusted. `SafeConsole.render()` filters control characters
  except tabs and newlines from ordinary segments, preserving Rich's own control segments.
  Hyperlink targets live in styles, so `url_text()` must filter them separately. Keep raw
  values in the model. JSON goes through `json.dumps()` outside Rich.
- Use `Text` for paths containing brackets. Disable automatic highlighting of numbers and
  URLs. Append styled spans separately so later additions don't inherit the first style.
- Keep `force_terminal=None` in auto mode for terminal and environment detection. Test
  `NO_COLOR` and pipes separately from interactivity. Explicit `--color always` wins over `NO_COLOR`.
- Use single-cell symbols. Emoji width and variation selectors differ by terminal. Rich
  strips some trailing spaces, so pad on the left.
- Use purple for local state and teal for remote. Dim counts superseded by a likely rewrite.
  A tangled divergence keeps both counts prominent. Age colors use distinct shades because
  terminals generally offer just one dim level.
