"""`trace`: which statements of the spec store the `.feature` tests of its repo cite.

A test's tags link it to statements: `@spec-N.K` and `@spec-N` cite, `@reverses-spec-N.K` and
`@reverses-spec-N` name removed statements, `@milestone-M`, `@pending` and `@manual` mark
it. The front matter of `SPEC.md` may rename each tag and name the folders read. `trace` reads
each test's tags with `gherkin.read_folder` and the log with `speclog.fold`, prints, and
stores nothing: it writes no file and starts no process. With
`--results` it reads each test's result from Cucumber JSON reports with
`cucumber.read`, and a statement in force reads `proven` or `contradicted`. Each entry below a
folder read is examined by `os.lstat`: a symbolic link (a folder, or a `.feature` entry) is
refused by name and never followed, and folders that exist and hold no scenario fail; either
exits 1, in the view and in `--lint`.

    cmd_trace(args, path, out, err) -> exit code
"""

import argparse
import os
import re
from typing import NamedTuple

from . import cucumber, gherkin, speclog
from . import record as rec
from .store import FOLDER, Refusal, display, front_value, ident_key, read_text

# The key naming the folders read, and its default.
FEATURES = "features"
# (key, role, default name) of each tag.
TAG_KEYS = (("tag-adr", "adr", "spec"), ("tag-reverses", "reverses", "reverses-spec"),
            ("tag-milestone", "milestone", "milestone"), ("tag-pending", "pending", "pending"),
            ("tag-manual", "manual", "manual"))
TAG_NAME = re.compile(r"[a-z][a-z0-9-]*\Z")
# The tail of a citing or reversing tag, N or N.K, and of a milestone tag; at
# most 9 digits a number, so a longer one is a malformed tail and never reaches int().
# A milestone is an integer from 0, since an existing product starts at milestone 0.
CITATION = re.compile(r"[1-9][0-9]{0,8}(?:\.(?:0|[1-9][0-9]{0,8}))?\Z")
MILESTONE = re.compile(r"(?:0|[1-9][0-9]{0,8})\Z")
DIGITS = re.compile(r"[0-9]+\Z")
# How a removal reads in its line.
REMOVED = {"replaces": "replaced", "retires": "retired"}
# The sentence of a symbolic link below a folder read: refused by name, never followed.
LINKED = "The path is a symbolic link; trace refuses a link and does not follow it."


class Settings(NamedTuple):
    """`folders` [(path, named)] read in order, `named` False for the default alone;
    `tags` {role: tag name}."""

    folders: tuple
    tags: dict


def settings(text, base):
    """The `Settings` of `SPEC.md`'s `text`, the store's top `base`; a Refusal naming the
    key whose value has another form, or both keys that hold one tag name."""
    raw = front_value(text, FEATURES)
    if raw is None:
        folders = ((os.path.join(base, FEATURES), False),)
    else:
        parts = raw.split(", ")
        if not raw or any(not part or part != part.strip() or "," in part
                          or os.path.isabs(part) for part in parts):
            raise Refusal("trace: the key features holds %r; it names one or more folders "
                          "relative to the store's top, separated by a comma and a space"
                          % raw)
        folders = tuple((os.path.normpath(os.path.join(base, part)), True) for part in parts)
        # A folder named twice would be read twice.
        for index, (folder, _) in enumerate(folders):
            if folder in [earlier for earlier, _ in folders[:index]]:
                raise Refusal("trace: the key features names %s twice" % parts[index])
    tags, owner = {}, {}
    for key, role, default in TAG_KEYS:
        value = front_value(text, key)
        value = default if value is None else value
        if not TAG_NAME.match(value):
            raise Refusal("trace: the key %s holds %r; a tag name matches [a-z][a-z0-9-]*"
                          % (key, value))
        if value in owner:
            raise Refusal("trace: the keys %s and %s both name the tag %s; each needs its own"
                          % (owner[value], key, value))
        tags[role], owner[value] = value, key
    # A bare tag that starts with a prefix tag's name and `-` would be read as both.
    for bare in ("pending", "manual"):
        for prefix in ("adr", "reverses", "milestone"):
            if tags[bare].startswith(tags[prefix] + "-"):
                raise Refusal("trace: the keys %s and %s overlap: the tag @%s would read as "
                              "both; name it so that it does not start with %s-"
                              % (owner[tags[prefix]], owner[tags[bare]], tags[bare],
                                 tags[prefix]))
    return Settings(folders, tags)


def milestone_number(text):
    """`--milestone M` as an integer from 0; argparse's usage error otherwise."""
    try:
        if DIGITS.match(text):
            return int(text)
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("%r is no milestone number, an integer from 0" % text)


class Tags(NamedTuple):
    """What a test's tags say: the tails of its citing and reversing tags, its
    milestones, whether it is pending or manual, and (tag, sentence) for each tag of a
    known name whose tail has another form."""

    cites: tuple
    reverses: tuple
    milestones: tuple
    pending: bool
    manual: bool
    bad: tuple


def read_tags(tags, names):
    """The `Tags` of `tags`, each with its `@`, under the tag `names` {role: name}. A
    tag matches the longest name it starts with, then a `-`; any other tag is ignored."""
    cites, reverses, milestones, bad = [], [], [], []
    roles = sorted(((names[role], role) for role in ("adr", "reverses", "milestone")),
                   key=lambda item: -len(item[0]))
    for tag in tags:
        for name, role in roles:
            if not tag.startswith("@%s-" % name):
                continue
            tail = tag[len(name) + 2:]
            if role == "milestone":
                if MILESTONE.match(tail):
                    milestones.append(int(tail))
                else:
                    bad.append((tag, "The tag `%s` holds no milestone number, an integer "
                                "from 0 of at most 9 digits." % tag))
            elif CITATION.match(tail):
                (cites if role == "adr" else reverses).append(tail)
            else:
                bad.append((tag, "The tag `%s` names no spec record N or statement N.K." % tag))
            break
    return Tags(tuple(cites), tuple(reverses), tuple(milestones),
                "@" + names["pending"] in tags, "@" + names["manual"] in tags, tuple(bad))


class Link(NamedTuple):
    """One test and what it links to: `cited` the statements in force its citations
    resolve to, `reversed` the removed statements it reverses, `stale` the statements the
    log knows that a citation of it names and that resolve to nothing in force, less those
    it reverses; `unknown` each citation, N or N.K, that names nothing the log
    knows."""

    test: gherkin.Test
    tags: Tags
    cited: frozenset
    reversed: frozenset
    stale: tuple
    unknown: tuple = ()

    @property
    def state(self):
        """`stale` when a citation is stale, else `anchored` when it cites a statement in
        force or reverses a removed one, else `stale` when a citation names nothing the log
        knows, else `free`."""
        if self.stale:
            return "stale"
        if self.cited or self.reversed:
            return "anchored"
        return "stale" if self.unknown else "free"


def accepted(state):
    """The numbers of the ADRs `state` holds as accepted or superseded."""
    return {number for number in state.logged
            if number in state.records and state.status(number) != "rejected"}


def named(tail, state, numbers):
    """The statements the accepted ADRs `numbers` added that `tail`, N or N.K, names."""
    number = int(tail.split(".")[0])
    if number not in numbers:
        return set()
    adds = state.records[number].adds
    return ({tail} & set(adds)) if "." in tail else set(adds)


def link(test, names, state, numbers):
    """The `Link` of `test` under the tag `names`, against the fold `state` whose
    accepted ADRs are `numbers`."""
    tags = read_tags(test.tags, names)
    reverses = set()
    for tail in tags.reverses:
        # A reworded statement's meaning is in force under its new identifier, so
        # reversing it is no reversal.
        reverses |= {ident for ident in named(tail, state, numbers)
                     if ident in state.removed and not speclog.resolve(ident, state)}
    cited, stale, unknown = set(), [], []
    for tail in tags.cites:
        found = speclog.resolve(tail, state)
        cited |= found
        if not found:
            known = named(tail, state, numbers)
            if not known and tail not in unknown:
                unknown.append(tail)
            stale += [ident for ident in sorted(known, key=ident_key)
                      if ident not in reverses and ident not in stale]
    return Link(test, tags, frozenset(cited), frozenset(reverses), tuple(stale),
                tuple(unknown))


def read_tests(folders, cwd=None, onlink=None, top=None):
    """([gherkin.Test], [problem line]) of `folders`, each a (path, named) pair: a default
    folder that does not exist gives nothing, and a named one a Refusal naming the key, its
    folder shown from `cwd` (the working folder where None). `onlink` and `top` are passed
    to `gherkin.read_folder`, so with both a folder that is a link, a dangling one too, or
    lies through one below `top` is passed to `onlink`."""
    found, problems = [], []
    for folder, given in folders:
        if not os.path.isdir(folder) and not (onlink is not None and top is not None
                                              and os.path.islink(folder)):
            if given:
                raise Refusal("trace: the key features names %s, which is not a folder"
                              % display(folder, cwd))
            continue
        tests, faults = gherkin.read_folder(folder, onlink, top)
        found += tests
        problems += faults
    return found, problems


def relative(line, base):
    """`line`, a path or a `path:line: sentence`, with `base/` cut from its start."""
    head = base.rstrip(os.sep) + os.sep
    return line[len(head):] if line.startswith(head) else line


def tested(tests, base, failed=frozenset()):
    """[(path, line, failed)] of `tests` by path and line, each path relative to `base` and
    each place once; `failed` True for each test whose (path, line) is in `failed`."""
    marked = {}
    for test in tests:
        place = (display(test.path, base), test.line)
        marked[place] = marked.get(place, False) or (test.path, test.line) in failed
    return [(path, line, marked[(path, line)]) for path, line in sorted(marked)]


def places(tests, base, failed=frozenset()):
    """`path:line, :line, path:line` of `tests` by path and line, each path relative to
    `base` and written once; ` failed` after the place of each test whose (path,
    line) is in `failed`."""
    parts, last = [], None
    for path, line, bad in tested(tests, base, failed):
        parts.append((":%d" % line if path == last else "%s:%d" % (path, line))
                     + (" failed" if bad else ""))
        last = path
    return ", ".join(parts)


def proof_of(ident, links, states=None):
    """(word, the citing tests, the failed {(path, line)}) of the statement in force
    `ident`, from every link; with `states` {(path, line): "passed" | "failed"} from
    `cucumber.outcomes`, `contradicted` when a citing test that is not pending failed,
    else `proven` when one passed. The word is `uncited`, `pending`, `cited`,
    `contradicted` or `proven`."""
    citing = [found for found in links if ident in found.cited]
    if not citing:
        return "uncited", [], set()
    failed = set()
    if all(found.tags.pending for found in citing):
        word = "pending"
    elif states is None:
        word = "cited"
    else:
        read = [states.get((found.test.path, found.test.line)) for found in citing
                if not found.tags.pending]
        failed = {(found.test.path, found.test.line) for found in citing
                  if not found.tags.pending
                  and states.get((found.test.path, found.test.line)) == "failed"}
        word = "contradicted" if failed else "proven" if "passed" in read else "cited"
    return word, [found.test for found in citing], failed


def statement_line(ident, links, base, states=None):
    """`<id>   <state>   <places>` of the statement in force `ident`, from `proof_of`,
    each failed test's place marked."""
    word, tests, failed = proof_of(ident, links, states)
    if not tests:
        return "%s   %s" % (ident, word)
    return "%s   %s   %s" % (ident, word, places(tests, base, failed))


def live_lines(idents, state, links, base, states=None):
    """The lines of the statements in force `idents`, the uncited ones of an ADR that
    holds `proof: none` apart, after `no proof expected:`; prints those a milestone
    added."""
    lines, apart = [], []
    for ident in sorted(idents, key=ident_key):
        line = statement_line(ident, links, base, states)
        none = state.records[state.live[ident][1]].proof == "none"
        (apart if none and not any(ident in found.cited for found in links)
         else lines).append(line)
    if apart:
        lines += ["no proof expected:"] + apart
    return lines


def removed_line(ident, state, links, base):
    """The line of the removed statement `ident` with its reversing tests."""
    kind, _by, number = state.removed[ident]
    reversing = [found.test for found in links if ident in found.reversed]
    return "%s   %s by spec record %d; %s" % (
        ident, REMOVED[kind], number,
        "reversed by " + places(reversing, base) if reversing else "no reversing test")


def stale_lines(links, base):
    """One line for each stale citation of each test, by path and line."""
    lines = []
    for found in sorted(links, key=lambda found: (found.test.path, found.test.line)):
        lines += ["stale: %s:%d cites %s" % (display(found.test.path, base), found.test.line,
                                             ident) for ident in found.stale]
    return lines


def statements(state, links, base, states=None):
    """The lines of the statements view: each statement in force, the uncited ones of
    an ADR that holds `proof: none` apart, each removal but an unbuilt one, each stale
    test and statement."""
    lines = live_lines(state.live, state, links, base, states)
    numbers = accepted(state)
    known = {ident for number in numbers for ident in state.records[number].adds}
    for ident in sorted(state.removed, key=ident_key):
        kind = state.removed[ident][0]
        # A rewording keeps the meaning and owes no reversing test.
        if kind in ("unbuilt", "rewords") or ident not in known:
            continue
        lines.append(removed_line(ident, state, links, base))
    return lines + stale_lines(links, base)


def milestone(number, names, links, base, out, states=None):
    """The tests tagged as milestone `number`, each as `<path>:<line> <name>`, then the
    statements they cite, each as the statements view prints it; with none, one line that says so."""
    tagged = sorted((found for found in links if number in found.tags.milestones),
                    key=lambda found: (found.test.path, found.test.line))
    if not tagged:
        out.write("trace: no test is tagged @%s-%d\n" % (names["milestone"], number))
        return 0
    for found in tagged:
        out.write("%s:%d %s\n" % (display(found.test.path, base), found.test.line,
                                   found.test.name))
    for ident in sorted(set().union(*(found.cited for found in tagged)), key=ident_key):
        out.write(statement_line(ident, links, base, states) + "\n")
    return 0


def tag_problems(tags, names, state, numbers):
    """(tag, sentence) for each citing or reversing tag that names no accepted ADR or no
    statement one added, and each reversing tag whose statements are all in force;
    each milestone tag whose milestone no line of the log opens."""
    for role, tails in (("adr", tags.cites), ("reverses", tags.reverses)):
        for tail in tails:
            tag, number = "@%s-%s" % (names[role], tail), int(tail.split(".")[0])
            found = named(tail, state, numbers)
            if number not in numbers:
                yield tag, "The tag `%s` names no accepted spec record." % tag
            elif not found:
                yield tag, "The tag `%s` names no statement spec record %d added." % (tag, number)
            elif role == "reverses" and all(speclog.resolve(ident, state) for ident in found):
                yield tag, _in_force(tag, tail, number, state)
    # A milestone tag names a milestone that a line of the log opens.
    opened = {number for number, (_title, line, _accept) in state.milestones.items() if line}
    for number in tags.milestones:
        if number not in opened:
            tag = "@%s-%d" % (names["milestone"], number)
            yield tag, "%s names no milestone the log opens" % tag


def _in_force(tag, tail, number, state):
    """The sentence for a reversing tag whose statements are in force, a reworded one
    under the identifier that reworded it."""
    if "." not in tail:
        return "The tag `%s` names spec record %d, whose statements are all still in force." % (
            tag, number)
    if tail in state.live:
        return "The tag `%s` names %s, which is still in force." % (tag, tail)
    return "The tag `%s` names %s, whose meaning is still in force as %s." % (
        tag, tail, ", ".join(sorted(speclog.resolve(tail, state), key=ident_key)))


def lint(problems, links, names, state, base, out, err):
    """Each problem of the files read and of their tags as `<path>:<line>: <sentence>`
    on `out`, a tag once per file at the first test that carries it, exit 1; each stale
    test one warning on `err`; clean is silent, exit 0."""
    lines, seen = [relative(problem, base) for problem in problems], set()
    numbers = accepted(state)
    for found in sorted(links, key=lambda found: (found.test.path, found.test.line)):
        where = "%s:%d" % (display(found.test.path, base), found.test.line)
        for tag, sentence in found.tags.bad + tuple(tag_problems(found.tags, names, state,
                                                                  numbers)):
            if (found.test.path, tag) not in seen:
                seen.add((found.test.path, tag))
                lines.append("%s: %s" % (where, sentence))
        if found.stale:
            err.write("%s: warning: the test is stale: it cites %s, which resolves to no "
                      "statement in force\n" % (where, ", ".join(found.stale)))
    for line in lines:
        out.write(line + "\n")
    return 1 if lines else 0


def no_scenario(read, tests, base, err):
    """Whether folders were `read` and gave no test; if so one line saying so on `err`."""
    if not read or tests:
        return False
    err.write("trace: no scenario was read under %s; a trace that reads none fails\n"
              % ", ".join(display(folder, base) for folder in read))
    return True


def fold(path):
    """The fold of the store's `spec/` beside `SPEC.md` at `path`, or a Refusal naming the
    file it cannot read."""
    try:
        return speclog.fold(os.path.join(os.path.dirname(os.path.abspath(path)), FOLDER))
    except (speclog.Unreadable, rec.Malformed) as exc:
        raise Refusal("trace: %s; `agentik spec render --check` lints the store" % exc)


def outcomes_of(found, tests, results):
    """(states, notes) of the result files `results` read against `tests` and the folders
    of the `Settings` `found`, as `cucumber.outcomes` gives them; (None, None) with none."""
    if not results:
        return None, None
    read = [path for folder, _ in found.folders if os.path.isdir(folder)
            for path in gherkin.feature_paths(folder)]
    return cucumber.outcomes(tests, [(given, cucumber.read(given)) for given in results], read)


def proof_view(path, results, cwd=None):
    """(state, links, states, notes, problems) of the store whose `SPEC.md` is `path`, its
    tests read from its folders and `results` read as `trace --results` reads them; a path a
    refusal names is shown from `cwd` (the working folder where None)."""
    base = os.path.dirname(os.path.abspath(path))
    found = settings(read_text(path), base)
    state = fold(path)
    numbers = accepted(state)
    tests, problems = read_tests(found.folders, cwd)
    links = [link(test, found.tags, state, numbers) for test in tests]
    states, notes = outcomes_of(found, tests, results)
    return state, links, states, notes, problems


def cmd_trace(args, path, out, err):
    """The statements view of the store whose `SPEC.md` is `path`; see the module
    docstring."""
    base = os.path.dirname(os.path.abspath(path))
    results = getattr(args, "results", None)
    target = getattr(args, "lint", None)
    if results and target is not None:
        raise Refusal("trace: --results reads with the statements view or --milestone M; "
                      "--lint reads no result file")
    found = settings(read_text(path), base)
    state = fold(path)
    numbers = accepted(state)
    refused = []

    def refuse(path):
        refused.append("%s:1: %s" % (path, LINKED))

    if target:
        folder = os.path.abspath(target)
        tests, problems = gherkin.read_folder(folder, refuse, base)
        read = [folder] if os.path.isdir(folder) else []
    else:
        tests, problems = read_tests(found.folders, onlink=refuse, top=base)
        read = [folder for folder, _ in found.folders if os.path.isdir(folder)]
    problems = refused + problems
    links = [link(test, found.tags, state, numbers) for test in tests]
    if target is not None:
        code = lint(problems, links, found.tags, state, base, out, err)
        return 1 if no_scenario(read, tests, base, err) else code
    if refused or (read and not tests):
        for problem in problems:
            err.write(relative(problem, base) + "\n")
        no_scenario(read, tests, base, err)
        return 1
    states, notes = outcomes_of(found, tests, results)
    for problem in problems:
        err.write(relative(problem, base) + "\n")
    for note in notes or ():
        err.write("trace: %s\n" % note)
    if getattr(args, "milestone", None) is not None:
        return milestone(args.milestone, found.tags, links, base, out, states)
    for line in statements(state, links, base, states):
        out.write(line + "\n")
    return 0
