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

In `src/mgit/cli.py` add a command to `ReportCommand.subcommands` with an unused `short_name`. Keep
checkout changes limited to an optional fetch. Its base class depends on what the report is about:

- **The project**, whoever's clone it's read from: a `RepoReportCommand`, that takes a `REPO`. Implement
  `report_on()`.
- **What's in the checkout** (local files, settings): a `FolderTargetCommand`, that takes a `FOLDER`.
  Implement `run_single()`, the default one would print ordinary status, and `run_multi()` with
  [worker-side reads](./speed.md) as `IgnoredCommand` does.

Offer [JSON](./contributors.md#--json) for computed results other tools can use. Keep it independent of
display limits. In contributors and health, use `_count` for totals such as `commit_count`. Keep lists
plural, including `trend.commits`. The human report belongs in [render](./output.md). `model.Report` is
a separate concept that collects notes and problems for status commands.
