"""`milestone open`: a milestone of the spec store, opened in its log, and what it owes
since the last acceptance.

`milestone open M --title T` appends the milestone's open line to `spec/log.jsonl`,
in the main working tree on the store's branch, then prints the view. `milestone open M`
prints the view of an open milestone and writes nothing: each statement added since the
last milestone's acceptance and each removed since, as `trace` prints them, then the stale
tests. `milestone open M --skeleton` prints a feature with one tagged `Rule` per added
statement and per reversal owed.

`milestone accept M --source S (--results FILE... | --no-results) [--manual WHO]` reads every folder of the `features` key and the result files, prints each reason that
refuses, and otherwise appends M's accept line: the date, each folder's commit, one digest
over the `.feature` files read, the log's length and the statements proven.

Both verbs read the tests by `trace`'s examination, `os.lstat`: a symbolic link below a
folder read (a folder, or a `.feature` entry) is refused by name and never followed, and
`milestone accept` refuses folders that exist and hold no scenario.

The module starts no process but git, through `store.bounded_err` and
`store.main_tree_only`, and runs no test or runner.

    cmd_milestone(args, path, out, err) -> exit code
"""

import argparse
import hashlib
import os

from . import cucumber, gherkin, speclog, store, trace
from .store import (GIT_TIMEOUT, Refusal, commit_texts, display, front_value, ident_key,
                    one_line, read_text)

VERB = "milestone open"
# The verb that accepts a milestone.
ACCEPT = "milestone accept"
# The removals a milestone owes a reversing test for.
OWED = ("replaces", "retires")
# The sentence of a symbolic link below a folder read: refused by name, never followed.
LINKED = "The path is a symbolic link; the milestone refuses a link and does not follow it."


def number(text):
    """M of `milestone open M`, an integer from 0 of at most 9 digits; argparse's
    usage error otherwise."""
    if trace.DIGITS.match(text) and len(text.lstrip("0")) <= 9:
        return int(text)
    raise argparse.ArgumentTypeError("%r is no milestone number, an integer from 0 of at "
                                     "most 9 digits" % text)


def last_acceptance(state):
    """The accept line of `state`'s log with the greatest line number, or None."""
    found = None
    for event in state.events:
        if event["event"] == "milestone-accept":
            found = event
    return found


class Owed:
    """What the log owes since the last acceptance. `last` its accept event or None;
    `added` the statements in force now that were not at it; `removed` {id: sentence} of
    those removed since by `replaces` or `retires` that were in force at it or reworded one
    that was. the view at the last acceptance holds `N.0` of each ADR
    converted later; milestone `number`, the first opened after a convert line that an
    acceptance precedes, owes the ADR's statements that no coverage row names as
    added and its `dropped` rows as removed, under `N.0`; `dropped` {`N.0`: N} of those."""

    def __init__(self, state, number=None):
        self.last, self.dropped = last_acceptance(state), {}
        if self.last is None:
            self.added, self.removed = sorted(state.live, key=ident_key), {}
            return
        # What was in force is the fold of the ADR events among the first `log` lines;
        # with `N.0` for each ADR converted after them.
        then = speclog.before(state, self.last["log"])
        owes = _owes(state, number)
        later = {n for n, line in state.converted.items() if line > self.last["log"]}
        rewrites = {ident for n in later | set(owes) for ident in state.records[n].adds}
        new = {ident for n in owes for ident in _unnamed(state.records[n]) if ident in state.live}
        self.added = sorted({ident for ident in state.live
                             if ident not in then.live and ident not in rewrites} | new,
                            key=ident_key)
        # A removal is owed when the statement was in force then, or reworded,
        # through one rewording or several, one that was: its meaning was delivered.
        removed = {}
        for ident in sorted(state.removed, key=ident_key):
            if state.removed[ident][0] not in OWED:
                continue
            if ident in then.live:
                removed[ident] = then.live[ident][0]
            elif ident not in then.removed and _rewords(ident, state, then):
                removed[ident] = _sentence(ident, state)
        # The sentences of N.0 the coverage rows drop, owed under N.0.
        for n in owes:
            dropped = [row.text for row in state.records[n].coverage if row.kind == "dropped"]
            if dropped:
                removed["%d.0" % n] = " ".join(dropped)
                self.dropped["%d.0" % n] = n
        self.removed = {ident: removed[ident] for ident in sorted(removed, key=ident_key)}

    def since(self, word):
        """`<word> since milestone K's acceptance:`, or since the log's start."""
        if self.last is None:
            return "%s since the log's start:" % word
        return "%s since milestone %d's acceptance:" % (word, self.last["milestone"])


def _owes(state, number):
    """{N: line} of each convert line that falls after the open line of every
    milestone opened before milestone `number`, and before its own. a convert
    line no acceptance precedes is owed by none, since the first acceptance after it
    delivers every statement in force."""
    _title, line, _accepted = state.milestones.get(number, (None, None, None))
    if line is None:
        return {}
    earlier = max((each[1][0] for each in state.milestones.values()
                   if each[1] is not None and each[1][0] < line[0]), default=0)
    first = min((at for at, event in enumerate(state.events, 1)
                 if event["event"] == "milestone-accept"), default=None)
    return {n: at for n, at in state.converted.items()
            if earlier < at < line[0] and first is not None and first < at}


def _unnamed(parsed):
    """The statements the converted ADR `parsed` adds that no coverage row names."""
    named = {ident for row in parsed.coverage for ident in row.statements}
    return [ident for ident in parsed.adds if ident not in named]


def _reversing(ident, links):
    """The tests that reverse `ident`, a dropped `N.0`, by name."""
    return [found for found in links if ident in found.tags.reverses]


def removed_line(ident, owed, state, links, base):
    """The line of the removal `ident` that `owed` lists; a dropped `N.0` with the
    tests that reverse it by name."""
    if ident not in owed.dropped:
        return trace.removed_line(ident, state, links, base)
    reversing = [found.test for found in _reversing(ident, links)]
    return "%s   dropped by spec record %d's conversion; %s" % (
        ident, owed.dropped[ident],
        "reversed by " + trace.places(reversing, base) if reversing else "no reversing test")


def _rewords(ident, state, then):
    """True when `ident` reworded, through one rewording or several, a statement in force
    in `then`. a statement a conversion adds from no sentence of `N.0` rewords
    nothing, so once retired it is owed by no milestone that never delivered it."""
    seen, todo = set(), [ident]
    while todo:
        new = todo.pop()
        for old, by in state.reworded.items():
            if new in by and old not in seen and _taken(old, new, state):
                if old in then.live:
                    return True
                seen.add(old)
                todo.append(old)
    return False


def _taken(old, new, state):
    """False where `old` is `N.0` of an ADR N converted and `new` is a statement its
    file adds that no coverage row names; True for every other rewording."""
    for n in state.converted:
        if old == "%d.0" % n and n in state.records:
            return new not in _unnamed(state.records[n])
    return True


def _sentence(ident, state):
    """The sentence an accepted ADR added as `ident`."""
    for parsed in state.records.values():
        if ident in parsed.adds:
            return parsed.adds[ident]
    return ""


def opened(state, number):
    """(title, open event) of milestone `number`; a Refusal when no line opens it or a line
    accepts it."""
    title, line, accepted = state.milestones.get(number, (None, None, None))
    if line is None:
        raise Refusal("%s: no line of the log opens milestone %d; `milestone open %d --title "
                      "T` opens it" % (VERB, number, number))
    if accepted is not None:
        raise Refusal("%s: milestone %d was accepted on %s; an accepted milestone owes "
                      "nothing" % (VERB, number, accepted[1]["date"]))
    return title, line[1]


def _as(verb, call, *args):
    """`call(*args)`, a `trace` or `cucumber` reader, whose Refusal names `verb`, not
    `trace`. for `milestone accept` it ends with `nothing written`, as the verb's
    other refusals do."""
    try:
        return call(*args)
    except Refusal as exc:
        said = str(exc)
        if said.startswith("trace: "):
            tail = "; nothing written" if verb == ACCEPT else ""
            raise Refusal("%s: %s%s" % (verb, said[len("trace: "):], tail)) from None
        raise


def _ours(call, *args):
    """`call(*args)`, a `trace` reader, whose Refusal names this verb, not `trace`."""
    return _as(VERB, call, *args)


def _tests(verb, folders, base):
    """(tests, problems, links) of `trace.read_tests` over `folders` by its `os.lstat`
    examination: `links` the symbolic links below a folder, and a folder that is one or lies
    through one below the store's top `base`, each refused, not read."""
    links = []
    tests, problems = _as(verb, trace.read_tests, folders, None, links.append, base)
    return tests, problems, links


def _unlinked(folder, base):
    """`gherkin.feature_paths` of `folder` by the `os.lstat` examination, which leaves each
    symbolic link out, and names nothing through a link below `base`; `_tests` has named
    them."""
    return gherkin.feature_paths(folder, None, lambda link: None, base)


def read(path):
    """(base, `trace.Settings`, tests, problems) of the store at `path`: everything the
    view reads that can be refused, so `--title` reads it before the lock. A symbolic link
    below a folder read is a Refusal naming each."""
    base = os.path.dirname(os.path.abspath(path))
    found = _ours(trace.settings, read_text(path), base)
    tests, problems, links = _tests(VERB, found.folders, base)
    if links:
        raise Refusal("%s: %s" % (VERB, "; ".join(
            "%s:1: %s" % (display(link, base), LINKED) for link in links)))
    return base, found, tests, problems


def view(path, state, number, err, given=None):
    """The lines of the view of the open milestone `number`; a problem of a test file
    read is one line on `err`. `given` is `read(path)`'s result, read again when None."""
    title, event = opened(state, number)
    base, found, tests, problems = given or read(path)
    numbers = trace.accepted(state)
    links = [trace.link(test, found.tags, state, numbers) for test in tests]
    for problem in problems:
        err.write(trace.relative(problem, base) + "\n")
    owed = Owed(state, number)
    lines = ["milestone %d: %s, opened %s" % (number, title, event["date"])]
    added = trace.live_lines(owed.added, state, links, base)
    if added:
        lines += [owed.since("added")] + added
    if owed.removed:
        lines += [owed.since("removed")] + [removed_line(ident, owed, state, links, base)
                                            for ident in owed.removed]
    return lines + trace.stale_lines(links, base)


def skeleton(path, state, number):
    """The lines of a feature for the open milestone `number`, under the store's tag
    names: one `Rule` for each added statement but those of a `proof: none` ADR, then one
    for each removed statement, each with its tag."""
    title, _event = opened(state, number)
    base = os.path.dirname(os.path.abspath(path))
    names = _ours(trace.settings, read_text(path), base).tags
    owed = Owed(state, number)
    lines = ["@%s-%d" % (names["milestone"], number), "Feature: %s" % title]
    for ident in owed.added:
        sentence, adding, _area = state.live[ident]
        if state.records[adding].proof != "none":
            lines += ["", "  @%s-%s" % (names["adr"], ident),
                      "  Rule: %s %s" % (ident, sentence)]
    for ident, sentence in owed.removed.items():
        lines += ["", "  @%s-%s" % (names["reverses"], ident),
                  "  Rule: %s no longer holds: %s" % (ident, sentence)]
    return lines


def _open(path, number, title, err):
    """Append milestone `number`'s open line under the write lock, after the lint; a
    Refusal, nothing written, for a milestone the log names already or one not above every
    milestone it holds. Returns the state after the write."""
    spec = store.of_view(path)
    with store.held(spec, VERB, err):
        store.sound(spec, VERB)
        state = store.state_of(spec, VERB)
        _title, line, _accepted = state.milestones.get(number, (None, None, None))
        if line is not None:
            raise Refusal("%s: milestone %d was opened on %s; `milestone open %d` without "
                          "--title prints its view; nothing written"
                          % (VERB, number, line[1]["date"], number))
        if state.milestones and number <= max(state.milestones):
            raise Refusal("%s: milestone %d is not above milestone %d, the highest the log "
                          "holds; nothing written" % (VERB, number, max(state.milestones)))
        event = {"event": "milestone-open", "milestone": number, "date": store.today(),
                 "title": title}
        commit_texts([(spec.log, store.log_text(spec, [event]))])
        return store.state_of(spec, VERB)


# The variables that point git at a repo; each git call of the verb runs without
# them, so the repo is found from the folder alone.
POINTERS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
            "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE",
            "GIT_PREFIX")
# What git prints, under LC_ALL=C, when no repo holds the folder.
NO_REPO = "not a git repository (or any "


def _git(argv, cwd):
    """(code, stdout, stderr) of `git argv` in `cwd`, run without POINTERS and under
    LC_ALL=C, or None where git cannot start; a Refusal past GIT_TIMEOUT."""
    env = {name: value for name, value in os.environ.items()
           if name not in POINTERS and name != "LANGUAGE"}
    env["LC_ALL"] = "C"
    try:
        return store.bounded_err(["git"] + argv, GIT_TIMEOUT, cwd=cwd, env=env)
    except OSError:
        return None
    except store.TimeoutExpired:
        raise Refusal("%s: git did not answer within %d s in %s; nothing written"
                      % (ACCEPT, GIT_TIMEOUT, display(cwd))) from None


def _failed(verb, said, cwd, base):
    """The Refusal for a git call that failed inside a repo."""
    told = (said[2].strip().splitlines() or ["exit %d" % said[0]])[0]
    return Refusal("%s: git %s failed in %s: %s; nothing written"
                   % (ACCEPT, verb, display(cwd, base), told))


def _top(folder, base):
    """The top folder of the git repo nearest above `folder`, or None where git cannot
    start or says no repo holds it. Any other failure of git is a Refusal."""
    said = _git(["rev-parse", "--show-toplevel"], folder)
    if said is None or (said[0] != 0 and NO_REPO in said[2]):
        return None
    if said[0] != 0 or not said[1].strip("\n"):
        raise _failed("rev-parse", said, folder, base)
    return os.path.realpath(said[1].strip("\n"))


def _repo(folder, base):
    """(top, commit) of the git repo that holds `folder`: (None, None) where `_top` is
    None; commit None where HEAD names no commit. Any other failure of git is a Refusal."""
    top = _top(folder, base)
    if top is None:
        return None, None
    head = _git(["rev-parse", "--verify", "-q", "HEAD"], folder)
    if head is None or (head[0] != 0 and (head[0] != 1 or head[2].strip())):
        raise _failed("rev-parse", head or (1, "", ""), folder, base)
    commit = head[1].strip() if head[0] == 0 else ""
    return top, commit or None


def _identity(path):
    """(st_dev, st_ino) of the file or folder `path` names, links followed, or None
    where it cannot be read."""
    try:
        found = os.stat(path)
    except OSError:
        return None
    return found.st_dev, found.st_ino


def _above(path):
    """The identities of `path` and of each folder above it, nearest first."""
    found, here = [], os.path.abspath(path)
    while True:
        identity = _identity(here)
        if identity is not None:
            found.append(identity)
        up = os.path.dirname(here)
        if up == here:
            return found
        here = up


def _changed(top, folder, base):
    """Reason 7: ({identity: "modified" | "untracked"} of each file or folder git
    reports below `folder` in the repo at `top`, staged changes among them, `??` and `!!`
    read untracked; [path] of each `.feature` file reported deleted that no longer
    exists)."""
    # A submodule is reported when its commit differs from the one recorded, never
    # for a change inside it, which its own repo reports.
    said = _git(["--no-optional-locks", "status", "--porcelain=v1", "-z",
                 "--untracked-files=all", "--ignored=matching", "--ignore-submodules=dirty",
                 "--", "."], folder)
    if said is None or said[0] != 0:
        raise _failed("status", said or (1, "", ""), folder, base)
    found, deleted = {}, []
    entries = said[1].split("\0")
    index = 0
    while index < len(entries):
        entry = entries[index]
        index += 1
        if len(entry) < 4:
            continue
        code, rel = entry[:2], entry[3:]
        if code[0] in "RC":
            index += 1  # a rename's or copy's source path follows
        path = os.path.join(top, rel)
        identity = _identity(path)
        if identity is not None:
            found.setdefault(identity, "untracked" if code in ("??", "!!") else "modified")
        elif "D" in code and rel.endswith(".feature") and not os.path.lexists(path):
            deleted.append(path)
    return found, deleted


def _links(folder, base):
    """(top, recorded) of each repo checked out at a gitlink, a submodule's among
    them, that the index of the repo holding `folder` records below it;
    `recorded` the commits that repo records for it, in its index and at its HEAD."""
    said = _git(["ls-files", "-s", "-z", "--", "."], folder)
    if said is None or said[0] != 0:
        raise _failed("ls-files", said or (1, "", ""), folder, base)
    found = []
    for entry in said[1].split("\0"):
        mode, _space, rest = entry.partition(" ")
        if mode != "160000" or "\t" not in rest:
            continue
        rel = rest.split("\t", 1)[1]
        path = os.path.join(folder, rel)
        top = _top(path, base) if os.path.isdir(path) else None
        if top is not None and _identity(top) == _identity(path):
            recorded = {rest.split(" ", 1)[0]}
            head = _git(["rev-parse", "-q", "--verify", "HEAD:./" + rel], folder)
            if head is not None and head[0] == 0 and head[1].strip():
                recorded.add(head[1].strip())
            found.append((top, sorted(recorded)))
    return found


def _nested(folder, base):
    """The top of each repo below `folder`, `folder` aside, found by its `.git`
    entry: a repo no gitlink records, untracked or ignored, among them."""
    found = []
    for here, dirs, files in os.walk(folder):
        held = ".git" in dirs or ".git" in files
        if ".git" in dirs:
            dirs.remove(".git")
        if not held or _identity(here) == _identity(folder):
            continue
        own = _top(here, base)
        if own is not None and _identity(own) == _identity(here):
            found.append(own)
    return found


def _moved(top, recorded, base):
    """({identity: "modified"} of each file that differs between a commit of
    `recorded` and the working tree of the repo at `top`, [path] of each `.feature` file
    deleted between them). A commit the repo lacks reads the whole repo modified."""
    found, deleted = {}, []
    head = _git(["rev-parse", "-q", "--verify", "HEAD"], top)
    for commit in recorded:
        if head is not None and head[0] == 0 and head[1].strip() == commit:
            continue
        held = _git(["cat-file", "-e", commit + "^{commit}"], top)
        if held is None or held[0] != 0:
            found.setdefault(_identity(top), "modified")
            continue
        said = _git(["diff", "--no-ext-diff", "--no-renames", "--name-status", "-z", commit,
                     "--", "."], top)
        if said is None or said[0] != 0:
            raise _failed("diff", said or (1, "", ""), top, base)
        entries = said[1].split("\0")
        for code, rel in zip(entries[0::2], entries[1::2]):
            path = os.path.join(top, rel)
            identity = _identity(path)
            if identity is not None:
                found.setdefault(identity, "modified")
            elif code == "D" and rel.endswith(".feature") and not os.path.lexists(path):
                deleted.append(path)
    return found, deleted


def _gone(path, folder):
    """`path`, deleted, as below `folder`, or None where it is not below it. Its
    place is found from its nearest existing parent, by identity."""
    tail, here = [], path
    while not os.path.lexists(here):
        tail.insert(0, os.path.basename(here))
        here = os.path.dirname(here)
    mark, names = _identity(folder), []
    while True:
        if _identity(here) == mark:
            return os.path.join(folder, *(names + tail))
        up = os.path.dirname(here)
        if up == here:
            return None
        names.insert(0, os.path.basename(here))
        here = up


def _word(file, changed):
    """What `changed` says of `file`: the word of the entry that is the file or the
    nearest folder above it, or None."""
    return next((changed[each] for each in _above(file) if each in changed), None)


class Owners:
    """What the nearest repo above each file read says of it, where that repo is
    not the folder's; each folder and each repo is asked once. a repo at a
    gitlink alone answers for its files."""

    def __init__(self, base):
        self.base, self.tops, self.changed, self.linked = base, {}, {}, set()

    def word(self, file, top, changed):
        """The word the repo nearest above `file` says of it where that repo is not `top`,
        the folder's; else, or where that repo is no gitlink's and says none, the word of
        `changed`, the folder's repo; None for no word."""
        here = os.path.dirname(file)
        if here not in self.tops:
            self.tops[here] = _top(here, self.base)
        own = self.tops[here]
        if own is None or (top is not None and _identity(own) == _identity(top)):
            return _word(file, changed)
        self.ask(own)
        word = _word(file, self.changed[own][0])
        return word if word or own in self.linked else _word(file, changed)

    def ask(self, own, recorded=None):
        """What the repo at `own` reports, and each repo at a gitlink below it, so a
        deletion in one where no file is read is seen. a repo at a gitlink also
        reports each file that differs from the commits `recorded` for it."""
        if own in self.changed:
            return
        found, deleted = _changed(own, own, self.base)
        if recorded is not None:
            self.linked.add(own)
            moved, gone = _moved(own, recorded, self.base)
            for identity, word in moved.items():
                found.setdefault(identity, word)
            deleted = deleted + gone
        self.changed[own] = found, deleted
        for link, commits in _links(own, self.base):
            self.ask(link, commits)

    def deleted(self):
        """Each path the repos asked report deleted."""
        return [path for _found, gone in self.changed.values() for path in gone]


def _digest(texts):
    return "sha256:" + hashlib.sha256(texts).hexdigest()


def _names(text, found):
    """Each folder of `found.folders` as the `features` key names it."""
    raw = front_value(text, trace.FEATURES)
    return raw.split(", ") if raw is not None else [trace.FEATURES] * len(found.folders)


class Acceptance:
    """What `milestone accept` reads and finds for milestone `number`: `reasons`
    the lines in order, `notes` those of `cucumber.outcomes`, and, with no reason,
    `event` the line to append."""

    def __init__(self, path, state, number, given, options):
        base, found, reports, digests = given
        self.base, self.names, self.number = base, found.tags, number
        self.reasons, self.notes, self.event = [], [], None
        title, line, accepted = state.milestones.get(number, (None, None, None))
        if line is None:
            self.reasons = ["no line of the log opens milestone %d; `milestone open %d "
                            "--title T` opens it" % (number, number)]
            return
        if accepted is not None:
            self.reasons = ["milestone %d was accepted on %s, at line %d of the log"
                            % (number, accepted[1]["date"], accepted[0])]
            return
        self.title = title
        source, manual, no_results = options
        self.manual, self.no_results = manual is not None, no_results
        tests, problems, links = _tests(ACCEPT, found.folders, base)
        problems = ["%s:1: %s" % (link, LINKED) for link in links] + problems
        folders = [(folder, name) for (folder, _), name in
                   zip(found.folders, _names(read_text(path), found)) if os.path.isdir(folder)]
        paths = [file for folder, _ in folders for file in _unlinked(folder, base)]
        hashes = {}
        for file in paths:
            try:
                with open(file, "rb") as handle:
                    hashes[file] = hashlib.sha256(handle.read()).hexdigest()
            except OSError as exc:
                if not any(problem.startswith(file + ":") for problem in problems):
                    problems.append("%s:1: The file cannot be read: %s."
                                    % (file, exc.strerror or exc))
        numbers = trace.accepted(state)
        self.links = [trace.link(test, found.tags, state, numbers) for test in tests]
        self.states = {}
        if not no_results:
            self.states, self.notes = _as(ACCEPT, cucumber.outcomes, tests, reports, paths)
        # Reason 2: a file the reader refuses, or another problem of a folder read.
        self.reasons += [trace.relative(problem, base) for problem in problems]
        if folders and not tests:
            self.reasons.append("no scenario was read under %s; a milestone that reads none "
                                "is refused" % ", ".join(display(folder, base)
                                                         for folder, _ in folders))
        # Reason 3, then 4: the milestone's tests.
        self.mine = sorted((each for each in self.links if number in each.tags.milestones),
                           key=lambda each: (each.test.path, each.test.line))
        if not self.mine:
            self.reasons.append("no test holds @%s-%d" % (self.names["milestone"], number))
        for each in self.mine:
            if each.tags.pending or self.passed(each):
                continue
            got = self.states.get((each.test.path, each.test.line))
            self.reasons.append("%s %s" % (self.place(each.test), (
                "did not pass" if got == "failed"
                else "is @%s, and --manual names who checked it" % self.names["manual"]
                if each.tags.manual else "has no result")))
        # Reason 5: each stale test.
        self.reasons += trace.stale_lines(self.links, base)
        # Reason 6: each removal owed with no reversing test that counted as passed.
        owed = Owed(state, number)
        for ident in owed.removed:
            if ident in owed.dropped:
                # A dropped N.0, reversed by name.
                if not any(not each.tags.pending and self.passed(each)
                           for each in _reversing(ident, self.links)):
                    self.reasons.append("%s dropped by spec record %d's conversion; no reversing "
                                        "test passed" % (ident, owed.dropped[ident]))
                continue
            if not any(ident in each.reversed and not each.tags.pending
                       and self.passed(each) for each in self.links):
                kind, _adding, by = state.removed[ident]
                self.reasons.append("%s %s by spec record %d; no reversing test passed"
                                    % (ident, trace.REMOVED[kind], by))
        # Reason 7: each file read that git reports as modified, staged or untracked
        # in the folder's repo and in the file's own repo where that is another.
        commits, owners = {}, Owners(base)
        for folder, name in folders:
            top, commits[name] = _repo(folder, base)
            changed, deleted = _changed(top, folder, base) if top is not None else ({}, [])
            # Each repo at a gitlink below the folder is asked, files read or none.
            for link, recorded in _links(folder, base) if top is not None else ():
                owners.ask(link, recorded)
            for file in _unlinked(folder, base):
                word = owners.word(file, top, changed)
                if word:
                    self.reasons.append("%s is %s" % (display(file, base), word))
            # Each repo below the folder that no gitlink records, untracked or
            # ignored, is asked for deletions; after the word loop, so a file in a
            # gitlink of such a repo stays untracked.
            for own in _nested(folder, base) if top is not None else ():
                owners.ask(own)
            # A file deleted and not committed, which the commit holds and the
            # digest lacks.
            gone = {_gone(path, folder) for path in deleted + owners.deleted()}
            self.reasons += ["%s is deleted" % display(path, base)
                             for path in sorted(gone - {None})]
        if self.reasons:
            return
        self.proven = [] if no_results else sorted(
            (ident for ident in state.live if self.word(ident) == "proven"), key=ident_key)
        relative = sorted((os.path.relpath(file, base).replace(os.sep, "/"), digest)
                          for file, digest in hashes.items())
        self.event = {"event": "milestone-accept", "milestone": number, "date": store.today(),
                      "digest": _digest("".join("%s\0%s\n" % pair for pair in relative)
                                        .encode("utf-8", "surrogateescape")),
                      "source": source, "commits": commits, "log": len(state.events),
                      "proven": self.proven}
        if not no_results:
            self.event["results"] = digests
        if manual is not None:
            self.event["manual"] = manual

    def passed(self, found):
        """Whether the test of the link `found` counts as passed. `--manual`
        counts a `@manual` test that no report read shows failed; `--no-results` alone
        counts no `@manual` test."""
        got = self.states.get((found.test.path, found.test.line))
        if found.tags.manual and self.manual:
            return got != "failed"
        if self.no_results:
            return not found.tags.pending and not found.tags.manual
        return got == "passed"

    def place(self, test):
        return "%s:%d" % (display(test.path, self.base), test.line)

    def word(self, ident):
        """The state `trace --results` prints for the statement in force `ident`."""
        return trace.statement_line(ident, self.links, self.base, self.states).split("   ")[1]


def _read_accept(args, path):
    """What `milestone accept` reads before the lock, each part that can refuse: the
    flags, the checkout, the front matter's keys and the result files."""
    if args.title is not None or args.skeleton:
        raise Refusal("%s: --title and --skeleton belong to milestone open; nothing written"
                      % ACCEPT)
    if args.source is None:
        raise Refusal("%s: --source names who accepts the milestone; nothing written"
                      % ACCEPT)
    if not args.results and not args.no_results:
        raise Refusal("%s: name the result files with --results FILE..., or --no-results to "
                      "accept on a person's word; nothing written" % ACCEPT)
    source = one_line(args.source, ACCEPT, "--source")
    manual = one_line(args.manual, ACCEPT, "--manual") if args.manual is not None else None
    for flag, value in (("--source", source), ("--manual", manual)):
        if value is not None and speclog.CONTROL.search(value):
            raise Refusal("%s: %s holds a control character; nothing written" % (ACCEPT, flag))
    store.main_tree_only(store.of_view(path), ACCEPT)
    base = os.path.dirname(os.path.abspath(path))
    found = _as(ACCEPT, trace.settings, read_text(path), base)
    reports, digests, seen = [], [], set()
    for given in args.results or ():
        # A file named twice is read once; two files with the same bytes stay two.
        identity = _identity(given)
        if identity in seen:
            continue
        seen.add(identity)
        reports.append((given, _as(ACCEPT, cucumber.read, given)))
        try:
            with open(given, "rb") as handle:
                digests.append(_digest(handle.read()))
        except OSError as exc:
            raise Refusal("%s: %s cannot be read: %s; nothing written"
                          % (ACCEPT, given, exc.strerror or exc)) from None
    return (base, found, reports, digests), (source, manual, bool(args.no_results))


def accept(args, path, out, err):
    """`milestone accept M`; see the module docstring."""
    given, options = _read_accept(args, path)
    spec = store.of_view(path)
    with store.held(spec, ACCEPT, err):
        store.sound(spec, ACCEPT)
        state = store.state_of(spec, ACCEPT)
        found = Acceptance(path, state, args.number, given, options)
        for note in found.notes:
            err.write("%s: %s\n" % (ACCEPT, note))
        if found.reasons:
            for reason in found.reasons + ["nothing written"]:
                err.write("%s: %s\n" % (ACCEPT, reason))
            return 1
        commit_texts([(spec.log, store.log_text(spec, [found.event]))])
    out.write("Accepted milestone %d: %s; %d tests, %d statements proven; log %d\n"
              % (args.number, found.title, len(found.mine), len(found.proven),
                 found.event["log"]))
    # A statement in force that a test outside the milestone contradicts is a warning.
    for ident in sorted(state.live, key=ident_key):
        if found.word(ident) == "contradicted":
            failed = [each.test for each in found.links if ident in each.cited
                      and not each.tags.pending
                      and found.states.get((each.test.path, each.test.line)) == "failed"]
            err.write("%s: %s is contradicted by %s\n"
                      % (ACCEPT, ident, trace.places(failed, found.base)))
    store.list_gates(spec, ACCEPT, out, err)
    return 0


def cmd_milestone(args, path, out, err):
    """`milestone open M`, with `--title T` or `--skeleton`; `milestone
    accept M`; see the docstring."""
    if getattr(args, "action", "open") == "accept":
        return accept(args, path, out, err)
    for flag, given in (("--source", getattr(args, "source", None) is not None),
                        ("--results", getattr(args, "results", None)),
                        ("--no-results", getattr(args, "no_results", False)),
                        ("--manual", getattr(args, "manual", None) is not None)):
        if given:
            raise Refusal("%s: %s belongs to milestone accept; nothing written" % (VERB, flag))
    number = args.number
    if args.title is not None:
        title = one_line(args.title, VERB, "--title")
        if speclog.CONTROL.search(title):
            raise Refusal("%s: --title holds a control character; nothing written" % VERB)
        store.main_tree_only(store.of_view(path), VERB)
        given = read(path)
        state = _open(path, number, title, err)
        out.writelines(line + "\n" for line in view(path, state, number, err, given))
        store.list_gates(store.of_view(path), VERB, out, err)
        return 0
    state = store.state_of(store.of_view(path), VERB)
    lines = skeleton(path, state, number) if args.skeleton else view(path, state, number, err)
    out.writelines(line + "\n" for line in lines)
    return 0
