"""hq R25 (widening R18; the stage 1c review's N2): the nine repository and object override
variables are out of every git call of scripts/import, scripts/check-affected and
scripts/importlock.py, as of scripts/root-gates and scripts/root-hygiene (test_root_gates'
OverrideTest, test_root_hygiene's OverrideRangeTest): each set to a second repository, or a file
or ref of it, leaves what is read on the first, and a logging git sees none of them."""

import subprocess
import unittest

import os
import shutil
from pathlib import Path

from test_import import AFFECTED, ENV, IMPORT, PY, ROOT, Base, commit, git
from test_root_gates import GATES, OVERRIDES, logged_overrides
from test_root_hygiene import LIST, ROOT_HYGIENE

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"   # git's empty tree

LOCKLIB = ("import sys; sys.path.insert(0, sys.argv[1]); import importlock as l; "
           "root = l.top(); print(root, l.main_checkout(root)); "
           "print(sorted(l.read_lock(root).items())); "
           "print(l._trees_at(root, ['HEAD', 'HEAD~1'], 'plugins/one')); "
           "print([l.lock_fault(root, row[0], row) for row in l.read_lock(root).values()])")


class OverrideScriptsTest(Base):
    def setUp(self):
        super().setUp()
        self.tmp_root = self.tmp
        self.assertEqual(self.imp().returncode, 0)
        commit(self.mono, {"notes.md": "a note\n"}, "a root change")
        second = self.tmp / "mono-second"
        git(self.tmp, "clone", "-q", "file://" + str(self.mono), str(second))
        commit(second, {"plugins/one/a.txt": "changed in the second\n",
                        "README.md": "the second\n"}, "the second's own change")
        shallow = self.tmp / "shallow"
        shallow.write_text(git(self.mono, "rev-parse", "HEAD") + "\n")
        git(self.mono, "fetch", "-q", "file://" + str(second),
            "main:refs/namespaces/other/refs/heads/main")
        dot_git = str(second / ".git")
        self.values = {"GIT_DIR": dot_git, "GIT_WORK_TREE": str(second),
                       "GIT_INDEX_FILE": str(second / ".git" / "index"),
                       "GIT_OBJECT_DIRECTORY": str(second / ".git" / "objects"),
                       "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(second / ".git" / "objects"),
                       "GIT_REPLACE_REF_BASE": "refs/namespaces/other/refs/",
                       "GIT_SHALLOW_FILE": str(shallow), "GIT_COMMON_DIR": dot_git,
                       "GIT_NAMESPACE": "other"}
        # uncommitted work in the first repository, which check-affected reads
        (self.mono / "plugins/one/a.txt").write_text("changed in the first\n")

    def runs(self, extra):
        env = dict(ENV, **extra)
        return [subprocess.run(cmd, cwd=str(self.mono), env=env, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True)
                for cmd in ([PY, str(IMPORT), "--verify"],
                            [PY, str(AFFECTED), "--why", "--base", "HEAD~1"],
                            [PY, "-c", LOCKLIB, str(ROOT / "scripts")])]

    def test_each_variable_leaves_each_script_on_the_first_repository(self):
        clean = [(r.returncode, r.stdout, r.stderr) for r in self.runs({})]
        self.assertEqual([c[0] for c in clean], [0, 0, 0], clean)
        for name in OVERRIDES:
            got = [(r.returncode, r.stdout, r.stderr) for r in self.runs({name: self.values[name]})]
            for script, a, b in zip(("import", "check-affected", "importlock"), got, clean):
                with self.subTest(variable=name, script=script):
                    self.assertEqual(a, b)

    def test_no_git_call_sees_a_variable(self):
        calls = logged_overrides(self, lambda extra: self.runs(dict(self.values, **extra)))
        self.assertTrue(calls)
        for seen in calls:
            self.assertEqual(seen & set(OVERRIDES), set(), seen)


class ConfigVariablesTest(Base):
    """hq R29: GIT_ATTR_SOURCE and every GIT_CONFIG* variable are out of every git call of the
    five scripts, and each call runs with GIT_CONFIG_NOSYSTEM=1 and GIT_CONFIG_GLOBAL=/dev/null:
    a config the environment names (core.attributesFile naming an attributes file outside the
    tree that sets text and eol on the list) and an attribute source change nothing read."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.imp().returncode, 0)
        commit(self.mono, {LIST: "# the list\n%s\n" % LIST}, "a list")
        git(self.mono, "checkout", "-q", "-b", "side")
        commit(self.mono, {"notes.md": "a note\n"}, "a root change")
        outside = self.tmp / "outside-attributes"
        outside.write_text("%s text eol=crlf\n* filter=sneak\n" % LIST)
        gitconfig = self.tmp / "outside-gitconfig"
        gitconfig.write_text("[core]\n\tattributesFile = %s\n" % outside)
        source = self.tmp / "attr-source"
        git(self.tmp, "clone", "-q", "file://" + str(self.mono), str(source))
        commit(source, {".gitattributes": "%s text ident\n" % LIST}, "attributes")
        git(self.mono, "fetch", "-q", "file://" + str(source), "HEAD:refs/attr/source")
        self.values = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.attributesFile",
                       "GIT_CONFIG_VALUE_0": str(outside),
                       "GIT_CONFIG_PARAMETERS": "'core.attributesfile'='%s'" % outside,
                       "GIT_ATTR_SOURCE": "refs/attr/source",
                       "GIT_CONFIG_GLOBAL": str(gitconfig), "GIT_CONFIG_NOSYSTEM": "0"}
        private = self.tmp / "private.tsv"
        private.write_text("person\tzorblax\n")
        self.private = str(private)

    def runs(self, extra, logs=None):
        """The six runs; where logs is a folder, run i's FAKE_GIT_LOG is the file logs/<i>."""
        env = dict(ENV, AGENTIK_HYGIENE_PRIVATE=self.private, **extra)
        cmds = ([PY, str(IMPORT), "--verify"],
                [PY, str(AFFECTED), "--why", "--base", "HEAD~1"],
                [PY, "-c", LOCKLIB, str(ROOT / "scripts")],
                [PY, str(ROOT_HYGIENE), "--require-private"],
                [PY, str(ROOT_HYGIENE), "--require-private", "--range", "main..side"],
                [PY, str(GATES), "--check"])
        return [subprocess.run(cmd, cwd=str(self.mono), stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True,
                               env=env if logs is None else
                               dict(env, FAKE_GIT_LOG=str(logs / str(i))))
                for i, cmd in enumerate(cmds)]

    def test_the_variables_change_nothing_read(self):
        clean = [(r.returncode, r.stdout, r.stderr) for r in self.runs({})]
        names = ("import", "check-affected", "importlock", "root-hygiene", "root-hygiene range",
                 "root-gates --check")
        for extra in ({k: v for k, v in self.values.items() if k.startswith("GIT_CONFIG")},
                      {"GIT_ATTR_SOURCE": self.values["GIT_ATTR_SOURCE"]}):
            got = [(r.returncode, r.stdout, r.stderr) for r in self.runs(extra)]
            for script, a, b in zip(names, got, clean):
                with self.subTest(variables=sorted(extra), script=script):
                    self.assertEqual(a, b)

    def test_every_git_call_reads_no_system_or_global_config(self):
        """review 13's N1: the script's six variables may be on the git calls of the range's
        scanner alone, all six with the script's values, and are on no other call: none of the
        tree scan's run (its scanner's included), none of the other runs. Four of them keep
        attribute files out of the scanner's diff (review 11's F1); the pair
        safe.bareRepository=explicit keeps git from taking a component's folder that holds a
        bare repository's files for a repository and reading its config."""
        folder = Path(self.tmp) / "config-git"
        folder.mkdir()
        logs = folder / "logs"
        logs.mkdir()
        fake = folder / "git"
        # each line: GIT_CONFIG_NOSYSTEM|GIT_CONFIG_GLOBAL|the other variables|whether the caller
        # is commons' scanner on one commit (its command line holds --commits)
        fake.write_text(
            "#!/bin/sh\n"
            "case \"$(ps -o command= -p $PPID)\" in\n"
            "  *' --commits '*) by=scanner;;\n  *) by=other;;\nesac\n"
            "printf '%%s|%%s|%%s|%%s\\n' \"${GIT_CONFIG_NOSYSTEM-unset}\" "
            "\"${GIT_CONFIG_GLOBAL-unset}\" \"$(env | "
            "grep -E '^(GIT_ATTR_SOURCE|GIT_CONFIG[A-Z0-9_]*)=' | "
            "grep -v -e '^GIT_CONFIG_NOSYSTEM=' -e '^GIT_CONFIG_GLOBAL=' | tr '\\n' ' ')\" "
            "\"$by\" >> \"$FAKE_GIT_LOG\"\nexec %s \"$@\"\n" % shutil.which("git"))
        fake.chmod(0o755)
        self.runs(dict(self.values, PATH=str(folder) + os.pathsep + ENV.get("PATH", "")), logs)
        names = ("import", "check-affected", "importlock", "tree scan", "range", "root-gates")
        calls = {name: (logs / str(i)).read_text().splitlines() if (logs / str(i)).exists()
                 else [] for i, name in enumerate(names)}
        self.assertTrue(calls["tree scan"])
        self.assertTrue(calls["range"])
        # literals, not read from the script, so a change of the script's set is red here
        commit_attrs = {"GIT_ATTR_SOURCE=" + EMPTY_TREE, "GIT_CONFIG_COUNT=2",
                        "GIT_CONFIG_KEY_0=core.attributesFile", "GIT_CONFIG_VALUE_0=" + os.devnull,
                        "GIT_CONFIG_KEY_1=safe.bareRepository", "GIT_CONFIG_VALUE_1=explicit"}
        for name, lines in calls.items():
            for call in lines:
                nosystem, glob, rest, by = call.split("|")
                self.assertEqual([nosystem, glob], ["1", os.devnull], (name, call))
                scanner = name == "range" and by == "scanner"
                allowed = (set(), commit_attrs) if scanner else (set(),)
                self.assertIn(set(rest.split()), allowed, (name, call))
        # the range's scanner ran and was told apart; that its calls do get the six is proved
        # by what they change: the four of the attributes by RangeInputTest's s1, s2 and global
        # attributes tests, the bare repository's pair by test_root_hygiene's two tests of a
        # component's folder with a bare repository's files
        self.assertIn("scanner", [c.split("|")[3] for c in calls["range"]])


if __name__ == "__main__":
    unittest.main()
