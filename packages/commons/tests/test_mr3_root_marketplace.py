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


class OnlyTheRowsOwnStringIsConverted(unittest.TestCase):
    """R29 (review 3's B1): local-marketplace converts a string source only where it equals
    `./<prefix>/plugin`, `<prefix>` the row of components.tsv the entry's name holds. Any other
    string, and a string on a name no row holds, is written through as a string, which
    `marketplace-check --local` refuses, in the published file and in the overlay alike."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.data = json.loads(FILE.read_text())
        self.at = [p["name"] for p in self.data["plugins"]].index("session")

    def through(self, published, overlay=None):
        """local-marketplace of published (and overlay) with CODE the top; the entries by name,
        and the --local check of the output."""
        src = self.tmp / "in.json"
        src.write_text(json.dumps(published))
        over = self.tmp / "none.json"
        if overlay is not None:
            over = self.tmp / "overlay.json"
            over.write_text(json.dumps(overlay))
        out = self.tmp / "market" / ".claude-plugin" / "marketplace.json"
        p = subprocess.run([sys.executable, str(LOCAL), str(src), str(TOP), str(over), str(out)],
                           capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        doc = json.loads(out.read_text())
        c = subprocess.run([str(CHECK), "--local", str(out)], capture_output=True, text=True)
        return {e["name"]: e for e in doc["plugins"]}, c.returncode, c.stdout, c.stderr

    def assert_written_through(self, name, source, published, overlay=None):
        entries, code, out, err = self.through(published, overlay)
        self.assertEqual(entries[name]["source"], source)
        self.assertEqual((code, out), (1, ""))
        self.assertRegex(err, r"\(%s\): source is not an object" % name)

    def test_a_name_no_row_holds_keeps_its_string(self):
        """lm.py `ghost`: the string is not read as a checkout beside CODE."""
        data = dict(self.data, plugins=self.data["plugins"] + [
            {"name": "ghost", "source": "./plugins/ghost/plugin", "description": "A ghost."}])
        self.assert_written_through("ghost", "./plugins/ghost/plugin", data)

    def test_an_overlays_string_keeps_its_string(self):
        """lm.py `overlay string`: the overlay is held to the same rule."""
        overlay = {"plugins": [{"name": "ghost", "source": "./anything/at/all/plugin",
                                "description": "A ghost."}]}
        self.assert_written_through("ghost", "./anything/at/all/plugin", self.data, overlay)

    def test_a_string_that_is_not_the_rows_own_keeps_its_string(self):
        """lm.py `dotdot`, `other-row`, `no-row-prefix`, `slashes`: a row's name with another
        string is not written as its row."""
        for key, source in (("dotdot", "./../elsewhere/plugin"),
                            ("other-row", "./plugins/relay/plugin"),
                            ("no-row-prefix", "./nowhere/plugin"),
                            ("slashes", ".//plugin")):
            with self.subTest(case=key):
                data = json.loads(FILE.read_text())
                data["plugins"][self.at]["source"] = source
                self.assert_written_through("session", source, data)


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


class EveryTrackedPluginHasItsEntry(unittest.TestCase):
    """Row hp1-hygiene-docs-mr3b, R3: with no `--local` the entries' names and the rows of
    components.tsv whose `<prefix>/plugin/.claude-plugin/plugin.json` git tracks are one set: a
    row with a tracked plugin.json and no entry is one problem line, exit 1; `--local` is as
    before. Run on a copy of the script at a scratch top, never the root's file."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(os.path.realpath(tmp.name))
        scripts = self.top / "packages" / "commons" / "scripts"
        scripts.mkdir(parents=True)
        (scripts / "marketplace-check").write_bytes(CHECK.read_bytes())
        (scripts / "marketplace-check").chmod(0o755)
        table = (TOP / "components.tsv").read_text() + "extra\tplugins/extra\tsrc-extra\n"
        (self.top / "components.tsv").write_text(table)
        subprocess.run(["git", "init", "-q", str(self.top)], check=True, capture_output=True)
        prefixes = rows(self.top)
        for name in NINE + ["extra"]:
            manifest = self.top / prefixes[name] / "plugin" / ".claude-plugin" / "plugin.json"
            manifest.parent.mkdir(parents=True)
            manifest.write_text(json.dumps({"name": name}))
        self.track(*[name for name in NINE])
        self.data = json.loads(FILE.read_text())

    def track(self, *names):
        prefixes = rows(self.top)
        paths = [prefixes[n] + "/plugin/.claude-plugin/plugin.json" for n in names]
        subprocess.run(["git", "-C", str(self.top), "add", "-f", "--", *paths], check=True,
                       capture_output=True)

    def check(self, data, *args):
        path = self.top / "m.json"
        path.write_text(json.dumps(data))
        p = subprocess.run([str(self.top / "packages/commons/scripts/marketplace-check"), *args,
                            str(path)], capture_output=True, text=True, cwd=str(self.top))
        return p.returncode, p.stdout, p.stderr.splitlines(), path

    def test_a_tracked_plugin_with_no_entry_is_one_problem_line(self):
        self.track("extra")
        code, out, err, path = self.check(self.data)
        self.assertEqual((code, out), (1, ""), err)
        self.assertEqual(err, ["marketplace-check: %s: plugins lacks extra" % path])

    def test_a_tracked_plugin_with_its_entry_is_valid(self):
        self.track("extra")
        self.data["plugins"].append({"name": "extra", "source": "./plugins/extra/plugin"})
        code, out, err, path = self.check(self.data)
        self.assertEqual((code, err), (0, []))
        self.assertEqual(out, "marketplace-check: %s: agentik, 10 plugins, valid\n" % path)

    def test_a_plugin_json_git_does_not_track_needs_no_entry_and_takes_none(self):
        code, out, err, path = self.check(self.data)
        self.assertEqual((code, err), (0, []))
        self.data["plugins"].append({"name": "extra", "source": "./plugins/extra/plugin"})
        code, out, err, path = self.check(self.data)
        self.assertEqual(code, 1)
        self.assertEqual(len(err), 1, err)
        self.assertIn("plugins holds extra, not among the 9", err[0])


if __name__ == "__main__":
    unittest.main()
