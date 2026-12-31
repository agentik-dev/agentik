"""A folder's repo is the repo git acts on there (row mr2-harness, review 2: F1).

A one-repo layout lists two components in its `components.tsv`. One of them is a committed
link into a folder of another clone. Git, run in that folder, acts on the other clone, so
`update` keys it to that clone and pulls each of the two repos once. Both clones are clean with
an upstream one commit ahead; the pulls are real.
"""

import os
import shutil
import subprocess
import tempfile
import unittest

from agentik_suite import checkouts, update

GIT_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
GIT_ENV.update({"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t" + "@example.invalid",
                "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t" + "@example.invalid"})

COMPONENTS = (
    "# name\tprefix\tsource\n"
    "harness\tplugins/tool-h\tagentik-harness\n"
    "observer\tplugins/tool-o\tagentik-observer\n"
)


def _git(*args):
    out = subprocess.run(["git"] + list(args), env=GIT_ENV, capture_output=True, text=True)
    if out.returncode:
        raise AssertionError("git %s: %s" % (" ".join(args), out.stderr))
    return out.stdout.strip()


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


class _Term:
    quiet = True

    def line(self, *args, **kw):
        pass


class LinkedComponentKeyedToItsCloneTest(unittest.TestCase):

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="agentik-harness-mr2-link-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.other = self._clone_ahead("other", [("sub/pyproject.toml", "file", "[project]\n")])
        self.mono = self._clone_ahead("mono", [
            ("components.tsv", "file", COMPONENTS),
            ("plugins/tool-h/plugin/lib/agentik-tool.conf", "file", "tool_name=agentik-harness\n"),
            ("plugins/tool-o", "link", "../../other/sub"),
        ])
        self.harness = os.path.join(self.mono, "plugins", "tool-h")
        self.observer = os.path.join(self.mono, "plugins", "tool-o")
        binp = os.path.join(self.tmp, "bin")
        os.makedirs(binp)
        os.symlink(shutil.which("git"), os.path.join(binp, "git"))
        self.env = {"HOME": os.path.join(self.tmp, "home"), "PATH": binp,
                    "XDG_STATE_HOME": os.path.join(self.tmp, "state"),
                    "XDG_CONFIG_HOME": os.path.join(self.tmp, "config")}
        os.makedirs(self.env["HOME"])

    def _clone_ahead(self, name, files):
        """A bare upstream, a clone of it at `<tmp>/<name>`, and one more commit pushed after."""
        bare = os.path.join(self.tmp, name + ".git")
        seed = os.path.join(self.tmp, name + "-seed")
        _git("init", "-q", "--bare", bare)
        quiet = ("maintenance.auto", "false"), ("gc.auto", "0")  # no background repack while cloned
        for key, value in quiet:
            _git("-C", bare, "config", key, value)
        _git("clone", "-q", *["-c%s=%s" % kv for kv in quiet], bare, seed)
        for rel, kind, val in files:
            path = os.path.join(seed, rel)
            if kind == "link":
                os.makedirs(os.path.dirname(path), exist_ok=True)
                os.symlink(val, path)
            else:
                _write(path, val)
            _git("-C", seed, "add", rel)
        _git("-C", seed, "commit", "-qm", "one")
        _git("-C", seed, "push", "-q", "origin", "HEAD")
        work = os.path.join(self.tmp, name)
        _git("clone", "-q", bare, work)
        _write(os.path.join(seed, "NEXT"), "two\n")
        _git("-C", seed, "add", "NEXT")
        _git("-C", seed, "commit", "-qm", "two")
        _git("-C", seed, "push", "-q", "origin", "HEAD")
        return work

    def _count(self, repo):
        return _git("-C", repo, "rev-list", "--count", "HEAD")

    def test_the_linked_component_is_keyed_to_the_clone_git_acts_on(self):
        self.assertTrue(checkouts._is_git_checkout(self.observer))
        self.assertEqual(checkouts.repo_key(self.observer), checkouts.repo_key(self.other))
        self.assertNotEqual(checkouts.repo_key(self.observer), checkouts.repo_key(self.mono))
        self.assertEqual(checkouts.repo_key(self.harness), checkouts.repo_key(self.mono))

    def test_update_pulls_each_of_the_two_clones_once(self):
        up = object.__new__(update.Update)
        up.t, up.env, up.o, up.cmd = _Term(), self.env, {"json": True}, None
        up.sources = {"agentik-observer": self.observer, "agentik-harness": self.harness}
        up.nouns, up.home = [], self.env["HOME"]
        self.assertEqual((self._count(self.mono), self._count(self.other)), ("1", "1"))
        ran = []
        up._refresh_sources(ran, [])
        pulls = [r["command"] for r in ran if "pull --ff-only" in r["command"]]
        self.assertEqual(len(pulls), 2, pulls)
        self.assertEqual((self._count(self.mono), self._count(self.other)), ("2", "2"))


if __name__ == "__main__":
    unittest.main()
