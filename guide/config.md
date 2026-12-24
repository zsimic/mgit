# Write your config

`mgit clone`, `mgit info` and [audits](audit.md) need a config file. Plain `mgit` works without one
and uses your rules to find [nested checkouts](workspaces.md) when you add them.

## Your first rule

Run `mgit config --path` to find the file. Create its parent folder if needed and save this
[TOML](https://toml.io) in it.

```toml
[clone]
"~/src/{owner}/{name}" = "github.com/{owner}/{name}"
```

The **folder goes on the left** and the repo pattern on the right. Test the rule without cloning.

<pre class="mgit-term"><code><span class="p">$</span> mgit info https://github.com/psf/requests
<b>~/src/psf/requests</b>  <span class="dim">not cloned</span>
<span class="pushed">https://github.com/psf/requests.git</span>
  <span class="dim">rule</span>  github.com/{owner}/{name} -> ~/src/{owner}/{name}
  <span class="dim">repo</span>  github.com/psf/requests
</code></pre>

`mgit config` displays the file and reports errors. The default is `~/.config/mgit/mgit.toml`
(or `$XDG_CONFIG_HOME/mgit/mgit.toml`). `$MGIT_CONFIG` overrides the whole path.

## Keep your own repos together

Replace `me` and `my-org` with your GitHub names.

```toml
[clone]
"~/src/{owner}/{name}" = "github.com/{owner}/{name}"
"~/github/{name}" = ["github.com/me/{name}", "github.com/my-org/{name}"]
```

- The pattern with the most fixed text wins. Your repos and your organization's go to
    `~/github/<repo>`. Ties are errors.
- Placeholders like `{name}` match within a single path segment. Use each one in the folder.
- Different patterns can still point to the same folder. If both owners have a repo called
    `api`, the second clone will stop. Keep `{owner}` in the folder to avoid that collision.

## More hosts

Add lines under the same `[clone]` heading. Use absolute paths or start with `~`.

```toml
"~/work/{name}" = "git.example.com/team/{name}"
"~/gitlab/team/{sub}/{name}" = "gitlab.com/team/{sub}/{name}"
```

Patterns match the **start** of a link so mgit can skip `/pull/12` or `/blob/main/...`.
The GitLab rule above expects exactly one subgroup under `team`. To mirror a whole GitLab server,
use one rule per depth:

```toml
"~/gitlab/{group}/{name}" = "gitlab.com/{group}/{name}"
"~/gitlab/{group}/{sub}/{name}" = "gitlab.com/{group}/{sub}/{name}"
```

Then `mgit ~/gitlab` shows everything, `mgit ~/gitlab/team` one group, and `mgit ~/gitlab/team/sub`
one subgroup. Add a rule for each deeper level, and check the `repo` line in `mgit info`: without the
right rule, a web link to `group/sub/repo` can be taken for `group/sub`. A clone URL, like
`https://gitlab.com/group/sub/repo.git`, never is: mgit says that no rule matches it.

See [more rules](rules.md) for includes, aliases, SSH push URLs and custom placeholders.
Use [audit](audit.md) to check existing clones.
