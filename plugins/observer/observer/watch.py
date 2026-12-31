"""agentik-observer watch: the live screen, the record its log (observer-r1 section 3.7; slice 3).

    agentik-observer watch [--every N] [--ticks N] [--ps FILE] [--now ISO]

A foreground process in the owner's own terminal or tmux window, not a command
of the plugin: every N seconds (60 by default) it makes the read `status` makes
and draws one screen (`screen`, pure): the header (the report's counts, then
`read N · every S s · Ctrl-C stops`), YOU (each owner's move, the line to paste
printed whole on its own line under it), SESSIONS (one line per live session,
the stuck first, `next:` cut to the width), CHANGES (the record lines this run
appended, newest first, at most 8) and TOOLS (one line per distinct sighting). No model
and no tokens. On a TTY the screen is cleared before each draw, the block names
bold, `stuck` red and `waiting on you` yellow; under `NO_COLOR` a TTY still
clears and redraws, with no color or bold. On a pipe there is none of it: a
blank line separates the reads and the width is 100. Ctrl-C
ends it with one line and exit 0.

The record is the log (section 3.6). The first read appends the baseline, a
session line per live session and a tool line per sighting, as `report` does.
Each later read appends a session line for each live session whose verdict's
name or why changed, a `gone` line for each session that left the live set, and
a tool line for each sighting whose `(tool, what, evidence paths)` the previous
read did not hold, so one session's sighting never hides another's. A `busy`, `idle` or `waiting on a helper` verdict is compared by its name
alone, since its why names the newest stamp, a row or a count that moves while
the session works; any other verdict by its name and its why, and a sighting by
its what, each with its ages (`40 min`, `3 h`) masked, since they move with the
clock alone. `watch` never writes the cursor and never reads the record.

After each read's append it writes `headline.json` (`observer/headline.py`),
the band's facts, with `fresh_s` max(180, 3 x `--every`); a failed write prints
its own stderr line after the screen, so a TTY's clear never wipes it, and the
read still counts, so no record line repeats.

It keeps an eye on its own heap as well, at the cost of one
`sys.getallocatedblocks()` a read and no child process: read 5, its caches
settled, sets the baseline, and once a later read counts 4 times that
(`HEAP_GROWTH`) or more, YOU carries one more move for the rest of the run,
`watch  own heap grew Nx since read 5`, with `agentik-observer watch`
to paste after Ctrl-C. The move is the screen's alone: no record line, and
nothing in `headline.json`.

`--ticks N` (stop after N reads), `--ps FILE` (re-read at every read) and
`--now ISO` (the clock starts there and moves `--every` seconds per read) are
test hooks. The first read exits 1 for a write or guard failure, 2 for
invalid arguments and 3 for unreadable session state. A later failure
prints one stderr line and the loop goes on. Closed terminal input ends
the interactive loop.
"""
import os
import re
import select
import shutil
import sys
import termios
import threading
import time
import tty

from observer import cli, guard, headline, record, report, resources, roots, sources, verdict
from observer.agentik_term import term

host_badge = report.host_badge

sleep = time.sleep
CLEAR = "\x1b[H\x1b[2J"
HIDE_CURSOR = term.HIDE_CURSOR
SHOW_CURSOR = term.SHOW_CURSOR
SYNC_BEGIN = term.SYNC_BEGIN
SYNC_END = term.SYNC_END
NAME_ONLY = ("busy", "idle", "waiting on a helper")
VANISHED = "no process and no state directory carry the sid"
BLOCKS = ("YOU", "SESSIONS", "CHANGES", "TOOLS")
QUOTA_BLOCK = "USAGE / QUOTA"
RES_BLOCK = "RESOURCES"
USAGE_REFRESH_TTL = 180
BOLD, RED, GREEN, YELLOW, RESET = term.BOLD, term.RED, term.GREEN, term.YELLOW, term.RESET
CYAN_BRIGHT = "\x1b[1;36m"
DIM_GREY = term.ansi256_sgr(244)
BAR_FILL_UNICODE, BAR_EMPTY_UNICODE = term.GLYPHS_UTF8.bar_done, term.GLYPHS_UTF8.bar_left
BAR_FILL_ASCII, BAR_EMPTY_ASCII = term.GLYPHS_ASCII.bar_done, term.GLYPHS_ASCII.bar_left
HUE = {"stuck": RED, "waiting on you": YELLOW}
BAND_HUE = {"steady": GREEN, "reserve": RED, "conserve": YELLOW, "paced": YELLOW}
WIDTH = 100
CHANGES_MAX = 8
DONE_MAX = 6
WHY_SHORT = 40
HEAP_BASE_READ = 5   # the read whose allocated blocks are watch's own baseline, its caches settled
HEAP_GROWTH = 4      # how many times that baseline makes YOU carry the restart move
ORDER = ("stuck", "limited", "waiting on you", "waiting on a helper", "idle", "busy", "unknown")
ARROW = term.GLYPHS_UTF8.transition
DOT = " %s " % term.GLYPHS_UTF8.note
LETTER = re.compile(r"^\(([a-z])\) ")


class ReadFailed(Exception):
    """A read that could not be made: the root, `ps` or the record."""


def _same(text):
    """A why or a what with the ages `verdict.age` wrote masked (`verdict.AGE_RE`), its other text kept."""
    return verdict.AGE_RE.sub("N", text or "")


def _unaged(why):
    """The why without its parenthesised ages, for SESSIONS' short column; a bare age stays."""
    return verdict.AGE_RE.sub(lambda m: "\0" if m.group(0).startswith("(") else m.group(0), why).replace(
        " \0", "").replace("\0", "")


def _verdict_changed(old, new):
    if old is None or old["verdict"] != new["verdict"]:
        return True
    return new["verdict"] not in NAME_ONLY and _same(old["why"]) != _same(new["why"])


def changes(previous, current, sessions, now):
    """The record lines one read adds (ruling 3); pure.

    `previous` and `current` are `(verdicts_by_sid, sightings)` pairs, a verdict
    being the session line the record writes for it; `previous` is None on the
    first read. `sessions` is the current read's sessions, in their order.
    """
    lines_by_sid, sightings = current
    live = [s["sid"] for s in sessions if lines_by_sid[s["sid"]]["verdict"] != "gone"]
    if previous is None:
        return [lines_by_sid[sid] for sid in live] + list(sightings)
    before, seen = previous
    out = [lines_by_sid[sid] for sid in live if _verdict_changed(before.get(sid), lines_by_sid[sid])]
    for sid, old in sorted(before.items()):
        if old["verdict"] == "gone" or sid in live:
            continue
        if sid in lines_by_sid:
            out.append(lines_by_sid[sid])
        else:
            out.append(dict(old, ts=sources.iso(now), verdict="gone", why=VANISHED, level="", evidence=[]))
    held = {_sighting(t) for t in seen}
    out.extend(t for t in sightings if _sighting(t) not in held)
    return out


# `record.sightings`' meter-lag what, whose minute count grows each read while the meter stays behind:
# one sighting however far behind (the refuter's F3).
METER_LAG = re.compile(r"^(meter\.json )\d+( min behind activity\.json while busy)$")


def _sighting(line):
    """A tool line's key: its tool, its what with the ages and the meter's lag masked, and its evidence paths."""
    what = METER_LAG.sub(r"\1N\2", line["what"] or "")
    return line["tool"], _same(what), tuple(e.get("path") for e in line.get("evidence") or [])


STUCK_LABELS = {
    "a": "stuck: respawn",
    "b": "stuck: open call",
    "c": "stuck: context",
    "d": "stuck: missed wake",
    "e": "stuck: batch",
    "f": "stuck: batch",
}


def named(name, why):
    """The verdict with its plain-English stuck label (`stuck: respawn`) and the why without `(a)`."""
    why = why or ""
    match = LETTER.match(why)
    if match:
        letter = match.group(1)
        if name == "stuck" and letter in STUCK_LABELS:
            return STUCK_LABELS[letter], why[match.end():]
        return "%s (%s)" % (name, letter), why[match.end():]
    return name, why


def _paint(text, hue, color):
    return hue + text + RESET if color and hue else text


def _cut_hue(prefix, word, rest, width, color, hue_map):
    """`prefix + word + rest` cut to `width`, `word` painted via `hue_map` when `color` holds."""
    plain = verdict.cut(prefix + word + rest, width)
    hue = hue_map.get(word.split(" (")[0].split(":", 1)[0].strip())
    if not color or not hue or len(plain) < len(prefix) + len(word.rstrip()):
        return plain
    bare = word.rstrip()
    return plain[:len(prefix)] + _paint(bare, hue, color) + plain[len(prefix) + len(bare):]


def _cut_painted(prefix, word, rest, width, color):
    """`prefix + word + rest` cut to the width, `word` painted by its verdict when it survives the cut."""
    return _cut_hue(prefix, word, rest, width, color, HUE)


def change_lines(appended, previous, names, now, live_count, hosts=None, unicode_ok=True):
    """This read's CHANGES lines, in the record's order (ruling 4); pure.

    The first read (no `previous`) prints one line, the baseline; a later one a
    line per record line it appended: `HH:MM  <glyph> <name>  <old> → <new>: <why>`,
    `<old> → gone` for a session that left, `tool <tool>: <what>` for a sighting.
    """
    at = verdict.hhmm(now)
    if previous is None:
        return ["baseline at %s: %d session%s" % (at, live_count, "" if live_count == 1 else "s")]
    before = previous[0]
    hosts = hosts or {}
    prepared = []
    for line in appended:
        if line.get("kind") == "tool":
            prepared.append(("tool", "%s  tool %s: %s" % (at, line.get("tool"), line.get("what"))))
            continue
        sid = (line.get("session") or {}).get("sid") or ""
        repo = (line.get("session") or {}).get("repo")
        name = names.get(sid) or ("%s/%s" % (repo, sid[:8]) if repo else sid[:8])
        host = hosts.get(sid)
        if host:
            glyph = report.host_badge({"host": host}, unicode_ok=unicode_ok)[0]
            label = "%s %s" % (glyph, name)
        else:
            label = name
        old = before.get(sid)
        old_text = named(old["verdict"], old.get("why"))[0] if old else "new"
        new_text, why = named(line["verdict"], line.get("why"))
        tail = "" if line["verdict"] in NAME_ONLY + ("gone",) or not why else ": %s" % why
        prepared.append(("session", (label, old_text, new_text, tail)))
    pad = max([len(item[1][0]) for item in prepared if item[0] == "session"] + [0])
    out = []
    for kind, data in prepared:
        if kind == "tool":
            out.append(data)
        else:
            label, old_text, new_text, tail = data
            out.append("%s  %s  %s %s %s%s" % (at, label.ljust(pad), old_text, ARROW, new_text, tail))
    return out


def _helper_text(session, counts=None):
    parts = []
    csum = report.child_summary_text(counts, include_done=True)
    helpers = session.get("helpers") or []
    if helpers and not csum and not session.get("has_helper_children"):
        first = helpers[0]
        text = "helper: %s, %s turns" % (first.get("what") or first.get("id") or "?", first.get("turns", "?"))
        parts.append(text + (" +%d" % (len(helpers) - 1) if len(helpers) > 1 else ""))
    if csum:
        parts.append("swarm: %s" % csum if session.get("is_swarm_coordinator") else "children: %s" % csum)
    if session.get("host") == "api" and session.get("cost_usd") is not None:
        parts.append("$%.2f" % session["cost_usd"])
    lin = session.get("lineage")
    if lin and lin.get("label"):
        hbase = " (%s)" % lin["handover_name"] if lin.get("handover_name") else ""
        parts.append("%s%s" % (lin["label"], hbase))
    if session.get("host") == "agy" and session.get("parent_cid") is None:
        proc = session.get("process")
        if proc and proc.get("tty"):
            parts.append("tab %s" % proc["tty"])
        elif proc is None:
            parts.append("detached")
    return " \u00b7 ".join(parts)


class ViewState:
    """Interactive expand/collapse, completed-child, and cursor state for `watch`."""

    def __init__(self, expanded_all=True, show_done_children=False, interactive=False, cursor_sid=None):
        self.expanded_all = expanded_all
        self.row_overrides = {}
        self.show_done_children = show_done_children
        self.interactive = interactive
        self.cursor_sid = cursor_sid

    def is_expanded(self, sid, has_attention=False):
        if sid in self.row_overrides:
            return self.row_overrides[sid]
        if has_attention:
            return True
        return self.expanded_all

    def apply_key(self, key, visible_parents, parents_with_children, counts_map=None):
        if not key:
            return "none"
        if key in ("q", "Q"):
            return "quit"
        if key in ("r", "R"):
            return "refresh"
        if key in (" ", "e", "E"):
            self.expanded_all = not self.expanded_all
            self.row_overrides.clear()
            return "redraw"
        if key in ("d", "D"):
            self.show_done_children = not self.show_done_children
            return "redraw"
        if key in ("j", "\x1b[B", "\x1bOB"):
            if not visible_parents:
                return "none"
            if self.cursor_sid not in visible_parents:
                self.cursor_sid = visible_parents[0]
            else:
                idx = visible_parents.index(self.cursor_sid)
                self.cursor_sid = visible_parents[min(idx + 1, len(visible_parents) - 1)]
            return "redraw"
        if key in ("k", "\x1b[A", "\x1bOA"):
            if not visible_parents:
                return "none"
            if self.cursor_sid not in visible_parents:
                self.cursor_sid = visible_parents[0]
            else:
                idx = visible_parents.index(self.cursor_sid)
                self.cursor_sid = visible_parents[max(idx - 1, 0)]
            return "redraw"
        if key in ("\r", "\n", "\t"):
            target = (self.cursor_sid if self.cursor_sid in visible_parents
                      else (visible_parents[0] if visible_parents else None))
            if target and target in parents_with_children:
                attn = ((counts_map or {}).get(target) or {}).get("attention", 0) > 0
                self.row_overrides[target] = not self.is_expanded(target, has_attention=attn)
                return "redraw"
            return "none"
        if len(key) == 1 and "1" <= key <= "9":
            n = int(key) - 1
            if 0 <= n < len(parents_with_children):
                target = parents_with_children[n]
                attn = ((counts_map or {}).get(target) or {}).get("attention", 0) > 0
                self.row_overrides[target] = not self.is_expanded(target, has_attention=attn)
                return "redraw"
            return "none"
        return "none"


def visible_order(sessions, verdict_by_sid, all_sessions=None, show_done=False):
    """Compute hierarchy, grouped display order, visible parent sids, and parents with children."""
    top_sessions, kids_map, counts_map = report.hierarchy(
        sessions, verdict_by_sid, all_sessions=all_sessions, show_all=show_done,
    )
    top_names = report.names(top_sessions)
    use_projects = report.has_project_groups(top_sessions)
    if use_projects:
        grouped = report.project_groups(top_sessions, verdict_by_sid, kids_map, counts_map, by_urgency=True)
    else:
        flat = sorted(top_sessions, key=lambda s: (
            ORDER.index(verdict_by_sid[s["sid"]].name)
            if verdict_by_sid[s["sid"]].name in ORDER else len(ORDER),
            top_names[s["sid"]],
        ))
        grouped = [(None, flat)]
    visible_parents = [s["sid"] for _proj, members in grouped for s in members]
    parents_with_children = [sid for sid in visible_parents if kids_map.get(sid)]
    return top_sessions, kids_map, counts_map, use_projects, grouped, visible_parents, parents_with_children


def _paint_spans(plain, spans, color):
    """Wrap non-overlapping `(start, end, hue)` slices inside `plain` so `Visible == NO_COLOR`."""
    if not color or not spans:
        return plain
    out = []
    pos = 0
    for start, end, hue in sorted(spans, key=lambda item: item[0]):
        if not hue or start < pos or end > len(plain):
            continue
        out.append(plain[pos:start])
        out.append(_paint(plain[start:end], hue, True))
        pos = end
    out.append(plain[pos:])
    return "".join(out)


def _palette_from_mode(mode):
    if isinstance(mode, term.Mode):
        pal = term.palette_for(mode)
        return {
            "bold": pal[term.TokenTitle],
            "red": pal[term.TokenBroken],
            "green": pal[term.TokenOK],
            "yellow": pal[term.TokenWarn],
            "unknown": pal[term.TokenUnknown],
            "cyan_bright": term.bold_fg_escape(mode, term.TokenAccent),
            "dim_grey": pal[term.TokenMuted],
        }
    return {
        "bold": BOLD,
        "red": RED,
        "green": GREEN,
        "yellow": YELLOW,
        "unknown": term.MAGENTA,
        "cyan_bright": CYAN_BRIGHT,
        "dim_grey": DIM_GREY,
    }


def resource_lines(res, width, color, g, pal, band_hue_map):
    """Show current readings only. Unavailable meters never draw a zero bar."""
    out = []
    cpu = res.get("cpu") or {}
    disk = res.get("disk") or {}
    fill_ch = g.bar_done
    empty_ch = g.bar_left
    res_rows = [
        ("cpu", cpu.get("band") or "steady", float(cpu.get("pct") or 0.0),
         "load %.1f / %d cores" % (float(cpu.get("load_1m") or 0.0), int(cpu.get("cores") or 1))),
    ]
    caches = res.get("caches") or []
    cache_note = ""
    if caches:
        top_c = sorted(caches, key=lambda c: float(c.get("gb") or 0.0), reverse=True)[:4]
        cache_note = "%scaches: %s" % (DOT, ", ".join("%s %.1f GB" % (c["name"], float(c["gb"])) for c in top_c))
    res_rows.append((
        "disk", disk.get("band") or "steady", float(disk.get("used_pct") or 0.0),
        "%s free / %s%s" % (resources.fmt_gb(disk.get("free_gb")),
                            resources.fmt_gb(disk.get("total_gb")), cache_note),
    ))
    for rlabel, rband, rpct, rtail in res_rows:
        if rband == "unavailable":
            out.append(verdict.cut(f" {rlabel:<8}  unavailable" + (cache_note if rlabel == "disk" else ""), width))
            continue
        filled = max(0, min(10, int(round(rpct / 10.0))))
        bar_plain = (fill_ch * filled) + (empty_ch * (10 - filled))
        prefix = " %-8s  " % rlabel
        band_col = rband.ljust(8)
        mid = "  %s  %3.0f%%  %s" % (bar_plain, rpct, rtail)
        plain = verdict.cut(prefix + band_col + mid, width)
        hue = band_hue_map.get(rband, pal["green"])
        spans = []
        b_start = len(prefix)
        b_end = b_start + len(rband)
        if b_end <= len(plain):
            spans.append((b_start, b_end, hue))
        bar_start = len(prefix) + len(band_col) + 2
        bar_end = min(len(plain), bar_start + filled)
        if filled > 0 and bar_start < bar_end:
            spans.append((bar_start, bar_end, hue))
        out.append(_paint_spans(plain, spans, color))

    state = res.get("cache_state")
    if state in ("unavailable", "stale"):
        out.append(verdict.cut(f" caches    {state}" + (" (live volumes shown)" if caches else ""), width))
    return out


def screen(sessions, verdict_by_sid, moves, appended, previous, now, meta, width, color, done=()):
    """The live screen as lines; pure (slice 3 rulings 1, 4 and 5).

    `sessions` are the live ones, `moves` their owner's moves (each with
    `paste`), `appended` the record lines this read appended, `previous` the
    previous read's `(verdicts_by_sid, sightings)` or None, `meta` holds
    `reads`, `every`, `tools` (the sightings), `quotas`, `all_sessions`, and
    `earlier` (the CHANGES lines of this run's earlier reads, newest first).
    """
    meta = meta or {}
    mode = meta.get("mode") if isinstance(meta.get("mode"), term.Mode) else None
    uok = meta["unicode_ok"] if "unicode_ok" in meta else (not mode.ascii if mode is not None else report.unicode_ok())
    g = term.glyphs_for(not uok)
    pal = _palette_from_mode(mode)
    hue_map = {"stuck": pal["red"], "waiting on you": pal["yellow"], "unknown": pal["unknown"]}
    band_hue_map = {
        "steady": pal["green"],
        "reserve": pal["red"],
        "conserve": pal["yellow"],
        "paced": pal["yellow"],
        "?": pal["unknown"],
    }
    view = meta.get("view")
    if view is not None:
        show_done = view.show_done_children
        interactive = view.interactive
        cursor_sid = view.cursor_sid
        is_expanded_fn = view.is_expanded
    else:
        collapsed = bool(meta.get("collapsed", False))
        show_done = bool(meta.get("show_done_children", False))
        interactive = bool(meta.get("interactive", False))
        cursor_sid = meta.get("cursor_sid")

        def is_expanded_fn(_sid, has_attn=False):
            return bool(has_attn or not collapsed)

    top_sessions, kids_map, counts_map, _use_projects, grouped, visible_parents, _with_kids = visible_order(
        sessions, verdict_by_sid, all_sessions=meta.get("all_sessions"), show_done=show_done,
    )
    if interactive and visible_parents and cursor_sid not in visible_parents:
        cursor_sid = visible_parents[0]
        if view is not None:
            view.cursor_sid = cursor_sid

    all_names = report.names(sessions)
    top_names = report.names(top_sessions)

    def block(title):
        return _paint(title, pal["bold"], color)

    use_compact = bool(meta["compact"]) if "compact" in meta else (
        uok and (sys.stdout.isatty() or interactive)
    )
    if use_compact:
        summary_plain = report.compact_glyph_summary(top_sessions, verdict_by_sid, moves=moves, unicode_ok=uok)
        left_plain = "Observer %s   %s" % (report.clock(now), summary_plain)
        left_spans = []
        if color:
            for pat, hue in ((r"\u2717\d+", pal["red"]), (r"\u23f8\d+", pal["yellow"])):
                for m_span in re.finditer(pat, left_plain):
                    left_spans.append((m_span.start(), m_span.end(), hue))
        left = _paint_spans(left_plain, left_spans, color)
    else:
        left_plain = "Observer %s  %d session%s%s%s" % (
            report.clock(now), len(top_sessions), "" if len(top_sessions) == 1 else "s",
            DOT, DOT.join(report.phrases(top_sessions, verdict_by_sid)),
        )
        left = left_plain
    if interactive:
        right = "read %d" % meta.get("reads", 1)
        gap = width - len(left_plain) - len(right)
        out = [left + " " * gap + right] if gap >= 2 else [left, right.rjust(width)]
        sub = "every %ds%s[space] fold all%s[j/k+enter] fold one%s[d] done%s[r] refresh%s[q] quit" % (
            meta.get("every", 60), DOT, DOT, DOT, DOT, DOT,
        )
        out.append(verdict.cut(sub, width))
    else:
        right = "read %d%severy %d s%sCtrl-C stops" % (meta.get("reads", 1), DOT, meta.get("every", 60), DOT)
        gap = width - len(left_plain) - len(right)
        if gap >= 2:
            out = [left + " " * gap + right]
        else:  # the two sides pass the width: the right goes on the next line, right-aligned (slice 4 ruling 4b)
            out = [left, right.rjust(width)]

    quotas = meta.get("quotas") or []
    if quotas:
        out += ["", block(QUOTA_BLOCK)]
        qpad = max(len(q["label"]) for q in quotas)
        bpad = max(len(q["band"]) for q in quotas)
        for q in quotas:
            qprefix = " %s  " % q["label"].ljust(qpad)
            bword = q["band"].ljust(bpad)
            qrest = "  " + report.fmt_quota_metrics(q)
            out.append(_cut_hue(qprefix, bword, qrest, width, color, band_hue_map))

    res = meta.get("resources")
    if res:
        out += ["", block(RES_BLOCK)]
        out += resource_lines(res, width, color, g, pal, band_hue_map)

    out += ["", block("YOU")]
    you_pad = max([len(n) for n in top_names.values()] + [len(n) for n in all_names.values()]
                  + [len(m.get("repo") or "") for m in moves if not m.get("sid")] + [0])
    ordered = sorted(moves, key=lambda m: m["rank"])
    if not ordered:
        out.append(" nothing")
    for m in ordered:
        name = top_names.get(m.get("sid")) or all_names.get(m.get("sid")) or m.get("repo") or "?"
        text = m["text"]
        if text.startswith(name):
            text = text[len(name):].lstrip(":").lstrip()
        mark = g.broken if m["rank"] == 0 else g.attention
        mark_hue = pal["red"] if m["rank"] == 0 else pal["yellow"]
        plain_you = verdict.cut(" %s %s  %s" % (mark, name.ljust(you_pad), text), width)
        out.append(_paint_spans(plain_you, [(1, 1 + len(mark), mark_hue)], color))
        if m.get("paste"):
            out.append("    " + _paint(m["paste"], pal["cyan_bright"], color))

    out += ["", block("SESSIONS")]
    all_visible_objs = list(top_sessions)
    for sid in visible_parents:
        all_visible_objs.extend(kids_map.get(sid) or [])
    badge_w = max([len(report.format_badge(o, unicode_ok=uok)) for o in all_visible_objs] + [8])

    row_items = []
    for proj, members in grouped:
        if proj is not None:
            row_items.append(("project", proj, None, None, None, None, None, None))
        for s in members:
            sid = s["sid"]
            v = verdict_by_sid[sid]
            word, why = named(v.name, v.why)
            why = _unaged(why)
            counts = counts_map.get(sid) or {}
            helper = _helper_text(s, counts)
            if helper:
                why = "%s \u00b7 %s" % (why, helper) if why else helper
            kids = kids_map.get(sid) or []
            has_attn = (counts.get("attention") or 0) > 0
            expanded = is_expanded_fn(sid, has_attn) if kids else False

            cursor_ch = (g.cursor if (interactive and cursor_sid == sid) else " ")
            if kids:
                fold_ch = ((report.FOLD_OPEN_UNICODE if uok else report.FOLD_OPEN_ASCII) if expanded
                           else (report.FOLD_CLOSED_UNICODE if uok else report.FOLD_CLOSED_ASCII))
            else:
                fold_ch = " "
            indent_proj = " " if proj is not None else ""
            prefix = "%s%s%s " % (cursor_ch, indent_proj, fold_ch)
            badge_plain = report.format_badge(s, unicode_ok=uok)
            badge_span = (len(prefix), len(prefix) + len(badge_plain), report.host_hue(s, mode=mode))
            lead_label = "%s%s  %s" % (prefix, badge_plain.ljust(badge_w), top_names[sid])

            fold_note = ""
            if kids and not expanded:
                if has_attn:
                    fold_note = "[! %d needing attention, +%d]" % (counts["attention"], len(kids))
                else:
                    fold_note = "[+%d child%s]" % (len(kids), "" if len(kids) == 1 else "ren")

            row_items.append(("session", s, lead_label, badge_span, word,
                              "80%" if "past 80%" in v.attributes else "",
                              verdict.cut(why, WHY_SHORT), fold_note))
            if kids and expanded:
                for idx, c in enumerate(kids):
                    conn = report.tree_conn(idx == len(kids) - 1, unicode_ok=uok, mode=mode)
                    cv = verdict_by_sid[c["sid"]]
                    cword, cwhy = named(cv.name, cv.why)
                    cwhy = _unaged(cwhy)
                    if c.get("cost_usd") is not None:
                        cost_str = "$%.2f" % c["cost_usd"]
                        cwhy = "%s \u00b7 %s" % (cost_str, cwhy) if cwhy else cost_str
                    indent = "   " if proj is not None else "  "
                    cprefix = "%s%s " % (indent, conn)
                    cbadge_plain = report.format_badge(c, unicode_ok=uok)
                    cbadge_span = (len(cprefix), len(cprefix) + len(cbadge_plain), report.host_hue(c, mode=mode))
                    clabel = "%s%s  %s" % (cprefix, cbadge_plain.ljust(badge_w), report._child_label(c))
                    row_items.append(("child", c, clabel, cbadge_span, cword,
                                      "80%" if "past 80%" in cv.attributes else "",
                                      verdict.cut(cwhy, WHY_SHORT), ""))

    data_rows = [r for r in row_items if r[0] in ("session", "child")]
    sess_rows = [r for r in data_rows if r[0] == "session"]
    npad = max([len(r[2]) for r in (sess_rows or data_rows)] + [0])
    vpad = max([len(r[4]) for r in data_rows] + [0])
    wpad = max([len(r[6]) for r in data_rows] + [0])
    pct_col = any(r[5] for r in data_rows)
    for kind, obj, lead_label, badge_span, word, pct, why, fold_note in row_items:
        if kind == "project":
            out.append(_paint(" [%s]" % obj, pal["bold"], color))
            continue
        next_act = (obj.get("charter") or {}).get("next_act")
        gtxt = report.gate_text(obj.get("gate_jobs")) if kind == "session" else ""
        cpu_badge = ("[%s]" % obj["cpu_tag"]) if obj.get("cpu_tag") else ""
        parts = [p for p in (fold_note, cpu_badge, why, gtxt) if p]
        body = "  ".join(parts)
        pad_body = body.ljust(wpad) if next_act else body
        rest = ("  %-3s" % pct if pct_col else "") + "  " + pad_body
        if next_act:
            rest += "  next: %s" % next_act
        lead_padded = "%s  " % lead_label.ljust(npad)
        plain = verdict.cut(lead_padded + word.ljust(vpad) + rest.rstrip(), width)
        spans = [badge_span]
        word_start = len(lead_padded)
        word_bare = word.rstrip()
        word_hue = hue_map.get(word.split(" (")[0].split(":", 1)[0].strip())
        if word_hue and word_bare:
            spans.append((word_start, word_start + len(word_bare), word_hue))
        if fold_note and fold_note.startswith("[! "):
            idx_attn = plain.find(fold_note)
            if idx_attn >= 0:
                spans.append((idx_attn, idx_attn + len(fold_note), pal["red"]))
        if cpu_badge:
            idx_cpu = plain.find(cpu_badge)
            if idx_cpu >= 0:
                spans.append((idx_cpu, idx_cpu + len(cpu_badge), pal["yellow"]))
        out.append(_paint_spans(plain, spans, color))
    if not data_rows:
        out.append(" none")
    else:
        include_aug = any(o.get("host") == "auggie" for o in all_visible_objs)
        legend_plain = verdict.cut(
            report.host_legend(unicode_ok=uok, color=False, prefix=" hosts: ", include_auggie=include_aug),
            width,
        )
        if color:
            legend_spans = []
            legend_hosts = ("claude", "agy", "auggie", "api", "local") if include_aug else ("claude", "agy", "api", "local")
            for h in legend_hosts:
                tok = report.format_badge({"host": h}, unicode_ok=uok)
                pos = legend_plain.find(tok)
                if pos >= 0:
                    legend_spans.append((pos, pos + len(tok), report.host_hue({"host": h}, mode=mode)))
            out.append(_paint_spans(legend_plain, legend_spans, True))
        else:
            out.append(legend_plain)

    out += ["", block("CHANGES")]
    hosts = dict(meta.get("hosts") or {})
    for s in meta.get("all_sessions") or ():
        hosts.setdefault(s["sid"], s.get("host", "claude"))
    for s in sessions:
        hosts.setdefault(s["sid"], s.get("host", "claude"))
    feed = (list(reversed(change_lines(appended, previous, all_names, now, len(top_sessions),
                                        hosts=hosts, unicode_ok=uok)))
            + list(meta.get("earlier") or []))
    ch_prefix = " %s " % g.note
    out += [_paint(verdict.cut(ch_prefix + line, width), pal["dim_grey"], color) for line in feed[:CHANGES_MAX]] or [" none"]

    out += ["", block("TOOLS")]
    tools = meta.get("tools") or []
    out += [verdict.cut(" " + text, width) for text in report.tool_texts(tools)] or [" none"]

    done_list = list(done) if done else list(meta.get("done") or ())
    done_items = []
    for item in done_list:
        if isinstance(item, tuple) and len(item) == 2:
            ds, dv = item
        else:
            ds = item
            dv = verdict_by_sid.get(ds["sid"])
        dwhy = (dv.why if dv is not None else ds.get("why")) or ""
        done_items.append((ds, dwhy))
    if done_items:
        d_names = report.names([ds for ds, _ in done_items])
        db_w = max([len(report.format_badge(ds, unicode_ok=uok)) for ds, _ in done_items] + [8])
        dn_w = max([len(d_names[ds["sid"]]) for ds, _ in done_items] + [0])
        out += ["", block("DONE")]
        for ds, dwhy in done_items:
            dbadge = report.format_badge(ds, unicode_ok=uok).ljust(db_w)
            dlabel = d_names[ds["sid"]].ljust(dn_w)
            plain_done = verdict.cut(" %s  %s  %s" % (dbadge, dlabel, _unaged(dwhy)), width)
            out.append(_paint(plain_done, pal["dim_grey"], color))
    return out


def resolve_mode(args=None):
    """Resolve Mode for watch from flags, TTYs, and environment."""
    return term.choose_mode(
        plain=bool(getattr(args, "plain", False)),
        no_color=bool(getattr(args, "no_color", False)),
        force_color=bool(getattr(args, "force_color", False)),
        ascii_mode=bool(getattr(args, "ascii", False)),
        accessible=bool(getattr(args, "accessible", False)),
        no_input=bool(getattr(args, "no_input", False)),
        stdout_tty=sys.stdout.isatty(),
        stdin_tty=sys.stdin.isatty(),
        env=os.environ,
        accessible_env="AGENTIK_OBSERVER_ACCESSIBLE",
    )


def width():
    """The terminal's columns (honoring COLUMNS >= 40) on a TTY; 100 on a pipe."""
    cols_env = os.environ.get("COLUMNS", "").strip()
    if cols_env.isdigit() and int(cols_env) >= term.LEAST_WIDTH:
        return int(cols_env)
    if sys.stdout.isatty():
        cols = shutil.get_terminal_size((WIDTH, 24)).columns
        return cols if cols >= term.LEAST_WIDTH else term.LEAST_WIDTH
    return WIDTH


def color(mode=None):
    """Escapes on a TTY only, and never under NO_COLOR or TERM=dumb."""
    if isinstance(mode, term.Mode):
        return mode.color
    return resolve_mode().color


def _emit_frame(lines, previous, mode, run_state):
    """Write one frame: DEC Mode 2026 atomic redraw on TTY when redraw is on, else plain lines."""
    is_redraw = isinstance(mode, term.Mode) and mode.surface == term.SURFACE_SCREEN and mode.redraw
    if is_redraw:
        buf = []
        if not run_state.get("cursor_hidden"):
            buf.append(HIDE_CURSOR)
            run_state["cursor_hidden"] = True
        buf.append(SYNC_BEGIN)
        buf.append(CLEAR)
        buf.append("\n".join(lines) + "\n")
        buf.append(SYNC_END)
        sys.stdout.write("".join(buf))
        sys.stdout.flush()
        return
    if previous is not None:
        print()
    for line in lines:
        print(line)
    sys.stdout.flush()


def _done_at(s):
    """Newest activity or end epoch timestamp on a session dict; None when absent."""
    tx = s.get("agy_transcript") or {}
    meter = s.get("meter") or {}
    cands = [
        tx.get("turn_ended_at"),
        tx.get("canceled_at"),
        tx.get("at"),
        s.get("ended"),
        s.get("last_tool_at"),
        (s.get("turn_ended") or {}).get("at"),
        (s.get("activity") or {}).get("at"),
        meter.get("ts_at"),
        (s.get("transcript") or {}).get("at"),
        s.get("started"),
    ]
    rows = s.get("ledger_rows") or []
    if rows:
        cands.append(max(rows))
    valid = [t for t in cands if isinstance(t, (int, float))]
    return max(valid) if valid else None


def done_sessions(sessions, verdicts, now, horizon, limit=DONE_MAX):
    """Recently completed (`gone`) top-level sessions within `horizon`, newest first, capped at `limit`."""
    picked = []
    for s in sessions:
        if s.get("parent_cid") is not None or s.get("is_helper"):
            continue
        v = verdicts.get(s["sid"])
        if v is None or v.name != "gone":
            continue
        why = v.why or ""
        if (why.startswith("superseded by ")
                or why.startswith("no process")
                or why.startswith("no stamp within ")):
            continue
        at = _done_at(s)
        if at is None or now - at > horizon:
            continue
        picked.append((at, s["sid"], s))
    picked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [s for _at, _sid, s in picked[:limit]]


def heap_move(run):
    """The owner's move when watch's own heap has grown `HEAP_GROWTH` times since read `HEAP_BASE_READ`; else None.

    One `sys.getallocatedblocks()` a read, no child process. The first read at or
    past `HEAP_BASE_READ` sets `run["heap_base"]`; a later read at or past the
    multiple sets `run["heap_grown"]`, the largest factor seen, and the move
    stays for the rest of the run.
    """
    blocks = sys.getallocatedblocks()
    base = run.get("heap_base")
    if base is None:
        if run.get("reads", 1) >= HEAP_BASE_READ and blocks > 0:
            run["heap_base"] = blocks
    elif blocks >= HEAP_GROWTH * base:
        run["heap_grown"] = max(run.get("heap_grown") or 0.0, blocks / base)
    grown = run.get("heap_grown")
    if not grown:
        return None
    text = "watch  own heap grew %.1fx since read %d - restart: Ctrl-C, then the line below" % (grown, HEAP_BASE_READ)
    return {"rank": verdict.RANK["question"], "sid": None, "repo": "watch", "text": text, "paste": "agentik-observer watch"}


def maybe_refresh_usage(args, harness_root, now, run_state):
    """Spawn a non-blocking daemon refresh of stale `agy-usage.json` or `auggie-usage.json` (`> 180s`) during live `watch`."""
    live_mode = getattr(args, "ps", None) is None and (
        getattr(args, "ticks", None) is None
        or os.environ.get("AGENTIK_OBSERVER_REFRESH_USAGE") == "1"
    )
    if not live_mode or not harness_root or not os.path.isdir(harness_root):
        return False
    prev_thread = run_state.get("refresh_thread")
    if prev_thread is not None and prev_thread.is_alive():
        return False
    last_at = run_state.get("last_refresh_at")
    if last_at is not None and now - last_at < USAGE_REFRESH_TTL:
        return False
    usage = sources.agy_usage(harness_root, observer_root=roots.observer_root())
    aug = sources.auggie_usage(harness_root)
    agy_fresh = (usage is not None and usage.get("mtime") is not None and now - usage["mtime"] <= USAGE_REFRESH_TTL)
    aug_stale = (aug is not None and aug.get("mtime") is not None and now - aug["mtime"] > USAGE_REFRESH_TTL)
    if agy_fresh and not aug_stale:
        return False
    run_state["last_refresh_at"] = now

    def _bg():
        try:
            if not sources.refresh_agy_usage(harness_root):
                print("watch: usage refresh unavailable", file=sys.stderr)
        except (guard.GuardError, OSError) as exc:
            print(f"watch: usage refresh failed: {exc}", file=sys.stderr)

    thread = threading.Thread(target=_bg, daemon=True)
    run_state["refresh_thread"] = thread
    thread.start()
    return True


def tick(args, now, previous, run=None):
    """One read: the screen and the record's new lines.

    `run` holds the run's state the screen shows: `reads` (this read's number),
    `every` and `earlier` (the CHANGES lines of the earlier reads, newest first;
    this read's are put in front), and `hosts` (each sid of this read's sessions
    and of the previous read's, its host, for the `gone` lines' badges). Returns `(verdicts_by_sid, sightings,
    appended)`, `appended` being the lines added to the record; raises
    ReadFailed, `cli.UsageError`, `guard.GuardError` or OSError when the read or
    the append fails.
    """
    run = run if run is not None else {"reads": 1, "every": getattr(args, "every", 60), "earlier": []}
    root = roots.session_root()
    harness_root = roots.harness_root()
    if not cli._readable(root) and not cli._readable(harness_root):
        raise ReadFailed("the session state root is not readable: %s" % root)
    maybe_refresh_usage(args, harness_root, now, run)
    seen = cli.look(args, now)
    if seen is None:
        raise ReadFailed("the session state root is not readable: %s" % root)
    sessions, verdicts, meta = seen
    live = [s for s in sessions if verdicts[s["sid"]].name != "gone"]
    top_all, _all_kids, _all_counts = report.hierarchy(sessions, verdicts, all_sessions=sessions, show_all=True)
    top_live, _kids, _counts = report.hierarchy(live, verdicts, all_sessions=sessions)
    lines_by_sid = {s["sid"]: record.session_line(s, verdicts[s["sid"]], now) for s in top_all}
    sightings = record.sightings(live, verdicts, now)
    appended = changes(previous, (lines_by_sid, sightings), top_all, now)
    record.append(appended)
    moves = cli._moves(live, verdicts, now, copy_safe=True, spec=meta.get("spec"))
    res_data = meta.get("resources")
    you_moves = list(moves) + (resources.resource_moves(res_data) if res_data else [])
    grown = heap_move(run)  # the screen's alone: never the record nor headline.json
    if grown:
        you_moves.append(grown)
    # this read's sessions and the previous read's sids, the ones a `gone` line names; no more
    held_hosts = run.get("hosts") or {}
    run_hosts = {sid: held_hosts[sid] for sid in (previous[0] if previous else ()) if sid in held_hosts}
    for s in sessions:
        run_hosts[s["sid"]] = s.get("host", "claude")
    run["hosts"] = run_hosts
    failed = None
    try:  # after the append; its own error line, so the read still counts (slice 5 ruling 1b, F8)
        headline.write(headline.facts(top_live, verdicts, moves, now, "watch", headline.watch_fresh_s(run["every"])))
    except Exception as exc:
        failed = "watch: headline.json was not written: %s" % exc
    mode = run.get("mode") if isinstance(run.get("mode"), term.Mode) else resolve_mode(args)
    run["mode"] = mode
    # every key of `run` but the previous read's snapshot, so no read's snapshot holds the one before it
    shown = dict({k: v for k, v in run.items() if k != "snapshot"}, tools=sightings,
                 quotas=meta.get("quotas") or [], resources=res_data, all_sessions=sessions, hosts=dict(run_hosts),
                 mode=mode, unicode_ok=(not mode.ascii))
    done_rows = done_sessions(sessions, verdicts, now, verdict.config()["horizon"])
    run["snapshot"] = {
        "live": live, "verdicts": verdicts, "moves": you_moves,
        "appended": appended, "previous": previous, "now": now, "shown": shown,
        "done": done_rows,
    }
    lines = screen(live, verdicts, you_moves, appended, previous, now, shown, width(), color(mode), done=done_rows)
    _emit_frame(lines, previous, mode, run)
    if failed:  # after the screen, so a TTY's clear never wipes it (slice-5 review F1)
        sys.stdout.flush()
        print(failed, file=sys.stderr)
    names = report.names(live)
    uok = not mode.ascii
    run["earlier"] = (list(reversed(change_lines(appended, previous, names, now, len(top_live),
                                                 hosts=run_hosts, unicode_ok=uok)))
                      + list(run.get("earlier") or []))[:CHANGES_MAX]
    return lines_by_sid, sightings, appended


def redraw(snap, run_state=None):
    """Instant UI-only redraw from the cached tick snapshot without re-gathering."""
    shown = snap["shown"]
    mode = shown.get("mode") if isinstance(shown.get("mode"), term.Mode) else resolve_mode()
    lines = screen(snap["live"], snap["verdicts"], snap["moves"], snap["appended"],
                   snap["previous"], snap["now"], shown, width(), color(mode),
                   done=snap.get("done") or ())
    _emit_frame(lines, snap["previous"] or True, mode, run_state if run_state is not None else {})


def _read_tty_key(fd: int) -> str:
    """Read one ready key, including CSI/SS3 arrows. EOF ends the watch."""
    def byte() -> bytes:
        raw = os.read(fd, 1)
        if not raw:
            raise EOFError
        return raw

    raw = byte()
    if raw == b"\x1b" and select.select([fd], [], [], 0.02)[0]:
        nxt = byte()
        if nxt in (b"[", b"O") and select.select([fd], [], [], 0.02)[0]:
            return (raw + nxt + byte()).decode("ascii", "ignore")
    return raw.decode("utf-8", "ignore")


def run(args, read_key=None):
    """The loop: read, print, append, sleep/wait for keypress; until `--ticks` reads, `q`, or Ctrl-C."""
    mode = resolve_mode(args)
    try:
        start = cli.parse_now(args.now) if args.now is not None else None
    except cli.UsageError as exc:
        cli.refusal(label="usage", state=str(exc), fix="agentik-observer watch --help", args=args, mode=mode)
        return term.EXIT_USAGE
    use_tty = (read_key is None and getattr(args, "ticks", None) is None and mode.prompt)
    interactive = (read_key is not None) or use_tty
    view = ViewState(expanded_all=not getattr(args, "collapsed", False), interactive=interactive)
    previous, reads, now = None, 0, start
    run_state = {
        "reads": 1, "every": args.every, "earlier": [], "view": view,
        "interactive": interactive, "mode": mode, "cursor_hidden": False,
    }

    fd = None
    old_attrs = None
    try:
        if use_tty:
            try:
                fd = sys.stdin.fileno()
                old_attrs = termios.tcgetattr(fd)
                tty.setcbreak(fd)
            except (termios.error, OSError, ValueError):
                # A failed mode switch can still change terminal attributes.
                # Restore them before continuing without keyboard controls.
                if old_attrs is not None:
                    try:
                        termios.tcsetattr(fd, termios.TCSANOW, old_attrs)
                    except (termios.error, OSError) as exc:
                        print("watch: cannot restore terminal: %s" % exc, file=sys.stderr)
                        return term.EXIT_FAIL
                    old_attrs = None
                interactive = view.interactive = run_state["interactive"] = False
        while True:
            now = start + reads * args.every if start is not None else time.time()
            run_state["reads"] = reads + 1
            try:
                lines_by_sid, sightings, appended = tick(args, now, previous, run_state)
            except ReadFailed as exc:
                reads += 1
                if reads == 1:
                    cli.refusal(label="observer", state="the session state root is not readable",
                                why=str(exc), fix="agentik-observer doctor", args=args, mode=mode)
                    return term.EXIT_UNKNOWN
                print("watch: read %d failed: %s; next in %d s" % (reads, exc, args.every), file=sys.stderr)
            except (cli.UsageError, guard.GuardError, OSError) as exc:
                reads += 1
                if reads == 1:
                    usage = isinstance(exc, cli.UsageError)
                    fix = "agentik-observer watch --help" if usage else "agentik-observer doctor"
                    cli.refusal(label="watch", state=str(exc), fix=fix, args=args, mode=mode)
                    return term.EXIT_USAGE if usage else term.EXIT_FAIL
                print("watch: read %d failed: %s; next in %d s" % (reads, exc, args.every), file=sys.stderr)
            except Exception as exc:  # a later read never ends the loop (ruling 4)
                reads += 1
                if reads == 1:
                    raise
                print("watch: read %d failed: %s: %s; next in %d s" % (reads, type(exc).__name__, exc, args.every),
                      file=sys.stderr)
            else:
                reads += 1
                previous = (lines_by_sid, sightings)
            sys.stdout.flush()
            if args.ticks is not None and reads >= args.ticks:
                return 0
            if not interactive:
                sleep(args.every)
                continue
            deadline = time.monotonic() + args.every
            while True:
                remaining = max(0.0, deadline - time.monotonic())
                if read_key is not None:
                    key = read_key(remaining)
                    if key is None:
                        if remaining > 0 and not use_tty:
                            sleep(remaining)
                        break
                else:
                    if remaining <= 0:
                        break
                    try:
                        ready, _, _ = select.select([fd], [], [], remaining)
                        if not ready:
                            break
                        key = _read_tty_key(fd)
                    except (EOFError, OSError, ValueError):
                        return term.EXIT_OK
                snap = run_state.get("snapshot")
                if snap:
                    _t, _km, counts_map, _up, _grp, vis_parents, with_kids = visible_order(
                        snap["live"], snap["verdicts"],
                        all_sessions=snap["shown"].get("all_sessions"), show_done=view.show_done_children,
                    )
                    action = view.apply_key(key, vis_parents, with_kids, counts_map=counts_map)
                else:
                    action = "quit" if key in ("q", "Q") else ("refresh" if key in ("r", "R") else "none")
                if action == "quit":
                    return 0
                if action == "refresh":
                    break
                if action == "redraw" and snap:
                    redraw(snap, run_state=run_state)
    except KeyboardInterrupt:
        if run_state.get("cursor_hidden"):
            try:
                sys.stdout.write(SHOW_CURSOR)
                sys.stdout.flush()
            except OSError:
                pass
            run_state["cursor_hidden"] = False
        at = now if start is not None else time.time()
        print("watch: stopped at %s after %d read%s" % (verdict.hhmm(at), reads, "" if reads == 1 else "s"))
        return 0
    finally:
        # `finally:` restores cursor visibility and cbreak termios on normal exit, `q`, Ctrl-C, or exceptions (guard forbids `signal`).
        if run_state.get("cursor_hidden"):
            try:
                sys.stdout.write(SHOW_CURSOR)
                sys.stdout.flush()
            except OSError:
                pass
            run_state["cursor_hidden"] = False
        if fd is not None and old_attrs is not None:
            try:
                termios.tcsetattr(fd, termios.TCSADRAIN, old_attrs)
            except (termios.error, OSError):
                pass
