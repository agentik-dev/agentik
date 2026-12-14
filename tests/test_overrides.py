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
                            [PY, str(AFFECTED), "--why", "--no-exempt", "--base", "HEAD~1"],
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

    def runs(self, extra):
        env = dict(ENV, AGENTIK_HYGIENE_PRIVATE=self.private, **extra)
        return [subprocess.run(cmd, cwd=str(self.mono), env=env, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True)
                for cmd in ([PY, str(IMPORT), "--verify"],
                            [PY, str(AFFECTED), "--why", "--no-exempt", "--base", "HEAD~1"],
                            [PY, "-c", LOCKLIB, str(ROOT / "scripts")],
                            [PY, str(ROOT_HYGIENE), "--require-private"],
                            [PY, str(ROOT_HYGIENE), "--require-private", "--range", "main..side"],
                            [PY, str(GATES), "--check"])]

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
        folder = Path(self.tmp) / "config-git"
        folder.mkdir()
        log = folder / "log"
        fake = folder / "git"
        fake.write_text(
            "#!/bin/sh\n"
            "printf '%%s|%%s|%%s\\n' \"${GIT_CONFIG_NOSYSTEM-unset}\" "
            "\"${GIT_CONFIG_GLOBAL-unset}\" \"$(env | "
            "grep -E '^(GIT_ATTR_SOURCE|GIT_CONFIG[A-Z0-9_]*)=' | "
            "grep -v -e '^GIT_CONFIG_NOSYSTEM=' -e '^GIT_CONFIG_GLOBAL=' | tr '\\n' ' ')\" "
            ">> \"$FAKE_GIT_LOG\"\nexec %s \"$@\"\n" % shutil.which("git"))
        fake.chmod(0o755)
        self.runs(dict(self.values, PATH=str(folder) + os.pathsep + ENV.get("PATH", ""),
                       FAKE_GIT_LOG=str(log)))
        calls = log.read_text().splitlines()
        self.assertTrue(calls)
        # review 11's F1: the scanner's calls for one commit of the range hold the script's own
        # attribute source (the empty tree) and core.attributesFile=/dev/null, never the caller's
        commit_attrs = {"GIT_ATTR_SOURCE=" + EMPTY_TREE, "GIT_CONFIG_COUNT=1",
                        "GIT_CONFIG_KEY_0=core.attributesFile", "GIT_CONFIG_VALUE_0=" + os.devnull}
        for call in calls:
            nosystem, glob, rest = call.split("|")
            self.assertEqual([nosystem, glob], ["1", os.devnull], call)
            self.assertIn(set(rest.split()), (set(), commit_attrs), call)
        self.assertIn(commit_attrs, [set(c.split("|")[2].split()) for c in calls])


if __name__ == "__main__":
    unittest.main()
