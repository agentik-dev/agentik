"""`review` of a format-2 ledger (packet c4-ledger-review R2 to R8; ADR 1.1, 1.2 and 1.6).

One prompt a ledger: the rubric `rubrics/ledger.md`, the ledger's path, `check`'s rows for the
ledger's files, the output of the ledger tool's `audit --json` passed as text (or its one line,
`audit: <sentence>`, where it gives none), the questions of OPEN-QUESTIONS.md still open, and the
ledger whole. The run is review's. The reply holds findings and proposals and never a rewrite.

Each proposal is proved by the tool that owns the ledger: it becomes one argv of the ledger tool's
`new`, run in its own fresh temp copy under the output folder, a new git repo on branch main
holding the ledger's files and the CLAUDE.md beside it, committed once, so no proposal's answer
changes another's. What `new` accepts is kept with its change alone: a file it created whole, and
of a file it changed, a unified diff against the copy's original; `render --lint` then runs in that
copy. What it refuses, or a proposal with a line break in a field, is a `refused` finding with
its sentence. Nothing runs in the repo under review: the person runs the commands
`<repo>/<ledger>.proposals.txt` lists, at the repo's top.
"""

import difflib
import json
import os
import re
import shlex
import shutil
import stat
import tempfile

from . import check, review, table

KIND = review.LEDGER
# the ledger tool as a person types it through the suite's command
SHOWN_TOOL = table.LEDGER_TOOL.replace("-", " ", 1)
QUESTIONS = "OPEN-QUESTIONS.md"
# the files of the temp copy, from the ledger's top (R5)
INSTRUCTIONS = "CLAUDE.md"
COPIED = (table.LEDGER, table.LEDGER_FOLDER, QUESTIONS, "PREFERENCES.md", INSTRUCTIONS)
# R4's proposal, its text fields, and the finding a refusal gives
# (packet c5-ledger-prose R1: a proposal is a question alone, with no area, statement or
# retired id, since a released ledger's statements live in its spec store)
PROPOSAL_FIELDS = ("title", "stands", "choice", "options", "recommend")
TEXT_FIELDS = ("title", "stands", "choice", "recommend")
REFUSED = "refused"
QUESTION = re.compile(r"## \d+\. ")
HEADING = re.compile(r"^## ", re.M)
ANSWER = "**Your answer:**"
CUT = "the audit's output was cut at its 1 MiB bound"
# git for the temp copy: no program the configuration names, no hook, no signing
GIT = ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
       "-c", "commit.gpgsign=false", "-c", "user.name=agentik-consult",
       "-c", "user.email=agentik-consult"]


class Copy(Exception):
    """The temp copy could not be made; its argument says why."""


# --- the input (R2) -----------------------------------------------------------------------------

def read(path):
    """The text at `path`, or None where it cannot be read."""
    try:
        with open(path, "rb") as fh:
            return fh.read().decode("utf-8", errors="replace")
    except OSError:
        return None


def open_questions(text):
    """Each section of OPEN-QUESTIONS.md headed `## N. Title` whose `**Your answer:**` line has
    nothing after it in the section, or which has no such line, whole."""
    found = []
    starts = [m.start() for m in HEADING.finditer(text)]
    for i, at in enumerate(starts):
        part = text[at:starts[i + 1] if i + 1 < len(starts) else len(text)]
        if not QUESTION.match(part):
            continue
        if ANSWER in part and part.split(ANSWER, 1)[1].strip():
            continue
        found.append(part.rstrip("\n") + "\n")
    return found


def tool(env, tops):
    """(the ledger tool's absolute path, None), or (None, why it is not run)."""
    exe = shutil.which(table.LEDGER_TOOL, path=env.get("PATH"))
    if not exe:
        return None, "%s is not on PATH" % table.LEDGER_TOOL
    exe = os.path.abspath(exe)
    held = check.inside(exe, tops)
    if held:
        return None, ("the %s found on PATH, %s, is inside the repo under review %s, so it is "
                      "not run" % (table.LEDGER_TOOL, exe, held))
    return exe, None


def sentence(code, out, err):
    """A tool's one sentence: the last line of its stderr, else of its stdout, spaces closed up."""
    every = [" ".join(ln.split()) for ln in (table.lines(err) or table.lines(out))]
    return every[-1] if every else "exit %s with no line" % code


def audit_argv(exe, path):
    return [exe, "audit", "--json", "--ledger", path]


def run_audit(path, top, env, tops):
    """(audit's stdout, None, whether it was cut at the runner's bound) where it answers, else
    (None, its one line `audit: <sentence>`, False). Its JSON is passed on as text, never
    parsed, so a format-2 audit reaches the model as it is; a cut is said, never silent (n15)."""
    exe, why = tool(env, tops)
    if not exe:
        return None, "audit: " + why, False
    try:
        code, out, err = check.bounded(audit_argv(exe, path), top, check.child_env(env),
                                       table.WALL, cap=check.OUT_BYTES + 1)
    except check.Timeout:
        return None, "audit: no answer inside its wall of %d s" % table.WALL, False
    except OSError as exc:
        return None, "audit: could not start: %s" % (exc.strerror or exc), False
    if code == 0 and out.strip():
        data = out.encode("utf-8", "surrogateescape")
        if len(data) > check.OUT_BYTES:
            return data[:check.OUT_BYTES].decode("utf-8", errors="ignore"), None, True
        return out, None, False
    return None, "audit: " + sentence(code, out, err), False


def fenced(text):
    fence = review.fence_for(text)
    body = text if text.endswith("\n") or not text else text + "\n"
    return fence + "\n" + body + fence


def build_prompt(rubric_text, shown, rows, text, questions, audit_out=None, audit_line=None,
                 audit_cut=False):
    """The one prompt of one ledger (R2): the rubric, the path, check's rows for the ledger's
    files (None in a dry run), audit's output as text or its one line, the open questions and
    the ledger whole."""
    if rows is None:
        said = ["Not run in this dry run."]
    elif not rows:
        said = ["None: the check gave no row for the ledger's files."]
    else:
        said = [review.row_line(r) for r in rows]
    audit = fenced(audit_out) if audit_out is not None else (audit_line or "audit: not run")
    if audit_cut:
        audit = "Its JSON is incomplete: %s.\n\n%s" % (CUT, audit)
    asked = fenced("\n".join(questions)) if questions else "None: no question is open."
    return "\n".join([rubric_text.rstrip("\n"), "", "## The ledger under review", "",
                      "Path: %s" % shown, "Kind: %s" % KIND, "",
                      "## The check's rows for the ledger's files", ""] + said +
                     ["", "## The audit's output", "", audit, "", "## The open questions", "",
                      asked, "", "## The ledger's text", "", fenced(text)]) + "\n"


# --- the reply (R4) ----------------------------------------------------------------------------

def proposal(n, p):
    """Proposal `n` of R4's shape as c5's R1 cut it, the five fields alone; raises Unread. A key
    outside them, `area`, `statements` or `retires` among them, is not read."""
    if not isinstance(p, dict):
        raise review.Unread("proposal %d is not an object" % n)

    def wrong(key, shape):
        return review.Unread("proposal %d's %s is %s, not %s"
                             % (n, key, json.dumps(p.get(key))[:80], shape))
    for key in TEXT_FIELDS:
        if not isinstance(p.get(key), str):
            raise wrong(key, "a text")
    options = p.get("options")
    if not isinstance(options, list) or not all(
            isinstance(o, dict) and isinstance(o.get("label"), str)
            and isinstance(o.get("effect"), str) for o in options):
        raise wrong("options", "a list of {label, effect}")
    return {"title": p["title"], "stands": p["stands"], "choice": p["choice"],
            "options": [{"label": o["label"], "effect": o["effect"]} for o in options],
            "recommend": p["recommend"]}


def parse_reply(text, allowed):
    """(findings, proposals) of a reply in R4's shape; raises Unread. `rewrite` is null or
    absent: the rendered ledger is never rewritten."""
    data = review.reply_object(text)
    if not isinstance(data, dict) or not isinstance(data.get("findings"), list) \
            or not isinstance(data.get("proposals"), list):
        raise review.Unread("the reply is not one object with findings and proposals")
    if data.get("rewrite") is not None:
        raise review.Unread("the reply's rewrite is not null, and a ledger is never rewritten")
    findings = review.read_findings(data["findings"], allowed)
    return findings, [proposal(n, p) for n, p in enumerate(data["proposals"], 1)]


# --- the proposals, proved by the ledger tool (R5) ------------------------------------------

def broken(value):
    return bool(value) and value.splitlines()[0] != value


def line_break(p):
    """This tool's sentence where a field of proposal `p` that becomes a word of `new` holds a
    line break, else None: a command of the proposals is one line (N1, part of R4's shape)."""
    fields = [(key, p[key]) for key in TEXT_FIELDS]
    for k, o in enumerate(p["options"], 1):
        fields += [("option %d's label" % k, o["label"]), ("option %d's effect" % k, o["effect"])]
    for name, value in fields:
        if broken(value):
            return ("agentik-consult: the proposal's %s holds a line break, and each command of "
                    "the proposals is one line, so new was not run for it" % name)
    return None


def one_line(text):
    return " ".join(text.split())


def new_pairs(p):
    """[(flag, value)] of `new` for proposal `p` (R5; c5's R2): the words `new` takes before and
    after the ledger tool's `c3-statements-out`, so no version of that tool is asked."""
    pairs = [("--title", p["title"]), ("--stands", p["stands"]), ("--choice", p["choice"])]
    pairs += [("--option", "%s: %s" % (o["label"], o["effect"])) for o in p["options"]]
    pairs.append(("--recommend", p["recommend"]))
    return pairs


def new_words(p):
    """The words of `new` for proposal `p`, after the verb, each `--flag=value`, so a value that
    starts with `-` reaches `new` as the flag's value (R5, n17)."""
    return ["%s=%s" % pair for pair in new_pairs(p)]


def shown_new(p):
    """The command a person runs at the repo's top, each value shell-quoted (R6, n17)."""
    return " ".join([SHOWN_TOOL, "new"] + ["%s=%s" % (flag, shlex.quote(value))
                                           for flag, value in new_pairs(p)])


def files_of(folder):
    """{path from `folder`: its bytes} of every file under `folder`, its .git aside."""
    found = {}
    for here, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        for name in names:
            path = os.path.join(here, name)
            if os.path.isfile(path) and not os.path.islink(path):
                with open(path, "rb") as fh:
                    found[os.path.relpath(path, folder).replace(os.sep, "/")] = fh.read()
    return found


def git(copy, env, *args):
    try:
        code, out, err = check.bounded(GIT + ["-C", copy] + list(args), copy,
                                       check.child_env(env), table.WALL)
    except check.Timeout:
        raise Copy("git %s gave no answer inside %d s" % (args[0], table.WALL))
    except OSError as exc:
        raise Copy("git could not start: %s" % (exc.strerror or exc))
    if code != 0:
        raise Copy("git %s exited %d: %s" % (args[0], code, sentence(code, out, err)))


def link_in(top, names):
    """The first path, from `top`, that is a symlink among `names` and everything under the
    folders among them, read with lstat and never followed; None where there is none (B1)."""
    for name in names:
        path = os.path.join(top, name)
        try:
            mode = os.lstat(path).st_mode
        except OSError:
            continue
        if stat.S_ISLNK(mode):
            return name
        if not stat.S_ISDIR(mode):
            continue
        for here, dirs, files in os.walk(path):
            dirs[:] = sorted(dirs)
            for entry in dirs + sorted(files):
                full = os.path.join(here, entry)
                if os.path.islink(full):
                    return os.path.relpath(full, top).replace(os.sep, "/")
    return None


def stopped(results):
    """How far the proposals got before a stop: none, or how many were proved (N2 of review 2)."""
    if not results:
        return "so no proposal was proved"
    return "so the proposals stopped there: %s proved before it" % (
        "1 proposal was" if len(results) == 1 else "%d proposals were" % len(results))


def link_why(where, rel, results):
    return "%s %s is a symlink, and `new` would write through it, %s" % (where, rel,
                                                                         stopped(results))


class Link(Exception):
    """A symlink met among the ledger's files as they are copied; `rel` is its path (B1)."""

    def __init__(self, rel):
        Exception.__init__(self, rel)
        self.rel = rel


def copy_in(top, rel, copy):
    """Copy `rel` from `top` into `copy`, each path read with lstat as it is met: a folder walked,
    a regular file copied as a new file, a symlink refused with Link (the CLAUDE.md beside the
    ledger aside, copied by its content: N3), anything else left out; True where something was
    copied (B1 of review 2)."""
    src, dst = os.path.join(top, rel), os.path.join(copy, rel)
    try:
        mode = os.lstat(src).st_mode
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(mode):
        if rel != INSTRUCTIONS:
            raise Link(rel)
        if not os.path.isfile(src):
            return False
        mode = stat.S_IFREG
    if stat.S_ISDIR(mode):
        os.mkdir(dst)
        for name in sorted(os.listdir(src)):
            copy_in(top, rel + "/" + name, copy)
        return True
    if not stat.S_ISREG(mode):
        return False
    with open(src, "rb") as fh, open(dst, "xb") as out:
        shutil.copyfileobj(fh, out)
    return True


def temp_copy(top, env, tops):
    """A new git repo in the process's temp folder, outside the output folder and every repo
    under review, on branch main, holding the ledger's files and the CLAUDE.md beside it as
    they stand, committed once, with no symlink in it; raises Link where one is met among the
    ledger's files, else Copy on a failure. It is removed in a `finally` on every way out but
    its return (n20)."""
    copy = tempfile.mkdtemp(prefix=".ledger-")
    made = False
    try:
        held = check.inside(copy, tops)
        if held:
            raise Copy("the temp folder %s is inside the repo under review %s" % (copy, held))
        taken = []
        try:
            for name in COPIED:
                if copy_in(top, name, copy):
                    taken.append(name)
        except OSError as exc:
            raise Copy("the ledger's files could not be copied: %s" % exc)
        # init then symbolic-ref, not `init -b`, which needs git 2.28 (n20)
        git(copy, env, "init", "-q")
        git(copy, env, "symbolic-ref", "HEAD", "refs/heads/main")
        git(copy, env, "add", "--", *taken)
        git(copy, env, "commit", "-q", "--no-verify", "-m", "the ledger as it stands")
        made = True
        return copy
    finally:
        if not made:
            shutil.rmtree(copy, ignore_errors=True)


def unified(rel, old, new):
    """The unified diff, as bytes, of `rel` from `old` to `new`, as git and patch apply it: lines
    split at a newline alone, and a last line with none followed by git's marker (N4; B2 of
    review 2)."""
    def lines(data):
        parts = data.decode("utf-8", errors="replace").split("\n")
        return [part + "\n" for part in parts[:-1]] + ([parts[-1]] if parts[-1] else [])
    out = []
    for ln in difflib.unified_diff(lines(old), lines(new), "a/" + rel, "b/" + rel):
        out.append(ln if ln.endswith("\n") else ln + "\n\\ No newline at end of file\n")
    return "".join(out).encode("utf-8")


def keep(n, before, after, folder, under):
    """The change `new` made in its copy, under `folder`/n: a file it created whole, and of a
    file it changed, `<file>.diff`, its unified diff against the copy's original; their paths."""
    kept = []
    for rel in sorted(after):
        old = before.get(rel)
        if old == after[rel]:
            continue
        name, data = (rel, after[rel]) if old is None else (rel + ".diff",
                                                           unified(rel, old, after[rel]))
        path = os.path.join(folder, str(n), name)
        if review.holder(os.path.dirname(path), under):
            raise Copy("the proposal output is inside a repo under review")
        review.write_bytes(path, data)
        kept.append(path)
    return kept


def render_lint(exe, led, copy, env):
    """`render --lint`'s line on a proposal's temp copy, after `new` accepted it."""
    try:
        code, out, err = check.bounded([exe, "render", "--lint", "--ledger", led], copy,
                                       check.child_env(env), table.WALL)
    except check.Timeout:
        return "no answer inside its wall of %d s" % table.WALL
    except OSError as exc:
        return "could not start: %s" % (exc.strerror or exc)
    every = [" ".join(ln.split()) for ln in table.lines(out) + table.lines(err)]
    return ("exit %d: " % code if code else "") + ("; ".join(every) or "no line")


def prove(proposals, top, ctx, folder):
    """(each proposal's result, why it or the next ones were not proved, or None, the remedy for
    that, or None). A result is
    {n, proposal, verdict: accepted, said, warnings, written, lint} or {..., refused, sentence}.
    Each proposal runs in its own fresh temp copy, removed after it (N8)."""
    exe, why = tool(ctx["env"], ctx["tops"])
    if not exe:
        return [], "%s, %s" % (why, stopped([])), table.REMEDY[table.LEDGER_TOOL]
    env = check.child_env(ctx["env"])
    results = []
    for n, p in enumerate(proposals, 1):
        got = {"n": n, "proposal": p}
        said = line_break(p)
        if said:
            got.update(verdict=REFUSED, sentence=said)
            results.append(got)
            continue
        try:
            copy = temp_copy(top, ctx["env"], ctx["tops"])
        except Link as exc:
            return results, link_why("the ledger's file", exc.rel, results), None
        except Copy as exc:
            return results, "the temp copy could not be made: %s, %s" % (exc, stopped(results)), \
                table.REMEDY[table.LEDGER_TOOL]
        try:
            led = os.path.join(copy, table.LEDGER)
            before = files_of(copy)
            argv = [exe, "new", "--ledger", led] + new_words(p)
            try:
                code, out, err = check.bounded(argv, copy, env, table.WALL)
            except check.Timeout:
                code, out, err = None, "", "no answer inside its wall of %d s" % table.WALL
            except OSError as exc:
                code, out, err = None, "", "could not start: %s" % (exc.strerror or exc)
            found = link_in(copy, sorted(set(os.listdir(copy)) - {".git"}))
            if found:
                return results, link_why("after proposal %d, the temp copy's" % n, found,
                                         results), None
            if code == 0:
                try:
                    written = keep(n, before, files_of(copy), folder, ctx["tops"])
                except Copy as exc:
                    return results, "%s, %s" % (exc, stopped(results)), None
                got.update(verdict="accepted", said=table.lines(out), warnings=table.lines(err),
                           written=written,
                           lint=render_lint(exe, led, copy, ctx["env"]))
            else:
                got.update(verdict=REFUSED, sentence=sentence(code, out, err))
            results.append(got)
        finally:
            shutil.rmtree(copy, ignore_errors=True)
    return results, None, None


# --- the output (R6) and the row (R8) -----------------------------------------------------------

def block(lines):
    return [fenced("\n".join(lines))] if lines else []


def page(shown, rubric_path, findings, proposals, results, audit_line, why, txt, cut=False):
    cell = review.cell
    lines = ["# Review of %s" % shown, "", "| item | value |", "|---|---|",
             "| file | %s |" % cell(shown), "| kind | %s |" % KIND,
             "| rubric | %s |" % os.path.basename(rubric_path),
             "| audit | %s |" % (cell(audit_line) if audit_line else "answered; its JSON was in "
                                  "the prompt" + ("; " + CUT if cut else "")),
             "| proposals | %d, %d refused |" % (len(proposals), sum(
                 r["verdict"] == REFUSED for r in results)),
             "| commands | %s |" % cell(txt)]
    if why:
        lines.append("| not proved | %s |" % cell(why))
    lines.append("")
    if findings:
        lines += ["| lines | first words | name | test | detail | action |",
                  "|---|---|---|---|---|---|"]
        lines += ["| %s |" % " | ".join(cell(f[k]) for k in review.FIELDS) for f in findings]
    else:
        lines.append("No finding.")
    done = {r["n"]: r for r in results}
    for n, p in enumerate(proposals, 1):
        r = done.get(n)
        lines += ["", "## Proposal %d: %s" % (n, one_line(p["title"])), ""]
        if r is None:
            lines += ["Not proved: %s. It has no line in the commands." % why, ""]
        elif r["verdict"] == REFUSED:
            lines += ["It was refused, so it is a `refused` finding and has no line in the "
                      "commands:", ""] + block([r["sentence"]]) + [""]
        else:
            lines += ["`new` accepted it in the temp copy:", ""] + block(r["said"]) + [""]
            lines += (["Its warnings:", ""] + block(r["warnings"]) + [""]) if r["warnings"] \
                else ["No warning.", ""]
            lines += ["Written, in the output folder:", ""] + \
                ["- %s" % path for path in r["written"]] + [""]
            lines += ["`render --lint` in its copy: %s" % r["lint"], ""]
        lines += ["The command, run at the repo's top:", "", fenced(shown_new(p))]
    return "\n".join(lines) + "\n"


def counted(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def review_ledger(top, rel, rows, ctx):
    """The row of one ledger's run; writes its page, its proposals and its commands under ctx's
    output folder."""
    path = os.path.join(top, rel)
    rubric_path, rubric_text = review.rubric(KIND)
    text = read(path)
    if text is None:
        return review.file_row(top, rel, KIND, "unknown", "%s cannot be read" % rel)
    questions = open_questions(read(os.path.join(top, QUESTIONS)) or "")
    base = os.path.join(ctx["out"], ctx["names"][top], rel)
    audit = {}

    def prompt():
        audit["out"], audit["line"], audit["cut"] = run_audit(path, top, ctx["env"], ctx["tops"])
        return build_prompt(rubric_text, rel, rows, text, questions, audit["out"], audit["line"],
                            audit["cut"])
    failed, out = review.ask(top, rel, KIND, prompt, base, ctx)
    if failed:
        if audit.get("cut"):
            failed["detail"] = "%s; %s" % (failed["detail"], CUT)
        return failed
    raw = base + ".reply.txt"
    try:
        findings, proposals = parse_reply(review.reply_text(out), set(review.names(rubric_text)))
    except review.Unread as exc:
        review.write_text(raw, out)
        return review.file_row(top, rel, KIND, "unknown", "%s; the raw reply is kept in %s"
                               % (exc, raw), output=raw)
    results, why, remedy = prove(proposals, top, ctx, base + ".proposals") if proposals \
        else ([], None, None)
    found = len(findings)
    refused = [r for r in results if r["verdict"] == REFUSED]
    findings += [{"lines": "", "first_words": one_line(r["proposal"]["title"]), "name": REFUSED,
                  "test": None, "detail": r["sentence"],
                  "action": "Reword the proposal; it has no line in the commands."}
                 for r in refused]
    txt = base + ".proposals.txt"
    review.write_text(txt, "".join(shown_new(r["proposal"]) + "\n" for r in results
                                   if r["verdict"] == "accepted"))
    out_page = base + ".review.md"
    review.write_text(out_page, page(rel, rubric_path, findings, proposals, results,
                                     audit.get("line"), why, txt, audit.get("cut")))
    detail = "%s, %s, %d refused; %s" % (counted(found, "finding"),
                                         counted(len(proposals), "proposal"), len(refused),
                                         out_page)
    if audit.get("cut"):
        detail = "%s; %s" % (detail, CUT)
    more = {"findings": found, "proposals": len(proposals), "refused": len(refused),
            "output": out_page, "commands": txt}
    if why:
        return review.file_row(top, rel, KIND, "unknown", "%s; %s" % (why, detail),
                               remedy=remedy, **more)
    return review.file_row(top, rel, KIND, "ok", detail, **more)


def dry_facts(top, rel, env, tops):
    """(the prompt's size without check's rows and audit's output, audit's command, a sentence
    on whether audit answers for this ledger's format, and whether it does). It runs `audit`,
    which writes nothing, and starts nothing else (R8, n21)."""
    path = os.path.join(top, rel)
    _, rubric_text = review.rubric(KIND)
    questions = open_questions(read(os.path.join(top, QUESTIONS)) or "")
    size = len(build_prompt(rubric_text, rel, None, read(path) or "", questions,
                            audit_line="audit: not run in this dry run").encode("utf-8"))
    exe, why = tool(env, tops)
    command = " ".join(shlex.quote(w) for w in audit_argv(exe or table.LEDGER_TOOL, path))
    if not exe:
        return size, command, why, False
    out, line, _ = run_audit(path, top, env, tops)
    if out is not None:
        return size, command, "its audit answers for this format-2 ledger", True
    return size, command, "its audit gives no answer for this format-2 ledger: %s" \
        % line[len("audit: "):], False
