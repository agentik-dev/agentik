"""`inbox`: one list of what waits on the owner across every checkout (packet in4-inbox).

The checkouts are covers.covers' (design P13's one rule), with a second naming of one folder on
the command line dropped and an entry of the user file's list that is neither absolute nor under
`~/` left out with a note. Three reads, by name: `questions` and `charter`, one call each with
every checkout after the argv, and `backlog`, one call a checkout; each is found among the `status`
reads of the describe answers of the tools on PATH (row ak10c5-table-gone R1), and all run at once
under one wall of WALL seconds. What waits: each open
question, each line of a charter's Waits part, each build-order step waiting on the owner.

It is a read: it writes nothing but the describe cache, starts no process but a listed tool's,
asks nothing, never loops, opens no file in a checkout and runs no git. A checkout's name, path
and contents reach it at run time, from the command line, the user file and the tools' answers.

`inbox answer <repo> N (--pick L | --say T) [--dry-run] [--yes]` (packet in5b-inbox-answer) writes
nothing either: it finds the checkout (a path, or a name among those the bare `inbox` covers), the
writer (the tool that gives the `questions` read, with a verb `reply` in its describe), and then
runs that tool's `reply N` as this process's child, in the checkout, the person's terminal its
three streams, and waits for it (packet in5c-answer-line). After a write, and only then, it sends
that checkout's sitting one pointer line by the `line send --text` of the tool that gives the
`charter` read, run as a read is run; where none is sent, one `warn` line on stderr says so.
"""
import datetime
import json
import os
import re
import signal
import subprocess
import time

from . import covers as covering, plan, settings, status, term, tools

WALL = 5.0
READS = ("questions", "backlog", "charter")
NUMBER = re.compile(r"[1-9][0-9]*\Z")  # ASCII digits with no leading zero
STATES = ("open", "answered", "unreadable")
Q_KEYS = ("n", "title", "line", "state", "why", "proposed", "recommended", "text")
C_KEYS = ("repo", "file", "name", "mtime", "closed", "next_act", "waits")
S_KEYS = ("n", "title", "line", "level", "state")
DAY = re.compile(r"(\d{4})-(\d\d)-(\d\d)")
RULE = {"args": "inbox.covers.args", "checkouts": "inbox.covers.user", "hq": "inbox.covers.hq",
        "cwd": "inbox.covers.cwd"}
INDENT = 3  # a block's rows


def number(noun):
    return bool(NUMBER.match(noun))


ANSWER = "answer"  # the first noun that makes `inbox` the answer's front door (row in5b R1)
WRITER = "reply"  # the verb the writer lists in its describe and runs (R4, R6)
SENDER = "line"  # the verb the sender lists in its describe (row in5c-answer-line R4)
SENTENCE = "question %s holds text on its answer line"  # the pointer's text, sent, never shown (R5)
# row s2-live-wiring-reply-tty R5 (review 1 N4): the decisions plugin's session test, its markers,
# its agents' variable families and process names, copied, since no plugin imports another's module
MARKERS = ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "AGENTIK_DRIVER", "AGENTIK_ROLE")
FAMILIES = ("CLAUDE_", "ANTIGRAVITY_", "GEMINI_", "AUGMENT_", "CODEX_")
# s1-codex-owner-confirm R5: an agent's own config folder, which the owner's shell sets;
# s2-session-owner-tmpdir: Claude Code's temp folder, which the owner's login shell exports
OWNER_NAMES = ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_TMPDIR", "CODEX_HOME")
AGENTS = ("claude", "agy", "antigravity", "auggie", "codex")
PS = "/bin/ps"  # by full path: no PATH entry chooses it


def _answer_fault(o, nouns):
    """R2: (message id, values) of the first word or flag `inbox answer` refuses before it runs
    anything, else None; `nouns` are the words after `answer`."""
    if not nouns:
        return "err.inbox.answer.repo", {}
    if len(nouns) < 2:
        return "err.inbox.answer.nonumber", {}
    if not number(nouns[1]):
        return "err.inbox.answer.number", {"word": nouns[1]}
    if len(nouns) > 2:
        return "err.inbox.answer.extra", {"word": nouns[2]}
    if o.get("answer_bare") or (o["pick_label"] is None) == (o["say"] is None):  # one seen bare is no answer
        return "err.inbox.answer.how", {}
    if o["check"]:
        return "err.inbox.answer.check", {}
    if o["json"]:
        return "err.inbox.answer.json", {}
    return None


def answer_takes(o, nouns):
    return _answer_fault(o, nouns) is None


# ---- the two seams' work: which checkouts, and which reads --------------------------------------

def _one_each(paths):
    """The paths less a second naming of one folder, by device and inode (os.stat, links followed),
    the first kept; a path that cannot be stat-ed stays as the rule gave it (F4, F5)."""
    seen, kept = set(), []
    for path in paths:
        try:
            st = os.stat(path)
        except (OSError, ValueError):
            kept.append(path)
            continue
        if (st.st_dev, st.st_ino) not in seen:
            seen.add((st.st_dev, st.st_ino))
            kept.append(path)
    return kept


def _covers(cmd, paths, notes):
    """covers.covers' {rule, hq, checkouts}, less an entry of the user file's list that is neither
    absolute nor under `~/` (each one named in `notes`; a list with none left falls to the next
    rule), then, under every rule, less a second naming of one folder. A settings.Fault for a user
    file outside the subset."""
    cov = covering.covers(cmd.env, cmd.cwd, paths)
    rule, found = cov["rule"], cov["checkouts"]
    if rule == "checkouts":
        notes.extend(p for p in found if not os.path.isabs(p))
        found = [p for p in found if os.path.isabs(p)]
        if not found:
            repo = covering._repo(cmd.cwd)
            beside = covering._hq_folder(repo) if repo else None
            rule, found = ("hq", beside) if beside else ("cwd", [repo]) if repo else ("none", [])
    found = _one_each(found)
    hq = next((c for c in found if os.path.isdir(c) and covering.declares_hq(c)), None)
    return {"rule": rule, "hq": hq, "checkouts": found}


def _listed(reads):
    for read in reads if isinstance(reads, list) else ():
        if isinstance(read, dict) and isinstance(read.get("name"), str) and isinstance(read.get("argv"), list) \
                and all(isinstance(w, str) for w in read["argv"]):
            yield read["name"], list(read["argv"])


def _verbs(answer):
    """The names of the verbs a counted describe lists, each a name or an object with one."""
    verbs = answer.get("verbs")
    return [v["name"] if isinstance(v, dict) else v for v in verbs if isinstance(v, str) or
            isinstance(v, dict) and isinstance(v.get("name"), str)] if isinstance(verbs, list) else []


def _reads(cmd):
    """{read: {tool, exe, argv}}: the `status` reads of the tools the finder runs by name, on PATH
    or a plugin's own file (wish-list row n204), from their describe answers (cache and wall:
    tools.describe_all), the first read of a name winning."""
    own = cmd.tool[len("agentik-"):] if cmd.tool.startswith("agentik-") else cmd.tool
    on_path = tools.exes(own, cmd._on_path(), cmd.env, cmd.cwd)
    found = {}
    asked = [{"name": n, "exe": on_path[n]} for n in sorted(on_path)
             if n != own and tools.NAME.match(n)]
    if asked:
        answers = tools.describe_all(asked, cmd.env)[0]
        for entry in asked:
            answer = answers.get(entry["name"], (None, None))[1] or {}
            for read in answer.get("reads") or ():
                name = read.get("name")
                if read.get("kind") == "status" and name in READS and name not in found:
                    found[name] = {"tool": entry["name"], "exe": entry["exe"], "argv": list(read["argv"]),
                                   "verbs": _verbs(answer)}
    return found


# ---- an answer held to R3's object --------------------------------------------------------------
# Each check reads a value's kind by isinstance alone, so no value is walked before it passes: a text
# field is a str or null, a number an int or a finite float, a path a str with no NUL (F2, F3, F8).

def _has(obj, keys):
    return isinstance(obj, dict) and all(k in obj for k in keys)


def _int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _num(value):
    return _int(value) or isinstance(value, float) and value == value and abs(value) != float("inf")


def _text(value):
    return value is None or isinstance(value, str)


def _path(value):
    return isinstance(value, str) and "\x00" not in value


def _schema(obj, name):
    m = re.match(r"agentik\.%s/([0-9]+)\Z" % name, obj["schema"]) if isinstance(obj.get("schema"), str) else None
    return bool(m) and m.group(1).lstrip("0") in ("", "1") and obj.get("ok") is True  # no int() of digits


def _day(text):
    m = DAY.match(text) if isinstance(text, str) else None
    try:
        return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None
    except ValueError:
        return None


def _when(value):
    if _num(value):
        return float(value)
    return status.when(value) if isinstance(value, str) else None


def _top(obj, name):
    """The answer's frame: `repos` a list of mappings each with a path in `repo`, and `skipped` as
    R3 gives it; questions and charter also hold their schema and `ok`."""
    if not (_has(obj, ("repos", "skipped")) and isinstance(obj["repos"], list) and isinstance(obj["skipped"], list)):
        return False
    if not all(isinstance(r, dict) and _path(r.get("repo")) for r in obj["repos"]):
        return False
    if name == "backlog":
        return all(_path(s) for s in obj["skipped"])
    return _schema(obj, name) and all(_has(s, ("repo", "why")) and _path(s["repo"]) and _text(s["why"])
                                      for s in obj["skipped"])


def _question(q):
    return _has(q, Q_KEYS) and _int(q["n"]) and isinstance(q["state"], str) and q["state"] in STATES \
        and (q["line"] is None or _num(q["line"])) \
        and all(_text(q[k]) for k in ("title", "why", "proposed", "recommended", "text")) \
        and (q["state"] != "open" or _day(q["proposed"]) is not None)


def _questions(e):
    d = e.get("decided")
    return _has(e, ("file", "questions", "answered", "decided")) and (e["file"] is None or _path(e["file"])) \
        and (e["answered"] is None or _num(e["answered"])) and _has(d, ("count", "newest")) \
        and _num(d["count"]) and _text(d["newest"]) \
        and isinstance(e["questions"], list) and all(_question(q) for q in e["questions"])


def _charter(e):
    if not (_has(e, C_KEYS) and (e["file"] is None or _path(e["file"])) and _text(e["name"])
            and _text(e["next_act"]) and _when(e["mtime"]) is not None
            and (e["closed"] is None or isinstance(e["closed"], (bool, str)) or _num(e["closed"]))):
        return False
    return e["waits"] is None or isinstance(e["waits"], list) and all(
        _has(w, ("line", "what", "command")) and (w["line"] is None or _num(w["line"]))
        and _text(w["what"]) and _text(w["command"]) for w in e["waits"])


def _step(s):
    st = s.get("state") if isinstance(s, dict) else None
    return _has(s, S_KEYS) and _int(s["n"]) and _text(s["title"]) and _text(s["level"]) \
        and (s["line"] is None or _num(s["line"])) \
        and (st is None or _has(st, ("word", "on", "text")) and all(_text(st[k]) for k in ("word", "on", "text")))


def _backlog(e):
    return _has(e, ("handoff", "steps")) and (e["handoff"] is None or _path(e["handoff"])) \
        and isinstance(e["steps"], list) and all(_step(s) for s in e["steps"])


ITEMS = {"questions": _questions, "charter": _charter, "backlog": _backlog}


def _refuse_constant(word):
    raise ValueError("%s is no JSON number" % word)  # NaN, Infinity, -Infinity (F1)


def _settle(call, result):
    """The call's state, `ok` or one of R7's, and its answer; a checkout's own item is held to R3's
    kinds when it is read (`read`), so one bad item costs that checkout's read alone."""
    code, out, state = result
    call["exit"] = code
    if state == "timed out":
        call["state"] = "timed_out"
        return
    if state == "ran" and code != 0:
        call["state"] = "no_answer"
        return
    try:
        answer = json.loads(out.decode("utf-8", "replace"), parse_constant=_refuse_constant) \
            if state == "ran" else None
    except (ValueError, RecursionError):
        answer = None
    if isinstance(answer, dict) and _top(answer, call["name"]):
        call["state"], call["answer"] = "ok", answer
    else:  # exit 0 and no R3 object, or past tools.CAP, or it could not start
        call["state"] = "unknown"


# ---- the read ----------------------------------------------------------------------------------

def _real(path):
    try:
        return os.path.realpath(path)
    except (ValueError, OSError):
        return None


def _rel(path, repo):
    """A path from the checkout, where it is under it."""
    if not isinstance(path, str):
        return path
    top, real = _real(repo), _real(path)
    if os.path.isabs(path) and top and real and real.startswith(top.rstrip("/") + "/"):
        return os.path.relpath(real, top)
    return path


def _by_repo(entries):
    found = {}
    for e in entries:
        found.setdefault(_real(e["repo"] if isinstance(e, dict) else e), e)
    return found


def _checkout(path):
    co = {"repo": path, "name": os.path.basename(path.rstrip("/")) or path, "read": True, "why": None,
          "skipped": {}, "questions": [], "hands": None, "rows": [], "sitting": None, "decided": None,
          "answered": None, "unread": {}, "states": {}}
    if not os.path.isdir(path):
        co["read"], co["why"] = False, "notdir"
    else:
        try:
            os.listdir(path)
        except (OSError, ValueError):
            co["read"], co["why"] = False, "denied"
    return co


def _call(name, found, repo, argv_tail):
    r = found[name]
    return {"name": name, "tool": r["tool"], "exe": r["exe"], "argv": r["argv"], "tail": argv_tail,
            "repo": repo, "state": None, "exit": None, "answer": None}


def read(cmd, cov, found):
    """(checkouts, calls): every checkout with what each read gave it, and every call made, or
    one `no_tool` entry for a read no command gives. A checkout's state for a read is its call's,
    or `unknown` where the call answered and that checkout's item is not R3's."""
    cos = [_checkout(p) for p in cov["checkouts"]]
    ready = [co for co in cos if co["read"]]
    calls = []
    for name in READS:
        if name not in found:
            calls.append({"name": name, "tool": None, "exe": None, "argv": None, "tail": [], "repo": None,
                          "state": "no_tool", "exit": None, "answer": None})
        elif ready and name == "backlog":
            calls.extend(_call(name, found, co["repo"], [co["repo"]]) for co in ready)
        elif ready:
            calls.append(_call(name, found, None, [co["repo"] for co in ready]))
    jobs = [(i, [c["exe"]] + c["argv"] + c["tail"]) for i, c in enumerate(calls) if c["state"] is None]
    if jobs:
        results = tools.run_all(jobs, cmd.env, deadline=time.monotonic() + WALL)
        for i, _ in jobs:
            _settle(calls[i], results.get(i, (None, b"", "timed out")))
    for co in ready:
        real = _real(co["repo"])
        for call in calls:
            if call["state"] == "no_tool" or call["repo"] is not None and _real(call["repo"]) != real:
                continue
            state, entry = call["state"], None
            if state == "ok":
                entry = _by_repo(call["answer"]["repos"]).get(real)
                if entry is not None and not ITEMS[call["name"]](entry):
                    state = "unknown"
            co["states"][call["name"]] = (state, call)
            if state != "ok":
                co["unread"][call["name"]] = state
            elif entry is not None:
                _take(co, call["name"], entry)
            else:
                skipped = _by_repo(call["answer"]["skipped"]).get(real)
                if skipped is not None:
                    co["skipped"][call["name"]] = skipped.get("why") if isinstance(skipped, dict) else None
        for call in calls:
            if call["state"] == "no_tool":
                co["unread"][call["name"]] = "no_tool"
    return cos, calls


def _take(co, name, entry):
    repo = co["repo"]
    if name == "questions":
        d = entry["decided"]
        co["answered"], co["decided"] = entry["answered"], {"count": d["count"], "newest": d["newest"]}
        co["questions"] = [{"n": q["n"], "title": q["title"], "state": q["state"], "why": q["why"],
                            "recommended": q["recommended"], "proposed": q["proposed"],
                            "file": _rel(entry["file"], repo), "line": q["line"],
                            "waits": q["state"] == "open", "text": q["text"]} for q in entry["questions"]]
    elif name == "charter":
        co["sitting"] = {"charter": entry["name"], "mtime": entry["mtime"], "closed": entry["closed"],
                         "next_act": entry["next_act"]}
        if entry["waits"] is not None:
            co["hands"] = [{"what": w["what"], "command": w["command"], "file": _rel(entry["file"], repo),
                            "line": w["line"]} for w in entry["waits"]]
    else:
        co["rows"] = [{"n": s["n"], "title": s["title"], "text": s["state"]["text"],
                       "file": _rel(entry["handoff"], repo), "line": s["line"], "level": s["level"]}
                      for s in entry["steps"] if isinstance(s["state"], dict)
                      and s["state"]["word"] == "waiting" and s["state"]["on"] == "the owner"]


def _count(co):
    return sum(1 for q in co["questions"] if q["waits"]) + len(co["hands"] or ()) + len(co["rows"])


# ---- the words ---------------------------------------------------------------------------------

def _age(t, mtime, now):
    secs = max(0.0, now - (_when(mtime) or now))
    if secs < 3600:
        return t.text("inbox.age.min", n=int(secs // 60))
    if secs < 48 * 3600:
        return t.text("inbox.age.h", n=int(secs // 3600))
    return t.text("inbox.age.d", n=int(secs // 86400))


def _asked(t, proposed, now):
    day = _day(proposed)
    days = (datetime.date.fromtimestamp(now) - day).days if day else 0
    return t.text("inbox.age.today") if days <= 0 else t.text("inbox.age.d", n=days)


def _command(call):
    return " ".join([os.path.basename(call["exe"])] + call["argv"]) if call["exe"] else None


def _wall():
    return int(WALL) if float(WALL).is_integer() else WALL


def _unanswered(t, calls, cos):
    """The texts of R7's rows, in READS' order: a read no command gives, once; else, where every
    checkout's read ended in one state that is no answer, once, and otherwise once for each
    checkout whose read gave none, as `<read> in <name>`."""
    texts = []
    for name in READS:
        lost = [c for c in calls if c["name"] == name and c["state"] == "no_tool"]
        if lost:
            texts.append(t.text("inbox.read.no_tool", read=name))
            continue
        units = [(co, co["states"][name]) for co in cos if co["read"] and name in co["states"]]
        bad = [(co, state, call) for co, (state, call) in units if state != "ok"]
        if not bad:
            continue
        once = len(bad) == len(units) and len({state for _, state, _ in bad}) == 1
        for co, state, call in bad[:1] if once else bad:
            word = name if once else t.text("inbox.read.where", read=name, name=co["name"])
            texts.append(t.text("inbox.read." + state, read=word, command=_command(call), exit=call["exit"],
                                wall=_wall()))
    return texts


def _hand_what(h):
    what = h["what"] if isinstance(h["what"], str) else ""
    return what[2:] if h["command"] is None and what.startswith("- ") else what


def _shown(value):
    return "" if value is None else value


def _head(t, co):
    if not co["read"]:
        return "note", t.text("inbox.repo.unread", why=t.text("inbox.why." + co["why"]))
    n = _count(co)
    if n:
        return "warn", t.text("inbox.repo.waits.one") if n == 1 else t.text("inbox.repo.waits", n=n)
    if co["unread"]:
        return "note", t.text("inbox.repo.partial")
    return "ok", t.text("inbox.repo.none")


def _rows(t, co, now):
    """The block's rows: (kind, text, after, dim), questions first, then hands, rows, sitting, decided."""
    rows = []
    for q in co["questions"]:
        if q["state"] == "open":
            after = t.text("inbox.question.open", label=_shown(q["recommended"]), age=_asked(t, q["proposed"], now))
        elif q["state"] == "answered":
            after = t.text("inbox.question.answered")
        else:
            after = t.text("inbox.question.unreadable", why=_shown(q["why"]))
        rows.append((t.text("inbox.kind.question", n=q["n"]), _shown(q["title"]), after, False))
    for h in co["hands"] or ():
        if h["command"] is None:
            after = t.text("inbox.hand.bare", file=_shown(h["file"]), line=_shown(h["line"]))
        else:
            after = t.text("inbox.hand.run", command=h["command"])
        rows.append((t.text("inbox.kind.hand"), _hand_what(h), after, False))
    for r in co["rows"]:
        rows.append((t.text("inbox.kind.row", n=r["n"]), _shown(r["text"]),
                     t.text("inbox.row.holds", title=_shown(r["title"])), False))
    s = co["sitting"]
    if s is not None:
        values = {"charter": _shown(s["charter"]), "age": _age(t, s["mtime"], now), "word": _shown(s["next_act"])}
        mid = "inbox.sitting.closed" if s["closed"] else "inbox.sitting.nopart" if co["hands"] is None \
            else "inbox.sitting"
        rows.append((t.text("inbox.kind.sitting"), t.text(mid, **values), None, True))
    d = co["decided"]
    if d is not None and d["count"] > 0:
        rows.append((t.text("inbox.kind.decided"), t.text("inbox.decided", count=d["count"],
                                                          newest=_shown(d["newest"])), None, True))
    return rows


def _check_lines(t, unanswered, cos):
    lines = [t.text("inbox.check.read", what=w) for w in unanswered]
    for co in cos:
        name = co["name"]
        if not co["read"]:
            lines.append(t.text("inbox.check.unread", name=name, why=t.text("inbox.why." + co["why"])))
            continue
        for q in co["questions"]:
            if q["waits"]:
                lines.append(t.text("inbox.check.question", name=name, n=q["n"], title=_shown(q["title"]),
                                    label=_shown(q["recommended"])))
        for h in co["hands"] or ():
            if h["command"] is None:
                lines.append(t.text("inbox.check.hand.bare", name=name, what=_hand_what(h), file=_shown(h["file"]),
                                    line=_shown(h["line"])))
            else:
                lines.append(t.text("inbox.check.hand", name=name, what=_hand_what(h), command=h["command"]))
        for r in co["rows"]:
            lines.append(t.text("inbox.check.row", name=name, n=r["n"], text=_shown(r["text"])))
    return lines


# ---- the verb ----------------------------------------------------------------------------------

def do_inbox(cmd, nouns):
    """`inbox [REPO...] [NUMBER...] [--check] [--json]` (packet in4-inbox R2 to R14), framed as
    `status` is (status.do_status): while it reads, SIGTERM and SIGHUP raise status.Signalled, so
    tools.run_all ends every read's group on its way out, and the verb exits 128 plus the signal;
    an interrupt exits 130 and a closed stdout 141, each with no traceback (review 1 F10)."""
    saved = {}
    try:
        for sig in (signal.SIGTERM, signal.SIGHUP):
            saved[sig] = signal.signal(sig, status._signalled)
    except ValueError:  # not the main thread: the default actions stay
        pass
    try:
        return _inbox(cmd, nouns)
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        return 128 + signal.SIGPIPE
    except status.Signalled as s:
        return 128 + s.signum
    finally:
        for sig, handler in saved.items():
            signal.signal(sig, handler)


def _flushed(t):
    """The answer so far sent; a BrokenPipeError where the reader has gone."""
    t.flush()
    if t.out.gone:
        raise BrokenPipeError("stdout closed")


def _covered(cmd, paths, notes):
    """_covers' list, refused where the user file is outside the subset or nothing is covered."""
    t, home = cmd.t, cmd.env.get("HOME")
    try:
        cov = _covers(cmd, paths, notes)
    except settings.Fault as f:
        fault = t.text("config.fault" if f.line else "config.fault.noline",
                       path=plan.shown(f.path, home), line=f.line, why=f.why)
        raise cmd.Refusal("bad_file", "err.inbox.file", None, fault=fault)
    if cov["rule"] == "none":
        raise cmd.Refusal("no_checkout", "err.inbox.nowhere", cmd.say("help", "inbox"),
                          path=plan.shown(settings.user_path(cmd.env), home))
    return cov


def _named(cmd, word):
    """R3: the covered checkouts whose name is `word`, by the bare inbox's rule from this cwd."""
    cov = _covered(cmd, [], [])
    return cov, [co["repo"] for co in map(_checkout, cov["checkouts"]) if co["name"] == word]


def _is_path(word):
    return "/" in word or word in (".", "..")


def _answer(cmd, nouns):
    """R2 to R7 of in5b: refuse what the words, the checkout, the writer or the terminal do not
    allow; then run the writer's `reply N` as this process's child in the checkout (row
    in5c-answer-line R1, R2) and, after a write, send that checkout's sitting the pointer line
    (R3 to R8). The exit is the writer's."""
    o, t, Refusal = cmd.opts, cmd.t, cmd.Refusal
    fault = _answer_fault(o, nouns)
    if fault:
        raise Refusal("usage", fault[0], cmd.say("help", "inbox"), **fault[1])
    word, n = nouns[0], nouns[1]
    if _is_path(word):
        path = word
    else:
        cov, hits = _named(cmd, word)
        if not hits:
            names = ", ".join(_checkout(p)["name"] for p in cov["checkouts"])
            raise Refusal("unknown_repo", "err.inbox.answer.unknown", cmd.say("inbox"), word=word, names=names)
        if len(hits) > 1:
            raise Refusal("two_repos", "err.inbox.answer.twice", cmd.say("inbox"), word=word,
                          paths=", ".join(hits))
        path = hits[0]
    if not os.path.isdir(path):
        raise Refusal("not_a_directory", "err.inbox.answer.notdir", cmd.say("help", "inbox"), path=word)
    reads = _reads(cmd)  # the one pass: the writer here, the sender after the write (in5c R4)
    found = reads.get("questions")
    if not found:
        raise Refusal("no_reads", "err.inbox.tools", cmd.say("setup"), exit_code=3)
    if WRITER not in found["verbs"]:
        raise Refusal("no_writer", "err.inbox.answer.writer", cmd.say("update"), tool="agentik-" + found["tool"])
    if not (o["yes"] or o["dry_run"]) and not (os.isatty(0) and os.isatty(2)):
        raise Refusal("no_terminal", "err.inbox.answer.tty", cmd.say("help", "inbox"))
    if o["yes"] and not o["dry_run"]:  # s2-live-wiring-reply-tty R5, before the writer starts
        _at_terminal(cmd)
    exe = os.path.join(os.getcwd(), found["exe"])  # joined, never normalised (review 2 F1)
    # the value rides its flag as one word, so one that opens with `-` is never the writer's option (N1)
    argv = [exe, WRITER, n, "--pick=" + o["pick_label"] if o["say"] is None else "--say=" + o["say"]]
    argv += (["--dry-run"] if o["dry_run"] else []) + (["--yes"] if o["yes"] else [])
    real = os.path.realpath(path)  # the address, read before the writer runs; no walk to a git top (R5)
    code = _write(cmd, argv, path)
    if code != 0 or o["dry_run"]:  # R3
        return code
    unsent = _send(cmd, reads, real, n)
    if unsent:  # R7: one line after the writer's; R8: nothing where it was sent
        why = t.text(unsent[0], **unsent[1])
        said = t.text("inbox.answer.unsent", name=os.path.basename(real) or real, why=why)
        t.table([("warn", [said + " " + t.text("inbox.answer.still", n=n)], None)], err=True, indent=0)
    return code


# s1-codex-owner-confirm R4: the session's and the decisions plugin's rule for an interpreter's
# script (gatesconfirm's eg5 R22, R25, R27), copied, since no plugin imports another's module;
# R2's test holds the three copies one rule. send.py imports this one.
def _base(command):
    """A process's command as one name: its base name, a login shell's `-` dropped, folded."""
    return os.path.basename(command.strip()).lstrip("-").casefold()


def _interpreter(command):
    found = _base(command)
    return found in ("node", "bun", "deno") or found.startswith("python")


def _scripts(words):
    """The words of an interpreter's command line that are no option, each by its base name,
    folded, read up to and with the first word no option comes right before; the module of
    `-m` ends the reading, and after `--` every word is read."""
    rest, out, after_option = words[1:], [], False
    for i, word in enumerate(rest):
        if word == "--":
            return out + [_base(x) for x in rest[i + 1:]]
        if word == "-m":
            return out + ([_base(rest[i + 1])] if i + 1 < len(rest) else [])
        if word.startswith("-"):
            after_option = True
            continue
        out.append(_base(word))
        if not after_option:
            break
        after_option = False
    return out


def hosted(words, interpreter=None):
    """The agent an interpreter hosts (`node .../codex`), by its script's name or any word of
    its own options, or None. `interpreter` says whether the process is an interpreter;
    else its first word does."""
    if not words:
        return None
    if not (_interpreter(words[0]) if interpreter is None else interpreter):
        return None
    return next((name for name in _scripts(words) if name in AGENTS), None)



def argv_of(pid):
    """R6 of s1-codex-owner-confirm: process `pid`'s argv as the kernel holds it, by `sysctl`
    `KERN_PROCARGS2` on macOS and `/proc/<pid>/cmdline` on Linux, each word whole, never `ps`'s
    text joined on spaces; None where it cannot be read (another user's process, one ended)."""
    import sys
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return None
    if sys.platform == "darwin":
        import ctypes
        try:
            libc = ctypes.CDLL(None, use_errno=True)
            most, size = ctypes.c_int(0), ctypes.c_size_t(ctypes.sizeof(ctypes.c_int))
            if libc.sysctl((ctypes.c_int * 2)(1, 8), ctypes.c_uint(2), ctypes.byref(most),
                           ctypes.byref(size), None, ctypes.c_size_t(0)) != 0 or most.value < 8:
                return None                                         # CTL_KERN, KERN_ARGMAX
            buf, size = ctypes.create_string_buffer(most.value), ctypes.c_size_t(most.value)
            if libc.sysctl((ctypes.c_int * 3)(1, 49, pid), ctypes.c_uint(3), buf,
                           ctypes.byref(size), None, ctypes.c_size_t(0)) != 0:
                return None                                         # KERN_PROCARGS2
        except (OSError, AttributeError, ValueError, TypeError, OverflowError):
            return None
        raw = buf.raw[:size.value]
        count = int.from_bytes(raw[:4], sys.byteorder) if len(raw) >= 4 else 0
        end = raw.find(b"\0", 4)                                    # after the executable's path
        if count < 1 or end < 0:
            return None
        words = raw[end:].lstrip(b"\0").split(b"\0")[:count]
        if len(words) < count:
            return None
    else:
        try:
            with open("/proc/%d/cmdline" % pid, "rb") as fh:
                raw = fh.read()
        except OSError:
            return None
        if not raw:
            return None                                             # a kernel thread, a zombie
        words = (raw[:-1] if raw.endswith(b"\0") else raw).split(b"\0")
    return [word.decode("utf-8", "surrogateescape") for word in words]


def _own(pid, command, args):
    """R6: the names process `pid` goes by, from its `ps` row (`ucomm`, `args`): its command and
    its first word by base name, as before, and the agent an interpreter hosts, read from the
    argv the kernel holds (`argv_of`), never from `args` split on spaces; None where an
    interpreter's argv cannot be read or its first word names no interpreter (build 4, review 3
    F1: an empty argv[0] shifts the words the kernel holds, so the reading fails closed)."""
    words = args.split()
    own = {os.path.basename(command)} | {os.path.basename(word) for word in words[:1]}
    if _interpreter(command) or any(_interpreter(word) for word in words[:1]):
        whole = argv_of(pid)
        if not whole or not _interpreter(whole[0]):
            return None
        agent = hosted(whole, True)
        if agent:
            own.add(agent)
    return own - {""}


PS_ROWS = ("-A", "-ww", "-o", "pid=", "-o", "ppid=", "-o", "ucomm=", "-o", "args=")  # R4


def ancestry(listing, pid):
    """R4: the names of process `pid` and its ancestors up to pid 1 in a `ps` listing of PS_ROWS,
    as the session's check reads them: each one's command, its first word and the agent an
    interpreter hosts (`codex exec` and `node <dir>/codex` both name `codex`, the script read
    whole by `argv_of`, R6); None where the listing does not hold `pid` or an interpreter's argv
    cannot be read."""
    rows = {}
    for line in listing.splitlines():
        parts = line.split(None, 3)
        if len(parts) >= 3 and parts[0].isdigit() and parts[1].isdigit():
            rows[int(parts[0])] = (int(parts[1]), parts[2], parts[3] if len(parts) > 3 else "")
    if pid not in rows:
        return None
    names, seen = [], set()
    while pid in rows and pid not in seen:
        seen.add(pid)
        parent, command, args = rows[pid]
        own = _own(pid, command, args)                    # R6: an interpreter's argv, whole
        if own is None:
            return None
        names.extend(sorted(own))
        pid = parent
    return names


def _ancestors():
    """The names of this process and its ancestors up to pid 1, by one `ps` (`ancestry`); None
    where the listing cannot be read or does not hold this process."""
    try:
        found = subprocess.run([PS, *PS_ROWS], capture_output=True, timeout=WALL,
                               stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    if found.returncode != 0:
        return None
    return ancestry(found.stdout.decode("utf-8", "replace"), os.getpid())


def _open_tty():
    """The terminal device, opened without becoming the controlling one; OSError where none."""
    return os.fdopen(os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY), "r+b", buffering=0)


# R5: the lookups, each replaced by a test
HOST = {"ancestors": _ancestors, "tty": _open_tty}


def _at_terminal(cmd):
    """R5: a Refusal, exit 2, where `--yes` would write from inside an agent's session (one of
    MARKERS or a variable of FAMILIES but the exact names of OWNER_NAMES in the environment, or
    one of AGENTS this process or above
    it, or a listing that cannot say) or where `/dev/tty` does not open; the device opened is
    closed at once."""
    key = next((k for k in sorted(cmd.env) if k not in OWNER_NAMES
                and (k in MARKERS or k.startswith(FAMILIES))), None)
    if key is not None:
        why = "the environment holds %s" % key
    else:
        names = HOST["ancestors"]()
        if names is None:
            why = "this process's ancestors cannot be read"
        else:
            # a name as the decisions plugin folds it: a login shell's `-` dropped, any case
            agent = next((b for b in map(_base, names) if b in AGENTS), None)
            why = None if agent is None else "an ancestor process is `%s`" % agent
    if why is not None:
        raise cmd.Refusal("inside_session", "err.inbox.answer.inside", None, why=why)
    try:
        handle = HOST["tty"]()
    except OSError as exc:
        raise cmd.Refusal("no_tty", "err.inbox.answer.notty", None, why=exc.strerror or str(exc))
    handle.close()


def _write(cmd, argv, path):
    """R1, R2: the writer run as this process's child, its cwd `path`, the person's environment and
    this process's three descriptors, and waited for; its exit code. While it runs SIGINT and
    SIGQUIT do nothing here (a handler, not SIG_IGN, so the writer starts with their defaults; one
    the caller ignores stays ignored, so the writer inherits it, review 1 F2) and SIGTERM and SIGHUP
    are passed on to it; a writer ended by a signal ends this process by it, one whose action
    cannot be set (SIGKILL) as well (review 1 F1)."""
    box, saved = {}, {}

    def still(signum, frame):
        pass

    def forward(signum, frame):
        if "proc" in box:
            try:
                os.kill(box["proc"].pid, signum)
            except OSError:
                pass
        else:
            box.setdefault("early", signum)

    try:
        for sig, handler in ((signal.SIGINT, still), (signal.SIGQUIT, still),
                             (signal.SIGTERM, forward), (signal.SIGHUP, forward)):
            if handler is still and signal.getsignal(sig) == signal.SIG_IGN:
                continue  # the caller's ignore, inherited by the writer as at the pin (review 1 F2)
            saved[sig] = signal.signal(sig, handler)
    except ValueError:  # not the main thread: the actions stay
        pass
    cmd.t.flush()
    try:
        try:
            box["proc"] = proc = subprocess.Popen(argv, cwd=path, env=dict(cmd.env))
        except OSError:
            if "early" not in box:
                raise cmd.Refusal("no_run", "err.inbox.answer.exec", None, path=argv[0])
            code = -box["early"]  # n322: a signal held for a writer that never started ends this process
        else:
            if "early" in box:
                os.kill(proc.pid, box["early"])
            code = proc.wait()
    finally:
        for sig, handler in saved.items():
            signal.signal(sig, handler)
    if code < 0:  # the wait status its caller read when the writer was this process
        cmd.t.flush()
        if -code not in (signal.SIGKILL, signal.SIGSTOP):  # an action that cannot be set (review 1 F1)
            signal.signal(-code, signal.SIG_DFL)
        os.kill(os.getpid(), -code)
        return 128 - code  # only where that signal did not end this process
    return code


def _send(cmd, reads, real, n):
    """R4 to R6: the pointer line to the checkout at `real`, by the `line send --text` of the tool
    that gives the `charter` read, run as a read is run under WALL seconds. None when it exited 0,
    else (the cause's message id, its values) for R7's line."""
    sender = reads.get("charter")
    if not sender or SENDER not in sender["verbs"]:
        return "inbox.answer.why.none", {}
    exe = os.path.join(os.getcwd(), sender["exe"])  # joined, never normalised, as the writer's
    argv = [exe, SENDER, "send", real, "--text=" + SENTENCE % n]
    command = " ".join([os.path.basename(exe), SENDER, "send"])
    saved = {}
    try:
        if signal.getsignal(signal.SIGQUIT) != signal.SIG_IGN:  # SIGQUIT stops it as SIGINT does (review 1 F3)
            saved[signal.SIGQUIT] = signal.signal(signal.SIGQUIT, status._signalled)
    except ValueError:  # not the main thread: the action stays
        pass
    try:
        code, _, state = tools.run_all([("line", argv)], cmd.env, deadline=time.monotonic() + WALL,
                                       drop={"line"})["line"]  # n323: its stdout is never read
    except (KeyboardInterrupt, status.Signalled):
        return "inbox.answer.why.stopped", {}
    finally:
        for sig, handler in saved.items():
            signal.signal(sig, handler)
    if state == "timed out":
        return "inbox.answer.why.wall", {"command": command, "wall": _wall()}
    if state != "ran":
        return "inbox.answer.why.run", {"command": command}
    if code == 0:
        return None
    if code == 2:
        return "inbox.answer.why.old", {"command": command, "update": cmd.say("update")}
    if code < 0:
        return "inbox.answer.why.signal", {"command": command}
    return "inbox.answer.why.failed", {"command": command}  # no code on a screen line (sc18 R1)


def _inbox(cmd, nouns):
    o, t, Refusal = cmd.opts, cmd.t, cmd.Refusal
    if nouns[:1] == [ANSWER]:
        return _answer(cmd, nouns[1:])
    home = cmd.env.get("HOME")
    numbers = [k for k, noun in enumerate(nouns) if number(noun)]
    if o["check"] and numbers:
        raise Refusal("two_answers", "err.inbox.both", cmd.again({cmd.at[k + 1]: [] for k in numbers}))
    notes = []
    cov = _covered(cmd, [n for n in nouns if not number(n)], notes)
    user = plan.shown(settings.user_path(cmd.env), home)
    found = _reads(cmd)
    if not found:
        raise Refusal("no_reads", "err.inbox.tools", cmd.say("setup"), exit_code=3)
    if notes and not (t.quiet or o["check"]):
        t.table([("note", [t.text("inbox.note.entry", entry=n, path=user)], None) for n in notes],
                err=True, indent=0)
    cos, calls = read(cmd, cov, found)
    now = time.time()
    count = sum(_count(co) for co in cos if co["read"])
    complete = all(co["read"] and not co["unread"] for co in cos) and \
        not any(c["state"] == "no_tool" for c in calls)
    unanswered = _unanswered(t, calls, cos)
    obj = {"schema": "agentik.inbox/1", "ok": True, "covers": cov, "count": count, "complete": complete,
           "reads": [{"name": c["name"], "tool": c["tool"], "state": c["state"], "exit": c["exit"],
                      "repo": c["repo"]} for c in calls],
           "checkouts": [{k: co[k] for k in ("repo", "name", "read", "why", "skipped", "unread", "hands",
                                            "rows", "sitting", "decided", "answered")}
                         for co in cos]}
    for shown, co in zip(obj["checkouts"], cos):
        shown["questions"] = [{k: q[k] for k in ("n", "title", "state", "why", "recommended", "proposed",
                                                 "file", "line", "waits")} for q in co["questions"]]
    if numbers:
        return _opened(cmd, nouns, numbers, cos, obj, now)
    if o["check"]:
        lines = _check_lines(t, unanswered, cos)
        if o["json"]:
            t.json(dict(obj, check=True, lines=lines))
        else:
            for line in lines:
                t.line("inbox.open.line", text=line)
        _flushed(t)
        return 1 if lines else 0
    if o["json"]:
        t.json(obj)
        _flushed(t)
        return 0
    _list(cmd, cov, cos, unanswered, count, complete, now)
    first = next((q["n"] for co in cos for q in co["questions"] if q["waits"]), None)
    if unanswered:
        t.hint("hint.inbox.doctor", **cmd.slots())
    elif cov["rule"] == "cwd":
        t.hint("hint.inbox.checkouts", path=user)
    elif first is not None:
        t.hint("hint.inbox.open", n=first, command=cmd.again({cmd.at[0]: ["inbox", str(first)]}))
    return 0


def _list(cmd, cov, cos, unanswered, count, complete, now):
    t = cmd.t
    where = t.text("inbox.checkouts.one") if len(cos) == 1 else t.text("inbox.checkouts", m=len(cos))
    hq = os.path.basename((cov["hq"] or "").rstrip("/"))
    covers = t.text(RULE[cov["rule"]], name=hq)
    if count:
        mid = "inbox.title" if complete else "inbox.title.partial"
    else:
        mid = "inbox.title.none" if complete else "inbox.title.partial.none"
    t.line(mid, n=count, checkouts=where, covers=covers)
    t.table([("note", [t.text("inbox.kind.unread"), text], None) for text in unanswered], indent=0)
    ellipsis = term.glyphs_for(t.out.mode).ellipsis
    for co in cos:
        t.blank()
        mark, text = _head(t, co)
        t.table([(mark, [term.name(co["name"]), text], None)], indent=0)
        _flushed(t)
        rows = _rows(t, co, now) if co["read"] else []
        if not rows:
            continue
        lead = INDENT + max(len(r[0]) for r in rows) + len(term.GAP)
        table = []
        for kind, text, after, dim in rows:
            if dim:
                if t.out.tty:  # a sitting's last word ends one column short of the width
                    room = t.out.width() - 1 - lead
                    if term.columns(text) > room > 0:
                        text = term.fit(text, room, ellipsis)
                table.append((None, [term.path(kind), term.path(text)], None))
            else:
                table.append((None, [kind, text], after))
        t.table(table, indent=INDENT)
        _flushed(t)


def _opened(cmd, nouns, numbers, cos, obj, now):
    """R12: each checkout read that holds a question of each number given, its block as written."""
    t = cmd.t
    held = {}
    for k in numbers:
        n = int(nouns[k])
        held[k] = [(co, q) for co in cos if co["read"] for q in co["questions"] if q["n"] == n]
    missing = [k for k in numbers if not held[k]]
    if missing:
        raise cmd.Refusal("unknown_number", "err.inbox.number", cmd.again({cmd.at[k + 1]: [] for k in missing}),
                          n=nouns[missing[0]])
    opened = [(co, q) for k in numbers for co, q in held[k]]
    try:  # R9: the answer's line names a checkout as R3 would find it, else by its path
        covered = [_checkout(p) for p in _covers(cmd, [], [])["checkouts"]]
    except settings.Fault:
        covered = []
    if cmd.opts["json"]:
        t.json(dict(obj, opened=[{"repo": co["repo"], "name": co["name"], "n": q["n"], "state": q["state"],
                                  "text": q["text"], "file": q["file"], "line": q["line"]} for co, q in opened]))
        _flushed(t)
        return 0
    for i, (co, q) in enumerate(opened):
        if i:
            t.blank()
        t.table([(None, [term.name(co["name"]), t.text("inbox.open.title", n=q["n"], state=q["state"],
                                                        age=_asked(t, q["proposed"], now))], None)], indent=0)
        t.blank()
        for line in (q["text"] if isinstance(q["text"], str) else "").splitlines():
            t.line("inbox.open.line", text=line)
        t.blank()
        named = [c for c in covered if c["name"] == co["name"]]
        word = co["name"] if len(named) == 1 and _real(named[0]["repo"]) == _real(co["repo"]) \
            and not _is_path(co["name"]) else co["repo"]
        t.line("inbox.open.reply", command=cmd.say("inbox", ANSWER, word, str(q["n"])) + " --pick <label>")
        t.line("inbox.open.answer", file=_shown(q["file"]), line=_shown(q["line"]))
        t.line("inbox.open.sitting", name=co["name"])
    _flushed(t)
    return 0
