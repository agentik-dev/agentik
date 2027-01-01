"""Row sp3: `propose` and `adopt` write no `.gitattributes` line where a tracked rule already
merges the store's `spec/log.jsonl` by union, and never make a first store at the git top from
inside a registered component.

`R` is a git repository under the test's temp folder; its own `.claude-plugin/marketplace.json`
registers `./plugins/a/plugin` and `./plugins/b/plugin`. git's user configuration is off and the
home is a temp folder. The cover check (`store.covered`) is called in process; the verbs run in
process through `store.main`, from a working folder the test enters and leaves, so no case
starts the launcher. The rules and names are made up.
"""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "plugin", "lib")
NINE = os.path.join(ROOT, "tests", "fixtures", "export-nine-adrs.json")
DATE = "2026-12-01"
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from spec import store  # noqa: E402
from tests._timing import scaled  # noqa: E402

REGISTERED = ["./plugins/a/plugin", "./plugins/b/plugin"]
ROOT_RULE = "plugins/*/spec/log.jsonl merge=union\n"
TOP_RULE = "spec/log.jsonl merge=union\n"
WIDE_RULE = "*.jsonl merge=union\n"
PROPOSE = ["--title", "Dumps name their size", "--area", "Transport"]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="spec-cover-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.env = {"HOME": self.home, "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8",
                    "AGENTIK_PYTHON": sys.executable, "TMPDIR": self.tmp,
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                    "AGENTIK_SPEC_DATE": DATE, "AGENTIK_SPEC_LOCK_WAIT": "0",
                    "GIT_AUTHOR_NAME": "tester", "GIT_AUTHOR_EMAIL": "tester",
                    "GIT_COMMITTER_NAME": "tester", "GIT_COMMITTER_EMAIL": "tester"}
        scope = store.environment.using(self.env)
        scope.__enter__()
        self.addCleanup(scope.__exit__, None, None, None)
        self.repo = os.path.join(self.tmp, "R")
        os.makedirs(self.repo)
        self.git(self.repo, "init", "-q", "-b", "main")
        self.git(self.repo, "config", "gc.auto", "0")
        self.git(self.repo, "config", "maintenance.auto", "false")

    def git(self, path, *args):
        return subprocess.run(["git", "-C", path] + list(args), env=self.env, check=True,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=scaled(30)).stdout.decode("utf-8")

    def path(self, *parts):
        return os.path.join(self.repo, *parts)

    def write(self, rel, text):
        where = self.path(rel)
        os.makedirs(os.path.dirname(where), exist_ok=True)
        with open(where, "w", encoding="utf-8") as fh:
            fh.write(text)

    def read(self, rel):
        with open(self.path(rel), encoding="utf-8") as fh:
            return fh.read()

    def commit(self, *rels):
        self.git(self.repo, "add", "--", *rels)
        self.git(self.repo, "commit", "-q", "-m", "fixture")

    def market(self, sources=REGISTERED):
        self.write(os.path.join(".claude-plugin", "marketplace.json"), json.dumps(
            {"name": "fixture", "plugins": [{"name": "p%d" % i, "source": source}
                                            for i, source in enumerate(sources)]}))

    def mark(self, rel):
        """A store's marks in `rel` (the top where empty)."""
        where = self.path(rel) if rel else self.repo
        os.makedirs(os.path.join(where, "spec"), exist_ok=True)
        with open(os.path.join(where, "SPEC.md"), "w", encoding="utf-8") as fh:
            fh.write("---\nformat: spec/1\n---\n")
        with open(os.path.join(where, "spec", "log.jsonl"), "w", encoding="utf-8"):
            pass

    def raw_merge(self, rel, *flags):
        """git's own answer for `rel`'s merge attribute, with the user's files read."""
        said = self.git(self.repo, "check-attr", *flags, "merge", "--", rel)
        return said.rsplit(": ", 1)[-1].strip()

    def store_of(self, rel):
        return store.found(self.path(rel) if rel else self.repo)

    def run_main(self, cwd, verb, *argv):
        out, err = io.StringIO(), io.StringIO()
        here = os.getcwd()
        os.makedirs(cwd, exist_ok=True)
        os.chdir(cwd)
        try:
            code = store.main(verb, list(argv), out, err, env=self.env)
        finally:
            os.chdir(here)
        return code, out.getvalue(), err.getvalue()

    def ok(self, cwd, verb, *argv):
        code, out, err = self.run_main(cwd, verb, *argv)
        self.assertEqual(code, 0, (out, err))
        return out

    def listing(self):
        """Every file and folder of the checkout outside `.git`, with its bytes."""
        seen = {}
        for folder, dirs, files in os.walk(self.repo):
            dirs[:] = sorted(d for d in dirs if not (folder == self.repo and d == ".git"))
            rel = os.path.relpath(folder, self.repo)
            seen[rel + "/"] = None
            for name in files:
                with open(os.path.join(folder, name), "rb") as fh:
                    seen[os.path.join(rel, name)] = fh.read()
        return seen


class R2TheCoverCheck(Base):
    """R2: covered only where the index's rules answer `union` and `info/attributes` holds no
    rule; the user's and the system's files and an untracked rule never cover."""

    def setUp(self):
        super().setUp()
        self.market()
        self.mark("plugins/a")
        self.commit(".claude-plugin")

    def test_a_root_rule_for_every_component_covers_a_component_s_store(self):
        self.write(".gitattributes", ROOT_RULE)
        self.commit(".gitattributes")
        self.assertTrue(store.covered(self.store_of("plugins/a")))

    def test_the_top_s_store_is_covered_only_by_a_rule_naming_its_log(self):
        self.mark("")
        self.write(".gitattributes", ROOT_RULE)
        self.commit(".gitattributes")
        self.assertEqual(self.store_of("").top, self.repo)
        self.assertFalse(store.covered(self.store_of("")))
        self.write(".gitattributes", ROOT_RULE + TOP_RULE)
        self.commit(".gitattributes")
        self.assertTrue(store.covered(self.store_of("")))

    def test_an_untracked_rule_does_not_cover(self):
        self.write(".gitattributes", ROOT_RULE)
        self.assertEqual(self.raw_merge("plugins/a/spec/log.jsonl"), "union")
        self.assertFalse(store.covered(self.store_of("plugins/a")))

    def test_an_ignored_rule_does_not_cover(self):
        self.write(".gitignore", ".gitattributes\n")
        self.commit(".gitignore")
        self.write("plugins/a/.gitattributes", TOP_RULE)
        self.write(".gitattributes", ROOT_RULE)
        self.assertEqual(self.raw_merge("plugins/a/spec/log.jsonl"), "union")
        self.assertFalse(store.covered(self.store_of("plugins/a")))

    def test_a_global_attributes_file_named_in_the_user_s_config_never_covers(self):
        named = os.path.join(self.tmp, "named-attributes")
        with open(named, "w", encoding="utf-8") as fh:
            fh.write(ROOT_RULE)
        config = os.path.join(self.tmp, "gitconfig")
        with open(config, "w", encoding="utf-8") as fh:
            fh.write("[core]\n\tattributesFile = %s\n" % named)
        self.env["GIT_CONFIG_GLOBAL"] = config
        self.assertEqual(self.raw_merge("plugins/a/spec/log.jsonl", "--cached"), "union")
        self.assertFalse(store.covered(self.store_of("plugins/a")))

    def test_the_global_attributes_file_under_the_home_never_covers(self):
        default = os.path.join(self.home, ".config", "git", "attributes")
        os.makedirs(os.path.dirname(default))
        with open(default, "w", encoding="utf-8") as fh:
            fh.write(ROOT_RULE)
        del self.env["GIT_CONFIG_GLOBAL"]
        self.assertEqual(self.raw_merge("plugins/a/spec/log.jsonl", "--cached"), "union")
        self.assertFalse(store.covered(self.store_of("plugins/a")))

    def test_a_staged_rule_covers(self):
        self.write(".gitattributes", ROOT_RULE)
        self.git(self.repo, "add", "--", ".gitattributes")
        self.assertTrue(store.covered(self.store_of("plugins/a")))

    def info(self, text):
        said = self.git(self.repo, "rev-parse", "--git-path", "info/attributes").strip()
        where = os.path.join(self.repo, said)
        os.makedirs(os.path.dirname(where), exist_ok=True)
        with open(where, "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_an_info_attributes_rule_never_covers(self):
        self.info(ROOT_RULE)
        self.assertEqual(self.raw_merge("plugins/a/spec/log.jsonl", "--cached"), "union")
        self.assertFalse(store.covered(self.store_of("plugins/a")))

    def test_any_info_attributes_rule_makes_a_tracked_cover_not_count(self):
        self.write(".gitattributes", ROOT_RULE)
        self.commit(".gitattributes")
        self.info("*.bin binary\n")
        self.assertFalse(store.covered(self.store_of("plugins/a")))
        self.info("# a comment\n\n   \n")
        self.assertTrue(store.covered(self.store_of("plugins/a")))

    def test_a_deeper_rule_overrides_a_covering_root_rule(self):
        self.write(".gitattributes", ROOT_RULE)
        self.commit(".gitattributes")
        for rule, answer in (("-merge", "unset"), ("!merge", "unspecified"),
                             ("merge=text", "text"), ("merge", "set")):
            with self.subTest(rule=rule):
                self.write("plugins/a/.gitattributes", "spec/log.jsonl %s\n" % rule)
                self.commit("plugins/a/.gitattributes")
                self.assertEqual(self.raw_merge("plugins/a/spec/log.jsonl", "--cached"),
                                 answer)
                self.assertFalse(store.covered(self.store_of("plugins/a")))

    def test_a_git_failure_or_timeout_is_not_covered(self):
        self.write(".gitattributes", ROOT_RULE)
        self.commit(".gitattributes")
        here = self.store_of("plugins/a")
        failed = subprocess.CompletedProcess([], 128, b"", b"")
        for how, effect in (("exit 128", [failed]),
                            ("timeout", subprocess.TimeoutExpired(["git"], 10)),
                            ("no git", OSError(2, "No such file or directory"))):
            with self.subTest(how=how), mock.patch.object(subprocess, "run",
                                                          side_effect=effect):
                self.assertFalse(store.covered(here))

    def test_the_call_reads_the_index_with_no_user_or_system_file(self):
        self.write(".gitattributes", ROOT_RULE)
        self.commit(".gitattributes")
        here = self.store_of("plugins/a")
        self.env["GIT_ATTR_SOURCE"] = "HEAD"
        self.env["GIT_ATTR_NOSYSTEM"] = "0"
        calls = []
        real = subprocess.run

        def spy(argv, *args, **kwargs):
            calls.append((list(argv), dict(kwargs.get("env") or {})))
            return real(argv, *args, **kwargs)

        with mock.patch.object(subprocess, "run", side_effect=spy):
            self.assertTrue(store.covered(here))
        attr = [(argv, env) for argv, env in calls if "check-attr" in argv]
        self.assertEqual(len(attr), 1, calls)
        argv, env = attr[0]
        self.assertIn("core.attributesFile=%s" % os.devnull, argv)
        self.assertEqual(argv[argv.index("check-attr"):],
                         ["check-attr", "--cached", "-z", "merge", "--",
                          "plugins/a/spec/log.jsonl"])
        self.assertEqual(env.get("GIT_ATTR_NOSYSTEM"), "1")
        self.assertNotIn("GIT_ATTR_SOURCE", env)


class R3Propose(Base):
    """R3: a first `propose` whose log is covered writes no `.gitattributes`."""

    COVERED = ("propose: made the spec store at %s: SPEC.md and spec/; spec/log.jsonl already "
               "merges by union, so no .gitattributes was written\n")
    BASE = "propose: made the spec store at %s: SPEC.md, spec/ and the merge line in .gitattributes\n"

    def test_a_committed_rule_covers_and_no_line_is_written(self):
        self.write(".gitattributes", WIDE_RULE)
        self.commit(".gitattributes")
        out = self.ok(self.repo, "propose", *PROPOSE)
        self.assertTrue(out.startswith(self.COVERED % self.repo), out)
        self.assertEqual(self.read(".gitattributes"), WIDE_RULE)
        self.assertTrue(os.path.isfile(self.path("SPEC.md")))
        self.assertEqual(os.listdir(self.path("spec", "proposed")),
                         ["0001-dumps-name-their-size.md"])

    def test_a_rule_in_a_tracked_file_elsewhere_covers_and_no_file_is_made(self):
        self.write("spec/.gitattributes", "log.jsonl merge=union\n")
        self.commit("spec/.gitattributes")
        out = self.ok(self.repo, "propose", *PROPOSE)
        self.assertTrue(out.startswith(self.COVERED % self.repo), out)
        self.assertFalse(os.path.lexists(self.path(".gitattributes")))

    def test_a_staged_rule_covers(self):
        self.write(".gitattributes", WIDE_RULE)
        self.git(self.repo, "add", "--", ".gitattributes")
        self.ok(self.repo, "propose", *PROPOSE)
        self.assertEqual(self.read(".gitattributes"), WIDE_RULE)

    def test_an_untracked_rule_does_not_cover_and_the_base_line_is_written(self):
        self.write(".gitattributes", "*.md text\n" + WIDE_RULE.rstrip("\n"))
        out = self.ok(self.repo, "propose", *PROPOSE)
        self.assertTrue(out.startswith(self.BASE % self.repo), out)
        self.assertEqual(self.read(".gitattributes"), "*.md text\n" + WIDE_RULE + TOP_RULE)

    def test_no_rule_writes_the_base_line(self):
        out = self.ok(self.repo, "propose", *PROPOSE)
        self.assertTrue(out.startswith(self.BASE % self.repo), out)
        self.assertEqual(self.read(".gitattributes"), TOP_RULE)


class R4Adopt(Base):
    """R4: `adopt` and `adopt --preview` alike."""

    def test_a_covered_log_gets_no_gitattributes_line(self):
        self.write(".gitattributes", WIDE_RULE)
        self.commit(".gitattributes")
        preview = self.ok(self.repo, "adopt", NINE, "--preview")
        self.assertNotIn("would write .gitattributes", preview)
        self.assertIn("would write SPEC.md", preview)
        out = self.ok(self.repo, "adopt", NINE)
        self.assertTrue(out.startswith("Adopted: 9 spec records"), out)
        self.assertEqual(self.read(".gitattributes"), WIDE_RULE)

    def test_an_uncovered_log_gets_the_base_line(self):
        preview = self.ok(self.repo, "adopt", NINE, "--preview")
        self.assertIn("would write .gitattributes (%d bytes)\n" % len(TOP_RULE), preview)
        self.ok(self.repo, "adopt", NINE)
        self.assertEqual(self.read(".gitattributes"), TOP_RULE)


class R5NoTopStoreFromAComponent(Base):
    """R5: from inside a registered component that holds no store, a first store is refused."""

    def setUp(self):
        super().setUp()
        self.market()
        os.makedirs(self.path("plugins", "a", "plugin", "lib"))
        os.makedirs(self.path("plugins", "b", "plugin"))
        self.write("plugins/a/README", "a component\n")
        self.commit(".claude-plugin", "plugins")
        self.write("plugins/a/untracked", "left alone\n")

    def refused(self, cwd, verb, *argv):
        before = self.listing()
        code, out, err = self.run_main(cwd, verb, *argv)
        self.assertEqual(code, 2, (out, err))
        self.assertEqual(out, "")
        self.assertEqual(err.count("\n"), 1, err)
        self.assertTrue(err.startswith("%s: plugins/a holds no spec store" % verb), err)
        self.assertIn("would be the git top's", err)
        self.assertIn("--repo %s" % self.repo, err)
        self.assertTrue(err.endswith("nothing written\n"), err)
        self.assertEqual(self.listing(), before)

    def test_propose_and_adopt_are_refused_from_the_component_and_below(self):
        for rel in ("plugins/a", "plugins/a/plugin/lib"):
            with self.subTest(rel=rel):
                self.refused(self.path(rel), "propose", *PROPOSE)
                self.refused(self.path(rel), "adopt", NINE)
                self.refused(self.path(rel), "adopt", NINE, "--preview")

    def test_a_start_folder_typed_in_another_case(self):
        typed = self.path("Plugins", "A", "Plugin")
        if not os.path.isdir(typed):
            self.skipTest("the temp volume keeps letter case")
        self.refused(typed, "propose", *PROPOSE)

    def made_at(self, top, out):
        self.assertTrue(out.startswith("propose: made the spec store at %s:" % top), out)
        self.assertTrue(os.path.isfile(os.path.join(top, "SPEC.md")))

    def test_at_the_top_and_in_plugins_the_top_s_store_is_made(self):
        self.made_at(self.repo, self.ok(self.path("plugins"), "propose", *PROPOSE))
        shutil.rmtree(self.path("spec"))
        os.remove(self.path("SPEC.md"))
        os.remove(self.path(".gitattributes"))
        self.made_at(self.repo, self.ok(self.repo, "propose", *PROPOSE))

    def test_an_unregistered_component_is_unchanged(self):
        self.made_at(self.repo, self.ok(self.path("plugins", "c"), "propose", *PROPOSE))

    def test_a_component_holding_a_store_is_unchanged(self):
        self.mark("plugins/b")
        out = self.ok(self.path("plugins", "b", "plugin"), "propose", *PROPOSE)
        self.assertTrue(out.startswith("propose: wrote spec/proposed/0001-"), out)
        self.assertTrue(os.path.isdir(self.path("plugins", "b", "spec", "proposed")))
        self.assertFalse(os.path.lexists(self.path("SPEC.md")))

    def test_a_top_holding_a_store_is_unchanged(self):
        self.mark("")
        out = self.ok(self.path("plugins", "a"), "propose", *PROPOSE)
        self.assertTrue(out.startswith("propose: wrote spec/proposed/0001-"), out)
        self.assertTrue(os.path.isdir(self.path("spec", "proposed")))

    def test_no_marketplace_file_is_unchanged(self):
        os.remove(self.path(".claude-plugin", "marketplace.json"))
        self.made_at(self.repo, self.ok(self.path("plugins", "a"), "propose", *PROPOSE))

    def test_repo_makes_the_top_s_store_on_purpose(self):
        self.made_at(self.repo, self.ok(self.path("plugins", "a"), "propose", *PROPOSE,
                                        "--repo", self.repo))
        self.assertEqual(self.read(".gitattributes"), TOP_RULE)

    def test_adopt_with_repo_is_unchanged(self):
        out = self.ok(self.path("plugins", "a"), "adopt", NINE, "--repo", self.repo)
        self.assertTrue(out.startswith("Adopted: 9 spec records"), out)


if __name__ == "__main__":
    unittest.main()
