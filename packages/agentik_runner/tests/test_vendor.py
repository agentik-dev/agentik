"""scripts/vendor: the copy of the core into a consumer, its pin, its list and its check.

Each test builds a scratch core repository (this checkout's scripts/vendor and a
small agentik_runner/ committed in it) and a scratch consumer under a temp folder,
with a temp HOME and no system git config; nothing reads or writes the live home.
"""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
VENDOR = os.path.join(ROOT, "scripts", "vendor")
FOLDER = os.path.join("plugin", "lib", "agentik_runner")
LIST = os.path.join("scripts", "runner.sha256")

INIT = '"""a scratch core."""\n\n__version__ = "9.8.7"\n'
ALPHA = "def alpha():\n    return 1\n"
BETA = "def beta():\n    return 2\n"


class VendorBase(unittest.TestCase):
    """The scratch core and consumer, and the helpers; no test of its own."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="vendor-test-")
        self.addCleanup(shutil.rmtree, self.tmp)
        home = os.path.join(self.tmp, "home")
        os.mkdir(home)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update({
            "HOME": home,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "runner test",
            "GIT_AUTHOR_EMAIL": "runner-test",
            "GIT_COMMITTER_NAME": "runner test",
            "GIT_COMMITTER_EMAIL": "runner-test",
        })
        self.env = env
        self.core = os.path.join(self.tmp, "core")
        self.consumer = os.path.join(self.tmp, "consumer")
        self.make_core()
        self.make_consumer()

    # -- helpers

    def git(self, cwd, *args):
        return subprocess.run(["git", "-C", cwd] + list(args), env=self.env, check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True).stdout.strip()

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def commit(self, repo, message="change"):
        self.git(repo, "add", ".")
        self.git(repo, "commit", "-q", "-m", message)
        return self.git(repo, "rev-parse", "HEAD")

    def make_core(self):
        self.git(self.tmp, "init", "-q", "-b", "main", "core")
        os.makedirs(os.path.join(self.core, "scripts"))
        shutil.copy2(VENDOR, os.path.join(self.core, "scripts", "vendor"))
        self.write(os.path.join(self.core, "agentik_runner", "__init__.py"), INIT)
        self.write(os.path.join(self.core, "agentik_runner", "alpha.py"), ALPHA)
        self.write(os.path.join(self.core, "README.md"), "core\n")
        self.sha = self.commit(self.core, "core")

    def make_consumer(self):
        self.git(self.tmp, "init", "-q", "-b", "main", "consumer")
        self.write(os.path.join(self.consumer, "plugin", "lib", "tool", "__init__.py"), "")
        self.write(os.path.join(self.consumer, "scripts", "keep"), "")
        self.commit(self.consumer, "consumer")

    def vendor(self, *args):
        script = os.path.join(self.core, "scripts", "vendor")
        return subprocess.run([sys.executable, script] + list(args), env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True)

    def path(self, *parts):
        return os.path.join(self.consumer, *parts)

    def read(self, *parts):
        with open(self.path(*parts)) as f:
            return f.read()

    def snapshot(self, top):
        out = {}
        for dirpath, dirnames, filenames in os.walk(top):
            dirnames[:] = [d for d in dirnames if d != ".git"]
            for name in filenames + dirnames:
                p = os.path.join(dirpath, name)
                rel = os.path.relpath(p, top)
                if os.path.islink(p):
                    out[rel] = ("link", os.readlink(p))
                elif os.path.isdir(p):
                    out[rel] = ("dir",)
                else:
                    try:
                        with open(p, "rb") as f:
                            out[rel] = ("file", f.read(), os.stat(p).st_mode & 0o777)
                    except PermissionError:
                        try:
                            out[rel] = ("unreadable", os.stat(p).st_mode & 0o777)
                        except PermissionError:
                            out[rel] = ("unsearchable",)
        return out

    def assertRefused(self, *args, top=None):
        top = top or self.consumer
        before = self.snapshot(top)
        r = self.vendor(*args)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertTrue(r.stderr.strip())
        self.assertEqual(self.snapshot(top), before)
        return r


class VendorTest(VendorBase):
    # -- refusals: exit 2, nothing written

    def test_refuses_usage(self):
        self.assertRefused()
        self.assertRefused("--bogus", self.consumer)
        self.assertRefused(self.consumer, self.consumer)
        self.assertRefused("--rev")
        self.assertRefused("--rev", "-x", self.consumer)

    def test_refuses_a_folder_that_is_no_checkout_top(self):
        self.assertRefused(os.path.join(self.consumer, "plugin"))
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(os.path.join(plain, "plugin", "lib"))
        self.assertRefused(plain, top=plain)
        self.assertRefused(os.path.join(self.tmp, "absent"))

    def test_refuses_the_core_itself(self):
        os.makedirs(os.path.join(self.core, "plugin", "lib"))
        self.assertRefused(self.core, top=self.core)
        self.git(self.core, "worktree", "add", "-q", "wt", "-b", "wt")
        wt = os.path.join(self.core, "wt")
        os.makedirs(os.path.join(wt, "plugin", "lib"))
        self.assertRefused(wt, top=self.core)

    def test_refuses_a_consumer_without_plugin_lib(self):
        shutil.rmtree(self.path("plugin"))
        self.assertRefused(self.consumer)
        self.assertRefused("--check", self.consumer)

    def test_refuses_a_rev_that_is_no_commit(self):
        self.assertRefused("--rev", "no-such-ref", self.consumer)
        tree = self.git(self.core, "rev-parse", "HEAD^{tree}")
        self.assertRefused("--rev", tree, self.consumer)
        self.assertRefused("--check", "--rev", "0" * 40, self.consumer)

    def test_refuses_a_link_where_a_file_goes(self):
        os.makedirs(self.path(FOLDER))
        target = os.path.join(self.tmp, "elsewhere.py")
        self.write(target, "x = 1\n")
        os.symlink(target, self.path(FOLDER, "alpha.py"))
        self.assertRefused(self.consumer)
        os.remove(self.path(FOLDER, "alpha.py"))
        os.symlink(target, self.path(LIST))
        self.assertRefused(self.consumer)
        os.remove(self.path(LIST))
        os.symlink(target, self.path(FOLDER, "PIN"))
        self.assertRefused(self.consumer)

    def test_refuses_a_linked_folder(self):
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.makedirs(elsewhere)
        os.symlink(elsewhere, self.path(FOLDER))
        self.assertRefused(self.consumer)
        self.assertEqual(os.listdir(elsewhere), [])

    # -- the copy

    def test_copy_writes_modules_pin_and_list(self):
        r = self.vendor(self.consumer)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(os.listdir(self.path(FOLDER))), ["PIN", "__init__.py", "alpha.py"])
        self.assertEqual(self.read(FOLDER, "__init__.py"), INIT)
        self.assertEqual(self.read(FOLDER, "alpha.py"), ALPHA)
        for name in ("PIN", "__init__.py", "alpha.py"):
            self.assertEqual(os.stat(self.path(FOLDER, name)).st_mode & 0o777, 0o644)
        self.assertEqual(self.read(FOLDER, "PIN"), "agentik-runner 9.8.7 %s\n" % self.sha)
        lines = self.read(LIST).splitlines()
        paths = [line.split("  ", 1)[1] for line in lines]
        self.assertEqual(paths, sorted(paths))
        self.assertEqual(paths, ["plugin/lib/agentik_runner/PIN",
                                 "plugin/lib/agentik_runner/__init__.py",
                                 "plugin/lib/agentik_runner/alpha.py"])
        for line in lines:
            digest, rel = line.split("  ", 1)
            with open(self.path(rel), "rb") as f:
                self.assertEqual(digest, hashlib.sha256(f.read()).hexdigest())
        s = subprocess.run(["shasum", "-a", "256", "-c", LIST], cwd=self.consumer,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(s.returncode, 0, s.stdout)

    def test_second_copy_is_idempotent(self):
        self.assertEqual(self.vendor(self.consumer).returncode, 0)
        before = self.snapshot(self.consumer)
        stamps = {n: os.stat(self.path(FOLDER, n)).st_mtime_ns for n in os.listdir(self.path(FOLDER))}
        r = self.vendor(self.consumer)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.snapshot(self.consumer), before)
        self.assertEqual({n: os.stat(self.path(FOLDER, n)).st_mtime_ns for n in os.listdir(self.path(FOLDER))}, stamps)

    def test_stale_module_removed_and_rev_honoured(self):
        self.write(os.path.join(self.core, "agentik_runner", "beta.py"), BETA)
        second = self.commit(self.core, "beta")
        self.assertEqual(self.vendor(self.consumer).returncode, 0)
        self.assertEqual(self.read(FOLDER, "beta.py"), BETA)
        r = self.vendor("--rev", self.sha, self.consumer)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(self.path(FOLDER, "beta.py")))
        self.assertEqual(self.read(FOLDER, "PIN"), "agentik-runner 9.8.7 %s\n" % self.sha)
        self.assertNotIn("beta.py", self.read(LIST))
        self.assertEqual(self.vendor("--rev", second[:10], self.consumer).returncode, 0)
        self.assertEqual(self.read(FOLDER, "PIN"), "agentik-runner 9.8.7 %s\n" % second)

    def test_pin_reads_the_commits_version(self):
        self.write(os.path.join(self.core, "agentik_runner", "__init__.py"), INIT.replace("9.8.7", "9.9.0"))
        second = self.commit(self.core, "version")
        self.assertEqual(self.vendor(self.consumer).returncode, 0)
        self.assertEqual(self.read(FOLDER, "PIN"), "agentik-runner 9.9.0 %s\n" % second)
        self.assertEqual(self.vendor("--rev", self.sha, self.consumer).returncode, 0)
        self.assertEqual(self.read(FOLDER, "PIN"), "agentik-runner 9.8.7 %s\n" % self.sha)

    def test_version_from_any_simple_assignment(self):
        for text, version in (('__version__: str = "9.9.1"\n', "9.9.1"),
                              ('__version__ = VERSION = "9.9.2"\n', "9.9.2"),
                              ('__version__ = "0.0.1"\n__version__ = "9.9.3"\n', "9.9.3")):
            with self.subTest(text=text):
                self.write(os.path.join(self.core, "agentik_runner", "__init__.py"), text)
                sha = self.commit(self.core, text)
                r = self.vendor(self.consumer)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(self.read(FOLDER, "PIN"), "agentik-runner %s %s\n" % (version, sha))

    def test_refuses_a_commit_without_a_version_string(self):
        for text in ('"""no version."""\n', "__version__ = 1\n", '__version__ = "1 2"\n',
                     "__version__ = get()\n", "def (:\n"):
            with self.subTest(text=text):
                self.write(os.path.join(self.core, "agentik_runner", "__init__.py"), text)
                self.commit(self.core, text)
                r = self.assertRefused(self.consumer)
                self.assertEqual(len(r.stderr.splitlines()), 1, r.stderr)
                self.assertIn("__version__", r.stderr)

    def test_uncommitted_edit_in_the_core_is_not_copied(self):
        self.write(os.path.join(self.core, "agentik_runner", "alpha.py"), "BROKEN = True\n")
        self.write(os.path.join(self.core, "agentik_runner", "gamma.py"), "untracked = 1\n")
        self.assertEqual(self.vendor(self.consumer).returncode, 0)
        self.assertEqual(self.read(FOLDER, "alpha.py"), ALPHA)
        self.assertFalse(os.path.exists(self.path(FOLDER, "gamma.py")))
        self.assertEqual(self.read(FOLDER, "PIN"), "agentik-runner 9.8.7 %s\n" % self.sha)

    def test_default_rev_is_main_not_the_cores_head(self):
        self.git(self.core, "checkout", "-q", "-b", "side")
        self.write(os.path.join(self.core, "agentik_runner", "beta.py"), BETA)
        self.commit(self.core, "side")
        self.assertEqual(self.vendor(self.consumer).returncode, 0)
        self.assertFalse(os.path.exists(self.path(FOLDER, "beta.py")))
        self.assertEqual(self.read(FOLDER, "PIN"), "agentik-runner 9.8.7 %s\n" % self.sha)

    def test_bytes_are_the_blobs_not_an_archive_rendering(self):
        self.write(os.path.join(self.core, ".gitattributes"),
                   "agentik_runner/alpha.py export-subst\nagentik_runner/beta.py export-ignore\n")
        self.write(os.path.join(self.core, "agentik_runner", "alpha.py"), "SHA = '$Format:%H$'\n")
        self.write(os.path.join(self.core, "agentik_runner", "beta.py"), BETA)
        self.commit(self.core, "attributes")
        self.assertEqual(self.vendor(self.consumer).returncode, 0)
        self.assertEqual(self.read(FOLDER, "alpha.py"), "SHA = '$Format:%H$'\n")
        self.assertEqual(self.read(FOLDER, "beta.py"), BETA)

    def test_refuses_a_link_in_the_commit(self):
        os.symlink("alpha.py", os.path.join(self.core, "agentik_runner", "link.py"))
        sha = self.commit(self.core, "link")
        self.assertRefused("--rev", sha, self.consumer)

    def test_whole_tree_with_subpackages_and_data_files(self):
        self.write(os.path.join(self.core, "agentik_runner", "sub", "__init__.py"), "")
        self.write(os.path.join(self.core, "agentik_runner", "sub", "deep.py"), BETA)
        self.write(os.path.join(self.core, "agentik_runner", "py.typed"), "")
        second = self.commit(self.core, "tree")
        self.assertEqual(self.vendor(self.consumer).returncode, 0)
        self.assertEqual(self.read(FOLDER, "sub", "deep.py"), BETA)
        self.assertTrue(os.path.isfile(self.path(FOLDER, "py.typed")))
        self.assertEqual(self.vendor("--check", self.consumer).returncode, 0)
        self.assertIn("plugin/lib/agentik_runner/sub/deep.py", self.read(LIST))
        s = subprocess.run(["shasum", "-a", "256", "-c", LIST], cwd=self.consumer, stdout=subprocess.PIPE)
        self.assertEqual(s.returncode, 0)
        os.remove(self.path(FOLDER, "sub", "deep.py"))
        self.write(self.path(FOLDER, "notes.txt"), "x")
        r = self.vendor("--check", self.consumer)
        self.assertEqual(r.stdout.splitlines(), ["behind plugin/lib/agentik_runner/sub/deep.py",
                                                 "extra plugin/lib/agentik_runner/notes.txt"])
        self.assertEqual(self.vendor("--rev", self.sha, self.consumer).returncode, 0)
        self.assertFalse(os.path.exists(self.path(FOLDER, "sub", "deep.py")))
        self.assertFalse(os.path.exists(self.path(FOLDER, "notes.txt")))
        self.assertEqual(self.vendor("--check", "--rev", self.sha, self.consumer).returncode, 0)

    def test_refuses_a_tree_entry_it_does_not_copy(self):
        for rel in ("PIN", os.path.join("__pycache__", "x.pyc")):
            with self.subTest(rel=rel):
                path = os.path.join(self.core, "agentik_runner", rel)
                self.write(path, "x")
                sha = self.commit(self.core, rel)
                r = self.assertRefused("--rev", sha, self.consumer)
                self.assertIn(rel.split(os.sep)[0], r.stderr)
                os.remove(path)
                self.commit(self.core, "drop")
        os.symlink("../README.md", os.path.join(self.core, "agentik_runner", "data.txt"))
        sha = self.commit(self.core, "link")
        self.assertIn("data.txt", self.assertRefused("--rev", sha, self.consumer).stderr)

    def test_refuses_a_link_in_a_subfolder(self):
        self.write(os.path.join(self.core, "agentik_runner", "sub", "deep.py"), BETA)
        self.commit(self.core, "sub")
        os.makedirs(self.path(FOLDER))
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.makedirs(elsewhere)
        os.symlink(elsewhere, self.path(FOLDER, "sub"))
        self.assertRefused(self.consumer)
        self.assertRefused("--check", self.consumer)

    def new_version(self):
        self.assertEqual(self.vendor(self.consumer).returncode, 0)
        self.write(os.path.join(self.core, "agentik_runner", "__init__.py"), INIT.replace("9.8.7", "9.9.9"))
        self.write(os.path.join(self.core, "agentik_runner", "beta.py"), BETA)
        return self.commit(self.core, "new version")

    @unittest.skipIf(os.geteuid() == 0, "root writes a mode-555 folder")
    def test_a_failed_copy_leaves_the_target_and_pin(self):
        for folder in (os.path.join("plugin", "lib"), "scripts"):
            with self.subTest(folder=folder):
                self.new_version()
                before = self.snapshot(self.consumer)
                os.chmod(self.path(folder), 0o555)
                self.addCleanup(os.chmod, self.path(folder), 0o755)
                r = self.vendor(self.consumer)
                os.chmod(self.path(folder), 0o755)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertEqual(len(r.stderr.splitlines()), 1, r.stderr)
                self.assertNotIn("Traceback", r.stderr)
                self.assertIn(self.path(folder), r.stderr)
                self.assertEqual(self.snapshot(self.consumer), before)
                self.assertEqual(self.read(FOLDER, "PIN"), "agentik-runner 9.8.7 %s\n" % self.sha)
                self.git(self.core, "reset", "-q", "--hard", self.sha)

    @unittest.skipIf(os.geteuid() == 0, "root reads a mode-000 file")
    def test_an_unreadable_old_module_is_replaced(self):
        second = self.new_version()
        os.chmod(self.path(FOLDER, "__init__.py"), 0)
        r = self.vendor(self.consumer)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read(FOLDER, "PIN"), "agentik-runner 9.9.9 %s\n" % second)
        self.assertEqual(self.read(FOLDER, "beta.py"), BETA)
        s = subprocess.run(["shasum", "-a", "256", "-c", LIST], cwd=self.consumer, stdout=subprocess.PIPE)
        self.assertEqual(s.returncode, 0)
        self.assertEqual(sorted(n for n in os.listdir(self.path("plugin", "lib"))), ["agentik_runner", "tool"])

    # -- the check

    def check(self, *args):
        before = self.snapshot(self.consumer)
        r = self.vendor("--check", *(list(args) + [self.consumer]))
        self.assertEqual(self.snapshot(self.consumer), before, "--check wrote")
        return r

    def test_check_all_match(self):
        self.assertEqual(self.vendor(self.consumer).returncode, 0)
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(r.stdout.splitlines()), 1)
        self.assertIn(self.sha[:12], r.stdout)

    def test_check_before_any_copy(self):
        r = self.check()
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.splitlines(), [
            "behind plugin/lib/agentik_runner/PIN",
            "behind plugin/lib/agentik_runner/__init__.py",
            "behind plugin/lib/agentik_runner/alpha.py",
            "unlisted plugin/lib/agentik_runner/PIN",
            "unlisted plugin/lib/agentik_runner/__init__.py",
            "unlisted plugin/lib/agentik_runner/alpha.py",
        ])

    def test_check_behind_after_a_new_commit_and_an_edit(self):
        self.assertEqual(self.vendor(self.consumer).returncode, 0)
        self.write(os.path.join(self.core, "agentik_runner", "beta.py"), BETA)
        self.commit(self.core, "beta")
        r = self.check()
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.splitlines(), [
            "behind plugin/lib/agentik_runner/PIN",
            "behind plugin/lib/agentik_runner/beta.py",
            "behind scripts/runner.sha256",
            "unlisted plugin/lib/agentik_runner/beta.py",
        ])
        r = self.check("--rev", self.sha)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.write(self.path(FOLDER, "alpha.py"), "edited = 1\n")
        r = self.check("--rev", self.sha)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.splitlines(), ["behind plugin/lib/agentik_runner/alpha.py"])

    def test_check_extra_and_unlisted(self):
        self.assertEqual(self.vendor(self.consumer).returncode, 0)
        self.write(self.path(FOLDER, "old.py"), "old = 1\n")
        with open(self.path(LIST)) as f:
            lines = f.read().splitlines()
        lines = [l for l in lines if not l.endswith("/alpha.py")]
        lines.append("0" * 64 + "  plugin/lib/agentik_runner/old.py")
        self.write(self.path(LIST), "\n".join(sorted(lines, key=lambda l: l.split("  ", 1)[1])) + "\n")
        r = self.check()
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.splitlines(), [
            "unlisted plugin/lib/agentik_runner/alpha.py",
            "unlisted plugin/lib/agentik_runner/old.py",
            "extra plugin/lib/agentik_runner/old.py",
        ])
        self.assertEqual(self.vendor(self.consumer).returncode, 0)
        self.assertFalse(os.path.exists(self.path(FOLDER, "old.py")))
        self.assertEqual(self.check().returncode, 0)

    @unittest.skipIf(os.geteuid() == 0, "root reads a mode-000 file")
    def test_check_names_an_unreadable_file(self):
        self.assertEqual(self.vendor(self.consumer).returncode, 0)
        os.chmod(self.path(FOLDER, "alpha.py"), 0)
        r = self.check()
        self.assertEqual((r.returncode, r.stdout), (1, "unreadable plugin/lib/agentik_runner/alpha.py\n"))
        self.assertNotIn("Traceback", r.stderr)
        os.chmod(self.path(FOLDER, "alpha.py"), 0o644)
        os.chmod(self.path(LIST), 0)
        r = self.check()
        self.assertEqual((r.returncode, r.stdout), (1, "unreadable scripts/runner.sha256\n"))
        self.assertNotIn("Traceback", r.stderr)

    def test_check_compares_mode(self):
        self.assertEqual(self.vendor(self.consumer).returncode, 0)
        os.chmod(self.path(FOLDER, "alpha.py"), 0o755)
        os.chmod(self.path(LIST), 0o600)
        r = self.check()
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.splitlines(), ["behind plugin/lib/agentik_runner/alpha.py",
                                                 "behind scripts/runner.sha256"])
        self.assertEqual(self.vendor(self.consumer).returncode, 0)
        self.assertEqual(self.check().returncode, 0)

    def test_check_ignores_bytecode(self):
        self.assertEqual(self.vendor(self.consumer).returncode, 0)
        r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, 'plugin/lib'); import agentik_runner.alpha"],
                           cwd=self.consumer, env=self.env)
        self.assertEqual(r.returncode, 0)
        self.write(self.path(FOLDER, "__pycache__", "alpha.cpython-39.pyc"), "bytecode")
        self.assertEqual(self.check().returncode, 0)
        self.assertEqual(self.vendor(self.consumer).returncode, 0)
        self.assertTrue(os.path.isfile(self.path(FOLDER, "__pycache__", "alpha.cpython-39.pyc")))
        self.assertNotIn("__pycache__", self.read(LIST))


if __name__ == "__main__":
    unittest.main()
