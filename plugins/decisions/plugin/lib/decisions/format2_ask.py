"""d54: `ask` on a format-2 ledger (design d44 section 7).

    ask [N...] [--format claude|agy]

The open questions are asked as format 1's `ask` asks them (selector.py): the same skips
and warnings, the same render, and the same write-back of rendered text and base lines
under `.new.lock`. Only the question file is written: `DECISIONS.md` is generated, so no
byte of it changes and no Proposed line is looked for.

Then the acceptance part: the drafts in `decisions/proposed/` whose number is no open
question's, checked in number order by `format2.Batch`, each against the state the ones
before it leave. A draft the check refuses gets one stderr line naming it and why; a
draft whose question
is open gets none. With one draft or more ready, the payload's last question asks them, its
text the batch as `accept --preview` prints it. Each N goes to its part, an open
question's or a draft's; an N that is neither exits 2. With no N, both parts are whole.

d57 R2: between the two, one `Preference` question for each preference in force of the
repo's own file with two departures or more since its last log line, as `prefs --departs`
counts them, in identifier order, at most `PREFERENCES` of them; each one past that gets one
stderr line and enters the next batch. `ask P<n>` asks P<n> alone, and exits 2 when it has
fewer than two. A preference whose last log line holds no date gets one stderr line and is
not asked; a log that cannot be read gets one stderr line and no preference is asked. With
no log, the output is as before.
"""

import json
import os

from . import ask, format2, format2_prefs, preferences, questions, selector
from .common import Refusal, read_text, records_of
from .ledger import display

__all__ = ["cmd_ask", "ready", "accept_question", "preference_question"]

HEADER = "Accept"
CLOSE = "Record these as worded?"
OPTIONS = (("Accept all", "Records each ADR above as worded."),
           ("Accept all but", "Name the ADRs to leave out. Each stays a draft, and the rest "
                              "are recorded."),
           ("Discuss first", "Records nothing. The drafts stay as they are."))
# d57 R2: the preference question; %s is the preference's identifier
PREFERENCES = 4
PREFERENCE = "Preference"
DEPARTED = 2
ASKED = "%d ADRs depart from %s since %s. Does %s hold as worded?"
PREFERENCE_OPTIONS = (
    ("Add the exceptions", "%s gains these cases as where it yields. The session drafts the "
                           "rewording as a question for the next batch."),
    ("Keep %s", "%s stands as worded."),
    ("Reverse %s", "The other side now holds. The session drafts the reversal as a question "
                   "for the next batch."))


def draft_numbers(folder):
    """The numbers of the files in `proposed/` named as ADRs, sorted, each once."""
    place = os.path.join(folder, format2.DRAFTS)
    names = sorted(os.listdir(place)) if os.path.isdir(place) else ()
    return sorted({int(format2.LEADING.match(name).group(1)) for name in names
                   if format2.adrlog.ADR_FILE.match(name)
                   and os.path.isfile(os.path.join(place, name))})


def ready(path, numbers, err):
    """The `format2.Batch` of drafts `numbers` that are ready, or None when none is: each
    checked in number order against the state the ones before it leave. Every draft left
    out gets one line on `err`."""
    problems = format2.problems_of(path, format2.folder_of(path))
    if problems:
        if numbers:
            err.write("ask: no draft is asked, since the folder fails the lint: %s; "
                      "`agentik decisions render --check` lists every problem\n" % problems[0])
        return None
    date = ask.today()
    taken, batch = [], None
    # d67a r1 N4: a conversion draft, of an ADR whose status is imported, is asked by
    # `convert N --preview` in d67c, so it is passed over with no line
    imported = {parsed.number for _name, _text, parsed
                in format2.adrlog._files(format2.folder_of(path))
                if isinstance(parsed, format2.adr.Adr) and parsed.status == "imported"}
    for number in numbers:
        if number in imported:
            continue
        try:
            trial = format2.Batch(path, taken + [number], "ask", date)
        except Refusal as exc:
            err.write("ask: draft ADR %d is not asked: %s\n" % (number, exc))
            continue
        if trial.refusals:
            err.write("ask: draft ADR %d is not asked: %s\n" % (number, " ".join(
                trial.refusals)))
            continue
        taken.append(number)
        batch = trial
    return batch


def accept_question(text, fmt="claude"):
    """The acceptance question over the batch `text`, in the form `selector.question_of`
    gives a block, or `selector.question_of_agy`'s with `fmt` agy."""
    return _choice(OPTIONS, fmt, HEADER, text + CLOSE)


def _choice(options, fmt, header, body):
    """One question over `body` with `options`, [(label, description)], the first
    recommended, in `selector.question_of`'s form or, with `fmt` agy, its agy form."""
    if fmt == "agy":
        items = ["%s%s: %s" % ("(Recommended) " if i == 0 else "", label, description)
                 for i, (label, description) in enumerate(options)]
        return {"question": "[%s] %s" % (header, body), "options": items,
                "is_multi_select": False}
    items = [{"label": label + (questions.RECOMMENDED if i == 0 else ""),
              "description": description} for i, (label, description) in enumerate(options)]
    return {"header": header, "question": body, "options": items, "multiSelect": False}


def preference_question(found, fmt="claude"):
    """d57 R2: the question on `found`, a `format2_prefs.Departures`: its paragraph as
    `prefs P<n>` prints it, each departure as `prefs --departs` prints it, then the count."""
    ident = found.preference.id
    body = (format2_prefs.entry(ident, found.preference)
            + "".join(format2_prefs.departure(n, adr) + "\n" for n, adr in found.adrs)
            + ASKED % (len(found.adrs), ident, found.since, ident))
    options = [(label.replace("%s", ident), description.replace("%s", ident))
               for label, description in PREFERENCE_OPTIONS]
    return _choice(options, fmt, PREFERENCE, body)


def _preferences(path, home, named, err):
    """d57 R2: the `Departures` to ask, in identifier order and at most PREFERENCES, of the
    repo's own log in the folder `home`; `named`, the P<n> given, or None for all. A named
    P<n> not in force, with no date or with fewer than two departures is a Refusal."""
    log = format2_prefs.paths(home)[1]
    if not os.path.exists(log):
        if named:
            raise Refusal("ask: %s: no preference is in force beside this ledger"
                          % ", ".join(named))
        return []
    try:
        state = preferences.fold(preferences.read(log))
        found = format2_prefs.departures(path, state, "ask")
    except (preferences.Unreadable, Refusal) as exc:
        if named:
            raise Refusal("ask: %s" % format2_prefs._bare(str(exc), "ask"))
        err.write("ask: no preference is asked: %s\n" % format2_prefs._bare(str(exc), "ask"))
        return []
    if named:
        missing = [ident for ident in named if ident not in found]
        if missing:
            raise Refusal("ask: %s %s not in force beside this ledger"
                          % (", ".join(missing), "is" if len(missing) == 1 else "are"))
    taken = []
    for ident in sorted(named or found, key=lambda i: int(i[1:])):
        one = found[ident]
        if one.since is None:
            said = ("%s is not asked: the last line of %s holds no date YYYY-MM-DD, so its "
                    "departures have no day to count from" % (ident, display(log)))
            if named:
                raise Refusal("ask: " + said)
            err.write("ask: preference %s\n" % said)
            continue
        if len(one.adrs) < DEPARTED:
            if named:
                raise Refusal("ask: %s has %d departure%s since %s, fewer than %d, so it is "
                              "not asked" % (ident, len(one.adrs),
                                             "" if len(one.adrs) == 1 else "s", one.since,
                                             DEPARTED))
            continue
        if len(taken) == PREFERENCES:
            err.write("ask: preference %s is not asked: at most %d preference questions are "
                      "asked in a batch; it enters the next batch\n" % (ident, PREFERENCES))
            continue
        taken.append(one)
    return taken


def cmd_ask(args, path, out, err):
    """R1, R2: the open questions, then the acceptance part, as one JSON list of calls."""
    path_q = os.path.join(records_of(os.path.dirname(path), "ask", write=True),
                          ask.QUESTIONS)
    text = read_text(path_q) if os.path.exists(path_q) else ""
    open_numbers = {b.number for b in questions.parse(text).blocks}
    drafts = [n for n in draft_numbers(format2.folder_of(path)) if n not in open_numbers]
    idents = sorted({n for n in args.numbers if isinstance(n, str)}, key=lambda i: int(i[1:]))
    named = {n for n in args.numbers if not isinstance(n, str)}
    unknown = sorted(named - open_numbers - set(drafts))
    if unknown:
        raise Refusal("ask: %s %s no open question in %s and no draft in %s/%s/" % (
            ", ".join(map(str, unknown)), "is" if len(unknown) == 1 else "are",
            display(path_q), format2.FOLDER, format2.DRAFTS))
    some = bool(named or idents)
    # d57 R2: a named P<n> is checked before any write, so its refusal writes nothing
    prefs = _preferences(path, os.path.dirname(path_q), idents, err) if idents or not some \
        else []
    asked = selector.asked_blocks(path, path_q, text, (named & open_numbers) if some
                                  else open_numbers, err, ledger=False,
                                  again=getattr(args, "again", False))  # s4e r1 R7
    fmt = getattr(args, "format", "claude") or "claude"
    fn = selector.question_of_agy if fmt == "agy" else selector.question_of
    calls = [fn(b) for b in asked] + [preference_question(one, fmt) for one in prefs]
    batch = ready(path, [n for n in drafts if not some or n in named], err)
    if batch is not None:
        codes = format2.vocabulary(path)
        calls.append(accept_question(format2.batch_text(batch, codes), fmt))
    per = selector.PER_CALL
    payload = [{"questions": calls[i:i + per]} for i in range(0, len(calls), per)]
    out.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    return 0
