"""The command line of agentik-spec (CLI style guide sections 1 and 4.7; GUIDE section 10).

    agentik-spec --help | --version | version | help [VERB]
    agentik-spec lint <file> [--history <log>] [--proposals <log>] [--json]
    agentik-spec intake <file> [--dry-run] [--json]
    agentik-spec status [<key>] [--statements FILE]... [--json | --write] [--repo DIR]
    agentik-spec status --check [--json] [--repo DIR]
    agentik-spec status --check --send CHECKOUT [--repo DIR]
    agentik-spec allocation <key> <id>... (--to R/N.K)... (--choice R/N)... | --defer REASON
                 [--dry-run] [--json]
    agentik-spec allocation <key> <id>... --proposal P<n> [--dry-run] [--json]
    agentik-spec allocation --check [<key>] [--statements FILE]... [--json]
    agentik-spec allocation --check [<key>] [--statements FILE]... --rows FILE [--json]
    agentik-spec raise <key> --kind K (--against ID)... --from TEXT --reason TEXT
                 [--proposed SENTENCE] [--dry-run] [--json]
    agentik-spec propose --title T --area A [--adr N] [--statement S ...] [--retires A.B ...]
                 | --renumber N [--repo DIR]
    agentik-spec accept N [N ...] [--except N.K ...] --source S | --preview [--repo DIR]
    agentik-spec reject N --reason R [--repo DIR]
    agentik-spec statements --json [--all] [--proof [--results FILE]...] [--repo DIR]
    agentik-spec render [--check] [--repo DIR]
    agentik-spec trace [--milestone M | --lint [PATH]] [--results FILE...] [--repo DIR]
    agentik-spec milestone open M [--title T | --skeleton] [--repo DIR]
    agentik-spec milestone accept M --source S (--results FILE... | --no-results)
                 [--manual WHO] [--repo DIR]
    agentik-spec log [N | N.K | --area A | --milestone M] [--repo DIR]
    agentik-spec describe --json | describe config --json [KEY]
    agentik-spec doctor [--json]
    agentik-spec install-cli [--prefix P] [--force]

Every byte a person reads leaves through `agentik_term`. An unknown verb or option exits 2 with
one line on stderr and nothing on stdout; `--json` never changes an exit code. `describe`
imports nothing that starts a process and writes nothing (GUIDE section 11.1); `describe config
--json` reads the setting `spec.accept` (module `config`) and writes nothing. `lint` runs
`reqlint.main`, the module beside this package, in this process, given the key's proposals log
where the line names none (`with_proposals`), and its stdout, stderr and exit code are reqlint's; `intake`, `status`, `allocation`, `raise` and the spec store's five verbs (module `store`) write
through reqlint's `write` as well, so the bytes of these verbs do not leave through
`agentik_term`. `trace`, `milestone` and `log` (module `proof`) write through reqlint's
`write` too.
"""

import os
import re
import sys

from agentik_term import catalogue, term

from . import VERSION

TOOL = "agentik-spec"
SHOWN = "agentik spec"
# A word is echoed back only where it is plain: letters, digits, `.`, `_` and `-`.
PLAIN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

# help's order, which `describe --json` keeps; the first sentence is the verb's summary
VERBS = (
    ("lint", "Check a requirements file's form."),
    ("intake", "Take a ready revision of a requirements file in."),
    ("status", "Show each requirement's state, or the revisions that wait."),
    ("allocation", "Send requirement ids to statements, choices or a deferral."),
    ("raise", "Record a proposal to the product side against requirement ids."),
    ("propose", "Write a draft spec record, its lines given by --statement and --retires."),
    ("accept", "Accept draft spec records, each --except N.K left in a new draft."),
    ("reject", "Reject a draft spec record, its number kept."),
    ("statements", "Print the statements in force as JSON."),
    ("render", "Write SPEC.md from the spec store, or check the store."),
    ("trace", "Show which tests cite each statement in force."),
    ("milestone", "Open a milestone, or accept it on its tests' results."),
    ("log", "Print the spec store's events, oldest first."),
    ("adopt", "Make the spec store from a ledger's statements export."),
    ("doctor", "Check the tool and what it needs."),
    ("describe", "Print what the suite reads of the tool."),
    ("install-cli", "Place the tool's command on PATH."),
)
NAMES = tuple(name for name, _ in VERBS)

EXITS = (
    "exit codes:",
    "  0  done (warnings pass)",
    "  1  lint: a finding refused; intake, accept, reject, milestone accept: refused;",
    "     allocation: an id refused;",
    "     allocation --check: an id owed, a statement not in force or unread, or a line",
    "     to no proposal; raise: an id or a proposed sentence refused;",
    "     propose: a draft the check refuses;",
    "     render --check: a problem; trace --lint: a refused file or tag; log",
    "     --milestone: a milestone accepted twice; doctor: a check failed",
    "     adopt: a difference between the export and what would be written",
    "  2  usage: an unknown verb or option; no checkout or no spec store; the wrong",
    "     checkout or branch; a held lock; a store the lint refuses before a write",
    "  3  a check that could not be read, and none failed",
)

DETAIL = {
    "lint": (
        "usage: agentik spec lint <file> [--history <log>] [--proposals <log>] [--json]",
        "",
        "Checks the form of a requirements file of format requirements/1, as the page",
        "docs/requirements-1.md states it: one line a finding, in line order, then one",
        "closing line. --history reads the log of earlier revisions and refuses an id that",
        "left the file without a removed line. --proposals reads the key's proposals log",
        "and refuses an answer line it does not allow; with no --proposals the lint reads",
        "<key>/proposals.jsonl in the file's folder, or proposals.jsonl beside a frozen",
        "revision <key>/<N>.md, an absent one as an empty log, so an answer line names a",
        "logged proposal. --json prints one agentik.reqlint/1 object; the exit code stays",
        "the same. Output and exit are reqlint.py's given that log, byte for byte; it",
        "writes nothing.",
    ),
    "intake": (
        "usage: agentik spec intake <file> [--dry-run] [--json]",
        "",
        "Takes a ready revision of the requirements file <file> in: the lint, with the",
        "file's intake log as history, then a draft refused, then a revision not above the",
        "last refused, then the frozen copy requirements/<key>/<revision>.md and one line",
        "appended to requirements/<key>/intake.jsonl, in the records holder's requirements",
        "folder.",
        "Where the key has a proposals log, requirements/<key>/proposals.jsonl, the lint",
        "reads it too, and after the log line the intake appends, in one write, a close for",
        "each open proposal an intake line answers or whose ids are all removed. Every run",
        "first writes the closes the intake log owes, a refused one included, so a run cut",
        "between the two writes is mended by running it again.",
        "It prints the delta against the last revision, one line a class, then one line a",
        "close, closed: <id> <word>, then one closing line. --dry-run runs every check and",
        "writes nothing; --json prints one agentik.spec.intake/1 object, with closed where",
        "the key has a proposals log. Exit 1: the lint refused, a draft, or a revision not",
        "above the last; exit 2: usage, a file outside its place, a proposals log that",
        "cannot be read, or closes that cannot be appended.",
        "Where CLAUDE_SESSION_SERVICE is set (a service session or its child), it runs only",
        "where the setting spec.accept is intake: under notice, the default, it exits 1,",
        "names the file that sets the key, and writes nothing. Unset or empty, the setting",
        "is not read. agentik spec describe config --json shows the setting.",
    ),
    "status": (
        "usage: agentik spec status [<key>] [--statements FILE]... [--json | --write]",
        "           [--repo DIR]",
        "       agentik spec status --check [--json] [--repo DIR]",
        "       agentik spec status --check --send CHECKOUT [--repo DIR]",
        "",
        "For <key>, or each key with an intake log in name order, gives each sentence and",
        "quality the first state that applies: removed, held, question, diverged, owed,",
        "deferred, suspect, contradicted, specified, proven; and the open questions, the",
        "open proposals, each marked stale or not, and the closed ones. --statements FILE",
        "is a repo's list as allocation --check reads it; with none, the checkout's own",
        "store with its proof. It prints each key's STATUS.md; --json prints one",
        "agentik.spec.status/1 object; --write writes requirements/<key>/STATUS.md whole",
        "where its bytes differ, or nothing where a key is refused. Exit 0 whatever the",
        "states. --check prints one line for each requirements file whose ready revision",
        "is above the last its intake log holds, with the intake command to run, and one",
        "line for a file whose front matter or log cannot be read; it reads each file's",
        "front matter and its log's last line alone, writes nothing and exits 0; --json",
        "prints one agentik.spec.status-check/1 object. --repo DIR, in either form, reads",
        "from DIR in place of the working folder: the records holder and the checkout's",
        "own store are found from it, and the output is what a run inside DIR prints.",
        "--send CHECKOUT, with --check, sends a session line to CHECKOUT for each revision",
        "--check prints, only where the setting spec.accept is intake: the line's file is",
        "history/sessions/spec-intake-<key>-<revision>.md of the records folder, and a",
        "revision whose file is there is not sent again. Under notice, the default, it",
        "sends nothing and says so. Exit 3: no agentik session on PATH, or a send failed;",
        "exit 2: a path outside letters, digits, ., _, - and /, before any file is written.",
    ),
    "allocation": (
        "usage: agentik spec allocation <key> <id>... (--to <repo>/<N.K>)...",
        "           (--choice <repo>/<N>)... [--dry-run] [--json]",
        "       agentik spec allocation <key> <id>... --defer <reason> [--dry-run] [--json]",
        "       agentik spec allocation <key> <id>... --proposal P<n> [--dry-run] [--json]",
        "       agentik spec allocation --check [<key>] [--statements FILE]... [--json]",
        "       agentik spec allocation --check [<key>] [--statements FILE]... --rows FILE",
        "           [--json]",
        "",
        "Appends one line to requirements/<key>/allocation.jsonl in the records holder",
        "for each sentence or quality <id>, at the last revision the intake took in: the",
        "statements of --to and the choices of --choice, each named with its repo as",
        "statements --json names it, the one-line reason of --defer, or the proposal of",
        "--proposal, which is in requirements/<key>/proposals.jsonl, open, and names each",
        "id (agentik spec raise writes it). The lines are",
        "appended in one write, in the order given, or none; an id given twice counts",
        "once, and one whose newest line already says this at that revision is left out",
        "and said. It checks no statement against a store and commits nothing. --dry-run",
        "writes nothing; --json prints one agentik.spec.allocation-write/1 object.",
        "Exit 1: an id refused, each named: no revision taken in, not in the last",
        "revision, removed, a goal, a non-goal or a group, held by an open question, or",
        "under --proposal a proposal the log lacks, a closed one or one that does not name",
        "it;",
        "exit 2: usage, a key with no folder, a path that leaves requirements/, or a log",
        "that cannot be read.",
        "",
        "--check reads only. For <key>, or each key with an intake log in name order, each",
        "sentence and quality of the last revision is due at the newest revision that",
        "added, reworded, released it or changed its group; a line at that revision or",
        "later accounts for it. FILE holds one `statements --json` object, with or without",
        "--all; `-` is standard input, once; with no FILE the working checkout's own store",
        "is read. Exit 1, one line each: owed (no line, no question holds it), not in",
        "force (a statement its repo's list lacks, with what took its place under --all),",
        "unread (a statement of a repo with no list), no proposal (a line to a proposal the",
        "log lacks or that does not name its id). It lists each spec record's",
        "statements no line in force names (`unallocated:`) and ends with one line a key:",
        "its revision and counts. --json prints one agentik.spec.allocation/1 object, with",
        "each key's open proposals.",
        "--rows FILE also lists each statement in force that a line in force of a checked",
        "key names and no build row names, `no row: <repo>/<N.K>`, after the `unallocated:`",
        "lines. FILE is one agentik.rows/1 object, the JSON of the tool that holds the build",
        "rows, `agentik decisions rows --json --closed`; a statement any row of its `rows`",
        "or `closed` names is not listed, and where it has no `closed` list a line says so",
        "before them. A listing: the exit is the exit without it. --json adds `no_row`, the",
        "list, and `closed_rows`.",
        "Exit 2: usage, a key with no intake log, or a log, list or rows file that cannot",
        "be read.",
        "The page is docs/spec-allocation.md.",
    ),
    "raise": (
        "usage: agentik spec raise <key> --kind K (--against <id>)... --from <text>",
        "           --reason <text> [--proposed <sentence>] [--dry-run] [--json]",
        "",
        "Appends one record to requirements/<key>/proposals.jsonl in the records holder",
        "and prints its id, P1 in a new log and one above the last record after: a proposal",
        "put to the product side, at the last revision the intake took in. --kind is",
        "question, cannot-meet or diverged, each naming one or more ids with --against, or",
        "uncovered or remark, which may name none; uncovered needs --proposed. Each id is a",
        "sentence or a quality of the last revision; an id given twice counts once. --from",
        "says where it arose, one line; --reason is collapsed to one line. --proposed is one",
        "requirement sentence the lint's sentence check passes, its warnings said on stderr,",
        "and names at most one id. The holder, the date and the write are the allocation",
        "writer's; a line to the proposal is written by allocation --proposal. --dry-run",
        "writes nothing; --json prints one agentik.spec.raise/1 object. Exit 1: no",
        "revision taken in, an id not in the last revision or of no sentence's or quality's",
        "form, or a proposed sentence the lint refuses; exit 2: usage, a key with no",
        "folder, a path that leaves requirements/, or a log that cannot be read.",
        "The page is docs/spec-proposals.md.",
    ),
    "propose": (
        "usage: agentik spec propose --title T --area A [--adr N] [--repo DIR]",
        "           [--statement S ...] [--retires A.B ...]",
        "       agentik spec propose --renumber N [--repo DIR]",
        "",
        "Writes a draft spec record spec/proposed/NNNN-<slug>.md under the next number,",
        "1 past the highest of spec/, spec/proposed/ and the log, with one placeholder",
        "line under ## Statements to replace. Where the checkout holds no spec store it",
        "makes one: SPEC.md, and the merge line of spec/log.jsonl in .gitattributes",
        "only where no tracked rule already merges that log by union, a ledger folder",
        "beside it or not; it opens no file of that folder. From inside a registered",
        "component that holds no store it makes none at the top without --repo.",
        "--statement S and --retires A.B, each any number of times, write the lines in",
        "place of the placeholder: - N.K S, K from 1 in the order given, its (rewords",
        "A.B) or (replaces A.B) inside S at its end, then - retires A.B, which may end",
        "(unbuilt). Each value is made one line; an empty one or one with a control",
        "character is exit 2. The draft is then checked as accept checks it, retired",
        "terms of .agentik/vocabulary.yaml with it: a refusal is exit 1 and writes",
        "nothing, a warning goes to stderr.",
        "--renumber N gives draft N the next number, its statement ids with it. It runs",
        "only in the main working tree, on the branch SPEC.md names (main where absent),",
        "under the store's lock; a draft is written in any checkout.",
    ),
    "accept": (
        "usage: agentik spec accept N [N ...] [--except N.K ...] --source S [--repo DIR]",
        "       agentik spec accept N [N ...] [--except N.K ...] --preview [--repo DIR]",
        "",
        "Accepts drafts N, all or none, each checked against the state the ones before",
        "it leave: the records move to spec/ with date, source and status, the log gains",
        "one accept line each, and SPEC.md is rendered. It runs only in the main working",
        "tree on the branch SPEC.md names (branch:, main by default), under the lock,",
        "after the lint. --preview prints the batch, its warnings and the diff of SPEC.md",
        "and writes nothing. Exit 1: a refused batch, every refusal in one message.",
        "--except N.K, any number of times, cuts statement N.K of a draft of the batch",
        "from the text that is frozen, every other byte kept; where a statement of a",
        "record is cut, each of its - retires A.B lines goes with it. The cut lines go",
        "to one new draft per record, under the next numbers, in the same write, checked",
        "against the state the batch leaves. A record with every statement cut leaves",
        "the batch and its draft stays. --preview adds one left in a draft: line for",
        "each line cut. A value that is no N.K is exit 2; one that names no statement a",
        "draft of the batch adds is exit 1.",
        "After the write, where the records holder has a key with an intake log, one",
        "stderr line gives the allocation's check over the store as the batch leaves it:",
        "accept: allocation: suspect by this batch: <key> <id>..., or no id made",
        "suspect, then <n> owed; a log its reader refuses gives not checked: <words>.",
        "The line refuses nothing; --preview prints it too.",
    ),
    "reject": (
        "usage: agentik spec reject N --reason R [--repo DIR]",
        "",
        "Freezes draft N as rejected in spec/ with one reject line whose source is R; its",
        "number stays taken. Main working tree only, under the lock, after the lint.",
        "Exit 1: a refused draft.",
    ),
    "statements": (
        "usage: agentik spec statements --json [--all] [--proof [--results FILE]...]",
        "                               [--repo DIR]",
        "",
        "Prints one agentik.spec.statements/1 object: the statements in force, by id;",
        "--all adds each removed statement with what removed it and how. --proof gives",
        "each statement in force its proof: the word trace prints for it given the same",
        "--results files, whether its record expects a proof, and its citing tests.",
        "A checkout with no spec store answers empty lists. It writes nothing; without",
        "--json it exits 2, and --results without --proof exits 2.",
    ),
    "render": (
        "usage: agentik spec render [--check] [--repo DIR]",
        "",
        "Writes SPEC.md from the spec store under the lock, after the lint, or says it is",
        "current. --check runs the lint whole, prints one line a problem and writes",
        "nothing; exit 1 with a problem.",
    ),
    "trace": (
        "usage: agentik spec trace [--milestone M | --lint [PATH]] [--results FILE...]",
        "                          [--repo DIR]",
        "",
        "The store's statements beside the .feature tests that cite them, read from the",
        "folders of SPEC.md's front-matter key features (default features/): each",
        "statement in force as cited, pending or uncited with the tests' lines, each",
        "removed statement with its reversing tests, and each stale test. --milestone M",
        "lists the tests tagged @milestone-M and the statements they cite; --lint checks",
        "the tags of PATH or the folders, one `path:line: sentence` each, exit 1 on a",
        "problem. --results FILE... reads the Cucumber JSON reports of one run (godog",
        "--godog.format=cucumber, Cucumber.js --format json, pytest-bdd --cucumberjson):",
        "a statement reads proven when a citing test passed and none failed,",
        "contradicted when one failed, each failed test's place followed by failed; not",
        "with --lint. The keys tag-adr, tag-reverses, tag-milestone, tag-pending and",
        "tag-manual rename the tags spec, reverses-spec, milestone, pending and manual.",
        "It runs no test and writes nothing.",
    ),
    "milestone": (
        "usage: agentik spec milestone open M [--title T | --skeleton] [--repo DIR]",
        "       agentik spec milestone accept M --source S (--results FILE... | --no-results) [--manual WHO]",
        "                                 [--repo DIR]",
        "",
        "open: --title T appends M's open line to spec/log.jsonl, for an M above every",
        "milestone the log holds; then, and without --title, it prints what M owes since",
        "the last acceptance: each statement added and each removed by replaces or",
        "retires, as trace prints them, and each stale test. --skeleton prints a feature",
        "tagged @milestone-M with one tagged Rule a statement added and a reversal owed.",
        "accept: reads every folder of the features key and the reports of one run, and",
        "appends M's accept line: the date, S, each folder's commit, one digest over the",
        ".feature files read, the log's length and the statements proven. It refuses,",
        "printing every reason, while a test of M did not pass, a test is stale, a",
        "removal owes a reversing test that passed, or a .feature file read is modified",
        "or untracked; exit 1. --manual WHO counts each @manual test that did not fail as",
        "passed; --no-results accepts on a person's word. Each write runs in the main",
        "working tree on the store's branch, under the lock, after the lint.",
    ),
    "log": (
        "usage: agentik spec log [N | N.K | --area A | --milestone M] [--repo DIR]",
        "",
        "The store's events from spec/log.jsonl, oldest first, one line each: all, those",
        "naming spec record N or a statement of it, statement N.K's adding and removing",
        "events, or the records of area A; a milestone's lines print in the first form",
        "alone. --milestone M prints M's lines and, once M is accepted, each statement in",
        "force at its acceptance as proven or in force. It writes nothing.",
    ),
    "adopt": (
        "usage: agentik spec adopt FILE [--preview] [--repo DIR]",
        "",
        "Makes the spec store from FILE, an export of a ledger's statements already written",
        "(agentik.decisions.statements-export/1): one spec record for each ADR with",
        "statements, under the ADR's number; the",
        "ledger's log replayed as adopt lines and milestone lines; SPEC.md with the export's",
        "next number and tag names; the merge line of spec/log.jsonl in .gitattributes",
        "only where no tracked rule already merges that log by union. It runs only where",
        "no store exists, in the main working",
        "tree on main, under the lock, and writes every file or none. Before it writes it",
        "folds what it would write and compares it with the export: a difference is exit 1,",
        "one line each. --preview prints the summary and the files and writes nothing. A",
        "ledger already moved needs no export; a new statement is written with agentik spec",
        "propose.",
    ),
    "doctor": (
        "usage: agentik spec doctor [--json]",
        "",
        "Checks this machine for the tool, one row a check: python (the interpreter at the",
        "3.9 floor), tool (agentik-spec on PATH and whether it runs this code), marketplace",
        "and plugin (as `claude plugin` lists them). A row that cannot be read is unknown.",
        "--json prints one agentik.doctor/1 object; the exit code stays the same.",
    ),
    "describe": (
        "usage: agentik spec describe --json",
        "       agentik spec describe config --json [KEY]",
        "",
        "Prints one agentik.describe/1 object: the tool, its version, its verbs and its",
        "doctor read, for the suite's own commands. It starts no process and writes nothing.",
        "describe config --json prints one agentik.config/1 object: the setting accept,",
        "read as spec.accept, from ~/.config/agentik/spec/config.yaml (accept: VALUE) and",
        "the records holder's .claude/agentik/config.yaml (spec: then accept: VALUE), the",
        "second above the first; notice (the default) or intake. A value refused is exit 2",
        "with the object's error.",
    ),
    "install-cli": (
        "usage: agentik spec install-cli [--prefix P] [--force]",
        "",
        "Freezes this plugin's code under P/share/agentik-spec/ and writes the launcher",
        "P/bin/agentik-spec and the agentik command (P defaults to ~/.local). --force",
        "places this code over a newer command install-cli placed.",
    ),
}


def top_help():
    lines = [
        "%s %s: checks a requirements file's form, takes a ready revision in and keeps "
        "the spec store"
        % (TOOL, VERSION),
        "",
        "usage: %s <verb> [options]" % SHOWN,
        "",
        "verbs:",
    ]
    lines += ["  %-13s %s" % (name, summary) for name, summary in VERBS]
    lines += [
        "",
        "options:",
        "  -h, --help    this list",
        "  --version     the version, which `doctor` compares with the command on PATH;",
        "                `version` prints the same",
        "",
    ]
    lines += list(EXITS)
    lines += ["", "%s <verb> --help gives the detail of one verb." % SHOWN]
    return "\n".join(lines) + "\n"


def verb_help(name):
    return "\n".join(DETAIL[name] + ("",) + EXITS) + "\n"


def describe_answer():
    """GUIDE section 11.3: the one object the suite reads of the tool."""
    return {
        "schema": "agentik.describe/1", "ok": True, "tool": "spec", "version": VERSION,
        "summary": "Product requirements taken in; behaviour statements proved by tests.",
        "repo": "agentik-dev/agentik-spec", "plugin": "spec@agentik",
        "needs": [],
        "verbs": [{"name": name, "summary": summary, "top": False} for name, summary in VERBS],
        "reads": [{"kind": "doctor", "name": "doctor", "argv": ["doctor", "--json"]},
                  {"kind": "status", "name": "revisions", "argv": ["status", "--check", "--json"]},
                  {"kind": "config", "name": "settings", "argv": ["describe", "config", "--json"]}],
    }


def _refuse(t, mid, **values):
    """One stderr line, exit 2."""
    t.error(mid, **values)
    return 2


def _bad_option(t, verb, word):
    if verb is None:
        return _refuse(t, "usage.top_option" if PLAIN.match(word) else "usage.top_option_shape",
                       word=word)
    if PLAIN.match(word):
        return _refuse(t, "usage.option", verb=verb, word=word)
    return _refuse(t, "usage.option_shape", verb=verb)


def _page(t, text):
    t.help_page(text, version=VERSION, tool_name=SHOWN)
    return 0


def cmd_describe(t, rest):
    if rest[:2] == ["config", "--json"] and len(rest) <= 3:
        return cmd_config(t, rest[2] if len(rest) == 3 else None)
    if rest != ["--json"]:
        return _refuse(t, "usage.describe")
    t.json(describe_answer())
    return 0


def cmd_config(t, key):
    """GUIDE section 11.4: the setting as the records holder of the working folder has it."""
    from . import config
    from .intake import Refusal, holder_of
    try:
        top = holder_of(os.getcwd())
    except (Refusal, OSError):
        top = None
    try:
        got = config.answer(top, os.environ, key)
    except config.BadValue as exc:
        t.json(config.failure(exc))
        return 2
    t.json(got)
    return 0


def cmd_doctor(t, rest):
    for word in rest:
        if word != "--json" or rest.count(word) > 1:
            return _bad_option(t, "doctor", word)
    from . import doctor
    return doctor.cmd_doctor(t, as_json=bool(rest))


def cmd_lint(t, rest):
    # the module beside this package, on the launcher's path; it prints plain lines alone
    import reqlint
    t.flush()
    return reqlint.main(with_proposals(rest), out=t.out.raw, err=t.err.raw)


def with_proposals(argv):
    """`argv` of `lint` with `--proposals <log>` added where it names none: the log `intake`
    reads, `<key>/proposals.jsonl` in the folder that holds the file, else the empty file
    `os.devnull`, an empty log, so an answer line names a logged proposal (row sp1 R3). A
    frozen snapshot, `<N>.md` in a folder named as its key (spelled or resolved), sits in the
    key's folder itself, so its log is `proposals.jsonl` beside it. Where
    the line is not one file to lint, or the file cannot be read or names no key, reqlint is
    given the line as it is or the empty log, and says what it says of it."""
    import reqlint
    words, path, seen_json = list(argv), None, False
    while words:
        word = words.pop(0)
        if word in ("-h", "--help", "--proposals") or argv == ["--version"]:
            return list(argv)
        if word == "--json" and not seen_json:
            seen_json = True
        elif word == "--history" and words:
            words.pop(0)
        elif word.startswith("-") and word != "-" or path is not None:
            return list(argv)
        else:
            path = word
    if path is None:
        return list(argv)
    log = os.devnull
    try:
        key = reqlint.parse(reqlint.read_text(path, "requirements file")).value("key")
    except Exception:  # reqlint reads the file again and says what is wrong with it
        key = None
    if key and reqlint.KEY_VALUE.match(key):
        folder = os.path.dirname(path)
        if _is_snapshot(path, folder, key):
            found = os.path.join(folder, "proposals.jsonl")
        else:
            found = os.path.join(folder, key, "proposals.jsonl")
        if os.path.lexists(found):
            log = found
    return list(argv) + ["--proposals", log]


SNAPSHOT_NAME = re.compile(r"[1-9][0-9]*\.md\Z")


def _is_snapshot(path, folder, key):
    """Whether `path` is intake's frozen copy `requirements/<key>/<N>.md`: its name a revision
    number with `.md`, its folder named `key` as spelled or as resolved (`folder` empty is
    the working folder)."""
    if not SNAPSHOT_NAME.match(os.path.basename(path)):
        return False
    try:
        spelled = os.path.basename(os.path.abspath(folder or os.curdir))
        resolved = os.path.basename(os.path.realpath(folder or os.curdir))
    except (OSError, ValueError):
        return False
    return key in (spelled, resolved)


def cmd_intake(t, rest):
    from . import intake
    t.flush()
    return intake.main(rest, out=t.out.raw, err=t.err.raw)


def cmd_status(t, rest):
    from . import status
    t.flush()
    return status.main(rest, out=t.out.raw, err=t.err.raw)


def cmd_allocation(t, rest):
    from . import allocation
    t.flush()
    return allocation.main(rest, out=t.out.raw, err=t.err.raw)


def cmd_raise(t, rest):
    from . import proposals
    t.flush()
    return proposals.main(rest, out=t.out.raw, err=t.err.raw)


def cmd_install_cli(t, rest):
    prefix, force, words = None, False, list(rest)
    while words:
        word = words.pop(0)
        if word == "--force" and not force:
            force = True
        elif word == "--prefix" and prefix is None:
            if not words or not words[0] or words[0].startswith("-"):
                return _refuse(t, "usage.prefix")
            prefix = words.pop(0)
        elif word.startswith("--prefix=") and prefix is None and len(word) > len("--prefix="):
            prefix = word[len("--prefix="):]
        else:
            return _bad_option(t, "install-cli", word)
    import agentik_install
    t.flush()
    return agentik_install.install_cli(prefix, force=force, takes_force=True)


def cmd_store(verb):
    def run(t, rest):
        from . import store
        t.flush()
        return store.main(verb, rest, out=t.out.raw, err=t.err.raw)
    return run


def cmd_proof(verb):
    def run(t, rest):
        from . import proof
        t.flush()
        return proof.main(verb, rest, out=t.out.raw, err=t.err.raw)
    return run


COMMANDS = {"lint": cmd_lint, "intake": cmd_intake, "status": cmd_status,
            "allocation": cmd_allocation, "raise": cmd_raise,
            "propose": cmd_store("propose"), "accept": cmd_store("accept"),
            "reject": cmd_store("reject"), "statements": cmd_store("statements"),
            "adopt": cmd_store("adopt"),
            "render": cmd_store("render"), "trace": cmd_proof("trace"),
            "milestone": cmd_proof("milestone"), "log": cmd_proof("log"),
            "doctor": cmd_doctor, "describe": cmd_describe,
            "install-cli": cmd_install_cli}


def main(argv=None, out=None, err=None, env=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        t = term.Term(out=out, err=err, env=os.environ if env is None else env)
    except (OSError, ValueError, KeyError, UnicodeError):
        return term.unreadable(catalogue.PATH, err)
    try:
        return _run(t, argv)
    finally:
        t.flush()


def _run(t, argv):
    if not argv:
        return _refuse(t, "usage.none")
    first, rest = argv[0], argv[1:]
    if first in ("-h", "--help"):
        return _page(t, top_help()) if not rest else _bad_option(t, None, rest[0])
    if first == "help":
        if not rest:
            return _page(t, top_help())
        if len(rest) > 1:
            return _refuse(t, "usage.help")
        if rest[0] in NAMES:
            return _page(t, verb_help(rest[0]))
        if rest[0] in ("help", "version"):
            # the words the top help names beside the verbs answer with it
            return _page(t, top_help())
        return _unknown_verb(t, rest[0])
    if first in ("--version", "version"):
        if rest:
            if first == "version":
                return _refuse(t, "usage.version")
            return _bad_option(t, None, rest[0])
        t.out.write("%s %s" % (TOOL, VERSION))
        return 0
    if first.startswith("-"):
        return _bad_option(t, None, first)
    if first not in COMMANDS:
        return _unknown_verb(t, first)
    if "-h" in rest or "--help" in rest:
        return _page(t, verb_help(first))
    if first != "describe" or rest[:1] == ["config"]:
        # GUIDE section 10: the launcher's record undone before a verb can start a process
        from agentik_install import restore_parent_env
        restore_parent_env()
    return COMMANDS[first](t, rest)


def _unknown_verb(t, word):
    if PLAIN.match(word):
        return _refuse(t, "usage.verb", word=word)
    return _refuse(t, "usage.verb_shape")
