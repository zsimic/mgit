# Proposed

Designs for commands not written yet: nothing here is behavior. Once a command lands, its page
moves up to `docs/` (and what users see to the [guide](../../guide/index.md)), rewritten to point
at the code.

- [Report](./report.md) — `mgit report` (`r`): a group of read-only overviews, the ground its
  subcommands share (who is who, bots, `--since`, config), the names, the plan.
- [Contributors](./contributors.md) — `mgit report contributors`: who wrote the commits of a
  checkout. Comes first.
- [Health](./health.md) — `mgit report health [checkout]`: whether a cloned open source project is
  alive, and how many people carry it.
- [Ignored](./ignored.md) — `mgit report ignored [folder]`: files committed though ignored, and the
  disk ignored files take, in a checkout or a workspace.
- [Clone several](./clone-many.md) — `mgit clone <link>...` and `mgit clone -`: links piped in from
  any search, cloned per the rules.
