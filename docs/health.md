# Health

`ProjectHealth` in `src/mgit/health.py` combines local history with optional GitHub answers.
See the [guide](../guide/health.md) for the rows. Keep them independent. A score would hide
a single issue that rules out a dependency.

Out of scope: repos that aren't cloned, several repos per run, package registries (one per
language) and hand-maintained facts, like who backs a project.

## Local evidence

- `HealthCommand` fetches before constructing the report unless
  [fresh](./git-reads.md#freshness-is-the-fetch_head-mtime) (at most 12 hours old with no empty
  `FETCH_HEAD`) or offline. Fetch failure stops the report.
  Offline with stale data leaves state unknown unless the cache identifies an archived project.
- One `History` supplies [contributors](./contributors.md) for the chosen period and, when
  history covers it, the previous period of equal length. A year by default avoids judging
  slower projects by a quiet quarter. Only human commits signal activity.
- `--trend` uses the same periods as contributors. `carried` plots contributing people per
  period. Alternate rows carry bars to keep adjacent shapes legible.
- `Release` uses dated local tags containing a digit, including pre-releases. A shallow clone
  has an unknown start date, and unknown releases if it has no such tags.
- `License` inspects root files on the base because a fetch leaves the working tree alone.
  Matching near the start avoids picking up license names from prose about other components.
  It can't distinguish “only” from “or later”. In a 44-repo trial it recognized 40, with
  two unknown and two missing.

## Forge API

`Forge.repo()` in `forge.py` asks for metadata only for a github.com origin. Issue counts in
that response include pull requests. Use up to three issue searches with the returned current
name, since a renamed repo can redirect for metadata but fail in search. Skip searches for
disabled issues and the closed subset if none opened. See `test_no_request_wasted`.

`ForgeCache` stores only used fields under `$XDG_CACHE_HOME/mgit/forge/github.com/<owner>/<name>/`
(default cache root `~/.cache`), keyed by the requested name, lowercased. Each question expires
independently after 12 hours. Cache by window length so a moving date doesn't cause a miss.
Validate cached fields like live answers. Refusals aren't cached. A `ForgeError` stops further
requests and fails the command while preserving local results and earlier answers. An offline
cache miss is expected.

## The token goes to its host only

- `Token.from_env()` prefers `GH_TOKEN` over `GITHUB_TOKEN`. Reject line breaks before the HTTP
  library can echo them. Never log the token or retry anonymously on refusal.
- Validate names from both the checkout and the API with `Forge.checked_name()`.
- `NoRedirects` disables urllib's automatic forwarding. `_get()` handles redirects through
  `_send()`, which checks the full HTTPS prefix including the slash after `api.github.com`
  before adding authorization. Preserve that order.
- `tests/test_health.py` exercises redirects, errors and caching. `_no_forge` in
  `tests/conftest.py` isolates tests from real credentials and GitHub.
