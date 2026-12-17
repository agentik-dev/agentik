"""Say whether a shell line holds a sweeping `git add` or `git commit`.

`check(line)` returns None to pass the line, or one line naming the refused form: `git add` (or
`git stage`) with `-A`, `-u`, `--all`, `--update` or `--no-ignore-removal`, or with a pathspec
that is exactly `.`, `./`, `:/` or a word of `*` alone (`*`, `**`, quoted or not), read after `--`
too, since `--` ends the flags and never the operands; and `git commit` with `-a` or `--all`. A
long name is also refused as a prefix git accepts (`--al`), and a short letter also inside a
cluster of short flags read from its start (`-am`); inside `commit`, `m`, `F`, `C`, `c` and `t`
end the cluster and take the rest of the word as their value, or the next word where nothing
follows, and `u` and `S` end it and take only the rest. Before the subcommand, git's global
options that take a value (`-C`, `-c`, `--attr-source` and the others) take the next word. It
reads no file and no environment variable and starts no process.

Its limits are the point. It is a cooperative guard against a typing mistake in a session a person
drives, and it is not a security boundary: `agentik_core.settle`, a worker's sandbox and its
`denyWrite` list, and the server's ruleset on `main` are the boundaries. A line over 4,096 bytes
passes unread, a heredoc's body counted. It cuts the line into words as the shell does (a space or
a tab between words; quotes, a backslash, a backslash before a newline, removed outside single
quotes, `#` at the start of a word, the operators) and into simple commands at `;`, `&&`, `||`,
`|`, `|&`, a newline outside quotes and a lone `&`, so the right side of a pipe is read too; it
skips a redirection and its target, and an assignment (`NAME=value`) before the command's first
word, as the shell does, and reads only a command whose first word is `git`. A `$'...'` word runs
to its closing quote, a backslash escaping a quote inside it. A comment runs to its newline, and a
backslash at its end joins nothing. A heredoc's body is never read: the lines after a `<<` or `<<-`
outside a comment up to its delimiter go first, with quoting ignored, and where no line is its
delimiter the rest is read, so a `<<` inside a quoted word passes more, never less; the delimiter
is the word after the `<<`, of quoted, escaped and bare parts, with its quotes and backslashes
removed as the shell removes them; the body starts after the opening line joined at each backslash
before a newline, and the newline after that line ends its command. A quote or a `$'...'` it cannot
close refuses the line unread (fail closed), since bash runs the commands before the syntax error.
It passes every other line it cannot read that way: `sudo`, `command`, `eval`, `sh -c`, a script, a
subshell, a group. A sweep written through shell indirection is therefore not refused here, and no
later change extends this module to read shell indirection; it stays at most 80 lines of code.
"""
import re
from typing import List, Optional

# A line longer than this many bytes passes unread. The cost follows the tokens, so the densest
# lines set it: at 4,096 bytes the slowest median of 200 calls was 1.7 ms (Python 3.9); at 8,192
# it was 3.3 ms, too near 5 ms for a test that runs under a full check's load. Over the test's
# dense shapes, a newline, a lone `&` and `.` among them, the slowest at 4,096 bytes was 3.2 ms
# (3.9) and 2.9 ms (3.12), `(a)` after `git add -v`, at a load average near 5 to 7.
MAX_BYTES = 4096

# The shell's tokens, tried in this order at each place; `bad` is an open quote or a lone `\`,
# which refuses the line.
# The blanks are a space and a tab; a newline, `|`, `|&` and a lone `&` (not `&>` or `>&`) end a
# command. A backslash and a newline between the two characters of `||` are removed, as the shell
# removes them; inside `&&` or `|&` the `&` after the join is a lone `&`, which ends a command too.
_TOKENS = re.compile(r"""
    (?P<space>(?:[ \t]|\\\n)+) |(?P<comment>\#[^\n]*) | (?P<sep>&&|\|(?:\\\n)*\||\|&?|;;?|\n|&(?!>))
  | (?P<redirect>\d*(?:&>>?|<<<|<<-?|>>|<>|>\||[<>]&?)) | (?P<paren>[()])
  | (?P<word>(?:\$'(?:[^'\\]|\\.)*'|[^ \t\n;&|<>()'"\\]|\\.|'[^']*'|"(?:[^"\\]|\\.)*")+)
  | (?P<bad>.)""", re.S | re.X)
# Quote removal. A backslash before a newline is removed outside quotes and inside double quotes,
# as the shell removes it, and kept inside single quotes. Any other backslash inside double quotes
# is kept: the shell removes one only before a backslash, `"`, `$` or a backquote, which no refused
# form holds. A double-quoted part ends at its closing quote or at a backslash and a newline, and
# the first alternative reads the rest of it there; so a backslash and a newline outside quotes
# are taken with what follows them, never left at a match's end.
_QUOTED = re.compile(r"""(?<=\\\n)((?:[^"\\]|\\[^\n])*)(?:"|\\\n) | (?:\\\n)+([^'"\\]|\Z)
    | (?:\\\n)*(?:'([^']*)'|"((?:[^"\\]|\\[^\n])*)(?:"|\\\n)|\\([^\n]))""", re.X)
# Git's global options that take the next word as their value.
_GLOBAL_WITH_VALUE = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix",
                      "--config-env", "--attr-source")
# Inside add and commit, options whose next word is data, never a flag.
_DATA_OPTIONS = ("-m", "-F", "--message", "--file", "--author", "--date", "--pathspec-from-file",
                 "--reuse-message", "--reedit-message", "--template", "--fixup", "--squash",
                 "--cleanup", "--trailer")
# Per subcommand: the name it is read as, its refused short letters, its refused long names, each
# also refused as a prefix, since git takes an unambiguous prefix of a long option, and the
# letters that end a cluster of short flags and take a value: the rest of the word, or the next
# word where nothing follows, except for `u` and `S`, whose value is optional.
_ADD = ("add", "Au", ("all", "update", "no-ignore-removal"), "mF")
_SWEEPS = {"add": _ADD, "stage": _ADD, "commit": ("commit", "a", ("all",), "mFCctuS")}
# A heredoc's `<<` or `<<-` (not `<<<`) and its delimiter word, of bare, '…', "…" and escaped
# parts; the delimiter is the word with its quotes and backslashes removed (by `_QUOTED`), as bash
# removes them.
_HEREDOC = re.compile(r"""(?<!<)<<(?!<)(-?)\s*((?:'[^']*'|"[^"]*"|\\.|[^\s;&|<>()'"\\])+)""")


def check(line: str) -> Optional[str]:
    """None to pass `line`, or one line naming the sweeping form it holds."""
    if len(line.encode("utf-8", "surrogatepass")) > MAX_BYTES:
        return None
    text = _without_heredoc_bodies(line) if "<<" in line else line
    # A backslash before a newline is a space between words and part of a word inside one; a
    # comment's text runs to the newline, so a backslash at its end joins nothing. A lone backslash
    # at the line's end joins the appended newline, so a `;` after it ends the last command.
    tokens = [(m.lastgroup, m.group()) for m in _TOKENS.finditer(text + "\n;")
              if m.lastgroup not in ("space", "comment")]
    if any(kind == "bad" for kind, _ in tokens):
        return "an open quote: bash runs the commands before it, so the line is refused unread"
    command, drop = [], False
    for kind, text in tokens:
        if kind == "sep":
            if (refused := _read_git(command)) is not None:
                return refused + ": a sweep takes every change; name the paths instead"
            command = []
        elif kind in ("word", "paren") and not drop:
            command.append(_QUOTED.sub(r"\1\2\3\4\5", text) if _QUOTED.search(text) else text)
        drop = kind == "redirect"
    return None


def _without_heredoc_bodies(text: str) -> str:
    """`text` with each heredoc's body and end line removed, quoting ignored, but for a `<<` inside
    a comment, which opens no body; a body whose end line is never found is kept and read (review 1
    B5). The newline after the line that opens a heredoc ends its command. A line that ends in a
    backslash outside a comment (its last token a lone `\\`) is joined to the next first, so a body
    starts after the joined line; a body's own lines are never joined."""
    lines, kept = text.split("\n")[::-1], []
    while lines:
        kept.append(last := lines.pop())
        while lines and last.endswith("\\") and [*_TOKENS.finditer(last)][-1].lastgroup == "bad":
            kept[-1] += "\n" + (last := lines.pop())
        # a `<<` inside a comment opens no body; a body whose end line is never found is read
        opener = "".join(m.group() for m in _TOKENS.finditer(kept[-1]) if m.lastgroup != "comment")
        for dash, word in _HEREDOC.findall(opener):
            end = _QUOTED.sub(r"\1\2\3\4\5", word)
            at = [i for i, ln in enumerate(lines) if (ln.lstrip("\t") if dash else ln) == end]
            del lines[at[-1] if at else len(lines):]
    return "\n".join(kept)


def _read_git(words: List[str]) -> Optional[str]:
    # An assignment before the command's first word (`NAME=value`) is skipped, as bash skips it
    at = next((n for n, w in enumerate(words) if not re.match(r"[A-Za-z_]\w*=", w)), len(words))
    if at == len(words) or words[at] != "git":
        return None
    i = at + 1
    while i < len(words) and words[i].startswith("-"):
        i += 2 if words[i] in _GLOBAL_WITH_VALUE else 1
    if i >= len(words) or words[i] not in _SWEEPS:
        return None
    sub, letters, names, values = _SWEEPS[words[i]]
    skip, flags = False, True
    for word in words[i + 1:]:
        if skip:
            skip = False
        # A pathspec of add that takes every change below the top or the folder, read after
        # `--` too: `--` ends the flags, never the operands.
        elif sub == "add" and (word in (".", "./", ":/") or set(word) == {"*"}):
            return "git add " + word
        elif word == "--" or not flags:
            flags = False
        elif word in _DATA_OPTIONS:
            skip = True
        elif word.startswith("--"):
            for name in names:
                if name.startswith(word[2:]):
                    return "git %s --%s" % (sub, name)
        elif word.startswith("-"):
            for n, letter in enumerate(word[1:], 2):
                if letter in letters:
                    return "git %s -%s" % (sub, letter)
                if letter in values:
                    skip = n == len(word) and letter not in "uS"
                    break
    return None
