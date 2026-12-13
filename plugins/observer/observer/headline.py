"""The band's facts: `<state>/headline.json` (band-r1 sections 1, 2 and 5; slice 5 ruling 1).

`watch` writes it after each read's record append and `report` on every run;
`status` writes nothing. The band above each session's prompt, a Mod in the
plugin, reads only this file, so it runs nothing and takes no model turn.

The file holds six keys: `v` (1), `at` (the read's time, epoch seconds),
`fresh_s` (`watch`: max(180, 3 x its every); `report`: 300, or max(300, the
fresh_s on disk) while the file on disk is still fresh, whoever wrote it, so a
report never makes a running watch look stale), `writer` (`watch` or `report`), `line` (`report.band_line`,
the text after `Observer: `, cut at 160) and `waits` (true when a move ranks
stuck, limited, waiting on you or question). The one write goes through the
guard's write, which moves a temporary file over the old one: no half file.
"""
import json
import math
import os

from observer import guard, report, roots, verdict as verdicts

NAME = "headline.json"
VERSION = 1
KEYS = ("v", "at", "fresh_s", "writer", "line", "waits")
LINE_CUT = 160
REPORT_FRESH_S = 300
WATCH_FRESH_MIN = 180
FUTURE_S = 60  # an `at` further ahead than this is unreadable to the band (F6)


def path():
    """`headline.json` in the observer's own root, resolved as `roots.resolve_observer`."""
    return os.path.join(roots.resolve_observer()[0], NAME)


def watch_fresh_s(every):
    """`watch`'s freshness: max(180, 3 x `--every`)."""
    return max(WATCH_FRESH_MIN, 3 * int(every))


def waits(moves):
    """True when a move ranks stuck, limited, waiting on you or question."""
    return any(m.get("rank") in verdicts.RANK.values() for m in moves)


def facts(sessions, verdict_by_sid, moves, now, writer, fresh_s):
    """The six keys, as a dict; pure."""
    return {"v": VERSION, "at": int(now), "fresh_s": int(fresh_s), "writer": writer,
            "line": verdicts.cut(report.band_line(sessions, verdict_by_sid, moves), LINE_CUT),
            "waits": waits(moves)}


def read():
    """The file on disk as a dict, or None when it is absent or not a JSON object."""
    try:
        with open(path(), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError, RecursionError):  # RecursionError: valid JSON nested past the parser
        return None
    return data if isinstance(data, dict) else None


def _finite(value):
    """`value` as a float when it is a finite JSON number, else None: `1e400`, `null`, a string, a bool (F3)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except OverflowError:
        return None
    return value if math.isfinite(value) else None


def report_fresh_s(now):
    """`report`'s freshness: 300, or max(300, the fresh_s on disk) while that file is fresh, whoever wrote it.

    band-r1 F1; slice-5 review F2: a report keeps a report's kept fresh_s too.
    """
    on_disk = read() or {}
    at, fresh = _finite(on_disk.get("at")), _finite(on_disk.get("fresh_s"))
    if at is not None and fresh is not None:
        age = now - at
        if -FUTURE_S <= age < fresh:
            return max(REPORT_FRESH_S, int(fresh))
    return REPORT_FRESH_S


def write(facts):
    """Write the facts to `headline.json`, atomically, through the guard."""
    guard.write(path(), json.dumps(facts, sort_keys=True) + "\n")
