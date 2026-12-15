"""Tests of the root's marketplace file against the tree: each entry's source is a plugin folder
whose manifest carries the entry's name, each plugin component of components.tsv has one entry,
in that file's order, and no source is absolute or leaves the repo."""

import json
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MARKETPLACE = ROOT / ".claude-plugin" / "marketplace.json"
# commons' copy, removed: the root's file is the suite's one marketplace file (row mr3-build R25)
COMMONS = ROOT / "packages" / "commons" / ".claude-plugin" / "marketplace.json"
MANIFEST = Path(".claude-plugin") / "plugin.json"


def components(root):
    """The (name, prefix) rows of components.tsv, in order."""
    rows = []
    for line in (root / "components.tsv").read_text().splitlines():
        cols = line.split("\t")
        if line[:1].isalpha() and len(cols) == 3:
            rows.append((cols[0], cols[1]))
    return rows


def plugin_components(root):
    """The components whose prefix holds plugin/.claude-plugin/plugin.json, as (name, source)."""
    return [(name, "./%s/plugin" % prefix) for name, prefix in components(root)
            if (root / prefix / "plugin" / MANIFEST).is_file()]


def problems(root, data):
    """One line per way the marketplace data disagrees with the tree under root."""
    out = []
    entries = data.get("plugins", [])
    top = root.resolve()
    for entry in entries:
        name, source = entry.get("name"), entry.get("source")
        if not isinstance(source, str) or not source.startswith("./"):
            out.append("%s: source is not a relative path string: %r" % (name, source))
            continue
        folder = (root / source).resolve()
        if folder != top and top not in folder.parents:
            out.append("%s: source leaves the repo: %s" % (name, source))
            continue
        manifest = folder / MANIFEST
        if not manifest.is_file():
            out.append("%s: no %s under %s" % (name, MANIFEST, source))
            continue
        if json.loads(manifest.read_text()).get("name") != name:
            out.append("%s: the manifest under %s has another name" % (name, source))
    listed = [(e.get("name"), e.get("source")) for e in entries]
    for name, source in plugin_components(root):
        count = listed.count((name, source))
        if count != 1:
            out.append("%s: %d entries with source %s" % (name, count, source))
    if listed != plugin_components(root):
        out.append("the entries are not components.tsv's plugins in its order")
    return out


class MarketplaceTest(unittest.TestCase):

    def setUp(self):
        self.assertTrue(MARKETPLACE.is_file(), "no %s" % MARKETPLACE.relative_to(ROOT))
        self.data = json.loads(MARKETPLACE.read_text())

    def test_entries_match_the_tree(self):
        self.assertEqual(problems(ROOT, self.data), [])

    def test_one_entry_per_plugin_component(self):
        self.assertEqual([e["name"] for e in self.data["plugins"]],
                         [name for name, _ in plugin_components(ROOT)])

    def test_name_and_owner(self):
        self.assertEqual(self.data["name"], "agentik")
        self.assertEqual(self.data["owner"], {"name": "agentik-dev"})

    def test_commons_copy_is_absent(self):
        self.assertFalse(os.path.lexists(COMMONS), "%s is back" % COMMONS.relative_to(ROOT))

    def test_descriptions_are_the_manifests(self):
        for entry in self.data["plugins"]:
            manifest = json.loads((ROOT / entry["source"] / MANIFEST).read_text())
            self.assertEqual(entry.get("description"), manifest.get("description"), entry["name"])


class CheckerTest(unittest.TestCase):
    """The checker is not vacuous: each way out of the tree is a finding."""

    def entries(self, **change):
        data = json.loads(MARKETPLACE.read_text())
        data["plugins"][0].update(change)
        return problems(ROOT, data)

    def test_absolute_source_is_a_finding(self):
        self.assertTrue(self.entries(source=str(ROOT / "plugins" / "session" / "plugin")))

    def test_source_leaving_the_repo_is_a_finding(self):
        self.assertTrue(self.entries(source="./../plugins/session/plugin"))

    def test_folder_without_a_manifest_is_a_finding(self):
        self.assertTrue(self.entries(source="./plugins/session"))

    def test_another_name_is_a_finding(self):
        self.assertTrue(self.entries(name="relay"))

    def test_a_missing_or_reordered_entry_is_a_finding(self):
        data = json.loads(MARKETPLACE.read_text())
        data["plugins"] = data["plugins"][1:]
        self.assertTrue(problems(ROOT, data))
        data = json.loads(MARKETPLACE.read_text())
        data["plugins"].reverse()
        self.assertTrue(problems(ROOT, data))


if __name__ == "__main__":
    unittest.main()
