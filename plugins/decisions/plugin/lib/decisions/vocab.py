"""Stdlib-only project vocabulary check for `new` (design/44 section 5.2).

Reads `.agentik/vocabulary.yaml` at or above a ledger's git top using the strict YAML
subset (scalars, inline `[a, b]` lists, indented `- item` lists, and `- key: value`
mappings under `preferred` and `retired`), with no external package, so the Python 3.9
stdlib floor holds.
"""

import os
import re

from .common import Refusal

__all__ = ["check_new_question", "discover_vocabulary", "load_vocabulary"]

VOCABULARY_REL = os.path.join(".agentik", "vocabulary.yaml")
NO_AUTO_VOCAB_VARS = ("AGENTIK_NO_AUTO_VOCAB", "RESPEAK_NO_AUTO_VOCAB")
CODE_SPAN = re.compile(r"`[^`\n]+`")
QUOTED_SPAN = re.compile(r'"[^"\n]+"')
# s4a r1 N1: a code span as Markdown pairs it: a run of backticks opens it and the next run
# of the same length closes it, whatever stands beside or inside it; a run with no closer
# is text
MARKDOWN_CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)", re.DOTALL)
# s4a R2: a double-quoted span that opens and closes in order: its mark opens with no word
# character before it and no blank after it, and closes with no blank before it and no word
# character after it, so a closing mark then an opening mark is no span; s4d R1: a span may
# cross one line end, as Markdown joins it, and never a blank line
IN_ORDER_QUOTE = re.compile(r'(?<!\w)"(?=[^\s"])[^"\r\n]*(?:(?:\r\n|\r|\n)[^"\r\n]*)?'
                            r'(?<=[^\s"])"(?!\w)')
# s4d R1: a typographic double-quoted span, from an opening mark to the next closing mark,
# which may cross one line end too; review r1 N3: its marks keep the in-order rule of the
# straight marks, so `x \u201c MUST \u201d y` and `x\u201cMUST\u201dy` are no span
TYPOGRAPHIC_QUOTE = re.compile("(?<!\\w)\u201c(?=[^\\s\u201c\u201d])[^\u201c\u201d\r\n]*"
                               "(?:(?:\r\n|\r|\n)[^\u201c\u201d\r\n]*)?"
                               "(?<=[^\\s\u201c\u201d])\u201d(?!\\w)")


def in_order_aside(text):
    """`text` with each code span as Markdown pairs it, then each double-quoted span that
    opens and closes in order, straight or typographic, one space (s4a R2, r1 N1, s4d R1)."""
    bare = IN_ORDER_QUOTE.sub(" ", MARKDOWN_CODE_SPAN.sub(" ", text))
    return TYPOGRAPHIC_QUOTE.sub(" ", bare)


DEFAULT_ROW_CODE_PATTERN = (
    r"(?<![vV./-])\b(?!k8s\b|p2p\b|c2c\b)(?:(?:nm|al|hw|ux|nw|bs|lr|sc|ak|ar|dc|fk|rp|rw"
    r"|sq|sr|sw|sd|pl|lg|ld|fl|hk|gs|rj|lk|ab|aw|rl|pd|ci|bl|da)[0-9]{1,3}[a-z0-9]*"
    r"(?:-[a-z0-9-]+)?|[pkc][0-9]{1,3}[a-z]|r[0-9]{1,2}-[a-z0-9]+)\b"
)


def _unquote(raw):
    s = raw.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        inner = s[1:-1]
        if s[0] == "'":
            return inner.replace("''", "'")
        return inner.replace('\\"', '"').replace("\\\\", "\\")
    if " #" in s:
        s = s.split(" #", 1)[0].rstrip()
    if s in ("true", "True"):
        return True
    if s in ("false", "False"):
        return False
    if s in ("null", "~", ""):
        return None
    return s


def _parse_inline_list(raw):
    s = raw.strip()
    if not (s.startswith("[") and s.endswith("]")):
        return None
    body = s[1:-1].strip()
    if not body:
        return []
    out, cur, quote = [], [], None
    for ch in body:
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
            cur.append(ch)
        elif ch == ",":
            val = _unquote("".join(cur))
            if val is not None and val != "":
                out.append(str(val))
            cur = []
        else:
            cur.append(ch)
    if cur:
        val = _unquote("".join(cur))
        if val is not None and val != "":
            out.append(str(val))
    return out


def parse_vocab_yaml(text):
    """Parse the vocabulary strict-YAML subset into `{rules, preferred, retired}`."""
    data = {"rules": {}, "preferred": [], "retired": []}
    section = None
    cur_item = None
    cur_list_key = None
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()
        i += 1
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if indent == 0:
            cur_item = None
            cur_list_key = None
            key, sep, rest = stripped.partition(":")
            if not sep:
                continue
            key = key.strip()
            rest = rest.strip()
            if rest in (">-", ">", "|", "|-"):
                while i < len(lines):
                    nxt = lines[i]
                    if nxt.strip() and (len(nxt) - len(nxt.lstrip(" "))) == 0:
                        break
                    i += 1
                section = None
                continue
            if not rest or rest.startswith("#"):
                section = key
            else:
                section = None
            continue
        if section == "rules" and indent >= 2 and not stripped.startswith("- "):
            k, sep, v = stripped.partition(":")
            if sep:
                data["rules"][k.strip()] = _unquote(v)
            continue
        if section in ("preferred", "retired"):
            if stripped.startswith("- ") and indent <= 4:
                cur_item = {}
                data[section].append(cur_item)
                cur_list_key = None
                after = stripped[2:].strip()
                k, sep, v = after.partition(":")
                if sep:
                    k, v = k.strip(), v.strip()
                    inl = _parse_inline_list(v)
                    if inl is not None:
                        cur_item[k] = inl
                    elif not v or v.startswith("#"):
                        cur_item[k] = []
                        cur_list_key = k
                    else:
                        cur_item[k] = _unquote(v)
                continue
            if cur_item is not None and stripped.startswith("- ") and cur_list_key:
                val = _unquote(stripped[2:])
                if val is not None:
                    cur_item.setdefault(cur_list_key, []).append(str(val))
                continue
            if cur_item is not None and not stripped.startswith("- "):
                k, sep, v = stripped.partition(":")
                if sep:
                    k, v = k.strip(), v.strip()
                    inl = _parse_inline_list(v)
                    if inl is not None:
                        cur_item[k] = inl
                        cur_list_key = None
                    elif not v or v.startswith("#"):
                        cur_item[k] = []
                        cur_list_key = k
                    else:
                        cur_item[k] = _unquote(v)
                        cur_list_key = None
    return data


def _auto_vocab_disabled(env=None):
    """Return True when either AGENTIK_NO_AUTO_VOCAB or RESPEAK_NO_AUTO_VOCAB
    is set to a non-empty truthy value (e.g. '1')."""
    env = os.environ if env is None else env
    for var in NO_AUTO_VOCAB_VARS:
        val = (env.get(var) or "").strip().lower()
        if val and val not in ("0", "false", "no"):
            return True
    return False


def discover_vocabulary(folder):
    """Find `.agentik/vocabulary.yaml` at or above `folder`, stopping at `.git` (plus one
    parent tree directory if `.agentik/vocabulary.yaml` sits at the tree level)."""
    if not folder or _auto_vocab_disabled():
        return None
    cur = os.path.abspath(folder)
    while True:
        cand = os.path.join(cur, VOCABULARY_REL)
        if os.path.isfile(cand):
            return cand
        if os.path.exists(os.path.join(cur, ".git")):
            parent_cand = os.path.join(os.path.dirname(cur), VOCABULARY_REL)
            if os.path.isfile(parent_cand):
                return parent_cand
            break
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return None


def load_vocabulary(path):
    """Compile error-severity vocabulary rules from `path`."""
    try:
        with open(path, encoding="utf-8") as fh:
            raw = parse_vocab_yaml(fh.read())
    except OSError:
        return []
    compiled = []
    for p in raw.get("preferred") or []:
        term = str(p.get("term") or "").strip()
        if not term or p.get("severity", "warn") != "error":
            continue
        flags = 0 if p.get("case_sensitive") else re.I
        excs = [re.compile(x, flags) for x in (p.get("exceptions") or [])]
        for bad in p.get("instead_of") or []:
            pat = (r"\b" + re.escape(bad) + r"\b"
                   if re.match(r"^\w", bad) and re.search(r"\w$", bad)
                   else re.escape(bad))
            item_excs = list(excs)
            if bad.lower() in term.lower():
                item_excs.append(re.compile(r"\b" + re.escape(term) + r"\b", flags))
            compiled.append((re.compile(pat, flags), bad, "use %r" % term, item_excs))
    for r in raw.get("retired") or []:
        if r.get("severity", "error") != "error" or r.get("scopes"):
            continue
        flags = 0 if r.get("case_sensitive") else re.I
        pat_str = r.get("pattern") or (r"\b" + re.escape(str(r.get("phrase") or "")) + r"\b")
        if not pat_str or pat_str == r"\b\b":
            continue
        excs = [re.compile(x, flags) for x in (r.get("exceptions") or [])]
        label = str(r.get("phrase") or r.get("pattern"))
        fix = str(r.get("fix") or "retired by project vocabulary")
        compiled.append((re.compile(pat_str, flags), label, fix, excs))
    rules = raw.get("rules") or {}
    if rules.get("no_bare_row_codes_to_owner") is True:
        row_pat = str(rules.get("row_code_pattern") or DEFAULT_ROW_CODE_PATTERN)
        compiled.append((
            re.compile(row_pat),
            "bare row code",
            "describe the change in plain words and wrap any row id in backticks",
            [],
        ))
    return compiled


def _sentence_around(text, start, end):
    left = max(text.rfind(".", 0, start), text.rfind("!", 0, start), text.rfind("?", 0, start))
    rights = [pos for ch in (".", "!", "?") for pos in (text.find(ch, end),) if pos != -1]
    right = min(rights) + 1 if rights else len(text)
    return text[left + 1:right]


def _scan_text(part_name, text, rules):
    cleaned = QUOTED_SPAN.sub(" ", CODE_SPAN.sub(" ", text or ""))
    for rx, _label, fix, excs in rules:
        for m in rx.finditer(cleaned):
            if excs:
                window = _sentence_around(cleaned, m.start(), m.end())
                if any(ex.search(window) for ex in excs):
                    continue
            raise Refusal("new: %s holds %r (%s); nothing written"
                          % (part_name, m.group(0), fix))


def check_new_question(folder, title, parts, options):
    vpath = discover_vocabulary(folder)
    if not vpath:
        return
    rules = load_vocabulary(vpath)
    if not rules:
        return
    _scan_text("--title", title, rules)
    for key in ("stands", "choice", "recommend"):
        _scan_text("--%s" % key, parts.get(key, ""), rules)
    for label, effect in options:
        _scan_text("--option", "%s: %s" % (label, effect), rules)
