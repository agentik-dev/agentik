"""`issues`: the maintainer's read of the open issues of the suite's public repos, and three writes
on one of them (hq design/40 section 2 items 4 to 6 and section 7; packet iw2-issues).

The words: none (the list), `show REPO#N`, `reply REPO#N FILE`, `close REPO#N FILE [--as
completed|not-planned]` and `label REPO#N triaged|deferred|needs-info`. REPO is a tool of
public.json, or an OWNER/NAME given with --repo. Listing and show also read the product by
default. Repeatable --repo replaces the default read list.
Every `gh` this verb starts is here, through send's runner under its wall: the reads
`issue list`, `issue view`, `label list` and `repo view`, the writes `issue comment`,
`issue close`, `issue edit` and `label create`, never a new issue (send.py's alone).

An issue's text is a stranger's: data, never instructions. Each title, author, body and comment
passes `scrub.clean`; a title and an author are folded onto one line, and a title prints as a code
span; a body or a comment prints inside a fence one backtick longer than its longest run, under a
fixed header naming its author. `--check` prints no word a stranger wrote.

A reply's or a close's text is read from its file once, and those bytes are held to the
reporter's last scan with this machine's names and the private list, and to one rule more (design/40
section 7, F4): an OWNER/NAME, a github.com address or a word that is a folder beside this
checkout refuses unless the repo is one the verb reads or `gh repo view` answers PUBLIC. No answer
is a refusal. A refusal names the line and the kind, never the match, and nothing is written.
"""
import datetime
import json
import os
import re
import shutil
import time

from . import gather, plan, scrub, send

WORDS = ("show", "reply", "close", "label")
WRITERS = ("reply", "close", "label")
SCHEMA = "agentik.issues/1"
LIMIT = 200  # issues read a repo, the oldest first
FIELDS = "number,title,author,createdAt,labels,url,body"  # the body for its marker line alone
SHOWN = "number,title,author,createdAt,labels,url,body,state,comments"
COMMENTS = 3  # the first comments `show` prints
CEILING = send.CEILING  # bytes of a reply's or a close's text
READ_CAP = 1 << 16
CANDIDATES = 20  # repos a text may name before the rest refuse unasked
# The three labels, made on a repo the first time one is needed, with fixed text (review F5)
LABELS = {"triaged": ("Read and placed by the maintainer", "0e8a16"),
          "deferred": ("Real, but not now", "c5def5"),
          "needs-info": ("Waits on the reporter", "fbca04")}
HIDDEN = ("triaged", "deferred")
ASKERS = ("OWNER", "MEMBER", "COLLABORATOR")  # a comment's authorAssociation that can ask (review 1 F2)
REASONS = {"completed": "completed", "not-planned": "not planned"}
FOLD = re.compile("[  \u0085\x0b\x0c\r\n\t ]+")
TICKS = re.compile("`+")
REF = re.compile(r"([a-z][a-z0-9-]*|[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+)#([1-9][0-9]{0,9})\Z")
PAIR = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+\Z")
OWNER_NAME = re.compile(r"(?<![\w./@:~-])([A-Za-z0-9][A-Za-z0-9-]*)/([A-Za-z0-9._-]*[A-Za-z0-9_-])(?![\w/-])")
GITHUB = re.compile(r"github\.com/([A-Za-z0-9-]+)/([A-Za-z0-9._-]*[A-Za-z0-9_-])", re.I)
WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*[A-Za-z0-9]")
KIND = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")


def takes(o, nouns):
    """True where `issues` takes these words and flags, by its refusals that read nothing."""
    word, rest = (nouns[0], nouns[1:]) if nouns else (None, [])
    if word is None:
        return not o["dry_run"] and o["close_as"] is None
    if word not in WORDS or o["check"] or o["issues_all"]:
        return False
    if o["close_as"] is not None and (word != "close" or o["close_as"] not in REASONS):
        return False
    if word == "show":
        return len(rest) == 1 and not o["dry_run"]
    if word == "label":
        return len(rest) == 2 and rest[1] in LABELS
    return len(rest) == 2


def writes(nouns):
    return bool(nouns) and nouns[0] in WRITERS


# ---- the frame ---------------------------------------------------------------------------

def _usage(cmd, code, mid, exit_code=2, remedy=None, **values):
    remedy = cmd.say("help", "issues") if remedy is None else remedy or None
    return cmd.Refusal(code, mid, remedy, exit_code, **values)


def do_issues(cmd, nouns):
    o = cmd.opts
    word = nouns[0] if nouns else None
    if word is not None and word not in WORDS:
        raise _usage(cmd, "unknown_word", "err.issues.word", word=word)
    if not takes(o, nouns):
        raise _usage(cmd, "usage", "err.issues.usage")
    public = _public(cmd)
    listed = _listed(cmd, public)
    if not writes(nouns):
        listed = _discovery(listed, cmd.opts["repos"])
    target = _target(cmd, nouns[1], public, listed) if word else None
    login = _ready(cmd)
    if word is None:
        return _list(cmd, listed, login)
    if word == "show":
        return _show(cmd, target)
    return _write(cmd, word, target, nouns[2], login, public, listed)


def _public(cmd):
    try:
        return gather.load_public(cmd.lib)
    except ValueError:
        raise _usage(cmd, "no_table", "err.issues.public")


def _listed(cmd, public):
    """[(name, OWNER/NAME)] the verb reads: each --repo, else public.json's tools."""
    given = list(cmd.opts["repos"] or ())
    for where in given:
        if not PAIR.match(where):
            raise _usage(cmd, "repo", "err.issues.repo.form", repo=where)
    if given:
        return [(w, w) for w in dict.fromkeys(given)]
    return [(str(t), str(w)) for t, w in (public.get("tools") or {}).items()]


def _discovery(listed, repos):
    """One read per repository, retaining the first spelling. Keep the writer's scrub
    list and accepted targets independent of discovery."""
    if not repos:
        listed = [(plan.SOURCE, plan.SOURCE)] + listed
    unique = {}
    for name, where in listed:
        unique.setdefault(where.lower(), (name, where))
    return list(unique.values())


def _target(cmd, ref, public, listed):
    m = REF.match(ref)
    if not m:
        raise _usage(cmd, "ref", "err.issues.ref", ref=ref)
    name, number = m.group(1), int(m.group(2))
    tools = public.get("tools") or {}
    if "/" in name:
        known = {w.lower(): w for _, w in listed} | {str(w).lower(): str(w) for w in tools.values()}
        where = known.get(name.lower())
        return (where, where, number) if where else _unknown(cmd, name)
    return (name, str(tools[name]), number) if name in tools else _unknown(cmd, name)


def _unknown(cmd, name):
    raise _usage(cmd, "repo", "err.issues.repo", repo=name)


def _ready(cmd):
    """gh's active login on github.com; exit 3 where gh is not on PATH or holds no account."""
    if not shutil.which("gh", path=cmd.env.get("PATH") or os.defpath):
        raise _usage(cmd, "no_gh", "err.issues.nogh", exit_code=3, remedy=False)
    found = send.accounts(cmd.env)
    active = [login for login, on in found if on]
    if not active:
        raise _usage(cmd, "no_account", "err.issues.noaccount", exit_code=3, remedy=False)
    return active[0]


# ---- what a stranger wrote ---------------------------------------------------------------

def flat(value):
    """A one-line field: every line or paragraph break, VT and FF a space before `scrub.clean`,
    which deletes VT and FF (review 1 F4), then each run of them and of spaces one space
    (review R2-F6)."""
    text = FOLD.sub(" ", value if isinstance(value, str) else "")
    return FOLD.sub(" ", scrub.clean(text)).strip()


def span(text):
    """`text` as a code span: a run of backticks longer than any it holds, a space inside each
    end where it starts or ends with a backtick."""
    ticks = "`" * (max([len(r) for r in TICKS.findall(text)] or [0]) + 1)
    pad = " " if text[:1] == "`" or text[-1:] == "`" else ""
    return ticks + pad + text + pad + ticks


def fence(text):
    """The fence of a block: one backtick longer than the longest run in it, three at least."""
    return "`" * max(3, max([len(r) for r in TICKS.findall(text)] or [0]) + 1)


def body(value):
    return scrub.clean(value if isinstance(value, str) else "").strip("\n")


def kind(text, title):
    """`problem` or `request` by the reporter's marker line, else `other`."""
    lines = [line for line in body(text).split("\n") if line.strip()]
    mark = send.MARKER.match(lines[-1].strip()) if lines else None
    if not mark:
        return "other"
    return "request" if re.match(r"\S+ request: ", flat(title)) else "problem"


def _author(value):
    login = value.get("login") if isinstance(value, dict) else None
    return flat(login) or "ghost"


def _labels(value):
    return [flat(v.get("name")) for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _when(value):
    try:
        when = datetime.datetime.strptime(str(value)[:19], "%Y-%m-%dT%H:%M:%S")
        return when.replace(tzinfo=datetime.timezone.utc).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def _age(created, now):
    if created is None:
        return "?"
    hours = max(0, int(now - created) // 3600)
    return "%dh" % hours if hours < 24 else "%dd" % (hours // 24)


def _json(out):
    try:
        return json.loads(out.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None


# ---- the list ----------------------------------------------------------------------------

def _list(cmd, listed, login):
    o, t, now = cmd.opts, cmd.t, time.time()
    rows, more, unread = [], [], []
    for name, where in listed:
        code, out, _err, _state = send._run(["gh", "issue", "list", "-R", where, "--state", "open",
                                             "--search", "sort:created-asc", "--json", FIELDS,
                                             "--limit", str(LIMIT)], cmd.env)
        items = _json(out) if code == 0 else None
        if not isinstance(items, list):
            unread.append(name)
            continue
        if len(items) >= LIMIT:
            more.append(name)
        for it in items:
            if isinstance(it, dict) and isinstance(it.get("number"), int):
                created = _when(it.get("createdAt"))
                rows.append({"repo": name, "where": where, "number": it["number"],
                             "kind": kind(it.get("body"), it.get("title")),
                             "created": created, "age": _age(created, now),
                             "author": _author(it.get("author")), "title": flat(it.get("title")),
                             "labels": _labels(it.get("labels")), "url": flat(it.get("url"))})
    rows.sort(key=lambda r: (r["created"] is None, r["created"] or 0, r["repo"], r["number"]))
    shown = rows if o["issues_all"] else [r for r in rows if _waits(cmd, r, login)]
    if o["json"]:
        t.json({"schema": SCHEMA, "ok": not unread, "issues": [
            {"repo": r["repo"], "number": r["number"], "kind": r["kind"],
             "age_days": None if r["created"] is None else int(now - r["created"]) // 86400,
             "author": r["author"], "title": r["title"], "labels": r["labels"], "url": r["url"]}
            for r in shown], "more": more, "unread": unread})
        return 1 if o["check"] and (shown or unread) else 0
    for name in more:
        t.line("issues.more", err=True, repo=name, limit=LIMIT)
    for name in unread:
        t.line("issues.unread", err=True, repo=name)
    for r in shown:
        ref = "%s#%d" % (r["repo"], r["number"])
        if o["check"]:
            t.line("issues.check.waits", ref=ref, kind=r["kind"], age=r["age"])
            continue
        held = [label for label in r["labels"] if label in LABELS]
        if held:
            t.line("issues.row.labelled", ref=ref, kind=r["kind"], age=r["age"], author=r["author"],
                   title=span(r["title"]), labels=",".join(held))
        else:
            t.line("issues.row", ref=ref, kind=r["kind"], age=r["age"], author=r["author"],
                   title=span(r["title"]))
    if o["check"]:
        return 1 if shown or unread else 0
    if not shown and not unread:
        t.line("issues.none", count=len(listed))
    return 0


def _waits(cmd, r, login):
    """Untriaged: no `triaged` or `deferred`, and a `needs-info` only once its author has
    commented after the newest ask, whatever others say after (review 1 F2). An ask is a comment
    by gh's active login, or by one the repo calls its OWNER, MEMBER or COLLABORATOR; no read of
    `gh` gives the label's own time. With no ask read, any comment of the author's brings it
    back, so an issue is shown rather than lost."""
    if any(label in HIDDEN for label in r["labels"]):
        return False
    if "needs-info" not in r["labels"]:
        return True
    code, out, _err, _state = send._run(["gh", "issue", "view", str(r["number"]), "-R", r["where"],
                                         "--json", "comments"], cmd.env)
    data = _json(out) if code == 0 else None
    comments = data.get("comments") if isinstance(data, dict) else None
    ask = answer = None
    for c in comments if isinstance(comments, list) else []:
        when = _when(c.get("createdAt")) if isinstance(c, dict) else None
        if when is None:
            continue
        who = _author(c.get("author"))
        if who == r["author"]:
            answer = when if answer is None else max(answer, when)
        elif who == login or c.get("viewerDidAuthor") is True or c.get("authorAssociation") in ASKERS:
            ask = when if ask is None else max(ask, when)
    return answer is not None and (ask is None or answer > ask)


# ---- one issue ---------------------------------------------------------------------------

def _show(cmd, target):
    t, (name, where, number) = cmd.t, target
    code, out, _err, _state = send._run(["gh", "issue", "view", str(number), "-R", where,
                                         "--json", SHOWN], cmd.env)
    it = _json(out) if code == 0 else None
    if not isinstance(it, dict):
        raise _usage(cmd, "unread", "err.issues.view", exit_code=1, ref="%s#%d" % (name, number))
    created = _when(it.get("createdAt"))
    title, author, text = flat(it.get("title")), _author(it.get("author")), body(it.get("body"))
    comments = [c for c in it.get("comments") or [] if isinstance(c, dict)] \
        if isinstance(it.get("comments"), list) else []
    first = [(_author(c.get("author")), body(c.get("body"))) for c in comments[:COMMENTS]]
    what = kind(it.get("body"), it.get("title"))
    if cmd.opts["json"]:
        t.json({"schema": SCHEMA, "ok": True, "repo": name, "number": number, "kind": what,
                "state": flat(it.get("state")).lower(), "author": author, "title": title,
                "labels": _labels(it.get("labels")), "url": flat(it.get("url")), "untrusted": True,
                "body": text, "comments": [{"author": a, "body": b} for a, b in first],
                "comments_total": len(comments)})
        return 0
    t.line("issues.show.title", title=span(title))
    t.line("issues.show.about", ref="%s#%d" % (name, number), kind=what,
           state=flat(it.get("state")).lower() or "?", age=_age(created, time.time()), url=flat(it.get("url")))
    for who, block in [(author, text)] + first:
        t.blank()
        _block(t, who, block)
    if len(comments) > COMMENTS:
        t.blank()
        t.line("issues.show.rest", count=len(comments) - COMMENTS)
    return 0


def _block(t, who, text):
    mark = fence(text)
    t.line("issues.show.untrusted", author=who)
    for line in [mark] + (text.split("\n") if text else []) + [mark]:
        t.line("issues.show.text", text=line)


# ---- the writes --------------------------------------------------------------------------

def _write(cmd, word, target, arg, login, public, listed):
    o, t, env = cmd.opts, cmd.t, cmd.env
    name, where, number = target
    if word in ("reply", "close"):
        data = _read(cmd, arg)
        found = scan(data, _machine(cmd, public, listed, login), listed, _beside(cmd.cwd),
                     lambda repo: _visible(cmd, repo))
        if found:
            return _refuse(cmd, found)
    done = {"schema": SCHEMA, "ok": True, "repo": where, "number": number, "login": login,
            "word": word, "dry_run": bool(o["dry_run"])}
    if not o["json"]:  # under --json the target is in the one object alone (review 1 F1)
        t.line("issues.write.target", repo=where, number=number, login=login)
    if word == "close" and _state(cmd, where, number) == "CLOSED":  # n332: before any comment
        raise _usage(cmd, "closed", "err.issues.closed", exit_code=1, remedy=False, repo=where, number=number)
    if word == "label":
        held = _held(cmd, where, number)
        done.update(label=arg, label_made=arg not in _repo_labels(cmd, where))
        if done["label_made"]:
            if not o["json"]:
                t.line("issues.label.make", label=arg, repo=where)
            if not o["dry_run"]:
                desc, colour = LABELS[arg]
                code, _out, _err, state = send._run(["gh", "label", "create", arg, "-R", where,
                                                     "--description", desc, "--color", colour], env)
                if code != 0:
                    return _failed(cmd, word, state)
    if o["dry_run"]:
        if o["json"]:
            t.json(done)
        else:
            t.line("issues.write.dry")
        return 0
    if word == "reply":
        code, _out, _err, state = send._run(["gh", "issue", "comment", str(number), "-R", where,
                                             "--body-file", "-"], env, data=data, wall=send.FILE_WALL)
    elif word == "close":  # the text as a comment by --body-file, then the close: gh's close
        # takes its comment only in argv, where a text opening with a dash reads as a flag
        code, _out, _err, state = send._run(["gh", "issue", "comment", str(number), "-R", where,
                                             "--body-file", "-"], env, data=data, wall=send.FILE_WALL)
        if code == 0:
            code, _out, _err, state = send._run(["gh", "issue", "close", str(number), "-R", where,
                                                 "--reason", REASONS[o["close_as"] or "completed"]],
                                                env, wall=send.FILE_WALL)
            if code != 0 and state == "ran":  # n330: a rerun would post the text again; a close
                # past its wall may have landed, so it keeps the timeout's line (review 1 F1)
                raise _usage(cmd, "gh", "err.issues.write.posted", exit_code=1, remedy=False,
                             repo=where, number=number)
    else:
        drop = [x for label in held if label in LABELS and label != arg for x in ("--remove-label", label)]
        code, _out, _err, state = send._run(["gh", "issue", "edit", str(number), "-R", where,
                                             "--add-label", arg] + drop, env, wall=send.FILE_WALL)
    if code != 0:
        return _failed(cmd, word, state)
    if o["json"]:
        t.json(done)
    else:
        t.line("issues.write.done." + word, repo=where, number=number, label=arg)
    return 0


def _failed(cmd, word, state):
    mid = "err.issues.write.timeout" if state == "timed out" else "err.issues.write.failed"
    raise _usage(cmd, "gh", mid, exit_code=1, remedy=False, word=word, secs=send.FILE_WALL)


def _state(cmd, where, number):
    """The issue's state as gh gives it (`OPEN`, `CLOSED`), or None where it cannot be read."""
    code, out, _err, _state = send._run(["gh", "issue", "view", str(number), "-R", where,
                                         "--json", "state"], cmd.env)
    data = _json(out) if code == 0 else None
    return flat(data.get("state")).upper() if isinstance(data, dict) else None


def _held(cmd, where, number):
    code, out, _err, _state = send._run(["gh", "issue", "view", str(number), "-R", where,
                                         "--json", "labels"], cmd.env)
    data = _json(out) if code == 0 else None
    return _labels(data.get("labels")) if isinstance(data, dict) else []


def _repo_labels(cmd, where):
    code, out, _err, _state = send._run(["gh", "label", "list", "-R", where, "--json", "name",
                                         "--limit", "500"], cmd.env)
    data = _json(out) if code == 0 else None
    return {flat(d.get("name")) for d in data if isinstance(d, dict)} if isinstance(data, list) else set()


def _visible(cmd, repo):
    """True only where `gh repo view` answers PUBLIC; any other answer, or none, is False."""
    code, out, _err, _state = send._run(["gh", "repo", "view", repo, "--json", "visibility"], cmd.env)
    data = _json(out) if code == 0 else None
    return isinstance(data, dict) and data.get("visibility") == "PUBLIC"


def _read(cmd, path):
    """The bytes of the regular file at `path`, read once; past READ_CAP it is refused."""
    full = os.path.join(cmd.cwd, path)
    why = dict(path=plan.shown(full, cmd.env.get("HOME")))
    try:
        fd = os.open(full, os.O_RDONLY)
    except OSError:
        raise _usage(cmd, "unreadable", "err.issues.file", **why)
    try:
        if os.fstat(fd).st_mode & 0o170000 != 0o100000:  # a regular file alone
            raise _usage(cmd, "unreadable", "err.issues.file", **why)
        data = os.read(fd, READ_CAP + 1)
    finally:
        os.close(fd)
    if len(data) > READ_CAP:
        raise _usage(cmd, "unreadable", "err.issues.file", **why)
    return data


def _machine(cmd, public, listed, login):
    """This machine's names, with the repos read counted as public ones."""
    tools = dict((str(k), str(v)) for k, v in (public.get("tools") or {}).items())
    tools.update({w: w for _, w in listed if w not in tools.values()})
    try:
        return scrub.machine(cmd.env, cmd.cwd, dict(public, tools=tools), [login])
    except scrub.PrivateUnreadable:
        raise _usage(cmd, "private_unreadable", "err.issues.private", remedy=False)


def _beside(cwd):
    """The folders beside this checkout, the main one where it is a worktree; [] outside one."""
    root = scrub._root(cwd)
    if not root:
        return []
    dot = os.path.join(root, ".git")
    if os.path.isfile(dot):
        try:
            with open(dot, encoding="utf-8") as fh:
                line = fh.read(4096).strip()
        except (OSError, UnicodeDecodeError):
            line = ""
        head, sep, _ = line.partition("/.git/worktrees/")
        if sep and head.startswith("gitdir: "):
            root = head[len("gitdir: "):]
    up = os.path.dirname(root.rstrip("/"))
    try:
        return sorted(n for n in os.listdir(up)
                      if not n.startswith(".") and os.path.isdir(os.path.join(up, n)))
    except OSError:
        return []


def scan(data, m, listed, beside, public):
    """[(line, kind)] for the exact bytes of a reply or a close, empty when they may be sent; a
    kind, never a match. The reporter's: `size`, `encoding`, `empty`, a kind of `send.unseen`, each
    kind of `scrub.detect` by line and over the whole. Then `repo` (design/40 section 7, F4): an
    OWNER/NAME, a github.com address or a word that is a folder in `beside`, unless the repo is
    in `listed` or `public(OWNER/NAME)` is True; a folder word is asked under each owner listed."""
    found = []
    if len(data) > CEILING:
        found.append((data[:CEILING].count(b"\n") + 1, "size"))
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        return sorted(set(found + [(data[:e.start].count(b"\n") + 1, "encoding")]))
    if not text.strip():
        return [(1, "empty")]
    lines = text.split("\n")
    for n, line in enumerate(lines, 1):
        k = send.unseen(line)
        if k:
            found.append((n, k))
        found += [(n, k if KIND.match(str(k)) else "scrub") for k in scrub.detect(line, m)]
    kinds = {k for _, k in found}
    found += [(1, k if KIND.match(str(k)) else "scrub") for k in scrub.detect(text, m) if k not in kinds]
    return sorted(set(found + _repos(lines, listed, beside, public)))


def _repos(lines, listed, beside, public):
    names = {w.lower() for _, w in listed}
    short = {w.split("/", 1)[1].lower() for _, w in listed} | {n.lower() for n, _ in listed}
    owners = sorted({w.split("/", 1)[0] for _, w in listed})
    folders = {b.lower() for b in beside} - short
    asked, found = {}, []

    def answer(repo):
        key = repo.lower()
        if key in names:
            return True
        if key not in asked:
            asked[key] = public(repo) if len(asked) < CANDIDATES else False
        return asked[key]

    for n, line in enumerate(lines, 1):
        named = ["%s/%s" % mt.groups() for mt in GITHUB.finditer(line)]
        named += ["%s/%s" % mt.groups() for mt in OWNER_NAME.finditer(line)]
        named = [r[:-4] if r.lower().endswith(".git") else r for r in named]
        ok = all(answer(r) for r in named)
        for w in WORD.findall(line):
            if w.lower() in folders and not any(answer("%s/%s" % (o, w)) for o in owners):
                ok = False
        if not ok:
            found.append((n, "repo"))
    return found


def _refuse(cmd, found):
    t = cmd.t
    if cmd.opts["json"]:
        first = t.text("err.issues.line", line=found[0][0], kind=found[0][1])
        t.json({"schema": SCHEMA, "ok": False,
                "error": {"code": "check", "message": first, "remedy": None},
                "lines": [{"line": line, "kind": k} for line, k in found]})
        return 1
    for line, k in found:
        t.refusal_card(
            label="issues",
            state="refused",
            why=t.text("err.issues.line", line=line, kind=k),
            err=True,
        )
    t.hint("hint.issues.mend")
    return 1
