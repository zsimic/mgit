mgit
====

A small companion for humans who like tidy git checkouts.

.. image:: https://img.shields.io/pypi/v/mgit.svg
    :target: https://pypi.org/project/mgit/
    :alt: Version on pypi

.. image:: https://github.com/zsimic/mgit/workflows/Tests/badge.svg
    :target: https://github.com/zsimic/mgit/actions
    :alt: Tested with Github Actions

.. image:: https://img.shields.io/pypi/pyversions/mgit.svg
    :target: https://pypi.org/project/mgit/
    :alt: Python versions tested

``mgit`` shows where a checkout stands at a glance, or every checkout of a workspace folder, and
cleans up the branches you're done with. It is not a git replacement, just the answer to "what
did I leave here?" without typing five git commands.


At a glance
===========

In a checkout::

    $ mgit
    retry-logic  ~2 ?1
       M README.md
       M retry.py
      ?? notes.txt

Across a workspace: every checkout directly inside a folder, looked at in parallel::

    $ mgit ~/dev
        api               main
        cli  ~2 ?1        retry-logic
       docs             † fix-typo
     legacy        11w    main
    website            ↓3 main +1†

- ``~2 ?1``: 2 modified files, 1 untracked (``+`` added, ``-`` deleted, ``!`` conflicted)
- ``↑1 ↓3``: commits ahead of, behind the upstream; ``↑gone`` once it was deleted
- ``11w``: time since the last fetch, orange past 12 hours, red past 4 weeks
- ``†``: the branch's work landed on the default branch, ``mgit g`` will delete it
- ``+1†``: one more local branch, ready to go too

Branch colors say where each one stands, ``mgit legend`` explains it all. ``mgit b`` lists the
local branches::

    $ mgit b
    dark-mode            2 unmerged, 1 behind  8h   Dark mode: remember choice
    main                                       14h  Fix footer links
    new-banner †  ↑gone  squash-merged         4w   New homepage banner


Tidy up
=======

::

    $ mgit g ~/dev
        api        main         up to date
        cli  ~2 ?1 retry-logic  nothing to groom
       docs        main         checked out main; pulled; deleted origin/fix-typo, fix-typo
     legacy        main         up to date
    website        main         pulled; deleted old-banner

``groom`` fetches, then deletes every branch whose work already landed on the default branch,
locally and on ``origin``: merged, squash-merged or rebased. When you're on one, it first checks
out the default branch and pulls it. It stays careful:

- a branch with anything not on the default branch stays
- a remote branch someone pushed to since the fetch stays (``--force-with-lease``)
- pulls are fast-forward only, and only when nothing local is in the way: pending changes, local
  commits, a merge or rebase in progress
- git never prompts: a run that would ask for credentials fails right away


Commands
========

::

    mgit [-v] [--color auto|always|never] [COMMAND] [FOLDER]

- ``s`` status: the default, ``mgit`` alone is ``mgit s``
- ``f`` fetch, then status
- ``p`` pull, when nothing local can be affected, then status
- ``g`` groom: delete merged branches
- ``b`` branches, how each stands against the default branch
- ``m`` check out the default branch, ``main`` or ``master``
- ``l`` legend

``FOLDER`` is a checkout or a workspace, the checkout you're in by default. ``-v`` shows each git
command run.


Install
=======

With pickley_, pipx_ or uv_::

    pickley install mgit
    pipx install mgit
    uv tool install mgit

Coming next: ``mgit clone <url>``, placing the checkout where simple config rules say.

To work on mgit itself, see `contributing <https://github.com/zsimic/mgit/blob/main/docs/contributing.md>`_.


.. _pickley: https://pypi.org/project/pickley/

.. _pipx: https://pypi.org/project/pipx/

.. _uv: https://docs.astral.sh/uv/
