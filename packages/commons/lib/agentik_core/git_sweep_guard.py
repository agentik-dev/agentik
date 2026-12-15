"""Say whether a shell line holds a sweeping `git add` or `git commit`.

`check(line)` returns None to pass the line, or one line naming the refused form: `git add` (or
`git stage`) with `-A`, `-u`, `--all`, `--update` or `--no-ignore-removal`, and `git commit` with
`-a` or `--all`; a long name also as a prefix git accepts (`--al`), a short letter also inside a
cluster of short flags read from its start (`-am`), where `m` or `F` ends the cluster. It reads no
file and no environment variable and starts no process.

Its limits are the point. It is a cooperative guard against a typing mistake in a session a person
drives, and it is not a security boundary: `agentik_core.settle`, a worker's sandbox and its
`denyWrite` list, and the server's ruleset on `main` are the boundaries. It splits the line once
with `shlex` into simple commands at `;`, `&&` and `||`, reads only a command whose first word is
`git`, and passes every line it cannot read that way: an open quote, an environment assignment,
`sudo`, `command`, `eval`, `sh -c`, a script, a subshell, a group, the right side of a pipe. A
sweep written through shell indirection is therefore not refused here, and no later change
extends this module to read shell indirection; it stays at most 80 lines of code.
"""
import shlex
from typing import List, Optional

# A line longer than this many bytes passes unread: the largest power of two at which the
# median of 200 calls stayed under 5 ms (3.8 ms at 8,192 bytes, 7.7 ms at 16,384, Python 3.9).
MAX_BYTES = 8192

_SEPARATORS = (";", "&&", "||")
_PUNCTUATION = set("();<>|&")
# Git's global options that take the next word as their value.
_GLOBAL_WITH_VALUE = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix",
                      "--config-env")
# Inside add and commit, options whose next word is data, never a flag.
_DATA_OPTIONS = ("-m", "-F", "--message", "--file", "--author", "--date", "--pathspec-from-file")
# Per subcommand: the name it is read as, its refused short letters, and its refused long names,
# each also refused as a prefix, since git takes an unambiguous prefix of a long option.
_SWEEPS = {"add": ("add", "Au", ("all", "update", "no-ignore-removal")),
           "commit": ("commit", "a", ("all",))}
_SWEEPS["stage"] = _SWEEPS["add"]


def check(line: str) -> Optional[str]:
    """None to pass `line`, or one line naming the sweeping form it holds."""
    if len(line.encode("utf-8", "surrogatepass")) > MAX_BYTES:
        return None
    lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return None
    command: List[str] = []
    for token in tokens + [";"]:
        if token not in _SEPARATORS:
            command.append(token)
            continue
        refused = _read_git(command)
        if refused:
            return refused + ": a sweep takes every change; name the paths instead"
        command = []
    return None


def _read_git(words: List[str]) -> Optional[str]:
    if not words or words[0] != "git":
        return None
    i = 1
    while i < len(words) and words[i].startswith("-"):
        i += 2 if words[i] in _GLOBAL_WITH_VALUE else 1
    if i >= len(words) or words[i] not in _SWEEPS:
        return None
    sub, letters, names = _SWEEPS[words[i]]
    skip = False
    for word in words[i + 1:]:
        if skip:
            skip = False
        elif word == "--" or (word and set(word) <= _PUNCTUATION):
            return None
        elif word in _DATA_OPTIONS:
            skip = True
        elif word.startswith("--"):
            for name in names:
                if name.startswith(word[2:]):
                    return "git %s --%s" % (sub, name)
        elif word.startswith("-"):
            for n, letter in enumerate(word[1:], 2):
                if letter in "mF":
                    skip = n == len(word)
                    break
                if letter in letters:
                    return "git %s -%s" % (sub, letter)
    return None
