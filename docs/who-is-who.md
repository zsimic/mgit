# Who is who

`Identities` in `src/mgit/people.py` groups [authors](./contributors.md) transitively.
One false link can merge entire groups. Git applies mailmap first, then mgit separates bots
and resolves each population independently.

## What links

- A usable address, a login in a forge's private address or a numeric account ID. IDs are
  scoped to a host and survive login changes. Login strings can link across hosts.
- Full names normalized for case, spaces and accents. A single word needs stronger evidence,
  such as a distinctive handle (`trag1c` or `AlCalzone`) or a login found in this history.
- A login used as a name or the local part of another email, subject to the guards below.

Prefer the most used full name even when a handle appears more often. Two people with the
same full name can merge. A name written without spaces counts as a single word.

## What doesn't link

- `Author` filters placeholder names and addresses. `Identities` ignores logins that are roles or part
  of someone's full name. `with_logins()` skips a login when the full names on either side conflict.
- `is_stray()` detects a rare name/address pairing where both usually appear with others.
  It uses relative counts. In ruff one-off mistakes merged four busy people, inflating the
  leading share from 29% to 44%.
- Shared addresses need several unrelated names. Two names can mean a name change or two
  alphabets. Handles require stronger evidence still. In setuptools `none@none` joined 14 people.

Avoid linking on email local part alone (`matt@`) or reordered names. One of eight reversed
pairs in 43 repos, `Yang Liu` and `Liu Yang`, likely represented two people.

## Bots

`Bots` checks names, addresses, handles, [agent signatures](./contributors.md#--agents) and
[configured patterns](../guide/contributors.md#bots). A bare `bot` suffix isn't enough, as Cabot is a
surname. A known name such as `robobun` can matter more than a general rule (16% of bun's commits).
Match agents by login or address, as Claude and Devin are people's names too. Match words like `Robot`
in names only, as people use `robot@` addresses.

Patterns from [several files](./config.md#several-files) accumulate. There is no override to force an
author into the human population: no person was taken for a bot in 43 repos. For bots, even one-word
names can link and the most frequent name wins.

## Changing the rules

Compare `mgit r c --json --emails` before and after on real histories. Inspect every merge
and split. Look for names **and handles** with no common words, missed login matches and bot
names. Then reproduce the case with invented data in `tests/test_people.py`.

The original trials covered 14 and then 43 repos (about 435,000 commits), including setuptools,
ruff, Home Assistant, bun, ant-design and glib. A `--no-checkout --filter=tree:0` clone kept
ruff to 21 MB for identity work. `--lines` needs the blobs.
