"""d53: `new` and `answer` on a format-2 ledger (design d44 sections 7 and 8, question 6).

    new --title T --stands S --choice C --option "L: E" ... --recommend R [--report P]
    answer N (--pick L | --other T) --source S [--area A | --no-entry] [--preview]

`new` runs format 1's checks on the question's parts and writes block N into the question
file as format 1 builds it, base line included, under `.new.lock`; N is
`format2.next_number`. No byte of `DECISIONS.md` changes, since that file is generated.
`new` writes no draft ADR (c3 R2).

`answer` reads block N and the owner's typed text as format 1 does. A pick of the first
option over draft N accepts the draft as `accept` does. Any other pick, or the first with
no draft, appends `- N. Title: LABEL (DATE; S)` to `decisions/answered.md` and leaves
draft N, its decision moved into its context, for the next batch. `--no-entry` writes
the answered line alone. Every outcome removes block N and writes its files by one
`commit_texts`, or none.
"""

import difflib
import os
import re

from . import adr, ask, format2, questions, recover
from .answer import pick, since
from .common import Refusal, commit_texts, read_text, records_of
from .ledger import display

__all__ = ["cmd_new", "cmd_answer", "draft_text", "left_text"]

DRAFT = ("---\nadr: %d\ntitle: %s\nstatus: proposed\narea: %s\ndate: %s\n---\n"
         "# ADR %d: %s\n\n## Context\n%s\n\n## Decision\n%s\n\n## Consequences\n")


def draft_text(number, title, area, date, context, decision):
    """Draft ADR `number` as `propose` writes its skeleton, with `context` under
    `## Context` and the lines `decision` under `## Decision`."""
    return DRAFT % (number, title, area, date, number, title, context, "\n".join(decision))


def context_of(stands, choice, options):
    """R3: the draft's context from its question: where things stand, the choice, and one
    line per option as the block writes them."""
    return "%s\n\n%s\n\n%s" % (stands, choice, ask.option_lines(options))


def heading_of(title):
    return title[:-1] if title.endswith(".") else title


def _records(path, verb):
    home = records_of(os.path.dirname(os.path.abspath(path)), verb, write=True)
    return home, os.path.join(home, ask.QUESTIONS)


def cmd_new(args, path, out, err):
    """R2: question N in the question file. c3 R2: `new` drafts no ADR."""
    title, parts, options, report = ask.question_parts(args, path)
    home, asked = _records(path, "new")
    with recover.hold(home, ask.LOCK, ask.NEW_WAIT, err, "new"):
        old = read_text(asked) if os.path.exists(asked) else ask.FRESH
        ask.check_open(old, asked)
        number = format2.next_number(path)
        texts = [(asked, ask.insert_question(old, ask.question(number, title, parts, options,
                                                                report)))]
        _committed(texts, None, journal=recover.path_of(home))
    out.write("new: %d, `## %d. %s` in %s\n" % (number, number, title, display(asked)))
    return 0


# R4: the flags of format 1's entry, refused on a format-2 ledger
FORMAT1_FLAGS = (("amends", "--amends"), ("text", "--text"), ("add", "--add"),
                 ("shorter", "--shorter"), ("title", "--title"), ("move_to", "--move-to"),
                 ("every_turn", "--every-turn"), ("into", "--into"))
DRAFTED = "This decision was drafted for the first option, `%s`, which was not picked."


def left_text(text, number, first):
    """R4: draft `number`'s `text` with its `## Decision` moved, verbatim and in a code
    fence under one sentence naming `first`, to the end of `## Context`, and c3 R1
    `format2.PROSE_PLACEHOLDER` as its decision; every other byte kept."""
    lines = adr._lines(text)
    at = {}
    for index, line in adr.outside_fences(lines):
        match = adr.HEADING.match(line)
        if match:
            at[match[1]] = index
    start, stop = at["Decision"], at["Consequences"]
    # Keep hard breaks and internal line endings in the original prose.
    lo, hi = start + 1, stop
    while lo < hi and not lines[lo].strip():
        lo += 1
    while hi > lo and not lines[hi - 1].strip():
        hi -= 1
    body = "".join(lines[lo:hi])
    ticks = max((len(run) for run in re.findall(r"`+", body)), default=0)
    fence = "`" * max(3, ticks + 1)
    newline = "\r\n" if lines[start].endswith("\r\n") else "\n"
    head = "".join(lines[:start]).rstrip("\r\n")
    return newline.join((head, "", DRAFTED % first, "", fence, body + fence, "",
                         "## Decision", format2.PROSE_PLACEHOLDER, "", "".join(lines[stop:])))


def answered_title(title):
    """s4f2 R4: the title as the answered line holds it, in double quotes when it holds a
    colon, so the label's colon is the only bare one."""
    return '"%s"' % title if ":" in title else title


def _committed(texts, folder, journal=None):
    """s4f2 R4: `commit_texts(texts)`, `folder` made first where it is missing and removed
    again when the write fails, so a failed write leaves no empty folder."""
    made = folder is not None and not os.path.isdir(folder)
    try:
        if made:
            try:
                os.makedirs(folder)
            except OSError as exc:
                raise Refusal("%s: unwritable: %s" % (display(folder), exc))
        commit_texts(texts, journal=journal)
    except Refusal:
        if made and os.path.isdir(folder):
            try:
                os.rmdir(folder)
            except OSError:
                pass
        raise


def _answer_args(args):
    """(source, area) of `answer`'s arguments, or a Refusal naming format 1's flags."""
    given = [flag for name, flag in FORMAT1_FLAGS if getattr(args, name, None) not in
             (None, False)]
    if given:
        raise Refusal("answer: %s write%s a format-1 entry, and on a format-2 ledger the "
                      "decision is draft ADR %d; nothing written"
                      % (", ".join(given), "s" if len(given) == 1 else "", args.number))
    source = format2.one_line(args.source, "answer", "--source")
    area = None
    if args.area is not None:
        area = format2.one_line(args.area, "answer", "--area").lstrip("#").strip()
        if not area:
            raise Refusal("answer: empty --area; nothing written")
    return source, area


def cmd_answer(args, path, out, err):
    """R4: the owner's answer to question N: draft N accepted, left for the next batch, or
    the answered line alone; all its files by one `commit_texts`, or none."""
    source, area = _answer_args(args)
    number = args.number
    format2.main_tree_only(path, "answer")
    codes = format2.vocabulary(path)
    folder = format2.folder_of(path)
    home, asked = _records(path, "answer")
    batch = left = answered = None
    with recover.hold(home, ask.LOCK, ask.NEW_WAIT, err, "answer"):
        format2._sound(path, "answer")
        if not os.path.exists(asked):
            raise Refusal("answer: no %s beside the ledger; nothing written" % display(asked))
        old_q = read_text(asked)
        block = next((b for b in questions.parse(old_q).blocks if b.number == number), None)
        if block is None:
            raise Refusal("answer: no open question %d in %s; nothing written"
                          % (number, display(asked)))
        label = pick(block, args, since(block))
        title = heading_of(block.title)
        first = block.options[0][0] if block.options else None
        draft = format2._draft_of(folder, number, "answer")
        if draft is not None and area is not None:
            raise Refusal("answer: draft ADR %d at %s holds its own area, so pass no --area; "
                          "nothing written" % (number, display(draft)))
        if draft is not None and args.no_entry:
            raise Refusal("answer: draft ADR %d is at %s; run `agentik decisions reject %d "
                          "--reason R` first, or give the same answer without --no-entry, "
                          "which leaves the draft for the next batch; nothing written"
                          % (number, display(draft), number))
        state = format2._state(folder, "answer")
        if draft is None and not args.no_entry and (number in state.logged
                                                    or number in state.adrs):
            # review r1 F2: a skeleton under a decided ADR's number fails I3 from then on
            raise Refusal("answer: ADR %d is %s already, so question %d can leave no draft; "
                          "pass --no-entry, which writes the answered line alone; nothing "
                          "written" % (number, "in the log" if number in state.logged
                                       else "held by a file in the folder", number))
        new_q = questions.remove_block(old_q, block)
        date = ask.today()
        if draft is not None and label == first:
            batch = _record(args, path, (asked, new_q), draft, label, source, date,
                            codes, out, err, journal=recover.path_of(home))
            if batch is None:
                return 0
        else:
            line = "- %d. %s: %s (%s; %s)" % (number, answered_title(title), label, date,
                                              source)
            answered = os.path.join(folder, format2.ANSWERED)
            old_a = format2._bytes_text(answered) if os.path.exists(answered) else ""
            if old_a and not old_a.endswith("\n"):
                old_a += "\n"
            texts = [(asked, new_q), (answered, old_a + line + "\n")]
            left, text = _left(number, title, first, area, draft, block, line, date,
                               args.no_entry, folder)
            if left is not None:
                texts.append((left, text))
            if args.preview:
                out.write("answer --preview: %d, %s; nothing written\n" % (number, label))
                out.write("answered: %s\n" % line)
                if left is not None:
                    out.write("draft: %s\n" % display(left))
                return 0
            _committed(texts, os.path.dirname(left) if left is not None else None,
                       journal=recover.path_of(home))
    if batch is not None:
        out.write("answer: %d, %s; ADR %d accepted\n" % (number, label, number))
        format2.recorded(out, batch)
    elif left is None:
        out.write("answer: %d, %s; no decision, the answered line in %s\n"
                  % (number, label, display(answered)))
    else:
        out.write("answer: %d, %s; draft ADR %d left at %s for the next batch\n"
                  % (number, label, number, display(left)))
    from .render import gate_said
    gate_said(out, "answer", format2.list_gates(path, err, "answer"))
    return 0


def _left(number, title, first, area, draft, block, line, date, no_entry, folder):
    """R4, left for the next batch: (path, text) of draft N as the answer leaves it, or
    (None, None) under --no-entry."""
    if no_entry:
        return None, None
    if draft is not None:
        text = format2._bytes_text(draft)
        try:
            adr.parse(text)
            rewritten = left_text(text, number, first)
            adr.parse(rewritten)
        except adr.Malformed as exc:
            raise Refusal("answer: ADR %d: %s. Nothing written." % (number,
                                                                     exc.at(display(draft))))
        return draft, rewritten
    if area is None:
        raise Refusal("answer: no draft ADR %d is in %s/%s/, so name its area with --area A, "
                      "or pass --no-entry for an answer that decides nothing; nothing written"
                      % (number, format2.FOLDER, format2.DRAFTS))
    context = context_of(block.parts.get(questions.LABELS[0], ""),
                         block.parts.get(questions.LABELS[1], ""),
                         [(label, effect) for label, _marked, effect in block.options])
    path = os.path.join(folder, format2.DRAFTS, "%04d-%s.md" % (number, format2.slug(title)))
    context += "\n\n" + line
    try:
        # review r1 F3: as `new` parses its draft; a context that opens a code fence hides
        # `## Decision` for good
        adr.parse(draft_text(number, title, area, date, context,
                             [format2.PROSE_PLACEHOLDER]))
    except adr.Malformed as exc:
        raise Refusal("answer: draft ADR %d: %s. Nothing written." % (number, exc))
    return path, draft_text(number, title, area, date, context,
                            [format2.PROSE_PLACEHOLDER])


def _record(args, path, question, draft, label, source, date, codes, out, err, journal=None):
    """R4, recorded: draft N accepted as `accept` accepts it, with block N removed, by one
    `commit_texts`; the caller holds the write lock. The batch, or None after a preview."""
    number = args.number
    batch = format2.Batch(path, [number], "answer", date)
    if batch.refusals:
        raise Refusal("answer: %s Nothing written." % " ".join(batch.refusals))
    if args.preview:
        out.write("answer --preview: %d, %s; ADR %d would be accepted; nothing written\n"
                  % (number, label, number))
        format2.preview(path, batch, codes, out)
        # s4f2 R4: block N leaving the question file, after the ledger's and block's diffs
        asked, new_q = question
        old_q = read_text(asked)
        name = display(asked)
        out.writelines(difflib.unified_diff(old_q.splitlines(keepends=True),
                                            new_q.splitlines(keepends=True), name,
                                            name + " (after)"))
        return None
    texts, _staged = format2.accepted_texts(
        path, batch, "the owner's answer to question %d, %s" % (number, source), date,
        "answer")
    commit_texts([question] + texts, journal=journal, removes=[draft],
                 on_remove_error=format2._warn_unlink("answer", err))
    return batch
