"""Recognize interrupted ledger writes during init and migration."""

import os

from . import common


def temp_prefix():
    """s4c r1 B1: the prefix `common.commit_texts` gives its temp files. n267: read from
    `common.TEMP_PREFIX`, which `commit_texts` uses too, never from a source."""
    return common.TEMP_PREFIX


def held_files(folder):
    """s4c R5, r1 B1: the paths that make `folder` more than an interrupted write's leftovers:
    `[folder]` itself when it is a file or a link, else each file and each link below it
    that is not a temp file of `commit_texts`. An interrupt removes nothing, so its temp
    files and empty folders count as absent; a file it already replaced counts. r1 B2: a
    folder that cannot be listed may hold a file, so the walk raises its `OSError`."""
    if not os.path.lexists(folder):
        return []
    if os.path.islink(folder) or not os.path.isdir(folder):
        return [folder]
    prefix, held = temp_prefix(), []

    def unlisted(exc):
        raise exc
    for top, dirs, names in os.walk(folder, onerror=unlisted):
        dirs.sort()
        held += [os.path.join(top, name) for name in sorted(names)
                 if not name.startswith(prefix)]
        held += [os.path.join(top, name) for name in dirs
                 if os.path.islink(os.path.join(top, name))]
    return held


def held_said(folder, held, show):
    """s4c r1 B1: ` and holds <at most five paths> and <k> more`, or nothing when `folder`
    is itself the file in the way; `show` gives a path as the refusal prints it."""
    if held == [folder]:
        return ""
    named = ", ".join(show(p) for p in held[:5])
    return " and holds %s%s" % (named, " and %d more" % (len(held) - 5) if len(held) > 5
                                else "")
