"""`agentik spec status`: each id's state, and the revisions that wait for an intake.

    agentik spec status [<key>] [--statements FILE]... [--json | --write] [--repo DIR]
    agentik spec status --check [--json] [--repo DIR]
    agentik spec status --check --send CHECKOUT [--repo DIR]

`--repo DIR`, in either form, takes the place of the working folder: the records holder is
found from `DIR` as from inside it, the checkout's own spec store is the one at the top of the
git checkout `DIR` stands in (not looked up, as the store's verbs read `--repo`), and a path a
form prints is made as it is made from inside `DIR`; a `DIR` that is no folder, or in no git
checkout, is exit 2. No function changes the process's working folder.

The first form gives each sentence and quality of a key the first of the ten states of
`states.STATES` that applies, the key's open questions, its open proposals (each marked `stale`
or not) and its closed ones, for the key named or for each key of the records holder that has
an intake log, in name order. `--statements` is read as `allocation --check` reads it; with
none, the working checkout's own spec store is read with its proof and no result file. It
exits 0 whatever the states; a usage error, a log or a list its reader refuses is exit 2, in
the words `allocation --check` has for it. `--json` prints one `agentik.spec.status/1` object;
with neither `--json` nor `--write` it prints each key's `STATUS.md` bytes, and writes nothing.
`--write` writes `requirements/<key>/STATUS.md` of each key whole (a temp file in its folder,
then a rename) where its bytes differ, after every key's refusals are passed: a line in force
that names a repo with no list given, a `STATUS.md` that is a link or no file, a folder that
cannot be written, a file or folder flagged immutable or append-only; then every key's temp
file is made, and only then are they renamed.

The scan and optional session sender are in `status_check`.
"""

import json
import os
import stat
import sys

import reqlint

from . import environment, fs, options, status_check
from .fs import within
from .journal import Refusal
from .requirements import error_object, holder_of
from .status_check import REPO, read_front, repo_value, start_of

STATES_SCHEMA = "agentik.spec.status/1"
FILE_FORMAT = "agentik.spec-status/1"
NAME = "STATUS.md"
# a cell's text made harmless: a backslash, `|`, a backquote and `<` escaped, each line break
# a space, those that `str.splitlines` splits on among them
CELL = str.maketrans(dict({"\\": "\\\\", "|": "\\|", "`": "\\`", "<": "&lt;"},
                          **dict((c, " ") for c in "\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029")))
# the flags that keep a rename from replacing a file (absent where the system has none)
HELD = 0
for _flag in ("UF_IMMUTABLE", "SF_IMMUTABLE", "UF_APPEND", "SF_APPEND"):
    HELD |= getattr(stat, _flag, 0)


def parse_states(argv):
    """(key or None, the --statements values, as_json, write, DIR or None) of the states'
    form; a Refusal for a usage error."""
    words, files, as_json, write, repo = [], [], False, False, None
    for arg in options.parse("status", argv).items:
        word, name = arg.word, arg.name
        if name == "--json" and not as_json:
            as_json = True
        elif name == "--write" and not write:
            write = True
        elif name == "--statements":
            value = arg.require("status", Refusal)
            if value == "-" and "-" in files:
                raise Refusal("--statements - reads standard input once, and it is given twice")
            files.append(value)
        elif name == REPO:
            repo = repo_value(arg, repo)
        elif name is not None:
            raise Refusal("no option `%s`; agentik spec status --help" % reqlint.shown(word))
        else:
            words.append(word)
    if len(words) > 1:
        raise Refusal("status takes one key or none; agentik spec status --help")
    if as_json and write:
        raise Refusal("--json and --write are two forms; give one; agentik spec status --help")
    return (words[0] if words else None), files, as_json, write, repo


def own_lists(start=None, given=False):
    """{repo: (live, removed)} of the own spec store of the checkout `start` (the working
    folder where None) stands in, read with its proof and no result file; empty where it has
    none. With `given` (`start` is `--repo DIR`), the store at the top of DIR's checkout, not
    looked up, as the store's verbs read `--repo`; else the store the bounded lookup finds from
    `start`. A path a refusal of that read names is shown from `start`, as from inside it."""
    from . import statement_lists, store
    try:
        here = store.place(start) if given else store.found(
            os.getcwd() if start is None else start)
        obj = store.statements_answer(here, True, [], cwd=start) if here.exists() else None
    except store.Refusal as exc:
        raise Refusal("the working checkout's spec store cannot be read: %s" % exc.message,
                      "bad_statements") from exc
    if obj is None:
        return {}
    repo, live, removed = statement_lists.index("the store", obj)
    return {repo: (live, removed)}


def key_object(key, found):
    """The object of one key in `agentik.spec.status/1`, from its `states.KeyStates`."""
    return {
        "key": key, "revision": found.revision, "counts": found.counts,
        "ids": [{"id": s.id, "state": s.state, "due": s.due, "line": s.line, "held": s.held,
                 "proposals": s.proposals,
                 "statements": [{"statement": t.value, "in_force": t.in_force,
                                 "proof": t.proof, "left": t.left} for t in s.statements],
                 "reason": s.reason} for s in found.ids],
        "removed": [{"id": s.id, "revision": s.reason["revision"], "line": s.line,
                     "statements": s.reason["statements"]} for s in found.removed],
        "questions": found.questions,
        "proposals": [dict(p.record, stale=p.id in found.stale) for p in found.proposals],
        "closed": [{"id": p.id, "kind": p.record["kind"], "against": p.record["against"],
                    "closed": p.close["closed"], "revision": p.close["revision"],
                    "as": p.close.get("as"), "text": p.close.get("text")}
                   for p in found.closed]}


def cell(text):
    """A table cell's text: the record's text with a backslash, `|`, a backquote and `<`
    escaped and each line break a space, so that no text closes the cell, opens a code span or
    a comment, or starts a line of its own."""
    return ("" if text is None else str(text)).translate(CELL)


def table(head, rows):
    """The lines of a table: its head, its rule, and a line for each row, each cell made
    harmless."""
    found = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    found.extend("| " + " | ".join(cell(c) for c in row) + " |" for row in rows)
    return found


def said(statement):
    """A statement of a line, `<repo>/<N.K>` with its proof word."""
    from . import states
    if not statement.in_force:
        return "%s (not in force)" % statement.value
    word = states.word_of(statement)
    if word is None:
        return "%s (not read)" % statement.value
    if not states.expects(statement):
        return "%s (%s, no proof expected)" % (statement.value, word)
    return "%s (%s)" % (statement.value, word)


def named(proposal, kinds):
    return "%s (%s)" % (proposal, kinds.get(proposal, "not in the log"))


def reason_of(item, kinds):
    """The reason cell of an id, built from its reason's values alone."""
    why, state = item.reason, item.state
    if state == "removed":
        head = "removed at revision %d" % why["revision"]
        return "; ".join([head] + ([", ".join(said(t) for t in item.statements)]
                                   if item.statements else []))
    if state == "held":
        return "held by " + ", ".join(why["questions"])
    if state in ("question", "diverged"):
        return ", ".join(named(p["id"], kinds) for p in why["proposals"])
    if state == "owed":
        close = why["closed"]
        return "owed since revision %d" % why["since"] + (
            "; %s closed: %s" % (named(close["proposal"], kinds), close["closed"])
            if close else "")
    if state == "deferred":
        return "deferred: " + why["deferred"]
    if state == "suspect":
        return "; ".join(why["left"])
    parts = []
    if item.statements:
        parts.append(", ".join(said(t) for t in item.statements))
    if why.get("choices"):
        parts.append("choices %s, not read in force" % ", ".join(why["choices"]))
    if not parts:
        parts.append("no statement")
    if "proposal" in why:
        parts.append(named(why["proposal"], kinds))
    return "; ".join(parts)


def title_of(place, revision):
    """The title of the key's frozen copy of `revision`, or None where it cannot be read."""
    if revision is None:
        return None
    path = os.path.join(place.keydir, "%d.md" % revision)
    if not os.path.isfile(path) or not within(place.folder, path):
        return None
    doc = read_front(path)
    return doc.value("title") if doc is not None else None


def file_text(key, title, found, lists):
    """The bytes of `STATUS.md` of one key, as text: the same inputs give the same text."""
    from . import states
    kinds = dict((p.id, p.record["kind"]) for p in list(found.proposals) + list(found.closed))
    head = "# " + cell(key) + ("" if title is None else ": " + cell(title))
    head += ", no revision taken in" if found.revision is None else \
        ", revision %d" % found.revision
    lines = ["<!-- %s: generated by agentik spec status --write; do not edit -->"
             % FILE_FORMAT, "", head, "",
             ", ".join("%s %d" % (s, found.counts[s]) for s in states.STATES)]

    def part(title_, head_, rows):
        if rows:
            lines.extend(["", "## " + title_, ""] + table(head_, rows))
    part("States", ("id", "state", "reason"),
         [(s.id, s.state, reason_of(s, kinds)) for s in found.ids])
    part("Open questions", ("question", "ids"),
         [(q, ", ".join(ids) if isinstance(ids, list) else ids)
          for q, ids in found.questions.items()])
    part("Open proposals", ("proposal", "kind", "ids", "from", "reason", "proposed", "stale"),
         [(p.id, p.record["kind"], ", ".join(p.record["against"]), p.record["from"],
           p.record["reason"], p.record.get("proposed") or "",
           "stale" if p.id in found.stale else "") for p in found.proposals])
    part("Closed proposals", ("proposal", "kind", "closed", "revision", "answer"),
         [(p.id, p.record["kind"], p.close["closed"], p.close["revision"],
           "; ".join(([("as " + p.close["as"])] if p.close.get("as") else [])
                     + ([p.close["text"]] if p.close.get("text") else [])))
          for p in found.closed])
    part("Removed", ("id", "revision", "statements"),
         [(s.id, s.reason["revision"], ", ".join(said(t) for t in s.statements))
          for s in found.removed])
    part("Not read", ("repo", "why"),
         [(r, "its list holds no proof" if r in lists else "no list given")
          for r in sorted(found.unread)])
    return "\n".join(lines) + "\n"


def target_of(place, key):
    """The path of the key's `STATUS.md`; a Refusal where it is a link or no file, or where
    its folder cannot be written."""
    path = os.path.join(place.keydir, NAME)
    shown = "requirements/%s/%s" % (key, NAME)
    if os.path.islink(path):
        raise Refusal("%s is a link; status writes a file of its own there" % shown,
                      "bad_place")
    if os.path.lexists(path) and not os.path.isfile(path):
        raise Refusal("%s is not a file" % shown, "bad_place")
    if not os.access(place.keydir, os.W_OK):
        raise Refusal("cannot write %s: its folder cannot be written" % shown, "bad_place")
    return path


def current(path):
    """The file's bytes, or None where it is not there."""
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError:
        return None


def replaceable(path, shown):
    """A Refusal where a flag of the file or of its folder (immutable or append-only, read by
    `lstat`, nothing written) keeps a rename from replacing the file."""
    for where, what in ((path, "it is"), (os.path.dirname(path), "its folder is")):
        try:
            flags = getattr(os.lstat(where), "st_flags", 0)
        except OSError:
            continue
        if flags & HELD:
            raise Refusal("cannot write %s: %s flagged immutable or append-only"
                          % (shown, what), "bad_place")


def failed(shown, exc):
    return Refusal("cannot write %s (%s)" % (shown, exc.strerror or exc.__class__.__name__),
                   "bad_place")


def write_all(changed):
    """Each `(path, data, shown)` of `changed` written whole: every temp file made in its
    folder first, then the renames; a temp file that cannot be made or written removes those
    already made, so no file is written. Only a rename that fails after an earlier one leaves
    that earlier file written; the temp files not renamed are removed on any failure."""
    staged, done = [], 0
    try:
        for path, data, shown in changed:
            try:
                fd, tmp = fs.create_temp(os.path.dirname(path), NAME)
            except OSError as exc:
                raise failed(shown, exc) from exc
            staged.append((tmp, path, shown))
            try:
                try:
                    fs.write_all(fd, data, NAME)
                finally:
                    os.close(fd)
            except OSError as exc:
                raise failed(shown, exc) from exc
        for tmp, path, shown in staged:
            try:
                os.replace(tmp, path)
            except OSError as exc:
                raise failed(shown, exc) from exc
            done += 1
    except BaseException:
        for tmp, _path, _shown in staged[done:]:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        raise


def write_whole(path, data, shown):
    """`data` written to `path` whole: a temp file in its folder, then a rename; the temp file
    removed on any failure."""
    write_all([(path, data, shown)])


def run_states(argv, stdin):
    """(exit, stdout text) of the states' form; raises Refusal for exit 2. Only `--write`
    writes, and only after every key's refusals are passed."""
    from . import allocation, proposals, states
    key, files, as_json, write, repo = parse_states(argv)
    start = start_of(repo)
    holder = holder_of(start)
    if key is not None:
        place = allocation.place_of(None, key, holder)
        if not os.path.isfile(place.intake):
            raise Refusal("key `%s` has no intake log %s" % (key, reqlint.shown(
                place.intake, None)), "bad_place")
        keys = [key]
    else:
        keys = allocation.keys_of(holder)
    lists = {}
    if keys:
        lists = allocation.read_lists(files, stdin) if files else own_lists(
            start, repo is not None)
    found, unread = [], set()
    # as `allocation --check` reads them: every key's logs of the holder, the keys given first,
    # so that a log its reader refuses is exit 2 with a key given or none
    for k in keys + [k for k in allocation.keys_of(holder) if k not in keys]:
        place = allocation.place_of(None, k, holder)
        history, lines = allocation.read_key(place, k)
        if k not in keys:
            continue
        known = proposals.proposals_at(place, k)
        one = states.states_of(history, lines, known, lists)
        unread |= one.unread
        found.append((k, place, one))
    if as_json:
        obj = {"schema": STATES_SCHEMA, "ok": True, "tool": "spec",
               "keys": [key_object(k, one) for k, _place, one in found],
               "lists": sorted(lists), "unread": sorted(unread)}
        return 0, json.dumps(obj, ensure_ascii=True) + "\n"
    texts = [(k, place, file_text(k, title_of(place, one.revision), one, lists))
             for k, place, one in found]
    if not write:
        return 0, "".join(text for _k, _place, text in texts)
    for k, _place, one in found:
        missing = sorted(one.unread - set(lists))
        if missing:
            raise Refusal("key `%s`: a line in force names the repo `%s`, and no list of it is "
                          "given; give it with --statements" % (k, missing[0]),
                          "bad_statements")
    targets = [(k, target_of(place, k), text) for k, place, text in texts]
    said_, changed = [], []
    for k, path, text in targets:
        data, shown = text.encode("utf-8"), "requirements/%s/%s" % (k, NAME)
        if current(path) == data:
            said_.append("status: %s is current\n" % shown)
            continue
        replaceable(path, shown)
        changed.append((path, data, shown))
        said_.append("status: wrote %s\n" % shown)
    write_all(changed)
    return 0, "".join(said_)


def main(argv, out, err, stdin=None, env=None):
    with environment.using(env) as env:
        return _dispatch(argv, out, err, env, stdin)


def _dispatch(argv, out, err, env, stdin):
    argv = options.parse("status", argv)
    if not argv.check:
        try:
            code, text = run_states(argv, stdin if stdin is not None else sys.stdin.buffer)
        except Refusal as exc:
            if argv.json:
                reqlint.write(out, error_object(STATES_SCHEMA, exc))
            reqlint.write(err, "status: %s\n" % exc.message)
            return 2
        reqlint.write(out, text)
        return code
    return status_check.run(argv, out, err, env)
