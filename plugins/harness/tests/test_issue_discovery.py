"""Issue discovery with the shipped public map and no GitHub access."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentik_suite import cli, issues, plan


class Discovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = {"HOME": tmp.name, "PATH": "/usr/bin:/bin"}
        self.calls = []
        public = Path(__file__).resolve().parents[1] / "plugin" / "lib" / "public.json"
        self.historical = json.loads(public.read_text(encoding="utf-8"))["tools"]["suite"]

    def gh(self, argv, env):
        verb, repo = argv[2], argv[argv.index("-R") + 1]
        self.calls.append((verb, repo))
        row = {"number": 1, "title": "one\nline", "body": "data\x1b[31m"}
        if verb == "list":
            answer = [row] if repo.lower() == plan.SOURCE.lower() else []
        else:
            self.assertEqual((verb, argv[3]), ("view", "1"))
            answer = row
        return 0, json.dumps(answer).encode(), b"", "ran"

    def invoke(self, *args, expected=0):
        out, err = io.StringIO(), io.StringIO()
        self.calls.clear()
        with patch.object(issues, "_ready", return_value="active"), \
                patch.object(issues.send, "_run", side_effect=self.gh):
            rc = cli.main(["issues", "--json", *args], env=self.env, out=out, err=err)
        self.assertEqual(rc, expected, out.getvalue() + err.getvalue())
        return json.loads(out.getvalue())

    def test_default_list_and_show_use_the_same_product_reference(self):
        data = self.invoke("--all")
        self.assertEqual(data["schema"], "agentik.issues/1")
        self.assertEqual(self.calls.count(("list", plan.SOURCE)), 1)
        self.assertIn(self.historical, plan.FORMER_SOURCES)
        self.assertIn(("list", self.historical), self.calls)
        row, = data["issues"]
        self.assertEqual((row["repo"], row["title"]), (plan.SOURCE, "one line"))
        shown = self.invoke("show", "%s#%d" % (row["repo"], row["number"]))
        self.assertEqual(self.calls, [("view", plan.SOURCE)])
        self.assertTrue(shown["untrusted"])
        self.assertNotIn("\x1b", shown["body"])
        self.assertTrue(self.invoke("--check", expected=1)["issues"])

    def test_explicit_selection_replaces_defaults_and_deduplicates(self):
        data = self.invoke("--repo", "org/extra", "--repo", "Org/Extra")
        self.assertEqual(self.calls, [("list", "org/extra")])
        self.assertEqual(data["issues"], [])
        self.assertEqual(len(self.invoke("--repo", plan.SOURCE)["issues"]), 1)
        self.assertEqual(self.calls, [("list", plan.SOURCE)])

    def test_aliases_share_one_read_and_historical_numbers_stay_put(self):
        table = {"tools": {"one": plan.SOURCE.upper(), "two": plan.SOURCE}}
        with patch.object(issues, "_public", return_value=table):
            self.assertEqual(len(self.invoke()["issues"]), 1)
            self.assertEqual(len(self.calls), 1)
        for name in ("suite", self.historical):
            self.invoke("show", name + "#1")
            self.assertEqual(self.calls, [("view", self.historical)])

    def test_default_discovery_does_not_expand_write_targets(self):
        self.invoke("label", plan.SOURCE + "#1", "triaged", "--dry-run", expected=2)
        self.assertEqual(self.calls, [])
