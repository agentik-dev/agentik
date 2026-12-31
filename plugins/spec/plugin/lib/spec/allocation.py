"""The allocation log of a requirements key: its line, its reader and its writer.

`requirements/<key>/allocation.jsonl` sits in the records holder beside the intake log. A line
sends a sentence or a quality of the key, at a revision taken in, to statements and/or choices
named with their repo, to a deferral with its reason, or to a proposal. The log is append-only;
the newest line of an id is the one in force. A line's bytes follow the intake log's rules:
keys sorted, no space, UTF-8 as itself, one newline.

    agentik spec allocation <key> <id>... (--to <repo>/<N.K>)... (--choice <repo>/<N>)...
                            [--dry-run] [--json]
    agentik spec allocation <key> <id>... --defer <reason> [--dry-run] [--json]
    agentik spec allocation <key> <id>... --proposal P<n> [--dry-run] [--json]

The writer finds the holder from the working folder, as `status --check` does, takes the intake
log's last revision and the date as the intake reads it, and appends one line for each id in
one write, or nothing. It checks no statement against a store and commits nothing.
"""

import collections
import json
import os
import sys

import reqlint

from . import environment, journal, options, proposals, statement_lists
from .allocation_log import (FORMS, PROPOSAL, STATEMENT, TAKES, Due, Place, due_of, file_order,
                             held_by, keys_of, line_bytes, one_line, place_of, read_key,
                             read_lines, read_log, removed_at, state_of, target_of)
from .requirements import error_object, holder_of, shown_path, today
from .journal import Refusal
from .journal import append as append

# Preserve the log reader and replay entry points used by callers of this command.
__all__ = ["Due", "Place", "Refusal", "append", "due_of", "file_order", "held_by",
           "keys_of", "line_bytes", "main", "one_line", "place_of", "read_key",
           "read_lines", "read_lists", "read_log", "removed_at", "state_of", "target_of"]

WRITE_SCHEMA = "agentik.spec.allocation-write/1"


# ---- the writer --------------------------------------------------------------------------

def parse_write(argv):
    """(key, ids, target, dry, as_json); a Refusal for a usage error."""
    words, to, choices, defer, dry, as_json = [], [], [], None, False, False
    proposal = None
    for arg in options.parse("allocation", argv).items:
        word, name = arg.word, arg.name
        if name == "--dry-run" and not dry:
            dry = True
        elif name == "--json" and not as_json:
            as_json = True
        elif name == "--proposal" and proposal is None:
            proposal = arg.require("allocation", Refusal)
            if not PROPOSAL.match(proposal):
                raise Refusal("--proposal `%s` is not of the form P<n>; agentik spec allocation "
                              "--help" % reqlint.shown(proposal))
        elif name in ("--to", "--choice"):
            value = arg.require("allocation", Refusal)
            listed, (form, shape) = ((to, FORMS["statements"]) if name == "--to"
                                     else (choices, FORMS["choices"]))
            if not form.match(value):
                raise Refusal("%s `%s` is not of the form %s; agentik spec allocation --help"
                              % (name, reqlint.shown(value), shape))
            if value in listed:
                raise Refusal("%s `%s` is given twice" % (name, reqlint.shown(value)))
            listed.append(value)
        elif name == "--defer" and defer is None:
            defer = arg.require("allocation", Refusal)
            if not one_line(defer):
                raise Refusal("--defer takes a reason of one line, not empty, with no control "
                              "character, no byte that is not UTF-8 and no line or paragraph "
                              "separator")
        elif name is not None and word != "-":
            raise Refusal("no option `%s` here; agentik spec allocation --help"
                          % reqlint.shown(word))
        else:
            words.append(word)
    if not words:
        raise Refusal("name a key and one or more ids; agentik spec allocation --help")
    if len(words) < 2:
        raise Refusal("name one or more ids after the key; agentik spec allocation --help")
    if proposal is not None and (to or choices or defer is not None):
        raise Refusal("--proposal takes the place of --to, --choice and --defer, never beside "
                      "them")
    if defer is not None and (to or choices):
        raise Refusal("--defer takes the place of --to and --choice, never beside them")
    if defer is None and proposal is None and not (to or choices):
        raise Refusal("give a target: --to <repo>/<N.K>, --choice <repo>/<N>, --defer "
                      "<reason> or --proposal P<n>; agentik spec allocation --help")
    target = {"deferred": defer} if defer is not None else {}
    if proposal is not None:
        target["proposal"] = proposal
    if to:
        target["statements"] = to
    if choices:
        target["choices"] = choices
    ids = []
    for id_ in words[1:]:
        if id_ not in ids:
            ids.append(id_)
    return words[0], ids, target, dry, as_json


def refusal_of(id_, history, gone):
    """Why the writer refuses a line for `id_` at the intake log's last revision, or None."""
    if not history:
        return "no revision of this key is taken in"
    last = history[-1]
    kind = reqlint.kind_of(id_)
    if kind in ("goal", "non-goal", "group"):
        return "a %s takes no allocation line" % kind
    if id_ in gone:
        return "removed at revision %d" % gone[id_]
    if id_ not in last["ids"] or kind not in TAKES:
        return "not in revision %d, the last taken in" % last["revision"]
    named = held_by(id_, last.get("questions"))
    if named:
        return "an open question holds it (%s)" % " ".join(named)
    return None


def proposal_refusal(id_, number, known):
    """Why a line for `id_` to the proposal `number` is refused, of the proposals `known`
    (`proposals.proposals_of`), or None: the log lacks it, it is closed, or it does not name
    the id."""
    found = known.get(number)
    if found is None:
        return "%s is not in the proposals log" % number
    if found.close is not None:
        return "%s is closed (%s)" % (number, found.close["closed"])
    if id_ not in found.record["against"]:
        return "%s does not name it" % number
    return None


def _answer(key, revision, written, log, lines, same):
    return {"schema": WRITE_SCHEMA, "ok": True, "tool": "spec", "key": key,
            "revision": revision, "written": written, "log": log, "lines": lines,
            "same": same}


def run_write(argv, env):
    """(exit, stdout text); raises Refusal for exit 2."""
    key, ids, target, dry, as_json = parse_write(argv)
    date = today(env)
    place = place_of(os.getcwd(), key)
    try:
        with journal.transaction(place.folder, dry=dry):
            return _allocate(place, key, ids, target, date, dry, as_json)
    except OSError as exc:
        raise Refusal("%s: cannot append to the allocation log (%s)"
                      % (reqlint.shown(place.log, None), exc.strerror or str(exc)),
                      "write_failed") from exc


def _allocate(place, key, ids, target, date, dry, as_json):
    history, lines = read_key(place, key, writing=True)
    revision = history[-1]["revision"] if history else None
    gone = removed_at(history)
    refused = [(id_, refusal_of(id_, history, gone)) for id_ in ids]
    if "proposal" in target:
        known = proposals.proposals_at(place, key)
        refused = [(id_, why or proposal_refusal(id_, target["proposal"], known))
                   for id_, why in refused]
    refused = [(id_, why) for id_, why in refused if why]
    if refused:
        if as_json:
            obj = _answer(key, revision, False, place.log, [], [])
            obj["refused"] = [{"id": id_, "reason": why} for id_, why in refused]
            return 1, json.dumps(obj, ensure_ascii=True) + "\n"
        return 1, "".join("allocation: %s: %s: %s\n" % (key, reqlint.shown(id_), why)
                          for id_, why in refused)
    newest = {}
    for line in lines:
        newest[line["id"]] = line
    same, chunks, objs = [], [], []
    for id_ in ids:
        old = newest.get(id_)
        if old is not None and old["revision"] == revision and target_of(old) == target:
            same.append(id_)
            continue
        data = line_bytes(key, id_, revision, date, target)
        chunks.append(data)
        objs.append(json.loads(data.decode("utf-8")))
    if chunks and not dry:
        append(place.log, b"".join(chunks))
    if as_json:
        return 0, json.dumps(_answer(key, revision, bool(chunks) and not dry, place.log, objs,
                                     same), ensure_ascii=True) + "\n"
    out = []
    if same:
        out.append("allocation: %s: left out, its newest line already says this at revision "
                   "%d: %s" % (key, revision, " ".join(same)))
    if chunks:
        out.append("allocation: %s revision %d: %s %s to %s"
                   % (key, revision, " ".join(o["id"] for o in objs),
                      "would be appended" if dry else "appended", shown_path(place.log)))
    else:
        out.append("allocation: %s revision %d: nothing to write" % (key, revision))
    return 0, "\n".join(out) + "\n"


# ---- the check ---------------------------------------------------------------------------

CHECK_SCHEMA = "agentik.spec.allocation/1"
STATES = (("allocated", "allocated"), ("choices", "by choices alone"),
          ("deferred", "deferred"), ("proposal", "to a proposal"), ("held", "held"),
          ("owed", "owed"))
ROWS_SCHEMA = "agentik.rows/1"
STDIN_TWICE = "--rows - and --statements - read standard input once, and it is given to both"
NO_CLOSED = "no row: closed rows not read, the file has no closed list"


def parse_check(argv):
    """(key or None, the --statements values, the --rows value or None, as_json); a Refusal
    for a usage error."""
    words, files, rows, as_json, check = [], [], None, False, False
    for arg in options.parse("allocation", argv).items:
        word, name = arg.word, arg.name
        if name == "--check" and not check:
            check = True
        elif name == "--json" and not as_json:
            as_json = True
        elif name == "--statements":
            value = arg.require("allocation", Refusal)
            if value == "-" and "-" in files:
                raise Refusal("--statements - reads standard input once, and it is given twice")
            if value == "-" and rows == "-":
                raise Refusal(STDIN_TWICE)
            files.append(value)
        elif name == "--rows":
            if rows is not None:
                raise Refusal("--rows is given twice; agentik spec allocation --help")
            rows = arg.require("allocation", Refusal)
            if rows == "-" and "-" in files:
                raise Refusal(STDIN_TWICE)
        elif name is not None:
            raise Refusal("no option `%s` with --check; agentik spec allocation --help"
                          % reqlint.shown(word))
        else:
            words.append(word)
    if len(words) > 1:
        raise Refusal("--check takes one key or none; agentik spec allocation --help")
    return (words[0] if words else None), files, rows, as_json


def read_lists(files, stdin):
    """{repo: (live, removed)} of the --statements files, or of the working checkout's own
    store where none is given and it has one."""
    found = {}
    if not files:
        from . import store
        try:
            here = store.found(os.getcwd())
            obj = store.statements_answer(here, True) if here.exists() else None
        except store.Refusal as exc:
            raise Refusal("the working checkout's spec store cannot be read: %s"
                          % exc.message, "bad_statements") from exc
        if obj is not None:
            repo, live, removed = statement_lists.index("the store", obj)
            found[repo] = (live, removed)
        return found
    for name in files:
        if name == "-":
            data = stdin.read()
        else:
            try:
                with open(name, "rb") as fh:
                    data = fh.read()
            except OSError as exc:
                raise Refusal("%s: cannot read the statements list (%s)" % (
                    reqlint.shown(name, None), exc.strerror or exc.__class__.__name__),
                    "bad_statements") from exc
        repo, live, removed = statement_lists.read_list(name, data)
        if repo in found:
            raise Refusal("two statements lists of the repo `%s`" % repo)
        found[repo] = (live, removed)
    return found


def _row_named(shown, part, n, row):
    """How a refusal names a row: by its `row` value where it is a string, else by place."""
    if isinstance(row, dict) and isinstance(row.get("row"), str):
        return "%s: row `%s` of `%s`" % (shown, reqlint.shown(row["row"]), part)
    return "%s: row %d of `%s`" % (shown, n, part)


def read_rows(name, stdin):
    """(the statements the rows of one `agentik.rows/1` object name, as a set; whether it has
    its `closed` list), from the file `name` or, for `-`, standard input."""
    shown = "standard input" if name == "-" else reqlint.shown(name, None)
    if name == "-":
        data = stdin.read()
    else:
        try:
            with open(name, "rb") as fh:
                data = fh.read()
        except OSError as exc:
            raise Refusal("%s: cannot read the rows file (%s)" % (
                shown, exc.strerror or exc.__class__.__name__), "bad_rows") from exc
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise Refusal("%s is not JSON" % shown, "bad_rows")
    if not (isinstance(obj, dict) and obj.get("schema") == ROWS_SCHEMA
            and obj.get("ok") is True):
        raise Refusal("%s is no %s object" % (shown, ROWS_SCHEMA), "bad_rows")
    named = set()
    for part in ("rows", "closed"):
        if part == "closed" and part not in obj:
            continue
        if not isinstance(obj.get(part), list):
            raise Refusal("%s: `%s` is no list" % (shown, part), "bad_rows")
        for n, row in enumerate(obj[part], 1):
            which = _row_named(shown, part, n, row)
            if not isinstance(row, dict):
                raise Refusal("%s is no object" % which, "bad_rows")
            if "statements" not in row:
                raise Refusal("%s has no `statements` key" % which, "bad_rows")
            if not isinstance(row["statements"], list):
                raise Refusal("%s: `statements` is no list" % which, "bad_rows")
            for value in row["statements"]:
                if not (isinstance(value, str) and STATEMENT.match(value)):
                    raise Refusal("%s: `%s` is not of the form <repo>/<N.K>" % (
                        which, reqlint.shown(value if isinstance(value, str)
                                             else json.dumps(value))), "bad_rows")
                named.add(value)
    return named, "closed" in obj


def check_key(key, items, lists, known=None):
    """The findings of one key's ids: (id, finding, statement, said) in the ids' order;
    `known` is the key's proposals (`proposals.proposals_of`), where they are read."""
    findings = []
    for item in items:
        if item.held:
            continue
        if item.line is None:
            if item.closed:
                why = ": %s closed %s" % item.closed
            elif item.named:
                why = ": its line names %s, closed %s" % item.named
            else:
                why = ""
            findings.append((item.id, "owed", None, "owed since revision %d%s" % (item.due, why)))
            continue
        number = item.line.get("proposal")
        if number is not None and known is not None:
            found = known.get(number)
            if found is None:
                findings.append((item.id, "no proposal", None,
                                 "no proposal: %s, not in the proposals log" % number))
            elif item.id not in found.record["against"]:
                findings.append((item.id, "no proposal", None,
                                 "no proposal: %s does not name %s" % (number, item.id)))
        for value in item.line.get("statements", []):
            repo, number = value.split("/", 1)
            if repo not in lists:
                findings.append((item.id, "unread", value, "unread: %s, no list of %s given"
                                 % (value, repo)))
            elif number not in lists[repo][0]:
                findings.append((item.id, "not in force", value,
                                 "not in force: " + statement_lists.gone_why(value, lists[repo][1])))
    return findings


def _record_of(ident, s):
    """The spec record of a statement of a list."""
    if type(s.get("record")) is int:
        return s["record"]
    return int(ident.split(".")[0]) if ident.split(".")[0].isdigit() else 0


def unallocated(lists, named):
    """Each spec record of the lists with statements no line in force names: (repo, record,
    [statement values]), by repo and record."""
    found = {}
    for repo in sorted(lists):
        for ident, s in lists[repo][0].items():
            value = "%s/%s" % (repo, ident)
            if value not in named:
                found.setdefault((repo, _record_of(ident, s)), []).append(value)
    return [(repo, record, values) for (repo, record), values in found.items()]


def no_row(lists, named, rowed):
    """Each statement in force of the lists that a line in force of a checked key names, the
    set `named`, and that no row names, the set `rowed`: by repo, record and statement."""
    found = {}
    for repo in sorted(lists):
        for ident, s in lists[repo][0].items():
            value = "%s/%s" % (repo, ident)
            if value in named and value not in rowed:
                found.setdefault((repo, _record_of(ident, s)), []).append(value)
    return [value for values in found.values() for value in values]


def run_check(argv, stdin):
    """(exit, stdout text); raises Refusal for exit 2. It writes nothing."""
    key, files, rows_file, as_json = parse_check(argv)
    holder = holder_of(os.getcwd())
    if key is not None:
        place = place_of(None, key, holder)
        if not os.path.isfile(place.intake):
            raise Refusal("key `%s` has no intake log %s" % (key, reqlint.shown(
                place.intake, None)), "bad_place")
        keys = [key]
    else:
        keys = keys_of(holder)
    lists = read_lists(files, stdin) if keys else {}
    rows = read_rows(rows_file, stdin) if rows_file is not None else None
    report, findings, named, checked = [], [], set(), set()
    # the findings and the closing lines are the checked keys'; the statements named are
    # read from the lines in force of every key of the holder, the checked ones first
    for k in keys + [k for k in keys_of(holder) if k not in keys]:
        place = place_of(None, k, holder)
        history, lines = read_key(place, k)
        known = proposals.proposals_at(place, k) if k in keys else None
        items = due_of(history, lines, known)
        for item in items:
            if item.line is not None:
                named.update(item.line.get("statements", []))
                if k in keys:
                    checked.update(item.line.get("statements", []))
        if k in keys:
            report.append((k, history[-1]["revision"] if history else None, items, known))
            findings.extend((k,) + f for f in check_key(k, items, lists, known))
    spare = unallocated(lists, named)
    unrowed = no_row(lists, checked, rows[0]) if rows is not None else []
    code = 1 if findings else 0
    if as_json:
        keys_json = []
        for k, revision, items, known in report:
            counts = {s: 0 for s, _ in STATES}
            ids = []
            for item in items:
                state = state_of(item)
                counts[state] += 1
                ids.append({"id": item.id, "due": item.due, "state": state,
                            "line": item.line, "held": item.held,
                            "closed": {"proposal": item.closed[0], "closed": item.closed[1]}
                            if item.closed else None})
            keys_json.append({"key": k, "revision": revision, "counts": counts, "ids": ids,
                              "proposals": [{"id": p.id, "kind": p.record["kind"],
                                             "against": p.record["against"]}
                                            for p in known.values() if p.close is None]})
        obj = {"schema": CHECK_SCHEMA, "ok": True, "tool": "spec", "keys": keys_json,
               "lists": sorted(lists),
               "findings": [{"key": k, "id": i, "finding": f, "statement": s, "said": said}
                            for k, i, f, s, said in findings],
               "unallocated": [{"repo": r, "record": n, "statements": v}
                               for r, n, v in spare]}
        if rows is not None:
            obj["no_row"] = unrowed
            obj["closed_rows"] = rows[1]
        return code, json.dumps(obj, ensure_ascii=True) + "\n"
    out = ["allocation: %s: %s: %s" % (k, i, said) for k, i, _f, _s, said in findings]
    out.extend("unallocated: %s/%d: %s" % (r, n, " ".join(v)) for r, n, v in spare)
    if unrowed and not rows[1]:
        out.append(NO_CLOSED)
    out.extend("no row: " + value for value in unrowed)
    for k, revision, items, _known in report:
        counts = collections.Counter(state_of(item) for item in items)
        out.append("allocation: %s revision %s: %s" % (k, revision, ", ".join(
            "%d %s" % (counts[s], words) for s, words in STATES)))
    return code, "".join(x + "\n" for x in out)


def main(argv, out, err, env=None, stdin=None):
    with environment.using(env) as env:
        return _dispatch(argv, out, err, env, stdin)


def _dispatch(argv, out, err, env, stdin):
    argv = options.parse("allocation", argv)
    check = argv.check
    try:
        if check:
            code, text = run_check(argv, stdin if stdin is not None else sys.stdin.buffer)
        else:
            code, text = run_write(argv, env)
    except Refusal as exc:
        if argv.json:
            reqlint.write(out, error_object(CHECK_SCHEMA if check else WRITE_SCHEMA, exc))
        reqlint.write(err, "allocation: %s\n" % exc.message)
        return 2
    reqlint.write(out, text)
    return code
