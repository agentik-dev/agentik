"""The guard (observer-r1 sections 3.8 and 6, criteria 4 and 5)."""
import ast
import os
import re
import subprocess
import tempfile
import unittest
from unittest import mock

from observer import guard, sources as readers
from tests._timing import scaled

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGE = os.path.join(ROOT, "observer")

# `open(` with a mode that writes: w, a, x or +
WRITE_OPEN = re.compile(r"""open\([^)]*?["'][rbt]*[wax+][rwabxt+]*["']""")
# the tokens of a write or a child, allowed in guard.py alone
GUARD_ONLY = ("subprocess", "os.replace", "os.rename", "os.makedirs", "os.mkdir",
              "os.remove", "os.unlink", "os.fdopen", "tempfile", ".write_text(",
              ".write_bytes(", "shutil.copy", "shutil.move", "shutil.rmtree")
# the tokens of a signal or a shell, allowed nowhere
NOWHERE = ("os.kill", "os.killpg", "import signal", "os.system", "os.popen", "os.exec",
           "os.spawn", "import pty", "shell=True")


def sources():
    """Yield top-level `observer/*.py` modules; vendored `observer/agentik_term/` is exempt."""
    for name in sorted(os.listdir(PACKAGE)):
        if name == "agentik_term":
            continue
        if name.endswith(".py"):
            with open(os.path.join(PACKAGE, name), encoding="utf-8") as fh:
                yield name, fh.read()


class TestSourceGrep(unittest.TestCase):
    def test_subprocess_in_guard_alone(self):
        found = {name for name, text in sources() if "subprocess" in text}
        self.assertEqual(found, {"guard.py"})

    def test_write_open_and_replace_in_guard_alone(self):
        writers = {name for name, text in sources() if WRITE_OPEN.search(text)}
        replacers = {name for name, text in sources() if "os.replace" in text}
        self.assertLessEqual(writers, {"guard.py"})
        self.assertEqual(replacers, {"guard.py"})

    def test_write_and_child_tokens_in_guard_alone(self):
        for token in GUARD_ONLY:
            found = {name for name, text in sources() if token in text}
            self.assertLessEqual(found, {"guard.py"}, token)

    def test_no_signal_no_shell_anywhere(self):
        for token in NOWHERE:
            found = {name for name, text in sources() if token in text}
            self.assertEqual(found, set(), token)

    def test_the_pattern_sees_a_write_mode(self):
        self.assertTrue(WRITE_OPEN.search('open(path, "w")'))
        self.assertTrue(WRITE_OPEN.search("open(path, mode='ab')"))
        self.assertTrue(WRITE_OPEN.search('open(path, "r+")'))
        self.assertFalse(WRITE_OPEN.search('open(path, "rb")'))


# section 3.8: the calls no module but guard.py may make
FORBIDDEN_CALLS = {("os", "system"), ("os", "popen"), ("os", "kill"), ("os", "killpg"), ("os", "open"),
                   ("os", "replace"), ("os", "rename"), ("os", "fdopen")}
FORBIDDEN_MODULES = ("subprocess", "signal", "pty")


def violations(text, name="module.py"):
    """What the AST walk of section 3.8 finds in one module's source."""
    found = []
    tree = ast.parse(text, name)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += ["import %s" % a.name for a in node.names if a.name.split(".")[0] in FORBIDDEN_MODULES]
        elif isinstance(node, ast.ImportFrom):
            module = (node.module or "").split(".")[0]
            if module in FORBIDDEN_MODULES:
                found.append("from %s import" % module)
            for alias in node.names:
                if (module, alias.name) in FORBIDDEN_CALLS or (module == "shutil" and alias.name.startswith("copy")):
                    found.append("from %s import %s" % (module, alias.name))
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute):
                owner = func.value.id if isinstance(func.value, ast.Name) else None
                if (owner, func.attr) in FORBIDDEN_CALLS:
                    found.append("%s.%s()" % (owner, func.attr))
                elif owner == "shutil" and func.attr.startswith("copy"):
                    found.append("shutil.%s()" % func.attr)
                elif func.attr in ("write_text", "write_bytes"):
                    found.append(".%s()" % func.attr)
            if isinstance(func, ast.Name) and func.id == "open" or (
                    isinstance(func, ast.Attribute) and func.attr == "open"
                    and isinstance(func.value, ast.Name) and func.value.id == "io"):
                mode = node.args[1] if len(node.args) > 1 else next(
                    (k.value for k in node.keywords if k.arg == "mode"), None)
                if mode is None:
                    continue
                if not (isinstance(mode, ast.Constant) and isinstance(mode.value, str)):
                    found.append("open() with a mode that is not a literal")
                elif set(mode.value) & set("wax+"):
                    found.append("open(..., %r)" % mode.value)
    return found


class TestAstWalk(unittest.TestCase):
    def test_nothing_outside_guard(self):
        for name, text in sources():
            if name == "guard.py":
                continue
            with self.subTest(module=name):
                self.assertEqual(violations(text, name), [])

    def test_guard_is_the_one_place(self):
        found = violations(dict(sources())["guard.py"])
        self.assertIn("import subprocess", found)
        self.assertIn("os.replace()", found)

    def test_the_walk_sees_each_form(self):
        for text in ("import subprocess", "from subprocess import run", "import os\nos.system('x')",
                     "import os\nos.popen('x')", "import os\nos.kill(1, 9)", "import os\nos.open('p', 1)",
                     "import os\nos.replace('a', 'b')", "import os\nos.rename('a', 'b')",
                     "import shutil\nshutil.copyfile('a', 'b')", "from shutil import copy2",
                     "p.write_text('x')", "p.write_bytes(b'x')", "open('p', 'w')", "open('p', mode='ab')",
                     "open('p', 'x')", "open('p', 'r+')", "open('p', m)", "from os import replace"):
            with self.subTest(text=text):
                self.assertTrue(violations(text), text)
        for text in ("open('p')", "open('p', 'rb')", "open('p', encoding='utf-8')", "os.path.join('a')"):
            with self.subTest(text=text):
                self.assertEqual(violations(text), [], text)


class TestAdmittedForms(unittest.TestCase):
    """Each argv the sources build is one the guard admits (packet ruling 4)."""

    def argv_of(self, call, out=""):
        seen = []

        def run(argv, timeout=guard.TIMEOUT):
            seen.append(guard.check(argv))
            return guard.Result(0, out, "")

        with mock.patch.object(guard, "run", side_effect=run):
            call()
        self.assertEqual(len(seen), 1)
        return seen[0]

    def test_invalid_since_limits_log_to_one_commit(self):
        for value in (False, -1, float("nan"), float("inf"), 1e300, 10 ** 500):
            with self.subTest(value=value):
                argv = self.argv_of(lambda: readers.git_log_since("repo", value))
                self.assertEqual(argv[-2:], ["--max-count=1", "HEAD"])

    def test_git_log_since_format_head(self):
        argv = self.argv_of(lambda: readers.git_log_since("repo", 1792148400.0))
        self.assertEqual(argv, ["git", "-C", "repo", "log", "--format=%h%x09%s%x09%ct",
                                "--since=2026-10-16T11:00:00+00:00", "HEAD"])
        argv = self.argv_of(lambda: readers.git_log_since("repo"))
        self.assertEqual(argv[-2:], ["--max-count=1", "HEAD"])

    def test_git_no_optional_locks_status_porcelain(self):
        argv = self.argv_of(lambda: readers.git_dirty("repo"))
        self.assertEqual(argv, ["git", "-C", "repo", "--no-optional-locks", "status", "--porcelain"])

    def test_git_worktree_list_porcelain(self):
        argv = self.argv_of(lambda: readers.git_worktrees("repo"))
        self.assertEqual(argv, ["git", "-C", "repo", "worktree", "list", "--porcelain"])

    def test_agents_status_json_since(self):
        argv = self.argv_of(lambda: readers.agents_status(30), out='{"agents": []}')
        self.assertEqual(argv, ["agentik-agents", "status", "--json", "--since", "30"])

    def test_ps_listing(self):
        argv = self.argv_of(readers.ps_listing)
        self.assertEqual(argv, ["ps", "-axo", "pid,ppid,etime,command"])

    def test_lsof_cwds(self):
        argv = self.argv_of(lambda: readers.lsof_cwds([701, 702]), out="p701\nfcwd\nn/opt/work/alpha\n")
        self.assertEqual(argv, ["lsof", "-a", "-p", "701,702", "-d", "cwd", "-Fn"])

    def test_harness_refresh_usage(self):
        argv = self.argv_of(lambda: readers.refresh_agy_usage("/tmp/h"), out="{}")
        self.assertEqual(argv, ["agentik-harness", "band", "--refresh", "--json"])


class TestRun(unittest.TestCase):
    REFUSED = (
        ["claude"],
        ["claude", "-p", "hello"],
        ["git", "push"],
        ["git", "status"],
        ["git", "status", "--porcelain"],
        ["git", "--no-optional-locks", "status"],
        ["git", "-c", "core.fsmonitor=x", "--no-optional-locks", "status", "--porcelain"],
        ["git", "worktree", "add", "elsewhere"],
        ["git", "log", "--output=elsewhere"],
        ["git", "log", "-p"],
        ["git", "commit", "-m", "x"],
        ["git"],
        ["agentik-agents", "fanout"],
        ["git", "rev-parse", "--unknown"],
        ["git", "rev-parse", "--show-toplevel", "HEAD"],
        ["agentik-agents"],
        ["agentik-agents", "status"],
        ["agentik-agents", "status", "--json", "--since", "30m"],
        ["agentik-agents", "status", "--json", "--since", "30", "--all"],
        ["agentik-agents", "status", "--since", "30", "--json"],
        ["ps"],
        ["ps", "-axo", "pid,command"],
        ["ps", "-axo", "pid,ppid,etime,command", "-p", "1"],
        ["ps", "pid,ppid,etime,command", "-axo"],
        ["lsof"],
        ["lsof", "-p", "1"],
        ["lsof", "-a", "-p", "0", "-d", "cwd", "-Fn"],
        ["lsof", "-a", "-p", "abc", "-d", "cwd", "-Fn"],
        ["agentik-harness", "respawn"],
        ["agentik-harness", "band"],
        ["agy"],
        ["agy", "-r", "11111111-1111-4111-8111-111111111111"],
        ["tmux", "ls"],
        ["kill", "-9", "1"],
        ["/bin/ps"],
        ["df"],
        ["df", "-h", "/"],
        ["df", "-Pk", "relative"],
        ["/bin/df", "-Pk", "/"],
        "ps -ax",
        [],
    )

    def test_refuses_and_starts_nothing(self):
        with mock.patch.object(guard.subprocess, "run", side_effect=AssertionError("started")):
            for argv in self.REFUSED:
                with self.assertRaises(guard.GuardError, msg=repr(argv)):
                    guard.run(argv)

    def test_allows_the_reads_the_design_names(self):
        for argv in (["ps", "-axo", "pid,ppid,etime,command"],
                     ["git", "-C", "repo", "log", "--since=2026-10-16T11:00", "--format=%h%x09%s", "main"],
                     ["git", "-C", "repo", "--no-optional-locks", "status", "--porcelain"],
                     ["git", "-C", "repo", "worktree", "list", "--porcelain"],
                     ["git", "-C", "repo", "rev-parse", "--show-toplevel"],
                     ["git", "log", "-n", "5", "-3", "main"],
                     ["agentik-agents", "status", "--json", "--since", "30"],
                     ["df", "-Pk", "/Volumes/GoCache"]):
            self.assertEqual(guard.check(argv), argv)

    def test_the_table_holds_exactly_the_forms_sources_runs(self):
        self.assertEqual(sorted(guard.ALLOWED_ARGV),
                         ["agentik-agents", "agentik-harness", "agentik-session", "agentik-spec", "agy", "df", "lsof", "ps"])
        self.assertEqual(guard.ALLOWED_ARGV["agentik-spec"],
                         [["agentik-spec", "status", "--check", "--json", "--repo", guard.DIR],
                          ["agentik-spec", "status", "--json", "--repo", guard.DIR]])
        self.assertEqual(guard.ALLOWED_ARGV["df"], [["df", "-Pk", guard.MOUNT]])
        self.assertEqual(guard.ALLOWED_ARGV["ps"], [readers.PS_ARGV, readers.PS_TTY_ARGV, readers.PS_CPU_ARGV])
        self.assertEqual(guard.ALLOWED_ARGV["agentik-harness"], [readers.HARNESS_REFRESH_ARGV])
        self.assertEqual(guard.ALLOWED_ARGV["agy"], [readers.AGY_USAGE_ARGV])
        self.assertEqual(guard.ALLOWED_ARGV["lsof"],
                         [[readers.LSOF, "-a", "-p", guard.PIDS, "-d", "cwd", "-Fn"]])
        agents = [readers.AGENTS, "status", "--json", "--since", guard.MINUTES]
        self.assertEqual(guard.ALLOWED_ARGV["agentik-agents"], [agents])
        for minutes in ("0", "30", "1440"):
            argv = [readers.AGENTS, "status", "--json", "--since", minutes]
            self.assertEqual(guard.check(argv), argv)
        for pids in ("1", "42,99,1024"):
            argv = ["lsof", "-a", "-p", pids, "-d", "cwd", "-Fn"]
            self.assertEqual(guard.check(argv), argv)
        for bad in ("", "-5", "3.5", "\u0663"):
            with self.assertRaises(guard.GuardError, msg=repr(bad)):
                guard.check([readers.AGENTS, "status", "--json", "--since", bad])
        for bad_pids in ("", "0", "-1", "12,", "12,0", "12,x"):
            with self.assertRaises(guard.GuardError, msg=repr(bad_pids)):
                guard.check(["lsof", "-a", "-p", bad_pids, "-d", "cwd", "-Fn"])

    def test_runs_ps_for_real(self):
        result = guard.run(["ps", "-axo", "pid,ppid,etime,command"])
        self.assertEqual(result.code, 0, result.err)
        self.assertIn("PID", result.out.splitlines()[0])

    def test_runs_git_status_for_real(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = guard.run(["git", "-C", tmp, "--no-optional-locks", "status", "--porcelain"])
        self.assertIsInstance(result, guard.Result)
        self.assertIsInstance(result.code, int)

    def test_git_env_disables_every_program_a_repo_config_names(self):
        # The fix round's aside: log.showSignature and gpg.program can start a program too.
        env = guard.GIT_ENV
        n = int(env["GIT_CONFIG_COUNT"])
        pairs = {env["GIT_CONFIG_KEY_%d" % i]: env["GIT_CONFIG_VALUE_%d" % i] for i in range(n)}
        self.assertEqual(pairs["core.fsmonitor"], "false")
        self.assertEqual(pairs["log.showSignature"], "false")
        self.assertEqual(pairs["gpg.program"], "/usr/bin/false")

    def test_git_status_does_not_run_the_repos_fsmonitor(self):
        # Review F2: a watched repo's core.fsmonitor names a program; status must not start it.
        hermetic = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, hermetic):
            repo, marker, hook = (os.path.join(tmp, n) for n in ("repo", "marker", "hook.sh"))
            subprocess.run(["git", "init", "-q", "--template=", repo], check=True, capture_output=True)
            with open(os.path.join(repo, "a.txt"), "w", encoding="utf-8") as fh:
                fh.write("a\n")
            subprocess.run(["git", "-C", repo, "add", "a.txt"], check=True, capture_output=True)
            with open(hook, "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\n/usr/bin/touch '%s'\n" % marker)
            os.chmod(hook, 0o755)
            with open(os.path.join(repo, ".git", "config"), "a", encoding="utf-8") as fh:
                fh.write("[core]\n\tfsmonitor = %s\n" % hook)
            argv = ["git", "-C", repo, "--no-optional-locks", "status", "--porcelain"]
            subprocess.run(argv, capture_output=True, timeout=scaled(30))
            self.assertTrue(os.path.exists(marker), "the hook did not run without the guard; the test proves nothing")
            os.unlink(marker)
            result = guard.run(argv)
            self.assertEqual(result.code, 0, result.err)
            self.assertFalse(os.path.exists(marker), "guard.run started the repo's core.fsmonitor")

    def test_a_missing_program_is_127(self):
        with mock.patch.dict(os.environ, {"PATH": tempfile.gettempdir()}):
            result = guard.run(["agentik-agents", "status", "--json", "--since", "30"])
        self.assertEqual(result.code, 127)


class TestWrite(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = os.path.join(self.tmp.name, "state")
        self.outside = os.path.join(self.tmp.name, "outside")
        os.makedirs(self.state)
        os.makedirs(self.outside)
        env = mock.patch.dict(os.environ, {"AGENTIK_OBSERVER_STATE": self.state})
        env.start()
        self.addCleanup(env.stop)

    def test_refuses_a_path_outside_the_root(self):
        for path in (os.path.join(self.outside, "x.json"),
                     os.path.join(self.state, "..", "outside", "x.json"),
                     self.state):
            with self.assertRaises(guard.GuardError, msg=path):
                guard.write(path, "x")
        self.assertEqual(os.listdir(self.outside), [])

    def test_refuses_a_symlink_escape(self):
        os.symlink(self.outside, os.path.join(self.state, "folder"))
        os.symlink(os.path.join(self.outside, "f.json"), os.path.join(self.state, "f.json"))
        with self.assertRaises(guard.GuardError):
            guard.write(os.path.join(self.state, "folder", "x.json"), "x")
        with self.assertRaises(guard.GuardError):
            guard.write(os.path.join(self.state, "f.json"), "x")
        with self.assertRaises(guard.GuardError):
            guard.make_dir(os.path.join(self.state, "folder", "deeper"))
        self.assertEqual(os.listdir(self.outside), [])

    def test_writes_inside_atomically(self):
        target = os.path.join(self.state, "reports", "2026-10-16.md")
        moves = []
        real_replace = os.replace

        def replace(src, dst):
            moves.append((src, dst))
            return real_replace(src, dst)

        with mock.patch.object(guard.os, "replace", side_effect=replace):
            guard.write(target, "first\n")
            guard.write(target, "second\n")
        with open(target, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "second\n")
        self.assertEqual(len(moves), 2)
        for src, dst in moves:
            self.assertEqual(os.path.dirname(src), os.path.dirname(dst))
            self.assertNotEqual(src, dst)
        self.assertEqual(os.listdir(os.path.dirname(target)), ["2026-10-16.md"])

    def test_a_failed_write_leaves_the_old_file_and_no_temp(self):
        target = os.path.join(self.state, "last-look.json")
        guard.write(target, "old")
        with mock.patch.object(guard.os, "replace", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                guard.write(target, "new")
        with open(target, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "old")
        self.assertEqual(os.listdir(self.state), ["last-look.json"])

    def test_state_root_creates_the_root(self):
        fresh = os.path.join(self.tmp.name, "fresh", "agentik-observer")
        with mock.patch.dict(os.environ, {"AGENTIK_OBSERVER_STATE": fresh}):
            self.assertEqual(guard.state_root(), fresh)
        self.assertTrue(os.path.isdir(fresh))

    def test_append_refuses_a_path_outside_the_root(self):
        os.symlink(self.outside, os.path.join(self.state, "folder"))
        os.symlink(os.path.join(self.outside, "f.jsonl"), os.path.join(self.state, "f.jsonl"))
        for path in (os.path.join(self.outside, "x.jsonl"),
                     os.path.join(self.state, "..", "outside", "x.jsonl"),
                     os.path.join(self.state, "folder", "x.jsonl"),
                     os.path.join(self.state, "f.jsonl"),
                     self.state):
            with self.assertRaises(guard.GuardError, msg=path):
                guard.append(path, "x\n")
        self.assertEqual(os.listdir(self.outside), [])

    def test_append_writes_only_at_the_end_of_an_existing_file(self):
        target = os.path.join(self.state, "record.jsonl")
        guard.write(target, "old\n")
        inode = os.stat(target).st_ino
        flags = []
        real_open = os.open

        def spy(path, flag, *rest):
            flags.append(flag)
            return real_open(path, flag, *rest)

        with mock.patch.object(guard.os, "open", side_effect=spy), \
                mock.patch.object(guard.os, "replace", side_effect=AssertionError("replaced")):
            guard.append(target, "new\n")
            guard.append(os.path.join(self.state, "deeper", "fresh.jsonl"), "first\n")
        with open(target, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "old\nnew\n")
        self.assertEqual(os.stat(target).st_ino, inode)
        for flag in flags:
            self.assertTrue(flag & os.O_APPEND)
            self.assertFalse(flag & os.O_TRUNC)
        self.assertEqual(len(flags), 2)
        self.assertEqual(sorted(os.listdir(self.state)), ["deeper", "record.jsonl"])


class TestReadTail(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _file(self, size):
        path = os.path.join(self.tmp.name, "transcript.jsonl")
        line, n, lines = 0, 0, []
        while n < size:
            text = '{"type": "assistant", "n": %07d}\n' % line
            lines.append(text.rstrip("\n"))
            n += len(text)
            line += 1
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        return path, lines

    def test_reads_at_most_64_kib_of_a_1_mib_file(self):
        path, lines = self._file(1024 * 1024)
        self.assertGreaterEqual(os.path.getsize(path), 1024 * 1024)
        counted = []
        real_open = guard._open

        class Counting:
            def __init__(self, fh):
                self._fh = fh

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self._fh.close()

            def read(self, n=-1):
                data = self._fh.read(n)
                counted.append(len(data))
                return data

            def seek(self, *args):
                return self._fh.seek(*args)

            def tell(self):
                return self._fh.tell()

            def __getattr__(self, name):
                raise AssertionError("read_tail used %s, which the counter does not see" % name)

        def opener(*args, **kwargs):
            return Counting(real_open(*args, **kwargs))

        with mock.patch.object(guard, "_open", side_effect=opener):
            tail = guard.read_tail(path)
        self.assertLessEqual(sum(counted), 65536)
        self.assertGreater(sum(counted), 0)
        self.assertEqual(tail[-1], lines[-1])
        self.assertIn(tail[0], lines)

    def test_a_small_file_keeps_its_first_line(self):
        path, lines = self._file(500)
        self.assertEqual(guard.read_tail(path), lines)


class TestReadBack(unittest.TestCase):
    """`read_back`, the wake reader's backward read: newest line first, under its ceiling."""
    setUp = TestReadTail.setUp
    _file = TestReadTail._file

    def counted_lines(self, path, **kwargs):
        counted, real_open = [], guard._open

        class Counting:
            def __init__(self, fh):
                self._fh = fh

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self._fh.close()

            def read(self, n=-1):
                data = self._fh.read(n)
                counted.append(len(data))
                return data

            def seek(self, *args):
                return self._fh.seek(*args)

            def tell(self):
                return self._fh.tell()

        with mock.patch.object(guard, "_open", side_effect=lambda *a, **k: Counting(real_open(*a, **k))):
            got = list(guard.read_back(path, **kwargs))
        return got, sum(counted)

    def test_every_line_newest_first(self):
        path, lines = self._file(300 * 1024)
        got, read = self.counted_lines(path)
        self.assertEqual(got, lines[::-1])
        self.assertEqual(read, os.path.getsize(path))

    def test_the_ceiling_bounds_the_read_and_drops_the_cut_line(self):
        path, lines = self._file(1024 * 1024)
        got, read = self.counted_lines(path, ceiling=100 * 1024, chunk=4096)
        self.assertLessEqual(read, 100 * 1024)
        self.assertEqual(got, lines[::-1][:len(got)])
        self.assertEqual(len(got), 100 * 1024 // len(lines[0] + "\n"))

    def test_a_line_longer_than_a_chunk_is_whole(self):
        path = os.path.join(self.tmp.name, "long.jsonl")
        lines = ["first", "y" * 10000, "last"]
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n\n")
        self.assertEqual(list(guard.read_back(path, chunk=256)), lines[::-1])

    def test_stopped_early_it_reads_one_chunk(self):
        path, lines = self._file(1024 * 1024)
        counted, real_open = [], guard._open

        def opener(*args, **kwargs):
            fh = real_open(*args, **kwargs)
            read = fh.read

            def counting(n=-1):
                data = read(n)
                counted.append(len(data))
                return data
            fh.read = counting
            return fh
        with mock.patch.object(guard, "_open", side_effect=opener):
            back = guard.read_back(path)
            self.assertEqual(next(back), lines[-1])
            back.close()
        self.assertEqual(sum(counted), guard.TAIL_CAP)

    def test_an_absent_file_raises_at_the_first_line(self):
        back = guard.read_back(os.path.join(self.tmp.name, "absent.jsonl"))
        with self.assertRaises(OSError):
            next(back)


if __name__ == "__main__":
    unittest.main()
