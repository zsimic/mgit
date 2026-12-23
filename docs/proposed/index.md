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
- [Ignored](./ignored.md) — `mgit report ignored [checkout]`: what's ignored and by which rule, what is
  but shouldn't be, and what isn't but should.
- [Clone a list](./clone-many.md) — `mgit clone -`: links piped in from another tool, all checked,
  then cloned per the rules. Nice to have, comes last.
