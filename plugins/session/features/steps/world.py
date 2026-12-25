"""The fixture world the session's steps share; it binds no step.

Each scenario gets a temporary folder holding its HOME, XDG_STATE_HOME, XDG_CACHE_HOME, TMPDIR,
git's global file and its repositories, and an environment built from nothing over it. The
session's code runs in a child interpreter under that environment (the cut's fork 2), so no step
reads the real home, the live state root or the real gate queue. The child's PYTHONPATH is what
this run was given first, made absolute, then the plugin's lib and its vendored bundle: a mutant's
scratch copy, put first, is the code the child runs.
"""
import os
import shutil
import subprocess
import sys
import tempfile

TOP = os.getcwd()                                   # plugins/session: gherkin-run runs there
LIB = os.path.join(TOP, "plugin", "lib")
VENDOR = os.path.join(LIB, "_vendor")
QUIET_GATE = os.path.join(TOP, "tests", "fixtures", "quiet-gate.yaml")
WALL = 60                                           # seconds for any one child
GIT = "/usr/bin/git"


def pythonpath():
    given = [os.path.abspath(p) for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p]
    return os.pathsep.join(given + [LIB, VENDOR])


class World:
    def __init__(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="session-features-"))
        self.home = os.path.join(self.tmp, "home")
        self.state = os.path.join(self.home, ".local", "state")
        for d in (self.state, os.path.join(self.tmp, "t"), os.path.join(self.tmp, "cache"),
                  os.path.join(self.home, ".claude", "agentik")):
            os.makedirs(d)
        # The gate's load, disk and memory holds quieted, as the suite's every test HOME has.
        shutil.copyfile(QUIET_GATE, os.path.join(self.home, ".claude", "agentik", "profiles.yaml"))
        gitconfig = os.path.join(self.tmp, "gitconfig")
        with open(gitconfig, "w") as f:
            f.write("[user]\n\tname = proj\n\temail = proj\n[commit]\n\tgpgsign = false\n"
                    "[init]\n\tdefaultBranch = main\n")
        self.env = {"HOME": self.home, "XDG_STATE_HOME": self.state,
                    "XDG_CACHE_HOME": os.path.join(self.tmp, "cache"),
                    "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
                    "CLAUDE_CONFIG_DIR": os.path.join(self.home, ".claude"),
                    "TMPDIR": os.path.join(self.tmp, "t"),
                    "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "C", "LC_ALL": "C",
                    "GIT_CONFIG_GLOBAL": gitconfig, "GIT_CONFIG_NOSYSTEM": "1",
                    "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": pythonpath()}

    def remove(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)

    def git(self, cwd, *args):
        p = subprocess.run([GIT, *args], cwd=cwd, env=self.env, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=WALL)
        assert p.returncode == 0, ("git", args, p.stderr[-400:])
        return p.stdout.strip()

    def child(self, code, *args, env=None, timeout=WALL, new_session=False):
        """`code` run by this interpreter with `args`, in the fixture's folder and environment."""
        return subprocess.run([sys.executable, "-c", code, *args], cwd=self.tmp,
                              env=dict(self.env, **(env or {})), stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=timeout,
                              start_new_session=new_session)


def world(ctx):
    """The scenario's world, made at its first use and removed after it."""
    w = getattr(ctx, "world", None)
    if w is None:
        w = ctx.world = World()
        ctx.cleanup(w.remove)
    return w
