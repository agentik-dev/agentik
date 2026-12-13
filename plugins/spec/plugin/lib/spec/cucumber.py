"""The Cucumber JSON report: what each test of one run
gave, read from the file that `godog` (`--godog.format=cucumber`), Cucumber.js
(`--format json`) and `pytest-bdd` (`--cucumberjson`) write.

From a report the module reads only each feature's `uri`, each element's `line` and
`type`, and the `result.status` of its steps and of its `before` and `after` hooks. It
starts no process and writes no file.

    read(path) -> [Result]
    outcomes(tests, reports, read) -> ({(path, line): "passed" | "failed"}, [note])
"""

import json
import os
import stat
from typing import NamedTuple
from urllib.parse import unquote, urlsplit

from .store import Refusal, display

# The largest report read, in bytes; a report may embed screenshots.
MAX_BYTES = 32 * 1024 * 1024
# An integer literal longer than this is kept as text, so no key holds a number that
# int() refuses and an over-long `line` reads as no integer.
DIGITS = 30
# The UTF-8 byte order mark.
BOM = b"\xef\xbb\xbf"


class Result(NamedTuple):
    """One test of a report: the feature's `uri`, the element's `line`, and whether
    each of its steps and hooks passed."""

    uri: str
    line: int
    passed: bool


class _Long(str):
    """An integer literal of more than DIGITS digits, kept as its text."""


def _integer(text):
    return int(text) if len(text) <= DIGITS else _Long(text)


def _passed(entry):
    """Whether the step or hook `entry` holds `result.status` equal to `passed`."""
    result = entry.get("result") if isinstance(entry, dict) else None
    return isinstance(result, dict) and result.get("status") == "passed"


def _load(path):
    """The JSON value of the report at `path`, or a Refusal naming what is wrong. A path
    that is no regular file, such as a FIFO, a device or a folder, is refused before any
    read, since a FIFO's read waits for a writer."""
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            raise Refusal("trace: %s: not a regular file" % path)
        with open(path, "rb") as handle:
            raw = handle.read(MAX_BYTES + 1)
    except OSError as exc:
        raise Refusal("trace: %s: unreadable: %s" % (path, exc.strerror or exc))
    if len(raw) > MAX_BYTES:
        raise Refusal("trace: %s: larger than %d bytes, the most a report may hold"
                      % (path, MAX_BYTES))
    # A UTF-8 byte order mark at the start is skipped, as some writers on Windows add one.
    skip = len(BOM) if raw.startswith(BOM) else 0
    try:
        text = raw[skip:].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Refusal("trace: %s: not UTF-8: byte %d" % (path, skip + exc.start + 1))
    try:
        return json.loads(text, parse_int=_integer)
    except RecursionError:
        raise Refusal("trace: %s: nested too deep to read" % path)
    except ValueError as exc:
        raise Refusal("trace: %s: not JSON: %s" % (path, exc))


def _list(element, key, where, path):
    """The list `element[key]`, empty when absent, or a Refusal when it is no list."""
    value = element.get(key, [])
    if not isinstance(value, list):
        raise Refusal("trace: %s: %s holds %s that is no list" % (path, where, key))
    return value


def read(path):
    """The `Result` of each test element of the report at `path`, in its order. A
    `background` element is no test: its steps and hooks count with the next element of
    its feature. A feature without `elements` holds no test, and an element without
    `steps` is a test with no step, which failed. A Refusal names the file and what it
    cannot use."""
    value = _load(path)
    if not isinstance(value, list):
        raise Refusal("trace: %s: the top level is no array of features" % path)
    results = []
    for index, feature in enumerate(value, 1):
        where = "feature %d" % index
        if not isinstance(feature, dict):
            raise Refusal("trace: %s: %s is no object" % (path, where))
        # Godog omits `elements` from a feature with no scenario run.
        uri, elements = feature.get("uri"), feature.get("elements", [])
        if type(uri) is not str:  # a _Long is a number kept as text
            raise Refusal("trace: %s: %s holds no string uri" % (path, where))
        if not isinstance(elements, list):
            raise Refusal("trace: %s: %s holds no list elements" % (path, where))
        carried = []
        for number, element in enumerate(elements, 1):
            here = "%s, element %d" % (where, number)
            if not isinstance(element, dict):
                raise Refusal("trace: %s: %s is no object" % (path, here))
            line = element.get("line")
            if type(line) is not int or line < 1:
                raise Refusal("trace: %s: %s holds a line that is no integer from 1"
                              % (path, here))
            steps = _list(element, "steps", here, path)
            hooks = _list(element, "before", here, path) + _list(element, "after", here,
                                                                 path)
            if element.get("type") == "background":
                carried.append((steps, hooks))
                continue
            steps = [step for own, _ in carried for step in own] + steps
            hooks = [hook for _, own in carried for hook in own] + hooks
            carried = []
            results.append(Result(uri, line, bool(steps)
                                  and all(_passed(entry) for entry in steps + hooks)))
    return results


# Characters a uri is written with as `\uXXXX`, so that one note is one stderr line:
# the C0 controls, U+007F, U+0085, the line and paragraph separators, and the surrogates.
_ESCAPED = frozenset(list(range(0x20)) + [0x7F, 0x85, 0x2028, 0x2029]
                     + list(range(0xD800, 0xE000)))


def _shown(uri):
    """`uri` as a note or a refusal writes it, each character of `_ESCAPED` escaped."""
    return "".join("\\u%04x" % ord(char) if ord(char) in _ESCAPED else char
                   for char in uri)


def _parts(uri):
    """The components of the relative `uri`, `\\` read as `/`, less empty ones and `.`."""
    return [part for part in uri.replace("\\", "/").split("/") if part not in ("", ".")]


def _real(path):
    """The real path of `path`, or None when no path of the file system can hold it, as
    with a NUL or a lone surrogate."""
    try:
        return os.path.realpath(path)
    except ValueError:
        return None


def _file(path):
    """The file at `path`: its (device, inode) by `os.stat`, else, when no file is
    there, its real path, or None when no path can hold it."""
    try:
        info = os.stat(path)
    except (OSError, ValueError):
        return _real(path)
    return info.st_dev, info.st_ino


def _named(uri, report, paths, tails):
    """The files read, keys of `paths` {file: path} as `_file` gives them, that the
    `uri` of the result file `report` names: at most one, or a Refusal naming them all,
    each path escaped as the uri is.
    A `file:` uri is read as its path. A relative uri names a file whose real path
    or path as read, in `tails` {file: (parts, parts)}, ends in its components; with none
    or several, it names the file it reaches from the folder of `report` or the nearest
    folder above, the same file by `os.stat`."""
    if uri.startswith("file:"):
        uri = unquote(urlsplit(uri).path)
    uri_path = uri.replace("\\", "/")
    if os.path.isabs(uri_path):
        found = _file(uri_path)
        return [found] if found is not None and found in paths else []
    parts = _parts(uri_path)
    found = [one for one, ends in tails.items()
             if parts and any(end[-len(parts):] == parts for end in ends)]
    if len(found) == 1:
        return found
    folder = os.path.dirname(os.path.realpath(report))
    while parts:
        one = _file(os.path.join(folder, *parts))
        if one is not None and one in (found or paths):
            return [one]
        if os.path.dirname(folder) == folder:
            break
        folder = os.path.dirname(folder)
    if not found:
        return found
    raise Refusal("trace: %s: the uri %s names %d feature files read, and no folder above "
                  "the file holds one of them at that path: %s"
                  % (_shown(report), _shown(uri), len(found),
                     ", ".join(sorted(_shown(display(paths[one])) for one in found))))


def outcomes(tests, reports, read=()):
    """({(path, line): "passed" | "failed"}, [note]) of the `gherkin.Test`s `tests`
    from `reports` [(file, [Result])], read as one set. A `uri` may name any file of
    `read`, the paths of `gherkin.feature_paths`, or of `tests`. A test absent from the
    mapping has no result. A plain scenario's line names it, a row's line its table, an
    outline's line each table of the outline; each `uri` that names no file read and each
    line that names no test is one note."""
    paths, tails, places, seen = {}, {}, {}, {}
    for path in list(read) + [test.path for test in tests]:
        # One file read under several paths is one key; each path is a tail.
        one = _file(path)
        paths.setdefault(one, path)
        ends = tails.setdefault(one, [])
        for end in (_real(path), os.path.abspath(path)):
            if end is not None and end.split(os.sep) not in ends:
                ends.append(end.split(os.sep))
    for test in tests:
        key = (test.path, test.line)
        seen[key] = {"failed": False, "any": False, "rows": set(), "outline": False}
        found = places.setdefault(_file(test.path), {})
        if test.outline is None:
            found.setdefault(test.line, []).append((key, None))
            continue
        for row in test.rows:
            found.setdefault(row, []).append((key, row))
        found.setdefault(test.outline, []).append((key, "outline"))
    notes = []
    for report, results in reports:
        files, told = {}, set()
        for result in results:
            if result.uri not in files:
                files[result.uri] = _named(result.uri, report, paths, tails)
            if not files[result.uri]:
                note = "%s: %s names no feature file read" % (_shown(report),
                                                              _shown(result.uri))
            else:
                named = places.get(files[result.uri][0], {}).get(result.line, [])
                for key, part in named:
                    held = seen[key]
                    held["any"] = True
                    held["failed"] |= not result.passed
                    if part == "outline":
                        held["outline"] = True
                    elif part is not None:
                        held["rows"].add(part)
                if named:
                    continue
                note = "%s: %s:%d names no test" % (_shown(report), _shown(result.uri),
                                                       result.line)
            if note not in told:
                told.add(note)
                notes.append(note)
    states = {}
    for test in tests:
        held = seen[(test.path, test.line)]
        if held["failed"]:
            states[(test.path, test.line)] = "failed"
        elif held["any"] and (test.outline is None or held["outline"]
                              or held["rows"] == set(test.rows)):
            states[(test.path, test.line)] = "passed"
    return states, notes
