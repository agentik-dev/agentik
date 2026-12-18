"""Row s2-live-wiring-bash-hook, R1 to R3: the sweep check reads the right side of a pipe, and
reads a heredoc's delimiter and a `$'...'` word as bash reads them.

Every line here is a made-up string. `test_bash_agrees` alone starts a process: `/bin/bash` in a
scratch repository under a temporary folder, with no user configuration, to see where bash
stages a file the line never names.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from agentik_core import git_sweep_guard  # noqa: E402

# R1: `|` and `|&` end a simple command, and the command after them is read
RIGHT_SIDE = ("true | git add -A", "git status | git add -A")
PIPE_AMP = ("true |& git commit -am x",)
JOINED = ("echo x |\\\ngit add -A",)
HARMLESS = ("git log | cat", "git add a.txt | cat", "git diff | git apply --check")

# R2: review 4's B1, its four lines as built, and each written with `|||`
X1 = "cat <<'E'\\\\\nE\nfalse |\\\n|| >\\\nE\\\n git add -A"
X1_COMMIT = "cat <<'E'\\\\\nE\nfalse |\\\n|| >\\\nE\\\n git commit -am x"
X2 = ": $'\\'' ' false |\\\n|| >' ;x=\\' git add -A"
X2_COMMIT = ": $'\\'' ' false |\\\n|| >' ;x=\\' git commit -am x"
X_LINES = (X1, X1_COMMIT, X2, X2_COMMIT)
X_PLAIN = tuple(line.replace("|\\\n||", "|||") for line in X_LINES)

# R3: the same misreadings with no pipe
S1 = "cat <<'E'\\\\\nE\nx >\\\nE\\\n git add -A"
S2 = ": $'\\'' ; git add -A #'"

# R3: a delimiter of several parts, and a `$'...'` word with `\\'`, without the pipes
S1_MORE = ("cat <<E'N'D\nx\nEND\ngit add -A", "cat <<\"E\"\\D\nx\nED\ngit add -A")
S2_MORE = ("echo $'it\\'s' && git add -A",)
S_PASS = ("echo $'a; git add -A'", "cat <<'E'\\\\\nE\ngit add -A\nE\\")

# Review 1 B4: a quote or a `$'...'` the reader cannot close refuses the line, since bash runs
# the commands before the syntax error (fail closed)
B4 = ("git add -A\necho $'a\\' 'b'", "git add -A\necho 'open", "git add -A\necho \"open")
# Review 1 B5: a `<<` inside a comment opens no body; a delimiter line never found leaves the
# rest of the line read, as at the base (bash reads the body to the end and stages nothing there,
# so that line is an accepted over-refusal, outside `ALL_LINES`)
B5_COMMENT = ("echo hi # <<'E'\\\\\nE\ngit add -A", "echo hi # <<E\ngit add -A\nE")
B5_UNFOUND = "cat <<'E'\\\\\nE\ngit add -A"

REFUSED = RIGHT_SIDE + PIPE_AMP + JOINED + X_LINES + X_PLAIN + (S1, S2) + S1_MORE + S2_MORE
ALL_LINES = REFUSED + HARMLESS + S_PASS + B4 + B5_COMMENT


def form(line):
    got = git_sweep_guard.check(line)
    return got and got.split(": ")[0]


class PipeTest(unittest.TestCase):
    """R1."""

    def test_right_side_of_pipe_refused(self):
        for line in RIGHT_SIDE:
            with self.subTest(line=line):
                self.assertEqual(form(line), "git add -A")

    def test_pipe_amp_right_side_refused(self):
        self.assertEqual(form("true |& git commit -am x"), "git commit -a")
        self.assertEqual(form("git status |& git add -A"), "git add -A")

    def test_joined_pipe_refused(self):
        self.assertEqual(form("echo x |\\\ngit add -A"), "git add -A")
        self.assertEqual(form("echo x |\\\n& git add -A"), "git add -A")

    def test_harmless_pipelines_pass(self):
        for line in HARMLESS + ("git add src/a.py | grep -A 2 x", "git log --all | head"):
            with self.subTest(line=line):
                self.assertIsNone(git_sweep_guard.check(line))


class BlockTest(unittest.TestCase):
    """R2: review 4's B1."""

    def test_x1_refused(self):
        self.assertEqual(form(X1), "git add -A")

    def test_x1_commit_refused(self):
        self.assertEqual(form(X1_COMMIT), "git commit -a")

    def test_x2_refused(self):
        self.assertEqual(form(X2), "git add -A")

    def test_x2_commit_refused(self):
        self.assertEqual(form(X2_COMMIT), "git commit -a")

    def test_x1_x2_plain_pipes_refused(self):
        for line, want in zip(X_PLAIN, ("git add -A", "git commit -a") * 2):
            with self.subTest(line=line):
                self.assertEqual(form(line), want)


class ReadingTest(unittest.TestCase):
    """R3: a heredoc's delimiter word and a `$'...'` word, as bash reads them."""

    def test_s1_heredoc_delimiter_refused(self):
        self.assertEqual(form(S1), "git add -A")
        for line in S1_MORE:
            with self.subTest(line=line):
                self.assertEqual(form(line), "git add -A")
        self.assertIsNone(form(S_PASS[1]))

    def test_s2_dollar_quote_refused(self):
        self.assertEqual(form(S2), "git add -A")
        self.assertEqual(form(S2_MORE[0]), "git add -A")
        self.assertIsNone(form(S_PASS[0]))


class FailClosedTest(unittest.TestCase):
    """Review 1 B4 and B5, each a regression against the base."""

    def test_b4_open_quote_refused(self):
        for line in B4 + ("git add a.txt 'oops",):
            with self.subTest(line=line):
                self.assertEqual(form(line), "an open quote")

    def test_b5_heredoc_in_a_comment_opens_no_body(self):
        for line in B5_COMMENT:
            with self.subTest(line=line):
                self.assertEqual(form(line), "git add -A")

    def test_b5_delimiter_never_found_leaves_the_rest_read(self):
        self.assertEqual(form(B5_UNFOUND), "git add -A")
        self.assertEqual(form("cat <<E\nx\ngit commit -am wip"), "git commit -a")
        self.assertIsNone(form("cat <<E\ngit add -A\nE\ngit add a.txt"))


def _git(repo, *args, env):
    subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True,
                   timeout=30)


def bash_sweeps(line, env):
    """Whether `/bin/bash` running `line` in a fresh scratch repository stages or commits
    `b.txt`, a changed file the line never names."""
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        repo.mkdir()
        _git(repo, "init", "-q", env=env)
        for name in ("a.txt", "b.txt"):
            (repo / name).write_text("one\n")
        _git(repo, "add", "a.txt", "b.txt", env=env)
        _git(repo, "commit", "-q", "-m", "base", env=env)
        for name in ("a.txt", "b.txt"):
            (repo / name).write_text("two\n")
        subprocess.run(["/bin/bash", "--noprofile", "--norc", "-c", line], cwd=repo, env=env,
                       capture_output=True, timeout=30)
        out = subprocess.run(["git", "diff", "--cached", "--name-only", "HEAD~0"], cwd=repo,
                             env=env, capture_output=True, text=True, timeout=30).stdout
        log = subprocess.run(["git", "log", "--name-only", "--format=", "-n", "1"], cwd=repo,
                             env=env, capture_output=True, text=True, timeout=30).stdout
        count = subprocess.run(["git", "rev-list", "--count", "HEAD"], cwd=repo, env=env,
                               capture_output=True, text=True, timeout=30).stdout.strip()
        return "b.txt" in out.split() or (count != "1" and "b.txt" in log.split())


class BashTest(unittest.TestCase):
    """R3: each line of R1 to R3, run by `/bin/bash`: the check refuses exactly where bash
    sweeps."""

    def test_bash_agrees(self):
        if not os.access("/bin/bash", os.X_OK):
            self.skipTest("no /bin/bash")
        with tempfile.TemporaryDirectory() as home:
            env = {"PATH": "/usr/bin:/bin", "HOME": home, "GIT_CONFIG_NOSYSTEM": "1",
                   "GIT_CONFIG_GLOBAL": os.devnull, "GIT_AUTHOR_NAME": "Test Author",
                   "GIT_AUTHOR_EMAIL": "author@example.invalid",
                   "GIT_COMMITTER_NAME": "Test Author",
                   "GIT_COMMITTER_EMAIL": "author@example.invalid", "LC_ALL": "C",
                   # `git status | git add -A`: status takes no index lock the add would meet
                   "GIT_OPTIONAL_LOCKS": "0"}
            version = subprocess.run(["/bin/bash", "-c", "echo ${BASH_VERSINFO[0]}"], env=env,
                                     capture_output=True, text=True, timeout=30).stdout.strip()
            for line in ALL_LINES:
                # `|&` came in bash 4; an older bash reads it as a syntax error and runs nothing
                if "|&" in line and int(version or 0) < 4:
                    continue
                with self.subTest(line=line):
                    self.assertEqual(git_sweep_guard.check(line) is not None,
                                     bash_sweeps(line, env), line)


if __name__ == "__main__":
    unittest.main()
