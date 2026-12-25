"""Row ss1-gate-links-reuse-noqueue, R6: every git process started by `agentik_runner.land` and
`agentik_runner.train` carries `GIT_SAFE = ("-c", "core.fsmonitor=false", "-c",
"core.hooksPath=/dev/null", "-c", "safe.bareRepository=explicit")` right after `git`, proved against a real repository with all six
hooks and an fsmonitor script configured in both `.git/config` and `GIT_CONFIG_COUNT`, and by a
fake `git` wrapper logging every argv."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from agentik_runner import land  # noqa: E402

REAL_GIT = shutil.which("git")
SAFE = ("-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
        "-c", "safe.bareRepository=explicit")
HOOK_NAMES = (
    "pre-commit",
    "commit-msg",
    "post-commit",
    "post-merge",
    "post-checkout",
    "reference-transaction",
)
# How a call of settle's own goes on after its two settings (`agentik_core.settle.GIT_ARGS`): a
# landing runs it as a program, and it does not hold the last pair yet.
SETTLES = ["--no-replace-objects", "--no-optional-locks"]


def own(argv):
    """What the recorded `argv` must start with."""
    return SAFE[:4] if argv[4:6] == SETTLES else SAFE


DRIVE_LAND = (
    "import sys\n"
    "from agentik_runner import land\n"
    "sys.exit(land.main(sys.argv[1:]))\n"
)
DRIVE_TRAIN = (
    "import sys\n"
    "from agentik_runner import train\n"
    "sys.exit(train.main(sys.argv[1:]))\n"
)
HYGIENE_SCRIPT = (
    "#!/bin/sh\n"
    'if [ "$1" = "--help" ]; then echo "usage: hygiene [--require-private] [--commits RANGE]"; exit 0; fi\n'
    "exit 0\n"
)
STAMP_MAKEFILE = (
    "STAMP_BASE ?= main\n"
    "check:\n\t@true\n"
    "stamp:\n"
    '\t@sed \'s/"version": "0.1.0"/"version": "0.1.1"/\' plugin/.claude-plugin/plugin.json > plugin/.claude-plugin/plugin.json.t && '
    "mv plugin/.claude-plugin/plugin.json.t plugin/.claude-plugin/plugin.json\n"
)


def _write_exe(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.chmod(path, 0o755)


class PoisonedRepo:
    """A hermetic temp repo with hooks, fsmonitor, and a logging git wrapper."""

    def __init__(self, stamped=False):
        self.top = os.path.realpath(tempfile.mkdtemp(prefix="ss1-gitsafe-"))
        self.home = os.path.join(self.top, "home")
        self.marks = os.path.join(self.top, "marks")
        self.hooks = os.path.join(self.top, "hooks")
        self.bindir = os.path.join(self.top, "bin")
        for d in (self.home, self.marks, self.hooks, self.bindir):
            os.makedirs(d, exist_ok=True)
        self.argv_log = os.path.join(self.top, "git-argv.log")
        self.fsmon = os.path.join(self.top, "fsmonitor.sh")
        _write_exe(
            self.fsmon,
            "#!/bin/sh\n"
            f'echo fsmonitor >> "{self.marks}/fsmonitor"\n'
            'printf "tok\\0"\n',
        )
        for name in HOOK_NAMES:
            _write_exe(
                os.path.join(self.hooks, name),
                f'#!/bin/sh\necho "{name}" >> "{self.marks}/{name}"\nexit 0\n',
            )
        _write_exe(
            os.path.join(self.bindir, "git"),
            "#!/bin/sh\n"
            f'printf "%s\\t%s\\t%s\\t%s\\t%s\\t%s\\t%s\\n" "$1" "$2" "$3" "$4" "$5" "$6" "$#" >> "{self.argv_log}"\n'
            f'exec "{REAL_GIT}" "$@"\n',
        )
        self.clean_env = {
            "HOME": self.home,
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "runner-test",
            "GIT_AUTHOR_EMAIL": "runner-test",
            "GIT_COMMITTER_NAME": "runner-test",
            "GIT_COMMITTER_EMAIL": "runner-test",
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "PYTHONPATH": ROOT,
            "PYTHONDONTWRITEBYTECODE": "1",
            "TMPDIR": self.top,
        }
        self.repo = os.path.join(self.top, "repo")
        self.raw_git(self.top, "init", "-q", "-b", "main", "repo")
        files = {
            ".gitignore": ".claude/worktrees/\n",
            "Makefile": STAMP_MAKEFILE if stamped else "check:\n\t@true\n",
            "scripts/hygiene": HYGIENE_SCRIPT,
            "a.txt": "base\n",
            "b.txt": "base\n",
        }
        if stamped:
            files["plugin/.claude-plugin/plugin.json"] = '{\n  "name": "demo",\n  "version": "0.1.0"\n}\n'
        self.put(self.repo, files)
        os.chmod(os.path.join(self.repo, "scripts", "hygiene"), 0o755)
        self.commit(self.repo, "base")

    def close(self):
        shutil.rmtree(self.top, ignore_errors=True)

    def raw_git(self, cwd, *args):
        return subprocess.run(
            (REAL_GIT,) + args,
            cwd=cwd,
            env=self.clean_env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def put(self, where, files):
        for rel, text in files.items():
            full = os.path.join(where, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as fh:
                fh.write(text)

    def commit(self, where, subject, files=None):
        if files:
            self.put(where, files)
        self.raw_git(where, "add", "-A")
        self.raw_git(where, "commit", "-q", "-m", subject)
        return self.raw_git(where, "rev-parse", "HEAD")

    def add_car(self, branch, files):
        wt = os.path.join(self.top, "wt-" + branch)
        self.raw_git(self.repo, "worktree", "add", "-q", "-b", branch, wt, "main")
        sha = self.commit(wt, "work " + branch, files)
        msg = os.path.join(self.top, "merge-" + branch + ".txt")
        with open(msg, "w", encoding="utf-8") as fh:
            fh.write(f"Merge {branch}: demo change\n")
        return wt, sha, msg

    def poison_config_and_job_env(self):
        self.raw_git(self.repo, "config", "core.hooksPath", self.hooks)
        self.raw_git(self.repo, "config", "core.fsmonitor", self.fsmon)
        return {
            **self.clean_env,
            "PATH": self.bindir + os.pathsep + self.clean_env["PATH"],
            "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": "core.hooksPath",
            "GIT_CONFIG_VALUE_0": self.hooks,
            "GIT_CONFIG_KEY_1": "core.fsmonitor",
            "GIT_CONFIG_VALUE_1": self.fsmon,
        }

    def logged_argvs(self):
        if not os.path.exists(self.argv_log):
            return []
        with open(self.argv_log, encoding="utf-8") as fh:
            return [line.rstrip("\n").split("\t") for line in fh if line.strip()]


class LandGitSafeTest(unittest.TestCase):
    def test_r6_landing_runs_no_hook_or_fsmonitor_and_logs_git_safe_on_every_argv(self):
        fx = PoisonedRepo(stamped=True)
        self.addCleanup(fx.close)
        _, sha, msg = fx.add_car("feat", {"a.txt": "feat\n"})
        # Advance main on an unrelated file so plan_merge, git_bytes, do_merge and do_stamp all run.
        fx.commit(fx.repo, "main advances", {"b.txt": "main-moved\n"})
        # Add a nested directory lookup path (a sibling worktree) so worktrees() and nested() run.
        fx.add_car("side", {"b.txt": "side\n"})
        job_env = fx.poison_config_and_job_env()
        # The landing's Python imports the runner from this checkout, and leaves no bytecode in it.
        subprocess.run([sys.executable, "-c", "import sys; assert sys.dont_write_bytecode"],
                       env=job_env, check=True)

        p = subprocess.run(
            [sys.executable, "-c", DRIVE_LAND, fx.repo, "feat", sha, msg],
            cwd=fx.top,
            env=job_env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(
            getattr(land, "GIT_SAFE", None),
            SAFE,
        )
        self.assertEqual(os.listdir(fx.marks), [])
        argvs = fx.logged_argvs()
        self.assertGreater(len(argvs), 10)
        for argv in argvs:
            self.assertEqual(tuple(argv[:len(own(argv))]), own(argv), argv)

        # Non-git programs passed to land.run are untouched.
        arg_out = os.path.join(fx.top, "non-git.json")
        rc = land.run(
            fx.top,
            sys.executable,
            "-c",
            f"import json, sys; open({arg_out!r}, 'w').write(json.dumps(sys.argv[1:]))",
            "alpha",
            "beta",
        )
        self.assertEqual(rc, 0)
        with open(arg_out, encoding="utf-8") as fh:
            self.assertEqual(json.loads(fh.read()), ["alpha", "beta"])

    def test_m34_a_worktree_nested_under_the_landed_one_is_read_with_git_safe(self):
        """ss1-...-2 R4, M34: `nested`'s status read of a worktree under the landed one carries
        `GIT_SAFE`; the landing is refused and runs no hook or fsmonitor."""
        fx = PoisonedRepo()
        self.addCleanup(fx.close)
        wt, sha, msg = fx.add_car("feat", {"a.txt": "feat\n"})
        inner = os.path.join(wt, "inner")
        fx.raw_git(fx.repo, "worktree", "add", "-q", "-b", "inner", inner, "main")
        job_env = fx.poison_config_and_job_env()
        p = subprocess.run(
            [sys.executable, "-c", DRIVE_LAND, fx.repo, "feat", sha, msg],
            cwd=fx.top,
            env=job_env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("holds other worktrees", p.stdout + p.stderr)
        self.assertIn(inner + ": clean", p.stdout + p.stderr)    # nested's status read ran
        for argv in fx.logged_argvs():
            self.assertEqual(tuple(argv[:len(own(argv))]), own(argv), argv)
        self.assertEqual(os.listdir(fx.marks), [])

    def test_r6_two_car_batch_merge_runs_no_hook_or_fsmonitor_and_logs_git_safe_on_every_argv(self):
        fx = PoisonedRepo(stamped=True)
        self.addCleanup(fx.close)
        _, sha1, msg1 = fx.add_car("one", {"a.txt": "one\n"})
        _, sha2, msg2 = fx.add_car("two", {"b.txt": "two\n"})
        job_env = fx.poison_config_and_job_env()

        p = subprocess.run(
            [sys.executable, "-c", DRIVE_TRAIN, fx.repo, "one", sha1, msg1, "two", sha2, msg2],
            cwd=fx.top,
            env=job_env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(os.listdir(fx.marks), [])
        argvs = fx.logged_argvs()
        self.assertGreater(len(argvs), 20)
        for argv in argvs:
            self.assertEqual(tuple(argv[:len(own(argv))]), own(argv), argv)


class GraftAdviceTest(unittest.TestCase):
    """s2-gate-graft-advice R1, R10 (M13): the rule's output names GIT_ADVICE=0 beside its two
    settings, whatever the caller held of it."""

    def test_the_rule_names_git_advice_zero(self):
        for held in ({}, {"GIT_ADVICE": "1"}, {"GIT_ADVICE": ""}):
            with self.subTest(held=held):
                out = land.sanitized_git_env(dict(held, PATH="/usr/bin:/bin"))
                self.assertEqual(out["GIT_ADVICE"], "0")
                self.assertEqual(land.git_env(dict(held, PATH="/usr/bin:/bin"))["GIT_ADVICE"],
                                 "0")
        self.assertEqual(land.sanitized_git_env({}, {"GIT_ADVICE": "1"})["GIT_ADVICE"], "0")


if __name__ == "__main__":
    unittest.main()
