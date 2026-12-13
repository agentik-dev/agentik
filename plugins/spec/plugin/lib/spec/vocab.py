"""The project vocabulary's retired terms, for the precision check of a statement.

`.agentik/vocabulary.yaml` is found from a checkout's top upward, stopping at the folder that
holds `.git`, then in that folder's parent; either of the two environment variables switches
the search off. The file is read in a strict YAML subset (scalars, inline `[a, b]` lists,
indented `- item` lists, and `- key: value` mappings under `preferred` and `retired`) with no
external package. The form, the reader and the match are the ledger tool's, copied in
behaviour; the two tools share no library. A line ends at `\\n`, a trailing `\\r` stripped; a
file with another line end is refused, since the ledger tool would read other lines from it.
"""

import os
import re

__all__ = ["Unreadable", "discover_vocabulary", "load_vocabulary", "vocabulary", "retired",
           "session_codes"]

VOCABULARY_REL = os.path.join(".agentik", "vocabulary.yaml")
NO_AUTO_VOCAB_VARS = ("AGENTIK_NO_AUTO_VOCAB", "RESPEAK_NO_AUTO_VOCAB")
CODE_SPAN = re.compile(r"`[^`\n]+`")
QUOTED_SPAN = re.compile(r'"[^"\n]+"')
ROW_CODE = "bare row code"
DEFAULT_ROW_CODE_PATTERN = (
    r"(?<![vV./-])\b(?!k8s\b|p2p\b|c2c\b)(?:(?:nm|al|hw|ux|nw|bs|lr|sc|ak|ar|dc|fk|rp|rw"
    r"|sq|sr|sw|sd|pl|lg|ld|fl|hk|gs|rj|lk|ab|aw|rl|pd|ci|bl|da)[0-9]{1,3}[a-z0-9]*"
    r"(?:-[a-z0-9-]+)?|[pkc][0-9]{1,3}[a-z]|r[0-9]{1,2}-[a-z0-9]+)\b"
)


# The characters on which `str.splitlines` ends a line, but `\n` and the `\r` of `\r\n`.
OTHER_LINE_ENDS = re.compile("\r(?!\n)|[\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]")


class Unreadable(ValueError):
    """A vocabulary file that is not UTF-8, whose lines end in other than LF or CRLF, or whose
    pattern is no regular expression."""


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


def _item_key(item, stripped):
    """(key, list key or None) after a `key: value` line set into `item`; None where the line
    holds no `:`."""
    k, sep, v = stripped.partition(":")
    if not sep:
        return None
    k, v = k.strip(), v.strip()
    inl = _parse_inline_list(v)
    if inl is not None:
        item[k] = inl
        return k, None
    if not v or v.startswith("#"):
        item[k] = []
        return k, k
    item[k] = _unquote(v)
    return k, None


def parse_vocab_yaml(text):
    """The subset's `{rules, preferred, retired}` of `text`; a line is read up to `\\n`
    alone, and a line the subset does not hold is passed over."""
    data = {"rules": {}, "preferred": [], "retired": []}
    section = None
    cur_item = None
    cur_list_key = None
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        raw = lines[i].rstrip("\r")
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
            rest = rest.strip()
            if rest in (">-", ">", "|", "|-"):
                while i < len(lines):
                    nxt = lines[i].rstrip("\r")
                    if nxt.strip() and (len(nxt) - len(nxt.lstrip(" "))) == 0:
                        break
                    i += 1
                section = None
                continue
            section = key.strip() if not rest or rest.startswith("#") else None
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
                set_key = _item_key(cur_item, stripped[2:].strip())
                cur_list_key = set_key[1] if set_key else None
                continue
            if cur_item is not None and stripped.startswith("- ") and cur_list_key:
                val = _unquote(stripped[2:])
                if val is not None:
                    cur_item.setdefault(cur_list_key, []).append(str(val))
                continue
            if cur_item is not None and not stripped.startswith("- "):
                set_key = _item_key(cur_item, stripped)
                if set_key:
                    cur_list_key = set_key[1]
    return data


def _auto_vocab_disabled(env=None):
    """True where either variable of NO_AUTO_VOCAB_VARS holds a value other than empty, `0`,
    `false` or `no`."""
    env = os.environ if env is None else env
    for var in NO_AUTO_VOCAB_VARS:
        val = (env.get(var) or "").strip().lower()
        if val and val not in ("0", "false", "no"):
            return True
    return False


def discover_vocabulary(folder, env=None):
    """The path of `.agentik/vocabulary.yaml` at or above `folder`, the search stopping at
    the folder that holds `.git`, then trying that folder's parent; None where there is none
    or the search is switched off."""
    if not folder or _auto_vocab_disabled(env):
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


def _compile(pattern, flags, path):
    try:
        return re.compile(pattern, flags)
    except (re.error, TypeError) as exc:
        raise Unreadable("%s: the pattern %r is no regular expression (%s)"
                         % (path, pattern, exc))


def load_vocabulary(path):
    """[(pattern, label, fix, exceptions)] of the error-severity rules of the file at
    `path`; [] where it cannot be opened. Unreadable where it is not UTF-8, where its text
    holds a line end other than LF or CRLF (a lone CR, VT, FF, FS, GS, RS, NEL, U+2028 or
    U+2029, on which the ledger tool's reader ends a line and this one does not), or where a
    pattern does not compile."""
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return []
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Unreadable("%s: the file is not UTF-8" % path)
    if OTHER_LINE_ENDS.search(text):
        raise Unreadable("%s: the file's lines must end in LF or CRLF" % path)
    raw = parse_vocab_yaml(text)
    compiled = []
    for p in raw.get("preferred") or []:
        term = str(p.get("term") or "").strip()
        if not term or p.get("severity", "warn") != "error":
            continue
        flags = 0 if p.get("case_sensitive") else re.I
        excs = [_compile(x, flags, path) for x in (p.get("exceptions") or [])]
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
        excs = [_compile(x, flags, path) for x in (r.get("exceptions") or [])]
        label = str(r.get("phrase") or r.get("pattern"))
        fix = str(r.get("fix") or "retired by project vocabulary")
        compiled.append((_compile(pat_str, flags, path), label, fix, excs))
    rules = raw.get("rules") or {}
    if rules.get("no_bare_row_codes_to_owner") is True:
        row_pat = str(rules.get("row_code_pattern") or DEFAULT_ROW_CODE_PATTERN)
        compiled.append((_compile(row_pat, 0, path), ROW_CODE,
                         "describe the change in plain words and wrap any row id in backticks",
                         []))
    return compiled


def vocabulary(top, env=None):
    """(rules that refuse, rules that only warn) of the vocabulary file found from `top`:
    the session-code rule warns and never refuses; ([], []) where no file is found."""
    found = discover_vocabulary(top, env)
    rules = load_vocabulary(found) if found else []
    return ([r for r in rules if r[1] != ROW_CODE], [r for r in rules if r[1] == ROW_CODE])


def _sentence_around(text, start, end):
    left = max(text.rfind(".", 0, start), text.rfind("!", 0, start), text.rfind("?", 0, start))
    rights = [pos for ch in (".", "!", "?") for pos in (text.find(ch, end),) if pos != -1]
    right = min(rights) + 1 if rights else len(text)
    return text[left + 1:right]


def retired(bare, rules):
    """(term, fix) of each match of `rules` in `bare`, a statement's sentence with its code
    spans and quoted text set aside; an exception that matches the sentence around a match
    clears it."""
    found = []
    for pattern, _label, fix, exceptions in rules:
        for match in pattern.finditer(bare):
            if exceptions:
                window = _sentence_around(bare, match.start(), match.end())
                if any(exception.search(window) for exception in exceptions):
                    continue
            found.append((match.group(0), fix))
    return found


def session_codes(text, codes):
    """`session code X unexpanded` for each match of the warning rules `codes` in `text`,
    code spans and quoted text set aside."""
    bare = QUOTED_SPAN.sub(" ", CODE_SPAN.sub(" ", text or ""))
    return ["session code %s unexpanded" % m.group(0)
            for pattern, _label, _fix, _exceptions in codes for m in pattern.finditer(bare)]
