# Report

`mgit report` groups occasional analyses outside the daily status path. There is no obvious
default subcommand. Short aliases such as `mgit r c` keep the extra word cheap.

- [Contributors](./contributors.md) counts authors on the default branch and applies
  [identity rules](./who-is-who.md). A forge can be the committer on a squash merge.
- [Health](./health.md) adds project context. Only this report can initiate a fetch or ask
  the GitHub API.
- [Ignored](./ignored.md) explains rules from several sources. It also accepts a workspace,
  where only the hints make sense side by side.

## Adding a report

In `src/mgit/cli.py` add a `FolderTargetCommand` to `ReportCommand.subcommands` with an unused
`short_name`. Implement `run_single()`. The default `act()` path would print ordinary status
afterward. Set `single_only` or implement `run_multi()` with [worker-side reads](./speed.md)
as `IgnoredCommand` does. Keep checkout changes limited to an optional fetch.

Offer [JSON](./contributors.md#--json) for computed results other tools can use. Keep it
independent of display limits. The human report belongs in [render](./output.md).
`model.Report` is a separate concept that collects notes and problems for status commands.
