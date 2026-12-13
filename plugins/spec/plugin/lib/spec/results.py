"""The result reader: what one run of a repo's runner
reported, read from its Cucumber JSON report, the one format godog, Cucumber.js and
pytest-bdd all write. The tool never runs a test; a report is an optional input.

    read_cucumber_json(text) -> [Result]
    status(test, results, root) -> 'passed' | 'failed' | 'not run' | 'other'
    statuses(tests, results, root) -> [status of each test]
"""

import json
import os
from typing import NamedTuple
from urllib.parse import unquote, urlsplit

FAILED = ("failed", "ambiguous")


class Result(NamedTuple):
    """One reported scenario or outline row: the feature's `uri`, the element's `line`,
    and `status`, one of `passed`, `failed` or `other`."""

    uri: str
    line: int
    status: str


class Unreadable(ValueError):
    """A report that is not an array of features; its text is one sentence."""


def _where(text):
    """(path, line) of a `path:line` location, else (None, None); `path:line:col`
    reads as (path, line); an empty path is no location."""
    if isinstance(text, str) and ":" in text:
        path, _, line = text.rpartition(":")
        head, _, first = path.rpartition(":")
        if first.isdigit() and line.isdigit():
            return (head, int(first)) if head else (None, None)
        if path and line.isdigit():
            return path, int(line)
    return None, None


def _objects(holder, key, where):
    """The list `holder[key]` of objects, empty when absent or null; Unreadable otherwise."""
    value = holder.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise Unreadable("The `%s` value of %s is not an array." % (key, where))
    for index, one in enumerate(value, 1):
        if not isinstance(one, dict):
            raise Unreadable("Entry %d of `%s` in %s is not an object." % (index, key, where))
    return value


def _hook(entry):
    """Whether the `steps` entry `entry` is a hook, as Cucumber.js writes one:
    `"hidden": true`, or the keyword `Before` or `After`."""
    keyword = entry.get("keyword")
    return entry.get("hidden") is True or (
        isinstance(keyword, str) and keyword.strip() in ("Before", "After"))


def _statuses(element, where):
    """The status of each step and each before or after hook of one element, a step's own
    hooks included, lower case, None where a result or status is absent, then the
    element's own status where it holds one, as behave writes it; (statuses, whether it
    has a step that is no hook entry)."""
    steps = _objects(element, "steps", where)
    entries = steps + _objects(element, "before", where) + _objects(element, "after", where)
    for index, one in enumerate(steps, 1):
        inner = "step %d of %s" % (index, where)
        entries += _objects(one, "before", inner) + _objects(one, "after", inner)
    found = []
    for one in entries:
        result = one.get("result")
        if result is None:
            found.append(None)
            continue
        if not isinstance(result, dict):
            raise Unreadable("A result in %s is not an object." % where)
        status = result.get("status")
        if status is not None and not isinstance(status, str):
            raise Unreadable("A status in %s is not a string." % where)
        found.append(status.lower() if status is not None else None)
    own = element.get("status")
    if isinstance(own, str):
        found.append(own.lower())
    return found, any(not _hook(one) for one in steps)


def _status(found, has_step):
    """`failed`, `passed` or `other` for one element's statuses."""
    if any(one in FAILED for one in found):
        return "failed"
    if has_step and all(one == "passed" for one in found):
        return "passed"
    return "other"


def read_cucumber_json(text):
    """The results of a Cucumber JSON report, in its order. A background element is no
    result; one with a failed or ambiguous step or hook fails the next element of its
    feature that is not a background. Any shape the reader does not expect is Unreadable."""
    try:
        features = json.loads(text)
    except (ValueError, RecursionError):
        raise Unreadable("The report is not JSON this reader can parse.")
    if not isinstance(features, list):
        raise Unreadable("The report's top is not an array of features.")
    found = []
    for at, feature in enumerate(features, 1):
        if not isinstance(feature, dict):
            raise Unreadable("Feature %d of the report is not an object." % at)
        uri = feature.get("uri")
        if uri is not None and not isinstance(uri, str):
            raise Unreadable("The uri of feature %d is not a string." % at)
        doomed = False
        for index, element in enumerate(_objects(feature, "elements", "feature %d" % at), 1):
            where = "element %d of feature %d" % (index, at)
            statuses, has_step = _statuses(element, where)
            if element.get("type") == "background":
                doomed = doomed or any(one in FAILED for one in statuses)
                continue
            path, line = _where(element.get("location"))
            line = line if element.get("line") is None else element.get("line")
            if not (uri or path) or not isinstance(line, int) or isinstance(line, bool):
                raise Unreadable("Element %d of feature %d names no uri and line, and no "
                                 "location of the form path:line." % (index, at))
            status = "failed" if doomed else _status(statuses, has_step)
            found.append(Result(uri or path, line, status))
            doomed = False
    return found


def _path(uri):
    """The path a report's `uri` names; a `file:` uri is read as its path."""
    if uri.startswith("file:"):
        return unquote(urlsplit(uri).path)
    return uri


def _against(root, path):
    """The file `path` names, read against `root`: its (device, inode) by
    `os.stat`, else, when no file is there, its real path."""
    path = os.path.join(root, path)
    try:
        info = os.stat(path)
    except (OSError, ValueError):
        try:
            return os.path.realpath(path)
        except ValueError:
            return None
    return info.st_dev, info.st_ino


def statuses(tests, results, root):
    """The status of each `gherkin.Test` of `tests`, in its order, as `status` gives it.
    Each uri and each test's path is resolved once per call; nothing is kept
    between calls."""
    files, mine = {}, {}
    for one in results:
        if one.uri not in files:
            files[one.uri] = _against(root, _path(one.uri))
        if files[one.uri] is not None:
            mine.setdefault(files[one.uri], []).append(one)
    paths = {}
    found = []
    for test in tests:
        if test.path not in paths:
            paths[test.path] = _against(root, test.path)
        path = paths[test.path]
        found.append(_one(test, mine.get(path, []) if path is not None else []))
    return found


def status(test, results, root):
    """`passed`, `failed`, `not run` or `other` for one `gherkin.Test`. A result counts when
    its uri, read against `root`, names the test's file (read against `root` too), the
    same file by `os.stat`; a `file:` uri is read as its path. A plain scenario takes the
    results at its line; a table those at its row lines, so a result at its
    outline's line passes no row, and a table with none reads `not run`; a failed result
    at the outline's line fails each row with no result of its own."""
    return statuses([test], results, root)[0]


def _one(test, mine):
    """The status of `test` from `mine`, the results that name its file."""
    if test.outline is None:
        found, rows = [one for one in mine if one.line == test.line], ()
    else:
        found, rows = [one for one in mine if one.line in test.rows], test.rows
    if any(one.status == "failed" for one in found):
        return "failed"
    covered = set(one.line for one in found)
    if any(row not in covered for row in rows) and any(
            one.line == test.outline and one.status == "failed" for one in mine):
        return "failed"
    if not found:
        return "not run"
    if all(one.status == "passed" for one in found) and all(row in covered for row in rows):
        return "passed"
    return "other"
