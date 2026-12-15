"""Row mr3-build, ruling R25: the marketplace's two scripts read the root's
`.claude-plugin/marketplace.json`, the one file of the suite. local-marketplace writes an entry
whose `source` is the string `./<prefix>/plugin` as the object it writes for a row of
components.tsv; every output is under a temp dir, never the live marketplace folder."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

COMMONS = Path(__file__).resolve().parents[1]
TOP = COMMONS.parents[1]
FILE = TOP / ".claude-plugin" / "marketplace.json"
LOCAL = COMMONS / "scripts" / "local-marketplace"


def rows(top):
    """{name: prefix} of top's components.tsv."""
    cols = [line.split("\t") for line in (top / "components.tsv").read_text().splitlines()
            if not line.startswith("#")]
    return {c[0]: c[1] for c in cols if len(c) == 3}


class LocalMarketplaceFromTheRoot(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.data = json.loads(FILE.read_text())

    def written(self, published, code):
        out = self.tmp / "market" / ".claude-plugin" / "marketplace.json"
        p = subprocess.run([sys.executable, str(LOCAL), str(published), str(code),
                            str(self.tmp / "none.json"), str(out)], capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        return json.loads(out.read_text())

    def test_a_string_source_is_written_as_the_component_object(self):
        doc = self.written(FILE, TOP)
        prefixes = rows(TOP)
        self.assertEqual({k: v for k, v in doc.items() if k != "plugins"},
                         {k: v for k, v in self.data.items() if k != "plugins"})
        self.assertEqual([p["name"] for p in doc["plugins"]], [p["name"] for p in self.data["plugins"]])
        for entry, given in zip(doc["plugins"], self.data["plugins"]):
            with self.subTest(name=entry["name"]):
                self.assertEqual(list(entry), ["name", "source", "description"])
                self.assertEqual(entry["description"], given["description"])
                self.assertEqual(entry["source"], {
                    "source": "git-subdir", "url": Path(os.path.abspath(TOP)).as_uri(),
                    "path": prefixes[entry["name"]] + "/plugin"})
                self.assertEqual(list(entry["source"]), ["source", "url", "path"])

    def test_the_string_and_the_object_form_write_the_same_entry(self):
        """The root's file and the same entries in the object form commons' file held
        (public url, path `plugin`) write equal entries, by name."""
        legacy = dict(self.data, plugins=[
            dict(p, source={"source": "git-subdir", "path": "plugin",
                            "url": "https://github.com/agentik-dev/agentik-%s.git" % p["name"]})
            for p in self.data["plugins"]])
        old = self.tmp / "legacy.json"
        old.write_text(json.dumps(legacy))
        from_root = {p["name"]: p for p in self.written(FILE, TOP)["plugins"]}
        from_objects = {p["name"]: p for p in self.written(old, TOP)["plugins"]}
        self.assertEqual(from_root, from_objects)

    def test_a_folder_of_checkouts_reads_agentik_name_with_path_plugin(self):
        """CODE with no components.tsv: each tool reads its own checkout, as before."""
        doc = self.written(FILE, self.tmp / "code")
        for entry in doc["plugins"]:
            self.assertEqual(entry["source"], {
                "source": "git-subdir", "url": Path(self.tmp, "code", "agentik-" + entry["name"]).as_uri(),
                "path": "plugin"})


if __name__ == "__main__":
    unittest.main()
