"""g8: the stray-write refusals of a Bash line, each with its mark (design/20 §3 items 7 to 13).

`check(payload, env)` judges the commands `shellreader.commands` reads from a line by the rules of
`RULES` and answers `{}` or one `deny`, never anything else. Each rule has a strict judge, which
reads one `Cmd`, and a loose one, which reads the text of an `Unread` part the reader could not
split into commands. A refusal leaves its mark, `sessions/<sid>/refused/<tool_use_id>`, and one
line in the session's guard log. No process is run and no setting turns a rule off: a rule is
armed by the product, or by a title in the `CLAUDE.md` files a checkout reads.
"""

from __future__ import annotations

import os
import posixpath
import fnmatch
import re
import shlex
import stat

from . import instructionguard, resolver, shellreader, store

HEAD = "agentik-session: refused by"
PRODUCT = "product"                       # armed in every session (question 53: on everywhere)
PLUGIN = "entry 11 of agentik-session's DECISIONS.md, in every session"   # g10 R7
# rp7 R7, in5s R5: the by of the issue and reply rules, which no entry holds
PLUGIN_RULE = "a rule of the agentik-session plugin, in every session"
STRICT, LOOSE = instructionguard.STRICT, instructionguard.LOOSE
ARM_BYTES = 262144                        # R7: the first bytes of each file read for a title
# n276: the longest line read, in characters; past it the reader's cost (a quoted word's length
# squared, 1.8 s at 300 KB on 2026-12-09) nears the hook's 5 s, after which the line would pass
LINE_BYTES = 262144
_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}\Z")

# ---- R5: the first look ---------------------------------------------------------------------


def looks(command: str, helper: bool = False) -> bool:
    """R5: whether a line may hold a rule's command: `git` or `rm` as a substring, case-blind
    (rp7 R6: or `issue` and `send` both; in5s R6: or `reply`, or `inbox` and `answer` both),
    once each backslash-newline is taken out; for a helper's line (g10 R5) `gate` too, and each
    word read again with its quotes and backslashes taken out (review 1 fix 3). A line it passes
    is never read."""
    t = command.replace("\\\n", "").lower()
    if "git" in t or "rm" in t or _product_words(t):                  # rp7, in5s R6: every session
        return True
    if not helper:
        return False
    t = t.replace("'", "").replace('"', "").replace("\\", "")
    return ("git" in t or "rm" in t or "gate" in t or _product_words(t)
            or ("gh" in t and ("merge" in t or "sync" in t or "api" in t)))   # n294, fix 1 F2


def _product_words(t: str) -> bool:
    """rp7 R6, in5s R6: the narrowest words the issue and reply rules' lines each hold."""
    return ("issue" in t and "send" in t) or "reply" in t or ("inbox" in t and "answer" in t)


# ---- R6, R7: the folder, the checkout, the arming ---------------------------------------------


def top_of(folder, seen: dict):
    """R6: the checkout's top for a folder: from its real path, the first folder up that holds an
    entry named `.git`; None for a folder that does not exist or is in no checkout."""
    if folder is None:
        return None
    if folder not in seen:
        p, top = os.path.realpath(folder), None
        if os.path.isdir(p):
            while True:
                if os.path.lexists(os.path.join(p, ".git")):
                    top = p
                    break
                up = os.path.dirname(p)
                if up == p:
                    break
                p = up
        seen[folder] = top
    return seen[folder]


def top_of_cwd(cwd: str, seen: dict):
    """Row s3-bash-hook-cwd-empty R3: `top_of` for a call's absolute cwd, where a missing one
    (removed, say) is read as its nearest existing folder up, by the path as written. The answer
    is kept in `seen` for the cwd, so a later `top_of(cwd, seen)` gives it too; a missing folder
    a line names keeps `top_of`'s None."""
    if top_of(cwd, seen) is None and not os.path.exists(cwd):
        p = cwd
        while not os.path.isdir(p) and os.path.dirname(p) != p:
            p = os.path.dirname(p)
        seen[cwd] = top_of(p, seen)
    return seen[cwd]


def _fence(line: str):
    """A fence's mark at a line's start, or None; a backtick mark whose rest of line holds a
    backtick is a code span and opens no fence (CommonMark 4.5; review 1 F2)."""
    m = re.match(r" {0,3}(`{3,}|~{3,})", line)
    if not m or (m.group(1)[0] == "`" and "`" in line[m.end():]):
        return None
    return m.group(1)


def _title_in(path: str, title: str):
    """(N, line number) of the first line of a file that arms `title`, or None (R7). Only a
    regular file is read, or a link to one; a pipe never holds the open (g9 X2)."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            with open(fd, "rb", closefd=False) as f:
                raw = f.read(ARM_BYTES)
        finally:
            os.close(fd)
    except OSError:
        return None
    entry = re.compile(r"(\d+)\. \*\*" + re.escape(title) + r"\.\*\*")
    short = re.compile(r"- (\d+) " + re.escape(title) + r" \(")
    fence = None
    for n, line in enumerate(raw.decode("utf-8", "replace").split("\n"), 1):
        mark = _fence(line)
        if fence is None and mark:
            fence = mark
            continue
        if fence is not None:
            if mark and mark[0] == fence[0] and len(mark) >= len(fence) \
                    and not line.strip()[len(mark):].strip():
                fence = None
            continue
        m = entry.match(line) or short.match(line)
        if m:
            return m.group(1), n
    return None


def _in_home(d: str, homes: set) -> bool:
    return any(d == h or d.startswith(h.rstrip("/") + "/") for h in homes)


def arming(title: str, top: str, env):
    """R7: (the file, N, the line's number) that arms `title` for a checkout's top, or None: its
    own `CLAUDE.md`, then each folder's above it that is the home folder or inside it, then the
    user's. Read afresh on every call."""
    files = [os.path.join(top, "CLAUDE.md")]
    homes = instructionguard._homes(env)
    d = os.path.dirname(top)
    while True:
        if _in_home(d, homes):
            files.append(os.path.join(d, "CLAUDE.md"))
        up = os.path.dirname(d)
        if up == d:
            break
        d = up
    files.append(os.path.join(instructionguard.user_dir(env), "CLAUDE.md"))
    for f in dict.fromkeys(files):
        got = _title_in(f, title)
        if got:
            return (f, got[0], got[1])
    return None


class _Ctx:
    """One call's reading: where the shell stands, the line's commands and assignments, the
    checkouts found so far (this call only), and R12's passes to log."""

    def __init__(self, payload, env, command, here, cmds):
        self.payload, self.env, self.command, self.here, self.cmds = (payload, env, command,
                                                                      here, cmds)
        self.tops, self.arms, self.passes, self.plan = {}, {}, [], None
        self.assigns = _assigns(cmds)
        self.unread = None              # ux1 R2: (kind, word) of the push hit's veiled word
        self.fix = None                 # ux2 R1, R3: the rm or init hit's rewrite

    def armed(self, cell: str, top):
        """What arms a rule for a checkout: (`product`,) for a product rule, else the title's
        (file, N, line), or None."""
        if cell == PRODUCT:
            return (PRODUCT,)
        if top is None:
            return None
        if (cell, top) not in self.arms:
            self.arms[cell, top] = arming(cell, top, self.env)
        return self.arms[cell, top]

    def at_here(self, cell: str):
        """The folder test where the shell stands: (top, arming) or None."""
        top = top_of(self.here, self.tops)
        if top is None:
            return None
        got = self.armed(cell, top)
        return (top, got) if got else None


# ---- R8 to R11: the judges ----------------------------------------------------------------------

# s2-hook-timeout-fail-closed R15: what these rules match takes time in step with the line. A form
# that ends in `}` is looked for up to the word's last `}` alone (`_closed`), and a pattern of parts
# in an order is read part by part, each from where the one before it first ends.
_RM_SAFE = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*:\?[^}]*\}")
# review 1 N1: and every `$` form zsh or bash expands to a word that may be empty: zsh's flags
# `$~`, `$=`, `$^`, `$+`, `$#`, the positional `$0`..`$9`, `$@`, `$*`, and `$!`; such a word has no
# plain name (`_bare_names`), so it gets the generic line. `$$`, `$?`, `$-` are never empty.
_RM_VAR = re.compile(r"\$[A-Za-z_{(~=^+#0-9@*!]")
_ELSEWHERE = ("-C", "--git-dir", "--work-tree")
_ENV_ELSEWHERE = ("GIT_DIR=", "GIT_WORK_TREE=")
_CFG_TAKES = frozenset({"--file", "-f", "--blob", "--type", "--default", "--comment"})
_CFG_READS = frozenset({"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--unset",
                        "--unset-all", "--list", "-l", "--global", "--system", "--file", "-f",
                        "--blob", "--edit", "-e"})
_CFG_FIRST = frozenset({"get", "unset", "list", "edit", "rename-section", "remove-section"})
_IDENTITY = frozenset({"user.name", "user.email"})
_ADD_LONG = frozenset({"--all", "--update"})
_ADD_OPS = frozenset({".", "./", ":/", "*"})
_COMMIT_TAKES = frozenset("mFCct")
_COMMIT_ATTACHED = frozenset("uS")       # an operand only attached: `-uall`, `-S3a5f` (review 1 F3)
_COMMIT_LONG = frozenset({"--message", "--file", "--reuse-message", "--reedit-message",
                          "--template", "--author", "--date", "--fixup", "--squash", "--cleanup",
                          "--trailer", "--pathspec-from-file", "-m", "-F", "-C", "-c", "-t"})


def _recursive(a: str) -> bool:
    return a == "--recursive" or (a.startswith("-") and not a.startswith("--")
                                  and bool(set("rR") & set(a)))


_REF = re.compile(r"(\$\{[A-Za-z_][A-Za-z0-9_]*:\?[^}]*\})"
                  r"|\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")
_REF_OPEN = re.compile(r"((?!))|((?!))|\$([A-Za-z_][A-Za-z0-9_]*)")     # _REF past the last `}`
_GLOB = re.compile(r"[*?\[]")
_PLAIN = re.compile(r"[A-Za-z0-9_@%+=:,./~-]+\Z")


def _closed(w: str) -> int:
    """Where a word's last `}` ends: past it no `${...}` closes."""
    return w.rfind("}") + 1


def _refs(w: str):
    """`_REF`'s matches in `w`."""
    at = _closed(w)
    yield from _REF.finditer(w, 0, at)
    yield from _REF_OPEN.finditer(w, at)


def _ref_sub(put, w: str) -> str:
    """`_REF.sub(put, w)`."""
    at = _closed(w)
    return _REF.sub(put, w[:at]) + _REF_OPEN.sub(put, w[at:])


def _less_safe(w: str) -> str:
    """`w` with each `${NAME:?...}` out."""
    at = _closed(w)
    return _RM_SAFE.sub("", w[:at]) + w[at:]


def _bare_names(w: str):
    """ux2: the names of a word's bare `$NAME` and `${NAME}`, and whether these are all the
    variables it holds once each `${NAME:?...}` is out (no `$(`, no `${NAME:-...}`)."""
    names = [m.group(2) or m.group(3) for m in _refs(w) if not m.group(1)]
    return names, len(_RM_VAR.findall(_less_safe(w))) == len(names)


# ux2's hardening round (review 2, the coordinator's ruling): R4 and R5 are allowlists. A line
# passes either only when its raw text has the one shape below; any other line is judged as main
# judges it. The pieces of a shape's words: a literal, a plain `$NAME` or `${NAME}`, a single-
# quoted text, a double-quoted text of literals and plain names. Nothing else (no newline,
# backslash, glob, brace, tilde, `$(`, backtick, `#`, redirection, `|`, `||`, `&` or paren).
_LIT = r"[A-Za-z0-9._/@+-]"
_PIECE = (r"(?:[A-Za-z0-9._/@+=:,%-]|\$[A-Za-z_][A-Za-z0-9_]*|\$\{[A-Za-z_][A-Za-z0-9_]*\}"
          r"|'[^'\n]*'|\"(?:[A-Za-z0-9._/@+=:,% -]|\$[A-Za-z_][A-Za-z0-9_]*"
          r"|\$\{[A-Za-z_][A-Za-z0-9_]*\})*\")")
_SHAPE_WORD = re.compile(_PIECE + r"+|[][](?=[ \t;]|&&|\Z)")    # `[` and `]` alone: test's
_LIT_WORD = re.compile(_LIT + r"+\Z")
_RM_OPT = re.compile(r"-[A-Za-z]+\Z|--[a-z][a-z-]*\Z")
_BETWEEN = frozenset({"mkdir", "cp", "mv", "touch", "ls", "echo", "cd", "git", "test", "["})
# names a shell reads or types itself: a value set there may not read back as written
# (one string of names, read by the shell, never from the environment: g2b's no-knob test)
_SPECIAL = frozenset((
    "IFS PATH CDPATH HOME PWD OLDPWD RANDOM SRANDOM SECONDS LINENO EPOCHSECONDS "
    "EPOCHREALTIME PPID UID EUID GID EGID GROUPS SHLVL OPTIND OPTARG OPTERR HISTCMD "
    "HISTSIZE HISTFILESIZE SAVEHIST HISTFILE HISTCHARS PS1 PS2 PS3 PS4 PROMPT RPROMPT "
    "RPS1 RPS2 SPROMPT PROMPT_COMMAND ENV FUNCNAME DIRSTACK DIRSTACKSIZE PIPESTATUS "
    "COLUMNS LINES TMOUT MAILCHECK LISTMAX KEYTIMEOUT REPLY MATCH MBEGIN MEND ERRNO "
    "TTYIDLE USERNAME LOGNAME HOST TTY ARGC ARGV0 FPATH MAIL MAILPATH MANPATH MODULE_PATH "
    "PSVAR FIGNORE FUNCNEST TRY_BLOCK_ERROR TRY_BLOCK_INTERRUPT WORDCHARS TERM TERMINFO "
    "SHELL SHELLOPTS BASHOPTS POSIXLY_CORRECT GLOBIGNORE _ argv status pipestatus path "
    "cdpath fpath manpath mailpath module_path psvar prompt fignore histchars match "
    "mbegin mend reply signals options parameters functions aliases galiases saliases "
    "commands builtins reswords dirstack history historywords jobdirs jobstates jobtexts "
    "modules nameddirs userdirs usergroups funcstack funcfiletrace funcsourcetrace "
    "functrace patchars widgets keymaps sysparams errnos zsh_scheduled_events "
    "precmd_functions preexec_functions chpwd_functions periodic_functions "
    "zshaddhistory_functions zshexit_functions "
    "zsh_eval_context functions_source termcap terminfo "             # lg-rewrite-edges R3
    "KEYBOARD_HACK").split())                                          # its review 1 N2
_SPECIAL_HEADS = tuple("BASH ZSH ZLE_ LC_ COMP_ READLINE_ HIST dis_".split())


def _shape(command: str):
    """ux2's hardening round: the line's simple commands as written, each a list of raw words,
    where every word is made of `_PIECE`s and every command is joined to the next by `;` or `&&`
    alone; None for any other line (an empty command, a trailing operator, any other text)."""
    t, cmds, cur, i = command.strip(" \t"), [], [], 0
    while i < len(t):
        if t[i] in " \t":
            i += 1
            continue
        sep = ";" if t[i] == ";" else "&&" if t.startswith("&&", i) else None
        if sep is None:
            m = _SHAPE_WORD.match(t, i)
            if m is None:
                return None
            cur.append(m.group(0))
            i = m.end()
            continue
        if not cur:
            return None
        cmds.append(cur)
        cur, i = [], i + len(sep)
    if not cur:
        return None
    cmds.append(cur)
    return cmds


def _absolute(v: str, chars=_LIT_WORD) -> bool:
    """R4's VALUE: an absolute literal of `_LIT`, no `..` segment, not the root alone."""
    parts = v.split("/")
    return (v.startswith("/") and bool(chars.match(v)) and ".." not in parts
            and any(p not in ("", ".") for p in parts))


# review 3 F3 (the owner's two examples): a VALUE may also be double-quoted, blanks allowed
_DQ_VALUE = re.compile(r"[A-Za-z0-9._/@+ -]+\Z")
_R4_ASSIGN = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=(?:'(" + _LIT + r"+)'|\"([^\"]*)\"|(" + _LIT
                        + r"+))\Z")


def _r4_value(word: str):
    """R4's first command as written: (NAME, VALUE, whether VALUE holds a blank), or None. VALUE
    is bare or single-quoted and `_absolute`, or (F3) double-quoted, `_absolute` with blanks
    allowed (so no `$`, backtick, backslash or `~`); NAME is no name the shell reads itself."""
    m = _R4_ASSIGN.match(word)
    if m is None or m.group(1) in _SPECIAL or m.group(1).startswith(_SPECIAL_HEADS):
        return None
    dq = m.group(3)
    v = dq if dq is not None else m.group(2) or m.group(4)
    if not _absolute(v, _DQ_VALUE if dq is not None else _LIT_WORD):
        return None
    return m.group(1), v, " " in v


def _dq_use(word: str, name: str):
    """F3: the REST of a double-quoted use of NAME (`"$NAME"`, `"${NAME}"`, `"$NAME/REST"`, or
    either quoted name then `/REST`), "" for none, or None for any other word or a REST with a
    `..` segment or none but `.`."""
    ref = r"\$(?:" + re.escape(name) + r"(?![A-Za-z0-9_])|\{" + re.escape(name) + r"\})"
    m = re.fullmatch(r'"' + ref + r"(?:/(" + _LIT + r'+))?"(?:/(' + _LIT + r"+))?", word)
    if m is None:
        return None
    rest = "/".join(x for x in m.groups() if x is not None)
    return rest if rest == "" or _rest(rest) else None


def _r4_name(ctx, k: int):
    """ux2 R4 as an allowlist (the hardening round): the NAME of the line's one shape, where the
    k-th command is its rm, else None. The shape: a first command `NAME=VALUE` alone, VALUE bare
    or single-quoted and `_absolute`; then only commands named in `_BETWEEN`, none writing
    `NAME=`; then the rm, last, its words options, literals of `_LIT`, or `$NAME/REST` or
    `${NAME}/REST` with REST a literal of `_LIT` with no `..` segment and a name in it. Review 3
    F3: VALUE may be double-quoted (`_r4_value`), and a use `"$NAME"`, `"$NAME"/REST` or
    `"$NAME/REST"` (`_dq_use`); a VALUE with a blank takes the quoted uses alone."""
    if getattr(ctx, "_r4", (None,))[0] == k:
        return ctx._r4[1]
    got = None
    sh = _shape(ctx.command)
    cmds = ctx.cmds
    if (sh and len(sh) >= 2 and len(sh) == len(cmds) and k == len(cmds) - 1
            and all(c.level == 0 for c in cmds) and len(sh[0]) == 1 and sh[-1][0] == "rm"):
        a = _r4_value(sh[0][0])
        name, blank = (a[0], a[2]) if a else (None, False)
        ok = a is not None
        sets = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(name or "_") + r"=")
        ok = ok and all(w[0] in _BETWEEN and not any(sets.search(x) for x in w)
                        for w in sh[1:-1])
        word = re.compile(r"\$(?:" + re.escape(name or "_") + r"(?![A-Za-z0-9_])|\{"
                          + re.escape(name or "_") + r"\})/(" + _LIT + r"+)\Z")
        named = False
        for w in sh[-1][1:] if ok else ():
            if _RM_OPT.match(w) or w == "--" or _LIT_WORD.match(w):
                continue
            r = word.match(w)
            if r is not None and not blank and _rest(r.group(1)) or _dq_use(w, name) is not None:
                named = True
                continue
            ok = False
            break
        got = name if ok and named else None
    ctx._r4 = (k, got)
    return got


def _rest(r: str) -> bool:
    parts = r.split("/")
    return ".." not in parts and any(p not in ("", ".") for p in parts)


def _fixed(name: str, c, k: int, ctx) -> bool:
    """ux2 R4 (entry 11 as amended), as an allowlist: `name` is the NAME of the line's one shape
    (`_r4_name`), whose k-th command is the rm."""
    return _r4_name(ctx, k) == name


def _unsafe(w: str, c, k: int, ctx) -> bool:
    """R8: a word that holds a variable once each `${NAME:?...}` is out, unless each is a bare
    name the line set to a fixed value (ux2 R4)."""
    if not _RM_VAR.search(_less_safe(w)):
        return False
    names, plain = _bare_names(w)
    return not (plain and all(_fixed(n, c, k, ctx) for n in names))


_TILDE = re.compile(r"~[A-Za-z0-9._+-]*(?=/|\Z)")
_ESCAPED = re.compile(r"\\[$`]")         # review 2 F9: the reader reads `\$` as a variable


# lg-rewrite-edges R3 (n579): a bare `$NAME` then `:` is a zsh modifier (`$S:h` is S's head
# under zsh, `<S>:h` under bash), so no rewrite names the line's path in both
_ZSH_MOD = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*:")


def _dq(w: str) -> str:
    """A word in double quotes, its `$` left to expand; a leading tilde prefix (`~`, `~/`, and
    review 2 F8: `~user/`, `~+/`, `~-/`) stays outside, so it still expands."""
    m = _TILDE.match(w)
    if m:
        rest = w[m.end():]
        return w if rest in ("", "/") else m.group(0) + "/" + _dq(rest[1:])
    return '"' + re.sub(r'(["\\`])', r"\\\1", w) + '"'


def _shown(w: str) -> str:
    """A word the rewrite keeps, written so the shell reads it back the same."""
    if "$" in w:
        return _guard(w, set(_bare_names(w)[0]))
    if _PLAIN.match(w) or (_GLOB.search(w) and not re.search(r"[\s'\"]", w)):
        return w
    return shlex.quote(w)


def _guard(w: str, keep: set) -> str:
    """ux2 R1: the word with each bare variable outside `keep` as `${NAME:?}`, double-quoted
    whole, or, in a word that globs or holds a brace list, its variables alone."""
    def one(m):
        n = m.group(2) or m.group(3)
        return m.group(0) if m.group(1) or n in keep else "${" + n + ":?}"
    rest = _ref_sub("", w)
    if _GLOB.search(rest) or _BRACE_LIST.search(rest):       # fix F8: a brace list expands too
        return _ref_sub(lambda m: '"' + one(m) + '"', w)
    return _dq(_ref_sub(one, w))


_RAW_STOP = " \t\r\n;&|()<>"
_DQ_ESC = '$`"\\\n'
_NEVER = "\0"                           # a value that matches no word the reader gives


def _skip_sub(t: str, i: int):
    """The index past the `$(...)` or backtick substitution at t[i], quotes heeded, or None."""
    if t[i] == "`":
        while True:
            i = t.find("`", i + 1)
            if i < 0:
                return None
            if t[i - 1] != "\\":
                return i + 1
    depth, i = 0, i + 1
    while i < len(t):
        ch = t[i]
        if ch == "\\":
            i += 1
        elif ch == "'":
            i = t.find("'", i + 1)
            if i < 0:
                return None
        elif ch == '"':
            got = _raw_word(t, i)
            if got is None:
                return None
            i = got[2] - 1
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return None


def _raw_word(t: str, i: int):
    """ux2 fix F7: (the word at t[i] as written, its value as the reader gives it, the index past
    it), or None for a quote left open. A substitution's value is `_NEVER`; a word stops at an
    unquoted blank, operator or redirection."""
    raw, val, start, dq = [], [], i, False
    while i < len(t):
        ch = t[i]
        if not dq and ch in _RAW_STOP:
            break
        if ch == "\\":
            nxt = t[i + 1:i + 2]
            if dq and nxt not in _DQ_ESC:
                val.append("\\" + nxt)
            elif nxt != "\n":
                val.append(nxt)
            i += 2
            continue
        if ch == '"':
            dq = not dq
            i += 1
            continue
        if ch == "'" and not dq:
            end = t.find("'", i + 1)
            if end < 0:
                return None
            val.append(t[i + 1:end])
            i = end + 1
            continue
        if ch == "`" or (ch == "$" and t[i + 1:i + 2] == "("):
            end = _skip_sub(t, i)
            if end is None:
                return None
            val.append(_NEVER)
            i = end
            continue
        if ch == "$" and t[i + 1:i + 2] in ("'", '"') and not dq:
            val.append(_NEVER)              # `$'...'` and `$"..."`: read as no plain word
            i += 1
            continue
        if ch == "$" and t[i + 1:i + 2] == "{":
            end = t.find("}", i)
            if end < 0:
                return None
            val.append(t[i:end + 1])
            i = end + 1
            continue
        val.append(ch)
        i += 1
    if dq:
        return None
    raw.append(t[start:i])
    return "".join(raw), "".join(val), i


def _raw_cmds(t: str):
    """ux2 fix F7: the simple commands of a text as written, each a list of (raw word, value),
    a redirection and its word dropped, a comment skipped; None where a quote is left open."""
    cmds, cur, i = [], [], 0
    while i < len(t):
        ch = t[i]
        if ch in " \t\r" or t[i:i + 2] == "\\\n":
            i += 1 + (ch == "\\")
            continue
        if ch == "#":
            i = t.find("\n", i) if "\n" in t[i:] else len(t)
            continue
        if ch in "<>" or t[i:i + 2] == "&>":
            if cur and cur[-1][0].isdigit() and i and t[i - 1] not in " \t":
                cur.pop()                    # `2>`: the descriptor is no word
            while i < len(t) and t[i] in "<>&|-":
                i += 1
            if t[i:i + 1] == "(":
                return None                  # `<(`: a process substitution
            while i < len(t) and t[i] in " \t":
                i += 1
            got = _raw_word(t, i)
            if got is None:
                return None
            i = got[2]
            continue
        if ch in ";&|()\n":
            if cur:
                cmds.append(cur)
            cur, i = [], i + 1
            continue
        got = _raw_word(t, i)
        if got is None:
            return None
        cur.append(got[:2])
        i = got[2]
    if cur:
        cmds.append(cur)
    return cmds


def _raw_args(c, ctx):
    """ux2 fix F7: `c`'s args as the line wrote them: the one tail of the line's commands (a
    level-1 command: of the commands in its words' values) that ends in `c`'s name and args;
    None where none does, or two differ."""
    tops = _raw_cmds(ctx.command)
    if tops is None or not c.args:
        return None
    cands = tops
    if c.level:
        cands = [d for cmd in tops for _r, v in cmd for d in (_raw_cmds(v) or [])]
    n, got = len(c.args), set()
    for cmd in cands:
        if (len(cmd) > n and [v for _r, v in cmd[-n:]] == list(c.args)
                and posixpath.basename(cmd[-n - 1][1]) == c.name):
            got.add(tuple(r for r, _v in cmd[-n:]))
    return list(got.pop()) if len(got) == 1 else None


def _in_place(raw: str, keep: set):
    """ux2 fix F7: the raw word with each bare `$NAME` or `${NAME}` outside `keep` as `${NAME:?}`
    where it stands, double-quoted where it stood bare; its quotes, escapes and globs kept. None
    for a word holding a substitution, a `${...}` that is no plain name, or a `$'...'`."""
    out, i, dq, closed = [], 0, False, _closed(raw)
    while i < len(raw):
        ch = raw[i]
        if ch == "'" and not dq:
            end = raw.find("'", i + 1)
            if end < 0:
                return None
            out.append(raw[i:end + 1])
            i = end + 1
            continue
        if ch == "\\":
            out.append(raw[i:i + 2])
            i += 2
            continue
        if ch == '"':
            dq = not dq
        elif ch == "`":
            return None
        elif ch == "$":
            m = (_REF if i < closed else _REF_OPEN).match(raw, i)
            if m is None:
                if raw[i + 1:i + 2] in ("(", "{", "'", '"'):
                    return None
            else:
                n = m.group(2) or m.group(3)
                g = m.group(0) if m.group(1) or n in keep else "${" + n + ":?}"
                out.append(g if dq or g == m.group(0) else '"' + g + '"')
                i = m.end()
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def _rewrite(raw: str, keep: set):
    """ux2 R1, fix F7: a word rewritten with its variables guarded: a word of plain letters and
    variables alone double-quoted whole (`"${S:?}/x"`), any other in place (`_in_place`).
    Review 3 F2: a word that starts with a `~` but no tilde prefix `_dq` keeps (`~$S`, `~"$S"`)
    gives None, the generic example, since zsh expands `~$S` and a quoted one would not."""
    if raw.startswith("~") and not _TILDE.match(raw):
        return None
    if _ZSH_MOD.search(raw):                # lg-rewrite-edges R3 (n579): bash and zsh differ
        return None
    rest = _ref_sub("", raw)
    if not rest or _PLAIN.match(rest):
        return _guard(raw, keep)
    return _in_place(raw, keep)


def _rm_fix(c, k: int, ctx):
    """ux2 R1, R2: (the line's rm with each refused word rewritten, (the first refused word,
    its unguarded names, the word with them empty)), or None where a refused word holds a `$(`
    or a `${...}` that is no plain name. Fix F7: the words as the line wrote them; where they
    cannot be found, or a rewrite changes nothing, None."""
    raws = _raw_args(c, ctx)
    if raws is None:
        return None
    words, first = ["rm"], None
    for a, r in zip(c.args, raws):
        if not _unsafe(a, c, k, ctx):
            words.append(r)
            continue
        names, plain = _bare_names(a)
        if not plain:
            return None
        keep = {n for n in names if _fixed(n, c, k, ctx)}
        g = _rewrite(r, keep)
        if g is None or g == r:
            return None
        if first is None:
            out = [n for n in dict.fromkeys(names) if n not in keep]
            empty = _ref_sub(lambda m: "" if (m.group(2) or m.group(3)) in out else m.group(0), a)
            first = (a, out, empty)
        words.append(g)
    line = " ".join(words)
    return None if _ESCAPED.search(line) else (line, first)     # review 2 F9: the generic line


def _rm(c, k, ctx, cell):
    """R8: a recursive `rm` with a word that holds a variable once each `${NAME:?...}` is out,
    other than one the line set to a fixed value (ux2 R4)."""
    if c.name.lower() != "rm" or not any(_recursive(a) for a in c.args):
        return None
    if not any(_unsafe(a, c, k, ctx) for a in c.args):
        return None
    ctx.fix = _rm_fix(c, k, ctx)
    if cell == PRODUCT:
        return (None, (PRODUCT,))
    return ctx.at_here(cell)


def _git(c):
    """git's (globals, subcommand, rest) for a `Cmd` named git, case-blind, else None."""
    if c.name.lower() != "git":
        return None
    return shellreader.git_words(c.args)


def _elsewhere(c, globs, here=None) -> bool:
    """Whether git is aimed away from where the shell stands. With `here` (lg-rewrite-edges'
    review 1 N3, for `git init`), `-C` words that lead back to the shell's folder are no
    elsewhere: `git -C . init` is a bare `git init` there; n599: each `-C` read from the folder
    the one before it names (`git -C sub -C .. init`), lexically, as `_here_word` reads one."""
    if any(p.startswith(_ENV_ELSEWHERE) for p in c.pre):
        return True
    h = posixpath.normpath(here) if here else None
    at = h
    for o, v in globs:
        if o.split("=", 1)[0] not in _ELSEWHERE:
            continue
        if not (h and o == "-C" and v is not None):
            return True
        at = _named_path(v, at, h)
        if at is None:
            return True
    return at != h


def _last_move(c, k: int, ctx):
    """ux2: the index and command of the last `cd`, `pushd` or `popd` before the k-th command,
    at its level, or None."""
    for j in range(k - 1, -1, -1):
        d = ctx.cmds[j]
        if d.level == c.level and d.name in _MOVES:
            return j, d
    return None


def _cd_word(d):
    """The one folder word of a `cd`, past its flags, else None (`cd`, `cd -`)."""
    if d.name != "cd":
        return None
    ops = [a for a in d.args if a == "-" or not a.startswith("-")]
    return ops[0] if len(ops) == 1 and ops[0] != "-" else None


def _norm(w: str):
    """A folder word as a path, or None for one that names no new folder (`.`, `..`, `/`)."""
    n = posixpath.normpath(w) if w else ""
    return None if all(p in ("", ".", "..") for p in n.split("/")) else n


# review 1 F1: the shell's own folder by name: `~+`, `$PWD`, `${PWD}` or `${PWD:?...}`
_HERE_HEAD = re.compile(r"(?:~\+|\$PWD|\$\{PWD(?::\?[^}]*)?\})(?=/|\Z)")


def _named_path(w: str, base: str, here: str):
    """n599: the folder a word names, read from `base` lexically, no filesystem: `~+`, `$PWD`,
    `${PWD}` or `${PWD:?...}` at its head stand for `here`, the shell's folder; None for a word
    with any other expansion or tilde."""
    m = _HERE_HEAD.match(w)
    if m:
        return posixpath.normpath(here + "/" + w[m.end():])
    if _EXPANDS.search(w) or w.startswith("~"):
        return None
    return posixpath.normpath(posixpath.join(base, w))


_NOWHERE = "/" + _NEVER                 # n599: the shell's folder where the call names none


def _here_word(w: str, here=None) -> bool:
    """lg-rewrite-edges R2 (n578): whether a cd word names the folder the shell stands in, read
    lexically, no filesystem: no expansion, and its path normalises to `.` (`.`, `./`, `./.`).
    Review 1 F1: or it is `~+`, `$PWD`, `${PWD}` or `${PWD:?...}` then a rest that normalises
    to it, or an absolute literal that normalises to `here`, the shell's folder. n599: or a
    relative literal that leads back to `here` through `..` (`../a` in `.../a`, `~+/sub/..`)."""
    h = posixpath.normpath(here) if here else _NOWHERE
    return _named_path(w, h, h) == h


_INIT_TAKES = frozenset({"-b", "--initial-branch", "--template", "--separate-git-dir",
                         "--object-format", "--ref-format"})


def _no_folder(rest: list) -> bool:
    """Whether a `git init`'s own words name no folder: flags and their operands alone.
    lg-rewrite-edges R1 (n576): `--separate-git-dir`'s operand is a folder, so the line is
    judged as main judges it, never as one into a folder the line made."""
    i = 0
    while i < len(rest):
        if rest[i].split("=", 1)[0] == "--separate-git-dir":
            return False
        if rest[i] in _INIT_TAKES:
            i += 1
        elif not rest[i].startswith("-"):
            return False
        i += 1
    return True


_R5_W = r"(" + _LIT + r"+|\"[^\"\n]*\"(?:/" + _LIT + r"+)?)"
_R5 = re.compile(r"(?:([A-Za-z_][A-Za-z0-9_]*=(?:'[^'\n]*'|\"[^\"\n]*\"|" + _LIT
                 + r"+))[ \t]*(?:;|&&)[ \t]*)?mkdir(?:[ \t]+-p)?[ \t]+" + _R5_W
                 + r"[ \t]+&&[ \t]+cd[ \t]+" + _R5_W
                 + r"[ \t]+&&[ \t]+git[ \t]+init(?:[ \t]+-q)?[ \t]*(?:\Z|&&)")


_WORD_START = re.compile(r"[A-Za-z0-9_]")


def _made(k: int, ctx) -> bool:
    """ux2 R5 (entry 11 as amended), as an allowlist (the hardening round): the k-th command is
    the init of a line that is `mkdir [-p] W && cd W && git init [-q]`, optionally `&& ...` after,
    the same raw W thrice, W a relative literal of `_LIT` with no `..` segment, not `.`, that does
    not exist under the cwd now. Review 3 F1: W starts with a word character, since zsh's cd
    reads `+N` or `-N` as a stack entry and `-` as OLDPWD. Review 3 F3: or the line is
    `NAME=VALUE; ` (or `&&`) then that, W a double-quoted use of NAME (`_dq_use`), VALUE as
    R4's (`_r4_value`), and the folder VALUE/REST does not exist now."""
    m = _R5.match(ctx.command.lstrip(" \t"))
    if m is None or m.group(2) != m.group(3) or ctx.here is None:
        return False
    w, cmds, off = m.group(2), ctx.cmds, 1 if m.group(1) else 0
    if off:
        a = _r4_value(m.group(1))
        rest = _dq_use(w, a[0]) if a else None
        if rest is None:
            return False
        w = a[1] + ("/" + rest if rest else "")
    elif not _WORD_START.match(w) or ".." in w.split("/") or _norm(w) is None:
        return False
    if _GLOB.search(w):                     # lg-rewrite-edges R4 (n580): a glob W is no folder
        return False                        # the line made; `_R5` admits `-p` alone (no --mode)
    if k != 2 + off or len(cmds) < 3 + off or any(c.level for c in cmds[:3 + off]) or [
            c.name for c in cmds[off:3 + off]] != ["mkdir", "cd", "git"]:
        return False
    return not os.path.lexists(os.path.join(ctx.here, w))


def _init(c, k, ctx, cell):
    """R9: `git init` or `git init-db`, aimed nowhere else, while the shell stands in a
    checkout. A `cd` in the line is not trusted, but one into a folder the line made (ux2 R5);
    the refusal holds `git -C "<the cd's word>" init -q` (ux2 R3), the word as the line wrote it
    with each bare name as `${NAME:?}` (fix F9), else the generic line, as for a word after
    `init` that starts with a `~` but no tilde prefix (review 4 F1)."""
    g = _git(c)
    if g is None or g[1] not in ("init", "init-db") or _elsewhere(c, g[0], ctx.here):
        return None
    move = _last_move(c, k, ctx)
    word = _cd_word(move[1]) if move else None
    if word is not None and _no_folder(g[2]) and _made(k, ctx):
        return None
    raw = _raw_args(move[1], ctx) if word is not None else None
    there = _rewrite(raw[move[1].args.index(word)], set()) if raw else None
    if any(w.startswith("~") and not _TILDE.match(w) for w in g[2]):
        there = None                        # review 4 F1: `~$S` after init, as `_rewrite` does
    if word is not None and _here_word(word, ctx.here):
        there = None                        # lg-rewrite-edges R2: `-C .` repeats the refused act
    if there is not None:                   # fix F9: the cd word as written, its names guarded
        rest = [_shown(w) for w in g[2] if w not in ("-q", "--quiet")]
        fix = " ".join([f"git -C {there} init -q", *rest])
        ctx.fix = None if _ESCAPED.search(fix) else fix     # review 2 F9: the generic line
    return ctx.at_here(cell)


def _sets_identity(rest: list) -> bool:
    if rest and rest[0] in _CFG_FIRST:
        return False
    if any(w.split("=", 1)[0] in _CFG_READS for w in rest):
        return False
    words = rest[1:] if rest and rest[0] == "set" else rest
    ops, i, done = [], 0, False
    while i < len(words):
        w = words[i]
        if not done and w == "--":
            done = True
        elif not done and w in _CFG_TAKES:
            i += 1
        elif done or not w.startswith("-") or w == "-":
            ops.append(w)
        i += 1
    return len(ops) >= 2 and ops[0].lower() in _IDENTITY


def _identity(c, k, ctx, cell):
    """R10: a `git config` that sets `user.name` or `user.email`, where R9 would judge."""
    g = _git(c)
    if g is None or g[1] != "config" or _elsewhere(c, g[0]) or not _sets_identity(g[2]):
        return None
    return ctx.at_here(cell)


def sweeping(sub: str, rest: list) -> bool:
    """R11: a `git add` or `git stage` of everything, or a `git commit -a`."""
    if sub in ("add", "stage"):
        done, i = False, 0
        while i < len(rest):
            w = rest[i]
            if done or not w.startswith("-") or w == "-":
                if w in _ADD_OPS:
                    return True
            elif w == "--":
                done = True
            elif w in _ADD_LONG:
                return True
            elif w == "--pathspec-from-file":
                i += 1
            elif not w.startswith("--") and set("Au") & set(w[1:]):
                return True
            i += 1
        return False
    if sub == "commit":
        i = 0
        while i < len(rest):
            w = rest[i]
            if w == "--":
                return False
            if w == "--all":
                return True
            if w in _COMMIT_LONG:
                i += 2
                continue
            if w.startswith("-") and not w.startswith("--"):
                for n, ch in enumerate(w[1:]):
                    if ch == "a":
                        return True
                    if ch in _COMMIT_TAKES:
                        i += 1 if n == len(w) - 2 else 0
                        break
                    if ch in _COMMIT_ATTACHED:
                        break
            i += 1
    return False


# ---- R12: the checkout the sweep would write ----------------------------------------------------

_ASSIGN = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=(.*)\Z", re.S)
_EXPORTS = frozenset({"export", "local", "readonly", "declare", "typeset"})
_LOCALS = frozenset({"local", "declare", "typeset"})
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_ONEVAR = re.compile(r"\$(?:([A-Za-z_][A-Za-z0-9_]*)|\{([A-Za-z_][A-Za-z0-9_]*)\})\Z")
_HOLDS_VAR = re.compile(r"\$(?:[A-Za-z_]|\{)")
_SAFE_VAR = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*:\?")
_MKTEMP = re.compile(r"(?:\$\(|`)\s*mktemp(?:\s|\)|`|\Z)")
_EXPANDS = re.compile(r"[$`]")
# a subshell, a pipe or a background job may hold an assignment the reader gives at level 0, and
# the `Cmd` carries no scope (R1): such a line is read again in its text (`_unsure`, review 1 F1)
_SCOPED = re.compile(r"[(|`]|(?<![&>])&(?![&>])")
_CLOSES = re.compile(r"[)}`|]|(?<![&>|])&(?![&>])")
_PIPE = re.compile(r"(?<!\|)\|(?!\|)")
_BRACED = re.compile(r"\$\{[^{}]*\}")


def _assigns(cmds) -> dict:
    """Each variable's assignments in the line: [(the command's index, the value or None, the
    level, whether it stands alone: in a command of assignments alone, or after `export` and
    its kin, with no reserved word before it)]."""
    out = {}
    for k, c in enumerate(cmds):
        clean = all(_ASSIGN.match(p) for p in c.pre)
        for p in c.pre:
            m = _ASSIGN.match(p)
            if m:
                out.setdefault(m.group(1), []).append((k, m.group(2), c.level,
                                                       clean and c.name == ""))
        if c.name in _EXPORTS:
            # ux2 fix F3: a flag but `-x` or `-r` (`-n`, a nameref; `-a`, `-i`) makes no fixed
            # value, nor does a bare name after `local`, `declare` or `typeset` (a local, unset)
            odd = c.name != "export" and any(a[:1] in "-+" and a not in ("-x", "-r")
                                              for a in c.args if not _ASSIGN.match(a))
            for a in c.args:
                m = _ASSIGN.match(a)
                if m:
                    out.setdefault(m.group(1), []).append(
                        (k, None if odd else m.group(2), c.level, clean and not odd))
                elif c.name in _LOCALS and _NAME.fullmatch(a):
                    out.setdefault(a, []).append((k, None, c.level, False))
        if c.name in ("for", "select") and c.args:
            out.setdefault(c.args[0], []).append((k, None, c.level, False))
        if c.name in ("read", "mapfile", "readarray", "getopts", "printf", "wait"):   # R5: -p
            for a in c.args:
                if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", a):
                    out.setdefault(a, []).append((k, None, c.level, False))
    return out


def _tilde(w: str, env):
    if w == "~" or w.startswith("~/"):
        home = env.get("HOME")
        return home + w[1:] if home else None
    return None if w.startswith("~") else w


def _unsure(name: str, text: str) -> bool:
    """Whether something on the line may change the scope of `name`'s assignment before the
    sweep reads it (review 1 F1): a pipe before the sweep's word, or a `)`, a `}`, a backtick or a
    lone `&` between the assignment and that word. The text is read as written, quotes and all,
    so a doubt answers yes; a line with none of `( | ` &` answers no at once."""
    if not _SCOPED.search(text):
        return False
    n = re.escape(name)
    starts = [m.start() for m in re.finditer(r"(?<![\w$])" + n + "=", text)]
    word = r"\$(?:\{" + n + r"\}|" + n + r"(?!\w))"
    ends = [m.start() for m in re.finditer(r"(?<![\w-])-C\s*['\"]?" + word, text)] or \
        [m.start() for m in re.finditer(r"\$(?:\{" + n + r"[}:]|" + n + r"(?!\w))", text)]
    if not starts or not ends or starts[0] > ends[-1]:
        return True
    if _PIPE.search(text, 0, ends[-1]):
        return True
    return bool(_CLOSES.search(_BRACED.sub("", text[starts[0]:ends[-1]])))


def _assigned(name: str, c, k: int, ctx):
    """The one assignment R12 follows: (`literal`, value, unsure), (`mktemp`, None, False) or
    None. `unsure`: the line may run the sweep where the assignment does not hold (`_unsure`)."""
    got = ctx.assigns.get(name, [])
    if len(got) != 1:
        return None
    j, val, level, alone = got[0]
    if j >= k or level != c.level or not alone or val is None:
        return None
    if _MKTEMP.match(val):
        return ("mktemp", None, False)
    if _EXPANDS.search(val):
        return None
    lit = _tilde(val, ctx.env)
    return ("literal", lit, _unsure(name, ctx.command)) if lit is not None else None


def _spelled(v: str, c, k: int, ctx):
    """R12's three spellings of a `-C` word that pass the command, or None."""
    if _SAFE_VAR.search(v):
        return "a -C word that stops on an empty variable, `${NAME:?}`"
    m = _ONEVAR.match(v)
    if m:
        got = _assigned(m.group(1) or m.group(2), c, k, ctx)
        return "a -C variable the line assigns once from mktemp" if got and \
            got[0] == "mktemp" else None
    if _HOLDS_VAR.search(v):
        return "a -C word longer than the variable it holds"
    return None


def _literal(v: str, c, k: int, ctx, beside: bool = False):
    """A `-C`, `--work-tree` or `--git-dir` word as a path, or None to skip it. With `beside`, a
    followed variable whose scope may change is skipped: the folder so far (review 1 F1)."""
    m = _ONEVAR.match(v)
    if m:
        got = _assigned(m.group(1) or m.group(2), c, k, ctx)
        if not got or got[0] != "literal" or (beside and got[2]):
            return None
        return got[1]
    if _EXPANDS.search(v):
        return None
    return _tilde(v, ctx.env)


def _named(globs, c, opt: str, var: str):
    for o, v in globs:
        if o == opt and v is not None:
            return v
        if o.startswith(opt + "="):
            return o.split("=", 1)[1]
    for p in c.pre:
        if p.startswith(var):
            return p[len(var):]
    return None


def _target(start, globs, c, k: int, ctx, beside: bool = False):
    """The folder a sweep writes from one starting folder, or None where git stops; `beside` as
    in `_literal`."""
    f = start if start is not None and os.path.isdir(start) else ctx.here
    for o, v in globs:
        if o != "-C" or v is None:
            continue
        w = _literal(v, c, k, ctx, beside)
        if w is None:
            continue
        f = os.path.normpath(os.path.join(f, w))
        if not os.path.isdir(f):
            return None
    wt = _named(globs, c, "--work-tree", "GIT_WORK_TREE=")
    gd = _named(globs, c, "--git-dir", "GIT_DIR=")
    wt = None if wt is None else _literal(wt, c, k, ctx, beside)
    gd = None if gd is None else _literal(gd, c, k, ctx, beside)
    if wt is not None:
        return os.path.normpath(os.path.join(f, wt))
    if gd is not None:
        g = os.path.normpath(os.path.join(f, gd))
        return os.path.dirname(g) if os.path.basename(g) == ".git" else g
    return f


def _sweep(c, k, ctx, cell):
    """R11, R12: a sweep whose checkout, from any folder the command may run in, is armed."""
    g = _git(c)
    if g is None or ctx.here is None or not sweeping(g[1], g[2]):
        return None
    for o, v in g[0]:
        if o == "-C" and v is not None:
            why = _spelled(v, c, k, ctx)
            if why:
                ctx.passes.append(why)
                return None
    return _found(c, k, ctx, cell, g[0])


def _found(c, k, ctx, cell, globs):
    """R12's finding: (top, arming) of the first armed checkout a git command may act on, from
    each folder it may run in, the followed variable alone and beside the folder so far."""
    for start in c.heres:
        for beside in (False, True):
            top = top_of(_target(start, globs, c, k, ctx, beside), ctx.tops)
            got = ctx.armed(cell, top) if top else None
            if got:
                return (top, got)
    return None


# ---- g10: the push rule -------------------------------------------------------------------------

_PUSHES = frozenset({"push", "send-pack", "http-push"})
_TOOLS = frozenset({"agentik-session", "claude-session"})
_SHELL_NAMES = frozenset({"sh", "bash", "zsh", "dash"})
_PY_NAME = re.compile(r"python[0-9.]*\Z")
_LAND_PUSH = frozenset({"--p", "--pu", "--pus", "--push"})    # what argparse takes, measured
_LAND_TAKES = ("--session", "--wall", "--timeout", "--cpu")   # land's options with an operand
# n607: land's and train's options with none, which a test holds as the parsers have them
_LAND_FLAGS = ("--dry-run", "--fresh", "--help", "--in-job", "--install", "--push")
_HOME = re.compile(r"\$(?:HOME(?![A-Za-z0-9_])|\{HOME\})")
_BRACE_LIST = re.compile(r"\{(?:[^{},.]|\.(?!\.))*(?:,|\.\.)[^{}]*\}")
# review 1 fix 1: a command word another command may run, by its base name (a python name too)
_STARTS = frozenset({"git", "gh", "agentik", *_TOOLS, *_SHELL_NAMES})
# the commands whose words are data, never a command they run; any other command's are read
_PRINTERS = frozenset({"echo", "printf", "print", "grep", "egrep", "fgrep", "rg", "ag", "ack",
                       "sed", "awk", "cat", "head", "tail", "less", "more", "wc", "sort", "uniq",
                       "tee", "ls", "test", "[", "[[", ":", "true", "false", "man", "which",
                       "type", "whence", "where", "help", "pbcopy", "say", "logger", "jq",
                       "printenv", "export", "local", "readonly", "declare", "typeset", "read",
                       "alias", "unalias", "basename", "dirname", "realpath", "readlink", "cut",
                       "tr", "diff", "cmp",
                       # review 2 F2: the file commands, whose paths are data
                       "cp", "mv", "ln", "install", "chmod", "touch", "mkdir", "shasum", "stat",
                       "tar"})


def _py_script(args: list):
    """(the script word, the words after it) of a python's arguments; `-m claude_session` or
    `-m claude_session.<x>` reads as the tool. None for `-c`, another module, or a script from
    the input."""
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            i += 1
            break
        if not a.startswith("-") or a == "-":
            break
        j = i + 1
        if not a.startswith("--"):
            for n, ch in enumerate(a[1:], 2):
                if ch == "c":
                    return None
                if ch in "mWX":
                    op = a[n:] or (args[j] if j < len(args) else "")
                    j += 0 if a[n:] else 1
                    if ch == "m":                       # review 1 fix 5: any of its modules
                        tool = op == "claude_session" or op.startswith("claude_session.")
                        return ("agentik-session", args[j:]) if tool else None
                    break
        i = j
    return (args[i], args[i + 1:]) if i < len(args) and args[i] != "-" else None


def _launched(c):
    """R3, rp7 R8: (the base name, case-blind, of the word that runs, the words after it): the
    command word, or an interpreter's script word; None for an interpreter that runs no file."""
    name = c.name.lower()
    if _PY_NAME.match(name):
        got = _py_script(c.args)
    elif name in _SHELL_NAMES:
        how, i = shellreader._script(c.args)
        got = (c.args[i], c.args[i + 1:]) if how == "file" else None
    else:
        got = (c.name, c.args)
    return None if got is None else (os.path.basename(got[0]).lower(), got[1])


def _past_door(rest: list) -> int:
    """Review 1 fix 8: the index of the door's tool word. The door takes no option before a
    tool's name (`--version`, `-h`, `--help` stand alone); any other leading flag hands the whole
    line to `agentik-suite`, which may hand it on, so flags before the tool word are read past."""
    i = 0
    while i < len(rest) and rest[i].startswith("-") and not _veiled(rest[i]):
        i += 1
    return i


def _tool_words(c, veil: bool = True):
    """R3: the words after the session tool's own word(s), or None for a command that runs no
    session tool: its command word, or an interpreter's script word, by its base name. Without
    `veil` (review 2 F2), a word the shell expands is read as no tool's word."""
    got = _launched(c)
    if got is None:
        return None
    base, rest = got
    if base in _TOOLS:
        return rest
    if base != "agentik":
        return None
    i = _past_door(rest)
    if i >= len(rest):
        return None
    if _veiled(rest[i]):                    # review 1 fix 2: at `session`'s place, read as `gate`'s
        return rest[i:] if veil else None
    return rest[i + 1:] if rest[i] == "session" else None


def _veiled(w: str) -> bool:
    """Review 1 fix 2: a word the shell expands at a verb's place: it holds `$`, a backtick or a
    brace list, or a space (the reader's text of a backtick substitution)."""
    return bool(_EXPANDS.search(w) or _BRACE_LIST.search(w)) or any(ch.isspace() for ch in w)


def _bare_veil(text: str) -> bool:
    """sq2b review 2 F1, review 3 F2: whether the line holds an expansion the shell may split into
    words: a `$`, a backtick or a brace list outside quotes, a substitution's own text read as
    bare even in double quotes. A comment is dropped to its newline first; a quote left open, or
    a text the mask cannot read, reads as a split."""
    out = []
    if _scan(text, 0, "", out) != len(text):
        return True
    bare = "".join(out)
    return bool(_EXPANDS.search(bare) or _BRACE_LIST.search(bare))


def _line_splits(ctx) -> bool:
    """`_bare_veil` of the call's line, read once a call."""
    if getattr(ctx, "splits", None) is None:
        ctx.splits = _bare_veil(ctx.command or "")
    return ctx.splits


def _line_globs(ctx) -> bool:
    """n489: whether the call's line has a glob character outside quotes, read once a call; a
    text the mask cannot read reads as one."""
    if getattr(ctx, "globs", None) is None:
        out = []
        ctx.globs = (_scan(ctx.command, 0, "", out) != len(ctx.command)
                     or bool(_GLOB.search("".join(out))))
    return ctx.globs


def _scan(text: str, i: int, stop: str, out: list) -> int:
    """`_bare_veil`'s mask from `i`: the bare text into `out`, quoted text as a space; the index
    of the `stop` that ends the part (`"`, `)` of a `$(`, a backtick; "" the text's end), or -1."""
    depth, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "\\":
            out.append("  ")
            i += 2
            continue
        if stop == '"':
            if ch == '"':
                return i
            sub = "`" if ch == "`" else ")" if text.startswith("$(", i) else None
            if sub:                         # a substitution's text is bare to its own shell
                i = _scan(text, i + (1 if sub == "`" else 2), sub, out)
                if i < 0:
                    return -1
            else:
                out.append(" ")
            i += 1
            continue
        if ch == stop == "`" or (ch == ")" and stop == ")" and depth == 0):
            return i
        if ch == "'" or ch == '"':
            i = text.find("'", i + 1) if ch == "'" else _scan(text, i + 1, '"', out)
            if i < 0:
                return -1
            out.append(" ")
        elif ch == "#" and (i == 0 or text[i - 1] in " \t\n;&|()<>"):
            j = text.find("\n", i)         # review 3 F2: a comment, to its newline
            i = n if j < 0 else j
            continue
        else:
            depth += stop == ")" and ((ch == "(") - (ch == ")"))
            out.append(ch)
        i += 1
    return i if stop == "" else -1


def _takes(w: str) -> bool:
    """Whether `w` is land's or train's option with an operand, or an abbreviation of one only
    (n607: `_run_repo`'s rule; an abbreviation a flag shares is argparse's ambiguity)."""
    named = [o for o in (*_LAND_TAKES, *_LAND_FLAGS) if o.startswith(w)]
    return len(w) > 2 and "=" not in w and bool(named) and all(o in _LAND_TAKES for o in named)


def _pushing_verb(words: list, veil: bool = True, split=None, seen=None, glob=None):
    """R3: the repo operands of `gate publish`, or of `gate land` or `gate train` (sq2b) with
    `--push` (or an abbreviation argparse takes) before a `--`, each at the verb's position as
    the tool's parser places it; None for any other verb. Without `veil` (review 2 F2), a word
    the shell expands is never the verb's or the flag's. Where `split()` holds (sq2b review 2 F1:
    the line has an expansion outside quotes; no `split`, it holds), a train's veiled operand
    may be several words. ux1 R2: `seen` (a list) takes ("verb" or "flag", the word) for a
    veiled word it reads as a push. n489: for land and train, a veiled value of an option that
    takes one (`--wall $W`) reads as a push where `split()` holds, and a word before `--` that
    may match a spelling of `--push` as a pattern (`--pu*`, `*`) where `glob()` holds (the line
    has a glob character outside quotes; no `glob`, it holds). Fix 1 F4: so does a land's operand
    before `--` with a variable or a brace list (`$X`, `{--push,}`; a command's output, as g10
    reads it, is no flag) where `split()` holds; such a first operand gives every operand as a
    repo."""
    i = 0
    for want in ("gate", None):
        while i < len(words) and words[i].startswith("-"):
            if _veiled(words[i]):
                _saw(seen, veil, "flag", words[i])
                return [] if veil else None             # review 1 fix 2: a word the shell expands
            i += 1                                      # global and gate's options: no operand
        if i < len(words) and _veiled(words[i]):
            _saw(seen, veil, "verb", words[i])
            return [] if veil else None
        if i >= len(words) or (want and words[i] != want):
            return None
        i += 1
    verb, rest = words[i - 1], words[i:]
    verb = "train" if verb == "batch-merge" else verb      # mh1c R1: the same verb
    if verb not in ("publish", "land", "train"):
        return None
    ops, push, done, j, hid, read = [], False, False, 0, False, False
    while j < len(rest):
        w = rest[j]
        if (veil and not done and verb != "publish" and _GLOB.search(w)
                and any(fnmatch.fnmatchcase(p, w) for p in _LAND_PUSH)
                and (glob is None or glob())):
            push = True                     # n489: a bare glob the shell may make `--push`
            _saw(seen, veil, "flag", w)
        if done or not w.startswith("-") or w == "-":
            ops.append(w)
        elif w == "--":
            done = True
        elif w in _LAND_PUSH:
            push = read = True
        if veil and not done and _veiled(w) and (
                w.startswith("-") or (verb != "train" and len(ops) > 4)
                or (verb == "land" and _var_or_brace(w) and (split is None or split()))):
            push = True             # review 1 fix 2, review 2 F1: a flag, or past land's 4 operands;
            _saw(seen, veil, "flag", w)     # fix 1 F4: land's operand the shell may split or brace
        elif verb in ("land", "train") and _takes(w):
            v = rest[j + 1] if j + 1 < len(rest) else ""
            if veil and _veiled(v) and (split is None or split()):
                push = True                 # n489: a bare value the shell may split
                _saw(seen, veil, "flag", v)
            j += 1
        elif verb == "train" and veil and not done and _veiled(w):
            hid = True              # sq2b review 1 G1: an operand, judged by the line's count below
        j += 1
    if verb == "publish":
        return ops
    if hid and (len(ops) < 4 or (len(ops) - 1) % 3 or split is None or split()):
        push = True                 # split, or not one repo and whole triples: it may hide one
    if read and seen:               # ux1 fix F3: a `--push` it read decides; no word is named
        seen.clear()
    if push and ops and veil and _var_or_brace(ops[0]):
        return ops                  # fix 1 F4: a veiled first operand; the repo may be any after it
    return ops[:1] if push else None


def _var_or_brace(w: str) -> bool:
    """Fix 1 F4: whether a word holds a variable or a brace list, a substitution's output aside."""
    w = _SUB_TEXT.sub("", w.replace(shellreader._SUB_OUT, ""))
    return bool(_EXPANDS.search(w) or _BRACE_LIST.search(w))


_SUB_TEXT = re.compile(r"\$\((?:[^()]|\([^()]*\))*\)|`[^`]*`")    # fix 1 F4: a substitution's text


def _saw(seen, veil: bool, kind: str, w: str) -> None:
    """ux1 R2: keep the first veiled word a push was read from, as the shell's line spells it."""
    if veil and seen is not None and not seen:
        seen.append((kind, w.replace(shellreader._SUB_OUT, "$(...)")))


# n294: gh's verbs that write a remote's branch, and a `gh api` path that merges or moves a ref
_GH_WRITES = (["pr", "merge"], ["repo", "sync"])
_GH_API_PATH = re.compile(r"(?:\A|/)(?:merges|merge|merge-upstream|git/refs(?:/.*)?"
                          r"|branches/.+/rename|contents(?:/.*)?)/?\Z")      # fix 1 F2: rename, contents
_GH_FIELDS = ("-f", "-F", "--field", "--raw-field", "--input")
# fix 1 F2: gh api's options with a value; GraphQL mutations that merge or move a branch
_GH_API_TAKES = ("-X", "--method", "-H", "--header", "-f", "--raw-field", "-F", "--field",
                 "--input", "-q", "--jq", "-t", "--template", "--hostname", "-p", "--preview",
                 "--cache")
_GQL_MOVES = re.compile(r"(?<!\w)(?:mergePullRequest|mergeBranch|updateRefs?|createRef|deleteRef"
                        r"|createCommitOnBranch|enablePullRequestAutoMerge)(?!\w)")
_GH_CUT = re.compile(r"[?#]")         # n614: Go's request drops a `#...` fragment as it sends
_GQL_PATH = re.compile(r"(?:\A|/)graphql/?\Z")      # n612: `graphql`, `/graphql`, a URL
# n611: the write verbs' options with a value, long and short, `-R`/`--repo` in both
_GH_WRITE_TAKES = {
    ("pr", "merge"): (("--body", "--subject", "--body-file", "--author-email",
                       "--match-head-commit", "--repo"), "btFAR"),
    ("repo", "sync"): (("--branch", "--source", "--repo"), "bsR")}
# n613: a field flag glued to its value; a GraphQL variable a query declares (`$name:`)
_GH_GLUED = ("--field=", "--raw-field=", "-F", "-f")
_GQL_VAR = re.compile(r"\$([A-Za-z_]\w*)")
# sw8 fix round B1: an operation's variable list, a declaration in it; what the shell fills
_GQL_OP = re.compile(r"(?:query|mutation|subscription)(?:\s+[A-Za-z_]\w*)?\s*\(")
_GQL_DECL = re.compile(r"\$([A-Za-z_]\w*)\s*:")
_SH_KEEPS = re.compile(r"\s|\Z")        # hardening F1: any other `$` may be zsh's (`$=Q`, `$^Q`)


def _gh_help(a: list, verb: list) -> bool:
    """n611: whether a gh write verb asks for its help: a word `-h` or `--help` that is no
    option's value (pflag takes `--body --help` as the body, and `-db -h` as `-d -b -h`)."""
    longs, shorts = _GH_WRITE_TAKES[tuple(verb)]
    i = 0
    while i < len(a):
        w = a[i]
        if w in _HELP:
            return True
        if w in longs:
            i += 1
        elif w[:1] == "-" and w[1:2] not in ("-", ""):
            k = next((j for j, ch in enumerate(w[1:], 1) if ch in shorts), None)
            if k == len(w) - 1:
                i += 1                      # the last letter takes the next word as its value
        i += 1
    return False


def _gh_verb(a: list) -> list:
    """Fix 1 F1: gh's first two words that are no flag, past `-R`/`--repo` and its value wherever
    it stands (`gh pr -R o/r merge`); any other flag is read as taking no value."""
    out, i = [], 0
    while i < len(a) and len(out) < 2:
        if a[i] in ("-R", "--repo"):
            i += 1
        elif not a[i].startswith("-"):
            out.append(a[i])
        i += 1
    return out


def _gh_push(c, ctx=None) -> bool:
    """n294: whether a command is gh writing a remote's branch: `gh pr merge`, `gh repo sync`,
    or `gh api` on a merge or ref path with a method other than GET, named (`-X`, `--method`)
    or implied by a field (`-f`, `--input`). Its folder is where it runs, as a push's."""
    if os.path.basename(c.name).lower() != "gh":
        return False
    a = c.args
    verb = _gh_verb(a)
    if verb in _GH_WRITES:
        return not _gh_help(a, verb)            # fix 1 N1: a write verb's help is a read
    if a[:1] != ["api"]:
        return False
    end = next((w for i, w in enumerate(a[1:], 1)
                if w[:1] != "-" and a[i - 1] not in _GH_API_TAKES), None)
    if end is not None and _GQL_PATH.search(_GH_CUT.split(end, 1)[0]):
        return _gql_moves(a, lambda: _gh_raw(c, ctx))       # n612: `/graphql`, a URL, as sent
    paths = [_GH_CUT.split(w, 1)[0] for w in a[1:] if w[:1] != "-"]     # n614: `#` as `?`
    if not (any(_GH_API_PATH.search(w) for w in paths) or (end and _veiled(end))):
        return False                        # fix 1 F2: a veiled path is a write's unread target
    method = None
    for i, w in enumerate(a[1:], 1):
        if w in ("-X", "--method"):
            method = a[i + 1] if i + 1 < len(a) else ""
        elif w.startswith("--method="):
            method = w[9:]
        elif w.startswith("-X"):
            method = w[2:]
    if method is not None:
        return method.lower() != "get"        # lower: no all-caps word (g2b's no-knob test)
    return any(w in _GH_FIELDS or w.startswith(_GH_FIELDS) for w in a[1:])


def _gql_moves(a: list, raw=lambda: None) -> bool:
    """Fix 1 F2: whether `gh api graphql` may merge or move a branch: a mutation that does, or a
    query the guard cannot read (`--input`, `query=@file`, a value with no `{`); fails closed.
    n613: `--input=`, a field flag glued to its value, and a `$` that is no variable the query
    declares (the shell's, a substitution's) read as unread too. sw8 fix round B1: `raw` gives
    the args as the line spells them (`_raw_args`), read only for a query with a `$`."""
    if any(w == "--input" or w.startswith("--input=") or _GQL_MOVES.search(w) for w in a):
        return True
    spelled = []
    for i, w in enumerate(a):
        v = next((w[len(p):] for p in _GH_GLUED if w.startswith(p)), w)
        if not v.startswith("query="):
            continue
        if v[6:7] == "@" or "{" not in v or "`" in v:
            return True
        if "$" in v:
            if not spelled:
                spelled.append(raw())
            if spelled[0] is None or _sh_fills(spelled[0][i]) or _gql_unread(v[6:]):
                return True                 # fail closed: no spelling read, or the shell's `$`
    return False


def _gh_raw(c, ctx):
    """sw8 fix round B1: `c`'s args as the line spells them, as `_raw_args` finds them, a value
    compared with its backslashes dropped (the reader keeps `\\$` in double quotes, `_raw_word`
    does not); None with no line, where none matches, or two spellings differ."""
    tops = _raw_cmds(ctx.command or "") if ctx is not None else None
    if tops is None or not c.args:
        return None
    cands = tops
    if c.level:
        cands = [d for cmd in tops for _r, v in cmd for d in (_raw_cmds(v) or [])]
    n, got = len(c.args), set()
    want = [w.replace("\\", "") for w in c.args]
    for cmd in cands:
        if (len(cmd) > n and [v.replace("\\", "") for _r, v in cmd[-n:]] == want
                and posixpath.basename(cmd[-n - 1][1]) == c.name):
            got.add(tuple(r for r, _v in cmd[-n:]))
    return list(got.pop()) if len(got) == 1 else None


def _sh_fills(raw: str) -> bool:
    """sw8 fix round B1: whether a word as the line spells it holds a `$` or a backtick the shell
    fills (bare or in double quotes, unescaped), or a `$'...'` or `$"..."` it reads. Hardening F1:
    fails closed on zsh's forms (`$=Q`, `$~Q`, `$^Q`, `$+Q`, `$[...]`): only a `$` before a blank,
    the word's end or, in double quotes, a quote stays a `$`."""
    i, dq, n = 0, False, len(raw)
    while i < n:
        ch = raw[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "'" and not dq:
            end = raw.find("'", i + 1)
            if end < 0:
                return True
            i = end + 1
            continue
        if ch == '"':
            dq = not dq
        elif ch == "`" or (ch == "$" and not _SH_KEEPS.match(raw, i + 1)
                           and not (dq and raw[i + 1] in "'\"")):
            return True
        i += 1
    return False


def _gql_unread(v: str) -> bool:
    """n613: whether a query as gh gets it names a variable it does not declare. sw8 fix round
    B1: strings and `#` comments are dropped first, a declaration counts only in an operation's
    variable list (`query Q($n: Int)`), and a `$` before no name start is no variable; a string
    left open reads as unread."""
    s = _gql_strip(v)
    if s is None:
        return True
    names = _gql_declared(s)
    return names is None or any(n not in names for n in _GQL_VAR.findall(s))


def _gql_strip(v: str):
    """sw8 fix round B1: a query with each string (`"..."`, `\"\"\"...\"\"\"`) and `#` comment as a
    blank; None for a string left open."""
    out, i, n = [], 0, len(v)
    while i < n:
        ch = v[i]
        if ch == "#":
            end = v.find("\n", i)
            i = n if end < 0 else end
            out.append(" ")
            continue
        if ch == '"':
            if v.startswith('"""', i):
                end = v.find('"""', i + 3)
                while end > 0 and v[end - 1] == "\\":
                    end = v.find('"""', end + 1)
                if end < 0:
                    return None
                i = end + 3
            else:
                j = i + 1
                while j < n and v[j] not in '"\n':
                    j += 2 if v[j] == "\\" else 1
                if j >= n or v[j] != '"':
                    return None
                i = j + 1
            out.append(" ")
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _gql_declared(s: str):
    """sw8 fix round B1: the names an operation's variable list declares, at the document's top
    level (no `{` open); None for a list left open."""
    names, depth, i, n = set(), 0, 0, len(s)
    while i < n:
        ch = s[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif depth == 0 and (i == 0 or not (s[i - 1].isalnum() or s[i - 1] in "_$")):
            m = _GQL_OP.match(s, i)
            if m:
                end = s.find(")", m.end())
                if end < 0:
                    return None
                names.update(_GQL_DECL.findall(s, m.end(), end))
                i = end + 1
                continue
        i += 1
    return names


def _pathlike(w: str) -> bool:
    return "/" in w or w in (".", "..") or w.startswith("~")


def _git_dir(start, globs, c, k: int, ctx, beside: bool):
    """Review 1 fix 4: the folder whose repository a push acts on from one starting folder: the
    `-C` folders, then `--git-dir` or `GIT_DIR` (its `.git` read as the folder above); a work
    tree is never judged. None where git stops; `beside` as in `_literal`."""
    f = start if start is not None and os.path.isdir(start) else ctx.here
    for o, v in globs:
        if o != "-C" or v is None:
            continue
        w = _homed(v, c, k, ctx, beside)
        if w is None:
            continue
        f = os.path.normpath(os.path.join(f, w))
        if not os.path.isdir(f):
            return None
    gd = _named(globs, c, "--git-dir", "GIT_DIR=")
    gd = None if gd is None else _homed(gd, c, k, ctx, beside)
    if gd is None:
        return f
    g = os.path.normpath(os.path.join(f, gd))
    return os.path.dirname(g) if os.path.basename(g) == ".git" else g


def _homed(v: str, c, k: int, ctx, beside: bool = False):
    """Review 1 fix 6: `_literal` with `$HOME` and `${HOME}` read from the environment first."""
    home = ctx.env.get("HOME")
    if home and _HOME.search(v):
        v = _HOME.sub(lambda m: home, v)
    return _literal(v, c, k, ctx, beside)


_MOVES = ("cd", "pushd", "popd")


def _home_cd(c, ctx) -> list:
    """Review 1 fix 6: the folders a `cd` or `pushd` whose word holds `$HOME` or `${HOME}` may
    move to, which the reader leaves unknown; [] for any other command."""
    home, out = ctx.env.get("HOME"), []
    if not home or c.name not in ("cd", "pushd") or len(c.args) != 1 \
            or not _HOME.search(c.args[0]):
        return out
    w = _HOME.sub(lambda m: home, c.args[0])
    if _EXPANDS.search(w) or any(ch in w for ch in "*?[{"):
        return out
    for s in [*c.heres, ctx.here]:
        if s is not None or os.path.isabs(w):
            out.append(os.path.normpath(os.path.join(s or "/", w)))
    return out


def _plan(ctx):
    """Review 2 F6, once a call: the line's distinct `$HOME` folders in order; for each command,
    how many of them stand before it and how many moves; the first move's folders."""
    if ctx.plan is None:
        seen, upto, moves, first, n = {}, [], [], [], 0
        for d in ctx.cmds:
            upto.append(len(seen))
            moves.append(n)
            if d.name in _MOVES:
                fs = _home_cd(d, ctx)
                seen.update(dict.fromkeys(fs))
                first = fs if n == 0 else first
                n += 1
        ctx.plan = (list(seen), upto, moves, first)
    return ctx.plan


def _starts_at(c, k: int, ctx) -> list:
    """The distinct folders command `k` may start in, None for the folder so far, the reader's
    unknown. Review 2 F4: where the line's one move before it is a `$HOME` cd, its folder stands
    in place of that unknown; else each `$HOME` folder is judged beside it (review 1 fix 6)."""
    homes, upto, moves, first = _plan(ctx)
    if moves[k] == 1 and first and None in c.heres:
        return list(dict.fromkeys(f for s in c.heres for f in (first if s is None else [s])))
    return list(dict.fromkeys([*c.heres, *homes[:upto[k]]]))


def _bare(name: str):
    """Review 1 fix 6 (L1): a bare repo operand as the verbs resolve it (`land.resolve_repo`,
    read from its defining module, `agentik_runner.land`), or None where it resolves to no one
    checkout. Review 2's N6: a Red alone is that miss; any other fault reaches `_judge`'s
    caller, which refuses (R14)."""
    from agentik_runner import land as runner_land   # only for a bare operand: seldom paid
    try:
        return runner_land.resolve_repo(name)
    except runner_land.Red:                  # no one checkout: judged where it stands
        return None


def _pushed(c, k, ctx, cell, globs, extra=()):
    """R2 with review 1 fix 4: (top, arming) of the first armed checkout a push acts on, from
    each folder it may run in (`extra`: a `gate run`'s repo), the followed variable alone and
    beside the folder so far."""
    done = set()
    for start in dict.fromkeys([*_starts_at(c, k, ctx), *extra]):
        for beside in (False, True):
            f = _git_dir(start, globs, c, k, ctx, beside)
            if f in done:
                continue                                # review 2 F6: each folder judged once
            done.add(f)
            top = top_of(f, ctx.tops)
            got = ctx.armed(cell, top) if top else None
            if got:
                return (top, got)
    return None


def _starts(w: str) -> bool:
    """Review 1 fix 1: whether a word may be the command word of a command another one runs: by
    its base name git, the tool, the door, a python or a shell; a word with a space never is."""
    if not w or any(ch.isspace() for ch in w):
        return False
    b = os.path.basename(w).lower()
    return b in _STARTS or bool(_PY_NAME.match(b))


def _push(c, k, ctx, cell):
    """g10 R2, R3, review 1 fix 1: the command itself, then, unless it prints its words, each of
    its words that may start a command, judged with the words after it as that command."""
    got = _pushes(c, k, ctx, cell)
    if got or c.name.lower() in _PRINTERS:
        return got
    extra = None
    for i, w in enumerate(c.args):
        if _starts(w):                      # review 2 F2: after a slashed word, a veil is data
            if extra is None:
                extra = _run_folders(c, k, ctx)
            got = _pushes(c._replace(name=os.path.basename(w), args=c.args[i + 1:]), k, ctx, cell,
                          veil="/" not in w, extra=extra)
            if got:
                return got
    return None


# gate run's options with an operand, and those with none (mh1c fix 1 F1: all of them, as
# cli's parser has them, which a test holds; a missing one read its operand as the repo)
_RUN_TAKES = ("--session", "--lock", "--wall", "--timeout", "--label", "--within", "--cpu",
              "--mem")
_RUN_FLAGS = ("--help", "--wait", "--fresh", "--check", "--in-job", "--priority", "--light",
              "--jvm", "--no-queue", "--json")


def _run_repo(words: list):
    """Review 2 F5: the repo operand of the tool's `gate run` (the folder its command runs in),
    or None."""
    i = 0
    for want in ("gate", "run"):
        while i < len(words) and words[i].startswith("-") and words[i] != "--":
            i += 1
        if i >= len(words) or words[i] != want:
            return None
        i += 1
    while i < len(words) and words[i] != "--":
        w = words[i]
        if not w.startswith("-") or w == "-":
            return w
        named = [o for o in (*_RUN_TAKES, *_RUN_FLAGS) if o.startswith(w)]
        if "=" not in w and len(w) > 2 and named and all(o in _RUN_TAKES for o in named):
            i += 1
        i += 1
    return None


def _run_folders(c, k, ctx) -> list:
    """Review 2 F5: for a `gate run`, its repo operand's folders, a path from each folder the
    command may start in, a bare name as the verbs resolve it; [] for any other command."""
    words = _tool_words(c)
    repo = _run_repo(words) if words is not None else None
    w = _homed(repo, c, k, ctx) if repo else None
    if not w:
        return []
    if not _pathlike(w):
        return [f for f in (_bare(w),) if f]
    starts = dict.fromkeys(s if s is not None else ctx.here for s in _starts_at(c, k, ctx))
    return [os.path.normpath(os.path.join(s, w)) for s in starts if s is not None]


def _pushes(c, k, ctx, cell, veil: bool = True, extra=()):
    """g10 R2, R3: a git push or its plumbing, or the tool's `gate publish` or `gate land
    --push`, in an armed checkout; `veil` as in `_tool_words`, `extra` as in `_pushed`."""
    seen = []                               # ux1 R2: the veiled word a push was read from
    g = _git(c)
    if g is not None:
        sub = g[1].lower()
        if (veil and _veiled(sub)) or sub in _PUSHES or (sub == "subtree" and "push" in g[2]):
            if veil and _veiled(sub):
                _saw(seen, veil, "verb", g[1])
            got = _pushed(c, k, ctx, cell, g[0], extra)
            if got and seen:
                ctx.unread = seen[0]
            return got
        return None
    if _gh_push(c, ctx):
        return _pushed(c, k, ctx, cell, [], extra)
    words = _tool_words(c, veil)
    ops = _pushing_verb(words, veil, lambda: c.level > 0 or _line_splits(ctx), seen,
                        lambda: c.level > 0 or _line_globs(ctx)) \
        if words is not None else None      # review 3 F1: a shell's `-c` text reads as bare
    if ops is None:
        return None
    starts = [s if s is not None else ctx.here for s in _starts_at(c, k, ctx)] + [ctx.here] + \
        list(extra)
    folders = list(starts)
    for op in ops:
        w = _homed(op, c, k, ctx)
        if w is not None and _pathlike(w):
            folders += [os.path.normpath(os.path.join(s, w)) for s in starts if s is not None]
        elif w:
            folders.append(_bare(w))
    for f in dict.fromkeys(folders):
        top = top_of(f, ctx.tops)
        got = ctx.armed(cell, top) if top else None
        if got:
            if seen:
                ctx.unread = seen[0]
            return (top, got)
    return None


# ---- rp7: the issue rule ------------------------------------------------------------------------

_SUITE = "agentik-suite"
_HELP = frozenset({"-h", "--help"})


def _issue(c, k, ctx, cell):
    """rp7 R1, R2, R9: the door, past its leading flags, or the suite's launcher, then `issue`,
    then `send` as the next word that does not open with `-`; `-h` or `--help` anywhere after
    `issue` passes. A word the shell expands is no verb's (g10's door, its veil off). n308: then,
    unless the command prints its words, each of its words that may start the door or the
    launcher, judged with the words after it, as the push rule reads them (`timeout 60 agentik
    issue send`, `uvx agentik-suite issue send`)."""
    got = _issue_at(c)
    if got or c.name.lower() in _PRINTERS:
        return got
    for i, w in enumerate(c.args):
        if _starts(w) or os.path.basename(w).lower() == _SUITE:
            got = _issue_at(c._replace(name=os.path.basename(w), args=c.args[i + 1:]))
            if got:
                return got
    return None


def _issue_at(c):
    """rp7 R1, R2, R9: the issue rule's reading of one command as it stands."""
    got = _launched(c)
    if got is None:
        return None
    base, rest = got
    if base == "agentik":
        rest = rest[_past_door(rest):]
    elif base != _SUITE:
        return None
    if not rest or rest[0] != "issue" or _HELP.intersection(rest[1:]):
        return None
    verb = next((w for w in rest[1:] if not w.startswith("-")), None)
    return (None, (PRODUCT,)) if verb == "send" else None


def _never(text: str) -> bool:
    """rp7 R8, in5s R7: the issue and reply rules' loose judge: an unread part passes
    (design/20 item 16)."""
    return False


# ---- in5s: the reply rule -----------------------------------------------------------------------

_DECISIONS = "agentik-decisions"


def _ledger(w: str) -> bool:
    """in5s R3: `--ledger`, or an abbreviation argparse takes, with its operand the next word."""
    return len(w) > 2 and "=" not in w and "--ledger".startswith(w)


def _first_verb(words: list, takes=None):
    """in5s R1: the first word that does not open with `-`, past each operand `takes` names."""
    i = 0
    while i < len(words):
        w = words[i]
        if not w.startswith("-"):
            return w
        i += 2 if takes is not None and takes(w) else 1
    return None


def _reply(c, k, ctx, cell):
    """in5s R1 to R3: the door, past its leading flags, then `decisions`, or the decisions tool's
    own launcher, then `reply`; or the door or the suite's launcher, then `inbox`, then `answer`:
    the verb the next word that does not open with `-`, past `--ledger`'s operand for decisions.
    `-h` or `--help` anywhere after the tool's word passes. A word the shell expands is no verb's
    (g10's door, its veil off)."""
    got = _launched(c)
    if got is None:
        return None
    base, rest = got
    if base == "agentik":
        rest = rest[_past_door(rest):]
    elif base == _DECISIONS:
        rest = ["decisions", *rest]
    elif base != _SUITE:
        return None
    if not rest or _HELP.intersection(rest[1:]):
        return None
    if rest[0] == "decisions" and base != _SUITE:
        hit = _first_verb(rest[1:], _ledger) == "reply"
    else:
        hit = rest[0] == "inbox" and _first_verb(rest[1:]) == "answer"
    return (None, (PRODUCT,)) if hit else None


# ---- R13: unread text ---------------------------------------------------------------------------

_W = r"(?:^|(?<=[\s/'\"(`{]))"
_LOOSE_RM = re.compile(_W + r"(?i:rm)(?=\s)")
_LOOSE_RM_FLAG = re.compile(r"\s['\"]?(?:--recursive|-(?=[A-Za-z]*[rR])[A-Za-z]+)(?:\s|['\"]|\Z)")
_LOOSE_RM_VAR = re.compile(r"\$(?!\{[A-Za-z_][A-Za-z0-9_]*:\?)")
_LOOSE_INIT = re.compile(r"(?<![\w-])(?i:init)(?![\w-])")
_LOOSE_CONFIG = re.compile(r"(?<![\w-])(?i:config)\s")
_LOOSE_USER = re.compile(r"(?<![\w.-])(?i:user\.(?:name|email))(?![\w-])")
_LOOSE_ADD = re.compile(r"(?<![\w-])(?i:add|stage)\s")
_LOOSE_ADD_ALL = re.compile(r"(?<=\s)(?:-A|--all|-u|--update|-(?=[A-Za-z]*[Au])[A-Za-z]+|\.|\./|:/|\*)"
                            r"(?=[\s'\"]|\Z)")
_LOOSE_COMMIT = re.compile(r"(?<![\w-])(?i:commit)\s")
_LOOSE_COMMIT_ALL = re.compile(r"(?<=\s)(?:--all|-(?=[A-Za-z]*a)[A-Za-z]+)(?=[\s'\"]|\Z)")
# g10 R4, review 1 fix 7: the push's loose words, each part found once in a segment, so the
# judge is linear in the text: git, then a push word after it; or the tool, then `gate publish`,
# or `gate land` and then a `--push` (or its abbreviation) after it
_LOOSE_GIT = re.compile(_W + r"(?i:git)\s")
_LOOSE_GIT_PUSH = re.compile(r"(?<![\w-])(?i:push|send-pack|http-push)(?![\w-])")
_LOOSE_TOOL = re.compile(_W + r"(?i:agentik(?:-|\s+)session|claude[-_]session(?:\.\w+)*)\s")
# a gate verb, group 1, after the flags: a match with no group passes them all at once (`_gate`)
_LOOSE_PUBLISH = re.compile(r"(?<![\w-])gate\s+(?:-\S*\s+)*(publish(?![\w-]))?")
# sq2b R3; mh1c R1: batch-merge is train
_LOOSE_LAND = re.compile(r"(?<![\w-])gate\s+(?:-\S*\s+)*((?:land|train|batch-merge)\s)?")
_WORDS = re.compile(r"\S+")
_LOOSE_MERGE = re.compile(r"merge(?![\w-])")
_LOOSE_SYNC = re.compile(r"sync(?![\w-])")                                        # n294
# n615: `gh api` in unread text: a write (a method other than GET, or a field) on a merge, ref,
# rename, contents or GraphQL path, each part found once after the tool's word; sw8 fix round
# B2: a method the shell fills (`$m`, `${m}`, `"$m"`) is a write, as on the read path; hardening
# F2: so is any method word not spelled `get` (`\$m`, a backtick, `$(...)`)
_LOOSE_API_WRITE = re.compile(r"(?<![\w-])(?:(?:-X|--method)(?:\s+|=)?['\"]?"
                              r"(?!(?i:get)(?!\w))[^\s'\"=]"
                              r"|-[fF]|--(?:raw-)?field|--input)")
_LOOSE_API_PATH = re.compile(r"merge|refs|rename|contents|graphql")
_LOOSE_FLAG = re.compile(r"(?<=\s)--p(?:u(?:sh?)?)?(?=[\s'\"]|\Z)")
_SEP = re.compile(r"[;&|\n]")


def _loosely(read):
    def judge(text: str) -> bool:
        return any(read(seg) for seg in _SEP.split(text))
    return judge


def _then(seg: str, *patterns):
    """Where the last of the patterns ends in `seg`, each found after the one before it, or None:
    the first of each leaves the most text to the next."""
    at = 0
    for pattern in patterns:
        m = pattern.search(seg, at)
        if m is None:
            return None
        at = m.end()
    return at


def _loose_rm(seg: str) -> bool:
    at = _then(seg, _LOOSE_RM)
    return at is not None and bool(_LOOSE_RM_FLAG.search(seg, at) and _LOOSE_RM_VAR.search(seg, at))


def _loose_init(seg: str) -> bool:
    return _then(seg, _LOOSE_GIT, _LOOSE_INIT) is not None


def _loose_identity(seg: str) -> bool:
    return _then(seg, _LOOSE_GIT, _LOOSE_CONFIG, _LOOSE_USER) is not None


def _loose_sweep(seg: str) -> bool:
    return (_then(seg, _LOOSE_GIT, _LOOSE_ADD, _LOOSE_ADD_ALL) is not None
            or _then(seg, _LOOSE_GIT, _LOOSE_COMMIT, _LOOSE_COMMIT_ALL) is not None)


def _gate(pattern, seg: str, at: int = 0):
    """The first gate verb of `pattern` from `at`, or None. A `gate` with no verb after its flags
    is passed with them: one that stands among them would meet the same word."""
    return next((m for m in pattern.finditer(seg, at) if m.group(1)), None)


def _past_flags(seg: str, words: list, last):
    """For each word, what `last(k)` gives at the word that ends the gh flags from there on, a
    flag's value read as one where that leads somewhere (fix 1 F1), else None: read from the last
    word back, so each is read once."""
    out = [None] * (len(words) + 2)
    for k in range(len(words) - 1, -1, -1):
        if seg[words[k][0]] != "-":
            out[k] = last(k)
        else:
            if k + 1 < len(words) and seg[words[k + 1][0]] != "-":
                out[k] = out[k + 2]
            if out[k] is None:
                out[k] = out[k + 1]
    return out


def _gh_words(seg: str):
    """(the words, the place of each word after a `gh`)."""
    if "gh" not in seg:
        return [], []
    words = [m.span() for m in _WORDS.finditer(seg)]
    return words, [k + 1 for k, (a, b) in enumerate(words) if seg[a:b].endswith("gh")
                   and (b - a == 2 or seg[b - 3] in "/'\"(`{")]


def _loose_gh(seg: str) -> bool:
    """`gh`, its flags, then `pr` and `merge` or `repo` and `sync`, flags between them too."""
    words, after = _gh_words(seg)
    if not after:
        return False
    merge = _past_flags(seg, words, lambda k: _LOOSE_MERGE.match(seg, words[k][0]))
    sync = _past_flags(seg, words, lambda k: _LOOSE_SYNC.match(seg, words[k][0]))
    verb = {"pr": merge, "repo": sync}

    def last(k):
        to = verb.get(seg[words[k][0]:words[k][1]])
        return to[k + 1] if to else None
    out = _past_flags(seg, words, last)
    return any(out[k] for k in after)


def _loose_gh_api(seg: str):
    """Where the first `gh`, its flags and `api` with a blank after it end, or None."""
    words, after = _gh_words(seg)
    if not after:
        return None
    out = _past_flags(seg, words, lambda k: words[k][1] + 1 if (
        seg[words[k][0]:words[k][1]] == "api" and words[k][1] < len(seg)) else None)
    return next((out[k] for k in after if out[k] is not None), None)


def _loose_push(text: str) -> bool:
    """g10 R4: whether unread text may hold a push, linear in the text (review 1 fix 7)."""
    for seg in _SEP.split(text):
        m = _LOOSE_GIT.search(seg)
        if (m and _LOOSE_GIT_PUSH.search(seg, m.end())) or _loose_gh(seg):
            return True
        at = _loose_gh_api(seg)
        if at and _LOOSE_API_WRITE.search(seg, at) and _LOOSE_API_PATH.search(seg, at):
            return True                     # n615
        m = _LOOSE_TOOL.search(seg)
        if m is None:
            continue
        if _gate(_LOOSE_PUBLISH, seg, m.end()):
            return True
        land = _gate(_LOOSE_LAND, seg, m.end())
        if land and _LOOSE_FLAG.search(seg, land.end() - 1):
            return True
        if land and land.group(0).rstrip().endswith(("train", "batch-merge")) and (
                _EXPANDS.search(seg, land.end()) or _BRACE_LIST.search(seg, land.end())):
            return True             # review 3 F1: a train's veil in unread text reads as bare
    return False


# ---- R3: the table --------------------------------------------------------------------------------

RULES = (
    ("rm", PRODUCT, _rm, _loosely(_loose_rm)),
    ("init", PRODUCT, _init, _loosely(_loose_init)),
    ("identity", PRODUCT, _identity, _loosely(_loose_identity)),
    ("sweep", "Commits", _sweep, _loosely(_loose_sweep)),
    ("push", "Pushes", _push, _loose_push),                   # g10: a helper's call alone (R1)
    ("issue", PRODUCT, _issue, _never),                       # rp7: every call, no cwd needed
    ("reply", PRODUCT, _reply, _never),                       # in5s: every call, no cwd needed
)
_GIT_RULES = frozenset({"init", "identity", "sweep", "push"})
_HELPER_RULES = frozenset({"push"})


# ---- R15: the reasons -----------------------------------------------------------------------------

def _armed_by(got) -> str:
    if got[0] == PRODUCT:
        return PLUGIN
    f, n, line = got
    return f"entry {n} (`{{}}`) of {f}, line {line}"


def _empty_says(first) -> str:
    """ux2 R2: what the first refused word is with its variables empty."""
    word, names, empty = first
    who = " and ".join(names)
    if not empty:
        return f"with {who} empty, `{word}` is an empty word"
    where = ", an absolute path" if empty.startswith("/") else ""
    return f"with {who} empty, `{word}` is `{empty}`{where}"


def _reason(name: str, cell: str, top, got, how: str, unread=None, fix=None) -> str:
    by = _armed_by(got).replace("{}", cell)
    if name == "rm" and fix:                                # ux2 R1, R2
        text = (f"{HEAD} the rm rule, {by}: a recursive rm of a variable that may be empty; "
                f"{_empty_says(fix[1])}. Write `{fix[0]}`, which stops on an empty variable.")
    elif name == "rm":
        text = (f"{HEAD} the rm rule, {by}: a recursive rm of a variable that may be empty "
                "may name a path from the root: with X empty, `$X/sub` is `/sub`. Write "
                "`rm -rf \"${T:?}\"`, which stops when T is empty.")
    elif name == "init":
        how_to = (f" A `cd` in the line is not followed: write `{fix}`." if fix else
                  " Name the folder: `git -C <folder> init`.")
        text = (f"{HEAD} the git init rule, {by}: the shell stands in the checkout {top}, "
                f"where a new repository would be made.{how_to}")
    elif name == "identity":
        text = (f"{HEAD} the identity rule, {by}: this sets a git identity in the checkout "
                f"{top}. Pass it per command: `git -c user.name=<name> -c user.email=<address> "
                "commit ...`.")
    elif name == "issue":                                   # rp7 R4, R7: no entry holds it
        text = (f"{HEAD} the issue rule, {PLUGIN_RULE}: `issue send` files a public issue and "
                "wants a person's typed word on a terminal. Hand the user the line to run in a "
                "terminal of their own.")
    elif name == "reply":                                   # in5s R4, R5: no entry holds it
        text = (f"{HEAD} the reply rule, {PLUGIN_RULE}: `reply` and `inbox answer` type the "
                "owner's answer onto a question's answer line and are the owner's alone, at a "
                "terminal. Read the line with `agentik decisions questions` and enter what he "
                "typed with `agentik decisions answer N`; to have him answer, hand him the line to "
                "run.")
    elif name == "push":
        text = (f"{HEAD} the push rule, {by}, arms it for the checkout {top}: a helper never "
                "pushes. Hand back the branch and its head; the sitting that started you pushes.")
    else:
        text = (f"{HEAD} the sweep rule, {by}, arms it for the checkout {top}: this adds or "
                "commits every changed file there, another sitting's included. Add paths by "
                "name: `git add <path> ...`, then `git commit -m ...`.")
    if name == "push" and unread:                           # ux1 R2
        text += f" It may be no push: the {unread[0]} is {unread[1]}, which it cannot read; name it."
    if how == LOOSE:
        text += (" Part of the line could not be read as commands and holds the rule's words: "
                 "write it more simply.")
    return text


# ---- R16, R17: the mark, the log, the answer --------------------------------------------------------

def _mark(payload: dict, env, names: list) -> None:
    """R16: `sessions/<sid>/refused/<tool_use_id>`, the rules' names a line. Never raises."""
    try:
        sid, tid = payload.get("session_id"), payload.get("tool_use_id")
        if not (isinstance(sid, str) and _ID.match(sid) and isinstance(tid, str)
                and _ID.match(tid)):
            return
        sdir = resolver.session_dir(resolver.state_dir(env), sid)
        store._write_private(sdir / "refused" / tid, "".join(n + "\n" for n in names))
    except Exception:                                   # noqa: BLE001 - a mark never changes it
        pass


def _deny(text: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                   "permissionDecision": "deny",
                                   "permissionDecisionReason": text}}


def _command(payload) -> str | None:
    if not isinstance(payload, dict) or payload.get("tool_name") != "Bash":
        return None
    ti = payload.get("tool_input")
    c = ti.get("command") if isinstance(ti, dict) else None
    return c if isinstance(c, str) else None


def failed(payload: dict, env, exc: BaseException) -> dict:
    """R14: an error refuses a line R5's look does not pass, with its mark `error` and one log
    line; a line the look passes is passed. Never raises."""
    try:
        command = _command(payload)
        if command is None or not looks(command, bool(payload.get("agent_id"))):
            return {}
        name = type(exc).__name__
        _mark(payload, env, ["error"])
        instructionguard.log(payload, env, "deny", None, why=f"error: {name}", rule=["error"])
        return _deny(f"{HEAD} an error in its own reading of this line ({name}): retry once, "
                     "then write the command more simply and report this line.")
    except Exception:                                   # noqa: BLE001 - R14: it still refuses
        return _deny(f"{HEAD} an error in its own reading of this line: retry once, then "
                     "write the command more simply and report this line.")


def _runs_shell(c):
    """n305, n308, n509: for a first-level command that is no shell and prints no words, (the
    shell's `-c` text or None, whether it reads its script from its input) of the first shell
    word among its words (`timeout 9 sh -c '...'`, a `gate run`'s `-- /bin/sh -c '...'`,
    `timeout 9 bash <<'EOF'`), as the reader finds it; None for any other command."""
    name = os.path.basename(c.name).lower()
    if c.level or name in shellreader._SHELLS5 or name in _PRINTERS:
        return None
    j = next((j for j, a in enumerate(c.args) if os.path.basename(a).lower()
              in shellreader._SHELLS5), None)
    if j is None:
        return None
    how, k = shellreader._script(c.args[j + 1:])
    if how == "c":
        return (c.args[j + 1 + k] if k is not None else None), False
    return None, how == "in"


def _runs(cmds: list, unread: list, here, env):
    """n305, n308, n509: (cmds, unread) with the text the reader leaves unread behind a runner
    read as the commands of the shell that runs it, one level below that command and placed
    after it, as the reader reads a shell's own `-c` text or heredoc: a shell's `-c` text (the
    reader's `runner`), and each body (`data`) of a line where a shell behind a runner reads its
    input. A text of no such command stays unread; a text read once is not read again."""
    shells = {i: _runs_shell(c) for i, c in enumerate(cmds)}
    shells = {i: v for i, v in shells.items() if v is not None}
    if not shells:
        return cmds, unread
    fed = next((i for i, v in shells.items() if v[1]), None)
    below, left = {}, []
    for u in unread:
        at = None
        if u.why == "runner":
            at = next((i for i, v in shells.items() if v[0] is not None
                       and _runner_text(cmds[i]) == u.text), None)
        elif u.why == "data":
            at = fed
        if at is None:
            left.append(u)
            continue
        c = cmds[at]
        text = shells[at][0] if u.why == "runner" else u.text
        cwd = c.heres[0] if len(c.heres) == 1 else here
        cwd = _run_cwd(c, cwd, env) or cwd        # fix 1 F3: a gate run's script runs in its repo
        got, more = shellreader.commands(text, cwd, env)
        below.setdefault(at, []).extend(d._replace(level=d.level + 1) for d in got)
        left.extend(m for m in more if m not in left)
    out = []
    for i, c in enumerate(cmds):
        out.append(c)
        out.extend(below.get(i, ()))
    return out, left


def _run_cwd(c, base, env):
    """Fix 1 F3: the folder a `gate run`'s command runs in, its repo operand read from `base`
    (`~` and `$HOME` from the environment, a bare name as the verbs resolve it); None for any
    other command or an operand it cannot read."""
    words = _tool_words(c)
    w = _run_repo(words) if words is not None else None
    if not w:
        return None
    home = env.get("HOME")
    if home and _HOME.search(w):
        w = _HOME.sub(lambda m: home, w)
    if home and (w == "~" or w.startswith("~/")):
        w = home + w[1:]
    if _veiled(w) or any(ch in w for ch in "*?[{~"):
        return None
    if os.path.isabs(w):
        return os.path.normpath(w)
    if _pathlike(w):
        return os.path.normpath(os.path.join(base, w)) if base else None
    return _bare(w)


def _runner_text(c) -> str:
    """The reader's `runner` text of a command: its words after the shell's `-c` cluster."""
    j = next(j for j, a in enumerate(c.args) if os.path.basename(a).lower()
             in shellreader._SHELLS5)
    k = next((k for k in range(j + 1, len(c.args)) if shellreader._C_FLAG.match(c.args[k])),
             None)
    return "" if k is None else " ".join(c.args[k + 1:])


def _too_long(payload: dict, env, size: int) -> dict:
    """n276: a line R5's look passes, longer than `LINE_BYTES`, refused unread with the mark
    `error`, before the hook's time runs out and the line passes. Never raises."""
    try:
        _mark(payload, env, ["error"])
        instructionguard.log(payload, env, "deny", None, why=f"bound: {size} characters",
                             rule=["error"])
    except Exception:                                   # noqa: BLE001 - it still refuses
        pass
    return _deny(f"{HEAD} its own bound: this line is {size} characters, past the {LINE_BYTES} "
                 "it reads inside the hook's time. Write the long part to a file first, then "
                 "run a short line that reads it.")


def _judge(payload: dict, env, command: str) -> list:
    """[(rule, cell, top, arming, how)] of the rules a line breaks, in the table's order."""
    cwd = payload.get("cwd")
    here = cwd if isinstance(cwd, str) and os.path.isabs(cwd) and "\0" not in cwd else None
    cmds, unread = _runs(*shellreader.commands(command, here, env), here, env)
    ctx = _Ctx(payload, env, command, here, cmds)
    if here is not None:
        top_of_cwd(here, ctx.tops)
    if here is None and "git" in command.lower():
        ctx.passes.append("no absolute cwd: the git rules judge nothing")
    hits, helper = [], bool(payload.get("agent_id"))
    for name, cell, judge, loose in RULES:
        if (name in _GIT_RULES and here is None) or (name in _HELPER_RULES and not helper):
            continue
        got = None
        for k, c in enumerate(cmds):
            ctx.unread = None                   # ux1 fix F3: never a word another cell read
            ctx.fix = None
            got = judge(c, k, ctx, cell)
            if got:
                fix = ctx.fix
                veil = ctx.unread if name == "push" else None
                if veil and _read_push(cmds, k, ctx, cell, judge):
                    veil = None
                hits.append((name, cell, got[0], got[1], STRICT, veil, fix))
                break
        if got:
            continue
        texts = [u.text for u in unread if u.why != "data" and loose(u.text)]
        if not texts:
            continue
        if name == "rm" and cell == PRODUCT:
            hits.append((name, cell, None, (PRODUCT,), LOOSE))
            continue
        at = ctx.at_here(cell)
        if at:
            hits.append((name, cell, at[0], at[1], LOOSE))
    for why in ctx.passes:
        instructionguard.log(payload, env, "pass", here, why=why)
    return hits


def _read_push(cmds, k, ctx, cell, judge) -> bool:
    """ux1 fix F3: whether a command after the k-th pushes in the cell with no veiled word, so
    the refusal names none (`git $V; git push`)."""
    for j in range(k + 1, len(cmds)):
        ctx.unread = None
        if judge(cmds[j], j, ctx, cell) and ctx.unread is None:
            return True
    return False


def check(payload: dict, env) -> dict:
    """The rules' answer for one call: {} or one `deny` (R2). An error refuses (R14)."""
    command = _command(payload)
    if command is None or not looks(command, bool(payload.get("agent_id"))):
        return {}
    if len(command) > LINE_BYTES:
        return _too_long(payload, env, len(command))
    try:
        hits = _judge(payload, env, command)
    except Exception as e:                              # noqa: BLE001 - R14: an error refuses
        return failed(payload, env, e)
    if not hits:
        return {}
    names = [h[0] for h in hits]
    _mark(payload, env, names)
    path = next((h[2] for h in hits if h[2] is not None), None)
    instructionguard.log(payload, env, "deny", path, why=hits[0][4], rule=names)
    return _deny("\n".join(_reason(*h) for h in hits))
