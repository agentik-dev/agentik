"""The report and the status table (observer-r1 sections 3.1 and 3.5).

`lines` gives the hand-run shape, at most twelve lines: the headline, the
owner's moves (the You lines), one line per session, and the Tools line. One move
per You line, the most urgent first (stuck, limited, waiting on you, an open
question), at most four, or every move that is stuck, limited or waiting on you
when those are more, as many as the twelve lines leave room for (seven beside the
fold line when the sessions pass one line); the rest fold into one line, from the
bottom of the rank. Session lines fold from the least urgent: the busy ones into
one line, then the idle ones, then those waiting on a helper; a session that is
stuck, limited or waiting on you keeps its own line, and when those alone pass
the cap the block's last line is `+N more in status`, a line of its own. Under
each You line whose move has a paste, one more line holds it whole: two spaces
and the line to feed in; the cap counts the pair as one.

Every function here is pure: the sessions come from `sources.gather` with the
CLI's git reads attached (`commits`, `since`, `seen`), the verdicts from
`verdict.decide`.
"""
import os
import re
import time

from observer import sources, verdict as verdicts
from observer.agentik_term import term

CAP = 12
YOU_MAX = 4
YOU_CUT = 120  # the whole You line, `You: ` in it (slice 4 ruling 2h)
PASTE_INDENT = "  "
NOTHING_STUCK = "nothing stuck"
SUBJECT_CUT = 80
FOLD = ("busy", "idle", "waiting on a helper")
URGENCY = ("stuck", "limited", "waiting on you", "unknown", "waiting on a helper", "idle", "busy", "gone")
PHRASE = {"stuck": "%d stuck", "limited": "%d limited", "waiting on you": ("%d waits on you", "%d wait on you"),
          "unknown": "%d unknown", "waiting on a helper": ("%d waits on a helper", "%d wait on a helper"),
          "idle": "%d idle", "busy": "%d busy", "gone": "%d gone"}


RESET = term.RESET
HOST_STYLE = {
    "claude": ("\u273b", "*", term.ansi256_sgr(208)),
    "agy": ("\u2726", "+", term.ansi256_sgr(75)),
    "auggie": ("\u25b2", "^", term.ansi256_sgr(43)),
    "api": ("\u25c8", "$", term.ansi256_sgr(141)),
    "local": ("\u25c9", "o", term.ansi256_sgr(114)),
}
_HOST_TOKEN = {
    "claude": term.TokenWarn,
    "agy": term.TokenInfo,
    "auggie": term.TokenAccent,
    "api": term.TokenUnknown,
    "local": term.TokenOK,
}
FOLD_OPEN_UNICODE, FOLD_OPEN_ASCII = "\u25be", "v"
FOLD_CLOSED_UNICODE, FOLD_CLOSED_ASCII = "\u25b8", ">"
CURSOR_UNICODE, CURSOR_ASCII = term.GLYPHS_UTF8.cursor, term.GLYPHS_ASCII.cursor
TREE_BRANCH_ASCII, TREE_LAST_ASCII = term.GLYPHS_ASCII.tree_branch, term.GLYPHS_ASCII.tree_last


def unicode_ok(env=None, mode=None):
    """False when mode/TERM=dumb or LC_ALL/LC_CTYPE/LANG forces C/POSIX ASCII; else True."""
    if isinstance(mode, term.Mode):
        return not mode.ascii
    e = os.environ if env is None else env
    return not term.choose_mode(env=e).ascii


def host_badge(session, unicode_ok=True, mode=None):
    """Return `(glyph, short_tag)` identifying the session's vendor/harness host."""
    uok = (not mode.ascii) if isinstance(mode, term.Mode) else bool(unicode_ok)
    host = (session.get("host") or "claude").lower()
    is_exec = bool(session.get("is_script") or session.get("worker_role") == "script")
    style = HOST_STYLE.get(host)
    if style is not None:
        glyph = style[0] if uok else style[1]
        if host in ("claude", "agy", "auggie") and is_exec:
            return glyph, "exec"
        return glyph, host
    return ("\u25c7" if uok else "?", host)


def host_hue(session, mode=None):
    """ANSI SGR foreground sequence for a session's host badge, routed via mode tier."""
    host = (session.get("host") or "claude").lower()
    if isinstance(mode, term.Mode):
        tier = mode.effective_tier()
        if tier == term.ColorNone:
            return ""
        if tier == term.Color16:
            tok = _HOST_TOKEN.get(host)
            return term.palette_for(mode).get(tok, "") if tok else ""
        return HOST_STYLE.get(host, (None, None, ""))[2]
    return HOST_STYLE.get(host, (None, None, ""))[2]


def format_badge(session, unicode_ok=True, mode=None):
    """Plain `glyph short_tag` string for `session`."""
    glyph, tag = host_badge(session, unicode_ok=unicode_ok, mode=mode)
    return "%s %s" % (glyph, tag)


def paint_badge(session, unicode_ok=True, color=False, width=0, mode=None):
    """Render `format_badge` with optional ANSI color and plain-width right padding."""
    uok = (not mode.ascii) if isinstance(mode, term.Mode) else bool(unicode_ok)
    use_color = mode.color if isinstance(mode, term.Mode) else bool(color)
    plain = format_badge(session, unicode_ok=uok)
    hue = host_hue(session, mode=mode)
    painted = (hue + plain + RESET) if (use_color and hue) else plain
    pad = max(0, width - len(plain))
    return painted + (" " * pad)


def host_legend(unicode_ok=True, color=False, prefix="hosts: ", include_auggie=False, mode=None):
    """Compact 1-line host badge legend."""
    uok = (not mode.ascii) if isinstance(mode, term.Mode) else bool(unicode_ok)
    g = term.glyphs_for(not uok)
    sep = (" %s " % g.note) if uok else " | "
    hosts = ("claude", "agy", "auggie", "api", "local") if include_aug(include_auggie) else ("claude", "agy", "api", "local")
    items = [paint_badge({"host": h}, unicode_ok=uok, color=color, mode=mode) for h in hosts]
    return prefix + sep.join(items)


def include_aug(flag):
    return bool(flag)


def tree_conn(is_last, unicode_ok=True, mode=None):
    """Tree connector glyph (`├─` / `└─` or ASCII `|-` / `` `- ``)."""
    g = term.glyphs_for(mode if isinstance(mode, term.Mode) else (not unicode_ok))
    return g.tree_last if is_last else g.tree_branch


def names(sessions):
    """Each session's label: its repo's name, with `worker_name` or the sid's first 8 when the name repeats."""
    counts = {}
    bases = {}
    tags = {}
    for s in sessions:
        base = s.get("repo_name") or s.get("worker_name") or s["sid"][:8]
        bases[s["sid"]] = base
        counts[base] = counts.get(base, 0) + 1
        use_worker = bool(
            s.get("worker_name")
            and (s.get("is_script") or s.get("worker_role") == "script"
                 or (s.get("host") in ("api", "local") and s.get("parent_cid") is None))
        )
        tags[s["sid"]] = s["worker_name"] if use_worker else s["sid"][:8]
    pair_counts = {}
    for s in sessions:
        key = (bases[s["sid"]], tags[s["sid"]])
        pair_counts[key] = pair_counts.get(key, 0) + 1
    out = {}
    for s in sessions:
        sid = s["sid"]
        base = bases[sid]
        tag = tags[sid] if pair_counts[(base, tags[sid])] == 1 else sid[:8]
        out[sid] = base if counts[base] == 1 or base == tag else "%s/%s" % (base, tag)
    return out


def _phrase(name, n):
    form = PHRASE[name]
    if isinstance(form, tuple):
        form = form[0] if n == 1 else form[1]
    return form % n


def phrases(sessions, verdict_by_sid):
    """The headline's counts, the most urgent first (`4 stuck`, `2 wait on you`), and `nothing stuck` last
    when none is."""
    counts = {}
    for s in sessions:
        name = verdict_by_sid[s["sid"]].name
        counts[name] = counts.get(name, 0) + 1
    parts = [_phrase(n, counts[n]) for n in URGENCY if counts.get(n)]
    return parts + ([] if counts.get("stuck") else [NOTHING_STUCK])


def clock(now):
    """`HH:MM ZONE`, the local time of `now` with its zone's mark (`06:08 PDT`), the headline's one zoned time
    (slice 4 ruling 2a); the bare `HH:MM` when the zone has no name."""
    try:
        zone = time.strftime("%Z", time.localtime(now))
    except (ValueError, OverflowError, OSError):
        zone = ""
    return "%s %s" % (verdicts.hhmm(now), zone) if zone else verdicts.hhmm(now)


def headline(sessions, verdict_by_sid, now):
    parts = phrases(sessions, verdict_by_sid)
    counted = [p for p in parts if p != NOTHING_STUCK]
    text = "Observer %s: %d session%s" % (clock(now), len(sessions), "" if len(sessions) == 1 else "s")
    if counted:
        text += "; " + ", ".join(counted)
    if NOTHING_STUCK in parts:
        text += "; " + NOTHING_STUCK
    return text


def compact_glyph_summary(sessions, verdict_by_sid, moves=(), unicode_ok=True):
    """Compact glyph count summary: e.g. `◉12 ⏸8 ⧖1 ⚖2` (`✗N` shown only when stuck > 0)."""
    total = len(sessions)
    stuck = sum(1 for s in sessions if verdict_by_sid[s["sid"]].name == "stuck")
    wait_you = sum(1 for s in sessions if verdict_by_sid[s["sid"]].name == "waiting on you")
    wait_helper = sum(1 for s in sessions if verdict_by_sid[s["sid"]].name == "waiting on a helper")
    questions = open_questions(sessions) + spec_questions(moves)
    if questions == 0 and moves:
        questions = sum(1 for m in moves if m.get("rank") == verdicts.RANK["question"]
                        and not str(m.get("repo") or "").startswith("disk"))
    g_total = "\u25c9" if unicode_ok else "o"
    g_stuck = "\u2717" if unicode_ok else "x"
    g_you = "\u23f8" if unicode_ok else "||"
    g_helper = "\u29d6" if unicode_ok else "~"
    g_q = "\u2696" if unicode_ok else "?"
    parts = ["%s%d" % (g_total, total)]
    if stuck > 0:
        parts.append("%s%d" % (g_stuck, stuck))
    if wait_you > 0:
        parts.append("%s%d" % (g_you, wait_you))
    if wait_helper > 0:
        parts.append("%s%d" % (g_helper, wait_helper))
    if questions > 0:
        parts.append("%s%d" % (g_q, questions))
    return " ".join(parts)


BAND_RANKS = ("stuck", "limited", "waiting on you")
NOTHING_WAITS = "nothing waits on you"


def open_questions(sessions):
    """The open questions over the sessions' repos, each repo counted once (band-r1 §1; slice 5 ruling 1a, F4)."""
    seen, n = set(), 0
    for s in sessions:
        repo = s.get("repo")
        if not repo or repo in seen or not s.get("open_questions"):
            continue
        seen.add(repo)
        n += len(s["open_questions"])
    return n


def spec_questions(moves):
    """The spec tool's moves among the moves: each question-rank move with no sid that is no
    question move, counted as an open question is (packet ob8-spec-moves R5a)."""
    return sum(1 for m in moves or () if verdicts.is_spec_move(m)
               and m.get("rank") == verdicts.RANK["question"] and not m.get("sid"))


def band_line(sessions, verdict_by_sid, moves):
    """The band's text after `Observer: ` (band-r1 §1): the sessions, the owner's ranks (stuck, limited,
    waiting on you), the open questions with the spec tool's moves (R5a), and `first:` the session or
    repo of the first You line; `N sessions; nothing waits on you` when none of those holds. Pure."""
    text = "%d session%s" % (len(sessions), "" if len(sessions) == 1 else "s")
    counts = {}
    for s in sessions:
        name = verdict_by_sid[s["sid"]].name
        if name in BAND_RANKS:
            counts[name] = counts.get(name, 0) + 1
    parts = [_phrase(name, counts[name]) for name in BAND_RANKS if counts.get(name)]
    questions = open_questions(sessions) + spec_questions(moves)
    if questions:
        parts.append("%d open question%s" % (questions, "" if questions == 1 else "s"))
    if not parts:
        return text + "; " + NOTHING_WAITS
    text += "; " + ", ".join(parts)
    ordered = sorted(moves, key=lambda m: m["rank"])
    if ordered:
        first = ordered[0]
        label = names(sessions).get(first["sid"]) if first.get("sid") else first.get("repo")
        if label:
            text += "; first: " + label
    return text


def _shown(ordered, cap):
    """How many of the ranked moves keep their own You line: four, or every move that is stuck,
    limited or waiting on you when they are more, so none of those folds while a lower-ranked move
    can; at most `cap` lines with the fold line. The fold takes from the bottom of the rank
    (slice 4 ruling 2b)."""
    urgent = sum(1 for m in ordered if m["rank"] <= verdicts.RANK["waiting on you"])
    shown = max(YOU_MAX, urgent)
    if shown >= len(ordered) and len(ordered) <= cap:
        return len(ordered)
    return max(1, min(shown, cap - 1))


def you_lines(moves, paste=False, cap=CAP):
    """The You lines, the most urgent first; with `paste`, under each You line whose move has one,
    its paste line: two spaces and the line to feed in, whole, never cut (slice 3 ruling 2).

    `cap` is the most You lines, the fold line among them; a paste line is not counted.
    Each You line is cut at 120 characters with `…`; its paste line stays whole."""
    ordered = sorted(moves, key=lambda m: m["rank"])
    if not ordered:
        return ["You: nothing"]
    shown = _shown(ordered, cap)
    out = []
    for m in ordered[:shown]:
        out.append(verdicts.cut("You: %s" % m["text"], YOU_CUT))
        if paste and m.get("paste"):
            out.append(PASTE_INDENT + m["paste"])
    if len(ordered) > shown:
        out.append("You: and %d more; report --json has them" % (len(ordered) - shown))  # slice 4 ruling 2g
    return out


SAID = re.compile(r"chain \S+|RESPAWN")


def tool_text(what):
    """A sighting's what as TOOLS prints it: what its head (before the first `: `) says, `chain X` or
    `RESPAWN`, is not said again after it (slice 4 ruling 2d); the record keeps the what whole."""
    head, sep, tail = (what or "").partition(": ")
    if not sep:
        return what or ""
    for said in sorted(set(SAID.findall(head))):
        tail = re.sub(r"(?:\s+of)?\s*\b%s\b" % re.escape(said), "", tail)
    tail = re.sub(r"\s+,", ",", tail).strip(" ,;")
    return "%s: %s" % (head, tail) if tail else head


def tool_texts(tools):
    """One text per distinct tool and what, in the sightings' order."""
    out, seen = [], set()
    for t in tools or []:
        text = tool_text(t.get("what"))
        if (t.get("tool"), text) not in seen:
            seen.add((t.get("tool"), text))
            out.append(text)
    return out


def tools_line(tools):
    texts = tool_texts(tools)
    if not texts:
        return "Tools: none"
    more = "; findings has them" if len(texts) > 1 else ""
    return "Tools: %d sighting%s: %s%s" % (len(texts), "" if len(texts) == 1 else "s", texts[0], more)


def night_text(night):
    rows = []
    for row in night.get("rows") or []:
        state = row.get("state") or "?"
        if state == "running" and row.get("turns"):
            state = "running at turn %s" % row["turns"]
        rows.append("%s %s" % (row.get("id"), state))
    text = "night %s %s" % (night["night"], night["state"])
    return text + (" (%s)" % ", ".join(rows) if rows else "")


def gate_text(gate_jobs):
    """Compact passive gate status note (`gate: make check running`, `gate: 1 queued`)."""
    if not gate_jobs:
        return ""
    running = [g for g in gate_jobs if g.get("state") == "running"]
    queued = [g for g in gate_jobs if g.get("state") == "queued"]
    if running:
        kind = running[0].get("kind") or "job"
        text = "gate: %s running" % kind
        if len(running) > 1:
            text += " (+%d)" % (len(running) - 1)
        if queued:
            text += ", %d queued" % len(queued)
        return text
    if queued:
        return "gate: %d queued" % len(queued)
    return ""


def session_text(s, v, now, name):
    head = verdicts.label(v)
    if v.attributes:
        head += " (%s)" % ", ".join(v.attributes)
    parts = [head]
    if s.get("host") == "api" and s.get("cost_usd") is not None:
        parts.append("$%.2f" % s["cost_usd"])
    commits, since, seen = s.get("commits"), s.get("since"), s.get("seen")
    if commits is not None:
        if since is not None:
            if commits:
                parts.append("%d commit%s since %s (newest: %s)" % (
                    len(commits), "" if len(commits) == 1 else "s", verdicts.hhmm(since),
                    verdicts.cut(commits[0][1], SUBJECT_CUT)))
            else:
                parts.append("no commits since %s" % verdicts.hhmm(since))
        elif commits:
            parts.append("last commit: %s" % verdicts.cut(commits[0][1], SUBJECT_CUT))
    charter = s.get("charter")
    if charter:
        if seen is None:
            parts.append("%d done" % charter["done"])
        elif charter["done"] - (seen.get("done") or 0) > 0:
            parts.append("+%d done" % (charter["done"] - (seen.get("done") or 0)))
    if s.get("night"):
        parts.append(night_text(s["night"]))
    gtxt = gate_text(s.get("gate_jobs"))
    if gtxt:
        parts.append(gtxt)
    if charter and charter.get("next_act") and (seen is None or seen.get("next") != charter["next_act"]):
        parts.append("next: %s" % verdicts.cut(charter["next_act"], SUBJECT_CUT))
    return "%s: %s" % (name, "; ".join(parts))


def _urgency(v):
    return URGENCY.index(v.name) if v.name in URGENCY else len(URGENCY)


TREE_BRANCH = term.GLYPHS_UTF8.tree_branch
TREE_LAST = term.GLYPHS_UTF8.tree_last


def _top_ancestor(session, by_sid):
    """Nearest top-level ancestor sid in `by_sid` when `session` has `parent_cid`; None otherwise."""
    cur = session.get("parent_cid")
    seen = {session["sid"]}
    best = None
    while cur and cur not in seen and cur in by_sid:
        seen.add(cur)
        best = cur
        cur = by_sid[cur].get("parent_cid")
    return best


def child_counts(children, verdict_by_sid):
    """Aggregate `{working, waiting, attention, done}` counts over `children`."""
    counts = {"working": 0, "waiting": 0, "attention": 0, "done": 0}
    for c in children or ():
        v = verdict_by_sid.get(c["sid"])
        name = v.name if v else "unknown"
        if name == "gone":
            counts["done"] += 1
        elif name in ("busy", "waiting on a helper"):
            counts["working"] += 1
        elif name == "idle":
            counts["waiting"] += 1
        else:
            counts["attention"] += 1
    return counts


def child_summary_text(counts, include_done=False):
    """Compact summary string (`2 working, 1 waiting`, `3 completed`); empty when all zero."""
    if not counts:
        return ""
    parts = []
    if counts.get("attention"):
        parts.append("%d needing attention" % counts["attention"])
    if counts.get("working"):
        parts.append("%d working" % counts["working"])
    if counts.get("waiting"):
        parts.append("%d waiting" % counts["waiting"])
    if include_done and counts.get("done"):
        parts.append("%d completed" % counts["done"])
    return ", ".join(parts)


def hierarchy(sessions, verdict_by_sid, all_sessions=None, show_all=False):
    """Partition `sessions` into `(top_sessions, shown_children_by_sid, counts_by_sid)`.

    Workers and subagents with a live/present parent Coordinator nest under that Coordinator;
    killed/completed (`gone`) children are hidden unless `show_all` is True.
    """
    universe = all_sessions if all_sessions is not None else sessions
    by_sid_all = {s["sid"]: s for s in universe}
    by_sid_shown = {s["sid"]: s for s in sessions}

    top_sessions = []
    for s in sessions:
        anc = _top_ancestor(s, by_sid_shown)
        if anc is None:
            top_sessions.append(s)

    top_ids = {s["sid"] for s in top_sessions}
    all_kids = {sid: [] for sid in top_ids}
    for s in universe:
        anc = _top_ancestor(s, by_sid_all)
        if anc in top_ids:
            all_kids[anc].append(s)

    shown_kids = {}
    counts = {}
    for sid in top_ids:
        kids = sorted(all_kids[sid], key=lambda c: (
            _urgency(verdict_by_sid[c["sid"]]) if c["sid"] in verdict_by_sid else len(URGENCY),
            c.get("worker_name") or c["sid"],
        ))
        counts[sid] = child_counts(kids, verdict_by_sid)
        if show_all:
            shown_kids[sid] = kids
        else:
            shown_kids[sid] = [c for c in kids if c["sid"] in by_sid_shown
                               and verdict_by_sid[c["sid"]].name != "gone"]
    return top_sessions, shown_kids, counts


def is_designer_or_coordinator(session, children_map=None, counts_map=None):
    """True for a project Designer/Planner (`*-hq`) or a `/swarm` / subagent Coordinator."""
    sid = session["sid"]
    if (children_map or {}).get(sid):
        return True
    c = (counts_map or {}).get(sid) or {}
    if sum(c.values()) > 0:
        return True
    if session.get("is_swarm_coordinator"):
        return True
    repo_name = session.get("repo_name") or ""
    if repo_name.endswith("-hq"):
        return True
    chain = session.get("chain") or ""
    return chain.endswith("-orchestrator") or chain.endswith("-hq")


def has_project_groups(top_sessions):
    """True when at least one top-level session belongs to a multi-repo project tree."""
    return any(s.get("project_tree") for s in top_sessions)


def project_groups(top_sessions, verdict_by_sid, children_map=None, counts_map=None, by_urgency=False):
    """Group `top_sessions` into `[(project_name, ordered_members), ...]` with Coordinators first."""
    buckets = {}
    for s in top_sessions:
        proj = s.get("project") or s.get("repo_name") or "unassigned"
        buckets.setdefault(proj, []).append(s)

    label_map = names(top_sessions)
    out = []
    for proj, members in buckets.items():
        ordered = sorted(
            members,
            key=lambda s: (
                0 if is_designer_or_coordinator(s, children_map, counts_map) else 1,
                _urgency(verdict_by_sid[s["sid"]]),
                label_map.get(s["sid"], s["sid"]),
            ),
        )
        min_urg = min(_urgency(verdict_by_sid[s["sid"]]) for s in ordered) if ordered else len(URGENCY)
        out.append((min_urg, 1 if proj == "unassigned" else 0, proj, ordered))

    if by_urgency:
        out.sort(key=lambda item: (item[0], item[1], item[2]))
    else:
        out.sort(key=lambda item: (item[1], item[2]))
    return [(proj, ordered) for _u, _un, proj, ordered in out]


def fmt_quota_metrics(q):
    """Format quota metrics for subscription (`5h`/`7d`), `api-lane` (`usd`), or `local-lane` (`local`)."""
    kind = q.get("kind")
    if kind == "usd":
        day_usd = q.get("day_usd") or 0.0
        day_cap = q.get("day_cap_usd")
        if day_cap is not None and day_cap > 0:
            pct = q.get("day_pct") if q.get("day_pct") is not None else (day_usd / day_cap * 100.0)
            day_str = "$%.2f/$%.2f (%.0f%%)" % (day_usd, day_cap, pct)
        else:
            day_str = "$%.2f" % day_usd
        mo_usd = q.get("month_usd") or 0.0
        mo_cap = q.get("month_cap_usd")
        mo_str = ("$%.2f/$%.2f" % (mo_usd, mo_cap)) if (mo_cap is not None and mo_cap > 0) else ("$%.2f" % mo_usd)
        text = "day: %s  mo: %s  running: %d" % (day_str, mo_str, q.get("running") or 0)
        lr = q.get("last_refusal")
        if lr:
            reason = lr.get("reason") if isinstance(lr, dict) else str(lr)
            if reason:
                text += "  last refusal: %s" % reason
        return text
    if kind == "local":
        return "active: %d  30m: %d reqs" % (q.get("active") or 0, q.get("reqs_30m") or 0)
    if kind == "auggie":
        if not q.get("parsed") or q.get("used_ratio") is None:
            return "unparsed (run: agentik harness band --refresh --json)"
        pct = q.get("used_pct") if q.get("used_pct") is not None else (float(q["used_ratio"]) * 100.0)
        cu, cc = q.get("credits_used"), q.get("credits_ceiling")
        if cu is not None and cc is not None:
            cu_s = str(int(cu)) if float(cu).is_integer() else ("%g" % cu)
            cc_s = str(int(cc)) if float(cc).is_integer() else ("%g" % cc)
            text = "%s/%s credits (%.0f%%)" % (cu_s, cc_s, pct)
        elif q.get("credits_remaining") is not None:
            cr = q["credits_remaining"]
            cr_s = str(int(cr)) if float(cr).is_integer() else ("%g" % cr)
            text = "%.0f%% (%s left)" % (pct, cr_s)
        else:
            text = "%.0f%%" % pct
        if q.get("reset_in"):
            text += " (resets %s)" % q["reset_in"]
        return text
    parts = []
    if q.get("used_5h_pct") is None:
        parts.append("5h: n/a")
    else:
        r5 = " (resets %s)" % q["reset_5h_in"] if q.get("reset_5h_in") else ""
        parts.append("5h: %.0f%%%s" % (q["used_5h_pct"], r5))
    if q.get("used_7d_pct") is not None:
        if q.get("pace_delta_7d_pct") is not None:
            delta = q["pace_delta_7d_pct"]
            sign = "+" if delta >= 0 else ""
            tail = " (%s%.0f%% pace)" % (sign, delta)
        elif q.get("reset_7d_in"):
            tail = " (resets %s)" % q["reset_7d_in"]
        else:
            tail = ""
        parts.append("7d: %.0f%%%s" % (q["used_7d_pct"], tail))
    return " \u00b7 ".join(parts)


def quota_lines(quotas):
    """Compact `USAGE / QUOTA` block for `report`; empty list when `quotas` is empty."""
    if not quotas:
        return []
    out = ["USAGE / QUOTA"]
    for q in quotas:
        out.append("%s%s [%s] %s" % (PASTE_INDENT, q["label"], q["band"], fmt_quota_metrics(q)))
    return out


def session_lines(sessions, verdict_by_sid, now, budget):
    top_sessions, _kids, _counts = hierarchy(sessions, verdict_by_sid)
    label = names(top_sessions)
    ordered = sorted(top_sessions, key=lambda s: (_urgency(verdict_by_sid[s["sid"]]), label[s["sid"]]))
    own = list(ordered)
    folded = []
    for group in FOLD:
        if len(own) + len(folded) <= budget:
            break
        members = [s for s in own if verdict_by_sid[s["sid"]].name == group]
        if len(members) < 2:
            continue
        own = [s for s in own if verdict_by_sid[s["sid"]].name != group]
        folded.insert(0, ("%s: %s" % (group, ", ".join(label[s["sid"]] for s in members)), len(members)))
    out = [(session_text(s, verdict_by_sid[s["sid"]], now, label[s["sid"]]), 1) for s in own] + folded
    if len(out) > budget:
        # `+N more in status` takes the block's last line of its own (slice 4 ruling 2c)
        keep = max(budget - 1, 0)
        hidden = sum(n for _text, n in out[keep:])
        out = out[:keep] + [("+%d more in status" % hidden, hidden)]
    return [text for text, _n in out]


def lines(sessions, verdict_by_sid, moves, since, now, tools=(), quotas=()):
    """The report, at most twelve lines, a You line and its paste line counted as one.

    `sessions` are the live ones; `since` the look's start. When `quotas` is non-empty,
    a compact `USAGE / QUOTA` block appears directly under the headline.
    """
    top_sessions, _kids, _counts = hierarchy(sessions, verdict_by_sid)
    q_lines = quota_lines(quotas)
    q_top = 1 if q_lines else 0
    cap = max(1, CAP - 3 - q_top)  # the headline, one session line and the Tools line keep their place
    if len(session_lines(top_sessions, verdict_by_sid, now, 2)) > 1:
        cap = max(1, cap - 1)  # the sessions pass one line: `+N more in status` keeps its own under the first
    you = you_lines(moves, paste=True, cap=cap)
    budget = max(1, CAP - 2 - q_top - len(you_lines(moves, cap=cap)))
    return ([headline(top_sessions, verdict_by_sid, now)] + q_lines + you
            + session_lines(top_sessions, verdict_by_sid, now, budget) + [tools_line(tools)])


def session_json(s, v, now, children=None, verdict_by_sid=None, child_counts_val=None):
    charter = s.get("charter") or {}
    night = s.get("night")
    process = s.get("process") or {}
    meter = s.get("meter") or {}
    kid_objs = []
    if children and verdict_by_sid:
        kid_objs = [session_json(c, verdict_by_sid[c["sid"]], now) for c in children]
    out = {
        "sid": s["sid"], "host": s.get("host", "claude"),
        "project": s.get("project") or s.get("repo_name") or "unassigned",
        "repo": s.get("repo_name"), "repo_path": s.get("repo"), "cwd": s.get("cwd"),
        "chain": s.get("chain"), "model": s.get("model"), "zone": meter.get("zone"),
        "pct_context": meter.get("pct_context"), "pct_turns": meter.get("pct_turns"),
        "verdict": verdicts.label(v), "name": v.name, "why": v.why, "level": v.level,
        "evidence": v.evidence, "attributes": v.attributes,
        "pid": process.get("pid"), "tty": process.get("tty"), "loop": process.get("loop"),
        "started": sources.iso(s.get("started")),
        "parent_cid": s.get("parent_cid"),
        "predecessor_cid": s.get("predecessor_cid"),
        "lineage": s.get("lineage"),
        "worker_name": s.get("worker_name"),
        "children": kid_objs,
        "charter": {"path": charter.get("path"), "next_act": charter.get("next_act"),
                    "done": charter.get("done")} if charter else None,
        "night": {"night": night["night"], "state": night["state"], "reason": night["reason"],
                  "resume": night["resume"]} if night else None,
        "helpers": [{"id": h.get("id"), "state": h.get("state"), "what": h.get("what"), "turns": h.get("turns"),
                     "last_tool": h.get("last_tool"), "last_tool_at": h.get("last_tool_at")}
                    for h in s.get("helpers") or []],
        "gate_jobs": list(s.get("gate_jobs") or []),
        "open_calls": len(s.get("calls") or []),
        "open_questions": s.get("open_questions") or [],
        "commits": [{"sha": c[0], "subject": c[1]} for c in s.get("commits") or []],
    }
    for extra_key in ("cost_usd", "reason", "script", "what", "cpu_tag", "cpu_pct"):
        if s.get(extra_key) is not None:
            out[extra_key] = s[extra_key]
    if s.get("is_helper"):
        out["is_helper"] = True
    if child_counts_val and sum(child_counts_val.values()) > 0:
        out["child_counts"] = child_counts_val
    return out


def projects_json(top_sessions, verdict_by_sid, children_map=None, counts_map=None):
    """Ordered project summary objects for `--json`."""
    grouped = project_groups(top_sessions, verdict_by_sid, children_map, counts_map, by_urgency=False)
    return [{"project": proj, "sessions": [s["sid"] for s in members]} for proj, members in grouped]


def render_json(sessions, verdict_by_sid, moves, since, now, tools=(), quotas=(), all_sessions=None):
    top_sessions, kids_map, counts_map = hierarchy(sessions, verdict_by_sid, all_sessions=all_sessions)
    return {"now": sources.iso(now), "since": sources.iso(since),
            "lines": lines(sessions, verdict_by_sid, moves, since, now, tools, quotas=quotas),
            "quotas": list(quotas or []),
            "you": sorted(moves, key=lambda m: m["rank"]),
            "projects": projects_json(top_sessions, verdict_by_sid, kids_map, counts_map),
            "sessions": [session_json(s, verdict_by_sid[s["sid"]], now,
                                      children=kids_map.get(s["sid"]),
                                      verdict_by_sid=verdict_by_sid,
                                      child_counts_val=counts_map.get(s["sid"]))
                         for s in top_sessions],
            "tools": list(tools)}


# ---- the status table ------------------------------------------------------

def model_short(model):
    if not model:
        return "?"
    return model[len("claude-"):] if model.startswith("claude-") else model


# A whole sid inside a text; the table prints its first 8, as its sid column does (slice 4 ruling 2e).
WHOLE_SID = re.compile(r"\b([0-9a-fA-F]{8})-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")


def _evidence_text(v):
    if not v.evidence:
        return ""
    first = v.evidence[0]
    parts = (first.get("path") or "").rstrip("/").rsplit("/", 2)
    # a helper's call file is named by its call id; its line names the helper (slice 4 ruling 2f)
    base = "" if len(parts) > 1 and parts[-2] == "calls" else parts[-1]
    text = "%s: %s" % (base, first["line"]) if base else first["line"]
    return WHOLE_SID.sub(r"\1", text)


def _child_label(child):
    wname = child.get("worker_name")
    if wname:
        prefix = "@" if child.get("worker_role") == "swarm_worker" else ""
        return "%s%s (%s)" % (prefix, wname, child["sid"][:8])
    return child["sid"][:8]


def _verdict_token(name):
    if name == "stuck":
        return term.TokenBroken
    if name in ("limited", "waiting on you"):
        return term.TokenWarn
    if name == "unknown":
        return term.TokenUnknown
    return None


def table(sessions, verdict_by_sid, now, agents_present, all_sessions=None, show_all=False,
          collapsed=False, color=False, mode=None):
    """`status`'s table: sid cut to 8, host, repo, model, zone, verdict, evidence; helpers and workers under their seat.

    The evidence column is cut at the verdict's width (`verdict.WHY_CUT`) with `…`, as the verdict
    column is; `status --json` keeps the whole text."""
    if not isinstance(mode, term.Mode):
        uok = unicode_ok()
        mode = term.choose_mode(
            force_color=bool(color),
            no_color=not color,
            ascii_mode=not uok,
            stdout_tty=bool(color),
            env=os.environ,
        )
    else:
        uok = not mode.ascii
        color = mode.color
    top_sessions, kids_map, counts_map = hierarchy(sessions, verdict_by_sid,
                                                   all_sessions=all_sessions, show_all=show_all)
    use_projects = has_project_groups(top_sessions)
    if use_projects:
        grouped = project_groups(top_sessions, verdict_by_sid, kids_map, counts_map, by_urgency=False)
        ordered_items = []
        for proj, members in grouped:
            ordered_items.append((proj, members))
    else:
        ordered_items = [(None, top_sessions)]

    all_objs = list(top_sessions)
    for s in top_sessions:
        all_objs.extend(kids_map.get(s["sid"]) or [])
    badge_w = max([len(format_badge(o, unicode_ok=uok)) for o in all_objs] + [8])

    rows = [("sid", "host", "repo", "model", "zone", "verdict", "evidence")]
    extra = {}
    group_headers = {}
    row_sessions = {}
    row_verdicts = {}
    for proj, members in ordered_items:
        if proj is not None:
            group_headers[len(rows)] = "[%s]" % proj
        for s in members:
            v = verdict_by_sid[s["sid"]]
            head = verdicts.label(v) + (" (%s)" % ", ".join(v.attributes) if v.attributes else "")
            zone_col = (s.get("meter") or {}).get("zone")
            if not zone_col and s.get("cost_usd") is not None:
                zone_col = "$%.2f" % s["cost_usd"]
            rows.append((s["sid"][:8], format_badge(s, unicode_ok=uok), s.get("repo_name") or "-",
                         model_short(s.get("model")), zone_col or "-", head,
                         verdicts.cut(_evidence_text(v), verdicts.WHY_CUT)))  # slice 4 ruling 3
            row_sessions[len(rows) - 1] = s
            row_verdicts[len(rows) - 1] = v
            sublines = []
            lin = s.get("lineage")
            if lin and lin.get("label"):
                hbase = " (%s)" % lin["handover_name"] if lin.get("handover_name") else ""
                sublines.append("  lineage: %s%s" % (lin["label"], hbase))
            if s.get("host") == "agy" and s.get("parent_cid") is None:
                proc = s.get("process")
                if proc and proc.get("tty"):
                    sublines.append("  terminal: tab %s" % proc["tty"])
                elif proc is None:
                    sublines.append("  terminal: detached")
            gtxt = gate_text(s.get("gate_jobs"))
            if gtxt:
                sublines.append("  " + gtxt)
            kids = kids_map.get(s["sid"]) or []
            counts = counts_map.get(s["sid"]) or {}
            has_attn = (counts.get("attention") or 0) > 0
            is_collapsed = bool(collapsed and kids and not has_attn)
            summary = child_summary_text(counts, include_done=True)
            if is_collapsed:
                fch = FOLD_CLOSED_UNICODE if uok else FOLD_CLOSED_ASCII
                sublines.append("  %s children: %s" % (fch, summary or ("%d" % len(kids))))
            elif kids:
                if collapsed and has_attn:
                    fch = FOLD_OPEN_UNICODE if uok else FOLD_OPEN_ASCII
                    sublines.append("  %s children: %s" % (fch, summary))
                elif counts.get("done") and not show_all:
                    sublines.append("  children: %s" % summary)
                for idx, c in enumerate(kids):
                    conn = tree_conn(idx == len(kids) - 1, unicode_ok=uok, mode=mode)
                    cv = verdict_by_sid[c["sid"]]
                    czone = (c.get("meter") or {}).get("zone") or (
                        "$%.2f" % c["cost_usd"] if c.get("cost_usd") is not None else "-")
                    cbadge = paint_badge(c, unicode_ok=uok, color=color, width=badge_w, mode=mode)
                    cv_label = verdicts.label(cv)
                    if color:
                        cv_tok = _verdict_token(cv.name)
                        if cv_tok:
                            cv_label = term.paint_token(cv_label, cv_tok, mode)
                    sublines.append("  %s %s  %s  %s  %s  %s" % (
                        conn, cbadge, _child_label(c), model_short(c.get("model")), czone, cv_label))
            elif summary:
                sublines.append("  children: %s" % summary)
            if not s.get("has_helper_children"):
                for h in s.get("helpers") or []:
                    at = sources.parse_iso(h.get("last_tool_at"))
                    sublines.append("  helper %s %s: %s; %s turns; %s %s" % (
                        str(h.get("id"))[:8], h.get("state"), h.get("what"), h.get("turns"),
                        h.get("last_tool") or "-", verdicts.age(now, at)))
            if not agents_present and s.get("calls"):
                helper = (s.get("helper_activity") or {}).get("at")
                sublines.append("  helpers: %d open call%s; helper activity %s" % (
                    len(s["calls"]), "" if len(s["calls"]) == 1 else "s", verdicts.age(now, helper)))
            extra[len(rows) - 1] = sublines
    widths = [max(len(r[i]) for r in rows) for i in range(6)]
    out = []
    for i, row in enumerate(rows):
        if i in group_headers:
            gh = group_headers[i]
            out.append(term.paint_token(gh, term.TokenTitle, mode) if color else gh)
        cells = []
        for j, cell in enumerate(row[:6]):
            if i == 0 and color:
                painted = term.paint_token(cell, term.TokenMuted, mode)
                cells.append(painted + (" " * max(0, widths[j] - len(cell))))
            elif j == 1 and i in row_sessions and color:
                hue = host_hue(row_sessions[i], mode=mode)
                painted = (hue + cell + RESET) if hue else cell
                cells.append(painted + (" " * max(0, widths[j] - len(cell))))
            elif j == 5 and i in row_verdicts and color:
                vtok = _verdict_token(row_verdicts[i].name)
                painted = term.paint_token(cell, vtok, mode) if vtok else cell
                cells.append(painted + (" " * max(0, widths[j] - len(cell))))
            else:
                cells.append(cell.ljust(widths[j]))
        last_cell = term.paint_token(row[6], term.TokenMuted, mode) if (i == 0 and color) else row[6]
        out.append("  ".join(cells) + "  " + last_cell)
        out.extend(extra.get(i, []))
    if len(rows) > 1:
        include_auggie = any(o.get("host") == "auggie" for o in all_objs)
        out.append(host_legend(unicode_ok=uok, color=color, prefix="hosts: ",
                               include_auggie=include_auggie, mode=mode))
    return [line.rstrip() for line in out]


# ---- inspect ---------------------------------------------------------------

_STUCK_PLAIN = {
    "a": "respawn",
    "b": "open call",
    "c": "context",
    "d": "missed wake",
    "e": "batch",
    "f": "batch",
}


def attachment_text(s):
    """Terminal attachment description: `open on ttys004, pid 12345`, `open in terminal, pid ...`, or `detached`."""
    proc = s.get("process")
    if not proc:
        return "detached"
    pid = proc.get("pid")
    if proc.get("tty"):
        return "open on %s, pid %s" % (proc["tty"], pid) if pid is not None else "open on %s" % proc["tty"]
    return "open in terminal, pid %s" % pid if pid is not None else "open in terminal"


def _context_text(s):
    meter = s.get("meter") or {}
    pct = meter.get("pct_context")
    zone = meter.get("zone")
    if pct is not None and zone:
        return "%.1f%% %s" % (pct, zone)
    if zone:
        return str(zone)
    if pct is not None:
        return "%.1f%%" % pct
    if meter.get("pct_turns") is not None:
        return "%.1f%% turns" % meter["pct_turns"]
    return "-"


def _verdict_inspect_text(v):
    why = v.why or ""
    if v.name == "stuck" and len(why) >= 4 and why.startswith("(") and why[2:4] == ") ":
        plain = _STUCK_PLAIN.get(why[1])
        head = "stuck: %s" % plain if plain else "stuck"
        rest = why[4:]
        text = "%s (%s)" % (head, rest) if rest else head
    elif why:
        text = "%s: %s" % (v.name, why)
    else:
        text = v.name
    if v.attributes:
        text += " [%s]" % ", ".join(v.attributes)
    return text


def inspect_lines(matches, verdict_by_sid, kids_map, moves_by_sid, now):
    """Untruncated diagnostic blocks for `agentik-observer inspect`."""
    out = []
    for idx, s in enumerate(matches):
        if idx > 0:
            out.append("")
        v = verdict_by_sid[s["sid"]]
        meter = s.get("meter") or {}
        lin = s.get("lineage")
        proj = s.get("project") or s.get("repo_name") or "unassigned"
        repo_part = s.get("repo_name") or "-"
        path_part = s.get("repo") or s.get("cwd") or "-"
        out.append("Session: %s" % s["sid"])
        out.append("Host: %s" % s.get("host", "claude"))
        if s.get("worker_name"):
            out.append("Worker: %s (%s)" % (s["worker_name"], s.get("worker_role") or "worker"))
        out.append("Project / Repo: %s / %s (%s)" % (proj, repo_part, path_part))
        out.append("Model: %s" % (s.get("model") or "-"))
        out.append("Attachment: %s" % attachment_text(s))
        if s.get("cpu_tag"):
            out.append("CPU: [%s]" % s["cpu_tag"])
        if lin and lin.get("label"):
            hbase = " (%s)" % lin["handover_name"] if lin.get("handover_name") else ""
            out.append("Lineage: %s%s" % (lin["label"], hbase))
        elif s.get("predecessor_cid"):
            out.append("Lineage: %s -> %s" % (s["predecessor_cid"][:8], s["sid"][:8]))
        else:
            out.append("Lineage: none")
        ctx = _context_text(s)
        if meter.get("handover_state"):
            ctx += " (handover: %s)" % meter["handover_state"]
        out.append("Context / Zone: %s" % ctx)
        out.append("Verdict: %s" % _verdict_inspect_text(v))

        gate_jobs = s.get("gate_jobs") or []
        if gate_jobs:
            out.append("Gate jobs:")
            for g in gate_jobs:
                out.append("  - %s: %s (%s) in %s" % (
                    g.get("id") or "?", g.get("state") or "?", g.get("kind") or "job", g.get("repo") or "-"))
        else:
            out.append("Gate jobs: none")

        kids = kids_map.get(s["sid"]) or []
        helpers = [] if s.get("has_helper_children") else (s.get("helpers") or [])
        if kids or helpers:
            out.append("Children / Helpers:")
            for c in kids:
                cv = verdict_by_sid[c["sid"]]
                czone = _context_text(c)
                ctag = ("  [%s]" % c["cpu_tag"]) if c.get("cpu_tag") else ""
                out.append("  - %s  %s  %s  %s  %s%s" % (
                    _child_label(c), model_short(c.get("model")), czone, _verdict_inspect_text(cv),
                    attachment_text(c), ctag))
            for h in helpers:
                at = sources.parse_iso(h.get("last_tool_at"))
                out.append("  - helper %s %s: %s; %s turns; %s (%s)" % (
                    str(h.get("id"))[:8], h.get("state"), h.get("what"), h.get("turns"),
                    h.get("last_tool") or "-", verdicts.age(now, at)))
        else:
            out.append("Children / Helpers: none")

        if v.evidence:
            out.append("Evidence:")
            for e in v.evidence:
                out.append("  - %s  [%s]" % (e.get("line") or "", e.get("path") or "-"))
        else:
            out.append("Evidence: none")

        smoves = moves_by_sid.get(s["sid"]) or []
        if smoves:
            out.append("Next action:")
            for m in smoves:
                out.append("  - %s" % m["text"])
                if m.get("paste"):
                    out.append("    paste: %s" % m["paste"])
        else:
            proc = s.get("process")
            if proc and proc.get("tty"):
                out.append("Next action: switch to terminal tab %s" % proc["tty"])
            elif s.get("host") == "agy" and proc is None and v.name != "gone":
                resume = verdicts.agy_resume_line(s)
                out.append("Next action: %s" % (resume or "none"))
            else:
                out.append("Next action: none")
    return out


def inspect_json(matches, verdict_by_sid, kids_map, counts_map, moves_by_sid, query, now):
    """JSON payload for `agentik-observer inspect`."""
    items = []
    for s in matches:
        sid = s["sid"]
        item = session_json(
            s, verdict_by_sid[sid], now,
            children=kids_map.get(sid),
            verdict_by_sid=verdict_by_sid,
            child_counts_val=counts_map.get(sid),
        )
        item["attachment"] = attachment_text(s)
        item["context"] = _context_text(s)
        item["moves"] = list(moves_by_sid.get(sid) or [])
        items.append(item)
    return {"now": sources.iso(now), "query": query, "sessions": items}
