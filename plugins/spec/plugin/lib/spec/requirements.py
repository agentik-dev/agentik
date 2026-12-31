"""Requirements holder lookup and read-only replay of intake history."""

import datetime
import json
import os
import re

import reqlint

from . import environment, fs
from .journal import Refusal

DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
DATE_VARIABLE = "AGENTIK_SPEC_DATE"


def shown_path(path: str, here=None) -> str:
    """Display a descendant relative to the given or working folder, escaping controls."""
    if here is None:
        try:
            here = os.path.realpath(os.getcwd())
        except OSError:
            return reqlint.shown(path, None)
    return reqlint.shown(fs.relative(path, here) or path, None)


class NoCheckout(Refusal):
    """The start folder is outside every checkout."""


def holder_of(start):
    """The records holder for the folder `start`, or a Refusal naming the state."""
    import agentik_records
    try:
        answer = agentik_records.resolve(start, env=environment.current())
    except agentik_records.NoRepo as exc:
        raise NoCheckout("%s is in no git checkout, so it has no records holder"
                         % reqlint.shown(start, None), "no_holder") from exc
    state, holder = answer.get("state"), answer.get("holder")
    if state in ("unset", "broken"):
        raise Refusal("the records of the checkout at %s are %s%s, so there is no records "
                      "holder" % (reqlint.shown(answer.get("repo") or start, None), state,
                                  " (%s)" % answer["why"] if answer.get("why") else ""),
                      "no_holder")
    if not holder:
        raise Refusal("the records folder of the checkout at %s is in no git checkout, so "
                      "there is no records holder" % reqlint.shown(answer.get("repo") or start,
                                                                   None), "no_holder")
    return holder


def today(env):
    value = env.get(DATE_VARIABLE)
    if value is None:
        return datetime.date.today().isoformat()
    try:
        good = bool(DATE.match(value)) and datetime.date.fromisoformat(value).isoformat() == value
    except ValueError:
        good = False
    if not good:
        raise Refusal("%s is not a date of the form YYYY-MM-DD" % DATE_VARIABLE)
    return value


def read_log(path, key):
    """The log's lines as reqlint reads them; an absent log is an empty one. A log is zero
    bytes or lines each ended by one newline, so a last line with no newline is refused."""
    if not os.path.lexists(path):
        return []
    try:
        text = reqlint.read_text(path, "intake log")
        if text and not text.endswith("\n"):
            raise reqlint.Usage("line %d has no newline at its end" % (text.count("\n") + 1),
                                "bad_log")
        return reqlint.read_history(text, key)
    except reqlint.Usage as exc:
        if exc.code == "bad_log":
            raise Refusal("%s: %s" % (reqlint.shown(path, None), exc.message), exc.code)
        raise Refusal(exc.message, exc.code)


def question_names(id_, named):
    """Whether a question names the id, a group's id standing for each of its sentences."""
    return id_ in named or (reqlint.kind_of(id_) == "sentence"
                            and reqlint.group_of(id_) in named)


def _question_ids(questions):
    named = set()
    if isinstance(questions, dict):
        for ids in questions.values():
            if isinstance(ids, list):
                named.update(x for x in ids if isinstance(x, str))
    return named


def delta(parts, history):
    """(order, classes, held): the ids with a class in their order, each id's class, and the
    ids a question holds now. `parts` is reqlint's digests() of the file, `history` the log's
    lines; `reworded` and `group changed` compare with the last line alone."""
    last = history[-1] if history else None
    ever, gone = set(), set()
    for line in history:
        ever.update(line["ids"])
        gone.update(line["removed"])
    # an id reads `removed` at one revision alone: a removed group's sentences went with it
    gone.update([s for s in ever if reqlint.kind_of(s) == "sentence"
                 and reqlint.group_of(s) in gone])
    now = _question_ids(parts["questions"])
    then = _question_ids(last.get("questions")) if last else set()
    order, classes = [], {}

    def put(id_, kind):
        if id_ not in classes:
            order.append(id_)
            classes[id_] = kind

    for id_, digest in parts["ids"].items():
        group = reqlint.group_of(id_)
        if id_ not in ever:
            put(id_, "added")
        elif last is None or last["ids"].get(id_) != digest:
            put(id_, "reworded")
        elif reqlint.kind_of(id_) == "sentence" \
                and last["groups"].get(group) != parts["groups"].get(group):
            put(id_, "group changed")
        elif question_names(id_, now):
            put(id_, "held")
        elif question_names(id_, then):
            put(id_, "released")
        else:
            put(id_, "unchanged")
    for id_ in parts["removed"]:
        if id_ in gone:
            continue
        put(id_, "removed")
        if reqlint.kind_of(id_) == "group":
            sentences = [s for s in ever if reqlint.kind_of(s) == "sentence"
                         and reqlint.group_of(s) == id_ and s not in gone]
            for s in sorted(sentences, key=lambda s: int(s.split(".", 1)[1])):
                put(s, "removed")
    held = [id_ for id_ in order if id_ in parts["ids"] and question_names(id_, now)]
    return order, classes, held


def error_object(schema, exc):
    return json.dumps({"schema": schema, "ok": False, "tool": "spec",
                       "error": {"code": exc.code, "message": exc.message, "remedy": None}},
                      ensure_ascii=True) + "\n"
