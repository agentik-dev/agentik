"""agentik_core.source_ids: which records the source files hold, told apart from the import.

`agentik work import-rows` drops a record its parsers cannot take, and a check that asks the
store what it holds never sees that. `read` is a second, simple reader: it shares no parser
with `state_db`, and lists each `history/rows/<key>/row.md`, each numbered row of `HANDOFF.md`
and each `n<id>` line of `NICE_TO_HAVE.md`, a malformed one too. `Check` compares that list
with what one run of `state_db.import_hq` read and stored, inside its transaction, and raises
`SourceMismatch` for a source that is not imported or an imported record with no source, so
nothing is written. `replay` runs import, export, restore and import again in throwaway
stores, each step's result compared with the source files. Python 3.9 floor, standard library.
"""
from __future__ import annotations

import contextlib
import datetime
import os
import re
import sqlite3
import stat
import tempfile
from collections import namedtuple

from . import state_db

HANDOFF, NICE, DONE = "HANDOFF.md", "NICE_TO_HAVE.md", "history/handoff-done.md"
# The first cell of a line with a `|`, with or without a pipe before it. It opens a record where
# its first letter or digit, after an `n` in the wish list, is a digit; a day opens none.
_FIRST_CELL = re.compile(r"^\s*(\|?)([^|]*)\|")
_OPENS = {"handoff": re.compile(r"[^0-9A-Za-z]*[0-9]"),
          "nice": re.compile(r"[^0-9A-Za-z]*[nN]?[^0-9A-Za-z]*[0-9]")}
_A_DAY = re.compile(r"\W*[0-9]{4}-[0-9]{2}-[0-9]{2}")
_DONE_CELL = re.compile(r"^\s*\|\s*`?done`?\s*\|(.*)$", re.I | re.M)
_DONE_WORDS = re.compile(r"(?:^|,\s+)(?:done|dropped|withdrawn)\b")   # of the text after the key
_DONE_SHA = re.compile(r"(?:^|,\s+)done\s+([0-9]{4}-[0-9]{2}-[0-9]{2})\s+[0-9a-f]{7,40}\b")
_DAY = re.compile(r"\b([0-9]{4})-([0-9]{2})-([0-9]{2})\b")

# The import's own words for what is a warning (`state_db._import_order`): the record is
# imported, and one of its cells is settled another way.
WARNINGS = {"handoff: the folder's level differs from the row's": "level_override",
            "handoff: the from cell names two or more open numbers": "unset_parent",
            "handoff: the from cell names a range of numbers": "unset_parent"}
WARNING_KINDS = ("level_override", "unset_parent", "store_only")
STEPS = ("import", "export", "restore", "import again")

# One record of the source files: its kind (`row`, `handoff`, `nice`, or `file` for a file that
# is there and cannot be read), its id as written, its file and its line (None for a whole file).
# `closed` is None for an open one, else the day the source gives its closure, or "".
# `level` is a wish-list line's second cell.
Source = namedtuple("Source", "kind id path line closed level")


class SourceMismatch(state_db.StateError):
    """The records the source files hold and the records imported are not the same."""

    code = "source_mismatch"

    def __init__(self, dropped: list, without_source: list, warnings: list, step: str = ""):
        self.dropped, self.without_source = dropped, without_source
        self.warnings, self.step = warnings, step
        said = []
        for found, what in ((dropped, "in the source files and not imported"),
                            (without_source, "imported with no source")):
            if found:
                said.append("%d %s: %s" % (len(found), what, "; ".join(
                    "%s (%s)" % (d["place"], ", ".join(x for x in (d["id"], d["why"]) if x))
                    for d in found)))
        super().__init__("refused%s: %s; nothing written" % (
            " at the replay's step `%s`" % step if step else "", ". ".join(said)))

    def as_json(self) -> dict:
        out = {"dropped": self.dropped, "without_source": self.without_source,
               "warnings": self.warnings, "warning_counts": count_warnings(self.warnings)}
        return dict(out, step=self.step) if self.step else out


def place(s: Source) -> str:
    return s.path if s.line is None else "%s:%d" % (s.path, s.line)


def _printable(text: str) -> str:
    return "".join(c if c.isprintable() else c.encode("unicode_escape", "surrogatepass").decode()
                   for c in text)


def _found(s: Source, why: str = "") -> dict:
    return {"kind": s.kind, "id": _printable(s.id), "place": _printable(place(s)), "why": why}


def _text(root: str, rel: str):
    """A file's text, None where nothing has its name, False where it cannot be read."""
    path = os.path.join(root, rel)
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            return False
        with open(path, "rb") as fh:
            return fh.read().decode("utf-8", "replace")
    except OSError:
        return False if _named(path) else None


def _named(path: str) -> bool:
    """Whether the folder has the name, a broken link's too; so says a folder that hides it."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        pass
    return True


def _closing_day(text: str, at: int = 0) -> str:
    """The first date of `text` from `at` on, "" where there is none or it is no day of the
    calendar: a later date is not read in its place (W38)."""
    m = _DAY.search(text, at)
    try:
        return datetime.date(*map(int, m.groups())).isoformat() if m else ""
    except ValueError:
        return ""


def _closed_lines(text: str) -> dict:
    """Each key a line of `handoff-done.md` opens, alone or after a number, to its day or ""."""
    out = {}
    for ln in text.split("\n"):
        words = ln.split()
        if words[:1] == ["-"]:
            words = words[1:]
        if len(words) > 1 and re.fullmatch(r"[0-9]+[a-z]?", words[0]):
            words = words[1:]
        if len(words) > 1 and words[0][-1] in ":,":
            said = ln.split(words[0], 1)[1].strip()
            shas = _DONE_SHA.findall(said)      # its day is the closure's, whatever word follows
            ends = [m.end() for m in _DONE_WORDS.finditer(said)]
            out[words[0][:-1]] = _closing_day(shas[-1]) if shas else (
                _closing_day(said, ends[-1]) if ends else "")
    return out


def _lines(kind: str, rel: str, text: str, closes: dict) -> list:
    """The records of a file of tables, wherever in it they are: one a line."""
    out = []
    for number, ln in enumerate(text.split("\n"), 1):
        m = _FIRST_CELL.match(ln)
        first = m.group(2).strip() if m else ""
        if not _OPENS[kind].match(first) or _A_DAY.match(first):
            continue
        if not m.group(1) and len(first.split()) != 1:
            continue                                        # prose that holds a `|`
        level = ln[m.end():].split("|")[0].strip()
        out.append(Source(kind, first, rel, number,
                          closes.get("handoff-" + first) if kind == "handoff" else None, level))
    return out


def read(root: str) -> list:
    """Every record of the source files under `root`, the malformed ones among them: a list of
    `Source`, in file order. A line that repeats an id is a record of its own."""
    out = []
    closes = _closed_lines(_text(root, DONE) or "")
    rows = os.path.join(root, "history", "rows")
    for key in sorted(os.listdir(rows)) if os.path.isdir(rows) else []:
        rel = "history/rows/%s/row.md" % key
        if not _named(os.path.join(root, rel)):
            continue
        m = _DONE_CELL.search(_text(root, rel) or "")
        cell = m.group(1).strip(" \t\r|`") if m else ""
        closed = _closing_day(cell) if cell else closes.get(key)
        out.append(Source("row", key, rel, None, closed, None))
    for kind, rel in (("handoff", HANDOFF), ("nice", NICE)):
        text = _text(root, rel)
        if text is False:
            out.append(Source("file", rel, rel, None, None, None))
        elif text is not None:
            out += _lines(kind, rel, text, closes)
    return out


def count_sources(sources) -> dict:
    return {kind: sum(s.kind == kind for s in sources) for kind in ("row", "handoff", "nice")}


def count_warnings(warnings: list) -> dict:
    return {kind: sum(w["kind"] == kind for w in warnings) for kind in WARNING_KINDS}


def _compare(sources: list, got: dict, why: dict) -> tuple:
    """(dropped, without source) of `sources` against `got`, a set of ids for each kind. An id
    is imported once, so a second source of one id is dropped."""
    dropped, first = [], {}
    for s in sources:
        seen = first.setdefault((s.kind, s.id), s)
        if seen is not s:
            dropped.append(_found(s, "the id is at line %d already" % seen.line))
        elif s.id not in got.get(s.kind, ()):
            dropped.append(_found(s, why.get(place(s), "")))
    extra = [_found(Source(kind, i, "the import" if kind != "row" else "history/rows/%s/row.md" % i,
                           None, None, None))
             for kind in ("row", "handoff", "nice")
             for i in sorted(got.get(kind, ())) if (kind, i) not in first]
    return dropped, extra


class Check:
    """What `state_db.import_hq` calls inside its transaction, once all is written. The ids
    `import_hq` gives are those this run read; each counts where the store holds it as well, so
    neither a row an earlier run left nor one read and never stored passes."""

    def __init__(self, root: str):
        self.root = root
        self.sources, self.warnings = [], []

    def __call__(self, conn, run_id: int, repo: str, rows, numbers, nice) -> None:
        self.sources = read(self.root)
        items = conn.execute("SELECT key, number, position, has_row_file, status FROM work_items "
                             "WHERE records_repo = ?", (repo,)).fetchall()
        findings = conn.execute("SELECT ext_id, status FROM findings WHERE records_repo = ?",
                                (repo,)).fetchall()
        got = {"row": set(rows) & {i[0] for i in items if i[3]},
               "handoff": {str(n) for n in numbers} & {str(i[1]) for i in items
                                                       if i[2] is not None},
               "nice": set(nice) & {f[0] for f in findings}}
        issues = conn.execute("SELECT kind, path, detail FROM import_issues WHERE run_id = ? "
                              "ORDER BY id", (run_id,)).fetchall()
        self.warnings = [{"kind": WARNINGS[kind], "place": _printable(path),
                          "detail": _printable(detail)}
                         for kind, path, detail in issues if kind in WARNINGS]
        dropped, extra = _compare(self.sources, got, {path: kind for kind, path, _d in issues
                                                      if kind not in WARNINGS})
        known = {(s.kind, s.id) for s in self.sources}
        alone = [i[0] for i in items if i[4] == "open" and not (
            ("row", i[0]) in known or ("handoff", i[0][len("handoff-"):]) in known)]
        alone += [f[0] for f in findings if f[1] in ("open", "parked")
                  and ("nice", f[0]) not in known]
        self.warnings += [{"kind": "store_only", "place": "the store", "detail": _printable(k)}
                          for k in sorted(alone)]
        if dropped or extra:
            raise SourceMismatch(dropped, extra, self.warnings)

    def as_json(self) -> dict:
        """The answer of a run that passed: every source is imported, so the counts are one."""
        counts = count_sources(self.sources)
        return {"sources": counts, "imported": dict(counts), "warnings": self.warnings,
                "warning_counts": count_warnings(self.warnings)}


@contextlib.contextmanager
def throwaway_copy(db_path: str):
    """The path of a copy of the store at `db_path` in a temporary folder, or of no store where
    there is none: what is done to it is done to nothing that stands."""
    with tempfile.TemporaryDirectory(prefix="agentik-work-import-") as folder:
        path = os.path.join(folder, "state.db")
        if os.path.lexists(db_path):
            with contextlib.closing(state_db.open(db_path, readonly=True)) as conn, \
                    contextlib.closing(sqlite3.connect(path)) as copy:
                conn.backup(copy)
        yield path


def _expected(sources: list, in_window) -> tuple:
    """(the sources a snapshot holds by its own rule, the rest): an open item, one closed in the
    window, a wish-list line of S3."""
    held, rest = [], []
    for s in sources:
        fits = s.level == "S3" if s.kind == "nice" else (
            s.closed is None or not s.closed or in_window(None, s.closed))
        (held if fits else rest).append(s)
    return held, rest


def _compare_records(step: str, sources: list, expected: list, items: list, findings: list,
                     warnings: list) -> None:
    """Raise where the items and findings of one step are not `expected`. An item stands for its
    row's folder, and for the number it has in the build order or its key `handoff-<n>` gives."""
    keys = {i["key"] for i in items}
    rows = {s.id for s in sources if s.kind == "row"}
    loose = {"handoff-" + s.id: s.id for s in sources if s.kind == "handoff"}
    got = {"row": {k for k in keys if k in rows or k not in loose},
           "handoff": {loose[k] for k in keys if k in loose} | {
               str(i["number"]) for i in items if i.get("position") is not None},
           "nice": {f["ext_id"] for f in findings}}
    dropped, extra = _compare(expected, got, {})
    known = {(s.kind, s.id) for s in sources}
    extra = [e for e in extra if (e["kind"], e["id"]) not in known]
    if dropped or extra:
        raise SourceMismatch(dropped, extra, warnings, step)


def replay(root: str, now: float, *, records_repo: str, identity, snapshot_to_write, in_window,
           claim: bool = False) -> dict:
    """Import `root` into an empty store, export it, restore the snapshot into a second empty
    store and import `root` there again, all in a temporary folder. Each step's result is
    compared with the source files, so a record one step drops is not hidden by the next.
    `SourceMismatch` names the step. `snapshot_to_write` and `in_window(closed_at, done_date)`
    are `work_cli`'s export and its closure window at `now`, handed in, since it imports this
    module."""
    def run(conn, step):
        check = Check(root)
        try:
            counts = state_db.import_hq(conn, root, now, records_repo=records_repo,
                                        identity=identity, claim=claim, check=check)
        except SourceMismatch as exc:
            raise SourceMismatch(exc.dropped, exc.without_source, exc.warnings, step) from None
        return check, counts

    with tempfile.TemporaryDirectory(prefix="agentik-work-replay-") as folder:
        with contextlib.closing(state_db.open(os.path.join(folder, "first.db"), create=True)) as conn:
            check, counts = run(conn, STEPS[0])
            data = snapshot_to_write(conn, folder, now, identity=identity)[0]
        snapshot = state_db._read_snapshot(data)
        expected, rest = _expected(check.sources, in_window)
        _compare_records(STEPS[1], check.sources, expected,
                         snapshot["work_items"] + snapshot["closed_tombstones"],
                         snapshot["findings"], check.warnings)
        with contextlib.closing(state_db.open(os.path.join(folder, "second.db"), create=True)) as conn:
            state_db.import_snapshot(conn, snapshot, now, records_repo=records_repo,
                                     identity=identity, claim=claim, in_window=in_window)
            _compare_records(STEPS[2], check.sources, expected,
                             [dict(zip(("key", "number", "position"), row)) for row in conn.execute(
                                 "SELECT key, number, position FROM work_items")],
                             [{"ext_id": e} for (e,) in conn.execute("SELECT ext_id FROM findings")],
                             check.warnings)
            check, _counts = run(conn, STEPS[3])
    return dict(check.as_json(), counts=counts, steps=list(STEPS),
                not_in_a_snapshot=[_printable(place(s)) for s in rest])
