"""`issue`: a problem drafted on this machine and sent only by a person (hq design/22; packet
rp6-verb). It joins the four modules: `gather` reads the facts, `scrub` takes out what is
private, `form` writes the draft's bytes, and `send` shows them on the terminal device and files
them after the typed word.

The words: none (the drafts and their state), `new [TOOL]` (with `--request`, `--wants` and
`--why`, a request: packet iw1-request), `show`, `strike WORD...`, `drop
SECTION...`, `edit`, `reword FILE`, `send` and `discard`. A draft is a folder of
${XDG_STATE_HOME:-~/.local/state}/agentik-suite/issues/, mode 0700: `issue.md`, the exact bytes,
and `draft.json`, its fields, repo, fingerprint and counts; `sent.json` once it is filed. Raw text
reaches no file, no message and no exception: only scrubbed values are written or printed. `new`
calls no network; `send` reads the one file once, and those bytes are what it checks, shows and
files.

Each refusal is sc4's two lines (`cmd.Refusal`): the cause, then `next:` and the line typed,
mended, where the suite would run it and it only reads; a word that writes or sends is never
offered, so the help of the verb stands in for it. Each word answers --json with one
`agentik.issue/1` object on stdout, and no key holds an absolute path (rp6 phase 2, review 1 F6).
"""
import difflib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time

from . import form, gather, plan, render, scrub, send, term

WORDS = ("new", "show", "strike", "drop", "edit", "reword", "send", "discard")
WRITERS = ("new", "strike", "drop", "edit", "reword", "discard")  # each refuses --dry-run (review 2)
SCHEMA = "agentik.issue/1"
ID = re.compile(r"[0-9]{8}T[0-9]{6}Z-[0-9a-f]{4}\Z")
READ_CAP = 1 << 20  # bytes of a draft or a render read back
# The cut of a free value scrubbed again (A1), by its key: gather's bounds, the title's own.
CAPS = {"ran": gather.RAN, "expected": gather.EXPECTED, "happened": gather.LINE,
        "title": form.TITLE_BYTES, "name": gather.ROW_NAME, "detail": gather.ROW_DETAIL,
        "wants": gather.LINE, "why": gather.LINE}
# A problem's flags, none of which goes with --request (packet iw1-request R1), by their keys
PROBLEM_FLAGS = (("ran", "--ran"), ("exit", "--exit"), ("output", "--output"), ("expected", "--expected"),
                 ("render", "--render"))
REQUEST_FLAGS = (("wants", "--wants"), ("why", "--why"))
HIGHLIGHT = "7"  # a placeholder or an unsure span, on a terminal


def reads(nouns):
    """True where `issue` with these words only reads: bare, with --check, or `show`. Only such a
    line is offered behind `next:`; --dry-run makes no other word a read (phase 2)."""
    return not nouns or list(nouns) == ["show"]


def takes(o, nouns):
    """True where `issue` takes these words and flags, by its refusals that read no file."""
    if not nouns:
        return not o["render"]
    word, rest = nouns[0], nouns[1:]
    if word not in WORDS or o["check"] or o["dry_run"] and word in WRITERS or \
            o["render"] and word != "new":
        return False
    if word == "new":
        return len(rest) <= 1 and (o["exit"] is None or _exit(o["exit"]) is not None) and \
            _mixed(o) is None
    if word == "strike":
        return bool(rest)
    if word == "drop":
        return bool(rest) and all(r in form.SECTIONS for r in rest)
    if word == "reword":
        return len(rest) == 1
    return not rest and not (word == "send" and o["yes"])


def _mixed(o):
    """(message id, flag) of the first flag that does not go with the kind --request chooses."""
    if o.get("request"):
        for key, flag in PROBLEM_FLAGS:
            if o.get(key) not in (None, False):
                return "err.issue.request.flag", flag
    else:
        for key, flag in REQUEST_FLAGS:
            if o.get(key) is not None:
                return "err.issue.request.alone", flag
    return None


def _exit(value):
    return int(value) if re.fullmatch(r"[0-9]{1,3}", value) and int(value) <= 255 else None


class _Buffer:
    """A stream the in-process doctor writes to."""

    def __init__(self):
        self.parts = []

    def write(self, text):
        self.parts.append(text)

    def flush(self):
        pass


def drafts_dir(env):
    state = env.get("XDG_STATE_HOME") or ""
    if not os.path.isabs(state):
        state = os.path.join(env.get("HOME") or os.path.expanduser("~"), ".local", "state")
    harness_dir = os.path.join(state, "agentik-harness", "issues")
    legacy_dir = os.path.join(state, "agentik-suite", "issues")
    if not os.path.lexists(harness_dir) and os.path.lexists(legacy_dir):
        return legacy_dir
    return harness_dir


def _made(path):
    """When a draft folder was made, which orders two drafts of one second."""
    try:
        return os.lstat(path).st_ctime_ns
    except OSError:
        return 0


def _drafts(root):
    """Each draft folder, oldest first: {id, path, url (None unsent), meta}."""
    try:
        names = [n for n in os.listdir(root) if ID.match(n)]
        names.sort(key=lambda n: (n[:16], _made(os.path.join(root, n))))
    except OSError:
        return []
    found = []
    for name in names:
        path = os.path.join(root, name)
        sent = plan._read_json(os.path.join(path, "sent.json"))
        meta = plan._read_json(os.path.join(path, "draft.json"))
        url = sent.get("url") if isinstance(sent, dict) else None
        found.append({"id": name, "path": path, "url": url if isinstance(url, str) else None,
                      "meta": meta if isinstance(meta, dict) else {}})
    return found


def _slots(cmd):
    words = {w: cmd.say("issue", w) for w in WORDS}
    return dict(cmd.slots(), issue=cmd.say("issue"), check=cmd.say("issue", "--check"), **words)


def _usage(cmd, code, mid, remedy=None, exit_code=2, **values):
    """A refusal in sc4's two lines: the cause, then `next:` and `remedy`, a command from
    `cmd.offer` or `cmd.again` (each offers a line only where the suite would run it and it only
    reads, else the help of the verb), by default the help of the verb; False for no `next:`."""
    remedy = cmd.say("help", "issue") if remedy is None else remedy or None
    return cmd.Refusal(code, mid, remedy, exit_code, **dict(_slots(cmd), **values))


def _json(cmd, d, **more):
    cmd.t.json(dict({"schema": SCHEMA, "ok": True, "id": d["id"]}, **more))


# ---- the words ---------------------------------------------------------------------------

def do_issue(cmd, nouns):
    """The verb in the frame: a file of the drafts that cannot be read, written or removed is a
    refusal that names no path, never a traceback (review 1 F5)."""
    try:
        return _word(cmd, nouns)
    except BrokenPipeError:
        raise
    except (OSError, UnicodeError):
        raise _usage(cmd, "unreadable", "err.issue.io", cmd.offer(["issue"]))


def _word(cmd, nouns):
    o = cmd.opts
    word = nouns[0] if nouns else None
    if word is not None and word not in WORDS:
        near = difflib.get_close_matches(word, WORDS, n=1, cutoff=0.6)
        if near:
            raise _usage(cmd, "unknown_word", "err.issue.word.near", cmd.again({cmd.at[1]: near}),
                         word=word, near=near[0])
        raise _usage(cmd, "unknown_word", "err.issue.word", word=word)
    if o["render"] and word != "new":  # new alone renders: a draft is rendered as it is made
        raise _usage(cmd, "render_new", "err.issue.render", cmd.offer(["issue"] + ([word] if word else [])))
    if word is None:
        return _read(cmd)
    if o["dry_run"] and word in WRITERS:  # send alone keeps it: nothing is read, made or removed
        raise _usage(cmd, "dry_run", "err.issue.dry", word=word)
    if o["check"]:
        raise _usage(cmd, "check_alone", "err.issue.check", cmd.again({i: [] for i in cmd.at[1:]}))
    return globals()["_" + word](cmd, nouns[1:])


def _read(cmd):
    t = cmd.t
    found = _drafts(drafts_dir(cmd.env))
    unsent = [d for d in found if not d["url"]]
    if cmd.opts["json"]:
        t.json({"schema": SCHEMA, "ok": True, "drafts": [
            {"id": d["id"], "path": d["path"], "tool": d["meta"].get("tool"), "sent": d["url"]}
            for d in found]})
        return 1 if cmd.opts["check"] and unsent else 0
    if cmd.opts["check"]:
        for d in unsent:
            t.line("issue.check.waits", id=d["id"], tool=d["meta"].get("tool") or "")
        return 1 if unsent else 0
    if not found:
        t.line("issue.list.none")
        return 0
    for d in found:
        if d["url"]:
            t.line("issue.list.sent", id=d["id"], url=d["url"])
        else:
            t.line("issue.list.unsent", id=d["id"], tool=d["meta"].get("tool") or "",
                   title=_listed(d))
    if unsent:
        t.hint("hint.issue.read", _slots(cmd))
    return 0


def _target(cmd):
    """The draft a word acts on: `--draft ID`, else the newest unsent, else the newest. The
    drafts folder and the draft are each a real folder of this user's, open to no other, checked
    before anything is read, written or removed (review 1 F4, F5); a refusal names the draft by
    its id."""
    root = drafts_dir(cmd.env)
    if os.path.lexists(root):
        _private_path(cmd, root, True)
    found = _drafts(root)
    want = cmd.opts["draft"]
    if want is not None:
        d = ([d for d in found if d["id"] == want] or [None])[0]
        if d is None:
            raise _usage(cmd, "no_draft", "err.issue.draft", cmd.offer(["issue"]), id=want)
    else:
        unsent = [d for d in found if not d["url"]]
        if len(unsent) > 1:
            cmd.t.hint("hint.issue.which", _slots(cmd), id=unsent[-1]["id"], count=len(unsent))
        if not found:
            raise _usage(cmd, "no_draft", "err.issue.none", cmd.offer(["issue", "new"]))
        d = (unsent or found)[-1]
    _private_path(cmd, d["path"], True, d["id"])
    return d


def _public(cmd):
    try:
        return gather.load_public(cmd.lib)
    except ValueError:
        raise _usage(cmd, "no_table", "err.issue.public", cmd.offer(["doctor"]),
                     path=plan.shown(os.path.join(cmd.lib, gather.PUBLIC), cmd.env.get("HOME")))


def _machine(cmd, public, logins=()):
    try:
        return scrub.machine(cmd.env, cmd.cwd, public, logins)
    except scrub.PrivateUnreadable:
        raise _usage(cmd, "private_unreadable", "err.issue.private", False)


def _terminal(cmd):
    try:
        return sys.stdin.isatty() and cmd.t.err.tty
    except (AttributeError, ValueError, OSError):
        return False


def _ask(cmd, mid, **values):
    cmd.t.line(mid, err=True, **values)
    cmd.t.flush()
    try:
        return sys.stdin.readline().strip() or None
    except (OSError, ValueError, KeyboardInterrupt):
        return None


def _doctor(cmd):
    """This command's own `doctor --json`, in process over two buffers; None when unread."""
    from . import cli
    out, err = _Buffer(), _Buffer()
    cli.Command(["doctor", "--json"], dict(cmd.env), out, err).run()
    try:
        return json.loads("".join(out.parts))
    except ValueError:
        return None


# ---- layer 1 over the facts and the form (R4, A1) ------------------------------------------

def _joined(facts, fn):
    """map_free with the last lines as one text."""
    f = json.loads(json.dumps(facts))
    lines = f["output"]["lines"]
    f["output"]["lines"] = ["\n".join(lines)] if lines else []
    out = gather.map_free(f, fn)
    o = out["output"]
    o["lines"] = o["lines"][0].split("\n") if o["lines"] and isinstance(o["lines"][0], str) else []
    return out


class _Layer:
    """Layer 1 for one draft: one numbering, the unsure spans it marks, the machine's table."""

    def __init__(self, m, texts=()):
        self.m, self.st, self.unsure = m, scrub.numbering(texts), []

    def written(self):
        """Each placeholder this layer wrote, so a report names only what the scrub changed."""
        return set(self.st.values.values())

    def __call__(self, value):
        text, _counts, spans = scrub.scrub(value, self.m, state=self.st)
        for a, b, kind in spans:
            if kind == "unsure" and text[a:b] not in self.unsure:
                self.unsure.append(text[a:b])
        return text

    def dirty(self, value):
        return bool(scrub.detect(value, self.m))

    def facts(self, facts):
        """Scrubbed, bound, and each value that reads dirty after the bound scrubbed and bound
        once more, then `unreadable` (A1)."""
        b = gather.bound(_joined(facts, self))
        b = gather.bound(_joined(b, lambda v: self(v) if self.dirty(v) else v))
        out = _joined(b, lambda v: v if not self.dirty(v) else "\n".join(
            gather.UNREADABLE if self.dirty(l) else l for l in v.split("\n")))
        return _joined(out, lambda v: gather.UNREADABLE if self.dirty(v) else v)

    def form(self, fields, keys=None):
        """Each free value of the form (of `keys`, else all) through layer 1, cut to its bound,
        and `unreadable` when it still reads dirty."""
        for key, _line, value in list(form.free(fields)):
            if keys is not None and key not in keys:
                continue
            text = self(value)
            if key == "lines":
                text = "\n".join(gather._cut(l, gather.LINE) for l in text.split("\n"))
            else:
                text = gather._cut(text, CAPS.get(key.rsplit(".", 1)[-1], gather.LINE))
            if self.dirty(text):
                text = "\n".join(gather.UNREADABLE for _ in text.split("\n"))
            if text != value:
                fields = form.put(fields, key, text)
        return fields

    def guard(self, fields):
        """The last word of A1 on the form: a free value that reads dirty is `unreadable`."""
        for key, _line, value in list(form.free(fields)):
            if self.dirty(value):
                fields = form.put(fields, key, "\n".join(gather.UNREADABLE for _ in value.split("\n")))
        return fields


def _counts(data, only=None):
    """{kind: {"n": distinct placeholders, "lines": [line...]}} of the draft's bytes; of the
    placeholders in `only` alone when it is given (review 1 F3)."""
    found = {}
    for n, line in enumerate(data.decode("utf-8").split("\n"), 1):
        for mt in scrub.PH.finditer(line):
            if only is not None and mt.group() not in only:
                continue
            kind = mt.group(1) or mt.group(3)
            k = found.setdefault(kind, {"names": [], "lines": []})
            if mt.group() not in k["names"]:
                k["names"].append(mt.group())
            if n not in k["lines"]:
                k["lines"].append(n)
    return {kind: {"n": len(v["names"]), "lines": v["lines"]} for kind, v in sorted(found.items())}


# ---- new (R4) ------------------------------------------------------------------------------

def _tool(cmd, public, named, found, rows=None):
    """The tool the issue is about: the one named, else the one public tool failing, a tool from
    another source passed over (row fk6 R3), else the one asked for, else the suite."""
    tools, rows = public["tools"], rows or {}
    if named is not None:
        if named not in tools:
            raise _usage(cmd, "unknown_tool", "err.issue.tool", tool=named,
                         tools=", ".join(sorted(tools)))
        return named
    failing = []
    for g in (found or {}).get("tools") or []:
        if isinstance(g, dict) and g.get("name") in tools and not gather.foreign(rows.get(g["name"])) and any(
                isinstance(c, dict) and c.get("status") == "fail" for c in g.get("checks") or []):
            failing.append(g["name"])
    if len(failing) == 1:
        return failing[0]
    if _terminal(cmd):
        got = _ask(cmd, "issue.ask.tool", tools=", ".join(sorted(tools)))
        if got in tools:
            return got
    return "suite" if "suite" in tools else sorted(tools)[0]


def _foreign(cmd, rows, named):
    """Row fk6 R3, R4: an issue about a tool from another source is not made here, in one line."""
    if gather.foreign(rows.get(named)):
        raise _usage(cmd, "another_source", "err.issue.source", False, exit_code=1, tool=named)


def _new(cmd, nouns):
    o, t, env = cmd.opts, cmd.t, cmd.env
    if len(nouns) > 1:
        cmd._no_nouns(nouns[1:])
    mixed = _mixed(o)
    if mixed:
        raise _usage(cmd, "request_flag", mixed[0], flag=mixed[1])
    root = drafts_dir(env)
    if os.path.lexists(root):  # a draft is never made through a link (review 1 F4's kind)
        _private_path(cmd, root, True)
    if o["request"]:
        return _new_request(cmd, nouns, root)
    public = _public(cmd)
    m = _machine(cmd, public)
    exit_code = None
    if o["exit"] is not None:
        exit_code = _exit(o["exit"])
        if exit_code is None:
            raise _usage(cmd, "bad_exit", "err.issue.exit", value=o["exit"], flag="--exit")
    if nouns and nouns[0] not in public["tools"]:
        _tool(cmd, public, nouns[0], None)
    rows = gather.found(env, public, cmd.cwd)
    if nouns:
        _foreign(cmd, rows, nouns[0])
    found = _doctor(cmd)
    tool = _tool(cmd, public, nouns[0] if nouns else None, found, rows)
    _foreign(cmd, rows, tool)
    ran, expected = o["ran"], o["expected"]
    if ran is None and _terminal(cmd):
        ran = _ask(cmd, "issue.ask.ran")
    if expected is None and _terminal(cmd):
        expected = _ask(cmd, "issue.ask.expected")
    given = {"tool": tool, "ran": ran, "exit": exit_code, "output": o["output"], "expected": expected}
    facts = gather.facts(env, cmd.lib, given, lambda: found)
    # numbered past each placeholder the given values hold, so a typed <path-1> and a replaced
    # path never share a name (review 1 F3, design/22 item 4)
    texts = [facts["output"]["ran"], facts["words"]["expected"]] + facts["output"]["lines"] + \
        [r[k] for r in facts["checks"]["rows"] for k in ("name", "detail")]
    layer = _Layer(m, [t for t in texts if isinstance(t, str)])
    facts = layer.facts(facts)
    lines = [l for l in facts["output"]["lines"] if l.strip()]
    rows = [r for r in facts["checks"]["rows"] if r["status"] == "fail"]
    happened = lines[-1] if lines else rows[0]["detail"] if rows else ""
    launchers = {name: "agentik-" + name for name in public["tools"]}
    first = form.draft(facts, tool, happened, happened, "0" * 12)
    subject = form.subject(tool, first["ran"], first["exit"], first["rows"], launchers,
                           happened=first["happened"])
    parts = subject.split(":")
    verb = parts[2] if parts[0] in ("ran", "check") and parts[1] != "other" else ""
    fields = form.draft(facts, tool, form.title(verb, happened), happened,
                        form.fingerprint(tool, subject))
    fields, went = form.fit(layer.guard(fields))
    fields = _stamp(form.titled(fields))  # from the words as they stand (review 1 F2, F3; iw5 R1)
    path, meta, data, counts = _keep_new(root, public, tool, fields, layer)
    said = None
    if o["render"]:
        said = _render(cmd, {"id": meta["id"], "path": path, "meta": meta}, fields, public, data)
        data = said.pop("data")
        if "stopped" in said:  # review 1 F1, F5: the draft stands as made, and the verb ends
            try:
                t.line("issue.render.stopped", err=True, id=meta["id"])
                t.flush()
            except OSError:  # a closed terminal: the exit says it
                pass
            return 128 + said["stopped"]
    unsure = meta["unsure"]
    return _done_new(cmd, path, meta, data, counts, unsure, m, went, said)


def _keep_new(root, public, tool, fields, layer):
    """(path, meta, data, counts): a new draft's folder, its bytes and its draft.json written."""
    data = form.build(fields)
    path = _make(root)
    counts = _counts(data, layer.written())
    meta = {"schema": "agentik.issue-draft/1", "id": os.path.basename(path), "tool": tool,
            "repo": public["tools"][tool], "fingerprint": fields["fingerprint"],
            "title": fields["title"], "counts": counts, "unsure": layer.unsure, "fields": fields,
            "struck": []}
    term.keep(os.path.join(path, "issue.md"), data)
    term.keep(os.path.join(path, "draft.json"), (json.dumps(meta, indent=1) + "\n").encode("utf-8"))
    return path, meta, data, counts


def _done_new(cmd, path, meta, data, counts, unsure, m, went, said=None):
    """new's answer: the JSON object, or the draft printed whole, its counts and the warning."""
    t = cmd.t
    if cmd.opts["json"]:
        t.json(dict({"schema": SCHEMA, "ok": True, "id": meta["id"], "path": path, "tool": meta["tool"],
                     "repo": meta["repo"], "size": len(data),
                     "counts": {k: v["n"] for k, v in counts.items()}, "unsure": len(unsure),
                     "went": [list(w) for w in went]}, **({"render": said} if said else {})))
        return 0
    t.line("issue.new.done", tool=meta["tool"])
    if said:
        _said(cmd, said)
    _print_draft(cmd, data, unsure)
    _report(cmd, data, counts, unsure, m, went, meta["repo"])
    t.hint("hint.issue.new", _slots(cmd))
    return 0


# ---- a request (packet iw1-request) --------------------------------------------------------

def request_fields(m, tool, wants, why, versions, system):
    """(fields, layer) of a request (R1, R2): Wants and Why each read whole, through layer 1,
    folded to one line, cut to gather's line bound, scrubbed again where the cut left a shape and
    `unreadable` where one still reads; then the form's guard over every free value."""
    layer = _Layer(m, [v for v in (wants, why) if isinstance(v, str)])

    def one(value):
        if value is None:
            return None
        text = gather._cut(form._one_line(layer(gather._free(value))).strip(), gather.LINE)
        if layer.dirty(text):
            text = gather._cut(form._one_line(layer(text)).strip(), gather.LINE)
        return gather.UNREADABLE if layer.dirty(text) else text

    fields = form.request(tool, one(wants), one(why), versions, system, suite=gather._suite())
    return layer.guard(fields), layer


def _new_request(cmd, nouns, root):
    """`new [TOOL] --request`: the tool named, else the suite; Wants and Why as given, asked on a
    terminal where left out, never made up. No doctor, no checks, no plugins, no output."""
    o, env = cmd.opts, cmd.env
    public = _public(cmd)
    m = _machine(cmd, public)
    tools = public["tools"]
    if nouns:
        _tool(cmd, public, nouns[0], None)
    tool = nouns[0] if nouns else "suite" if "suite" in tools else sorted(tools)[0]
    rows = gather.found(env, public, cmd.cwd)
    _foreign(cmd, rows, tool)
    wants, why = o["wants"], o["why"]
    if wants is None and _terminal(cmd):
        wants = _ask(cmd, "issue.ask.wants")
    if not (wants or "").strip():
        raise _usage(cmd, "no_wants", "err.issue.request.wants")
    if why is None and _terminal(cmd):
        why = _ask(cmd, "issue.ask.why")
    why = why if (why or "").strip() else None
    other = {n for n, row in rows.items() if gather.elsewhere(row)}
    versions = gather.versions(env, public, gather._installed(env), [], other)
    fields, layer = request_fields(m, tool, wants, why, versions, gather.system(env))
    fields, went = form.fit(fields)
    fields = form.titled(fields)  # iw5-title-derived R1
    path, meta, data, counts = _keep_new(root, public, tool, fields, layer)
    return _done_new(cmd, path, meta, data, counts, layer.unsure, m, went)


def _render(cmd, d, fields, public, data):
    """`new --render` (packet rp8 R4): the narrator's script over the draft on disk, held to
    reword's road. {"rendered", and "why" with its slots, or "kept", or "added"; "data", the
    draft's bytes as they now stand}. No render is ever a refusal: the template stands."""
    why = {}
    try:
        script = render.find(cmd.env, cmd.lib)
        if script is None:
            return {"rendered": False, "why": "none", "data": data}
        try:
            mode = render.load(cmd.lib)["mode"]
        except ValueError:
            return {"rendered": False, "why": "none", "data": data}
        got = render.run(script, data, cmd.env, mode=mode, why=why)
    except render.Stopped as s:  # the script's group is ended and its folder gone by now
        _left(cmd, why)
        return {"rendered": False, "stopped": s.signum, "data": data}
    except KeyboardInterrupt:  # before the script started: nothing of it to end (review 1 F5)
        return {"rendered": False, "stopped": signal.SIGINT, "data": data}
    _left(cmd, why)
    if got is None:
        return dict({"rendered": False, "data": data}, why=why.get("code", "shape"),
                    **({"exit": why["exit"]} if "exit" in why else {}))
    kinds, added, saved = _rendered(cmd, d, fields, public, got)
    if kinds:
        return {"rendered": False, "why": "kept", "kept": kinds, "data": data}
    return {"rendered": True, "added": added, "data": saved}


def _left(cmd, why):
    """One line on stderr naming the render's folder when it could not be removed (review 1 F3)."""
    if "left" in why:
        try:
            cmd.t.line("issue.render.left", err=True, path=why["left"])
        except OSError:  # a closed terminal
            pass


def _said(cmd, said):
    """The render's one line, before the draft is printed."""
    t = cmd.t
    if said["rendered"]:
        t.line("issue.reword.done")
        if said["added"]:
            t.line("issue.reword.added", words=", ".join(said["added"]))
    elif said["why"] == "kept":
        t.line("issue.reword.kept", kinds=", ".join(said["kept"]))
    else:
        t.line("issue.render." + said["why"], secs=render.WALL, **({"code": said["exit"]} if "exit" in said else {}))


def _make(root):
    """A new draft folder, each folder this makes 0700."""
    state = os.path.dirname(os.path.dirname(root))
    os.makedirs(state, exist_ok=True)
    for folder in (os.path.dirname(root), root):
        if not os.path.isdir(folder):
            os.mkdir(folder, 0o700)
            os.chmod(folder, 0o700)
    while True:
        name = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + os.urandom(2).hex()
        path = os.path.join(root, name)
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:
            continue
        os.chmod(path, 0o700)
        return path


def _print_draft(cmd, data, unsure):
    """The draft's lines as the file holds them, one a line; each placeholder and unsure span
    painted on a terminal, and listed under the text off one."""
    t, marks = cmd.t, []
    for n, line in enumerate(data.decode("utf-8").split("\n")[:-1], 1):
        spans = [(mt.start(), mt.end()) for mt in scrub.PH.finditer(line)]
        for word in unsure:
            at = line.find(word)
            while word and at >= 0:
                spans.append((at, at + len(word)))
                at = line.find(word, at + len(word))
        t.marked(line, spans, HIGHLIGHT)
        if spans:
            marks.append((n, sorted(spans)))
    if not t.out.colour:
        lines = data.decode("utf-8").split("\n")
        for n, spans in marks:
            t.line("issue.new.mark", line=n, marks=", ".join(lines[n - 1][a:b] for a, b in spans))


def _report(cmd, data, counts, unsure, m, went, repo):
    t = cmd.t
    t.blank()
    for kind, c in counts.items():
        t.line("issue.new.replaced", n=c["n"], kind=kind, lines=", ".join(map(str, c["lines"])))
    t.line("issue.new.unsure", n=len(unsure))
    weak = scrub.weak(m)
    if weak:
        t.line("issue.new.weak", kinds=", ".join(weak))
    shown = [(w, n) for w, n in went if w != "over"]
    if shown:
        t.line("issue.new.went", went=", ".join("%s %d" % w for w in shown))
    t.line("issue.new.size", size=len(data), ceiling=form.CEILING)
    over = [n for w, n in went if w == "over"]
    if over:
        t.line("issue.new.over", size=over[0], over=over[0] - form.CEILING, **_slots(cmd))
    t.line("issue.new.repo", repo=repo)
    t.line("issue.new.warning")


# ---- the user's removals (R5) --------------------------------------------------------------

def _load(cmd, d, public):
    data = _read_file(cmd, os.path.join(d["path"], "issue.md"), d["id"])
    try:
        fields = form.parse(data, public["tools"])
    except form.NotTheForm as e:
        raise _usage(cmd, "not_the_form", "err.issue.form", _show_line(cmd, d), exit_code=1,
                     line=e.line, id=d["id"])
    _struck(d)
    return data, fields


def _struck(d):
    """The draft's list of struck words, [word, placeholder] pairs kept in draft.json. A draft
    that kept none when first read here (0.7.60, or 0.7.61 before its first save) starts an empty
    one and is `unlisted`: its title is always the one its source gives (iw5-title-derived R2)."""
    if not isinstance(d["meta"].get("struck"), list):
        d["meta"]["struck"] = []
        d["meta"]["unlisted"] = True
    return d["meta"]["struck"]


def _own(d):
    """Whether the draft's title is the one its person typed (R2): draft.json says so, and the
    draft kept its list from the start."""
    return bool(d["meta"].get("title_typed")) and not d["meta"].get("unlisted") \
        and isinstance(d["meta"].get("struck"), list)


def _derived(d, fields):
    """The title the fields' source gives, held to the draft's struck words as a typed one is, so
    a word an edit put back in the source never reaches it (iw5-title-derived review 1 F2)."""
    return scrub.typed(form.derived(fields), _struck(d))


def _titled(d, fields):
    """The fields with the title they are shown and sent with (iw5-title-derived R1, R2): the
    person's, under its mark, else its source's, each held to the struck words."""
    struck = _struck(d)
    return form.titled(fields, scrub.typed(fields["title"], struck) if _own(d) else _derived(d, fields))


def _listed(d):
    """The list's title of a draft: the one its saved fields give, else as draft.json holds it."""
    fields = d["meta"].get("fields")
    try:
        return _titled(dict(d, meta=dict(d["meta"])), fields)["title"]
    except (KeyError, TypeError, AttributeError, ValueError, IndexError):
        return d["meta"].get("title") or ""


def _show_line(cmd, d):
    return cmd.offer(["issue", "show"] + (["--draft", d["id"]] if cmd.opts["draft"] else []))


def _read_file(cmd, path, draft=None):
    """The bytes of the regular file at `path`, never followed through a link at its last part
    and never cut: past READ_CAP it is refused. `draft`, the id of the draft whose file it is,
    names it in a refusal; else the path as the person gave it."""
    if draft is None:
        why = dict(mid="err.issue.unreadable", path=plan.shown(path, cmd.env.get("HOME")))
    else:
        why = dict(mid="err.issue.unreadable.draft", id=draft, name=os.path.basename(path))
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        raise _usage(cmd, "unreadable", **why)
    try:
        if _kind(os.fstat(fd).st_mode) != _FILE:
            raise _usage(cmd, "unreadable", **why)
        chunks, size = [], 0
        while size <= READ_CAP:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
        if size > READ_CAP:
            raise _usage(cmd, "unreadable", **why)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _stamp(fields):
    """The fields with their fingerprint computed again from what they hold now: the tool's own
    launcher is `agentik-<tool>`, as `new` names it."""
    return form.stamp(fields, {fields["tool"]: "agentik-" + fields["tool"]})


def _save(cmd, d, fields, unsure=None):
    """Every strike, drop, edit and reword saves through here, so the marker's fingerprint is
    the hash of the saved words alone: a struck word is never in it (review 1 F2); and its title
    is the one its source gives, or the person's held to the struck words (iw5-title-derived)."""
    fields = _stamp(_titled(d, fields))
    data = form.build(fields)
    term.keep(os.path.join(d["path"], "issue.md"), data)
    meta = dict(d["meta"], fields=fields, title=fields["title"], fingerprint=fields["fingerprint"],
                counts=_counts(data))
    if unsure is not None:
        meta["unsure"] = unsure
    term.keep(os.path.join(d["path"], "draft.json"), (json.dumps(meta, indent=1) + "\n").encode("utf-8"))
    return data


def _strike(cmd, nouns):
    if not nouns:
        raise _usage(cmd, "no_word", "err.issue.strike")
    d, public = _target(cmd), _public(cmd)
    data, fields = _load(cmd, d, public)
    free = list(form.free(fields))
    joined = "\x00".join(v for _, _, v in free)
    struck, places = scrub.strike(joined, nouns)
    d["meta"]["struck"] = _struck(d) + _marks(joined, nouns)
    parts = struck.split("\x00")
    for (key, _line, value), new in zip(free, parts):
        if new != value:
            fields = form.put(fields, key, new)
    marks = [p for p in dict.fromkeys(scrub.STRUCK.findall(struck)) if "<struck-%s>" % p not in joined]
    t = cmd.t
    if places:
        _save(cmd, d, fields)
    marks = ["<struck-%s>" % p for p in marks]
    if cmd.opts["json"]:
        _json(cmd, d, words=len(marks), places=places, struck=marks)
        return 0
    words = t.text("issue.count.word" if len(marks) == 1 else "issue.count.words", n=len(marks))
    where = t.text("issue.count.place" if places == 1 else "issue.count.places", n=places)
    if not places:
        t.line("issue.strike.none", words=words, places=where)
        return 0
    t.line("issue.strike.done", words=words, places=where, marks=", ".join(marks))
    return 0


def _marks(joined, nouns):
    """[[word, placeholder]]: each word `scrub.strike` finds in `joined`, numbered as it numbers
    them, in the order given and once in any case."""
    top = max([0] + [int(n) for n in scrub.STRUCK.findall(joined)])
    out, seen = [], set()
    for w in nouns:
        if not w or w.lower() in seen:
            continue
        seen.add(w.lower())
        if scrub.strike(joined, [w])[1]:
            top += 1
            out.append([w, "<struck-%d>" % top])
    return out


def _drop(cmd, nouns):
    if not nouns:
        raise _usage(cmd, "no_section", "err.issue.drop.none", sections=", ".join(form.SECTIONS))
    for noun in nouns:
        if noun not in form.SECTIONS:
            raise _usage(cmd, "no_section", "err.issue.drop", section=noun,
                         sections=", ".join(form.SECTIONS))
    d, public = _target(cmd), _public(cmd)
    _data, fields = _load(cmd, d, public)
    held = form.sections(fields)
    for noun in nouns:  # a request holds two of the five (R4)
        if noun not in held:
            raise _usage(cmd, "no_section", "err.issue.drop.request", section=noun, sections=", ".join(held))
    _save(cmd, d, form.drop(fields, *nouns))
    if cmd.opts["json"]:
        _json(cmd, d, dropped=list(dict.fromkeys(nouns)))
        return 0
    cmd.t.line("issue.drop.done", sections=", ".join(dict.fromkeys(nouns)))
    return 0


def _held(cmd, records, got):
    """Row fk6 R2 (review 1 F5): a tool that the draft's own record, its file as read before the
    edit or its draft.json, gives the row `another source` keeps that row alone: a saved text
    that lacks it, or gives the tool a version, a commit or a launcher, is refused in one line,
    and the draft stays as it was. A draft with no such row edits as before."""
    end = " " + form.ANOTHER
    held = []
    for f in records:
        for item in (f.get("versions") or () if isinstance(f, dict) else ()):
            if isinstance(item, str) and item.endswith(end) and item[:-len(end)] not in held:
                held.append(item[:-len(end)])
    for name in held:
        if [i for i in got.get("versions") or () if i.split(" ", 1)[0] == name] != [name + end]:
            raise _usage(cmd, "another_source", "err.issue.edit.source", False, exit_code=1, tool=name)


def _edit(cmd, nouns):
    cmd._no_nouns(nouns)
    if not _terminal(cmd):
        raise _usage(cmd, "no_terminal", "err.issue.edit.tty")
    editor = cmd.env.get("VISUAL") or cmd.env.get("EDITOR")
    if not editor:
        raise _usage(cmd, "no_editor", "err.issue.edit.none")
    d, public = _target(cmd), _public(cmd)
    data, fields = _load(cmd, d, public)
    fields = _titled(d, fields)  # the copy shows the title `send` would send (iw5-title-derived R1)
    data = form.build(fields)
    m = _machine(cmd, public)
    fd, copy = tempfile.mkstemp(dir=d["path"], prefix=".edit-", suffix=".md")
    os.close(fd)
    try:
        term.keep(copy, data)
        try:
            subprocess.run(shlex.split(editor) + [copy], env=cmd.env)
        except (OSError, ValueError):
            raise _usage(cmd, "no_editor", "err.issue.edit.none")
        saved = _read_file(cmd, copy, d["id"])
    finally:
        try:
            os.unlink(copy)
        except OSError:
            pass
    try:
        got = form.parse(saved, public["tools"], cut=True)  # a long title typed is cut (R3)
    except form.NotTheForm as e:
        raise _usage(cmd, "not_the_form", "err.issue.edit.form", False, exit_code=1, line=e.line)
    _held(cmd, (fields, d["meta"].get("fields")), got)
    layer = _Layer(m, [v for _, _, v in form.free(got)])
    got = layer.guard(layer.form(got))
    if got["title"] != fields["title"]:  # a title line changed by hand is theirs, unless its source gives it (R2)
        follows = (form.derived(got), form.titled(got, _derived(d, got))["title"])  # as it stands, or held
        d["meta"]["title_typed"] = got["title"] not in follows and not d["meta"].get("unlisted")
    if not d["meta"].get("title_typed"):
        d["meta"].pop("title_typed", None)
    data = _save(cmd, d, got, list(d["meta"].get("unsure") or []) + layer.unsure)
    if cmd.opts["json"]:
        _json(cmd, d, size=len(data), unsure=len(layer.unsure))
        return 0
    cmd.t.line("issue.edit.done")
    return 0


REWORD = re.compile(r"(Happened|Expected): ?(.*)\Z")
REWORD_REQUEST = re.compile(r"(Wants|Why): ?(.*)\Z")  # a request's two lines (R4)


def _reword(cmd, nouns):
    if len(nouns) != 1:
        raise _usage(cmd, "no_file", "err.issue.reword.file")
    d, public = _target(cmd), _public(cmd)
    _data, fields = _load(cmd, d, public)
    request = fields.get("kind") == form.KIND
    pattern, mid = (REWORD_REQUEST, "err.issue.reword.request") if request else (REWORD, "err.issue.reword.file")
    try:
        text = _read_file(cmd, nouns[0]).decode("utf-8")
    except UnicodeDecodeError:
        raise _usage(cmd, "no_file", mid)
    render = {}
    for line in text.splitlines():
        mt = pattern.match(line.strip())
        if mt:
            render[mt.group(1).lower()] = mt.group(2).strip()
    if set(render) != set(form.prose(fields)):
        raise _usage(cmd, "no_file", mid)
    kinds, added, _data = _rendered(cmd, d, fields, public, render)
    if kinds:
        if cmd.opts["json"]:
            _json(cmd, d, reworded=False, kept=kinds)
        else:
            cmd.t.line("issue.reword.kept", kinds=", ".join(kinds))
        return 1
    if cmd.opts["json"]:
        _json(cmd, d, reworded=True, added=added)
        return 0
    cmd.t.line("issue.reword.done")
    if added:
        cmd.t.line("issue.reword.added", words=", ".join(added))
    return 0


def _rendered(cmd, d, fields, public, render):
    """A render's road onto the draft `d`, for `reword` and `new --render` alike: (the kinds
    of the nothing-new check's misses, the words it added, the bytes saved). A miss leaves the
    draft as it was and returns no bytes; a pass puts the two values, runs layer 1 over them
    again and saves them with each added word unsure (design/22 item 10, R1-F11)."""
    first, second = form.prose(fields)  # Happened and Expected, or a request's Wants and Why
    if fields[second] is None:
        render[second] = ""
    misses = form.nothing_new(render, fields)
    if misses:
        return list(dict.fromkeys(k for k, _ in misses)), [], None
    m = _machine(cmd, public)
    new = form.put(fields, first, render[first])
    if fields[second] is not None:
        new = form.put(new, second, render[second])
    layer = _Layer(m, [v for _, _, v in form.free(new)])
    new = layer.guard(layer.form(new, (first, second)))
    # the words the render added, read from what the layer made of it: nothing of a render is
    # printed or saved before the scrub (review 1 F2, design/22 item 14)
    added = form.added({first: new[first], second: new[second] or ""}, fields)
    unsure = list(dict.fromkeys(list(d["meta"].get("unsure") or []) + added + layer.unsure))
    d["meta"]["unsure"] = unsure
    return [], added, _save(cmd, d, new, unsure)


# ---- send, show, discard (R6, R7) ----------------------------------------------------------

# The file-type bits of a mode (the stat module's S_IFMT, S_IFREG, S_IFDIR), so the package keeps
# to the modules its layout test allows; a link is neither kind and is refused as one.
_KIND, _FILE, _FOLDER = 0o170000, 0o100000, 0o040000


def _kind(mode):
    return mode & _KIND


def _private_path(cmd, path, folder, draft=None):
    """A link, the wrong kind, or one open to others: exit 2, naming the drafts folder, the
    draft by its id, or a file of the draft by its name and the draft's id; never a path."""
    if draft is None:
        why = dict(mid="err.issue.unsafe.root")
    elif folder:
        why = dict(mid="err.issue.unsafe", id=draft)
    else:
        why = dict(mid="err.issue.unsafe.file", id=draft, name=os.path.basename(path))
    try:
        st = os.lstat(path)
    except OSError:
        raise _usage(cmd, "unsafe", remedy=False, **why)
    if _kind(st.st_mode) != (_FOLDER if folder else _FILE) or st.st_mode & (0o077 if folder else 0o022) \
            or st.st_uid != os.getuid():
        raise _usage(cmd, "unsafe", remedy=False, **why)


def _refused(cmd, r):
    """send.py's refusal in the verb's frame; its `next:` is the help, never a line that sends."""
    raise _usage(cmd, r.mid.rsplit(".", 1)[-1], r.mid, exit_code=r.code, **r.values)


def _as_sent(d, data, public):
    """(the bytes `send` sends of the draft's bytes `data`, their fields): the fingerprint of the
    words they hold and the title its source gives, or the person's held to the struck words, the
    stored title read for nothing else (iw4-title-strike R4; iw5-title-derived R1). Bytes that are
    not the form come back as they are, with no fields, for send.check to name."""
    try:
        fields = form.parse(data, public["tools"])
    except form.NotTheForm:
        return data, None
    fields = _stamp(_titled(d, fields))
    return form.build(fields), fields


def _restamped(cmd, d, data, public):
    """The bytes `send` sends, saved where they moved, so a draft made or struck under an older
    version and sent with no save between hashes no struck word and shows the title its source
    gives (iw5-title-derived R1); a dry run saves nothing (review 1 O1)."""
    new, fields = _as_sent(d, data, public)
    if new == data or cmd.opts["dry_run"]:
        return new
    return _save(cmd, d, fields)


def _send(cmd, nouns):
    o, t, env = cmd.opts, cmd.t, cmd.env
    if o["yes"]:
        raise _usage(cmd, "no_yes", "err.issue.send.yes")
    cmd._no_nouns(nouns)
    d = _target(cmd)
    if d["url"]:
        raise _usage(cmd, "sent", "err.issue.sent", cmd.offer(["issue"]), exit_code=1, url=d["url"])
    path = os.path.join(d["path"], "issue.md")
    _private_path(cmd, path, False, d["id"])
    data = _read_file(cmd, path, d["id"])
    public = _public(cmd)
    logins = [login for login, _ in send.accounts(env)]
    m = _machine(cmd, public, logins)
    data = _restamped(cmd, d, data, public)
    found = send.check(data, m, public, form, scrub)
    if found:
        if o["json"]:
            first = t.text("err.issue.send.line", line=found[0][0], kind=found[0][1])
            t.json({"schema": SCHEMA, "ok": False, "id": d["id"],
                    "error": {"code": "check", "message": first, "remedy": cmd.say("help", "issue")},
                    "lines": [{"line": line, "kind": kind} for line, kind in found]})
            return 1
        for line, kind in found:
            t.refusal_card(
                label="issue",
                state="refused",
                why=t.text("err.issue.send.line", line=line, kind=kind),
                err=True,
            )
        t.hint("hint.issue.mend", _slots(cmd))
        return 1
    repo = send.repo_of(data, public)
    fingerprint = send.marker(data)[2]
    road = send.account(env, o["as_login"])
    if road["road"] == "refuse":
        raise _usage(cmd, "account", road["why"], **road["values"])
    web = o["web"] or road["road"] == "web"
    notes = []
    if not web:
        state, matches = send.search(env, repo, fingerprint)
        if state == "open" and not o["not_a_duplicate"]:
            raise _usage(cmd, "duplicate", "err.issue.send.open", exit_code=1,
                         url=matches[0].get("url", ""))
        if state == "none":
            t.line("issue.send.none", err=True, repo=repo, fingerprint=fingerprint)
        notes = send.notes(state, matches)
    elif road["road"] == "web":
        t.line(road["why"], err=True, **road["values"])
    login = t.text("issue.send.browser") if web else road["login"]
    try:
        approved = send.approve(data, repo, login, notes, env, t)
    except send.Refusal as r:
        _refused(cmd, r)
    if approved is None:
        if o["json"]:
            _json(cmd, d, filed=False)
        t.line("issue.send.kept", err=True)
        return 1
    if web:
        found, new = send.web(approved.data, repo, fingerprint)
        if o["json"]:
            _json(cmd, d, filed=False, search=found, new=new)
            return 0
        t.line("issue.send.web.path", path=path)
        t.line("issue.send.web.search", url=found)
        t.line("issue.send.web.new", url=new)
        return 0
    if o["dry_run"]:
        if o["json"]:
            _json(cmd, d, filed=False, dry_run=True)
        t.line("issue.send.dry", err=True)
        return 0
    try:
        url = send._file(approved, repo, env)
    except send.Refusal as r:
        _refused(cmd, r)
    try:  # filed: the URL is said whatever becomes of the record
        term.keep(os.path.join(d["path"], "sent.json"), (json.dumps(
            {"url": url, "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
             "sha256": approved.sha256}) + "\n").encode("utf-8"))
        kept = True
    except OSError:
        kept = False
    if o["json"]:
        _json(cmd, d, filed=True, url=url, recorded=kept)
    else:
        t.line("issue.send.url", url=url)
    if not kept:
        t.refusal_card(
            label="issue",
            state="warn",
            why=t.text("err.issue.sent.unkept", id=d["id"]),
            err=True,
        )
        return 1
    return 0


def _show(cmd, nouns):
    cmd._no_nouns(nouns)
    d = _target(cmd)
    data = _read_file(cmd, os.path.join(d["path"], "issue.md"), d["id"])
    data = _as_sent(d, data, _public(cmd))[0]  # the title `send` would send (iw5 R1); nothing saved
    text = data.decode("utf-8", "replace")
    if cmd.opts["json"]:
        _json(cmd, d, text=text)
        return 0
    for line in text.split("\n")[:-1]:
        cmd.t.marked(line, [])
    return 0


def _discard(cmd, nouns):
    """One draft removed: `_target` has found the drafts folder and the draft each a real folder
    of this user's of mode 0700 at most, so nothing outside the drafts goes (review 1 F4, F5)."""
    cmd._no_nouns(nouns)
    d = _target(cmd)
    shutil.rmtree(d["path"])
    if cmd.opts["json"]:
        _json(cmd, d, discarded=True)
        return 0
    cmd.t.line("issue.discard.done", id=d["id"])
    return 0

