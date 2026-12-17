"""Two refusals of a Bash line that read its text and no shell parse (row
s2-live-wiring-bash-hook, R6 to R8).

`check(line, helper)` returns None to pass the line, or the one line that refuses it:

- a helper's push (R6), where the call carries `agent_id`: the line holds, as a whole word,
  `push`, `send-pack` or `http-push`; or `gate publish`; or `gate land` (`train`,
  `batch-merge`) and then `--push` or its abbreviation; or `gh` and then `pr` and `merge`, `repo`
  and `sync`, or `api` and a method other than `GET` (`-X`, `--method`) or a field, which makes
  it a POST. The words are read anywhere in the line, quoted or not, so a line that only names a
  push (`echo push`, `grep push notes.md`) is refused too: that over-refusal is accepted.
- a recursive `rm` of a variable (R7), whoever calls: `rm` with `-r`, `-R` or `--recursive`
  (alone or in a cluster of short flags) and an operand that starts with an unquoted or
  double-quoted `$` expansion, which, empty, may name a path from the root. `${NAME:?}` stops
  on an empty variable and passes.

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
_PUBLISH = _word(r"gate\s+(?:-\S*\s+)*publish")
_LAND = _word(r"gate\s+(?:-\S*\s+)*(?:land|train|batch-merge)")
_PUSH_FLAG = re.compile(r"(?<!\S)--p(?:u(?:sh?)?)?(?=[\s'\"=]|\Z)")
_GH, _PR, _MERGE, _REPO, _SYNC, _API = (_word(w) for w in ("gh", "pr", "merge", "repo", "sync",
                                                            "api"))
# `gh api`'s method other than GET, named or quoted, or a field, which makes the call a POST
_API_WRITE = re.compile(r"(?<![\w-])(?:(?:-X|--method)(?:\s+|=)?['\"]?(?!(?i:get)(?!\w))"
                        r"[^\s'\"=]|-[fF]|--(?:raw-)?field|--input)")

# R7: `rm` as a command's word (a path before it allowed), and the words up to the next operator
_RM = re.compile(r"(?<![\w./-])(?:/[\w.-]+)*/?rm(?=\s)([^;&|\n)`]*)")
_VARIABLE = re.compile(r"\"?\$(?!\{\w+:\?)")


def check(line: str, helper: bool = False) -> Optional[str]:
    """None to pass `line`, or the line that refuses it; `helper` is a call carrying
    `agent_id`."""
    if helper and _pushes(line):
        return ("agentik-session: refused by the helper push check: a helper never pushes, "
                "and this line holds a push, a publish or a merge by its words, which are "
                "read anywhere in the line. Hand back the branch and its head; the session that "
                "started you pushes. To search for the word, use the Grep tool.")
    word = _rm_variable(line)
    if word:
        return ("agentik-session: refused by the rm check: a recursive rm of %s, a variable "
                "that may be empty, may name a path from the root: with X empty, `$X/sub` is "
                "`/sub`. Write `rm -rf \"${X:?}\"`, which stops when X is empty." % word)
    return None


def _after(line: str, *patterns: "re.Pattern[str]") -> bool:
    """Whether each pattern is found in `line`, each after the one before it."""
    at = 0
    for pattern in patterns:
        found = pattern.search(line, at)
        if found is None:
            return False
        at = found.end()
    return True


def _pushes(line: str) -> bool:
    return bool(_PUSH.search(line) or _PUBLISH.search(line) or _after(line, _LAND, _PUSH_FLAG)
                or _after(line, _GH, _PR, _MERGE) or _after(line, _GH, _REPO, _SYNC)
                or _after(line, _GH, _API, _API_WRITE))


def _rm_variable(line: str) -> Optional[str]:
    """The first `$` operand of a recursive `rm` in `line`, in backquotes, or None."""
    for found in _RM.finditer(line):
        words = found.group(1).split()
        flags = words[:words.index("--")] if "--" in words else words
        if not any(re.fullmatch(r"-[a-zA-Z]*[rR][a-zA-Z]*", w)
                   or (len(w) > 2 and "--recursive".startswith(w)) for w in flags):
            continue
        for w in words:
            if _VARIABLE.match(w):
                return "`%s`" % w
    return None
