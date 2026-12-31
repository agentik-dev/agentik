"""d58: the design axes a preferences survey asks about (design d44 section 5, "First capture").

The plugin ships `axes.md` beside this module, so an installed copy carries it as it carries
the package. Its form: the line `# Design axes`, one paragraph, then one part per axis,
`## <n>. <Title>` numbered from 1 with no gap, two or three lines `- <design>`, then one line
`Shows in: <where the choice comes up>`. `parse` gives the axes in order; `problems` gives
each `(line, sentence)` that breaks the form.
"""

import collections
import os
import re

__all__ = ["parse", "problems", "in_effect", "cmd_axes", "Axis", "SHIPPED", "MOST", "NAME"]

SHIPPED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "axes.md")
# R1: the cap on axes, one survey item each
MOST = 12
HEADING = re.compile(r"## +([0-9]+)\. +(\S.*?)\s*\Z")
DESIGN = re.compile(r"- +(\S.*?)\s*\Z")
SHOWS = re.compile(r"Shows in: +(\S.*?)\s*\Z")  # an empty one counts as missing
# R1: a survey item carries no recommended option, so no design is marked as one
# review r1 N2: a line ends at CR LF, CR or LF, never at a form feed or U+2028
LINE_END = re.compile(r"\r\n|\r|\n")
RECOMMENDED = re.compile(r"\(recommended\)", re.IGNORECASE)
# s4d R4: the file's first line
TITLE = "# Design axes"

# An axis: its number and title as written, its designs, its `Shows in:` text or None, and
# the line numbers of its heading and of each design
Axis = collections.namedtuple("Axis", "number title designs shows line design_lines")


def _scan(text):
    """([Axis] of `text`, in the file's order; the numbers of the lines that start with `##`
    and are no heading `## <n>. <Title>`; s4d R4: each (line, sentence) of an axis's own
    form, a number with a leading zero, a `Shows in:` line before a design or a second one;
    c3 R4: a line of an axis that is no design and no `Shows in:` line, an indented
    `Shows in:` line and one before the first axis; the set of the numbers, from 1, of
    the axes whose `Shows in:` line is indented).
    The lines after such a line, up to the next heading, belong to no axis."""
    found, broken, faults, current, indented = [], [], [], None, set()
    for number, line in enumerate(LINE_END.split(text), 1):
        heading = HEADING.match(line)
        if heading:
            found.append(Axis(int(heading.group(1)), heading.group(2), [], None, number, []))
            current, shows_at, early = found[-1], None, False
            if heading.group(1) != str(current.number):
                faults.append((number, "axis %d is numbered %s; a number has no leading zero"
                               % (len(found), heading.group(1))))
            continue
        if line.startswith("##"):
            broken.append(number)
            current = None
            continue
        bare = line.strip()
        if current is None:
            if not found and not broken and bare.startswith("Shows in:"):
                faults.append((number, "a `Shows in:` line before the first axis belongs to "
                               "no axis"))
            continue
        if bare.startswith("Shows in:") and line != line.lstrip():
            indented.add(len(found))
            faults.append((number, "the `Shows in:` line of axis %d is indented; it begins "
                           "the line" % len(found)))
            continue
        design, shows = DESIGN.match(line), SHOWS.match(line)
        if design:
            current.designs.append(design.group(1))
            current.design_lines.append(number)
            if shows_at is not None and not early:
                early = True
                faults.append((shows_at, "the `Shows in:` line of axis %d comes before a "
                               "design; it follows the designs" % len(found)))
        elif shows and current.shows is None:
            current = found[-1] = current._replace(shows=shows.group(1))
            shows_at = number
        elif shows:
            faults.append((number, "axis %d has a second `Shows in:` line; an axis has one"
                           % len(found)))
        elif bare and not bare.startswith("Shows in:"):
            faults.append((number, "this line of axis %d is no design `- <design>` and no "
                           "`Shows in:` line" % len(found)))
    return found, broken, faults, indented


def parse(text):
    """[Axis] of `text`, in the file's order. A line before the first heading, one that is
    no design and no `Shows in:` line, or one after a line that starts with `##` and is no
    heading, belongs to no axis."""
    return _scan(text)[0]


def problems(text):
    """[(line, sentence)] of `text` against R1's form, by line: a line that starts with `##`
    and is no heading, no axis, more than 12, a number out of order, a title used twice,
    fewer than two or more than three designs, a missing `Shows in:` line, a design that
    holds `(Recommended)`; s4d R4: a first line that is not `# Design axes`, a number with
    a leading zero, a `Shows in:` line before a design and a second `Shows in:` line;
    c3 R4: prose inside an axis, a `Shows in:` line before the first axis and an indented
    one, which stands in for the missing one's problem."""
    found, broken, faults, indented = _scan(text)
    said = [(line, "this line starts with ## but is not a heading `## <n>. <Title>`")
            for line in broken] + faults
    if LINE_END.split(text, 1)[0] != TITLE:
        said.append((1, "the first line is not `%s`" % TITLE))
    if not found:
        return sorted(said + [(1, "no axis; each starts with a line `## <n>. <Title>`")])
    titles = {}
    for index, axis in enumerate(found, 1):
        if index == MOST + 1:
            said.append((axis.line, "axis %d is one more than the %d a file holds"
                         % (index, MOST)))
        if axis.number != index:
            said.append((axis.line, "axis %d is numbered %d; axes are numbered from 1 with no "
                         "gap" % (index, axis.number)))
        title = axis.title.casefold()
        if title in titles:
            said.append((axis.line, "the title %s is used twice; axis %d holds it first"
                         % (axis.title, titles[title])))
        titles.setdefault(title, index)
        if not 2 <= len(axis.designs) <= 3:
            said.append((axis.line, "axis %d has %d design%s; an axis has two or three"
                         % (index, len(axis.designs), "" if len(axis.designs) == 1 else "s")))
        if axis.shows is None and index not in indented:
            said.append((axis.line, "axis %d has no `Shows in:` line" % index))
        said.extend((line, "a design of axis %d holds (Recommended); no design is marked as "
                     "the better one" % index)
                    for design, line in zip(axis.designs, axis.design_lines)
                    if RECOMMENDED.search(design))
    return sorted(said, key=lambda pair: pair[0])


# R3: the file beside a ledger that replaces the shipped one; the places, nearest first
NAME = os.path.join("preferences", "axes.md")
PLACES = ("repo", "tree", "user")


def in_effect(path, verb):
    """R3: (the axes file in effect for the ledger at `path`, notes): the first that exists
    of `preferences/axes.md` beside the repo's ledger (its records folder), the tree's and
    the user's, else SHIPPED. A nearer file is never merged with one above. A folder above
    whose records key does not resolve gives one note and is passed over; the repo's own
    is a Refusal, as for `prefs`. Reads only; `render` never calls it."""
    from . import format2_prefs as prefs
    from .common import Refusal, records_of
    notes = []
    for place in PLACES:
        if place == "repo":
            home = prefs.home_of(path, verb)
        else:
            ledger = prefs.named(place, path)
            if ledger is None:
                continue
            try:
                home = records_of(os.path.dirname(ledger), verb)
            except Refusal as exc:
                notes.append("the %s's axes are passed over: %s"
                             % (place, prefs._bare(str(exc), verb)))
                continue
        if home is not None and os.path.isfile(os.path.join(home, NAME)):
            return os.path.join(home, NAME), notes
    return SHIPPED, notes


def cmd_axes(args, path, out, err):
    """R3: `prefs --axes`, the axes file in effect printed whole, its place on stderr; a
    file with a problem exits 2 with each as `<path>:<line>: <sentence>` and prints nothing
    on stdout. Takes no identifier and no other flag of `prefs`."""
    from . import tree
    from .common import Refusal
    given = [flag for flag, on in (("P<n>", args.idents), ("--lint", args.lint),
                                   ("--drawn", getattr(args, "drawn", None) is not None),
                                   ("--departs", getattr(args, "departs", None) is not None))
             if on]
    if given:
        raise Refusal("prefs: --axes takes no %s; it prints the axes file alone"
                      % " and no ".join(given))
    found, notes = in_effect(path, "prefs")
    err.writelines("prefs: warning: %s\n" % note for note in notes)
    shown = "the plugin" if found == SHIPPED else tree.tilde(found)
    try:
        with open(found, encoding="utf-8", newline="") as handle:
            text = handle.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise Refusal("prefs: the axes file %s cannot be read: %s" % (shown, exc)) from exc
    said = problems(text)
    if said:
        err.writelines("%s:%d: %s\n" % (tree.tilde(found), line, sentence)
                       for line, sentence in said)
        return 2
    out.write(text)
    err.write("prefs: axes from %s\n" % shown)
    return 0
