"""The one strict reader of a repository's `.claude/agentik/config.yaml` (`agentik.repo/1`).

    python3 -I -m agentik_core.repo_config <top>

prints the checkout's reading as strict JSON and exits 0, or prints `<path>:<line>: <reason>` on
stderr and exits 2. The file is found by case-exact directory entries under the top's real
path, spelled in the disk's case, and an entry whose real path leaves the top is refused
before anything at its target is listed. It is block YAML alone:

  accepted  block mappings by indentation; scalars (null, booleans, integers, floats, plain
            and quoted strings); block lists of scalars (`- x`); `#` comments
  refused   a `{` or `[` flow value, a plain scalar opening with `]`, `}` or `,`, a tab, a
            control character (C0, DEL or C1) or a line separator (U+2028, U+2029) anywhere,
            a comment included, an anchor, alias or tag, a multi-line scalar, a document
            marker or directive, a duplicate key, an unknown key, nesting deeper than 64
            block levels, an integer of more than 4,000 digits, a float that is not finite

The known top-level keys are `schema`, `role`, `edit_gates`, `structural`, `targets` (under
`role: product` alone), `content` (under `role: content` alone), the tool sections `session`,
`respeak`, `relay`, `gate`, `tiers` and `suite`, whose inner keys are their tools' and are not
judged here, and `agents`, which is: it holds `provider`, the name of a provider the user's own
file declares, and `types`, a block mapping of a job type to such a name, and no other key, so a
repository names a provider and never declares one. Standard library only; the reader writes nothing and reads no environment variable.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import stat
import sys
from typing import Any, Dict, List, Optional, Tuple

SCHEMA = "agentik.repo/1"
ROLES = ("product", "managed", "content")
SECTIONS = ("session", "respeak", "relay", "gate", "tiers", "suite", "agents")
KNOWN = ("schema", "role", "edit_gates", "structural") + SECTIONS
AGENTS_KEYS = ("provider", "types")
CONTENT_KEYS = ("protect_design", "allow_write", "check_timeout_sec")
CONTENT_TIMEOUT_MIN = 5
CONTENT_TIMEOUT_MAX = 600
CONTENT_TIMEOUT_DEFAULT = 120
PARTS = (".claude", "agentik", "config.yaml")
MAX_DEPTH = 64          # block levels, the top mapping counted as 1: the reader recurses per level
MAX_DIGITS = 4000       # an integer's digits: under 3.11's default int conversion limit of 4,300

_KEY = re.compile(r"^([A-Za-z0-9_][A-Za-z0-9_.-]*) *:(?: +(.*))?$")
_INT = re.compile(r"^[-+]?[0-9]+$")
_FLOAT = re.compile(r"^[-+]?(?:[0-9]+\.[0-9]*|\.[0-9]+)(?:[eE][-+]?[0-9]+)?$")
_INDICATOR = {"{": "a flow value (`{`): write it as a block mapping",
              "[": "a flow value (`[`): write it as a block list",
              "&": "an anchor", "*": "an alias", "!": "a tag",
              "|": "a multi-line scalar", ">": "a multi-line scalar",
              "%": "a reserved indicator (`%`)", "@": "a reserved indicator (`@`)",
              "`": "a reserved indicator (a backquote)", "?": "a complex key",
              "]": "a flow indicator (`]`) opening a plain scalar: quote the string",
              "}": "a flow indicator (`}`) opening a plain scalar: quote the string",
              ",": "a flow indicator (`,`) opening a plain scalar: quote the string"}
# Every character another reader may take as a line break or that YAML does not print: C0
# but the tab (refused on its own) and the newline (split on), DEL, C1 (NEL among them), and
# U+2028 and U+2029, so no comment can hide a line from this reader that another one reads.
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")

KeyPath = Tuple[Any, ...]


class RepoConfigError(ValueError):
    """A refusal: the file, its line (None where no line is at fault) and the reason."""

    def __init__(self, path: str, line: Optional[int], reason: str):
        self.path, self.line, self.reason = path, line, reason
        where = f"{path}:{line}" if line is not None else path
        super().__init__(f"{where}: {reason}")


# --- R1: the file's lookup ----------------------------------------------------------------

def disk_case(real: str) -> str:
    """`real` (a resolved absolute path) spelled as the disk spells it: each component that
    is not an exact entry of its parent's listing becomes the entry that names the same file
    (equal `st_dev` and `st_ino`), so `.../TOP` on a case-blind disk reads `.../top`. A
    component that cannot be listed or found is kept as written, and the rest with it."""
    out = os.sep
    rest = [c for c in real.split(os.sep) if c]
    for i, name in enumerate(rest):
        try:
            names = os.listdir(out)
            want = os.lstat(os.path.join(out, name))
        except OSError:
            return os.path.join(out, *rest[i:])
        if name not in names:
            fold = name.casefold()
            for entry in sorted(names, key=lambda e: e.casefold() != fold):
                try:
                    if os.path.samestat(os.lstat(os.path.join(out, entry)), want):
                        name = entry
                        break
                except OSError:
                    continue
        out = os.path.join(out, name)
    return out


def within(target: str, top: os.stat_result) -> bool:
    """Whether the resolved path `target` is the top or under it, by the identity (device and
    inode) of `target` or one of its ancestors, so a link's text in another case still counts."""
    here = target
    while True:
        try:
            if os.path.samestat(os.stat(here), top):
                return True
        except OSError:
            pass
        up = os.path.dirname(here)
        if up == here:
            return False
        here = up


def locate(top: str) -> Tuple[str, str, Optional[str]]:
    """(the top's real path, the file's path under it, its real path or None where absent).

    The top's real path takes the disk's case. Each of `.claude`, `agentik` and
    `config.yaml` must be an entry of its parent's listing with that exact spelling, and is
    tested in turn: one whose real path leaves the top's is refused, naming that entry,
    before anything at its target is listed, so the posture comes from the top alone."""
    real = disk_case(os.path.realpath(top))
    path = os.path.join(real, *PARTS)
    try:
        ident = os.stat(real)
    except (FileNotFoundError, NotADirectoryError):
        return real, path, None
    except OSError as e:
        raise RepoConfigError(path, None, f"cannot read the top {real}: {e.strerror}") from None
    here = real
    for n, name in enumerate(PARTS, 1):
        try:
            names = os.listdir(here)
        except (FileNotFoundError, NotADirectoryError):
            return real, path, None
        except OSError as e:
            raise RepoConfigError(path, None, f"cannot list {here}: {e.strerror}") from None
        if name not in names:
            return real, path, None
        here = os.path.realpath(os.path.join(here, name))
        if not within(here, ident):
            entry = "/".join(PARTS[:n])
            raise RepoConfigError(path, None,
                                  f"{entry} leaves the top {real}: its real path is {here}")
    target = here
    try:
        mode = os.stat(target).st_mode
    except OSError as e:
        raise RepoConfigError(path, None, f"cannot read: {e.strerror}") from None
    if not stat.S_ISREG(mode):
        raise RepoConfigError(path, None, "not a regular file")
    return real, path, target


# --- R2: the block reader -----------------------------------------------------------------

def load(
    text: str,
    path: str,
    *,
    allow_flow: bool = False,
    allow_block_list_mappings: bool = False,
) -> Tuple[Dict[str, Any], Dict[KeyPath, int]]:
    """(the document, the line of each key and list item by its path of keys and indexes)."""
    lines: List[Tuple[int, int, str]] = []          # (line, indent, text without indent)
    for ln, raw in enumerate(text.split("\n"), 1):
        if raw.endswith("\r"):
            raw = raw[:-1]
        if "\t" in raw:
            raise RepoConfigError(path, ln, "a tab: indent with spaces")
        bad = _CONTROL.search(raw)
        if bad:
            raise RepoConfigError(path, ln, "a control character or line separator "
                                  f"(U+{ord(bad.group()):04X})")
        body = raw.lstrip(" ")
        if not body or body.startswith("#"):
            continue
        if (body.startswith(("---", "...")) and body[3:4] in ("", " ")) or raw.startswith("%"):
            raise RepoConfigError(path, ln, "a document marker or directive")
        lines.append((ln, len(raw) - len(body), body.rstrip(" ")))

    where: Dict[KeyPath, int] = {}
    pos = 0

    def fail(ln: int, reason: str):
        raise RepoConfigError(path, ln, reason)

    def is_item(body: str) -> bool:
        return body == "-" or body.startswith("- ")

    def strip_flow_comment(tok: str) -> str:
        quote = None
        i = 0
        while i < len(tok):
            ch = tok[i]
            if quote:
                if quote == '"' and ch == "\\":
                    i += 2
                    continue
                if ch == quote:
                    if quote == "'" and tok[i + 1:i + 2] == "'":
                        i += 2
                        continue
                    quote = None
            elif ch in "\"'":
                quote = ch
            elif ch == "#" and (i == 0 or tok[i - 1] == " "):
                return tok[:i].rstrip(" ")
            i += 1
        return tok.rstrip(" ")

    def split_flow(body: str, ln: int) -> List[str]:
        parts: List[str] = []
        cur: List[str] = []
        quote = None
        i = 0
        while i < len(body):
            ch = body[i]
            if quote:
                if quote == '"' and ch == "\\" and i + 1 < len(body):
                    cur.append(ch)
                    cur.append(body[i + 1])
                    i += 2
                    continue
                cur.append(ch)
                if ch == quote:
                    if quote == "'" and body[i + 1:i + 2] == "'":
                        cur.append("'")
                        i += 2
                        continue
                    quote = None
            elif ch in "\"'":
                quote = ch
                cur.append(ch)
            elif ch in "[]{}":
                fail(ln, "nested flow collection")
            elif ch == ",":
                item = "".join(cur).strip(" ")
                if not item:
                    fail(ln, "empty flow item")
                parts.append(item)
                cur = []
            else:
                cur.append(ch)
            i += 1
        if quote:
            fail(ln, "an unterminated quote")
        tail = "".join(cur).strip(" ")
        if tail:
            parts.append(tail)
        elif parts:
            fail(ln, "empty flow item")
        return parts

    def flow_scalar(tok: str, ln: int) -> Any:
        if tok == "":
            return None
        present, v = value(tok, ln, allow_flow_here=False)
        return v if present else None

    def value(tok: str, ln: int, *, allow_flow_here: bool = allow_flow) -> Tuple[bool, Any]:
        """(whether a value is on the line, the value)."""
        if tok == "" or tok.startswith("#"):
            return False, None
        head = tok[0]
        if allow_flow_here and head in "[{":
            core = strip_flow_comment(tok)
            if head == "[":
                if not core.endswith("]"):
                    fail(ln, "unterminated flow list")
                return True, [flow_scalar(p, ln) for p in split_flow(core[1:-1], ln)]
            if not core.endswith("}"):
                fail(ln, "unterminated flow mapping")
            out_map: Dict[str, Any] = {}
            for p in split_flow(core[1:-1], ln):
                fm = _KEY.match(p)
                if not fm:
                    fail(ln, f"bad flow mapping item {p!r}")
                fk = fm.group(1)
                if fk in out_map:
                    fail(ln, f"a duplicate key {fk!r}")
                out_map[fk] = flow_scalar((fm.group(2) or "").strip(" "), ln)
            return True, out_map
        if head in _INDICATOR:
            fail(ln, _INDICATOR[head])
        if is_item(tok):
            fail(ln, "a list on a key's line: put its items on the lines below")
        if head in "\"'":
            return True, quoted(tok, ln)
        cut = tok.find(" #")
        plain = tok[:cut].rstrip(" ") if cut >= 0 else tok
        if ": " in plain or plain.endswith(":"):
            fail(ln, "a mapping inside a scalar: quote the string")
        return True, scalar(plain, ln)

    def quoted(tok: str, ln: int) -> str:
        q, i, end = tok[0], 1, -1
        while i < len(tok):
            ch = tok[i]
            if q == '"' and ch == "\\":
                i += 2
                continue
            if ch == q:
                if q == "'" and tok[i + 1:i + 2] == "'":
                    i += 2
                    continue
                end = i
                break
            i += 1
        if end < 0:
            fail(ln, "an unterminated quote")
        rest = tok[end + 1:]
        if rest and not re.match(r"^ +#", rest):
            fail(ln, "text after a quoted string")
        inner = tok[:end + 1]
        if q == "'":
            return inner[1:-1].replace("''", "'")
        try:
            return json.loads(inner)
        except ValueError:
            fail(ln, "a bad double-quoted string")
        return ""                                   # not reached

    def scalar(tok: str, ln: int) -> Any:
        if tok in ("null", "Null", "NULL", "~"):
            return None
        if tok in ("true", "True", "TRUE"):
            return True
        if tok in ("false", "False", "FALSE"):
            return False
        if _INT.match(tok):
            digits = len(tok.lstrip("+-"))
            if digits > MAX_DIGITS:
                fail(ln, f"an integer of {digits} digits: at most {MAX_DIGITS}")
            try:
                return int(tok)
            except ValueError:                      # a lower limit set in this interpreter
                fail(ln, "an integer this interpreter will not convert")
        if _FLOAT.match(tok):
            f = float(tok)
            if f != f or abs(f) == float("inf"):  # inf or nan, without importing math
                fail(ln, "a float that is not finite: it overflows a double")
            return f
        return tok

    def nest(key_path: KeyPath) -> None:
        """A block opening at `lines[pos]` below `key_path` sits at level len(key_path) + 1."""
        if len(key_path) >= MAX_DEPTH:
            fail(lines[pos][0], f"nesting deeper than {MAX_DEPTH} block levels")

    def continued(indent: int) -> None:
        """A line deeper than a key or item that already holds its value is refused."""
        if pos < len(lines) and lines[pos][1] > indent:
            ln, _ind, body = lines[pos]
            fail(ln, "bad indentation" if _KEY.match(body) or is_item(body)
                 else "a multi-line scalar: keep the value on one line")

    def block(key_path: KeyPath, indent: int) -> Any:
        return seq(key_path, indent) if is_item(lines[pos][2]) else mapping(key_path, indent)

    def seq_mapping(item_path: KeyPath, indent: int, first_m: Any, first_ln: int) -> Dict[str, Any]:
        nonlocal pos
        nest(item_path)
        item_indent = indent + 2
        entry: Dict[str, Any] = {}

        def _item_scalar(rest: str, ln: int) -> Any:
            if rest == "" or rest.startswith("#"):
                if pos < len(lines) and (
                    lines[pos][1] > item_indent
                    or (lines[pos][1] == item_indent and is_item(lines[pos][2]))
                ):
                    fail(lines[pos][0], "nested block")
                fail(ln, "key with no value")
            if rest[0] in "[{":
                fail(ln, "flow collection")
            present, v = value(rest, ln, allow_flow_here=False)
            if not present:
                fail(ln, "key with no value")
            continued(item_indent)
            return v

        key, rest = first_m.group(1), (first_m.group(2) or "").strip(" ")
        where[item_path + (key,)] = first_ln
        pos += 1
        entry[key] = _item_scalar(rest, first_ln)
        while pos < len(lines):
            ln2, ind2, body2 = lines[pos]
            if ind2 <= indent:
                break
            if ind2 != item_indent:
                fail(ln2, "bad indentation")
            if is_item(body2):
                fail(ln2, "a nested list")
            m2 = _KEY.match(body2)
            if not m2:
                if body2[0] in _INDICATOR:
                    fail(ln2, _INDICATOR[body2[0]])
                fail(ln2, "not a `key: value` line")
            k2, r2 = m2.group(1), (m2.group(2) or "").strip(" ")
            if k2 in entry:
                fail(ln2, f"a duplicate key {k2!r}")
            where[item_path + (k2,)] = ln2
            pos += 1
            entry[k2] = _item_scalar(r2, ln2)
        return entry

    def seq(key_path: KeyPath, indent: int) -> List[Any]:
        nonlocal pos
        nest(key_path)
        out: List[Any] = []
        while pos < len(lines):
            ln, ind, body = lines[pos]
            if ind < indent or (ind == indent and not is_item(body)):
                break
            if ind > indent:
                fail(ln, "bad indentation")
            item = body[2:].strip(" ") if body != "-" else ""
            if is_item(item) or (allow_flow and item.startswith("[")):
                fail(ln, "a nested list: a list holds scalars alone")
            if item == "":
                if allow_block_list_mappings and pos + 1 < len(lines) and lines[pos + 1][1] > indent:
                    fail(lines[pos + 1][0], "nested block")
                fail(ln, "an empty list item")
            if item[0] not in "\"'":
                m = _KEY.match(item)
                if m:
                    if not allow_block_list_mappings:
                        fail(ln, "a mapping in a list: a list holds scalars alone")
                    if body[2:3] == " ":
                        fail(ln, "bad indentation")
                    item_path = key_path + (len(out),)
                    where[item_path] = ln
                    out.append(seq_mapping(item_path, indent, m, ln))
                    continue
            present, v = value(item, ln)
            if not present:
                fail(ln, "an empty list item")
            where[key_path + (len(out),)] = ln
            out.append(v)
            pos += 1
            continued(indent)
        return out

    def mapping(key_path: KeyPath, indent: int) -> Dict[str, Any]:
        nonlocal pos
        nest(key_path)
        out: Dict[str, Any] = {}
        while pos < len(lines):
            ln, ind, body = lines[pos]
            if ind < indent:
                break
            if ind > indent:
                fail(ln, "bad indentation")
            if is_item(body):
                fail(ln, "a list item inside a mapping")
            m = _KEY.match(body)
            if not m:
                if body[0] in _INDICATOR:
                    fail(ln, _INDICATOR[body[0]])
                fail(ln, "not a `key: value` line")
            key, rest = m.group(1), (m.group(2) or "").strip(" ")
            if key in out:
                fail(ln, f"a duplicate key {key!r}")
            where[key_path + (key,)] = ln
            pos += 1
            present, v = value(rest, ln)
            if present:
                out[key] = v
                continued(indent)
            elif pos < len(lines) and lines[pos][1] > indent:
                out[key] = block(key_path + (key,), lines[pos][1])
            elif pos < len(lines) and lines[pos][1] == indent and is_item(lines[pos][2]):
                out[key] = seq(key_path + (key,), indent)
            else:
                out[key] = None
        return out

    if not lines:
        return {}, where
    if lines[0][1] != 0:
        fail(lines[0][0], "bad indentation")
    if is_item(lines[0][2]):
        fail(lines[0][0], "the top level must be a mapping")
    try:
        doc = mapping((), 0)
    except RecursionError:                          # a caller's stack already near its limit
        fail(lines[min(pos, len(lines) - 1)][0], "nesting too deep for this interpreter")
    if pos < len(lines):
        fail(lines[pos][0], "bad indentation")
    return doc, where


# --- R3: the key set ----------------------------------------------------------------------

def _valid_content_glob(pattern: str) -> bool:
    s = pattern.strip()
    while s.startswith("./"):
        s = s[2:]
    if not s or s.startswith("/") or s.startswith("~"):
        return False
    parts = [p for p in s.rstrip("/").split("/") if p]
    return bool(parts) and "." not in parts and ".." not in parts


def check(doc: Dict[str, Any], where: Dict[KeyPath, int], path: str) -> None:
    """Refuse an unknown key or a known key's bad value, in the file's order."""
    def fail(at: KeyPath, reason: str):
        raise RepoConfigError(path, where.get(at), reason)

    product = doc.get("role") == "product"
    content_role = doc.get("role") == "content"
    for key, v in doc.items():
        at = (key,)
        if key == "mode":
            fail(at, "the old `mode:` key is retired: name the posture with `role:`")
        elif key == "targets":
            if not product:
                fail(at, "an unknown key 'targets': it belongs to a `role: product` manifest")
            if v is not None and not isinstance(v, dict):
                fail(at, "`targets` must be a block mapping of name to block mapping")
            for name, t in (v or {}).items():
                if not isinstance(t, dict):
                    fail(at + (name,), f"the target {name!r} must be a block mapping")
        elif key == "content":
            if not content_role:
                fail(at, "an unknown key 'content': it belongs to a `role: content` manifest")
            if v is not None and not isinstance(v, dict):
                fail(at, "`content` must be a block mapping")
            for ckey, cv in (v or {}).items():
                cat = at + (ckey,)
                if ckey not in CONTENT_KEYS:
                    fail(cat, f"an unknown key {ckey!r} under `content`")
                if ckey in ("protect_design", "allow_write"):
                    if cv is not None and not isinstance(cv, list):
                        fail(cat, f"`content.{ckey}` must be a block list of glob strings")
                    for i, item in enumerate(cv or ()):
                        if not isinstance(item, str) or not _valid_content_glob(item):
                            fail(cat + (i,),
                                 f"`content.{ckey}` must be a block list of valid repo-relative glob strings")
                elif ckey == "check_timeout_sec":
                    if isinstance(cv, bool) or not isinstance(cv, int):
                        fail(cat, "`content.check_timeout_sec` must be an integer between "
                             f"{CONTENT_TIMEOUT_MIN} and {CONTENT_TIMEOUT_MAX}")
                    if not (CONTENT_TIMEOUT_MIN <= cv <= CONTENT_TIMEOUT_MAX):
                        fail(cat, f"`content.check_timeout_sec` must be between "
                             f"{CONTENT_TIMEOUT_MIN} and {CONTENT_TIMEOUT_MAX}")
        elif key not in KNOWN:
            fail(at, f"an unknown key {key!r}")
        elif key == "schema":
            if v != SCHEMA:
                fail(at, f"`schema` must be {SCHEMA}")
        elif key == "role":
            if "schema" not in doc:
                fail(at, f"`role:` needs `schema: {SCHEMA}`")
            if v == "unknown":
                fail(at, "`role: unknown` is not a role: name product, managed or content")
            if v not in ROLES:
                fail(at, "`role` must be one of product, managed, content")
        elif key == "edit_gates":
            if v is not None and not isinstance(v, str):
                fail(at, "`edit_gates` must be a string, the list file's path from the top")
        elif key == "structural":
            if v is not None and not isinstance(v, list):
                fail(at, "`structural` must be a block list of strings")
            for i, item in enumerate(v or ()):
                if not isinstance(item, str):
                    fail(at + (i,), "`structural` must be a block list of strings")
        elif v is not None and not isinstance(v, dict):
            fail(at, f"the section `{key}` must be a block mapping")
        elif key == "agents":
            for akey, av in (v or {}).items():
                aat = at + (akey,)
                if akey not in AGENTS_KEYS:
                    fail(aat, f"an unknown key {akey!r} under `agents`: it names a provider in "
                         "`provider` and `types`, and declares none")
                if akey == "provider":
                    if not isinstance(av, str):
                        fail(aat, "`agents.provider` must be a string, a provider's name")
                    continue
                if not isinstance(av, dict):
                    fail(aat, "`agents.types` must be a block mapping of job type to provider name")
                for kind, name in av.items():
                    if not isinstance(name, str):
                        fail(aat + (kind,), f"`agents.types.{kind}` must be a string, a "
                             "provider's name")


# --- R4 to R6: the posture, the ceilings' source, the result and the entry point ----------

@dataclasses.dataclass(frozen=True)
class RepoConfig:
    top: str                          # the top's real path
    path: Optional[str]               # the file's path under it; None where absent
    posture: str                      # product | managed | content | unconfigured
    role: Optional[str]               # the file's role; None where it names none
    schema: Optional[str]
    edit_gates: Optional[str]         # the list file's path from the top
    structural: Tuple[str, ...]
    targets: Optional[Dict[str, Dict[str, Any]]]     # under role: product alone
    sections: Dict[str, Dict[str, Any]]              # SECTIONS' names, and content
    ceilings_source: str              # config where session: sets ceilings, else profile

    @property
    def content(self) -> Optional[Dict[str, Any]]:
        """The normalized `content` block under `role: content`, else None."""
        return self.sections.get("content")


def read(top: str) -> RepoConfig:
    """The checkout's reading; raises RepoConfigError on any refusal."""
    return read_lines(top)[0]


def read_lines(top: str) -> Tuple[RepoConfig, Dict[KeyPath, int]]:
    """`read`'s reading and the line of each key by its path of keys (`load`'s), none where the
    file is absent: for a caller that says which line of the file it followed."""
    real, path, target = locate(top)
    doc: Dict[str, Any] = {}
    where: Dict[KeyPath, int] = {}
    if target is not None:
        try:
            with open(target, "rb") as f:
                data = f.read()
        except OSError as e:
            raise RepoConfigError(path, None, f"cannot read: {e.strerror}") from None
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as e:
            raise RepoConfigError(path, data.count(b"\n", 0, e.start) + 1,
                                  "not UTF-8") from None
        doc, where = load(text, path)
        check(doc, where, path)
    role = doc.get("role")
    sections = {k: doc[k] for k in SECTIONS if doc.get(k) is not None}
    if role == "content":
        raw_content = doc.get("content") or {}
        timeout_val = raw_content.get("check_timeout_sec")
        sections["content"] = {
            "protect_design": list(raw_content.get("protect_design") or ()),
            "allow_write": list(raw_content.get("allow_write") or ()),
            "check_timeout_sec": (
                CONTENT_TIMEOUT_DEFAULT if timeout_val is None else timeout_val
            ),
        }
    session = sections.get("session", {})
    ceilings = any(session.get(k) is not None for k in ("ceilings", "ceilings_1m"))
    targets = (doc["targets"] or {}) if "targets" in doc else None
    return RepoConfig(top=real, path=path if target is not None else None,
                      posture=role or "unconfigured", role=role, schema=doc.get("schema"),
                      edit_gates=doc.get("edit_gates"),
                      structural=tuple(doc.get("structural") or ()), targets=targets,
                      sections=sections,
                      ceilings_source="config" if ceilings else "profile"), where


def main(argv: List[str]) -> int:
    """`<top>`: print the reading as JSON and return 0, or one refusal line and return 2."""
    if len(argv) != 1:
        print("usage: python3 -I -m agentik_core.repo_config <top>", file=sys.stderr)
        return 2
    if not os.path.isdir(argv[0]):
        print(f"{argv[0]}: not a directory", file=sys.stderr)
        return 2
    try:
        rc = read(argv[0])
    except RepoConfigError as e:
        print(str(e).replace("\n", " "), file=sys.stderr)
        return 2
    try:
        out = json.dumps(dataclasses.asdict(rc), sort_keys=False, allow_nan=False)
    except ValueError as e:
        print(f"{rc.path or rc.top}: not strict JSON: {e}", file=sys.stderr)
        return 2
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
