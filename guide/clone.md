# Clone from a link

`mgit clone` (`mgit c`) takes a link to a repo, file, issue or pull request. It clones the
repo's default branch. A file link with a revision won't switch you to that revision.

## Choose a destination

Run `mgit config --path` to find your [config file](config.md). If you're starting from
scratch, create the parent folder and save these two lines in the file.

```ini
[clone]
github.com/{owner}/{name} = ~/src/{owner}/{name}
```

Check the destination with `mgit info https://github.com/psf/requests`.
Then clone from a link. Quote it so the shell leaves characters like `?` and `&` alone.

<pre class="mgit-term"><code><span class="p">$</span> mgit clone 'https://github.com/psf/requests/blob/main/src/requests/api.py#L14'
~/src/psf/requests  cloned
<span class="pushed">https://github.com/psf/requests.git</span>
  <span class="dim">rule</span>  github.com/{owner}/{name} -> ~/src/{owner}/{name}
  <span class="dim">repo</span>  github.com/psf/requests
</code></pre>

Run it again and you'll see `already cloned`, the repo stays as it is. With `mgit clone --pull <link>`,
mgit tries a [fast-forward](groom.md#pull-fetch-main). Tracked changes block it. Untracked files
can stay unless Git would overwrite one.

To preview the Git command before cloning, use `mgit clone -n <link>`.

## Which links work?

- Web links and HTTPS or SSH clone URLs work when a rule matches the host and repo path.
    Even `git@github.com:psf/requests.git` uses HTTPS by default. Your [host settings](rules.md#hosts)
    choose the clone URL.
- Sourcegraph links to GitHub and GitLab repos have built-in aliases.
- For your own GitHub or GitLab server, set [`[forges]`](config.md#links-to-a-page) for page links.
- GitLab support is limited to [fixed-depth rules](config.md#more-hosts).

## Short names

For a repo that your rules know, `owner/name` is enough. With the rule above, `mgit clone psf/requests`
clones `https://github.com/psf/requests`.

For your own repos, a [rule for one owner](config.md#keep-your-own-repos-together) lets you leave the
owner out. With `github.com/me/{name} = ~/github/{name}`, `mgit clone tool` means
`github.com/me/tool`, in `~/github/tool`. If you have such rules for several owners, and more than one
has a `tool`, mgit lists them. Add the owner then: `mgit clone me/tool`. Once it's cloned, `tool` means
that one.

`clone` needs **one repo URL and one destination**. A rule naming the owner wins over a general
one. A folder name alone can't identify the repo. If `acme/web-kit` goes in `~/src/web/kit`,
use `mgit clone acme/web-kit`. `mgit clone web/kit` means the repo `kit` owned by `web`.

`clone` never takes a local path. To [find a checkout](#find-a-clone), use `mgit info requests`.
To inspect or update a particular folder, use `mgit info ./requests` or `mgit pull ./requests`.

For a short name with no local match, mgit asks the hosts in your rules whether they have it.
For a single word it does this only with 2 to 29 characters. Otherwise use `owner/name` or a link.
Use the full link to choose a host when several have the repo or one is unreachable.

The repo's name must start and end with a letter or digit, without `--` in it. It can have a dot before
that, like `.github`. For other names, give the full link.

Case doesn't matter: `nixos/nix` finds an existing `~/src/NixOS/nix`. A new clone keeps the case you
gave, or your rule's.

`mgit clone -n` skips remote checks and lists every repo your rules allow. It still runs
[configured commands](rules.md#folders-not-in-the-link) to work out the destination.

## Find a clone

`mgit info` also searches your clones, by any part of their name: `mgit info reque` finds
`~/src/psf/requests`. An exact name wins over a partial one. If several match, mgit lists the first
five.

A word can match a folder of repos too: `mgit info psf` lists those in `~/src/psf`, and
`mgit info astral` those in `~/src/astral-sh`. If nothing matches, the word is taken for a
[short name](#short-names).

Without a word, inside a clone covered by your rules, `mgit info` checks its location and `origin`.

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
    left alone. To update those, run `mgit pull` on their folder.
- `mgit clone -n -` shows where each repo would go.
- 8 repos are cloned at once, `--workers N` changes that: fewer if a host drops connections, say.

To run something in each repo, once they're cloned, `mgit find-or-clone` gives the absolute path of
each.

```sh
mgit clone - < links.txt
while read -r link; do
    folder=$(mgit find-or-clone "$link") && git -C "$folder" log -1 --oneline
done < links.txt
```

## `cd` there in one go

Add this function to your shell (`ccd`: clone and `cd`).

```zsh
ccd() {
    local folder
    folder=$(mgit find-or-clone "$@") && cd "$folder" && mgit fetch --short --if-old
}
```

Then `ccd <link>` takes you to the repo, and clones it first if it isn't there. It tells which of the
two it did, then shows the status on one line.

<pre class="mgit-term"><code><span class="p">$</span> ccd https://github.com/psf/requests/issues
<span class="dim">already there</span>  <span class="pushed">https://github.com/psf/requests.git</span>
<span class="default">main</span> <span class="pushed">↓3</span>
</code></pre>

- A word [searches your clones](#find-a-clone): `ccd requests` enters an existing one, and so does
    `ccd reque`. If several match, they're listed and you stay where you are.
- A word can also match a folder of checkouts: `ccd my-team` goes to `~/src/my-team`, and shows a line
    for each checkout in it. If there's only one, you go to that checkout.
- `--if-old` skips repos [fetched or cloned recently](status.md). You're already in the folder by
    then, so you can stop it with Ctrl-C. To never wait for the network, use `mgit status --short`
    instead.
- If the checkout you name is [misplaced](audit.md#verdicts), `ccd` warns you and clones its repo
    where your rules put it. The misplaced one stays as it is.
