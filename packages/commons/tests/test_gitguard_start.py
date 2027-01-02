"""Row s1-git-embedded-bare-repository, design D1: the one git start's arguments and environment.

The function starts nothing; each caller keeps its own timeout, output and failure policy."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from agentik_core import gitguard  # noqa: E402

READ = ["-c", "safe.bareRepository=explicit", "-c", "core.fsmonitor=false",
        "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgSign=false",
        "-c", "log.showSignature=false"]


class Argv(unittest.TestCase):
    def test_a_read_in_a_folder_takes_every_setting(self):
        self.assertEqual(gitguard.git_argv("/w", ["status", "-z"]),
                         ["git", "-C", "/w", *READ, "status", "-z"])

    def test_no_folder_leaves_the_caller_cwd(self):
        self.assertEqual(gitguard.git_argv(None, ("rev-parse", "HEAD")),
                         ["git", *READ, "rev-parse", "HEAD"])

    def test_a_path_object_is_a_folder(self):
        self.assertEqual(gitguard.git_argv(Path("/w"), ["log"])[:3], ["git", "-C", "/w"])

    def test_the_options_come_before_the_verb(self):
        argv = gitguard.git_argv("/w", ["-c", "x.y=z", "diff"])
        self.assertEqual(argv[-3:], ["-c", "x.y=z", "diff"])
        self.assertLess(argv.index("safe.bareRepository=explicit"), argv.index("x.y=z"))

    def test_an_owner_commit_keeps_the_owner_signing_and_hooks(self):
        argv = gitguard.git_argv("/w", ["commit", "-m", "x"], owner=True)
        self.assertEqual(argv, ["git", "-C", "/w",
                                "-c", "safe.bareRepository=explicit", "-c", "core.fsmonitor=false",
                                "-c", "log.showSignature=false", "commit", "-m", "x"])
        self.assertNotIn("commit.gpgSign=false", argv)
        self.assertNotIn("core.hooksPath=/dev/null", argv)

    def test_the_settings_are_the_published_tuples(self):
        self.assertEqual(gitguard.GIT_READ_SETTINGS,
                         ("safe.bareRepository=explicit", "core.fsmonitor=false",
                          "core.hooksPath=/dev/null", "commit.gpgSign=false",
                          "log.showSignature=false"))
        self.assertEqual(gitguard.GIT_OWNER_SETTINGS,
                         ("safe.bareRepository=explicit", "core.fsmonitor=false",
                          "log.showSignature=false"))


class Env(unittest.TestCase):
    BASE = {"PATH": "/bin", "GIT_DIR": "/x/.git", "GIT_WORK_TREE": "/x",
            "GIT_INDEX_FILE": "/x/.git/i", "GIT_CEILING_DIRECTORIES": "/", "GIT_AUTHOR_NAME": "A",
            "GIT_CONFIG_GLOBAL": "/dev/null"}

    def test_every_location_variable_goes(self):
        env = dict(self.BASE, **{name: "v" for name in gitguard.GIT_LOCATION_VARS})
        out = gitguard.git_env(env)
        self.assertFalse(set(out) & set(gitguard.GIT_LOCATION_VARS))
        self.assertEqual(out["PATH"], "/bin")
        self.assertEqual(out["GIT_AUTHOR_NAME"], "A")
        self.assertEqual(out["GIT_CONFIG_GLOBAL"], "/dev/null")

    def test_the_input_is_not_changed(self):
        env = dict(self.BASE)
        gitguard.git_env(env)
        self.assertEqual(env, self.BASE)

    def test_a_named_variable_stays(self):
        out = gitguard.git_env(self.BASE, keep=("GIT_INDEX_FILE",))
        self.assertEqual(out["GIT_INDEX_FILE"], "/x/.git/i")
        self.assertNotIn("GIT_DIR", out)

    def test_a_kept_name_outside_the_list_is_refused(self):
        with self.assertRaises(ValueError):
            gitguard.git_env(self.BASE, keep=("GIT_AUTHOR_NAME",))

    def test_no_global_option_newer_than_git_2_38(self):
        """A git before 2.44 refuses `--no-lazy-fetch` (129): no start passes an option."""
        for owner in (False, True):
            argv = gitguard.git_argv("/w", ["status"], owner=owner)
            self.assertEqual([a for a in argv[1:] if a.startswith("--")], [])

    def test_a_read_asks_no_remote_through_the_environment(self):
        self.assertEqual(gitguard.git_env(self.BASE)["GIT_NO_LAZY_FETCH"], "1")
        self.assertEqual(gitguard.git_env({"GIT_NO_LAZY_FETCH": "0"})["GIT_NO_LAZY_FETCH"], "1")

    def test_an_owner_call_may_fetch_as_its_caller_lets_it(self):
        self.assertNotIn("GIT_NO_LAZY_FETCH", gitguard.git_env(self.BASE, owner=True))
        self.assertEqual(gitguard.git_env({"GIT_NO_LAZY_FETCH": "1"}, owner=True),
                         {"GIT_NO_LAZY_FETCH": "1"})

    def test_no_environment_reads_the_process(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"GIT_DIR": "/y", "KEEP_ME": "1"}):
            out = gitguard.git_env()
        self.assertNotIn("GIT_DIR", out)
        self.assertEqual(out["KEEP_ME"], "1")


if __name__ == "__main__":
    unittest.main()
