"""`ask`: the open questions as AskUserQuestion calls (design d18 sections 1.1, 3).

    ask [N...] [--again]

Skips, with one warning each, a block whose **Your answer:** line is filled in
(`agentik decisions answer N` enters it first), a block the lint refuses, a block
with no base line or with more than one, whose lines cannot be told from the
owner's (d42), and a block that holds a line typed since `new` or `ask` wrote it
(d41: a line whose digest its base line lacks), so the owner's words are never
rendered over; it runs no git. Renders
the asked blocks once through respeak, outside the lock, each but a block whose
render was kept and whose text is unchanged since, byte for byte, under the same
contract, repo respeak config and renderer (its base line ends in its mark, ux16 R2,
s4e R1; `--again` renders each asked block, marked or not), with one stderr line before
the renderer starts
saying how many and its wall (ux16 R1); then it takes
`.new.lock`, reads both files again, and writes back each block whose text is
unchanged since the render and whose rendering kept its headings, numbers,
bold labels, option labels, the choice's `?`, a text in each prose part, and
no line outside a part; that block's Proposed line takes the new first
sentence of the recommendation. Under the same lock every asked block whose text
is unchanged since it was read leaves with its base line, computed from its text
as `ask` leaves it, with a render or without. Both files are written or neither. Then it
prints a JSON list of calls, at most four questions a call, built from the file
as it stands. With no respeak, a failed render, or a directory it cannot
write, the text stays, one warning goes to stderr and the exit is 0; so does a
base line that cannot be written when nothing was rendered. With no
N, every open question is asked.
"""

import hashlib
import json
import os
import re

from . import answer, ask, questions, speak
from .common import Refusal, commit_texts, held, read_text, records_of
from .ledger import PROPOSED, TITLED, display, final_parenthetical, parse, refuse_format

__all__ = ["cmd_ask", "payload", "question_of", "question_of_agy", "kept", "PER_CALL"]

PER_CALL = 4
MANIFEST = os.path.join(".claude-plugin", "plugin.json")  # the renderer's plugin manifest
BOLD = re.compile(r"^\*\*[^*]+\*\*")
NUMBER = re.compile(r"\d+")
WORD = re.compile(r"[a-z0-9]+(?:['.][a-z0-9]+)*")
# The parts a render may reword but never empty (d-n2 item 1).
PROSE = (questions.LABELS[0], questions.LABELS[1], questions.LABELS[3])


def first_sentence(text):
    found = ask.SENTENCE.match(text or "")
    return found.group(1) if found else (text or "")


def words(text):
    return " %s " % " ".join(WORD.findall(text.lower()))


def describe(effect, sentence):
    """An option's description: its effect, closed as a sentence, then the
    recommendation's first sentence when there is one; that sentence alone when
    it restates the effect, whole words compared (d-n2 item 10)."""
    effect = (effect or "").strip()
    sentence = (sentence or "").strip()
    if effect and sentence and words(effect).strip() and words(effect) in words(sentence):
        return sentence
    if effect and sentence and effect[-1] not in ".!?":
        effect += "."
    return " ".join(filter(None, [effect, sentence]))


def question_of(block):
    """One AskUserQuestion question from a block (design d18 section 1.1)."""
    parts = block.parts
    sentence = first_sentence(parts.get(questions.LABELS[3], ""))
    options = []
    for i, (label, _marked, effect) in enumerate(block.options):
        description = describe(effect, sentence if i == 0 else "")
        options.append({"label": label + (questions.RECOMMENDED if i == 0 else ""),
                        "description": description})
    return {"header": "Decision %d" % block.number,
            "question": " ".join(filter(None, [parts.get(questions.LABELS[0], ""),
                                               parts.get(questions.LABELS[1], "")])),
            "options": options, "multiSelect": False}


def question_of_agy(block):
    """One Antigravity ask_question item from a block (prefix Recommended, no em-dash)."""
    parts = block.parts
    sentence = first_sentence(parts.get(questions.LABELS[3], ""))
    options = []
    for i, (label, _marked, effect) in enumerate(block.options):
        description = describe(effect, sentence if i == 0 else "")
        prefix = "(Recommended) " if i == 0 else ""
        item = ("%s%s: %s" % (prefix, label, description) if description
                else "%s%s" % (prefix, label))
        options.append(item)
    body = " ".join(filter(None, [parts.get(questions.LABELS[0], ""),
                                  parts.get(questions.LABELS[1], "")]))
    return {"question": "[Decision %d: %s] %s" % (block.number, block.title, body),
            "options": options, "is_multi_select": False}


def payload(blocks, fmt="claude"):
    """The calls: each holds at most PER_CALL questions."""
    fn = question_of_agy if fmt == "agy" else question_of
    asked = [fn(b) for b in blocks]
    return [{"questions": asked[i:i + PER_CALL]} for i in range(0, len(asked), PER_CALL)]


def loose(block):
    """The count of lines in `block` that no part takes: a line after a blank that
    opens no bold paragraph, option or answer line, and any line after the answer
    line (d-n2 item 1)."""
    count, current, third, answered = 0, False, False, False
    for line in block.text.splitlines()[1:]:
        if not line.strip():
            current = False
        elif answered:
            count += 1
        elif line.startswith(questions.ANSWER):
            answered = True
        elif BOLD.match(line):
            current, third = True, line.startswith("**%s**" % questions.LABELS[2])
        elif third and questions.OPTION.match(line):
            current = False
        elif not current:
            count += 1
    return count


def shape(block):
    """What a render must keep: the heading, the bold labels, the options and whether each
    has an effect, the answer line, the numbers, the choice's closing `?`, a text in each
    prose part, and the lines no part takes."""
    lines = block.text.splitlines()
    return (block.number, block.title, [BOLD.match(l).group(0) for l in lines if BOLD.match(l)],
            [(label, marked, bool(effect)) for label, marked, effect in block.options],
            block.answer,
            sorted(NUMBER.findall(block.text)),
            block.parts.get(questions.LABELS[1], "").endswith("?"),
            [bool(block.parts.get(label)) for label in PROSE], loose(block))


def kept(old, new):
    return new is not None and shape(old) == shape(new)


def refresh_proposed(ledger_text, block):
    """`ledger_text` with block N's Proposed line taking its recommendation's first sentence."""
    entry = next((e for e in parse(ledger_text).entries
                  if e.section == PROPOSED and e.number == block.number), None)
    titled = TITLED.match(entry.body) if entry else None
    if not titled:
        return ledger_text
    sentence = first_sentence(block.parts.get(questions.LABELS[3], ""))
    lines = ledger_text.splitlines(keepends=True)
    lines[entry.line - 1] = "%d. **%s** %s (%s)\n" % (
        block.number, titled.group(1), sentence, final_parenthetical(entry.body))
    return "".join(lines)


def write_back(path, path_q, asked, rendered, err, ledger=True, tag=None):
    """The questions text after the write-back of every block the render kept, its base line
    marked under `tag` (ux16 R2, s4e R1), `rendered` None when nothing was rendered, and of the base line of each asked block whose text
    is unchanged since it was read (d41 ruling 6; d42 ruling 5: each asked block has
    one). With `ledger` False (d54 R1, a format-2 ledger) the question file is written
    alone and no Proposed line is looked for."""
    fresh = {b.number: b for b in questions.parse(rendered).blocks} if rendered else {}
    with held(os.path.join(os.path.dirname(path_q), ask.LOCK), ask.NEW_WAIT, err):
        q_text = read_text(path_q)
        l_read = l_text = read_text(path) if ledger else None
        changed = rewrote = False
        for old in asked:
            new = fresh.get(old.number)
            done = rendered is not None and kept(old, new)     # ux16 R2: marked
            if rendered is not None and not done:
                err.write("ask: the render lost part of question %d; its text stays\n"
                          % old.number)
                new = None
            now = next((b for b in questions.parse(q_text).blocks if b.number == old.number),
                       None)
            if now is None or now.text != old.text:
                continue
            new = new if new is not None and new.text != old.text else None
            written = now.text if new is None else new.text
            if new is None and now.base == questions.digests(now.text) + (
                    (questions.mark_of(now.raw, tag),) if done else ()):
                continue
            written = questions.stamped(written, tag if done else None)
            if new is not None:
                rewrote = True       # d54 F2: a rendered block's failed write exits 2
                if ledger:
                    l_text = refresh_proposed(l_text, new)
            q_text = questions.replace_block(q_text, now, written)
            changed = True
        if changed:
            if ledger and l_text != l_read:
                # e2 r1 B2: a write-back that changes the format-1 ledger's bytes refuses a
                # front matter a YAML reader reads as format 2, and writes neither file
                refuse_format(path, l_read, os.getcwd(), write=True)
            try:
                commit_texts([(path_q, q_text)] + ([(path, l_text)] if ledger else []))
            except Refusal as exc:
                if rewrote:
                    raise
                err.write("ask: %s; the questions stay as written\n" % exc)
                return read_text(path_q)
    return q_text


def skipped(block, problems):
    """Why `block` is not asked, or None: its answer line is filled in, the lint
    refuses it (d-n2 items 3 and 4), it has no base line or more than one (d42 ruling
    5), or it holds lines typed since it was written (d41 ruling 5)."""
    if block.answer:
        return ("is answered on its %s line; run `agentik decisions answer %d` for it first"
                % (questions.ANSWER, block.number))
    head = "question %d: " % block.number
    refused = [m[len(head):] for n, m in problems if n == block.start + 1 and m.startswith(head)]
    if refused:
        return "fails the lint: %s" % "; ".join(refused)
    if block.base is None:
        return ("has no base line, or more than one, so its lines cannot be told from typed "
                "ones; run agentik decisions answer %d --other for it first" % block.number)
    if answer.since(block):
        return ("holds lines typed since it was written; run agentik decisions answer %d "
                "--other for it first" % block.number)
    return None


def askable(parsed, wanted, err, warned):
    """The blocks of `parsed` numbered in `wanted` that can be asked, each with its one
    base line; each other one is warned of once, its number kept in `warned`."""
    asked = []
    for block in parsed.blocks:
        if block.number not in wanted:
            continue
        why = skipped(block, parsed.problems)
        if why is None:
            asked.append(block)
        elif block.number not in warned:
            warned.add(block.number)
            err.write("ask: question %d %s; not asked\n" % (block.number, why))
    return asked


def renderer():
    """The respeak `ask` renders through, as `speak.respeak_source` finds it."""
    cache = os.path.join(os.path.expanduser("~"), ".claude", "plugins", "cache")
    return speak.respeak_source(os.environ, cache)


def renderer_version(source):
    """The version of the renderer `source` names (s4e r1 B1): the one `describe sources`
    or `installed_plugins.json` gives, else the `version` of its plugin manifest, else ""
    when it has none; None when no renderer stands."""
    root = source.get("root")
    if not root:
        return None
    given = source.get("version")
    if isinstance(given, str) and given.strip():
        return given.strip()
    try:
        with open(os.path.join(root, MANIFEST), encoding="utf-8") as handle:
            found = json.load(handle).get("version")
    except (OSError, ValueError, AttributeError, RecursionError):
        return ""
    return found.strip() if isinstance(found, str) else ""


def respeak_config(where):
    """The `.claude/respeak/` the render copies, as `speak.repo_config` finds it, found with
    no git run: the nearest from `where` up to the folder that holds `.git`, `where`
    alone when none does; or None."""
    here = os.path.realpath(where)
    probe = here
    while not os.path.exists(os.path.join(probe, ".git")):
        if os.path.dirname(probe) == probe:
            probe = here
            break
        probe = os.path.dirname(probe)
    top = probe
    while True:
        found = os.path.join(here, speak.CONFIG)
        if os.path.isdir(found):
            return found
        if here == top or os.path.dirname(here) == here:
            return None
        here = os.path.dirname(here)


def render_tag(where, version):
    """What decides a render besides the block's text (s4e R1), as hex: the contract, the
    renderer's version (r1 B1), which picks the model unless the repo config names one,
    and each file of the repo's respeak config by its path within it and its bytes; no
    path of the renderer. With no renderer (`version` None) the tag is one no render
    makes, so no mark matches it."""
    sha = hashlib.sha256()
    for part in (speak.CONTRACT, "none" if version is None else "respeak %s" % version):
        sha.update(part.encode("utf-8") + b"\0")
    config = respeak_config(where)
    for folder, dirs, files in os.walk(config) if config else ():
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(folder, name)
            try:
                with open(path, "rb") as handle:
                    data = handle.read()
            except OSError as exc:
                data = ("unreadable: %s" % exc.__class__.__name__).encode("utf-8")
            sha.update(os.path.relpath(path, config).encode("utf-8") + b"\0" + data + b"\0")
    return sha.hexdigest()[:16]


def render(asked, path_q, err, root):
    """(the rendered text, None), or (None, why it was not rendered), through the respeak
    at `root`. Just before the renderer starts, one line on `err` says how many blocks it
    renders and its wall in minutes (ux16 R1)."""
    where = os.path.dirname(path_q)
    if root is None:
        return None, "no respeak (RESPEAK_ROOT or an installed plugin)"
    if not os.access(where or os.curdir, os.W_OK):
        return None, "%s is not writable" % display(where or os.curdir)
    line = "rendering %d question%s, up to %d min\n" % (
        len(asked), "" if len(asked) == 1 else "s", -(-speak.RENDER_WALL // 60))

    def starting():
        err.write(line)
        err.flush()
    return speak.render_text("\n\n".join(b.text for b in asked) + "\n", where, root,
                             os.environ, starting)


def asked_blocks(path, path_q, text, wanted, err, ledger=True, again=False):
    """The blocks of question file `text` numbered in `wanted` that are asked, after the
    render and the write-back as `ask` runs them; `ledger` as `write_back` takes it; with
    `again`, each asked block renders, marked or not (s4e R1)."""
    warned = set()
    asked = askable(questions.parse(text), wanted, err, warned)
    source = renderer() if asked else {"root": None}
    root = source["root"]
    tag = render_tag(os.path.dirname(path_q) or os.curdir, renderer_version(source))
    # ux16 R2: a block rendered and unchanged since goes to no render and no write-back
    stale = list(asked) if again else [b for b in asked if not questions.is_rendered(b, tag)]
    if stale:
        rendered, why = render(stale, path_q, err, root)
        if rendered is None:
            err.write("ask: %s; the questions stay as written\n" % why)
            # r1 N2: with no render, a block marked under any tag keeps its base line
            stale = [b for b in stale if not questions.is_rendered(b)]
        # d41 ruling 6: the base lines are written with a render or without, unless the
        # directory refused the render already; d42: only an asked block's, each based
        if stale and (rendered is not None or
                      os.access(os.path.dirname(path_q) or os.curdir, os.W_OK)):
            text = write_back(path, path_q, stale, rendered, err, ledger=ledger, tag=tag)
    return askable(questions.parse(text), {b.number for b in asked}, err, warned)


def cmd_ask(args, path, out, err):
    path_q = os.path.join(records_of(os.path.dirname(path), "ask", write=True),  # rr4 D3
                          ask.QUESTIONS)
    text = read_text(path_q) if os.path.exists(path_q) else ""
    parsed = questions.parse(text)
    unknown = sorted(set(args.numbers) - {b.number for b in parsed.blocks})
    if unknown:
        raise Refusal("ask: no open question %s in %s" % (
            ", ".join(map(str, unknown)), display(path_q)))
    asked = asked_blocks(path, path_q, text,
                         set(args.numbers) or {b.number for b in parsed.blocks}, err,
                         again=getattr(args, "again", False))
    fmt = getattr(args, "format", "claude") or "claude"
    out.write(json.dumps(payload(asked, fmt=fmt), indent=2, ensure_ascii=False) + "\n")
    return 0
