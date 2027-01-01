"""The spec store and its verbs: `propose`, `accept`, `reject`, `render`, `statements` and
`adopt`, whose reading and check are in `adopt`.

The store is found from the working folder by the bounded lookup (hq ADR 142's ruling): the
deepest of the folders the git top's `.claude-plugin/marketplace.json` registers, and the top
itself, that holds `SPEC.md` and `spec` and is the working folder or above it; where none does,
the top, where `propose` makes one. `--repo DIR` names the top of the git working tree `DIR`
stands in, not looked up. A store is `SPEC.md` (generated, its front matter `format: spec/1`),
`spec/NNNN-<slug>.md` (a record, frozen at its acceptance), `spec/proposed/` (drafts) and
`spec/log.jsonl`. The verbs share discovery, locks and writes in `store_io`, draft helpers
in `drafts` and batch preparation in `accept`. `record` parses one record and `speclog` folds
the store. It starts no process but git and the records resolver's git, and opens no file of the ledger
tool. Its bytes leave through reqlint's `write`, as `intake`'s do. Standard library, 3.9.
"""

import json
import os
import re

import reqlint

from . import accept, environment, options, speclog, vocab
from . import record as rec
from .drafts import (LEADING, PLACEHOLDER, check_draft, draft_of, next_number, skeleton,
                     statement_lines, statement_warnings, unfilled)
from .record import ident_key
from .store_io import (ATTRIBUTES, DATE_VARIABLE, DRAFTS, FOLDER, FORMAT, GIT_TIMEOUT, LOCK,
                       TEMP_PREFIX, VIEW, Refusal, Store, TimeoutExpired, bounded_err, candidates,
                       commit_texts, component, covered, display, found, from_component, front_value,
                       git, held, list_gates, log_path, log_text, main_tree_only, make_folders,
                       marked, merge_line, of_view, one_line, place, problems, read_text,
                       remove_folders, repo_name, shown, slug, sound, state_of, today, unlink_draft)

# Keep the store entry points used by library callers and the proof verbs.
__all__ = ["DATE_VARIABLE", "DRAFTS", "FOLDER", "FORMAT", "GIT_TIMEOUT", "LOCK", "PLACEHOLDER",
           "TEMP_PREFIX", "VIEW", "Refusal", "Store", "TimeoutExpired", "bounded_err",
           "candidates", "commit_texts", "component", "covered", "display", "found",
           "front_value", "git", "held", "ident_key", "list_gates", "log_text", "main",
           "main_tree_only", "marked", "of_view", "one_line", "place", "read_text",
           "repo_name", "skeleton", "sound", "state_of", "statements_answer", "today"]

SCHEMA = "agentik.spec.statements/1"
FIRST_VIEW = "---\nformat: %s\n---\n" % FORMAT


def vocabulary(store, verb):
    """(rules that refuse, rules that only warn) of the vocabulary file found from the
    store's top, as `vocab.vocabulary` gives them; a Refusal for a file it cannot read."""
    try:
        return vocab.vocabulary(store.top, environment.current())
    except vocab.Unreadable as exc:
        raise Refusal("%s: the vocabulary file %s; nothing written" % (verb, exc),
                      "bad_vocabulary") from exc


CHECK_LINE = "accept: allocation: %s; agentik spec allocation --check\n"
# the most ids the line names; the rest are counted
SUSPECT_SHOWN = 20


def allocation_check(store, batch, err, state=None):
    """The one stderr line of the allocation after `accept`'s writes, for the store as the
    batch leaves it (`state`, the state `--preview` computes, else the store as written),
    where the records holder has a key with an intake log; else none. It refuses nothing: a
    reader that refuses, or any fault of the check, is the `not checked` line."""
    try:
        said = allocation_said(store, batch, state)
    except Exception as exc:  # the check never changes accept's exit
        words = getattr(exc, "message", None) or str(exc) or exc.__class__.__name__
        said = "not checked: %s" % reqlint.shown(words, None)
    if said is not None:
        check_line_out(err, CHECK_LINE % said)


def check_line_out(err, text):
    """`text` written to `err` by `reqlint.write`, as every other line of `accept` is written,
    or dropped in silence where that write raises, `err` closed, absent, a pipe with no reader
    or a stream that refuses, so that the line's write never changes `accept`'s exit; an
    interrupt or an exit passes."""
    try:
        reqlint.write(err, text)
    except Exception:  # the line's write never changes accept's exit
        pass


def allocation_said(store, batch, state=None):
    """The words of the allocation line, or None where the holder has no key with an intake
    log: the ids the batch makes `suspect`, by key in name order and in file order, and the
    count of the ids `owed` of every key. A reader's refusal is raised."""
    import agentik_records
    from . import allocation_log as allocation
    from . import journal, proposals, statement_lists, states
    try:
        holder = agentik_records.resolve(store.top, env=environment.current()).get("holder")
    except agentik_records.NoRepo:
        return None
    folder = os.path.join(holder, "requirements") if holder else None
    if folder is None or not os.path.isdir(folder):
        return None
    try:
        os.listdir(folder)
    except OSError as exc:
        raise journal.Refusal("%s: cannot list the requirements folder (%s)" % (
            reqlint.shown(folder, None), exc.strerror or exc.__class__.__name__)) from exc
    keys = allocation.keys_of(holder)
    if not keys:
        return None
    answer = statements_answer(store, True, state=state)
    repo, live, removed = statement_lists.index("the store", answer)
    lists = {repo: (live, removed)}
    taken = set("%s/%s" % (repo, old) for _number, _draft, _text, parsed in batch.items
                for old in parsed.removes)
    named, owed = [], 0
    for key in keys:
        place = allocation.place_of(None, key, holder)
        history, lines = allocation.read_key(place, key)
        known = proposals.proposals_at(place, key)
        one = states.states_of(history, lines, known, lists)
        owed += one.counts["owed"]
        ids = [s.id for s in one.ids if s.state == "suspect"
               and any(not x.in_force and x.value in taken for x in s.statements)]
        if ids:
            named.append((key, ids))
    if not named:
        return "no id made suspect; %d owed" % owed
    shown, left = [], SUSPECT_SHOWN
    for key, ids in named:
        if left > 0:
            shown.append(" ".join([key] + ids[:left]))
        left -= len(ids)
    more = " and %d more" % -left if left < 0 else ""
    return "suspect by this batch: %s%s; %d owed" % (", ".join(shown), more, owed)


# propose


def flag_value(value, verb, flag):
    """`value` on one line, as `one_line` gives it; a Refusal where it still holds a control
    character."""
    found = one_line(value, verb, flag)
    if speclog.CONTROL.search(found):
        raise Refusal("%s: %s holds a control character; nothing written" % (verb, flag))
    return found


def cmd_propose(store, opts, out, err):
    drafting = bool(opts["statements"] or opts["retires"])
    if opts["renumber"] is not None:
        if any(opts[k] is not None for k in ("title", "area", "adr")) or drafting:
            raise Refusal("propose: --renumber takes no --title, --area, --adr, --statement "
                          "or --retires; nothing written")
        store.needed("propose --renumber")
        return _renumber(store, opts["renumber"], out, err)
    if opts["title"] is None or opts["area"] is None:
        raise Refusal("propose: a draft needs --title and --area; nothing written")
    title = one_line(opts["title"], "propose", "--title")
    area = one_line(opts["area"], "propose", "--area")
    statements = [flag_value(value, "propose", "--statement") for value in opts["statements"]]
    retires = [flag_value(value, "propose", "--retires") for value in opts["retires"]]
    date = today()
    rules, codes = vocabulary(store, "propose") if drafting else ([], [])
    parsed = None
    if not store.exists():
        from_component(store, "propose")
    with held(store, "propose", err):
        first = not store.exists()
        number = next_number(store)
        draft = os.path.join(store.drafts, "%04d-%s.md" % (number, slug(title)))
        lines = statement_lines(number, statements, retires) if drafting else None
        text = skeleton(number, title, area, date, opts["adr"], lines)
        if drafting:
            state = speclog.fold_events({}, []) if first else state_of(store, "propose")
            parsed, refusals = check_draft(state, text, rules)
            if refusals:
                raise Refusal("propose: %s Nothing written." % " ".join(refusals), "refused",
                              exit=1)
        texts = [(draft, text)]
        union = False
        if first:
            texts.append((store.view, speclog.live_view(FIRST_VIEW, speclog.fold_events({}, []))))
            union = covered(store)
            if not union:
                texts.extend(merge_line(store))
        made = make_folders(store, (store.spec, store.drafts), "propose")
        try:
            commit_texts(texts)
        except BaseException:
            remove_folders(made)
            raise
    if first and union:
        reqlint.write(out, "propose: made the spec store at %s: %s and %s/; %s already merges "
                      "by union, so no %s was written\n"
                      % (shown(store.top), VIEW, FOLDER, shown(log_path(store)), ATTRIBUTES))
    elif first:
        reqlint.write(out, "propose: made the spec store at %s: %s, %s/ and the merge line "
                      "in %s\n" % (shown(store.top), VIEW, FOLDER, ATTRIBUTES))
    reqlint.write(out, "propose: wrote %s, draft spec record %d; its number is provisional "
                  "until accept or reject logs it\n" % (store.rel(draft), number))
    if parsed is not None:
        reqlint.write(err, "".join(statement_warnings("propose", parsed, codes)))
    return 0


def _renumber(store, number, out, err):
    verb = "propose --renumber"
    main_tree_only(store, verb)
    with held(store, "propose", err):
        draft = draft_of(store, number, verb)
        if draft is None:
            raise Refusal("%s: no draft spec record %d is in %s/%s/; nothing written"
                          % (verb, number, FOLDER, DRAFTS), "no_draft")
        text = read_text(draft)
        if _holds_coverage(text):
            raise Refusal("%s: draft spec record %d holds a `## %s` section, which only "
                          "`agentik spec adopt` writes; nothing written"
                          % (verb, number, rec.COVERAGE))
        key = front_value(text, "spec")
        if key is None or not rec.NUMBER.match(key) or int(key) != number:
            raise Refusal("%s: the draft %s holds `spec: %s`, and its name holds spec record "
                          "%d; make them agree first; nothing written"
                          % (verb, store.rel(draft), shown((key or "")[:40]), number))
        new = next_number(store)
        name = os.path.basename(draft)
        moved = os.path.join(store.drafts, "%04d%s" % (new, name[len(
            LEADING.match(name).group(1)):]))
        commit_texts([(moved, renumbered(text, number, new))])
        unlink_draft(draft, "propose", err)
    reqlint.write(out, "propose: draft spec record %d is now spec record %d, at %s\n"
                  % (number, new, store.rel(moved)))
    return 0


def _holds_coverage(text):
    fenced = False
    for line in rec.split_lines(text):
        bare = rec.bare(line)
        if rec.CODE_FENCE.match(bare):
            fenced = not fenced
        elif not fenced:
            match = rec.HEADING.match(bare)
            if match and match.group(1) == rec.COVERAGE:
                return True
    return False


def renumbered(text, old, new):
    """`text` with `spec: old` as `spec: new`, the heading `# Spec record old:` as
    `# Spec record new:`, each `- old.K` of `## Statements` as `- new.K` and the placeholder's
    number; every other byte kept, a parenthetical naming another record's statement among
    them."""
    lines = rec.split_lines(text)
    key = re.compile(r"^spec:[ \t]*%d[ \t]*(\r?\n)?$" % old)
    heading = "# Spec record %d:" % old
    added = re.compile(r"^- %d\.([1-9][0-9]*)(?=[ \t])" % old)
    fence, statements, titled = 0, False, False
    hint = PLACEHOLDER % old
    for index, line in enumerate(lines):
        bare = line.rstrip("\r\n")
        if fence < 2:
            fence += bare == rec.FENCE
            if key.match(line):
                lines[index] = "spec: %d%s" % (new, line[len(bare):])
            continue
        if not titled and line.strip():
            titled = True
            if line.startswith(heading):
                lines[index] = "# Spec record %d:%s" % (new, line[len(heading):])
                continue
        if rec.HEADING.match(bare):
            statements = bare.strip() == "## " + rec.STATEMENTS
        elif statements and added.match(line):
            lines[index] = added.sub(lambda m: "- %d.%s" % (new, m.group(1)), line)
        elif statements and bare == hint:
            lines[index] = PLACEHOLDER % new + line[len(bare):]
    return "".join(lines)


# accept


def cmd_accept(store, opts, out, err):
    numbers = opts["numbers"]
    if opts["preview"] and opts["source"] is not None:
        raise Refusal("accept: --preview writes nothing, so it takes no --source")
    if not opts["preview"] and opts["source"] is None:
        raise Refusal("accept: name who accepted with --source, or print the batch with "
                      "--preview; nothing written")
    if not numbers:
        raise Refusal("accept: name one or more draft numbers; nothing written")
    store.needed("accept")
    date = today()
    rules, codes = vocabulary(store, "accept")
    excepted = opts["excepted"]
    if opts["preview"]:
        cut, batch = accept.prepare(store, numbers, excepted, date, rules)
        reqlint.write(out, accept.batch_text(store, batch, codes, cut.listed) + cut.say())
        allocation_check(store, batch, err, batch.after)
        return 0
    source = one_line(opts["source"], "accept", "--source")
    main_tree_only(store, "accept")
    with held(store, "accept", err):
        cut, batch = accept.prepare(store, numbers, excepted, date, rules)
        drafts = cut.drafts(store, batch, rules, date)
        commit_texts(accept.accepted_texts(store, batch, source, date)
                     + [(path, text) for path, text, _said in drafts])
        for _number, draft, _text, _parsed in batch.items:
            unlink_draft(draft, "accept", err)
    reqlint.write(out, accept.recorded(batch) + "".join(
        line + "\n" for _path, _text, said in drafts for line in said) + cut.say())
    reqlint.write(err, "".join(accept.warnings_of(batch, codes)))
    list_gates(store, "accept", out, err)
    allocation_check(store, batch, err)
    return 0


# reject


def cmd_reject(store, opts, out, err):
    numbers = opts["numbers"]
    if len(numbers) != 1:
        raise Refusal("reject: name one draft number; nothing written")
    if opts["reason"] is None:
        raise Refusal("reject: say why with --reason; nothing written")
    reason = one_line(opts["reason"], "reject", "--reason")
    number = numbers[0]
    store.needed("reject")
    main_tree_only(store, "reject")
    date = today()
    with held(store, "reject", err):
        sound(store, "reject")
        state = state_of(store, "reject")
        draft = draft_of(store, number, "reject")
        if draft is None:
            raise Refusal("reject: %s Nothing written." % (
                "Spec record %d is in the log already." % number if number in state.logged
                else "No draft spec record %d is in %s/%s/." % (number, FOLDER, DRAFTS)),
                "refused", exit=1)
        text = read_text(draft)
        if _holds_coverage(text):
            raise Refusal("reject: Spec record %d holds a `## %s` section, which only "
                          "`agentik spec adopt` writes. Nothing written."
                          % (number, rec.COVERAGE), "refused", exit=1)
        try:
            parsed = rec.parse(text)
        except rec.Malformed as exc:
            text = unfilled(text)
            try:
                parsed = rec.parse(text) if text is not None else None
            except rec.Malformed:
                parsed = None
            if parsed is None:
                raise Refusal("reject: Spec record %d: %s. Nothing written."
                              % (number, exc.at(store.rel(draft))), "refused", exit=1)
        if parsed.number != number or not os.path.basename(draft).startswith("%04d-" % number):
            raise Refusal("reject: The draft %s must hold spec record %d and be named "
                          "%04d-<slug>.md. Nothing written."
                          % (store.rel(draft), number, number), "refused", exit=1)
        if number in state.logged:
            raise Refusal("reject: Spec record %d is in the log already. Nothing written."
                          % number, "refused", exit=1)
        if number in state.records:
            raise Refusal("reject: Spec record %d's number is held already by a file in spec/. "
                          "Nothing written." % number, "refused", exit=1)
        moved = rec.with_status(text, "rejected")
        event = speclog.record("reject", parsed, moved, date, source=reason)
        records = dict(state.records)
        records[number] = rec.parse(moved)
        after = speclog.fold_events(records, list(state.events) + [event])
        target = os.path.join(store.spec, os.path.basename(draft))
        texts = [(target, moved), (store.log, log_text(store, [event]))]
        old = read_text(store.view)
        view = speclog.live_view(old, after)
        if view != old:
            texts.append((store.view, view))
        commit_texts(texts)
        unlink_draft(draft, "reject", err)
    reqlint.write(out, "reject: spec record %d %s is rejected, at %s; its number stays taken\n"
                  % (number, parsed.title, store.rel(target)))
    list_gates(store, "reject", out, err)
    return 0


# render


def cmd_render(store, opts, out, err):
    store.needed("render")
    if opts["check"]:
        found = problems(store)
        if found:
            reqlint.write(out, "".join(problem + "\n" for problem in found))
            reqlint.write(err, "render: %d problem%s\n" % (len(found),
                                                          "" if len(found) == 1 else "s"))
            return 1
        return 0
    with held(store, "render", err):
        sound(store, "render", view=False)
        state = state_of(store, "render")
        old = read_text(store.view)
        view = speclog.live_view(old, state)
        if view != old:
            commit_texts([(store.view, view)])
            reqlint.write(out, "render: wrote %s\n" % VIEW)
        else:
            reqlint.write(out, "render: %s is current\n" % VIEW)
    list_gates(store, "render", out, err)
    return 0


# statements


def statements_answer(store, every, proof=None, err=None, cwd=None, state=None):
    """The `agentik.spec.statements/1` object of the store; empty lists where none. With
    `proof`, a list of result files, each statement gains `proof` (its word as `trace`
    prints it given those files, whether its record expects a proof, and its citing tests)
    and the object `results`, the count of files read; `trace`'s notes and problems go to
    `err`. A path a refusal of that read names is shown from `cwd` (the working folder where
    None). `state` stands in for the store's fold: the state a batch would leave."""
    repo = repo_name(store)
    answer = {"schema": SCHEMA, "ok": True, "tool": "spec", "repo": repo, "statements": []}
    if every:
        answer["removed"] = []
    if not store.exists():
        if proof is not None:
            from . import cucumber
            for given in proof:
                _traced(cucumber.read, given)
            answer["results"] = len(proof)
        return answer
    state = state_of(store, "statements") if state is None else state
    proved = None
    if proof is not None:
        proved = _proof_view(store, proof, err, cwd)

    def removed_by(record, ident, kind):
        ops = [op for op in record.operations if op.adds == ident]
        return [old for op in ops for old in op.removes if op.kind == kind]
    for ident in sorted(state.live, key=ident_key):
        sentence, number, area = state.live[ident]
        record = state.records[number]
        answer["statements"].append({
            "repo": repo, "id": ident, "text": sentence, "record": number, "area": area,
            "adr": record.adr, "rewords": removed_by(record, ident, "rewords"),
            "replaces": removed_by(record, ident, "replaces")})
        if proved is not None:
            answer["statements"][-1]["proof"] = proved(ident, record)
    if every:
        added = {}
        for number in state.records:
            if state.logged.get(number) and state.status(number) != "rejected":
                for ident, sentence in state.records[number].adds.items():
                    added[ident] = (sentence, number)
        for ident in sorted(state.removed, key=_safe_key):
            kind, by, number = state.removed[ident]
            sentence, owner = added.get(ident, (None, None))
            record = state.records.get(owner)
            answer["removed"].append({
                "repo": repo, "id": ident, "text": sentence, "record": owner,
                "area": record.area if record else None, "adr": record.adr if record else None,
                "by": {"record": number, "kind": kind, "statement": by}})
    if proof is not None:
        answer["results"] = len(proof)
    return answer


def _traced(function, *args):
    """`function(*args)`, a refusal of `trace`'s read in the words `trace` gives it, under
    this verb's name."""
    try:
        return function(*args)
    except Refusal as exc:
        message = exc.message
        if message.startswith("trace: "):
            message = "statements: " + message[len("trace: "):]
        raise Refusal(message, exc.code, exc.exit)


def _proof_view(store, results, err, cwd=None):
    """The function from a statement in force and its record to its `proof` object, read
    with `trace`'s own functions; a path a refusal names is shown from `cwd`."""
    from . import trace
    _state, links, states, notes, problems = _traced(trace.proof_view, store.view, results,
                                                     cwd)
    if err is not None:
        for problem in problems:
            reqlint.write(err, trace.relative(problem, store.top) + "\n")
        for note in notes or ():
            reqlint.write(err, "statements: %s\n" % note)

    def proved(ident, record):
        word, tests, failed = trace.proof_of(ident, links, states)
        return {"state": word, "expected": record.proof != "none",
                "tests": [{"path": path, "line": line, "failed": bad}
                          for path, line, bad in trace.tested(tests, store.top, failed)]}
    return proved


def _safe_key(ident):
    return ident_key(ident) if rec.IDENT.match(ident) else (0,)


def cmd_statements(store, opts, out, err):
    if not opts["json"]:
        raise Refusal("statements: prints one JSON object alone; run `agentik spec statements "
                      "--json`")
    if opts["results"] and not opts["proof"]:
        raise Refusal("statements: --results reads with --proof; agentik spec statements "
                      "--help")
    proof = list(opts["results"]) if opts["proof"] else None
    reqlint.write(out, json.dumps(statements_answer(store, opts["all"], proof, err),
                                  ensure_ascii=True) + "\n")
    return 0


# The command line


def cmd_adopt(store, opts, out, err):
    from . import adopt
    return adopt.cmd_adopt(store, opts, out, err)


VERBS = {"propose": cmd_propose, "accept": cmd_accept, "reject": cmd_reject,
         "render": cmd_render, "statements": cmd_statements, "adopt": cmd_adopt}


def parse_args(verb, argv):
    valued, flags, takes_numbers = options.OPTIONS[verb]
    repeated = options.REPEATED.get(verb, {})
    opts = {name: None for name in valued.values()}
    opts.update({name: [] for name in repeated.values()})
    opts.update({name: False for name in flags.values()})
    opts["numbers"], opts["file"] = [], None
    for arg in options.parse(verb, argv).items:
        word, name = arg.word, arg.name
        if name in repeated:
            opts[repeated[name]].append(arg.require(verb, Refusal, verb + ": "))
        elif name in valued:
            key = valued[name]
            if opts[key] is not None:
                raise Refusal("%s: %s is given twice; agentik spec %s --help" % (verb, name, verb))
            opts[key] = arg.require(verb, Refusal, verb + ": ")
        elif name in flags:
            if opts[flags[name]]:
                raise Refusal("%s: %s is given twice; agentik spec %s --help" % (verb, name, verb))
            opts[flags[name]] = True
        elif name is not None:
            raise Refusal("%s: no option `%s`; agentik spec %s --help"
                          % (verb, reqlint.shown(word), verb))
        elif takes_numbers is True and rec.NUMBER.match(word):
            opts["numbers"].append(int(word))
        elif takes_numbers == "file" and opts["file"] is None:
            opts["file"] = word
        else:
            raise Refusal("%s: `%s` is not %s; agentik spec %s --help"
                          % (verb, reqlint.shown(word), "a spec record number of at most 9 "
                             "digits" if takes_numbers is True else "an option", verb))
    for key in ("adr", "renumber"):
        if opts.get(key) is not None:
            if not rec.NUMBER.match(opts[key]):
                raise Refusal("%s: --%s takes a number from 1 of at most 9 digits; nothing "
                              "written" % (verb, key))
            opts[key] = int(opts[key])
    return opts


def main(verb, argv, out, err, env=None):
    """Run `verb` with `argv`; the exit code."""
    with environment.using(env):
        return _dispatch(verb, argv, out, err)


def _dispatch(verb, argv, out, err):
    opts = None
    try:
        opts = parse_args(verb, argv)
        store = place(opts["repo"])
        return VERBS[verb](store, opts, out, err)
    except Refusal as exc:
        if verb == "statements" and opts is not None and opts["json"]:
            reqlint.write(out, json.dumps({
                "schema": SCHEMA, "ok": False, "tool": "spec",
                "error": {"code": exc.code, "message": exc.message,
                          "remedy": "agentik spec render --check"
                          if exc.code == "bad_store" else None}}, ensure_ascii=True) + "\n")
        message = exc.message
        if not message.startswith(verb + ":") and not message.startswith(verb + " "):
            message = "%s: %s" % (verb, message)
        reqlint.write(err, message + "\n")
        return exc.exit
