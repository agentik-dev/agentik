"""The fixture base of packet sb2-proof's tests, carried from the source's helpers: a temp home
with the user's git configuration switched off, the live checkout guarded, a spec record's
text, a folder's listing and bytes, and git with a made-up identity.

The store is made with the library: `SPEC.md` holding `format: spec/1`, then each record's
file and its accept line through `speclog.record` and `speclog.append`.
"""

import builtins
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "plugin", "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from spec import proof, store  # noqa: E402

LIVE = tuple(os.path.join(os.path.realpath(REPO), name)
             for name in (store.VIEW, "CLAUDE.md"))
FIRST_VIEW = "---\nformat: %s\n---\n" % store.FORMAT

S91 = ("`spoold` MUST serve `Diag.Dump` only on the Unix socket `admin.sock`, to a peer whose "
       "UID is in `admin_uids`, and refuse any other peer with `not_admin`.")


def make(number, decision, status="accepted", area="Transport", title=None):
    """A spec record's text: its keys and its statements, the one section a record holds
    beside a coverage that only `adopt` writes."""
    title = title or "Decision %d" % number
    return ("---\nspec: %d\ntitle: %s\nstatus: %s\narea: %s\ndate: 2027-01-%02d\n---\n"
            "# Spec record %d: %s\n\n## Statements\n%s\n"
            % (number, title, status, area, number, number, title, "\n".join(decision)))


def snapshot(*roots):
    """Every file under each root, `.git` aside, by its path and bytes."""
    found = {}
    for root in roots:
        for folder, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d != ".git"]
            for name in files:
                path = os.path.join(folder, name)
                with open(path, "rb") as handle:
                    found[path] = handle.read()
    return found


def git(repo, *argv):
    subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email="] + list(argv),
                   check=True, capture_output=True)


def run(argv, out, err):
    """A verb of the tool in this process: the proof's through `proof.main`, the store's
    through `store.main`, each with the patched environment."""
    verb, rest = argv[0], list(argv[1:])
    if verb in proof.VERBS:
        return proof.main(verb, rest, out, err, env=os.environ)
    return store.main(verb, rest, out, err, env=os.environ)


def live(file):
    if not isinstance(file, (str, bytes, os.PathLike)):
        return False
    return os.path.realpath(os.fsdecode(file)) in LIVE


def guard(real):
    def guarded(file, *args, **kwargs):
        if live(file):
            raise AssertionError("a hermetic test opened the live checkout: %s" % file)
        return real(file, *args, **kwargs)
    return guarded


def guard_replace(real):
    def guarded(src, dst, *args, **kwargs):
        if live(dst):
            raise AssertionError("a hermetic test wrote the live checkout: %s" % dst)
        return real(src, dst, *args, **kwargs)
    return guarded


class Hermetic(unittest.TestCase):

    def setUp(self):
        super().setUp()
        tmp = tempfile.mkdtemp(prefix="spec-hermetic-")
        self.addCleanup(shutil.rmtree, tmp, True)
        env = {"HOME": os.path.join(tmp, "home"),
               "XDG_STATE_HOME": os.path.join(tmp, "state"),
               "XDG_CONFIG_HOME": os.path.join(tmp, "config"),
               "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
               "AGENTIK_SPEC_LOCK_WAIT": "2",
               "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        for name in ("HOME", "XDG_STATE_HOME", "XDG_CONFIG_HOME"):
            os.makedirs(env[name])
        for patcher in (mock.patch.dict(os.environ, env, clear=True),
                        mock.patch("io.open", guard(io.open)),
                        mock.patch("builtins.open", guard(builtins.open)),
                        mock.patch("os.replace", guard_replace(os.replace))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def make_store(self):
        """`SPEC.md` of an empty store at the checkout's top."""
        with open(os.path.join(self.repo, store.VIEW), "w", encoding="utf-8") as handle:
            handle.write(FIRST_VIEW)
