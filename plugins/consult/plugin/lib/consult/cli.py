"""The command line of agentik-consult (CLI style guide sections 1 and 4.7; GUIDE section 10).

    agentik-consult --help | --version | version | help [VERB]
    agentik-consult check [PATH...] [--components] [--json] [-- PATH...]
    agentik-consult review [PATH...] [--json] [--out DIR] [--dry-run] [--yes] [-- PATH...]
    agentik-consult describe --json
    agentik-consult doctor [--json]
    agentik-consult install-cli [--prefix P] [--force]

Every byte a person reads leaves through `agentik_term`. An unknown verb or option exits 2 with
one line on stderr and nothing on stdout; `--json` never changes an exit code. `describe`
imports nothing that starts a process and writes nothing (GUIDE section 11.1).
"""

import os
import re
import sys

from agentik_term import catalogue, term

from . import VERSION
from .table import LEDGER, LEDGER_TOOL, TOOLS

TOOL = "agentik-consult"
SHOWN = "agentik consult"
# A word is echoed back only where it is plain: letters, digits, `.`, `_` and `-`.
PLAIN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

# help's order, which `describe --json` keeps; the first sentence is the verb's summary
VERBS = (
    ("check", "Run the suite's checkers over a repo, one report."),
    ("review", "Propose a rewrite of instruction files, on a person's command."),
    ("doctor", "Check the tool and what it needs."),
    ("describe", "Print what the suite reads of the tool."),
    ("install-cli", "Place the tool's command on PATH."),
)
NAMES = tuple(name for name, _ in VERBS)
# the kinds review reads, as review.py names them; describe imports no module that starts a process
REVIEW_KINDS = ("claude-md", "agents-md", "skill", "agent", "ledger")

EXITS = (
    "exit codes:",
    "  0  done (warnings pass)",
    "  1  a check failed",
    "  2  usage: an unknown verb or option",
    "  3  a check that could not be read, and none failed",
)

DETAIL = {
    "check": (
        "usage: agentik consult check [PATH...] [--components] [--json] [-- PATH...]",
        "",
        "Runs the suite's own checkers over each PATH's git repository (. by default), and",
        "over each checkout a folder of checkouts holds, and prints one report: each repo's",
        "rows that are not ok, then a line counting its files by kind, the checkers run and",
        "the rows by status. A row's status is its checker's verdict; a checker that gives",
        "none, or whose command is absent, is unknown. It writes nothing and starts no model.",
        "--components checks hygiene under the indexed components.tsv and each component's",
        "allowlist. Missing or invalid scopes are unknown. Other checkers keep their scope.",
        "Its own rules (checker consult) read the files a host loads (CLAUDE.md, AGENTS.md,",
        "rules, skills, agents, commands): an AGENTS.md over 3,000 B fails; a code span naming",
        "a path or an `agentik` verb that does not resolve warns; each file's bytes and an",
        "estimate of its tokens (bytes / 4) are counted. The text form cuts a detail at 300",
        "characters; --json prints one agentik.doctor/1 object with every row and file, whole,",
        "and the exit stays the same.",
    ),
    "review": (
        "usage: agentik consult review [PATH...] [--json] [--out DIR] [--dry-run] [--yes] [-- PATH...]",
        "",
        "Asks a model, through `agentik-harness exec`, to review each CLAUDE.md, AGENTS.md,",
        "skill and agent definition of each PATH's repository (. by default), or each file",
        "PATH names, against this tool's rubric for its kind, and writes its findings and a",
        "proposed rewrite outside the repository: --out DIR, else",
        "$XDG_STATE_HOME/agentik/consult/reviews/<UTC time>/ (~/.local/state where unset).",
        "Per file: <repo>/<path>.review.md, a row a finding with the file's bytes and",
        "estimated tokens before and after, and <repo>/<path>.proposed where a rewrite exists.",
        "Each prompt holds the rubric, `check`'s rows for the file and its text; the harness's",
        "own defaults choose the lane, host and model. It starts only from a terminal or with",
        "--yes; it takes at most 10 files a run. Every file git lists is hashed before and",
        "after each file's run: a change is a fail row and stops the run. --dry-run prints",
        "each file's kind, rubric, prompt size and command. It runs only a ledger's",
        "read-only audit. Exit 0 when every file was reviewed, 1 on a fail, 3 when a",
        "file could not be reviewed. Use -- before paths that start with a dash.",
        "",
        "A format-2 %s is reviewed too (a ledger of another format is left out with" % LEDGER,
        "one line naming `%s migrate --plan`). Its prompt adds the" % LEDGER_TOOL.replace("-", " ", 1),
        "ledger's open questions and `%s audit --json`; the reply's findings and" % LEDGER_TOOL,
        "proposals never rewrite it. Each proposal runs as `%s new` in a temp copy" % LEDGER_TOOL,
        "of the ledger, outside the repo: <repo>/%s.review.md holds the findings and" % LEDGER,
        "each proposal's verdict and command, <repo>/%s.proposals/ the drafts, and" % LEDGER,
        "<repo>/%s.proposals.txt the commands, one a line, for a person to run." % LEDGER,
    ),
    "doctor": (
        "usage: agentik consult doctor [--json]",
        "",
        "Checks this machine for the tool, one row a check: python (the interpreter at the",
        "3.9 floor), tool (agentik-consult on PATH and whether it is this version), marketplace",
        "and plugin (as `claude plugin` lists them), one row for each of the three suite",
        "tools whose checkers `check` runs, and one for `agentik-harness exec`, which",
        "`review` runs. A row that cannot be read is unknown.",
        "--json prints one agentik.doctor/1 object; the exit code stays the same.",
    ),
    "describe": (
        "usage: agentik consult describe --json",
        "",
        "Prints one agentik.describe/1 object: the tool, its version, its verbs and its",
        "doctor read, for the suite's own commands. It starts no process and writes nothing.",
    ),
    "install-cli": (
        "usage: agentik consult install-cli [--prefix P] [--force]",
        "",
        "Freezes this plugin's code under P/share/agentik-consult/ and writes the launcher",
        "P/bin/agentik-consult and the agentik command (P defaults to ~/.local). --force",
        "places this code over a newer command install-cli placed.",
    ),
}


def top_help():
    lines = [
        "%s %s: checks the files agents load and keep, with the suite's own checkers" % (TOOL, VERSION),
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
        "schema": "agentik.describe/1", "ok": True, "tool": "consult", "version": VERSION,
        "summary": "Checks the files agents load and keep with the suite's own checkers.",
        "repo": "agentik-dev/agentik-consult", "plugin": "consult@agentik",
        "needs": [{"name": name, "kind": "program", "optional": True,
                   "why": "check runs its checkers; without it they are unknown rows"}
                  for name in TOOLS],
        "verbs": [dict({"name": name, "summary": summary, "top": False},
                       **({"kinds": list(REVIEW_KINDS)} if name == "review" else {}))
                  for name, summary in VERBS],
        "reads": [{"kind": "doctor", "name": "doctor", "argv": ["doctor", "--json"]}],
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
    if rest != ["--json"]:
        return _refuse(t, "usage.describe")
    t.json(describe_answer())
    return 0


def path_args(rest: list[str]) -> tuple[list[str], list[str]]:
    """Everything after the first separator is a path, including help flags."""
    if "--" not in rest:
        return list(rest), []
    at = rest.index("--")
    return rest[:at], rest[at + 1:]


def cmd_check(t, rest):
    paths, as_json, components = [], False, False
    words, tail = path_args(rest)
    for word in words:
        if word == "--json" and not as_json:
            as_json = True
        elif word == "--components" and not components:
            components = True
        elif word.startswith("-"):
            return _bad_option(t, "check", word)
        else:
            paths.append(word)
    from . import check
    return check.run_check(t, paths + tail, as_json, os.environ, components=components)


def cmd_review(t, rest):
    paths, flags, out = [], set(), None
    words, tail = path_args(rest)
    while words:
        word = words.pop(0)
        if word in ("--json", "--dry-run", "--yes") and word not in flags:
            flags.add(word)
        elif word == "--out" and out is None:
            if not words or not words[0] or words[0].startswith("-"):
                return _refuse(t, "usage.out")
            out = words.pop(0)
        elif word.startswith("--out=") and out is None and len(word) > len("--out="):
            out = word[len("--out="):]
        elif word.startswith("-"):
            return _bad_option(t, "review", word)
        else:
            paths.append(word)
    try:
        tty = bool(sys.stdin) and sys.stdin.isatty()
    except (ValueError, OSError):
        tty = False
    from . import review
    return review.run_review(t, paths + tail, as_json="--json" in flags, out=out,
                             dry="--dry-run" in flags, yes="--yes" in flags, env=os.environ,
                             tty=tty)


def cmd_doctor(t, rest):
    for word in rest:
        if word != "--json" or rest.count(word) > 1:
            return _bad_option(t, "doctor", word)
    from . import doctor
    return doctor.cmd_doctor(t, as_json=bool(rest))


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


COMMANDS = {"check": cmd_check, "review": cmd_review, "doctor": cmd_doctor, "describe": cmd_describe, "install-cli": cmd_install_cli}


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
    options = path_args(rest)[0] if first in ("check", "review") else rest
    if "-h" in options or "--help" in options:
        return _page(t, verb_help(first))
    if first != "describe":
        # GUIDE section 10: the launcher's record undone before a verb can start a process
        from agentik_install import restore_parent_env
        restore_parent_env()
    return COMMANDS[first](t, rest)


def _unknown_verb(t, word):
    if PLAIN.match(word):
        return _refuse(t, "usage.verb", word=word)
    return _refuse(t, "usage.verb_shape")
