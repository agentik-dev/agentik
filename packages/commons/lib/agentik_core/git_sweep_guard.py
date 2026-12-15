"""Say whether a shell line holds a sweeping `git add` or `git commit`.

`check(line)` returns None to pass the line, or one line naming the refused form: `git add` (or
`git stage`) with `-A`, `-u`, `--all`, `--update` or `--no-ignore-removal`, and `git commit` with
`-a` or `--all`; a long name also as a prefix git accepts (`--al`), a short letter also inside a
cluster of short flags read from its start (`-am`), where `m` or `F` ends the cluster. It reads no
file and no environment variable and starts no process.

Its limits are the point. It is a cooperative guard against a typing mistake in a session a person
drives, and it is not a security boundary: `agentik_core.settle`, a worker's sandbox and its
`denyWrite` list, and the server's ruleset on `main` are the boundaries. It cuts the line into
words as the shell does (quotes, a backslash, a backslash before a newline, `#` at the start of a
word, the operators) and into simple commands at `;`, `&&` and `||`; it skips a redirection and
its target, reads only a command whose first word is `git` and stops at a pipe or a lone `&`. It
passes every line it cannot read that way: an open quote, an environment assignment, `sudo`,
`command`, `eval`, `sh -c`, a script, a subshell, a group, the right side of a pipe. A sweep
written through shell indirection is therefore not refused here, and no later change extends this
module to read shell indirection; it stays at most 80 lines of code.
"""
import re
from typing import List, Optional

# A line longer than this many bytes passes unread. The cost follows the tokens, so the densest
# lines set it: at 4,096 bytes the slowest median of 200 calls was 1.7 ms (Python 3.9); at 8,192
# it was 3.3 ms, too near 5 ms for a test that runs under a full check's load.
MAX_BYTES = 4096

# The shell's tokens, tried in this order at each place; `bad` is an open quote or a lone `\`.
_TOKENS = re.compile(r"""
    (?P<space>\s+) | (?P<comment>\#[^\n]*) | (?P<sep>&&|\|\||;;?)
  | (?P<redirect>\d*(?:&>>?|<<<|<<-?|>>|<>|>\||[<>]&?)) | (?P<stop>\|&?|&) | (?P<paren>[()])
  | (?P<word>(?:[^\s;&|<>()'"\\]|\\.|'[^']*'|"(?:[^"\\]|\\.)*")+) | (?P<bad>.)
""", re.S | re.X)
# Quote removal: a backslash inside double quotes is kept, which changes no word read here.
_QUOTED = re.compile(r"""'([^']*)'|"((?:[^"\\]|\\.)*)"|\\(.)""", re.S)
_QUOTING = re.compile(r"""['"\\]""")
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
    tokens = [(m.lastgroup, m.group()) for m in _TOKENS.finditer(line.replace("\\\n", "") + "\n;")
              if m.lastgroup not in ("space", "comment")]
    if any(kind == "bad" for kind, _ in tokens):
        return None
    command: List[str] = []
    stopped = drop = False
    for kind, text in tokens:
        if kind == "sep":
            refused = _read_git(command)
            if refused:
                return refused + ": a sweep takes every change; name the paths instead"
            command, stopped = [], False
        elif kind == "stop":
            stopped = True
        elif kind in ("word", "paren") and not (drop or stopped):
            command.append(_QUOTED.sub(r"\1\2\3", text) if _QUOTING.search(text) else text)
        drop = kind == "redirect"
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
        elif word == "--":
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
