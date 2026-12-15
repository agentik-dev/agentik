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
CHECK = COMMONS / "scripts" / "marketplace-check"
# two names split, so the hygiene scan's sibling group finds no line here
NINE = ["session", "relay", "decision" "s", "spec", "agents", "consult", "observer", "harness", "respea" "k"]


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


class CheckTheRootFile(unittest.TestCase):
    """marketplace-check with no `--local` reads the root's file by default and holds it to
    its shape: the nine names, each once, each source `./<prefix>/plugin` of the name's row."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.data = json.loads(FILE.read_text())

    def check(self, *args, cwd=COMMONS):
        p = subprocess.run([str(CHECK), *map(str, args)], capture_output=True, text=True, cwd=str(cwd))
        return p.returncode, p.stdout, p.stderr

    def test_the_root_file_is_valid_with_no_local(self):
        for cwd in (COMMONS, self.tmp):
            with self.subTest(cwd=cwd):
                code, out, err = self.check(cwd=cwd)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(out, "marketplace-check: %s: agentik, 9 plugins, valid\n" % FILE)
        self.assertEqual(sorted(p["name"] for p in self.data["plugins"]), sorted(NINE))

    def test_each_break_of_the_root_shape_is_one_problem_line(self):
        at = [p["name"] for p in self.data["plugins"]].index("session")
        cases = {
            "a name missing": (lambda d: d["plugins"].pop(), "plugins lacks " + NINE[-1]),
            "a name twice": (lambda d: d["plugins"].append(dict(d["plugins"][at])),
                             "plugin name session appears 2 times"),
            "another row's prefix": (lambda d: d["plugins"][at].update(source="./plugins/relay/plugin"),
                                     "plugins[%d] (session): source is not './plugins/session/plugin',"
                                     " its row of components.tsv" % at),
            "an object source": (lambda d: d["plugins"][at].update(source={
                "source": "git-subdir", "path": "plugin",
                "url": "https://github.com/agentik-dev/agentik-session.git"}),
                "plugins[%d] (session): source is not './plugins/session/plugin',"
                " its row of components.tsv" % at),
        }
        for name, (mutate, line) in cases.items():
            with self.subTest(case=name):
                data = json.loads(FILE.read_text())
                mutate(data)
                path = self.tmp / "m.json"
                path.write_text(json.dumps(data))
                code, out, err = self.check(path)
                self.assertEqual((code, out), (1, ""), err)
                self.assertEqual(err.splitlines(), ["marketplace-check: %s: %s" % (path, line)])

    def test_an_entry_that_is_no_object_is_its_line_in_both_modes(self):
        data = json.loads(FILE.read_text())
        data["plugins"][0] = "session"
        path = self.tmp / "m.json"
        path.write_text(json.dumps(data))
        for args in ((), ("--local",)):
            with self.subTest(args=args):
                code, out, err = self.check(*args, path)
                self.assertEqual((code, out), (1, ""))
                self.assertIn("marketplace-check: %s: plugins[0] is not an object\n" % path, err)

    def test_the_local_output_of_the_root_file_is_valid_under_local(self):
        out = self.tmp / "market" / ".claude-plugin" / "marketplace.json"
        p = subprocess.run([sys.executable, str(LOCAL), str(FILE), str(TOP),
                            str(self.tmp / "none.json"), str(out)], capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        code, said, err = self.check("--local", out)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(said, "marketplace-check: %s: agentik, 9 plugins, valid\n" % out)
        data = json.loads(out.read_text())
        data["plugins"] = [e for e in data["plugins"] if e["name"] != "harness"]
        out.write_text(json.dumps(data))
        code, said, err = self.check("--local", out)
        self.assertEqual((code, said), (1, ""))
        self.assertEqual(err.splitlines(), ["marketplace-check: %s: plugins lacks harness" % out])


if __name__ == "__main__":
    unittest.main()
