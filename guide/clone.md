# Clone from any link

Someone sent you a link to a file, a pull request, a code search result? Paste it as is: `mgit
clone` (`mgit c`) works out the repo, and clones it into the folder your rules give it.

<pre class="mgit-term"><code><span class="p">$</span> mgit clone https://github.com/psf/requests/blob/main/src/requests/api.py#L14
~/src/psf/requests  cloned
<span class="pushed">https://github.com/psf/requests.git</span>
  <span class="dim">rule</span>  github.com/{owner}/{name} -> ~/src/{owner}/{name}
  <span class="dim">repo</span>  github.com/psf/requests
</code></pre>

The folder comes first, ready to `cd` into. Then the URL it was cloned from, and how your rules
placed it. Clone it again, from this link or any other to the same repo: `already cloned`.

!!! info "You need a config first"

    The rules saying which repo goes where live in `~/.config/mgit/mgit.toml`. No file yet? `mgit
    clone` prints one to start from. Two lines are enough: see [write your config](config.md).

## Links that work

Anything that names the repo at its start, on any forge your rules cover:

- a repo page, a file, a line, a pull request, an issue: `https://github.com/psf/requests/pull/6710`
- a clone URL, https or ssh: `git@github.com:psf/requests.git`
- a GitLab web link: `https://gitlab.com/group/project/-/blob/main/README.md`
- a code search result (sourcegraph.com links are known, add your own [hosts](rules.md#hosts))

## Where would it go?

`mgit info` (`mgit i`) tells the same without cloning, `-n` shows the `git clone` that would run:

```console
$ mgit clone -n git@github.com:astral-sh/uv.git
~/src/astral-sh/uv  would be cloned
https://github.com/astral-sh/uv.git
  rule  github.com/{owner}/{name} -> ~/src/{owner}/{name}
  repo  github.com/astral-sh/uv
  $ git clone --quiet -- https://github.com/astral-sh/uv.git ~/src/astral-sh/uv
```

With no link, `mgit info` tells about the checkout you're in: where it should be, and whether its
`origin` is the URL your rules expect.

## Short names

Once cloned, a repo is known by its folder, under your rule's root: `requests`, or `psf/requests`.

```console
$ mgit info requests
~/src/psf/requests
https://github.com/psf/requests.git
  rule  github.com/{owner}/{name} -> ~/src/{owner}/{name}
  repo  github.com/psf/requests
```

A name that isn't cloned yet works too when your rules leave one possibility: with
`~/github/{name}` for `github.com/me/{name}`, `mgit clone tool` clones `github.com/me/tool`, after
checking it exists. A name that fits several checkouts or repos is an error listing them: pick one.

A name can also be a folder of checkouts, `mgit info astral-sh`: it lists the checkouts in it.

## `cd` there in one go

A program can't change its shell's folder, a shell function can. With `--print-folder`, `mgit clone`
prints only the folder (nothing when it fails, the error going to stderr):

```zsh
ccd() { local folder; folder=$(mgit clone --print-folder "$@") && cd "$folder"; }
```

`ccd <link>` clones and goes there; `ccd requests` just goes there.

## What a clone is

A plain `git clone <url> <folder>`: no shallow clone, no special setup, so git and every other tool
see an ordinary checkout. Nothing is asked of a forge's API (no tokens): only git talks to the
network, and git never prompts, so a clone needing credentials git can't find fails at once.
