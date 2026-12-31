"""The reader of a shell line, both its readings (packets g7, a move, and g8a, the walk).

The strict reading splits a line with `shlex` into simple commands (`_here_scan`, `_subst`,
`_mask`, `_commands`); one walk (`_walk`, packet g8a) turns them into the commands a line runs,
a substitution's and a first-level shell's script's included, and the parts it did not read.
`commands` gives them (`Cmd`, `Unread`; `git_words` sets git's options apart); `bash_targets`
and `_strict` judge them for the paths a line writes: packets g3, g5, g8a. The loose reading,
blind to quotes, comments and heredocs, lists every target a line might have (`_loose`,
`loose_targets`): packet g6. eg1 R7, R13: the target readings expand an unquoted comma brace
list and a sequence in a word as bash does (`braces`, `_loose_braces`) before a word is judged,
and past `BRACE_BOUND` words raise `_Braces`; `commands` and the other readers see the words as
written. eg1 R9: both also list a `create` target, what `touch`, `mkdir` and `install -d` make
and the `.git` entry `git init` or `git clone` writes (`git_makes`; R11 `--bare`, `--mirror`,
`GIT_DIR=`, `--git-dir`), and R10, R12 what a copy brings (`into`); `bash_targets` and
`loose_targets` leave it out, as the edit gate alone judges it. It knows no list, no log and no payload, and imports nothing of the
package: the edit gates (`instructionguard.py`) and the loop's make rule (`unattended.py`) read a
line through it.
"""
from __future__ import annotations

import fnmatch
import os
import re
import shlex
from pathlib import Path
from typing import NamedTuple


# The read-only exception needs the literal spelling of a descriptor and its quotes.
# The general command walk removes them before returning its words.
_READ_OFF = frozenset("{}$`*?[~#\n\r")


def simple_commands(cmd: str) -> list[list[str]] | None:
    """The line's simple commands as word lists, or None where it holds anything but words,
    the joins `|`, `;` and `&&`, and a `>/dev/null` or `2>/dev/null`. The shell's quoting is
    read here (a `'...'`, a `"..."`, a backslash), so a quoted `|` stays a word."""
    if any(ch in _READ_OFF for ch in cmd):
        return None
    cmds: list[list[str]] = []
    words: list[str] = []
    word, n, i, last = None, len(cmd), 0, ""
    glued2 = False
    while i < n:
        ch = cmd[i]
        if ch in " \t|;&<>()":
            start = word is None                    # no word glued before this character
            if word is not None:
                words.append(word)
            word = None
            if ch in " \t":
                i += 1
                continue
            j = i
            while j < n and cmd[j] in "|;&<>()":
                j += 1
            op, i = cmd[i:j], j
            if op == ">":                           # `>/dev/null`, or `2>` glued
                if not start and words and words[-1].isdigit():
                    if words[-1] != "2" or glued2 is False:
                        return None
                    words.pop()
                while i < n and cmd[i] in " \t":
                    i += 1
                k = i
                while k < n and cmd[k] not in " \t|;&<>()":
                    k += 1
                if cmd[i:k] != "/dev/null":
                    return None
                i = k
                continue
            if op not in ("|", ";", "&&") or not words:
                return None
            cmds.append(words)
            words, last = [], op
            continue
        if word is None:                            # a word starts: is it a bare `2`?
            word, glued2 = "", cmd[i:i + 2] == "2>"
        last = ""
        if ch == "'":
            k = cmd.find("'", i + 1)
            if k < 0:
                return None
            word, i = word + cmd[i + 1:k], k + 1
            glued2 = False
        elif ch == '"':
            i += 1
            while i < n and cmd[i] != '"':
                if cmd[i] == "\\" and i + 1 < n and cmd[i + 1] in '"\\':
                    i += 1
                word, i = word + cmd[i], i + 1
            if i >= n:
                return None
            i, glued2 = i + 1, False
        elif ch == "\\":
            if i + 1 >= n:
                return None
            word, i, glued2 = word + cmd[i + 1], i + 2, False
        elif ch == "^":                             # zsh's EXTENDED_GLOB reads it bare
            return None
        else:
            word, i = word + ch, i + 1
    if word is not None:
        words.append(word)
    if words:
        cmds.append(words)
    elif last in ("|", "&&"):
        return None
    return cmds


# ---- g3, g5: the strict reading ---------------------------------------------------------

def _home(env) -> str:
    return env.get("HOME") or str(Path.home())


def _tilde(word: str, env) -> str | None:
    if word == "~" or word.startswith("~/"):
        return _home(env) + word[1:]
    return None if word.startswith("~") else word


_HEREDOC = re.compile(r"(?<!<)<<(-?)[ \t]*(?:'([^'\n]*)'|\"([^\"\n]*)\"|"
                      r"\\?([A-Za-z0-9_.-][A-Za-z0-9_.#-]*))")    # n174: `<<EOF#c`, one word
_PH = "__g3_heredoc_%d__"
_PH_RE = re.compile(r"__g3_heredoc_(\d+)__\Z")
_PUNCT = ";&|<>()\n"
_OPS = re.compile(r"&>>|&>|>>|>\||>&|<&|<<<|<>|<<|>|<|\|\||&&|;;&|;;|;&|\|&|[;&|()\n]")
_MASK = {"(": "", ")": "", "`": ""}    # a quoted or escaped paren, never an operator
_BRACE_MASK = {"{": "\ue003", "}": "\ue004", ",": "\ue005"}    # eg1 R7: quoted or escaped,
_QUOTED = {**_MASK, **_BRACE_MASK}       # a brace list's characters expand nothing
_UNMASK = str.maketrans({v: k for k, v in _QUOTED.items()})
_BRACE_UNMASK = str.maketrans({v: k for k, v in _BRACE_MASK.items()})
BRACE_BOUND = 4096                        # eg1 R7: the words a line's brace lists give, at most
_CASE_NEXT = frozenset({";;", ";&", ";;&"})
_KEY = re.compile(r"(?:[a-z]+|!|\{)(?=[ \t\n;&|()<>`]|\\\n|\Z)")    # r3 F5: `\`-NL
_LEAD = frozenset({"if", "then", "else", "elif", "while", "until", "do", "time", "!", "{"})
_WRITE_OPS = frozenset({">", ">>", ">|", "&>", "&>>", "<>", ">&"})
_READ_OPS = frozenset({"<", "<&", "<<<", "<<"})
_ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
_WRAPPERS = frozenset({"sudo", "env", "command", "exec", "nohup", "time", "builtin", "nice"})
_SHELLS = frozenset({"bash", "sh", "zsh", "dash"})
_SHELLS5 = _SHELLS | {"ksh"}               # g8a R5: the shells whose script the walk reads
_C_FLAG = re.compile(r"-[A-Za-z]*c[A-Za-z]*\Z")     # g8a R5: a `-c` cluster (`-c`, `-lc`, `-ec`)
_WRAP_TAKES = {"sudo": frozenset("-u -g -h -p -C -D -R -T -U -r -t --user --group --host --prompt "
                                 "--close-from --chdir --chroot --command-timeout --other-user "
                                 "--role --type".split()),
               "env": frozenset({"-u", "-C", "-P"}), "nice": frozenset({"-n"}),
               "exec": frozenset({"-a"}), "time": frozenset({"-o", "-f"})}    # g8a R4
_SUB_PH = "__g8_sub_%d__"                  # g8a R6: a substitution, out of its word
_SUB_RE = re.compile(r"__g8_sub_(\d+)__")
_SUB_OUT = "$__g8_out"                     # a substitution's output, in the script it feeds
_PH_ANY = re.compile(r" ?__g3_heredoc_(\d+)__ ?")
_FOLLOW_BOUND = 64                         # g8h2 F3: writes and runs a line's walk follows
_VAR_LEAD = re.compile(r"\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))(?=/|\Z)")
_SETS = re.compile(r"([A-Za-z_]\w*)(?:\[[^]]*\])?\+?=")    # an assignment, an array's or `+=`
_DECLARES = frozenset({"local", "declare", "typeset", "readonly", "export", "let"})
_READS_INTO = frozenset({"read", "mapfile", "readarray", "unset", "for", "select", "getopts"})
_NEST = 32                                 # g8a R6: substitutions nested, at most
_CDS = frozenset({"cd", "pushd", "popd"})      # in backticks, no move of the line's folder
_RUNNERS = frozenset({"sudo", "env", "exec", "nohup", "nice"})    # n180: a `cd` they run is
                                          # a program's, in its own process: no move
_MOVE_BOUND = 1 << 20                     # n183: stack entries a line's moves copy, at most
_PY = re.compile(r"python[0-9.]*\Z")
_SED_I = re.compile(r"-[nErsuz]*i|--in-place")
_PERL_I = re.compile(r"-[pnlaws0]*i")
_QUOTE = re.compile("['\"]")
_LITERAL = {q: re.compile(q + r"((?:\\.|[^\\\n" + q + r"])*)(" + q + ")?") for q in "'\""}
_TAKES = {"install": frozenset({"-m", "-o", "-g", "-S", "--mode", "--owner", "--group",
                                "--suffix"}),
          "cp": frozenset({"-S", "--suffix"}), "mv": frozenset({"-S", "--suffix"}),
          "ln": frozenset({"-S", "--suffix"})}     # n187: `ln` writes its link as `cp` its copy
_SHORT = {"cp": "abdfHilLnPpRrsStTuvxZ", "mv": "bfinStTuvZ", "ln": "bdfFiLnPrsStTv",
          "install": "bcCdDgmopsStTvZ"}   # sw2b fix 1: the GNU short flags; `t` after these


def _heredocs(text: str):
    """The text with each heredoc's body taken out and its operator turned into a placeholder
    word; the bodies, by the placeholder's index."""
    lines, out, bodies, i = text.split("\n"), [], [], 0
    while i < len(lines):
        pending = []

        def sub(m):
            delim = next(g for g in (m.group(2), m.group(3), m.group(4)) if g is not None)
            pending.append((len(bodies), m.group(1) == "-", delim))
            bodies.append("")
            return " " + _PH % (len(bodies) - 1) + " "
        out.append(_HEREDOC.sub(sub, lines[i]))
        i += 1
        for idx, strip, delim in pending:
            body = []
            while i < len(lines):
                line = lines[i]
                i += 1
                if (line.lstrip("\t") if strip else line) == delim:
                    break
                body.append(line)
            bodies[idx] = "\n".join(body)
    return "\n".join(out), bodies


def _mask(text: str, bash3: bool = False, ticks: bool = True) -> str:
    """The text with each quoted or backslashed paren replaced by a private character, so the
    lexer never takes it for a subshell's edge (r2 F1); a comment, a `#` at a word's start
    outside quotes, is dropped up to its newline, so the lexer reads every other `#` (g5).
    A word goes on after the `)` of a `$(`; no comment starts in a `${`, and one in backticks
    ends at a backtick, escaped or not (g5 r3); a backslash-newline is dropped outside single
    quotes (g5 r1).
    A bare paren in a `${` is a word's; a `case` pattern's `)` closes no bracket (g5 r2);
    a backtick in a `${` is a bracket of its own, in which a paren is a command's (g5 r3);
    `bash3`: bash 3.2's reading, which opens no `${` inside a `$(` and counts no `case`;
    `ticks`: a pattern's `)` in backticks is masked into a word (r3 F1, R8: both are read)."""
    out, i, n, quote, start = [], 0, len(text), None, True
    opened, tick, prev = [], False, ""    # the open `(`, `$(` and `${`; inside backticks
    esc = False                           # in backticks, inside an escaped pair of them
    cases, cmd = [0], True                # per bracket its open `case`s; at a command's start
    while i < n:
        c = text[i]
        if c == "\\" and text[i + 1:i + 2] == "\n" and quote != "'":
            i += 2                        # r1 F4: the line goes on, the word too
            continue
        if quote is None:
            if c == "\\" and i + 1 < n:
                esc ^= tick and text[i + 1] == "`"
                out += [c, _QUOTED.get(text[i + 1], text[i + 1])]
                i, start, prev, cmd = i + 2, False, "", cmd and not start
                continue
            if c == "#" and start and opened[-1:] != ["${"]:
                nl = text.find("\n", i)
                nl = n if nl < 0 else nl
                k = text.find("`", i, nl) if tick else -1     # r3 F7: on its line alone
                while k >= 0:                 # r3 F4: in an escaped pair, the first backtick
                    j = k                     # ends it, escaped or not, and is read again
                    while text[j - 1] == "\\":  # from its backslashes; else the first
                        j -= 1                # unescaped one (R8: `# \`x\`` is all comment)
                    if esc or (k - j) % 2 == 0:
                        break
                    k = text.find("`", k + 1, nl)
                i = j if k >= 0 else nl
                continue
            if c in "'\"":
                quote = c
            elif c == "`":
                tick, esc = not tick, False
                if tick and opened[-1:] == ["${"]:    # r3 F2: in it a paren is a command's
                    opened.append(c)
                    cases.append(0)
                elif not tick and c in opened:
                    while opened.pop() != c:
                        cases.pop()
                    cases.pop()
            elif opened[-1:] == ["${"] and (c == ")" or (c == "(" and prev[:1] != "$")):
                c = _MASK[c]              # r2 F1, F4: a bare paren in `${` is a word's
            elif c == "(" or (c == "{" and prev == "$" and not (bash3 and "$(" in opened)):
                opened.append("$" + c if prev[:1] == "$" else "w(" if c == "(" and prev in (
                    "<", ">", "=") else c)    # n174: `<(`, `>(`, `a=(`: a word's, as `$(`
                cases.append(0)
            elif c == "}" and opened[-1:] == ["${"]:
                opened.pop()
                cases.pop()
            out.append(c)
            if c == ")":                  # r1 F1: a `$(`'s `)` ends no word
                if cases[-1] or opened[-1:] in ([], ["`"]):    # r2 F2: nor a pattern's `)`
                    start = True
                    if (cases[-1] and tick and ticks) or (opened and not cases[-1]):
                        out[-1] = _MASK[c]     # R8: one that closes nothing in a `${`'s tick
                else:
                    cases.pop()
                    start = opened.pop() not in ("$(", "w(")
                cmd = start
            else:
                if c == "`":                   # a command starts inside backticks
                    cmd = tick
                elif start and c not in " \t\n;&|(<>":    # a word starts: a command's first?
                    m = _KEY.match(text, i) if cmd else None
                    w = m.group() if m else ""
                    if not bash3:              # r3 F3: bash 3.2 ends a `$(` at any `)`
                        cases[-1] += (w == "case") - (w == "esac" and cases[-1] > 0)
                    cmd = w in _LEAD
                elif c in ";&|(<>\n":
                    cmd = c not in "<>"
                start = c in " \t\n;&|(<>" or (c == "`" and tick)
            prev = "$$" if c + prev == "$$" else c    # `$$`, the pid, opens no `${`
            i += 1
            continue
        if quote == '"' and c == "\\" and i + 1 < n:
            out += [c, _QUOTED.get(text[i + 1], text[i + 1])]
            i += 2
            continue
        if c == quote:
            quote = None
        out.append(_QUOTED.get(c, c))
        prev = ""
        i += 1
    return "".join(out)


def _commands(text: str, bash3: bool = False, ticks: bool = True, ops: bool = False,
              expand: bool = False):
    """Simple commands: (words, the words after a write redirection), in order; a subshell's
    `(` and `)` as (`(`, None) and (`)`, None). A paren that ends a `case` pattern, or opens
    one, is no subshell's edge (r2 F2), in backticks too (r3 F1); a quoted or escaped one is a
    word (r2 F1), and a quoted or escaped backtick opens nothing (r3 F1).
    `ops` (g8a R7): each yield gains the operator before it and the command's read
    redirections, [(operator, word)]; g8h2 F1: and its write redirections in order,
    [(descriptor or None, operator, word, or None for a `>&` that copies a descriptor)].
    A bare `{` right after `function NAME` starts a new command, as `NAME()`'s paren does (nw8),
    after words of `_LEAD` alone too (nw9)."""
    masked = _mask(text, bash3, ticks)
    lex = shlex.shlex(masked, posix=True, punctuation_chars=_PUNCT)
    lex.commenters = ""                   # g5: `_mask` alone tells a comment's `#`
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    words, outs, expect, before, ins = [], [], None, None, []
    wr, fd = [], None
    spent = [0]                           # eg1 R7: the words the text's brace lists gave
    cases: list = []                      # per open `case`: `head`, `subject`, `pattern`, `body`
    ticks = 0                             # the real backticks read so far
    for tok in lex:
        if tok and set(tok) <= set(_PUNCT):
            for op in _OPS.findall(tok):
                if op in _WRITE_OPS or op in _READ_OPS:
                    fd = words.pop() if words and words[-1].isdigit() else None
                    expect = op                   # `2>`: the descriptor, not a word
                    continue
                if op == "\n" and cases and cases[-1] == "head" and words[-2:-1] and (
                        words[-2] == "case" or words[-2].endswith("`case")):
                    cases[-1] = "subject"     # fix 1 F1: `case a` newline `in`: `in` to come
                if words or outs:
                    yield (words, outs, before, ins, wr) if ops else (words, outs)
                words, outs, expect, before, ins, wr = [], [], None, op, [], []
                if cases and cases[-1] == "pattern" and op in "()":
                    if op == ")":
                        cases[-1] = "body"        # the pattern ends; its paren is no edge
                    continue
                if cases and cases[-1] == "body" and op in _CASE_NEXT:
                    cases[-1] = "pattern"
                elif op in "()":              # a subshell's bounds: its folder ends at `)`
                    yield (op, None, before, [], []) if ops else (op, None)
            continue
        raw, tok = tok, tok.translate(_UNMASK)    # in `raw` a backtick is a real one
        ticks += raw.count("`")
        if expect is not None:
            if expect in _WRITE_OPS and not (expect == ">&" and (tok.isdigit() or tok == "-")):
                for w in (braces(raw, spent) if expand else [tok]):   # eg1 R7: each word
                    outs.append(w)
                    wr.append((fd, expect, w))
            elif expect == ">&":
                wr.append((fd, expect, None))
            elif ops and expect in _READ_OPS:
                ins.append((expect, tok))
            expect = None
            continue
        if tok == "{" and words[-2:-1] == ["function"] and all(w in _LEAD for w in words[:-2]):
            end = lex.instream.tell()     # past the word, and past its one ending character
            end -= 1 + (masked[end - 1:end] in " \t\r" + _PUNCT)
            if masked[end - 1:end + 1] in (" {", "\t{", "\r{"):    # neither quoted nor escaped
                yield (words, outs, before, ins, wr) if ops else (words, outs)
                words, outs, before, ins, wr = [], [], None, [], []
        if not outs and (tok == "case" and all(w in _LEAD for w in words) or
                         raw.endswith("`case") and (ticks - raw[-4:].count("`")) % 2):
            cases.append("head")          # r3 F1: a `case` glued to its opening backtick too
        elif (not words and not outs and (tok == "esac" or raw.startswith("esac`"))
              and cases and cases[-1] != "head"):
            cases.pop()
        elif tok == "in" and cases and (cases[-1] == "head" and words[-2:-1] and (
                words[-2] == "case" or words[-2].endswith("`case")) or
                cases[-1] == "subject" and not words and not outs):
            cases[-1] = "pattern"
        words += braces(raw, spent) if expand else [tok]  # eg1 R7: the target reading's
    if words or outs:
        yield (words, outs, before, ins, wr) if ops else (words, outs)


class _Braces(Exception):
    """eg1 R7: a line's brace lists would expand past `BRACE_BOUND` words; `path` is the first
    word past it. A `_Bound` to every reader but the edit gate, which refuses the line only
    where a list is in force at the call's folder. R13: `why` is the gate's FORM where a target
    holds a brace form it cannot expand."""

    def __init__(self, path, why=None):
        super().__init__(path)
        self.path, self.why = path, why


def _brace_pairs(w: str) -> dict:
    """{a `{`'s index: (its `}`'s index, its commas at its own level)} for each unquoted pair;
    a `${` and every brace inside it are none (bash expands no list in a parameter)."""
    pairs, stack = {}, []                 # [(index, commas, in a `${`)]
    for i, c in enumerate(w):
        if c == "{":
            stack.append((i, [], (i and w[i - 1] == "$") or bool(stack and stack[-1][2])))
        elif c == "," and stack:
            stack[-1][1].append(i)
        elif c == "}" and stack:
            j, commas, dollar = stack.pop()
            if not dollar:
                pairs[j] = (i, commas)
    return pairs


_SEQ = re.compile(r"(?:([+-]?\d+)\.\.([+-]?\d+)|([A-Za-z])\.\.([A-Za-z]))(?:\.\.([+-]?\d+))?\Z")
BRACE_MARK = "\ue006"                    # eg1 R13: leads a word holding a form not expanded


class _Seq:
    """eg1 R13: a sequence form's words, counted before any is built: bash 3.2's (numbers and
    single letters, either order) and a newer bash's (a step, its sign ignored and 0 read as
    1; a number padded where either end opens with a 0), each word once."""
    __slots__ = ("a", "b", "k", "pad", "chars", "n")

    def __init__(self, m):
        step = m.group(5)
        self.k = (abs(int(step)) or 1) if step is not None else 1
        self.chars = m.group(3) is not None
        if self.chars:
            self.a, self.b, self.pad = ord(m.group(3)), ord(m.group(4)), 0
        else:
            ends = (m.group(1), m.group(2))
            self.a, self.b = int(ends[0]), int(ends[1])
            self.pad = max(map(len, ends)) if any(
                len(e.lstrip("+-")) > 1 and e.lstrip("+-").startswith("0") for e in ends) else 0
        self.n = (abs(self.b - self.a) // self.k + 1) * (2 if self.pad else 1)

    def words(self) -> list:
        d = self.k if self.b >= self.a else -self.k
        vals = range(self.a, self.b + (1 if d > 0 else -1), d)
        if self.chars:                    # bash removes the backslash `{Y..b}` gives
            return [chr(v) if v != 92 else "" for v in vals]
        out = [str(v) for v in vals]
        return out + [w for w in (f"{v:0{self.pad}d}" for v in vals) if w not in out] \
            if self.pad else out


def _brace_tree(w: str, pairs: dict, a: int, b: int, odd: list | None = None) -> list:
    """`w[a:b]` as [text, a `_Seq`, or [each alternative's tree]]: a pair is a list where it
    holds a comma at its own level, a sequence where it holds a sequence form alone (eg1 R13);
    `{x}` stays text, and a pair holding `..` that is neither goes in `odd`."""
    out, lit, i = [], a, a
    while i < b:
        got = pairs.get(i)
        seq = None
        if got is not None and got[0] < b and not got[1]:
            seq = _SEQ.match(w, i + 1, got[0])
            if seq is None and odd is not None and ".." in w[i + 1:got[0]]:
                odd.append(i)
        if got is not None and got[0] < b and (got[1] or seq):
            if lit < i:
                out.append(w[lit:i])
            if seq:
                out.append(_Seq(seq))
            else:
                bounds = [i, *got[1], got[0]]
                out.append([_brace_tree(w, pairs, x + 1, y, odd)
                            for x, y in zip(bounds, bounds[1:])])
            i = lit = got[0] + 1
        else:
            i += 1
    if lit < b:
        out.append(w[lit:b])
    return out


def _brace_count(tree: list) -> int:
    """The words `tree` gives, counted to `BRACE_BOUND + 1` at most."""
    n = 1
    for seg in tree:
        if isinstance(seg, _Seq):
            n = min(n * seg.n, BRACE_BOUND + 1)
        elif isinstance(seg, list):
            n = min(n * sum(_brace_count(t) for t in seg), BRACE_BOUND + 1)
    return n


def _brace_words(tree: list) -> list:
    out = [""]
    for seg in tree:
        alts = [seg] if isinstance(seg, str) else seg.words() if isinstance(seg, _Seq) \
            else [x for t in seg for x in _brace_words(t)]
        out = [o + x for o in out for x in alts]
    return out


def braces(raw: str, spent: list) -> list:
    """eg1 R7: the words an unquoted brace list in the masked word `raw` gives, in bash's order
    (`a{b,c}` is `ab ac`; `{.git,}` is `.git`, the empty word dropped as bash drops it), each
    unmasked; [the word] where it holds none. R13: a sequence form too (`_Seq`). `spent[0]`
    counts the words lists gave, and past `BRACE_BOUND` `_Braces` is raised. A word that
    holds a pair with `..` that is no sequence form leads with `BRACE_MARK`."""
    return [w.translate(_UNMASK) for w in _brace_list(raw, spent)]


def _brace_list(raw: str, spent: list) -> list:
    """`braces`, its words left masked."""
    if "{" not in raw or ("," not in raw and ".." not in raw):
        return [raw]
    pairs, odd = _brace_pairs(raw), []
    if not pairs:
        return [raw]
    try:
        tree = _brace_tree(raw, pairs, 0, len(raw), odd)
        n = _brace_count(tree)
    except RecursionError:
        raise _Braces(raw[:80].translate(_UNMASK)) from None
    mark = BRACE_MARK if odd else ""
    if len(tree) < 2 and all(isinstance(t, str) for t in tree):
        return [mark + raw]
    spent[0] += n
    if spent[0] > BRACE_BOUND:
        raise _Braces(raw[:80].translate(_UNMASK))
    return [mark + w for w in _brace_words(tree) if w]


_UNRESOLVED = "$`*?[{" + BRACE_MARK


def _resolve(word: str, cwd, env) -> str | None:
    if not word or word == "-" or "\0" in word or any(c in word for c in _UNRESOLVED):
        return None
    word = _tilde(word, env)
    if word is None:
        return None
    if os.path.isabs(word):
        return os.path.normpath(word)
    return os.path.normpath(os.path.join(cwd, word)) if cwd else None


def _py_literals(code: str) -> list:
    if "open(" not in code and "write_" not in code:
        return []
    out, at, unclosed = [], 0, {"'": 0, '"': 0}
    while quote := _QUOTE.search(code, at):
        q, at = quote.group(), quote.end()
        if quote.start() >= unclosed[q]:        # a quote before it found no end: nor does this one
            m = _LITERAL[q].match(code, quote.start())
            if m.group(2):
                out.append(m.group(1))
                at = m.end()
            else:
                unclosed[q] = m.end()
    return out


def _copy_args(name: str, args: list):
    """(sources, the `-t` folder or None, the last plain word or None) of `cp`, `mv` or
    `install`; the last word is a source too where a `-t` names the folder."""
    srcs, tdir, i, done = [], None, 0, False
    while i < len(args):
        a = args[i]
        if done or not a.startswith("-") or a == "-":
            srcs.append(a)
        elif a == "--":
            done = True
        elif a.startswith("--t") and "--target-directory".startswith(a.split("=", 1)[0]):
            if "=" in a:                  # sw2b fix 1: a long option may be cut short
                tdir = a.split("=", 1)[1]
            else:
                tdir = args[i + 1] if i + 1 < len(args) else None
                i += 1
        elif a in _TAKES.get(name, ()):
            i += 1
        elif not a.startswith("--"):      # sw2b fix 1: a `t` anywhere in a group of the
            for j, c in enumerate(a[1:], 2):                  # command's own flags
                if c not in _SHORT.get(name, ""):
                    break
                if c == "t" or "-" + c in _TAKES.get(name, ()):
                    word = a[j:] or (args[i + 1] if i + 1 < len(args) else None)
                    if c == "t":
                        tdir = word
                    i += not a[j:]
                    break
        i += 1
    return srcs, tdir


def _copy_like(name: str, args: list, cwd, env):
    """(sources, destinations) of `cp`, `mv`, `install` or `ln` (n187: `ln` with one source
    links it into the folder by its name)."""
    srcs, tdir = _copy_args(name, args)
    if tdir is not None:
        return srcs, [os.path.join(tdir, os.path.basename(s.rstrip("/"))) for s in srcs]
    if len(srcs) < 2:
        return srcs, [os.path.basename(s.rstrip("/")) for s in srcs if name == "ln"]
    dst, srcs = srcs[-1], srcs[:-1]
    r = _resolve(dst, cwd, env)
    if r is not None and os.path.isdir(r):
        return srcs, [os.path.join(dst, os.path.basename(s.rstrip("/"))) for s in srcs]
    return srcs, [dst]


_GIT_TAKES = frozenset({"-C", "-c", "--config-env", "--git-dir", "--work-tree", "--namespace",
                        "--super-prefix", "--attr-source"})    # g8a R8: each takes an operand


def git_words(args: list) -> tuple:
    """g8a R8: (globals, sub, rest) of git's words: each option before the subcommand with its
    operand or None (one of `_GIT_TAKES` not attached with `=` takes the next word; any other
    word that opens with `-` is a flag alone), the subcommand or "", the words after it."""
    i, globs = 0, []
    while i < len(args) and args[i].startswith("-"):
        if args[i] in _GIT_TAKES and i + 1 < len(args):
            globs.append((args[i], args[i + 1]))
            i += 2
        else:
            globs.append((args[i], None))
            i += 1
    return globs, (args[i] if i < len(args) else ""), args[i + 1:]


def _git_paths(args: list):
    """(the `-C` words, the removal's words) of a `git rm`, `git restore` or `git checkout --`."""
    globs, sub, rest = git_words(args)
    chdirs = [v for o, v in globs if o == "-C" and v is not None]
    if not sub:
        return chdirs, []
    if sub in ("rm", "restore"):
        return chdirs, [a for a in rest if not a.startswith("-")]
    if sub == "checkout" and "--" in rest:
        return chdirs, rest[rest.index("--") + 1:]
    return chdirs, []


GIT_WRITE, GIT_TREE, GIT_ALL = "git-write", "git-tree", "git-all"   # eg5 R6: the gate's kinds
GIT_KINDS = frozenset({GIT_WRITE, GIT_TREE, GIT_ALL})
_FORCED = frozenset({"-f", "--force", "--discard-changes", "-m", "--merge"})
_STASH_READS = frozenset({"list", "show", "drop", "clear", "create", "store"})
_HARD = frozenset({"--hard", "--merge", "--keep"})
_ORPHAN = frozenset({"--orphan"})   # eg5 R20: `switch --orphan` removes every tracked file


def _pathspec(p: str) -> str:
    """eg5 R6: a pathspec's kind: `sub` for one naming a folder's whole tree or matching by a
    glob (`.`, a trailing `/`, `*`, `?`, `[`), `all` for a magic one (`:/`, `:(top)`), else
    `path`, one path the gate judges as a write (a folder by that name is judged as `sub`)."""
    if p.startswith(":"):
        return "all"
    if p in (".", "./") or p.endswith("/") or any(c in p for c in "*?["):
        return "sub"
    return "path"


# eg5 R12 F4: each named verb's options as git's option parser knows them: its short flags that
# take nothing, those that take an operand (attached or the next word), then its long ones, 0
# for none, 1 for an operand attached or the next word, 2 for one attached alone
_OPTS = {
    "reset": ("qpN", "",
              {"quiet": 0, "soft": 0, "mixed": 0, "hard": 0, "merge": 0, "keep": 0,
               "recurse-submodules": 2, "patch": 0, "intent-to-add": 0, "refresh": 0,
               "pathspec-from-file": 1, "pathspec-file-nul": 0}),
    "checkout": ("qftldmp23", "bB",
                 {"quiet": 0, "progress": 0, "force": 0, "ours": 0, "theirs": 0, "track": 2,
                  "guess": 0, "detach": 0, "orphan": 1, "ignore-skip-worktree-bits": 0,
                  "merge": 0, "conflict": 1, "patch": 0, "ignore-other-worktrees": 0,
                  "overwrite-ignore": 0, "recurse-submodules": 2, "overlay": 0,
                  "pathspec-from-file": 1, "pathspec-file-nul": 0}),
    "switch": ("dfmqt", "cC",
               {"create": 1, "force-create": 1, "detach": 0, "guess": 0, "force": 0,
                "discard-changes": 0, "merge": 0, "conflict": 1, "quiet": 0, "progress": 0,
                "track": 2, "orphan": 1, "ignore-other-worktrees": 0, "recurse-submodules": 2}),
    "restore": ("pWSqm23", "s",
                {"source": 1, "patch": 0, "worktree": 0, "staged": 0, "quiet": 0, "progress": 0,
                 "ours": 0, "theirs": 0, "merge": 0, "conflict": 1, "ignore-unmerged": 0,
                 "ignore-skip-worktree-bits": 0, "recurse-submodules": 2, "overlay": 0,
                 "pathspec-from-file": 1, "pathspec-file-nul": 0}),
}
_ALIAS_DEPTH = 8


def _long(name: str, longs: dict) -> tuple:
    """(the long option `name` names, what it takes) as git resolves it: the exact name or its
    one unique prefix, each option's `no-` form too; (None, 0) for none or several."""
    table = {}
    for k, t in longs.items():
        table[k] = t
        table.setdefault(k[3:] if k.startswith("no-") else "no-" + k, 0)
    if name in table:
        return name, table[name]
    hits = [k for k in table if k.startswith(name)] if name else []
    return (hits[0], table[hits[0]]) if len(hits) == 1 else (None, 0)


def _operands(rest: list, bare: str, takes: str, longs: dict) -> tuple:
    """eg5 R12 F4: (the flags, the plain words, the words after `--`, whether every option is
    known) of a git subcommand's words, read as git reads them: bundled short flags (`-qf`)
    split, an operand attached (`-bnew`, `--source=X`) or the next word taken, a long option's
    unique prefix (`--har`) resolved. Each flag is named whole (`-q`, `--hard`)."""
    shorts = dict.fromkeys(bare, 0)
    shorts.update(dict.fromkeys(takes, 1))
    flags, plain, after, known, i = [], [], [], True, 0
    while i < len(rest):
        a = rest[i]
        if a == "--":
            after = rest[i + 1:]
            break
        if a == "--end-of-options":
            plain += rest[i + 1:]
            break
        if a.startswith("--"):
            name, eq, _ = a[2:].partition("=")
            full, takes = _long(name, longs)
            if full is None:
                known = False
            else:
                flags.append("--" + full)
                if takes == 1 and not eq:
                    i += 1
        elif a.startswith("-") and a != "-":
            for j in range(1, len(a)):
                c = a[j]
                if c not in shorts:
                    known = False
                    break
                flags.append("-" + c)
                if shorts[c] == 1:
                    if j + 1 == len(a):
                        i += 1                    # its operand is the next word
                    break
        else:
            plain.append(a)
        i += 1
    return flags, plain, after, known


def _git_alias(globs: list, sub: str):
    """eg5 R12 F4: the words of the alias a line's own `-c alias.<sub>=` defines for its
    subcommand; None where the line defines none; False where the reader cannot read it (a
    `--config-env` one, a `!` one run by the shell, one that does not split)."""
    found = None
    if not sub:
        return None
    for o, v in globs:
        if o == "-c" and v is not None:
            k, _, val = v.partition("=")
            env = False
        elif o == "--config-env" and v is not None:
            k, val, env = v.partition("=")[0], "", True
        elif o.startswith("--config-env="):
            k, val, env = o[len("--config-env="):].partition("=")[0], "", True
        else:
            continue
        if k.casefold() == "alias." + sub.casefold():
            found = (env, val)
    if found is None:
        return None
    env, val = found
    if env or not val.strip() or val.lstrip().startswith("!"):
        return False
    try:
        words = shlex.split(val)
    except ValueError:
        return False
    return words or False


def git_overwrites(args: list, depth: int = 0) -> tuple:
    """eg5 R6: (the `-C` words, the paths a `git checkout` or `git restore` writes, the
    pathspecs that name a folder's tree or a glob, whether the line writes trees the line does
    not name): `reset --hard`, `--merge`, `--keep`; `checkout` and `switch` with `-f`,
    `--force`, `--discard-changes`, `-m` or `--merge`, a forced one that makes a branch (R19),
    `switch --orphan` (R20); `checkout` and `restore` of paths (a
    `restore --staged` without `--worktree` writes none); `stash` but `list`, `show`, `drop`,
    `clear`, `create`, `store`; `revert` but `--quit`; a `--pathspec-from-file` and a magic
    pathspec. R12 F4: flags read as git reads them (bundled, abbreviated), an alias the line's
    own `-c` defines expanded; where the reader cannot decide (an option of a named verb it does
    not know, an alias it cannot read), the line writes trees it does not name."""
    globs, sub, rest = git_words(args)
    chdirs = [v for o, v in globs if o == "-C" and v is not None]
    for o, v in globs:                    # `--work-tree`: git writes that tree, not the folder's
        if o == "--work-tree" and v is not None:
            chdirs.append(v)
        elif o.startswith("--work-tree="):
            chdirs.append(o.split("=", 1)[1])
    alias = _git_alias(globs, sub)
    if alias is not None:                 # R12 F4: `git -c alias.r='reset --hard' r`
        if alias is False or depth >= _ALIAS_DEPTH:
            return chdirs, [], [], True
        flat = [w for o, v in globs for w in ((o,) if v is None else (o, v))]
        return git_overwrites(flat + alias + rest, depth + 1)
    paths: list = []
    trees: list = []
    whole = False
    if sub in ("reset", "switch"):
        flags, _plain, _after, known = _operands(rest, *_OPTS[sub])
        whole = not known or bool(set(flags) & (_HARD if sub == "reset" else _FORCED | _ORPHAN))
    elif sub == "stash":
        verb = rest[0] if rest and not rest[0].startswith("-") else "push"
        whole = verb not in _STASH_READS
    elif sub == "revert":
        whole = not rest or any(a != "--quit" for a in rest)
    elif sub in ("checkout", "restore"):
        flags, plain, after, known = _operands(rest, *_OPTS[sub])
        if "--pathspec-from-file" in flags or not known:
            whole = True
        if sub == "restore":
            if ({"-S", "--staged"} & set(flags)) and not ({"-W", "--worktree"} & set(flags)):
                return chdirs, [], [], False
            specs = plain + after
        elif after:
            specs = after                      # `checkout [<tree-ish>] -- <paths>`
        elif {"-b", "-B", "--orphan"} & set(flags):
            specs = []                         # a new branch: its start point is no path
            whole = whole or bool(_FORCED & set(flags))   # R19: forced, with or without one
        else:
            specs = plain[1:] if len(plain) > 1 else plain   # one word: a branch or a path
            whole = whole or bool(_FORCED & set(flags))
            if not plain and ({"-p", "--patch"} & set(flags)):
                whole = True
        if sub == "restore" and not specs and ({"-p", "--patch"} & set(flags)):
            whole = True
        for p in specs:
            kind = _pathspec(p)
            if kind == "all":
                whole = True
            elif kind == "sub":
                trees.append(p if p in (".", "./") or p.endswith("/") else ".")
            else:
                paths.append(p)
    return chdirs, paths, trees, whole


_MAKES = {"touch": frozenset({"-r", "-t", "-d", "--reference", "--date"}),
          "mkdir": frozenset({"-m", "--mode"})}   # eg1 R9: what they make, each a `create`
_INIT_TAKES = frozenset({"-b", "--initial-branch", "--separate-git-dir", "--template",
                         "--object-format", "--ref-format"})
_CLONE_TAKES = frozenset({"-b", "--branch", "-o", "--origin", "-c", "--config", "--depth",
                          "--reference", "--reference-if-able", "--template", "-u",
                          "--upload-pack", "--separate-git-dir", "--shallow-since",
                          "--shallow-exclude", "-j", "--jobs", "--filter", "--server-option",
                          "--bundle-uri", "--ref-format"})


def _made(name: str, args: list) -> list:
    """eg1 R9: the words `touch` or `mkdir` makes, an option's operand left out."""
    out, i, takes = [], 0, _MAKES[name]
    while i < len(args):
        a = args[i]
        if a in takes:
            i += 1
        elif a and (not a.startswith("-") or a == "-"):
            out.append(a)
        i += 1
    return out


def _installs_dirs(args: list) -> bool:
    """eg1 R9: True for an `install -d` (`--directory`, or a `d` in a group of its flags)."""
    for a in args:
        if a == "--":
            return False
        if a == "--directory":
            return True
        if a.startswith("-") and not a.startswith("--") and "d" in a[1:]:
            if not set(a[1:a.index("d")]) & set("tmogS"):     # no operand's flag before it
                return True
    return False


def git_makes(args: list, gitdir: str | None = None) -> tuple:
    """eg1 R9: (the `-C` words, the repositories a `git init` or `git clone` writes, each the
    `.git` entry of a folder): `init`'s folder argument, else `.`; `clone`'s second word, else
    the name it takes from the source's last part; each `<folder>/.git`. R11: with `--bare`
    (or clone's `--mirror`) the folder itself is the repository, and a `--git-dir` (either
    spelling) or a leading `GIT_DIR=` (`gitdir`) names it, as git reads it after `-C`."""
    globs, sub, rest = git_words(args)
    chdirs = [v for o, v in globs if o == "-C" and v is not None]
    for o, v in globs:
        if o == "--git-dir" and v is not None:
            gitdir = v
        elif o.startswith("--git-dir="):
            gitdir = o.split("=", 1)[1]
    if sub not in ("init", "clone"):
        return chdirs, []
    bare = "--bare" in rest or (sub == "clone" and "--mirror" in rest)
    named = [gitdir] if gitdir else []
    takes, plain, i = (_INIT_TAKES if sub == "init" else _CLONE_TAKES), [], 0
    while i < len(rest):
        a = rest[i]
        if a in takes:
            i += 1
        elif a == "--":
            plain += rest[i + 1:]
            break
        elif not a.startswith("-"):
            plain.append(a)
        i += 1
    if sub == "init":
        d = plain[-1] if plain else "."
        return chdirs, named or [d if bare else os.path.join(d, ".git")]
    if len(plain) > 1:
        d = plain[1]
    elif plain:
        name = plain[0].rstrip("/")
        name = name[:-5] if name.endswith("/.git") else name
        name = re.split(r"[/:]", name)[-1]
        name = name[:-4] if name.endswith(".git") else name
        d = (name + ".git" if bare else name) if name else None
    else:
        d = None
    made = [d if bare else os.path.join(d, ".git")] if d else []
    return chdirs, named + made


def _git_dir_set(pre) -> str | None:
    """eg1 R11: the value of the last `GIT_DIR=` among the words before a command."""
    got = None
    for w in pre or ():
        if w.startswith("GIT_DIR="):
            got = w[len("GIT_DIR="):]
    return got


_GLOB = re.compile(r"[*?[]")


def _contents(word: str) -> bool:
    """eg1 R12: True where a copy's source word brings a folder's contents (`src/.`, a BSD
    `src/`) or is a glob whose last part can match a dot entry (`src/.*`, `src/.g*`)."""
    if word.endswith("/") or word == "." or word.endswith("/."):
        return True
    last = os.path.basename(word)
    return last.startswith(".") and bool(_GLOB.search(last)) and any(
        fnmatch.fnmatchcase(n, last) for n in (".git", ".claude"))


def into(name: str, args: list, cwd, env) -> list:
    """eg1 R10, R12: the paths a `cp`, `mv` or `ln` in the folder `cwd` would make that the
    edit gate judges as a `create`. A destination that is a `.claude` entry brings the source's
    `edit-gates` there (R10); a source's contents (`_contents`) bring its `.git` and its
    `.claude/edit-gates` into the destination folder (R12). Each is listed where the source
    holds it or cannot be read (no word resolved, no such entry, a folder not readable); a
    source that is a file brings none."""
    if name not in ("cp", "mv", "ln"):
        return []
    srcs, tdir = _copy_args(name, args)
    if tdir is not None:
        dst = tdir
    elif len(srcs) > 1:
        dst, srcs = srcs[-1], srcs[:-1]
    elif name == "ln" and srcs:
        dst = "."
    else:
        return []
    d = _resolve(dst, cwd, env)
    if d is None:
        return []
    sym = name == "ln" and any(a in ("-s", "--symbolic") or (
        a.startswith("-") and not a.startswith("--") and "s" in a[1:]) for a in args)
    out = []
    for s in srcs:
        if _contents(s) and name != "ln":
            where, src = d, (os.path.dirname(s) or ".") if _GLOB.search(
                os.path.basename(s)) else s
            names = (".git", os.path.join(".claude", "edit-gates"))
        else:
            where = os.path.join(d, os.path.basename(s.rstrip("/"))) if (
                tdir is not None or os.path.isdir(d)) else d
            if os.path.basename(where).casefold() != ".claude":
                continue
            src, names = s, ("edit-gates",)
        at = os.path.dirname(where) if sym else cwd       # a link's source is read from it
        r = _resolve(src, at, env) if at else None
        if r is not None and os.path.lexists(r) and not os.path.isdir(r):
            continue                      # a file brings no entry
        seen = r is not None and os.path.isdir(r) and os.access(r, os.R_OK | os.X_OK)
        out += [os.path.join(where, n) for n in names
                if not seen or os.path.lexists(os.path.join(r, n))]
    return out


def bash_targets(command: str, cwd, env, depth: int = 0, bash3: bool = False,
                 ticks: bool = True) -> list:
    """[(`write` or `remove`, a path or None)] in the line's order, then (`split`, None) where
    `shlex` stops splitting after a command; ValueError where it cannot read the first (g5 r1 F3).
    Where bash 3.2's reading, or the one that masks no pattern's `)` in backticks, masks the
    line otherwise, its targets follow (g5 r2, r3)."""
    return [(k, p) for k, p, _, _ in _strict(command, cwd, env, depth, bash3, ticks, set())
            if k != "create" and k not in GIT_KINDS]   # eg1 R9, eg5 R6: the edit gate's alone


class _Bound(Exception):
    """r2 R1: the strict reading judged past a bound on one line; `path` is the target it
    stopped at. Never a ValueError, which would leave the line to the loose reading. g8a R6:
    the walk raises it too, for substitutions nested past `_NEST`."""

    def __init__(self, path):
        super().__init__(path)
        self.path = path


class _Paid:
    """r2 R1: one line's strict reading so far, inner lines and other readings included: its
    judgements (targets times folder states), the distinct paths they named, and each text it
    split, kept so a `-c` line read in many folders is split once (the same words each time)."""
    __slots__ = ("n", "paths", "parsed")

    def __init__(self):
        self.n, self.paths, self.parsed = 0, set(), {}


def _parse(command: str, bash3: bool, ticks: bool) -> tuple:
    """(text, heredoc bodies, whether each delimiter is quoted, each heredoc's operator, the other
    readings to try): what the walk reads before it stands in a folder (g8a: the commands are
    split by `_split`, a text at a time, a substitution's included)."""
    text, bodies, quoted, opers = _here_scan(command)
    first = ticks and not bash3
    if not first or not ("case" in text or ("$(" in text and "${" in text)):
        return text, bodies, quoted, opers, []    # fix (b): by _mask's code the masks agree
    m0 = _mask(text)
    other = [r for r in ((True, True), (False, False)) if first and _mask(text, *r) != m0]
    return text, bodies, quoted, opers, other


def _strict(command: str, cwd, env, depth: int, bash3: bool, ticks: bool, stood: set,
            paid: _Paid | None = None) -> list:
    """`_strict_read`, past Python's own recursion limit `_Bound` too (g8a r1 F4: R2, nothing
    but `_Bound` comes out, and every gate fails closed on it)."""
    try:
        return _strict_read(command, cwd, env, depth, bash3, ticks, stood, paid)
    except RecursionError:
        raise _Bound(command[:80]) from None


def _strict_read(command: str, cwd, env, depth: int, bash3: bool, ticks: bool, stood: set,
                 paid: _Paid | None = None) -> list:
    """`bash_targets` with each target's word and the folder it was read in (g6 R2):
    [(kind, path, word, folder)], `word` None where a folder state other than the followed
    one judged it again (r2 R4); each folder the reading stood in goes in `stood`. Past
    `_STRICT_READS` judgements or `_STRICT_BOUND` distinct paths on the line it raises
    `_Bound`, counted as it reads (r2 R1). g8a R3: it reads the line through `_walk`."""
    paid = _Paid() if paid is None else paid
    paid.parsed["braces"] = True          # eg1 R7: the target reading expands a brace form
    if (command, bash3, ticks) not in paid.parsed:
        paid.parsed[command, bash3, ticks] = _parse(command, bash3, ticks)
    text, bodies, quoted, opers, other = paid.parsed[command, bash3, ticks]
    found: list = []

    def add(kind, word, at):
        path = _resolve(word, at, env)
        paid.n += 1                       # r2 R1: a line it cannot afford to read is denied
        if (kind, path) not in paid.paths:
            paid.paths.add((kind, path))
        if paid.n > _STRICT_READS or len(paid.paths) > _STRICT_BOUND:
            raise _Bound(path or word)
        found.append((kind, path, word, at))
    for s in _walk(text, bodies, quoted, opers, [(cwd, ())], 0, env, depth, bash3, ticks,
                   paid.parsed):
        if s.why == "split":
            if s.first:                   # g5 r1 F3: the first command unread
                if not _others(command, cwd, env, depth, other, found, stood, paid):
                    raise s.err
                return found + [("split", None, None, None)]
            found.append(("split", None, None, None))
            continue
        if s.why:                         # g8a R7: `eval`, `below`, `piped`: no word read here
            continue
        heres = s.heres
        stood.update(heres)
        for o in s.outs:
            if o.strip("`"):
                for h in heres:
                    add("write", o.strip("`"), h)
                    if h != heres[0]:     # r2 R4: one credit a word and command (see below)
                        found[-1] = found[-1][:2] + (None,) + found[-1][3:]
        if s.name is None or s.name in _CDS:
            continue
        plain = [a for a in s.args if a and not a.startswith("-")]
        for h in heres:
            n = len(found)
            _judge(s.name, s.args, plain, h, s.mine, env, depth, stood, add, found, paid,
                   s.script, s.pre)
            if h != heres[0]:             # r2 R4: a word judged in several folder states is one
                found[n:] = [(k, p, None, a) for k, p, _, a in found[n:]]  # credit, the followed
                                          # state's, as db19d51 judged it: never one per state
    _others(command, cwd, env, depth, other, found, stood, paid)  # each reading's targets once
    return found


_CAP_STATES = 16                          # r1 R1: a line's folder states, at most
_STRICT_BOUND = 4096                      # r2 R1: distinct paths the strict reading judges
_STRICT_READS = 65536                     # r2 R1: its judgements, a path judged again included


def _move(name: str, args: list, s: tuple, env) -> tuple:
    """The (folder, pushd stack) after one `cd`, `pushd` or `popd` (r1 F1: popd goes back to
    pushd's folder, else to none)."""
    f, pushed = s
    if name == "popd":
        return (pushed[-1], pushed[:-1]) if pushed and not args else (None, pushed)
    to = _resolve(args[0], f, env) if len(args) == 1 else _tilde("~", env) if not args else None
    return to, pushed + (f,) if name == "pushd" else pushed


def _states(st: list, fa: int):
    """`st` without repeats, at most `_CAP_STATES`, keeping the first and the `fa`th; fa's index."""
    first, follow = st[0], st[fa]
    rest = [x for x in dict.fromkeys(st) if x != first and x != follow]
    keep = {first, follow, *rest[:_CAP_STATES - 2]}
    order = [x for x in dict.fromkeys(st) if x in keep]
    return order, order.index(follow)


def _judge(name, args, plain, here, mine, env, depth, stood, add, found, paid,
           script=None, pre=None) -> None:
    """Adds the targets of one command, its words read in `here`; `script` is a shell's, as
    the walk read it (g8a R5)."""
    if script is not None:
        if depth == 0:
            try:
                found += _strict(script, here, env, depth + 1, False, True, stood, paid)
            except ValueError:            # g6 R6: the inner line is unread, the outer judged
                found.append(("split", None, None, None))
    elif name == "tee":
        for a in plain:
            add("write", a, here)
    elif (name == "sed" and any(_SED_I.match(a) for a in args)) or \
            (name == "perl" and any(_PERL_I.match(a) for a in args)):
        for a in plain:
            add("write", a, here)
    elif name in _TAKES:
        srcs, dsts = _copy_like(name, args, here, env)
        for d in dsts:
            add("write", d, here)
        for p in into(name, args, here, env):     # eg1 R10, R12: what a copy brings
            add("create", p, here)
        if name == "mv":
            for s in srcs:
                add("remove", s, here)
        if name == "install" and _installs_dirs(args):        # eg1 R9: each folder it makes
            for s in srcs:
                add("create", s, here)
    elif name in _MAKES:                  # eg1 R9: what `touch` and `mkdir` make
        for a in _made(name, args):
            add("create", a, here)
    elif name in ("rm", "unlink"):
        for a in plain:
            add("remove", a, here)
    elif name == "git":
        chdirs, paths = _git_paths(args)
        at = here
        for d in chdirs:
            at = _resolve(d, at, env)
        for p in paths:
            add("remove", p, at)
        for g in git_makes(args, _git_dir_set(pre))[1]:   # eg1 R9, R11: the `.git` entry
            add("create", g, at)
        wdirs, writes, trees, whole = git_overwrites(args)   # eg5 R6: what the verb overwrites
        wat = here
        for d in wdirs:                   # its `-C` words, then a `--work-tree`
            wat = _resolve(d, wat, env) if wat else None
        for p in writes:
            add(GIT_WRITE, p, wat)
        for p in trees:
            add(GIT_TREE, p, wat)
        if whole:
            add(GIT_ALL, ".", wat)
    elif _PY.match(name):
        codes = list(mine)
        if "-c" in args and args.index("-c") + 1 < len(args):
            codes.append(args[args.index("-c") + 1])
        for code in codes:
            for s in _py_literals(code):
                if s:
                    add("write", s, here)


def _others(command: str, cwd, env, depth: int, other: list, found: list, stood: set,
            paid: _Paid) -> int:
    """Adds to `found` each other reading's targets it lacks; how many readings read the line."""
    read = 0
    for r in other:
        try:
            have = {f[:2] for f in found}
            found += [f for f in _strict(command, cwd, env, depth, *r, stood, paid)
                      if f[:2] not in have]
            read += 1
        except ValueError:
            pass
    return read


# ---- g8a: the one walk of a line's commands ---------------------------------------------

class Cmd(NamedTuple):
    """g8a R2: one command a line runs. `name` is the command word's base name as written, ""
    for a command of assignments alone; `pre` the words before it; `heres` the folders it may
    run in, the followed one first, None for one not resolved; `level` 0, or 1 in a first-level
    shell's script."""
    name: str
    args: list
    pre: list
    heres: list
    level: int


class Unread(NamedTuple):
    """g8a R7: a part not read: `why` is `split`, `eval`, `below` or `piped`; since the fix of
    the read, `runner` (the words after a shell's `-c` cluster in a command that is no shell:
    `timeout 9 sh -c 'x'`) and `data` (a heredoc's body the walk reads as no shell's script)."""
    why: str
    text: str


class _Step:
    """One thing the walk met: a command (`why` "") or a part it did not read; `word` the command
    word as written (ux1 fix of review 2: `./grep` is no `grep`)."""
    __slots__ = ("why", "text", "err", "first", "top", "pre", "name", "args", "outs", "heres",
                 "mine", "script", "level", "st", "fa", "word")

    def __init__(self, why="", **kw):
        self.why = why
        for k in self.__slots__[1:]:
            setattr(self, k, kw.get(k))


def _here_scan(text: str):
    """`_heredocs` for the walk (g8a): a `<<` in quotes, in a comment or in `$((` opens no
    heredoc, and a `$(` in double quotes quotes afresh. (text, bodies, whether each delimiter is
    quoted, each operator as written)."""
    if "<<" not in text:                  # fix (b): no heredoc, nothing to scan
        return text, [], [], []
    out, bodies, quoted, opers = [], [], [], []
    stack, pending, i, n, word = ["t"], [], 0, len(text), True
    while i < n:
        c, top = text[i], stack[-1]
        if top == "s":
            if c == "'":
                stack.pop()
        elif c == "\\":
            out.append(text[i:i + 2])
            i, word = i + 2, False
            continue
        elif top == "d":
            if c == '"':
                stack.pop()
            elif text.startswith("$(", i) and not _arith(text, i):
                stack.append("u")
                out.append("$(")
                i, word = i + 2, True
                continue
        elif top in "am":                 # arithmetic (`m` its `$((`): no heredoc, no quote
            if c == "(":
                stack.append("a")
            elif c == ")" and top == "a":
                stack.pop()
            elif c == ")" and text.startswith("))", i):
                stack.pop()
                out.append("))")
                i += 2
                continue
        elif c == "#" and word:
            j = text.find("\n", i)
            j = n if j < 0 else j
            out.append(text[i:j])
            i = j
            continue
        elif c in "'\"":
            stack.append("s" if c == "'" else "d")
        elif _arith(text, i):             # r1 F3: arithmetic only where the shells read it
            stack.append("m")
            out.append("$((")
            i, word = i + 3, False
            continue
        elif text.startswith("$(", i):
            stack.append("u")
            out.append("$(")
            i, word = i + 2, True
            continue
        elif c == "(" and word and text.startswith("((", i) and \
                _arith_close(text, i + 2) is not None:    # n174 (n132): `((`, arithmetic
            stack.append("m")
            out.append("((")
            i, word = i + 2, False
            continue
        elif text.startswith("$[", i) and "]" in text[i:]:    # n174 (n132): `$[`, arithmetic
            j = text.index("]", i) + 1
            out.append(text[i:j])
            i, word = j, False
            continue
        elif c == "(":
            stack.append("w" if out and out[-1][-1:] in ("<", ">", "=") else "p")
        elif c == ")" and len(stack) > 1:
            if stack.pop() in "uw":       # n174: a `$(`'s, `<(`'s or `a=(`'s `)` ends no word
                out.append(c)
                i, word = i + 1, False
                continue
        elif c == "<":
            m = _HEREDOC.match(text, i)
            if m:
                delim = next(g for g in (m.group(2), m.group(3), m.group(4)) if g is not None)
                pending.append((len(bodies), m.group(1) == "-", delim))
                bodies.append("")
                quoted.append(m.group(4) is None or "\\" in m.group(0))
                opers.append(m.group(0))
                out.append(" " + _PH % (len(bodies) - 1) + " ")
                i, word = m.end(), True
                continue
        if c == "\n" and pending and stack[-1] not in "sd":
            out.append(c)
            i += 1
            for idx, strip, delim in pending:
                body = []
                while i < n:
                    j = text.find("\n", i)
                    j = n if j < 0 else j
                    line, i = text[i:j], j + 1
                    if (line.lstrip("\t") if strip else line) == delim:
                        break
                    body.append(line)
                bodies[idx] = "\n".join(body)
            pending, word = [], True
            continue
        out.append(c)
        word = c in " \t\n;&|()<>"
        i += 1
    return "".join(out), bodies, quoted, opers


def _tick_end(text: str, i: int) -> int:
    """The index of the backtick that closes one opened before `i`, or the text's end."""
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == "`":
            return i
        i += 1
    return len(text)


def _arith_close(text: str, i: int):
    """g8a r1 F3: the index past the `))` that closes a `$((` opened before `i` where bash and
    zsh read it as arithmetic, its two closing parens adjacent; else None: `$((cmd) )` is a
    substitution holding a subshell, and so is a `$((` that never closes (it refuses more)."""
    d, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "(":
            d += 1
        elif c == ")":
            if not d:
                return i + 2 if text.startswith("))", i) else None
            d -= 1
        i += 1
    return None


def _arith(text: str, i: int) -> bool:
    """Whether the `$((` at `i` is arithmetic (`_arith_close`)."""
    return text.startswith("$((", i) and _arith_close(text, i + 3) is not None


def _brace_end(text: str, i: int, bash3: bool, depth: int) -> int:
    """The index past the `}` that closes a `${` opened before `i`: a paren in it is a word's."""
    n, lvl = len(text), 1
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
        elif c == "'":
            j = text.find("'", i + 1)
            i = n if j < 0 else j + 1
        elif _arith(text, i):
            i = _arith_close(text, i + 3)
        elif text.startswith("$(", i):
            i = _sub_end(text, i + 2, bash3, depth + 1) + 1
        elif text.startswith("${", i):
            lvl, i = lvl + 1, i + 2
        elif c == "`":
            i = _tick_end(text, i + 1) + 1
        else:
            i += 1
            if c == "}":
                lvl -= 1
                if not lvl:
                    return i
    return n


def _sub_end(text: str, i: int, bash3: bool, depth: int) -> int:
    """The index of the `)` that closes a `$(` opened before `i`, or the text's end (g8a R6):
    quoting starts afresh; a `case` pattern's `)` and one in a `${` close nothing, where bash 3.2
    reads otherwise (`bash3`); past `_NEST` nested substitutions it raises `_Bound`. n424: the
    word after `function NAME` starts a command, so a `case` in its `{` body is counted, and a
    word after a redirection operator (`>`, `&>`, `>&`, `>|`) starts none."""
    if depth > _NEST:
        raise _Bound(text[:80])
    n, par, cases, quote, word, cmd = len(text), 0, 0, None, True, True
    fn, rd = False, -2                    # n424: after `function`; the last `<` or `>`
    while i < n:
        c = text[i]
        if quote in ("'", "$'"):
            if c == "\\" and quote == "$'":
                i += 1
            elif c == "'":
                quote = None
            i += 1
            continue
        if c == "\\":
            i, word = i + 2, False
            continue
        if _arith(text, i):
            i, word = _arith_close(text, i + 3), False
            continue
        if text.startswith("$(", i):
            i, word = _sub_end(text, i + 2, bash3, depth + 1) + 1, False
            continue
        if c == "`":
            i, word = _tick_end(text, i + 1) + 1, False
            continue
        if quote == '"':
            quote = None if c == '"' else quote
            i += 1
            continue
        if text.startswith("${", i) and not bash3:
            i, word = _brace_end(text, i + 2, bash3, depth), False
            continue
        if word and c == "#":
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if word and c not in " \t\n;&|()<>":
            m = _KEY.match(text, i) if cmd and not bash3 else None
            w = m.group() if m else ""
            cases += (w == "case") - (w == "esac" and cases > 0)
            cmd, fn = w in _LEAD or fn, w == "function"
        if c in ";&|()<>\n":
            fn = False
        if c in "'\"":
            quote = c
        elif c == "$" and text[i + 1:i + 2] == "'":
            quote, i = "$'", i + 1
        elif c == "(":
            par, cmd = par + 1, True
        elif c == ")":
            if par:
                par -= 1
            elif not cases:
                return i
            cmd = True                    # a pattern's `)`: its body starts
        elif c in "<>":
            cmd, rd = False, i
        elif c in ";&|\n":
            cmd = c not in "&|" or rd != i - 1    # `>&`, `<&`, `>|`: a redirection still
        word = c in " \t\n;&|()<>"
        i += 1
    return n


def _subst(text: str, body: bool, bash3: bool, depth: int):
    """(the text with each `$(...)`, `$((...))` and backtick pair a placeholder, [(as written,
    the texts to walk)])
    (g8a R6): outside single quotes and comments, in double quotes too; a heredoc's body
    (`body`) knows no quote. `$((` holds none; in backticks one `\\` is taken off."""
    if depth > _NEST:                     # r1 F4: arithmetic nested past the bound too
        raise _Bound(text[:80])
    if "$(" not in text and "`" not in text:     # fix (b): no substitution, nothing to scan
        return text, []
    out, subs, i, n, quote, word = [], [], 0, len(text), None, True
    while i < n:
        c = text[i]
        if quote in ("'", "$'"):
            if c == "\\" and quote == "$'":
                out.append(text[i:i + 2])
                i += 2
                continue
            quote = None if c == "'" else quote
            out.append(c)
            i += 1
            continue
        if c == "\\":
            out.append(text[i:i + 2])
            i, word = i + 2, False
            continue
        if _arith(text, i):               # arithmetic: no command, but a `$(` in it runs
            j = _arith_close(text, i + 3)
            subs.append((text[i:j], [t for _, ts in _subst(text[i + 3:j - 2], True, bash3,
                                                            depth + 1)[1] for t in ts]))
            out.append(_SUB_PH % (len(subs) - 1))
            i, word = j, False
            continue
        if text.startswith("$(", i) or c == "`":
            if c == "`":
                j = _tick_end(text, i + 1)
                inner = re.sub(r"\\([\\`$])", r"\1", text[i + 1:j])
            else:
                j = _sub_end(text, i + 2, bash3, depth + 1)
                inner = text[i + 2:j]
            subs.append((text[i:j + 1], [inner]))
            out.append(_SUB_PH % (len(subs) - 1))
            i, word = j + 1, False
            continue
        if body or quote == '"':
            quote = None if c == '"' and not body else quote
            out.append(c)
            i += 1
            continue
        if c == "#" and word:
            j = text.find("\n", i)
            j = n if j < 0 else j
            out.append(text[i:j])
            i = j
            continue
        if c in "'\"":
            quote = c
        elif c == "$" and text[i + 1:i + 2] == "'":
            quote = "$'"
            out.append("$'")
            i += 2
            continue
        out.append(c)
        word = c in " \t\n;&|()<>"
        i += 1
    return "".join(out), subs


def _split(text: str, bash3: bool, ticks: bool, depth: int, expand: bool = False) -> tuple:
    """(substitutions, `_commands`' yields with their operators, the ValueError or None);
    `expand`: brace forms expanded, the target reading's alone (eg1 R7)."""
    held, subs = _subst(text, False, bash3, depth)
    read, err = [], None
    try:
        for c in _commands(held, bash3, ticks, ops=True, expand=expand):
            read.append(c)
    except ValueError as e:
        err = e
    return subs, read, err


def _head(words: list, whole: set):
    """g8a R4: (the command word's index, whether a reserved word leads, `env -S`'s text or
    None) past reserved words, assignments and wrappers, an operand-taking option's operand
    taken; `command -v` and `env -S` are the command. A word that is a substitution alone
    (its index in `whole`) is passed too: its output may be empty, as the pin read it."""
    lead, run, i, wrap, at = False, True, 0, None, 0
    while i < len(words):
        w = words[i]
        opt = w.startswith("-") and i + 1 < len(words)
        if wrap == "command" and w in ("-v", "-V"):
            return at, lead, None
        if wrap == "env" and w.startswith(("-S", "--split-string")):
            if w in ("-S", "--split-string"):
                return at, lead, words[i + 1] if i + 1 < len(words) else ""
            return at, lead, w[2:] if w.startswith("-S") else w.partition("=")[2]
        if run and (w in _LEAD or (opt and "time" in words[:i])):
            lead = lead or (w in _LEAD and w != "time")
        elif _ASSIGN.match(w) or w in _WRAPPERS or opt or i in whole:
            run = False
        else:
            break
        if w in _WRAPPERS:
            wrap, at = w, i
        elif opt and w in _WRAP_TAKES.get(wrap, ()):
            i += 1
        i += 1
    return i, lead, None


def _script(args: list):
    """g8a R5: a shell's arguments read: (`c`, the `-c` text's index or None), (`file`, the
    script's index) or (`in`, None) where it reads its script from its input."""
    has_c = has_s = False
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            i += 1
            break
        if len(a) < 2 or a[0] not in "-+":
            break
        if a.startswith("--"):
            i += 2 if a in ("--rcfile", "--init-file") else 1
            continue
        has_c = has_c or (a[0] == "-" and "c" in a)
        has_s = has_s or (a[0] == "-" and "s" in a)
        i += 1 + a[1:].lower().count("o")      # `-o x`, `+o x`, `-O x`: an operand each
    if has_c:
        return "c", (i if i < len(args) else None)
    if "-c" in args:                      # g3: the pin's reading, a `-c` after the operand
        k = args.index("-c") + 1
        return "c", (k if k < len(args) else None)
    if has_s or i >= len(args) or args[i] == "-":
        return "in", None
    return "file", i


def _stdout(wr: list):
    """g8h2 F1: (operator, word) of the redirection stdout ends at, of `_commands`' write
    redirections in order; word None where it copies a descriptor; None where there is none."""
    last = None
    for fd, op, word in wr:
        if op in ("&>", "&>>") or op == ">&" and fd is None and word is not None:
            last = (op, word)             # stdout and stderr both (`&>`, `>& f`)
        elif (fd or ("0" if op == "<>" else "1")) == "1":
            last = (op, word)             # `>f`, `1>>f`, `>|f`; `1>&2`, `>&2`: word None
    return last


def _sets(name, pre: list, args: list, lead: bool, top: bool) -> list:
    """g8h2 R2: [(variable, value, or None where it is set otherwise)] of one command at level 0.
    `top`: the line's own shell (depth 0, no subshell, group or function body, no pipeline
    stage, not backgrounded). A command of plain assignments alone and `export X=v` there set
    X to v where v expands nothing; any other assignment the walk sees leaves X unfollowed."""
    plain = lambda v: not any(c in v for c in "$`*?[~\0")    # noqa: E731
    if name is None and not lead and pre and all(_ASSIGN.match(w) for w in pre):
        return [(w.partition("=")[0], w.partition("=")[2] if top and plain(
            w.partition("=")[2]) else None) for w in pre]
    out = [(m.group(1), None) for m in map(_SETS.match, pre) if m]
    if name == "export" and top and not pre and not any(a.startswith(("-", "+")) for a in args):
        out += [(w.partition("=")[0], w.partition("=")[2] if plain(w.partition("=")[2])
                 else None) for w in args if _ASSIGN.match(w)]
    elif name in _DECLARES:
        out += [(m.group(1), None) for m in map(_SETS.match, args) if m]
        out += [(a, None) for a in args if a.isidentifier() and name != "export"]
    elif name in _READS_INTO:
        out += [(a, None) for a in (args[:1] if name in ("for", "select") else args)
                if a.isidentifier()]
    elif name == "printf" and "-v" in args[:-1]:
        out.append((args[args.index("-v") + 1], None))
    return out


def _walk(text: str, bodies: list, quoted: list, opers: list, st: list, fa: int, env,
          level: int, bash3: bool, ticks: bool, cache: dict, depth: int = 0,
          follow: bool = False):
    """g8a R3, the one walk: each command of a text (`_here_scan`'s) and each part not read, in
    the line's order, a substitution's commands right after the command whose word holds them,
    read in a subshell's folder scope at the same level; with `follow` a first-level shell's
    script is walked at level 1 after them. `st`, `fa`: the folder states (r1 R1).
    g8h R1: a body `cat > f` or `tee f` wrote at level 0 to a literal path is the script of a
    later command of the line that runs that path (`ran`), read as `bash <<EOF`'s; the paths
    written are the cache's `written`, emptied where a walk opens a line.
    g8h2 R1: there a word `$X` or `${X}`, alone or a path's leading part, resolves through the
    value the line gave X by `_sets` before it (`vars`), and so does `cd $X`'s (R3); F2: a `>`
    replaces the bodies held for a path, `>>` and `tee -a` add; F3: past `_FOLLOW_BOUND` writes
    and runs on the line, the rest is read as before g8h."""
    if depth > _NEST:
        raise _Bound(text[:80])
    if depth == 0 and level == 0:
        cache["written"], cache["vars"], cache["follows"] = {}, {}, [0]
    written = cache.setdefault("written", {})
    vars_, follows = cache.setdefault("vars", {}), cache.setdefault("follows", [0])
    key = ("split", text, bash3, ticks)
    if key not in cache:                  # eg1 R7: the strict reading's cache expands braces
        cache[key] = _split(text, bash3, ticks, depth, bool(cache.get("braces")))
    subs, read, err = cache[key]
    walked, subshells, pipe, groups = set(), [], [], 0

    def as_script(d):                     # a body as a shell reads it, placeholders handled
        return bodies[d] if quoted[d] else re.sub(
            r"\\([$`\\])|\\\n", lambda m: m.group(1) or "",
            _SUB_RE.sub(_SUB_OUT, _body(cache, bodies[d], bash3, depth)[0]))

    def var(word):                        # g8h2 R1: `$X/f` through the line's X
        m = _VAR_LEAD.match(word or "")
        v = vars_.get(m.group(1) or m.group(2)) if m else None
        return word if v is None else v + word[m.end():]

    def ran(word, folder):                # g8h R4: the bodies written to the path a word names
        p = _resolve(var(word), folder, env)
        if p not in written or follows[0] >= _FOLLOW_BOUND:
            return None
        follows[0] += 1
        return "\n".join(written[p])

    def put(w):
        w = _SUB_RE.sub(lambda m: subs[int(m.group(1))][0], w)
        return _PH_ANY.sub(lambda m: opers[int(m.group(1))], w) if "__g3_" in w else w

    def under(texts, st, fa):
        for t in texts:
            yield from _walk(t, bodies, quoted, opers, list(st), fa, env, level, bash3, ticks,
                             cache, depth + 1, follow)
    for n, (words, outs, before, ins, wr) in enumerate(read):
        if outs is None:                  # r1 F1, r2 F3: a subshell's `cd` and pushd end with it
            if words == "(":
                subshells.append((st, fa))
            elif subshells:
                st, fa = subshells.pop()
            else:                         # a `)` with no `(`: the folder is unknown
                st, fa = [(None, ())], 0
            continue
        if before not in ("|", "|&", "(", ")"):
            pipe = []
        ids = [int(k) for w in words + outs + [t for _, t in ins] for k in _SUB_RE.findall(w)]
        docs = [int(m.group(1)) for m in map(_PH_RE.match, words) if m]
        mine = [bodies[k] for k in docs]
        raw = [w for w in words if not _PH_RE.match(w)]
        words = [put(w) for w in raw]
        outs = [put(o) for o in outs if not _PH_RE.match(o)]
        if words and not words[-1].strip("`"):
            words.pop()                   # r3 F6: a lone closing backtick is no argument, and
        words = [w if w.strip("`") in _CDS or not w.strip("`") else w.strip("`")
                 for w in words]          # one at a word's end is the line's (R8: no `cd`)
        i, lead, said = _head(words, {j for j, w in enumerate(raw)
                                      if _SUB_RE.fullmatch(w) or w.strip('"') == _SUB_OUT})
        heres = list(dict.fromkeys([st[fa][0]] + [f for f, _ in st]))
        name = os.path.basename(words[i]) if i < len(words) else None
        if name is not None and (_SUB_RE.search(raw[i]) or _SUB_OUT in raw[i]):
            left = _SUB_RE.sub("", raw[i]).replace(_SUB_OUT, "").strip("`")   # fix E1, r1 F2:
            name = os.path.basename(put(left)) if left else name    # read as empty, any level
        args, script, why, wtext, used, run = words[i + 1:], None, "", None, None, None
        strs = [put(t) for op, t in ins if op == "<<<"]     # r1 F7: a here-string's word
        if name is not None and name.lower() in _SHELLS5:
            kind, k = _script(args)
            if kind == "c" and k is not None:
                script = _SUB_RE.sub(_SUB_OUT, raw[i + 1 + k])
            elif kind == "in" and docs:
                d = used = docs[-1]
                script = as_script(d)
            elif kind == "file":          # g8h R3: `bash -eu f`, a file the line wrote
                script = ran(args[k], st[fa][0])
            elif kind == "in" and strs:
                why, wtext, strs = "piped", strs[-1], strs[:-1]
            elif kind == "in" and before in ("|", "|&") and pipe:
                why, wtext = "piped", " ".join(pipe)
            if script is not None and level >= 1:
                why, wtext, script = "below", script, None
        elif name == "eval":
            why, wtext = "eval", " ".join(args)
        elif name == "alias" and any("=" in a for a in args):    # r1 F6: a text run later
            why, wtext = "eval", "\n".join(a.partition("=")[2] for a in args if "=" in a)
        elif name is not None:            # fix A: a shell's `-c` text behind a runner (R4 stands)
            j = next((j for j, a in enumerate(args) if os.path.basename(a).lower() in _SHELLS5),
                     None)
            k = None if j is None else next(
                (k for k in range(j + 1, len(args)) if _C_FLAG.match(args[k])), None)
            run = None if k is None or k + 1 >= len(args) else " ".join(args[k + 1:])
            if j is not None and k is None and before in ("|", "|&") and pipe:
                why, wtext = "piped", " ".join(pipe)     # r1 F7: `... | timeout 5 sh`
        if script is None and not why and name is not None and (
                name in ("source", ".") or "/" in words[i]):     # g8h R3: `. f`, `./f`
            ops = args[1:] if args[:1] == ["--"] else args
            word = (ops[0] if ops else None) if name in ("source", ".") else words[i]
            script = ran(word, st[fa][0]) if word else None
            if script is not None and level >= 1:
                why, wtext, script = "below", script, None
        if said is not None:
            why, wtext = "eval", said
        yield _Step("", pre=words[:i], name=name, args=args, outs=outs, heres=heres, mine=mine,
                    script=script, level=level, st=st, fa=fa,
                    word=words[i] if i < len(words) else None)
        if why:
            yield _Step(why, text=wtext, level=level)
        if run is not None:
            yield _Step("runner", text=run, level=level)
        for d in docs:                    # fix B: a body the walk reads as no script
            if d != used:
                yield _Step("data", text=bodies[d], level=level)
        for t in strs:                    # r1 F7: a here-string's word, as a body
            yield _Step("data", text=t, level=level)
        if docs and level == 0 and name in ("cat", "tee"):    # g8h R2: the body, to a file
            if name == "tee":
                to = [a for a in args if not a.startswith("-")]
                add = any(a == "--append" or a[:1] == "-" and a[1:2] != "-" and "a" in a
                          for a in args)  # F2: `tee -a` adds, `tee` replaces
            else:                         # F1: stdout's last redirection alone writes
                last = _stdout(wr) if all(a == "-" for a in args) else None
                ok = last is not None and last[1] is not None and not _PH_RE.match(last[1])
                to = [put(last[1]).strip("`")] if ok else []
                add = ok and last[0] in (">>", "&>>", "<>")    # F2: `>>` adds, `>` replaces
            for p in filter(None, (_resolve(var(w), st[fa][0], env) for w in to)):
                if follows[0] < _FOLLOW_BOUND:
                    follows[0] += 1
                    written[p] = (written.get(p, []) if add else []) + [as_script(docs[-1])]
        if level == 0:                    # g8h2 R2: what the line's shell holds in X now
            nxt = read[n + 1][2] if n + 1 < len(read) else None
            top = (depth == 0 and not subshells and not groups and nxt not in ("|", "|&", "&")
                   and before not in ("|", "|&"))
            for x, v in _sets(name, words[:i], args, lead, top):
                vars_[x] = v if vars_.get(x, "") is not None else None
        groups += words[:i].count("{") - (name == "}")
        pipe.append(" ".join(words + mine + strs))
        st0, fa0 = st, fa
        if name in _CDS and not _RUNNERS.intersection(words[:i]):    # n180: `env cd` moves none
            cache["moved"] = cache.get("moved", 0) + sum(len(p) + 1 for _, p in st)
            if cache["moved"] > _MOVE_BOUND:      # n183: each move copies and hashes each stack
                raise _Bound(text[:80])
            moved = [_move(name, [var(a) for a in args], s, env) for s in st]    # r1 R1: behind
            maybe = lead or before in ("&&", "||")    # a reserved word, or n180 `&&` and `||`, a
            st, fa = _states(st + moved, len(st) + fa) if maybe else _states(moved, fa)  # `cd`
                                          # may not run: it adds a folder, replaces none;
                                          # g8h2 R3: `cd $X` moves
        walked.update(ids)
        yield from under([t for k in ids for t in subs[k][1]], st0, fa0)
        for d in docs:
            if not quoted[d]:
                yield from under([t for _, ts in _body(cache, bodies[d], bash3, depth)[1]
                                  for t in ts], st0, fa0)
        if follow and script is not None:
            if ("parse", script) not in cache:
                cache["parse", script] = _parse(script, bash3, ticks)
            t, b, q, o, _ = cache["parse", script]
            yield from _walk(t, b, q, o, list(st0), fa0, env, level + 1, bash3, ticks, cache,
                             0, follow)
    yield from under([t for k, (_, ts) in enumerate(subs) if k not in walked for t in ts],
                     st, fa)
    if err is not None:
        yield _Step("split", text=put(text), err=err, level=level, top=depth == 0,
                    first=depth == 0 and all(outs is None for _, outs, _, _, _ in read))


def _body(cache: dict, body: str, bash3: bool, depth: int) -> tuple:
    """An unquoted heredoc's body: (its text with placeholders, its substitutions)."""
    if ("body", body, bash3) not in cache:
        cache["body", body, bash3] = _subst(body, True, bash3, depth)
    return cache["body", body, bash3]


def commands(command: str, cwd, env) -> tuple:
    """g8a R2: ([Cmd], [Unread]) of a line, in its order, read by `_walk`; a first-level shell's
    script at level 1. Where bash 3.2's reading, or the one that masks no pattern's `)` in
    backticks, reads the line otherwise, its commands not met follow (as `_others`). Raises
    `_Bound` past a bound and nothing else."""
    cache, cmds, unread, have = {}, [], [], set()
    text, bodies, quoted, opers, other = _parse(command, False, True)

    def take(s, extra):
        if s.why:
            u = Unread(s.why, command if s.top and s.level == 0 else s.text)
            if u not in unread and not (extra and s.why == "split"):
                unread.append(u)
            return
        c = Cmd(s.name or "", s.args, s.pre, s.heres, s.level)
        k = (c.name, tuple(c.args), tuple(c.pre), c.level)
        if not extra or k not in have:
            cmds.append(c)
            have.add(k)
    try:
        for s in _walk(text, bodies, quoted, opers, [(cwd, ())], 0, env, 0, False, True, cache,
                       0, True):
            take(s, False)
        for r in other:
            for s in _walk(text, bodies, quoted, opers, [(cwd, ())], 0, env, 0, *r, cache, 0,
                           True):
                take(s, True)
    except RecursionError:                # r1 F4: R2, nothing but `_Bound` comes out
        raise _Bound(command[:80]) from None
    return cmds, unread


_SINK_FILE = re.compile(r"[\w./@%+,:=~-]+\Z")


def _sinks(command: str) -> bool:
    """g8a r1 N1: whether every command of the line is a data sink, which reads a body and runs
    nothing, at level 0, with no word before it: `cat` (no operand but `-`) writing a file, `tee`
    to files named plainly, `git commit -F -` (`git -C <dir>` at most); the list is closed.
    Any other command, a part the walk does not read but a body, a process substitution, or a
    line read past its bound gives False."""
    if "<(" in command or ">(" in command:
        return False
    try:
        text, bodies, quoted, opers, other = _parse(command, False, True)
        steps = list(_walk(text, bodies, quoted, opers, [(None, ())], 0, {}, 0, False, True,
                           {}, 0, True))
    except (_Bound, RecursionError):
        return False
    if other or not steps:
        return False
    for s in steps:
        if s.why == "data":
            continue
        if s.why or s.level or s.pre:
            return False
        a = s.args
        if s.name == "cat" and s.outs and all(x == "-" for x in a):
            continue
        if s.name == "tee" and a and all(x in ("-a", "--append") or (
                not x.startswith("-") and _SINK_FILE.match(x)) for x in a):
            continue
        if s.name == "git":
            globs, sub, rest = git_words(a)
            if sub == "commit" and all(o == "-C" for o, _ in globs) and (
                    "--file=-" in rest or "-F-" in rest or any(
                        rest[k:k + 2] in (["-F", "-"], ["--file", "-"]) for k in range(len(rest)))):
                continue
        return False
    return True


# ---- g6: the loose reading, a second reading that no quote, comment or heredoc can hide ----

_LOOSE_SEP = re.compile(r"[;|\n(){}`&]")    # n186: `_loose_seps` reads the backslashes before


def _run(text: str, i: int) -> int:
    """How many backslashes stand right before `text[i]`."""
    k = i
    while k and text[k - 1] == "\\":
        k -= 1
    return i - k


_UNQUOTED = re.compile(r"(?:[^\\'\"#$]|\\[\s\S]|\$'(?:[^'\\]|\\[\s\S])*'?"
                       r"|(?<![^\s;&|()<>])#[^\n]*|[#$])*")   # sw2b fix 2: up to a `"` or `'`
_DQ_BODY = re.compile(r"(?:[^\"\\]|\\[\s\S])*")
_TO_SHELL = re.compile(r"(?:^|[\s;&|(`'\"/${])(?:eval|trap|source|su|ssh|watch|xargs|parallel|"
                       r"script|sh|bash|zsh|dash|ksh|fish|SHELL)(?=[\s;&|)}`'\"]|\Z)")


def _blank_bodies(text: str) -> str:
    """The text with each heredoc body's characters blanked and its length kept (sw2b fix 2):
    a quote in a body is no quoting of the line. The bodies are those `_heredocs` finds."""
    if "<<" not in text:
        return text
    lines, i = text.split("\n"), 0
    while i < len(lines):
        pending = [(m.group(1) == "-", next(g for g in m.group(2, 3, 4) if g is not None))
                   for m in _HEREDOC.finditer(lines[i])]
        i += 1
        for strip, delim in pending:
            while i < len(lines):
                line, i = lines[i], i + 1
                if (line.lstrip("\t") if strip else line) == delim:
                    break
                lines[i - 1] = " " * len(line)
    return "\n".join(lines)


def _quote_spans(text: str) -> list:
    r"""[(start, end, quote)]: the double- and single-quoted spans of the line's own layer
    (sw2b fixes 1 and 2). A `\\` escapes in and out of a `"`; a `$'...'`, a comment and a
    heredoc body hold no quote; a `$(` or a backtick inside one does not nest, so a span may
    be misread, and `_loose` reads the text unsplit too wherever it splits after a run."""
    text, spans, i = _blank_bodies(text), [], 0
    while True:
        i = _UNQUOTED.match(text, i).end()
        if i >= len(text):
            return spans
        if text[i] == "'":
            e = text.find("'", i + 1)
            e = len(text) if e < 0 else e
        else:
            e = _DQ_BODY.match(text, i + 1).end()
        spans.append((i + 1, e, text[i]))
        i = e + 1


def _loose_seps(text: str) -> list:
    r"""The separators the loose reading splits at: none after an odd run of backslashes (n186:
    an even run escapes nothing), the run counted as the shell this text is passed to sees it
    (sw2b fix 1: in double quotes `\\` is one backslash, so `"\\;"` is `\;` to an `eval` or a
    `-c` shell, and a `\\|` in a quoted `grep` pattern is no pipe); sw2b fix 2: in single
    quotes the run splits only where the line names a command that hands text to a shell
    (`_TO_SHELL`: `eval`, a shell, `trap`, `xargs`, ...), else none splits, as before n186,
    so `grep 'a\\|tee' f` passes and `eval 'echo \\; cp a f'` splits; r1 R5: no split in `>&`;
    r2 R3: but where a backslash stands before the `>`, since `&` then runs a command where the
    `>` is escaped. After an even run the `>&` is a redirect read unquoted and an escape read
    in double quotes: it splits there and `_loose` reads the redirect's word too."""
    out, spans, k = [], None, 0
    for m in _LOOSE_SEP.finditer(text):
        i = m.start()
        n = _run(text, i)
        if n > 1:                         # one backslash stays one in double quotes
            if spans is None:
                spans, shell = _quote_spans(text), _TO_SHELL.search(text)
            while k < len(spans) and spans[k][1] <= i:
                k += 1
            if k < len(spans) and spans[k][0] <= i:
                n = n // 2 + n % 2 if spans[k][2] == '"' else n if shell else 1
        if n % 2:
            continue
        if m.group() == "&" and i and text[i - 1] in "<>" and not _run(text, i - 1):
            continue
        out.append(m)
    return out
_LOOSE_W = re.compile(r"(?<![-=])(?:&>>|&>|>>|>\||>&(?=[ \t]*[^\s\d-])|>)[ \t]*"
                      r"([^\s;&|<>(){}`]+)")         # r1 R5: `>&` before a word
_LOOSE_AFTER = re.compile(r"[ \t]*(?![\d-])([^\s;&|<>(){}`]+)")    # the word after `>&`
_LOOSE_REDIR = re.compile(r"(?<!\d)\d*(?:&>>|&>|>>|>\||>&|<<<|<<-?|<&|<>|>|<)[ \t]*[^\s;&|<>(){}`]*")
_LOOSE_COMMENT = re.compile(r"(?:^|[ \t])#")
_LOOSE_SKIP = frozenset({"then", "do", "else", "elif", "if", "while", "until", "!", "eval"})
_LOOSE_HARD = re.compile(r"[(){}`#\\]|<<|(?<![|&<>])[|&](?![|&>])")    # a `cd` past one: no move
_JOIN_BOUND = 4097                        # n176: targets joined to a `cd` word, at most
_LOOSE_COND = frozenset({"if", "then", "else", "elif", "while", "until", "do", "for", "select",
                         "case", "function", "!", "eval"})


def _clean(word: str) -> str:
    return word.strip("'\"").rstrip("\\")


_LOOSE_WORD = re.compile(r"[^\s;&|<>()`]+")


def _loose_braces(text: str) -> str:
    """eg1 R7: the text with each word's unquoted brace list expanded, its words joined by a
    blank, as `braces` gives them; a brace or comma in a quoted span, or after an odd run of
    backslashes, expands nothing. A word is a run between blanks and operators, quotes
    unread, so a list holding a quoted blank is left to the strict reading. Past
    `BRACE_BOUND` words in the line `_Braces` is raised."""
    if "{" not in text or ("," not in text and ".." not in text):
        return text
    chars = list(text)
    for a, e, _ in _quote_spans(text):
        for k in range(a, min(e, len(text))):
            chars[k] = _BRACE_MASK.get(chars[k], chars[k])
    for k, c in enumerate(text):
        if c in _BRACE_MASK and _run(text, k) % 2:
            chars[k] = _BRACE_MASK[c]
    masked, spent = "".join(chars), [0]

    def one(m):
        return " ".join(_brace_list(m.group(), spent) or [""])
    return _LOOSE_WORD.sub(one, masked).translate(_BRACE_UNMASK)


def _loose(text: str, into: bool = False) -> list:
    """[(kind, word, the `cd` words before it, or None where the text before it is not plain,
    its command's number)]: `loose_targets` with the folder moves a plain line makes (g6 R2).
    n176: a target where the text is not plain follows, number -1, joined to each `cd` word
    seen before it and to their chain, so a folder the strict reading missed is tried; at most
    `_JOIN_BOUND` of them, past which the guard's own bound denies the line. sw2b fix 1: where
    it splits after a run of backslashes, the text is read unsplit there too, as before n186,
    and a target only that reading finds follows with no `cd` words, so a misread quote loses
    no word the reading found before. eg1 R10, R12: with `into`, a copy's words follow too as
    one (`into`, its name and words joined by NUL) for the gate to judge in each folder."""
    text = _loose_braces(text.replace("\\\n", ""))
    seps = _loose_seps(text)
    out = _loose_read(text, seps)
    whole = [m for m in seps if text[m.start() - 1:m.start()] != "\\"]
    if len(whole) < len(seps):
        have, top = {(k, w) for k, w, _, _ in out}, 1 + max([n for *_, n in out] or [0])
        for k, w, _, n in _loose_read(text, whole):
            if (k, w) not in have:
                have.add((k, w))
                out.append((k, w, None, -1 if n == -1 else n + top))
    return out if into else [t for t in out if t[0] != "into"]


def _loose_read(text: str, seps: list) -> list:
    r"""`_loose` of a text split at `seps`."""
    hard = _LOOSE_HARD.search(text)
    plain_to = hard.start() if hard else len(text)
    found, cds, start, segs, tried, dirs, chain = [], [], 0, [], {}, {}, ""
    for n, sep in enumerate([*seps, None]):
        segs += [n] * (len(found) - len(segs))
        end = sep.start() if sep else len(text)
        seg, plain = text[start:end], start <= plain_to
        start = sep.end() if sep else end
        moves = tuple(cds) if plain else None
        had, seen = len(found), len(dirs)
        for m in _LOOSE_W.finditer(seg):
            w = _clean(m.group(1))
            if w:
                found.append(("write", w, moves))
        if sep is not None and text[sep.start() - 1:sep.end()] == ">&" and \
                not _run(text, sep.start() - 1) % 2:          # n186: `\\>&`, a redirect too
            m = _LOOSE_AFTER.match(text, sep.end())
            if m and _clean(m.group(1)):
                found.append(("write", _clean(m.group(1)), moves))
        cut = _LOOSE_COMMENT.search(seg)          # the command's words end at a blank then `#`
        words = [w for w in (_clean(x) for x in
                             _LOOSE_REDIR.sub(" ", seg[:cut.start()] if cut else seg).split())
                 if w]
        if plain and words and words[0] in _LOOSE_COND:
            plain_to = -1                         # a `cd` past a reserved word may not run
        i = 0                                     # r2 R2: a reserved word wherever the loop
        while i < len(words) and (_ASSIGN.match(words[i]) or words[i] in _WRAPPERS   # meets it,
                                  or words[i] in _LOOSE_SKIP                    # as db19d51's
                                  or os.path.basename(words[i]) in _SHELLS      # (an inner
                                  or (words[i].startswith("-") and i + 1 < len(words))):  # line)
            i += 1
        sets, words = words[:i], words[i:]        # eg1 R11: a `GIT_DIR=` among them
        if not words:
            continue
        name, args = os.path.basename(words[0]), words[1:]
        plain_args = [a for a in args if not a.startswith("-")]
        if name in ("cd", "pushd", "popd"):
            cds.append(args[0] if name != "popd" and len(args) == 1 else
                       "~" if name != "popd" and not args else None)
            chain = "" if cds[-1] is None else os.path.join(chain, cds[-1])    # n176: `popd`
            dirs.update(dict.fromkeys(filter(None, (cds[-1], chain))))    # starts it again
        elif name == "tee" or (name == "sed" and any(_SED_I.match(a) for a in args)) or \
                (name == "perl" and any(_PERL_I.match(a) for a in args)):
            found += [("write", a, moves) for a in plain_args]
        elif name in _TAKES:
            srcs, tdir = _copy_args(name, args)
            if tdir is not None:
                found += [("write", os.path.join(tdir, os.path.basename(s.rstrip("/"))), moves)
                          for s in srcs]
            elif len(srcs) > 1:
                found.append(("write", srcs[-1], moves))
                srcs = srcs[:-1]
            elif name == "ln" and srcs:           # n187: one source, linked by its name
                found.append(("write", os.path.basename(srcs[0].rstrip("/")), moves))
            if name == "mv":
                found += [("remove", s, moves) for s in srcs]
            if name == "install" and _installs_dirs(args):    # eg1 R9
                found += [("create", s, moves) for s in srcs]
            if name in ("cp", "mv", "ln"):        # eg1 R10, R12: judged by `into` in each
                found.append(("into", "\0".join([name] + args), moves))   # folder

        elif name in _MAKES:                      # eg1 R9: what `touch` and `mkdir` make
            found += [("create", a, moves) for a in _made(name, args)]
        elif name in ("rm", "unlink"):
            found += [("remove", a, moves) for a in plain_args]
        elif name == "git":
            chdirs, paths = _git_paths(args)
            made = [("create", g) for g in git_makes(args, _git_dir_set(sets))[1]]
            wdirs, writes, trees, whole = git_overwrites(args)    # eg5 R6
            over = [(GIT_WRITE, p) for p in writes] + [(GIT_TREE, p) for p in trees]
            over += [(GIT_ALL, ".")] if whole else []
            for kind, p in [("remove", p) for p in paths] + made:
                for d in reversed(chdirs):
                    p = os.path.join(d, p)
                found.append((kind, p, moves))
            for kind, p in over:          # its `-C` words, then a `--work-tree`
                for d in reversed(wdirs):
                    p = os.path.join(d, p)
                found.append((kind, p, moves))
        if moves is None and seen:
            for k, w, _ in found[had:]:
                if k != "into":                   # eg1 R10: judged in the line's folders
                    tried[k, w] = max(tried.get((k, w), 0), seen)
    segs += [len(segs) and segs[-1] + 1] * (len(found) - len(segs))
    out = [(k, w, m, n) for (k, w, m), n in zip(found, segs)]
    have, dirs, n = {(k, w) for k, w, _, _ in out}, list(dirs), 0
    for (kind, word), seen in tried.items():    # n176, n181: each `cd` word and chain before it
        for d in dirs[:seen] if not word.startswith(("/", "~")) else ():
            if n >= _JOIN_BOUND:
                return out
            n += 1
            if (kind, os.path.join(d, word)) not in have:
                have.add((kind, os.path.join(d, word)))
                out.append((kind, os.path.join(d, word), None, -1))
    return out


def loose_targets(text: str) -> list:
    """[(`write` or `remove`, word)]: every target a reading blind to quotes, comments and
    heredocs finds (g6 R1). Pure: no list, no folder, no file."""
    return [(k, w) for k, w, _, n in _loose(text)
            if n != -1 and k in ("write", "remove")]      # eg1 R9, R10: the gate's alone

