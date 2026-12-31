"""The Gherkin subset reader: the tests of a `.feature`
file, read from its titles, tags and line numbers alone.

A test is a plain scenario, or one `Examples` table of a scenario outline. A table carries
the tags of its feature, its rule, its outline and itself, and the lines of its data rows.
The subset: English keywords; `Feature` (or `Business Need`, `Ability`), `Rule`,
`Background`, `Scenario` (or `Example`), `Scenario Outline` (or `Scenario Template`),
`Examples` (or `Scenarios`); tag lines; comments. A title a section does not take is
description text there, as in the official parser's states. No step and no cell is read,
and a doc string is skipped only after a step. Standard library only, at the 3.9 floor.

    tests(path, text) -> [Test]
    read_folder(folder, onlink=None, top=None) -> ([Test], [problem line])
"""

import os
import re
import stat
from typing import NamedTuple, Optional, Tuple

FEATURE = ("Feature", "Business Need", "Ability")
RULE = ("Rule",)
BACKGROUND = ("Background",)
SCENARIO = ("Scenario Outline", "Scenario Template", "Scenario", "Example")
EXAMPLES = ("Examples", "Scenarios")
STEP = ("Given ", "When ", "Then ", "And ", "But ", "* ")
FENCES = ('"""', "```")
LANGUAGE = re.compile(r"^#\s*language\s*:\s*([a-zA-Z\-_]+)\s*$")
COMMENT = re.compile(r"\s#")
SPACE = re.compile(r"\s")
# The titles each section takes; any other `Word:` line there is description text.
TAKES = {
    "top": FEATURE,
    "feature": BACKGROUND + RULE + SCENARIO,
    "rule": BACKGROUND + RULE + SCENARIO,
    "background": RULE + SCENARIO,
    "scenario": EXAMPLES + RULE + SCENARIO,
    "examples": EXAMPLES + RULE + SCENARIO,
}
NO_TITLE = "The tags here precede no Feature, Rule, Scenario or Examples line."
# The sentences for two texts the official parser refuses.
STEP_AFTER = ("This line follows an Examples table's rows and is not a row; Gherkin "
              "refuses it.")
BACKGROUND_AFTER = ("This Background follows a scenario or another Background; Gherkin "
                    "allows one, before the first scenario of its feature or rule.")


class Test(NamedTuple):
    """One test: `line` is the Scenario keyword's, or the Examples keyword's for a table;
    `outline` the outline keyword's line for a table, else None; `end` the last line of the
    scenario or outline that holds it; `tags` sorted, each with its `@`; `rows` the lines
    of a table's data rows, empty for a plain scenario."""

    path: str
    line: int
    outline: Optional[int]
    end: int
    name: str
    tags: Tuple[str, ...]
    rows: Tuple[int, ...]


class NotSubset(ValueError):
    """Text the subset cannot place; `.path`, `.line` (1-based), and one sentence."""

    def __init__(self, path, line, sentence):
        ValueError.__init__(self, sentence)
        self.path = path
        self.line = line

    def problem(self):
        """The refusal as one `path:line: sentence` line."""
        return "%s:%d: %s" % (self.path, self.line, self)


class NotEnglish(NotSubset):
    """A `# language:` header names a dialect other than `en`; `.language` holds it."""

    def __init__(self, path, line, language):
        NotSubset.__init__(self, path, line, "The `# language: %s` header names a dialect "
                           "other than en, the only one this reader knows." % language)
        self.language = language


def _title(line, where):
    """(keyword, name) when `line` is a title that section `where` takes, else (None, None)."""
    for word in TAKES[where]:
        if line.startswith(word + ":"):
            return word, line[len(word) + 1:].strip()
    return None, None


def _tags(path, line, n):
    """The tags of a tag line, split as the official parser does: a comment starts at a
    `#` after whitespace, so a `#` inside a tag stays in it."""
    found = []
    for item in COMMENT.split(line, 1)[0].strip().split("@")[1:]:
        tag = "@" + item.strip()
        if SPACE.search(tag):
            raise NotSubset(path, n, "The tag `%s` holds whitespace." % tag)
        found.append(tag)
    return found


def tests(path, text):
    """The tests of one `.feature` text, in file order; see the module docstring. An
    outline with no table is one test at its own line; a table with no data row is none."""
    if text.startswith("﻿"):
        text = text[1:]
    held, made = None, []
    feature, rule, pending, pending_at = [], [], [], 0
    where, steps, fence, fence_at, header = "top", False, None, 0, True
    table, columns = None, False
    for n, raw in enumerate(text.split("\n"), 1):
        line = raw.strip()
        if fence:
            if line and where == "scenario":
                held["end"] = n
            if line.startswith(fence):
                fence = None
            continue
        if not line:
            continue
        if line.startswith("#"):
            match = LANGUAGE.match(line)
            if match and header and where == "top" and not pending:
                header = False
                if match.group(1) != "en":
                    raise NotEnglish(path, n, match.group(1))
            continue
        if line.startswith("@"):
            pending_at, table = pending_at or n, None
            pending += _tags(path, line, n)
            continue
        word, name = _title(line, where)
        if pending and word in (None, "Background"):
            raise NotSubset(path, pending_at, NO_TITLE)
        if word is None:
            if where == "top":
                raise NotSubset(path, n, "Text before the Feature line is outside the subset.")
            if where in ("background", "scenario", "examples") and \
                    line.startswith("Background:"):
                raise NotSubset(path, n, BACKGROUND_AFTER)
            if where == "examples" and columns and not line.startswith("|"):
                raise NotSubset(path, n, STEP_AFTER)
            if where in ("scenario", "examples"):
                held["end"] = n
            if table is not None and line.startswith("|"):
                if columns:
                    table["rows"].append(n)
                columns = True
            elif where in ("scenario", "background"):
                if line.startswith(STEP):
                    steps = True
                elif steps and line.startswith(FENCES):
                    fence, fence_at = line[:3], n
            continue
        table, columns = None, False
        if word in FEATURE:
            where, feature = "feature", pending
        elif word in RULE:
            where, rule, held = "rule", pending, None
        elif word in BACKGROUND:
            where, held = "background", None
        elif word in EXAMPLES:
            where, held["end"] = "examples", n
            table = {"line": n, "name": name, "tags": pending, "rows": []}
            held["tables"].append(table)
        else:
            where = "scenario"
            held = {"line": n, "name": name, "tags": feature + rule + pending, "end": n,
                    "tables": []}
            made.append(held)
        steps, pending, pending_at = False, [], 0
    if fence:
        raise NotSubset(path, fence_at, "The doc string opened here is never closed.")
    if pending:
        raise NotSubset(path, pending_at, NO_TITLE)
    found = []
    for one in made:
        if not one["tables"]:
            found.append(Test(path, one["line"], None, one["end"], one["name"],
                              tuple(sorted(set(one["tags"]))), ()))
        for table in one["tables"]:
            if table["rows"]:
                name = one["name"] + (" / " + table["name"] if table["name"] else "")
                found.append(Test(path, table["line"], one["line"], one["end"], name,
                                  tuple(sorted(set(one["tags"] + table["tags"]))),
                                  tuple(table["rows"])))
    return found


def _inside(top, path):
    """Whether the resolved `path` lies inside the resolved folder `top`."""
    real = os.path.realpath(path)
    return real == top or real.startswith(top.rstrip(os.sep) + os.sep)


def feature_paths(folder, onerror=None, onlink=None, top=None):
    """The sorted paths of the `*.feature` files below `folder` that `read_folder` reads
    or tries to read. A linked folder is not entered, and a linked file that resolves
    outside `folder` is left out. Each regular file is named once, under its own
    path, so a file link whose target is named is left out, and of several hard links the
    first by path is named; a FIFO, socket or device is left out unopened; a path that
    cannot be examined is kept, so that its read names the error. `onerror` gets each
    `OSError` of a subfolder that cannot be listed. With `onlink`, each entry below `folder`
    is examined by `os.lstat`, and each symbolic link that is a folder or a `*.feature`
    entry is passed to `onlink` by its path and left out, never followed; `folder` itself
    may be reached through a link, save that with `top`, the store's top, each folder from
    below `top` down to `folder` is examined too (`linked_above`), and a link there is passed
    to `onlink` and nothing is named."""
    if onlink is not None:
        return _unlinked_paths(folder, onerror, onlink, top)
    top = os.path.realpath(folder)
    paths, files = [], {}
    for here, _, names in os.walk(folder, onerror=onerror):
        for name in names:
            path = os.path.join(here, name)
            if not name.endswith(".feature") or not _inside(top, path):
                continue
            try:
                info, linked = os.stat(path), os.path.islink(path)
            except OSError:
                paths.append(path)
                continue
            if stat.S_ISREG(info.st_mode):
                files.setdefault((info.st_dev, info.st_ino), []).append((linked, path))
    paths += [min(group)[1] for group in files.values()]
    return sorted(paths)


def linked_above(folder, top):
    """The first symbolic link, by `os.lstat`, on the path from below `top` down to `folder`
    itself, or None. `top` is the store's top, which may be reached through a link: its
    place on `folder`'s path is `top` itself where the path holds it, else the shallowest
    folder of that path that is `top`'s folder by `os.stat` identity (`st_dev`, `st_ino`),
    so that another spelling of it (a letter case, a firmlink) or a link to it is found and
    a link above it is never examined. None where `folder` is not below `top` that way (a
    folder outside the store keeps the walk's own answer)."""
    folder, top = os.path.abspath(folder), os.path.abspath(top)
    root = _identity(top)
    chain = [folder]
    while os.path.dirname(chain[-1]) != chain[-1]:
        chain.append(os.path.dirname(chain[-1]))
    order = [chain.index(top)] if top in chain else range(len(chain) - 1, -1, -1)
    for index in order:
        if chain[index] == top or (root is not None and _identity(chain[index]) == root):
            for path in reversed(chain[:index]):
                try:
                    if stat.S_ISLNK(os.lstat(path).st_mode):
                        return path
                except OSError:
                    return None
            return None
    return None


def _identity(path):
    """(`st_dev`, `st_ino`) of `path` by `os.stat`, or None where it cannot be examined."""
    try:
        info = os.stat(path)
    except OSError:
        return None
    return info.st_dev, info.st_ino


def _unlinked_paths(folder, onerror, onlink, top=None):
    """`feature_paths` with `onlink`: the walk by `os.lstat`, each link passed to `onlink`,
    after `linked_above` where `top` is given."""
    above = linked_above(folder, top) if top is not None else None
    if above is not None:
        onlink(above)
        return []
    paths, files, links = [], {}, []
    for here, dirs, names in os.walk(folder, onerror=onerror):
        links += [os.path.join(here, name) for name in dirs
                  if os.path.islink(os.path.join(here, name))]
        for name in names:
            path = os.path.join(here, name)
            if not name.endswith(".feature"):
                continue
            try:
                info = os.lstat(path)
            except OSError:
                paths.append(path)
                continue
            if stat.S_ISLNK(info.st_mode):
                links.append(path)
            elif stat.S_ISREG(info.st_mode):
                files.setdefault((info.st_dev, info.st_ino), []).append(path)
    for path in sorted(links):
        onlink(path)
    paths += [min(group) for group in files.values()]
    return sorted(paths)


def read_folder(folder, onlink=None, top=None, onfile=None):
    """(tests, problems) of every `*.feature` file below `folder`, sorted by path. A file
    that cannot be read or is refused is one `path:line: sentence` problem, and the other
    files are still read; a subfolder that cannot be listed, and a `folder` that is absent
    or no folder, is one problem too. A linked folder is not entered, and a linked file that
    resolves outside `folder` is not read; each regular file is read once, under its
    own path, and what is no regular file is not opened. Each file is split on `\\n` alone, as the official
    parser splits it, so `common.read_text`'s newline translation is not used here. With
    `onlink`, each symbolic link below `folder` is passed to it as `feature_paths` passes it,
    and is not read; with `top` too, a link from below `top` down to `folder` itself is passed
    to it, even a dangling one, and nothing is read. When supplied, onfile receives
    (folder, path, raw bytes) once per file before decoding."""
    if onlink is not None and top is not None:
        above = linked_above(folder, top)
        if above is not None:
            onlink(above)
            return [], []
    if not os.path.isdir(folder):
        why = "is not a folder" if os.path.lexists(folder) else "does not exist"
        return [], ["%s:1: The folder %s." % (folder, why)]
    problems = []

    def unlisted(exc):
        why = exc.strerror or exc
        problems.append("%s:1: The folder cannot be read: %s." % (exc.filename, why))

    found = []
    for path in feature_paths(folder, unlisted, onlink, top):
        try:
            with open(path, "rb") as handle:
                raw = handle.read()
        except OSError as exc:
            problems.append("%s:1: The file cannot be read: %s." % (path, exc.strerror or exc))
            continue
        if onfile is not None:
            onfile(folder, path, raw)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            line = raw[:exc.start].count(b"\n") + 1
            problems.append("%s:%d: The file is not UTF-8 text." % (path, line))
            continue
        try:
            found += tests(path, text)
        except NotSubset as exc:
            problems.append(exc.problem())
    return found, problems
