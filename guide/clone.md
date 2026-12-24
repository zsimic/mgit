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

A short name is never a path, even if there's such a folder where you are. For a folder, start with
`./`, `../`, `~/` or `/`: `mgit info ./requests`, or `mgit info .` for the current one.

`mgit info psf` can list the repos in `~/src/psf`. Inside a checkout covered by your rules,
`mgit info` checks its location and `origin`.

Part of a name is enough for `mgit info`: `mgit info reque` finds `~/src/psf/requests`, and
`mgit info astral` finds the folder `~/src/astral-sh`. An exact name wins over a partial one, then a
checkout wins over a folder of them. If several match, mgit lists the first five.

`mgit clone` looks for a word the same way: `mgit clone flask` finds an existing `flask-login`. Use
`pallets/flask` or a link to clone the other one.

If there's no local match, `mgit info` and `mgit clone` ask the hosts in your rules which one has the
repo. A single word needs a rule where only the name is missing, like `github.com/me/{name}`, and at
least two characters. mgit stops if several hosts have the repo, or if one can't be reached. Give the
full link then.

The repo's name must start and end with a letter or digit, without `--` in it. It can have a dot before
that, like `.github`. For any other, give the full link, or the checkout's folder (`./my--repo`).

Case doesn't matter: `nixos/nix` finds an existing `~/src/NixOS/nix`. A new clone keeps the case you
gave, or your rule's.

A [rule for one owner](config.md#keep-your-own-repos-together) settles it. With
`"~/github/{name}" = "github.com/me/{name}"`, `me/tool` always means `github.com/me/tool`, in
`~/github/tool`. To get a repo of the same name from another host, give its full link.

`mgit clone -n` asks no host. It shows what your rules say, whether the repo exists or not. If they
allow several repos, it lists them.

## Clone a list

`mgit clone -` reads links from another command, one per line, and clones each repo where your rules
put it. Use it for your own repos on a new machine, or for what a code search finds.

<pre class="mgit-term"><code><span class="p">$</span> gh repo list me --source --json url --jq '.[].url' | mgit clone -
~/github/notes   already cloned
~/github/secret  <span class="problem">not cloned: needs credentials: private, or not there</span>
~/github/site    cloned
~/github/tool    cloned

~/github/secret
fatal: could not read Username for 'https://github.com': terminal prompts disabled

<span class="dim">4 repos: 2 cloned, 1 already cloned, 1 failed</span>
</code></pre>

- mgit checks the whole list first. If a line isn't clear, it says which and why, and clones nothing.
- Lines must be links with their host, not short names. Blank lines and lines starting with `#` are
    skipped. Several links to the same repo are fine.
- If a clone fails, the others go on. Run the same command again to retry: repos already there are
    left alone.
- `mgit clone -n -` shows where each repo would go.
- 8 repos are cloned at once, `--workers N` changes that: fewer if a host drops connections, say.

To run something in each repo, `--print=checkout` prints only their absolute paths, in the order of the
list. Failures go to stderr.

```sh
cat links.txt | mgit clone --print=checkout - | while read -r folder; do
    git -C "$folder" log -1 --oneline
done
```

## `cd` there in one go

Add this function to your shell (`ccd`: clone and `cd`). On success, `--print` prints only
the absolute path to go to.

```zsh
ccd() { local folder; folder=$(mgit clone --print=checkout "$@") && cd "$folder"; }
```

Then `ccd <link>` clones and enters the repo. `ccd requests` enters an existing clone,
and so does `ccd reque`. If several match, they're listed and you stay where you are.

A word can also match a folder of checkouts, like `~/src/psf`. You choose where `ccd psf` goes:

- `--print=checkout`: always to a checkout. A folder only counts when no checkout matches, for the one
    checkout in it. If it has several, they're listed.
- `--print=any`: to the best match, as `mgit info` finds it. Here that's `~/src/psf` itself, to run
    `mgit` on all its checkouts for example.

`mgit clone` and `ccd` follow your rules. If the checkout you name is [misplaced](audit.md#verdicts),
they warn you and clone its repo where it belongs. The misplaced one stays as it is.

### See where you landed

This longer version also shows which repo you're in, and its status on one line.

```zsh
ccd() {
    local folder
    folder=$(mgit clone --print=checkout "$@") && cd "$folder" || return
    mgit info
    mgit status --short
}
```

`mgit status --short` is instant, and shows how old your last fetch is. For fresh remote information
each time, use `mgit fetch --short` instead: `ccd` then waits for the network.
