# Proposed

Designs for commands not written yet: nothing here is behavior. Once a command lands, its page
moves up to `docs/` (and what users see to the [guide](../../guide/index.md)), rewritten to point
at the code.

- [Health](./health.md) — `mgit report health [checkout]`: whether a cloned open source project is
  alive, and how many people carry it. The next one of [`mgit report`](../report.md).
- [Ignored](./ignored.md) — `mgit report ignored [checkout]`: what's ignored and by which rule, files
  ignored by mistake, and files that should be ignored. Shares nothing with `health`, can come at any point.
- [Clone a list](./clone-many.md) — `mgit clone -`: links piped in from another tool, all checked,
  then cloned per the rules. Nice to have, comes last.
