"""Two refusals of a Bash line that read its text and no shell parse (row
s2-live-wiring-bash-hook, R6 to R8).

`check(line, helper)` returns None to pass the line, or the one line that refuses it:

- a helper's push (R6), where the call carries `agent_id`: the line holds, as a whole word,
  `push`, `send-pack` or `http-push`; or `gate publish`; or `gate land` (`train`, `batch-merge`)
  and then `--push` or its abbreviation, before a `--` (the plain words after it are the verb's
  operands, as at the base); or `gh` and then `pr` and `merge`, `repo` and `sync`, or
  `api` and any method other than `GET` (`-X`, `--method`, each one named), or, with no method
  named, a field (which makes it a POST) on a path that moves a branch or a file. The stash's own
  `push` passes. The words are read anywhere in the line, quoted or not, so a line that only names
  a push (`echo push`, `grep push notes.md`) is refused too: that over-refusal is accepted.
- a recursive `rm` of a variable (R7), whoever calls: `rm` with `-r`, `-R` or `--recursive` (alone
  or in a cluster of short flags) and an operand that starts with an unquoted or double-quoted `$`
  expansion, which, empty, may name a path from the root. `${NAME:?}` stops on an empty variable
  and passes, and so does a variable the line sets before the `rm`, by an assignment that is a
  whole simple command run in the same shell whatever came before it (at the line's start or
  after `;` or a newline that ends a command, outside any open compound command, group,
  subshell or function, and followed by `;`, `&&`, `||`, a newline or the line's end), to a
  non-empty literal value with no `$`, backquote or glob in it (`T=/tmp/x; rm -rf $T/x`), where
  the variable's name is not written again, other than as an expansion, before the `rm`.
  `T=v cmd`, `T=v &` and `T=v |` set nothing after them; `false && T=v;` may not run;
  `T=v; T=;` and `T=v; unset T;` empty it: none exempts. `true && T=v;` is refused too, since
  the rule cannot tell whether the command before `&&` succeeds. A heredoc's body (`agentik_core.git_sweep_guard` takes it out) and
  single-quoted text are not read, since they are data.

Like `agentik_core.git_sweep_guard`, it is a cooperative guard against a mistake in a session a
person drives, never a security boundary, and it imports no parser module (`lineguard`,
`shellreader`, `instructionguard`): each part is a regular expression over the text, linear in
the line. It reads no file and no environment variable and starts no process.
"""
import re
from typing import Optional


def _word(text: str) -> "re.Pattern[str]":
    """`text` as a whole word: no letter, digit, `_` or `-` either side."""
    return re.compile(r"(?<![\w-])(?:%s)(?![\w-])" % text)


# R6: a helper's push. `push` alone is read with only `\w` as its border, so `--push`,
# `git-push` and `http-push` hold it too.
_PUSH = re.compile(r"(?<!\w)(?:push|send-pack)(?!\w)")
# a gate verb, group 1, after the flags; one with no verb there is matched with its flags and no
# group, and `_found` passes it (s2-hook-timeout-fail-closed R15: each flag is read once)
_PUBLISH, _LAND = (re.compile(r"(?<![\w-])gate\s+(?:-\S*\s+)*((?:%s)(?![\w-]))?" % verb)
                   for verb in ("publish", "land|train|batch-merge"))
_PUSH_FLAG = re.compile(r"(?<!\S)--p(?:u(?:sh?)?)?(?=[\s'\"=]|\Z)")
_GH, _PR, _MERGE, _REPO, _SYNC, _API = (_word(w) for w in ("gh", "pr", "merge", "repo", "sync",
                                                            "api"))
# `gh api`'s method, named (any word but GET, a variable's included, is a write); with none
# named, a field makes the call a POST, a write where its path moves a branch or a file
_API_METHOD = re.compile(r"(?<![\w-])(?:-X|--method)(?:\s+|=)?['\"]?([^\s'\"=]*)")
_API_FIELD = re.compile(r"(?<![\w-])(?:-[fF]|--(?:raw-)?field|--input)(?![\w-])")
_API_PATH = re.compile(r"merges|refs|rename|contents")
# the stash's own `push` keeps work in the stash and sends nothing
_STASH_PUSH = _word(r"stash\s+push")
# a gate verb's operands after `--`, the end of its options, are names, never a flag: plain
# words alone, up to the simple command's end (a `$`, quote or backquote among them is read)
_ENDS = re.compile(r"[;&|\n]|\Z")
_NOT_PLAIN = re.compile(r"[<>()`$'\"\\]|[^\S \t]")
_DASHES = re.compile(r"(?<!\S)--(?=[ \t]+[^ \t])")

# R7: `rm` as a command's word (a path before it allowed), and the words up to the next operator
_RM = re.compile(r"(?<![\w./-])(?:/[\w.-]+)*/?rm(?=\s)([^;&|\n)`]*)")
_VARIABLE = re.compile(r"\"?\$(?!\{\w+:\?)\{?(\w*)")
# a variable the line sets, by an assignment that is a whole simple command in the same shell,
# to a non-empty literal value: no `$`, backquote or glob in it, quoted or not (review 1 B2; the
# two-stage read's B1); `_set_before` reads where it stands (review 2's B2)
_ASSIGN = (r"%s=(?:[^\s;&|$`*?[\"'\\()<>]|'[^']+'|\"[^\"$`*?[\\]+\")+"
           r"(?=[ \t]*(?:[;\n]|&&|\|\|))")
# the name written as a word, an expansion of it (`$T`, `${T}`, `${#T}`) and a path's part aside
_NAMED = r"(?<![\w$#!{/.-])%s(?![\w-])"
# a compound command's opening and closing words, in a command's place
_OPENS = re.compile(r"(?:\A|[;\n&|(){}!]|(?<![\w-])(?:then|do|else))[ \t]*"
                    r"(?:if|while|until|for|case|select|function)(?![\w-])")
_CLOSES = re.compile(r"(?:\A|[;\n&|(){}])[ \t]*(?:fi|done|esac)(?![\w-])")

def check(line: str, helper: bool = False) -> Optional[str]:
    """None to pass `line`, or the line that refuses it; `helper` is a call carrying
    `agent_id`."""
    if helper and _pushes(line):
        return ("agentik-session: refused by the helper push check: a helper never pushes, "
                "and this line holds a push, a publish or a merge by its words, which are "
                "read anywhere in the line. Hand back the branch and its head; the session that "
                "started you pushes. To search for the word, use the Grep tool.")
    if word := _rm_variable(line):
        return ("agentik-session: refused by the rm check: a recursive rm of %s, a variable "
                "that may be empty, may name a path from the root: with X empty, `$X/sub` is "
                "`/sub`. Write `rm -rf \"${X:?}\"`, which stops when X is empty." % word)
    return None


def _found(pattern: "re.Pattern[str]", line: str, at: int = 0):
    """`pattern`'s first match from `at`, a gate verb's the first that holds its verb."""
    if pattern not in (_PUBLISH, _LAND):
        return pattern.search(line, at)
    return next((m for m in pattern.finditer(line, at) if m.group(1)), None)


def _after(line: str, *patterns: "re.Pattern[str]") -> int:
    """Where the last of the patterns ends in `line`, each found after the one before it, or 0
    where one is not found."""
    at = 0
    for pattern in patterns:
        found = _found(pattern, line, at)
        if found is None:
            return 0
        at = found.end()
    return at


def _less_operands(line: str) -> str:
    """`line` with the operands of each landing verb blanked: the plain words after the first `--`
    that has plain words alone from it to the simple command's end."""
    out, at, done, read = [], 0, 0, 0
    while found := _found(_LAND, line, at):
        at = start = found.end()
        if at <= read:          # the same command, with no such `--` after an earlier verb
            continue
        read = _ENDS.search(line, at).start()
        for m in _NOT_PLAIN.finditer(line, at, read):
            start = m.end()
        dashes = _DASHES.search(line, start, read)
        if dashes:
            at = dashes.end() + len(line[dashes.end():read].rstrip(" \t"))
            out += [line[done:dashes.end()], " " * (at - dashes.end())]
            done = at
    return "".join(out) + line[done:]


def _pushes(line: str) -> bool:
    line = _less_operands(line)
    if (_PUSH.search(_STASH_PUSH.sub(" ", line)) or _found(_PUBLISH, line)
            or _after(line, _LAND, _PUSH_FLAG) or _after(line, _GH, _PR, _MERGE)
            or _after(line, _GH, _REPO, _SYNC)):
        return True
    api = _after(line, _GH, _API)
    if not api:
        return False
    # every method named is read, since gh takes the last: any one but GET is a write
    methods = [m.group(1).lower() for m in _API_METHOD.finditer(line, api)]
    if methods:
        return any(m != "get" for m in methods)
    return bool(_API_FIELD.search(line, api) and _API_PATH.search(line, api))


def _rm_variable(line: str) -> Optional[str]:
    """The first `$` operand of a recursive `rm` in `line`, in backquotes, or None."""
    from agentik_core import git_sweep_guard     # the hook's bundle; never at the module's import
    text = git_sweep_guard._without_heredoc_bodies(line) if "<<" in line else line
    # single-quoted text is data, no command and no `$`: its letters become `x`, its length kept
    text = re.sub(r"'[^']*'", lambda q: "'" + "x" * (len(q.group()) - 2) + "'", text)
    for found in _RM.finditer(text):
        words = found.group(1).split()
        flags = words[:words.index("--")] if "--" in words else words
        named = [w for w in words if (v := _VARIABLE.match(w)) and not (
            v.group(1) and _set_before(v.group(1), text[:found.start()]))]
        if named and any(re.fullmatch(r"-(?=[a-zA-Z]*[rR])[a-zA-Z]+", w)
                         or (len(w) > 2 and "--recursive".startswith(w)) for w in flags):
            return "`%s`" % named[0]
    return None


def _set_before(name: str, text: str) -> bool:
    """Whether `text`, the line before an `rm`, leaves `name` set to a non-empty literal there:
    its last word `name` (an expansion of it aside) is an assignment `_ASSIGN` that runs in this
    shell whatever came before it. Its separator is the line's start, `;` or a newline that ends
    a command (none after `&&`, `||`, `|` or a backslash), and no compound command, group,
    subshell, function body or backquote is open before it. Over-refusal is accepted."""
    last = None
    for last in re.finditer(_NAMED % re.escape(name), text):
        pass
    if last is None or not re.compile(_ASSIGN % re.escape(name)).match(text, last.start()):
        return False
    head = text[:last.start()].rstrip(" \t")
    if head.endswith("\n"):
        if head[:-1].rstrip(" \t").endswith(("&&", "|", "\\")):
            return False
    elif head and (not head.endswith(";") or head.endswith(";;")):
        return False
    return (head.count("(") <= head.count(")") and head.count("{") <= head.count("}")
            and head.count("`") % 2 == 0
            and len(_OPENS.findall(head)) <= len(_CLOSES.findall(head)))
