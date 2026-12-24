# Clone from a link

`mgit clone` (`mgit c`) takes a link to a repo, file, issue or pull request. It clones the
repo's default branch. A file link with a revision won't switch you to that revision.

## Choose a destination

Run `mgit config --path` to find your [config file](config.md). If you're starting from
scratch, create the parent folder and save these two lines in the file.

```toml
[clone]
"~/src/{owner}/{name}" = "github.com/{owner}/{name}"
```

Check the destination with `mgit info https://github.com/psf/requests`.
Then clone from a link. Quote it so the shell leaves characters like `?` and `&` alone.

<pre class="mgit-term"><code><span class="p">$</span> mgit clone 'https://github.com/psf/requests/blob/main/src/requests/api.py#L14'
~/src/psf/requests  cloned
<span class="pushed">https://github.com/psf/requests.git</span>
  <span class="dim">rule</span>  github.com/{owner}/{name} -> ~/src/{owner}/{name}
  <span class="dim">repo</span>  github.com/psf/requests
</code></pre>

Run it again and you'll see `already cloned`. To preview the Git command before cloning, use
`mgit clone -n <link>`.

## Which links work?

- Web links and HTTPS or SSH clone URLs work when a rule matches the host and repo path.
    Even `git@github.com:psf/requests.git` uses HTTPS by default. Your [host settings](rules.md#hosts)
    choose the clone URL.
- Sourcegraph links to GitHub and GitLab repos have built-in aliases.
- GitLab support is limited to [fixed-depth rules](config.md#more-hosts).

## Short names

A short name describes a folder under your clone rules. With the rule above, after cloning,
`mgit info requests` and `mgit info psf/requests` both find `~/src/psf/requests`.

`mgit info psf` can list the repos in `~/src/psf`. Inside a checkout covered by your rules,
`mgit info` checks its location and `origin`.

If there's no local match, mgit can try possible repos with `git ls-remote`, even for `info`
or `clone -n`. Give the full link if several repos match. Use `mgit clone get audit` for a
short name like `audit` that doubles as a subcommand.

## `cd` there in one go

Add this function to your shell (`ccd`: clone and `cd`). On success, `--print-folder` prints only
the checkout's absolute path.

```zsh
ccd() { local folder; folder=$(mgit clone --print-folder "$@") && cd "$folder"; }
```

Then `ccd <link>` clones and enters the repo. `ccd requests` enters an existing clone.
