"""`rows` (agentik-hq design/16 section 4 items 5 to 7, packets rw2 and rw2b): each build
row's stage, read from its record folder and from git, and each open ask in the `sessions`
folder beside DIR (op3a); `rows check` holds every row's records against git; `rows close`
writes a pushed row's `done` cell and its done line.

    decisions rows [check] [--json] [--root DIR] [REPO...]
    decisions rows --json --closed [--root DIR] [REPO...]
    decisions rows --handbacks | --lines [--root DIR] [REPO...]
    decisions rows close ROW [--withdrawn WHY] [--root DIR] [--repo DIR] [--dry-run] [-y]

DIR holds one folder a row, a folder holding `row.md`; the default is `history/rows` under
the working directory's git top, and DIR's git top is the home. A row's repo cell names the
home (`hq` or its short name), a REPO named by its short name, or, with none named, the
folder beside the home called `agentik-<cell>` or `<cell>`. The read and `check` write
nothing and fetch nothing: git is read through `backlog.Git`, `status` with
`--no-optional-locks`. `close` writes row.md and the home's done file, both or neither, and
runs no `git add` and no commit. Exit 0 with the rows shown, contradictions included; `rows
check` exits 1 when a row is stale; 2 for usage or no DIR, with `--json` an error object on
stdout, and for a close refused, declined or that cannot ask.
"""

import json
import os
import posixpath
import re
import shlex
import shutil
import subprocess
import sys
from typing import Final, Iterator, Optional, TypedDict

from agentik_term import term

from . import common
from .backlog import (CELL_LEVEL, DATE_WORD, DONE_FILE, HANDOFF, HEADING, HOME_CELL, LEVEL,
                      NICE, ROW_CELL, SHA_WORD, Git, build_order, building_red, done_red,
                      gathered, most_urgent, nice_items, short_name)
from .output import is_tty, term_of
from .common import (RECORDS_KEY, Refusal, bounded, commit_texts, git_memo, git_top, held, read_text,
                     records_answer, records_of)
from .doctor import session_state
from .speak import CONTROL, ESCAPE

__all__ = ["cmd_rows", "table", "asked", "KEYS", "SCHEMA"]

SCHEMA = "agentik.rows/1"
ROOT = os.path.join("history", "rows")
ROW, BRIEF, MERGE = "row.md", "brief.md", "merge.txt"
BUILD = re.compile(r"^build-([0-9]+)\.md$")
REVIEW = re.compile(r"^review-([0-9]+)\.md$")
GATE_EXIT = re.compile(r"^(\S+) exit (-?[0-9]+)\b")
GATE_RUNNING = re.compile(r"^(\S+) running\b")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
FROM_HANDOFF = re.compile(r"^HANDOFF ([0-9]+)\b")
FROM_NICE = re.compile(r"^(\S+) (n[0-9]+(?:, ?n[0-9]+)*)\b")
PHASE_2 = "phase 2"
# Review 1 F4: R3's four stages, read by a cell's opening words.
STAGE = re.compile(r"^(first build|fix of review [0-9]+|phase 2|cut)(?![\w-])")
GATE_STATUS = "agentik session gate status"
# bs1a G2: the gate's job id (agentik-session gate.py `ID`) and a load flake's word
JOB_ID = re.compile(r"^[0-9]{8}-[0-9]{6}-[1-9][0-9]{0,11}\Z")
FLAKE = "load"
# bs1a G4: a stamp's paths and each one's bound, (lines added, lines removed); review 1 R2:
# a pair is exact, as many added as removed, at least 1 and at most the bound; NICE's is at
# most 0 added, None no bound on removed; a record under HISTORY passes too (dc1 R1)
STAMP_BOUND = {"plugin/.claude-plugin/plugin.json": (1, 1), "README.md": (1, 1),
               "design/readme/source.md": (1, 1), "design/readme/rendered.sha256": (2, 2),
               NICE: (0, None)}
# dc1 R1: each changed line pair on a stamp path differs in a version token alone, the line
# with every VERSION masked equal on both sides; fix of review 1, F1: on the Status line the
# stamp rewrites in the README and its source (STATUS opening both sides), ISO dates and
# integers are masked too, and RENDERED, a hash file, may change whole
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?")
RENDERED = "design/readme/rendered.sha256"
STATUS_PATHS = ("README.md", "design/readme/source.md")
STATUS = "Status: "
ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
INTEGER = re.compile(r"[0-9]+")
MASK = "\0version"
# dc1 R1: a stamp path is modified in place with its mode kept; a `history/` path passes as
# a record alone, a regular `.md` file
KEPT = "M"
RECORD_MODES = ("100644", "000000")
RECORD_SUFFIX = ".md"
# dc1 R2: a malformed `dirty.start` is shown as JSON, cut at this many characters
MALFORMED_CHARS = 24
# dc5 R2: the landing's commits close with this trailer (design/19 item 9).
GATE_LAND = re.compile(r"^Gate-Land: [0-9a-f]{7,64}$")
# review 1 C1: a commit whose paths all lie here is a record's, and keeps the word
HISTORY = "history/"
UNREADABLE = "unreadable"
# st1: row.md's item and a row's key, `<repo>/<N.K>` tokens, data for the spec tool alone
STATEMENTS: Final = "statements"
# R6: a row's keys, in this order; rw2b R8 adds `cut`, op3a A4 `asks`, st1 R2 STATEMENTS.
KEYS = ("row", "repo", "level", "from", "depends_on", "waits", "state", "stale", "branch",
        "worktree", "tip", "dirty", "past", "record", "head", "gate", "ruling", "owed", "next",
        "cut", "asks", STATEMENTS)
# st1 R1: a token of the STATEMENTS item, `<repo>/<N.K>`, the repo as NAME reads it
STATEMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[0-9]+\.[0-9]+\Z")
# op3a A1, A2: the asks' folder beside DIR, an ask's file name, and the skipped group of an
# ask that is not text.
SESSIONS = "sessions"
ASK_NAME = re.compile(r"^DESK-.*\.md\Z", re.DOTALL)
UNREADABLE_ASK = "unreadable ask"
# rw2b R8: a charter's name, `<date>-<n>.md` or `<date>-<n>-<chain>.md`, under SITTINGS.
CHARTER = re.compile(r"^([0-9]{4}-[0-9]{2}-[0-9]{2})-([0-9]+)(?:-[A-Za-z0-9][A-Za-z0-9._-]*)?"
                     r"\.md$")
SITTINGS = "history/sittings/"
SHOWN, LISTED, ACT_CAP = 3, 50, 100
# rw2b R1 and R7: the close's options, its question and its answers.
CLOSE_FLAGS = ("withdrawn", "repo", "dry_run", "yes")
QUESTION = "Write this? y for yes, n or Enter for no. "
YES = ("y", "yes")
CLOSED_CAP = 80
# ux7 R1: a pushed row with no box open names the close in place of the cell to type
CLOSE_NEXT = "agentik decisions rows close %s"
# ux7 R2: an owed box's text in `next:`, cut to end `...` past this many characters
BOX_CAP = 60
# bs1b H1: a hand-back's block, its line and the heading its findings sit under
BLOCK_BYTES = 1536
LINE_CHARS = 160
FINDINGS = re.compile(r"^##\s+findings", re.IGNORECASE)
# bs1b fix G2: a code fence's opening run
FENCE = re.compile(r"^(`{3,}|~{3,})")
# bs1b fix G3 (F6): a bold title's span opens with a finding's id, as F2, N1 or R2-F4
FINDING_ID = re.compile(r"^\*\*(?:[A-Z]+[0-9]*-)*[A-Z]+[0-9]+(?![A-Za-z0-9])")
# bs1b H3: the one probe a call, for a train's `--push`
TRAIN_TOOL = "agentik-session"
PROBE_TIMEOUT = 10
PUSH_INSTALL = " --push --install"
# bs1b fix G1: the usage's own `[--push]`, and the option line that may say it is refused
TAKES_PUSH = re.compile(r"\[--push\]")
PUSH_OPTION = re.compile(r"^--push(?![A-Za-z0-9-])")
# Review 1 F1: the re-read and the write hold this lock in DIR, CLOSE_WAIT seconds at most.
CLOSE_LOCK, CLOSE_WAIT = ".rows-close.lock", 5.0
# Review 1 F2: what a WHY may not hold: the C0 and C1 controls and DEL (every
# `str.splitlines` break but two: LF, CR, VT, FF, FS, GS, RS, NEL), U+2028 and U+2029, and
# the zero-width and direction characters U+061C, U+180E, U+200B to U+200F, U+202A to U+202E,
# U+2060 to U+2064, U+2066 to U+206F and U+FEFF.
WHY_BAD = re.compile("[\x00-\x1f\x7f-\x9f\u061c\u180e\u200b-\u200f\u2028-\u202e"
                     "\u2060-\u2064\u2066-\u206f\ufeff]")


class Gate(TypedDict):
    id: str
    exit: Optional[int]


class Build(TypedDict):
    n: int
    file: str
    stage: str
    head: Optional[str]
    gate: Optional[Gate]


class Review(TypedDict):
    n: int
    file: str
    base: Optional[str]
    end: Optional[str]
    blocks: str
    ruling: Optional[str]


class Done(TypedDict):
    state: str
    date: Optional[str]
    sha: Optional[str]


class RowRecords(TypedDict):
    cells: dict[str, str]
    statements: list[str]
    refused: list[str]
    builds: list[Build]
    reviews: list[Review]
    owed: int
    owed_first: Optional[str]
    merge: bool
    done: Done
    depends_on: list[str]


class RowsRefusal(Refusal):
    """A refusal with R6's code and remedy, for the `--json` error object."""

    def __init__(self, code, message, remedy):
        Refusal.__init__(self, message)
        self.code, self.remedy = code, remedy


def bare(cell):
    """R3: a cell less its backticks, stripped."""
    return cell.replace("`", "").strip()


def table_rows(lines: list[str]) -> Iterator[tuple[int, list[str]]]:
    """(index, cells) of each body row of the first `| item | value |` table in `lines`,
    each cell less its backticks; rw2b R5 finds the `done` row by it."""
    inside = False
    for index, line in enumerate(lines):
        s = line.strip()
        if not s.startswith("|"):
            if inside:
                return
            continue
        body = s[1:-1] if s.endswith("|") and not s.endswith("\\|") else s[1:]
        cells = [bare(c) for c in ROW_CELL.split(body)]
        if not inside:
            inside = [c.lower() for c in cells[:2]] == ["item", "value"]
            continue
        if all(re.match(r"^:?-+:?$", c) for c in cells):
            continue
        yield index, cells


def table(text: str) -> dict[str, str]:
    """R3: {item: value} of the first `| item | value |` table, each value less its backticks."""
    found: dict[str, str] = {}
    for _index, cells in table_rows(text.splitlines()):
        # review 1 F5: the value is the second cell, whatever columns follow
        found.setdefault(cells[0].lower(), cells[1] if len(cells) > 1 else "")
    return found


def first(value):
    """The opening word of a cell, less one trailing `,`, `.`, `;` or `:`."""
    words = value.split()
    return words[0].rstrip(",.;:") if words else ""


def slice_of(value):
    """hq n23: a slice cell's range, its opening word or, after a repo name
    (`commons a..b`), its second; else the opening word as `first` reads it."""
    words = [w.rstrip(",.;:") for w in value.split()[:2]]
    return next((w for w in words if ".." in w), first(value))


def sha_of(value):
    word = first(value)
    return word if SHA_WORD.match(word) else None


def stage_of(value):
    """Review 1 F4: the stage by its opening words, else the cell as written."""
    m = STAGE.match(value)
    return m.group(1) if m else value


def gate_of(value: str) -> Optional[Gate]:
    """R6: {id, exit} of `<id> exit <code>`, exit null for `<id> running`, else None."""
    m = GATE_EXIT.match(value)
    if m:
        return {"id": m.group(1), "exit": int(m.group(2))}
    m = GATE_RUNNING.match(value)
    if m and not value.startswith("none:"):
        return {"id": m.group(1), "exit": None}
    return None


def job_of(job, env):
    """bs1a G1: the gate job's `result.json` as an object; None where it is absent, does not
    parse or is not an object."""
    path = os.path.join(session_state(env), "gate", job, "result.json")
    try:
        with open(path, encoding="utf-8") as handle:
            got = json.load(handle)
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def gate_read(gate, env):
    """rg1, bs1a G1 and G2: (gate, result) of the newest build's cell, its job's result read
    once whatever the cell says. A running cell takes the result's int `exit`; an exit cell
    keeps its own. A running cell's load flake is decided by its rerun, one link only: the
    gate becomes the rerun's, its exit the rerun's int `exit` else null, unless the rerun's
    result is itself a load flake, which keeps the first's."""
    if not gate:
        return gate, None
    got = job_of(gate["id"], env)
    if gate["exit"] is not None or got is None:
        return gate, got
    rerun = got.get("rerun")
    if got.get("flake") == FLAKE and isinstance(rerun, str) and JOB_ID.match(rerun):
        again = job_of(rerun, env)
        if again is None or again.get("flake") != FLAKE:
            code = again.get("exit") if again else None
            return {"id": rerun, "exit": code if type(code) is int else None}, again
    code = got.get("exit")
    return (dict(gate, exit=code) if type(code) is int else gate), got


def ruling_of(value):
    """The ruling's word: None when empty, else its opening word (`closed`, `fix`, ...)."""
    return first(value).lower() or None


def done_of(value: str) -> Done:
    """R3: open, withdrawn, or closed with the date and sha when they are its first two words."""
    words = value.split()
    if not words:
        return {"state": "open", "date": None, "sha": None}
    if words[0].lower().rstrip(",.;:") == "withdrawn":
        return {"state": "withdrawn", "date": None, "sha": None}
    date = words[0] if DATE_WORD.match(words[0]) else None
    sha = first(words[1]) if date and len(words) > 1 else None
    return {"state": "closed", "date": date, "sha": sha if sha and SHA_WORD.match(sha) else None}


def names_of(value):
    """`depends_on`'s row names; `none` is none. Prose after `(` or `;` is no name."""
    head = re.split(r"[(;]", value, 1)[0]
    words = [w.rstrip(".") for w in re.split(r"[,\s]+", head)]
    return [w for w in words if w and w.lower() not in ("none", "and") and NAME.match(w)]


def owed_of(text):
    """R3: each `- [ ]` under `## Owed` is one owed; ux7 R2: each one's text, in order."""
    boxes, inside = [], False
    for line in text.splitlines():
        m = HEADING.match(line)
        if m:
            inside = len(m.group(1)) == 2 and m.group(2).strip() == "Owed"
            continue
        if inside and line.startswith("- [ ]"):
            boxes.append(line[len("- [ ]"):].strip())
    return boxes


def tokens_of(value: str) -> tuple[list[str], list[str]]:
    """st1 R1: (read, refused) tokens of the STATEMENTS item, each in the cell's order and
    a repeat kept; an empty cell and `none` hold none."""
    if not value.strip() or value.strip().lower() == "none":
        return [], []
    tokens = [token.strip() for token in value.split(",")]
    return ([t for t in tokens if STATEMENT.match(t)],
            [t for t in tokens if not STATEMENT.match(t)])


def records(folder: str) -> RowRecords:
    """The row's records: row.md's cells, its builds and reviews by number, merge.txt."""
    text = read_text(os.path.join(folder, ROW))
    cells = table(text)
    builds: list[Build] = []
    reviews: list[Review] = []
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        build, review = BUILD.match(name), REVIEW.match(name)
        if build and os.path.isfile(path):
            t = table(read_text(path))
            builds.append({"n": int(build.group(1)), "file": name, "stage": stage_of(t.get("stage", "")),
                           "head": sha_of(t.get("head", "")), "gate": gate_of(t.get("gate", ""))})
        elif review and os.path.isfile(path):
            t = table(read_text(path))
            span = slice_of(t.get("slice", "")).split("..")
            ends = [e if SHA_WORD.match(e) else None for e in span] if len(span) == 2 else [None] * 2
            reviews.append({"n": int(review.group(1)), "file": name, "base": ends[0],
                            "end": ends[1], "blocks": t.get("blocks", ""),
                            "ruling": ruling_of(t.get("ruling", ""))})
    builds.sort(key=lambda b: b["n"])
    reviews.sort(key=lambda r: r["n"])
    boxes = owed_of(text)
    read, refused = tokens_of(cells.get(STATEMENTS, ""))
    return {"cells": cells, STATEMENTS: read, "refused": refused, "builds": builds,
            "reviews": reviews, "owed": len(boxes),
            "owed_first": boxes[0] if boxes else None,
            "merge": os.path.isfile(os.path.join(folder, MERGE)),
            "done": done_of(cells.get("done", "")), "depends_on": names_of(cells.get("depends_on", ""))}


class Repos(object):
    """R4: a repo cell's checkout, or why its rows are skipped; one `Git` a checkout."""

    def __init__(self, home, named, records=None):
        self.home, self.gits = home, {}
        self.records = home if records is None else records  # rr4: HANDOFF.md's folder
        self.named = None
        if named:
            self.named = {}
            for repo in named:
                real = os.path.realpath(repo)
                self.named.setdefault(short_name(real), real)

    def where(self, cell):
        cell = first(cell)
        if cell in (HOME_CELL, short_name(self.home)):
            path = self.home
        elif not cell:
            return None, "absent"
        elif self.named is not None:
            path = self.named.get(cell)
            if path is None:
                return None, "not named"
        else:
            parent = os.path.dirname(self.home)
            path = next((p for p in (os.path.join(parent, "agentik-" + cell),
                                     os.path.join(parent, cell)) if os.path.isdir(p)), None)
            if path is None:
                return None, "absent"
        if not os.path.isdir(path):
            return None, "absent"
        top = git_top(path)
        if not top or os.path.realpath(top) != os.path.realpath(path):
            return None, "no checkout"
        git = self.git(path)
        if git.tip("main") is None:
            return None, "no main"
        return path, None

    def git(self, path):
        if path not in self.gits:
            self.gits[path] = Git(path)
        return self.gits[path]


def ancestor(git, sha, ref):
    """True when the commit `sha` names is `ref` or an ancestor of it."""
    full = git.commit(sha) if sha else None
    return bool(full and ref and git.run("merge-base", "--is-ancestor", full, ref) is not None)


def worktree_of(git, branch):
    """The path of the worktree that has `branch` checked out, or None."""
    path = None
    for line in (git.run("worktree", "list", "--porcelain") or "").splitlines():
        if line.startswith("worktree "):
            path = line[len("worktree "):]
        elif line == "branch refs/heads/" + branch:
            return path
    return None


def dirty_of(path):
    """The worktree's changed and untracked paths, read without the index lock."""
    out = Git(path).run("--no-optional-locks", "status", "--porcelain")
    return None if out is None else len([line for line in out.splitlines() if line.strip()])


def paths_of(path):
    """rw2b R8: the paths `dirty_of` counts, as git prints them, LISTED at most; porcelain v2,
    whose lines open with no space for `Git.run`'s strip to take."""
    out = Git(path).run("--no-optional-locks", "status", "--porcelain=v2")
    if out is None:
        return None
    found = []
    for line in out.splitlines():
        kind = line[:2]
        if kind == "1 ":
            parts = line.split(" ", 8)
        elif kind == "2 ":
            parts = line.split(" ", 9)
            parts[-1] = parts[-1].split("\t", 1)[0]
        elif kind == "u ":
            parts = line.split(" ", 10)
        elif kind in ("? ", "! "):
            parts = [line[2:]]
        else:
            continue
        found.append(parts[-1])
    return found[:LISTED]


def section_of(text, title):
    """rw2b R8: the lines under the `## <title>` heading up to the next heading, or None."""
    lines, inside, found = [], False, False
    for line in text.splitlines():
        m = HEADING.match(line)
        if m:
            inside = len(m.group(1)) == 2 and m.group(2).strip() == title
            found = found or inside
            continue
        if inside:
            lines.append(line)
    return lines if found else None


def charter_of(git, base, tip):
    """rw2b R8: the newest charter the branch added or changed since `base`, by date and then
    by its number, or None."""
    if not base or not tip:
        return None
    out = git.run("diff", "--name-only", "--diff-filter=AM", base, tip, "--", SITTINGS)
    best = None
    for path in (out or "").splitlines():
        # review 1 F7: a charter lies directly in SITTINGS, never in a folder under it
        if posixpath.dirname(path) != SITTINGS.rstrip("/"):
            continue
        m = CHARTER.match(posixpath.basename(path))
        if m:
            key = (m.group(1), int(m.group(2)), path)
            best = key if best is None or key > best else best
    return best[2] if best else None


def paired(tail, name):
    """review 1 C3: a charter's tail (`""` or `-<chain>`) goes with the row `name` when it has
    no chain, or its chain is the row's name or the row's name's head before a `-`."""
    chain = tail[1:]
    return not chain or name == chain or name.startswith(chain + "-")


def charter_in(records, name):
    """rr4 D4, review 1 C3: (the newest charter under `records` for the row `name`, its text),
    or (None, None): any name CHARTER accepts whose chain goes with the row, the newest by
    date and then by number, as `charter_of` takes one on a branch; a repo whose records are
    out keeps its charters on no branch."""
    folder = os.path.join(records, SITTINGS)
    best = None
    for entry in (sorted(os.listdir(folder)) if os.path.isdir(folder) else []):
        m = CHARTER.match(entry)
        tail = entry[len(m.group(1)) + 1 + len(m.group(2)):-len(".md")] if m else None
        if m and paired(tail, name) and os.path.isfile(os.path.join(folder, entry)):
            key = (m.group(1), int(m.group(2)), entry)
            best = key if best is None or key > best else best
    if best is None:
        return None, None
    try:
        return SITTINGS + best[2], read_text(os.path.join(folder, best[2]))
    except Refusal:
        return SITTINGS + best[2], ""


def cut_of(row, git, since):
    """rw2b R8: what a cut builder left: the charter on the tip, the commits past `since`,
    the worktree's loose paths. rr4 D4: a repo whose records are out gives the charter in
    its records instead of the tip's."""
    tip = row["tip"]
    answer = records_answer(row["path"]) if row.get("path") else None
    if answer is None or answer["state"] == "own":
        charter = charter_of(git, row["base"], tip)
        text = None
    else:
        home = records_of(row["path"], "rows")
        charter, text = charter_in(home, row["row"]) if home is not None else (None, None)
    unchecked = next_act = None
    row["unchecked_count"] = 0
    if charter:
        if text is None:
            text = git.run("show", "%s:%s" % (tip, charter)) or ""
        unchecked = [line.rstrip() for line in section_of(text, "Done-ness") or []
                     if line.startswith("- [ ]")]
        # review 1 F6: LISTED at most, as commits and paths; the text keeps the count
        row["unchecked_count"] = len(unchecked)
        unchecked = unchecked[:LISTED]
        act = next((line.strip() for line in section_of(text, "Next act") or [] if line.strip()), None)
        next_act = act[:ACT_CAP] if act else None
    commits = []
    out = git.run("log", "--format=%H%x1f%s", "-n", str(LISTED), "%s..%s" % (since, tip)) \
        if since and tip else None
    for line in (out or "").splitlines():
        sha, _, subject = line.partition("\x1f")
        commits.append({"sha": sha, "subject": subject})
    return {"charter": charter, "unchecked": unchecked, "next_act": next_act,
            "commits": commits,
            "paths": paths_of(row["worktree"]) if row["worktree"] else None}


def is_cut(row):
    """rw2b R8: `building`, or `to fix` with commits past its record."""
    return row["state"] == "building" or (row["state"] == "to fix" and (row["past"] or 0) > 0)


def cut_lines(row):
    """rw2b R8: the text's lines of a cut row, SHOWN of each and a count."""
    cut = row["cut"]
    if cut["charter"]:
        lines = ["  charter %s: %d unchecked; next act: %s"
                 % (cut["charter"], max(row.get("unchecked_count") or 0, len(cut["unchecked"])),
                    cut["next_act"] or "none")]
    else:
        lines = ["  charter: none on %s" % row["branch"]]
    shown_commits = cut["commits"][:SHOWN]
    lines.extend("  past: %s %s" % (c["sha"][:7], c["subject"]) for c in shown_commits)
    more = max(row["past"] or 0, len(cut["commits"])) - len(shown_commits)
    if more > 0:
        lines.append("  past: and %d more" % more)
    paths = cut["paths"] or []
    if paths:
        line = "  dirty: " + ", ".join(paths[:SHOWN])
        more = max(row["dirty"] or 0, len(paths)) - len(paths[:SHOWN])
        lines.append(line + (" and %d more" % more if more > 0 else ""))
    return lines


def stamps(git):
    """dc5 R1: main's Makefile holds a line that opens `stamp:`, the landing's own test
    (agentik-session `land.stamps`), read from main rather than from a worktree."""
    text = git.run("show", "main:Makefile")
    return bool(text) and any(line.startswith("stamp:") for line in text.splitlines())


def kinds_of(raw):
    """dc1 R1: {path: (old mode, new mode, status)} of `diff-tree --raw -z`; None where the
    output does not parse."""
    items = raw.split("\0")
    if items and items[-1] == "":
        items.pop()
    if len(items) % 2:
        return None
    kinds = {}
    for meta, path in zip(items[::2], items[1::2]):
        fields = meta.lstrip(":").split(" ")
        if len(fields) != 5:
            return None
        kinds[path] = (fields[0], fields[1], fields[4])
    return kinds


def masked(path, line, status=False):
    """dc1 R1: `line` with every version token masked; F1: with `status` (the pair is the
    Status line of the README or its source), its ISO dates and integers too; in RENDERED
    the whole line."""
    if path == RENDERED:
        return MASK
    line = VERSION.sub(MASK, line)
    if status:
        line = INTEGER.sub(MASK, ISO_DATE.sub(MASK, line))
    return line


def status_pair(path, old, new):
    """F1: the pair is the Status line a stamp rewrites, opening STATUS on both sides."""
    return path in STATUS_PATHS and old.startswith(STATUS) and new.startswith(STATUS)


def pair_kept(path, old, new):
    """dc1 R1, F1: the line pair differs in what a stamp rewrites alone."""
    status = status_pair(path, old, new)
    return masked(path, old, status) == masked(path, new, status)


def version_pairs(git, sha, path):
    """dc1 R1: each hunk of `path` in `sha` against its first parent holds as many removed
    lines as added, and each pair, in order, is equal once its version tokens are masked; a
    line with no newline at its end keeps that mark. False where git cannot say."""
    out = git.run("diff-tree", "-p", "-U0", "--no-color", "--no-renames", "--no-commit-id",
                  sha + "^", sha, "--", path)
    if not out:
        return False
    hunks, last = [], None
    for line in out.split("\n"):
        if line.startswith("@@"):
            hunks.append(([], []))
        elif not hunks:
            continue
        elif line[:1] in ("-", "+"):
            last = hunks[-1][line[:1] == "+"]
            last.append(line[1:])
        elif line.startswith("\\") and last:
            last[-1] += "\0no newline"
    return bool(hunks) and all(
        len(old) == len(new) and all(pair_kept(path, a, b) for a, b in zip(old, new))
        for old, new in hunks)


def stamp_commit(git, sha):
    """bs1a G4: every path `sha` changes against its first parent (`--numstat`) lies under
    `history/` or is a stamp path within its bound; a binary path fails, and so does a
    commit git cannot read. dc1 R1: a stamp path is modified in place with its mode kept,
    each of its line pairs differing in a version token alone (NICE's removals excepted),
    and a `history/` path is a record, a regular `.md` file."""
    out = git.run("diff-tree", "-r", "--numstat", "--no-renames", "--no-commit-id", "-z",
                  sha + "^", sha)
    raw = git.run("diff-tree", "-r", "--raw", "--no-renames", "--no-commit-id", "-z",
                  sha + "^", sha)
    kinds = kinds_of(raw) if raw else None
    if not out or not kinds:
        return False
    for entry in out.split("\0"):
        if not entry:
            continue
        parts = entry.split("\t", 2)
        if len(parts) != 3:
            return False
        added, removed, path = parts
        kind = kinds.get(path)
        if kind is None:
            return False
        if path.startswith(HISTORY):
            if not (path.endswith(RECORD_SUFFIX) and kind[1] in RECORD_MODES):
                return False
            continue
        bound = STAMP_BOUND.get(path)
        if bound is None or not (added.isdigit() and removed.isdigit()):
            return False
        if kind[2] != KEPT or kind[0] != kind[1]:
            return False
        added, removed = int(added), int(removed)
        if added > bound[0] or (bound[1] is not None and not (
                added == removed and 1 <= removed <= bound[1])):
            return False
        if bound[1] is not None and not version_pairs(git, sha, path):
            return False
    return True


def readied(git, start, tip, stamp=False):
    """dc5 R2, review 1 C1: every commit past `start` on the branch's first-parent line
    closes with the landing's `Gate-Land: <sha>` trailer or touches only paths under
    `history/` (a sitting record, a NICE overflow move); bs1a G4: with `stamp`, or is a
    stamp's commit. True with none past it or when git cannot say."""
    full = git.commit(start) if start else None
    if not full or not tip or full == tip:
        return True
    out = git.run("log", "--first-parent", "-z", "--format=%H%n%B", "%s..%s" % (full, tip))
    for entry in (out or "").split("\0"):
        sha, _, message = entry.strip().partition("\n")
        lines = message.strip().splitlines()
        if not sha or (lines and GATE_LAND.match(lines[-1].strip())):
            continue
        # the paths against the first parent, so a merge is read as the line it joins
        paths = git.run("diff-tree", "-r", "--name-only", "--no-commit-id", "-z",
                        sha + "^", sha)
        if paths is not None and not all(p.startswith(HISTORY) for p in paths.split("\0")
                                         if p) and not (stamp and stamp_commit(git, sha)):
            return False
    return True


def counted_from(row, git, build, last):
    """Review 1 C1: where R2 counts from, the slice end of the review that covers `build`
    when it is past the last build record's head (the review read up to it), else that head."""
    reviews = row["rec"]["reviews"]
    review = next((r for r in reversed(reviews)
                   if covers(git, r, build, row["stamp"] and r is reviews[-1])), None)
    end = git.commit(review["end"]) if review and review["end"] else None
    if end and ancestor(git, last["head"], end):
        return end
    return git.commit(last["head"]) if last["head"] else None


def facts(row, git):
    """Pass 1: the git facts of an open row: tip, merge base, landing, pushed, a `stamp`
    target on main."""
    branch = row["branch"]
    tip = git.tip(branch)
    _red, landing, date = building_red(git, branch)
    second = None
    if landing:
        second = next((p[1] for s, p, _, _ in git.line() if s == landing and len(p) > 1), None)
    main = git.tip("main")
    base = git.run("merge-base", main, tip) if tip else None
    pushed = bool(landing) and git.run("merge-base", "--is-ancestor", landing,
                                       "refs/remotes/origin/main") is not None
    row.update(tip=tip, main=main, base=base, landing=landing, landed_on=date,
               second=second, pushed=pushed, stamp=stamps(git))


def covers(git, review, build, stamp=False):
    """R5: a review covers a build whose head is its slice's end or an ancestor of it; bs1a
    G4: with `stamp`, also one past that end by stamp's commits alone; review 1 R1: only past
    a review ruled `closed`, so a fix build after a `fix` review asks for its own review;
    review 2 H1: its callers pass `stamp` for the row's newest review alone, so an older
    review covers a build only as at the pin."""
    end = git.commit(review["end"]) if review["end"] else None
    if not (build["head"] and end):
        return False
    return ancestor(git, build["head"], end) or bool(
        stamp and review.get("ruling") == "closed" and stamped_past(git, end, build["head"]))


def stamped_past(git, end, head):
    """bs1a G4: `head` is past `end` on its first-parent line by stamp's commits alone."""
    full = git.commit(head)
    if not full or not ancestor(git, end, full):
        return False
    shas = (git.run("rev-list", "--first-parent", "%s..%s" % (end, full)) or "").split()
    return bool(shas) and all(stamp_commit(git, sha) for sha in shas)


def unchecked(build):
    """nw1b R2: what holds `ready` back on `build`'s gate cell, None at exit 0."""
    gate = build["gate"]
    if gate is None:
        return "%s names no check" % build["file"]
    if gate["exit"] is None:
        return "check %s still runs" % gate["id"]
    return "check %s exit %d, not green" % (gate["id"], gate["exit"]) if gate["exit"] else None


def holds(row, git, build):
    """bs1a G3: past a green `build`, the first hold on `ready`: its job's start dirt, the
    job's head where the tip neither is it nor passes it by `Gate-Land` or `history/`-only
    commits, the worktree's dirt; None for none. A result with no `head` or no `dirty`
    leaves that hold unasked; the job's command is not compared. dc1 R2: a present `start`
    that is not an int holds, the result malformed; fix of review 1, F2: null too."""
    job, job_id, tip = build.get("job") or {}, build["gate"]["id"], row["tip"]
    dirt = job.get("dirty")
    start = dirt.get("start") if isinstance(dirt, dict) else None
    if isinstance(dirt, dict) and "start" in dirt and type(start) is not int:
        return "check %s result malformed: dirty.start %s" % (
            job_id, json.dumps(start)[:MALFORMED_CHARS])
    if type(start) is int and start > 0:
        return "check %s started dirty %d" % (job_id, start)
    head = job.get("head")
    if isinstance(head, str) and SHA_WORD.match(head) and tip and not (
            ancestor(git, head, tip) and readied(git, head, tip)):
        return "check %s ran on %s, the tip is %s" % (job_id, head[:7], tip[:7])
    # dc1 R3: a worktree git still lists whose folder is gone gives no dirt to read
    tree = row.get("worktree")
    if tree and not os.path.isdir(tree):
        return "worktree %s is missing" % tree
    if row.get("dirty"):
        return "worktree %s dirty %d" % (row["worktree"], row["dirty"])
    return None


def judged(row, git, build):
    """R5's table from `ruling` down, on `build`: (word, text, command, record file). nw1b R1:
    `ready` also asks the newest build record's gate at exit 0, else `reviewed` names it;
    bs1a G3: then its job's dirt and head, and the worktree's dirt (`holds`)."""
    reviews = row["rec"]["reviews"]
    # review 2 H1: only the newest review reaches past its end through stamp's commits
    review = next((r for r in reversed(reviews)
                   if covers(git, r, build, row["stamp"] and r is reviews[-1])), None)
    if review is None:
        last = reviews[-1]["end"] if reviews and reviews[-1]["end"] else row["base"]
        span = "%s..%s" % ((last or "?")[:7], (build["head"] or "?")[:7])
        return "built", "review %d: %s" % (len(reviews) + 1, span), None, build["file"]
    path = os.path.join(row["folder"], review["file"])
    if review["ruling"] == "fix":
        return "to fix", "%s: %s" % (row["branch"], review["blocks"] or "none"), None, \
            review["file"]
    if review["ruling"] != "closed":
        return "to rule", path, None, review["file"]
    merge = os.path.join(row["folder"], MERGE)
    current = row["base"] is not None and row["base"] == row["main"]
    # dc5 R1: where main's Makefile has a `stamp` target the landing readies the branch, so
    # the merge base no longer holds `ready` back (design/16 section 4 item 3)
    if (current or row["stamp"]) and row["rec"]["merge"]:
        newest = row["rec"]["builds"][-1]
        held_back = unchecked(newest) or holds(row, git, newest)
        if held_back:
            return "reviewed", held_back, None, newest["file"]
        # review 1 F2: each part quoted for a POSIX shell, so a pasted line is four words
        command = "agentik session gate land " + " ".join(
            shlex.quote(part) for part in (row["path"], row["branch"], row["tip"], merge))
        return "ready", None, command, MERGE
    if row["tip"] and not current and not row["stamp"]:
        return "reviewed", "phase 2: merge main into %s" % row["branch"], None, review["file"]
    return "reviewed", merge, None, review["file"]


def owed_next(box, left):
    """ux7 R2: `owed: <box> (+<left>)`, the box cut at BOX_CAP characters, no `(+0)`."""
    box = box if len(box) <= BOX_CAP else box[:BOX_CAP - 3] + "..."
    return "owed: %s%s" % (box, " (+%d)" % left if left else "")


def word(row, git):
    """R5: (word, text, command, record) for an open row, its `waits` already read."""
    rec = row["rec"]
    builds = rec["builds"]
    if row["landing"]:
        record = builds[-1]["file"] if builds else ROW
        if row["pushed"]:
            owed = rec["owed"]
            # ux7 R1: every box ticked, the verb that writes the done cell
            # ux7 R2: the first open box by its text, cut, and the count left
            text = (owed_next(rec["owed_first"], owed - 1) if owed else
                    CLOSE_NEXT % row["row"])
            return "pushed", text, None, record
        return "landed", "push %s's main" % short_name(row["path"]), None, record
    if row["tip"] is None and not builds:
        if row["waits"]:
            return "waits", ", ".join(row["waits"]), None, ROW
        return "briefed", os.path.join(row["folder"], BRIEF), None, ROW
    if not builds:
        return "building", None, GATE_STATUS, ROW
    last = builds[-1]
    got, build = judged(row, git, last), last
    if got[0] == "built" and last["stage"] == PHASE_2:
        other = next((b for b in reversed(builds) if b["stage"] != PHASE_2), None)
        again = judged(row, git, other) if other else None
        if again and again[0] in ("reviewed", "ready"):
            got, build = again, other
    # dc5 R2, review 1 C1: past the last recorded head, or the covering review's slice end
    # when that is past it, the landing's commits and record-only ones keep the word; any
    # other commit is a builder's and asks a review
    if got[0] in ("reviewed", "ready"):
        start = counted_from(row, git, build, last)
        if not readied(git, start, row["tip"], row["stamp"]):
            start = start or last["head"]
            return "built", "review %d: %s..%s" % (len(rec["reviews"]) + 1, start[:7],
                                                    row["tip"][:7]), None, last["file"]
    return got


def level_red(row, repos):
    """R7: `level <L> differs from <from>'s <M>`, or None when the source holds no level."""
    source, level = row["rec"]["cells"].get("from", ""), first(row["level"])
    m = FROM_HANDOFF.match(source)
    found = None
    if m:
        path = os.path.join(repos.records, HANDOFF)
        if not os.path.isfile(path):
            return None
        text = read_text(path)
        step = next((s for s in build_order(text)[1] if s["n"] == int(m.group(1))), None)
        if step is None:
            return None
        for n, kind, payload, joined in gathered(text):
            if n == step["line"]:
                cells = payload if kind == "row" else []
                found = most_urgent([c.group(1) for c in map(CELL_LEVEL.match, cells) if c]
                                    or LEVEL.findall(joined or ""))
                break
    else:
        m = FROM_NICE.match(source)
        if not m:
            return None
        where, _why = repos.where(m.group(1))
        path = os.path.join(where, NICE) if where else None
        if not path or not os.path.isfile(path):
            return None
        ids = set(i.strip() for i in m.group(2).split(","))
        found = most_urgent([i["level"][1:] for i in nice_items(read_text(path))
                             if i.get("id") in ids and i["level"]])
    if found is None or found == level:
        return None
    return "level %s differs from %s's %s" % (level, m.group(0), found)


def unread_of(rec):
    """st1 R3: one contradiction a token of the STATEMENTS item that is not read."""
    return ["%s cell: `%s` is not <repo>/<N.K>" % (STATEMENTS, token) for token in rec["refused"]]


def stale_of(row, git, repos):
    """R7's contradictions of an open row, in order; st1 R3's last."""
    out, rec, branch = [], row["rec"], row["branch"]
    if row["tip"] is None and not row["landing"]:
        if rec["builds"]:
            out.append("branch %s is gone and no merge names it" % branch)
    else:
        ref = row["tip"] or row["second"]
        for b in rec["builds"]:
            if b["head"] and not ancestor(git, b["head"], ref):
                out.append("head %s of %s is not on %s" % (b["head"], b["file"], branch))
        for r in rec["reviews"]:
            if r["end"] and not ancestor(git, r["end"], ref):
                out.append("slice end %s of %s is not on %s" % (r["end"], r["file"], branch))
    red = level_red(row, repos)
    if red:
        out.append(red)
    return out + unread_of(rec)


def row_of(name, folder, rec):
    """A row as the read holds it, before its repo and git are read."""
    cells = rec["cells"]
    return {"row": name, "folder": folder, "rec": rec, "repo": cells.get("repo", ""),
            "level": cells.get("level", ""), "branch": first(cells.get("branch", "")) or name}


def gathered_rows(root, repos, closed):
    """(open rows, closed rows, skipped) of the folders under `root`; withdrawn ones are none."""
    opened, shut, skipped = [], [], []
    for name in sorted(os.listdir(root)):
        folder = os.path.join(root, name)
        if not os.path.isfile(os.path.join(folder, ROW)):
            continue
        try:
            rec = records(folder)
        except (Refusal, OSError):
            # review 1 L1: a record that is not text skips its row; the read goes on
            skipped.append((None, UNREADABLE, name))
            continue
        if rec["done"]["state"] == "withdrawn":
            continue
        row = row_of(name, folder, rec)
        is_open = rec["done"]["state"] == "open"
        if not is_open and not closed:
            row["path"] = None
            shut.append(row)
            continue
        path, why = repos.where(row["repo"])
        row["path"] = path
        if path is None:
            skipped.append((first(row["repo"]), why, name))
            if not is_open:
                shut.append(row)
            continue
        (opened if is_open else shut).append(row)
    return opened, shut, skipped


def asks_of(root):
    """op3a A1 to A3: (open asks, skipped) of the `sessions` folder beside `root`, each ask
    {kind, level, row, file}, S1 to S4 then no level, each level by file name. Review 1 Q2,
    Q3: a `DESK-` link is not read through; it, and a file with no table once read as
    `utf-8-sig`, is skipped as an unreadable ask under its own name."""
    folder = os.path.join(os.path.dirname(root), SESSIONS)
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return [], []
    asks, skipped = [], []
    for name in names:
        path = os.path.join(folder, name)
        if not ASK_NAME.match(name):
            continue
        if not os.path.islink(path) and not os.path.isfile(path):
            continue
        try:
            text = "" if os.path.islink(path) else read_text(path)
        except (Refusal, OSError):
            text = ""
        # review 1 Q3: `utf-8-sig`, one leading byte-order mark dropped
        cells = table(text[1:] if text.startswith("\ufeff") else text)
        if not cells:
            skipped.append((None, UNREADABLE_ASK, name))
            continue
        if cells.get("answer") != "":
            continue
        level, row = first(cells.get("level", "")), first(cells.get("row", ""))
        asks.append({"kind": first(cells.get("kind", "")) or None,
                     "level": level if CELL_LEVEL.match(level) else None,
                     "row": row if NAME.match(row) and row.lower() != "none" else None,
                     "file": os.path.realpath(path)})
    # a stable sort: within a level the names' order, which is the dates'
    asks.sort(key=lambda ask: ask["level"] or "S5")
    return asks, skipped


def shown(row):
    """R6's object of an open row."""
    command = row["next"][1]
    return {"row": row["row"], "repo": row["repo"], "level": row["level"],
            "from": row["rec"]["cells"].get("from", ""), "depends_on": row["rec"]["depends_on"],
            "waits": row["waits"], "state": row["state"], "stale": row["stale"],
            "branch": row["branch"], "worktree": row["worktree"], "tip": row["tip"],
            "dirty": row["dirty"], "past": row["past"], "record": row["record"],
            "head": row["head"], "gate": row["gate"], "ruling": row["ruling"],
            "owed": row["rec"]["owed"], "next": {"text": row["next"][0], "command": command},
            "cut": row["cut"], "asks": row["asks"], STATEMENTS: row["rec"][STATEMENTS]}


def line_of(row):
    """R8: one line a row, a part with nothing to say left out."""
    parts = [row["row"], ("%s %s" % (first(row["level"]), first(row["repo"]))).strip(),
             row["state"]]
    if row["tip"]:
        parts.append("tip %s%s" % (row["tip"][:7], " +%d" % row["past"] if row["past"] else ""))
    if row["dirty"]:
        parts.append("dirty %d" % row["dirty"])
    gate = row["gate"]
    if gate:
        parts.append("gate %s %s" % (gate["id"], "running" if gate["exit"] is None
                                     else "exit %d" % gate["exit"]))
    if row["asks"]:
        parts.append("asks %d" % len(row["asks"]))
    text, command = row["next"]
    if command or text:
        parts.append("next: %s" % (command or text))
    return "  ".join(p for p in parts if p)


def clean(line):
    """Review 1 F3: a text line less its terminal escapes and control characters, as
    speak.py cleans the renderer's line; `--json` carries them as JSON escapes."""
    return CONTROL.sub("", ESCAPE.sub("", line))


def skipped_of(skipped):
    """[{repo, why, rows}] in first-seen order."""
    out = []
    for repo, why, name in skipped:
        group = next((g for g in out if g["repo"] == repo and g["why"] == why), None)
        if group is None:
            group = {"repo": repo, "why": why, "rows": []}
            out.append(group)
        group["rows"].append(name)
    return out


def root_of(args, write=False):
    """R2: DIR, or `history/rows` under the working directory's git top; its git top; and
    the folder of its HANDOFF.md and done file. rr4 D3: with no DIR, `history/rows` is
    under the repo's records, and the home stays the repo's checkout."""
    root = getattr(args, "root", None)
    if root is None:
        top = git_top(os.getcwd())
        if top is None:
            raise RowsRefusal("no-root", "rows: no --root DIR and no git checkout here",
                              "name the folder of row folders with --root DIR")
        kept = records_of(top, "rows close" if write else "rows", write=write)
        if kept is None:
            nogit = (records_answer(top) or {}).get("state") == "nogit"
            raise RowsRefusal("no-root", "rows: no records here: " + (
                              "git cannot read the key %s" if nogit else "this repo keeps its "
                              "records out and the key %s is not set") % RECORDS_KEY,
                              "set the key, or name the folder of row folders with --root DIR")
        if (records_answer(top) or {}).get("state") == "out":
            root = os.path.join(kept, ROOT)
            if not os.path.isdir(root):
                raise RowsRefusal("no-root", "rows: %s is not a directory" % root,
                                  "name the folder of row folders with --root DIR")
            return os.path.realpath(root), os.path.realpath(top), kept
        root = os.path.join(top, ROOT)
    if not os.path.isdir(root):
        raise RowsRefusal("no-root", "rows: %s is not a directory" % root,
                          "name the folder of row folders with --root DIR")
    root = os.path.realpath(root)
    home = git_top(root)
    if home is None:
        raise RowsRefusal("no-home", "rows: %s is in no git checkout" % root,
                          "put the row folders inside the home's checkout")
    return root, os.path.realpath(home), os.path.realpath(home)


def read(args):
    """The verb's whole read: (check, root, home, open rows, closed rows, skipped groups,
    open asks, ready groups). bk1 R3: under one memo of read-only git calls, opened and
    closed here."""
    with git_memo():
        return read_rows(args)


def read_rows(args):
    words = list(getattr(args, "words", None) or [])
    check = bool(words) and words[0] == "check"
    if any(getattr(args, k, None) not in (None, False) for k in CLOSE_FLAGS):
        raise RowsRefusal("usage", "rows: --withdrawn, --repo, --dry-run and -y go with close",
                          "name close first: rows close ROW")
    root, home, kept = root_of(args)
    repos = Repos(home, words[1:] if check else words, kept)
    opened, shut, skipped = gathered_rows(root, repos, check)
    # op3a A1: the asks are read once a call, and not under `check`
    asks, unread = ([], []) if check else asks_of(root)
    for row in opened:
        facts(row, repos.git(row["path"]))
    landed = set(r["row"] for r in opened if r["landing"])
    landed |= set(r["row"] for r in shut)
    known = set(r["row"] for r in opened) | landed | set(n for _, _, n in skipped)
    for row in opened:
        git = repos.git(row["path"])
        rec = row["rec"]
        if rec["builds"]:
            newest = rec["builds"][-1]
            newest["gate"], newest["job"] = gate_read(newest["gate"], os.environ)
        row["waits"] = [d for d in rec["depends_on"] if d in known and d not in landed]
        # bs1a G3: the worktree's dirt is read before the word, which holds `ready` on it
        row["worktree"] = worktree_of(git, row["branch"]) if row["tip"] else None
        row["dirty"] = dirty_of(row["worktree"]) if row["worktree"] else None
        row["state"], text, command, row["record"] = word(row, git)
        row["next"] = (text, command)
        row["stale"] = stale_of(row, git, repos)
        builds = rec["builds"]
        row["head"] = builds[-1]["head"] if builds else None
        row["gate"] = builds[-1]["gate"] if builds else None
        row["ruling"] = rec["reviews"][-1]["ruling"] if rec["reviews"] else None
        since = git.commit(row["head"]) if row["head"] else row["base"]
        count = git.run("rev-list", "--count", "%s..%s" % (since, row["tip"])) \
            if since and row["tip"] else None
        row["past"] = int(count) if count and count.isdigit() else None
        row["cut"] = cut_of(row, git, since) if is_cut(row) else None
        row["asks"] = [ask["file"] for ask in asks if ask["row"] == row["row"]]
    for row in shut:
        row["stale"] = []
        sha = row["rec"]["done"]["sha"]
        if check and sha and row["path"]:
            red = done_red(repos.git(row["path"]), sha, row["path"] == home)
            if red:
                row["stale"].append("done " + red[len("stale: "):])
        row["stale"].extend(unread_of(row["rec"]))
    # review 1 Q1: an unreadable ask's name joins the skipped groups only past `known`
    groups = [] if check or getattr(args, "handbacks", False) else ready_groups(opened, repos)
    return (check, root, home, opened, shut, skipped_of(skipped + unread),
            None if check else asks, groups)


def cut(line):
    """bs1b H1: `line`, cut at LINE_CHARS characters to end `...`."""
    return line if len(line) <= LINE_CHARS else line[:LINE_CHARS - 3] + "..."


def findings_of(lines):
    """bs1b H1: each finding's title under the first level-2 heading that opens `Findings`:
    a `###` heading's text, or a line whose `**` span opens with a finding's id, less its
    marks. A line inside a code fence is never read; past a fence left open, the walk goes
    back to the line after it and reads on, every later fence that closes still honoured,
    and from there no `# ` or `## ` line ends the walk, since it stood inside the open one."""
    titles, inside, fence, opened, loose = [], False, None, 0, False
    index = 0
    while index < len(lines):
        s = lines[index].strip()
        index += 1
        if not inside:
            inside = bool(FINDINGS.match(s))
            continue
        run = FENCE.match(s)
        if fence is not None:
            if run and run.group(1)[0] == fence[0] and len(run.group(1)) >= len(fence) \
                    and not s[len(run.group(1)):].strip():
                fence = None
            elif index == len(lines):
                index, fence, loose = opened, None, True
            continue
        if run:
            fence, opened = run.group(1), index
            continue
        if not loose and (s == "#" or s == "##" or s.startswith(("# ", "## "))):
            break
        if s.startswith("### "):
            titles.append(s[4:].strip())
        elif FINDING_ID.match(s):
            titles.append(s.replace("**", "").strip())
    return titles


def lines_bytes(lines):
    return sum(len(line.encode("utf-8")) + 1 for line in lines)


def handback(row):
    """bs1b H1: a `built` or `to rule` row's block of at most BLOCK_BYTES bytes: its first
    line, its record's table lines and its findings' titles, then `and <k> more`."""
    path = os.path.join(row["folder"], row["record"])
    try:
        text = read_text(path).splitlines()
    except (Refusal, OSError):
        text = []
    lines = ["%s  %s  %s" % (row["row"], row["state"], path)]
    lines.extend(("  %s: %s" % (cells[0], cells[1] if len(cells) > 1 else "")).rstrip()
                 for _index, cells in table_rows(text))
    lines.extend("  " + title for title in findings_of(text))
    lines = [cut(clean(line)) for line in lines]
    if lines_bytes(lines) <= BLOCK_BYTES:
        return lines
    kept = 1
    while kept < len(lines) and lines_bytes(
            lines[:kept + 1] + ["  and %d more" % (len(lines) - kept - 1)]) <= BLOCK_BYTES:
        kept += 1
    return lines[:kept] + ["  and %d more" % (len(lines) - kept)]


def age_of(row, git):
    """bs1b H2: the committer time of the branch's first commit past its merge base; 0 for
    none."""
    if not (row["base"] and row["tip"]):
        return 0
    got = git.run("log", "--reverse", "--format=%ct", "%s..%s" % (row["base"], row["tip"]))
    first_line = (got or "").strip().split("\n", 1)[0].strip()
    return int(first_line) if first_line.isdigit() else 0


def ready_groups(opened, repos):
    """bs1b H2: [(checkout, ready rows)], repo by repo in the read's order, the oldest row
    first, ties by name."""
    groups = []
    for row in opened:
        if row["state"] != "ready":
            continue
        group = next((g for g in groups if g[0] == row["path"]), None)
        if group is None:
            group = (row["path"], [])
            groups.append(group)
        group[1].append(row)
    for path, rows in groups:
        git = repos.git(path)
        rows.sort(key=lambda r: (age_of(r, git), r["row"]))
    return groups


def takes_push():
    """bs1b H3: True where `agentik-session gate train --help`, as found on PATH, exits 0
    inside PROBE_TIMEOUT and its text says the verb takes `--push`; stderr goes to null."""
    tool = shutil.which(TRAIN_TOOL, path=os.environ.get("PATH", os.defpath))
    if tool is None:
        return False
    try:
        code, text = bounded([tool, "gate", "train", "--help"], PROBE_TIMEOUT,
                             stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return code == 0 and push_in_usage(text or "")


def push_in_usage(text):
    """bs1b fix G1: True where the parser's own `usage:` block, read whole across its wrapped
    lines, holds `[--push]`, and the `--push` option's help, with its wrapped lines, does not
    say it is refused (sq2a-train declares the flag only to refuse it). Other prose never
    counts."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.lstrip().startswith("usage:")), None)
    if start is None:
        return False
    end = next((i for i in range(start, len(lines)) if not lines[i].strip()), len(lines))
    if not TAKES_PUSH.search(" ".join(lines[start:end])):
        return False
    for index in range(end, len(lines)):
        if PUSH_OPTION.match(lines[index].lstrip()):
            entry = [lines[index]]
            for more in lines[index + 1:]:
                if not more.strip() or more.lstrip().startswith("-"):
                    break
                entry.append(more)
            if "refused" in " ".join(entry).lower():
                return False
    return True


def trains_of(groups):
    """bs1b H3: [(checkout, {repo, rows, command})] for each checkout with two or more ready
    rows, no branch named twice, where the one probe says `gate train` takes `--push`; none
    probes for no such one."""
    many = [(path, rows) for path, rows in groups
            if len(rows) > 1 and len(set(r["branch"] for r in rows)) == len(rows)]
    if not many or not takes_push():
        return []
    trains = []
    for path, rows in many:
        parts = [path]
        for row in rows:
            parts.extend((row["branch"], row["tip"], os.path.join(row["folder"], MERGE)))
        trains.append((path, {"repo": short_name(path), "rows": [r["row"] for r in rows],
                              "command": "agentik session gate train " + " ".join(
                                  shlex.quote(part) for part in parts)}))
    return trains


def flags_refused(words, as_json, handbacks, lines_only, closed=False):
    """bs1b H4: `--handbacks` and `--lines`, one a call, with no `--json` and no `check`;
    st1 R4: `--closed` with `--json` alone."""
    if closed and (handbacks or lines_only):
        raise RowsRefusal("usage", "rows: --closed goes with --json, not --handbacks or --lines",
                          "run rows --json --closed apart")
    if closed and words and words[0] == "check":
        raise RowsRefusal("usage", "rows check takes no --closed",
                          "run rows --json --closed apart")
    if closed and not as_json:
        raise RowsRefusal("usage", "rows: --closed goes with --json", "run rows --json --closed")
    if handbacks and lines_only:
        raise RowsRefusal("usage", "rows: --handbacks or --lines, one a call",
                          "run rows once with each")
    if (handbacks or lines_only) and as_json:
        raise RowsRefusal("usage", "rows: --handbacks and --lines print text; leave out --json",
                          "leave out --json")
    if (handbacks or lines_only) and words and words[0] == "check":
        raise RowsRefusal("usage", "rows check takes no --handbacks or --lines",
                          "run rows check and rows --handbacks or --lines apart")


def error_of(exc):
    """R6's error object of a refusal under `--json`."""
    return {"schema": SCHEMA, "ok": False, "error": {
        "code": exc.code, "message": str(exc), "remedy": exc.remedy}}


def closed_of(row):
    """st1 R4: a closed row as `--closed` lists it, from its folder alone."""
    done = row["rec"]["done"]
    return {"row": row["row"], "repo": row["repo"],
            "done": {"date": done["date"], "sha": done["sha"]},
            STATEMENTS: row["rec"][STATEMENTS]}


def skipped_lines(skipped):
    return ["skipped (%s): %s%s" % (group["why"], "" if group["repo"] is None
                                    else group["repo"] + ": ", ", ".join(group["rows"]))
            for group in skipped]


def _style_rows_line(t, line, check=False, reds=0):
    if t.out.mode.surface != term.SURFACE_SCREEN:
        return line
    if line.startswith("  stale: "):
        return t.paint_token(line, term.TokenBroken)
    if "  stale: " in line:
        return t.paint_token(line, term.TokenBroken)
    if line.startswith("skipped ("):
        return t.paint_token(line, term.TokenMuted)
    if line.startswith("asks: "):
        return t.paint_token(line, term.TokenWarn)
    if check and line.startswith("checked "):
        return t.paint_token(line, term.TokenBroken if reds else term.TokenOK)
    if line.startswith("train "):
        return t.paint_token(line, term.TokenAccent)
    return line


def cmd_rows(args, out, err):
    """`rows [check] [--json] [--root DIR] [REPO...]`: 0, or 1 when `check` finds a stale row;
    bs1b: `rows --handbacks | --lines [--root DIR] [REPO...]`, 0."""
    words = list(getattr(args, "words", None) or [])
    handbacks = bool(getattr(args, "handbacks", False))
    lines_only = bool(getattr(args, "lines", False))
    closed = bool(getattr(args, "closed", False))
    if words and words[0] == "close":
        if closed:
            exc = RowsRefusal("usage", "rows close takes no --closed", "leave out --closed")
            if not getattr(args, "json", False):
                raise exc
            term_of(args, out, err).json(error_of(exc))
            return 2
        if handbacks or lines_only:
            raise Refusal("rows close takes no --handbacks or --lines")
        return cmd_close(args, words[1:], out, err)
    t = term_of(args, out, err)
    as_json = bool(getattr(args, "json", False))
    try:
        flags_refused(words, as_json, handbacks, lines_only, closed)
        check, root, home, opened, shut, skipped, asks, groups = read(args)
    except RowsRefusal as exc:
        if not as_json:
            raise
        t.json(error_of(exc))
        return 2
    except Refusal as exc:
        if not as_json:
            raise
        t.json({"schema": SCHEMA, "ok": False, "error": {
            "code": "refused", "message": str(exc), "remedy": "read the message"}})
        return 2
    if handbacks:
        lines = [line for row in opened if row["state"] in ("built", "to rule")
                 for line in handback(row)]
        if not lines:
            lines.append("no hand-back to rule under %s" % root)
        lines.extend(skipped_lines(skipped))
        for line in lines:
            t.out.write(clean(line))
        return 0
    trains = trains_of(groups)
    if lines_only:
        lines = []
        for path, rows in groups:
            train = next((t_item for p, t_item in trains if p == path), None)
            lines.extend([train["command"]] if train else [r["next"][1] for r in rows])
        for line in lines:
            t.out.write(clean(line) + PUSH_INSTALL)
        return 0
    walked = [r for r in opened + shut if r["path"] is not None] if check else opened
    stale = [{"row": r["row"], "what": what} for r in sorted(walked, key=lambda r: r["row"])
             for what in r["stale"]]
    reds = len(set(s["row"] for s in stale))
    if as_json:
        got = {"schema": SCHEMA, "ok": True, "root": root, "home": home,
               "rows": [shown(r) for r in opened], "skipped": skipped}
        if check:
            got.update(checked=len(walked), stale=stale)
        else:
            got["trains"] = [train for _path, train in trains]
            got["asks"] = asks
            if closed:
                got["closed"] = [closed_of(r) for r in shut]
        t.out.write(json.dumps(got, ensure_ascii=False, indent=2))
        return 1 if check and reds else 0
    lines = []
    if check:
        lines.extend("%s  stale: %s" % (s["row"], s["what"]) for s in stale)
    else:
        for row in opened:
            lines.append(line_of(row))
            lines.extend("  stale: %s" % what for what in row["stale"])
            if row["cut"]:
                lines.extend(cut_lines(row))
        lines.extend("train %s: %s" % (train["repo"], train["command"]) for _path, train in trains)
        if asks:
            lines.append("asks: %d open" % len(asks))
            lines.extend("  ".join(part for part in ("ask", ask["level"], ask["kind"], ask["row"],
                                                     ask["file"]) if part) for ask in asks)
    lines.extend(skipped_lines(skipped))
    if check:
        lines.append("checked %d rows under %s: %d stale" % (len(walked), root, reds))
    elif not opened:
        lines.append("no open rows under %s" % root)
    for line in lines:
        t.out.write(_style_rows_line(t, clean(line), check=check, reds=reds))
    return 1 if check and reds else 0


def refused(message):
    """rw2b R1 to R4: a close's refusal, its line through `clean`."""
    return Refusal(clean(message))


def asked(stdin_tty, stderr_tty, reader, err):
    """rw2b R7: True for `y` or `yes` in any case, False for anything else, an end of file or
    an interrupt; None, nothing asked, unless stdin and stderr are both terminals."""
    if not (stdin_tty and stderr_tty):
        return None
    err.write(QUESTION)
    err.flush()
    try:
        answer = reader()
    except (EOFError, KeyboardInterrupt):
        answer = None
    if not answer:
        err.write("\n")
    return bool(answer) and answer.strip().lower() in YES


def snapshot(path):
    """Review 1 F1: (the bytes of `path` or None when absent, its text with its line ends),
    from one read; a Refusal naming why it cannot be read."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
    except FileNotFoundError:
        return None, ""
    except OSError as exc:
        raise Refusal("%s: unreadable: %s" % (path, exc)) from exc
    try:
        return raw, raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Refusal("%s: unreadable: %s" % (path, exc)) from exc


def with_cell(text, cell):
    """rw2b R5: `text` with the first table's `done` row as `| done | <cell> |`, its line end
    and every other byte kept; None when it has no `done` row."""
    lines = text.splitlines(True)
    for index, cells in table_rows(lines):
        if cells[0].lower() == "done":
            line = lines[index]
            body = line.rstrip("\r\n")
            lines[index] = "| done | %s |%s" % (cell, line[len(body):])
            return "".join(lines)
    return None


def waits_of(row, root, repos):
    """The read's `waits` for one row: its `depends_on` rows with a folder that have not
    landed, read only when the word could be `waits`."""
    rec = row["rec"]
    if row["landing"] or row["tip"] is not None or rec["builds"] or not rec["depends_on"]:
        return []
    opened, shut, skipped = gathered_rows(root, repos, False)
    landed = set(r["row"] for r in shut)
    for dep in opened:
        if dep["row"] in rec["depends_on"]:
            facts(dep, repos.git(dep["path"]))
            if dep["landing"]:
                landed.add(dep["row"])
    known = set(r["row"] for r in opened) | landed | set(n for _, _, n in skipped)
    return [d for d in rec["depends_on"] if d in known and d not in landed]


def checkout_of(args, row, home):
    """rw2b R3: the row's checkout, `--repo DIR` whatever its name, else `Repos.where`."""
    named = getattr(args, "repo", None)
    if named is not None:
        real = os.path.realpath(named)
        top = git_top(real) if os.path.isdir(real) else None
        if not top or os.path.realpath(top) != real or Git(real).tip("main") is None:
            raise refused("rows close: --repo %s is no checkout with a main" % named)
        return real
    path, why = Repos(home, None).where(row["repo"])
    if path is None:
        raise refused("rows close: %s's repo is not found (%s); name its checkout with "
                      "--repo DIR" % (row["row"], why))
    return path


def closing(args, row, root, home, text, old, err):
    """rw2b R3 to R5: (cell, the done file's new text or None, its line) of a pushed row
    that owes nothing; each contradiction one stderr line."""
    name = row["row"]
    row["path"] = checkout_of(args, row, home)
    repos = Repos(home, None)
    git = repos.git(row["path"])
    facts(row, git)
    row["waits"] = waits_of(row, root, repos)
    state = word(row, git)[0]
    if state != "pushed":
        raise refused("rows close: %s is %s, not pushed; nothing written" % (name, state))
    if row["rec"]["owed"]:
        raise refused("rows close: %s has %d open under ## Owed; nothing written"
                      % (name, row["rec"]["owed"]))
    for what in stale_of(row, git, repos):
        err.write(clean("rows close %s: stale: %s" % (name, what)) + "\n")
    sha7 = row["landing"][:7]
    cell = "%s %s" % (row["landed_on"], sha7)
    if re.search(r"(?<![0-9A-Za-z])" + sha7, old):
        return cell, None, "holds %s already, no line" % sha7
    lines = text.splitlines()
    prefix = "# Row %s: " % name
    title = lines[0][len(prefix):].strip() if lines and lines[0].startswith(prefix) else ""
    entry = "%s: %s, done %s" % (name, title, cell) if title else "%s, done %s" % (name, cell)
    last = next((line for line in reversed(old.splitlines()) if line.strip()), "")
    entry = ("- " if last.startswith("- ") else "") + entry
    sep = "" if not old or old.endswith("\n") else "\n"
    return cell, old + sep + entry + "\n", entry


def cmd_close(args, names, out, err):
    """rw2b: `rows close ROW [--withdrawn WHY] [--root DIR] [--repo DIR] [--dry-run] [-y]`:
    0 written, dry or closed already; a Refusal, exit 2, for the rest."""
    t = term_of(args, out, err)
    if getattr(args, "json", False):
        raise Refusal("rows close takes no --json")
    if not names:
        raise Refusal("rows close: name one row")
    if len(names) > 1:
        raise Refusal("rows close: one row a call")
    why = getattr(args, "withdrawn", None)
    if why is not None:
        why = why.strip()
        if not why or "|" in why or WHY_BAD.search(why):
            raise Refusal("rows close: --withdrawn takes one line of words with no | in it")
    root, home, kept = root_of(args, write=True)
    name = names[0]
    if not NAME.fullmatch(name):
        raise refused("rows close: no such row under %s" % root)
    folder = os.path.join(root, name)
    path = os.path.join(folder, ROW)
    if not os.path.isfile(path):
        raise refused("rows close: no row %s under %s" % (name, root))
    # review 1 F1: what the close shows and writes comes from this one read of each file
    row_raw, text = snapshot(path)
    rec = records(folder)
    if "done" not in rec["cells"]:
        raise refused("rows close: %s has no done cell; nothing written" % path)
    if rec["done"]["state"] != "open":
        t.out.write(clean("rows close: %s is closed already: %s"
                          % (name, rec["cells"]["done"][:CLOSED_CAP])))
        return 0
    done = os.path.join(kept, DONE_FILE)
    shown = [(path, row_raw)]
    if why is not None:
        cell, done_text, entry = "withdrawn %s: %s" % (common.today_iso(), why), None, None
    else:
        done_raw, old = snapshot(done)
        shown.append((done, done_raw))
        cell, done_text, entry = closing(args, row_of(name, folder, rec), root, home, text, old,
                                         err)
    row_text = with_cell(text, cell)
    if row_text is None:
        raise refused("rows close: %s has no done cell; nothing written" % path)
    lines = ["rows close %s: %s: done %s" % (name, path, cell)]
    if entry is not None:
        lines.append("rows close %s: %s: %s" % (name, done, entry))
    for line in lines:
        t.out.write(clean(line))
    if getattr(args, "dry_run", False):
        t.out.write("rows close: dry run, nothing written")
        return 0
    if not getattr(args, "yes", False):
        t.out.flush()
        if getattr(args, "_no_input", False):
            raise Refusal("rows close: nothing written, since it cannot ask here; run it "
                          "again with -y")
        got = asked(is_tty(sys.stdin), is_tty(err), sys.stdin.readline, err)
        if got is None:
            raise Refusal("rows close: nothing written, since it cannot ask here; run it "
                          "again with -y")
        if not got:
            raise Refusal("rows close: declined, nothing written")
    texts = [(path, row_text)]
    if done_text is not None:
        texts.append((done, done_text))
    # review 1 F1: under the lock, each file read again just before the write; a change since
    # the read above refuses, so a close never writes over a hand's edit or another close's
    with held(os.path.join(root, CLOSE_LOCK), CLOSE_WAIT, err):
        for file, raw in shown:
            if snapshot(file)[0] != raw:
                raise refused("rows close: %s changed since the close read it; nothing "
                              "written; run the close again" % file)
        if done_text is not None:
            os.makedirs(os.path.dirname(done), exist_ok=True)
        commit_texts(texts)
    t.out.write(clean("rows close: %s %s" % (name, "withdrawn" if why is not None else "closed")))
    return 0
