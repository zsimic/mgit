# Write your config

`mgit clone`, `mgit info` and [audits](audit.md) need a config file. Plain `mgit` works without one
and uses your rules to find [nested checkouts](workspaces.md) when you add them.

## Your first rule

Run `mgit config --path` to find the file. Create its parent folder if needed and save this in it.

```ini
[clone]
github.com/{owner}/{name} = ~/src/{owner}/{name}
```

The **repo goes on the left** and its folder on the right. No quotes are needed. A `#` starts a
comment, and so does a `;` at the start of a line. Test the rule without cloning.

<pre class="mgit-term"><code><span class="p">$</span> mgit info https://github.com/psf/requests
<b>~/src/psf/requests</b>  <span class="dim">not cloned</span>
<span class="pushed">https://github.com/psf/requests.git</span>
  <span class="dim">rule</span>  github.com/{owner}/{name} -> ~/src/{owner}/{name}
  <span class="dim">repo</span>  github.com/psf/requests
</code></pre>

`mgit config` displays the file and reports errors. The default is `~/.config/mgit/mgit.ini`
(or `$XDG_CONFIG_HOME/mgit/mgit.ini`). You can [split it](rules.md#several-files) in several files. With
`$MGIT_CONFIG`, mgit only reads the file it names.

## Keep your own repos together

Replace `me` and `my-org` with your GitHub names.

```ini
[clone]
github.com/{owner}/{name} = ~/src/{owner}/{name}
github.com/me/{name} = ~/github/{name}
github.com/my-org/{name} = ~/github/{name}
```

- The pattern with the most fixed text wins. Your repos and your organization's go to
    `~/github/<repo>`. Ties are errors.
- Placeholders like `{name}` match within a single path segment. Use each one in the folder.
- Different patterns can still point to the same folder. If both owners have a repo called
    `api`, the second clone will stop. Keep `{owner}` in the folder to avoid that collision.

## More hosts

Add lines under the same `[clone]` heading. Use absolute paths or start with `~`.

```ini
git.example.com/team/{name} = ~/work/{name}
gitlab.com/team/{sub}/{name} = ~/gitlab/team/{sub}/{name}
```

The GitLab rule above expects exactly one subgroup under `team`. To mirror all of GitLab, use one rule
per depth:

```ini
gitlab.com/{group}/{name} = ~/gitlab/{group}/{name}
gitlab.com/{group}/{sub}/{name} = ~/gitlab/{group}/{sub}/{name}
```

Then `mgit ~/gitlab` shows everything, `mgit ~/gitlab/team` one group, and `mgit ~/gitlab/team/sub`
one subgroup. Add a rule for each deeper level: without one, mgit says that no rule matches.

### Links to a page

mgit recognizes page links on github.com and gitlab.com. For your own servers, give the host you
clone from, after any [aliases](rules.md#hosts).

```ini
[forges]
git.example.com = github
lab.example.com = gitlab
```

Now `git.example.com/team/api/pull/12` means `team/api`, and `lab.example.com/team/sub/api`
keeps the subgroup. You still need a clone rule for each depth. This setting only tells mgit how
to read links. It doesn't enable API calls to those servers.

`github` also suits other hosts where a repo is always `owner/name`, such as `codeberg.org` or
`bitbucket.org`.

On other hosts mgit expects the whole repo path. If a shorter rule could also match, use an SSH
URL or a URL ending in `.git` to make the repo explicit.

See [more rules](rules.md) for several files, aliases, SSH URLs and folders that depend on a script.
Use [audit](audit.md) to check existing clones.
