"""scripts/marketplace-check's description rules (wish-list rows n337 and n340).

n337: under `--local` an entry and its checkout's plugin.json pass only where both
descriptions are strings and equal; two absent, two null or two equal non-strings
are drift. n340: a description of 200 characters or more is a problem line in both
modes (GUIDE.md §2: under 200). Every fixture is planted under a temp dir; nothing
reads the network or the live home."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "scripts" / "marketplace-check"
FILE = ROOT.parents[1] / ".claude-plugin" / "marketplace.json"  # the root's (row mr3-build R25)
ABSENT = object()


def plant(code, name, description):
    """A checkout of agentik-<name> under code whose plugin.json holds description;
    ABSENT leaves the key out."""
    folder = Path(code, "agentik-" + name, "plugin", ".claude-plugin")
    folder.mkdir(parents=True, exist_ok=True)
    manifest = {"name": name, "version": "0.1.0"}
    if description is not ABSENT:
        manifest["description"] = description
    (folder / "plugin.json").write_text(json.dumps(manifest))


def check(*args):
    p = subprocess.run([str(CHECK), *args], capture_output=True, text=True, cwd=str(ROOT))
    return p.returncode, p.stdout, p.stderr


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = json.loads(FILE.read_text())
        self.code = os.path.join(self.tmp.name, "code")

    def tearDown(self):
        self.tmp.cleanup()

    def published(self, plugins):
        path = os.path.join(self.tmp.name, "published.json")
        Path(path).write_text(json.dumps(dict(self.data, plugins=plugins)))
        return check(path)

    def on_file(self, first):
        """The nine on file:// urls, each checkout matching, save the first entry's
        description, set on both sides to `first` (ABSENT leaves it out of both)."""
        nine = [dict(p, source={"source": "git-subdir", "path": "plugin",
                                 "url": Path(self.code, "agentik-" + p["name"]).as_uri()})
                 for p in self.data["plugins"]]
        if first is ABSENT:
            del nine[0]["description"]
        else:
            nine[0]["description"] = first
        for p in nine:
            plant(self.code, p["name"], p.get("description", ABSENT))
        path = os.path.join(self.tmp.name, "local.json")
        Path(path).write_text(json.dumps(dict(self.data, plugins=nine)))
        return nine[0]["name"], check("--local", path)


class N337BothSidesTest(Fixture):
    def test_matching_strings_pass(self):
        _, (code, out, err) = self.on_file("A made-up text.")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith(", 9 plugins, valid\n"), out)

    def test_both_absent_is_drift(self):
        name, (code, out, err) = self.on_file(ABSENT)
        self.assertEqual(code, 1, err)
        self.assertIn("plugins[0] (%s): plugin.json's description differs" % name, err)
        self.assertIn("plugins[0] (%s): marketplace: (none)" % name, err)

    def test_both_null_is_drift(self):
        name, (code, out, err) = self.on_file(None)
        self.assertEqual(code, 1, err)
        self.assertIn("plugins[0] (%s): plugin.json's description differs" % name, err)

    def test_two_equal_non_strings_are_drift(self):
        for value in (123, ["a"], {"a": 1}, True):
            with self.subTest(value=value):
                name, (code, out, err) = self.on_file(value)
                self.assertEqual(code, 1, err)
                self.assertIn("plugins[0] (%s): plugin.json's description differs" % name, err)


class N340BoundTest(Fixture):
    def test_published_199_passes_200_fails(self):
        plugins = [dict(p) for p in self.data["plugins"]]
        plugins[0]["description"] = "x" * 199
        code, out, err = self.published(plugins)
        self.assertEqual((code, err), (0, ""))
        plugins[0]["description"] = "x" * 200
        code, out, err = self.published(plugins)
        self.assertEqual(code, 1, err)
        self.assertEqual(err.count("\n"), 1, err)
        self.assertIn("plugins[0] (%s): description is 200 characters; the bound is under 200"
                      % plugins[0]["name"], err)

    def test_local_250_fails_even_where_plugin_json_matches(self):
        name, (code, out, err) = self.on_file("y" * 250)
        self.assertEqual(code, 1, err)
        self.assertEqual(err.count("\n"), 1, err)
        self.assertIn("plugins[0] (%s): description is 250 characters; the bound is under 200"
                      % name, err)

    def test_characters_not_bytes(self):
        name, (code, out, err) = self.on_file("é" * 199)
        self.assertEqual((code, err), (0, ""))

    def test_the_committed_file_stays_valid(self):
        code, out, err = check()
        self.assertEqual((code, err), (0, ""))


if __name__ == "__main__":
    unittest.main()
