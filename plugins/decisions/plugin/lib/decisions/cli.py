"""agentik decisions: the command line over one sectioned DECISIONS.md per repo, its open
questions and its records. Six verbs serve the ledger: show, find, new, ask, answer and
render, plus init, doctor and the reads and writes of a repo's records.

`agentik decisions --help` is one line a verb, the verbs `describe --json` lists, and the
paragraphs of LEDGER and EXIT_SUMMARY; each verb's own `--help` gives its forms and
paragraph from DETAIL, its flags, and its exit codes from EXITS (packet ux13-decisions-help).
An unknown verb names the nearest one, as the door does (GUIDE section 10).
"""

import argparse
import contextlib
import difflib
import os
import re
import sys
import textwrap

from agentik_term import term

from .analyze import cmd_analyze
from .answer import cmd_answer
from .audit import cmd_audit, cmd_edits
from .backlog import cmd_backlog
from .questions_read import cmd_questions
from .reply import cmd_reply
from .expire import cmd_expire
from .ask import cmd_new
from .selector import cmd_ask
from .common import VERSION, Refusal, records_reset
from .doctor import cmd_doctor
from .init import cmd_init
from . import batchaccept, format2, format2_ask, format2_prefs, format2_questions, migrate
from .ledger import FormatRefusal, display, format_guard, locate
from .lookup import cmd_find, cmd_show
from .plug import answer_failure, cmd_describe
from .plug import schema_of as plug_schema
from .plug import verbs as described_verbs
from .render import cmd_render
from .rows import cmd_rows

__all__ = ["build_parser", "main", "alias_note", "VERBS", "ALIAS", "NOTE", "DETAIL", "EXITS", "GROUPS"]

# agentik-r1 4.3: the old name runs the same code until 2026-12-31; a person at a
# terminal is told once, and pipes, hooks and gates see nothing.
ALIAS = "decisions"
NOTE = "decisions: renamed; use 'agentik decisions …' (ends 2026-12-31)\n"

# ux13 R1: the top help's paragraphs below its verb lines
LEDGER = """\
the ledger and the records:
  The ledger is --ledger PATH, else DECISIONS.md at the git top level of the working
  directory; backlog, expire, analyze, rows and describe read no ledger and ignore it, and
  questions ignores it, reading the DECISIONS.md beside each REPO's file. A repo's records
  (OPEN-QUESTIONS.md and its .new.lock, NICE_TO_HAVE.md, HANDOFF.md, the done and overflow
  files under history/, and history/rows) are at its git top, or under the folder its
  clone's git config key `agentik.records` names; a clone whose tree says its records are
  out and that sets no key reads none and writes none, and a key that does not resolve
  refuses. --ledger, --into, --root and --order still name their own paths.
  The tool is `agentik-decisions`, run as `agentik decisions`; the old name `decisions`
  runs it until 2026-12-31 and, with stderr a terminal, says so in one line (agentik-r1 4.3).
"""

EXIT_SUMMARY = """\
exit codes:
  0  done
  1  a check said no
  2  usage, an unknown verb, a refusal or a failed precondition
  each verb's --help gives its own cases
"""

# ux13 R2: each verb's forms and paragraph, the top help's at 7ca7b76, for its own --help
DETAIL = {
    "show": """\
show <n>... | --area NAME
    entries verbatim under their heading, or a whole `###` subsection (a case-insensitive
    prefix; a leading "The " may be left out); on a format-2 ledger, a number only the
    archive holds prints its lines in decisions/archive/, and --area also reads the
    archive's legacy text, its numbered headings marked `legacy`; --json, on a format-2
    ledger whose lint is clean, prints one JSON object of the ADR files in decisions/, or
    of those named: each one's status and whether it is in force (design/adrs-json.md)""",
    "find": """\
find WORD
    `N Title (area or section)` for each entry whose title or body holds WORD, ignoring
    case: the area for an entry in force, else its section; `L<line> <heading> (legacy)`
    for a block below the legacy marker that holds it; on a format-2 ledger, also each
    block of the archive's legacy text, and each line with no number of the archived
    ledger, a superseded line among them, that holds it""",
    "new": """\
new --title T --stands S --choice C --option "L: E" ... --recommend R [--report P]
    the four-part question in OPEN-QUESTIONS.md, 2 to 4 options the first recommended, and
    its Proposed line in the ledger; on a format-2 ledger, the question alone under the next
    free number""",
    "ask": """\
ask [N... | P<n>...] [--format claude|agy] [--again]
    the open questions, rendered once through respeak and written back, as
    AskUserQuestion calls (default) or Antigravity ask_question calls (--format agy); on a
    format-2 ledger, the question file alone is written; a `Preference` question asks
    about each preference with two departures or more since its last change, at most
    four, and P<n> asks one alone; a last `Accept` question asks the drafts ready to
    accept, as `accept --preview` prints them; --again renders each asked question
    again, a kept render too""",
    "answer": """\
answer N (--pick L | --other T) --source S [--text P | --add S]
    (--area A | --amends M [--shorter] [--title T] [--move-to A] | --no-entry)
    [--into PATH] [--every-turn] [--preview | --dry-run]
    the owner's answer: entry N, an amendment or none; the question leaves, an Answered
    line stays; A resolves as `show --area` does, or is new; --title replaces M's bold
    title; --move-to moves the amended entry under A; --every-turn lets it grow the
    block under Every session, or the tree's file; --preview prints the entry, each diff
    and the bytes and writes nothing; on a format-2 ledger, (--area A | --no-entry) alone:
    a pick of the first option accepts draft N, and any other pick leaves it and appends
    the answered line to decisions/answered.md""",
    "render": """\
render [--scope tree] [--into PATH] [--check | --lint | --fold-tails | --repair] [--ceiling]
    the lint, then the generated block in the CLAUDE.md beside the ledger, or in PATH;
    --scope tree writes the ledger's `Every session of the tree` alone, the whole file,
    into the CLAUDE.md of the folder that holds the repo; --check and --lint print the
    file's loaded bytes beside its ceiling, and --ceiling fails a file over it;
    --fold-tails first writes each tail in force in form T2, once HEAD holds the ledger;
    --repair completes a stopped format-2 write from its journal, sweeps stray temp files
    and drops duplicate adr log lines and blank lines, then renders; it acts only on the
    ledger's own files, and asks at the terminal before it changes a file""",
    "log": """\
log [N | --area A]
    a format-2 ledger's events from decisions/log.jsonl, oldest first, one line each: all,
    those naming ADR N, or the ADRs of area A; a milestone's open and accept
    lines print in the first form alone; writes nothing""",
    "migrate": """\
migrate --plan [N] | --import [--into PATH] [--preview]
    --plan: what an import of this format-1 ledger as format 2 would do: a line of totals,
    then for each entry in force its bytes, sentences, clause markers, amendments and
    sentences by class (normative, history or evidence); a line that each entry in force
    becomes an ADR in prose; what would become an ADR with no decision or no ADR; the next
    free number; and the ledger's lint problems, which block the import;
    N prints entry N's line and each of its sentences with its class, then the question
    file's line on its own lint problems and the count of the problems that block the
    import: the ledger's lint problems and the numbers too long to hold in its legacy text
    or question file, if any; writes nothing, takes no lock, and runs in any checkout or
    outside git
    --import: the import in one write, under the write lock, in any checkout: each entry in
    force becomes ADR N in prose, its paragraph verbatim as its ## Decision; each numbered
    Superseded line an ADR with an empty ## Decision; the old file and the Answered lines of
    a question file beside it go to decisions/archive/; the log gets a migrate line and one
    import line per ADR; DECISIONS.md becomes the live view and the block is rendered;
    refused, with nothing written, on a format-2 ledger, a lint problem of the ledger or its
    question file, a number too long to hold in the legacy text or the question file, a
    decisions/ folder that holds a file or cannot be listed, an entry numbered 0, an entry
    whose tail holds no date, or an --into file with no block; --into names the file that
    holds the block; --preview writes nothing; commits nothing""",
    "init": """\
init
    an empty ledger at the git top, or at --ledger, and its block in the CLAUDE.md beside
    it; both go on the edit-gates list; refused where a ledger is""",
    "propose": """\
propose --title T --area A [--drawn-from ID]... [--departs-from ID]... | --renumber N
    a format-2 ledger's draft ADR in decisions/proposed/, under the next free number, its
    path printed; --drawn-from and --departs-from write the front-matter keys drawn-from
    and departs-from, each ID P<n>, user:P<n> or tree:P<n>; --renumber N gives draft N the
    next free number, in the main working tree on the ledger's branch""",
    "prefer": """\
prefer add --section S --title T --text X [--replaces user:P<n>|tree:P<n>] --source S
prefer reword P<n> [--section S] [--title T] [--text X] --source S
prefer reverse P<n> --title T --text X --source S
prefer retire P<n> --source S
prefer confirm P<n> --source S
    a format-2 ledger's preference, P<n>, added, reworded, reversed, retired or confirmed
    as worded, which starts its count of departures again: one line
    appended to preferences/log.jsonl and PREFERENCES.md rendered from it, both in the
    folder of the question file; add issues the next P<n>; --replaces names a preference in
    force in the user's or the tree's file; reverse lists the ADRs in force drawn from
    P<n>; --preview prints the line, the four-part checklist but for retire and
    confirm, each warning and the file's diff, and writes nothing""",
    "prefs": """\
prefs [ID...] [--lint] | --drawn ID | --departs ID | --axes
    a format-2 ledger's preferences in force, in the file's order, or those named: one line
    `P<n> Title (section)`, then the paragraph; with the user's or the tree's file above,
    each file under one line, the user's first, its IDs user:P<n> or tree:P<n>; --lint
    checks PREFERENCES.md against its render from the log (I6) and the log's events, and
    prints each warning on stderr; --drawn ID lists the ADRs in force drawn from ID, a
    released ledger's among them; --departs ID counts those that depart from ID since its last
    change; --axes prints the design axes file in effect, the nearest preferences/axes.md
    in the records folder of the repo's, the tree's or the user's ledger (beside the ledger
    unless its records are kept elsewhere), else the plugin's, and names its path or `the
    plugin` on stderr; writes nothing""",
    "challenge": """\
challenge accept LEDGER:N[,N...]...
challenge repair [--ledger PATH] [--into PATH]

Run at a terminal of your own, outside any agent's session: it refuses where an agent's
variable is set or an agent is an ancestor, where an agent is attached to the terminal, and
where the terminal is not shown to be a user's terminal session (utmpx, or a session leader
under login, sshd or a terminal application). It prints the preview and its digest at
/dev/tty, writes a record (a salt and sha256(salt + code), the action, the digest, an expiry
5 minutes on) under ~/.local/state/agentik/code-records, and shows the code at /dev/tty
alone. `accept ... --code CODE` or `render --repair --code CODE` uses it once.
""",
    "accept": """\
accept N... (--source S | --preview)
    a format-2 ledger's drafts N... accepted, all or none: each moves to decisions/, one log
    line each, DECISIONS.md and the block rendered; --preview prints the batch and the
    diffs and writes nothing; in the main working tree on the ledger's branch""",
    "reject": """\
reject N --reason R
    a format-2 ledger's draft N frozen as rejected, moved to decisions/ and logged; its
    number stays taken; in the main working tree on the ledger's branch""",
    "doctor": """\
doctor [--json]
    the interpreter, the tool, the plugin, the provider, the ledger and respeak""",
    "backlog": """\
backlog [REPO...] [--order FILE] [--json]
    each repo's NICE_TO_HAVE.md placed against its HANDOFF.md build order, or FILE's steps
    for that repo or `suite`; writes nothing
backlog --check --order FILE [REPO...] [--write] [--json]
    each row's state cell held against git in its repo (`hq` and `suite` rows in FILE's
    checkout; a row of a REPO absent or not named is skipped); --write moves a landed
    `building` row out to history/handoff-done.md""",
    "questions": """\
questions [REPO...] [--json]
    each repo's OPEN-QUESTIONS.md as one read: each question's state (open, answered or
    unreadable, as `ask` judges it), its options, its Proposed date and its block as
    written, the Answered and Decided counts; a REPO with no file is skipped; no lock, no
    render; writes nothing""",
    "reply": """\
reply N (--pick L | --say T) [--dry-run] [-y | --yes]
    the owner's answer, at a terminal, typed onto question N's own answer line under
    .new.lock: an option's label or one line of text, and nothing else in either file;
    asks once unless --yes; `answer N` then enters it""",
    "expire": """\
expire [REPO...] [--order FILE] [--days N] [--write] [--json]
    the closed NICE items and the S4 ones older than N days (14) on no open step; --write
    appends them to history/NICE-overflow.md and takes them out, once HEAD holds the file;
    dry without it""",
    "analyze": """\
analyze [churn] [REPO...] [--since Nd|YYYY-MM-DD] [--until YYYY-MM-DD] [--json]
    churn from each repo's git history over the window (14 days to now by default): the
    share of lines in records, record commits a landing, commits a charter,
    NICE_TO_HAVE.md's rows; writes nothing""",
    "audit": """\
audit [REPO...] [--tree FILE] [--json]
    the ledger's retire and rewrite candidates, marks P1 to P6 and P8 a lead, Every session
    first with each line's bytes in the block; P5 reads the tree, each REPO, FILE's repos
    or the ledger's git top; on a format-2 ledger, its ADRs in force; writes nothing
audit --edits C [REPO] [--json]
    each commit after C that touches instruction text (CLAUDE.md, DECISIONS.md, AGENTS.md,
    .claude/rules, .claude/settings*.json at the top) without an `instruct:` subject;
    needs no ledger; writes nothing""",
    "rows": """\
rows [check] [--json] [--root DIR] [REPO...]
    each build row's stage, read from its folder under DIR (history/rows at the git top)
    and from git, with its next act and what a cut builder's charter left, and each open
    ask in the sessions folder beside DIR, S1 first; `check` walks open and closed rows for
    contradictions; both write nothing
    --json --closed adds each closed row: its repo, done date and sha, and its statements
    row.md's item `statements`, <repo>/<N.K> comma separated, is each row's statements key
rows --handbacks | --lines [--root DIR] [REPO...]
    --handbacks: each built or to-rule row's record, its table and its findings' titles,
    1,536 bytes a row; --lines: each ready row's landing line and --push --install, one
    train line for a repo's ready rows where the session tool's `gate train` takes --push
rows close ROW [--withdrawn WHY] [--root DIR] [--repo DIR] [--dry-run] [-y]
    a pushed row that owes nothing: its `done` cell and its line in
    history/handoff-done.md, both or neither; --withdrawn gives any open row up, its cell
    alone; it asks first at a terminal, and -y writes without asking""",
    "describe": """\
describe --json | describe config --json [KEY]
    this tool as one JSON object for the suite: its verbs, needs and reads; `config` each
    setting it reads here (no settings file): its value, where it comes from and what
    changes it; writes nothing""",
    "install-cli": """\
install-cli [--prefix P] [--force]
    freeze this plugin's lib/ and write the launcher, its `decisions` link and the
    `agentik` door under P (default ~/.local); a newer command install-cli placed is left,
    one line says so and exits 0; --force places this one over it""",
}

# e8 R1 (n287): each verb's one summary on its group page, a whole phrase of at most two
# wrapped lines; a stanza's text cut at its first `.` ended inside file names and ids
SUMMARY = {
    "show": "entries verbatim under their heading, a whole area, or a number only the archive "
            "holds",
    "find": "each entry whose title or body holds a word, and each legacy block that holds it",
    "log": "a format-2 ledger's events from decisions/log.jsonl, oldest first",
    "new": "the four-part question in OPEN-QUESTIONS.md, and on a format-1 ledger its "
           "Proposed line",
    "ask": "the open questions, rendered once through respeak, as AskUserQuestion or "
           "ask_question calls",
    "answer": "the owner's answer to an open question: a new entry, an amendment or none",
    "render": "the lint, then the generated block in the CLAUDE.md beside the ledger, or in "
              "PATH",
    "init": "an empty ledger and its block in the CLAUDE.md beside it",
    "migrate": "a format-1 ledger's import as format 2, each entry an ADR in prose: its plan, or "
               "the import in one write",
    "backlog": "each repo's NICE_TO_HAVE.md against its build order, or each row's state "
               "against git",
    "questions": "each repo's OPEN-QUESTIONS.md as one read, with each question's state",
    "reply": "the owner's answer, at a terminal, typed onto an open question's answer line",
    "expire": "the closed NICE items and the old S4 ones; --write appends them to "
              "history/NICE-overflow.md",
    "analyze": "churn from each repo's git history over a window, 14 days by default",
    "audit": "the ledger's retire and rewrite candidates, or with --edits the commits that "
             "change instruction text",
    "rows": "each build row's stage from its folder and git, with its next act; `close` "
            "marks a pushed row done",
    "doctor": "the interpreter, the tool, the plugin, the provider, the ledger and respeak",
    "describe": "this tool as one JSON object for the suite, and each setting it reads here",
    "install-cli": "this plugin's lib/ frozen, and its launcher and links written under a "
                   "prefix",
    "propose": "a format-2 ledger's draft ADR in decisions/proposed/, under the next free "
               "number",
    "accept": "a format-2 ledger's drafts accepted, all or none, and DECISIONS.md rendered",
    "challenge": "a one-time code for `accept --code` or `render --repair --code`, shown at "
                 "your own terminal alone",
    "reject": "a format-2 ledger's draft frozen as rejected; its number stays taken",
    "prefer": "a format-2 ledger's preference added, reworded, reversed, retired or "
              "confirmed",
    "prefs": "a format-2 ledger's preferences in force, or those named; --lint checks them",
}

# ux13 R2: each verb's exit codes, the top help's at 7ca7b76, each code under a verb it
# applies to; every verb also exits 2 on usage, as argparse refuses it
EXITS = {
    "show": (("0", "the answer"),
             ("2", "usage, an unknown entry or area, an unreadable ledger; with --json, a "
                   "ledger whose lint fails or a number with no ADR file")),
    "find": (("0", "the answer; no match too"), ("2", "usage, an unreadable ledger")),
    "new": (("0", "the answer"), ("2", "usage, an unreadable ledger, a refusal")),
    "ask": (("0", "the answer"),
            ("2", "usage, an unreadable ledger, a P<n> with fewer than two departures, "
                  "an unknown N or under a held lock")),
    "answer": (("0", "the answer; also when the block write failed after both files were "
                     "written (a warning on stderr names `agentik decisions render`)"),
               ("2", "usage, an unknown entry, an unreadable ledger, a refusal")),
    "render": (("0", "the answer"),
               ("1", "a lint problem, with --check a stale block or an absent tree's file, "
                     "or under --ceiling a file over its ceiling"),
               ("2", "usage, an unreadable ledger, a target that is the ledger itself")),
    "log": (("0", "the answer; nothing to print for an ADR that exists too"),
            ("2", "usage, a format-1 ledger, an unknown ADR or area, N beside --area")),
    "propose": (("0", "the answer"), ("2", "usage, a format-1 ledger, a refusal")),
    "prefer": (("0", "the answer"),
               ("2", "usage, a format-1 ledger, a refused event, a --replaces not in force "
                     "above, a log line that cannot be read or a log holding a refused event; "
                     "nothing written")),
    "prefs": (("0", "the answer; no preferences too"),
              ("1", "`prefs --lint`: a problem, such as PREFERENCES.md differing from its "
                    "render"),
              ("2", "usage, a format-1 ledger, an ID not in force, a log line that cannot "
                    "be read, an axes file in effect with a problem")),
    "challenge": (("0", "the code shown at the terminal, its record written"),
                  ("2", "usage, an agent's session, no terminal of your own, or nothing a "
                        "code would confirm; no code made")),
    "accept": (("0", "the answer"),
               ("2", "usage, a format-1 ledger, a refused ADR, a linked worktree or another "
                     "branch; nothing written")),
    "reject": (("0", "the answer"),
               ("2", "usage, a format-1 ledger, no such draft, a linked worktree or another "
                     "branch; nothing written")),
    "init": (("0", "the answer"), ("2", "usage, a refusal")),
    "migrate": (("0", "`migrate --plan`: the plan; `migrate --import`: the import, written, "
                      "or with --preview printed"),
                ("1", "`migrate --plan`: a plan that lists lint problems of the ledger, or a "
                      "number too long to hold in its legacy text or question file, which "
                      "block the import; `migrate "
                      "--plan N`: entry N's plan and the count of those problems"),
                ("2", "usage, `migrate` without --plan or --import or with both, no ledger, "
                      "a format-2 ledger, an N that names no entry in force, an unreadable "
                      "ledger, an unreadable question file, a records key that does not "
                      "resolve; "
                      "`migrate --import`: a lint problem of the ledger or its question file, "
                      "a number too long to hold in the legacy text or the question file, "
                      "a decisions/ folder that holds a file, an entry numbered 0, a tail with no "
                      "date, an --into file with no block, a failed check, a failed write; "
                      "nothing written")),
    "doctor": (("0", "the answer; a `warn` or `note` never changes the exit"),
               ("1", "a failed check (a `--ledger` naming an absent file fails)"),
               ("2", "usage"),
               ("3", "an unknown check (with no failed check)")),
    "backlog": (("0", "whenever its files could be read"),
                ("1", "`backlog --check`: a stale state cell left"),
                ("2", "usage, a REPO that is not a directory or a file it cannot read as "
                      "UTF-8")),
    "questions": (("0", "whenever its read ran, a lint problem or a skipped REPO too"),
                  ("2", "usage")),
    "reply": (("0", "the answer"),
              ("1", "any refusal: no block N, a filled answer line, no base line or two, a "
                    "lint problem of block N, an unknown or ambiguous label, a --say refused, "
                    "a held lock, no terminal without --yes, a declined question"),
              ("2", "usage"),
              ("2", "inside an agent's session, --yes or the question; --yes where /dev/tty "
                    "does not open; nothing written")),
    "expire": (("0", "whenever its view printed or its move was made"),
               ("2", "usage, a REPO not a directory, `--order` FILE it cannot read, --days "
                     "under 1, or a --write whose NICE_TO_HAVE.md HEAD does not hold, whose "
                     "files changed under it, or that failed")),
    "analyze": (("0", "whenever its view printed"),
                ("2", "usage, a window it cannot read or an argument that is neither an "
                      "analysis nor a directory")),
    "audit": (("0", "whenever its view printed"),
              ("2", "usage, an unreadable ledger, a REPO that is not a directory or `--tree` "
                    "FILE it cannot read, or an `--edits` commit name git cannot resolve")),
    "rows": (("0", "the answer"), ("1", "`rows check`: a stale row"),
             ("2", "usage, a `rows close` refused, declined, or with neither -y nor "
                   "--dry-run where it cannot ask")),
    "describe": (("0", "whenever its read ran"),
                 ("2", "usage, a `describe` without --json or with a word other than "
                       "`config`")),
    "install-cli": (("0", "done, or a newer command install-cli placed left, one line says so"),
                    ("1", "it could not, one line on stderr"), ("2", "usage")),
}

# GUIDE section 10's door: a word is echoed only when it is plain
PLAIN = re.compile(r"[A-Za-z0-9._-]+\Z")
NEAR = 0.6  # difflib's cutoff, as the suite's (row sc4 R4)

GROUPS = (
    ("ledger", ("show", "find", "log", "new", "ask", "answer", "render", "init", "migrate"),
     "read, ask, answer, and render DECISIONS.md"),
    ("records", ("backlog", "questions", "reply", "expire", "analyze", "audit", "rows"),
     "check and maintain repo records and build rows"),
    ("system", ("doctor", "describe", "install-cli"),
     "environment checks, suite metadata, and launcher install"),
    # e7 R1 (n286): format 2's verbs, so the groups hold every verb the parser adds
    # qa4: `challenge` mints the code `accept --code` (and `render --repair --code`) takes
    ("adr", ("propose", "accept", "reject", "prefer", "prefs", "challenge"),
     "propose, accept and reject a format-2 ledger's ADRs and preferences"),
)

JSON_VERBS = frozenset(("doctor", "backlog", "questions", "expire", "analyze", "audit",
                        "rows", "describe"))


def exits_text(name):
    """A verb's epilog: `exit codes:`, then each code's case, wrapped within 100."""
    lines = ["exit codes:"]
    for code, case in EXITS[name]:
        lines += textwrap.wrap(case, 96, initial_indent="  %s  " % code,
                               subsequent_indent="     ")
    return "\n".join(lines)


def _group_map():
    return {name: (verbs_tuple, summary) for name, verbs_tuple, summary in GROUPS}


def top_help(parser):
    """ux13 R1 + ux15: scannable Level-1 help index with groups, verbs, and pointers."""
    rows = described_verbs(parser)  # e7 R2: the parser's own list, no table passed
    plain_mode = term.Mode(surface=term.SURFACE_PLAIN, color=False)
    index_lines = term.format_help_index(
        name="agentik-decisions",
        tagline="%d verbs for DECISIONS.md, open questions and repo records" % len(rows),
        version=VERSION,
        start_title="",
        start_walk=(),
        groups_title="groups:",
        groups=[(gname, ", ".join(gverbs)) for gname, gverbs, _ in GROUPS],
        command_usage=None,
        pointers=(
            ("agentik decisions help flags", "global flags and exit codes"),
            ("agentik decisions help all", "full reference manual"),
        ),
        mode=plain_mode,
        width=100,
    )
    # Insert compact verb list and brief exit codes before the trailing pointers so both
    # three-level discovery and existing `verbs:` / `exit codes:` checks hold.
    ptr_idx = next(i for i, ln in enumerate(index_lines) if ln.startswith("  agentik decisions help flags"))
    head = index_lines[:ptr_idx]
    tail = index_lines[ptr_idx:]
    verb_lines = ["verbs:"] + ["  %-18s%s" % (row["name"], row["summary"]) for row in rows] + [
        "",
        "options:",
        "  -h, --help        this list",
        "  --ledger PATH     the ledger's file, never a folder (default: DECISIONS.md at git top)",
        "  --version         the version, which `doctor` compares with the tool on PATH",
        "",
        "exit codes:",
        "  0  done (warnings pass)",
        "  1  a check or lint failed",
        "  2  usage, an unknown verb, or a refusal",
        "  3  an unknown check",
        "",
    ]
    tail.append("agentik decisions <verb> --help gives the detail: its forms, flags and exit codes.")
    return "\n".join(head + verb_lines + tail) + "\n"


def flags_help():
    """Level-2 help: global flags and standard exit codes."""
    lines = [
        "agentik-decisions: global flags and exit codes",
        "",
        "global:",
        "  --ledger PATH     ledger file, never a folder (default: DECISIONS.md at git top)",
        "  --plain           unornamented plain output, zero ANSI escapes",
        "  --color           emit SGR color even on pipes (for less -R)",
        "  --no-color        disable SGR color (NO_COLOR also disables)",
        "  --ascii           1-column ASCII marks instead of UTF-8 glyphs",
        "  --accessible      static line-per-change mode (CLI_ACCESSIBLE also enables)",
        "  --no-input        disable interactive prompts",
        "  --json            emit clean UTF-8 JSON on stdout (supported verbs)",
        "  -h, --help        show help and exit 0",
        "  --version         show version and exit 0",
        "",
        "exit codes:",
        "  0  done (warnings pass)",
        "  1  a check or lint failed",
        "  2  usage error, unknown verb, or refusal",
        "  3  an unknown check (with no failed check)",
    ]
    return "\n".join(lines) + "\n"


def group_help(group_name):
    """Level-2 help: verbs and descriptions for one group."""
    verbs_tuple, summary = _group_map()[group_name]
    lines = [
        "agentik-decisions: %s (%s)" % (group_name, summary),
        "",
        "%s:" % group_name,
    ]
    for verb in verbs_tuple:
        stanza = DETAIL[verb].splitlines()
        # e7 R1: a stanza's forms are its unindented lines before the first indented one
        # (`prefer` has five); e8 R1 (n287): its summary is SUMMARY's whole phrase
        nforms = next((i for i, ln in enumerate(stanza) if ln[:1].isspace()), len(stanza))
        forms = stanza[:max(nforms, 1)]
        lines.append("  %-18s%s" % (verb, forms[0]))
        lines += ["  %-18s%s" % ("", form) for form in forms[1:]]
        lines += textwrap.wrap(SUMMARY[verb], 76, initial_indent="                    ",
                               subsequent_indent="                    ")
    lines += [
        "",
        "agentik decisions <verb> --help gives one verb's full forms, flags, and exit codes.",
    ]
    return "\n".join(lines) + "\n"


def all_help(parser):
    """Level-3 help: complete reference manual for all groups, verbs, flags, and exit codes."""
    sub_map = parser.verb_parsers
    lines = [
        "agentik-decisions: complete reference",
        "",
        "groups:",
    ]
    for gname, gverbs, gsum in GROUPS:
        lines.append("  %-12s%s (%s)" % (gname, ", ".join(gverbs), gsum))
    lines += ["", flags_help().split("\n", 2)[2].rstrip(), "", LEDGER.rstrip()]
    for verb in sub_map:  # e7 R2: every verb the parser adds, in help's order
        lines += ["", "%s:" % verb]
        lines += ["  " + ln for ln in sub_map[verb].format_help().splitlines()]
    return "\n".join(lines) + "\n"


class _HelpDone(Exception):
    """Help or version output finished cleanly."""

    def __init__(self, code=0):
        super().__init__(code)
        self.code = code


class _UsageRefusal(Exception):
    """Argparse rejected usage; render via refusal_card and exit 2."""

    def __init__(self, message, prog="agentik decisions"):
        super().__init__(message)
        self.message = message
        self.prog = prog


class _Parser(argparse.ArgumentParser):
    """Parser subclass routing help and errors through agentik_term."""

    _term_out = None

    def print_help(self, file=None):
        if self._term_out is not None:
            self._term_out.help_page(self.format_help(), version=VERSION,
                                     tool_name="agentik decisions")
            return
        super().print_help(file=file)

    def error(self, message):
        raise _UsageRefusal(message, self.prog)

    def exit(self, status=0, message=None):
        if message:
            raise _UsageRefusal(message.strip(), self.prog)
        raise _HelpDone(status)

    # d53 R1: groups the usage shows as required, whose check a verb of one format makes
    # once the ledger's format is known
    _shown_required = ()

    @contextlib.contextmanager
    def _showing(self):
        for group in self._shown_required:
            group.required = True
        try:
            yield
        finally:
            for group in self._shown_required:
                group.required = False

    def format_usage(self):
        with self._showing():
            return super().format_usage()

    def format_help(self):
        with self._showing():
            return super().format_help()


class _Top(_Parser):
    """The top parser: its --help is `top_help`, never argparse's list (ux13 R1)."""

    def format_help(self):
        return top_help(self)


class _Stop(Exception):
    """The probe met a usage error; the real parser reports it."""


class _Probe(argparse.ArgumentParser):
    """The top parser's own options alone, with the rest of argv kept as it stands."""

    def error(self, message):
        raise _Stop(message)


def ledger_options():
    """The --ledger option, shared by the top parser, each verb and the probe."""
    ledger = argparse.ArgumentParser(add_help=False)
    ledger.add_argument("--ledger", default=argparse.SUPPRESS,
                        help="the ledger's file, never a folder; the default is DECISIONS.md "
                             "at the git top level")
    return ledger


def first_word(argv):
    """The verb's place in argv, read once the top parser's own options are consumed, so
    argparse's abbreviations (`--led L.md`) and `--ledger=L.md` stand as at main (ux13
    review 1 F1). None where --help or --version comes first, where none is left, or where
    the options do not parse: argparse then answers as it always has."""
    probe = _Probe(prog="agentik decisions", add_help=False, parents=[ledger_options()])
    probe.add_argument("-h", "--help", action="store_true")
    probe.add_argument("--version", action="store_true")
    probe.add_argument("rest", nargs=argparse.REMAINDER)
    try:
        args, _ = probe.parse_known_args(argv)
    except _Stop:
        return None
    if args.help or args.version or not args.rest or args.rest[0] == "--":
        return None
    return args.rest[0]


def unknown_verb(word, err, term_obj=None):
    """ux13 R3 + ux15: `no verb '<word>'`, nearest verb help in `fix`, exit 2."""
    t = term_obj if term_obj is not None else term.Term(err=err, env=os.environ)
    if PLAIN.match(word):
        why = "agentik decisions: no verb '%s'" % word
        near = difflib.get_close_matches(word, list(VERBS), n=1, cutoff=NEAR)
    else:
        why = "agentik decisions: no verb by that name"
        near = []
    fix = "agentik decisions %s--help" % ("%s " % near[0] if near else "")
    t.refusal_card(label="decisions", state="unknown verb", why=why, fix=fix)
    return 2


def build_parser(term_obj=None):
    ledger = ledger_options()
    parser = _Top(prog="agentik decisions", parents=[ledger])
    parser._term_out = term_obj
    parser.add_argument("--version", action="version", version="agentik-decisions %s" % VERSION)
    # ux13 R2: each verb's help holds its forms and paragraph, then its exit codes
    subs = parser.add_subparsers(dest="verb", metavar="<verb>",
                                 parser_class=_Parser)

    parser.verb_parsers = subs.choices

    def add_verb(name, **kwargs):
        sub = subs.add_parser(name, description=DETAIL[name], epilog=exits_text(name),
                              formatter_class=argparse.RawDescriptionHelpFormatter, **kwargs)
        sub._term_out = term_obj
        return sub

    show = add_verb("show", parents=[ledger],
                           help="entries under their heading, one area, or a number only "
                           "the archive holds")
    show.add_argument("numbers", nargs="*", type=int, metavar="n")
    show.add_argument("--area", default=None)
    show.add_argument("--full", action="store_true",
                      help="format 2: also ADR N's `## Context` and `## Consequences`")
    show.add_argument("--json", action="store_true",
                      help="format 2: one JSON object of the ADRs, or of those named, each "
                      "one's status and whether it is in force")

    find = add_verb("find", parents=[ledger],
                           help="the title line of each entry holding a word, and the "
                           "archive's legacy text")
    find.add_argument("word")
    find.add_argument("--log", dest="in_log", action="store_true",
                      help="format 2: every line of the files in decisions/, its proposed/ "
                      "and its archive/ that holds WORD, as path:line: text")

    new = add_verb("new", parents=[ledger],
                          help="the four-part question and its Proposed line")
    new.add_argument("--title", required=True)
    new.add_argument("--stands", required=True, help="where things stand")
    new.add_argument("--choice", required=True, help="the choice, ending in `?`")
    new.add_argument("--option", action="append", dest="options", metavar="'LABEL: EFFECT'",
                     help="an answer and what it sets in motion; 2 to 4, the first "
                          "is the recommendation")
    new.add_argument("--recommend", required=True, help="the recommendation")
    new.add_argument("--report", default=None, help="the report the question rests on")

    asks = add_verb("ask", parents=[ledger],
                           help="the open questions as AskUserQuestion calls, in JSON")
    asks.add_argument("numbers", nargs="*", type=asked_arg, metavar="N",
                      help="an open question's or a draft's number; on a format-2 ledger "
                      "also a preference, P<n>")
    asks.add_argument("--format", choices=("claude", "agy"), default="claude",
                      help="JSON shape: claude (AskUserQuestion, default) or agy "
                           "(Antigravity ask_question)")
    asks.add_argument("--again", action="store_true",
                      help="render each asked question again, a kept render too")

    answer = add_verb("answer", parents=[ledger],
                             help="the owner's answer to question N, into the ledger")
    answer.add_argument("number", type=int, metavar="N")
    chosen = answer.add_mutually_exclusive_group(required=True)
    chosen.add_argument("--pick", default=None, metavar="LABEL", help="an option's label")
    chosen.add_argument("--other", default=None, metavar="TEXT",
                        help="the owner's own answer, restated")
    answer.add_argument("--source", required=True, help="where the owner answered")
    answer.add_argument("--text", default=None, metavar="P",
                        help="the entry's body only, without its bold title or its (date; "
                        "source) tail, which answer writes; with --amends, the whole body in "
                        "force after the answer")
    answer.add_argument("--add", default=None, metavar="S",
                        help="with --amends, in place of --text: sentences appended to the "
                        "paragraph as it stands")
    # d53 R1: required in the usage; format 1 checks it once the ledger is located, since
    # format 2 needs none of the three
    lands = answer.add_mutually_exclusive_group()
    answer._shown_required = (lands,)
    lands.add_argument("--area", default=None, metavar="A",
                       help="entry N last under ### A: an exact name, else a unique prefix, a "
                       "leading \"The\" left out; a name no heading matches is a new area")
    lands.add_argument("--amends", type=int, default=None, metavar="M",
                       help="replace entry M's paragraph")
    lands.add_argument("--no-entry", action="store_true", help="an answer that sets no entry")
    answer.add_argument("--shorter", action="store_true",
                        help="with --amends: let through a --text that drops a sentence of "
                        "the old paragraph")
    answer.add_argument("--title", default=None, metavar="T",
                        help="with --amends: entry M's new bold title, in place of its own")
    answer.add_argument("--move-to", default=None, metavar="A",
                        help="with --amends: move the amended entry last under ### A, "
                        "resolved as --area is")
    answer.add_argument("--every-turn", action="store_true",
                        help="let through an answer that makes the block, loaded on every "
                        "turn, larger under Every session, or the tree's file larger")
    answer.add_argument("--into", default=None,
                        help="the CLAUDE.md block's target; the default is beside the ledger")
    # ux8 R3: --dry-run, every other verb's spelling, beside --preview
    answer.add_argument("--preview", "--dry-run", dest="preview", action="store_true",
                        help="make every check, then print the entry, the diff of each file "
                        "render would change and its bytes beside the ceiling; write nothing")

    render = add_verb("render", parents=[ledger],
                             help="the lint, then the block rewritten in a CLAUDE.md")
    render.add_argument("--into", default=None,
                        help="the target; the default is the CLAUDE.md beside the ledger, "
                        "or under --scope tree the folder's")
    render.add_argument("--scope", choices=("repo", "tree"), default="repo",
                        help="tree: the ledger's `Every session of the tree` alone, the whole "
                        "file, into the CLAUDE.md of the folder that holds the repo")
    render.add_argument("--draft", default=None, metavar="DRAFT",
                        help="with --lint: also what the target would load with DRAFT's "
                        "text in its place, its own block and its folder's imports; "
                        "writes nothing")
    render.add_argument("--ceiling", action="store_true",
                        help="with --check or --lint: exit 1 when the file loads more than "
                        "its ceiling")
    render.add_argument("--agents-md", action="store_true",
                        help="also seed or update AGENTS.md beside CLAUDE.md")
    mode = render.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true",
                      help="write nothing; print the diff, exit 1 when stale")
    mode.add_argument("--lint", action="store_true", help="the lint alone")
    mode.add_argument("--fold-tails", action="store_true",
                      help="rewrite each tail in force in form T2, then the block")
    render.add_argument("--code", default=None, metavar="CODE",
                        help="with --repair: the one-time code `agentik decisions challenge "
                        "repair` showed at your own terminal, in place of the code typed there")
    mode.add_argument("--repair", action="store_true",
                      help="complete a stopped format-2 write, sweep stray temp files and "
                      "drop duplicate log lines, then render")

    log = add_verb("log", parents=[ledger],
                   help="a format-2 ledger's events, oldest first; writes nothing")
    log.add_argument("target", nargs="?", default=None, metavar="N", help="ADR N")
    log.add_argument("--area", default=None, metavar="A", help="the ADRs of area A")

    # d64 R1, d65 R1: exactly one of `--plan` and `--import`; `--plan` is False when absent,
    # since a bare `--plan` gives None and argparse counts a value equal to the default as
    # not given
    # s4c R3: no flag of `migrate` is read from an abbreviation
    migrate_p = add_verb("migrate", parents=[ledger], allow_abbrev=False,
                         help="--plan [N]: what an import of this format-1 ledger would do; "
                         "--import: the import, in one write")
    which = migrate_p.add_mutually_exclusive_group(required=True)
    which.add_argument("--plan", nargs="?", const=None, default=False, type=int,
                       metavar="N", help="the plan; N: entry N's line and its sentences")
    which.add_argument("--import", dest="import_", action="store_true",
                       help="the import: ADRs, the log, the archive and the live view, in one "
                       "write; commits nothing")
    migrate_p.add_argument("--into", default=None, metavar="PATH",
                           help="with --import: the file that holds the block")
    migrate_p.add_argument("--preview", action="store_true",
                           help="with --import: what it would write; writes nothing")

    init_p = add_verb("init", parents=[ledger],
                      help="an empty ledger and its block in the CLAUDE.md beside it; "
                      "where a ledger is, its block alone")
    init_p.add_argument("--agents-md", action="store_true",
                        help="also seed AGENTS.md beside CLAUDE.md for Antigravity and Auggie")
    init_p.add_argument("--format", choices=("1", "2"), default=None,
                        help="2: a format-2 ledger, its decisions/ folder and its log")

    propose = add_verb("propose", parents=[ledger],
                       help="a format-2 ledger's draft ADR; writes decisions/proposed/ only")
    propose.add_argument("--title", default=None, metavar="T")
    propose.add_argument("--area", default=None, metavar="A")
    propose.add_argument("--renumber", type=int, default=None, metavar="N",
                         help="give draft N the next free number")
    propose.add_argument("--drawn-from", action="append", default=None, metavar="ID",
                         dest="drawn_from",
                         help="a preference the draft draws on, P<n>, user:P<n> or tree:P<n>; "
                         "repeatable")
    propose.add_argument("--departs-from", action="append", default=None, metavar="ID",
                         dest="departs_from",
                         help="a preference the draft departs from, P<n>, user:P<n> or "
                         "tree:P<n>; repeatable")

    prefer = add_verb("prefer", parents=[ledger],
                      help="a format-2 ledger's preference added, reworded, reversed, retired "
                      "or confirmed")
    prefer.add_argument("kind", choices=format2_prefs.preferences.KINDS,
                        metavar="add|reword|reverse|retire|confirm")
    prefer.add_argument("ident", nargs="?", default=None, metavar="P<n>",
                        help="the preference a reword, reverse, retire or confirm names")
    prefer.add_argument("--section", default=None, metavar="S")
    prefer.add_argument("--title", default=None, metavar="T")
    prefer.add_argument("--text", default=None, metavar="X",
                        help="the paragraph: the choice as \"X even over Y\", the reason, "
                        "where it applies and where it yields")
    prefer.add_argument("--replaces", default=None, metavar="user:P<n>|tree:P<n>",
                        help="add: the preference of a file above (user:P<n> or tree:P<n>) "
                        "that this one takes the place of")
    prefer.add_argument("--source", required=True, metavar="S",
                        help="a pointer: a survey item, a question number or a date")
    prefer.add_argument("--preview", action="store_true",
                        help="print the line, the checklist but for retire and confirm, "
                        "each warning and the diff; "
                        "write nothing")

    prefs = add_verb("prefs", parents=[ledger],
                     help="a format-2 ledger's preferences in force; writes nothing")
    prefs.add_argument("idents", nargs="*", metavar="P<n>",
                       help="P<n> beside this ledger, user:P<n> or tree:P<n> above it")
    prefs.add_argument("--drawn", default=None, metavar="ID",
                       help="the ADRs in force drawn from ID")
    prefs.add_argument("--departs", default=None, metavar="ID",
                       help="the accepted ADRs that depart from ID since its last change, "
                       "and their count")
    prefs.add_argument("--lint", action="store_true",
                       help="PREFERENCES.md against its render from the log; exit 1 on a "
                       "problem")
    prefs.add_argument("--axes", action="store_true",
                       help="the design axes file in effect, printed whole; its place on "
                       "stderr")

    accept = add_verb("accept", parents=[ledger],
                      help="a format-2 ledger's drafts accepted, all or none")
    accept.add_argument("numbers", nargs="+", type=batchaccept.accept_arg,
                        metavar="N | LEDGER:N[,N...]",
                        help="a draft's number; or the batch form, `accept LEDGER:N[,N...]... "
                        "[--preview]`, each target a format-2 ledger's file, as --ledger takes "
                        "it, a colon and its drafts' numbers, with no bare N, --ledger or "
                        "--source, each ledger and each folder its lock is in named once. Every "
                        "ledger's batch is printed in the order given, then `batch: sha256 "
                        "<hex>`, SHA-256 over, target by target in the order given, each named "
                        "draft in the order named and then the ledger's decisions/log.jsonl, "
                        "each part a line `<draft|log> <real path> <bytes>` (`-` for an absent "
                        "log) followed by its bytes. Without --preview, every lock is taken, "
                        "every check and the digest run again, and the batch is written, all "
                        "ledgers or none, only on a code shown at /dev/tty and typed back there; "
                        "refused in an agent's session, or where the digest changed; each ADR's "
                        "source names the terminal and the digest's first 12 characters; exit 2 "
                        "on a refusal, nothing written, and on a write that fails after a first "
                        "ledger, naming those written and not")
    accept.add_argument("--source", default=None, metavar="S",
                        help="who accepted, and where: the owner's answer to question N")
    accept.add_argument("--code", default=None, metavar="CODE",
                        help="the batch form alone: the one-time code `agentik decisions "
                        "challenge accept` showed at your own terminal, in place of the code "
                        "typed there; good once, for 5 minutes, for that batch's digest")
    accept.add_argument("--preview", action="store_true",
                        help="print the batch, the diffs and the block's bytes; write nothing")

    challenge = add_verb("challenge", parents=[ledger],
                         help="a one-time code shown at your own terminal alone")
    challenge.add_argument("action", choices=("accept", "repair"))
    challenge.add_argument("targets", nargs="*", type=batchaccept.accept_arg,
                           metavar="LEDGER:N[,N...]")
    challenge.add_argument("--into", default=None, metavar="PATH")

    reject = add_verb("reject", parents=[ledger],
                      help="a format-2 ledger's draft frozen as rejected")
    reject.add_argument("number", type=int, metavar="N")
    reject.add_argument("--reason", required=True, metavar="R")

    doctor = add_verb("doctor", parents=[ledger],
                             help="check this machine and this repo")
    doctor.add_argument("--json", action="store_true")

    backlog = add_verb("backlog", parents=[ledger],
                              help="each repo's NICE_TO_HAVE.md against its build order")
    backlog.add_argument("repos", nargs="*", metavar="REPO",
                         help="a repo's directory; the default is the folder a plugin of the "
                              "marketplace file registers, above the working directory, that "
                              "holds DECISIONS.md and decisions/, else the git top level")
    backlog.add_argument("--order", metavar="FILE",
                         help="one HANDOFF.md for every REPO: its steps whose `repo` cell "
                              "is the repo's name less `agentik-`, or `suite`")
    backlog.add_argument("--json", action="store_true")
    backlog.add_argument("--check", action="store_true",
                         help="with --order: each row's state cell against git; exit 1 "
                              "on a stale one")
    backlog.add_argument("--write", action="store_true",
                         help="with --check: move each landed `building` row out to "
                              "history/handoff-done.md")

    questions = add_verb("questions", parents=[ledger],
                                help="each repo's open questions as one read; writes nothing")
    questions.add_argument("repos", nargs="*", metavar="REPO",
                           help="a repo's directory; the default is the folder a plugin of the "
                                "marketplace file registers, above the working directory, that "
                                "holds DECISIONS.md and decisions/, else the git top level")
    questions.add_argument("--json", action="store_true")

    reply = add_verb("reply", parents=[ledger],
                            help="the owner's answer typed onto question N's own answer line, "
                            "at a terminal; enters nothing")
    reply.add_argument("number", type=int, metavar="N")
    typed = reply.add_mutually_exclusive_group(required=True)
    typed.add_argument("--pick", default=None, metavar="LABEL", help="an option's label")
    typed.add_argument("--say", default=None, metavar="TEXT",
                       help="the owner's own answer, one line")
    reply.add_argument("--dry-run", action="store_true",
                       help="every check, then the line before and after; writes nothing")
    reply.add_argument("-y", "--yes", action="store_true", help="write without asking")

    expire = add_verb("expire", parents=[ledger],
                             help="move closed and old S4 NICE items to history/NICE-overflow.md")
    expire.add_argument("repos", nargs="*", metavar="REPO",
                        help="a repo's directory; the default is the folder a plugin of the "
                             "marketplace file registers, above the working directory, that "
                             "holds DECISIONS.md and decisions/, else the git top level")
    expire.add_argument("--order", metavar="FILE",
                        help="one HANDOFF.md for every REPO, as backlog takes it")
    expire.add_argument("--days", type=int, default=14, metavar="N",
                        help="an open S4 item older than N days expires; the default is 14")
    expire.add_argument("--write", action="store_true",
                        help="make the move; without it nothing is written")
    expire.add_argument("--json", action="store_true")

    analyze = add_verb("analyze", parents=[ledger],
                              help="what a repo's history says: churn, from git; writes nothing")
    analyze.add_argument("repos", nargs="*", metavar="[churn] REPO",
                         help="the analysis, `churn`, then each repo's directory; the "
                              "default is every analysis of the git top level")
    analyze.add_argument("--since", default=None, metavar="Nd|YYYY-MM-DD",
                         help="the window's start, 00:00:00 UTC; the default is 14d before "
                              "--until")
    analyze.add_argument("--until", default=None, metavar="YYYY-MM-DD",
                         help="the window's end, 00:00:00 UTC; the default is now")
    analyze.add_argument("--json", action="store_true")

    audit = add_verb("audit", parents=[ledger],
                            help="the ledger's retire and rewrite candidates; writes nothing")
    audit.add_argument("repos", nargs="*", metavar="REPO",
                       help="a repo of the tree P5 and P6 read; the default is the ledger's "
                            "git top")
    audit.add_argument("--tree", default=None, metavar="FILE",
                       help='a file {"repos": [{"name": N, "path": P}]} naming the tree\'s repos')
    audit.add_argument("--edits", default=None, metavar="C",
                       help="list each commit after C that touches instruction text without "
                            "an `instruct:` subject, in REPO or the working directory's repo")
    audit.add_argument("--json", action="store_true")

    rows = add_verb("rows", parents=[ledger],
                           help="each build row's stage from its records and git; the read "
                                "and `check` write nothing, `close` writes a row's done cell "
                                "and its done line")
    rows.add_argument("words", nargs="*", metavar="[check] REPO | close ROW",
                      help="`check` first walks open and closed rows for contradictions; "
                           "then each repo's directory a row's repo cell may name; `close` "
                           "first writes ROW's done cell and its line in "
                           "history/handoff-done.md, both or neither")
    rows.add_argument("--root", default=None, metavar="DIR",
                      help="the folder of row folders; the default is history/rows at the "
                           "working directory's git top, whose git top is the home, or under "
                           "the folder its clone's agentik.records names")
    rows.add_argument("--json", action="store_true")
    rows.add_argument("--closed", action="store_true",
                      help="with --json alone: each closed row's repo, done date and sha, and "
                           "statements, read from its folder with no git read")
    rows.add_argument("--handbacks", action="store_true",
                      help="each built or to-rule row's record: its first table's lines and its "
                           "findings' titles, at most 1,536 bytes a row; no --json")
    rows.add_argument("--lines", action="store_true",
                      help="each ready row's landing line and --push --install, alone, the "
                           "oldest first; a repo's ready rows as one train line where the "
                           "session tool's `gate train` takes --push; no --json")
    rows.add_argument("--withdrawn", default=None, metavar="WHY",
                      help="close: give the open row up, `withdrawn <today>: WHY`, one line "
                           "with no |; no done line")
    rows.add_argument("--repo", default=None, metavar="DIR",
                      help="close: the row's checkout, whatever its name")
    rows.add_argument("--dry-run", action="store_true",
                      help="close: print what would be written and write nothing")
    rows.add_argument("-y", "--yes", action="store_true",
                      help="close: write without asking")

    describe = add_verb("describe", parents=[ledger],
                               help="this tool and its settings here, as JSON for the suite; "
                                    "writes nothing")
    describe.add_argument("words", nargs="*", metavar="[config [KEY]]",
                          help="`config`: each setting read here; KEY: that one alone")
    describe.add_argument("--json", action="store_true",
                          help="required: the one form, a JSON object on stdout")

    install = add_verb("install-cli",
                              help="put this plugin's launcher on the terminal's PATH (GUIDE section 10)")
    install.add_argument("--prefix", default=None,
                         help="where bin/ and share/ go; the default is ~/.local")
    install.add_argument("--force", action="store_true",
                         help="place this plugin's command over a newer one install-cli placed")
    return parser


def alias_note(argv0, err):
    """The one renamed line, when the tool runs under its old name and `err` is a terminal."""
    isatty = getattr(err, "isatty", None)
    if os.path.basename(argv0 or "") == ALIAS and isatty is not None and isatty():
        err.write(NOTE)


def _handle_builtin_help(rest, t):
    """Serve zero-I/O three-level `help` without touching ledger or git."""
    topics = [w for w in rest[rest.index("help") + 1:] if w not in ("-h", "--help")]
    parser = build_parser(t)
    if not topics:
        t.help_page(top_help(parser), version=VERSION, tool_name="agentik decisions")
        return 0
    if len(topics) == 1:
        topic = topics[0]
        if topic == "flags":
            t.help_page(flags_help(), version=VERSION, tool_name="agentik decisions")
            return 0
        if topic == "all":
            t.help_page(all_help(parser), version=VERSION, tool_name="agentik decisions")
            return 0
        if topic in _group_map():
            t.help_page(group_help(topic), version=VERSION, tool_name="agentik decisions")
            return 0
        subs = parser.verb_parsers
        if topic in subs:  # e7 R2: every verb the parser adds, format 2's among them
            t.help_page(subs[topic].format_help(), version=VERSION, tool_name="agentik decisions")
            return 0
        shown = topic if PLAIN.match(topic) else "that topic"
        t.refusal_card(label="help", state="unknown topic",
                       why="no help topic '%s'" % shown,
                       fix="agentik decisions help")
        return 2
    t.refusal_card(label="help", state="usage",
                   why="help takes at most one topic",
                   fix="agentik decisions help")
    return 2


def _handle_builtin_version(rest, t):
    """Serve zero-I/O `version` without touching ledger or git."""
    after = rest[rest.index("version") + 1:]
    if not after:
        t.out.write("agentik-decisions %s" % VERSION)
        return 0
    if after in (["-h"], ["--help"]):
        t.help_page([
            "usage: agentik decisions version",
            "",
            "Print the version of agentik-decisions and exit 0.",
        ], version=VERSION, tool_name="agentik decisions")
        return 0
    t.refusal_card(label="version", state="usage",
                   why="version takes no arguments",
                   fix="agentik decisions version")
    return 2


def _refusal_fix(msg, verb):
    if "name one with --ledger" in msg:
        # d64 r1 N8: `migrate` runs only with `--plan`
        return "agentik decisions --ledger DECISIONS.md %s" % (
            "migrate --plan" if verb == "migrate" else verb)
    if "`agentik decisions init` adds it" in msg:
        return "agentik decisions init"
    if "run it again with -y" in msg:
        return "agentik decisions rows close -y"
    return ""


GLOBAL_OPTIONS = frozenset(("--plain", "--color", "--no-color", "--ascii", "--accessible",
                            "--no-input", "--json"))


def _requires_value(active, option):
    """Use the selected verb's grammar, including unique long-option prefixes."""
    actions = active._option_string_actions
    if option not in actions and active.allow_abbrev and option.startswith("--"):
        candidates = [name for name in actions if name.startswith(option)]
        if len(candidates) != 1:
            return False
        option = candidates[0]
    return option in actions and actions[option].nargs is None


def _split_global_flags(argv, env):
    """Keep a required option's literal value and leave JSON validation to the verb."""
    switches, rest = [], []
    parser = active = json_at = None
    for i, arg in enumerate(argv):
        if arg == "--":
            rest.extend(argv[i:])
            break
        head = arg.partition("=")[0]
        if head not in GLOBAL_OPTIONS:
            rest.append(arg)
            continue
        if rest and rest[-1].startswith("-") and "=" not in rest[-1]:
            if parser is None:
                parser = build_parser()
            if active is None:
                active = parser.verb_parsers.get(first_word(rest[:-1]))
            if _requires_value(active or parser, rest[-1]):
                rest[-1] += "=" + arg
                continue
        switches.append(arg)
        if head == "--json":
            json_at = len(rest)
    flags, _ = term.parse_global_flags(switches, env=env)
    if flags["json_mode"] and json_at is not None:
        rest.insert(json_at, "--json")
    return flags, rest


def main(argv=None, out=None, err=None):
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    if argv is None:
        # the launcher's record of what Apple's python added, undone before any child (GUIDE 10)
        with contextlib.suppress(ImportError):
            import agentik_install
            agentik_install.restore_parent_env()
        alias_note(sys.argv[0], err)
        argv = sys.argv[1:]
    argv = list(argv)
    try:
        flags, rest = _split_global_flags(argv, env=os.environ)
    except ValueError as exc:
        fallback = term.Term(out=out, err=err, env=os.environ)
        msg = str(exc)
        if msg.startswith("refused: "):
            msg = msg[len("refused: "):]
        fallback.refusal_card(label="decisions", state="refused", why=msg,
                              fix="agentik decisions --json")
        return term.EXIT_USAGE
    t = term.Term(
        no_color=flags["no_color"],
        env=os.environ,
        out=out,
        err=err,
        plain=flags["plain"],
        force_color=flags["force_color"],
        ascii_mode=flags["ascii_mode"],
        accessible=flags["accessible"],
    )
    records_reset()  # rr4: each call resolves a repo's records afresh
    word = first_word(rest)
    # s4f1 R4: `--title ---`; review r1 N1: only for a verb that takes --title, so every
    # other verb's usage error names the words as given
    if word in TITLED:
        rest = dashed_titles(rest)
    if word == "help":
        return _handle_builtin_help(rest, t)
    if word == "version":
        return _handle_builtin_version(rest, t)
    if word is not None and word not in VERBS and word not in VERBS2:
        return unknown_verb(word, err, term_obj=t)
    try:
        # argparse prints --help and its usage errors through _Parser / _Top onto `t`.
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            parser = build_parser(t)
            # rw2 review 1 F1: `rows` takes its words and options in any order; every
            # other verb's leftover words are refused as `parse_args` refuses them. ak6:
            # `describe config --json KEY` too.
            args, extra = parser.parse_known_args(rest)
            words = args.verb in ("rows", "describe")
            if extra and words and not any(w.startswith("-") for w in extra):
                args.words = list(args.words or []) + extra
            elif extra and args.verb in PREFS2:
                # s4f2 R6: the verb's own --help lists its forms; the top one lists neither
                raise _UsageRefusal("unrecognized arguments: %s" % " ".join(extra),
                                    "agentik decisions %s" % args.verb)
            elif extra:
                parser.error("unrecognized arguments: %s" % " ".join(extra))
    except _HelpDone as exc:
        return 2 if exc.code else 0
    except _UsageRefusal as exc:
        t.refusal_card(label="decisions", state="usage", why=exc.message,
                       fix="%s --help" % exc.prog)
        return 2
    except SystemExit as exc:
        return 2 if exc.code else 0
    if not args.verb:
        t.refusal_card(label="decisions", state="no verb given",
                       why="name a verb: %s" % ", ".join(VERBS),
                       fix="agentik decisions help")
        return 2
    args._term = t
    args._flags = flags
    args._no_input = flags["no_input"]
    if args.verb == "install-cli":
        return cmd_install_cli(args, out, err)
    try:
        if args.verb == "init":
            # dc1: `init` writes the ledger `locate` would refuse as absent
            return cmd_init(args, out, err)
        if args.verb == "describe":
            # ak6: `describe` answers where there is no ledger, and reads none.
            return cmd_describe(args, out, err)
        if args.verb == "doctor":
            # `doctor` finds the ledger for itself and reports its absence as a check.
            return cmd_doctor(args, out, err)
        if args.verb == "backlog":
            # `backlog` reads NICE_TO_HAVE.md and HANDOFF.md, never a ledger.
            return cmd_backlog(args, out, err)
        if args.verb == "questions":
            # in1: `questions` reads each REPO's OPEN-QUESTIONS.md, never the --ledger path.
            return cmd_questions(args, out, err)
        if args.verb == "expire":
            # `expire` reads and writes NICE_TO_HAVE.md, never a ledger.
            return cmd_expire(args, out, err)
        if args.verb == "analyze":
            # `analyze` reads git and NICE_TO_HAVE.md, never a ledger.
            return cmd_analyze(args, out, err)
        if args.verb == "rows":
            # `rows` reads row folders and git, never a ledger.
            return cmd_rows(args, out, err)
        if args.verb == "audit" and getattr(args, "edits", None) is not None:
            # d37: `audit --edits` reads git's history, never a ledger
            return cmd_edits(args, out, err)
        if args.verb == "challenge":
            return _challenge(args, out, err)
        if args.verb == "accept" and getattr(args, "code", None) is not None \
                and not batchaccept.is_batch(args):
            raise Refusal("accept: --code takes the batch form, LEDGER:N[,N...]; nothing "
                          "written")
        if args.verb == "accept" and batchaccept.is_batch(args):
            # dc2 R1: each target names its ledger, so no default ledger is looked for
            return batchaccept.cmd_accept_batch(args, out, err)
        named = getattr(args, "ledger", None)
        if args.verb == "answer" and args.area is None and args.amends is None \
                and not args.no_entry and not _format2_at(named):
            # d53 R1: argparse's own refusal, made here as it made it before the format;
            # s4f2 review r1: above `locate`, so it holds outside any ledger too
            t.refusal_card(label="decisions", state="usage", why=LANDS_REQUIRED,
                           fix="agentik decisions answer --help")
            return 2
        try:
            path = locate(named, os.getcwd())
        except FormatRefusal:
            # d47 R1: a format-2 ledger has its own verbs; any other format keeps d45's refusal
            if args.verb == "migrate":
                # d64 R1: one line says the ledger is format 2 already
                migrate.refuse_format2(named, os.getcwd(), "--import" if getattr(
                    args, "import_", False) else "--plan")
            path = format2.located(named, os.getcwd(), refuse=True)
            if path is None:
                raise
            return dispatch2(args, path, out, err)
        format1_only(args, path)
        if args.verb in ("new", "answer") or (
                args.verb == "render" and getattr(args, "fold_tails", False)) or (
                args.verb == "migrate" and getattr(args, "import_", False)):
            # e2 R1: a verb that may write the format-1 ledger file refuses a front matter a
            # YAML reader reads as format 2; a read verb keeps the guard `locate` ran, and
            # `ask` is guarded on its write-back of the ledger alone (r1 B2)
            format_guard(path, os.getcwd(), write=True)
        return VERBS[args.verb](args, path, out, err)
    except Refusal as exc:
        msg = str(exc)
        t.refusal_card(label=args.verb or "decisions", state="refused", why=msg,
                       fix=_refusal_fix(msg, args.verb or "help"))
        return 2
    except (OSError, UnicodeError) as exc:
        # ak6 review 1 R1-F1: one of the plug's reads that cannot run answers the contract's
        # §2 object, exit 2; any other run fails as it did
        schema = plug_schema(args)
        if schema is None:
            raise
        return answer_failure(schema, exc, out)


IDENT = re.compile(r"P[1-9][0-9]*\Z")
# s4f1 R4: a title of dashes alone, which argparse would read as an option
DASHES = re.compile(r"-{3,}\Z")
# review r1 N1: the verbs that take --title
TITLED = ("new", "answer", "propose", "prefer")


def dashed_titles(argv):
    """s4f1 R4: `argv` with each `--title` followed by a word of three or more dashes joined
    as `--title=<word>`, so `--title ---` names the title `---`, as `--title=---` does.
    Review r1 B3: the words from `--` on are positional, and stay as they are."""
    out, i = [], 0
    while i < len(argv):
        if argv[i] == "--":
            return out + argv[i:]
        if argv[i] == "--title" and i + 1 < len(argv) and DASHES.match(argv[i + 1]):
            out.append("--title=" + argv[i + 1])
            i += 2
            continue
        out.append(argv[i])
        i += 1
    return out


def asked_arg(text):
    """d57 R2: `ask`'s N, a number, or a preference's P<n>, kept as its text."""
    if IDENT.match(text):
        return text
    try:
        return int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("invalid int value: %r" % text)


def dispatch2(args, path, out, err):
    """d47 R1: `args.verb` on the format-2 ledger at `path`, from VERBS2; any other verb exits
    2 and writes nothing."""
    verb = VERBS2.get(args.verb)
    if verb is None:
        raise Refusal("%s: %s is not built for a format-2 ledger in agentik-decisions %s"
                      % (display(path, os.getcwd()), args.verb, VERSION))
    return verb(args, path, out, err)


def _format2_at(named):
    """True when `named` from here is a format-2 ledger, whose `answer` takes no landing
    flag; False where there is none, or it is another format."""
    try:
        return format2.located(named, os.getcwd()) is not None
    except Refusal:
        return False


def format1_only(args, path):
    """d47 R1: `log`, `show --full` and `find --log` read a format-2 ledger alone."""
    if args.verb == "ask" and any(isinstance(n, str) for n in args.numbers):
        raise Refusal("%s: ask P<n> asks about a preference, which only a format-2 ledger "
                      "holds; this one is format 1" % display(path, os.getcwd()))
    writes = args.verb if args.verb in WRITES2 + PREFS2 else None
    if writes:
        raise Refusal("%s: %s writes a format-2 ledger; this one is format 1, where `new` "
                      "asks and `answer` records" % (display(path, os.getcwd()), writes))
    asked = args.verb if args.verb == "log" else "show --full" if getattr(args, "full", False) \
        else "show --json" if args.verb == "show" and getattr(args, "json", False) \
        else "find --log" if getattr(args, "in_log", False) else None
    if asked:
        raise Refusal("%s: %s reads a format-2 ledger; this one is format 1"
                      % (display(path, os.getcwd()), asked))


def cmd_install_cli(args, out, err):
    """The canonical install-cli (agentik_install, beside the package in lib/): 0 or 1."""
    import agentik_install
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        return agentik_install.install_cli(args.prefix, force=args.force, takes_force=True)


VERBS = {"show": cmd_show, "find": cmd_find, "new": cmd_new, "ask": cmd_ask,
         "answer": cmd_answer, "render": cmd_render, "init": cmd_init, "doctor": cmd_doctor,
         "backlog": cmd_backlog, "questions": cmd_questions, "reply": cmd_reply,
         "expire": cmd_expire,
         "analyze": cmd_analyze, "audit": cmd_audit, "migrate": migrate.cmd_migrate,
         "log": format2.cmd_log, "rows": cmd_rows,
         "describe": cmd_describe, "install-cli": cmd_install_cli,
         "challenge": lambda args, _path, out, err: _challenge(args, out, err)}


def _challenge(args, out, err):
    """qa4 step 2: the helper, which finds its ledgers for itself."""
    from .codes import cmd_challenge
    return cmd_challenge(args, out, err)
# d47 R1: the verbs of a format-2 ledger. s4f1 R1: `log` reads a format-2 ledger alone, and
# `format1_only` refuses it on format 1 before VERBS is read; it is in the help lists all
# the same
VERBS2 = {"show": format2.cmd_show, "find": format2.cmd_find, "render": format2.cmd_render,
          "log": format2.cmd_log, "reply": cmd_reply, "propose": format2.cmd_propose,
          "accept": format2.cmd_accept, "reject": format2.cmd_reject,
          "new": format2_questions.cmd_new, "answer": format2_questions.cmd_answer,
          "ask": format2_ask.cmd_ask, "prefer": format2_prefs.cmd_prefer,
          "prefs": format2_prefs.cmd_prefs,
          "audit": cmd_audit}  # c7 R2: `audit` reads a format-2 ledger too
# d53 R1: format 1's `answer` names where its entry lands, as argparse once required
LANDS_REQUIRED = "one of the arguments --area --amends --no-entry is required"
# d48: the verbs that write a format-2 ledger, in no help list as `log` is in none
WRITES2 = ("propose", "accept", "reject")
# d55 R1: the preferences' verbs, refused on a format-1 ledger with `propose`'s sentence
PREFS2 = ("prefer", "prefs")
