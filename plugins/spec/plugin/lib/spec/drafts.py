"""Shared draft numbering, skeletons, parsing and warnings."""

import os
import re

from . import record as rec
from . import speclog, vocab
from .store_io import VIEW, Refusal, front_value, read_text, shown

PLACEHOLDER = ("Replace this line with one line a statement, `- %d.1 sentence` holding one "
               "RFC 2119 keyword, closed by `(rewords A.B)` or `(replaces A.B)` where it "
               "takes another's place, or `- retires A.B`, closed by `(unbuilt)` where A.B "
               "was never built.")
PLACEHOLDER_ANY = re.compile(r"^%s\Z" % re.escape(PLACEHOLDER).replace(r"%d", r"[1-9][0-9]*"))
LEADING = re.compile(r"^([0-9]+)")


def _leading(name):
    digits = LEADING.match(name).group(1)
    short = digits.lstrip("0") or "0"
    return int(short) if len(short) <= rec.MAX_DIGITS else None


def next_number(store):
    """1 past the highest number taken: the leading number of each file in `spec/` and
    `spec/proposed/` and each `spec` of the log; never below `SPEC.md`'s `first-number`,
    which `adopt` writes."""
    numbers = []
    for folder in (store.spec, store.drafts):
        for name in os.listdir(folder) if os.path.isdir(folder) else ():
            if LEADING.match(name):
                number = _leading(name)
                if number is None:
                    raise Refusal("propose: %s's leading number has more than %d digits; "
                                  "nothing written" % (shown(os.path.join(folder, name)),
                                                       rec.MAX_DIGITS), "bad_store")
                numbers.append(number)
    try:
        numbers += [event["spec"]
                    for _line, event in speclog.numbered(speclog.read(store.log))]
    except speclog.Unreadable as exc:
        raise Refusal("propose: %s; `agentik spec render --check` lints the store; nothing "
                      "written" % exc, "bad_store") from exc
    found = max(numbers, default=0) + 1
    first = speclog.first_number(read_text(store.view)) if os.path.lexists(store.view) else None
    if first is not None:
        if not rec.NUMBER.match(first):
            raise Refusal("propose: %s: first-number holds %r, and it holds a number from 1 of "
                          "at most %d digits; `agentik spec render --check` lints the store; "
                          "nothing written" % (VIEW, first[:40], rec.MAX_DIGITS), "bad_store")
        found = max(found, int(first))
    if found > speclog.MAX_NUMBER:
        raise Refusal("propose: every number of %d digits is taken; nothing written"
                      % rec.MAX_DIGITS, "bad_store")
    return found


def draft_of(store, number, verb):
    """The path of draft `number` in `spec/proposed/`, by its leading number; None where
    there is none; a Refusal where there are several."""
    found = []
    if os.path.isdir(store.drafts):
        for name in sorted(os.listdir(store.drafts)):
            path = os.path.join(store.drafts, name)
            if speclog.RECORD_FILE.match(name) and _leading(name) == number \
                    and os.path.isfile(path):
                found.append(path)
    if len(found) > 1:
        raise Refusal("%s: %d drafts hold spec record %d (%s); nothing written" % (
            verb, len(found), number, ", ".join(store.rel(f) for f in found)), "bad_store")
    return found[0] if found else None


def unfilled(text):
    """`text` without each line that is the skeleton's placeholder, for any number; None
    where it holds none."""
    lines = rec.split_lines(text)
    kept = [line for line in lines if not PLACEHOLDER_ANY.match(rec.bare(line))]
    return "".join(kept) if len(kept) < len(lines) else None


def skeleton(number, title, area, date, adr=None, lines=None):
    """A draft's text; its `## Statements` holds `lines`, or the placeholder line where
    `lines` is None."""
    keys = "spec: %d\ntitle: %s\nstatus: proposed\narea: %s\ndate: %s\n" % (
        number, title, area, date)
    if adr is not None:
        keys += "adr: %d\n" % adr
    body = PLACEHOLDER % number if lines is None else "\n".join(lines)
    return "---\n%s---\n# Spec record %d: %s\n\n## Statements\n%s\n" % (
        keys, number, title, body)


def statement_lines(number, statements, retires):
    """`- N.K S` for each of `statements`, K from 1 in order, then `- retires A.B` for each
    of `retires`."""
    lines = ["- %d.%d %s" % (number, k, sentence) for k, sentence in enumerate(statements, 1)]
    return lines + ["- retires %s" % removed for removed in retires]


def check_draft(state, text, rules):
    """(Record or None, refusals) of a draft's `text` read through the record's parser and
    the acceptance check against `state`, the vocabulary's refusing `rules` with it; the
    refusals are sentences, empty where the draft would be accepted."""
    try:
        parsed = rec.parse(text)
    except rec.Malformed as exc:
        number = front_value(text, "spec")
        return None, ["Draft spec record %s: %s." % (number, exc)]
    return parsed, speclog.check_accept(state, parsed, rules=rules)


def statement_warnings(verb, parsed, codes=()):
    """One `<verb>: warning:` line for each warning of each statement `parsed` adds: the
    precision check's, then each session code of the vocabulary's warning rules `codes`."""
    return ["%s: warning: statement %s: %s\n" % (verb, ident, warning)
            for ident, sentence in parsed.adds.items()
            for warning in rec.precise(sentence)[1] + vocab.session_codes(sentence, codes)]
