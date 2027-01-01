#!/usr/bin/env python3
"""Measure one or more Markdown documents against the respeak style gates.

Usage: respeak-measure.py <doc.md|-> [<doc2.md> ...]        ('-' = stdin, once)
                           [--packs <a,b> | --corpus <banned-phrases.yaml>]
                           [--suggestions <suggestions.yaml>]
                           [--config <respeak.config.yaml>]
                           [--fail-on {none,error,warn}]
                           [--max-sentence-words N] [--json]

Reports banned-phrase hits (error / warn / density-tier), sentence-length
stats against the technical-mode caps, em-dash density, budget PASS/FAIL,
and word count, for each document given. Fenced code blocks, inline code,
and blockquotes are exempt (config style.quoting_exempt), and so are HTML
comments (`<!-- ... -->`): nothing inside one reaches the rendered page, so
a vendored banner must not spend the document's em-dash or phrase budget.
URLs (bare, autolinked, or the target of an inline link) are dropped before
anything is counted: an address is a target, not a word.
Zero API tokens: pure local scan, no network.

--fail-on {none,error,warn} (default none): exit 1 if any document trips a
hit (or, for warn, a budget failure) at or above that severity; exit 0
otherwise. `none` never fails: this keeps the pre-enforcement behavior for
callers that only want the report. Exit 2 is reserved for usage/IO errors
(bad doc path, unreadable corpus/config).

--config <path>: the resolved configuration for the document. Optional, but
a run without it is not the run the gate makes: nothing softens the shared
corpus and nothing but the defaults below bounds the budgets, so a hand
audit over-counts a project that has tuned either. Resolve the layers for
the file and pass the result:

    respeak-config.sh resolve --for <file> --launch-dir <project> \
                              --format yaml --out <path>

  * `style.budgets` - checked against the measured stats and reported
    PASS/FAIL (see BUDGET_DEFAULTS below for the keys and defaults used when
    a key is absent from the config); a FAIL counts as a warn-level hit for
    --fail-on.
  * `gate.allow` - a list of regexes; any corpus rule whose defining
    `pattern`/`phrase` matches one of them is skipped entirely for this run.
    This is the per-project escape hatch for a domain term the corpus
    mis-flags (e.g. a networking-heavy project silencing a rule the shared
    `exceptions:` list does not yet cover), separate from the corpus's own
    per-entry `exceptions:` (below).

--baseline <path|->: scan that text with the same corpus and config and
  classify the document's hits against it. A rule's hits beyond the
  baseline's count for the same rule are "introduced"; the rest are
  pre-existing, reported but never counted by --fail-on. A failing budget
  counts only when its value rose above the baseline's, so an edit is
  judged on what it adds, not on what the file already carried. Takes
  exactly one document.

Per-entry `exceptions:` (list of regexes, already in the corpus) exempt a
hit whose surrounding sentence also matches one of the entry's exceptions:
this is what lets "the spine switch" pass while "the spine of the argument"
still flags the project-banned metaphor.

`severity: suggest` (design/41, the reword nudge) is a question, never a
ban: can a plain verb say this without losing the meaning, the subject or
the precision? Shipped suggest entries live in `suggestions.yaml`, the
sibling of the corpus given (`X/banned-phrases.yaml` brings
`X/suggestions.yaml` when it exists), which holds suggest entries alone;
an empty or comment-only one means no suggestions. A
suggest hit is listed after the density line with its sentence (at most 12,
then `and N more`; JSON `suggest_hits` and `detail.suggest`) and is never
counted: not by --fail-on, a budget, density or the baseline. A suggest
entry's exception excuses only a hit whose span its own match overlaps, so
"paid off" in one clause excuses nothing in the next. Its optional `keep:`
(at most 120 characters) names when the word stays; the narrator reads it,
the scanner ignores it. `tier: density` on a suggest entry is a setup error.

The corpus is a list of packs (row rs1-respeak-packs). A pack is a folder
holding any of `banned-phrases.yaml`, `suggestions.yaml`,
`replacements.yaml` and `style/`; a name with no `/` is the shipped pack
`<plugin>/corpus/packs/<name>/`, anything else is a folder path. The packs
are, first found: `--packs a,b`, `$RESPEAK_PACKS` (how `agentik-respeak
measure|check|render --packs` reaches every measure under it), the
configuration's `style.packs`, then the plugin's own `style.packs`; the
configuration's `style.extra_corpora` follow. A selection that names no
pack (`--packs ''`, `','`, `style.packs: []` with no extra corpora) is exit 2,
never a measure against no rules. Each file of one name is joined
in pack order: a category in several packs keeps the first one's fields and
its entries in pack order, and a list (`replacements`) is concatenated. One
entry identity (category with phrase or pattern) in two packs is exit 2.
`--suggestions <file>` replaces the joined suggestions.yaml: a project's own
`.claude/respeak/suggestions.yaml`, as respeak-check.sh passes it.
`--corpus <file>` reads that one file and its sibling instead of packs.

Per-entry `case_sensitive: true` compiles that entry's pattern (or phrase)
and its exceptions without re.I, so a rule can flag the placeholder name
"Lyra" and leave the LYRA pencils brand alone. Matching is case-insensitive
without it.
"""
import argparse
import bisect
import fnmatch
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from agentik_term import term  # noqa: E402
import respeak_term  # noqa: E402

try:
    import yaml
    from respeak_yaml import read_yaml
except ImportError:
    t = respeak_term.make_term()
    respeak_term.refuse(
        t,
        "respeak-measure",
        "PyYAML is required",
        fix="python3 -m pip install pyyaml",
    )
    sys.exit(2)


# Budget key -> default used when the key is absent from style.budgets in
# the resolved config. Each maps to one measured field in `result` below.
BUDGET_DEFAULTS = {
    "emdash_per_1000_words": 5,          # -> em_dashes_per_1000_words
    "warn_phrases_per_1000_words": 8,    # -> density_per_1000_words (tier: density hits)
    "avg_sentence_words": 20,            # -> avg_sentence_words
    "max_sentence_words": 35,            # -> max_sentence_words (distinct from the
                                          #    --max-sentence-words CLI cap, which only
                                          #    drives the sentences_over_N report field)
}

# Budget key -> the measured field it is checked against (the "->" above).
BUDGET_FIELDS = {
    "emdash_per_1000_words": "em_dashes_per_1000_words",
    "warn_phrases_per_1000_words": "density_per_1000_words",
    "avg_sentence_words": "avg_sentence_words",
    "max_sentence_words": "max_sentence_words",
}

# Severity ordering for --fail-on: a result's level must be >= the
# requested threshold's level for the run to fail.
FAIL_LEVELS = {"none": 0, "warn": 1, "error": 2}


def strip_exempt(text: str) -> str:
    text = re.sub(r"```.*?```", "", text, flags=re.S)   # fenced code
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)   # HTML comments
    text = re.sub(r"`[^`\n]+`", "", text)                # inline code
    text = re.sub(r"<https?://[^>]+>", "", text)         # autolinks
    # Bare URLs and the targets of inline links: an address is not prose, so
    # it has no words to count and no sentence to end. It stops at the
    # closing delimiter rather than at `\S+`, which would eat the `)` of
    # `[label](url)` and hide the link from sentences() below.
    text = re.sub(r"https?://[^\s)>\]]+", "", text)      # bare URLs, link targets
    text = re.sub(r"^>.*$", "", text, flags=re.M)        # blockquotes
    text = re.sub(r"^---\n.*?\n---\n", "", text, flags=re.S)  # front matter
    text = re.sub(r"^!!!.*$", "", text, flags=re.M)      # mkdocs admonition markers
    return text


# A line starting with either of these opens a measured unit of its own:
# a bulleted or ordered list item, and a table row (whose cells are not
# prose at all). The marker itself is not a word.
LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
TABLE_ROW_RE = re.compile(r"^\s*[|]")


def sentences(text: str):
    """Yield the document's sentences, as a reader meets them.

    Markdown is not one stream of prose. A bullet list is a run of separate
    statements, and splitting on `.!?` alone reads five unpunctuated bullets
    as one 30-word sentence, which is how a clean page came to report an
    average sentence of 68.9 words. So: cut the text into blocks at blank
    lines; inside a block, a list item or a table row starts a new unit; and
    split each unit at sentence punctuation as before. Headings and table
    cells are not prose and are dropped, and a unit under three words (a
    stub bullet, a label) stays below the noise floor."""
    prose = re.sub(r"^#+ .*$", "", text, flags=re.M)     # headings
    prose = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", prose)  # link targets
    units: list[list[str]] = []
    unit: list[str] = []
    for line in prose.split("\n"):
        if not line.strip() or TABLE_ROW_RE.match(line):
            units.append(unit)
            unit = []    # blank line or table row ends the unit
            continue
        item = LIST_ITEM_RE.match(line)
        if item:
            units.append(unit)
            unit = []    # a list item is a unit of its own
            line = line[item.end():]         # ... and its marker is not a word
        unit.append(line.strip())
    units.append(unit)
    for u in units:
        for s in re.split(r"(?<=[.!?])\s+", " ".join(u)):
            s = s.strip()
            if len(s.split()) >= 3:
                yield s


class Bounds:
    """A text's sentence marks (.!?) and blank lines, found in one pass, so
    each hit's bounds are a lookup by its offset (two bisects), not a search
    back through its paragraph: a long paragraph dense with hits stays linear
    (review 3 F3)."""

    def __init__(self, text: str):
        self.n = len(text)
        # A period between two digits is a decimal point, never a mark:
        # "rides the 2.3 tag" is one sentence (wish-list n19).
        self.marks = [m.start() for m in re.finditer(r"[!?]|\.(?!(?<=\d\.)\d)", text)]
        self.blanks = [m.start() for m in re.finditer(r"(?=\n\n)", text)]

    def sentence(self, start: int, end: int):
        """sentence_window's slice: after the last mark before `start`, through
        the first mark at or after `end` (else the text's end)."""
        i = bisect.bisect_left(self.marks, start)
        left = self.marks[i - 1] if i else -1
        j = bisect.bisect_left(self.marks, end)
        right = self.marks[j] if j < len(self.marks) else self.n - 1
        return left + 1, right + 1

    def paragraph(self, start: int, end: int):
        """The blank lines around a hit: after the last one ending by `start`,
        up to the first one at or after `end`."""
        i = bisect.bisect_right(self.blanks, start - 2)
        left = self.blanks[i - 1] + 2 if i else 0
        j = bisect.bisect_left(self.blanks, end)
        right = self.blanks[j] if j < len(self.blanks) else self.n
        return left, right


def sentence_bounds(text: str, start: int, end: int, bounds=None):
    """The (left, right) slice of sentence_window, for a caller that needs
    the offsets (a suggest entry's exception tests its span against them)."""
    return (bounds or Bounds(text)).sentence(start, end)


SUGGEST_SENTENCE_MAX = 120
SUGGEST_LIST_MAX = 12
SUGGEST_WINDOW = 240   # a suggest hit's context: at most this many characters each side


def suggest_bounds(text: str, start: int, end: int, bounds=None):
    """A suggest hit's sentence, at most SUGGEST_WINDOW characters each side
    of the hit: a block with no .!? (a table, a long list) is otherwise one
    "sentence", and each hit would scan all of it (review 4 F1). The window
    is wider than any trimmed sentence or exception match needs."""
    a, b = (bounds or Bounds(text)).sentence(start, end)
    return max(a, start - SUGGEST_WINDOW), min(b, end + SUGGEST_WINDOW)


def hit_sentence(text: str, start: int, end: int, bounds=None) -> str:
    """The sentence a suggest hit stands in, for a reader: bounded by .!? or a
    blank line, whitespace collapsed, at most SUGGEST_SENTENCE_MAX characters
    (trimmed around the hit's own offset, with "..." where cut)."""
    bounds = bounds or Bounds(text)
    a, b = suggest_bounds(text, start, end, bounds)
    pa, pb = bounds.paragraph(start, end)
    a, b = max(a, pa), min(b, pb)
    s = " ".join(text[a:b].split())
    if len(s) <= SUGGEST_SENTENCE_MAX:
        return s
    before = text[a:start]
    k = len(" ".join(before.split()))
    if k and before[-1].isspace():
        k += 1                               # the space the join keeps before the hit
    room = SUGGEST_SENTENCE_MAX - 6
    lo = max(0, min(k - 40, len(s) - room))
    return ("..." if lo else "") + s[lo:lo + room] + ("..." if lo + room < len(s) else "")


def sentence_window(text: str, start: int, end: int) -> str:
    """Cheap, local approximation of "the sentence containing text[start:end]",
    used only to test an entry's `exceptions:` regexes against local context.
    Not a real sentence tokenizer; bounded by the nearest .!? on either
    side (or the string edges), which is enough for short exception regexes
    like literal networking terms next to a banned metaphor phrase."""
    a, b = sentence_bounds(text, start, end)
    return text[a:b]


def load_yaml(path):
    return read_yaml(path) or {}


def rule_text(entry) -> str:
    return entry.get("pattern") or entry.get("phrase") or ""


class SetupError(Exception):
    """A problem with the inputs (corpus, config, or document), as opposed to
    a style-gate verdict. main() maps it to exit 2 so the caller reads no
    verdict; exit 1 is reserved for a real verdict."""


def allowed_by_gate(entry, allow_regexes) -> bool:
    txt = rule_text(entry)
    return any(a.search(txt) for a in allow_regexes)


def entry_flags(entry):
    """The re flags an entry's pattern (and its exceptions) compile with:
    case-insensitive, unless the entry sets `case_sensitive: true`. That is
    what lets a rule flag the placeholder name "Lyra" while leaving the LYRA
    pencils brand alone; an exception cannot do it, because an exception
    compiled with re.I matches the brand too."""
    return re.M if entry.get("case_sensitive") else re.I | re.M


SUGGESTIONS_FILE = "suggestions.yaml"
VOCABULARY_REL = os.path.join(".agentik", "vocabulary.yaml")
DEFAULT_ROW_CODE_PATTERN = (
    r"(?<![vV./-])\b(?!k8s\b|p2p\b|c2c\b)(?:(?:nm|al|hw|ux|nw|bs|lr|sc|ak|ar|dc|fk|rp|rw|sq|sr|sw|sd"
    r"|pl|lg|ld|fl|hk|gs|rj|lk|ab|aw|rl|pd|ci|bl|da)[0-9]{1,3}[a-z0-9]*(?:-[a-z0-9-]+)?"
    r"|[pkc][0-9]{1,3}[a-z]|r[0-9]{1,2}-[a-z0-9]+)\b"
)


NO_AUTO_VOCAB_VARS = ("RESPEAK_NO_AUTO_VOCAB", "AGENTIK_NO_AUTO_VOCAB")


def _auto_vocab_disabled(env=None):
    """Return True when either RESPEAK_NO_AUTO_VOCAB or AGENTIK_NO_AUTO_VOCAB
    is set to a non-empty truthy value (e.g. '1')."""
    env = os.environ if env is None else env
    for var in NO_AUTO_VOCAB_VARS:
        val = (env.get(var) or "").strip().lower()
        if val and val not in ("0", "false", "no"):
            return True
    return False


def discover_vocabulary(doc_path):
    """Walk up from doc_path's directory to the nearest git root looking for
    .agentik/vocabulary.yaml. Returns None for stdin ('-'), when absent, or
    when disabled via RESPEAK_NO_AUTO_VOCAB or AGENTIK_NO_AUTO_VOCAB."""
    if not doc_path or doc_path == "-" or _auto_vocab_disabled():
        return None
    cur = os.path.dirname(os.path.abspath(doc_path))
    while True:
        cand = os.path.join(cur, VOCABULARY_REL)
        if os.path.isfile(cand):
            return cand
        if os.path.exists(os.path.join(cur, ".git")):
            break
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return None


def _check_str_list(val, where):
    if val is None:
        return []
    if not isinstance(val, list) or any(not isinstance(x, str) or not x for x in val):
        raise SetupError(f"{where}: must be a list of non-empty strings")
    return val


def load_vocabulary(path):
    """Load and validate a project vocabulary YAML file."""
    vocab = load_yaml(path)
    if not isinstance(vocab, dict):
        raise SetupError(f"{path}: vocabulary must be a YAML mapping")
    unknown = set(vocab) - {"version", "domain", "rules", "preferred", "retired"}
    if unknown:
        raise SetupError(f"{path}: unknown top-level key(s): {', '.join(sorted(unknown))}")
    rules = vocab.get("rules") or {}
    if not isinstance(rules, dict):
        raise SetupError(f"{path}: rules must be a mapping")
    for bkey in ("no_coined_metaphors", "no_bare_row_codes_to_owner", "remarks_are_not_rules"):
        if bkey in rules and not isinstance(rules[bkey], bool):
            raise SetupError(f"{path}: rules.{bkey} must be true or false")
    row_pat = rules.get("row_code_pattern", DEFAULT_ROW_CODE_PATTERN)
    if not isinstance(row_pat, str) or not row_pat:
        raise SetupError(f"{path}: rules.row_code_pattern must be a non-empty regex")
    try:
        re.compile(row_pat)
    except re.error as exc:
        raise SetupError(f"{path}: rules.row_code_pattern: {exc}")

    entries = []
    preferred = vocab.get("preferred") or []
    if not isinstance(preferred, list):
        raise SetupError(f"{path}: preferred must be a list")
    for i, p in enumerate(preferred):
        if not isinstance(p, dict) or not isinstance(p.get("term"), str) or not p["term"].strip():
            raise SetupError(f"{path}: preferred[{i}] needs a non-empty 'term'")
        term = p["term"].strip()
        instead = _check_str_list(p.get("instead_of"), f"{path}: preferred[{i}].instead_of")
        sev = p.get("severity", "warn")
        if sev not in ("error", "warn"):
            raise SetupError(f"{path}: preferred[{i}].severity must be error or warn")
        excs = list(_check_str_list(p.get("exceptions"), f"{path}: preferred[{i}].exceptions"))
        scopes = _check_str_list(p.get("scopes"), f"{path}: preferred[{i}].scopes")
        cs = bool(p.get("case_sensitive", False))
        flags = re.M if cs else re.I | re.M
        for x in excs:
            try:
                re.compile(x, flags)
            except re.error as exc:
                raise SetupError(f"{path}: preferred[{i}] exception {x!r}: {exc}")
        for bad in instead:
            pat = (r"\b" + re.escape(bad) + r"\b"
                   if re.match(r"^\w", bad) and re.search(r"\w$", bad)
                   else re.escape(bad))
            item_excs = list(excs)
            if (bad in term) if cs else (bad.lower() in term.lower()):
                item_excs.append(r"\b" + re.escape(term) + r"\b")
            entries.append({
                "pattern": pat,
                "label": bad,
                "severity": sev,
                "fix": f"use '{term}'",
                "exceptions": item_excs,
                "scopes": scopes,
                "case_sensitive": cs,
            })

    retired = vocab.get("retired") or []
    if not isinstance(retired, list):
        raise SetupError(f"{path}: retired must be a list")
    for i, r in enumerate(retired):
        if not isinstance(r, dict) or not (r.get("pattern") or r.get("phrase")):
            raise SetupError(f"{path}: retired[{i}] needs 'pattern' or 'phrase'")
        sev = r.get("severity", "error")
        if sev not in ("error", "warn"):
            raise SetupError(f"{path}: retired[{i}].severity must be error or warn")
        excs = _check_str_list(r.get("exceptions"), f"{path}: retired[{i}].exceptions")
        scopes = _check_str_list(r.get("scopes"), f"{path}: retired[{i}].scopes")
        cs = bool(r.get("case_sensitive", False))
        flags = re.M if cs else re.I | re.M
        if r.get("pattern"):
            try:
                re.compile(r["pattern"], flags)
            except re.error as exc:
                raise SetupError(f"{path}: retired[{i}] pattern {r['pattern']!r}: {exc}")
        for x in excs:
            try:
                re.compile(x, flags)
            except re.error as exc:
                raise SetupError(f"{path}: retired[{i}] exception {x!r}: {exc}")
        entry = {
            "severity": sev,
            "fix": r.get("fix") or "",
            "exceptions": excs,
            "scopes": scopes,
            "case_sensitive": cs,
        }
        if r.get("pattern"):
            entry["pattern"] = r["pattern"]
        else:
            entry["phrase"] = r["phrase"]
        entries.append(entry)

    if rules.get("no_bare_row_codes_to_owner"):
        entries.append({
            "pattern": row_pat,
            "label": "bare-row-code",
            "severity": "error",
            "fix": "describe the change in plain words and put any internal row id in backticks",
            "exceptions": [],
            "scopes": [],
            "case_sensitive": True,
        })
    return entries


def _scope_matches(scopes, doc_path) -> bool:
    if not scopes:
        return True
    if not doc_path or doc_path == "-":
        return False
    norm = doc_path.replace(os.sep, "/")
    base = os.path.basename(norm)
    return any(fnmatch.fnmatchcase(norm, s) or fnmatch.fnmatchcase(base, s) for s in scopes)


def corpus_with_vocabulary(corpus, vocab_entries, doc_path):
    if not vocab_entries:
        return corpus
    active = [e for e in vocab_entries if _scope_matches(e.get("scopes"), doc_path)]
    if not active:
        return corpus
    cats = dict(corpus["categories"])
    existing = list((cats.get("project_vocabulary") or {}).get("entries") or [])
    cats["project_vocabulary"] = {"entries": existing + active}
    return dict(corpus, categories=cats)


def validate_corpus(corpus, path, suggest_only=False):
    """Raise SetupError unless the corpus has the shape scan_doc needs. In
    suggestions.yaml (suggest_only) every entry must be `severity: suggest`."""
    cats = corpus.get("categories") if isinstance(corpus, dict) else None
    if not isinstance(cats, dict):
        raise SetupError(f"{path}: corpus has no 'categories' mapping")
    for cat, cdef in cats.items():
        entries = cdef.get("entries") if isinstance(cdef, dict) else None
        if not isinstance(entries, list):
            raise SetupError(f"{path}: category {cat!r} has no 'entries' list")
        for i, e in enumerate(entries):
            if not isinstance(e, dict) or not (e.get("pattern") or e.get("phrase")):
                raise SetupError(f"{path}: {cat}[{i}] needs a 'pattern' or 'phrase'")
            if suggest_only and e.get("severity") != "suggest":
                raise SetupError(f"{path}: {cat}[{i}] severity {e.get('severity')!r}: "
                                 f"{SUGGESTIONS_FILE} holds suggest entries only")
            if e.get("severity") not in ("error", "warn", "suggest", None):
                raise SetupError(f"{path}: {cat}[{i}] severity {e.get('severity')!r} is not error/warn/suggest")
            if e.get("severity") == "suggest" and e.get("tier") == "density":
                raise SetupError(f"{path}: {cat}[{i}] tier: density on a suggest entry; "
                                 "a suggestion is never counted, so it takes no tier")
            if "keep" in e and not (isinstance(e["keep"], str) and len(e["keep"]) <= 120):
                raise SetupError(f"{path}: {cat}[{i}] keep: must be text of at most 120 characters")
            if "case_sensitive" in e and not isinstance(e["case_sensitive"], bool):
                raise SetupError(f"{path}: {cat}[{i}] case_sensitive {e['case_sensitive']!r} is not true/false")
            flags = entry_flags(e)
            for field in ("pattern",):
                if e.get(field):
                    try:
                        re.compile(e[field], flags)
                    except re.error as exc:
                        raise SetupError(f"{path}: {cat}[{i}] {field} {e[field]!r}: {exc}")
            for x in e.get("exceptions") or []:
                try:
                    re.compile(x, flags)
                except re.error as exc:
                    raise SetupError(f"{path}: {cat}[{i}] exception {x!r}: {exc}")


def load_corpus(path, suggestions=None):
    """The corpus at `path`, validated, with its sibling suggestions.yaml
    (or the file `suggestions`, when given) merged in when one exists. A
    category named in both keeps both files' entries."""
    corpus = load_yaml(path)
    validate_corpus(corpus, path)
    sibling = suggestions or os.path.join(os.path.dirname(os.path.abspath(path)), SUGGESTIONS_FILE)
    if os.path.abspath(path) == os.path.abspath(sibling) or not os.path.exists(sibling):
        return corpus
    extra = load_yaml(sibling)
    if not extra:
        return corpus                        # an empty or comment-only file: no suggestions
    validate_corpus(extra, sibling, suggest_only=True)
    return merge_suggestions(corpus, extra)


def merge_suggestions(corpus, extra):
    """`extra`'s categories joined into `corpus`'s, as load_corpus joins a
    sibling suggestions.yaml."""
    cats = corpus["categories"]
    for cat, cdef in extra["categories"].items():
        if cat in cats:
            cats[cat] = dict(cats[cat], entries=list(cats[cat]["entries"]) + list(cdef["entries"]))
        else:
            cats[cat] = cdef
    return corpus


BANNED_FILE = "banned-phrases.yaml"
PACKS_ENV = "RESPEAK_PACKS"


def plugin_root():
    return os.environ.get("CLAUDE_PLUGIN_ROOT") or os.path.dirname(HERE)


def pack_dir(name):
    """A pack's folder: a bare name is a shipped pack, anything else a path."""
    if not isinstance(name, str) or not name.strip():
        raise SetupError(f"pack {name!r} is not a name or a folder")
    name = name.strip()
    if "/" in name or name.startswith("~") or name.startswith("."):
        return os.path.abspath(os.path.expanduser(name))
    return os.path.join(plugin_root(), "corpus", "packs", name)


def join_docs(docs):
    """Join loaded corpus files of one name, in pack order. A category in
    several keeps the first one's place and fields, its entries in pack order;
    a category new to a later pack goes after the category before it there.
    A top-level list is concatenated; another key keeps its first value."""
    out: dict = {}
    names: list[str] = []
    cats: dict = {}
    for doc in docs:
        if not doc:
            continue
        if not isinstance(doc, dict):
            raise SetupError("a pack file's top level is not a mapping")
        for key, val in doc.items():
            if key == "categories":
                out.setdefault("categories", None)
                if not isinstance(val, dict):
                    raise SetupError("a pack file's 'categories' is not a mapping")
                prev = None
                for cat, cdef in val.items():
                    if not isinstance(cdef, dict):
                        raise SetupError(f"category {cat!r} is not a mapping")
                    if cat in cats:
                        have = cats[cat]
                        for k, v in cdef.items():
                            if k == "entries":
                                have["entries"] = list(have.get("entries") or []) + list(v or [])
                            else:
                                have.setdefault(k, v)
                    else:
                        cats[cat] = dict(cdef)
                        names.insert(names.index(prev) + 1 if prev is not None else 0, cat)
                    prev = cat
            elif isinstance(val, list):
                out[key] = list(out.get(key) or []) + val
            else:
                out.setdefault(key, val)
    if "categories" in out:
        out["categories"] = {c: cats[c] for c in names}
    return out


def load_packs(dirs, suggestions=None):
    """The corpus of the packs at `dirs`, in order: their banned-phrases.yaml
    joined, then their suggestions.yaml joined (or the file `suggestions`,
    when given) merged in as load_corpus merges a sibling."""
    owner, banned, sugg = {}, [], []
    for d in dirs:
        if not os.path.isdir(d):
            raise SetupError(f"pack {d}: no such folder")
        for name, into, only in ((BANNED_FILE, banned, False), (SUGGESTIONS_FILE, sugg, True)):
            path = os.path.join(d, name)
            if not os.path.isfile(path):
                continue
            doc = load_yaml(path)
            if not doc:
                continue
            validate_corpus(doc, path, suggest_only=only)
            for cat, cdef in doc["categories"].items():
                for e in cdef["entries"]:
                    ident = (cat, e.get("phrase") or e.get("pattern"))
                    if ident in owner and owner[ident] != d:
                        raise SetupError(f"{cat} {ident[1]!r} is in two packs: {owner[ident]} and {d}")
                    owner[ident] = d
            into.append(doc)
    corpus = join_docs(banned)
    corpus.setdefault("categories", {})
    if suggestions:
        extra = load_yaml(suggestions)
        if extra:
            validate_corpus(extra, suggestions, suggest_only=True)
    else:
        extra = join_docs(sugg)
    if extra and extra.get("categories"):
        merge_suggestions(corpus, extra)
    return corpus


def _str_list(val, where):
    if isinstance(val, str):
        val = [p for p in val.split(",") if p.strip()]
    if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
        raise SetupError(f"{where} must be a list of pack names or folders")
    return val


def selected_packs(packs_opt, config, *, shared_root=None):
    """The pack folders a run reads: --packs, else $RESPEAK_PACKS, else the
    configuration's style.packs, else the plugin's; then style.extra_corpora."""
    style = (config or {}).get("style") if isinstance(config, dict) else None
    style = style if isinstance(style, dict) else {}
    if packs_opt is not None:
        names = _str_list(packs_opt, "--packs")
        if not names:
            raise SetupError("--packs names no pack")
    elif shared_root is None and os.environ.get(PACKS_ENV):
        names = _str_list(os.environ[PACKS_ENV], PACKS_ENV)
        if not names:
            raise SetupError("$%s names no pack" % PACKS_ENV)
    elif "packs" in style:
        names = _str_list(style["packs"] or [], "style.packs")
    else:
        plug = load_yaml(os.path.join(shared_root or plugin_root(), "config", "respeak.config.yaml"))
        pstyle = plug.get("style") if isinstance(plug, dict) else None
        names = _str_list((pstyle or {}).get("packs") or [], "the plugin's style.packs")
    extra = _str_list(style.get("extra_corpora") or [], "style.extra_corpora")
    if not names + extra:
        # A selection of no pack would measure against no rules and pass.
        raise SetupError("the selection names no pack: style.packs and style.extra_corpora are empty")
    if shared_root is not None:
        # Portable reviews cannot depend on personal pack directories or cwd.
        if any(not n.strip() or "/" in n or n.strip().startswith((".", "~")) for n in names + extra):
            raise SetupError("shared review requires shipped pack names")
        return [os.path.join(shared_root, "corpus", "packs", n.strip()) for n in names + extra]
    return [pack_dir(n) for n in names + extra]


def excused(e, exc_res, text, m, bounds=None):
    """Whether one of the entry's exceptions excuses the hit `m`. warn and
    error entries keep the sentence rule: an exception anywhere in the hit's
    sentence excuses it. A suggest entry's exception excuses the hit only
    where its own match overlaps the hit's span (design/41 §2 item 6), so it
    searches only the hit's bounded window (suggest_bounds)."""
    if e.get("severity") != "suggest":
        a, b = sentence_bounds(text, m.start(), m.end(), bounds)
        window = text[a:b]
        return any(r.search(window) for r in exc_res)
    a, b = suggest_bounds(text, m.start(), m.end(), bounds)
    window = text[a:b]
    for r in exc_res:
        for x in r.finditer(window):
            if a + x.start() < m.end() and a + x.end() > m.start():
                return True
    return False


def scan_doc(text: str, corpus, allow_regexes):
    """Return {"error": [...], "warn": [...], "density": [...], "suggest": [...]}
    hit buckets, honoring gate.allow (skip the rule entirely) and the entry's
    own exceptions: (skip a match the exception excuses; see excused()). A
    suggest rule's bucket entry also lists each hit's text and sentence."""
    hits: dict[str, list[dict[str, object]]] = {"error": [], "warn": [], "density": [], "suggest": []}
    bounds = Bounds(text)
    for cat, cdef in corpus["categories"].items():
        for e in cdef["entries"]:
            if allow_regexes and allowed_by_gate(e, allow_regexes):
                continue
            pat = e.get("pattern") or re.escape(e["phrase"])
            flags = entry_flags(e)
            exc_res = [re.compile(x, flags) for x in e.get("exceptions", [])]
            count = 0
            found = []
            for m in re.finditer(pat, text, flags):
                if exc_res and excused(e, exc_res, text, m, bounds):
                    continue
                count += 1
                if e.get("severity") == "suggest":
                    found.append({"text": " ".join(m.group(0).split()),
                                  "sentence": hit_sentence(text, m.start(), m.end(), bounds)})
            if not count:
                continue
            bucket = "density" if e.get("tier") == "density" else e["severity"]
            hit = {
                "category": cat,
                "rule": e.get("label") or e.get("pattern", e.get("phrase")),
                "count": count,
            }
            if cat == "project_vocabulary" and e.get("fix"):
                hit["fix"] = e["fix"]
            if bucket == "suggest":
                hit["fix"] = e.get("fix") or ""
                hit["hits"] = found
            hits[bucket].append(hit)
    return hits


def get_budgets(config):
    budgets = dict(BUDGET_DEFAULTS)
    if config:
        configured = ((config.get("style") or {}).get("budgets") or {})
        for k in BUDGET_DEFAULTS:
            if k in configured:
                budgets[k] = configured[k]
    return budgets


def get_allow(config):
    """gate.allow as compiled regexes; a bad one is a SetupError (a config
    problem), never a verdict."""
    if not config:
        return []
    raw = (config.get("gate") or {}).get("allow") or []
    if not isinstance(raw, list):
        raise SetupError(f"gate.allow must be a list, got {type(raw).__name__}")
    out = []
    for a in raw:
        try:
            out.append(re.compile(str(a)))
        except re.error as exc:
            raise SetupError(f"gate.allow entry {a!r} is not a valid regex: {exc}")
    return out


def check_budgets(result, budgets):
    out = {}
    for key, field in BUDGET_FIELDS.items():
        value, threshold = result[field], budgets[key]
        out[key] = {"value": value, "threshold": threshold,
                    "status": "PASS" if value <= threshold else "FAIL"}
    return out


def read_doc(doc_path):
    """Read a document as UTF-8 ('-' reads stdin, so a caller can gate text it
    holds without writing a temp file); anything else is an unreadable file (a
    SetupError), not a style verdict."""
    try:
        if doc_path == "-":
            return sys.stdin.buffer.read().decode("utf-8")
        with open(doc_path, encoding="utf-8") as f:
            return f.read()
    except UnicodeDecodeError as e:
        raise SetupError(f"{doc_path}: not UTF-8 text ({e})")


def scan_text(text, corpus, allow_regexes, max_sentence_words):
    """Every measured field for one already-stripped text, minus the budget
    verdicts; measure() adds those, and the baseline deltas when asked."""
    hits = scan_doc(text, corpus, allow_regexes)

    sents = list(sentences(text))
    lens = [len(s.split()) for s in sents]
    over = [(length, s) for length, s in zip(lens, sents) if length > max_sentence_words]
    words = len(text.split())
    emdash = len(re.findall(" \u2014 ", text))

    return {
        "words": words,
        "sentences": len(sents),
        "avg_sentence_words": round(sum(lens) / len(lens), 1) if lens else 0,
        "max_sentence_words": max(lens) if lens else 0,
        f"sentences_over_{max_sentence_words}": len(over),
        "em_dashes": emdash,
        "em_dashes_per_1000_words": round(1000 * emdash / words, 1) if words else 0,
        "error_hits": sum(h["count"] for h in hits["error"]),
        "warn_hits": sum(h["count"] for h in hits["warn"]),
        "density_hits": sum(h["count"] for h in hits["density"]),
        "density_per_1000_words": round(1000 * sum(h["count"] for h in hits["density"]) / words, 1) if words else 0,
        "suggest_hits": sum(h["count"] for h in hits["suggest"]),
        "detail": hits,
    }


def apply_baseline(result, baseline_path, corpus, allow_regexes, max_sentence_words):
    """Classify the document's hits against a baseline text. A rule's hits
    beyond the baseline's count for that rule are `introduced`; the rest are
    pre-existing and never trip --fail-on. A failing budget is `worsened`
    only when the measured value rose above the baseline's."""
    base = scan_text(strip_exempt(read_doc(baseline_path)), corpus, allow_regexes, max_sentence_words)
    # A suggest hit never counts, so it never names a baseline count: a suggest
    # entry with a warn entry's category and rule would overwrite it (review 3 F1).
    base_counts = {(h["category"], h["rule"]): h["count"]
                   for sev in ("error", "warn", "density") for h in base["detail"][sev]}
    result["baseline"] = "<stdin>" if baseline_path == "-" else baseline_path
    preexisting = 0
    for sev in ("error", "warn", "density"):
        for h in result["detail"][sev]:
            was = base_counts.get((h["category"], h["rule"]), 0)
            h["baseline"] = was
            h["introduced"] = max(0, h["count"] - was)
            preexisting += min(h["count"], was)
        result[f"introduced_{sev}_hits"] = sum(h["introduced"] for h in result["detail"][sev])
    result["preexisting_hits"] = preexisting
    for key, field in BUDGET_FIELDS.items():
        b = result["budgets"][key]
        b["baseline"] = base[field]
        b["worsened"] = b["status"] == "FAIL" and b["value"] > base[field]
    result["budget_failures_introduced"] = sum(1 for b in result["budgets"].values() if b["worsened"])


def measure(doc_path, corpus, config, max_sentence_words, baseline_path=None, vocab_entries=None,
            *, source=None):
    eff_corpus = corpus_with_vocabulary(corpus, vocab_entries, doc_path)
    text = strip_exempt(read_doc(doc_path) if source is None else source)
    allow_regexes = get_allow(config)
    result = {"doc": "<stdin>" if doc_path == "-" else doc_path}
    result.update(scan_text(text, eff_corpus, allow_regexes, max_sentence_words))
    budgets = get_budgets(config)
    result["budgets"] = check_budgets(result, budgets)
    result["budget_failures"] = sum(1 for b in result["budgets"].values() if b["status"] == "FAIL")
    if baseline_path is not None:
        apply_baseline(result, baseline_path, eff_corpus, allow_regexes, max_sentence_words)
    return result


def result_level(result) -> str:
    """Highest --fail-on severity this result trips: error > warn > none.
    Against a baseline, only introduced hits and worsened budgets count."""
    if "baseline" in result:
        if result["introduced_error_hits"]:
            return "error"
        if (result["introduced_warn_hits"] or result["introduced_density_hits"]
                or result["budget_failures_introduced"]):
            return "warn"
        return "none"
    if result["error_hits"]:
        return "error"
    if result["warn_hits"] or result["density_hits"] or result["budget_failures"]:
        return "warn"
    return "none"


def print_suggestions(result, mode=None):
    """The suggest block: nothing when there is no candidate, else a count, at
    most SUGGEST_LIST_MAX candidates with their sentences, and `and N more`."""
    found = [(h, x) for h in result["detail"].get("suggest") or [] for x in h["hits"]]
    if not found:
        return
    g = term.glyphs_for(mode)
    n = len(found)
    print(f"suggest: {n} candidate{'' if n == 1 else 's'}, never counted (can a plain verb say it?)")
    for h, x in found[:SUGGEST_LIST_MAX]:
        fix = f" {g.transition} {h['fix']}" if h.get("fix") else ""
        print(f"  [{h['category']}] {x['text']}: \"{x['sentence']}\"{fix}")
    if n > SUGGEST_LIST_MAX:
        print(f"  and {n - SUGGEST_LIST_MAX} more")


def print_result(result, max_sentence_words, t=None):
    t = t or respeak_term.make_term()
    over_key = f"sentences_over_{max_sentence_words}"
    header = (
        f"{result['doc']}: {result['words']} words, {result['sentences']} sentences "
        f"(avg {result['avg_sentence_words']}w, max {result['max_sentence_words']}w, "
        f"{result[over_key]} over {max_sentence_words}w)"
    )
    under = [f"em-dashes: {result['em_dashes']} ({result['em_dashes_per_1000_words']}/1000w)"]
    if "baseline" in result:
        under.append(
            f"baseline: {result['preexisting_hits']} pre-existing hit(s) not counted; "
            f"introduced: {result['introduced_error_hits']} error, "
            f"{result['introduced_warn_hits']} warn, {result['introduced_density_hits']} density; "
            f"budgets worsened: {result['budget_failures_introduced']}"
        )

    rows = []
    need_hits = 0
    err_hits = 0
    for sev in ("error", "warn", "density"):
        hits = result["detail"][sev]
        state = "fail" if sev == "error" else "warn"
        for h in sorted(hits, key=lambda x: (-x.get("introduced", x["count"]), -x["count"]))[:12]:
            need_hits += 1
            if sev == "error":
                err_hits += 1
            tag = ""
            if "baseline" in result:
                tag = f"  [new {h['introduced']}, pre-existing {min(h['count'], h['baseline'])}]"
            fix = h["fix"] if h.get("category") == "project_vocabulary" and h.get("fix") else ""
            finding = f"{h['count']} hit{'' if h['count'] == 1 else 's'}{tag}"
            rows.append({
                "state": state,
                "label": f"[{h['category']}] {h['rule']}",
                "finding": finding,
                "fix": fix,
            })

    budget_pass = 0
    budget_fail = 0
    for name, b in result["budgets"].items():
        tag = ""
        if "baseline" in result:
            tag = f" (baseline {b['baseline']}{', worsened' if b['worsened'] else ''})"
        is_pass = b["status"] == "PASS"
        if is_pass:
            budget_pass += 1
        else:
            budget_fail += 1
        rows.append({
            "state": "ok" if is_pass else "warn",
            "label": name,
            "finding": f"{b['value']} (budget {b['threshold']}){tag}",
        })

    if err_hits > 0:
        grade = "unhealthy"
    elif need_hits > 0 or budget_fail > 0:
        grade = "degraded"
    else:
        grade = "healthy"

    g = term.glyphs_for(t.out.mode)
    sep = f" {g.note} "
    need_total = need_hits + budget_fail
    say_parts = []
    if need_total > 0:
        say_parts.append("1 check needs you" if need_total == 1 else f"{need_total} checks need you")
    say_parts.append(f"{budget_pass} pass")

    t.reading(
        header=header,
        grade=grade,
        rows=rows,
        say=sep.join(say_parts),
        under=under,
        all_rows=True,
    )
    print_suggestions(result, mode=t.out.mode)


class _MeasureParser(argparse.ArgumentParser):
    """ArgumentParser that raises SetupError on usage errors for refusal_card rendering."""

    def error(self, message):
        raise SetupError(message)


def _help_text():
    return "\n".join([
        "respeak-measure: measure Markdown documents against the respeak style gates",
        "",
        "usage: respeak-measure <doc.md|-> [doc2.md ...] [options]",
        "",
        "options:",
        "  --packs A,B                 Corpus packs, names or folders (default: style.packs)",
        "  --corpus PATH               One banned phrases YAML file in place of the packs",
        "  --suggestions PATH          A suggestions YAML in place of the packs' joined one",
        "  --config PATH               Resolved respeak config YAML",
        "  --fail-on {none,error,warn} Exit 1 at or above severity (default: none)",
        "  --max-sentence-words N      Sentence word threshold (default: 25)",
        "  --baseline PATH             Classify hits as introduced vs pre-existing",
        "  --vocabulary PATH           Project vocabulary YAML (.agentik/vocabulary.yaml)",
        "  --review shared|effective   Advisory JSON for one file. Use --json and --genre NAME.",
        "  --genre NAME                Reader task or document form, such as a first-use guide",
        "  --audience NAME             Intended readers (default: resolved profile)",
        "  --judgment FILE             Review object completed by an independent evaluator",
        "",
        "advisory review:",
        "  Use one saved file. Shared reads shipped packs and project and folder policy.",
        "  Effective includes personal settings. Keep its output private.",
        "  Give judges the document, brief and shared report. Save just the review object.",
        "  Keep schema and binding. Set evaluator with name, version and method.",
        "  In assessments, rate reader_fit, order, wording and voice separately.",
        "  Each decision (keep or edit) needs reason, confidence (0 to 1), first_line,",
        "  last_line and quote (complete lines, 1-based inclusive, LF, no final LF).",
        "  For edit, supply the smallest change in edit. Omit unreviewed axes.",
        "  For facts or reader_success use passed or failed and add evidence.",
        "  These claims come from the judge. They never change gate results.",
        "",
        "commands:",
        "  version, --version          Print tool version (zero I/O)",
        "  help, --help, -h            Print this help (zero I/O)",
        "  describe --json             Print tool metadata as JSON (zero I/O)",
        "",
        "global:",
        "  --plain                     Emit plain text with zero escapes",
        "  --color                     Force color escapes",
        "  --no-color                  Disable color escapes",
        "  --ascii                     Use 1-column ASCII marks",
        "  --accessible                Screen-reader mode (no live redraw)",
        "  --no-input                  Non-interactive mode",
        "  --json                      Emit clean UTF-8 JSON on stdout",
        "",
        "exit codes:",
        "  0  passed (or --fail-on none)",
        "  1  style gate or budget violation at or above --fail-on",
        "  2  usage error, conflicting flags, or unreadable corpus/config/doc",
    ])


def main(argv=None):
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    flags, rest, err_rc = respeak_term.parse_flags(
        raw_argv, tool_label="respeak-measure", help_cmd="respeak-measure.py --help"
    )
    if err_rc is not None:
        return sys.exit(err_rc)
    t = respeak_term.make_term(flags)

    # Zero-I/O metadata verbs.
    if rest in (["--version"], ["version"]):
        t.verbatim("respeak-measure %s" % respeak_term.manifest_version())
        sys.exit(0)
    if rest == ["describe"]:
        if not flags["json_mode"]:
            sys.exit(respeak_term.refuse(
                t, "respeak-measure", "describe requires --json", fix="respeak-measure.py describe --json"
            ))
        t.json({
            "schema": "agentik.describe/1",
            "ok": True,
            "tool": "respeak-measure",
            "version": respeak_term.manifest_version(),
        })
        sys.exit(0)
    if not rest or rest in (["--help"], ["-h"], ["help"]):
        t.help_page(_help_text(), version=respeak_term.manifest_version(), tool_name="respeak-measure")
        sys.exit(0)

    ap = _MeasureParser(prog="respeak-measure", add_help=False)
    ap.add_argument("docs", nargs="+")
    ap.add_argument("--corpus", default=None)
    ap.add_argument("--packs", default=None)
    ap.add_argument("--suggestions", default=None)
    ap.add_argument("--config", default=None, metavar="PATH",
                    help="the resolved configuration for this document (style.budgets, "
                         "gate.allow). Without it neither applies and a project that has "
                         "tuned them is measured against the defaults instead; write the "
                         "file with `respeak-config.sh resolve --for <file> --launch-dir "
                         "<project> --format yaml --out <path>`")
    ap.add_argument("--fail-on", choices=("none", "error", "warn"), default="none")
    ap.add_argument("--max-sentence-words", type=int, default=25)
    ap.add_argument("--baseline", default=None, metavar="PATH",
                    help="classify hits against this text; only hits beyond its per-rule "
                         "counts (and budgets that got worse) count for --fail-on")
    ap.add_argument("--vocabulary", default=None, metavar="PATH",
                    help="project vocabulary YAML (.agentik/vocabulary.yaml); discovered "
                         "automatically when omitted for a file inside a repository")

    # The report carries corpus rule text (curly quotes, dashes), so a
    # non-UTF-8 stdout must never turn a pass into a crash.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(errors="replace")
            except Exception:  # noqa: BLE001
                pass

    # Every failure that is not a style verdict exits 2, including ones
    # nobody anticipated: respeak-check.sh reads exit 1 as "the document failed
    # the gate", so an uncaught traceback (which CPython exits 1 for) would
    # turn a broken corpus into a blocked file.
    try:
        options = rest[:rest.index("--")] if "--" in rest else rest
        if any(arg.split("=", 1)[0] == "--review" for arg in options):
            import respeak_review
            if not flags["json_mode"]:
                raise SetupError("--review requires --json")
            parser = _MeasureParser(prog="respeak-measure", add_help=False, allow_abbrev=False)
            try:
                report = respeak_review.assess(parser, rest, sys.modules[__name__])
            except ValueError as exc:
                raise SetupError(str(exc)) from exc
            t.json(report)
            return
        args = ap.parse_args(rest)
        config = load_yaml(args.config) if args.config else None
        if config is not None and not isinstance(config, dict):
            raise SetupError(f"{args.config}: top level is not a mapping")
        if args.corpus and args.packs is not None:
            raise SetupError("--corpus and --packs are exclusive")
        if args.corpus:
            corpus = load_corpus(args.corpus, suggestions=args.suggestions)
        else:
            corpus = load_packs(selected_packs(args.packs, config), suggestions=args.suggestions)
        if args.docs.count("-") > 1:
            raise SetupError("'-' (stdin) may be given once")
        if args.baseline is not None:
            if len(args.docs) != 1:
                raise SetupError("--baseline takes exactly one document")
            if args.baseline == "-" and args.docs[0] == "-":
                raise SetupError("'-' (stdin) may be given once")
        vocab_opt = args.vocabulary
        if not vocab_opt and config:
            style_cfg = config.get("style") or {}
            if isinstance(style_cfg, dict) and style_cfg.get("vocabulary"):
                vocab_opt = style_cfg["vocabulary"]
                if not isinstance(vocab_opt, str):
                    raise SetupError("style.vocabulary must be a path string")
        explicit_vocab = load_vocabulary(vocab_opt) if vocab_opt else None
        vocab_cache = {}
        results = []
        for doc in args.docs:
            v_entries = explicit_vocab
            if v_entries is None:
                v_path = discover_vocabulary(doc)
                if v_path:
                    if v_path not in vocab_cache:
                        vocab_cache[v_path] = load_vocabulary(v_path)
                    v_entries = vocab_cache[v_path]
            results.append(measure(doc, corpus, config, args.max_sentence_words,
                                   baseline_path=args.baseline, vocab_entries=v_entries))
        if flags["json_mode"]:
            t.json(results)
        else:
            for i, r in enumerate(results):
                if i:
                    print()
                print_result(r, args.max_sentence_words, t=t)
    except (OSError, UnicodeError, RecursionError, yaml.YAMLError, SetupError) as e:
        respeak_term.refuse(t, "respeak-measure", f"respeak-measure: {e}",
                            fix="respeak-measure.py --help", exit_code=2)
        sys.exit(2)
    except Exception as e:  # noqa: BLE001 - anything unexpected is a setup error, not a verdict
        respeak_term.refuse(t, "respeak-measure", f"respeak-measure: internal error ({type(e).__name__}: {e})",
                            fix="respeak-measure.py --help", exit_code=2)
        sys.exit(2)

    if args.fail_on != "none":
        threshold = FAIL_LEVELS[args.fail_on]
        for r in results:
            if FAIL_LEVELS[result_level(r)] >= threshold:
                sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
