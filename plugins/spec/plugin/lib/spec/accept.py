"""Prepare an acceptance batch and its preview, including --except splits."""

import difflib
import os

from . import record as rec
from . import speclog, vocab
from .drafts import check_draft, draft_of, next_number, skeleton, statement_warnings, unfilled
from .store_io import DRAFTS, FOLDER, VIEW, Refusal, log_text, read_text, slug, sound, state_of


def named_twice(numbers):
    return ["Spec record %d is named twice in the batch." % n for n in dict.fromkeys(numbers)
            if numbers.count(n) > 1]


class Batch:
    """The drafts `numbers` checked in turn, each against the state the ones before it
    leave. `items` [(number, draft path, text, Record)]; `before` and `after` the states;
    `refusals` one sentence each. `texts` {number: text} stands in for a draft's bytes: a
    draft as `--except` cuts it."""

    def __init__(self, store, numbers, date, rules=None, texts=None):
        self.items, self.refusals = [], named_twice(numbers)
        self.before = self.after = state = state_of(store, "accept")
        if self.refusals:
            return
        records, events = dict(state.records), list(state.events)
        for number in numbers:
            draft = draft_of(store, number, "accept")
            if draft is None:
                self.refusals.append(
                    "Spec record %d is in the log already." % number if number in state.logged
                    else "Spec record %d's number is held already by a file in spec/." % number
                    if number in state.records else "No draft spec record %d is in %s/%s/."
                    % (number, FOLDER, DRAFTS))
                continue
            try:
                text = texts[number] if texts and number in texts else read_text(draft)
            except Refusal as exc:
                self.refusals.append("Spec record %d: %s." % (number, exc.message))
                continue
            name = os.path.basename(draft)
            if unfilled(text) is not None:
                self.refusals.append("Spec record %d still holds the skeleton's placeholder "
                                     "line; replace it with its statements." % number)
                continue
            try:
                parsed = rec.parse(text)
            except rec.Malformed as exc:
                self.refusals.append("Spec record %d: %s." % (number,
                                                             exc.at(store.rel(draft))))
                continue
            if parsed.number != number or not name.startswith("%04d-" % number):
                self.refusals.append("The draft %s must hold spec record %d and be named "
                                     "%04d-<slug>.md." % (store.rel(draft), number, number))
                continue
            found = speclog.check_accept(state, parsed, rules=rules)
            if found:
                self.refusals += found
                continue
            records[number] = parsed
            events.append(speclog.record("accept", parsed, text, date))
            state = speclog.fold_events(records, events)
            self.items.append((number, draft, text, parsed))
        self.after = state


EXCEPT_NONE = "--except %s names no statement that a draft of the batch adds."
LEFT_OUT = "%s %s %s left out of spec record %d at its acceptance on %s."


def _said(idents):
    """`a`, `a and b`, `a, b and c`."""
    return ", ".join(idents[:-1]) + " and " + idents[-1] if len(idents) > 1 else idents[0]


class Cut:
    """The drafts `numbers` with each `--except N.K` line cut. `texts` {N: the cut text};
    `numbers` the records still accepted; `empty` the records left with no added statement,
    whose drafts stay as they are; `left` [(N, N.K, the line's text after `- N.K`,
    sentence)]; `retired` {N: [each `retires A.B` line the new draft takes]}; `records`
    {N: Record} of each record cut in part; `listed` [(first, rest)] of each `left in a
    draft:` line of the preview, in the batch's order. A Refusal for a value that is no
    `N.K` (exit 2) and for a cut the batch cannot take (exit 1)."""

    def __init__(self, store, numbers, excepted):
        twice = named_twice(numbers)
        if twice:
            # a number named twice is refused before any fault of a cut
            raise Refusal("accept: %s Nothing written." % " ".join(twice), "refused", exit=1)
        self.texts, self.empty, self.left, self.records = {}, [], [], {}
        self.retired, self.listed = {}, []
        named = []
        for raw in excepted:
            match = rec.IDENT.match(raw.strip())
            if not match:
                raise Refusal("accept: --except %r is not a statement id N.K; nothing written"
                              % raw)
            if match.group(0) not in named:
                named.append(match.group(0))
        parsed, faults = {}, {}
        for number in dict.fromkeys(numbers) if named else ():
            draft = draft_of(store, number, "accept")
            if draft is None:
                continue
            try:
                text = read_text(draft)
                parsed[number] = (text, rec.parse(text))
            except Refusal as exc:
                faults[number] = exc.message
            except rec.Malformed as exc:
                faults[number] = exc.at(store.rel(draft))
        refusals = []
        for ident in named:
            number = int(ident.split(".")[0])
            if number in faults:
                # the draft's own fault, not a statement it lacks
                refusals.append("--except %s: Spec record %d: %s." % (ident, number,
                                                                      faults[number]))
            elif number not in parsed or ident not in parsed[number][1].adds:
                refusals.append(EXCEPT_NONE % ident)
        if refusals:
            raise Refusal("accept: %s Nothing written." % " ".join(refusals), "refused",
                          exit=1)
        for number, (text, record) in parsed.items():
            ops = [op for op in record.operations if op.adds in named]
            if not ops:
                continue
            lines = rec.split_lines(text)
            gone = {op.line - 1 for op in ops}
            # a `retires A.B` line is no kept statement's, so it goes with the cut ones; a
            # `(rewords A.B)` or `(replaces A.B)` tail stays with its own statement
            retires = [op for op in record.operations if op.kind in ("retires", "unbuilt")]
            retired = [rec.bare(lines[op.line - 1])[len("- "):] for op in retires]
            self.listed += [(op.adds, op.sentence) for op in ops] + [
                tuple(line.split(" ", 1)) for line in retired]
            if len(ops) == len(record.adds):
                # removals alone are not accepted: its draft stays as it is, `retires` lines
                # and all
                self.empty.append(number)
                continue
            gone |= {op.line - 1 for op in retires}
            self.texts[number] = "".join(line for i, line in enumerate(lines) if i not in gone)
            self.records[number] = record
            self.left += [(number, op.adds, rec.bare(lines[op.line - 1])[
                len("- %s" % op.adds):], op.sentence) for op in ops]
            self.retired[number] = retired
        self.numbers = [n for n in numbers if n not in self.empty]
        if not self.numbers:
            raise Refusal("accept: every spec record of the batch is left with no added "
                          "statement; nothing written", "refused", exit=1)

    def drafts(self, store, batch, rules, date):
        """[(path, text, [each line said of it])]: one new draft for each record a statement
        was cut from, in ascending order, numbered from `next_number`, each one that
        `accept` takes on the state `batch` leaves; a Refusal where one would not be."""
        made, number = [], next_number(store)
        for old in sorted(self.records):
            record = self.records[old]
            mine = [item for item in self.left if item[0] == old]
            idents = [ident for _n, ident, _rest, _s in mine]
            lines = ["- %d.%d%s" % (number, k, rest)
                     for k, (_n, _ident, rest, _s) in enumerate(mine, 1)]
            lines += ["- " + line for line in self.retired.get(old, ())]
            text = skeleton(number, record.title, record.area, date, record.adr, lines)
            _parsed, refused = check_draft(batch.after, text, rules)
            if refused:
                raise Refusal("accept: the draft for the statements left out of spec record "
                              "%d would be refused: %s Nothing written."
                              % (old, " ".join(refused)), "refused", exit=1)
            place = os.path.join(store.drafts, "%04d-%s.md" % (number, slug(record.title)))
            said = [LEFT_OUT % ("Statement" if len(idents) == 1 else "Statements",
                                _said(idents), "was" if len(idents) == 1 else "were", old,
                                date)]
            said += ["Left in draft spec record %d: %d.%d (was %s) %s"
                     % (number, number, k, ident, sentence)
                     for k, (_n, ident, _r, sentence) in enumerate(mine, 1)]
            said += ["Left in draft spec record %d: %s (was in spec record %d)"
                     % (number, line, old) for line in self.retired.get(old, ())]
            made.append((place, text, said))
            number += 1
        return made

    def say(self):
        """One line for each record left with no added statement."""
        return "".join("Not accepted: spec record %d, every statement it adds left out; its "
                       "draft stays as it is.\n" % number for number in self.empty)


def with_keys(text, date, source):
    """`text` with `date` set and `source` set after it, a `source` it lacks added on the
    line after `date`; every other byte kept."""
    lines = rec.split_lines(text)
    close = next(i for i in range(1, len(lines)) if rec.bare(lines[i]) == rec.FENCE)

    def ending(line):
        return line[len(line.rstrip("\r\n")):] or "\n"
    at = {}
    for index in range(1, close):
        match = rec.KEY.match(rec.bare(lines[index]))
        if match:
            at.setdefault(match.group(1), index)
    lines[at["date"]] = "date: %s%s" % (date, ending(lines[at["date"]]))
    if "source" in at:
        lines[at["source"]] = "source: %s%s" % (source, ending(lines[at["source"]]))
    else:
        lines.insert(at["date"] + 1, "source: %s%s" % (source, ending(lines[at["date"]])))
    return "".join(lines)


def accepted_texts(store, batch, source, date):
    """Every (path, text) the acceptance of `batch` writes, in order: the records, the
    earlier records it leaves superseded, the log, then `SPEC.md` where it changes."""
    state, texts, events = batch.after, [], []
    for number, draft, text, _parsed in batch.items:
        moved = rec.with_status(with_keys(text, date, source), state.status(number))
        texts.append((os.path.join(store.spec, os.path.basename(draft)), moved))
        events.append(speclog.record("accept", rec.parse(moved), moved, date, source))
    for name, data, parsed in speclog.record_files(store.spec):
        number = getattr(parsed, "number", None)
        if number in batch.before.logged and parsed.status in ("accepted", "imported") and \
                state.status(number) == "superseded":
            texts.append((os.path.join(store.spec, name),
                          rec.with_status(data.decode("utf-8"), "superseded")))
    texts.append((store.log, log_text(store, events)))
    old = read_text(store.view)
    view = speclog.live_view(old, state)
    if view != old:
        texts.append((store.view, view))
    return texts


def _removal(kind, by, number):
    return {"rewords": "reworded as %s" % by, "replaces": "replaced by %s" % by,
            "unbuilt": "retired by spec record %d, unbuilt" % number}.get(
                kind, "retired by spec record %d" % number)


def recorded(batch):
    lines = ["Recorded: %s.\n" % ", ".join("spec record %d" % item[0] for item in batch.items)]
    for _number, _draft, _text, parsed in batch.items:
        lines += ["  %s added: %s\n" % item for item in parsed.adds.items()]
        lines += ["  %s removed: %s\n" % (old, _removal(kind, by, parsed.number))
                  for old, (kind, by) in parsed.removes.items()]
    return "".join(lines)


def warnings_of(batch, codes=()):
    return [line for _n, _d, _t, parsed in batch.items
            for line in statement_warnings("accept", parsed, codes)]


def _noted(line, notes):
    return line + ("  [%s]" % "; ".join(notes) if notes else "") + "\n"


def batch_text(store, batch, codes=(), left=()):
    items = batch.items
    count = sum(len(parsed.adds) for _, _, _, parsed in items)
    lines = ["Accept: %d spec record%s, %d statement%s.\n" % (
        len(items), "" if len(items) == 1 else "s", count, "" if count == 1 else "s")]
    wide = max([len(ident) for item in items for ident in item[3].adds] or [0])
    for number, _draft, _text, parsed in items:
        lines.append(_noted("spec record %d %s (%s)" % (number, parsed.title, parsed.area),
                            vocab.session_codes(parsed.title, codes)))
        for ident, sentence in parsed.adds.items():
            notes = rec.precise(sentence)[1] + vocab.session_codes(sentence, codes)
            lines.append(_noted("  %-*s %s" % (wide, ident, sentence), notes))
        removals = ["%s %s%s" % ("retires" if kind == "unbuilt" else kind, old,
                                 " (unbuilt)" if kind == "unbuilt" else "")
                    for old, (kind, _by) in parsed.removes.items()]
        if removals:
            lines.append("  %s\n" % "; ".join(removals))
    lines += ["left in a draft: %s %s\n" % pair for pair in left]
    old = read_text(store.view)
    new = speclog.live_view(old, batch.after)
    if new == old:
        lines.append("%s: no change\n" % VIEW)
    else:
        lines += [line if line.endswith("\n") else line + "\n" for line in
                  difflib.unified_diff(rec.split_lines(old), rec.split_lines(new), VIEW,
                                       VIEW + " (after)")]
    return "".join(lines)


def prepare(store, numbers, excepted, date, rules):
    """Validate the same draft set in preview and under the write lock."""
    sound(store, "accept")
    cut = Cut(store, numbers, excepted)
    batch = Batch(store, cut.numbers, date, rules, cut.texts)
    if batch.refusals:
        raise Refusal("accept: %s Nothing written." % " ".join(batch.refusals),
                      "refused", exit=1)
    return cut, batch
