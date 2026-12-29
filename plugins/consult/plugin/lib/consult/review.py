"""`review [PATH...] [--json] [--out DIR] [--dry-run] [--yes]`: a proposed rewrite a person asks
for (packet c3-review R1 to R8; ADR 1.1, 1.5 and 1.6). A format-2 ledger is reviewed by
`ledger.py` (packet c4-ledger-review), through this module's scope, harness run and reply reading.
The top's SPEC.md, named as a file PATH, is the kind `spec`, reviewed by statement id with the
rubric `rubrics/spec-md.md`; its proposals are the spec tool's to make (cn1-consult-inprocess-m2 R4).

Each file of the four kinds review reads gets one prompt: its rubric (a file under `rubrics/`,
read at run time), the file's path and kind, `check`'s rows for it, and its text whole. The
prompt runs as `agentik-harness exec --json`, by its absolute path, in a new empty folder under
the output folder, through check's bounded runner; review passes no lane, host or model, so the
harness's own defaults choose. Every file git lists or ignores in every repo under review, and
git's HEAD, index, refs, packed-refs, config and hooks, is hashed before and after each file's
run, and a change is a fail row that stops the run. What review writes goes to an output folder
outside every repo under review.
"""

import datetime
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile

from agentik_term import term

from . import check, discover, gaps, table
from .activity import activity

HERE = os.path.dirname(os.path.abspath(__file__))
RUBRICS = os.path.join(HERE, "rubrics")
# the kinds review reads, each with its rubric's file (R1, R3), none under a structural file's name
RUBRIC_OF = {"claude-md": "claude-md.md", "agents-md": "claude-md.md", "skill": "skill.md",
             "agent": "agent.md", "ledger": "ledger.md", "spec": "spec-md.md"}
# the four kinds of file c3 reads; a format-2 ledger is the kind LEDGER (c4 R1)
# and a ledger of another format is left out naming the ledger tool's MIGRATE
KINDS = ("claude-md", "agents-md", "skill", "agent")
LEDGER = "ledger"
# the spec store's rendered file at the top, the kind SPEC when named as a file PATH
# (cn1-consult-inprocess-m2 R4, n48); review starts no spec tool for it (NOT_RUN)
SPEC = "spec"
MIGRATE = "%s migrate --plan" % table.LEDGER_TOOL.replace("-", " ", 1)
# the format review gives a ledger marked 2 with no records' folder beside it (N2 of review 1)
NO_FOLDER = "2 with no %s/ folder" % table.LEDGER_FOLDER
HARNESS = "agentik-harness"
# check's checkers review does not run: their rows are about no kind review reads, and each
# starts a child a file (packet c9-spec-kinds R9)
NOT_RUN = ("requirements-lint", "spec-check")
HARNESS_REMEDY = "claude plugin install harness@agentik, then /harness:install-cli"
LABEL = "consult-review"
# seconds one file's harness run may take (R4), and the ledger tool's measure (R6)
WALL = 600
MEASURE_WALL = 60
# files one run takes (R1)
MOST = 10
# the bytes of a reply review reads (N9): a longer one is an unknown row, its first MiB kept
REPLY_BYTES = 1 << 20
# the prompt is one command word: room is left beside it, and Linux holds one word to 128 KiB (n15);
# the margin, 4 KiB, is consult's own bound, no other tool's figure
WORD_MARGIN = 1 << 12
LINUX_WORD = 1 << 17
# a rubric's name line, in its `## The names` section: `- **name**: meaning`
NAME_LINE = re.compile(r"^- \*\*([^*]+)\*\*: ")
FENCE_LINE = re.compile(r"^[ \t]*(`{3,}|~{3,})[ \t]*([A-Za-z]*)[ \t]*$", re.M)
# the keys of the harness's JSON answer that may hold the model's reply, in the order tried
REPLY_KEYS = ("result", "reply", "output", "response", "text", "stdout")
FIELDS = ("lines", "first_words", "name", "test", "detail", "action")
# R5's shape of each field, as a refusal says it
SHAPE_SAID = {"lines": "a text or a whole number", "test": "a whole number or null",
              "first_words": "a text", "name": "a text", "detail": "a text", "action": "a text"}


class Usage(Exception):
    """A refusal, exit 2 and nothing run: (message id, values)."""


class Unread(Exception):
    """A reply review cannot read (R5); its argument says why."""


# --- the rubrics and the prompt ------------------------------------------------------------------

def rubric(kind):
    """(the rubric's path, its text) for a file of `kind`."""
    path = os.path.join(RUBRICS, RUBRIC_OF[kind])
    with open(path, encoding="utf-8") as fh:
        return path, fh.read()


def names(text):
    """The names a rubric's `## The names` section lists."""
    found, inside = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            inside = line.strip() == "## The names"
        elif inside:
            m = NAME_LINE.match(line)
            if m:
                found.append(m.group(1).strip())
    return found


def fence_for(text):
    """A backtick fence longer than any run of backticks in `text`."""
    runs = [len(m) for m in re.findall(r"`+", text)]
    return "`" * max([3] + [n + 1 for n in runs])


def row_line(r):
    line = "- %s, %s: %s" % (r.get("status"), r.get("checker") or r.get("name"), r.get("detail"))
    return line + ("\n  %s" % r["line"] if r.get("line") and r["line"] != r.get("detail") else "")


def build_prompt(rubric_text, shown, kind, rows, text):
    """The one prompt of one file (R4): the rubric, the file's path and kind, check's rows for it
    (None in a dry run, where check is not run), and the file's text whole."""
    if rows is None:
        said = ["Not run in this dry run."]
    elif not rows:
        said = ["None: the check gave no row for this file."]
    else:
        said = [row_line(r) for r in rows]
    fence = fence_for(text)
    body = text if text.endswith("\n") or not text else text + "\n"
    return "\n".join([rubric_text.rstrip("\n"), "", "## The file under review", "",
                      "Path: %s" % shown, "Kind: %s" % kind, "",
                      "## The check's rows for this file", ""] + said +
                     ["", "## The file's text", "", fence]) + "\n" + body + fence + "\n"


def harness_argv(exe, cwd, prompt):
    return [exe, "exec", "--json", "--label", LABEL, "--cwd", cwd, "--", prompt]


def word_room(argv, env):
    """The bytes one more command word can hold beside `argv` and `env` here: the system's
    ARG_MAX less each word with its end byte and pointer, and a margin; on Linux at most its
    one-word bound less the end byte (n15)."""
    try:
        most = os.sysconf("SC_ARG_MAX")
    except (AttributeError, ValueError, OSError):
        most = 1 << 18
    words = [w.encode("utf-8", "surrogateescape") for w in argv]
    words += [("%s=%s" % kv).encode("utf-8", "surrogateescape") for kv in env.items()]
    room = most - sum(len(w) + 1 + 8 for w in words) - 8 - 1 - 8 - WORD_MARGIN
    if sys.platform.startswith("linux"):
        room = min(room, LINUX_WORD - 1)
    return max(room, 0)


def end_group(pid):
    try:
        os.killpg(pid, signal.SIGKILL)
    except OSError:
        pass


def run_harness(argv, cwd, env, wall, cap):
    """check.bounded's run, in its own process group, and that group ended at the harness's exit
    too, before the after-hash, so a child it left behind in the group writes nothing later
    (n14). A child that leaves the group is out of reach and is not ended."""
    child = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             start_new_session=True)
    try:
        out, err = child.communicate(timeout=wall)
    except subprocess.TimeoutExpired:
        end_group(child.pid)
        try:
            child.communicate(timeout=check.REAP)
        except subprocess.TimeoutExpired:
            for pipe in (child.stdout, child.stderr):
                try:
                    pipe.close()
                except OSError:
                    pass
            try:
                child.wait(timeout=check.REAP)
            except subprocess.TimeoutExpired:
                pass
        raise check.Timeout()
    # the group keeps the leader's id while any member lives, so no other process holds it
    end_group(child.pid)
    decode = lambda b: b[:cap].decode("utf-8", errors="replace")  # noqa: E731
    return child.returncode, decode(out), decode(err)


# --- the reply ---------------------------------------------------------------------------------

def strings(data):
    """Every text value `data` holds, at any depth."""
    if isinstance(data, str):
        yield data
    elif isinstance(data, dict):
        for value in data.values():
            for found in strings(value):
                yield found
    elif isinstance(data, list):
        for value in data:
            for found in strings(value):
                yield found


def reply_text(out):
    """The model's reply from the harness's `exec --json` answer: the first of REPLY_KEYS that
    holds text, else the longest text anywhere in the answer, or in a line of JSON lines, that
    names `findings`; else the answer as printed."""
    try:
        answers = [json.loads(out)]
    except (ValueError, RecursionError):
        answers = []
        for line in out.splitlines():
            try:
                answers.append(json.loads(line))
            except (ValueError, RecursionError):
                continue
    for data in answers:
        if isinstance(data, dict) and "findings" in data:
            return out
        if isinstance(data, dict) and data.get("ok") is False:
            raise Unread("the harness answered ok false: %s" % (data.get("error") or
                                                                 data.get("detail") or "no reason"))
    for data in answers:
        if isinstance(data, dict):
            for key in REPLY_KEYS:
                if isinstance(data.get(key), str) and data[key].strip():
                    return data[key]
    held = [text for data in answers for text in strings(data) if '"findings"' in text]
    return max(held, key=len) if held else out


def shaped(key, value):
    """Whether `value` is of R5's shape for the finding's field `key`."""
    if key == "lines":
        return isinstance(value, str) or (isinstance(value, int) and not isinstance(value, bool))
    if key == "test":
        return value is None or (isinstance(value, int) and not isinstance(value, bool))
    return isinstance(value, str)


def blocks(text):
    """The text of each fenced block of `text`, in order; an unclosed one runs to the end."""
    found, opened = [], None
    for m in FENCE_LINE.finditer(text):
        if opened is None:
            opened = m
        elif (m.group(1)[0] == opened.group(1)[0] and len(m.group(1)) >= len(opened.group(1))
              and not m.group(2)):
            found.append(text[opened.end():m.start()])
            opened = None
    if opened is not None:
        found.append(text[opened.end():])
    return found


def reply_in(block):
    """The object `block` holds when it parses and names `findings`, else None."""
    at = block.find("{")
    if at < 0:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(block, at)
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) and "findings" in data else None


def reply_object(text):
    """The reply's JSON value; raises Unread. Of several fenced blocks the last that parses and
    holds `findings` is the reply (N5); with none, the first block marked json, else the first
    block, else the text, is read and its fault said."""
    replies = [d for d in (reply_in(b) for b in blocks(text)) if d is not None]
    if replies:
        data = replies[-1]
    else:
        fences = list(FENCE_LINE.finditer(text))
        marked = [m for m in fences if m.group(2).lower() == "json"]
        start = (marked or fences)[0].end() if fences else 0
        at = text.find("{", start)
        if at < 0:
            raise Unread("the reply holds no JSON object")
        try:
            data, _ = json.JSONDecoder().raw_decode(text, at)
        except (ValueError, RecursionError) as exc:
            raise Unread("the reply's JSON does not parse: %s" % exc)
    return data


def parse_reply(text, allowed):
    """(findings, rewrite) of a reply in R5's shape; raises Unread."""
    data = reply_object(text)
    if not isinstance(data, dict) or not isinstance(data.get("findings"), list) \
            or "rewrite" not in data:
        raise Unread("the reply is not one object with findings and rewrite")
    rewrite = data["rewrite"]
    if rewrite is not None and not isinstance(rewrite, str):
        raise Unread("the reply's rewrite is neither text nor null")
    return read_findings(data["findings"], allowed), rewrite


def read_findings(items, allowed):
    """The findings of R5's shape, each named from `allowed`; raises Unread."""
    findings = []
    for n, f in enumerate(items, 1):
        if not isinstance(f, dict):
            raise Unread("finding %d is not an object" % n)
        for key in FIELDS:
            if not shaped(key, f.get(key)):
                raise Unread("finding %d's %s is %s, not %s" % (
                    n, key, json.dumps(f.get(key))[:80], SHAPE_SAID[key]))
        name = f.get("name")
        if name not in allowed:
            raise Unread("finding %d names %s, which its rubric does not list"
                         % (n, json.dumps(name)))
        findings.append({k: f.get(k) for k in FIELDS})
    return findings


# --- the repo, read-only (R7) ------------------------------------------------------------------

def sum_of(path):
    """The sum of the file at `path`, or a word for what stands there instead."""
    try:
        if os.path.islink(path):
            return "link " + os.readlink(path)
        if os.path.isfile(path):
            h = hashlib.sha256()
            with open(path, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 16), b""):
                    h.update(chunk)
            return h.hexdigest()
        return "not a file" if os.path.lexists(path) else "absent"
    except OSError as exc:
        return "unreadable %s" % (exc.strerror or exc)


def ignored(top, env):
    """The files git ignores in `top`, each listed, relative to it."""
    code, out = discover.git(top, env, "ls-files", "-z", "-o", "-i", "--exclude-standard")
    return [name for name in out.split("\0") if name] if code == 0 else []


def git_own(top, env):
    """{name: path} of git's own files whose change during a run matters (n13): HEAD and the
    index of `top`'s git folder, and of its common folder packed-refs, config and every file
    under refs/ and hooks/; a name is from `top` where the file is under it, else whole."""
    code, out = discover.git(top, env, "rev-parse", "--git-dir", "--git-common-dir")
    dirs = [d for d in out.splitlines() if d] if code == 0 else []
    if len(dirs) != 2:
        return {}
    real = os.path.realpath(top)
    own, common = (os.path.realpath(os.path.join(real, d)) for d in dirs)
    paths = [os.path.join(own, "HEAD"), os.path.join(own, "index"),
             os.path.join(common, "packed-refs"), os.path.join(common, "config")]
    for sub in ("refs", "hooks"):
        for here, folders, names in os.walk(os.path.join(common, sub)):
            folders.sort()
            paths += [os.path.join(here, n) for n in sorted(names)]
    found = {}
    for path in paths:
        rel = os.path.relpath(path, real).replace(os.sep, "/")
        found[path if rel == ".." or rel.startswith("../") else rel] = path
    return found


def snapshot(top, env):
    """{path: its sum} of every file git lists in `top`, every file it ignores, and git's own
    files a write to which matters (n13)."""
    sums = {}
    for rel in sorted(set(discover.listed(top, env) or []) | set(ignored(top, env))):
        sums[rel] = sum_of(os.path.join(top, rel))
    for name, path in git_own(top, env).items():
        sums[name] = sum_of(path)
    return sums


def changed(before, after):
    return sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))


def snapshots(tops, env):
    """{top: its snapshot} of every repo under review (N3)."""
    return {top: snapshot(top, env) for top in tops}


def moves(own, before, after):
    """The paths that changed in any repo under review: from `own`'s top for its own files, whole
    for another repo's."""
    found = []
    for top in before:
        found += [rel if top == own else os.path.join(top, rel)
                  for rel in changed(before[top], after[top])]
    return found


# --- the files and the output folder (R1, R6) --------------------------------------------------

def ledger_format(top):
    """The format of the ledger at `top` as review takes it (c4 R1): "2" only where its front
    matter says 2 and the records' folder stands beside it."""
    fmt = table.ledger_format(os.path.join(top, table.LEDGER))
    if fmt == "2" and not os.path.isdir(os.path.join(top, table.LEDGER_FOLDER)):
        return NO_FOLDER
    return fmt


def ledger_target(top, rel, path):
    """The kind of a file PATH of the ledger's kind: LEDGER for a format-2 ledger file at the
    top; raises Usage for a format-1 one, a record, the questions or the preferences (c4 R1)."""
    if rel != table.LEDGER:
        raise Usage("usage.review_ledger_part", {"path": path,
                                                  "ledger": os.path.join(top, table.LEDGER)})
    fmt = ledger_format(top)
    if fmt == NO_FOLDER:
        raise Usage("usage.review_ledger_no_folder", {"path": path,
                                                      "folder": table.LEDGER_FOLDER})
    if fmt != "2":
        raise Usage("usage.review_ledger_format", {"path": path, "format": fmt, "migrate": MIGRATE})
    return LEDGER


def ledger_folder(here, path, env):
    """Raises Usage where the folder `here` is a ledger's records folder or one under it: it is
    part of the ledger as a file under it is, so its PATH names the ledger's file (n19). Decided
    by file identity, never by the path's text: a spelling in another letter case on a
    case-insensitive volume is that folder."""
    top = discover.top_of(here, env)
    if not top or not os.path.isfile(os.path.join(top, table.LEDGER)):
        return
    folder = check.identity(os.path.join(top, table.LEDGER_FOLDER))
    stop = check.identity(top)
    if not folder or not stop:
        return
    at = os.path.realpath(here)
    while True:
        seen = check.identity(at)
        if seen == folder:
            raise Usage("usage.review_ledger_part", {"path": path,
                                                      "ledger": os.path.join(top, table.LEDGER)})
        up = os.path.dirname(at)
        if seen == stop or up == at:
            return
        at = up


def targets(paths, env, left=None):
    """[(top, rel, kind)] the PATHs name, each once; raises Usage. Each PATH is taken by its real
    path, so a file's repo is the one its real path is in, and `rel` is from that repo's top. A
    repo's format-2 ledger file is one of its files; a ledger of another format is left out and
    named in `left`, a list, as {repo, file, format} (c4 R1)."""
    found = []
    for path in paths or ["."]:
        here = os.path.realpath(path)
        if os.path.isfile(here):
            top = discover.top_of(os.path.dirname(here), env)
            if not top:
                raise Usage("usage.review_path", {"path": path})
            rel = discover.rel_of(here, top)
            if rel is None:
                raise Usage("usage.review_path", {"path": "%s (its real path %s)" % (path, here)})
            kind = discover.kind_of(rel, store=discover.holds_store(top))
            if kind == "ledger":
                kind = ledger_target(top, rel, path)
            elif kind == SPEC and rel == table.SPEC_FILE:
                pass
            elif kind not in KINDS:
                raise Usage("usage.review_kind", {"path": path, "kind": kind or "none"})
            items = [(top, rel, kind)]
        else:
            ledger_folder(here, path, env)
            try:
                tops = discover.repos_of([here], env)
            except discover.Refused:
                raise Usage("usage.review_path", {"path": path})
            items = []
            for top in tops:
                for f in discover.Repo(top, env).files:
                    if f.records:
                        continue
                    if f.kind in KINDS:
                        items.append((top, f.rel, f.kind))
                    elif f.rel == table.LEDGER:
                        fmt = ledger_format(top)
                        if fmt == "2":
                            items.append((top, f.rel, LEDGER))
                        elif left is not None:
                            gone = {"repo": top, "file": f.rel, "format": fmt}
                            if gone not in left:
                                left.append(gone)
        found += [i for i in items if i not in found]
    if len(found) > MOST:
        raise Usage("usage.review_many", {"count": len(found), "most": MOST})
    return found


def subfolder(top):
    """The name of `top`'s subfolder in the output folder: its folder's name and the first 6 hex
    of the sha256 of its real path, so no repo's name can meet another's (B2 of review 2)."""
    real = os.path.realpath(top)
    return "%s-%s" % (os.path.basename(real), hashlib.sha256(real.encode("utf-8")).hexdigest()[:6])


def subfolders(tops):
    """{top: its subfolder's name in the output folder}."""
    return {top: subfolder(top) for top in tops}


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def holder(path, folders):
    """The first of `folders` that is `path` or holds it, by its real path; None where none."""
    real = os.path.realpath(path)
    seen = check.identity(real)
    for f in folders:
        if f and seen and check.identity(f) == seen:
            return f
    return check.inside(real, folders)


def out_dir(out, env, tops, records=()):
    """The output folder (R6): `out`, else the state home's reviews folder; raises Usage where it
    is a repo's top under review, inside one, or inside one's records folder (`records`, a list
    of (top, records folder))."""
    if out is None:
        state = env.get("XDG_STATE_HOME") or ""
        if not os.path.isabs(state):
            home = env.get("HOME") or ""
            if not os.path.isabs(home):
                raise Usage("usage.review_out_none", {})
            state = os.path.join(home, ".local", "state")
        out = os.path.join(state, "agentik", "consult", "reviews", stamp())
    out = os.path.abspath(out)
    if os.path.exists(out) and not os.path.isdir(out):
        raise Usage("usage.review_out_file", {"path": out})
    refuse_inside(out, tops, records)
    return out


def refuse_inside(path, tops, records=()):
    """Raises Usage where `path`, by its real path, is a repo's top under review, inside one, or
    inside one's records folder (`records`, a list of (top, records folder))."""
    held = holder(path, tops)
    if held:
        raise Usage("usage.review_out", {"path": path, "repo": held})
    for top, folder in records:
        if holder(path, [folder]):
            raise Usage("usage.review_out", {"path": path, "repo": "%s (its records folder %s)"
                                             % (top, folder)})


def stale_copies(folder):
    """The `.ledger-*` folders an older run left in the output folder, named and never removed:
    a ledger's temp copy lived there before n20."""
    try:
        found = os.listdir(folder)
    except OSError:
        return []
    return sorted(os.path.join(folder, n) for n in found
                  if n.startswith(".ledger-") and os.path.isdir(os.path.join(folder, n)))


def refuse_outputs(folder, files, names, tops, records=()):
    """B1 of review 2: each file's own output folder, checked before any run, so an --out that
    holds a top or a records folder at a repo's subfolder is refused too."""
    for top, rel, _ in files:
        refuse_inside(os.path.dirname(os.path.join(folder, names[top], rel)), tops, records)


# --- one file's run ----------------------------------------------------------------------------

def cell(value):
    if value is None:
        return ""
    text = value if isinstance(value, str) else json.dumps(value)
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")


def measure(data, rewrite):
    before = len(data)
    after = len(rewrite.encode("utf-8")) if rewrite is not None else None
    return {"bytes_before": before, "tokens_before": gaps.tokens(before),
            "bytes_after": after, "tokens_after": gaps.tokens(after) if after is not None else None}


def ledger_line(repo, path, proposed, env, tops):
    """The ledger tool's own `render --lint --draft` line for a proposed CLAUDE.md (R6), or None
    where the repo has no ledger."""
    led = table.ledger_of(repo)
    if not led:
        return None
    tool = table.LEDGER_TOOL
    exe = shutil.which(tool, path=env.get("PATH"))
    if not exe:
        return "not measured: %s is not on PATH" % tool
    exe = os.path.abspath(exe)
    held = check.inside(exe, [repo.top, repo.records] + list(tops))
    if held:
        return "not measured: the %s found on PATH is inside the repo under review %s" % (tool, held)
    argv = [exe, "render", "--lint", "--ledger", led.path, "--draft", proposed, "--into", path]
    try:
        code, out, err = check.bounded(argv, repo.top, check.child_env(env), MEASURE_WALL)
    except check.Timeout:
        return "not measured: no answer inside its wall of %d s" % MEASURE_WALL
    except OSError as exc:
        return "not measured: could not start: %s" % (exc.strerror or exc)
    every = [" ".join(ln.split()) for ln in table.lines(out) + table.lines(err)]
    said = [ln for ln in every if "loads" in ln]
    if said and code == 0:
        return "; ".join(said)
    return "exit %d: %s" % (code, "; ".join(ln for ln in every if ln) or "no line")


def write_bytes(path, data):
    """Publish one complete private file beside its final name."""
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fh = tempfile.NamedTemporaryFile(dir=folder, prefix=".review-", delete=False)
    try:
        with fh:
            fh.write(data)
        os.replace(fh.name, path)
    except BaseException:
        try:
            os.unlink(fh.name)
        except FileNotFoundError:
            pass
        raise


def write_text(path, text):
    write_bytes(path, text.encode("utf-8"))


def review_page(shown, kind, rubric_path, findings, measures, ledger, proposed):
    def size(b, t):
        return "%s B (~%s tokens)" % (gaps.figure(b), gaps.figure(t))
    lines = ["# Review of %s" % shown, "", "| item | value |", "|---|---|",
             "| file | %s |" % cell(shown), "| kind | %s |" % kind,
             "| rubric | %s |" % os.path.basename(rubric_path),
             "| before | %s |" % size(measures["bytes_before"], measures["tokens_before"])]
    if proposed:
        lines += ["| proposed | %s |" % size(measures["bytes_after"], measures["tokens_after"]),
                  "| rewrite | %s |" % cell(proposed)]
    else:
        lines.append("| proposed | no rewrite: nothing changes |")
    if ledger:
        lines.append("| ledger tool | %s |" % cell(ledger))
    lines.append("")
    if findings:
        lines += ["| lines | first words | name | test | detail | action |",
                  "|---|---|---|---|---|---|"]
        lines += ["| %s |" % " | ".join(cell(f[k]) for k in FIELDS) for f in findings]
    else:
        lines.append("No finding.")
    return "\n".join(lines) + "\n"


def file_row(top, rel, kind, status, detail, remedy=None, **more):
    r = {"name": "review %s" % rel, "status": status, "detail": detail, "remedy": remedy,
         "repo": top, "kind": kind, "file": rel, "findings": None, "output": None,
         "proposed": None, "measures": None}
    r.update(more)
    return r


def ask(top, rel, kind, prompt_of, base, ctx):
    """(a row, None) where the harness gave no reply to read, else (None, its stdout): the
    harness, by its absolute path outside every repo under review, runs `prompt_of()`'s prompt
    in a new folder under the output folder, through check's bounded runner (R4)."""
    exe = ctx["harness"]
    if not exe:
        return file_row(top, rel, kind, "unknown", "%s not on PATH, so %s was not reviewed"
                        % (HARNESS, rel), remedy=HARNESS_REMEDY), None
    held = check.inside(exe, ctx["tops"])
    if held:
        return file_row(top, rel, kind, "unknown", "the %s found on PATH, %s, is inside the repo "
                        "under review %s, so it is not run" % (HARNESS, exe, held),
                        remedy="put an installed %s ahead of the repo's folder on PATH" % HARNESS), None
    prompt = prompt_of()
    env = check.child_env(ctx["env"])
    size = len(prompt.encode("utf-8", "surrogateescape"))
    room = word_room(harness_argv(exe, os.path.join(ctx["out"], ".harness-xxxxxxxx"), ""), env)
    if size > room:
        return file_row(top, rel, kind, "unknown", "the prompt is %s B, over the %s B one command "
                        "word can hold here, and %s exec takes its prompt only as a command word, "
                        "not on stdin or from a file, so it was not started"
                        % (gaps.figure(size), gaps.figure(room), HARNESS)), None
    # under the output folder, which out_dir proves outside every repo, never the process's TMPDIR
    cwd = tempfile.mkdtemp(prefix=".harness-", dir=ctx["out"])
    try:
        argv = harness_argv(exe, cwd, prompt)
        try:
            code, out, err = run_harness(argv, cwd, env, ctx["wall"], REPLY_BYTES + 1)
        except check.Timeout:
            return file_row(top, rel, kind, "unknown", "%s gave no reply inside its wall of %d s"
                            % (HARNESS, ctx["wall"])), None
        except OSError as exc:
            return file_row(top, rel, kind, "unknown", "%s could not start: %s"
                            % (HARNESS, exc.strerror or exc)), None
    finally:
        shutil.rmtree(cwd, ignore_errors=True)
    raw = base + ".reply.txt"
    whole = out.encode("utf-8")
    if code == 0 and len(whole) > REPLY_BYTES:
        write_bytes(raw, whole[:REPLY_BYTES])
        return file_row(top, rel, kind, "unknown", "%s's reply is over 1 MiB, so it was not read; "
                        "its first 1 MiB is kept in %s" % (HARNESS, raw), output=raw), None
    if code != 0:
        said = next(iter(table.lines(err) + table.lines(out)), "")
        write_text(raw, out + err)
        return file_row(top, rel, kind, "unknown", "%s exited %d%s; its output is kept in %s"
                        % (HARNESS, code, ": " + said if said else "", raw), output=raw), None
    return None, out


def review_file(top, rel, kind, rows, ctx):
    """The row of one file's run; writes its output files under ctx's folder."""
    path = os.path.join(top, rel)
    rubric_path, rubric_text = rubric(kind)
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        return file_row(top, rel, kind, "unknown", "%s cannot be read: %s"
                        % (rel, exc.strerror or exc))
    base = os.path.join(ctx["out"], ctx["names"][top], rel)
    failed, out = ask(top, rel, kind, lambda: build_prompt(
        rubric_text, rel, kind, rows, data.decode("utf-8", errors="replace")), base, ctx)
    if failed:
        return failed
    raw = base + ".reply.txt"
    try:
        findings, rewrite = parse_reply(reply_text(out), set(names(rubric_text)))
    except Unread as exc:
        write_text(raw, out)
        return file_row(top, rel, kind, "unknown", "%s; the raw reply is kept in %s" % (exc, raw),
                        output=raw)
    measures = measure(data, rewrite)
    proposed = ledger = None
    if rewrite is not None:
        proposed = base + ".proposed"
        write_text(proposed, rewrite)
        if kind == "claude-md":
            ledger = ledger_line(ctx["repo"](top), path, proposed, ctx["env"], ctx["tops"])
    measures["ledger"] = ledger
    page = base + ".review.md"
    write_text(page, review_page(rel, kind, rubric_path, findings, measures, ledger, proposed))
    return file_row(top, rel, kind, "ok", "%d finding%s; %s" % (
        len(findings), "" if len(findings) == 1 else "s", page), findings=len(findings),
        output=page, proposed=proposed, measures=measures)


# --- the verb ----------------------------------------------------------------------------------

def shown_command(exe):
    return " ".join(shlex.quote(w) for w in harness_argv(exe or HARNESS, "<new temp folder>",
                                                         "<prompt>"))


def dry_run(t, files, as_json, out, exe, env, tops, left=(), stale=()):
    """R4's dry run: per file the kind, the rubric, the prompt's size and the command, and for a
    ledger the audit's command and whether its audit answers for the ledger's format (c4 R8,
    n21); it starts no checker and no harness, and of the tools only the ledger tool's audit,
    which writes nothing, so the prompt is measured without check's rows."""
    from . import ledger
    plan = []
    exe = os.path.abspath(exe) if exe else None
    for top, rel, kind in files:
        rubric_path, rubric_text = rubric(kind)
        if kind == LEDGER:
            size, command, state, answers = ledger.dry_facts(top, rel, env, tops)
            plan.append({"repo": top, "file": rel, "kind": kind,
                         "rubric": os.path.basename(rubric_path), "bytes": size,
                         "tokens": gaps.tokens(size), "command": shown_command(exe),
                         "audit": {"command": command, "state": state, "answers": answers}})
            continue
        try:
            with open(os.path.join(top, rel), "rb") as fh:
                text = fh.read().decode("utf-8", errors="replace")
        except OSError:
            text = ""
        size = len(build_prompt(rubric_text, rel, kind, None, text).encode("utf-8"))
        plan.append({"repo": top, "file": rel, "kind": kind,
                     "rubric": os.path.basename(rubric_path), "bytes": size,
                     "tokens": gaps.tokens(size), "command": shown_command(exe)})
    if as_json:
        payload = {"schema": "agentik.consult.review-plan/1", "ok": True, "dry_run": True,
                   "files": plan, "out": out}
        if left:
            payload["left_out"] = list(left)
        if stale:
            payload["stale"] = list(stale)
        t.json(payload)
        return 0
    for p in plan:
        shown = os.path.join(subfolder(p["repo"]), p["file"])
        t.line("review.dry", file=shown, kind=p["kind"], rubric=p["rubric"],
               bytes=gaps.figure(p["bytes"]), tokens=gaps.figure(p["tokens"]),
               command=p["command"])
        if p.get("audit"):
            t.line("review.dry_audit", file=shown, command=p["audit"]["command"],
                   state=p["audit"]["state"])
    t.line("review.out_dry", path=out)
    return 0


def run_review(t, paths, as_json=False, out=None, dry=False, yes=False, env=None, tty=False,
               wall=WALL, walls=None):
    env = os.environ if env is None else env
    repos, rows_of, left = {}, {}, []

    def repo(top):
        if top not in repos:
            repos[top] = discover.Repo(top, env)
        return repos[top]

    try:
        if not (dry or yes or tty):
            raise Usage("usage.review_person", {})
        files = targets(paths, env, left)
        tops = []
        for top, _, _ in files:
            if top not in tops:
                tops.append(top)
        records = [(top, repo(top).records) for top in tops if repo(top).records]
        folder = out_dir(out, env, tops, records)
        names = subfolders(tops)
        refuse_outputs(folder, files, names, tops, records)
    except Usage as exc:
        mid, values = exc.args
        t.error(mid, **values)
        return 2
    for gone in left:
        if gone["format"] == NO_FOLDER:
            t.line("review.ledger_left_no_folder", err=True,
                   path=os.path.join(gone["repo"], gone["file"]), folder=table.LEDGER_FOLDER)
            continue
        t.line("review.ledger_left", err=True, path=os.path.join(gone["repo"], gone["file"]),
               format=gone["format"], migrate=MIGRATE)
    stale = stale_copies(folder)
    for path in stale:
        t.line("review.stale_copy", err=True, path=path)
    if not files:
        t.line("review.none")
        return 0
    # Only Git roots get snapshots. Tool lookup also excludes their records folders.
    under = tops + [path for _, path in records]
    if dry:
        return dry_run(t, files, as_json, folder, shutil.which(HARNESS, path=env.get("PATH")),
                       env, under, left, stale)
    os.makedirs(folder, exist_ok=True)
    found = shutil.which(HARNESS, path=env.get("PATH"))
    ctx = {"out": folder, "env": env, "tops": under, "wall": wall, "repo": repo,
           "names": names,
           "harness": os.path.abspath(found) if found else None}
    with activity(t, "live.review", "live.prepare", as_json) as phase:
        checked = check.context(env, under)
        every = []
        for index, (top, rel, kind) in enumerate(files, 1):
            phase("live.file", index=index, total=len(files))
            before = snapshots(tops, env)
            if top not in rows_of:
                rows_of[top] = check.check_repo(top, env, walls or {}, under, checked,
                                                leave=NOT_RUN)[0]
            if kind == LEDGER:
                from . import ledger
                mine = [r for r in rows_of[top] if discover.kind_of(r.get("file") or "") == "ledger"]
                got = ledger.review_ledger(top, rel, mine, ctx)
            else:
                mine = [r for r in rows_of[top] if r.get("file") == rel]
                got = review_file(top, rel, kind, mine, ctx)
            phase("live.verify", index=index, total=len(files))
            moved = moves(top, before, snapshots(tops, env))
            if moved:
                got = file_row(top, rel, kind, "fail", "the repo's files changed during this file's "
                               "run, so the run stopped: %s" % ", ".join(moved), changed=moved)
                every.append(got)
                break
            every.append(got)
    return report(t, every, as_json, folder, left, stale)


def report(t, every, as_json, folder, left=(), stale=()):
    statuses = [r["status"] for r in every]
    code = term.grade_exit(statuses)
    if as_json:
        payload = {"schema": "agentik.doctor/1", "ok": True, "tool": "consult",
                   "failed": statuses.count("fail"), "warned": statuses.count("warn"),
                   "checks": every, "out": folder}
        if "unknown" in statuses:
            payload["unknown"] = statuses.count("unknown")
        if left:
            payload["left_out"] = list(left)
        if stale:
            payload["stale"] = list(stale)
        t.json(payload)
        return code
    t.table([(r["status"], [r["name"], check.cut(r["detail"])],
              ("fix: %s" % r["remedy"]) if r["remedy"] else None) for r in every])
    t.line("review.out", path=folder)
    return code
