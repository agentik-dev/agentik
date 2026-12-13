"""`describe`: this tool as the suite reads it (packet ak6, the plug's contract).

    describe --json                 the tool: its version, needs, verbs and reads
    describe config --json [KEY]    each setting it reads here: its value, where it
                                    comes from and what changes it

The tool keeps no settings file, so a setting is what a verb reads here: a path the verb
would find, or a figure read from its constant and never typed again. Both reads run with
no ledger and outside a git work tree, read no ledger's text, write nothing and exit 0;
`describe` without `--json`, or with a word other than `config`, exits 2. A read of the plug
that cannot run (a cwd that is gone, an OSError, a decode error) prints the contract's §2
object on stdout and exits 2, never a traceback.
"""

import json
import os
import re

from agentik_term import term

from . import format2
from .common import VERSION, Refusal, git_top, read_text
from .doctor import PLUGIN
from .ledger import IN_FORCE_CAP, FormatRefusal, locate
from .rows import ROOT
from .speak import RENDER, has_renderer, respeak_root
from .tree import CEILINGS

__all__ = ["cmd_describe", "describe", "config", "settings", "SUMMARIES", "USAGE"]

TOOL = "decisions"
REPO = "agentik-dev/agentik-decisions"
SUMMARY = "Keeps each repo's ledger of decisions and the owner's open questions."
# The suite's design reserves `agentik rows` for this tool (P2); every other verb is its own.
TOP = ("rows",)
# e6 R1: the width a summary fits after the top help's verb column (100 less 18)
SUMMARY_WIDTH = 82
USAGE = "describe takes `describe --json` or `describe config --json [KEY]`"
# s4e r1 R7: the keys whose value is read from the ledger; over a format this version
# does not read, `describe config --json KEY` refuses these alone
LEDGER_KEYS = ("ledger", "format")
NEEDS = [{"name": "git", "kind": "program", "why": "finds the repo's top and reads its history",
          "optional": False},
         {"name": "respeak@agentik", "kind": "plugin",
          "why": "it renders the owner's questions; without it `ask` keeps its text",
          "optional": True}]
READS = [{"kind": "config", "name": "settings", "argv": ["describe", "config", "--json"]},
         {"kind": "doctor", "name": "doctor", "argv": ["doctor", "--json"]},
         {"kind": "status", "name": "backlog", "argv": ["backlog", "--json"]},
         {"kind": "status", "name": "rows", "argv": ["rows", "--json"], "wall_s": 6},
         {"kind": "status", "name": "questions", "argv": ["questions", "--json"]}]
# R6: one sentence a setting, under 100 characters.
SUMMARIES = {
    "ledger": "The ledger every verb reads: DECISIONS.md at the git top level unless a flag "
              "names another.",
    "respeak.root": "Where `ask` finds respeak to render the owner's questions; without it the "
                    "text stays as written.",
    "rows.root": "The folder `rows` reads each build row's records from.",
    "expire.days": "The age, in days, past which `expire` takes an S4 item on no open step out "
                   "of the list.",
    "format": "The ledger's format, from its front matter; format 2 keeps its decisions as ADRs "
              "in decisions/.",
    "cap.in_force": "How many entries a ledger may hold in force before the lint refuses it.",
    "ceiling.global": "The bytes a user's global CLAUDE.md may load before `render --ceiling` "
                      "fails it.",
    "ceiling.tree": "The bytes a tree's CLAUDE.md may load before `render --ceiling` fails it.",
    "ceiling.hq": "The bytes an hq's CLAUDE.md may load before `render --ceiling` fails it.",
    "ceiling.repo": "The bytes a repo's CLAUDE.md may load before `render --ceiling` fails it.",
}
FIXED = "The figure is the tool's own; a release changes it."
FLAG = "The flag holds for that one run and is saved nowhere."
# Review 1 R1-F2: a variable that names no renderer is the env layer's value, the tool then
# uses none, and the note says so.
VARIABLE = ("The variable holds for that one run and is saved nowhere; a RESPEAK_ROOT without "
            "%s gives no renderer, and `ask` keeps its text." % RENDER)
ENV = "RESPEAK_ROOT"
PATHS = ("ledger", "respeak.root", "rows.root")
# c4 R3 (n228): a format-2 ledger has no in-force cap, so the key's value and default are null
# there, its type `integer` (the guide allows null under any type); the ledger's front matter
# sets `format`, a line a person edits
FORMAT_NOTE = ("An edit of the line converts no ADR; `agentik decisions migrate --import` "
               "converts a format-1 ledger.")
# The plug's other reads (READS' argvs), by verb: the schema each answers.
SCHEMAS = {"doctor": "agentik.doctor/1", "backlog": "agentik.decisions.backlog/1",
           "rows": "agentik.rows/1", "questions": "agentik.questions/1"}


def _parser():
    # cli imports this module, so its parser is read late
    from .cli import VERBS, build_parser
    return VERBS, build_parser()


def _subparsers(parser):
    return next(a for a in parser._actions if a.__class__.__name__ == "_SubParsersAction")


def verbs(parser, names=None):
    """Each verb the parser adds, in help's order: the first clause of its help line, and
    whether it is top. e6 R1 (n285): the list is the parser's own, so a verb dispatched
    outside format 1's table (`propose`, `accept`, `prefs`) is listed too; `names`, the
    table cli's top help still passes, is not read."""
    subs = _subparsers(parser)
    helps = {a.dest: a.help or "" for a in subs._choices_actions}
    return [{"name": name, "summary": _clause(helps.get(name, "")), "top": name in TOP}
            for name in subs.choices]


def _clause(help_line):
    """The help line's first clause. e6 R1: a clause wider than the top help's column whose
    forms precede a colon keeps what follows the colon; the verb's own help lists its forms."""
    clause = help_line.split(";")[0].strip()
    if len(clause) > SUMMARY_WIDTH and ": " in clause:
        clause = clause.rsplit(": ", 1)[1].strip()
    return clause


def describe():
    return {"schema": "agentik.describe/1", "ok": True, "tool": TOOL, "version": VERSION,
            "summary": SUMMARY, "repo": REPO, "plugin": PLUGIN, "needs": NEEDS,
            "verbs": verbs(_parser()[1]), "reads": READS}


def _setting(key, kind, value, default=None, layer="default", command=None, note=None,
             values=None):
    return {"key": key, "value": value, "default": default,
            "type": "path" if key in PATHS else "integer",
            "choices": None, "summary": SUMMARIES[key],
            "source": {"layer": layer, "path": None, "line": None},
            "change": {"kind": kind, "command": command, "path": None, "block": None,
                       "note": FIXED if kind == "fixed" else note},
            "live": True,
            "values": values if values is not None else
            [] if value is None else [{"layer": layer, "value": value}]}


def _top(cwd):
    try:
        return git_top(cwd)
    except Refusal:
        return None


def settings(cwd, env, key=None):
    """The nine settings of R5, in their order, as they stand in `cwd` under `env`. Over a
    ledger of a format this version does not read, `key` alone answers, when it is one the
    ledger does not set (s4e r1 R7)."""
    form = unread = None
    try:
        found = locate(None, cwd)
    except FormatRefusal as guarded:
        try:
            # d47 R10: format 2 is read; e3 R4: a format-2 file with no decisions/ is refused
            # with doctor's line, not d45's
            found = form = format2.located(None, cwd, refuse=True)
        except Refusal as folderless:
            found, guarded = None, folderless
        if found is None:
            if key is None or key in LEDGER_KEYS:
                raise guarded  # d45 R4: the contract's failure object, as for any refusal
            unread = True
    except Refusal:
        found = None
    home = env.get("HOME") or os.path.expanduser("~")
    cache = os.path.join(home, ".claude", "plugins", "cache")
    # the contract's §4: each layer that sets the key, lowest first; the variable sets it
    # whenever it is not empty, as `respeak_root` reads it, whether or not it names a renderer;
    # the default layer is the root found without it (fk4: the suite's sources, else the file)
    # (one read: the launcher starts once, so a hanging one costs one wall)
    shipped = respeak_root({k: v for k, v in env.items() if k != ENV}, cache)
    named = env.get(ENV) or None
    root = (named if has_renderer(named) else None) if named else shipped
    layered = ([{"layer": "default", "value": shipped}] if shipped else []) + (
        [{"layer": "env", "value": named}] if named else [])
    top = _top(cwd)
    days = _subparsers(_parser()[1]).choices["expire"].get_default("days")
    rows = [_setting("ledger", "launch", found, command="agentik decisions --ledger VALUE show 1",
                     note=FLAG),
            _setting("respeak.root", "launch", root,
                     layer="env" if named else "default",
                     command="%s=VALUE agentik decisions ask" % ENV, note=VARIABLE,
                     values=layered),
            _setting("rows.root", "launch", os.path.join(top, ROOT) if top else None,
                     command="agentik decisions rows --root VALUE", note=FLAG),
            _setting("expire.days", "launch", days, days,
                     command="agentik decisions expire --days VALUE", note=FLAG),
            _setting("cap.in_force", "fixed", None if form or unread else IN_FORCE_CAP,
                     None if form else IN_FORCE_CAP)]
    for name in ("global", "tree", "hq", "repo"):
        figure = CEILINGS[name][0]
        rows.append(_setting("ceiling." + name, "fixed", figure, figure))
    if form:
        # d47 R10: a format-2 ledger says so; a format-1 ledger keeps the nine settings
        rows.append(_format_setting(form))
    return rows


def _format_setting(path):
    """c4 R3: `format` as the front matter of the ledger at `path` sets it: the repo layer,
    the line it stands on, and an edit of that line as its change."""
    value, line = int(format2.FORMAT), _front_line(path, "format")
    row = _setting("format", "edit", value, 1, layer="repo", note=FORMAT_NOTE,
                   values=[{"layer": "default", "value": 1},
                           {"layer": "repo", "value": value, "path": path, "line": line}])
    row["source"] = {"layer": "repo", "path": path, "line": line}
    row["change"].update(path=path, block="format: %s" % format2.FORMAT)
    return row


def _front_line(path, key):
    """The 1-based line of the first `key:` line of the front matter of the file at `path`,
    as `format2.front_value` finds it; None when there is none."""
    lines = read_text(path).splitlines()
    close = format2._fence(lines) or 0
    found = re.compile(r"%s[ \t]*:" % re.escape(key))
    return next((i + 1 for i in range(1, close) if found.match(lines[i])), None)


def config(key=None, cwd=None, env=None):
    cwd = os.getcwd() if cwd is None else cwd
    env = os.environ if env is None else env
    layers = [{"name": "default", "path": None, "present": True, "travels": False},
              {"name": "env", "path": None, "present": bool(env.get(ENV)), "travels": False}]
    found = settings(cwd, env, key)
    # c4 R3: the ledger's file is a layer where a setting stands in it
    layers[1:1] = [{"name": "repo", "path": path, "present": True, "travels": False}
                   for path in sorted({s["source"]["path"] for s in found
                                       if s["source"]["layer"] == "repo"})]
    if key is not None:
        found = [s for s in found if s["key"] == key]
    return {"schema": "agentik.config/1", "ok": True, "tool": TOOL, "layers": layers,
            "settings": found, "warnings": []}


def schema_of(args):
    """The schema of the plug's read that `args` asks for, or None for any other run."""
    if not getattr(args, "json", False):
        return None
    if args.verb == "describe":
        words = list(getattr(args, "words", None) or [])
        return "agentik.config/1" if words else "agentik.describe/1"
    return SCHEMAS.get(args.verb)


def failure(schema, exc):
    """The contract's §2 object for a read stopped by `exc`: `no_cwd` when the working
    directory cannot be read, else `refused`, `bad_file` (a decode error) or `unreadable`."""
    try:
        os.getcwd()
    except OSError as gone:
        code = "no_cwd"
        message = ("the working directory is gone or cannot be read (%s); run the read from "
                   "a folder that exists" % (gone.strerror or gone))
    else:
        code = ("refused" if isinstance(exc, Refusal) else
                "bad_file" if isinstance(exc, UnicodeError) else "unreadable")
        message = str(exc) or exc.__class__.__name__
    return {"schema": schema, "ok": False, "tool": TOOL,
            "error": {"code": code, "message": " ".join(message.split()), "remedy": None}}


def answer_failure(schema, exc, out):
    out.write(json.dumps(failure(schema, exc), indent=2) + "\n")
    return 2


def cmd_describe(args, out, err):
    words = list(getattr(args, "words", None) or [])
    t = getattr(args, "_term", None) or term.Term(out=out, err=err, env=os.environ)
    if not getattr(args, "json", False) or (words and words[0] != "config") or len(words) > 2:
        t.refusal_card(
            label="describe",
            state="usage",
            why=USAGE,
            fix="agentik decisions describe --json",
        )
        return 2
    try:
        got = config(words[1] if len(words) > 1 else None) if words else describe()
    except (Refusal, OSError, UnicodeError) as exc:
        return answer_failure(schema_of(args), exc, out)
    t.json(got)
    return 0
