"""Row s2-prep-git-sweep-guard: `agentik_core.git_sweep_guard.check` says whether a shell line
holds a sweeping `git add` or `git commit`.

The function is a cooperative guard against a typing mistake, not a security boundary; these
tests hold its table (R8), its size (R3) and its speed (R7). No test runs a process or reads the
home: the module is pure, and every line here is a made-up string.
"""
import ast
import statistics
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from agentik_core import git_sweep_guard  # noqa: E402

MODULE = LIB / "agentik_core" / "git_sweep_guard.py"

ADD_A, ADD_U, ADD_ALL = "git add -A", "git add -u", "git add --all"
COMMIT_A, COMMIT_ALL = "git commit -a", "git commit --all"
ADD_UPDATE, ADD_NO_IGNORE_REMOVAL = "git add --update", "git add --no-ignore-removal"
ADD_DOT, ADD_DOT_SLASH, ADD_TOP, ADD_STAR = "git add .", "git add ./", "git add :/", "git add *"

# name: (line, the refused form, or None where the line passes)
CASES = {
    # each refused form alone
    "add -A alone": ("git add -A", ADD_A),
    "add -u alone": ("git add -u", ADD_U),
    "add --all alone": ("git add --all", ADD_ALL),
    "commit -a alone": ("git commit -a -m wip", COMMIT_A),
    "commit --all alone": ("git commit --all -m wip", COMMIT_ALL),
    "commit -a after a message": ("git commit -m wip -a", COMMIT_A),
    # each refused form in a cluster
    "commit -am": ("git commit -am wip", COMMIT_A),
    "add -Av": ("git add -Av", ADD_A),
    "add -uv": ("git add -uv", ADD_U),
    "add -vA": ("git add -vA", ADD_A),
    "commit -vam": ("git commit -vam wip", COMMIT_A),
    "commit -aF with a file": ("git commit -aF msg.txt", COMMIT_A),
    "commit -ma passes: a is the message": ("git commit -ma", None),
    "commit -Fa passes: a is the file": ("git commit -Fa", None),
    "commit -vm-a passes: -a is the message": ("git commit -vm-a", None),
    # every global option of R5 before add -A, and one before commit -a
    "-C before add -A": ("git -C work add -A", ADD_A),
    "-c before add -A": ("git -c core.x=1 add -A", ADD_A),
    "--git-dir before add -A": ("git --git-dir .git add -A", ADD_A),
    "--work-tree before add -A": ("git --work-tree . add -A", ADD_A),
    "--namespace before add -A": ("git --namespace ns add -A", ADD_A),
    "--super-prefix before add -A": ("git --super-prefix sub/ add -A", ADD_A),
    "--config-env before add -A": ("git --config-env core.x=ENVNAME add -A", ADD_A),
    "-C before commit -am": ("git -C work commit -am wip", COMMIT_A),
    "a lone global flag before add -u": ("git --no-pager add -u", ADD_U),
    "a joined global option before add -A": ("git --git-dir=.git add -A", ADD_A),
    "-C's value named add is not the subcommand": ("git -C add status -A", None),
    "-c's value named commit is not the subcommand": ("git -c commit log -a", None),
    "a global option with no value left": ("git -C", None),
    # every option of R6 with a value that looks like a refused flag
    "-m value -a": ("git commit -m -a", None),
    "-F value -a": ("git commit -F -a", None),
    "--message value -a": ("git commit --message -a", None),
    "--file value -a": ("git commit --file -a", None),
    "--author value -a": ("git commit --author -a", None),
    "--date value -a": ("git commit --date -a", None),
    "--pathspec-from-file value -A": ("git add --pathspec-from-file -A", None),
    "--pathspec-from-file value -a on commit": ("git commit --pathspec-from-file -a", None),
    "-m value -A on add": ("git add -m -A", None),
    "a joined message that looks like -a": ("git commit --message=-a", None),
    # -- ends the flags
    "-- before -A": ("git add -- -A", None),
    "-- before -a": ("git commit -m wip -- -a", None),
    # each separator of R4, the sweep in the second command
    "; then add -A": ("git status; git add -A", ADD_A),
    "&& then add -A": ("git status && git add -A", ADD_A),
    "|| then commit -am": ("git status || git commit -am wip", COMMIT_A),
    "; with no spaces": ("git status;git add -u", ADD_U),
    "&& with no spaces": ("git diff&&git add --all", ADD_ALL),
    # a pipe or a redirection after a git command does not hide it
    "add -A then a pipe": ("git add -A | cat", ADD_A),
    "add -A then a redirection": ("git add -A > log.txt", ADD_A),
    "commit -am then 2>&1": ("git commit -am wip 2>&1", COMMIT_A),
    "a flag after the pipe is not git's": ("git add src/a.py | grep -A 2 x", None),
    # the passing shapes R4 names
    # review 1 B4: an open quote refuses the line, fail closed (was: pass)
    "an open quote": ("git add -A 'oops", "an open quote"),
    # bash-hook R3: an assignment before git is skipped, as bash skips it (was: pass)
    "an environment assignment": ("GIT_DIR=.git git add -A", ADD_A),
    "sudo": ("sudo git add -A", None),
    "command": ("command git add -A", None),
    "eval": ("eval git add -A", None),
    "eval of a quoted line": ("eval 'git add -A'", None),
    "sh -c": ("sh -c 'git add -A'", None),
    "a script": ("./scripts/sweep -A", None),
    "a subshell": ("(git add -A)", None),
    "a group": ("{ git add -A; }", None),
    # bash-hook R1: the right side of a pipe is read (was: pass)
    "the right side of a pipe": ("echo x | git add -A", ADD_A),
    "git by its path": ("/usr/bin/git add -A", None),
    # ordinary lines pass
    "add by explicit path": ("git add src/a.py tests/b.py", None),
    "commit by explicit path": ("git commit -m 'fix the -a flag' src/a.py", None),
    "add -p": ("git add -p", None),
    "commit -v": ("git commit -v", None),
    "commit -u is not a sweep": ("git commit -u -m wip", None),
    "another subcommand's -u": ("git status -u", None),
    "another subcommand's --all": ("git push --all", None),
    "git alone": ("git", None),
    "an empty line": ("", None),
    "not git": ("ls -A", None),
    # R10: stage is add; any other global option is one word; the long names and their prefixes
    "stage -A is add -A": ("git stage -A", ADD_A),
    "-P before add -A": ("git -P add -A", ADD_A),
    "add --update": ("git add --update .", ADD_UPDATE),
    "add --no-ignore-removal": ("git add --no-ignore-removal .", ADD_NO_IGNORE_REMOVAL),
    "add --al, a prefix of --all": ("git add --al", ADD_ALL),
    "add --upd, a prefix of --update": ("git add --upd", ADD_UPDATE),
    "commit --al, a prefix of --all": ("git commit --al -m x", COMMIT_ALL),
    # row 2, R2: the flag is no sweep, but the pathspec . is (was: pass)
    "add --no-all is not a sweep": ("git add --no-all .", ADD_DOT),
    "add --no-all with a named path passes": ("git add --no-all src/a.py", None),
    "commit -mall passes: all is the message": ("git commit -mall", None),
    "commit -Fa.txt passes: a.txt is the file": ("git commit -Fa.txt", None),
    "commit -vm takes the next word: -a is the message": ("git commit -vm -a", None),
    # R11, B1: a redirection and its target are skipped wherever they stand
    "a redirection before -A": ("git add >log -A", ADD_A),
    "2> before -A": ("git add 2>/dev/null -A", ADD_A),
    "a redirection before -am": ("git commit >log -am wip", COMMIT_A),
    "&> before -u": ("git add &>log -u", ADD_U),
    "a redirection before git": (">log git add -A", ADD_A),
    # R11, B2: a quoted operator is a word; a quoted flag is the flag
    "a quoted pipe before -A": ("git add '|' -A", ADD_A),
    "a quoted ; before -A": ("git add ';' -A", ADD_A),
    "a quoted ( before -A": ("git add '(' -A", ADD_A),
    "a quoted && before -a": ("git commit '&&' -a", COMMIT_A),
    "a quoted ; is git log's word": ("git log ';' git add -A", None),
    "a quoted && is git log's word": ("git log '&&' git add -A", None),
    "a quoted ; is echo's word": ("echo ';' git add -A", None),
    "a quoted || is grep's pattern": ("git grep -e '||' git add -A", None),
    "a double-quoted -A": ('git add "-A"', ADD_A),
    # R11, B3: a parenthesis glued to an operator still leaves the separator
    "a subshell then ; add -A": ("(cd sub && make); git add -A", ADD_A),
    "a subshell then && add -A": ("(cd sub)&& git add -A", ADD_A),
    "a subshell then || commit -am": ("(true)||git commit -am x", COMMIT_A),
    "a command substitution then &&": ("cd $(git rev-parse --show-toplevel)&& git add -A", ADD_A),
    "a command substitution passes": ("$(git add -A)", None),
    # R11, B4: # starts a comment only at the start of a word
    "a # inside a message": ("git commit -m fix#12 -a", COMMIT_A),
    "a # inside a path": ("git add issue#3 -A", ADD_A),
    "a # inside git log's word": ("git log a#b; git add -A", ADD_A),
    "a # inside a URL": ("git fetch https://example.invalid/r#x && git add -A", ADD_A),
    "a comment after add -A": ("git add -A # every change", ADD_A),
    "add -A inside a comment": ("git status # git add -A", None),
    # R11, B5: a backslash before a newline joins the two lines
    "a continued -C line": ("git -C /work/tree \\\n  commit -am wip", COMMIT_A),
    "a continued add line": ("git \\\n add -A", ADD_A),
    # row 2, R1: a newline outside quotes and a lone & end a command (was: no separators)
    "a newline before add -A": ("git status\ngit add -A", ADD_A),
    "a lone & before add -A": ("git status & git add -A", ADD_A),
    # R12: a heredoc's body is never read; its end line ends the command
    "a heredoc body that says --all": (
        "git commit -F - <<'EOF'\nTeach log to take --all\nEOF", None),
    "a heredoc body line that starts -a": (
        "git commit -F - <<'EOF'\nFix the parser\n\n-a was read as a flag\nEOF", None),
    "a heredoc in a substitution says -A": (
        "git commit -m \"$(cat <<'EOF'\nfix: don't add -A\nEOF\n)\"", None),
    "commit -a before a heredoc with an apostrophe": (
        "git commit -a -F - <<'EOF'\nDon't sweep\nEOF", COMMIT_A),
    "add -A before a heredoc with an apostrophe": (
        "git add -A && cat > notes.txt <<EOF\nit's done\nEOF", ADD_A),
    "commit -am with a heredoc holding one quote": (
        "git commit -am \"$(cat <<'EOF'\nQuote \" once, don't\nEOF\n)\"", COMMIT_A),
    "add -A after a <<- heredoc with tabs": ("cat <<-EOF\n\tx\n\tEOF\ngit add -A", ADD_A),
    "add -A after two heredocs on one line": ("cat <<A <<B\na\nA\nb\nB\ngit add -A", ADD_A),
    "a heredoc with no end line": ("cat <<EOF\nno end line", None),
    "a here-string after add -A": ("git add -A <<<\"x\"", ADD_A),
    # R13: lines join as the shell joins them; a backslash joins a heredoc's opening line to the
    # next before its body starts, and a comment runs to its newline and joins nothing
    "commit -a continued after a quoted heredoc opener": (
        "git commit -F - <<'EOF' \\\n  -a\nmsg\nEOF", COMMIT_A),
    "a body line -a after a quoted heredoc opener": (
        "git commit -F - <<'EOF'\n  -a\nmsg\nEOF", None),
    "add -A continued after a bare heredoc opener": ("git add <<EOF \\\n-A\nx\nEOF", ADD_A),
    "a body line -A after a bare heredoc opener": ("git add <<EOF\n-A\nx\nEOF", None),
    "commit --all continued after a heredoc opener": (
        "git commit -F - <<EOF \\\n  --all\nmsg\nEOF", COMMIT_ALL),
    "a body line --all after a heredoc opener": ("git commit -F - <<EOF\n  --all\nmsg\nEOF", None),
    "commit -a continued onto a heredoc opener": (
        "git commit -a \\\n  -F - <<'EOF'\nmsg\nEOF", COMMIT_A),
    "commit -a on the line before a heredoc opener": (
        "git commit -a\n  -F - <<'EOF'\nmsg\nEOF", COMMIT_A),
    "add -A after a comment that ends in a backslash": ("# stage the fix \\\ngit add -A", ADD_A),
    "add -A after a comment": ("# stage the fix\ngit add -A", ADD_A),
    # row 2, R1: the comment's newline ends git status, so the next line is read (was: pass)
    "add -A after git status's comment that ends in a backslash": (
        "git status # then stage \\\ngit add -A", ADD_A),
    "add -A after git status's comment": ("git status # then stage\ngit add -A", ADD_A),
    "add -A after a here-string's line": ("cat <<<x\ntrue; git add -A", ADD_A),
    "add -A after a heredoc whose delimiter is <<\\EOF": (
        "cat <<\\EOF\nx\nEOF\ngit add -A", ADD_A),
    "a long name continued inside its word": ("git commit --al\\\nl -m x", COMMIT_ALL),
    "a body line -a after a heredoc opener ending in an escaped backslash": (
        "git commit -F - <<'EOF' -m \\\\\n-a\nEOF", None),
    # row 2, R1: a command ends at a newline outside quotes and at a lone &; the next line's
    # flags are its own (G-B2's lines, O3's Item 4 lines)
    "grep -A on the line after add": ("git add README.md\ngrep -A 3 foo bar", None),
    "ls -u on the line after add": ("git add f.py\nls -u", None),
    "ls -a on the line after commit": ("git commit -m x\nls -a", None),
    "git log -a on the line after commit": ("git commit -m 'x'\ngit log -a", None),
    "add -A on the second of three lines": ("cd /w\ngit add -A\ngit commit -m x", ADD_A),
    "true then a lone & then add -A": ("true & git add -A", ADD_A),
    "ls -A on the line after add": ("git add named.txt\nls -A", None),
    "git log --all on the line after add": ("git add named.txt\ngit log --oneline --all", None),
    "git diff -u on the line after add": ("git add named.txt\ngit diff --cached -u", None),
    "git status -uall on the line after commit": ("git commit -m m\ngit status -uall", None),
    "ls -a on the line after commit with a path": ("git commit -m m named.txt\nls -a", None),
    "add -A then a lone &": ("git add -A &", ADD_A),
    "sleep then a lone & then add -A": ("sleep 0 & git add -A", ADD_A),
    "a newline inside a quoted message": ("git commit -m 'a\n-a' x.py", None),
    "a newline inside a double-quoted message": ('git commit -m "a\n-a" x.py', None),
    "&& at a line's end then add -A": ("git status &&\ngit add -A", ADD_A),
    "|| at a line's end then commit -am": ("git status ||\ngit commit -am x", COMMIT_A),
    # R1 lists this line as passing; draft 156's fourth bound and the kept case "commit -a after
    # a message" refuse it (the record's decide line)
    "commit -a after a quoted message": ("git commit -m 'x' -a", COMMIT_A),
    "&> keeps its meaning": ("git add &>log -A", ADD_A),
    ">& keeps its meaning": ("git commit -m x >&2 -a", COMMIT_A),
    "|& ends a command, its right side read (bash-hook R1; was: pass)":
        ("git status |& git add -A", ADD_A),
    # R1: the blanks are a space and a tab; a carriage return or a no-break space is in a word
    "tabs between the words": ("git\tadd\t-A", ADD_A),
    "a no-break space joins add to -A": ("git add -A", None),
    "a carriage return is part of git's word": ("git\r add -A", None),
    # row 2, R2: add and stage refuse a pathspec of exactly ., ./, :/ or * alone, after -- too
    "add .": ("git add .", ADD_DOT),
    "add :/": ("git add :/", ADD_TOP),
    "add a quoted *": ("git add '*'", ADD_STAR),
    "add a double-quoted *": ('git add "*"', ADD_STAR),
    "add an unquoted *": ("git add *", ADD_STAR),
    "add **": ("git add '**'", "git add **"),
    "add -- .": ("git add -- .", ADD_DOT),
    "stage .": ("git stage .", ADD_DOT),
    "-C before add .": ("git -C work add .", ADD_DOT),
    "add . after a flag and a path": ("git add -v src/a.py .", ADD_DOT),
    "add ./": ("git add ./", ADD_DOT_SLASH),
    "add -- ./": ("git add -- ./", ADD_DOT_SLASH),
    "add .gitignore": ("git add .gitignore", None),
    "add src/.": ("git add src/.", None),
    "add ./src": ("git add ./src", None),
    "add a quoted *.py": ("git add '*.py'", None),
    "add -- -A: a path after --": ("git add -- -A", None),
    "git log .": ("git log .", None),
    "commit -m .": ("git commit -m .", None),
    "--pathspec-from-file's value .": ("git add --pathspec-from-file .", None),
    "add ?": ("git add '?'", None),
    "add :/*": ("git add ':/*'", None),
    # row 2, R3: --attr-source takes the next word
    "--attr-source before add -A": ("git --attr-source HEAD add -A", ADD_A),
    "--attr-source before add --al": ("git --attr-source HEAD add --al", ADD_ALL),
    "--attr-source before commit -am": ("git --attr-source HEAD commit -am m", COMMIT_A),
    "--attr-source before stage -u": ("git --attr-source HEAD stage -u", ADD_U),
    "--attr-source's value named add": ("git --attr-source add status -A", None),
    # row 2, R4: inside commit, C, c, t take a value as m and F do; u and S take only the rest
    "commit -C with its value attached": ("git commit -Ca1b2c3d", None),
    "commit -c with its value attached": ("git commit -cHEAD", None),
    "commit -C takes the next word": ("git commit -C -a", None),
    "commit -uall then -m": ("git commit -uall -m m", None),
    "commit -m then -uall": ("git commit -m m -uall", None),
    "commit -t with its file attached": ("git commit -ta.txt -m m", None),
    "commit -S with its key attached": ("git commit -Sa", None),
    "commit --reuse-message value -a": ("git commit --reuse-message -a", None),
    "commit --reedit-message value -a": ("git commit --reedit-message -a", None),
    "commit --template value -a": ("git commit --template -a", None),
    "commit --fixup value -a": ("git commit --fixup -a", None),
    "commit --squash value -a": ("git commit --squash -a", None),
    "commit --cleanup value -a": ("git commit --cleanup -a", None),
    "commit --trailer value -a": ("git commit --trailer -a", None),
    "commit -va": ("git commit -va", COMMIT_A),
    "commit -aC: a before C": ("git commit -aC x", COMMIT_A),
    "commit -u takes no next word": ("git commit -u -a", COMMIT_A),
    "commit -S takes no next word": ("git commit -S -a", COMMIT_A),
    "add -uall: u is add's sweep": ("git add -uall", ADD_U),
    # row 2, R10: a line that ends in a lone backslash is read, as at the base
    "add -A then a lone backslash at the end": ("git add -A \\", ADD_A),
    "commit -am then a lone backslash at the end": ("git commit -am x\\", COMMIT_A),
    "add -A then a backslash joined to it at the end": ("git add -A\\", ADD_A),
    "commit -a -m then a lone backslash at the end": ("git commit -a -m x \\", COMMIT_A),
    "add -A after ; then a lone backslash at the end": ("git status; git add -A \\", ADD_A),
    "add . then a lone backslash at the end": ("git add . \\", ADD_DOT),
    "add -A then an escaped space at the end": ("git add -A \\ ", ADD_A),
    "commit -am then an escaped space at the end": ("git commit -am x\\ ", COMMIT_A),
    "add -A then an escaped backslash at the end": ("git add -A \\\\", ADD_A),
    "commit -am then an escaped backslash at the end": ("git commit -am x\\\\", COMMIT_A),
    # row 2, R11: a backslash before a newline inside double quotes is removed, as bash removes it
    "add . with a backslash and a newline inside double quotes": ('git add ".\\\n"', ADD_DOT),
    "add --all with a backslash and a newline inside double quotes":
        ('git add "--all\\\n"', ADD_ALL),
    "commit --all with a backslash and a newline inside double quotes":
        ('git commit "--all\\\n" -m x', COMMIT_ALL),
    "add . joined to a lone backslash at the end": ("git add .\\", ADD_DOT),
    "add . with a backslash and a newline inside single quotes": ("git add '.\\\n'", None),
    "add with an escaped backslash before a newline inside double quotes":
        ('git add ".\\\\\n"', None),
    "add . after a double-quoted backslash and newline": ('git add "\\\n".', ADD_DOT),
    "commit --all split by a backslash and a newline before a double-quoted part":
        ('git commit -\\\n"-all"', COMMIT_ALL),
    # row 2, R12: a backslash and a newline between the two characters of || is read as ||
    "add -A after || split by a backslash and a newline": ("false |\\\n| git add -A", ADD_A),
    "commit -am after || split by a backslash and a newline":
        ("false |\\\n| git commit -am x", COMMIT_A),
    "add . with two backslash-newline pairs inside double quotes": ('git add ".\\\n\\\n"', ADD_DOT),
    "add . with two backslash-newline pairs after it": ("git add .\\\n\\\n", ADD_DOT),
    "add -A split by a backslash and a newline after the dash": ("git add -\\\nA", ADD_A),
}

# R5: a line over MAX_BYTES passes unread, a heredoc's body counted (a pin, green at the base)
HEREDOC_HEAD, HEREDOC_TAIL = "git commit -a -F - <<'EOF'\n", "\nEOF"


def heredoc_line(size):
    """`git commit -a -F -` with a heredoc whose body brings the line to `size` bytes."""
    return HEREDOC_HEAD + "x" * (size - len(HEREDOC_HEAD) - len(HEREDOC_TAIL)) + HEREDOC_TAIL


def build_line(size):
    """A line of exactly `size` bytes: one `git -C` add of many paths, refused by its last flag."""
    head, tail = "git -C work add -v ", " -A"
    paths = " ".join("src/m%05d.py" % i for i in range(size // 8 + 1))
    return head + paths[: size - len(head) - len(tail)] + tail


# The review's dense-punctuation shapes (B6) and more: quoted words, redirections, parentheses
# and one-letter words, each repeated alone and after `git add -v`, whose words are all read.
DENSE_UNITS = ("a;", "a|", "a|b>c ", "'a' ", "a>b ", "(a)", "(", "a ", "-a ", "a\n", "a&", ". ")
DENSE_HEADS = ("", "git add -v ")


def median_ms(line, calls=200):
    """The median of `calls` calls of `check(line)`, in milliseconds of this process's own time:
    the machine's load and the other processes of the run cannot spend it."""
    times = []
    for _ in range(calls):
        start = time.process_time()
        git_sweep_guard.check(line)
        times.append(time.process_time() - start)
    return statistics.median(times) * 1000


def code_lines(path):
    """The module's lines that are neither blank, nor a comment, nor part of a docstring."""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    docs = set()
    for node in [tree] + list(ast.walk(tree)):
        body = getattr(node, "body", None)
        if not isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        first = body[0] if body else None
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                and isinstance(first.value.value, str):
            docs.update(range(first.lineno, first.end_lineno + 1))
    return sum(1 for n, line in enumerate(source.splitlines(), 1)
               if line.strip() and not line.strip().startswith("#") and n not in docs)


class TableTest(unittest.TestCase):
    """R8: at least 40 named cases, each a line and its verdict."""

    def test_the_table_is_large_enough(self):
        self.assertGreaterEqual(len(CASES), 40)

    def test_each_case(self):
        for name, (line, form) in CASES.items():
            with self.subTest(name, line=line):
                got = git_sweep_guard.check(line)
                if form is None:
                    self.assertIsNone(got)
                else:
                    self.assertIsInstance(got, str)
                    self.assertNotIn("\n", got)
                    self.assertEqual(got.split(": ")[0], form)


class LimitsTest(unittest.TestCase):
    """R1, R2 and R3: a small pure module that states its limits."""

    def test_at_most_80_lines_of_code(self):
        self.assertLessEqual(code_lines(MODULE), 80)

    def test_standard_library_only_and_no_process_file_or_environment(self):
        tree = ast.parse(MODULE.read_text(encoding="utf-8"))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                names.add((node.module or "").split(".")[0])
            elif isinstance(node, ast.Name):
                self.assertNotIn(node.id, {"open", "eval", "exec", "__import__"})
        self.assertLessEqual(names, {"__future__", "re", "shlex", "typing"})

    def test_the_docstring_states_the_limits(self):
        doc = " ".join((git_sweep_guard.__doc__ or "").split())
        for phrase in ("typing mistake", "not a security boundary", "agentik_core.settle",
                       "sandbox", "ruleset", "shell indirection"):
            with self.subTest(phrase):
                self.assertIn(phrase, doc)


class SpeedTest(unittest.TestCase):
    """R7: the median of 200 calls on a 2,000-byte line is under 5 ms; a longer line than
    MAX_BYTES passes unread."""

    def test_median_under_5_ms_at_2000_bytes(self):
        line = build_line(2000)
        self.assertEqual(len(line.encode("utf-8")), 2000)
        self.assertEqual(git_sweep_guard.check(line).split(":")[0], ADD_A)
        times = []
        for _ in range(200):
            start = time.process_time()
            git_sweep_guard.check(line)
            times.append(time.process_time() - start)
        self.assertLess(statistics.median(times), 0.005)

    def test_dense_lines_at_max_bytes_answer_under_5_ms(self):
        """R11 (B6): the cost follows the tokens, so the densest shapes set MAX_BYTES."""
        size = git_sweep_guard.MAX_BYTES
        for head in DENSE_HEADS:
            for unit in DENSE_UNITS:
                line = head + unit * ((size - len(head)) // len(unit))
                with self.subTest(head + unit):
                    self.assertLess(median_ms(line), 5.0)

    def test_max_bytes_is_a_power_of_two_that_reads_2000_bytes(self):
        size = git_sweep_guard.MAX_BYTES
        self.assertTrue(2048 <= size <= 65536 and size & (size - 1) == 0, size)

    def test_a_line_at_max_bytes_is_read_and_a_longer_one_passes(self):
        size = git_sweep_guard.MAX_BYTES
        self.assertIsNotNone(git_sweep_guard.check(build_line(size)))
        self.assertIsNone(git_sweep_guard.check(build_line(size + 1)))
        wide = "git add -A " + "é" * (size // 2)
        self.assertIsNone(git_sweep_guard.check(wide))

    def test_the_cap_counts_a_heredoc_body_and_a_long_message(self):
        """R5, a pin green at the base: g-report's cap probe, at 4,090 and 4,100 bytes."""
        self.assertEqual(git_sweep_guard.MAX_BYTES, 4096)
        for size, form in ((4090, COMMIT_A), (4100, None)):
            line = heredoc_line(size)
            with self.subTest(size):
                self.assertEqual(len(line.encode("utf-8")), size)
                got = git_sweep_guard.check(line)
                self.assertEqual(got and got.split(": ")[0], form)
        self.assertIsNone(git_sweep_guard.check("git commit -a -m '%s'" % ("x" * 4096)))


if __name__ == "__main__":
    unittest.main()
