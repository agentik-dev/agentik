"""Each id's state, computed and never stored: the ten states of a requirements key.

`states_of` takes one key's intake history, its allocation lines, its proposals and the
statements lists, and gives each sentence and quality its state, the first of `STATES` whose
rule applies, with its reason, and the key's open, closed and `stale` proposals. It takes
`owed`, `held` and the line in force from `allocation.due_of`, reads nothing and writes nothing.

    removed       a `## Removed` line names it
    held          an open question of the last revision holds it
    question      an open `question` or `cannot-meet` proposal holds it, or its line in force
                  names an open proposal that does not (`uncovered`, `remark`)
    diverged      an open `diverged` proposal holds it
    owed          `allocation --check`'s owed, a closed proposal's included
    deferred      its line in force is a deferral
    suspect       its line names a statement its repo's list lacks
    contradicted  a statement its line names has the proof `contradicted`
    specified     a statement its line names expects a proof and is not `proven`, its line
                  holds choices alone, or it names no statement
    proven        every statement its line names is `proven` or expects no proof

A statement of a repo with no list given, or of a list with no `proof`, is read as in force
with no passing test, and its repo is named in `unread`. A goal, a non-goal and a group have
no state. `stale` marks an open proposal one of whose ids was reworded at a revision above
the proposal's; it changes no state.
"""

import collections

import reqlint

from . import allocation, intake

STATES = ("removed", "held", "question", "diverged", "owed", "deferred", "suspect",
          "contradicted", "specified", "proven")
# the proposal kinds whose `against` holds an id in `question`, and in `diverged`
ASKING = ("question", "cannot-meet")
DIVERGING = ("diverged",)
# the proposal kinds that send an id to `question` where its line in force names one open
NAMING = ("uncovered", "remark")

# one id: its state, its due revision, its line in force (or, removed, its newest line),
# the questions that hold it, the open proposals that hold it, its statements and its reason
State = collections.namedtuple("State", "id state due line held proposals statements reason")
# one statement a line names: `repo/N.K`, whether it is in force, its proof object or None,
# and, where it is not in force, the check's words for it
Statement = collections.namedtuple("Statement", "value in_force proof left")
# the states of one key
KeyStates = collections.namedtuple(
    "KeyStates", "revision ids counts removed questions proposals stale closed unread")


def with_proof(live):
    """Whether a list's statements in force each hold a `proof` object."""
    return all(isinstance(s.get("proof"), dict) for s in live.values())


def statement_of(value, lists, unread):
    """The `Statement` of `value`; its repo added to `unread` where no list of it is given
    or its list holds no proof."""
    repo, ident = value.split("/", 1)
    if repo not in lists:
        unread.add(repo)
        return Statement(value, True, None, None)
    live, removed = lists[repo]
    if ident not in live:
        return Statement(value, False, None,
                         "not in force: " + allocation._gone_why(value, removed))
    if not with_proof(live):
        unread.add(repo)
        return Statement(value, True, None, None)
    return Statement(value, True, live[ident]["proof"], None)


def word_of(statement):
    """The proof word of a statement in force, or None where it is not read."""
    proof = statement.proof
    return proof.get("state") if proof else None


def expects(statement):
    """Whether a statement expects a proof: only a read proof that says not expects none."""
    return not (statement.proof and statement.proof.get("expected") is False)


def reworded_at(history):
    """Each id to the revisions at which the intake's delta classed it reworded."""
    found = collections.defaultdict(list)
    for i, line in enumerate(history):
        _order, classes, _held = intake.delta(line, history[:i])
        for id_, kind in classes.items():
            if kind == "reworded":
                found[id_].append(line["revision"])
    return found


def newest_lines(lines):
    """Each id's newest allocation line, of any revision."""
    found = {}
    for line in lines:
        found[line["id"]] = line
    return found


def _rule(item, line, statements, held_open, named):
    """(state, reason) of a sentence or quality that is not removed."""
    if item.held:
        return "held", {"questions": list(item.held)}
    asking = [p for p in held_open if p.record["kind"] in ASKING]
    if named is not None and named.record["kind"] in NAMING:
        asking.append(named)
    if asking:
        return "question", {"proposals": [{"id": p.id, "kind": p.record["kind"]}
                                          for p in asking]}
    diverging = [p for p in held_open if p.record["kind"] in DIVERGING]
    if diverging:
        return "diverged", {"proposals": [{"id": p.id, "kind": p.record["kind"]}
                                          for p in diverging]}
    if line is None:
        close = item.closed or item.named
        return "owed", {"since": item.due, "closed": {"proposal": close[0], "closed": close[1]}
                        if close else None, "names": bool(item.named)}
    if "deferred" in line:
        return "deferred", {"deferred": line["deferred"]}
    gone = [s for s in statements if not s.in_force]
    if gone:
        return "suspect", {"left": [s.left for s in gone]}
    told = {"statements": [{"statement": s.value, "proof": word_of(s), "expected": expects(s)}
                           for s in statements],
            "choices": list(line.get("choices", [])) if not statements else []}
    if any(word_of(s) == "contradicted" for s in statements):
        return "contradicted", told
    if not statements or any(expects(s) and word_of(s) != "proven" for s in statements):
        if "proposal" in line:
            told["proposal"] = line["proposal"]
        return "specified", told
    return "proven", told


def states_of(history, lines, known, lists):
    """The `KeyStates` of one key: `history` its intake log's lines, `lines` its allocation
    lines, `known` its proposals (`proposals.proposals_of`), `lists` {repo: (live, removed)}
    of `allocation.read_lists`. `ids` holds each sentence and quality of the last revision
    and each removed one, in file order, as a `State`; `removed` the removed ones; `proposals`
    the open ones and `closed` the closed ones, each a `proposals.Proposal`, in number order;
    `stale` the ids of the open proposals that read stale; `unread` the repos named and not
    read; `counts` {state: n} in the order of `STATES`."""
    unread = set()
    if not history:
        return KeyStates(None, [], collections.OrderedDict((s, 0) for s in STATES), [], {},
                         [], set(), [], unread)
    known = known or collections.OrderedDict()
    opened = [p for p in known.values() if p.close is None]
    closed = [p for p in known.values() if p.close is not None]
    newest = newest_lines(lines)
    found = []
    for item in allocation.due_of(history, lines, known):
        held_open = [p for p in opened if item.id in p.record["against"]]
        named = None
        if item.line is not None and "proposal" in item.line:
            named = known.get(item.line["proposal"])
            named = named if named is not None and named.close is None else None
        statements = [statement_of(v, lists, unread)
                      for v in (item.line or {}).get("statements", [])]
        state, reason = _rule(item, item.line, statements, held_open, named)
        ids = [p.id for p in held_open]
        if named is not None and named.id not in ids:
            ids.append(named.id)
        found.append(State(item.id, state, item.due, item.line, list(item.held), ids,
                           statements, reason))
    gone = allocation.removed_at(history)
    removed = []
    for id_ in sorted((i for i in gone if reqlint.kind_of(i) in allocation.TAKES),
                      key=allocation.file_order):
        line = newest.get(id_)
        values = list(line.get("statements", [])) if line else []
        removed.append(State(id_, "removed", None, line, [], [],
                             [statement_of(v, lists, set()) for v in values],
                             {"revision": gone[id_], "statements": values}))
    ids = sorted(found + removed, key=lambda s: allocation.file_order(s.id))
    counts = collections.OrderedDict((s, 0) for s in STATES)
    for s in ids:
        counts[s.state] += 1
    rewords = reworded_at(history)
    stale = set(p.id for p in opened
                if any(r > p.record["revision"] for id_ in p.record["against"]
                       for r in rewords.get(id_, ())))
    last = history[-1]
    return KeyStates(last["revision"], ids, counts, removed,
                     last.get("questions") or {}, opened, stale, closed, unread)
