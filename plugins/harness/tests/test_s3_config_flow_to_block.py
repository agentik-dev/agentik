"""Row s3-config-flow-to-block: `agentik init --upgrade [DIR]` and `agentik doctor --fix [DIR]`
rewrite one repository's flow-form `.claude/agentik/config.yaml` as block YAML, and plain `doctor`
warns of such a file. These tests prove the harness draft spec record 29, statements 29.1 to 29.7,
each named by the test that cites it. Every repository is made up, in a temp folder; the process
listing is `inbox.HOST`'s, replaced, so no test reads this process's ancestors."""

import io
import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentik_suite import inbox
from agentik_suite.cli import main as suite_main

LAUNCHER = Path(__file__).resolve().parents[1] / "plugin" / "bin" / "agentik-harness"
SYSTEM_PATH = "/usr/bin:/bin"
PERSON = ["zsh", "login"]
REL = ".claude/agentik/config.yaml"
OLD = "# ours\nsession:\n  c: {a: 1, b: x}  # why\nstructural: [one, 'two, #3']\n"
NEW = ("# ours\nsession:\n  c:  # why\n    a: 1\n    b: x\nstructural:\n  - one\n"
       "  - 'two, #3'\n")
VERBS = (("init", "--upgrade"), ("doctor", "--fix"))


class Base(unittest.TestCase):

    def setUp(self):
        super().setUp()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="s3-flow-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.repo = os.path.join(self.tmp, "quince")
        self.below = os.path.join(self.repo, "a", "b")
        self.bare = os.path.join(self.tmp, "bare")
        for d in (self.home, self.below, self.bare):
            os.makedirs(d)
        self.git("init", "-q")
        self.put(OLD)
        self.ancestors(PERSON)

    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        return subprocess.run(["git", "-C", self.repo] + list(args), env=env, check=True,
                              capture_output=True, text=True).stdout

    def ancestors(self, names):
        patch = mock.patch.dict(inbox.HOST, {"ancestors": lambda: names and list(names)})
        patch.start()
        self.addCleanup(patch.stop)

    def put(self, text, rel=REL):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def get(self, rel=REL):
        with open(os.path.join(self.repo, rel), encoding="utf-8") as fh:
            return fh.read()

    def env(self, **more):
        env = {"HOME": self.home, "PATH": SYSTEM_PATH, "AGENTIK_SKIP_SOURCE_PULL": "1",
               "XDG_CACHE_HOME": os.path.join(self.tmp, "cache"),
               "XDG_STATE_HOME": os.path.join(self.tmp, "state"),
               "XDG_CONFIG_HOME": os.path.join(self.tmp, "config")}
        env.update(more)
        return env

    def run_at(self, cwd, *words, **more):
        out, err = io.StringIO(), io.StringIO()
        old = os.getcwd()
        os.chdir(cwd)
        try:
            rc = suite_main(list(words), env=self.env(**more), out=out, err=err)
        finally:
            os.chdir(old)
        return rc, out.getvalue(), err.getvalue()


class A4TheVerbs(Base):

    def test_both_verbs_write_in_a_repository_below_its_top_and_by_dir(self):
        """Statements 29.1 and 29.2."""
        for verb in VERBS:
            for cwd, words in ((self.repo, ()), (self.below, ()), (self.bare, (self.repo,)),
                               (self.bare, ("../quince/a",))):
                with self.subTest(verb=verb, cwd=cwd, words=words):
                    self.put(OLD)
                    rc, out, err = self.run_at(cwd, *(verb + words))
                    self.assertEqual((rc, self.get()), (0, NEW), out + err)
                    self.assertIn("othing is staged or committed", out)
                    self.assertIn("  c: {a: 1, b: x}  # why", out)
                    self.assertIn("    a: 1", out)

    def test_it_writes_nothing_else_and_stages_nothing(self):
        """Statement 29.2."""
        self.git("add", REL)
        os.chmod(os.path.join(self.repo, REL), 0o600)
        was = sorted(os.walk(self.repo))
        index = self.git("ls-files", "-s")
        self.assertEqual(self.run_at(self.repo, "init", "--upgrade")[0], 0)
        self.assertEqual(self.git("ls-files", "-s"), index)
        now = [(d, f, [n for n in names if d != self.repo + "/.git"]) for d, f, names in
               sorted(os.walk(self.repo))]
        self.assertEqual(now, [(d, f, [n for n in names if d != self.repo + "/.git"])
                               for d, f, names in was])
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.repo, REL)).st_mode), 0o600)

    def test_a_dry_run_prints_the_lines_and_writes_nothing(self):
        """Statement 29.3."""
        for verb in VERBS:
            for cwd in (self.repo, self.below):
                with self.subTest(verb=verb, cwd=cwd):
                    rc, out, err = self.run_at(cwd, *(verb + ("--dry-run",)))
                    self.assertEqual((rc, self.get()), (0, OLD), out + err)
                    self.assertIn("Nothing is written", out)
                    for line in ("  c: {a: 1, b: x}  # why", "  c:  # why", "    b: x",
                                 "structural: [one, 'two, #3']", "  - 'two, #3'"):
                        self.assertIn(line + "\n", out)
                    self.assertNotIn("ours", out)

    def test_json(self):
        for verb in VERBS:
            for dry in (True, False):
                with self.subTest(verb=verb, dry=dry):
                    self.put(OLD)
                    rc, out, err = self.run_at(self.repo, *(verb + ("--json",) + (("--dry-run",) if dry else ())))
                    self.assertEqual((rc, err), (0, ""))
                    self.assertEqual(json.loads(out), {
                        "schema": "agentik.config-upgrade/1", "ok": True, "dry_run": dry,
                        "path": os.path.join(self.repo, REL), "written": not dry,
                        "changes": [
                            {"line": 3, "old": "  c: {a: 1, b: x}  # why",
                             "new": ["  c:  # why", "    a: 1", "    b: x"]},
                            {"line": 4, "old": "structural: [one, 'two, #3']",
                             "new": ["structural:", "  - one", "  - 'two, #3'"]}]})

    def test_nothing_to_rewrite(self):
        for verb in VERBS:
            for text in (NEW, None):
                with self.subTest(verb=verb, text=text):
                    if text is None:
                        os.unlink(os.path.join(self.repo, REL))
                    else:
                        self.put(text)
                    rc, out, err = self.run_at(self.repo, *verb)
                    self.assertEqual(rc, 0, out + err)
                    self.assertIn("nothing was written", out)
                    doc = json.loads(self.run_at(self.repo, *(verb + ("--json",)))[1])
                    self.assertEqual((doc["written"], doc["changes"]), (False, []))
                    if text is not None:
                        self.assertEqual(self.get(), text)
                    else:
                        self.assertFalse(os.path.lexists(os.path.join(self.repo, REL)))

    def refused(self, cwd, *words, **more):
        rc, out, err = self.run_at(cwd, *words, **more)
        self.assertEqual((rc, out), (2, ""), err)
        return " ".join(err.split())

    def test_outside_a_repository_or_with_the_wrong_words(self):
        for verb in VERBS:
            with self.subTest(verb=verb):
                self.assertIn("repository", self.refused(self.bare, *verb))
                self.assertIn("gone", self.refused(self.bare, *(verb + ("gone",))))
                self.assertIn("second", self.refused(self.bare, *(verb + (self.repo, "second"))))
        self.refused(self.repo, "init", "--upgrade", "--kind", "hq")
        self.refused(self.repo, "doctor", "--fix", "--all")
        self.refused(self.repo, "doctor", "--fix", "--host", "claude")
        self.refused(self.repo, "doctor", "--dry-run")
        self.refused(self.repo, "doctor", "--upgrade")
        self.refused(self.repo, "init", "--fix")
        self.assertEqual(self.get(), OLD)

    def test_a_value_block_form_cannot_hold(self):
        """Statement 29.4."""
        text = "session:\n  a: {b: 1}\n  c: {}\n"
        self.put(text)
        path = os.path.join(self.repo, REL)
        was = os.stat(path)
        for verb in VERBS:
            for more in ((), ("--dry-run",)):
                with self.subTest(verb=verb, more=more):
                    self.assertIn(REL + ":3:", self.refused(self.repo, *(verb + more)).replace(" ", ""))
        now = os.stat(path)
        self.assertEqual((self.get(), now.st_mtime_ns, now.st_ctime_ns, now.st_ino),
                         (text, was.st_mtime_ns, was.st_ctime_ns, was.st_ino))

    def test_a_link_is_refused(self):
        path = os.path.join(self.repo, REL)
        os.rename(path, os.path.join(self.repo, "kept.yaml"))
        os.symlink("../../kept.yaml", path)
        for verb in VERBS:
            self.assertIn("link", self.refused(self.repo, *verb))
        self.assertEqual(self.get("kept.yaml"), OLD)

    @unittest.skipIf(os.geteuid() == 0, "root writes in any folder")
    def test_a_write_that_fails_is_exit_1(self):
        folder = os.path.dirname(os.path.join(self.repo, REL))
        os.chmod(folder, 0o555)
        try:
            for verb in VERBS:
                rc, out, err = self.run_at(self.repo, *verb)
                self.assertEqual((rc, out), (1, ""), err)
                self.assertIn("as it was", " ".join(err.split()))
        finally:
            os.chmod(folder, 0o755)
        self.assertEqual((self.get(), os.listdir(folder)), (OLD, ["config.yaml"]))

    def test_the_command_by_its_launcher(self):
        for verb in VERBS:
            self.put(OLD)
            got = subprocess.run([str(LAUNCHER)] + list(verb), cwd=self.repo, env=self.env(),
                                 capture_output=True, text=True, timeout=60)
            self.assertEqual((got.returncode, self.get()), (0, NEW), got.stdout + got.stderr)

    def test_help_and_completion_name_the_flags(self):
        for verb, flag in VERBS:
            with self.subTest(verb=verb):
                for words in ((verb, "--help"), ("help", verb)):
                    rc, out, err = self.run_at(self.bare, *words)
                    self.assertEqual(rc, 0, err)
                    self.assertGreaterEqual(out.count(flag), 2, out)  # the usage line, the flag's row
                    self.assertIn("--dry-run", out)
                doc = json.loads(self.run_at(self.bare, verb, "--help", "--json")[1])
                self.assertTrue({flag, "--dry-run"} <= set(doc["flags"]))
                rows = self.run_at(self.bare, "completion", "words", "--", verb, "--")[1].splitlines()
                said = dict(r.split("\t") for r in rows)
                self.assertTrue(said[flag] and said["--dry-run"], rows)

    def test_a_mistyped_verb_is_never_offered_as_one_that_writes(self):
        err = self.refused(self.repo, "docter", "--fix")
        self.assertNotIn("doctor --fix", err)
        self.assertIn("doctor --fix --dry-run", self.refused(self.repo, "docter", "--fix", "--dry-run"))


class A4PlainDoctor(Base):

    def checks(self, cwd):
        rc, out, err = self.run_at(cwd, "doctor", "--json")
        doc = json.loads(out)
        return rc, doc, [c for c in doc["checks"] if c["name"] == "repo config"]

    def test_a_warn_names_the_command(self):
        """Statement 29.7."""
        for cwd in (self.repo, self.below):
            with self.subTest(cwd=cwd):
                rc, doc, found = self.checks(cwd)
                self.assertEqual(len(found), 1, doc["checks"])
                self.assertEqual(found[0]["status"], "warn")
                self.assertIn("init --upgrade " + self.repo, found[0]["remedy"])
                self.assertIn("3, 4", found[0]["detail"])
                rc2, out, err = self.run_at(cwd, "doctor")
                self.assertIn("init --upgrade", out + err)
                self.assertIn("repo config", out)
                self.assertEqual(self.get(), OLD)
                self.put(NEW)  # the warn alone changes no exit
                self.assertEqual((self.checks(cwd)[0], self.run_at(cwd, "doctor")[0]), (rc, rc2))
                self.put(OLD)

    def test_a_value_it_cannot_rewrite_is_a_warn_with_no_command(self):
        self.put("session: {}\n")
        found = self.checks(self.repo)[2]
        self.assertEqual([(c["status"], c["remedy"]) for c in found], [("warn", None)])
        self.assertIn(":1:", found[0]["detail"])

    def test_no_check_where_nothing_is_to_rewrite(self):
        self.assertEqual(self.checks(self.bare)[2], [])
        self.put(NEW)
        self.assertEqual(self.checks(self.repo)[2], [])
        os.unlink(os.path.join(self.repo, REL))
        self.assertEqual(self.checks(self.repo)[2], [])


class A5TheGateList(Base):

    def words(self, err):
        return " ".join(err.split())

    def held(self, **more):
        for verb in VERBS:
            rc, out, err = self.run_at(self.below, *verb, **more)
            self.assertEqual((rc, out, self.get()), (2, "", OLD), err)
            self.assertIn("edit-gate", err)
            self.assertIn(" ".join(verb + (self.repo,)), self.words(err))
            rc, out, err = self.run_at(self.below, *(verb + ("--dry-run",)), **more)
            self.assertEqual((rc, self.get()), (0, OLD), err)

    def written(self, **more):
        for verb in VERBS:
            self.put(OLD)
            rc, out, err = self.run_at(self.below, *verb, **more)
            self.assertEqual((rc, self.get()), (0, NEW), err)
        self.put(OLD)

    def test_refused_in_an_agent_s_session_where_the_list_names_the_file(self):
        """Statement 29.5."""
        for line in (REL, ".claude/agentik/*", "**/config.yaml", ".claude/**", ".claude/*",
                     "  .claude/agentik/*.yaml  ", "config.yaml", ".claude/"):
            with self.subTest(line=line):
                self.put("# the list\nMakefile\n%s\n" % line, ".claude/edit-gates")
                self.held(CLAUDECODE="1")
                self.written()

    def test_each_marker_of_an_agent_s_session(self):
        """Statement 29.5."""
        self.put(REL + "\n", ".claude/edit-gates")
        for name in inbox.MARKERS + ("GEMINI_CLI", "AUGMENT_AGENT"):
            with self.subTest(name=name):
                self.held(**{name: "1"})
        self.written(CLAUDE_CONFIG_DIR=self.home)
        for names in (["zsh", "claude", "login"], None):
            with self.subTest(names=names):
                self.ancestors(names)
                self.held()

    def test_written_where_the_list_does_not_name_it(self):
        """Statement 29.6."""
        self.written(CLAUDECODE="1")  # no list
        self.put("# %s\nMakefile\n.claude/agentik/other.yaml\n*/edit-gates\n" % REL, ".claude/edit-gates")
        self.written(CLAUDECODE="1")

    def test_the_list_the_config_names_counts(self):
        """Statement 29.5."""
        global OLD, NEW
        kept = OLD, NEW
        OLD, NEW = OLD + "edit_gates: gates/list\n", NEW + "edit_gates: gates/list\n"
        try:
            self.put(OLD)
            self.put(REL + "\n", "gates/list")
            self.held(CLAUDECODE="1")
        finally:
            OLD, NEW = kept

    def test_a_list_that_cannot_be_read_refuses_an_agent(self):
        os.mkdir(os.path.join(self.repo, ".claude", "edit-gates"))
        self.held(CLAUDECODE="1")
        self.written()


if __name__ == "__main__":
    unittest.main()
