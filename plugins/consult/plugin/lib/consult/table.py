"""The checkers' table (packet c1-check R3): one entry a checker, its id, when it applies, its
command, its exits, and how its verdict becomes rows.

No rule of another tool is held here (ADR 1.2): an entry knows the shape of its checker's
lines or data, never what makes one a finding. Each entry's `runs(repo)` gives the runs it makes
in one repository, each a `Run`; `parse(run, code, out, err)` gives the rows of one finished run
as (status, detail, line) triples, where `line` is the checker's own line or None. The five
script checkers run in check's process (cn1-consult-inprocess-m2 R1): an entry's `call(mod, run)`
calls its checker's function and returns a `Found`, the verdict as data, or calls its `main`
where the verdict is reached only there and returns main's exit, its printed lines then parsed.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from .discover import File, Repo

# This module is the one place of the tool's own code that names the three tools and the
# ledger's files, so the public-hygiene scan's sibling row is this file's alone.
LEDGER_TOOL = "agentik-decisions"
SESSION = "agentik-session"
SPEC_TOOL = "agentik-spec"
TOOLS = (LEDGER_TOOL, SESSION, SPEC_TOOL)
LEDGER = "DECISIONS.md"
LEDGER_FOLDER = "decisions"
LEDGER_FILES = (LEDGER, "OPEN-QUESTIONS.md", "PREFERENCES.md")
# each tool's install line, then its own install-cli command, as its doctor words them
REMEDY = {
    LEDGER_TOOL: "claude plugin install decisions@agentik, then /decisions:install-cli",
    SESSION: "claude plugin install session@agentik, then /session:install-cli",
    SPEC_TOOL: "claude plugin install spec@agentik, then /spec:install-cli",
}
# the spec tool's files (packet c9-spec-kinds): a requirements file's two logs beside it, and
# the store's rendered file and its folder at the top
REQUIREMENTS = "requirements"
REQUIREMENT_LOGS = (("--history", "intake.jsonl"), ("--proposals", "proposals.jsonl"))
SPEC_FILE = "SPEC.md"
# the store's folder beside SPEC.md, with it the store's marks at a top (the bounded lookup)
SPEC_FOLDER = "spec"


def inside_remedy(tool):
    """The remedy for `tool` found on PATH inside a repo under review: installing alone does not
    change which command is first on PATH, so the install line is only the way to get one."""
    return ("put an installed %s ahead of the repo's folder on PATH; to get one: %s"
            % (tool, REMEDY[tool]))


WALL = 60
# the block's markers render reads in a companion AGENTS.md
BLOCK_MARK = "<!-- BEGIN GENERATED: %s -->" % LEDGER_FOLDER

FILE_LINE = re.compile(r"^\S[^:]*:\d+: ")            # `file:line: message`
ADR_LINE = re.compile(r"^ADR \d+: ")
RENDER_WARNING = re.compile(r"^render: warning: ")
# n8: the ledger tool's warning about the user's own edit-gates file describes the machine,
# not the repo: check's run shows it once, apart from the repos' rows; the rows themselves stay
# warns, as `review` and `ledger` take them (review 1 B3)
MACHINE_WARNING = re.compile(r"^render: warning: \S*/\.claude/edit-gates\b")
RENDER_LINE = re.compile(r"^render: ")
SIZE_LINE = re.compile(r"^render: \S.* loads [\d,]+ B\b")
BLOCK_SIZE = re.compile(r"^render: the block for \S.* is [\d,]+ B\b")
OVER = re.compile(r"; over by [\d,]+ B")
DIFF_LINE = re.compile(r"^(--- |\+\+\+ |@@ |[ +\-]|$)")
CHARTER_REFUSED = re.compile(r"^\S.*: refused: ")
CHARTER_WARNING = re.compile(r"^\S.*: warning: ")


class Unread(Exception):
    """The run gave no verdict: its output is not the shape its table entry reads."""


class Usage(Exception):
    """A script checker run in-process refused its arguments or could not read its file, as its
    exit outside the table did in a child: the run gave no verdict."""


@dataclass(frozen=True)
class Found:
    """A script checker's verdict as data (R1): whether it is a finding, its rows as (status,
    detail, line) triples, and the line an ok row shows (None for `clean`)."""

    finding: bool
    rows: list[tuple[str, str, str | None]]
    ok: str | None = None


@dataclass(frozen=True)
class Run:
    """One run: `argv` (its command word first, a tool name or a script under checkers/),
    what it is about (a File, or the folder as the report names it), the files it reads, and
    its wall, which a script checker run in this process does not take (R1)."""

    checker: str
    argv: list[str]
    about: File | str
    reads: list[File]
    wall: float = WALL
    tool: str | None = None
    script: str | None = None


def lines(text):
    return [ln for ln in text.splitlines() if ln.strip()]


def ledger_format(path):
    """The ledger's format as the ledger tool tells it (its `format_of` and format 2's
    `located`): "2" where the front matter's first `format:` line says 2 and a `decisions/`
    folder stands beside it, else "1" for no front matter, an unclosed one or no key."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return None
    rows = text.splitlines()
    if rows and rows[0].startswith("\ufeff"):
        rows[0] = rows[0][1:]
    if not rows or rows[0].strip() != "---":
        return "1"
    close = next((i for i in range(1, len(rows)) if rows[i].strip() == "---"), None)
    if close is None:
        return "1"
    for row in rows[1:close]:
        found = re.match(r"format[ \t]*:(.*)$", row)
        if found:
            value = found.group(1).split("#")[0].strip().strip("\"'")
            if value == "2" and os.path.isdir(os.path.join(os.path.dirname(path), LEDGER_FOLDER)):
                return "2"
            return value or "(empty)"
    return "1"


def classify(text, rules, finding):
    """Rows of `text`'s lines by `rules`, (pattern, what) pairs tried in order, `what` one of
    `fail`, `warn`, `note` or `skip`. A `fail` line on a passing exit is a `warn`, since the
    verdict is the checker's; a line no rule knows is a `fail` on a finding exit and a `warn`
    on a passing one, never dropped (R5)."""
    rows = []
    for line in lines(text):
        what = next((w for pattern, w in rules if pattern.search(line)), None)
        if what is None:
            what = "fail" if finding else "warn"
        if what == "skip":
            continue
        if what == "fail" and not finding:
            what = "warn"
        rows.append((what, line, line))
    return rows


def as_json(text):
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        raise Unread("its JSON does not parse")
    if not isinstance(data, dict):
        raise Unread("its JSON is not one object")
    return data


# --- the entries -------------------------------------------------------------------------------

def ledger_of(repo):
    found = repo.find(LEDGER, records=False)
    return found[0] if found else None


def ledger_reads(repo):
    return [f for f in repo.files if f.kind == "ledger" and not f.records] + \
        repo.find("CLAUDE.md", records=False)


def companion(repo):
    """The top AGENTS.md where it holds the block's markers, which render --check reads."""
    out = []
    for f in repo.find("AGENTS.md", records=False):
        try:
            with open(f.path, encoding="utf-8", errors="replace") as fh:
                if BLOCK_MARK in fh.read():
                    out.append(f)
        except OSError:
            pass
    return out


def runs_render_lint(repo):
    led = ledger_of(repo)
    if not led:
        return []
    return [Run("render-lint", [LEDGER_TOOL, "render", "--lint", "--ceiling", "--ledger", led.path],
                led, ledger_reads(repo), tool=LEDGER_TOOL)]


def parse_render_lint(run, code, out, err, finding):
    rules = [(FILE_LINE, "fail"), (ADR_LINE, "fail"), (OVER, "fail"), (BLOCK_SIZE, "skip"),
             (SIZE_LINE, "skip")]
    return classify(out, rules, finding) + classify(err, [(RENDER_WARNING, "warn")], finding)


def runs_render_check(repo):
    led = ledger_of(repo)
    if not led:
        return []
    return [Run("render-check", [LEDGER_TOOL, "render", "--check", "--ledger", led.path], led,
                [led] + repo.find("CLAUDE.md", records=False) + companion(repo), tool=LEDGER_TOOL)]


def parse_render_check(run, code, out, err, finding):
    """The lint's lines each a row; a diff is one row, its two header lines; the size line is
    the lint's to judge, so it is no row here."""
    rows = []
    diff: list[str] = []
    rest = []
    for line in out.splitlines():
        if line.startswith(("--- ", "+++ ")) or diff and DIFF_LINE.match(line) \
                and not RENDER_LINE.match(line):
            diff.append(line)
        else:
            rest.append(line)
    if diff:
        head = "  ".join(ln for ln in diff if ln.startswith(("--- ", "+++ ")))
        rows.append(("fail" if finding else "warn", head, head))
    rules = [(FILE_LINE, "fail"), (ADR_LINE, "fail"), (SIZE_LINE, "skip"), (RENDER_LINE, "fail")]
    rows += classify("\n".join(rest), rules, finding)
    return rows + classify(err, [(RENDER_WARNING, "warn")], finding)


def runs_audit(repo):
    led = ledger_of(repo)
    if not led or ledger_format(led.path) != "1":
        return []
    return [Run("audit", [LEDGER_TOOL, "audit", "--json", "--ledger", led.path], led, [led],
                tool=LEDGER_TOOL)]


def parse_audit(run, code, out, err, finding):
    data = as_json(out)
    rows = []
    for c in data.get("candidates") or []:
        if not isinstance(c, dict):
            raise Unread("a candidate is not an object")
        for m in c.get("marks") or []:
            rows.append(("note", "entry %s (%s): %s %s" % (c.get("number"), c.get("title"),
                                                         m.get("mark"), m.get("evidence")), None))
    for lead in data.get("leads") or []:
        if not isinstance(lead, dict):
            raise Unread("a lead is not an object")
        said = lead.get("evidence") or ", ".join(str(n) for n in lead.get("numbers") or [])
        rows.append(("note", "lead %s: %s" % (lead.get("mark"), said), None))
    return rows + classify(err, [], finding)


def runs_requirements(repo):
    """One run a requirements file: the spec tool's lint, with each log beside it that exists
    (packet c9-spec-kinds R3)."""
    out = []
    for f in repo.files:
        if f.kind != "requirements":
            continue
        argv, reads = [SPEC_TOOL, "lint", f.path], [f]
        folder = os.path.join(REQUIREMENTS, os.path.basename(f.rel)[:-3])
        for flag, name in REQUIREMENT_LOGS:
            log = os.path.join(f.base, folder, name)
            # a log that is a link is not passed: it may lead out of the repo (c9 R10)
            if os.path.isfile(log) and not os.path.islink(log):
                argv += [flag, log]
                reads += repo.find("%s/%s" % (folder, name), records=f.records)
        out.append(Run("requirements-lint", argv + ["--json"], f, reads, tool=SPEC_TOOL))
    return out


def parse_requirements(run, code, out, err, finding):
    """Each finding of the lint's object a row about the file: `refused` a fail, `warning` a
    warn; what makes a finding is the lint's alone (ADR 1)."""
    data = as_json(out)
    if not isinstance(data.get("findings"), list):
        raise Unread("its JSON has no findings")
    rows = []
    for f in data["findings"]:
        if not isinstance(f, dict):
            raise Unread("a finding is not an object")
        # a level other than `warning` is read as `refused`, which a passing exit makes a warn,
        # as classify rules for every checker (the exit carries the verdict)
        what = "warn" if f.get("level") == "warning" or not finding else "fail"
        # the line is the row's `line`; a missing line, rule or message is left out (c9 R10)
        line = f.get("line")
        line = line if isinstance(line, int) and not isinstance(line, bool) else None
        said = [] if line is None else ["line %d" % line]
        said += [str(f[k]) for k in ("rule", "message") if f.get(k) is not None]
        rows.append((what, ": ".join(said), line))
    return rows + classify(err, [], finding)


def runs_spec(repo):
    """One run a repo whose top holds SPEC.md: the spec tool's render --check, about SPEC.md
    (c9 R4a; a `spec/` folder alone is no store, and starts no run)."""
    spec_md = repo.find(SPEC_FILE, records=False)
    if not spec_md:
        return []
    reads = [f for f in repo.files if f.kind == "spec" and not f.records]
    return [Run("spec-check", [SPEC_TOOL, "render", "--check", "--repo", repo.top], spec_md[0],
                reads, tool=SPEC_TOOL)]


def parse_spec(run, code, out, err, finding):
    # each line of the store's lint a row, as classify gives a line no rule knows
    return classify(out, [], finding) + classify(err, [], finding)


def runs_backlog(repo):
    found = repo.find("HANDOFF.md", records=False) + repo.find("HANDOFF.md", records=True)
    return [Run("backlog-check", [LEDGER_TOOL, "backlog", "--check", "--order", f.path, "--json"],
                f, [f], tool=LEDGER_TOOL) for f in found[:1]]


def parse_backlog(run, code, out, err, finding):
    data = as_json(out)
    if not isinstance(data.get("rows"), list):
        raise Unread("its JSON has no rows")
    rows = []
    for r in data["rows"]:
        if isinstance(r, dict) and r.get("red"):
            rows.append(("fail" if finding else "warn",
                         "row %s (%s): %s" % (r.get("n"), r.get("cell"), r.get("red")), None))
    return rows + classify(err, [], finding)


def runs_recordlint(repo):
    found = [f for f in repo.files if f.kind == "backlog" or f.records and f.rel in
             ("HANDOFF.md", "NICE_TO_HAVE.md")]
    if not found:
        return []
    return [Run("recordlint", ["recordlint"] + [f.path for f in found], found[0], found,
                script="recordlint")]


def call_recordlint(mod, run):
    """recordlint's `check(path)` for each file: its lines, and whether they are findings."""
    rows, finding = [], False
    for path in run.argv[1:]:
        try:
            said, bad = mod.check(path)
        except mod.UsageError as exc:
            raise Usage(str(exc))
        if bad:
            rows += [("fail", ln, ln) for ln in said]
        finding = finding or bad
    return Found(finding, rows)


DOCLINT_KINDS = ("charter", "packet", "skill", "agent", "command")


def runs_doclint(repo):
    out = [Run("doclint", ["doclint", "--repo", repo.top], ".",
               [f for f in repo.files if not f.records and f.kind in DOCLINT_KINDS],
               script="doclint")]
    if repo.records:
        out.append(Run("doclint", ["doclint", "--repo", repo.records], repo.records,
                       [f for f in repo.files if f.records and f.kind in DOCLINT_KINDS],
                       script="doclint"))
    return out


def call_doclint(mod, run):
    """doclint's `lint(repo)`: its refusals, each a finding."""
    args = run.argv[1:]
    if len(args) != 2 or args[0] != "--repo":
        raise Usage("unknown arguments: %s" % " ".join(args))
    try:
        refusals = mod.lint(args[1])
    except mod.UsageError as exc:
        raise Usage(str(exc))
    return Found(bool(refusals), [("fail", ln, ln) for ln in refusals])


def charter_key(f):
    name = os.path.basename(f.rel)[:-3]
    date, _, n = name[:10], name[10:11], name[11:].split("-")[0]
    return (date, int(n) if n.isdigit() else -1, name)


def runs_charter(repo):
    found = [f for f in repo.files if f.kind == "charter"]
    if not found:
        return []
    newest = max(found, key=charter_key)
    return [Run("charter-check", [SESSION, "charter", "check", newest.path], newest, [newest],
                tool=SESSION)]


def parse_charter(run, code, out, err, finding):
    # exit 1 is the red of a warning alone, so its warnings are the finding; beside a
    # refusal (exit 2) they stay warnings
    warn_as = "fail" if code == 1 else "warn"
    return classify(err, [(CHARTER_REFUSED, "fail"), (CHARTER_WARNING, warn_as)], finding) + \
        classify(out, [], finding)


def runs_bytes(repo):
    if not os.path.isdir(os.path.join(repo.top, "plugin")):
        return []
    reads = [f for f in repo.files if not f.records and f.rel.startswith("plugin/")
             and f.kind in ("skill", "agent", "command")]
    return [Run("description-bytes", ["plugin-description-bytes", "plugin"], "plugin", reads,
                script="plugin-description-bytes")]


def call_bytes(mod, run):
    """plugin-description-bytes' total against its ceiling is reached only inside its `main`, so
    the call is main's: its exit is the verdict, and what it printed is parsed (R1)."""
    return mod.main(run.argv[1:])


def parse_bytes(run, code, out, err, finding):
    """Its stdout is main's own lines, an entry a file and the total, so no row; each stderr line
    is one, a fail on its finding exit."""
    return classify(err, [], finding)


def runs_readme(repo):
    found = repo.find("README.md", records=False)
    return [Run("readme-top", ["readme-top", "README.md"], f, [f], script="readme-top")
            for f in found]


def call_readme(mod, run):
    """readme-top's `check(lines)` over each file's top, as its `top_of` takes it; the ok row
    shows the first file's passing line."""
    rows: list[tuple[str, str, str | None]] = []
    ok = None
    for name in run.argv[1:]:
        try:
            with open(name, encoding="utf-8", newline=None) as fh:
                top = mod.top_of(fh.read())
        except (OSError, UnicodeDecodeError) as exc:
            raise Usage("%s: cannot read: %s"
                        % (name, getattr(exc, "strerror", None) or "not UTF-8 text"))
        found, counted = mod.check(top)
        rows += [("fail", "%s: top: %s" % (name, what), "%s: top: %s" % (name, what))
                 for what in found]
        if ok is None and not found:
            ok = "%s: top: %d lines, in the form" % (name, counted)
    return Found(bool(rows), rows, ok)


def runs_hygiene(repo):
    # The scanner lists files from this worktree alone.
    return [Run("hygiene", ["hygiene", "--repo", repo.top, "--json"], ".",
                [f for f in repo.files if not f.records], script="hygiene")]


def call_hygiene(mod, run):
    """hygiene's verdict is its `main`'s: the private list, the allow list and the records'
    declaration it reads are put together there, so the call is main's, and its JSON is read."""
    return mod.main(run.argv)


def parse_hygiene(run, code, out, err, finding):
    data = as_json(out)
    if not isinstance(data.get("files"), list):
        raise Unread("its JSON has no files")
    rows = []
    if finding:
        for f in data["files"]:
            if isinstance(f, dict):
                rows.append(("fail", "%s: %s, %s line(s)" % (f.get("path"), f.get("group"),
                                                            f.get("lines")), None))
    return rows + classify(err, [], finding)


def ok_detail(checker, code, out, err):
    """The line an `ok` row shows: the checker's own passing line where it prints one."""
    if checker == "description-bytes":
        # main's last stdout line is its total
        return (lines(out) or ["clean"])[-1]
    return "clean"


@dataclass(frozen=True)
class Checker:
    id: str
    applies: str
    runs: Callable[[Repo], list[Run]]
    ok: tuple[int, ...]
    finding: tuple[int, ...]
    parse: Callable[[Run, int, str, str, bool], list[tuple[str, str, str | None]]] | None
    call: Callable[[object, Run], int | Found] | None = None


# id, when it applies, its runs, its passing exits, its finding exits, its parse; a script
# checker's call in this process (R1), with no parse where the call gives its verdict as data;
# an entry with a `call` keeps the contract of inprocess.py
TABLE = (
    Checker("render-lint", "the repo has a ledger", runs_render_lint, (0,), (1,), parse_render_lint),
    Checker("render-check", "the repo has a ledger", runs_render_check, (0,), (1,),
            parse_render_check),
    Checker("audit", "a format-1 ledger", runs_audit, (0,), (), parse_audit),
    Checker("requirements-lint", "a requirements file is found; one run a file",
            runs_requirements, (0,), (1,), parse_requirements),
    Checker("spec-check", "the top holds SPEC.md or spec/", runs_spec, (0,), (1,), parse_spec),
    Checker("backlog-check", "a HANDOFF.md is found", runs_backlog, (0,), (1,), parse_backlog),
    Checker("recordlint", "a backlog file is found", runs_recordlint, (0,), (2,), None,
            call_recordlint),
    Checker("doclint", "always, and over the records folder when it is out", runs_doclint, (0,),
            (2,), None, call_doclint),
    Checker("charter-check", "a charter is found; the newest alone", runs_charter, (0,), (1, 2),
            parse_charter),
    Checker("description-bytes", "plugin/ exists", runs_bytes, (0,), (1,), parse_bytes,
            call_bytes),
    Checker("readme-top", "README.md exists", runs_readme, (0,), (1,), None, call_readme),
    Checker("hygiene", "always", runs_hygiene, (0,), (1,), parse_hygiene, call_hygiene),
)
JSON_CHECKERS = ("audit", "requirements-lint", "backlog-check", "hygiene")
