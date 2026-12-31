"""d55: `prefer` and `prefs` on a format-2 ledger, and I6 in `render` (design d44 section 5).

    prefer add --section S --title T --text X [--replaces user:P<n>|tree:P<n>] --source S
    prefer reword P<n> [--section S] [--title T] [--text X] --source S
    prefer reverse P<n> --title T --text X --source S
    prefer retire P<n> --source S
    prefer confirm P<n> --source S
    prefs [P<n>...] [--lint]

`PREFERENCES.md` and its log `preferences/log.jsonl` are in the folder of the question
file, which for a repo that keeps its records outside its clone is the records folder.
`prefer` builds one event, refuses it as `preferences.check` does, and writes the log, one
line longer, and the file rendered from it by one `commit_texts` under the lock `new`
holds; with `--preview` it prints the line, the checklist, each warning and the file's
diff, and writes nothing. `prefer` issues the identifier of an `add`.

d56: two files above the repo's, the user's and the tree's, each found from the generated
block of a CLAUDE.md that names its ledger (`above`). `prefs` prints the set in force across
the three; `prefs --drawn ID` and `prefs --departs ID` read the ADRs' two keys.

d57: `prefer confirm P<n>` records that the owner kept P<n> as worded, so its count of
departures starts again; `departures` gives `ask` that count without printing.
"""

import collections
import difflib
import os
import re

from . import ask, preferences, recover, tree
from .common import Refusal, commit_texts, read_text, records_of
from .format2_questions import _records
from .ledger import display, format_of

__all__ = ["cmd_prefer", "cmd_prefs", "problems", "stale", "above", "Hierarchy", "drawn_lines",
           "departures", "departure", "entry", "NAME", "LOG", "NO_LOG"]

NAME = "PREFERENCES.md"
LOG = os.path.join("preferences", "log.jsonl")
NONE = "prefs: no preferences beside this ledger"
NONE_IN_FORCE = "prefs: no preference in force beside this ledger"
# R5: a file with no log is one problem
NO_LOG = ("PREFERENCES.md: no preferences/log.jsonl beside it; the file is generated from "
          "that log")
# R2: the flags each kind takes beside --source and --preview
FLAGS = ("section", "title", "text", "replaces")
# R3: the four parts of a paragraph, printed beside every draft but a retirement's
CHECKLIST = ("A preference holds:\n"
             "  1. the choice, as \"X even over Y\", where Y is what a reasonable designer "
             "would pick\n"
             "  2. the reason\n"
             "  3. where it applies\n"
             "  4. where it yields, as a concrete case\n")
TAKES = {"add": ("section", "title", "text", "replaces"), "reword": ("section", "title", "text"),
         "reverse": ("title", "text"), "retire": (), "confirm": ()}
# d57 R1: the kinds whose preview prints no checklist, since they draft no wording
UNDRAFTED = ("retire", "confirm")
# d56 R1: the files above the repo's, the widest first; a label for each of the three
SCOPES = ("user", "tree")
RANK = {"user": 0, "tree": 1, "repo": 2}
# d56: P<n>, user:P<n> or tree:P<n>; group 1 the scope or None, group 2 the bare identifier
QUALIFIED = re.compile(r"(?:(user|tree):)?(P[1-9][0-9]*)\Z")
# d56 R1: a format-2 ledger above, `state` the fold of its preferences log
Level = collections.namedtuple("Level", "scope ledger state log")


def claude_file(scope, path):
    """d56 R1: the CLAUDE.md whose generated block names the `scope` ledger above `path`:
    the user's, in the home folder's `.claude`, or the tree's, in the folder that holds the
    main checkout."""
    if scope == "user":
        return os.path.join(os.path.expanduser("~"), ".claude", "CLAUDE.md")
    return tree.folder_file(path)


def named(scope, path):
    """d56 R1: the real path of the format-2 ledger that `scope`'s CLAUDE.md names, or None
    when the file, its block or the ledger is missing, cannot be read or is format 1."""
    from .render import BEGIN, END
    target = claude_file(scope, path)
    try:
        with open(target, encoding="utf-8") as handle:
            found = tree.named_ledger(handle.read(), target, BEGIN, END)
        if found is None or not os.path.isfile(found):
            return None
        with open(found, encoding="utf-8") as handle:
            return found if format_of(handle.read()) == "2" else None
    except (OSError, UnicodeDecodeError):
        return None


def _same(one, other):
    """True when the ledgers `one` and `other` are one file, or one ledger of a checkout."""
    if os.path.realpath(one) == os.path.realpath(other):
        return True
    return tree.canonical(one) == tree.canonical(other)


def _bare(message, verb):
    """`message` without a leading `verb: `."""
    head = verb + ": "
    return message[len(head):] if message.startswith(head) else message


def above(path, verb):
    """d56 R1: ([Level] of the user's file, then the tree's, each format 2 with a log that
    reads, notes). A ledger above that is the one at `path`, or the same as the nearer one
    above, is left out, so it counts once as the nearer. A missing file, a format-1 ledger or
    one with no log gives nothing; a log or a records key that cannot be read gives one
    note, a sentence for stderr. Reads only; `render` never calls it."""
    found = [(scope, named(scope, path)) for scope in SCOPES]
    found = [(scope, ledger) for scope, ledger in found if ledger is not None]
    levels, notes = [], []
    for index, (scope, ledger) in enumerate(found):
        nearer = [other for _scope, other in found[index + 1:]] + [path]
        if any(_same(ledger, other) for other in nearer):
            continue
        try:
            home = records_of(os.path.dirname(ledger), verb)
            log = paths(home)[1] if home is not None else None
            if log is None or not os.path.isfile(log):
                continue
            events = preferences.read(log)
        except Refusal as exc:
            notes.append("the %s's preferences give nothing: %s" % (scope, _bare(str(exc), verb)))
            continue
        levels.append(Level(scope, ledger, preferences.fold(events), log))
    return levels, notes


class Hierarchy:
    """d56: the preferences of the ledger at `path` (`own`, a State, from its log's `events`)
    and, with `reach`, of the files above it (`levels`, `notes`)."""

    def __init__(self, path, events, verb, reach=True):
        self.path, self.own = path, preferences.fold(events)
        self.levels, self.notes = above(path, verb) if reach else ([], [])

    def state(self, scope):
        """The State of `scope`'s file, None for the repo's own; None when it is not found."""
        if scope is None:
            return self.own
        return next((level.state for level in self.levels if level.scope == scope), None)

    def get(self, ident):
        """The Preference `ident` names, P<n> in the own file or user:P<n>, tree:P<n>
        above, when it is in force there; else None."""
        match = QUALIFIED.match(ident or "")
        state = self.state(match.group(1)) if match else None
        return state.live.get(match.group(2)) if state is not None else None

    def groups(self):
        """[(label, ledger, [(identifier as written, Preference)])], the user's file first and
        the repo's last, each in the file's order."""
        rows = [(level.scope, level.ledger, level.state) for level in self.levels]
        rows.append(("repo", self.path, self.own))
        return [(label, ledger, [((label + ":" if label != "repo" else "") + p.id, p)
                                 for p in in_order(state)])
                for label, ledger, state in rows]


def paths(home):
    """(PREFERENCES.md, its log) in the folder `home`."""
    return os.path.join(home, NAME), os.path.join(home, LOG)


def events_of(log, verb, tail="; nothing written"):
    """The events of the log at `log`, none where it is missing; a line that cannot be read
    is a Refusal naming the log and the line's number."""
    try:
        return preferences.read(log)
    except preferences.Unreadable as exc:
        raise Refusal("%s: %s%s" % (verb, exc, tail))


def home_of(path, verb):
    """The folder of the question file for a read, or None where the records are unset."""
    return records_of(os.path.dirname(os.path.abspath(path)), verb)


def _sound(events, verb):
    """R2: a Refusal when the log holds an event `check` would have refused."""
    problems = preferences.lint(preferences.render(events), events)
    if problems:
        raise Refusal("%s: %s Fix the log first; nothing written" % (verb, " ".join(problems)))


def _flag(name):
    return "--" + name


def event_of(args, events):
    """R2: the event of `prefer`'s arguments against the log `events`, dated today, or the
    date of the line ahead where that is later (c3 r1 B1); a
    Refusal for a flag its kind does not take, an empty value or a missing identifier.
    What `preferences.check` refuses is left to it."""
    kind = args.kind
    given = dict((key, getattr(args, key)) for key in FLAGS if getattr(args, key) is not None)
    if args.source is not None:
        given["source"] = args.source
    empty = [_flag(key) for key, value in sorted(given.items()) if not value.strip()]
    if empty or args.source is None:
        raise Refusal("prefer: %s names it, and it is empty; nothing written"
                      % ", ".join(empty or ["--source"]))
    extra = [_flag(key) for key in FLAGS if key in given and key not in TAKES[kind]]
    if extra:
        raise Refusal("prefer %s takes no %s; nothing written" % (kind, ", ".join(extra)))
    if "title" in given and given["title"].rstrip().endswith("."):
        # review r1 N4: `**P5. Ends here..**` otherwise
        raise Refusal("prefer: a title takes no closing full stop, since the render adds it; "
                      "nothing written")
    if kind == "add":
        if args.ident is not None:
            raise Refusal("prefer add issues the identifier itself, and %s names one; nothing "
                          "written" % args.ident)
        ident = preferences.next_id(events)
    elif args.ident is None:
        raise Refusal("prefer %s names the preference it changes, P<n>; nothing written" % kind)
    else:
        ident = args.ident
    # c3 r1 B1: dated no earlier than the line ahead, so `lint` never refuses the line
    date, ahead = ask.today(), preferences.fold(events).revised if events else None
    if isinstance(ahead, str) and preferences.DATE.match(ahead) and ahead > date:
        date = ahead
    event = {"event": "prefer", "id": ident, "kind": kind, "date": date}
    event.update(given)
    return event


def _title(events, ident):
    """The title of `ident` as the log `events` last gave it, on one line."""
    title = ""
    for event in events:
        if event.get("id") == ident and isinstance(event.get("title"), str) \
                and event["title"].strip():
            title = event["title"]
    return " ".join(title.split())


def _built(args, log, path):
    """(events, event, warnings) of `prefer`'s arguments against the log at `log`, or a
    Refusal: the log's own first, then the event's, each sentence; d56 R3: then a
    `replaces` that names no preference in force above the ledger at `path`."""
    events = events_of(log, "prefer")
    _sound(events, "prefer")
    event = event_of(args, events)
    refusals, warnings = preferences.check(events, event)
    if refusals:
        raise Refusal("prefer: %s Nothing written." % " ".join(refusals))
    if event["kind"] == "add" and "replaces" in event:
        _replaceable(path, event["replaces"])
    return events, event, warnings


def _replaceable(path, ident):
    """d56 R3: a Refusal unless `ident`, user:P<n> or tree:P<n>, is in force in its file
    above the ledger at `path`, naming which of the two fails."""
    scope, bare = QUALIFIED.match(ident).groups()
    levels, notes = above(path, "prefer")
    level = next((one for one in levels if one.scope == scope), None)
    if level is None:
        raise Refusal("prefer: --replaces %s names the %s's preferences file, and none is "
                      "found above this ledger%s; nothing written"
                      % (ident, scope, "".join(" (%s)" % note for note in notes
                                               if note.startswith("the %s'" % scope))))
    if bare not in level.state.live:
        raise Refusal("prefer: --replaces %s names no preference in force in the %s's file "
                      "beside %s; nothing written" % (ident, scope, tree.tilde(level.ledger)))


def preview(out, target, events, event, warnings):
    """R3: the log line, the checklist but for a retirement or a confirm, each warning and
    the unified diff of PREFERENCES.md; nothing written."""
    out.write(preferences.line(event) + "\n")
    if event["kind"] not in UNDRAFTED:
        out.write(CHECKLIST)
    out.writelines("prefer: warning: %s\n" % warning for warning in warnings)
    old = read_text(target) if os.path.exists(target) else ""
    name = display(target)
    out.writelines(difflib.unified_diff(old.splitlines(keepends=True),
                                        preferences.render(events + [event]).splitlines(
                                            keepends=True), name, name + " (rendered)"))
    return 0


def cmd_prefer(args, path, out, err):
    """R2, R3: one event appended to the log and the file rendered, both or neither; with
    `--preview`, what would be written, and nothing written."""
    home, _asked = _records(path, "prefer")
    target, log = paths(home)
    if args.preview:
        events, event, warnings = _built(args, log, path)
        preview(out, target, events, event, _edited(target, events) + warnings)
        return _reversal(out, err, path, args)
    with recover.hold(home, ask.LOCK, ask.NEW_WAIT, err, "prefer"):
        events, event, warnings = _built(args, log, path)
        # s4f2 R6: a hand edit is named before the write replaces it
        err.writelines("prefer: warning: %s\n" % edit for edit in _edited(target, events))
        old = read_text(log) if os.path.exists(log) else ""
        if old and not old.endswith("\n"):
            old += "\n"
        after = events + [event]
        text = preferences.render(after)
        folder = os.path.dirname(log)
        made = not os.path.isdir(folder)
        try:
            # review r1 F1: a folder that cannot be made ends as a failed write does
            try:
                os.makedirs(folder, exist_ok=True)
            except OSError as exc:
                raise Refusal("%s: unwritable: %s" % (folder, exc))
            # review r1 B1: the file as rendered, in LF, even where it held CRLF
            commit_texts([(log, old + preferences.line(event) + "\n"), (target, text, True)],
                         journal=recover.path_of(home))
        except Refusal:
            if made and os.path.isdir(folder):
                try:
                    os.rmdir(folder)
                except OSError:
                    pass
            raise
    for warning in warnings:
        err.write("prefer: warning: %s\n" % warning)
    out.write("prefer: %s %s, %s; %s %d B\n" % (event["id"], event["kind"],
                                                _title(after, event["id"]), NAME,
                                                os.path.getsize(target)))
    # b3 R1: the seven targets, as `render` and `accept` list them
    from .format2 import list_gates
    from .render import gate_said
    gate_said(out, "prefer", list_gates(path, err, "prefer", preferences=True))
    return _reversal(out, err, path, args)


def as_rendered(target, text):
    """Review r1 B1: True when the file at `target` holds `text` byte for byte, in UTF-8 with
    its LF line ends; `read_text` would read a CRLF file as equal."""
    try:
        with open(target, "rb") as handle:
            return handle.read() == text.encode("utf-8")
    except OSError:
        return False


def _edited(target, events):
    """s4f2 R6: one warning when PREFERENCES.md is there and differs from its render from
    `events`, the log before this event; else none."""
    if not os.path.exists(target) or as_rendered(target, preferences.render(events)):
        return []
    return ["%s differs from its render from the log; this write replaces the hand edit"
            % display(target)]


# c0 R4: the ADRs in force, a released ledger's among them
REVERSAL = "ADRs in force drawn from %s, each stays in force:"


def _reversal(out, err, path, args):
    """d56 R7: after a reversal of P<n>, or its preview, the ADRs in force drawn from it
    (c0 R4), as `prefs --drawn` prints them, under one line, or the line for none. A decisions
    folder that cannot be read gives a warning and changes no exit."""
    if args.kind != "reverse":
        return 0
    try:
        lines = drawn_lines(path, args.ident, "prefer")
    except Refusal as exc:
        err.write("prefer: warning: %s\n" % _bare(str(exc), "prefer"))
        return 0
    out.writelines(line + "\n" for line in ([REVERSAL % args.ident] + lines if lines
                                            else [NO_STATEMENT % args.ident]))
    return 0


def problems(path, verb):
    """R4, R5: each problem of PREFERENCES.md and its log beside the ledger at `path`:
    `preferences.lint` of the file's text, or of the empty string where the file is missing
    and the log is there; NO_LOG for a file with no log; none with neither."""
    home = home_of(path, verb)
    if home is None:
        return []
    target, log = paths(home)
    if not os.path.exists(log):
        return [NO_LOG] if os.path.exists(target) else []
    try:
        events = preferences.read(log)
    except (Refusal, OSError) as exc:
        # s4f2 R6, review r1 B3: a log that cannot be read for any reason, a denied read
        # too, is one problem, exit 1, as a malformed ADR is
        return [str(exc)]
    name = display(target)
    found = []
    try:
        with open(target, "rb") as handle:
            raw = handle.read()
        text = raw.decode("utf-8")
    except FileNotFoundError:
        text = ""
    except UnicodeDecodeError as exc:
        return ["%s: not UTF-8 at byte %d" % (name, exc.start + 1)]
    except OSError as exc:
        return ["%s: unreadable: %s" % (name, exc)]
    if "\r\n" in text:
        found.append("%s differs from its render from the log: its lines end in "
                     "CRLF, and the render's in LF." % name)
    # Keep the universal newlines that read_text supplied to the lint.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return found + [name + problem[len(NAME):] if problem.startswith(NAME + " differs")
                    else problem for problem in preferences.lint(text, events)]


def in_order(state):
    """The preferences in force of `state` in the file's order: by section as the log first
    names them, then by the number of the identifier."""
    return [state.live[ident] for section in state.sections
            for ident in sorted((i for i, p in state.live.items() if p.section == section),
                                key=lambda i: int(i[1:]))]


def _one_line(text):
    """s4f2 R6: line breaks collapsed as the file collapses them, other blanks kept."""
    return preferences._one_line(text)


def entry(written, p):
    """d55's two lines of a preference, its identifier as `written`; d56 R2: a title that
    replaces a preference above ends as the render's does, `(in place of user:P<n>)`."""
    tail = " (in place of %s)" % p.replaces if p.replaces else ""
    return "%s %s%s (%s)\n%s\n" % (written, _one_line(p.title), tail, p.section,
                                   _one_line(p.text))


def _effective(out, groups):
    """d56 R2: each file that holds a preference in force, under the line `label: ledger`,
    the ledger's path with the home folder as `~`."""
    out.write("\n".join("%s: %s\n" % (label, tree.tilde(ledger))
                        + "\n".join(entry(written, p) for written, p in rows)
                        for label, ledger, rows in groups if rows))
    return 0


def _replaced(groups):
    """d56 R2: each `user:P<n>` or `tree:P<n>` that an add in force of a nearer file
    replaces."""
    found = set()
    for label, _ledger, rows in groups:
        for _written, p in rows:
            match = QUALIFIED.match(p.replaces or "")
            if match and match.group(1) and RANK[match.group(1)] < RANK[label]:
                found.add(p.replaces)
    return found


def _in_force(groups):
    """d56 R2: `groups` without each preference above that a nearer file replaces."""
    gone = _replaced(groups)
    return [(label, ledger, [(w, p) for w, p in rows if w not in gone])
            for label, ledger, rows in groups]


def _named(idents, path, events, out, err):
    """d56 R2: the preferences `idents` name, P<n>, user:P<n> or tree:P<n>, each in force in
    its file, in the order of the three files; a Refusal naming those that are not."""
    hierarchy = Hierarchy(path, events, "prefs")
    err.writelines("prefs: warning: %s\n" % note for note in hierarchy.notes)
    missing = [ident for ident in idents if hierarchy.get(ident) is None]
    if missing:
        raise Refusal("prefs: %s %s not in force in the file %s"
                      % (", ".join(missing), "is" if len(missing) == 1 else "are",
                         "it names" if len(missing) == 1 else "each names"))
    wanted = set(idents)
    out.write("\n".join(entry(written, p) for _label, _ledger, rows in hierarchy.groups()
                        for written, p in rows if written in wanted))
    return 0


def _unmatched(path, events):
    """d56 R2: one warning for each `replaces` in force in the file beside `path` that
    names no preference in force above; the files above are read only when one is."""
    replacing = [p for p in in_order(preferences.fold(events))
                 if isinstance(p.replaces, str) and preferences.REPLACES.match(p.replaces)]
    if not replacing:
        return []
    hierarchy = Hierarchy(path, events, "prefs")
    return hierarchy.notes + ["%s replaces %s, which is not in force in the %s's file."
                              % (p.id, p.replaces, QUALIFIED.match(p.replaces).group(1))
                              for p in replacing if hierarchy.get(p.replaces) is None]


def cmd_prefs(args, path, out, err):
    """R4: the preferences in force, or those named; with `--lint`, the file against its
    render and the log's events, exit 1 on a problem. Writes nothing. d56: the set in force
    across the three files (R2); `--drawn ID` (R5) and `--departs ID` (R6). d58 R3: `--axes`,
    the axes file in effect (`axes.cmd_axes`)."""
    if getattr(args, "axes", False):
        from .axes import cmd_axes
        return cmd_axes(args, path, out, err)
    views = [flag for flag, value in (("--drawn", getattr(args, "drawn", None)),
                                      ("--departs", getattr(args, "departs", None)))
             if value is not None]  # review r1 N5: an empty value is a malformed identifier
    if views:
        given = views + (["--lint"] if args.lint else []) + (["P<n>"] if args.idents else [])
        if len(given) > 1:
            raise Refusal("prefs: %s are used one at a time" % " and ".join(given))
        ident = args.drawn if args.drawn is not None else args.departs
        if not QUALIFIED.match(ident):
            raise Refusal("prefs: %s takes P<n>, user:P<n> or tree:P<n>, not %s"
                          % (views[0], ident))
        if args.drawn is not None:
            return _drawn(out, path, ident)
    home = home_of(path, "prefs")
    log = paths(home)[1] if home is not None else None
    if args.lint and not args.idents:
        # review r1 B3: a log that cannot be read is `problems`' one problem, exit 1
        found = problems(path, "prefs")
        try:
            events = events_of(log, "prefs", "") if log is not None else []
        except (Refusal, OSError):
            events = None
        out.writelines(problem + "\n" for problem in found)
        if events is not None:
            err.writelines("prefs: warning: %s\n" % w for w in preferences.warnings(events)
                           + _unmatched(path, events))
        return 1 if found else 0
    events = events_of(log, "prefs", "") if log is not None else []
    if views:
        return _departs(out, err, path, events, ident)
    if args.lint:
        raise Refusal("prefs: --lint checks the whole file and takes no P<n>")
    state = preferences.fold(events)
    shown = in_order(state)
    if not args.idents:
        hierarchy = Hierarchy(path, events, "prefs")
        err.writelines("prefs: warning: %s\n" % note for note in hierarchy.notes)
        groups = hierarchy.groups()
        # s4a R4: a `label: ledger` line for each file that holds any, the repo's too
        if any(rows for _label, _ledger, rows in groups):
            return _effective(out, _in_force(groups))
    if any(QUALIFIED.match(ident) and ident[0] != "P" for ident in args.idents):
        return _named(args.idents, path, events, out, err)
    if args.idents:
        missing = [ident for ident in args.idents if ident not in state.live]
        if missing:
            raise Refusal("prefs: %s %s not in force beside this ledger"
                          % (", ".join(missing), "is" if len(missing) == 1 else "are"))
        shown = [p for p in shown if p.id in set(args.idents)]
    elif not events:
        out.write(NONE + "\n")
        return 0
    elif not shown:
        out.write(NONE_IN_FORCE + "\n")
        return 0
    # review r1 N1: every path prints through `_entry`, `(in place of …)` included
    out.write("\n".join(entry(p.id, p) for p in shown))
    return 0


NO_STATEMENT = "prefs: no ADR in force is drawn from %s"
ONE_LEDGER = "prefs: this lists one ledger; run it in each repo that may draw from %s"


def _accepted(path, verb):
    """[(N, Adr)] of the accepted ADRs of the ledger at `path`, by number, and the fold."""
    from .format2 import _state, folder_of
    state = _state(folder_of(path), verb)
    return [(number, state.adrs[number]) for number in sorted(state.adrs)
            if number in state.logged and state.status(number) == "accepted"], state


def drawn_lines(path, ident, verb):
    """d56 R5: for the ledger at `path`, each ADR in force whose `drawn-from` holds `ident`,
    matched as written, as `ADR N: Title`. c0 R4: an ADR in force is `accepted` or
    `imported` as the fold reads it, an ADR in prose and a released one among them."""
    from .format2 import IN_FORCE, _state, folder_of
    state = _state(folder_of(path), verb)
    return ["ADR %d: %s" % (number, parsed.title) for number, parsed in sorted(state.adrs.items())
            if number in state.logged and state.status(number) in IN_FORCE
            and ident in parsed.drawn_from]


def _drawn(out, path, ident):
    """d56 R5: `prefs --drawn ID`, exit 0."""
    lines = drawn_lines(path, ident, "prefs") or [NO_STATEMENT % ident]
    if ":" in ident:
        lines.append(ONE_LEDGER % ident)
    out.writelines(line + "\n" for line in lines)
    return 0


def _departs(out, err, path, events, ident):
    """d56 R6: `prefs --departs ID`: each accepted ADR whose `departs-from` holds `ident`
    and whose date is on or after the date of `ident`'s last log line, then their count;
    a Refusal when `ident` is not in force in its file."""
    hierarchy = Hierarchy(path, events, "prefs", ":" in ident)
    err.writelines("prefs: warning: %s\n" % note for note in hierarchy.notes)
    found = hierarchy.get(ident)
    if found is None:
        raise Refusal("prefs: %s is not in force in the file it names" % ident)
    since = found.revised
    if not isinstance(since, str) or not preferences.DATE.match(since):
        # review r1 B1: a last line with no date gives nothing to count from
        scope = QUALIFIED.match(ident).group(1)
        log = next((level.log for level in hierarchy.levels if level.scope == scope), None) \
            if scope else paths(home_of(path, "prefs"))[1]
        raise Refusal("prefs: %s: the last line of %s holds no date YYYY-MM-DD, so --departs "
                      "has no day to count from" % (display(log), ident))
    adrs = departing(_accepted(path, "prefs")[0], ident, since, found.confirmed)
    out.writelines(departure(number, parsed) + "\n" for number, parsed in adrs)
    out.write("prefs: %d since %s's last change on %s\n" % (len(adrs), ident, since))
    return 0


def departing(adrs, ident, since, confirmed=False):
    """d56 R6: of the accepted `adrs`, [(N, Adr)], those whose `departs-from` holds `ident`,
    matched as written, dated on or after `since`; d57 review r1 B1: dated after it when
    `ident`'s last log line is a `confirm`, which the owner answered on that day."""
    return [(number, parsed) for number, parsed in adrs
            if ident in parsed.departs_from
            and (parsed.date > since if confirmed else parsed.date >= since)]


def departure(number, parsed):
    """One departure as `prefs --departs` prints it, without its newline."""
    return "ADR %d: %s (%s)" % (number, parsed.title, parsed.date)


# d57 R2: a preference of the repo's own file and its departures; `since` is None where
# its last log line holds no date, and `adrs` is then empty
Departures = collections.namedtuple("Departures", "preference since adrs")


def departures(path, state, verb):
    """d57 R2: {P<n>: Departures} of each preference in force of `state`, the fold of the
    repo's own log beside the ledger at `path`, counted as `prefs --departs` counts them;
    nothing printed. A Refusal where the decisions folder cannot be read."""
    if not state.live:
        return {}
    adrs = _accepted(path, verb)[0]
    found = {}
    for ident, p in state.live.items():
        since = p.revised if isinstance(p.revised, str) and preferences.DATE.match(p.revised) \
            else None
        found[ident] = Departures(p, since, departing(adrs, ident, since, p.confirmed)
                                  if since else [])
    return found


def stale(path, verb, err):
    """R5: (PREFERENCES.md, its render from the log, True when the file equals it) beside the
    ledger at `path`, or None with no log; a file with no log gets one warning on `err` and
    is left as it is. A log with no event and no file is None too: nothing to write."""
    home = home_of(path, verb)
    if home is None:
        return None
    target, log = paths(home)
    if not os.path.exists(log):
        if os.path.exists(target):
            err.write("%s: warning: %s\n" % (verb, NO_LOG))
        return None
    events = events_of(log, verb)
    if not events and not os.path.exists(target):
        return None
    text = preferences.render(events)
    return target, text, as_rendered(target, text)
