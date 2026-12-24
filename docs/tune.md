# Speeding up Git

How `mgit upkeep speed-up` works.

**mgit never changes what Git does.** This holds for anything that writes to a checkout, not just
`speed-up`. Keep every branch available to `git switch`, fetch and `groom`. Allowed: caches Git uses on
its own, and maintenance it would do eventually.

The other config writes, by [`clone` and `fix-origin`](./audit.md#fix-origin), only give `origin`
another URL of the same repo.

## Choosing steps

`Tuning.read()` in `src/mgit/model.py` selects steps. `TunePlan` yields commands in order
so the caller can display each before running it and use the probe result for the next step.
The following measurements motivated the thresholds in `Tuning`.

- **Packed refs** reduced `for-each-ref` from 1.02 s to 0.04 s. The checkout had 11,960
  loose refs but only 15 loose objects, so automatic garbage collection hadn't helped.
- **Commit-graph** reduced `for-each-ref --merged` from 0.90 s to 0.28 s. Git reads newer
  commits normally. Skip shallow repositories, existing graphs and explicit opt-outs.
- **Untracked cache** reduced `status` from 0.7 s to 0.14 s for 14k files in 16k folders.
  It depends on directory mtimes. Test them first (about six seconds). A failed probe sets
  `core.untrackedCache` to false, suppressing further hints. Respect explicit on/off settings
  and `feature.manyFiles` when enabled.

## Cost of detection

Status walks loose refs, reads the index header and checks graph files on disk. Only potential
graph or cache candidates need a Git config subprocess. Its exit code 1 when nothing matches
is normal. Use `mgit -v` to see the reason for each `⎈`.

## Rejected

- Narrowing the fetch refspec or deleting remote-tracking refs saved the most in a checkout
  with 12.5k remote branches, but hid branches from `git switch` and `groom`.
- Built-in filesystem monitors and scheduled maintenance introduce background processes.
- Aggressive garbage collection is slow. Immediate pruning shortens the recovery window.
