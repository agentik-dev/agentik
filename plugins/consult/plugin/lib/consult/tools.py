"""Resolve suite commands outside the complete set of folders under review."""

from __future__ import annotations

import os
import shutil
from typing import Iterable, Mapping, NamedTuple


def identity(path):
    """(st_dev, st_ino) of `path`, or None where it cannot be read."""
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return None
    return st.st_dev, st.st_ino


def inside(path, folders):
    """The first of `folders` that holds `path`'s real path, or None.

    Decided by file identity, never by the paths' strings: a spelling in another letter case on
    a case-insensitive volume, or through another mount path of the same volume, is inside. A
    folder that cannot be read is the same as none."""
    real = os.path.realpath(path)
    parents = set()
    here = os.path.dirname(real)
    while True:
        seen = identity(here)
        if seen:
            parents.add(seen)
        up = os.path.dirname(here)
        if up == here:
            break
        here = up
    for f in folders:
        if f and identity(f) in parents:
            return f
    return None


class Tool(NamedTuple):
    exe: str | None
    refusal: str | None
    held: bool = False


def which(name: str, env: Mapping[str, str]) -> str | None:
    # Resolve relative entries here, before switching to the tool's working directory.
    found = shutil.which(name, path=env.get("PATH", os.defpath))
    return os.path.abspath(found) if found else None


def resolve(name: str, env: Mapping[str, str], under: Iterable[str | None]) -> Tool:
    exe = which(name, env)
    if not exe:
        return Tool(None, "%s is not on PATH" % name)
    held = inside(exe, under)
    if held:
        return Tool(None, "the %s found on PATH, %s, is inside the repo under review %s, "
                    "so it is not run" % (name, exe, held), True)
    return Tool(exe, None)


def holder(path, folders):
    """The first of `folders` that is `path` or holds it, by its real path; None where none."""
    real = os.path.realpath(path)
    seen = identity(real)
    for f in folders:
        if f and seen and identity(f) == seen:
            return f
    return inside(real, folders)
