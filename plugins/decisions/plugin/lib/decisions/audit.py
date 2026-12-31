"""`audit`: the ledger's retire and rewrite candidates; it edits nothing (d33).

    audit [REPO...] [--tree FILE] [--json]

The marks are hq design/08 section 4's. P1, the ledger at its cap of 25 in force, in
the head line; P2, an entry amended three or more times; P3, a tail saying the entry
moved (`moved from` or `moved here`), its clause quoted; P4, a tail longer than its
paragraph, in bytes; P5, an entry nothing cites: no tracked text file of the tree but
the ledger, and no other entry's line; P6, a backticked path with a `/` that resolves
under none of the ledger's top, the tree's repos and the top's parent, or `decisions
VERB` for a verb this tool lacks; P8, two entries sharing most title words, printed
under `Leads, for a reader to confirm:` and never a mark. P7, a subject that is
process and not product (hq entry 7), is a reader's judgement: the tool names it as
not detected.

The tree is each REPO directory, plus the repos of `--tree FILE`, a file of the shape
`{"repos": [{"name": N, "path": P}]}` (a relative path, or a name without one,
resolves against the directory above the file's); with neither, the ledger's git top, or
the folder at or above the ledger's that the bounded lookup finds (`common.ledger_top`).
A repo absent or that git cannot read prints `not read: <name>`, the tree row's name;
with no repo read, no entry is marked P5 and P5 is named not detected. P5's files are
those git grep finds holding the word `entry`, `entries` or an alias, so a citation
wrapped across a line counts; a file that is not UTF-8 is read with replacement; `N to
M` and `N-M` name every number from N to M.

Every Every session entry prints first, marked or not (d34; ` none` only when there
is none), then each entry of `Every session of the tree`, labelled as the tree's (d36),
then the other entries in force that carry a mark, each with the bytes its
line costs in the block `render` writes into the CLAUDE.md beside the ledger, read
from `render.block`'s output with its line end, CRLF when that file keeps it; a tree
entry's bytes are its line's in the folder's file `render --scope tree` writes.
`--json` lists the first as `every_session_entries`, `marks` `[]` when none, and keeps
`candidates`, the marked entries, as d33 had it. The text ends naming the owner's way to act: `new`, `ask` and `answer`.

c7 R2 (n272): on a format-2 ledger the same checks run over the ADRs in force, `audit2`
says how, in the same JSON shape; a check that cannot run there is named
`not run`, never passed, and the text ends with that ledger's verbs, `propose` and
`accept`.

It parses the ledger tolerantly, as `show` does, and runs only `git rev-parse` and
`git --no-optional-locks grep`, each bounded at `common.GIT_TIMEOUT`; it writes no
file and takes no lock. Exit 0 whenever the view printed; 2 for usage, an unreadable
ledger or tree file, or a REPO that is not a directory.

    audit --edits C [REPO] [--json]

d37 (hq design/09 section 7.2, "The list that sees the rest"): each commit after C to
HEAD, oldest first, that touches a guarded path and whose subject does not begin
`instruct:`, one line each: the short sha, the subject, the guarded paths. Guarded, at
the checkout's top level only: `CLAUDE.md`, `CLAUDE.local.md`, `.claude/CLAUDE.md`,
`AGENTS.md`, `.claude/rules/**`, `DECISIONS.md` and `.claude/settings*.json`; a path
with a `tests`, `testdata` or `fixtures` folder is never guarded. It reads REPO, else
the folder of `--ledger`, else the working directory, at its git top, and needs no
ledger. It is a list: exit 0 whether or not it lists anything; a commit name git
cannot resolve there, or one that opens with `-`, exits 2. A merge lists, by git's
combined diff (`--cc`), each path whose merged text differs from every parent's, so an
edit made in its resolution is seen there; a clean merge of two edits to separate parts
of one file differs from both parents and is listed too (d37 r1 F3).
"""

import collections
import fnmatch
import json
import os
import re
import subprocess

from . import adrlog, common, format2, render
from .common import Refusal, git_top, keeps_crlf, ledger_top, on_disk, read_text
from .ledger import (EVERY_SESSION, IN_FORCE, IN_FORCE_CAP, TREE_SESSION, amended, display,
                     final_parenthetical, format_of, is_tree, load)
from .ledger import is_every as in_every

__all__ = ["cmd_audit", "cmd_edits", "edits", "guarded", "audit", "audit2", "as_text",
           "tree_of", "MARKS", "OWNER", "OWNER2"]

MARKS = ("P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8")
AMENDED_AT = 3
MOVED = re.compile(r"\bmoved (?:from|here)\b", re.IGNORECASE)
TICKED = re.compile(r"`([^`]+)`")
PLACEHOLDER = re.compile("[<>*{}$=\\s]|\\.\\.\\.|…")
# A first segment with a dot names a host (`example.com/x`), not a path.
HOST = re.compile(r"^[a-z0-9-]+\.[a-z0-9.-]+/", re.IGNORECASE)
VERB = re.compile(r"^(?:agentik\s+)?decisions\s+([a-z][a-z-]*)\b")
WORD = re.compile(r"[a-z0-9]+")
STOP = frozenset("a an the and or of to in on for by is are be its it one each every no not "
                 "with as at from this that what who which how where when s".split())
ERE_SPECIAL = re.compile(r"([.^$*+?()\[\]{}|\\])")
SPAN_TOKEN = re.compile(r"\d+|\bto\b|-", re.IGNORECASE)
DATE = re.compile(r"\d{4}\s*-\s*\d{1,2}\s*-\s*\d{1,2}")
RANGE_MAX = 99
NOT_DETECTED_P5 = "not detected: P5 (an entry nothing cites): no repo of the tree was read"
NOT_DETECTED = ("not detected: P7 (a subject that is process, not product; hq entry 7): "
                "a reader confirms it")
OWNER = ("audit edits nothing. The owner acts in one batch: `agentik decisions new` puts each "
         "retire or rewrite question, `ask` asks them, `answer` enters each: a rewrite is "
         "`answer N --amends M --shorter`, a retire moves the entry's line under "
         "`## Superseded`.")
# c7 R2: a format-2 ledger's citations, `@adr-N.K` among them, and its lines
WORDS2 = ("adr", "adrs", "statement", "statements")
# c7 r1 N1: `entry N` alone names another ledger's entry; after an alias it names this one's
ENTRY_WORDS = ("entry", "entries")
TOKEN2 = re.compile(r"\d+(?:\.\d+)?|\bto\b|-", re.IGNORECASE)
ADR_LINE = re.compile(r"^- (\d+) ")
CLAUSE_END = re.compile(r"[.;](?:\s|$)")
NOT_RUN = {
    "P4": "not run: P4 (a tail longer than its paragraph): no imported ADR is in force, and an "
          "ADR accepted in format 2 has no tail",
    "P5": "not run: P5 (an ADR nothing cites): no repo of the tree was read",
    "P7": "not run: P7 (a subject that is process, not product; hq entry 7): a reader "
          "confirms it"}
OWNER2 = ("audit edits nothing. The owner acts in one batch: `agentik decisions propose --title "
          "T --area A` drafts the ADR that rewords or supersedes an ADR, and `agentik "
          "decisions accept N --preview` shows it before the owner's yes.")


def aliases_of(top):
    """The names a citation may give the ledger's repo: its directory's name and, for
    `X-hq`, `X` and `hq`."""
    name = os.path.basename(top.rstrip(os.sep))
    found = [name]
    if name.endswith("-hq") and len(name) > 3:
        found += [name[:-3], "hq"]
    return found


def cites_pattern(aliases):
    """`entry N`, `entries N, M and K`, `<alias> N`, `<alias> entry N`, any case."""
    names = "|".join(re.escape(a) for a in sorted(set(aliases), key=len, reverse=True))
    return re.compile(r"(?<![\w-])(?:entry|entries|%s)(?:\s+entry|\s+entries)?\s+"
                      r"(\d+(?:\s*(?:,|and|or|to|-)\s*\d+)*)" % names, re.IGNORECASE)


def cites_pattern2(aliases, tag="adr"):
    """c7 R2: format 1's citations, `ADR N`, `ADRs N and M`, `statement N.K`, `<alias>
    entry N` and the tag `@<tag>-N.K`, any case; a statement `N.K` cites ADR N. `entry N`
    with no alias before it cites nothing (c7 r1 N1). `tag` is trace's citing tag (c7 r1
    B3); with None, no tag cites."""
    def either(words):
        return "|".join(re.escape(w) for w in sorted(set(words), key=len, reverse=True))
    tagged = "|@%s-" % re.escape(tag) if tag else ""
    return re.compile(r"(?<![\w-])(?:(?:%s)(?:\s+(?:%s))?\s+|(?:%s)(?:\s+(?:%s))?\s+%s)"
                      r"(\d+(?:\.\d+)?(?:\s*(?:,|and|or|to|-)\s*\d+(?:\.\d+)?)*)"
                      % (either(aliases), either(WORDS2 + ENTRY_WORDS), either(WORDS2),
                         either(WORDS2), tagged), re.IGNORECASE)


# c1 R3: (key, default) of each tag name a ledger's front matter may set; the name that
# cites an ADR is the first. A name matches TAG_NAME
TAG_KEYS = (("tag-adr", "adr"), ("tag-reverses", "reverses-adr"),
            ("tag-milestone", "milestone"), ("tag-pending", "pending"), ("tag-manual", "manual"))
TAG_NAME = re.compile(r"[a-z][a-z0-9-]*\Z")


def adr_tag(text, folder):
    """c7 r1 B3: the name of the tag that cites an ADR, read from the ledger `text`: its
    `tag-adr` key, `adr` by default. c1 R3: read here, as trace read it at 0.50.0; None
    for a front matter trace refused there: a `features` value of another form, a tag name
    that does not match TAG_NAME, two keys that name one tag, or a pending or manual name
    that starts with an adr, reverses or milestone name and `-`."""
    raw = format2.front_value(text, "features")
    if raw is not None:
        parts = raw.split(", ")
        if not raw or any(not part or part != part.strip() or "," in part
                          or os.path.isabs(part) for part in parts):
            return None
        folders = [os.path.normpath(os.path.join(folder, part)) for part in parts]
        if len(set(folders)) != len(folders):
            return None
    names = []
    for key, default in TAG_KEYS:
        value = format2.front_value(text, key)
        names.append(default if value is None else value)
    if not all(TAG_NAME.match(name) for name in names) or len(set(names)) != len(names):
        return None
    if any(bare.startswith(prefix + "-") for bare in names[3:] for prefix in names[:3]):
        return None
    return names[0]


def cited_numbers(text, pattern, tokens=SPAN_TOKEN):
    """The numbers `text` cites. `N to M` and `N-M` name every number from N to M when
    N < M <= N + RANGE_MAX; a date's `YYYY-MM-DD` names its parts only; a statement
    `N.K`, which `tokens` finds on a format-2 ledger, names N."""
    found = set()
    for match in pattern.finditer(text):
        group = match.group(1)
        spans = not DATE.search(group)
        last, ranged = None, False
        for token in tokens.findall(group):
            if not token[0].isdigit():
                ranged = True
                continue
            n = int(token.split(".")[0])
            if spans and ranged and last is not None and last < n <= last + RANGE_MAX:
                found.update(range(last, n + 1))
            else:
                found.add(n)
            last, ranged = n, False
    return found


def tree_of(args, ledger_path):
    """(repos to read, repos absent, {path: the name its `not read:` line prints}), from
    REPO..., `--tree FILE`, else the ledger's top. A tree row's name is its `name`."""
    names = list(getattr(args, "repos", None) or [])
    for name in names:
        if not os.path.isdir(name):
            raise Refusal("audit: %s is not a directory" % name)
    repos, missing = [os.path.realpath(n) for n in names], []
    shown = {r: os.path.basename(r) for r in repos}
    tree = getattr(args, "tree", None)
    if tree is not None:
        if not os.path.isfile(tree):
            raise Refusal("audit: --tree %s is not a file" % tree)
        try:
            rows = json.loads(read_text(tree))["repos"]
            wanted = [(os.path.expanduser(row.get("path") or row["name"]), str(row["name"]))
                      for row in rows]
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise Refusal('audit: --tree %s is not {"repos": [{"name": N, "path": P}]}: %s'
                          % (tree, exc)) from exc
        root = os.path.dirname(os.path.dirname(os.path.realpath(tree)))
        for path, name in wanted:
            path = os.path.realpath(path if os.path.isabs(path) else os.path.join(root, path))
            if path not in repos and path not in missing:
                (repos if os.path.isdir(path) else missing).append(path)
                shown[path] = name
    if not names and tree is None:
        here = os.path.dirname(os.path.realpath(ledger_path))
        repos = [os.path.realpath(ledger_top(here, git_top(here)) or here)]
        shown = {repos[0]: os.path.basename(repos[0])}
    return repos, missing, shown


def grep_files(repo, ere, exclude):
    """The tracked text files of `repo` that `git grep -E` matches, `exclude` left out;
    None when git cannot read `repo` or timed out."""
    argv = ["git", "--no-optional-locks", "-c", "core.quotepath=off", "grep", "-I", "-i",
            "-l", "-z", "-E", "-e", ere, "--", "."] + [":(exclude)%s" % e for e in exclude]
    try:
        code, out = common.bounded(argv, common.GIT_TIMEOUT, cwd=repo)
    except (subprocess.TimeoutExpired, OSError):
        return None
    if code not in (0, 1):
        return None
    return [os.path.join(repo, p) for p in out.split("\0") if p]


def citations(entries, real, top, repos):
    """(the numbers something cites, the repos git could not read): every other
    entry's line, then each tracked text file of `repos` but the ledger."""
    aliases = aliases_of(top)
    pattern = cites_pattern(aliases)
    cited = set()
    for entry in entries:
        cited |= cited_numbers(entry.text, pattern) - {entry.number}
    # The word alone picks a file, so `entry` ending a line and its number on the next
    # still pick it; the Python pattern decides what is cited (d33 fold, F2).
    ere = "(entry|entries|%s)([[:space:]]|$)" % "|".join(
        ERE_SPECIAL.sub(r"\\\1", a) for a in aliases)
    found, unread = cited_in_files(repos, ere, pattern, SPAN_TOKEN, [real])
    return cited | found, unread


def outside_blocks(text):
    """c7 r1 B2: `text` with each block between the GENERATED markers left out, the
    marker lines too; a marker in a fenced example is no marker."""
    lines = text.split("\n")
    begins, ends = render.markers(lines, render.BEGIN, render.END)
    drop = set()
    for begin in begins:
        end = next((e for e in ends if e > begin), None)
        if end is not None:
            drop.update(range(begin, end + 1))
    return "\n".join(line for i, line in enumerate(lines) if i not in drop)


def cited_in_files(repos, ere, pattern, tokens, skip, blocks=True):
    """(the numbers the tracked text files of `repos` cite, the repos git could not read);
    each path of `skip`, a file or a folder, is left out. With `blocks` False, the text
    between the GENERATED markers is left out of each file (c7 r1 B2): it is the ledger's
    own text, so it cites nothing."""
    cited, unread = set(), []
    for repo in repos:
        exclude = [os.path.relpath(path, repo) for path in skip
                   if path.startswith(repo.rstrip(os.sep) + os.sep)]
        files = grep_files(repo, ere, exclude)
        if files is None:
            unread.append(repo)
            continue
        for name in files:
            # A file that is not UTF-8 is read with replacement: its citations count (F1).
            try:
                with open(name, encoding="utf-8", errors="replace") as handle:
                    text = handle.read()
            except OSError:
                continue
            cited |= cited_numbers(text if blocks else outside_blocks(text), pattern, tokens)
    return cited, unread


def gone(text, roots, verbs):
    """The backticked paths and decisions verbs of `text` that resolve nowhere."""
    missing = []
    for token in TICKED.findall(text):
        token = token.strip()
        verb = VERB.match(token)
        if verb:
            if verb.group(1) not in verbs:
                missing.append(token)
            continue
        if "/" not in token or PLACEHOLDER.search(token) or "://" in token \
                or token.startswith(("-", "#")) or HOST.match(token):
            continue
        clean = re.sub(r":\d.*$", "", token).rstrip("/") or "/"
        if clean.startswith("~"):
            places = [os.path.expanduser(clean)]
        elif os.path.isabs(clean):
            places = [clean]
        else:
            places = [os.path.join(r, clean) for r in roots]
        if not any(os.path.exists(p) for p in places):
            missing.append(token)
    return missing


def paragraph_and_tail(entry):
    """(the paragraph after the bold title, without its tail; the tail or "")."""
    body = entry.body.rstrip()
    tail = final_parenthetical(body)
    if tail is not None:
        body = body[:len(body) - len(tail) - 2]
    if body.startswith("**") and "** " in body:
        body = body.split("** ", 1)[1]
    return body.strip(), tail or ""


def block_lines(generated, crlf):
    """{(every session?, number): the bytes of its line in `generated`, line end included}."""
    found = {}
    for line in generated.split("\n"):
        every = re.match(r"^(\d+)\.\s", line)
        other = re.match(r"^- (\d+) ", line)
        if every or other:
            found[(bool(every), int((every or other).group(1)))] = on_disk(line + "\n", crlf)
    return found


def title_words(title):
    return {w for w in WORD.findall(title.lower()) if w not in STOP}


def audit(path, repos, missing, verbs):
    """The view `--json` prints (packet d33 section 3)."""
    ledger = load(path)
    in_force = [e for e in ledger.entries if e.section == IN_FORCE]
    every = {e.number for e in in_force if in_every(e)}
    tree = {e.number for e in in_force if is_tree(e)}
    real = os.path.realpath(path)
    top = os.path.realpath(git_top(os.path.dirname(real)) or os.path.dirname(real))
    target = os.path.join(os.path.dirname(path), render.TARGET)
    crlf = keeps_crlf(target)
    generated = render.block(ledger, path, target)
    costs = block_lines(generated, crlf)
    if tree:
        # d36: a tree entry costs its line in the folder's file, every turn of the tree
        tree_target, tree_text = render.tree_file(ledger, path)
        costs.update({(False, n): b for (is_line, n), b in
                      block_lines(tree_text, keeps_crlf(tree_target)).items()
                      if is_line and n in tree})
    cited, unread = citations(in_force, real, top, repos)
    any_read = len(unread) < len(repos)
    roots = [top] + [r for r in repos if r != top] + [os.path.dirname(top)]
    candidates, every_rows, tree_rows = [], [], []
    for entry in in_force:
        is_every = entry.number in every
        paragraph, tail = paragraph_and_tail(entry)
        marks = []
        count = amended(tail)
        if count >= AMENDED_AT:
            marks.append(("P2", "amended %d times" % count))
        moved = MOVED.search(tail)
        if moved:
            start = tail.rfind(";", 0, moved.start()) + 1
            marks.append(("P3", '"%s"' % tail[start:].split(";")[0].strip()))
        tail_b, body_b = len(tail.encode()), len(paragraph.encode())
        if tail_b > body_b:
            marks.append(("P4", "tail %d B, paragraph %d B" % (tail_b, body_b)))
        if any_read and entry.number not in cited:
            marks.append(("P5", "nothing in the tree cites it"))
        lost = gone(entry.body, roots, verbs)
        if lost:
            marks.append(("P6", "gone: " + ", ".join(lost)))
        row = {"number": entry.number, "title": entry.title, "area": entry.area,
               "every_session": is_every, "tree": entry.number in tree,
               "bytes": costs.get((is_every, entry.number), 0),
               "marks": [{"mark": m, "lead": False, "evidence": e} for m, e in marks]}
        if is_every:
            # d34: every Every session entry prints with its bytes, marked or not.
            every_rows.append(row)
        if row["tree"]:
            # d36: so does every entry of the tree's section, labelled as the tree's
            tree_rows.append(row)
        if marks:
            candidates.append(row)
    candidates.sort(key=lambda c: (not c["every_session"], not c["tree"]))
    leads = []
    words = [(e, title_words(e.title)) for e in in_force]
    for i, (a, wa) in enumerate(words):
        for b, wb in words[i + 1:]:
            shared = wa & wb
            if len(shared) >= 2 and 2 * len(shared) > min(len(wa), len(wb)):
                leads.append({"mark": "P8", "lead": True, "numbers": [a.number, b.number],
                              "titles": [a.title, b.title], "shared": sorted(shared)})
    return {"ledger": path, "in_force": len(in_force), "cap": IN_FORCE_CAP,
            "at_cap": len(in_force) >= IN_FORCE_CAP, "every_session": len(every),
            # d36: no count caps Every session; the key stays, as d34 kept every key
            "every_session_cap": None, "every_session_entries": every_rows,
            "tree_session": len(tree), "tree_session_entries": tree_rows,
            "block_bytes": render.block_bytes(generated, crlf) or 0,
            "candidates": candidates, "leads": leads,
            "not_detected": ["P7"] if any_read else ["P5", "P7"],
            "tree": [r for r in repos if r not in unread], "not_read": missing + unread}


def moved_clause(text, tail):
    """c7 R2: P3's quote: the clause of a `tail` that says it moved, as format 1 quotes it,
    else the sentence of a context that does; None when neither says it."""
    found = MOVED.search(text)
    if found is None:
        return None
    if tail:
        start = text.rfind(";", 0, found.start()) + 1
        return text[start:].split(";")[0].strip()
    starts = [m.end() for m in CLAUSE_END.finditer(text, 0, found.start())]
    end = CLAUSE_END.search(text, found.end())
    clause = text[starts[-1] if starts else 0:end.end() if end else len(text)].strip()
    return clause[:-1].strip() if clause.endswith(";") else clause


def lines_of(text, crlf, pattern):
    """{N: the bytes of the lines of `text` that `pattern` gives to ADR N, line ends
    included}."""
    found = collections.Counter()
    for line in text.split("\n"):
        match = pattern.match(line)
        if match:
            found[int(match.group(1))] += on_disk(line + "\n", crlf)
    return found


def audit2(path, repos, missing, verbs):
    """c7 R2 (n272): `audit`'s view of the format-2 ledger at `path`, in format 1's shape,
    over the ADRs in force. c0 R3: each ADR in prose in force (`adrlog.in_prose`), a
    released ledger's among them. P1 counts those ADRs against the cap; P3, an ADR's
    context that says it moved; P5, an ADR that no other ADR in force and no tracked text
    file of the tree outside the ledger and its folder cites; P8, as format 1. c3 R4: P2,
    P4 and P6 read lines `- N.K`, which an ADR in prose never holds, so they never mark;
    P4, P5 with no repo read, and P7 are named not run."""
    folder = format2.folder_of(path)
    state = format2.read_state(folder, "audit")
    text = read_text(path)
    view = format2.View(text, state)
    real = os.path.realpath(path)
    top = os.path.realpath(git_top(os.path.dirname(real)) or os.path.dirname(real))
    target = os.path.join(os.path.dirname(path), render.TARGET)
    crlf = keeps_crlf(target)
    generated = render.block(view, path, target)
    others_b = lines_of(generated, crlf, ADR_LINE)
    # c0 R3: each ADR in prose in force, so a released ledger's ADRs are its rows
    prose = {n: parsed.prose for n, parsed in adrlog.in_prose(state)}
    numbers = sorted(prose)
    area = {n: (state.adrs[n].area or "").casefold() for n in numbers}
    every = {n for n in numbers if area[n] == EVERY_SESSION.casefold()}
    tree = {n for n in numbers if area[n] == TREE_SESSION.casefold()}
    aliases = aliases_of(top)
    tag = adr_tag(text, folder)
    pattern = cites_pattern2(aliases, tag)
    cited = set()
    for n in numbers:
        cited |= cited_numbers(prose[n], pattern, TOKEN2) - {n}
    ere = "(%s)([[:space:]]|$)%s" % ("|".join(
        ERE_SPECIAL.sub(r"\\\1", a) for a in sorted(set(aliases) | set(WORDS2))),
        "|@%s-[0-9]" % ERE_SPECIAL.sub(r"\\\1", tag) if tag else "")
    found, unread = cited_in_files(repos, ere, pattern, TOKEN2,
                                   [real, os.path.realpath(folder)], blocks=False)
    cited |= found
    any_read = len(unread) < len(repos)
    candidates, every_rows, tree_rows = [], [], []
    for n in numbers:
        parsed, marks = state.adrs[n], []
        clause = moved_clause(parsed.sections.get("Context", ""), "")
        if clause:
            marks.append(("P3", '"%s"' % clause))
        if any_read and n not in cited:
            marks.append(("P5", "nothing in the tree cites it"))
        row = {"number": n, "title": parsed.title, "area": parsed.area,
               "every_session": n in every, "tree": n in tree,
               "bytes": on_disk(prose[n] + "\n", crlf) if n in every
               else 0 if n in tree else others_b[n],
               "marks": [{"mark": m, "lead": False, "evidence": e} for m, e in marks]}
        if row["every_session"]:
            every_rows.append(row)
        if row["tree"]:
            tree_rows.append(row)
        if marks:
            candidates.append(row)
    candidates.sort(key=lambda c: (not c["every_session"], not c["tree"]))
    leads = []
    words = [(n, title_words(state.adrs[n].title)) for n in numbers]
    for i, (a, wa) in enumerate(words):
        for b, wb in words[i + 1:]:
            shared = wa & wb
            if len(shared) >= 2 and 2 * len(shared) > min(len(wa), len(wb)):
                leads.append({"mark": "P8", "lead": True, "numbers": [a, b],
                              "titles": [state.adrs[a].title, state.adrs[b].title],
                              "shared": sorted(shared)})
    return {"ledger": path, "in_force": len(numbers), "cap": IN_FORCE_CAP,
            "at_cap": len(numbers) >= IN_FORCE_CAP, "every_session": len(every),
            "every_session_cap": None, "every_session_entries": every_rows,
            "tree_session": len(tree), "tree_session_entries": tree_rows,
            "block_bytes": render.block_bytes(generated, crlf) or 0,
            "candidates": candidates, "leads": leads,
            "not_detected": ["P4"] + ([] if any_read else ["P5"]) + ["P7"],
            "tree": [r for r in repos if r not in unread], "not_read": missing + unread}


def as_text(v, names=None, adrs=False):
    """The text view; `names` maps a repo's path to the name its row gives it; `adrs`, a
    format-2 ledger's (c7 R2): its ADRs counted, the checks not run named, its verbs."""
    def name(path):
        return (names or {}).get(path) or os.path.basename(path)
    lines = ["audit: %s: %d of %d%s in force%s, %d under Every session%s; the block is "
             "%s B, loaded on every turn" % (
                 display(v["ledger"]), v["in_force"], v["cap"], " ADRs" if adrs else "",
                 " (P1, at the cap)" if v["at_cap"] else "", v["every_session"],
                 ", %d under Every session of the tree" % v["tree_session"]
                 if v.get("tree_session") else "", "{:,}".format(v["block_bytes"]))]
    groups = [("Every session, paid every turn:", "every")]
    if v.get("tree_session"):
        groups.append(("Every session of the tree, the tree's, paid every turn in each of "
                       "its repos:", "tree"))
    for title, group in groups + [("Other %s in force:" % ("ADRs" if adrs else "entries"),
                                   "other")]:
        rows = (v["every_session_entries"] if group == "every" else
                v["tree_session_entries"] if group == "tree" else
                [c for c in v["candidates"] if not c["every_session"] and not c["tree"]])
        lines.append(title + ("" if rows else " none"))
        for c in rows:
            lines.append("%d %s  %d B" % (c["number"], c["title"], c["bytes"]) + (
                "  " + "; ".join("%s %s" % (m["mark"], m["evidence"]) for m in c["marks"])
                if c["marks"] else ""))
    lines.append("Leads, for a reader to confirm:" + ("" if v["leads"] else " none"))
    for lead in v["leads"]:
        lines.append("P8 %d %s / %d %s: share %s" % (
            lead["numbers"][0], lead["titles"][0], lead["numbers"][1], lead["titles"][1],
            ", ".join(lead["shared"])))
    if adrs:
        lines += [NOT_RUN[mark] for mark in v["not_detected"]]
    else:
        if "P5" in v["not_detected"]:
            lines.append(NOT_DETECTED_P5)
        lines.append(NOT_DETECTED)
    lines.append("tree: %s" % (", ".join(name(r) for r in v["tree"]) or "none"))
    if v["not_read"]:
        lines.append("not read: %s" % ", ".join(name(r) for r in v["not_read"]))
    lines.append(OWNER2 if adrs else OWNER)
    return "\n".join(lines) + "\n"


GUARDED = ("CLAUDE.md", "CLAUDE.local.md", ".claude/CLAUDE.md", "AGENTS.md", "DECISIONS.md")
NEVER_GUARDED = ("tests", "testdata", "fixtures")
LANE = "instruct:"


def guarded(path):
    """True for a path, relative to the checkout's top, that holds instruction text (d37)."""
    parts = path.split("/")
    if any(part in NEVER_GUARDED for part in parts[:-1]):
        return False
    if path in GUARDED or path.startswith(".claude/rules/"):
        return True
    return len(parts) == 2 and parts[0] == ".claude" and fnmatch.fnmatchcase(
        parts[1], "settings*.json")


def edits(repo, commit):
    """(C's full sha, [{sha, short, subject, paths}]): each commit after `commit` to HEAD
    in `repo`, oldest first, that touches a guarded path, its subject not `instruct:`."""
    if not commit or commit.startswith("-"):
        raise Refusal("audit: --edits %r is no commit name" % commit)

    def run(argv):
        try:
            return common.bounded(["git", "--no-optional-locks", "-c", "core.quotepath=off"]
                                  + argv, common.GIT_TIMEOUT, cwd=repo)
        except subprocess.TimeoutExpired:
            raise Refusal("audit: git timed out after %d s in %s" % (common.GIT_TIMEOUT, repo)) from None
        except OSError as exc:
            raise Refusal("audit: git cannot run in %s: %s" % (repo, exc)) from exc

    code, out = run(["rev-parse", "--verify", "--quiet", "%s^{commit}" % commit])
    sha = out.strip()
    if code != 0 or not sha:
        raise Refusal("audit: --edits %s names no commit in %s" % (commit, display(repo)))
    code, out = run(["log", "--reverse", "--no-renames", "-z", "--format=%x1e%H%x1f%h%x1f%s",
                     "--name-only", "--cc", "%s..HEAD" % sha])
    if code != 0:
        raise Refusal("audit: git log cannot read %s..HEAD in %s" % (commit, display(repo)))
    rows = []
    for record in out.split("\x1e")[1:]:
        head, _, names = record.partition("\0")
        full, short, subject = (head.split("\x1f") + ["", ""])[:3]
        paths = [p for p in (n.strip("\n") for n in names.split("\0")) if p and guarded(p)]
        if paths and not subject.startswith(LANE):
            rows.append({"sha": full, "short": short, "subject": subject,
                         "paths": sorted(set(paths), key=paths.index)})
    return sha, rows


def cmd_edits(args, out, err):
    """`audit --edits C [REPO]` (d37): the list, exit 0."""
    names = list(getattr(args, "repos", None) or [])
    if len(names) > 1 or getattr(args, "tree", None) is not None:
        raise Refusal("audit: --edits reads one repo; name at most one REPO and no --tree")
    if names:
        if not os.path.isdir(names[0]):
            raise Refusal("audit: %s is not a directory" % names[0])
        where = names[0]
    elif getattr(args, "ledger", None):
        where = os.path.dirname(os.path.abspath(os.path.expanduser(args.ledger)))
    else:
        where = os.getcwd()
    repo = git_top(where) if os.path.isdir(where) else None
    if repo is None:
        raise Refusal("audit: --edits reads a git checkout, and %s is in none" % display(where))
    sha, rows = edits(repo, args.edits)
    if getattr(args, "json", False):
        out.write(json.dumps({"repo": repo, "after": sha, "edits": [
            {"sha": r["sha"], "subject": r["subject"], "paths": r["paths"]} for r in rows]},
            indent=2) + "\n")
        return 0
    if not rows:
        out.write("audit --edits: no commit after %s touches instruction text without an "
                  "`%s` subject\n" % (args.edits, LANE))
        return 0
    out.write("audit --edits: %d commit%s after %s touch instruction text without an `%s` "
              "subject; read each\n" % (len(rows), "" if len(rows) == 1 else "s", args.edits,
                                        LANE))
    for r in rows:
        out.write("%s %s  %s\n" % (r["short"], r["subject"], ", ".join(r["paths"])))
    return 0


def cmd_audit(args, path, out, err):
    from .cli import VERBS, VERBS2
    repos, missing, names = tree_of(args, path)
    # c7 R2: `cli.dispatch2` passes a format-2 ledger, whose verbs P6 knows too
    adrs = format_of(read_text(path)) == format2.FORMAT
    v = audit2(path, repos, missing, set(VERBS) | set(VERBS2)) if adrs \
        else audit(path, repos, missing, set(VERBS))
    out.write(json.dumps(v, indent=2) + "\n" if getattr(args, "json", False)
              else as_text(v, names, adrs))
    return 0
