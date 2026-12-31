"""agentik_runner.claude_args: the reader of `claude`'s command-line arguments.

Which options a launcher allows and which it refuses, what each option takes after it,
and the reads built on one scan of the arguments: the gap where a first prompt would
stand, the options a restart keeps, print mode, and a long `/loop`.
"""

from __future__ import annotations

import re

# §3.1's allowlist; a refused flag is named, and adding one is a one-line change.
ALLOWED = frozenset({
    "--model", "--effort", "--fallback-model", "--permission-mode", "--tools",
    "--allowedTools", "--allowed-tools", "--disallowedTools", "--disallowed-tools",
    "--add-dir", "--plugin-dir", "--settings", "--setting-sources", "--mcp-config",
    "--strict-mcp-config", "--append-system-prompt", "--system-prompt-snapshot", "--name",
    "--verbose"})
# The family that resumes, forks, detaches or prints: never on the allowlist.
FORBIDDEN = ("-p", "--print", "-c", "--continue", "-r", "--resume", "--fork-session",
             "--session-id", "--from-pr", "--teleport", "--bg", "--background", "--tmux",
             "-w")
# What claude reads after each allowlisted option (its 2.1.300 definitions): nothing
# after a bare one; every following non-option argument after a list (`<x...>`)
# written apart; one value after the rest (`--system-prompt-snapshot <on|off>` too).
_BARE = frozenset({"--strict-mcp-config", "--verbose"})
_LISTS = frozenset({"--tools", "--allowedTools", "--allowed-tools", "--disallowedTools",
                    "--disallowed-tools", "--add-dir", "--mcp-config"})
_LOOP = re.compile(r"^/loop\s+(\d+)\s*([smhd])(?![A-Za-z])")
_EVERY = re.compile(r"\bevery\s+(\d+)\s*([smhd])[a-z]*\s*$", re.I)   # `/loop <p> every 2h`
_MINUTES = {"s": 1 / 60, "m": 1, "h": 60, "d": 1440}
_PRINT = re.compile(r"-c*p")
_COMPACT = re.compile(r"(?:^|\s)/compact(?:\s|$)")     # the command, never a path's part


def long_loop(args) -> float | None:
    """The minutes of a last positional `/loop` of 60 minutes or more, else None
    (packet S20 ruling 6: its question waits at every start)."""
    last = None
    for text, part, _ in _scan(args):
        last = text if part == "word" else None
    if last is None:
        return None
    m = _LOOP.match(last) or (_EVERY.search(last) if last.startswith("/loop") else None)
    if not m:
        return None
    minutes = int(m.group(1)) * _MINUTES[m.group(2).lower()]
    return minutes if minutes >= 60 else None


def _scan(args):
    """The one scan of claude's arguments: each with its part and its option. An "option",
    the "value" it takes, one "more" value of a list option written apart, or a positional
    "word", which has no option. An option off the allowlist is read as taking a value."""
    flag, takes, lst = None, False, False
    words = map(str, args)
    for a in words:
        if a == "--" and not (takes and flag in ALLOWED):
            # Keep the delimiter on restart so a list cannot swallow the new prompt.
            yield a, "option", a
            for word in words:
                yield word, "word", None
            return
        if takes:
            takes = False
            yield a, "value", flag
        elif a.startswith("-"):
            flag, bare = a.split("=", 1)[0], "=" in a
            takes = not bare and flag not in _BARE
            lst = not bare and flag in _LISTS
            yield a, "option", flag
        elif lst:
            yield a, "more", flag
        else:
            yield a, "word", None


def prompt_gap(args) -> str | None:
    """None when claude's arguments carry a positional first prompt (S31: a chain without
    one restarts into an idle session); else "", or the list option that reads the would-be
    prompt as one more of its values. An option's value is never a prompt: one argument
    after a valued option, and every non-option argument after a list written apart."""
    gap = ""
    for _, part, flag in _scan(args):
        if part == "word":
            return None
        if part == "more":
            gap = flag
    return gap


def options(args) -> list:
    """claude's arguments less their positional words: what a restart of `start` keeps of
    the person's (packet rs2-start-launcher R2). No list option is open where a word
    stands, so none reads more once the words are out."""
    return [a for a, part, _ in _scan(args) if part != "word"]


def prints(args) -> bool:
    """claude's arguments ask for print mode: `--print`, or `-p`, alone or after `-c` in one
    word (`-cp`). The value of an option on the allowlist is not read, nor is anything after
    `--` (n520); any other option may take no value, so what follows it is."""
    for a, part, flag in _scan(args):
        if part == "option" or (part == "value" and flag not in ALLOWED):
            if a == "--":
                return False
            if a == "--print" or _PRINT.fullmatch(a):
                return True
    return False
