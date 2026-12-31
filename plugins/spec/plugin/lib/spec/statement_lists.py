"""Decode statement lists and explain references to removed statements."""

import json
import re

import reqlint

from .allocation_log import REPO_NAME
from .journal import Refusal

STATEMENTS_SCHEMA = "agentik.spec.statements/1"
BY = {"rewords": "reworded as", "replaces": "replaced by"}
KINDS = ("rewords", "replaces", "retires", "unbuilt")


def _by_form(by):
    """Whether a `removed` entry's `by` is of the schema's form: its `record`, its `kind` and
    the `statement` that took its place, a string or null, each key present."""
    return isinstance(by, dict) and type(by.get("record")) is int \
        and by.get("kind") in KINDS and "statement" in by \
        and (by["statement"] is None or isinstance(by["statement"], str))


def read_list(name: str, data: bytes):
    """One statements list's (repo, {id: statement}, {id: by} or None), from its bytes."""
    shown = "standard input" if name == "-" else reqlint.shown(name, None)
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise Refusal("%s is not JSON" % shown, "bad_statements")
    return index(shown, obj)


def index(shown: str, obj):
    """Apply the same schema to CLI output and in-memory store answers."""
    good = isinstance(obj, dict) and obj.get("schema") == STATEMENTS_SCHEMA \
        and obj.get("ok") is True and isinstance(obj.get("repo"), str) and re.match(r"^%s\Z" % REPO_NAME, obj["repo"]) \
        and isinstance(obj.get("statements"), list) \
        and all(isinstance(s, dict) and isinstance(s.get("id"), str) for s in obj["statements"]) \
        and isinstance(obj.get("removed", []), list) \
        and all(isinstance(s, dict) and isinstance(s.get("id"), str) and _by_form(s.get("by"))
                for s in obj.get("removed", []))
    if not good:
        raise Refusal("%s is no %s object of `agentik spec statements --json`"
                      % (shown, STATEMENTS_SCHEMA), "bad_statements")
    live = dict((s["id"], s) for s in obj["statements"])
    removed = None
    if "removed" in obj:
        removed = dict((s["id"], s["by"]) for s in obj["removed"])
    return obj["repo"], live, removed


def gone_why(value: str, removed) -> str:
    repo = value.split("/", 1)[0]
    by = (removed or {}).get(value.split("/", 1)[1])
    if by is None:
        return "%s, not in %s's list" % (value, repo)
    if by.get("statement"):
        return "%s, %s %s/%s" % (value, BY.get(by.get("kind"), "replaced by"), repo,
                                 by["statement"])
    if by.get("kind") == "unbuilt":
        return "%s, closed unbuilt by spec record %d" % (value, by["record"])
    return "%s, retired by spec record %d" % (value, by["record"])
