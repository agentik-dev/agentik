"""Row s1-git-embedded-bare-repository, design D6, for way W1 alone: a folder of a repository's
shape below a tree's top, whose config names a program. Each planted setting of refute-1's table,
against each verb the session-folder callers use, through `gitguard.git_argv` and `git_env`.

The plant writes a marker file in this test's own temporary folder and does nothing else; a
marker after a guarded call is the failure. The control comes first: the same plant, started
without the function, writes the marker, so each row is live on this git.

Open cells, named here with their reason:
- W2, a `.git` file that names a planted folder: git follows a gitfile under any
  `safe.bareRepository`, so the function's settings do not close it. It waits for slice 3, the
  registered top, which waits for the sandbox at the relay worker's start (row R22).
- A folder named `.git`, or one below `.git/worktrees/` or `.git/modules/`: git counts these as
  no bare repository, so `explicit` lets them be found. That is an ordinary nested checkout, D2's
  part in slice 3, not W1.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from agentik_core import gitguard  # noqa: E402

EVENTS = ("pre-commit", "prepare-commit-msg", "commit-msg", "post-commit", "post-index-change",
          "reference-transaction", "pre-auto-gc", "post-checkout")

# The rows of refute-1's table: a name and the config lines it plants, `{run}` the marker program.
PLANTS = {
    "core.fsmonitor": ["core.fsmonitor={run}"],
    "core.fsmonitor by include.path": ["include.path={included}"],
    "core.hooksPath": ["core.hooksPath={hooks}"],
    "hook.x.command": ["hook.x.command={run}"] + ["hook.x.event=" + e for e in EVENTS],
    "filter.x.clean": ["filter.x.clean={run}", "filter.x.required=false"],
    "filter.x.smudge": ["filter.x.smudge={run}", "filter.x.required=false"],
    "filter.x.process": ["filter.x.process={run}", "filter.x.required=false"],
    "diff.external": ["diff.external={run}"],
    "diff.x.command": ["diff.x.command={run}"],
    "diff.x.textconv": ["diff.x.textconv={run}"],
    "gpg.program with commit.gpgSign": ["gpg.program={run}", "commit.gpgSign=true"],
    "gpg.program with log.showSignature": ["gpg.program={run}", "log.showSignature=true"],
    "lazy fetch's uploadpack": ["core.repositoryformatversion=1",
                                "extensions.partialClone=origin", "remote.origin.promisor=true",
                                "remote.origin.url={far}", "remote.origin.uploadpack={run}"],
    "core.sshCommand": ["core.repositoryformatversion=1", "extensions.partialClone=origin",
                        "remote.origin.promisor=true", "remote.origin.url=ssh://example.invalid/r",
                        "core.sshCommand={run}"],
}

MISSING = "0123456789abcdef0123456789abcdef01234567"
# Each verb a caller of item 3 starts (gitinfo, hooks, codex_record, resume, machine, commit,
# Harness's yaml_lite and exec_run), in the forms they use.
VERBS = {
    "status": ["status", "--porcelain", "-z", "--untracked-files=all"],
    "rev-parse --show-toplevel": ["rev-parse", "--show-toplevel"],
    "rev-parse HEAD": ["rev-parse", "--show-prefix", "HEAD"],
    "ls-files": ["ls-files", "-s", "-z"],
    "log -p": ["log", "-p"],
    "diff": ["diff", "HEAD"],
    "diff --stat": ["diff", "--stat", "HEAD"],
    "diff --no-index": ["diff", "--no-index", "--", os.devnull, "a.txt"],
    "show": ["show", "HEAD"],
    "hash-object": ["hash-object", "--stdin-paths"],
    "cat-file": ["cat-file", "-e", MISSING],
    "diff-tree": ["diff-tree", "--root", "-r", "-p", "HEAD"],
    "merge-base": ["merge-base", "--is-ancestor", "HEAD", "HEAD"],
    "symbolic-ref": ["symbolic-ref", "-q", "HEAD"],
    "worktree list": ["worktree", "list", "--porcelain"],
    "add": ["add", "--", "a.txt", "b.txt"],
    "commit": ["commit", "-q", "-a", "-m", "planted"],
    "worktree add": ["worktree", "add", "-q", "--detach", "{wt}", "HEAD"],
}
# The owner's verbs (commit's commit, unattended's `worktree add`) take the owner's settings and
# an environment that may fetch (`git_env(owner=True)`: no GIT_NO_LAZY_FETCH); the reads too.
OWNER_VERBS = {"commit", "worktree add"}
STDIN = {"hash-object": b"a.txt\n"}
# Verbs git starts outside any repository where it refuses the folder: they read no config of it.
GENTLE = {"hash-object", "diff --no-index"}
# A plant no verb of the callers runs, with the control's reason; its cells still run. None is
# left: smudge runs where git writes the work tree, and unattended's `worktree add` does.
NO_VERB = {}


class W1Table(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name).resolve()
        cls.env = {"PATH": os.environ["PATH"], "HOME": str(cls.root), "GIT_CONFIG_NOSYSTEM": "1",
                   "GIT_CONFIG_GLOBAL": os.devnull, "LC_ALL": "C", "GIT_TERMINAL_PROMPT": "0",
                   "GIT_AUTHOR_NAME": "Test", "GIT_COMMITTER_NAME": "Test",
                   "GIT_AUTHOR_EMAIL": "test",
                   "GIT_COMMITTER_EMAIL": "test"}
        cls.marker = cls.root / "marker"
        run = cls.root / "plant"
        run.write_text('#!/bin/sh\n: > "%s"\n' % cls.marker)
        run.chmod(0o755)
        hooks = cls.root / "hooks"
        hooks.mkdir()
        for event in EVENTS:
            os.symlink(run, hooks / event)
        (cls.root / "included").write_text("[core]\n\tfsmonitor = %s\n" % run)
        cls.values = {"run": str(run), "hooks": str(hooks), "included": str(cls.root / "included"),
                      "far": str(cls.root / "far")}
        # The template: an honest outer checkout `top`, and in it `p`, a folder of a bare
        # repository's shape whose work tree is `p/tree` and holds one commit.
        top = cls.root / "template"
        cls.git("init", "-q", "--template=", str(top))
        cls.git("-C", str(top), "commit", "-q", "--allow-empty", "-m", "outer")
        p = top / "p"
        cls.git("init", "-q", "--template=", "--bare", str(p))
        (p / "tree").mkdir()
        (p / "tree" / "a.txt").write_text("one\n")
        (p / "tree" / "b.txt").write_text("bee\n")
        (p / "info").mkdir(exist_ok=True)
        (p / "info" / "attributes").write_text("* filter=x diff=x\n")
        inner = ["--git-dir=" + str(p), "--work-tree=" + str(p / "tree")]
        cls.git(*inner, "config", "core.bare", "false")
        cls.git(*inner, "config", "core.worktree", "tree")
        cls.git(*inner, "add", "a.txt")
        cls.git(*inner, "commit", "-q", "-m", "inner")
        # A signed commit on top, so that `log.showSignature` has a signature to check.
        raw = subprocess.run(["git", *inner, "cat-file", "commit", "HEAD"], env=cls.env,
                             check=True, capture_output=True, timeout=20).stdout
        head, _, message = raw.partition(b"\n\n")
        signed = (head + b"\ngpgsig -----BEGIN PGP SIGNATURE-----\n \n planted\n"
                  b" -----END PGP SIGNATURE-----\n\n" + message)
        sha = subprocess.run(["git", *inner, "hash-object", "-t", "commit", "-w", "--stdin"],
                             env=cls.env, input=signed, check=True, capture_output=True,
                             timeout=20).stdout.decode().strip()
        cls.git(*inner, "update-ref", "HEAD", sha)
        (p / "tree" / "a.txt").write_text("two\n")     # a change of the same size (refute's (1))
        cls.template = top

    @classmethod
    def git(cls, *args):
        subprocess.run(["git", *args], env=cls.env, check=True, timeout=20,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)

    def planted(self, name):
        """A fresh copy of the template with the plant's config; the folder a session is in."""
        top = Path(tempfile.mkdtemp(dir=self.root))
        shutil.copytree(self.template, top, symlinks=True, dirs_exist_ok=True)
        with open(top / "p" / "config", "a") as f:
            for line in PLANTS[name]:
                key, value = line.split("=", 1)
                section, _, var = key.rpartition(".")
                head, _, sub = section.partition(".")
                f.write('[%s "%s"]\n' % (head, sub) if sub else "[%s]\n" % head)
                f.write("\t%s = %s\n" % (var, value.format(**self.values)))
        return top / "p" / "tree"

    def start(self, argv, env, folder, verb):
        try:
            self.marker.unlink()
        except FileNotFoundError:
            pass
        p = subprocess.run(argv, env=env, input=STDIN.get(verb, b""), capture_output=True,
                           timeout=20)
        return p, self.marker.exists()

    def test_each_cell_the_control_then_the_function(self):
        open_rows = []
        for name in PLANTS:
            fired = []
            for verb, form in VERBS.items():
                folder = self.planted(name)
                args = [a.format(wt=folder.parent / "wt") for a in form]
                _, ran = self.start(["git", "-C", str(folder), *args], self.env, folder, verb)
                if ran:
                    fired.append(verb)
                for owner in (False, True) if verb in OWNER_VERBS else (False,):
                    folder = self.planted(name)
                    args = [a.format(wt=folder.parent / "wt") for a in form]
                    argv = gitguard.git_argv(str(folder), args, owner=owner)
                    env = gitguard.git_env(self.env, owner=owner)
                    self.assertEqual("GIT_NO_LAZY_FETCH" in env, not owner)
                    p, ran = self.start(argv, env, folder, verb)
                    with self.subTest(plant=name, verb=verb, owner=owner):
                        self.assertFalse(ran, p.stderr)
                        if verb in GENTLE:
                            self.assertNotIn(str(folder.parent).encode(), p.stdout)
                        else:
                            # 128: git refused the folder; 129: `diff` took it for no checkout.
                            self.assertIn(p.returncode, (128, 129), p.stderr)
                            self.assertIn(b"bare repository" if p.returncode == 128
                                          else b"Not a git repository", p.stderr)
            if not fired:
                open_rows.append(name)
        self.assertEqual(open_rows, list(NO_VERB), "the control ran no verb's plant")

    def test_an_inherited_location_variable_is_dropped(self):
        """Without git_env, GIT_DIR voids `explicit`: the control. With it, git refuses."""
        name, verb = "hook.x.command", "add"
        folder = self.planted(name)
        inherited = dict(self.env, GIT_DIR=str(folder.parent), GIT_WORK_TREE=str(folder))
        argv = gitguard.git_argv(str(folder), VERBS[verb])
        _, ran = self.start(argv, inherited, folder, verb)
        self.assertTrue(ran, "the control: an inherited GIT_DIR voids safe.bareRepository")
        folder = self.planted(name)
        p, ran = self.start(argv, gitguard.git_env(inherited), folder, verb)
        self.assertFalse(ran, p.stderr)
        self.assertEqual(p.returncode, 128, p.stderr)

    def test_a_folder_below_the_plant_is_refused_too(self):
        folder = self.planted("hook.x.command")
        below = folder / "deeper"
        below.mkdir()
        p, ran = self.start(gitguard.git_argv(str(below), VERBS["status"]),
                            gitguard.git_env(self.env), below, "status")
        self.assertFalse(ran)
        self.assertEqual(p.returncode, 128)
        self.assertIn(b"bare repository", p.stderr)


if __name__ == "__main__":
    unittest.main()
