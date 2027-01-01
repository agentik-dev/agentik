"""The strict YAML subset the config files are written in (D12).

The tool is stdlib, so it cannot import PyYAML; it reads the subset and refuses
everything outside it by name rather than guessing:

  accepted  mappings nested by indentation; scalars (null, booleans, integers,
            floats, quoted and bare strings); flat lists (`- x` and `[a, b]`);
            `{k: v}` flow mappings one level deep; `#` comments
  refused   anchors and aliases, tags, multi-line scalars, nested lists, tabs,
            duplicate keys, documents markers

`dump` writes the same subset back, keys in the order given, so the `.yaml`
twin of a resolved file is as deterministic as its JSON.
"""

from __future__ import annotations

import json
import math
import re

try:
    from agentik_core import repo_config as _repo_config
except ImportError:
    _repo_config = None


class YAMLSubsetError(ValueError):
    def __init__(self, line: int, reason: str):
        super().__init__(f"line {line}: {reason}")
        self.line = line
        self.reason = reason


_KEY = re.compile(r"^([A-Za-z0-9_][A-Za-z0-9_.-]*)\s*:(?:\s+(.*))?$")
_INT = re.compile(r"^[-+]?[0-9]+$")
_FLOAT = re.compile(r"^[-+]?(?:[0-9]+\.[0-9]*|\.[0-9]+)(?:[eE][-+]?[0-9]+)?$")
_BARE_REFUSED = ("&", "*", "!", "|", ">", "%", "@", "`")
_NOT_FINITE = object()


def _number(tok: str):
    """The one number test `dump` and the fallback reader share, the reader's rule for a plain
    token (`repo_config.scalar`; the two patterns are pinned to it by a test): the `int` where
    `_INT` matches the whole token, the `float` where `_FLOAT` does and the value is finite, and
    None for a string. `_NOT_FINITE` marks a token that spells a number that is not finite
    (`.5e999`, `1e999`, `inf`, `NaN`): it is read as no number, and `dump` quotes it. A token
    holding `_` is never a number, though Python's `int` and `float` accept `1_000`."""
    if "_" in tok:
        return None
    if _INT.fullmatch(tok):
        return int(tok)
    try:
        f = float(tok)
    except ValueError:
        return None
    if not math.isfinite(f):
        return _NOT_FINITE
    return f if _FLOAT.fullmatch(tok) else None


def _unquoted(text: str, ln: int | None = None, flow: bool = False):
    """Yield positions outside quoted spans, leaving the scalar escapes intact.

    A quote opens a span only where a scalar starts: at the line's start, after `- ` there, after
    `: `, and in a flow collection (`flow`: `text` is the inside of one) after its bracket or a
    comma. In the middle of a plain scalar it is a character, as in `it's`."""
    quote = None
    start = True
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            if (quote == '"' and ch == "\\") or (quote == "'" and text.startswith("''", i)):
                i += 2
                continue
            if ch == quote:
                quote = None
        elif start and ch in "\"'":
            quote, start = ch, False
        else:
            yield i, ch
            if ch in "-:" and text[i + 1:i + 2] in ("", " ", "\t"):
                start = start or ch == ":"
            elif start and ch in "[{":
                flow = True
            elif ch == ",":
                start = flow
            elif ch not in " \t":
                start = False
        i += 1
    if quote and ln is not None:
        raise YAMLSubsetError(ln, "unterminated quote")


def _strip_comment(text: str) -> str:
    """Drop a comment outside quotes preceded by space."""
    for i, ch in _unquoted(text):
        if ch == "#" and (i == 0 or text[i - 1] in " \t"):
            return text[:i].rstrip()
    return text.rstrip()


def _split_flow(body: str, ln: int) -> list[str]:
    """Split `a, b, "c, d"` at top-level commas; refuse nesting."""
    parts: list[str] = []
    start = 0
    for i, ch in _unquoted(body, ln, flow=True):
        if ch in "[]{}":
            raise YAMLSubsetError(ln, "nested flow collection")
        elif ch == ",":
            item = body[start:i].strip()
            if not item:
                raise YAMLSubsetError(ln, "empty flow item")
            parts.append(item)
            start = i + 1
    tail = body[start:].strip()
    if tail:
        parts.append(tail)
    elif parts:
        raise YAMLSubsetError(ln, "empty flow item")
    return parts


def _scalar(tok: str, ln: int):
    if tok == "":
        return None
    if tok[0] in "\"'":
        q = tok[0]
        if len(tok) < 2 or tok[-1] != q:
            raise YAMLSubsetError(ln, "unterminated quote")
        inner = tok[1:-1]
        if q == '"':
            try:
                return json.loads(tok)
            except json.JSONDecodeError:
                raise YAMLSubsetError(ln, "bad double-quoted string") from None
        return inner.replace("''", "'")
    if tok[0] in _BARE_REFUSED:
        what = {"&": "anchor", "*": "alias", "!": "tag", "|": "multi-line scalar",
                ">": "multi-line scalar"}.get(tok[0], "reserved indicator")
        raise YAMLSubsetError(ln, what)
    if tok.startswith("- ") or tok == "-":
        raise YAMLSubsetError(ln, "nested list")
    if tok in ("null", "~", "Null", "NULL"):
        return None
    if tok in ("true", "True", "TRUE"):
        return True
    if tok in ("false", "False", "FALSE"):
        return False
    number = _number(tok)
    if number is not None and number is not _NOT_FINITE:
        return number
    if ": " in tok or tok.endswith(":"):
        raise YAMLSubsetError(ln, "mapping inside a scalar")
    return tok


def _value(tok: str, ln: int):
    """An inline value: a flow list, a flow mapping, or a scalar."""
    if tok.startswith("["):
        if not tok.endswith("]"):
            raise YAMLSubsetError(ln, "unterminated flow list")
        return [_scalar(p, ln) for p in _split_flow(tok[1:-1], ln)]
    if tok.startswith("{"):
        if not tok.endswith("}"):
            raise YAMLSubsetError(ln, "unterminated flow mapping")
        out: dict = {}
        for p in _split_flow(tok[1:-1], ln):
            m = _KEY.match(p)
            if not m:
                raise YAMLSubsetError(ln, f"bad flow mapping item {p!r}")
            if m.group(1) in out:
                raise YAMLSubsetError(ln, f"duplicate key {m.group(1)!r}")
            out[m.group(1)] = _scalar((m.group(2) or "").strip(), ln)
        return out
    return _scalar(tok, ln)


def _load_fallback(text: str) -> dict:
    """Minimal fallback used only when a stripped package copy lacks `_vendor/agentik_core`."""
    lines: list[tuple[int, int, str]] = []
    for ln, raw in enumerate(text.splitlines(), 1):
        if "\t" in raw[: len(raw) - len(raw.lstrip(" \t"))] or (
                "\t" in raw and not raw.strip().startswith("#")):
            raise YAMLSubsetError(ln, "tab")
        body = _strip_comment(raw)
        if not body.strip():
            continue
        if body.strip() in ("---", "...") or body.startswith("%"):
            raise YAMLSubsetError(ln, "document marker")
        lines.append((ln, len(body) - len(body.lstrip(" ")), body.strip()))
    pos = 0

    def block(indent: int):
        return seq(indent) if lines[pos][2].startswith("- ") or lines[pos][2] == "-" else mapping(indent)

    def seq(indent: int) -> list:
        nonlocal pos
        out = []
        while pos < len(lines):
            ln, ind, body = lines[pos]
            if ind < indent or not (body.startswith("- ") or body == "-"):
                break
            if ind > indent:
                raise YAMLSubsetError(ln, "bad indentation")
            item = body[2:].strip() if body != "-" else ""
            out.append(_value(item, ln) if item.startswith("{") else _scalar(item, ln))
            pos += 1
        return out

    def mapping(indent: int) -> dict:
        nonlocal pos
        out: dict = {}
        while pos < len(lines):
            ln, ind, body = lines[pos]
            if ind < indent:
                break
            if ind > indent:
                raise YAMLSubsetError(ln, "bad indentation")
            m = _KEY.match(body)
            if not m:
                raise YAMLSubsetError(ln, f"not a `key: value` line: {body!r}")
            key, rest = m.group(1), (m.group(2) or "").strip()
            if key in out:
                raise YAMLSubsetError(ln, f"duplicate key {key!r}")
            pos += 1
            if rest:
                out[key] = _value(rest, ln)
            elif pos < len(lines) and lines[pos][1] > indent:
                out[key] = block(lines[pos][1])
            elif pos < len(lines) and lines[pos][1] == indent and lines[pos][2].startswith("- "):
                out[key] = seq(indent)
            else:
                out[key] = None
        return out

    if not lines:
        return {}
    if lines[0][1] != 0:
        raise YAMLSubsetError(lines[0][0], "bad indentation")
    if lines[0][2].startswith("- "):
        raise YAMLSubsetError(lines[0][0], "top level must be a mapping")
    result = mapping(0)
    if pos < len(lines):
        raise YAMLSubsetError(lines[pos][0], "bad indentation")
    return result


def load(text: str) -> dict:
    """Parse the subset by delegating to `agentik_core.repo_config.load`; the top level is
    always a mapping ({} when empty)."""
    rc_mod = _repo_config
    if rc_mod is None:
        try:
            from agentik_core import repo_config as rc_mod
        except ImportError:
            return _load_fallback(text)

    try:
        doc, _where = rc_mod.load(
            text, "<yaml>", allow_flow=True, allow_block_list_mappings=True
        )
    except rc_mod.RepoConfigError as e:
        raise YAMLSubsetError(e.line if e.line is not None else 1, e.reason) from None
    return doc


# --- dump ---------------------------------------------------------------------

# `\Z`, not `$`: `$` also matches before a final line feed, which would leave it raw (R11).
_PLAIN = re.compile(r"^[A-Za-z_./][A-Za-z0-9_./@+-]*\Z")
_CONTROL = getattr(_repo_config, "_CONTROL", None) or re.compile(
    "[\\x00-\\x1f\\x7f-\\x9f\\u2028\\u2029]")
_RESERVED = {"null","~", "true", "false", "yes", "no", "on", "off",
             "Null", "NULL", "True", "TRUE", "False", "FALSE"}


def _dump_scalar(v) -> str:
    if v is None:
        return "null"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, float) and math.isfinite(v):
        # `repr`, with `.0` before an exponent that has no `.` (`1e+20` is written `1.0e+20`),
        # so the text is a `_FLOAT` form and a finite float comes back a float, sign and all.
        text = repr(float(v))
        return text if _FLOAT.fullmatch(text) else text.replace("e", ".0e", 1)
    if isinstance(v, (int, float)):
        return json.dumps(v)
    s = str(v)
    if _PLAIN.match(s) and s not in _RESERVED and _number(s) is None:
        return s
    # A string is quoted where the reader would convert it (a null or boolean spelling, an
    # `_INT` or `_FLOAT` form such as `.5`, or a number that is not finite), so `load(dump(x))`
    # gives back the string. Each character `load` refuses raw (`repo_config._CONTROL`: C0,
    # DEL, C1, U+2028, U+2029) is written as a `\uXXXX` escape, so `load(dump(x)) == x` holds
    # for every string (the fix row's R4).
    return _CONTROL.sub(lambda m: "\\u%04x" % ord(m.group()), json.dumps(s, ensure_ascii=False))


def dump(obj: dict) -> str:
    """Block-style, keys in the order given; lists of scalars only."""
    out: list[str] = []

    def emit(d: dict, indent: int) -> None:
        pad = " " * indent
        for k, v in d.items():
            if isinstance(v, dict):
                if not v:
                    out.append(f"{pad}{k}: {{}}")
                else:
                    out.append(f"{pad}{k}:")
                    emit(v, indent + 2)
            elif isinstance(v, (list, tuple)) and any(isinstance(x, dict) for x in v):
                out.append(f"{pad}{k}:")
                for x in v:
                    if not isinstance(x, dict) or any(
                            isinstance(y, (dict, list, tuple)) for y in x.values()):
                        raise ValueError("a key (withheld): list items must be flat mappings")
                    out.append(f"{pad}  - {{" + ", ".join(
                        f"{a}: {_dump_scalar(b)}" for a, b in x.items()) + "}")
            elif isinstance(v, (list, tuple)):
                if any(isinstance(x, (list, tuple)) for x in v):
                    # ss4 R3: a key is a layer file's or the overlay's text, and every
                    # caller dumps a resolved config, so no caller is given the name
                    raise ValueError("a key (withheld): only flat lists are in the subset")
                out.append(f"{pad}{k}: [" + ", ".join(_dump_scalar(x) for x in v) + "]")
            else:
                out.append(f"{pad}{k}: {_dump_scalar(v)}")

    emit(obj, 0)
    return "\n".join(out) + "\n"
