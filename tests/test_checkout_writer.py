"""The supervising processes contend on a worktree even across private state roots."""
import os
import select
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CHILD = """
import sys
from pathlib import Path
from types import SimpleNamespace
root, host, name, action = sys.argv[1:]
lib = Path(root) / 'plugins' / ('session' if host in ('claude','codex') else 'harness') / 'plugin/lib'
sys.path.insert(0, str(lib))
fx = SimpleNamespace(say=print)
if host == 'codex':
    from claude_session import codex_chain
    sup = codex_chain.Chain(name, [], 'fixture', name, fx, {})
elif host == 'claude':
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
