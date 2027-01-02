# More rules

Extend your [first rule](config.md) as needed. These examples are independent.

## Several files

mgit reads `mgit.ini`, and all other `.ini` files in the same folder. Your work rules can be in a
`work.ini` that only your work machine has, for example.

```ini
# ~/.config/mgit/work.ini
[clone]
git.example.com/{owner}/{name} = ~/work/{owner}/{name}
```

The order of files and lines doesn't matter. For the same pattern or host in a section,
`mgit.ini` wins. Other files must agree. `mgit config` shows all of them, including shared rules
waiting for a folder. Files whose names start with a dot are skipped.

### Share rules with a team

A tool can maintain one of these files, to give everyone the same [aliases](#hosts) and rules. To let
each person choose where repos go, start the folder with a name.

```ini
# ~/.config/mgit/team.ini
[clone]
git.example.com/{owner}/{name} = {work}/{owner}/{name}
```

Each person then says what that folder is in their `mgit.ini`. Until they do, mgit doesn't use these
rules.

```ini
[folders]
work = ~/projects
```

To change one of the rules, write it in `mgit.ini` with another folder.

## Hosts

Give a Git host aliases so web and code search links find the same repo. The host you clone from goes on
the right. Set [`[forges]`](config.md#links-to-a-page) on that host to recognize page links.

```ini
[aliases]
github.example.com = git.example.com
search.example.com/r/git.example.com = git.example.com

[forges]
git.example.com = github
```

`github.example.com/acme/api/pull/12` and
`search.example.com/r/git.example.com/acme/api/-/blob/main/x.py` are now both
`git.example.com/acme/api`. Public hosts come with their well-known aliases built in, like
sourcegraph.com links to github.com and gitlab.com repos.

### The URL in `origin`

By default mgit clones over HTTPS and lets Git choose where to push. To use SSH for pushes,
set a separate push URL. mgit sets it on new clones if Git doesn't already push there.

```ini
[push]
github.com = git@github.com:{path}.git
```

To clone over SSH as well, put that line under `[fetch]` instead: Git then pushes there too. Existing
checkouts keep their URLs unless you [fix them](audit.md#fix-origins).

## Folders not in the link

Say all of your company's repos have the same owner, and the start of their name tells which group
they're from. This rule puts `acme/web-kit` in `~/projects/web/kit`.

```ini
[clone]
git.example.com/acme/{group}-{name} = ~/projects/{group}/{name}
```

If splitting the name produces a folder named `.`, `..` or `.git`, mgit refuses the destination.

For `acme/web-ui-kit`, the group can be `web` or `web-ui`, and mgit stops there. A script of yours can
tell which it is. Save this one in `~/bin/repo-group`, and make it executable with
`chmod +x ~/bin/repo-group`.

```sh
#!/bin/sh
case "$1" in
    */web-ui-*) echo web-ui ;;
    */web-*) echo web ;;
    */tools) echo misc ;;
esac
```

Then name it in the config, for the `{group}` of all rules.

```ini
[clone]
git.example.com/acme/{group}-{name} = ~/projects/{group}/{name}
git.example.com/acme/{name} = ~/projects/{group}/{name}
git.example.com/{owner}/{name} = ~/projects/{owner}/{name}

[commands]
group = ~/bin/repo-group {url}
```

mgit gives it the link of the repo as `{url}`, and uses the first rule that fits the answer.

| Repo | The script says | Folder |
| --- | --- | --- |
| `acme/web-ui-kit` | `web-ui`, and the name starts with it | `~/projects/web-ui/kit` |
| `acme/tools` | `misc`, not in the name: second rule | `~/projects/misc/tools` |
| `acme/plato` | nothing: third rule | `~/projects/acme/plato` |

`mgit info` shows the group, or why there's none, and the rule used.

<pre class="mgit-term"><code><span class="p">$</span> mgit info https://git.example.com/acme/tools
<b>~/projects/misc/tools</b>  <span class="dim">not cloned</span>
<span class="pushed">https://git.example.com/acme/tools.git</span>
  <span class="dim">group</span>  misc  <span class="dim">from command: ~/bin/repo-group {url}</span>
  <span class="dim">rule</span>   git.example.com/acme/{name} -> ~/projects/{group}/{name}
  <span class="dim">repo</span>   git.example.com/acme/tools
</code></pre>

The command can be any program. Its exit code tells mgit what to make of it.

| Exit code | The command says | What mgit does |
| --- | --- | --- |
| 0 | The folder name, or nothing when there's none | Uses it, or tries the next rule |
| 2 | Don't ask again: it's offline, or its settings are wrong | Fails, and stops running it |
| Any other | It can't tell for this repo right now | Fails, and stops running it after 8 failures in a row |

- When it gives no name, it can say why on stderr: mgit shows the last line.
- Taking more than 10 seconds, or printing something else than one folder name, is a failure too.
- When it fails, mgit doesn't guess a folder. `mgit clone -` then clones nothing at all, `mgit upkeep`
    goes on with the other repos.
- Once mgit stops running it, all repos that need it fail, until the next time you run mgit.
- It runs even for previews, and once per repo in an [audit](audit.md). If it's slow, have it keep its
    answers.
- It can take other arguments. To have it look at the groups you already have, add `{folder}`:
    `group = ~/bin/repo-group {url} {folder}`. That's the part of the rule before `{group}`,
    `~/projects` here.
