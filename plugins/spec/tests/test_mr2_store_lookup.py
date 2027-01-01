"""Row mr2-spec: the bounded lookup of a spec store (hq ADR 142's ruling page), its twelve cases
read for the store's marks (`SPEC.md` and `spec`), and two stores in one repository.

`R` is a git repository under the test's temp folder; its own `.claude-plugin/marketplace.json`
registers `./plugins/a/plugin` and `./plugins/b/plugin`. The cases call the lookup in process
with git's user configuration switched off; the verbs run as child processes in a temp home, as
the store's other tests run them, with no `--repo`: the fixture changes, never the command line.
"""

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
LAUNCHER = os.path.join(ROOT, "plugin", "bin", "agentik-spec")
DATE = "2026-12-01"
SOURCE = "the owner, in review"
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from spec import store  # noqa: E402
from tests._timing import scaled  # noqa: E402

REGISTERED = ["./plugins/a/plugin", "./plugins/b/plugin"]


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="spec-lookup-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.env = {"HOME": self.home, "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8",
                    "AGENTIK_PYTHON": sys.executable, "TMPDIR": self.tmp,
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                    "AGENTIK_SPEC_DATE": DATE, "GIT_AUTHOR_NAME": "tester",
                    "GIT_AUTHOR_EMAIL": "tester", "GIT_COMMITTER_NAME": "tester",
                    "GIT_COMMITTER_EMAIL": "tester"}
        scope = store.environment.using(self.env)
        scope.__enter__()
        self.addCleanup(scope.__exit__, None, None, None)
        self.repo = os.path.join(self.tmp, "R")
        os.makedirs(self.repo)
        self.git(self.repo, "init", "-q", "-b", "main")

    def git(self, path, *args):
        subprocess.run(["git", "-C", path] + list(args), env=self.env, check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=scaled(30))

    def path(self, *parts):
        return os.path.join(self.repo, *parts)

    def market(self, sources):
        folder = self.path(".claude-plugin")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "marketplace.json"), "w", encoding="utf-8") as fh:
            json.dump({"name": "fixture", "plugins": [
                {"name": "p%d" % i, "source": source} for i, source in enumerate(sources)]}, fh)

    def mark(self, rel, view="SPEC.md", folder=True):
        """The marks in `rel` (the top where empty): a file `view`, and `spec/` where
        `folder`, with one file so git keeps it."""
        where = self.path(rel) if rel else self.repo
        os.makedirs(where, exist_ok=True)
        with open(os.path.join(where, view), "w", encoding="utf-8") as fh:
            fh.write("---\nformat: spec/1\n---\n")
        if folder:
            os.makedirs(os.path.join(where, "spec"), exist_ok=True)
            with open(os.path.join(where, "spec", "log.jsonl"), "w", encoding="utf-8"):
                pass


class Cases(Fixture):
    """The ruling page's twelve cases, read for the store's marks."""

    def setUp(self):
        super().setUp()
        self.market(REGISTERED)
        self.mark("plugins/a")
        self.mark("plugins/b")

    def answer(self, rel):
        start = self.path(rel) if rel else self.repo
        os.makedirs(start, exist_ok=True)
        return store.found(start).top

    def test_1_a_folder_below_a_registered_store_reads_it(self):
        self.assertEqual(self.answer("plugins/a/plugin/lib"), self.path("plugins/a"))

    def test_2_the_registered_store_itself(self):
        self.assertEqual(self.answer("plugins/b"), self.path("plugins/b"))

    def test_3_a_folder_of_the_store_holding_a_view_file_is_no_candidate(self):
        self.mark("plugins/a/spec/archive", folder=False)
        self.assertEqual(self.answer("plugins/a/spec/archive"), self.path("plugins/a"))

    def test_4_a_fixture_holding_both_marks_is_no_candidate(self):
        self.mark("plugins/a/tests/fixtures/x")
        self.assertEqual(self.answer("plugins/a/tests/fixtures/x"), self.path("plugins/a"))

    def test_5_a_lower_case_name_is_no_mark(self):
        self.mark("plugins/a/docs", view="spec.md", folder=False)
        self.assertEqual(self.answer("plugins/a/docs"), self.path("plugins/a"))

    def test_5b_a_registered_folder_with_a_lower_case_view_holds_no_store(self):
        os.remove(self.path("plugins/b", "SPEC.md"))
        self.mark("plugins/b", view="spec.md")
        self.assertEqual(self.answer("plugins/b"), self.repo)

    def test_6_an_unregistered_store_reads_the_top_s(self):
        self.mark("other/c")
        self.mark("")
        self.assertEqual(self.answer("other/c"), self.repo)

    def test_7_an_unregistered_store_with_no_store_at_the_top_reads_the_top(self):
        self.mark("other/c")
        self.assertEqual(self.answer("other/c"), self.repo)

    def test_8_no_marketplace_file_reads_the_top(self):
        os.remove(self.path(".claude-plugin", "marketplace.json"))
        self.assertEqual(self.answer("plugins/a"), self.repo)

    def test_8b_a_file_that_does_not_parse_reads_the_top_and_is_no_error(self):
        for text in ("{not json", "[1, 2]", '{"plugins": {"a": 1}}', "\xff"):
            with open(self.path(".claude-plugin", "marketplace.json"), "w",
                      encoding="latin-1") as fh:
                fh.write(text)
            self.assertEqual(self.answer("plugins/a"), self.repo, text)

    def test_9_a_source_that_leaves_the_repo_or_is_an_object_registers_nothing(self):
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        self.market(REGISTERED + ["../outside", "/abs", "./plugins/../outside",
                                  {"source": "github", "repo": "x/y"}])
        self.assertEqual(self.answer("plugins/a"), self.path("plugins/a"))
        self.assertEqual(store.candidates(self.repo), [
            self.path("plugins/a/plugin"), self.path("plugins/a"), self.path("plugins"),
            self.path("plugins/b/plugin"), self.path("plugins/b"), self.repo])

    def test_10_a_linked_work_tree_reads_its_own_store(self):
        self.git(self.repo, "add", ".")
        self.git(self.repo, "commit", "-q", "-m", "fixture")
        linked = os.path.join(self.tmp, "linked")
        self.git(self.repo, "worktree", "add", "-q", linked)
        self.assertEqual(store.found(os.path.join(linked, "plugins", "a")).top,
                         os.path.join(linked, "plugins", "a"))

    def test_11_a_view_with_no_spec_folder_holds_no_store(self):
        shutil.rmtree(self.path("plugins/a", "spec"))
        self.assertEqual(self.answer("plugins/a"), self.repo)

    def test_12_the_top_holding_the_marks(self):
        self.mark("")
        self.assertEqual(self.answer(""), self.repo)

    def test_a_repo_option_names_the_top_and_is_not_looked_up(self):
        self.assertEqual(store.place(self.path("plugins/a")).top, self.repo)

    def test_the_store_knows_its_checkout(self):
        found = store.found(self.path("plugins/a"))
        self.assertEqual((found.checkout, found.view, found.spec),
                         (self.repo, self.path("plugins/a", "SPEC.md"),
                          self.path("plugins/a", "spec")))


class Hostile(Cases):
    """The ruling page's cases 13 to 18 (rules 2a and 5a), and its two tests of rules 4 and 5:
    the marks compared exactly, and the deepest candidate."""

    def raw(self, data):
        with open(self.path(".claude-plugin", "marketplace.json"), "wb") as fh:
            fh.write(data)

    def test_13_json_nested_past_the_recursion_limit_reads_the_top(self):
        # review 1's F2: a RecursionError left the verbs with a traceback
        self.raw(b'{"plugins": ' + b"[" * 100000 + b"]" * 100000 + b"}")
        self.assertEqual(self.answer("plugins/a"), self.repo)
        self.assertEqual(store.candidates(self.repo), [self.repo])

    def test_14_a_source_holding_a_nul_is_skipped(self):
        self.market(REGISTERED[:1] + ["./plugins/b\x00x/plugin"])
        self.assertEqual(self.answer("plugins/a"), self.path("plugins/a"))
        self.assertEqual(store.candidates(self.repo), [
            self.path("plugins/a/plugin"), self.path("plugins/a"), self.path("plugins"),
            self.repo])

    def test_15_a_file_over_one_mebibyte_reads_the_top_at_once(self):
        text = json.dumps({"plugins": [{"source": s} for s in REGISTERED]})
        self.raw(text.encode("utf-8") + b" " * (1048577 - len(text)))
        import time
        began = time.monotonic()
        self.assertEqual(self.answer("plugins/a"), self.repo)
        self.assertLess(time.monotonic() - began, scaled(2.5))
        self.raw(text.encode("utf-8") + b" " * (1048576 - len(text)))
        self.assertEqual(self.answer("plugins/a"), self.path("plugins/a"))

    def test_16_plugins_not_a_list_and_entries_not_objects(self):
        self.raw(json.dumps({"plugins": "./plugins/a/plugin"}).encode("utf-8"))
        self.assertEqual(self.answer("plugins/a"), self.repo)
        os.makedirs(self.path("plugins/a/plugin"), exist_ok=True)
        with open(self.path("plugins/a/plugin/notes.txt"), "w") as fh:
            fh.write("a file\n")
        self.raw(json.dumps({"plugins": [
            7, "./plugins/a/plugin", {"source": "./plugins/a/plugin"},
            {"source": "./plugins/a/plugin/"}, {"source": "plugins/a/plugin"},
            {"source": "./plugins/a/plugin/notes.txt"}]}).encode("utf-8"))
        self.assertEqual(self.answer("plugins/a"), self.path("plugins/a"))
        self.assertEqual(store.candidates(self.repo), [
            self.path("plugins/a/plugin"), self.path("plugins/a"), self.path("plugins"),
            self.path("plugins/a/plugin/notes.txt"), self.repo])
        self.assertFalse(store.marked(self.path("plugins/a/plugin/notes.txt")))

    def test_17_a_start_folder_typed_in_another_case(self):
        typed = self.path("Plugins", "A")
        if not os.path.isdir(typed):
            self.skipTest("the temp volume keeps letter case")
        os.makedirs(self.path("plugins/a/plugin"))
        self.assertEqual(store.found(typed).top, self.path("plugins/a"))
        self.assertEqual(store.found(os.path.join(typed, "PLUGIN")).top, self.path("plugins/a"))

    def test_18_a_marketplace_file_that_is_a_named_pipe_is_never_opened(self):
        os.remove(self.path(".claude-plugin", "marketplace.json"))
        os.mkfifo(self.path(".claude-plugin", "marketplace.json"))
        probe = ("import sys; sys.path.insert(0, sys.argv[1]); from spec import store; "
                 "print(store.found(sys.argv[2]).top)")
        p = subprocess.run([sys.executable, "-c", probe, LIB, self.path("plugins/a")],
                           env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=scaled(10), universal_newlines=True)
        self.assertEqual((p.returncode, p.stdout), (0, self.repo + "\n"), p.stderr)
        opened = []
        real_open = os.open

        def spy(path, *args, **kwargs):
            opened.append(path)
            return real_open(path, *args, **kwargs)

        with mock.patch("os.open", spy), mock.patch("builtins.open", side_effect=AssertionError):
            self.assertEqual(self.answer("plugins/a"), self.repo)
        self.assertNotIn(self.path(".claude-plugin", "marketplace.json"), opened)

    def test_a_marketplace_file_that_is_a_symbolic_link_registers_nothing(self):
        # Row mr3e-converge R6 (review 4 of row mr2-harness, N2): "a regular file", read with
        # lstat and O_NOFOLLOW as harness reads it; a link to a valid file registers nothing.
        path = self.path(".claude-plugin", "marketplace.json")
        target = self.path(".claude-plugin", "elsewhere.json")
        os.rename(path, target)
        os.symlink(target, path)
        self.assertEqual(self.answer("plugins/a"), self.repo)
        self.assertEqual(store.candidates(self.repo), [self.repo])

    def test_the_marks_are_compared_exactly(self):
        shutil.rmtree(self.path("plugins/b"))
        os.makedirs(self.path("plugins/b", "Spec"))
        with open(self.path("plugins/b", "spec.md"), "w") as fh:
            fh.write("---\nformat: spec/1\n---\n")
        self.assertFalse(store.marked(self.path("plugins/b")))
        self.assertEqual(self.answer("plugins/b"), self.repo)

    def test_the_deepest_candidate_holding_the_marks(self):
        self.mark("plugins")
        self.mark("")
        self.assertEqual(self.answer("plugins/a/plugin/lib"), self.path("plugins/a"))
        self.assertEqual(self.answer("plugins/c"), self.path("plugins"))
        self.assertEqual(self.answer("other"), self.repo)


class TwoStores(Fixture):
    """Two stores at `plugins/a` and `plugins/b`, both registered: each verb run inside one
    reads that one; a third folder with the marks, not registered, reads the top's."""

    TEXT = {"a": "- 1.1 `alpha` MUST answer `ping` with `pong`.\n",
            "b": "- 1.1 `beta` MUST answer `ping` with `pong`.\n",
            "": "- 1.1 `topd` MUST answer `ping` with `pong`.\n",
            "other/c": "- 1.1 `gamma` MUST answer `ping` with `pong`.\n"}

    def setUp(self):
        super().setUp()
        self.market(REGISTERED)
        for rel, lines in self.TEXT.items():
            self.store_at("plugins/" + rel if rel in ("a", "b") else rel, lines,
                          "Ping %s" % lines.split("`")[1])

    def run_tool(self, cwd, *argv):
        return subprocess.run([LAUNCHER] + list(argv), cwd=cwd, env=self.env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=scaled(60))

    def ok(self, cwd, *argv):
        p = self.run_tool(cwd, *argv)
        self.assertEqual(p.returncode, 0, (argv, p.stdout, p.stderr))
        return p.stdout.decode("utf-8")

    def propose(self, cwd, lines, title="Ping"):
        self.ok(cwd, "propose", "--title", title, "--area", "Transport")
        drafts = os.path.join(cwd, "spec", "proposed")
        name = sorted(os.listdir(drafts))[-1]
        path = os.path.join(drafts, name)
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text[:text.index("Replace this line")] + lines)
        return int(name[:4])

    def store_at(self, rel, lines, title):
        """A store of one accepted record holding `lines`, made at a scratch checkout's top
        by `propose` and `accept`, then moved to `rel`."""
        scratch = os.path.join(self.tmp, "scratch")
        os.makedirs(scratch)
        self.git(scratch, "init", "-q", "-b", "main")
        self.propose(scratch, lines, title)
        self.ok(scratch, "accept", "1", "--source", SOURCE)
        where = self.path(rel) if rel else self.repo
        os.makedirs(where, exist_ok=True)
        for name in ("SPEC.md", "spec"):
            shutil.move(os.path.join(scratch, name), os.path.join(where, name))
        shutil.rmtree(scratch)

    def said(self, cwd):
        answer = json.loads(self.ok(cwd, "statements", "--json"))
        return [s["text"] if "text" in s else s for s in answer["statements"]]

    def test_each_verb_in_a_store_reads_that_store(self):
        for rel, word in (("plugins/a", "alpha"), ("plugins/b", "beta")):
            here = self.path(rel)
            inner = os.path.join(here, "plugin", "lib")
            os.makedirs(inner, exist_ok=True)
            for cwd in (here, inner):
                self.assertIn(word, json.dumps(self.said(cwd)), cwd)
                self.assertNotIn("topd", json.dumps(self.said(cwd)), cwd)
                self.assertIn("SPEC.md is current", self.ok(cwd, "render"))
                self.assertEqual(self.run_tool(cwd, "render", "--check").returncode, 0)
                self.assertIn("accept spec record 1 Ping %s:" % word, self.ok(cwd, "log"))
            number = self.propose(here, lines="- 2.1 `%s` SHOULD log `ping`.\n" % word,
                                  title="Log")
            self.assertEqual(number, 2)
            self.assertIn("Recorded: spec record 2.",
                          self.ok(inner, "accept", "2", "--source", SOURCE))
            self.assertIn("`%s` SHOULD log" % word, self.read(rel, "SPEC.md"))
            number = self.propose(here, lines="- 3.1 `%s` MAY drop `ping`.\n" % word,
                                  title="Drop")
            self.ok(inner, "reject", "3", "--reason", "not now")
            self.assertIn("reject spec record 3 Drop", self.ok(inner, "log"))
        self.assertNotIn("SHOULD log", self.read("", "SPEC.md"))
        self.assertEqual(sorted(os.listdir(self.path("spec"))),
                         ["0001-ping-topd.md", "log.jsonl", "proposed"])
        self.assertEqual(os.listdir(self.path("spec", "proposed")), [])

    def test_status_repo_names_the_top_and_is_not_looked_up(self):
        """Row R12: `status --repo DIR` reads the store at the top of DIR's checkout, as
        `statements --repo DIR` does; with no `--repo` the working folder is looked up."""
        from spec import status
        here = self.path("plugins", "a")
        with mock.patch("os.getcwd", return_value=here):
            given = status.own_lists(status.start_of(here), True)
            looked = status.own_lists(status.start_of(None), False)
        self.assertIn("topd", json.dumps(given))
        self.assertNotIn("alpha", json.dumps(given))
        self.assertIn("alpha", json.dumps(looked))
        # `run_states` passes whether `--repo` was given
        calls = []

        def own(*args):
            calls.append(args)
            raise status.Refusal("stop")

        with mock.patch.object(status, "own_lists", side_effect=own), \
                mock.patch.object(status, "holder_of", return_value=self.repo), \
                mock.patch("spec.allocation.keys_of", return_value=["k"]), \
                mock.patch("os.getcwd", return_value=here):
            for argv in (["--repo", here], []):
                with self.assertRaises(status.Refusal):
                    status.run_states(argv, None)
        self.assertEqual(calls, [(here, True), (here, False)])
        statements = json.loads(self.ok(self.repo, "statements", "--json", "--repo", here))
        self.assertIn("topd", json.dumps(statements))

    def test_an_unregistered_store_reads_the_top_s(self):
        here = self.path("other", "c")
        self.assertIn("topd", json.dumps(self.said(here)))
        self.assertNotIn("gamma", json.dumps(self.said(here)))

    def read(self, rel, name):
        with open(os.path.join(self.path(rel) if rel else self.repo, name),
                  encoding="utf-8") as fh:
            return fh.read()

    def gates(self):
        with open(self.path(".claude", "edit-gates"), encoding="utf-8") as fh:
            return [line for line in fh.read().split("\n") if line and line[0] != "#"]

    def test_a_store_below_the_top_writes_the_top_s_gate_list(self):
        """A store below the top puts its lines on the git top's `.claude/edit-gates`, each
        its path from the top, the list the session guard reads; the top's store keeps its
        own lines there."""
        os.makedirs(self.path("plugins", "a", "plugin"))
        said = self.ok(self.path("plugins", "a", "plugin"), "render")
        self.assertIn("now on the edit-gates list .claude/edit-gates", said)
        self.assertEqual(self.gates(), ["plugins/a/SPEC.md", "plugins/a/spec/log.jsonl",
                                        "plugins/a/spec/[0-9]*.md"])
        self.assertFalse(os.path.lexists(self.path("plugins", "a", ".claude")))
        self.ok(self.path("plugins", "b"), "render")
        self.ok(self.repo, "render")
        self.assertEqual(self.gates(), [
            "plugins/a/SPEC.md", "plugins/a/spec/log.jsonl", "plugins/a/spec/[0-9]*.md",
            "plugins/b/SPEC.md", "plugins/b/spec/log.jsonl", "plugins/b/spec/[0-9]*.md",
            "SPEC.md", "spec/log.jsonl", "spec/[0-9]*.md"])
        self.assertNotIn("edit-gates", self.ok(self.path("plugins", "a"), "render"))


if __name__ == "__main__":
    unittest.main()
