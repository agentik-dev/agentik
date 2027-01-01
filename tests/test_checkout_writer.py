"""The supervising processes contend on a worktree even across private state roots."""
import os
import select
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages/commons/lib"))
from agentik_core import checkout_writer  # noqa: E402

PRIVATE_CHILD = """
import os, sys
writer = int(sys.argv[1])
os.set_inheritable(writer, False)
if len(sys.argv) == 3:
    import hashlib, socket
    with socket.socket(fileno=int(sys.argv[2])) as channel:
        with channel.makefile("rb") as reader:
            payload = reader.read()
        end = 20 + int.from_bytes(payload[16:20], "big")
        assert payload[20:end] == b"inspect only"
        assert payload[end:] == b"inspect again"
        info = os.fstat(writer)
        owner = f"{os.getpid()}:{info.st_dev}:{info.st_ino}:".encode("ascii")
        channel.sendall(hashlib.sha256(owner + payload).digest())
print("alive", flush=True)
sys.stdin.readline()
os.close(writer)
print("released", flush=True)
"""

CRASH = """
import os, socket, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]) / 'plugins/session/plugin/lib'))
from claude_session import assignment
host, phase = sys.argv[4:]
with assignment.bind(os.getcwd(), os.environ, host, sys.argv[2]) as binding:
    if phase == "successor":
        sys.path.insert(0, str(Path(sys.argv[1]) / 'plugins/session/tests'))
        from _assignment_child import exit_child, reserved
        first = binding.claim
        with reserved(binding, first) as (proc, channel):
            binding.acknowledge(first, proc, channel)
            binding.checkpoint(first, progress="inspect again")
            exit_child(proc)
        claim = binding.rotate(first)
        assert claim.generation == 2
        assert binding.progress(claim) == "inspect again"
        parent, endpoint = socket.socketpair()

    def spawn(writer):
        assert not os.get_inheritable(writer)
        if phase == "successor":
            child = subprocess.Popen([sys.executable, "-I", "-c", sys.argv[3],
                                      str(writer), str(endpoint.fileno())],
                                     pass_fds=(writer, endpoint.fileno()))
            endpoint.close()
            return child, parent
        child = subprocess.Popen([sys.executable, "-I", "-c", sys.argv[3], str(writer)],
                                 pass_fds=(writer,))
        return child, None
    child, channel = binding.reserve(binding.claim, spawn)
    if phase == "successor":
        binding.acknowledge(claim, child, channel)
    os._exit(14)
"""

CHILD = """
import sys
from pathlib import Path
from types import SimpleNamespace
root, host, name, action = sys.argv[1:]
lib = Path(root) / 'plugins' / ('session' if host in ('claude','claude-start','codex') else 'harness') / 'plugin/lib'
sys.path.insert(0, str(lib))
fx = SimpleNamespace(say=print)
if host == 'codex':
    from claude_session import codex_chain
    sup = codex_chain.Chain(name, [], 'fixture', name, fx, {})
elif host == 'claude':
    from claude_session import chain
    sup = chain.Chain(name, [], name, fx, {})
elif host == 'claude-start':
    from claude_session import chain
    sup = chain.Chain(name, [], name, fx, {}, unheld=lambda why: 42)
else:
    from agentik_harness.session_loop import SessionSupervisor
    sup = SessionSupervisor([], adapter=object() if host == 'auggie' else None)
def fake(*args):
    print('acquired', flush=True)
    if action == 'hold':
        sys.stdin.readline()
    return 0
sup._supervise = fake
sys.exit(sup.run())
"""


class CheckoutWriter(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.repo = self.home / "repo"
        self.repo.mkdir()
        self.env = dict(PATH=os.environ["PATH"], HOME=str(self.home), GIT_CONFIG_NOSYSTEM="1")
        self.git("init", "-q")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture",
                 "commit", "--allow-empty", "-qm", "start")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, env=self.env, timeout=15)

    def args(self, host, action="try"):
        return [sys.executable, "-I", "-B", "-c", CHILD, str(ROOT), host, action + host, action]

    def attempt(self, host, folder, expected):
        result = subprocess.run(self.args(host), cwd=folder, env=self.env,
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=12)
        self.assertEqual(result.returncode, expected, (result.stdout, result.stderr))
        self.assertEqual(b"acquired" in result.stdout, expected == 0)

    def test_cross_host_alias_linked_checkout_and_crash(self):
        sub = self.repo / "sub"
        sub.mkdir()
        alias = self.home / "alias"
        alias.symlink_to(sub)
        other = self.home / "other"
        self.git("worktree", "add", "-q", "--detach", str(other), "HEAD")
        with subprocess.Popen(self.args("codex", "hold"), cwd=self.repo, env=self.env,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as holder:
            try:
                self.assertTrue(select.select([holder.stdout], [], [], 10)[0])
                self.assertEqual(holder.stdout.readline(), b"acquired\n")
                for host in ("codex", "claude", "agy", "auggie"):
                    self.attempt(host, alias, 2)
                self.attempt("claude-start", alias, 42)     # `start` has its own answer
                self.attempt("claude", other, 0)
                self.assertEqual(self.git("status", "--porcelain"), b"")
            finally:
                holder.kill()
                holder.wait(timeout=5)
        self.attempt("claude", alias, 0)

    def test_invalid_inner_checkout_never_falls_back_to_a_queue(self):
        sub = self.repo / "incomplete"
        sub.mkdir()
        (sub / ".git").write_text("gitdir: missing\n")
        self.attempt("claude", sub, 2)
        self.attempt("codex", sub, 2)

    def test_surviving_private_child_blocks_all_queue_launchers_across_state_roots(self):
        self.check_survivor("codex", "starting")

    def test_acknowledged_successor_keeps_the_writer_after_a_crash(self):
        for host in ("claude", "codex"):
            with self.subTest(host=host):
                self.check_survivor(host, "successor")

    def check_survivor(self, adapter, phase):
        source = self.home / "brief"
        source.write_text("inspect only")
        source.chmod(0o600)
        env = dict(self.env, XDG_STATE_HOME=str(self.home / adapter / phase))
        args = [sys.executable, "-I", "-B", "-c", CRASH, str(ROOT), str(source), PRIVATE_CHILD,
                adapter, phase]
        with subprocess.Popen(args, cwd=self.repo, env=env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE) as supervisor:
            try:
                self.assertEqual(supervisor.wait(timeout=10), 14)
                self.assertTrue(select.select([supervisor.stdout], [], [], 10)[0])
                self.assertEqual(supervisor.stdout.readline(), b"alive\n")
                sub = self.repo / "sub"
                sub.mkdir(exist_ok=True)
                for host in ("codex", "claude", "agy", "auggie"):
                    self.attempt(host, sub, 2)
            finally:
                supervisor.stdin.close()
                if supervisor.poll() is None:
                    supervisor.kill()
            self.assertTrue(select.select([supervisor.stdout], [], [], 10)[0])
            self.assertEqual(supervisor.stdout.readline(), b"released\n")
        self.attempt("claude", self.repo, 0)
        # The surviving child released its lock. The private crash marker must
        # still block automatic reuse in this state root, even on another host.
        check = """
import os, sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]) / "plugins/session/plugin/lib"))
from claude_session import assignment
try:
    with assignment.bind(os.getcwd(), os.environ, sys.argv[3], sys.argv[2]):
        sys.exit("unexpected private binding")
except assignment.Refused as exc:
    assert "reconcile" in str(exc)
"""
        other = "claude" if adapter == "codex" else "codex"
        result = subprocess.run([sys.executable, "-I", "-B", "-c", check, str(ROOT), str(source), other],
                                cwd=self.repo, env=env, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git("status", "--porcelain"), b"")


class TheFolderGitFinds(unittest.TestCase):
    """`_root` against `git rev-parse --show-toplevel`, over each form a `.git` entry takes."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.env = dict(PATH=os.environ["PATH"], HOME=str(self.home), GIT_CONFIG_NOSYSTEM="1",
                        GIT_CEILING_DIRECTORIES=str(self.home))
        self.outer = self.repo("outer")
        self.inner = self.outer / "mid"
        self.sub = self.inner / "sub"
        self.sub.mkdir(parents=True)
        self.entry = self.inner / ".git"

    def git(self, cwd, *args, check=True):
        return subprocess.run(["git", *args], cwd=cwd, env=self.env, check=check, timeout=15,
                              stdin=subprocess.DEVNULL, capture_output=True)

    def repo(self, name):
        path = self.home / name
        path.mkdir()
        self.git(path, "init", "-q", "-b", "main")
        self.git(path, "-c", "user.name=Fixture", "-c", "user.email=fixture",
                 "commit", "--allow-empty", "-qm", "start")
        return path

    def agrees(self, cwd, top):
        """git's own answer first, then ours, then the lock from two folders of the checkout."""
        said = self.git(cwd, "rev-parse", "--show-toplevel").stdout.decode().strip()
        self.assertEqual(Path(said).resolve(), top)
        self.assertEqual(checkout_writer._root(cwd), top)
        with checkout_writer.hold(cwd):
            with self.assertRaises(checkout_writer.Unavailable) as second, \
                    checkout_writer.hold(top):
                self.fail("two holders of one checkout")
        self.assertIn(str(top), str(second.exception))

    def refused(self, cwd, folder):
        self.assertNotEqual(self.git(cwd, "rev-parse", "--show-toplevel", check=False).returncode, 0)
        with self.assertRaises(checkout_writer.Unavailable) as said, checkout_writer.hold(cwd):
            self.fail("held")
        self.assertIn(str(folder), str(said.exception))

    def test_a_linked_git_folder_is_followed(self):
        for target in (self.outer / ".git", Path("../.git")):
            with self.subTest(target=target):
                self.entry.symlink_to(target)
                self.agrees(self.sub, self.inner)
                self.entry.unlink()

    def test_a_link_to_a_marker_file_is_followed(self):
        other = self.home / "other"
        self.git(self.outer, "worktree", "add", "-q", "--detach", str(other), "HEAD")
        marker = self.home / "marker"
        (other / ".git").rename(marker)
        (other / ".git").symlink_to(marker)
        self.agrees(other, other)

    def test_a_folder_git_does_not_take_for_a_repository_is_passed_over(self):
        def whole():
            shutil.copytree(self.outer / ".git", self.entry)

        def less(name):
            whole()
            path = self.entry / name
            path.unlink() if path.is_file() else shutil.rmtree(path)

        def head(text):
            whole()
            (self.entry / "HEAD").write_text(text)

        def linked_head(target):
            less("HEAD")
            (self.entry / "HEAD").symlink_to(target)

        for name, make in (("empty", self.entry.mkdir),
                           ("no HEAD", lambda: less("HEAD")),
                           ("no objects", lambda: less("objects")),
                           ("no refs", lambda: less("refs")),
                           ("an empty HEAD", lambda: head("")),
                           ("another text in HEAD", lambda: head("main\n")),
                           ("a HEAD linked elsewhere", lambda: linked_head("config")),
                           ("a dangling link", lambda: self.entry.symlink_to("absent"))):
            with self.subTest(name):
                make()
                self.agrees(self.sub, self.outer)
                if self.entry.is_symlink():
                    self.entry.unlink()
                else:
                    shutil.rmtree(self.entry)
        whole()
        self.agrees(self.sub, self.inner)

    def test_each_form_of_head_git_reads_is_accepted(self):
        head = self.outer / ".git/HEAD"
        sha = self.git(self.outer, "rev-parse", "HEAD").stdout.decode()
        for text in ("ref: refs/heads/main\n", "ref:refs/heads/main", "ref: refs/heads/unborn\n", sha):
            with self.subTest(text):
                head.write_text(text)
                self.agrees(self.outer, self.outer)
        for target in ("refs/heads/main", "refs/heads/unborn"):
            with self.subTest(target):
                head.unlink()
                head.symlink_to(target)
                self.agrees(self.outer, self.outer)

    def test_linked_worktrees_do_not_share_a_lock(self):
        other = self.home / "other"
        self.git(self.outer, "worktree", "add", "-q", "--detach", str(other), "HEAD")
        self.agrees(other, other)
        with checkout_writer.hold(self.outer), checkout_writer.hold(other):
            pass

    def test_an_invalid_marker_is_refused_and_named(self):
        absent = self.home / "absent"
        for text in ("", "gitdir:\n", "gitdir: missing\n", f"gitdir: {absent}\n", "other\n",
                     f"gitdir: {self.home}\n"):
            with self.subTest(text):
                self.entry.write_text(text)
                self.refused(self.sub, self.inner)
        self.entry.unlink()
        self.entry.symlink_to(".git")
        self.refused(self.sub, self.inner)

    def test_a_folder_that_cannot_be_opened_is_named(self):
        self.outer.chmod(0o311)
        self.addCleanup(self.outer.chmod, 0o755)
        with self.assertRaises(checkout_writer.Unavailable) as said, \
                checkout_writer.hold(self.inner):
            self.fail("held")
        self.assertIn(str(self.outer), str(said.exception))

    def test_a_folder_in_no_repository_is_held_itself(self):
        alone = self.home / "alone"
        (alone / ".git").mkdir(parents=True)
        self.assertNotEqual(self.git(alone, "rev-parse", "--show-toplevel", check=False).returncode, 0)
        self.assertEqual(checkout_writer._root(alone), alone)
