"""agentik_core.stage: what `agentik work` derives beside the store (row s2-work-cutover, packet 3).

A work item has two states, and neither stands for the other. Its `lifecycle_status` is stored:
`open`, or how it was closed. Its `stage` is derived at each read, since it is a fact about git
and the records: `waits`, `briefed`, `building`, `built`, `to rule`, `to fix`, `reviewed`,
`ready`, `landed` or `pushed`. This module reads it from the item's record folder
(`history/rows/<key>/`: row.md, build-<n>.md, review-<n>.md, merge.txt), its target repository's
git and its gate job, by the rules of the old `rows` verb, whose functions are ported here;
that verb stays until the cutover retires it. One rule is new: a row landed inside
a batch merge is landed (`batch_landing`). A pushed row that owes nothing names `agentik work
close`, the verb that closes a stored item.

- `read` derives every open item; `document`, `check_lines`, `hand_back_lines`, `landing_lines`
  and `text_lines` are its answers. Git is asked for open items alone, and nothing is written.
- `live` is `work list`'s join: each open item's worktree, dirt and newest gate job.
- `backlog` is a records folder's wish list placed into its build order: the findings' ranks.

`gate_jobs` is asked once for each target repository. Python 3.9 floor; standard library.
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import posixpath
import re
import shlex
import shutil
import signal
import subprocess

from . import repo_config, state_db

__all__ = ["read", "document", "check_lines", "hand_back_lines", "landing_lines", "text_lines",
           "live", "backlog", "stored_names", "stored_statements"]

ROOT = os.path.join("history", "rows")
MERGE = "merge.txt"
GIT_TIMEOUT = 10
GIT_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE")
SESSION_STATE = "agentik-session"
MARKER = state_db.BUILD_MARKER
NOT_IMPORTED = "not in the store"
# What a line for the screen leaves out: terminal escapes, then control characters
ESCAPE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?|\x1b\[[0-?]*[ -/]*[@-~]|\x1b[@-_]?")
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
WIDTH = 16      # how many git children `live` runs at once
NICE = "NICE_TO_HAVE.md"
HANDOFF = "HANDOFF.md"
PREFIX_NAME = "agentik-"
TITLE = 80
LEAD = 120
LEVEL = re.compile(r"(?<![0-9] )\bS([1-4])\b")
CLOSED = re.compile(r"^(?:\*\*Closed\b|~~|\[[xX]\]|Closed [0-9]{4}-[0-9]{2}-[0-9]{2}\b)")
FORMS = (re.compile(r"^S([1-4])$"), re.compile(r"^S([1-4]),"),
         re.compile(r"[,;] S([1-4])$"), re.compile(r"\(S([1-4])\)$"),
         re.compile(r"^S([1-4]) · "))
SENTENCE = re.compile(r"\bEach line(?: below)? is S([1-4])\.")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
FENCE = re.compile(r"^(```|~~~)")
BOLD = re.compile(r"^\*\*(.+?)\*\*")
SPAN = re.compile(r"`([^`]+)`")
CUT = re.compile(r":[0-9]+(?:-[0-9]+)?$")
EXTENSION = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,4}$")
STEP = re.compile(r"^([0-9]+)\. (.*)$")
NUMBER = re.compile(r"[0-9]+")
ROW_CELL = re.compile(r"(?<!\\)\|")
PREFIX = re.compile(r"(?i)^(build order|open work|next work|next\b)")
DONE = re.compile(r"\bdone\b|\bDECIDED\b")
NICE_HEADER = ["id", "level", "area", "finding", "evidence", "from"]
SEPARATOR = re.compile(r"^:?-+:?$")
CELL_LEVEL = re.compile(r"^S([1-4])$")
HOME_CELL = "hq"
NO_PRODUCT = "no product"
DATE_WORD = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
SHA_WORD = re.compile(r"^[0-9a-fA-F]{7,40}$")
NAME_END = r"(?![\w/+@-]|\.\w)"
ROW, BRIEF, MERGE = "row.md", "brief.md", "merge.txt"
BUILD = re.compile(r"^build-([0-9]+)\.md$")
REVIEW = re.compile(r"^review-([0-9]+)\.md$")
GATE_EXIT = re.compile(r"^(\S+) exit (-?[0-9]+)\b")
GATE_RUNNING = re.compile(r"^(\S+) running\b")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
FROM_HANDOFF = re.compile(r"^HANDOFF ([0-9]+)\b")
FROM_NICE = re.compile(r"^(\S+) (n[0-9]+(?:, ?n[0-9]+)*)\b")
PHASE_2 = "phase 2"
STAGE = re.compile(r"^(first build|fix of review [0-9]+|phase 2|cut)(?![\w-])")
GATE_STATUS = "agentik session gate status"
JOB_ID = re.compile(r"^[0-9]{8}-[0-9]{6}-[1-9][0-9]{0,11}\Z")
FLAKE = "load"
STAMP_BOUND = {"plugin/.claude-plugin/plugin.json": (1, 1), "README.md": (1, 1),
               "design/readme/source.md": (1, 1), "design/readme/rendered.sha256": (2, 2),
               NICE: (0, None)}
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?")
RENDERED = "design/readme/rendered.sha256"
STATUS_PATHS = ("README.md", "design/readme/source.md")
STATUS = "Status: "
ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
INTEGER = re.compile(r"[0-9]+")
MASK = "\0version"
KEPT = "M"
RECORD_MODES = ("100644", "000000")
RECORD_SUFFIX = ".md"
MALFORMED_CHARS = 24
GATE_LAND = re.compile(r"^Gate-Land: [0-9a-f]{7,64}$")
HISTORY = "history/"
UNREADABLE = "unreadable"
STATEMENTS = "statements"
STATEMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[0-9]+\.[0-9]+\Z")
SESSIONS = "sessions"
ASK_NAME = re.compile(r"^DESK-.*\.md\Z", re.DOTALL)
UNREADABLE_ASK = "unreadable ask"
CHARTER = re.compile(r"^([0-9]{4}-[0-9]{2}-[0-9]{2})-([0-9]+)(?:-[A-Za-z0-9][A-Za-z0-9._-]*)?"
                     r"\.md$")
SITTINGS = "history/sittings/"
SHOWN, LISTED, ACT_CAP = 3, 50, 100
CLOSE_NEXT = "agentik work close %s"
BOX_CAP = 60
BLOCK_BYTES = 1536
LINE_CHARS = 160
FINDINGS = re.compile(r"^##\s+findings", re.IGNORECASE)
FINDING_ID = re.compile(r"^\*\*(?:[A-Z]+[0-9]*-)*[A-Z]+[0-9]+(?![A-Za-z0-9])")
TRAIN_TOOL = "agentik-session"
PROBE_TIMEOUT = 10
PUSH_INSTALL = " --push --install"
TAKES_PUSH = re.compile(r"\[--push\]")
PUSH_OPTION = re.compile(r"^--push(?![A-Za-z0-9-])")
RUN = re.compile(r"^(`{3,}|~{3,})")


class Unreadable(Exception):
    """A record file or a git that does not answer; the message says which."""


def read_text(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise Unreadable("%s: unreadable: %s" % (path, exc)) from None


class Git:
    """One repository read through `git -C`, each answer kept in `memo` for the whole read.
    Git's location variables are left out, so a caller inside a hook is answered for `repo`."""

    def __init__(self, repo, env=None, memo=None):
        self.repo, self._line = repo, None
        self.memo = {} if memo is None else memo
        self.env = {k: v for k, v in (os.environ if env is None else env).items()
                    if k not in GIT_VARS}
        # An absolute path and `close_fds=False` let Python spawn git with no fork, which on
        # macOS is most of a short call's time; no descriptor of Python's is inheritable.
        if "git" not in self.memo:
            self.memo["git"] = shutil.which("git", path=self.env.get("PATH", os.defpath))
        self.git = self.memo["git"]

    def at(self, path):
        return Git(path, self.env, self.memo)

    def run(self, *argv):
        """Its output, stripped, or None where git exits non-zero."""
        key = (self.repo, argv)
        if key not in self.memo:
            try:
                got = subprocess.run(
                    ["git", "-C", self.repo, "-c", "log.showSignature=false"] + list(argv),
                    executable=self.git, close_fds=False, env=self.env, timeout=GIT_TIMEOUT,
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            except subprocess.TimeoutExpired:
                raise Unreadable("git timed out after %d s in %s" % (GIT_TIMEOUT, self.repo)) \
                    from None
            except OSError as exc:
                raise Unreadable("git cannot run in %s: %s" % (self.repo, exc)) from None
            self.memo[key] = (got.stdout.decode("utf-8", "replace").strip()
                              if got.returncode == 0 else None)
        return self.memo[key]

    def commit(self, rev):
        return self.run("rev-parse", "--verify", "--quiet", rev + "^{commit}")

    def tip(self, branch):
        return self.commit("refs/heads/" + branch)

    def top(self):
        return self.run("rev-parse", "--show-toplevel") if os.path.isdir(self.repo) else None

    def line(self):
        """[(sha, parents, committer date, subject)] of main's first-parent line, newest
        first."""
        if self._line is None:
            out = self.run("log", "--first-parent", "--date=short",
                           "--format=%H%x1f%P%x1f%cd%x1f%s", "refs/heads/main", "--")
            parts = [record.split("\x1f") for record in (out or "").splitlines()]
            self._line = [(p[0], p[1].split(), p[2], p[3]) for p in parts if len(p) == 4]
        return self._line


def records_home(path, resolver=None):
    """(whether the repository at `path` keeps its records out of its tree, their folder or
    None), by the suite's one records resolver where the caller hands its module in (`resolve`
    and `NoRepo` of it are used); with none handed in they are its own."""
    if resolver is None:
        return False, None
    try:
        answer = resolver.resolve(path)
    except (resolver.NoRepo, OSError, subprocess.SubprocessError):
        return False, None
    return answer["state"] != "own", answer["records"] if answer["state"] == "out" else None


def blocks(text):
    """(line number, kind, payload) for each line outside front matter and fences:
    `heading` (depth, title), `bullet` (text after `- `), `step` (n, text), `row`
    (cells), `more` (an indented line), `blank`, else `prose` (the line)."""
    lines = text.splitlines()
    start = 0
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                start = i + 1
                break
    fenced = False
    for i in range(start, len(lines)):
        line, n = lines[i], i + 1
        if FENCE.match(line):
            fenced = not fenced
            yield n, "prose", line
            continue
        if fenced:
            continue
        if not line.strip():
            yield n, "blank", None
        elif line[0] in " \t":
            yield n, "more", line.strip()
        elif line.startswith("- "):
            yield n, "bullet", line[2:].strip()
        elif HEADING.match(line):
            m = HEADING.match(line)
            yield n, "heading", (len(m.group(1)), m.group(2))
        elif STEP.match(line):
            m = STEP.match(line)
            yield n, "step", (int(m.group(1)), m.group(2).strip())
        elif line.startswith("|"):
            body = line.strip()
            body = body[1:-1] if body.endswith("|") and not body.endswith("\\|") else body[1:]
            yield n, "row", [cell.strip() for cell in ROW_CELL.split(body)]
        else:
            yield n, "prose", line


def gathered(text):
    """[(line, kind, payload, joined text)] with each bullet's and step's indented
    lines joined to it; a blank line inside stays inside when an indented one follows."""
    out, current = [], None
    for n, kind, payload in blocks(text):
        if kind == "more" and current is not None:
            current[3] += " " + payload
            continue
        if kind == "blank":
            continue
        current = None
        if kind == "bullet":
            current = [n, kind, payload, payload]
        elif kind == "step":
            current = [n, kind, payload, payload[1]]
        out.append(current if current is not None else [n, kind, payload, None])
    return out


def most_urgent(found):
    return "S%d" % min(int(x) for x in found) if found else None


def lead_of(text):
    """The bold lead, else the text to the first `: ` or `. `, else 120 characters."""
    m = BOLD.match(text)
    if m:
        return m.group(1)
    cuts = [i for i in (text.find(": "), text.find(". ")) if i >= 0]
    return text[:min(cuts)] if cuts else text[:LEAD]


def trimmed(lead):
    lead = lead.strip()
    if lead.endswith((".", ",")):
        lead = lead[:-1].rstrip()
    return lead


def lead_level(lead):
    """The level a lead holds in one of the five forms, the most urgent of two."""
    lead = trimmed(lead)
    return most_urgent([m.group(1) for form in FORMS for m in [form.search(lead)] if m])


def spans(text):
    """The backticked spans holding `/` or a file extension, each with a trailing
    `:N` or `:N-M` cut, in order and once each."""
    out = []
    for span in SPAN.findall(text or ""):
        span = CUT.sub("", span.strip())
        if span and ("/" in span or EXTENSION.search(span)) and span not in out:
            out.append(span)
    return out


def row_item(n, cells):
    """A NICE row as an item: the level from its `level` cell (level_from
    `cell`), the title the lead of `finding` as a bullet's, the spans of `area`,
    `finding` and `evidence` in that order, and its `id`; a cell keeps its `\\|`."""
    cells = (list(cells) + [""] * len(NICE_HEADER))[:len(NICE_HEADER)]
    ident, cell, area, finding, evidence = cells[:5]
    m = CELL_LEVEL.match(cell)
    level = "S" + m.group(1) if m else None
    found = []
    for part in (area, finding, evidence):
        for span in spans(part):
            if span not in found:
                found.append(span)
    return {"line": n, "id": ident, "title": trimmed(lead_of(finding))[:TITLE],
            "level": level, "level_from": "cell" if level else None, "spans": found}


def scanned(text):
    """Each column-0 `- ` item of NICE_TO_HAVE.md and each row of a NICE_HEADER
    table, in file order, as a dict: line, title, level, level_from, spans; a row's
    also id. A row never takes a heading's or a sentence's level, nor marks one seen."""
    items, closed = [], []
    # the open headings, innermost last: [depth, heading level, sentence level, seen item]
    stack = []
    # the table being read, its rows on consecutive lines: [next line, header, body]
    table = None
    for n, kind, payload, joined in gathered(text):
        if kind == "row":
            if table is None or n != table[0]:
                table = [n + 1, payload, False]
            elif not table[2]:
                nice = (table[1] == NICE_HEADER and len(payload) == len(NICE_HEADER)
                        and all(SEPARATOR.match(c) for c in payload))
                table = [n + 1, NICE_HEADER if nice else None, True]
            else:
                table[0] = n + 1
                if table[1] is not None:
                    cells = (list(payload) + [""] * len(NICE_HEADER))[:len(NICE_HEADER)]
                    if CLOSED.match(cells[0]) or CLOSED.match(cells[3]):
                        closed.append(n)
                    else:
                        items.append(row_item(n, payload))
            continue
        table = None
        if kind == "heading":
            depth, title = payload
            while stack and stack[-1][0] >= depth:
                stack.pop()
            level = most_urgent(LEVEL.findall(title)) if depth in (2, 3) else None
            stack.append([depth, level, None, False])
        elif kind in ("prose", "more") and stack and not stack[-1][3]:
            found = SENTENCE.findall(payload)
            if found:
                held = [stack[-1][2][1:]] if stack[-1][2] else []
                stack[-1][2] = most_urgent(found + held)
        elif kind == "bullet":
            if stack:
                stack[-1][3] = True
            if CLOSED.match(joined):
                closed.append(n)
                continue
            lead = lead_of(joined)
            level, source = lead_level(lead), "lead"
            if level is None:
                level = next((s[2] for s in reversed(stack) if s[2]), None)
                source = "sentence"
            if level is None:
                level = next((s[1] for s in reversed(stack) if s[1]), None)
                source = "heading"
            title = trimmed(lead)
            if FORMS[0].search(title):
                # a bare `S4: ...` lead: the title is the lead of what follows it
                bold = BOLD.match(joined)
                rest = joined[bold.end() if bold else len(lead):].lstrip(" :.")
                title = trimmed(lead_of(rest)) if rest else title
            items.append({"line": n, "title": title[:TITLE], "level": level,
                          "level_from": source if level else None, "spans": spans(joined)})
    return items, closed


def build_order(text):
    """(order, steps): order is {line, heading, open} or None; steps in file order,
    each {n, line, title, done, spans, repo, level}. The first step shape found in the section, a
    `N. ` item or a numbered table row, wins; the other is ignored. A row's repo is its
    cell under the `repo` column of the header above its table's separator, else None; its
    level its cell under the `level` column when it is S1 to S4, else None."""
    rows = gathered(text)
    marker = next((n for n, kind, payload, _ in rows if kind == "prose"
                   and payload.strip() == MARKER), None)
    start = None
    for i, (n, kind, payload, _) in enumerate(rows):
        if kind != "heading" or payload[0] != 2:
            continue
        if (marker is not None and n > marker) or (marker is None and PREFIX.match(payload[1])):
            start = i
            break
    if start is None:
        return None, []
    steps, shape, header, last = [], None, None, None
    for n, kind, payload, joined in rows[start + 1:]:
        if kind == "heading" and payload[0] <= 2:
            break
        if kind == "row" and not (payload and NUMBER.fullmatch(payload[0])):
            if payload and all(SEPARATOR.match(c) for c in payload):
                header = last
            else:
                last = payload
            continue
        if kind in ("step", "row"):
            shape = shape or kind
            if kind != shape:
                continue
        if kind == "step":
            number, body = payload
            m = BOLD.match(joined)
            title = m.group(1) if m else joined[:TITLE]
            cut = joined.find(". ")
            lead = (joined[:cut] if cut >= 0 else joined)[:LEAD]
            steps.append({"n": number, "line": n, "title": trimmed(title)[:TITLE],
                          "done": bool(DONE.search(lead)), "spans": spans(joined),
                          "repo": None, "level": None})
        elif kind == "row":
            title = payload[1] if len(payload) > 1 else ""
            column = header.index("repo") if header and "repo" in header else None
            repo = None if column is None else (payload[column] if column < len(payload) else "")
            state = header.index("state") if header and "state" in header else -1
            at = header.index("level") if header and "level" in header else None
            level = payload[at] if at is not None and at < len(payload) else ""
            steps.append({"n": int(payload[0]), "line": n, "title": trimmed(title)[:TITLE],
                          "done": payload[-1].startswith("done"),
                          "spans": spans(" | ".join(payload)), "repo": repo,
                          "item": title, "level": level if CELL_LEVEL.match(level) else None,
                          "state": payload[state] if state < len(payload) else ""})
    heading = rows[start]
    order = {"line": heading[0], "heading": heading[2][1],
             "open": sum(1 for s in steps if not s["done"])}
    return order, steps


def placement(items, steps):
    """[("step", step) | ("item", item)] in placement order (section 4); each item
    gains rank, placed_as, after_step and span."""
    opened = [s for s in steps if not s["done"]]
    front = ([i for i in items if i["level"] == "S1"] + [i for i in items if i["level"] == "S2"])
    attached = [[] for _ in opened]
    tail3, tail4 = [], []
    for item in items:
        item["after_step"], item["span"] = None, None
        if item["level"] in ("S1", "S2"):
            continue
        for k, step in enumerate(opened):
            shared = next((s for s in item["spans"] if s in step["spans"]), None)
            if shared:
                item["after_step"], item["span"] = step["n"], shared
                attached[k].append(item)
                break
        else:
            (tail3 if item["level"] == "S3" else tail4).append(item)
    rows = [("item", i) for i in front]
    for step, group in zip(opened, attached):
        rows.append(("step", step))
        rows.extend(("item", i) for i in group)
    rows.extend(("item", i) for i in tail3 + tail4)
    rank = 0
    for kind, item in rows:
        if kind == "item":
            rank += 1
            item["rank"], item["placed_as"] = rank, item["level"] or "S4"
    return rows


def short_name(repo):
    """The repo's directory name less a leading `agentik-`."""
    name = os.path.basename(repo)
    return name[len(PREFIX_NAME):] if name.startswith(PREFIX_NAME) else name


def building_red(git, branch):
    """`stale: landed <sha> <date>` for the newest merge on main's first-parent line whose
    second parent is the branch's tip, or whose subject opens `merge <branch>` or `Merge
    <branch>` (when the branch is gone or its tip is an ancestor of that second
    parent; a branch built on or cut again since is live); else `stale: branch gone` when the
    branch is absent; else None. A fast-forward or a squash is never read as a landing."""
    named = re.compile(r"^[mM]erge %s%s" % (re.escape(branch), NAME_END))
    tip = git.tip(branch)
    for sha, parents, date, subject in git.line():
        if len(parents) < 2:
            continue
        if (tip is not None and parents[1] == tip) or (named.match(subject) and (
                tip is None or git.run("merge-base", "--is-ancestor", tip, parents[1])
                is not None)):
            return "stale: landed %s %s" % (sha[:7], date), sha, date
    return ("stale: branch gone" if tip is None else None), None, None


def bare(cell):
    """A cell less its backticks, stripped."""
    return cell.replace("`", "").strip()


def table_rows(lines):
    """(index, cells) of each body row of the first `| item | value |` table in `lines`,
    each cell less its backticks; a closing finds the `done` row by it."""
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


def table(text):
    """{item: value} of the first `| item | value |` table, each value less its backticks."""
    found = {}
    for _index, cells in table_rows(text.splitlines()):
        # the value is the second cell, whatever columns follow
        found.setdefault(cells[0].lower(), cells[1] if len(cells) > 1 else "")
    return found


def first(value):
    """The opening word of a cell, less one trailing `,`, `.`, `;` or `:`."""
    words = value.split()
    return words[0].rstrip(",.;:") if words else ""


def slice_of(value):
    """A slice cell's range, its opening word or, after a repo name
    (`commons a..b`), its second; else the opening word as `first` reads it."""
    words = [w.rstrip(",.;:") for w in value.split()[:2]]
    return next((w for w in words if ".." in w), first(value))


def sha_of(value):
    word = first(value)
    return word if SHA_WORD.match(word) else None


def stage_of(value):
    """The stage by its opening words, else the cell as written."""
    m = STAGE.match(value)
    return m.group(1) if m else value


def gate_of(value):
    """{id, exit} of `<id> exit <code>`, exit null for `<id> running`, else None."""
    m = GATE_EXIT.match(value)
    if m:
        return {"id": m.group(1), "exit": int(m.group(2))}
    m = GATE_RUNNING.match(value)
    if m and not value.startswith("none:"):
        return {"id": m.group(1), "exit": None}
    return None


def ruling_of(value):
    """The ruling's word: None when empty, else its opening word (`closed`, `fix`, ...)."""
    return first(value).lower() or None


def done_of(value):
    """open, withdrawn, or closed with the date and sha when they are its first two words."""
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
    """each `- [ ]` under `## Owed` is one owed; each one's text, in order."""
    boxes, inside = [], False
    for line in text.splitlines():
        m = HEADING.match(line)
        if m:
            inside = len(m.group(1)) == 2 and m.group(2).strip() == "Owed"
            continue
        if inside and line.startswith("- [ ]"):
            boxes.append(line[len("- [ ]"):].strip())
    return boxes


def tokens_of(value):
    """(read, refused) tokens of the STATEMENTS item, each in the cell's order and
    a repeat kept; an empty cell and `none` hold none."""
    if not value.strip() or value.strip().lower() == "none":
        return [], []
    tokens = [token.strip() for token in value.split(",")]
    return ([t for t in tokens if STATEMENT.match(t)],
            [t for t in tokens if not STATEMENT.match(t)])


def records(folder):
    """The row's records: row.md's cells, its builds and reviews by number, merge.txt."""
    text = read_text(os.path.join(folder, ROW))
    cells = table(text)
    builds, reviews = [], []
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


def dirty_of(git, path):
    """The worktree's changed and untracked paths, read without the index lock."""
    out = git.at(path).run("--no-optional-locks", "status", "--porcelain")
    return None if out is None else len([l for l in out.splitlines() if l.strip()])


def paths_of(git, path):
    """The paths `dirty_of` counts, as git prints them, LISTED at most; porcelain v2,
    whose lines open with no space for `Git.run`'s strip to take."""
    out = git.at(path).run("--no-optional-locks", "status", "--porcelain=v2")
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
    """The lines under the `## <title>` heading up to the next heading, or None."""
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
    """The newest charter the branch added or changed since `base`, by date and then
    by its number, or None."""
    if not base or not tip:
        return None
    out = git.run("diff", "--name-only", "--diff-filter=AM", base, tip, "--", SITTINGS)
    best = None
    for path in (out or "").splitlines():
        # a charter lies directly in SITTINGS, never in a folder under it
        if posixpath.dirname(path) != SITTINGS.rstrip("/"):
            continue
        m = CHARTER.match(posixpath.basename(path))
        if m:
            key = (m.group(1), int(m.group(2)), path)
            best = key if best is None or key > best else best
    return best[2] if best else None


def paired(tail, name):
    """A charter's tail (`""` or `-<chain>`) goes with the row `name` when it has
    no chain, or its chain is the row's name or the row's name's head before a `-`."""
    chain = tail[1:]
    return not chain or name == chain or name.startswith(chain + "-")


def charter_in(records, name):
    """(the newest charter under `records` for the row `name`, its text),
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
    except (OSError, UnicodeError):
        return SITTINGS + best[2], ""


def cut_of(row, git, since, resolver=None):
    """What a cut builder left: the charter on the tip, the commits past `since`,
    the worktree's loose paths. a repo whose records are out gives the charter in
    its records instead of the tip's."""
    tip = row["tip"]
    out, home = records_home(row["path"], resolver)
    if not out:
        charter = charter_of(git, row["base"], tip)
        text = None
    else:
        charter, text = charter_in(home, row["row"]) if home is not None else (None, None)
    unchecked = next_act = None
    row["unchecked_count"] = 0
    if charter:
        if text is None:
            text = git.run("show", "%s:%s" % (tip, charter)) or ""
        unchecked = [l.rstrip() for l in section_of(text, "Done-ness") or []
                     if l.startswith("- [ ]")]
        # LISTED at most, as commits and paths; the text keeps the count
        row["unchecked_count"] = len(unchecked)
        unchecked = unchecked[:LISTED]
        act = next((l.strip() for l in section_of(text, "Next act") or [] if l.strip()), None)
        next_act = act[:ACT_CAP] if act else None
    commits = []
    out = git.run("log", "--format=%H%x1f%s", "-n", str(LISTED), "%s..%s" % (since, tip)) \
        if since and tip else None
    for line in (out or "").splitlines():
        sha, _, subject = line.partition("\x1f")
        commits.append({"sha": sha, "subject": subject})
    return {"charter": charter, "unchecked": unchecked, "next_act": next_act,
            "commits": commits,
            "paths": paths_of(git, row["worktree"]) if row["worktree"] else None}


def is_cut(row):
    """`building`, or `to fix` with commits past its record."""
    return row["state"] == "building" or (row["state"] == "to fix" and (row["past"] or 0) > 0)


def cut_lines(row):
    """The text's lines of a cut row, SHOWN of each and a count."""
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
    """main's Makefile holds a line that opens `stamp:`, the landing's own test
    (agentik-session `land.stamps`), read from main rather than from a worktree."""
    text = git.run("show", "main:Makefile")
    return bool(text) and any(line.startswith("stamp:") for line in text.splitlines())


def kinds_of(raw):
    """{path: (old mode, new mode, status)} of `diff-tree --raw -z`; None where the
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
    """`line` with every version token masked; with `status` (the pair is the
    Status line of the README or its source), its ISO dates and integers too; in RENDERED
    the whole line."""
    if path == RENDERED:
        return MASK
    line = VERSION.sub(MASK, line)
    if status:
        line = INTEGER.sub(MASK, ISO_DATE.sub(MASK, line))
    return line


def status_pair(path, old, new):
    """The pair is the Status line a stamp rewrites, opening STATUS on both sides."""
    return path in STATUS_PATHS and old.startswith(STATUS) and new.startswith(STATUS)


def pair_kept(path, old, new):
    """The line pair differs in what a stamp rewrites alone."""
    status = status_pair(path, old, new)
    return masked(path, old, status) == masked(path, new, status)


def version_pairs(git, sha, path):
    """Each hunk of `path` in `sha` against its first parent holds as many removed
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
    """Every path `sha` changes against its first parent (`--numstat`) lies under
    `history/` or is a stamp path within its bound; a binary path fails, and so does a
    commit git cannot read. a stamp path is modified in place with its mode kept,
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
    """Every commit past `start` on the branch's first-parent line
    closes with the landing's `Gate-Land: <sha>` trailer or touches only paths under
    `history/` (a sitting record, a NICE overflow move); with `stamp`, or is a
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
    """Where a count starts, the slice end of the review that covers `build`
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
    if landing is None:
        builds = row["rec"]["builds"]
        landing, date = batch_landing(git, tip, builds[-1]["head"] if builds else None)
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
    """A review covers a build whose head is its slice's end or an ancestor of it;
    with `stamp`, also one past that end by stamp's commits alone; only past
    a review ruled `closed`, so a fix build after a `fix` review asks for its own review;
    its callers pass `stamp` for the row's newest review alone, so an older
    review covers a build only as at the pin."""
    end = git.commit(review["end"]) if review["end"] else None
    if not (build["head"] and end):
        return False
    return ancestor(git, build["head"], end) or bool(
        stamp and review.get("ruling") == "closed" and stamped_past(git, end, build["head"]))


def stamped_past(git, end, head):
    """`head` is past `end` on its first-parent line by stamp's commits alone."""
    full = git.commit(head)
    if not full or not ancestor(git, end, full):
        return False
    shas = (git.run("rev-list", "--first-parent", "%s..%s" % (end, full)) or "").split()
    return bool(shas) and all(stamp_commit(git, sha) for sha in shas)


def unchecked(build):
    """What holds `ready` back on `build`'s gate cell, None at exit 0."""
    gate = build["gate"]
    if gate is None:
        return "%s names no check" % build["file"]
    if gate["exit"] is None:
        return "check %s still runs" % gate["id"]
    return "check %s exit %d, not green" % (gate["id"], gate["exit"]) if gate["exit"] else None


def holds(row, git, build):
    """Past a green `build`, the first hold on `ready`: its job's start dirt, the
    job's head where the tip neither is it nor passes it by `Gate-Land` or `history/`-only
    commits, the worktree's dirt; None for none. A result with no `head` or no `dirty`
    leaves that hold unasked; the job's command is not compared. a present `start`
    that is not an int holds, the result malformed; null too."""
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
    # a worktree git still lists whose folder is gone gives no dirt to read
    tree = row.get("worktree")
    if tree and not os.path.isdir(tree):
        return "worktree %s is missing" % tree
    if row.get("dirty"):
        return "worktree %s dirty %d" % (row["worktree"], row["dirty"])
    return None


def judged(row, git, build):
    """The stage table from `ruling` down, on `build`: (word, text, command, record file).
    `ready` also asks the newest build record's gate at exit 0, else `reviewed` names it;
    then its job's dirt and head, and the worktree's dirt (`holds`)."""
    reviews = row["rec"]["reviews"]
    # only the newest review reaches past its end through stamp's commits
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
    # where main's Makefile has a `stamp` target the landing readies the branch, so
    # the merge base no longer holds `ready` back (design/16 section 4 item 3)
    if (current or row["stamp"]) and row["rec"]["merge"]:
        newest = row["rec"]["builds"][-1]
        held_back = unchecked(newest) or holds(row, git, newest)
        if held_back:
            return "reviewed", held_back, None, newest["file"]
        # each part quoted for a POSIX shell, so a pasted line is four words
        command = "agentik session gate land " + " ".join(
            shlex.quote(part) for part in (row["path"], row["branch"], row["tip"], merge))
        return "ready", None, command, MERGE
    if row["tip"] and not current and not row["stamp"]:
        return "reviewed", "phase 2: merge main into %s" % row["branch"], None, review["file"]
    return "reviewed", merge, None, review["file"]


def owed_next(box, left):
    """`owed: <box> (+<left>)`, the box cut at BOX_CAP characters, no `(+0)`."""
    box = box if len(box) <= BOX_CAP else box[:BOX_CAP - 3] + "..."
    return "owed: %s%s" % (box, " (+%d)" % left if left else "")


def word(row, git):
    """(word, text, command, record) for an open row, its `waits` already read."""
    rec = row["rec"]
    builds = rec["builds"]
    if row["landing"]:
        record = builds[-1]["file"] if builds else ROW
        if row["pushed"]:
            owed = rec["owed"]
            # every box ticked, the verb that writes the done cell
            # the first open box by its text, cut, and the count left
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
    # past the last recorded head, or the covering review's slice end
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
    """`level <L> differs from <from>'s <M>`, or None when the source holds no level."""
    source, level = row["rec"]["cells"].get("from", ""), first(row["level"])
    m = FROM_HANDOFF.match(source)
    found = None
    if m:
        order = repos.order()
        if order is None:
            return None
        step = next((s for s in order[1] if s["n"] == int(m.group(1))), None)
        if step is None:
            return None
        for n, kind, payload, joined in order[0]:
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
        found = most_urgent([i["level"][1:] for i in scanned(read_text(path))[0]
                             if i.get("id") in ids and i["level"]])
    if found is None or found == level:
        return None
    return "level %s differs from %s's %s" % (level, m.group(0), found)


def unread_of(rec):
    """One contradiction a token of the STATEMENTS item that is not read."""
    return ["%s cell: `%s` is not <repo>/<N.K>" % (STATEMENTS, token) for token in rec["refused"]]


def stale_of(row, git, repos):
    """The contradictions of an open row, in order; a refused statement token's last."""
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


def asks_of(root):
    """(open asks, skipped) of the `sessions` folder beside `root`, each ask
    {kind, level, row, file}, S1 to S4 then no level, each level by file name. A `DESK-`
    link is not read through; it, and a file with no table once read as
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
        except (Unreadable, OSError):
            text = ""
        # `utf-8-sig`, one leading byte-order mark dropped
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


def line_of(row):
    """One line a row, a part with nothing to say left out."""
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
    """A text line less its terminal escapes and control characters, as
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


def cut(line):
    """`line`, cut at LINE_CHARS characters to end `...`."""
    return line if len(line) <= LINE_CHARS else line[:LINE_CHARS - 3] + "..."


def findings_of(lines):
    """Each finding's title under the first level-2 heading that opens `Findings`:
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
        run = RUN.match(s)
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
    """a `built` or `to rule` row's block of at most BLOCK_BYTES bytes: its first
    line, its record's table lines and its findings' titles, then `and <k> more`."""
    path = os.path.join(row["folder"], row["record"])
    try:
        text = read_text(path).splitlines()
    except (Unreadable, OSError):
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
    """The committer time of the branch's first commit past its merge base; 0 for
    none."""
    if not (row["base"] and row["tip"]):
        return 0
    got = git.run("log", "--reverse", "--format=%ct", "%s..%s" % (row["base"], row["tip"]))
    first_line = (got or "").strip().split("\n", 1)[0].strip()
    return int(first_line) if first_line.isdigit() else 0


def ready_groups(opened, repos):
    """[(checkout, ready rows)], repo by repo in the read's order, the oldest row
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


def push_in_usage(text):
    """True where the parser's own `usage:` block, read whole across its wrapped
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


def skipped_lines(skipped):
    return ["skipped (%s): %s%s" % (group["why"], "" if group["repo"] is None
                                    else group["repo"] + ": ", ", ".join(group["rows"]))
            for group in skipped]


class Targets:
    """The repository of this machine a row's repo cell means, by its identity. The cell's first
    word is the product itself, else a target the product's repository registers, else a records
    name bound here, else `hq` or the product's short name, both of them the product. A folder's
    name never answers, so one that has none of these does not resolve (None)."""

    def __init__(self, conn):
        self.conn, self.found, self.registry = conn, {}, {}
        self.scoped = state_db.schema_version(conn) >= 3

    def of(self, item):
        """The repository an item's work is done in; the product's where its cells name none."""
        cell = bare(item.get("target_repo") or item.get("handoff_repo") or "")
        return self.named(item.get("product_id"), first(cell) if cell else None)

    def named(self, product, name):
        """`name`, a repo cell's first word, to one of `product`'s rows; None is the product."""
        if not self.scoped or product is None:
            return None
        if (product, name) not in self.found:
            self.found[product, name] = self._resolve(product, name)
        return self.found[product, name]

    def _resolve(self, product, name):
        own = self.conn.execute("SELECT identity FROM repositories WHERE product_id = ?",
                                (product,)).fetchone()
        if own is None or name in (None, product):
            return own[0] if own else None
        if product not in self.registry:
            from . import repo_cli
            try:
                self.registry[product] = repo_cli.discover_targets(state_db._top_of(own[0]))
            except (OSError, UnicodeDecodeError, repo_config.RepoConfigError):
                self.registry[product] = {}
        stub = self.registry[product].get(name)
        if stub is not None:
            path = stub.get("checkout_path") or stub.get("common_dir")
            return _identity(os.path.expanduser(path)) if path else None
        bound = self.conn.execute(
            "SELECT r.identity FROM records_names n JOIN repositories r ON r.id = n.repo_id "
            "WHERE n.name = ?", (name,)).fetchone()
        if bound is None and name in (HOME_CELL, short_name(product)):
            return own[0]
        return bound[0] if bound else None


def _identity(path):
    """The identity (`state_db.repo_identity`) of the repository at `path`, or None; git is asked
    only where the `.git` there is no folder."""
    common = os.path.join(path, ".git")
    if os.path.isabs(path) and os.path.isdir(common) and not os.path.islink(common):
        return repo_config.disk_case(os.path.realpath(common))
    found = state_db.gate_target(path)
    return found.identity if found else None


class Repos:
    """A repo cell's checkout, or why its rows are skipped: the repository `Targets` gives the
    cell of one of `product`'s rows, the records' own being `home`. A row of no product (its
    records name is held, or the store is below schema 3) is skipped as that."""

    def __init__(self, home, records, targets, product, env, memo):
        self.home, self.records, self.gits = home, records, {}
        self.env, self.memo, self.places, self.orders = env, memo, {}, {}
        self.targets, self.product = targets, product

    def where(self, cell):
        cell = first(cell)
        if cell not in self.places:
            self.places[cell] = self._where(cell)
        return self.places[cell]

    def _where(self, cell):
        if not cell:
            return None, "absent"
        if self.targets.named(self.product, None) is None:
            return None, NO_PRODUCT
        found = self.targets.named(self.product, cell)
        path = self.home if found and found == self.targets.named(self.product, None) else \
            state_db._top_of(found) if found else None
        if path is None or not os.path.isdir(path):
            return None, "absent"
        git = self.git(path)
        top = git.top()
        if not top or os.path.realpath(top) != os.path.realpath(path):
            return None, "no checkout"
        return (path, None) if git.tip("main") is not None else (None, "no main")

    def git(self, path):
        if path not in self.gits:
            self.gits[path] = Git(path, self.env, self.memo)
        return self.gits[path]

    def order(self):
        """(gathered lines, steps) of the records' HANDOFF.md, read once; None with none."""
        path = os.path.join(self.records, HANDOFF)
        if path not in self.orders:
            text = read_text(path) if os.path.isfile(path) else None
            self.orders[path] = None if text is None else (gathered(text), build_order(text)[1])
        return self.orders[path]


def batch_landing(git, tip, head):
    """(merge, date) of the merge on main's first-parent line that brought in a row landed
    inside a batch merge, or (None, None): the branch's tip and its newest build's head are both
    on main, and that head is on no first-parent line of it. A tip on main alone proves nothing,
    since a branch with no commit has one."""
    full = git.commit(head) if head else None
    if not (tip and full) or any(entry[0] == full for entry in git.line()):
        return None, None
    if not (ancestor(git, full, "refs/heads/main") and ancestor(git, tip, "refs/heads/main")):
        return None, None
    after = set((git.run("rev-list", "--ancestry-path", "--merges",
                         "%s..refs/heads/main" % full) or "").split())
    return next(((sha, date) for sha, _, date, _ in reversed(git.line()) if sha in after),
                (None, None))


def session_state(env):
    state = env.get("XDG_STATE_HOME") or os.path.join(
        env.get("HOME") or os.path.expanduser("~"), ".local", "state")
    return os.path.join(state, SESSION_STATE)


def jobs_of(conn, ids):
    """{job id: (head, exit, its result file)} of the store's rows for `ids`: one query, by the
    table's key."""
    if not ids:
        return {}
    return {row[0]: row[1:] for row in conn.execute(
        "SELECT job_id, head_sha, exit_code, result_json FROM gate_jobs WHERE job_id IN "
        "(SELECT value FROM json_each(?))", (json.dumps(sorted(ids)),))}


def job_of(job, env, stored):
    """The gate job's result as an object, or None. The store's row is the record of its exit
    and head; the result file adds what the table has no column for (the start's dirt, a load
    flake and its rerun), and is the whole answer where the store has no row."""
    row = stored.get(job)
    path = row[2] if row and row[2] else os.path.join(session_state(env), "gate", job,
                                                      "result.json")
    try:
        with open(path, encoding="utf-8") as handle:
            got = json.load(handle)
    except (OSError, ValueError, RecursionError):
        got = None
    got = got if isinstance(got, dict) else None
    if row:
        got = dict(got or {}, exit=row[1])
        if row[0]:
            got["head"] = row[0]
    return got


def gate_read(gate, env, stored):
    """(gate, result) of the newest build's cell. A running cell takes the result's int `exit`;
    an exit cell keeps its own. A running cell's load flake is decided by its rerun, one link
    only, unless the rerun is itself a load flake, which keeps the first's."""
    if not gate:
        return gate, None
    got = job_of(gate["id"], env, stored)
    if gate["exit"] is not None or got is None:
        return gate, got
    rerun = got.get("rerun")
    if got.get("flake") == FLAKE and isinstance(rerun, str) and JOB_ID.match(rerun):
        again = job_of(rerun, env, stored)
        if again is None or again.get("flake") != FLAKE:
            code = again.get("exit") if again else None
            return {"id": rerun, "exit": code if type(code) is int else None}, again
    code = got.get("exit")
    return (dict(gate, exit=code) if type(code) is int else gate), got


def stored_names(value):
    """A stored `depends_on` cell's row names."""
    return names_of(bare(value or ""))


def stored_statements(value):
    """A stored `statements` cell's `<repo>/<N.K>` tokens."""
    return tokens_of(bare(value or ""))[0]


def closed_item(item):
    """A closed item as `--closed` lists it, from the store alone."""
    done = done_of(bare(item.get("done_raw") or ""))
    if done["state"] == "open":     # closed by the store, or by a line of the done file
        done = {"date": item.get("done_date"), "sha": item.get("landed_sha")}
    tokens, refused = tokens_of(bare(item.get("statements") or ""))
    return {"row": item["key"], "repo": bare(item.get("target_repo") or ""),
            "done": {"date": done["date"], "sha": done["sha"]}, STATEMENTS: tokens,
            "refused": refused, "path": None, "stale": []}


class Reading:
    """One records name read: its root, home, open rows, closed items, skipped rows and asks,
    and the open items with no record folder, which no rule can give a stage."""

    def __init__(self, name, root, home):
        self.name, self.root, self.home = name, root, home
        self.opened, self.shut, self.skipped, self.no_folder = [], [], [], []
        self.asks, self.repos = [], None


def gather(got, items, check):
    """Fill `got` with the open items' records, the closed items and what is skipped. A folder
    that holds a row.md and no item is skipped by name, never passed over: its row.md is
    unreadable, or no import has read it."""
    held = {item["key"]: item for item in items}
    folders = set()
    if got.root is not None and os.path.isdir(got.root):
        folders = {n for n in os.listdir(got.root)
                   if os.path.isfile(os.path.join(got.root, n, ROW))}
    for name in sorted(set(held) | folders):
        item = held.get(name)
        status = item["status"] if item else None
        if status == "withdrawn":
            continue
        if status is not None and status != "open":
            shut = closed_item(item)
            if check:
                shut["path"], why = got.repos.where(shut["repo"])
                if shut["path"] is None:
                    got.skipped.append((first(shut["repo"]), why, name))
            got.shut.append(shut)
            continue
        if name not in folders:
            got.no_folder.append(name)
            continue
        folder = os.path.join(got.root, name)
        try:
            rec = records(folder)
        except (Unreadable, OSError):
            got.skipped.append((None, UNREADABLE, name))
            continue
        if item is None:
            got.skipped.append((None, NOT_IMPORTED, name))
            continue
        cells = rec["cells"]
        row = {"row": name, "folder": folder, "rec": rec, "repo": cells.get("repo", ""),
               "level": cells.get("level", ""), "lifecycle_status": status,
               "branch": first(cells.get("branch", "")) or name}
        row["path"], why = got.repos.where(row["repo"])
        if row["path"] is None:
            got.skipped.append((first(row["repo"]), why, name))
            continue
        got.opened.append(row)


def derive(row, git, repos, known, landed, env, stored, asks, resolver=None):
    """An open row's stage and every field beside it, its git facts already read."""
    rec, builds = row["rec"], row["rec"]["builds"]
    if builds:
        builds[-1]["gate"], builds[-1]["job"] = gate_read(builds[-1]["gate"], env, stored)
    row["waits"] = [d for d in rec["depends_on"] if d in known and d not in landed]
    row["worktree"] = worktree_of(git, row["branch"]) if row["tip"] else None
    row["dirty"] = dirty_of(git, row["worktree"]) if row["worktree"] else None
    row["state"], text, command, row["record"] = word(row, git)
    row["next"] = (text, command)
    row["stale"] = stale_of(row, git, repos)
    row["head"] = builds[-1]["head"] if builds else None
    row["gate"] = builds[-1]["gate"] if builds else None
    row["ruling"] = rec["reviews"][-1]["ruling"] if rec["reviews"] else None
    since = git.commit(row["head"]) if row["head"] else row["base"]
    count = git.run("rev-list", "--count", "%s..%s" % (since, row["tip"])) \
        if since and row["tip"] else None
    row["past"] = int(count) if count and count.isdigit() else None
    row["cut"] = cut_of(row, git, since, resolver) if is_cut(row) else None
    row["asks"] = [ask["file"] for ask in asks if ask["row"] == row["row"]]


def stale_done(git, sha, plain):
    """Why a closed row's sha does not stand, or None: it is on main's first-parent line, a
    merge or, when `plain`, any commit; read from the one log of that line, so no closed row
    costs a git call of its own."""
    at = next((e for e in git.line() if e[0].startswith(sha.lower())), None)
    if at is None:
        return "%s is not on main's first-parent line" % sha
    return None if plain or len(at[1]) > 1 else "%s is not a merge" % sha


def read(conn, items, roots, env=None, check=False, resolver=None):
    """[Reading], one for each records name of the store's `items`, by name: every open item
    with its stage. `roots` gives a name's import root; a name with none has only its stored
    closings, its open items skipped. `check` adds each closed row's own contradictions;
    `resolver` is the caller's records resolver (`records_home`)."""
    env = os.environ if env is None else env
    memo, readings, by_name, targets = {}, [], {}, Targets(conn)
    for item in items:
        by_name.setdefault(item["records_repo"], []).append(item)
    for name in sorted(by_name):
        kept = os.path.realpath(roots[name]) if roots.get(name) else None
        root = os.path.realpath(os.path.join(kept, ROOT)) if kept else None
        top = Git(kept, env, memo).top() if kept else None
        home = os.path.realpath(top) if top else kept
        got = Reading(name, root, home)
        got.repos = Repos(home or os.sep, kept or os.sep, targets,
                          by_name[name][0].get("product_id"), env, memo)
        unread = []
        if root and not check:
            got.asks, unread = asks_of(root)
        gather(got, by_name[name], check)
        stored = {}
        for path in sorted({row["path"] for row in got.opened}):
            gates = [row["rec"]["builds"][-1]["gate"] for row in got.opened
                     if row["path"] == path and row["rec"]["builds"]]
            stored.update(jobs_of(conn, {gate["id"] for gate in gates if gate}))
        for row in got.opened:
            facts(row, got.repos.git(row["path"]))
        landed = {r["row"] for r in got.opened if r["landing"]} | {r["row"] for r in got.shut}
        known = {r["row"] for r in got.opened} | landed | {n for _, _, n in got.skipped}
        for row in got.opened:
            derive(row, got.repos.git(row["path"]), got.repos, known, landed, env, stored,
                   got.asks, resolver)
        for row in got.shut:
            sha = row["done"]["sha"]
            red = stale_done(got.repos.git(row["path"]), sha, row["path"] == home) \
                if check and sha and row["path"] else None
            row["stale"] = (["done " + red] if red else []) + unread_of(row)
        got.skipped.extend(unread)
        readings.append(got)
    return readings


def takes_push(env):
    """True where the session tool's `gate train --help`, as found on PATH, exits 0 inside
    PROBE_TIMEOUT and says the verb takes `--push`."""
    tool = shutil.which(TRAIN_TOOL, path=env.get("PATH", os.defpath))
    if tool is None:
        return False
    try:
        child = subprocess.Popen([tool, "gate", "train", "--help"], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                 encoding="utf-8", errors="replace", start_new_session=True,
                                 env=dict(env))
    except OSError:
        return False
    try:
        text, _ = child.communicate(timeout=PROBE_TIMEOUT)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except OSError:
            pass
        child.stdout.close()
        child.wait()
        return False
    return child.returncode == 0 and push_in_usage(text or "")


def trains_of(groups, env):
    """[(checkout, {repo, rows, command})] for each checkout with two or more ready rows, no
    branch named twice, where the one probe says `gate train` takes `--push`."""
    many = [(path, rows) for path, rows in groups
            if len(rows) > 1 and len({r["branch"] for r in rows}) == len(rows)]
    if not many or not takes_push(env):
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


def shown(row, name):
    """An open row's object: the old verb's keys, then the item's records name, its stored
    `lifecycle_status` and its derived `stage`, which `state` repeats under the old key."""
    return {"row": row["row"], "repo": row["repo"], "level": row["level"],
            "from": row["rec"]["cells"].get("from", ""), "depends_on": row["rec"]["depends_on"],
            "waits": row["waits"], "state": row["state"], "stale": row["stale"],
            "branch": row["branch"], "worktree": row["worktree"], "tip": row["tip"],
            "dirty": row["dirty"], "past": row["past"], "record": row["record"],
            "head": row["head"], "gate": row["gate"], "ruling": row["ruling"],
            "owed": row["rec"]["owed"], "next": {"text": row["next"][0],
                                                 "command": row["next"][1]},
            "cut": row["cut"], "asks": row["asks"], STATEMENTS: row["rec"][STATEMENTS],
            "records_repo": name, "lifecycle_status": row["lifecycle_status"],
            "stage": row["state"]}


def contradictions(got):
    """([{row, what}] of `--check`, by row; how many rows were walked)."""
    walked = [r for r in got.opened + got.shut if r["path"] is not None]
    return [{"row": r["row"], "what": what} for r in sorted(walked, key=lambda r: r["row"])
            for what in r["stale"]], len(walked)


def document(readings, env=None, check=False, closed=False):
    """The `--json` answer past its `schema` and `ok`. `root` and `home` are the one records
    folder's, null where the store holds several; `records` lists each."""
    env = os.environ if env is None else env
    one = readings[0] if len(readings) == 1 else None
    doc = {"root": one.root if one else None, "home": one.home if one else None,
           "records": [{"records_repo": g.name, "root": g.root, "home": g.home}
                       for g in readings],
           "rows": [shown(r, g.name) for g in readings for r in g.opened],
           "skipped": [s for g in readings for s in skipped_of(g.skipped)],
           "no_folder": [n for g in readings for n in g.no_folder]}
    if check:
        found = [contradictions(g) for g in readings]
        doc.update(checked=sum(n for _, n in found), stale=[s for rows, _ in found for s in rows])
        return doc
    doc["trains"] = [train for g in readings
                     for _, train in trains_of(ready_groups(g.opened, g.repos), env)]
    doc["asks"] = [ask for g in readings for ask in g.asks]
    if closed:
        doc["closed"] = [{k: r[k] for k in ("row", "repo", "done", STATEMENTS)}
                         for g in readings for r in g.shut]
    return doc


def check_lines(readings):
    """(`--check`'s lines, whether a row is stale)."""
    lines, red = [], False
    for got in readings:
        stale, walked = contradictions(got)
        reds = len({s["row"] for s in stale})
        red = red or bool(reds)
        lines.extend("%s  stale: %s" % (s["row"], s["what"]) for s in stale)
        lines.extend(skipped_lines(skipped_of(got.skipped)))
        lines.append("checked %d rows under %s: %d stale" % (walked, got.root, reds))
    return [clean(line) for line in lines], red


def hand_back_lines(readings):
    """`--handbacks`: each `built` or `to rule` row's block."""
    lines = []
    for got in readings:
        found = [line for row in got.opened if row["state"] in ("built", "to rule")
                 for line in handback(row)]
        lines.extend(found or ["no hand-back to rule under %s" % got.root])
        lines.extend(skipped_lines(skipped_of(got.skipped)))
    return [clean(line) for line in lines]


def landing_lines(readings, env=None):
    """`--lines`: each ready row's landing line, or a checkout's one train line."""
    env = os.environ if env is None else env
    lines = []
    for got in readings:
        groups = ready_groups(got.opened, got.repos)
        trains = dict(trains_of(groups, env))
        for path, rows in groups:
            lines.extend([trains[path]["command"]] if path in trains
                         else [r["next"][1] for r in rows])
    return [clean(line) + PUSH_INSTALL for line in lines]


def text_lines(readings, env=None):
    """The answer with no flag, as text: a line a row, what is stale and what a cut builder
    left under it, then the trains, the open asks and what was skipped."""
    env = os.environ if env is None else env
    lines = []
    for got in readings:
        for row in got.opened:
            lines.append(line_of(row))
            lines.extend("  stale: %s" % what for what in row["stale"])
            if row["cut"]:
                lines.extend(cut_lines(row))
        lines.extend("train %s: %s" % (train["repo"], train["command"])
                     for _, train in trains_of(ready_groups(got.opened, got.repos), env))
        if got.asks:
            lines.append("asks: %d open" % len(got.asks))
            lines.extend("  ".join(part for part in (
                "ask", ask["level"], ask["kind"], ask["row"], ask["file"]) if part)
                for ask in got.asks)
        lines.extend(skipped_lines(skipped_of(got.skipped)))
        if got.no_folder:
            lines.append("no record folder, so no stage: " + ", ".join(got.no_folder))
        if not got.opened:
            lines.append("no open rows under %s" % got.root)
    return [clean(line) for line in lines]


# ---- `work list`: the stored rows and what is live beside them -------------------------------

def _trees(git):
    """[(path, branch or None, head)] of a repository's worktrees that are on disk."""
    found, cur = [], {}
    for line in (git.run("worktree", "list", "--porcelain") or "").splitlines() + [""]:
        if line:
            key, _, value = line.partition(" ")
            cur[key] = value
            continue
        if cur.get("worktree") and os.path.isdir(cur["worktree"]):
            branch = cur.get("branch", "")
            found.append((repo_config.disk_case(os.path.realpath(cur["worktree"])),
                          branch[len("refs/heads/"):] if branch.startswith("refs/heads/")
                          else branch or None, cur.get("HEAD")))
        cur = {}
    return found


def _matched(item, trees):
    """The worktree on the item's branch, else the one its key names."""
    branch = first(bare(item.get("branch") or ""))
    return next((t for t in trees if branch and t[1] == branch), None) or next(
        (t for t in trees if item["key"] in (t[1], os.path.basename(t[0]))), None)


def _tips(git):
    """{branch: its tip} of a repository."""
    lines = (git.run("for-each-ref", "--format=%(objectname) %(refname)", "refs/heads")
             or "").splitlines()
    return {ref[len("refs/heads/"):]: sha for sha, _, ref in (ln.partition(" ") for ln in lines)}


def _pasts(git, wanted):
    """{item id: its worktree's commits past its `base` cell} of one repository's `wanted`,
    [(item id, base, branch or None, worktree)]: one git call for them all, and one in the
    worktree only where that call has no answer: a base that names no commit or is relative to
    the worktree's HEAD, a detached worktree, a git older than 2.41."""
    wanted = [(ident, base, branch, tree) for ident, base, branch, tree in wanted
              if base and " " not in base and not base.startswith("-")]
    shared = [(base, branch) for _, base, branch, _ in wanted
              if branch and not base.startswith(("HEAD", "@"))]
    bases = list(dict.fromkeys(base for base, _ in shared))
    on_branch = [branch for _, branch in shared]
    out = git.run("for-each-ref", "--format=%(refname)" + "".join(
        "%%09%%(ahead-behind:%s)" % base for base in bases), *[
            "refs/heads/" + branch for branch in on_branch]) if on_branch else None
    ahead = {}
    for line in (out or "").splitlines():
        ref, *counts = line.split("\t")
        for base, count in zip(bases, counts):
            ahead[(ref, base)] = int(count.split()[0])
    found = {}
    for ident, base, branch, tree in wanted:
        count = ahead.get(("refs/heads/%s" % branch, base))
        if count is None:
            text = git.at(tree).run("rev-list", "--count", "%s..HEAD" % base)
            count = int(text) if text and text.isdigit() else None
        found[ident] = count
    return found


def _dirt(git):
    out = git.run("--no-optional-locks", "status", "--porcelain=v1", "--untracked-files=all",
                  "--no-renames")
    return None if out is None else len([line for line in out.splitlines() if line.strip()])


def _asked(call, *args):
    """A call's answer, None where git did not give one: one repository's failure is a null
    beside its own rows, never the end of the list."""
    try:
        return call(*args)
    except Unreadable:
        return None


GATE_COLUMNS = ("job_id", "repo_path", "head_sha", "label", "state", "exit_code", "started_at",
                "ended_at", "log_path")
GATE_KEYS = ("id", "repo", "head", "label", "state", "exit", "started_at", "ended_at", "log")
GATE_ORDER = " ORDER BY max(coalesce(started_at, ''), coalesce(ended_at, '')) DESC, rowid DESC"
# The jobs of one repository, and those of none known. `+` keeps the two indexes of `label` and
# `repo_path` before the repository's own, which would read all its jobs.
GATE_QUERY = ("SELECT %s, target_repo_id FROM gate_jobs WHERE (label IN "
              "(SELECT value FROM json_each(?)) OR repo_path IN (SELECT value FROM json_each(?))) "
              "AND (+target_repo_id = (SELECT id FROM repositories WHERE identity = ?) "
              "OR +target_repo_id IS NULL)" % ", ".join(GATE_COLUMNS)) + GATE_ORDER
CURRENT, STALE, UNKNOWN = "current", "stale", "unknown"


def _unknown_gate(candidates):
    """The gate of an item whose job cannot be told: the jobs it may be, and no result."""
    return dict(dict.fromkeys(GATE_KEYS), against_tip=UNKNOWN, candidates=list(candidates))


def gates_in(conn, repo, wanted):
    """{item id: its gate job} for one target repository's `wanted`, [(item id, key, worktree path
    or None, tip or None)], by one query over both indexes. An item's jobs are those that ran in
    `repo`, labelled by its key or run in its worktree: the newest that checked the tip, else the
    newest, older than the tip. A job of no known repository with its label is a candidate."""
    rows = conn.execute(GATE_QUERY, (json.dumps([key for _, key, _, _ in wanted]), json.dumps(
        [path for _, _, path, _ in wanted if path]), repo)).fetchall()
    by_label, by_path, lost = {}, {}, {}
    for at, row in enumerate(rows):
        job = dict(zip(GATE_KEYS, row))
        if row[-1] is None:
            lost.setdefault(job["label"], []).append(job["id"])
            continue
        by_label.setdefault(job["label"], []).append((at, job))
        by_path.setdefault(job["repo"], []).append((at, job))
    found = {}
    for ident, key, path, tip in wanted:
        mine = dict(by_label.get(key, []) + (by_path.get(path, []) if path else []))
        mine = [mine[at] for at in sorted(mine)]
        now = next((job for job in mine if tip and job["head"] == tip), None)
        if now:
            found[ident] = dict(now, against_tip=CURRENT, candidates=[])
        elif mine and tip and all(job["head"] for job in mine):
            found[ident] = dict(mine[0], against_tip=STALE, candidates=[])
        elif mine or key in lost:
            found[ident] = _unknown_gate([job["id"] for job in mine] or lost[key])
    return found


def gates_unplaced(conn, wanted, scoped):
    """{item id: its candidates} of all the items whose target does not resolve, `wanted` [(item
    id, key, product)], by one query: the jobs labelled by its key. One in another product's own
    repository is that product's, and is told of and not named."""
    by_label = {}
    for job, label, at in conn.execute(
            "SELECT job_id, label, %s FROM gate_jobs WHERE label IN "
            "(SELECT value FROM json_each(?))" % (
                "(SELECT product_id FROM repositories r WHERE r.id = target_repo_id)" if scoped
                else "NULL") + GATE_ORDER, (json.dumps([key for _, key, _ in wanted]),)):
        by_label.setdefault(label, []).append((job, at))
    return {ident: _unknown_gate([job for job, at in by_label[key] if at in (None, product)])
            for ident, key, product in wanted if key in by_label}


def live(conn, items, env=None):
    """{item id: {worktree, branch, tip, dirty, past, gate}} of the open `items`. Every join is
    inside the one repository `Targets` gives the item: git lists that repository's worktrees and,
    for an item with none, its branches, and reads only the matched worktrees. An item whose
    repository does not resolve has no worktree and no tip, and its jobs are candidates alone."""
    env = os.environ if env is None else env
    targets = Targets(conn)
    opened = [(item, targets.of(item)) for item in items if item["status"] == "open"]
    places = list(dict.fromkeys(repo for _, repo in opened if repo))
    memo, found, by_repo, by_tree, tips = {}, {}, {}, {}, {}
    with concurrent.futures.ThreadPoolExecutor(WIDTH) as pool:
        trees = dict(zip(places, pool.map(
            lambda p: _asked(_trees, Git(p, env, memo)) or [], places)))
        for item, repo in opened:
            got = found[item["id"]] = dict.fromkeys(
                ("worktree", "branch", "tip", "dirty", "past", "gate"))
            tree = _matched(item, trees.get(repo, ()))
            if tree:
                got.update(worktree=tree[0], branch=tree[1], tip=tree[2],
                           dirty=pool.submit(_asked, _dirt, Git(tree[0], env, memo)))
                by_tree.setdefault(repo, []).append(
                    (item["id"], bare(item.get("base") or ""), tree[1], tree[0]))
            elif repo and repo not in tips:
                tips[repo] = pool.submit(_asked, _tips, Git(repo, env, memo))
        pasts = [pool.submit(_asked, _pasts, Git(p, env, memo), wanted)
                 for p, wanted in by_tree.items()]
        for item, repo in opened:
            got = found[item["id"]]
            if repo and not got["worktree"]:
                got["tip"] = (tips[repo].result() or {}).get(
                    first(bare(item.get("branch") or "")) or item["key"])
            by_repo.setdefault(repo, []).append(
                (item["id"], item["key"], got["worktree"], got["tip"]) if repo else
                (item["id"], item["key"], item.get("product_id")))
        for repo, wanted in by_repo.items():
            gates = gates_in(conn, repo, wanted) if repo else \
                gates_unplaced(conn, wanted, targets.scoped)
            for ident, gate in gates.items():
                found[ident]["gate"] = gate
        for got in found.values():
            if got["worktree"]:
                got["dirty"] = got["dirty"].result()
        for past in pasts:
            for ident, count in (past.result() or {}).items():
                found[ident]["past"] = count
    return found


# ---- The wish list's ranks ---------------------------------------------------------------------

def cell_state(cell, names):
    """A state cell as {cell, word, rest, on, n, text}: what a `waiting:` cell waits on (`the
    owner`, `owner`, `row`, `branch`, else null) with its number, and the words after it."""
    split = cell.split(None, 1)
    opening = (split[0][:-1] if split[0].endswith(":") else split[0]) if split else None
    on = n = None
    head = cell.split(";", 1)[0].strip()
    if opening == "waiting" and head.startswith("waiting:"):
        rest = head[len("waiting:"):].strip()
        words = [part.rstrip(",.") for part in rest.split()]
        if rest.startswith("the owner:"):
            on = "the owner"
        elif len(words) >= 2 and words[0] in ("owner", "row") and words[1].isdigit():
            on, n = words[0], int(words[1])
        elif len(words) >= 2 and words[0] in names:
            on = "branch"
    after = "the owner:" if on == "the owner" else ";"
    return {"cell": cell, "word": opening, "rest": split[1].strip() if len(split) > 1 else "",
            "on": on, "n": n, "text": cell.split(after, 1)[1].strip() if after in cell else ""}


def backlog(root):
    """({handoff, order, steps, items}, "") of the records folder `root`: its wish list placed
    into its build order, each item with its rank; (None, why) where there is none to read."""
    nice, handoff = os.path.join(root, NICE), os.path.join(root, HANDOFF)
    if not os.path.lexists(nice):
        return None, "%s holds no %s" % (root, NICE)
    try:
        items = scanned(read_text(nice))[0]
        held = os.path.lexists(handoff)
        order, steps = build_order(read_text(handoff)) if held else (None, [])
    except Unreadable as exc:
        return None, str(exc)
    names = {s["repo"] for s in steps if s["repo"]}
    placed = [i for kind, i in placement(items, steps) if kind == "item"]
    return {"handoff": handoff if held else None, "order": order, "items": placed, "steps": [
        dict({k: s[k] for k in ("n", "line", "title", "done")}, level=s["level"],
             state=cell_state(s["state"], names) if "state" in s else None) for s in steps]}, ""
