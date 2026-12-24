"""Where a repository's records are is asked of the resolver the caller hands in (row
s2-work-cutover, W58): `agentik_core` carries none, so with none handed in the records are the
repository's own. Every repository and records folder is made up, in a temporary folder.
Python 3.9 floor.
"""
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
for part in (HERE.parent / "lib", HERE):
    if str(part) not in sys.path:
        sys.path.insert(0, str(part))

import test_work_stage as stage_tests  # noqa: E402  (its fixture)
from agentik_core import stage, work_cli  # noqa: E402

git, put = stage_tests.git, stage_tests.put


def resolver():
    """The suite's one resolver, loaded by its path as a caller that carries it would import it."""
    spec = importlib.util.spec_from_file_location(
        "resolver_under_test", HERE.parent / "scripts" / "agentik_records.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        home = self.tmp / "os-home"
        home.mkdir()
        quiet = mock.patch.dict(os.environ, {"HOME": str(home), "GIT_CONFIG_NOSYSTEM": "1"})
        quiet.start()
        self.addCleanup(quiet.stop)
        self.resolver = resolver()

    def keep_out(self, repo, key=True):
        """`repo` declares its records out; with `key` they are in another repository."""
        put(repo / ".hygiene-allow", "records: out\n")
        git(repo, "add", ".hygiene-allow")
        git(repo, "commit", "-q", "-m", "records out")
        if not key:
            return None
        holder = self.tmp / "store-hq"
        holder.mkdir()
        git(holder, "init", "-q", "-b", "main")
        kept = holder / "repos" / repo.name
        kept.mkdir(parents=True)
        git(repo, "config", "agentik.records", str(kept))
        return str(kept)


class TestRecordsHome(Case):
    def repo(self, name):
        path = self.tmp / name
        path.mkdir()
        git(path, "init", "-q", "-b", "main")
        git(path, "commit", "-q", "--allow-empty", "-m", "first")
        return path

    def test_a_caller_that_carries_a_resolver(self):
        own, out, unset = self.repo("plum"), self.repo("pear"), self.repo("quince")
        kept = self.keep_out(out)
        self.keep_out(unset, key=False)
        bare = self.tmp / "no-repository"
        bare.mkdir()
        self.assertEqual({p.name: stage.records_home(str(p), self.resolver)
                          for p in (own, out, unset, bare)},
                         {"plum": (False, None), "pear": (True, kept), "quince": (True, None),
                          "no-repository": (False, None)})

    def test_a_resolver_that_fails_leaves_the_repository_its_own(self):
        repo = self.repo("pear")
        self.keep_out(repo)
        for error in (self.resolver.NoRepo("no"), OSError("no"),
                      stage.subprocess.TimeoutExpired("git", 1)):
            with self.subTest(type(error).__name__), \
                    mock.patch.object(self.resolver, "resolve", side_effect=error):
                self.assertEqual(stage.records_home(str(repo), self.resolver), (False, None))

    def test_a_caller_that_carries_none(self):
        repo = self.repo("pear")
        self.keep_out(repo)
        # one the interpreter could import is not looked for
        with mock.patch.dict(sys.modules, {"agentik_" + "records": self.resolver}):
            self.assertEqual(stage.records_home(str(repo)), (False, None))


class TestStatus(Case):
    """`agentik work status` names a cut row's page from the records its caller resolves."""

    def test_the_page_of_a_cut_row(self):
        tree = stage_tests.Tree(str(self.tmp))
        tree.load()
        kept = self.keep_out(tree.pear)
        put(Path(kept) / "history" / "sittings" / "2025-12-12-3-r-building.md",
            "# Page\n\n## Done-ness\n- [ ] kept out\n\n## Next act\nread it here\n")

        def cut(**more):
            code, out, err = tree.new(
                "status", "--json", fn=lambda argv, **kw: work_cli.run_work(argv, **kw, **more))
            self.assertEqual(code, 0, out + err)
            got = {r["row"]: r for r in json.loads(out)["rows"]}["r-building"]["cut"]
            return got["charter"], got["unchecked"], got["next_act"]

        self.assertEqual(cut(resolver=self.resolver), (
            "history/sittings/2025-12-12-3-r-building.md", ["- [ ] kept out"], "read it here"))
        self.assertEqual(cut(), (
            "history/sittings/2025-12-11-1.md", ["- [ ] two"], "write the second"))


if __name__ == "__main__":
    unittest.main()
