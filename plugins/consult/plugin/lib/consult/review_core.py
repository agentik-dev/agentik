"""Rubrics, reply parsing, harness execution and file output shared by both review kinds."""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass
from typing import Callable, Mapping

from . import check, discover, gaps, proc, table, tools


@dataclass(frozen=True)
class ReviewContext:
    out: str
    env: Mapping[str, str]
    under: tuple[str, ...]
    wall: float
    repos: Mapping[str, discover.Repo]
    names: Mapping[str, str]

    def base(self, top: str, rel: str) -> str:
        return os.path.join(self.out, self.names[top], rel)


HERE = os.path.dirname(os.path.abspath(__file__))
RUBRICS = os.path.join(HERE, "rubrics")
# the kinds review reads, each with its rubric's file (R1, R3), none under a structural file's name
RUBRIC_OF = {"claude-md": "claude-md.md", "agents-md": "claude-md.md", "skill": "skill.md",
             "agent": "agent.md", "ledger": "ledger.md", "spec": "spec-md.md"}
LEDGER = "ledger"
HARNESS = "agentik-harness"
HARNESS_REMEDY = "claude plugin install harness@agentik, then /harness:install-cli"
LABEL = "consult-review"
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


def cell(value):
    if value is None:
        return ""
    text = value if isinstance(value, str) else json.dumps(value)
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")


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


def file_row(top, rel, kind, status, detail, remedy=None, **more):
    r = {"name": "review %s" % rel, "status": status, "detail": detail, "remedy": remedy,
         "repo": top, "kind": kind, "file": rel, "findings": None, "output": None,
         "proposed": None, "measures": None}
    r.update(more)
    return r


def ask(top: str, rel: str, kind: str, prompt_of: Callable[[], str],
        base: str, ctx: ReviewContext) -> tuple[dict | None, str | None]:
    """(a row, None) where the harness gave no reply to read, else (None, its stdout): the
    harness, by its absolute path outside every repo under review, runs `prompt_of()`'s prompt
    in a new folder under the output folder, through check's bounded runner (R4)."""
    exe, why, held = tools.resolve(HARNESS, ctx.env, ctx.under)
    if not exe:
        if held:
            remedy = "put an installed %s ahead of the repo's folder on PATH" % HARNESS
            return file_row(top, rel, kind, "unknown", why, remedy=remedy), None
        return file_row(top, rel, kind, "unknown", "%s not on PATH, so %s was not reviewed"
                        % (HARNESS, rel), remedy=HARNESS_REMEDY), None
    prompt = prompt_of()
    env = check.child_env(ctx.env)
    size = len(prompt.encode("utf-8", "surrogateescape"))
    room = word_room(harness_argv(exe, os.path.join(ctx.out, ".harness-xxxxxxxx"), ""), env)
    if size > room:
        return file_row(top, rel, kind, "unknown", "the prompt is %s B, over the %s B one command "
                        "word can hold here, and %s exec takes its prompt only as a command word, "
                        "not on stdin or from a file, so it was not started"
                        % (gaps.figure(size), gaps.figure(room), HARNESS)), None
    # under the output folder, which out_dir proves outside every repo, never the process's TMPDIR
    cwd = tempfile.mkdtemp(prefix=".harness-", dir=ctx.out)
    try:
        argv = harness_argv(exe, cwd, prompt)
        try:
            result = proc.run(argv, env, ctx.wall, REPLY_BYTES, cwd=cwd, end_group=True)
        except check.Timeout:
            return file_row(top, rel, kind, "unknown", "%s gave no reply inside its wall of %d s"
                            % (HARNESS, ctx.wall)), None
        except OSError as exc:
            return file_row(top, rel, kind, "unknown", "%s could not start: %s"
                            % (HARNESS, exc.strerror or exc)), None
    finally:
        shutil.rmtree(cwd, ignore_errors=True)
    raw = base + ".reply.txt"
    if result.code == 0 and result.out_cut:
        write_bytes(raw, result.stdout)
        return file_row(top, rel, kind, "unknown", "%s's reply is over 1 MiB, so it was not read; "
                        "its first 1 MiB is kept in %s" % (HARNESS, raw), output=raw), None
    if result.code != 0:
        code, out, err = result.text()
        said = next(iter(table.lines(err) + table.lines(out)), "")
        write_bytes(raw, result.stdout + result.stderr)
        return file_row(top, rel, kind, "unknown", "%s exited %d%s; its output is kept in %s"
                        % (HARNESS, code, ": " + said if said else "", raw), output=raw), None
    try:
        return None, result.stdout.decode("utf-8")
    except UnicodeDecodeError:
        write_bytes(raw, result.stdout)
        return file_row(top, rel, kind, "unknown", "%s gave invalid UTF-8; its raw reply is "
                        "kept in %s" % (HARNESS, raw), output=raw), None
