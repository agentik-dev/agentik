"""Packet lc1-line-corpus: scripts/shell-lines.json holds shell lines and the commands each one
runs. `faults` reads the file's shape. `prove` has bash and zsh run each line with a stand-in
under every name in `words`, and compares what ran with the entry's `holds`. No reader of shell
lines has a part in either. scripts/sync places the file only in a repo that already has it."""
import contextlib
import fcntl
import hashlib
import json
import os
import re
import select
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))
from _timing import scaled  # noqa: E402
SYNC = ROOT / "scripts" / "sync"
COPY = "scripts/shell-lines.json"
FILE = ROOT / COPY

SCHEMA = "agentik.shell-lines/1"
KEYS = ("schema", "words", "lines")
ENTRY = ("id", "line", "holds")
# What a shell reads as its own, and the names `PATH` links to: never a stand-in's name.
TAKEN = frozenset("""
    alias autoload bash bg bindkey break builtin caller case cd chdir command compgen complete
    continue coproc declare dirs disown do done echo elif else emulate enable end env esac eval
    exec exit export false fc fg fi float for foreach function functions getopts hash help history
    if in integer jobs kill let limit local log logout mapfile nocorrect noglob popd print printf
    pushd pwd read readarray readonly rehash repeat return sched select set setopt sh shift shopt
    source suspend test then time times trap true ttyctl type typeset ulimit umask unalias unfunction
    unhash unlimit unset unsetopt until vared wait whence where which while zle zmodload zparseopts
    zsh zstyle""".split())
# R3, as far as a line's text shows it, quoted or not. `kill` is the one builtin that reaches
# a process outside the line's own. `command -p`, `env -i` and `exec -c` get past the built
# `PATH`, and a shell's options can have it read startup files. `SEEN` and the descriptor numbers
# from 10 up are the proof's own. These rules do not catch every spelling: a reader of the file is
# the rest of the guard.
# One redirection, as a line may put it between a command's name and its options.
REDIRECTION = r"[ \t]*(?:[0-9]*[<>]{1,3}[&|]?|&>>?)[ \t]*[^\s;&|<>()]+"
BARRED = (
    (r"~", "holds a ~"),
    (r"\.\.", "holds a .."),
    (r"(?<![&<>])&(?![&>])", "holds a lone &, a background job"),
    (r"[<>]\(", "holds a process substitution, a background job"),
    (r"\b(?:while|until|wait|sleep|coproc|kill)\b", "holds while, until, wait, sleep, coproc or kill"),
    (r"\b(?:command|env|exec)(?:%s)*[ \t]+-" % REDIRECTION, "holds command, env or exec with an option"),
    (r"\b(?:sh|bash|zsh)(?:[ \t]+-c(?=[ \t])|%s)*[ \t]+(?!-c(?:\s|$))[-+]" % REDIRECTION,
     "holds sh, bash or zsh with an option other than -c"),
    # A quoted span is one item of a brace expansion, spaces and all; the third reading makes an
    # escaped quote a letter.
    (r"""(?<!\$)\{(?:[^{}\s'"]|'[^']*'|"[^"]*")*,(?:[^{}\s'"]|'[^']*'|"[^"]*")*\}""",
     "holds a brace expansion"),
    # `export -n PATH` and the like keep the built `PATH` from an inner shell, which then takes its own.
    (r"\b(?:PATH|path)\b", "holds PATH or path, which name the folder of stand-ins"),
    # With job control each command has a process group of its own, which the run's kill misses.
    # bash's `shopt -o` sets what `set -o` sets, and bash reads `SHELLOPTS` from its environment.
    (r"\bset\b[^;&|\n]*?[ \t][-+][a-zA-Z]*m|\bshopt\b[^;&|\n]*?[ \t][-+][a-zA-Z]*o"
     r"|\b(?:monitor|SHELLOPTS)\b",
     "holds set -m, shopt -o, monitor or SHELLOPTS, a process group of each command's own"),
    (r"SEEN", "holds SEEN, the name of the folder of records"),
    (r"[0-9]{2}[<>]|[<>]&[ \t]*[0-9]{2}|(?<!\$)\{\w+(?:\[[^]]*\])?\}[<>]",
     "holds a descriptor of two digits or more, or one a name holds"),
    (r"[^\n\t -\x7e]", "holds a character that is not printable ASCII, a newline or a tab"),
)
# What the rules' second reading of a line leaves out: line continuations, quotes, a $ before a
# quote, and backslashes.
QUOTING = re.compile(r"""\\\n|\$(?=['"])|['"\\]""")
# The third reading drops line continuations and puts a letter for each escaped character, so
# that `\>&` shows its real lone &.
ESCAPED = re.compile(r"\\(.)", re.S)


def readings(line):
    """A line as the shell's text, with its quoting removed, and with its escapes made letters."""
    return (line, QUOTING.sub("", line), ESCAPED.sub(lambda m: "" if m.group(1) == "\n" else "a", line))
DEV_NULL = re.compile(r"(?:(?<=[\s<>])|^)/dev/null(?=[\s;&|)]|$)")

LIMIT = scaled(10)  # a hang's end, no requirement: the tests of the limit itself pass their own
GRACE = 5  # seconds that killed processes have to end
SAID = 1 << 16  # the characters of a run's error text that are read
# The least number of the descriptor that shows a run's processes are there. No line may name a
# descriptor of two digits or more (BARRED), and a shell takes its own from 10 up.
HELD = 100
FLAGS = {"bash": ["--noprofile", "--norc"], "zsh": ["-f"]}
LINKS = ("sh", "bash", "zsh", "env")
# Builtins alone, stdin never read: a line may have a shell read its script from the same stdin.
# `SEEN` is the run's own folder of records.
# `set -C` keeps a second command with the same pid from writing over the first one's record.
STAND_IN = r"""#!/bin/sh
: "${SEEN:?the folder for records has no name}"
set -C
n=0
until { printf '%s\000' "${0##*/}" "$@" >"$SEEN/$$.$n"; } 2>/dev/null; do
	n=$((n + 1))
	[ "$n" -lt 100 ] || { echo "stand-in: no record written" >&2; exit 99; }
done
exit @EXIT@
"""


def render(doc):
    """The file's one form: a top-level key a line, and under `lines` an entry a line."""
    def one(value):
        return json.dumps(value, ensure_ascii=False)
    rows = []
    for key, value in doc.items():
        if key == "lines" and isinstance(value, list):
            rows.append("%s: [\n%s\n]" % (one(key), ",\n".join(one(v) for v in value)))
        else:
            rows.append("%s: %s" % (one(key), one(value)))
    return "{\n%s\n}\n" % ",\n".join(rows)


def _once(pairs):
    keys = [key for key, _ in pairs]
    for key in keys:
        if keys.count(key) > 1:
            raise ValueError("the key %s is there twice" % key)
    return dict(pairs)


def _keys(where, value, wanted):
    if not isinstance(value, dict):
        return ["%s: not an object" % where]
    return (["%s: no key %s" % (where, key) for key in wanted if key not in value]
            + ["%s: unknown key %s" % (where, key) for key in value if key not in wanted])


def faults(data):
    """The faults of the file's bytes, [] for none: R1's rules, and what a text shows of R3's."""
    try:
        text = data.decode("utf-8")
        doc = json.loads(text, object_pairs_hook=_once)
        formed = isinstance(doc, dict) and render(doc) == text
    except (ValueError, RecursionError) as e:
        return ["file: not JSON in UTF-8: %s" % e]
    found = _keys("file", doc, KEYS)
    if found:
        return found
    if not formed:
        found.append("file: not an entry a line, as render() writes it")
    if doc["schema"] != SCHEMA:
        found.append("file: the schema is not %s" % SCHEMA)
    words, lines = doc["words"], doc["lines"]
    if not (isinstance(words, list) and words and all(isinstance(w, str) for w in words)):
        return [*found, "words: not a list of one name or more"]
    for word in words:
        if not re.fullmatch("[a-z]+", word):
            found.append("words: %r is not lower-case letters alone" % word)
        elif word in TAKEN:
            found.append("words: %s is a shell's own word" % word)
        elif words.count(word) > 1:
            found.append("words: %s is there twice" % word)
    if not (isinstance(lines, list) and lines):
        return [*found, "lines: not a list of one entry or more"]
    ids = []
    for at, entry in enumerate(lines, 1):
        bad = _keys("entry %d" % at, entry, ENTRY)
        if bad:
            found += bad
            continue
        name, line, holds = entry["id"], entry["line"], entry["holds"]
        if not (isinstance(name, str) and re.fullmatch("[a-z0-9]+(-[a-z0-9]+)*", name)):
            found.append("entry %d: its id is not lower case with hyphens" % at)
            continue
        if name in ids:
            found.append("%s: the id is there twice" % name)
        ids.append(name)
        if isinstance(line, str) and line.strip():
            texts = readings(line)
            found += ["%s: the line %s" % (name, what) for shape, what in BARRED
                      if any(re.search(shape, text) for text in texts)]
            if any("/" in DEV_NULL.sub("", text) for text in texts):
                found.append("%s: the line holds a / outside /dev/null" % name)
        else:
            found.append("%s: the line is not a text" % name)
        for command in holds if isinstance(holds, list) else [None]:
            if not (isinstance(command, list) and command and all(isinstance(w, str) for w in command)):
                found.append("%s: holds is not a list of commands, each a list of its words" % name)
            elif command[0] not in words:
                found.append("%s: holds names %s, which is not in words" % (name, command[0]))
    return found


def build(top, words, stand_in):
    """Under `top`, what every run of a proof shares: for each exit code, the one stand-in and the
    folder `PATH` names. They are written once, since macOS takes far longer to start a script it
    has not seen before."""
    for code in (0, 1):
        script, folder = top / ("stand-in-%d" % code), top / ("path-%d" % code)
        script.write_text(stand_in.replace("@EXIT@", str(code)))
        script.chmod(0o755)
        folder.mkdir()
        for word in words:
            (folder / word).symlink_to(script)
        for link in LINKS:
            found = shutil.which(link)
            if found:
                (folder / link).symlink_to(found)


def closed(end, by):
    """Whether the pipe whose read end is `end` is closed by the time `by`: no process has its
    write end any more."""
    left = by - time.monotonic()
    while left > 0 and select.select([end], [], [], left)[0]:
        if not os.read(end, 4096):
            return True
        left = by - time.monotonic()
    return False


def run(top, shell, line, code, limit):
    """({the commands `shell` ran for `line`, each a tuple of its words}, what went wrong or None),
    each stand-in exiting `code`, in folders of this run's own. A run ends when all its processes
    have: each inherits the write end of a pipe, and no record is read before the pipe closes."""
    with tempfile.TemporaryDirectory(dir=top) as own:
        for folder in ("home", "work", "tmp", "seen"):
            os.mkdir(os.path.join(own, folder))
        path = top / ("path-%d" % code)
        # TMPDIR and TMPPREFIX keep a shell's own here-document files in the run's folder
        env = {"PATH": str(path), "HOME": os.path.join(own, "home"), "SEEN": os.path.join(own, "seen"),
               "TMPDIR": os.path.join(own, "tmp"), "TMPPREFIX": os.path.join(own, "tmp", "zsh")}
        with open(os.path.join(own, "said"), "w+", encoding="utf-8", errors="replace") as said:
            end, low = os.pipe()
            held = fcntl.fcntl(low, fcntl.F_DUPFD_CLOEXEC, HELD)
            os.close(low)
            try:
                try:
                    proc = subprocess.Popen([str(path / shell), *FLAGS[shell], "-c", line],
                                            cwd=os.path.join(own, "work"), env=env,
                                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                            stderr=said, start_new_session=True, pass_fds=(held,))
                finally:
                    os.close(held)
                by = time.monotonic() + limit
                try:
                    if closed(end, by):  # so the shell has ended too, or a line closed its descriptor
                        with contextlib.suppress(subprocess.TimeoutExpired):
                            proc.wait(max(0, by - time.monotonic()))
                finally:
                    late = proc.returncode is None
                    if late:  # the shell is not reaped, so the group's id is still its own
                        with contextlib.suppress(OSError):
                            os.killpg(proc.pid, signal.SIGKILL)
                        proc.wait()
                ended = closed(end, time.monotonic() + GRACE)
            finally:
                os.close(end)
            said.seek(0)
            errors, more = said.read(SAID), said.read(1)
        ran = set()
        for record in Path(own, "seen").iterdir() if ended else ():
            ran.add(tuple(record.read_bytes().decode("utf-8", "surrogateescape").split("\0")[:-1]))
    if late:
        wrong = "past the limit of %g s" % limit
        return ran, wrong if ended else wrong + ", and a process of it is still running"
    # A line a shell cannot read runs nothing and would pass as one that holds nothing.
    if errors.strip():
        return ran, "an error: %s" % errors.strip().splitlines()[0].strip()
    if more:
        return ran, "an error: its first %d characters are blank" % SAID
    return ran, "ended by signal %d" % -proc.returncode if proc.returncode < 0 else None


def prove(data, shell, limit=LIMIT, stand_in=STAND_IN):
    """Where a run by `shell` differs from the file, [] where none does; a file with a fault
    gives its faults, and none of its lines is run. An error the line itself hides, as one sent to
    /dev/null, is not seen."""
    found = faults(data)
    if found:
        return found
    doc = json.loads(data.decode("utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        top = Path(os.path.realpath(tmp))
        build(top, doc["words"], stand_in)
        for entry in doc["lines"]:
            name, holds, ran = entry["id"], {tuple(command) for command in entry["holds"]}, set()
            for code in (0, 1):
                got, wrong = run(top, shell, entry["line"], code, limit)
                ran |= got
                if wrong:
                    found.append("%s: %s, stand-ins exiting %d: %s" % (name, shell, code, wrong))
            found += ["%s: %s ran %s, which holds lacks" % (name, shell, list(command))
                      for command in sorted(ran - holds)]
            found += ["%s: %s never ran %s, which holds names" % (name, shell, list(command))
                      for command in sorted(holds - ran)]
    return found


def made(*lines, **more):
    """A made-up file's bytes: entries of (id, line, holds), and the top-level keys given."""
    doc = {"schema": SCHEMA, "words": ["mimzo", "zanby"],
           "lines": [dict(zip(ENTRY, entry)) for entry in lines], **more}
    return render(doc).encode("utf-8")


def need(test, shell):
    if not shutil.which(shell):
        if shell == "bash":
            test.fail("bash is not on this machine, and the proof never skips it")
        test.skipTest("%s is not on this machine" % shell)


class FileTest(unittest.TestCase):
    def test_the_file_has_no_fault(self):
        self.assertEqual(faults(FILE.read_bytes()), [])
        self.assertFalse(FILE.stat().st_mode & 0o111)
        doc = json.loads(FILE.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(doc["lines"]), 40)
        held = {command[0] for entry in doc["lines"] for command in entry["holds"]}
        self.assertEqual(held, set(doc["words"]))
        self.assertTrue(any(not entry["holds"] for entry in doc["lines"]))

    def test_no_name_is_a_command_here(self):
        words = json.loads(FILE.read_text(encoding="utf-8"))["words"]
        for shell in FLAGS:
            with self.subTest(shell=shell):
                need(self, shell)

                def known(word):
                    return subprocess.run([shutil.which(shell), *FLAGS[shell], "-c", 'type "$1"', "x", word],
                                          env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"},
                                          capture_output=True).returncode == 0
                self.assertTrue(known("sh"))
                self.assertEqual([word for word in words if known(word)], [])


class ShapeTest(unittest.TestCase):
    GOOD = ("red", "mimzo one", [["mimzo", "one"]])

    def bad(self, data, *wanted):
        """`data` has these faults and no other, and the proof runs none of its lines."""
        self.assertEqual(faults(data), list(wanted))
        with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("a line was run")):
            self.assertEqual(prove(data, "bash"), list(wanted))

    def test_a_good_file(self):
        self.assertEqual(faults(made(self.GOOD)), [])
        for line in ("mimzo one >/dev/null", "mimzo </dev/null 2>/dev/null; zanby", "(mimzo >/dev/null)",
                     "mimzo one && zanby 2>&1 >out", "mimzo &>out", "mimzo awaits", "mimzo one.two",
                     "sh -c mimzo", "bash -c 'mimzo -l'; zsh  -c 'zanby' -l", "sh -c\tmimzo", "sh <<< mimzo",
                     "env COLOUR=red mimzo -i", "command mimzo -p", "exec mimzo one", "mimzo \\\n >/dev/null",
                     "echo 'mimzo' \\; </dev/null", "mimzo 3>out 2>&1 <in", "mimzo >out", "exec 3>&-; mimzo 10 >out10",
                     "{ mimzo; }>out", "echo ${colour}>out", "mimzo seen", "(exec zanby two)",
                     "set -e; mimzo -m", "unset colour; mimzo", "set -- one; mimzo \"$1\"",
                     "env >out mimzo -i", "sh <in -c mimzo", "mimzo 2>&1 >out; zanby",
                     "mimzo $'one'", "echo ${colour:-red}", "{ mimzo; zanby; }",
                     "shopt -s extglob; mimzo -o", "mimzo monitors"):
            with self.subTest(line=line):
                self.assertEqual(faults(made(("red", line, []))), [])

    def test_each_bad_file_gives_its_fault(self):
        good = self.GOOD
        entry = dict(zip(ENTRY, good))
        self.bad(made(good, good), "red: the id is there twice")
        self.bad(made(good, words=[]), "words: not a list of one name or more")
        self.bad(made(lines=[dict(entry, note="x")]), "entry 1: unknown key note")
        self.bad(made(good, note="x"), "file: unknown key note")
        self.bad(made(lines=[{"id": "red", "line": "mimzo"}]), "entry 1: no key holds")
        self.bad(made(("red", "mimzo", [["quorble"]])), "red: holds names quorble, which is not in words")
        self.bad(made(("red", "mimzo /tmp/one", [])), "red: the line holds a / outside /dev/null")
        self.bad(made(("red", "mimzo ~", [])), "red: the line holds a ~")

    def test_the_other_rules(self):
        good = self.GOOD
        self.bad(made(good, schema="agentik.shell-lines/2"), "file: the schema is not " + SCHEMA)
        self.bad(made(good).replace(b'"id": "red"', b'"id": "blue", "id": "red"'),
                 "file: not JSON in UTF-8: the key id is there twice")
        self.bad(made(good).replace(b"[\n{", b"[{"), "file: not an entry a line, as render() writes it")
        self.bad(made(good, words=["mimzo", "mimzo"]), *["words: mimzo is there twice"] * 2)
        self.bad(made(good, words=["mimzo", "Zanby"]), "words: 'Zanby' is not lower-case letters alone")
        for word in ("sh", "env", "echo", "then"):
            self.bad(made(good, words=["mimzo", word]), "words: %s is a shell's own word" % word)
        self.bad(made(lines=[]), "lines: not a list of one entry or more")
        self.bad(made(("Red one", "mimzo", [])), "entry 1: its id is not lower case with hyphens")
        self.bad(made(("red", " ", [])), "red: the line is not a text")
        for holds in ("mimzo", ["mimzo"], [[]], [[1]]):
            self.assertEqual(set(faults(made(("red", "mimzo", holds)))),
                             {"red: holds is not a list of commands, each a list of its words"})

    def test_what_a_line_may_not_hold(self):
        job = "red: the line holds a lone &, a background job"
        word = "red: the line holds while, until, wait, sleep, coproc or kill"
        path = "red: the line holds a / outside /dev/null"
        dots = "red: the line holds a .."
        option = "red: the line holds command, env or exec with an option"
        seen = "red: the line holds SEEN, the name of the folder of records"
        number = "red: the line holds a descriptor of two digits or more, or one a name holds"
        shell = "red: the line holds sh, bash or zsh with an option other than -c"
        monitor = "red: the line holds set -m, shopt -o, monitor or SHELLOPTS, a process group of each command's own"
        braces = "red: the line holds a brace expansion"
        names = "red: the line holds PATH or path, which name the folder of stand-ins"
        for line, fault in (
                ("set -m; mimzo one", monitor), ("set -em; mimzo", monitor), ("set +m", monitor),
                ("set -e -m; mimzo", monitor), ("set -o monitor; mimzo", monitor), ("set -o\tmonitor", monitor),
                ("s'et' -'m'; mimzo", monitor), ("set \\\n-m", monitor),
                # bash's shopt -o sets the options set -o sets, and bash reads SHELLOPTS when it starts
                ("shopt -so monitor; mimzo one", monitor), ("shopt -os monitor; mimzo one", monitor),
                ("shopt -s -o monitor; mimzo one", monitor), ("shopt -o -s mon'itor'; mimzo", monitor),
                ("sh'opt' -so moni\\tor; mimzo", monitor), ("shopt -so $colour; mimzo", monitor),
                ("SHELLOPTS=monitor bash -c 'mimzo one'", monitor),
                ("env SHELLOPTS=monitor bash -c 'mimzo one; zanby two'", monitor),
                ("SHELLOPTS=$colour bash -c mimzo", monitor), ("export SHELL'OPTS'; mimzo", monitor),
                ("setopt monitor; mimzo", monitor),
                # an escape before a real lone &, a redirection before an option, a $ before a quote,
                # braces, and PATH kept from a command
                ("echo \\>& mimzo one", job), ("echo \\<& mimzo one", job), ("echo a\\&& mimzo one", job),
                ("env >out -i mimzo", option), ("command 2>out -p mimzo", option), ("exec <in -c mimzo", option),
                ("sh >out -l -c mimzo", shell), ("bash </dev/null -l -c mimzo", shell),
                ("sh -c >out -l mimzo", shell),
                ("cd .$'.'", dots), ('cd .$"."', dots), ("k$'i'll one", word), ("env $'-i' mimzo", option),
                ("{env,-i,mimzo}", braces), ("env {-i,mimzo}", braces), ("cd .{.,}", braces),
                # a quoted item is one item, spaces and all
                ('{env,-i,sh,-c,"mimzo one"}', braces), ("{env,-i,sh,-c,'mimzo one'}", braces),
                ("{env,-i,sh,-c,$'mimzo one'}", braces), ('{env,-i,sh,-c,mimzo" "one}', braces),
                ("{env,-i,'sh -c mimzo'}", braces), ("{'mimzo one',zanby}", braces),
                ("{env,-i,sh,-c,mimzo\\ one}", braces), ("{env,-i,sh,-c,$'mimzo\\' one'}", braces),
                ('{env,-i,sh,-c,"mimzo\\" one"}', braces),
                ("export -n PATH; sh -c mimzo", names), ("typeset +x PATH; sh -c mimzo", names),
                ("unset P'AT'H; sh -c mimzo", names), ("path=(); sh -c mimzo", names),
                ("mimzo ..", dots), ('cd "."".";', dots), ('cd ".".', dots), ("cd .\\\n.", dots),
                ("k'i'll one", word), ('mimzo; "kill" one', word), ("k\\ill one", word), ("wa\\\nit", word),
                ("command -p mimzo", option), ("env -i mimzo", option), ("env - mimzo", option),
                ("env '-i' mimzo", option), ("'env' \\\n -i mimzo", option), ("mimzo | env\t-u COLOUR zanby", option),
                ("exec -c mimzo", option), ("exec '-c' mimzo", option), ("exec -a red mimzo", option),
                ("e'xe'c \\\n-c mimzo", option),
                ("SEEN=. mimzo one", seen), ("SEEN=.; mimzo one", seen), ("env SEEN=. mimzo one", seen),
                ("unset S'EE'N; mimzo", seen), ("read -r SE\\\nEN; mimzo", seen),
                ("sh -c 'exec 100>&-; mimzo one' | exit", number), ("mimzo 10<in", number),
                ("sh -c 'exec 100>&-; mimzo one' | exec zanby two", number),
                ("fd=100; (exec {fd}>&-; mimzo one) | exit", number), ("mimzo {fd}<in", number),
                ("exec 3>&100-; mimzo", number), ("mimzo <& 10", number), ("mimzo {fd[1]}>out", number),
                ("exec 1\\\n00>&-", number), ("exec 3>&'100'-", number), ("exec {f\\\nd}>&-", number),
                ("bash -l -c mimzo", shell), ("bash -lc mimzo", shell), ("sh --login", shell),
                ("zsh +f -c mimzo", shell), ("sh -c -l mimzo", shell), ("bash -c'mimzo'", shell),
                ('"sh" -"l"', shell), ("mimzo one\\\n/dev/null", path),
                ("mimzo one & zanby", job), ("mimzo one&", job), ("mimzo |& zanby", job), ("mimzo &| zanby", job),
                ("mimzo 2>&1&", job),
                ("mimzo <(zanby)", "red: the line holds a process substitution, a background job"),
                ("while mimzo; do zanby; done", word), ("until mimzo\ndo zanby; done", word), ("wait", word),
                ("kill one", word), ("mimzo one; sleep 1", word), ("coproc mimzo", word),
                ("mimzo >/dev/nullx", path), ("mimzo x/dev/null", path), ("mimzo >/dev/null/x", path),
                ("mimzo >/dev/null'x'", path), ("mimzo >/dev/tty", path), ("mimzo ./one", path),
                ("mimzo \0", "red: the line holds a character that is not printable ASCII, a newline or a tab"),
                ("mimzo \ud800", "red: the line holds a character that is not printable ASCII, a newline or a tab")):
            with self.subTest(line=line):
                doc = json.loads(made(("red", "LINE", [])))
                doc["lines"][0]["line"] = line
                got = faults(json.dumps(doc).encode("ascii"))
                self.assertEqual([f for f in got if f.startswith("red: ")], [fault])
                with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("a line was run")):
                    self.assertEqual(prove(json.dumps(doc).encode("ascii"), "bash"), got)

    def test_no_bytes_raise(self):
        for data in (b"", b"\xff", b"[]", b"1", b"{}", b"[" * 100000, b'{"schema": [], "words": {}, "lines": 1}',
                     b'{"schema": 1, "words": [[]], "lines": [1]}',
                     b'{"schema": 1, "words": ["mimzo"], "lines": [1, {"id": [], "line": 3, "holds": 1},'
                     b' {"id": "x", "line": 3, "holds": [[[]], 3]}]}'):
            with self.subTest(data=data[:60]):
                self.assertTrue(faults(data))


class ProofTest(unittest.TestCase):
    def test_bash_runs_what_each_line_holds(self):
        need(self, "bash")
        self.assertEqual(prove(FILE.read_bytes(), "bash"), [])

    def test_zsh_runs_what_each_line_holds(self):
        need(self, "zsh")
        self.assertEqual(prove(FILE.read_bytes(), "zsh"), [])

    def test_each_shell_gives_its_own_answer(self):
        # bash splits the value of a variable, and zsh does not
        answers = {"bash": ["mimzo", "one", "two"], "zsh": ["mimzo", "one two"]}
        self.assertEqual(set(answers), set(FLAGS))
        for shell, own in answers.items():
            with self.subTest(shell=shell):
                need(self, shell)
                for answer in answers.values():
                    found = prove(made(("red", "words='one two'; mimzo $words", [answer])), shell)
                    self.assertEqual(found, [] if answer == own else [
                        "red: %s ran %s, which holds lacks" % (shell, own),
                        "red: %s never ran %s, which holds names" % (shell, answer)])

    def test_what_a_run_is_given(self):
        # Popen is replaced, so no line is run
        class Started(Exception):
            pass

        flags = {"bash": ["--noprofile", "--norc"], "zsh": ["-f"]}
        self.assertEqual(set(flags), set(FLAGS))
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(os.path.realpath(tmp))
            build(top, ["mimzo", "zanby"], STAND_IN)
            links = {name: shutil.which(name) for name in ("sh", "bash", "zsh", "env") if shutil.which(name)}
            owns = []
            for shell in flags:
                for code in (0, 1):
                    path = top / ("path-%d" % code)

                    def popen(args, **kw):
                        self.assertEqual(args, [str(path / shell), *flags[shell], "-c", "mimzo one"])
                        env, work = kw.pop("env"), kw.pop("cwd")
                        own = os.path.dirname(work)
                        owns.append(own)
                        self.assertEqual(os.path.dirname(own), str(top))
                        wanted = {"PATH": str(path), "HOME": own + "/home", "SEEN": own + "/seen",
                                  "TMPDIR": own + "/tmp", "TMPPREFIX": own + "/tmp/zsh"}
                        # a failure names the variables that differ and prints no value
                        self.assertEqual([name for name in sorted({*env, *wanted})
                                          if env.get(name) != wanted.get(name)], [])
                        self.assertEqual(set(os.listdir(own)), {"home", "seen", "tmp", "work", "said"})
                        for folder in ("home", "seen", "tmp", "work"):
                            self.assertEqual(os.listdir(os.path.join(own, folder)), [])
                        self.assertEqual(kw.pop("stderr").name, own + "/said")
                        held, = kw.pop("pass_fds")
                        self.assertGreaterEqual(held, 100)
                        self.assertTrue(stat.S_ISFIFO(os.fstat(held).st_mode))
                        self.assertEqual(kw, {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
                                              "start_new_session": True})
                        raise Started

                    with self.subTest(shell=shell, code=code):
                        with mock.patch.object(subprocess, "Popen", popen), self.assertRaises(Started):
                            run(top, shell, "mimzo one", code, 10)
                        script = top / ("stand-in-%d" % code)
                        self.assertEqual({p.name: os.readlink(p) for p in path.iterdir()},
                                         {"mimzo": str(script), "zanby": str(script), **links})
                        self.assertEqual(script.read_text(), STAND_IN.replace("@EXIT@", str(code)))
            self.assertEqual(len(set(owns)), 4)
            self.assertEqual({p.name for p in top.iterdir()}, {"path-0", "path-1", "stand-in-0", "stand-in-1"})

    def test_a_proof_leaves_no_descriptor_open(self):
        def descriptors():
            # the folder's own descriptor is closed again when it is read, so it fails fstat
            found = []
            for name in os.listdir("/dev/fd"):
                with contextlib.suppress(OSError):
                    os.fstat(int(name))
                    found.append(int(name))
            return sorted(found)
        need(self, "bash")
        before = descriptors()
        self.assertEqual(prove(made(("red", "mimzo one | zanby", [["mimzo", "one"], ["zanby"]])), "bash"), [])
        self.assertEqual(descriptors(), before)

    def test_a_run_ended_by_a_signal_is_reported(self):
        # the line's process becomes the stand-in, which ends itself and no other
        for shell in FLAGS:
            with self.subTest(shell=shell):
                need(self, shell)
                found = prove(made(("red", "exec mimzo one", [])), shell, stand_in="#!/bin/sh\nkill -TERM $$\n")
                self.assertEqual(found, ["red: %s, stand-ins exiting %d: ended by signal 15" % (shell, code)
                                         for code in (0, 1)])

    def test_a_wrong_answer_is_reported(self):
        # a made-up copy of two of the file's own entries, then the same with one answer changed
        entries = {e["id"]: e for e in json.loads(FILE.read_text(encoding="utf-8"))["lines"]}
        words = json.loads(FILE.read_text(encoding="utf-8"))["words"]
        plain, quoted = entries["list-and-or"], entries["single-quoted-list"]
        self.assertEqual(quoted["holds"], [])
        self.assertIn("zanby two", quoted["line"])
        first = plain["holds"][0]

        def copy(one, two):
            return made(words=words, lines=[dict(plain, holds=one), dict(quoted, holds=two)])
        for shell in FLAGS:
            with self.subTest(shell=shell):
                need(self, shell)
                self.assertEqual(prove(copy(plain["holds"], []), shell), [])
                self.assertEqual(prove(copy([*plain["holds"], ["mimzo", "more"]], []), shell),
                                 ["list-and-or: %s never ran ['mimzo', 'more'], which holds names" % shell])
                self.assertEqual(prove(copy(plain["holds"][1:], []), shell),
                                 ["list-and-or: %s ran %s, which holds lacks" % (shell, first)])
                self.assertEqual(prove(copy(plain["holds"], [["zanby", "two"]]), shell),
                                 ["single-quoted-list: %s never ran ['zanby', 'two'], which holds names" % shell])

    def test_what_a_shell_cannot_read_is_reported(self):
        for shell in FLAGS:
            for line in ("mimzo 'one", "quorble one"):
                with self.subTest(shell=shell, line=line):
                    need(self, shell)
                    found = prove(made(("red", line, [])), shell)
                    self.assertEqual(len(found), 2, found)
                    for code, text in enumerate(found):
                        self.assertTrue(text.startswith("red: %s, stand-ins exiting %d: an error: "
                                                        % (shell, code)), text)

    def test_an_error_after_a_blank_line_is_reported(self):
        for shell in FLAGS:
            for line, part in (("echo >&2\nmimzo two (", ""),
                               ("echo >&2; quorble one", "quorble")):
                with self.subTest(shell=shell, line=line):
                    need(self, shell)
                    found = prove(made(("red", line, [])), shell)
                    self.assertEqual(len(found), 2, found)
                    for text in found:
                        self.assertRegex(text, r"\Ared: .*: an error: \S.*" + part)

    def test_blank_errors_pass_up_to_the_bound(self):
        need(self, "bash")
        line = made(("red", "echo >&2; echo ' ' >&2", []))
        self.assertEqual(prove(line, "bash"), [])
        with mock.patch.dict(globals(), SAID=2):
            self.assertEqual(prove(line, "bash"), ["red: bash, stand-ins exiting %d: an error: its first 2 "
                                                   "characters are blank" % code for code in (0, 1)])

    def test_error_text_is_read_the_same_on_every_machine(self):
        # A child Python whose own encoding is Latin-1, where the bytes \240 and \205 are blank.
        need(self, "bash")
        code = ("import codecs, json, locale, sys; sys.path.insert(0, sys.argv[1]); import test_lc1_line_corpus as t; "
                "print(json.dumps([codecs.lookup(locale.getpreferredencoding(False)).name, "
                "t.prove(t.made(('red', sys.argv[2], [])), 'bash')]))")
        env = {"PATH": os.environ.get("PATH", os.defpath), "TMPDIR": tempfile.gettempdir(),
               "LC_ALL": "en_US.ISO8859-1"}
        done = subprocess.run([sys.executable, "-X", "utf8=0", "-I", "-c", code, str(ROOT / "tests"),
                               r"printf '\240\205' >&2"], env=env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        encoding, found = json.loads(done.stdout)
        if encoding != "iso8859-1":
            self.skipTest("no Latin-1 locale on this machine: %s" % encoding)
        self.assertEqual(found, ["red: bash, stand-ins exiting %d: an error: \ufffd\ufffd" % code for code in (0, 1)])

    def test_a_shell_that_ends_first_keeps_its_records_in_its_own_run(self):
        # zsh itself is the last part of a pipe, so it ends at `exit` before mimzo has its record
        numbers = ("one", "two", "three", "four", "five", "six")
        one, six = ["mimzo", "one"], [["zanby", number] for number in numbers]

        def pair(red, blue):
            return made(("red", "mimzo one | exit", red),
                        ("blue", "; ".join("zanby " + number for number in numbers), blue))
        for shell in FLAGS:
            for again in range(3):
                with self.subTest(shell=shell, again=again):
                    need(self, shell)
                    self.assertEqual(prove(pair([one], six), shell), [])
                    self.assertEqual(prove(pair([], [*six, one]), shell),
                                     ["red: %s ran %s, which holds lacks" % (shell, one),
                                      "blue: %s never ran %s, which holds names" % (shell, one)])

    def test_a_record_keeps_each_word_whole(self):
        # an empty word, a newline, and two commands of a pipe, each in a record of its own
        holds = [["mimzo", "", "a\nb", "c d"], ["zanby"]]
        for shell in FLAGS:
            with self.subTest(shell=shell):
                need(self, shell)
                self.assertEqual(prove(made(("red", "mimzo '' 'a\nb' 'c d' | zanby", holds)), shell), [])

    def test_commands_with_one_process_id_each_keep_a_record(self):
        # the number 7 stands for every command's process id
        same = STAND_IN.replace("$$", "7")
        self.assertNotEqual(same, STAND_IN)
        for shell in FLAGS:
            with self.subTest(shell=shell):
                need(self, shell)
                self.assertEqual(prove(made(("red", "mimzo one; zanby two | mimzo three",
                                             [["mimzo", "one"], ["zanby", "two"], ["mimzo", "three"]])),
                                       shell, stand_in=same), [])

    def test_a_run_past_the_limit_is_a_failure_and_leaves_no_process(self):
        groups, reaped, popen, killpg = [], [], subprocess.Popen, os.killpg

        def spy(*args, **kw):
            groups.append(popen(*args, **kw))
            return groups[-1]

        def kill(group, number):
            reaped.append([proc.returncode for proc in groups if proc.pid == group])
            killpg(group, number)

        def gone(check, number):
            end = time.monotonic() + 10
            while time.monotonic() < end:
                try:
                    check(number, 0)
                except ProcessLookupError:
                    return True
                except PermissionError:  # macOS says this of a group of processes not reaped yet
                    pass
                time.sleep(0.02)
            return False

        # zsh becomes the second line's zanby, so its first process ends before mimzo does
        for shell in FLAGS:
            for line in ("mimzo one; zanby two", "mimzo one | exec zanby two"):
                with self.subTest(shell=shell, line=line), tempfile.TemporaryDirectory() as tmp:
                    need(self, shell)
                    pids = Path(tmp, "pids")
                    # mimzo says its pid, then has a child of its own sleep past the limit
                    slow = ('#!/bin/sh\n[ "$1" = one ] || exit 0\necho $$ >>%s\n/bin/sleep 60\nexit 0\n'
                            % shlex.quote(str(pids)))
                    del groups[:], reaped[:]
                    begun = time.monotonic()
                    with mock.patch.object(subprocess, "Popen", side_effect=spy), \
                            mock.patch.object(os, "killpg", side_effect=kill):
                        found = prove(made(("red", line, [])), shell, limit=4, stand_in=slow)
                    self.assertLess(time.monotonic() - begun, 30)
                    self.assertEqual(found, ["red: %s, stand-ins exiting %d: past the limit of 4 s" % (shell, code)
                                             for code in (0, 1)])
                    # each kill was before the shell was reaped, while the group's id was its own
                    self.assertEqual(reaped, [[None], [None]])
                    started = [int(pid) for pid in pids.read_text().split()]
                    # on a busy machine one stand-in may start past the limit; both only if each is
                    # over 4 s late
                    self.assertIn(len(started), (1, 2))
                    self.assertEqual(len(groups), 2)
                    for proc in groups:
                        self.assertTrue(gone(os.killpg, proc.pid), "the group %d is still there" % proc.pid)
                    for pid in started:
                        self.assertTrue(gone(os.kill, pid), "the stand-in %d is still there" % pid)

    def test_no_record_is_read_while_a_process_is_left(self):
        # The kill is made to reach the shell alone. The stand-in, its record written, runs until
        # the test ends it, so a stall of the machine at the limit changes nothing.
        need(self, "bash")
        with tempfile.TemporaryDirectory() as tmp:
            pids = Path(tmp, "pids")
            slow = STAND_IN.replace("exit @EXIT@", "echo $$ >>%s\nexec /bin/sleep 60" % shlex.quote(str(pids)))
            self.assertNotEqual(slow, STAND_IN)
            build(Path(tmp), ["mimzo"], slow)
            try:
                with mock.patch.dict(globals(), GRACE=0.2), mock.patch.object(os, "killpg", os.kill):
                    self.assertEqual(run(Path(tmp), "bash", "mimzo one; echo red", 0, 4),
                                     (set(), "past the limit of 4 s, and a process of it is still running"))
            finally:
                for pid in pids.read_text().split() if pids.exists() else ():
                    with contextlib.suppress(ProcessLookupError):
                        os.kill(int(pid), signal.SIGKILL)


class SyncTest(unittest.TestCase):
    SCRIPTS = ("agentik", "hygiene", "recordlint", "readme-top", "bounded", "plugin-version-check",
               "plugin-description-bytes")
    PAGES = ("CONTRIBUTING.md", "SECURITY.md")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = os.path.realpath(self.tmp.name)

    def repo(self, name, licence=False):
        repo = Path(self.base, name)
        (repo / "scripts").mkdir(parents=True)
        subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
        if licence:
            (repo / "LICENSE").write_text("A made-up licence.\n")
        return repo

    def sync(self, *args):
        p = subprocess.run([str(SYNC), *map(str, args)], capture_output=True, text=True)
        return p.returncode, p.stdout, p.stderr

    def clean(self, repo):
        return 0, "sync: %s: every copy is commons'\n" % repo, ""

    def closing(self, repo):
        return 0, "sync: %s/scripts: %s, vendored.sha256\n" % (repo, ", ".join(self.SCRIPTS)), ""

    def manifest(self, licence, more=()):
        """vendored.sha256 as the pin's sync writes it, then `more` (a destination and its source)."""
        rows = [("scripts/" + s, "bin/agentik" if s == "agentik" else "scripts/" + s) for s in self.SCRIPTS]
        rows += [(page, "templates/" + page) for page in self.PAGES if licence]
        return "".join("%s  %s\n" % (hashlib.sha256((ROOT / src).read_bytes()).hexdigest(), dst)
                       for dst, src in [*rows, *more])

    def test_a_repo_without_the_file_is_the_pins(self):
        for licence in (False, True):
            for kind in ("absent", "symlink", "dangling", "folder"):
                with self.subTest(licence=licence, kind=kind):
                    repo = self.repo("tool %s %s" % (kind, licence), licence)
                    at, other = repo / COPY, repo / "other.json"
                    if kind == "symlink":
                        other.write_text("its own\n")
                    if kind in ("symlink", "dangling"):
                        at.symlink_to("../other.json")
                    elif kind == "folder":
                        at.mkdir()
                    self.assertEqual(self.sync(repo), self.closing(repo))
                    self.assertEqual((repo / "scripts/vendored.sha256").read_text(), self.manifest(licence))
                    self.assertEqual(self.sync("--check", repo), self.clean(repo))
                    self.assertEqual(set(os.listdir(repo / "scripts")),
                                     {*self.SCRIPTS, "vendored.sha256", *([] if kind == "absent" else [at.name])})
                    if kind in ("symlink", "dangling"):
                        self.assertEqual(os.readlink(at), "../other.json")
                        self.assertEqual(os.path.lexists(other), kind == "symlink")
                    if kind == "symlink":
                        self.assertEqual(other.read_text(), "its own\n")
                    if kind == "folder":
                        self.assertEqual(os.listdir(at), [])

    def test_an_empty_file_is_placed_and_listed(self):
        for licence in (False, True):
            with self.subTest(licence=licence):
                repo = self.repo("tool %s" % licence, licence)
                at = repo / COPY
                at.write_bytes(b"")
                at.chmod(0o755)
                self.assertEqual(self.sync(repo), self.closing(repo))
                self.assertEqual(at.read_bytes(), FILE.read_bytes())
                self.assertEqual(at.stat().st_mode & 0o777, 0o644)
                self.assertEqual((repo / "scripts/vendored.sha256").read_text(),
                                 self.manifest(licence, [(COPY, COPY)]))
                self.assertEqual(subprocess.run(["shasum", "-a", "256", "-c", "scripts/vendored.sha256"],
                                                capture_output=True, cwd=repo).returncode, 0)
                self.assertEqual(self.sync("--check", repo), self.clean(repo))
                self.assertEqual(set(os.listdir(repo / "scripts")), {*self.SCRIPTS, at.name, "vendored.sha256"})

    def test_check_reads_it_as_any_copy(self):
        repo = self.repo("tool repo")
        at = repo / COPY
        self.assertEqual(self.sync(repo)[0], 0)
        at.write_bytes(b"")
        self.assertEqual(self.sync("--check", repo), (1, "behind %s\nunlisted %s\n" % (COPY, COPY), ""))
        self.assertEqual(at.read_bytes(), b"")
        self.assertEqual(self.sync(repo)[0], 0)
        at.write_bytes(FILE.read_bytes() + b"\n")
        self.assertEqual(self.sync("--check", repo), (1, "behind %s\n" % COPY, ""))
        self.assertEqual(self.sync(repo)[0], 0)
        at.chmod(0o755)
        self.assertEqual(self.sync("--check", repo), (1, "behind %s\n" % COPY, ""))
        # removed and still listed, then no longer either
        at.unlink()
        self.assertEqual(self.sync("--check", repo), (1, "unlisted %s\n" % COPY, ""))
        self.assertEqual(self.sync(repo), self.closing(repo))
        self.assertFalse(os.path.lexists(at))
        self.assertEqual((repo / "scripts/vendored.sha256").read_text(), self.manifest(False))
        self.assertEqual(self.sync("--check", repo), self.clean(repo))


if __name__ == "__main__":
    unittest.main()
