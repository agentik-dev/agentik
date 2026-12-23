"""The verbs of a format-2 ledger (design d44 sections 4 and 8; packet d47).

A ledger whose front matter says `format: 2` keeps its decisions as ADR files in
`decisions/` beside it, accepted by the lines of `decisions/log.jsonl`; `DECISIONS.md` is
the live view, generated from them by `render` and never edited. `cli.main` dispatches such
a ledger here: `render`, `show`, `find` and `log`, and (packet d48) `propose`, `accept` and
`reject`, which write drafts, ADR files and the log. `adr` parses an ADR, `adrlog` folds the
folder and lints it.
"""

import argparse
import collections
import datetime
import difflib
import fnmatch
import io
import json
import os
import re
import subprocess
import unicodedata

from . import adr, adrlog, lookup, questions, recover
from .ask import LOCK, NEW_WAIT
from .common import GIT_TIMEOUT, Refusal, bounded, commit_texts, held, read_text, records_of
from .ledger import EVERY_SESSION, HEADING, TREE_SESSION, Area, display, format_of, scalar, where
from .ledger import NAME as LEDGER_NAME, parse as parse_ledger

__all__ = ["FOLDER", "folder_of", "located", "front_matter", "front_value", "live_view",
           "block_lines", "View", "problems_of", "cmd_render", "cmd_show",
           "cmd_find", "cmd_log", "doctor_line", "next_number", "gate_targets", "list_gates",
           "main_tree_only", "cmd_propose", "cmd_accept", "cmd_reject"]

FORMAT = "2"
# R2: the ADR folder beside the ledger file; its drafts and its archive below it
FOLDER = "decisions"
DRAFTS, ARCHIVE = "proposed", "archive"
# R5: how long `render` waits on a held `.new.lock`, as `new` does
WAIT = NEW_WAIT


def folder_of(path):
    """R2: the ADR folder of the ledger at `path`."""
    return os.path.join(os.path.dirname(os.path.abspath(path)), FOLDER)


def located(ledger, cwd, refuse=False):
    """R1: the path of the ledger `ledger` names from `cwd` when it is a format-2 ledger
    this version reads: `format: 2` in its front matter and a `decisions/` folder beside it.
    None otherwise, and the caller keeps d45's refusal: a format-2 file with no ADR folder
    is not a ledger these verbs can read, and `render` would empty it. s4f1 R1: with
    `refuse`, a format-2 file with no ADR folder is a Refusal naming the folder. c4 R4: it
    names the ledger as `--ledger` gave it, else relative to the repo, and the folder beside
    it, never by an absolute path the tool made."""
    path = where(ledger, cwd)
    try:
        text = read_text(path)
    except Refusal:
        return None
    if format_of(text) != FORMAT:
        return None
    if not os.path.isdir(folder_of(path)):
        if refuse:
            shown = (ledger.rstrip(os.sep) or ledger) if ledger else os.path.basename(path)
            raise Refusal("%s: format 2 reads its ADRs from %s/, and there is no such folder"
                          % (shown, os.path.join(os.path.dirname(shown), FOLDER)))
        return None
    return path


def _fence(lines):
    """The index of the line closing the front matter of `lines`, or None."""
    first = lines[0].lstrip("﻿") if lines else ""
    if first.strip() != "---":
        return None
    return next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)


def front_matter(text):
    """The front matter of `text`, its fences included, byte for byte; "" when none."""
    lines = text.splitlines(keepends=True)
    close = _fence(lines)
    if close is None:
        return ""
    front = "".join(lines[:close + 1])
    return front if front.endswith("\n") else front + "\n"


def front_value(text, key):
    """The value of the front matter's first `key:` line, read as `format_of` reads its own;
    None when there is none."""
    lines = text.splitlines()
    close = _fence(lines)
    found = re.compile(r"%s[ \t]*:(.*)$" % re.escape(key))
    for line in lines[1:close] if close is not None else ():
        match = found.match(line)
        if match:
            return scalar(match.group(1))
    return None


# R3: the live view's one comment line, after its title
COMMENT = ("<!-- Generated from decisions/ by `agentik decisions render`; never edit this "
           "file. -->")
# s4f6 R2: the line under the comment of a released ledger's live view
RELEASED_HEAD = ("This ledger was released at `%s/%s:%d`; its statements are in agentik-spec, "
                 "and `agentik spec statements` prints them.")


def area_key(name):
    """R3: `Every session` first, `Every session of the tree` second, the others by name,
    case folded."""
    folded = name.casefold()
    rank = 0 if folded == EVERY_SESSION.casefold() else \
        1 if folded == TREE_SESSION.casefold() else 2
    return rank, folded, name


def view_areas(state):
    """a2 R1: [(area, [(N, title, decision)])] in R3's order: each area's ADRs in prose in
    force, by number. c3 R4: an area holds ADRs in prose alone."""
    prose = collections.defaultdict(list)
    for number, parsed in adrlog.in_prose(state):
        prose[parsed.area].append((number, parsed.title, parsed.prose))
    return [(area, prose[area]) for area in sorted(prose, key=area_key)]


def area_part(area, prose):
    """a2 R1: one area of the live view: its heading, then for each ADR in prose a heading
    `#### ADR N: Title` and its decision, each after a blank line."""
    return "### %s\n" % area + "".join("\n#### ADR %d: %s\n\n%s\n" % each
                                         for each in prose)


def live_view(ledger_text, state):
    """R3: `DECISIONS.md` as rendered from `state`: the front matter of `ledger_text` byte
    for byte, the title, the comment line, `## In force`, then each area with an ADR in
    prose in force (a2 R1). s4f6
    R2: in a released ledger, `RELEASED_HEAD` under the comment, with its first release
    line."""
    head = COMMENT + "\n"
    if state.released:
        head += RELEASED_HEAD % (FOLDER, adrlog.LOG, min(at for at, _e in
                                                         state.released.values())) + "\n"
    parts = [front_matter(ledger_text) + "# Decisions\n", head, "## In force\n"]
    parts += [area_part(*each) for each in view_areas(state)]
    return "\n".join(parts)


# R4: the lead line before the block's second part, with format 1's `show N` command; d68
# R2: `other` only after one or more Every session ADRs
LEAD = "The other ADRs in force, one line each; `%s` reads one."
LEAD_AREAS = "The other areas in force, one line each, with their ADRs; `%s` reads one ADR."
LEAD_ALONE = "The ADRs in force, one line each; `%s` reads one."
LEAD_AREAS_ALONE = "The areas in force, one line each, with their ADRs; `%s` reads one ADR."
Named = collections.namedtuple("Named", "name")


def _every(found, area):
    """a2 R2: with `found` from `view_areas`, each of `area`'s ADRs in prose's decision
    verbatim as lines, after a blank line where a line comes before.
    b0 R1: each decision after its number and title, as format 1's `N. **Title.** text`: on
    the title's line, or after a blank line when its first line opens a Markdown block (a
    list item, a quote, a table, a fence, HTML or an indent)."""
    lines = []
    for name, prose in found:
        if name.casefold() == area.casefold():
            for number, title, decision in prose:
                lines += [""] if lines else []
                head = "%d. **%s%s**" % (number, title,
                                         "" if title.endswith((".", "?", "!")) else ".")
                block = re.match(r"(?:[-*+]\s|\d+[.)]\s|[>|<#]|```|~~~|\s)", decision)
                lines.append(("%s\n\n%s" if block else "%s %s") % (head, decision))
    return lines


def block_lines(ledger_text, state):
    """R4: (the Every session decisions verbatim, one line per other ADR in force or, with
    `block: areas` in the front matter, per other area, the lead line) for `render.block`.
    The tree's area is the folder file's, never the block's. a2 R2: the decision of each
    Every session ADR in prose verbatim; each other ADR in prose in force among the other
    ADRs, by number."""
    found = view_areas(state)
    rest = [(name, [number for number, _, _ in prose])
            for name, prose in found if area_key(name)[0] == 2]
    every = _every(found, EVERY_SESSION)
    if front_value(ledger_text, "block") == "areas":
        others = ["- %s: ADRs %s" % (name, ", ".join(str(n) for n in numbers))
                  for name, numbers in rest]
        return every, others, LEAD_AREAS if every else LEAD_AREAS_ALONE
    numbers = sorted(n for _, held in rest for n in held)
    others = ["- %d %s (%s)" % (n, state.adrs[n].title, state.adrs[n].area) for n in numbers]
    return every, others, LEAD if every else LEAD_ALONE


def tree_area(state):
    """The area name of the lowest accepted ADR of `Every session of the tree`, or None
    when no ADR of that area was ever accepted (one with an accept or import line and no
    reject line, in force or not)."""
    for number in sorted(state.adrs):
        kinds = {event["event"] for _, event in state.logged.get(number, ())}
        area = state.adrs[number].area or ""
        if area.casefold() == TREE_SESSION.casefold() and kinds & {"accept", "import"} \
                and "reject" not in kinds:
            return area
    return None


class View:
    """What format 1's `render.render_block` reads of a Ledger, for a format-2 ledger: the
    live view's `areas` by name, no entries (so `title_warnings` finds nothing), and the
    lines of the block and of the tree's file (R4). The tree's area stays listed once an
    ADR of it was accepted, as format 1 keeps an emptied section's heading, so its file is
    rewritten with no ADR and an hq keeps its ceiling (review r1 F3)."""

    def __init__(self, ledger_text, state):
        found = view_areas(state)  # a2 R2: an area of ADRs in prose alone among them
        self.areas = [Named(each[0]) for each in found]
        tree = tree_area(state)
        if tree is not None and not any(a.name.casefold() == TREE_SESSION.casefold()
                                         for a in self.areas):
            self.areas.append(Named(tree))
        self.entries = []
        self.block_lines = block_lines(ledger_text, state)
        self.tree_lines = _every(found, TREE_SESSION)
        self.marked = marker_lines(found)


def marker_lines(found):
    """s4f3 R2: [(N, line)] of each line of an Every session ADR in prose's decision that
    equals the block's BEGIN or END marker, blanks aside; `found` as `view_areas` gives it.
    `render.one_block` refuses the block on the first."""
    from . import render  # render imports nothing of this module; read late all the same
    return [(number, line.strip()) for name, prose in found
            if name.casefold() == EVERY_SESSION.casefold()
            for number, _title, decision in prose for line in decision.splitlines()
            if line.strip() in (render.BEGIN, render.END)]


def problems_of(path, folder, cwd=None, into=None):
    """R5: the lint of the ADR folder (`adrlog.lint`, I1 to I4), then the question file's
    own lint where the records keep one, as format 1 reads it; one line each. qa3 R3: a
    journal left by a stopped write comes first. qa3-decisions-recovery-2 R3: it is read as
    `render --repair` with the same `into` would read it."""
    problems = []
    home = records_of(os.path.dirname(os.path.abspath(path)), "lint")
    if home is not None:
        stopped = recover.problem(home, cwd, journal_bounds(path, home, into))
        if stopped is not None:
            problems.append(stopped)
    problems += list(adrlog.lint(folder))
    beside = os.path.join(home, questions.NAME) if home is not None else None
    if beside is not None and os.path.isfile(beside):
        name = display(beside, cwd)
        problems += ["%s:%d: %s" % (name, n, m)
                     for n, m in questions.parse(read_text(beside)).problems]
    return problems


def first_difference(old, new):
    """The 1-based number of the first line of `old` that `new` does not hold in its
    place; one past the last line where `old` ends first."""
    olds, news = old.split("\n"), new.split("\n")
    return next((n for n, (a, b) in enumerate(zip(olds, news), 1) if a != b),
                min(len(olds), len(news)) + 1)


def stale_of(path):
    """Stage B fix 1 (B1): the first difference `render --check` reports under I5, as
    `NAME differs from its render, first at line L`: the live view `DECISIONS.md` against its render, then the
    block of the file beside the ledger that holds one. None where both are fresh. A file
    that holds no block is no difference: `render --check` names it, and it holds no text
    of the ledger. The caller has linted the folder."""
    from . import render
    text = read_text(path)
    state = adrlog.fold(folder_of(path))
    view = live_view(text, state)
    if text != view:
        return "%s differs from its render, first at line %d" % (
            display(path), first_difference(text, view))
    target = os.path.join(os.path.dirname(path), render.TARGET)
    if not os.path.isfile(target) or not render.holds_markers(read_text(target)):
        return None
    said = io.StringIO()
    args = argparse.Namespace(check=True, lint=False, into=None, scope=None, ceiling=False,
                              draft=None, fold_tails=False, agents_md=False, ledger=path)
    if not render.render_block(args, View(text, state), path, said, io.StringIO()):
        return None
    name, start, seen = None, None, 0
    for line in said.getvalue().split("\n"):
        if start is not None and line[:1] in ("-", "+"):
            return "%s differs from its render, first at line %d" % (name,
                                                                     max(start, 1) + seen)
        if line.startswith("--- "):
            name, start = line[4:].split("\t")[0], None
        elif line.startswith("@@ ") and name is not None:
            start, seen = int(line.split()[1][1:].split(",")[0]), 0
        elif start is not None:
            seen += 1
    return said.getvalue().split("\n")[0]


def _sweep_folders(path, home, into=None):
    """qa3 R4 step 2: every folder a format-2 write of the ledger at `path` writes in."""
    from . import format2_prefs
    place = os.path.dirname(os.path.abspath(path))
    folder = folder_of(path)
    folders = [place, folder, os.path.join(folder, DRAFTS), os.path.join(folder, ARCHIVE),
               home, os.path.join(home, os.path.dirname(format2_prefs.LOG))]
    if into:
        folders.append(os.path.dirname(os.path.abspath(os.path.expanduser(into))))
    return folders


def _repair_log(folder, journal, out):
    """qa3 R6 (n297): remove from `decisions/log.jsonl` each line whose bytes equal an
    earlier line's and whose event carries `adr`, and each blank line, writing by one
    journaled `commit_texts` with every other line byte for byte. Returns the count
    removed."""
    log = os.path.join(folder, adrlog.LOG)
    if not os.path.isfile(log):
        return 0
    try:
        with open(log, "rb") as handle:
            data = handle.read()
    except OSError as exc:
        raise Refusal("render --repair: %s: unreadable: %s; nothing written"
                      % (display(log), exc))
    cleaned, gone = recover.deduplicated(data)
    if not gone:
        return 0
    try:
        text = cleaned.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Refusal("render --repair: %s: not UTF-8 (%s); nothing written"
                      % (display(log), exc))
    commit_texts([(log, text, True)], journal=journal)
    for line_no, first in gone:
        if first is None:
            out.write("render --repair: removed %s:%d, a blank line\n"
                      % (adrlog.LOG, line_no))
        else:
            out.write("render --repair: removed %s:%d, the same bytes as line %d\n"
                      % (adrlog.LOG, line_no, first))
    return len(gone)


def _tree_file(path):
    """qa3-decisions-recovery-2 R1: the real path of the tree's file `render.tree_file` names
    for the ledger at `path`, where the ledger has a tree section; else None."""
    from . import render
    try:
        view = View(read_text(path), adrlog.fold(folder_of(path)))
        if not any(a.name.casefold() == TREE_SESSION.casefold() for a in view.areas):
            return None
        return os.path.realpath(render.tree_file(view, path)[0])
    except Exception:  # a ledger whose tree's file cannot be named admits none
        return None


def journal_bounds(path, home, into=None):
    """qa3-decisions-recovery-2 R1: `recover.Bounds` of the ledger at `path`, its records
    folder `home` (None where unset), and the file `--into` names on this command line: the
    files a format-2 write of this ledger makes, each with whether it is edit-gated by its
    name (hq ADR 144's structural set; a draft and the question file are not)."""
    from . import format2_prefs, render
    place = os.path.dirname(os.path.abspath(path))
    folder = folder_of(path)
    own = (os.path.basename(path), render.TARGET, render.AGENTS_TARGET)
    places = [(place, lambda name: name in own, True),
              (folder, lambda name: name in (adrlog.LOG, ANSWERED)
               or fnmatch.fnmatchcase(name, "[0-9]*.md"), True),
              (os.path.join(folder, DRAFTS), lambda name: name.endswith(".md"), False),
              (os.path.join(folder, ARCHIVE), lambda name: True, True)]
    if home is not None:
        prefs, prefs_log = format2_prefs.paths(home)
        places += [(home, lambda name: name == questions.NAME, False),
                   (home, lambda name: name == os.path.basename(prefs), True),
                   (os.path.dirname(prefs_log),
                    lambda name: name == os.path.basename(prefs_log), True)]

    def files():
        found = [_tree_file(path)]
        if into:
            found.append(os.path.realpath(os.path.abspath(os.path.expanduser(into))))
        return found
    return recover.Bounds(path, places, os.path.join(folder, DRAFTS), files)


from . import codes  # noqa: E402  qa4 step 3: `render --repair --code`


def _confirm(digest, gated):
    """qa3-decisions-recovery-2 R2: the batch `accept`'s terminal code, asked once before a
    repair changes an edit-gated file."""
    from . import batchaccept  # it imports this module
    batchaccept.repair_challenge(digest, gated)


def _repair(args, path, home, out, err):
    """qa3 R4, R6: complete a stopped write from its journal, remove stray temp files 60 s
    old or older, deduplicate `decisions/log.jsonl`, then run plain `render` under the same
    write lock. qa3-decisions-recovery-2 R1: the journal is screened against the files a
    write of this ledger makes, and a `--into` naming an edit-gates list is refused."""
    into = getattr(args, "into", None)
    if into and recover.is_list(into):
        raise Refusal("render --repair: --into %s is an edit-gates list, which a repair never "
                      "writes; nothing written" % into)
    journal = recover.path_of(home)
    code = getattr(args, "code", None)
    confirm = _confirm if code is None else (
        lambda digest, _gated: codes.take("render --repair", digest, code)())
    named = recover.complete(home, out, journal_bounds(path, home, into), confirm)
    strays = recover.sweep(_sweep_folders(path, home, getattr(args, "into", None)),
                           named or (), out)
    removed_log = _repair_log(folder_of(path), journal, out)
    if named is None and strays == 0 and removed_log == 0:
        out.write("render --repair: nothing to repair\n")
    return _render(args, path, out, err, journal=journal)


def cmd_render(args, path, out, err):
    """R5, R6: the lint, then `DECISIONS.md` from the ADR folder, then the block as format 1
    writes it. A plain run holds the write lock; `--check` and `--lint` write nothing.
    qa3 R4: `--repair` completes a stopped write, sweeps strays, cleans the log and renders."""
    repair = getattr(args, "repair", False)
    if getattr(args, "code", None) is not None and not repair:
        raise Refusal("render: --code takes --repair; nothing written")
    if repair:
        if getattr(args, "scope", None) == "tree":
            raise Refusal("render: --repair takes no --scope tree; nothing written")
        if getattr(args, "draft", None) is not None:
            raise Refusal("render: --repair takes no --draft %s; nothing written" % args.draft)
        if getattr(args, "ceiling", False):
            raise Refusal("render: --repair takes no --ceiling; nothing written")
    if getattr(args, "fold_tails", False):
        raise Refusal("render: --fold-tails rewrites a format-1 ledger's tails, and a format-2 "
                      "ledger has none; nothing written")
    if getattr(args, "draft", None) is not None:
        raise Refusal("render: --draft is not built for a format-2 ledger; nothing written")
    into = getattr(args, "into", None)
    # s4f1 R3 (review r1 N9): a file of the ADR folder never takes the block, whatever it
    # holds; review r1 B1: its path is not normalized first, so `link/..` resolves as the
    # file system resolves it; c4 R4: the refusal names it as it was given
    if into and inside(os.path.join(os.getcwd(), os.path.expanduser(into)), folder_of(path)):
        raise Refusal("render: --into %s is in %s, and render writes no file there; nothing "
                      "written" % (into, _named(folder_of(path), folder_of(path))))
    if args.check or args.lint:
        return _render(args, path, out, err)
    home = records_of(os.path.dirname(os.path.abspath(path)), "render", write=True)
    if repair:
        with held(os.path.join(home, LOCK), WAIT, err):
            return _repair(args, path, home, out, err)
    with recover.hold(home, LOCK, WAIT, err, "render"):
        return _render(args, path, out, err, journal=recover.path_of(home))


def file_bytes(path):
    """The bytes of the file at `path` as it is on disk, 0 when there is none."""
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _render(args, path, out, err, journal=None):
    from . import render  # render imports nothing of this module; read late all the same
    from . import format2_prefs  # it imports this module
    folder = folder_of(path)
    problems = problems_of(path, folder, into=getattr(args, "into", None))
    if args.check or args.lint:
        # d55 R5: I6 and the preferences log's events, beside the ledger's own problems
        problems += format2_prefs.problems(path, "render")
    if problems:
        out.writelines(problem + "\n" for problem in problems)
        return 1
    text = read_text(path)
    state = adrlog.fold(folder)
    view = live_view(text, state)
    stale = 0
    if args.lint:
        # R6: an area past AREA_LIMIT bytes, a warning on stderr
        render.warn(err, ["the area %s of %s is %s B, past %s B" % (
            area, display(path), "{:,}".format(size), "{:,}".format(AREA_LIMIT))
            for area, size in area_sizes(state) if size > AREA_LIMIT])
    elif args.check:
        # R6, I5: the live view as rendered, a unified diff as for a block
        if text != view:
            name = display(path)
            out.writelines(difflib.unified_diff(text.splitlines(keepends=True),
                                                view.splitlines(keepends=True),
                                                name, name + " (rendered)"))
            stale = 1
    else:
        # d55 R5: PREFERENCES.md from its log, in the same write as DECISIONS.md
        prefs = format2_prefs.stale(path, "render", err)
        texts = [] if text == view else [(path, view)]
        if prefs is not None and not prefs[2]:
            texts.append(prefs[:2] + (True,))  # review r1 B1: in LF, as rendered
        if text == view:
            out.write("render: %s is fresh\n" % display(path))
        return _written(args, View(text, state), path, texts, prefs, out, err, journal=journal)
    code = render.render_block(args, View(text, state), path, out, err)
    return 1 if stale or code else code


def _written(args, ledger, path, texts, prefs, out, err, journal=None):
    """s4f2 R1: plain `render`'s writes, `texts` and the block, by one `commit_texts`, so
    a refused or failed block leaves no file written. The block's lines are held until
    then and follow the lines of `texts`, as they did when each had its own write."""
    from . import render
    sizes = [file_bytes(entry[0]) for entry in texts]  # review r1 F1: the file's bytes
    pending, held_out = list(texts), io.StringIO()

    def joined(writes):
        commit_texts(pending + list(writes), journal=journal)
        del pending[:]
    real = render.commit_texts
    render.commit_texts = joined
    try:
        code = render.render_block(args, ledger, path, held_out, err)
        if pending:
            commit_texts(pending, journal=journal)
    except Exception:
        out.write(held_out.getvalue())  # the lines printed before a refusal, as before
        raise
    finally:
        render.commit_texts = real
    for entry, before in zip(texts, sizes):
        after = file_bytes(entry[0])
        out.write("render: wrote %s: %d B to %d B, %+d B\n"
                  % (display(entry[0]), before, after, after - before))
    if prefs is not None and prefs[2]:
        out.write("render: %s is fresh\n" % display(prefs[0]))
    out.write(held_out.getvalue())
    if getattr(args, "scope", None) != "tree":
        render.gate_said(out, "render", list_gates(path, err, "render", preferences=True))
    return code


# R6: the bytes past which `render --lint` warns on an area of the live view
AREA_LIMIT = 4096


def area_sizes(state):
    """[(area, bytes of its part of the live view, heading included)]. s4f3 R1: each ADR in
    prose in force counts as the live view prints it, title and decision."""
    return [(area, len(area_part(area, prose).encode("utf-8")))
            for area, prose in view_areas(state)]


def _state(folder, verb):
    """The fold of `folder`, or a Refusal in `verb`'s voice naming the file it cannot read."""
    try:
        return adrlog.fold(folder)
    except (adrlog.Unreadable, adr.Malformed) as exc:
        raise Refusal("%s: %s; `agentik decisions render --check` lints the folder" % (verb, exc))


def _named(folder, path):
    """s4f1 R2: `path`, in or at the ADR folder `folder`, relative to the ledger's folder, as
    the refusals of `show`, `find` and `log` name it whatever the working directory."""
    return os.path.relpath(path, os.path.dirname(folder))


def _from_top(folder, path):
    """e3 R3, review r1 B1: `path` relative to the top of the checkout that holds the ADR
    folder `folder`, as `show N`'s archive lines and `find --log` name it from any working
    directory; relative to the ledger's folder outside a checkout."""
    from . import render  # render imports nothing of this module; read late all the same
    top = render._checkout_top(folder)
    return os.path.relpath(path, top) if top is not None else _named(folder, path)


def _read(folder, verb):
    """s4f1 R2: `_state` for `show`, `find` and `log`, the file a refusal names relative to
    the ledger's folder: `decisions/0011-decision.md`, never absolute or a bare name."""
    try:
        return adrlog.fold(folder)
    except adrlog.Unreadable as exc:
        name = _named(folder, exc.path)
        said = "%s:%d: %s" % (name, exc.line, exc.message) if exc.line is not None \
            else "%s: %s" % (name, exc.message)
    except adr.Malformed as exc:
        said = "%s:%d: %s" % (_named(folder, os.path.join(folder, exc.path or "")), exc.line,
                              exc.message)
    raise Refusal("%s: %s; `agentik decisions render --check` lints the folder" % (verb, said))


def _drafts(folder):
    """{N: Adr} of the drafts in `proposed/` that parse; the first by name keeps a number."""
    found = {}
    place = os.path.join(folder, DRAFTS)
    for name in sorted(os.listdir(place)) if os.path.isdir(place) else ():
        path = os.path.join(place, name)
        if not adrlog.ADR_FILE.match(name) or not os.path.isfile(path):
            continue
        try:
            with open(path, "rb") as handle:
                parsed = adr.parse(handle.read().decode("utf-8"))
        except (OSError, UnicodeDecodeError, adr.Malformed):
            continue
        found.setdefault(parsed.number, parsed)
    return found


def _pick_areas(state, asked, verb):
    """[area] of the live view that `asked` names: the one spelled exactly so; else each
    whose name folds to it, in the live view's order (review r1 F2); else a Refusal."""
    # a2 R3: an area of ADRs in prose alone among them
    names, wanted = [each[0] for each in view_areas(state)], asked.strip()
    found = [name for name in names if name == wanted] or \
        [name for name in names if name.casefold() == wanted.casefold()]
    if not found:
        # s4f1 R5: a name quoted in backticks, as lookup.pick_area quotes it
        raise Refusal("%s: no area `%s` is in force; the areas are %s"
                      % (verb, asked, ", ".join(names) or "none"))
    return found


def cmd_show(args, path, out, err):
    """R7: ADR N, `--full` its other sections; an area of the live view; bare, every area.
    a2 R3: an ADR in prose's decision, and the ADR that supersedes it."""
    folder = folder_of(path)
    if getattr(args, "json", False):
        return _show_json(args, path, folder, out)
    state = _read(folder, "show")
    if args.numbers and args.area is not None:
        raise Refusal("show: name ADR numbers or --area, not both")
    if args.full and not args.numbers:
        raise Refusal("show: --full goes with an ADR number")
    found = {each[0]: each for each in view_areas(state)}  # a2 R3: with ADRs in prose
    if args.area is not None:
        try:
            picked = _pick_areas(state, args.area, "show")
        except Refusal as exc:
            # d66 R3: an area in force wins; else a heading of the archive's legacy text
            _archive_utf8(folder, "show", (LEDGER_NAME,))
            out.write(legacy_area(folder, state, args.area, exc))
            return 0
        out.write("\n".join(area_part(*found[area]) for area in picked))
        return 0
    if not args.numbers:
        out.write("\n".join(area_part(*each) for each in found.values()))
        return 0
    drafts = _drafts(folder)
    lines = []
    for number in args.numbers:
        parsed = state.adrs.get(number)
        if parsed is not None:
            # s4f1 R2: a file with no log line has no status of its own
            status = state.status(number) if number in state.logged else UNLOGGED
        elif number in drafts:
            parsed, status = drafts[number], "proposed"
        else:
            _archive_utf8(folder, "show", (LEDGER_NAME, ANSWERED))
            held_ = archive_lines(folder, number)
            if not held_:
                raise Refusal(_no_adr(folder, number))
            # d66 R1: the archive's lines, which --full leaves as they are; e3 R3, review
            # r1 B1: each path relative to the checkout's top
            lines.append("%d is no ADR; the archive holds it:" % number)
            lines += ["%s:%d (%s): %s" % (_from_top(folder, name), line, where_, text)
                      for name, line, where_, text in held_]
            continue
        if status == "superseded" and number in state.superseded_by:
            # a2 R3: an ADR in prose names the ADR that supersedes it
            status = "superseded by ADR %d" % state.superseded_by[number]
        lines.append("ADR %d: %s (%s; %s)" % (number, parsed.title, parsed.area, status))
        if parsed.prose:
            lines.append(parsed.prose)  # a2 R3: an ADR in prose's decision
        if args.full:
            lines += ["", "## Context", parsed.sections["Context"], "",
                      "## Consequences", parsed.sections["Consequences"]]
            if number in state.converted and adr.COVERAGE in parsed.sections:
                # d67b R7: a converted ADR's coverage section, after its consequences; r1
                # B1: any other file prints as before
                lines += ["", "## %s" % adr.COVERAGE, parsed.sections[adr.COVERAGE]]
    out.write("\n".join(lines) + "\n")
    return 0


# c0 R1: `show --json`'s first key's value; a new key keeps version 1, a renamed or removed
# key or a changed meaning takes version 2 (design/adrs-json.md)
ADRS_SCHEMA = "agentik.decisions.adrs/1"
# c0 R1: the statuses of an ADR in force
IN_FORCE = ("accepted", "imported")


def _show_json(args, path, folder, out):
    """c0 R1: `show [N...] --json`: one JSON object of the ADR files in `folder`, or of
    those named, in number order: each one's front matter, its status as the fold reads it
    and whether it is in force; a refusal, with nothing on stdout, for a ledger whose lint
    fails, a number with no ADR file there, or `--area` or `--full` beside it."""
    for flag, given in (("--area", args.area is not None), ("--full", args.full)):
        if given:
            raise Refusal("show: --json goes with ADR numbers or none, not with %s" % flag)
    problems = problems_of(path, folder)
    if problems:
        raise Refusal("show: the ledger's lint reports %d problem%s; the first: %s; "
                      "`agentik decisions render --check` lists them"
                      % (len(problems), "" if len(problems) == 1 else "s", problems[0]))
    state = _read(folder, "show")
    for number in args.numbers:
        if number not in state.adrs:
            raise Refusal("show: no ADR %d is in %s/; --json reads the ADR files there, "
                          "never %s/ or %s/" % (number, FOLDER, DRAFTS, ARCHIVE))
    numbers = sorted(set(args.numbers)) if args.numbers else sorted(state.adrs)
    first = min((line for line, _event in state.released.values()), default=None)
    data = {"schema": ADRS_SCHEMA, "ok": True, "ledger": os.path.abspath(path),
            "released": None if first is None else "%s/%s:%d" % (FOLDER, adrlog.LOG, first),
            "adrs": [_adr_entry(number, state) for number in numbers]}
    out.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return 0


def _adr_entry(number, state):
    """c0 R1: ADR `number`'s entry in `show --json`; the lint holds a log line for it."""
    parsed, status = state.adrs[number], state.status(number)
    return {"adr": number, "title": parsed.title, "area": parsed.area, "status": status,
            "in_force": status in IN_FORCE, "date": parsed.date,
            "supersedes": list(parsed.supersedes),
            "superseded_by": state.superseded_by.get(number)}


# s4f1 R2: `show N`'s status of an ADR file with no log line
UNLOGGED = "no log line"


def _no_adr(folder, number, verb="show"):
    """`show`'s refusal of a number nothing holds; d66 R1: the archive, where there is one,
    named as a third place read. e3 R1: `log N`'s too, in its voice."""
    if os.path.isdir(os.path.join(folder, ARCHIVE)):
        return "%s: no ADR %d is in %s, its %s/ or its %s/" % (
            verb, number, _named(folder, folder), DRAFTS, ARCHIVE)
    return "%s: no ADR %d is in %s or its %s/" % (verb, number, _named(folder, folder), DRAFTS)


def file_lines(path):
    """r1 B1: (text, lines, on) of `path`: its text as `read_text` gives it, CRLF and a bare
    CR made LF; its lines split at LF alone, as `find --log` counts them, a trailing CR
    aside; and for each line `str.splitlines` gives of that text, the 0-based index of the
    file's line it lies on. None where the file cannot be read as UTF-8."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    pieces, on = raw.split("\n"), []
    for i, piece in enumerate(pieces):
        last = i == len(pieces) - 1
        if not last and piece.endswith("\r"):
            piece = piece[:-1]  # a CRLF's CR, which a text-mode read drops
        piece = piece.replace("\r", "\n")  # a bare CR, which a text-mode read makes LF
        on += [i] * len(piece.splitlines() if last else (piece + "\n").splitlines())
    return (raw.replace("\r\n", "\n").replace("\r", "\n"),
            [piece.rstrip("\r") for piece in pieces], on)


def _archive_utf8(folder, verb, names):
    """c4 R5: a Refusal in `verb`'s voice naming the first file of `names` in `archive/`
    that is there and is not UTF-8, so a reader never takes it as holding nothing."""
    for name in names:
        found = os.path.join(folder, ARCHIVE, name)
        try:
            with open(found, "rb") as handle:
                handle.read().decode("utf-8")
        except OSError:
            continue  # a file not there holds nothing; the lint names the rest
        except UnicodeDecodeError as exc:
            raise Refusal("%s: %s: not UTF-8 (%s)" % (verb, _named(folder, found), exc))


def archived_ledger(folder):
    """d66: (path, Ledger, lines, on) of the format-1 ledger in `archive/`, as
    `ledger.parse` reads it, and its lines as `file_lines` gives them; None where the file
    is missing or unreadable, which the lint reports."""
    found = os.path.join(folder, ARCHIVE, LEDGER_NAME)
    read = file_lines(found)
    if read is None:
        return None
    text, lines, on = read
    return found, parse_ledger(text, display(found)), lines, on


def archive_lines(folder, number):
    """d66 R1: [(path, line, where, text)] of each place the archive holds `number`: the
    archived ledger's numbered lines above its legacy marker, `where` their section; its
    lines below the marker that start `N. `, `legacy`; and the lines of `answered.md` that
    start `- N. `, `Answered`. r1 B1: each line and text is the file's, split at LF alone,
    as `find --log` prints it."""
    from . import migrate  # migrate imports this module
    found = []
    archived = archived_ledger(folder)
    if archived is not None:
        name, parsed, lines, on = archived
        for entry in parsed.entries:
            if entry.number == number:
                where_ = entry.section or HEADING.match(entry.heads[0]).group(2)
                at = on[entry.line - 1]
                found.append((name, at + 1, where_, lines[at]))
        marker, below = parsed.legacy or (0, [])
        inner = fenced(below)
        for i, line in enumerate(below):
            # s4f1 R5: a line inside a code fence, or numbered `07. `, is not entry 7
            numbered = None if i in inner else migrate.NUMBERED.match(line)
            at = on[marker + i]
            if numbered and numbered.group(1) == str(number) and \
                    (name, at + 1, "legacy", lines[at]) not in found:
                found.append((name, at + 1, "legacy", lines[at]))
    answered = os.path.join(folder, ARCHIVE, ANSWERED)
    read = file_lines(answered)
    for line_number, line in enumerate(read[1] if read is not None else [], 1):
        numbered = questions.ANSWERED_LINE.match(line)
        if numbered and int(numbered.group(1)) == number:
            found.append((answered, line_number, "Answered", line))
    return found


def legacy_of(folder):
    """d66 R3, R4: (Ledger, {index: N.K}, on) of the archived ledger, the headings of its
    legacy text shaped like `N.K`, as d64's `migrate.shaped_at` finds them, and `on` as
    `file_lines` gives it; None where the archive holds no legacy text."""
    from . import migrate  # migrate imports this module
    archived = archived_ledger(folder)
    if archived is None or archived[1].legacy is None:
        return None
    return archived[1], migrate.shaped_at(archived[1].legacy[1]), archived[3]


def fenced(lines):
    """s4f1 R5: the indexes of `lines` inside a code fence, its fence lines included; a
    fence left open runs to the end. The fence is d64's `migrate.FENCE`, as `shaped_at`
    reads it."""
    from . import migrate  # migrate imports this module
    inner, fence = set(), None
    for i, line in enumerate(lines):
        opens = migrate.FENCE.match(line)
        if fence is not None:
            inner.add(i)
            if opens and opens.group(1)[0] == fence[0] and len(opens.group(1)) >= len(fence):
                fence = None
        elif opens:
            inner.add(i)
            fence = opens.group(1)
    return inner


def unfenced(parsed):
    """s4f1 R5: the archived Ledger `parsed` with each heading line of its legacy text that
    lies in a code fence indented by four blanks, so `lookup`'s readers take it as text."""
    marker, below = parsed.legacy
    inner = fenced(below)
    return parsed._replace(legacy=(marker, [
        "    " + line if i in inner and HEADING.match(line.rstrip()) else line
        for i, line in enumerate(below)]))


# s4f1 R5: the word `show` and `find` print before a legacy heading shaped like `N.K`
LEGACY = "legacy "


def marked(line):
    """d66 R3, R4: a heading line with `legacy` and a blank before its text."""
    head = HEADING.match(line.rstrip())
    return line[:head.start(2)] + "legacy " + line[head.start(2):]


def legacy_area(folder, state, asked, refusal):
    """d66 R3: the heading of the archive's legacy text that `asked` names, by
    `lookup.pick_area`'s rule among those headings alone, and the text under it as
    `lookup.legacy_text` gives it, each heading shaped like `N.K` marked. With no legacy
    heading, `refusal`, the area in force's own, stands."""
    found = legacy_of(folder)
    # s4f1 R5: a heading inside a code fence is text, never a heading
    headings = lookup.legacy_areas(unfenced(found[0])) if found is not None else []
    if not headings or not asked.strip():
        raise refusal
    parsed, shaped, _on = found
    # s4f1 R5: an area in force wins over a legacy heading; review r1 B2: only by its exact
    # name, a leading "The " left out, so a prefix picks among the legacy headings alone;
    # a3 F2: an area of ADRs in prose is in force too, as `view_areas` lists it
    live = {each[0]: each for each in view_areas(state)}
    want = " ".join(asked.split()).lower()
    wants = (want, want[4:]) if want.startswith("the ") and want[4:] else (want,)
    own = [name for name in live
           if any(w in lookup.area_keys(Area(name, (), 0)) for w in wants)]
    if own:
        return area_part(*live[own[0]])
    pool = parsed._replace(areas=[heading for heading, _level in headings])
    area = lookup.pick_area(pool, asked, "show", legacy=False, absent=True)
    rest = asked.strip()[len(LEGACY):].strip()
    if area is None and asked.strip().lower().startswith(LEGACY) and rest:
        # s4f1 R5: the form `show` prints, `legacy 02.1 Old`, names the heading `02.1 Old`
        area = lookup.pick_area(pool, rest, "show", legacy=False, absent=True)
    if area is None:
        raise Refusal("show: no area `%s` is in force or in the archive's legacy text; the "
                      "areas are %s; the legacy headings are %s"
                      % (asked, ", ".join(live) or "none",
                         ", ".join(heading.name for heading, _level in headings)))
    level = dict((heading.line, level) for heading, level in headings)[area.line]
    marker, below = parsed.legacy
    inner = fenced(below)
    start = area.line - marker - 1
    stop = next((i for i in range(start + 1, len(below)) if i not in inner
                 and HEADING.match(below[i].rstrip())
                 and len(HEADING.match(below[i].rstrip()).group(1)) <= level), len(below))
    lines = "\n".join(line.rstrip() for line in below[start:stop]).rstrip("\n").split("\n")
    return "\n".join(marked(line) if start + i in shaped else line
                     for i, line in enumerate(lines)) + "\n"


def inside(path, folder):
    """s4f1 R3: True when `path`, its links and `..` resolved, lies in `folder`. Review r1 B1:
    the folder is known by its (st_dev, st_ino), so another letter case on a file system
    that folds case names it too."""
    try:
        top = os.stat(folder)
    except OSError:
        return False
    here = os.path.realpath(path)
    while True:
        try:
            if os.path.samestat(os.stat(here), top):
                return True
        except OSError:
            pass
        up = os.path.dirname(here)
        if up == here:
            return False
        here = up


def _files(folder):
    """R8: every regular file of `folder`, then of its `proposed/` and `archive/`, by name;
    r1 N1: in `archive/`, no name that starts with `.`, as the lint passes over it. s4f1 R3:
    no link that leads out of `folder`."""
    archive = os.path.join(folder, ARCHIVE)
    for place in (folder, os.path.join(folder, DRAFTS), archive):
        for name in sorted(os.listdir(place)) if os.path.isdir(place) else ():
            path = os.path.join(place, name)
            if os.path.isfile(path) and not (place == archive and name.startswith(".")) \
                    and inside(path, folder):
                yield path


def cmd_find(args, path, out, err):
    """a2 R3: each ADR in prose in force whose decision or title holds the word, as `N
    (area) title`; `--log` every line of the folder's files that holds it."""
    word = args.word.strip().lower()
    if not word:
        raise Refusal("find: name a word")
    folder = folder_of(path)
    if args.in_log:
        for found in _files(folder):
            try:
                with open(found, "rb") as handle:
                    text = handle.read().decode("utf-8", "replace")
            except OSError:
                continue
            for number, line in enumerate(text.split("\n"), 1):
                line = line.rstrip("\r")
                if word in line.lower():
                    # e3 R3, review r1 B1: relative to the checkout's top, from any folder
                    out.write("%s:%d: %s\n" % (_from_top(folder, found), number, line))
        return 0
    state = _read(folder, "find")
    _archive_utf8(folder, "find", (LEDGER_NAME,))
    found = []
    for number, parsed in adrlog.in_prose(state):
        if word in parsed.prose.lower() or word in parsed.title.lower():
            found.append(((number,), "%d (%s) %s\n" % (number, parsed.area, parsed.title)))
    out.writelines(line for _key, line in sorted(found))
    out.writelines(legacy_found(folder, word))
    return 0


def legacy_found(folder, word):
    """d66 R4: `L<line> <heading> (legacy)` for each block of the archive's legacy text that
    holds `word`, as format 1's `find` prints it, the line the archive file's; a heading
    shaped like `N.K` with `legacy` and a blank before it. r1 B1: the line split at LF
    alone, as `find --log` counts it. s4f3 R5: first, `L<line> <title> (legacy)` for each
    line of the archived ledger with no number that holds `word`, a superseded line among
    them, as format 1's `find` read it before the import."""
    said = unnumbered_found(folder, word)
    found = legacy_of(folder)
    if found is None:
        return said
    parsed, shaped, on = found
    marker = parsed.legacy[0]
    parsed = unfenced(parsed)  # s4f1 R5: a heading inside a code fence is text
    heads = {heading.line for heading, _level in lookup.legacy_areas(parsed)}
    under = None
    for line, heading, text in lookup.legacy_blocks(parsed):
        under = line if line in heads else under
        if word in text.lower():
            name = "legacy " + heading if under is not None and \
                under - marker - 1 in shaped else heading
            said.append("L%d %s (legacy)\n" % (on[line - 1] + 1, name))
    return said


def unnumbered_found(folder, word):
    """s4f3 R5: `L<line> <title> (legacy)` for each entry with no number of the archived
    ledger whose text holds `word`, the line the archive file's, as `archive_lines` counts
    it."""
    archived = archived_ledger(folder)
    if archived is None:
        return []
    _name, parsed, _lines, on = archived
    return ["L%d %s (legacy)\n" % (on[entry.line - 1] + 1, entry.title)
            for entry in parsed.entries if entry.number is None and word in entry.body.lower()]


def event_line(event, state):
    """R9: `<date> <event> ADR N Title: adds 9.1; removes 3.1, 3.2`; d62 R7: `<date>
    milestone-open M <title>` and `<date> milestone-accept M <source>; log <N>`. a2 R4:
    `supersedes 12, 7` after them, where the line has the key."""
    if event["event"] == "milestone-open":
        return "%s milestone-open %d %s" % (event["date"], event["milestone"], event["title"])
    if event["event"] == "milestone-accept":
        return "%s milestone-accept %d %s; log %d" % (event["date"], event["milestone"],
                                                      event["source"], event["log"])
    if event["event"] == adrlog.MIGRATE:
        # d65 R5: the import's line
        return "%s migrate: archive %s; next free number %d" % (
            event["date"], ", ".join(event[adrlog.ARCHIVE]), event["next"])
    number = event["adr"]
    parsed = state.adrs.get(number)
    parts = (["adds " + ", ".join(event["adds"])] if event.get("adds") else []) + \
        (["removes " + ", ".join(event["retires"])] if event.get("retires") else []) + \
        (["supersedes " + _adr_numbers(event[adrlog.SUPERSEDES])]
         if event.get(adrlog.SUPERSEDES) else [])
    line = "%s %s ADR %d %s" % (event["date"], event["event"], number,
                                parsed.title if parsed is not None else "(no file)")
    return line + (": " + "; ".join(parts) if parts else "")


def by_date(events):
    """s4f1 R2: `events` by date, oldest first, and in file order within a date. Review r1
    N2: by the calendar date; an event whose date is no calendar date `YYYY-MM-DD` comes
    after the dated ones, in file order."""
    return sorted(events, key=calendar_key)


CALENDAR = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")


def calendar_key(event):
    """review r1 N2: (0, its date) for an event whose date is a calendar date, else (1,)."""
    date = event.get("date")
    if isinstance(date, str) and CALENDAR.match(date):
        try:
            return (0, datetime.date.fromisoformat(date))
        except ValueError:
            pass
    return (1,)


def _adr_numbers(numbers):
    """a2 R4: ADR numbers as `12, 7`, in the order given."""
    return ", ".join(str(number) for number in numbers)


def _names(event, number):
    """True when `event` is ADR `number`'s, or names an id `N.K` of it in `adds` or
    `retires`, as a log line written before 0.52.0 may. a2 R4: or supersedes ADR
    `number`."""
    prefix = "%d." % number
    return event["adr"] == number or number in event.get(adrlog.SUPERSEDES, ()) or any(
        ident.startswith(prefix) for ident in event.get("adds", []) + event.get("retires", []))


def _context(event, state):
    parsed = state.adrs.get(event["adr"])
    text = parsed.sections["Context"] if parsed is not None else "(no file)"
    return ["  " + line if line else "" for line in text.split("\n")]


def cmd_log(args, path, out, err):
    """R9: the log's events, oldest first; those naming ADR N; an area's ADRs. d62 R7:
    the milestone lines print in the first form alone; c1 R4: `--milestone` left."""
    folder = folder_of(path)
    state = _read(folder, "log")
    target, area = args.target, args.area
    if target is not None and area is not None:
        raise Refusal("log: name N or --area, not both")
    # d62 R2: `log N` and `log --area` read the ADR events alone; s4f1 R2: by
    # date, then in file order within a date
    events = by_date(event for _line, event in adrlog.adr_events(state.events))
    lines = []
    if area is not None:
        numbers = {n for n, parsed in state.adrs.items()
                   if parsed.area.casefold() == area.strip().casefold()}
        if not numbers:
            # e3 R2: a value quoted as `quoted` quotes it; review r1 N3: stripped, as the
            # match reads it
            raise Refusal("log: no ADR in %s has the area %s" % (_named(folder, folder),
                                                                  quoted(area.strip())))
        lines = [event_line(e, state) for e in events if e["adr"] in numbers]
    elif target is None:
        lines = [event_line(e, state) for e in by_date(state.events)]
    elif adrlog.WHOLE_ADR.match(target.strip()):
        number = int(target)
        # s4f1 R2: a number whose file is gone is refused, as `show N` refuses it; e3 R1:
        # the archive named, as `show N` names it
        if number not in state.adrs and number not in _drafts(folder):
            _archived(folder, number)
            raise Refusal(_no_adr(folder, number, "log"))
        lines = [event_line(e, state) for e in events if _names(e, number)]
    else:
        raise Refusal("log: %s is no ADR number N" % quoted(target))
    out.writelines(line + "\n" for line in lines)
    return 0


def quoted(value):
    """e3 R2: `value` between backticks, as the read verbs quote a name; review r1 N2: a
    value that holds a backtick or a control character as `%r` shows it, so it stays one
    unambiguous line."""
    if "`" in value or any(unicodedata.category(ch) == "Cc" for ch in value):
        return repr(value)
    return "`%s`" % value


def _archived(folder, number):
    """e3 R1: a Refusal of `log` for a number the archive holds, naming the archive and the
    `show` that prints its lines; review r1 N1: for `log N` and `log N.K` alike."""
    _archive_utf8(folder, "log", (LEDGER_NAME, ANSWERED))
    if archive_lines(folder, number):
        raise Refusal("log: no ADR %d is in %s or its %s/; %s/ holds it, and `agentik "
                      "decisions show %d` prints its lines" % (
                          number, _named(folder, folder), DRAFTS,
                          _named(folder, os.path.join(folder, ARCHIVE)), number))


def doctor_line(path, cwd=None):
    """R10: doctor's ledger check on a format-2 ledger: ok with its count of ADRs, or fail
    with the lint's first problem."""
    folder = folder_of(path)
    try:
        problems = problems_of(path, folder, cwd)
    except Refusal as exc:
        return "fail", str(exc)
    if problems:
        return "fail", "%s: %s" % (display(path, cwd), problems[0])
    state = adrlog.fold(folder)
    return "ok", "%s: format 2: %d ADRs" % (display(path, cwd), len(state.adrs))


# d48: the verbs that write the decision log: `propose`, `accept` and `reject`; `init
# --format 2` is init.py's. Each writes under `.new.lock`, every text staged first and
# written by one `commit_texts`.
ANSWERED = "answered.md"
UNION = "%s/%s merge=union" % (FOLDER, adrlog.LOG)
LEADING = re.compile(r"^([0-9]+)")
BRANCH = "main"
SLUG_MAX = 40
BYTES_MAX = 4096
ROW_CODE = "bare row code"
PLACEHOLDER = ("Replace this line with one line a statement, `- %d.1 sentence` holding one "
               "RFC 2119 keyword, or `- retires A.B`.")
# s4f6 R1: propose's placeholder; c3 R1: a draft that still holds either one is refused
PROSE_PLACEHOLDER = ("Replace this line with the decision in prose, one paragraph that "
                     "holds no statement.")
SKELETON = ("---\nadr: %d\ntitle: %s\nstatus: proposed\narea: %s\ndate: %s\n---\n"
            "# ADR %d: %s\n\n## Context\n\n## Decision\n%s\n\n## Consequences\n")


def gate_targets(path, verb=None):
    """R8: what a format-2 ledger's writes gate: the live view, the log, the answered
    lines, the ADRs that left draft and the archive, the last two as patterns. b3 R1: with
    `verb`, also PREFERENCES.md and its log in the records folder, whether or not they
    exist yet; none of the two where the records are unset or cannot be resolved."""
    folder = folder_of(path)
    targets = [os.path.abspath(path), os.path.join(folder, adrlog.LOG),
               os.path.join(folder, ANSWERED), os.path.join(folder, "[0-9]*.md"),
               os.path.join(folder, ARCHIVE, "*")]
    home = _preferences_home(path, verb) if verb else None
    if home is not None:
        from .format2_prefs import paths  # format2_prefs imports this module
        targets.extend(paths(home))
    return targets


def _preferences_home(path, verb):
    """b3 R1: the folder of PREFERENCES.md, or None where the records are unset or their
    key cannot be resolved; the verb's own read refuses that case, never the gate list."""
    from .format2_prefs import home_of
    try:
        return home_of(path, verb)
    except Refusal:
        return None


def list_gates(path, err, verb, preferences=False):
    """R8: [(target, list or None)] of `gate_targets`, each through `render.list_gate`, the
    folder layer's relative to the ledger's folder. b3 R1: `preferences`, for `render`,
    `accept` and `prefer`, adds the two preference files, the folder layer's relative to
    the records folder."""
    from . import render
    base = os.path.dirname(os.path.abspath(path))
    listed = [(target, render.list_gate(target, err, verb, base=base))
              for target in gate_targets(path)]
    home = _preferences_home(path, verb) if preferences else None
    if home is not None:
        from .format2_prefs import paths  # format2_prefs imports this module
        listed.extend((target, render.list_gate(target, err, verb, base=home))
                      for target in paths(home))
    return listed


def next_number(path):
    """R2: 1 past the highest number taken: the leading number of each file in `decisions/`,
    its `proposed/` and its `archive/`; each `adr` of the log; the question file's `## N.`
    headings and its Answered `- N. ` lines; the `- N. ` lines of `decisions/answered.md`;
    d65 R5: never below the `next` of the log's `migrate` line.
    e2 R3: a heading's or a `- N. ` line's number is measured before it is converted, as
    `questions.parse` measures it: one longer than `migrate.MAX_DIGITS` is a refusal that
    names its line.
    The caller holds the write lock."""
    from .ask import QUESTION
    from .migrate import MAX_DIGITS  # migrate imports this module

    def taken(name, rows):
        for n, m, what in rows:
            if len(m.group(1)) > MAX_DIGITS:
                raise Refusal("%s:%d: %s number has %d digits, more than the %d a number of "
                              "the ledger can hold; nothing written"
                              % (display(name), n, what, len(m.group(1)), MAX_DIGITS))
        return [int(m.group(1)) for _n, m, _what in rows]
    folder = folder_of(path)
    numbers = []
    for place in (folder, os.path.join(folder, DRAFTS), os.path.join(folder, ARCHIVE)):
        for name in os.listdir(place) if os.path.isdir(place) else ():
            match = LEADING.match(name)
            if match:
                numbers.append(int(match.group(1)))
    try:
        events = adrlog.read(os.path.join(folder, adrlog.LOG))
        numbers += [event["adr"] for _line, event in adrlog.adr_events(events)]
        # d65 R5: the `migrate` line's next free number, less one
        numbers += [event["next"] - 1 for event in events if event["event"] == adrlog.MIGRATE]
    except adrlog.Unreadable as exc:
        raise Refusal("%s; `agentik decisions render --check` lints the folder" % exc)
    home = records_of(os.path.dirname(os.path.abspath(path)), "propose")
    asked = os.path.join(home, questions.NAME) if home is not None else None
    if asked is not None and os.path.isfile(asked):
        text = read_text(asked)
        rows = [(n, m, "a question heading's")
                for n, m in enumerate(map(QUESTION.match, text.splitlines()), 1) if m]
        rows += [(n, m, "an Answered line's")
                 for n, m in ((n, questions.ANSWERED_LINE.match(line))
                              for n, line in questions.parse(text).answered) if m]
        numbers += taken(asked, rows)
    answered = os.path.join(folder, ANSWERED)
    if os.path.isfile(answered):
        numbers += taken(answered, [
            (n, m, "an answered line's") for n, m in enumerate(
                map(questions.ANSWERED_LINE.match, read_text(answered).splitlines()), 1) if m])
    return max(numbers, default=0) + 1


def main_tree_only(path, verb):
    """R4: a Refusal, in one sentence naming both, unless the ledger's checkout is the main
    working tree on the branch its front matter's `branch:` names (`main` by default).
    Outside git, no check."""
    folder = os.path.dirname(os.path.abspath(path))
    try:
        code, said = bounded(["git", "rev-parse", "--is-inside-work-tree", "--git-dir",
                              "--git-common-dir"], GIT_TIMEOUT, cwd=folder)
        lines = said.splitlines()
        if code != 0 or len(lines) < 3 or lines[0].strip() != "true":
            return
        code, head = bounded(["git", "symbolic-ref", "-q", "HEAD"], GIT_TIMEOUT, cwd=folder)
    except subprocess.TimeoutExpired:
        raise Refusal("%s: git did not say within %d s which checkout holds %s; nothing "
                      "written" % (verb, GIT_TIMEOUT, display(path)))
    except OSError:
        return
    linked = os.path.realpath(os.path.join(folder, lines[1].strip())) != \
        os.path.realpath(os.path.join(folder, lines[2].strip()))
    # The full ref, since `--short` says `heads/main` when a tag is named `main` (review 1 F2).
    branch = head.strip() if code == 0 and head.strip() else None
    if branch and branch.startswith("refs/heads/"):
        branch = branch[len("refs/heads/"):]
    want = front_value(read_text(path), "branch") or BRANCH
    if linked or branch != want:
        raise Refusal("%s: this checkout is %s %s, and %s runs only in the main working tree "
                      "on branch %s; nothing written" % (
                          verb, "a linked worktree" if linked else "the main working tree",
                          "on branch %s" % branch if branch else "with a detached HEAD",
                          verb, want))


def one_line(value, verb, flag):
    """`value` with each run of blanks one space; a Refusal when it is empty."""
    found = " ".join((value or "").split())
    if not found:
        raise Refusal("%s: %s names it on one line; nothing written" % (verb, flag))
    return found


def slug(title):
    """R3: the title's runs of ASCII letters and digits, lower case, joined by `-`, cut to
    SLUG_MAX characters; `draft` when none is left."""
    found = "-".join(re.findall(r"[a-z0-9]+", title.lower()))
    return found[:SLUG_MAX].strip("-") or "draft"


def _lock(path, verb, err):
    """The write lock, `.new.lock` in the records folder, as `new` and `render` take it;
    qa3 R3 refuses when `.new.journal` is present."""
    home = records_of(os.path.dirname(os.path.abspath(path)), verb, write=True)
    return recover.hold(home, LOCK, WAIT, err, verb)


def _journal(path, verb):
    """qa3 R1: `<records>/.new.journal`, beside the records folder's `.new.lock`."""
    return recover.path_of(records_of(os.path.dirname(os.path.abspath(path)), verb, write=True))


def _warn_unlink(verb, err):
    """qa3 R2: the `_unlink` warning handler passed to `commit_texts` for a draft removal."""
    return lambda draft, exc: err.write(
        "%s: warning: %s is still there (%s); delete it by hand\n"
        % (verb, display(draft), exc.strerror))


def cmd_propose(args, path, out, err):
    """R3: a draft ADR in `decisions/proposed/` under R2's number; `--renumber N` gives
    draft N R2's number."""
    named = preference_keys(args)
    if args.renumber is not None:
        if args.title is not None or args.area is not None:
            raise Refusal("propose: --renumber takes no --title or --area; nothing written")
        if named:
            raise Refusal("propose: --renumber takes no --drawn-from or --departs-from; "
                          "nothing written")
        return _renumber(args.renumber, path, out, err)
    if args.title is None or args.area is None:
        raise Refusal("propose: a draft needs --title and --area; nothing written")
    title = one_line(args.title, "propose", "--title")
    area = one_line(args.area, "propose", "--area")
    place = os.path.join(folder_of(path), DRAFTS)
    with _lock(path, "propose", err):
        number = next_number(path)
        draft = os.path.join(place, "%04d-%s.md" % (number, slug(title)))
        from .ask import today
        # c3 R1: a decision is prose
        text = with_after_source(SKELETON % (number, title, area, today(), number, title,
                                             PROSE_PLACEHOLDER), named)
        os.makedirs(place, exist_ok=True)
        commit_texts([(draft, text)], journal=_journal(path, "propose"))
    out.write("propose: wrote %s, draft ADR %d; its number is provisional until `accept` or "
              "`reject` logs it\n" % (display(draft), number))
    return 0


def preference_keys(args):
    """d56 R4: [(key, value)] of propose's --drawn-from and --departs-from, each value the
    identifiers given, in order, joined by a comma and a space; a Refusal for one that is
    not P<n>, user:P<n> or tree:P<n>."""
    pairs = []
    for (key, name) in adr.PREFERENCE_KEYS:
        # s4f2 R8: each identifier once, in the order first given
        given = list(dict.fromkeys(getattr(args, name, None) or ()))
        bad = [ident for ident in given if not adr.PREFERENCE_ID.match(ident)]
        if bad:
            raise Refusal("propose: --%s %s is not P<n>, user:P<n> or tree:P<n>; nothing "
                          "written" % (key, bad[0]))
        if given:
            pairs.append((key, ", ".join(given)))
    return pairs


def with_after_source(text, pairs):
    """d56 R4: `text` with a `key: value` line for each of `pairs` after its front matter's
    `source:` line where it has one, else last in the front matter."""
    if not pairs:
        return text
    lines = adr._lines(text)
    close = next(i for i in range(1, len(lines)) if adr._bare(lines[i]) == adr.FENCE)
    ending = lines[0][len(lines[0].rstrip("\r\n")):] or "\n"
    at = next((i + 1 for i in range(1, close) if lines[i].startswith("source:")), close)
    lines[at:at] = ["%s: %s%s" % (key, value, ending) for key, value in pairs]
    return "".join(lines)


def preference_warnings(path, items, verb):
    """d56 R4: one warning for each identifier of `drawn-from` or `departs-from` of the
    parsed ADRs `items` [(N, Adr)] that is not in force in its file; the files above are
    read only when an ADR names one, and nothing is refused for it."""
    named = [(number, key, ident) for number, parsed in items
             for key, name in adr.PREFERENCE_KEYS for ident in getattr(parsed, name)]
    if not named:
        return []
    from . import format2_prefs
    try:
        home = format2_prefs.home_of(path, verb)
        log = format2_prefs.paths(home)[1] if home is not None else None
        events = format2_prefs.events_of(log, verb, "") if log is not None else []
        reach = any(":" in ident for _n, _key, ident in named)
        hierarchy = format2_prefs.Hierarchy(path, events, verb, reach)
    except Refusal as exc:
        return [format2_prefs._bare(str(exc), verb)]
    return hierarchy.notes + ["ADR %d's %s names %s, which is not in force in its file."
                              % (number, key, ident) for number, key, ident in named
                              if hierarchy.get(ident) is None]


def _draft_of(folder, number, verb):
    """The path of draft `number` in `proposed/`, by the file's leading number; a Refusal
    when there is none or more than one."""
    place = os.path.join(folder, DRAFTS)
    found = [os.path.join(place, name) for name in sorted(os.listdir(place))
             if adrlog.ADR_FILE.match(name) and int(LEADING.match(name).group(1)) == number
             and os.path.isfile(os.path.join(place, name))] if os.path.isdir(place) else []
    if len(found) > 1:
        raise Refusal("%s: %d drafts hold ADR %d (%s); nothing written" % (
            verb, len(found), number, ", ".join(display(f) for f in found)))
    return found[0] if found else None


def _bytes_text(path):
    try:
        with open(path, "rb") as handle:
            return handle.read().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise Refusal("%s: unreadable: %s" % (display(path), exc))


def _renumber(number, path, out, err):
    """R3: draft `number` moved to R2's number: its file's name, `adr:`, the title line
    and each `N.K` its `## Decision` adds."""
    verb = "propose --renumber"
    main_tree_only(path, verb)
    folder = folder_of(path)
    with _lock(path, "propose", err):
        draft = _draft_of(folder, number, verb)
        if draft is None:
            raise Refusal("%s: no draft ADR %d is in %s; nothing written"
                          % (verb, number, display(os.path.join(folder, DRAFTS))))
        held = _bytes_text(draft)
        if _holds_coverage(held):
            # d67a r1 N3: a conversion draft keeps its imported ADR's number
            raise Refusal("%s: draft ADR %d holds a `## %s` section, and a conversion draft "
                          "keeps the number of the ADR it converts; nothing written"
                          % (verb, number, adr.COVERAGE))
        key = front_value(held, "adr")
        if key is None or not adr.NUMBER.match(key) or int(key) != number:
            # s4f2 R2: a key that does not parse, or names another ADR, is never rewritten
            raise Refusal("%s: the draft %s holds `adr: %s`, and its name holds ADR %d; "
                          "make them agree first; nothing written"
                          % (verb, display(draft), key or "", number))
        new = next_number(path)
        text = renumbered(held, number, new)
        name = os.path.basename(draft)
        moved = os.path.join(os.path.dirname(draft), "%04d%s" % (new, name[len(
            LEADING.match(name).group(1)):]))
        commit_texts([(moved, text)], journal=_journal(path, "propose"), removes=[draft],
                     on_remove_error=_warn_unlink("propose", err))
    out.write("propose: draft ADR %d is now ADR %d, at %s\n" % (number, new, display(moved)))
    return 0


def _holds_coverage(text):
    """d67a r1 N3: whether `text` has a `## Coverage` heading outside a code fence, read
    as `adr.parse` reads headings, so a draft that does not parse is judged too."""
    fenced = False
    for line in adr._lines(text):
        bare = adr._bare(line)
        if adr.CODE_FENCE.match(bare):
            fenced = not fenced
        elif not fenced:
            match = adr.HEADING.match(bare)
            if match and match.group(1) == adr.COVERAGE:
                return True
    return False


def _unlink(draft, verb, err):
    """Remove the draft whose copy is written; a failure is one warning, since every other
    file is written by then and the lint names the copy left in `proposed/`."""
    try:
        os.remove(draft)
    except OSError as exc:
        err.write("%s: warning: %s is still there (%s); delete it by hand\n"
                  % (verb, display(draft), exc.strerror))


def renumbered(text, old, new):
    """`text` with `adr: old` as `adr: new`, the title line `# ADR old:` as `# ADR new:`,
    and propose's old placeholder naming the new number; every other byte kept. The title line
    is the first non-blank line after the front matter, as `adr.parse` reads it."""
    lines = adr._lines(text)
    key = re.compile(r"^adr:[ \t]*%d[ \t]*(\r?\n)?$" % old)
    heading = re.compile(r"^# ADR %d:" % old)
    fence, decision, titled = 0, False, False
    hint = PLACEHOLDER % old  # s4f2 R2: propose's placeholder names the new number too
    for index, line in enumerate(lines):
        bare = line.rstrip("\r\n")
        if fence < 2:
            fence += bare == adr.FENCE
            if key.match(line):
                lines[index] = "adr: %d%s" % (new, line[len(bare):])
            continue
        if not titled and line.strip():
            titled = True
            if heading.match(line):
                lines[index] = "# ADR %d:%s" % (new, line[len("# ADR %d:" % old):])
                continue
        if adr.HEADING.match(bare):
            decision = bare.strip() == "## Decision"
        elif decision and bare == hint:
            lines[index] = PLACEHOLDER % new + line[len(bare):]
    return "".join(lines)


def with_keys(text, pairs):
    """`text` with each front-matter `key: value` of `pairs` set, a key it lacks added
    before the closing `---`; every other byte kept."""
    lines = adr._lines(text)
    close = next(i for i in range(1, len(lines)) if adr._bare(lines[i]) == adr.FENCE)
    ending = lines[0][len(lines[0].rstrip("\r\n")):] or "\n"
    for key, value in pairs:
        at = next((i for i in range(1, close) if lines[i].startswith(key + ":")), None)
        if at is None:
            lines.insert(close, "%s: %s%s" % (key, value, ending))
            close += 1
        else:
            lines[at] = "%s: %s%s" % (key, value, lines[at][len(lines[at].rstrip("\r\n")):])
    return "".join(lines)


def vocabulary(path):
    """The session-code rules of the repo's vocabulary file, as `new` loads them; they
    warn and never refuse (R6)."""
    from . import vocab
    found = vocab.discover_vocabulary(os.path.dirname(os.path.abspath(path)))
    rules = vocab.load_vocabulary(found) if found else []
    return [r for r in rules if r[1] == ROW_CODE]


def session_codes(text, codes):
    """R6: `session code X unexpanded` for each session code in `text`, code spans and
    quoted text set aside, as `new` scans a part."""
    from . import vocab
    bare = vocab.QUOTED_SPAN.sub(" ", vocab.CODE_SPAN.sub(" ", text or ""))
    return ["session code %s unexpanded" % m.group(0)
            for pattern, _label, _fix, _exceptions in codes for m in pattern.finditer(bare)]


def named_twice(numbers):
    """One refusal sentence for each ADR number that `numbers` names more than once."""
    numbers = list(numbers)
    return ["ADR %d is named twice in the batch." % n for n in dict.fromkeys(numbers)
            if numbers.count(n) > 1]


class Batch:
    """R5: the drafts `numbers` checked in turn, each against the state the ones before it
    leave. `items` [(number, draft path, text, Adr)]; `before` and `after` the states;
    `refusals` one sentence each. `texts` {number: text} stands in for a draft's bytes
    (d54 R3: a draft as `--except` cuts it)."""

    def __init__(self, path, numbers, verb, date, texts=None):
        twice = named_twice(numbers)
        if twice:
            # s4f2 R3: a number named twice is refused before any other check
            self.items, self.before, self.after = [], None, None
            self.refusals = twice
            return
        folder = folder_of(path)
        self.before = state = _state(folder, verb)
        adrs, events = dict(state.adrs), list(state.events)
        self.items, self.refusals = [], []
        for number in numbers:
            draft = _draft_of(folder, number, verb)
            if draft is None:
                self.refusals.append(
                    "ADR %d is in the log already." % number if number in state.logged else
                    "ADR %d's number is held already by a file in the folder." % number
                    if number in state.adrs else "No draft ADR %d is in %s/%s/." % (
                        number, FOLDER, DRAFTS))
                continue
            try:
                text = texts[number] if texts and number in texts else _bytes_text(draft)
            except Refusal as exc:
                # s4f2 R2: a draft that cannot be read is one refusal of the batch
                self.refusals.append("ADR %d: %s." % (number, exc))
                continue
            try:
                parsed = adr.parse(text)
            except adr.Malformed as exc:
                self.refusals.append("ADR %d: %s." % (number, exc.at(display(draft))))
                continue
            name = os.path.basename(draft)
            if parsed.number != number or not name.startswith("%04d-" % number):
                self.refusals.append("The draft %s must hold ADR %d and be named "
                                     "%04d-<slug>.md." % (display(draft), number, number))
                continue
            # stage A fix 1 (N2): an ADR of this batch is not in force yet
            found = adrlog.check_accept(state, parsed, batch=set(numbers))
            if found:
                self.refusals += found
                continue
            adrs[number] = parsed
            events.append(adrlog.record("accept", parsed, text, date))
            state = adrlog._fold(adrs, events)
            self.items.append((number, draft, text, parsed))
        self.after = state


def _stage(path, text, state, verb, into=None):
    """[(path, old, new)] of `DECISIONS.md` and each block beside it, rendered from `state`
    as `render` writes them; a file whose text is unchanged is left out. d65 R1: `into`
    names the file that holds the block, as `render --into` does."""
    from . import render
    staged = []
    view = live_view(text, state)
    if view != text:
        staged.append((path, text, view))
    target = os.path.abspath(os.path.expanduser(into)) if into else \
        os.path.join(os.path.dirname(os.path.abspath(path)), render.TARGET)
    for dest in (target, render.companion_agents(path, into)):
        if dest is None or not os.path.isfile(dest) or render.is_ledger(dest, path):
            continue
        old = read_text(dest)
        if not render.holds_markers(old):
            continue
        view = View(text, state)
        new = render.apply(old, render.block(view, path, dest), display(dest))
        render.one_block(new, display(dest), verb, view)  # s4f3 R2: it names a marker line
        if new != old:
            staged.append((dest, old, new))
    return staged


def _sound(path, verb):
    problems = problems_of(path, folder_of(path))
    if problems:
        raise Refusal("%s: %s; `agentik decisions render --check` lists every problem; "
                      "nothing written" % (verb, problems[0]))


def _log_text(folder, events):
    log = os.path.join(folder, adrlog.LOG)
    old = _bytes_text(log) if os.path.exists(log) else ""
    if old and not old.endswith("\n"):
        old += "\n"
    return log, old + "".join(adrlog.line(event) + "\n" for event in events)


def cmd_accept(args, path, out, err):
    """R5, R6: the owner's acceptance of drafts `numbers`, all or none; `--preview` prints
    the batch and writes nothing."""
    from .ask import today
    codes = vocabulary(path)
    if args.preview:
        if args.source is not None:
            raise Refusal("accept: --preview writes nothing, so it takes no --source")
        _sound(path, "accept")
        batch = Batch(path, args.numbers, "accept", today())
        preview(path, batch, codes, out)
        _warn(err, "accept", preference_warnings(path, _batch_adrs(batch), "accept"))
        return 0
    if args.source is None:
        raise Refusal("accept: name who accepted with --source, or print the batch with "
                      "--preview; nothing written")
    source = one_line(args.source, "accept", "--source")
    main_tree_only(path, "accept")
    with _lock(path, "accept", err):
        _sound(path, "accept")
        date = today()
        batch = Batch(path, args.numbers, "accept", date)
        if batch.refusals:
            raise Refusal("accept: %s Nothing written." % " ".join(batch.refusals))
        warnings = preference_warnings(path, _batch_adrs(batch), "accept")
        texts, staged = accepted_texts(path, batch, source, date)
        commit_texts(texts, journal=_journal(path, "accept"),
                     removes=[draft for _number, draft, _text, _parsed in batch.items],
                     on_remove_error=_warn_unlink("accept", err))
    _said(out, "accept", path, staged)
    recorded(out, batch)
    _warn(err, "accept", warnings)
    from .render import gate_said
    gate_said(out, "accept", list_gates(path, err, "accept", preferences=True))  # b3 R1
    return 0


def _batch_adrs(batch):
    """[(N, Adr)] of the drafts of `batch` that passed its checks."""
    return [(number, parsed) for number, _draft, _text, parsed in batch.items]


def _warn(err, verb, warnings):
    err.writelines("%s: warning: %s\n" % (verb, warning) for warning in warnings)


def accepted_texts(path, batch, source, date, verb="accept"):
    """(texts, staged): every text the acceptance of `batch` writes, for one
    `commit_texts`, in order: the moved ADRs, the superseded ADRs, the log, then `_stage`'s
    renders, also returned as staged. `answer` records a pick through it (d53 R4)."""
    folder = folder_of(path)
    state, texts, events = batch.after, [], []
    for number, draft, text, parsed in batch.items:
        moved = with_keys(text, [("date", date), ("source", source)])
        moved = adr.with_status(moved, state.status(number))
        texts.append((os.path.join(folder, os.path.basename(draft)), moved))
        events.append(adrlog.record("accept", adr.parse(moved), moved, date))
    for name, data, parsed in adrlog._files(folder):
        number = getattr(parsed, "number", None)
        if number in batch.before.logged and parsed.status in ("accepted", "imported") and \
                state.status(number) == "superseded":
            texts.append((os.path.join(folder, name),
                          adr.with_status(data.decode("utf-8"), "superseded"), True))
    texts.append(_log_text(folder, events))
    staged = _stage(path, read_text(path), state, verb)
    return texts + [(dest, new) for dest, _old, new in staged], staged


def recorded(out, batch):
    """The `Recorded:` line of an accepted `batch`."""
    out.write("Recorded: %s.\n" % ", ".join("ADR %d" % item[0] for item in batch.items))


def _said(out, verb, path, staged):
    """One line for each file `_stage` staged: the live view's bytes, or the block's."""
    from .render import growth
    for dest, old, new in staged:
        if dest == path:
            before, after = len(old.encode("utf-8")), len(new.encode("utf-8"))
            out.write("%s: wrote %s: %d B to %d B, %+d B\n" % (verb, display(dest), before,
                                                                 after, after - before))
        else:
            out.write("%s: wrote %s: %s\n" % (verb, display(dest), growth(old, new)))


def batch_text(batch, codes):
    """d54 R2: the batch as the design's section 7 shows it, from `Accept: <a> ADRs.` to
    the last size line; `preview` prints it and `ask` asks it."""
    items = batch.items
    lines = ["Accept: %d ADR%s.\n" % (len(items), "" if len(items) == 1 else "s")]
    width = max(len(str(item[0])) for item in items)
    for number, _draft, text, parsed in items:
        lines.append(_warned("ADR %-*d %s (%s)" % (width, number, parsed.title, parsed.area),
                             session_codes(parsed.title, codes)))
        if parsed.supersedes:
            # a2 R4: the key the accept line carries
            lines.append("  supersedes %s\n" % _adr_numbers(parsed.supersedes))
        size = len(text.encode("utf-8"))
        if size > BYTES_MAX:
            lines.append("  warning: ADR %d is %s B, past %s B; split it if it answers more "
                         "than one question\n" % (number, "{:,}".format(size),
                                                   "{:,}".format(BYTES_MAX)))
    return "".join(lines)


def preview(path, batch, codes, out):
    """R6: the batch as the design's section 7 shows it, then the diff of
    `DECISIONS.md` and of each block, and the block's bytes; writes nothing."""
    if batch.refusals:
        raise Refusal("accept: %s Nothing written." % " ".join(batch.refusals))
    out.write(batch_text(batch, codes))
    return staged_diff(path, batch.after, "accept", out)


def staged_diff(path, state, verb, out):
    """The diff of `DECISIONS.md` and of each block that `state` renders, and the block's
    bytes, as `accept --preview` prints them (d67c R4: `convert --preview` too)."""
    from .render import growth, keeps_crlf
    staged = _stage(path, read_text(path), state, verb)
    for dest, old, new in staged:
        name = display(dest)
        out.writelines(difflib.unified_diff(old.splitlines(keepends=True),
                                            new.splitlines(keepends=True), name,
                                            name + " (after)"))
        if dest != path:
            out.write("%s: the block, %s\n" % (name, growth(old, new, keeps_crlf(dest))))
    if not staged:
        out.write("%s and its block: no change\n" % display(path))
    return 0


def _warned(line, notes):
    return line + ("  [%s]" % "; ".join(notes) if notes else "") + "\n"


def cmd_reject(args, path, out, err):
    """R7: draft N frozen as rejected: `status: rejected`, the move, one `reject` line with
    its digest and `source: R`; it never enters the live view."""
    from .ask import today
    reason = one_line(args.reason, "reject", "--reason")
    main_tree_only(path, "reject")
    folder, number = folder_of(path), args.number
    with _lock(path, "reject", err):
        _sound(path, "reject")
        state = _state(folder, "reject")
        draft = _draft_of(folder, number, "reject")
        if draft is None:
            raise Refusal("reject: %s Nothing written." % (
                "ADR %d is in the log already." % number if number in state.logged else
                "No draft ADR %d is in %s/%s/." % (number, FOLDER, DRAFTS)))
        try:
            text = _bytes_text(draft)
        except Refusal as exc:
            # s4f2 review r1 N3: the verb and `Nothing written.`, as `accept` says them
            raise Refusal("reject: ADR %d: %s. Nothing written." % (number, exc))
        if _holds_coverage(text):
            # s4f2 R7: as `accept` refuses it; only a conversion draft holds the section
            raise Refusal("reject: ADR %d holds a `## %s` section, which only a conversion "
                          "draft of an imported ADR holds. Nothing written."
                          % (number, adr.COVERAGE))
        try:
            parsed = adr.parse(text)
        except adr.Malformed as exc:
            # s4f2 R2: an unfilled skeleton is rejected with its placeholder line dropped
            text = unfilled(text)
            try:
                parsed = adr.parse(text) if text is not None else None
            except adr.Malformed:
                parsed = None
            if parsed is None:
                raise Refusal("reject: ADR %d: %s. Nothing written." % (
                    number, exc.at(display(draft))))
        if parsed.number != number or not os.path.basename(draft).startswith("%04d-" % number):
            raise Refusal("reject: the draft %s must hold ADR %d and be named %04d-<slug>.md. "
                          "Nothing written." % (display(draft), number, number))
        if number in state.adrs:
            raise Refusal("reject: ADR %d's number is held already by a file in the folder. "
                          "Nothing written." % number)
        moved = adr.with_status(text, "rejected")
        event = adrlog.record("reject", parsed, moved, today(), source=reason)
        after = adrlog._fold(_with(state.adrs, number, adr.parse(moved)),
                             list(state.events) + [event])
        staged = _stage(path, read_text(path), after, "reject")
        commit_texts([(os.path.join(folder, os.path.basename(draft)), moved),
                      _log_text(folder, [event])] + [(d, new) for d, _o, new in staged],
                     journal=_journal(path, "reject"), removes=[draft],
                     on_remove_error=_warn_unlink("reject", err))
    _said(out, "reject", path, staged)
    out.write("reject: ADR %d %s is rejected, at %s; its number stays taken\n"
              % (number, parsed.title, display(os.path.join(folder, os.path.basename(draft)))))
    from .render import gate_said
    gate_said(out, "reject", list_gates(path, err, "reject"))
    return 0


def unfilled(text):
    """s4f2 R2: `text` with each line that is propose's placeholder, for any number, left
    out; None where it holds none."""
    hint = re.compile(r"^%s$" % re.escape(PLACEHOLDER).replace(r"%d", r"[1-9][0-9]*"))
    lines = adr._lines(text)
    kept = [line for line in lines if not hint.match(adr._bare(line))]
    return "".join(kept) if len(kept) < len(lines) else None


def _with(adrs, number, parsed):
    found = dict(adrs)
    found[number] = parsed
    return found
