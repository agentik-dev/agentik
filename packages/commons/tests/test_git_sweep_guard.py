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
    "an open quote": ("git add -A 'oops", None),
    "an environment assignment": ("GIT_DIR=.git git add -A", None),
    "sudo": ("sudo git add -A", None),
    "command": ("command git add -A", None),
    "eval": ("eval git add -A", None),
    "eval of a quoted line": ("eval 'git add -A'", None),
    "sh -c": ("sh -c 'git add -A'", None),
    "a script": ("./scripts/sweep -A", None),
    "a subshell": ("(git add -A)", None),
    "a group": ("{ git add -A; }", None),
    "the right side of a pipe": ("echo x | git add -A", None),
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
}


def build_line(size):
    """A line of exactly `size` bytes: one `git -C` add of many paths, refused by its last flag."""
    head, tail = "git -C work add -v ", " -A"
    paths = " ".join("src/m%05d.py" % i for i in range(size // 8 + 1))
    return head + paths[: size - len(head) - len(tail)] + tail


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
                    self.assertEqual(got.split(":")[0], form)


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
        self.assertLessEqual(names, {"__future__", "shlex", "typing"})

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
            start = time.perf_counter()
            git_sweep_guard.check(line)
            times.append(time.perf_counter() - start)
        self.assertLess(statistics.median(times), 0.005)

    def test_max_bytes_is_a_power_of_two_that_reads_2000_bytes(self):
        size = git_sweep_guard.MAX_BYTES
        self.assertTrue(2048 <= size <= 65536 and size & (size - 1) == 0, size)

    def test_a_line_at_max_bytes_is_read_and_a_longer_one_passes(self):
        size = git_sweep_guard.MAX_BYTES
        self.assertIsNotNone(git_sweep_guard.check(build_line(size)))
        self.assertIsNone(git_sweep_guard.check(build_line(size + 1)))
        wide = "git add -A " + "é" * (size // 2)
        self.assertIsNone(git_sweep_guard.check(wide))


if __name__ == "__main__":
    unittest.main()
