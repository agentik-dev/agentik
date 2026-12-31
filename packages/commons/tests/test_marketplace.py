"""The `agentik` marketplace (agentik-r1 5.2, design/45): the committed file passes
scripts/marketplace-check, each broken shape exits 1, usage exits 2, and
`make local-marketplace` writes the same entries with file:// urls into a
scratch folder, plus an overlay's further entries, which `--local` holds to the
nine's shape. The published file is the root's `.claude-plugin/marketplace.json` (row mr3-build
R25): the nine plugins, each source `./<prefix>/plugin`. No entry holds a
`version`: plugin.json is the one pin (packet m1, M1 to M7). Every overlay is
the test's own; nothing reads the network. Under `--local` each entry's checkout
holds a plugin.json whose description is the entry's (packet ux15-plugin-descs R1):
each fixture checkout is planted under the temp dir."""
import copy
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "scripts" / "marketplace-check"
LOCAL = ROOT / "scripts" / "local-marketplace"
FILE = ROOT.parents[1] / ".claude-plugin" / "marketplace.json"
TOOLS = ["agents", "consult", "decisions", "harness", "observer", "relay", "respeak", "session", "spec"]
SPEC = ("Checks the form of a product requirements file (requirements/1), with a lint"
        " that also runs as one file copied into the product's repository.")
PUBLIC = "https://github.com/agentik-dev/agentik-%s.git"
VERSION_SET = "version is set; plugin.json holds the one version"
# the removed script and target, split so the packet's grep finds no line here
GONE, GONE_TARGET = "marketplace" "-versions", "make" " versions"
EXTRA = {"name": "extra", "description": "A made-up plugin.",
         "source": {"source": "git-subdir", "path": "plugin",
                    "url": "https://github.com/agentik-dev/agentik-extra.git"}}


def objects(plugins, url=None):
    """The entries in the object form an overlay and the local file use: `url(name)` or the
    public url, path `plugin`."""
    return [dict(p, source={"source": "git-subdir",
                            "url": url(p["name"]) if url else PUBLIC % p["name"],
                            "path": "plugin"}) for p in plugins]


def plant(code, name, description, path="plugin"):
    """A checkout of agentik-<name> under code whose plugin.json holds description;
    None leaves the key out."""
    folder = Path(code, "agentik-" + name, path, ".claude-plugin")
    folder.mkdir(parents=True, exist_ok=True)
    manifest = {"name": name, "version": "0.1.0"}
    if description is not None:
        manifest["description"] = description
    (folder / "plugin.json").write_text(json.dumps(manifest))
    return folder / "plugin.json"


def plant_all(code, plugins):
    """A matching checkout for every entry."""
    for p in plugins:
        if isinstance(p, dict) and isinstance(p.get("name"), str):
            plant(code, p["name"], p.get("description"))


def plant_import(code, plugins):
    """`code` as the import the cutover needs (row s2-cutover-replay, R45): each published plugin
    in its component, and import.lock, a final tag a component and the root ledger at HEAD."""
    env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": os.path.dirname(code), "LANG": "en_US.UTF-8",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_AUTHOR_NAME": "Test", "GIT_COMMITTER_NAME": "Test",
           "GIT_AUTHOR_EMAIL": "test" + "@example.invalid",
           "GIT_COMMITTER_EMAIL": "test" + "@example.invalid"}

    def git(*args):
        return subprocess.run(["git", "-C", code] + list(args), check=True, env=env,
                              capture_output=True, text=True).stdout.strip()

    prefixes = {p["name"]: p["source"][len("./"):-len("/plugin")] for p in plugins}
    files = {"%s/plugin/.claude-plugin/plugin.json" % prefixes[p["name"]]: json.dumps(
        {"name": p["name"], "version": "0.1.0", "description": p.get("description")}) for p in plugins}
    files.update({
        "components.tsv": "".join("%s\t%s\tmade-up\n" % row for row in prefixes.items()),
        ".claude-plugin/marketplace.json": FILE.read_text(encoding="utf-8"),
        "DECISIONS.md": "---\nformat: 2\n---\n# Decisions\n", "decisions/log.jsonl": "{}\n"})
    os.mkdir(code)
    git("init", "-q", "-b", "main")
    for step in (files, None):
        if step is None:                 # the lock names the commit the first step made
            first = git("rev-parse", "HEAD")
            for name in prefixes:
                git("tag", name + "-final", first)
            step = {"import.lock": "".join("%s\t%s\t%s\n" % (n, p, first) for n, p in prefixes.items())}
        for rel, text in step.items():
            Path(code, rel).parent.mkdir(parents=True, exist_ok=True)
            Path(code, rel).write_text(text, encoding="utf-8")
        git("add", "-f", "--", *step)
        git("commit", "-q", "-m", "made up")


def check(*args, cwd=ROOT):
    p = subprocess.run([str(CHECK), *args], capture_output=True, text=True, cwd=cwd)
    return p.returncode, p.stdout, p.stderr


class MarketplaceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = json.loads(FILE.read_text())
        self.code = os.path.join(self.tmp.name, "code dir")

    def test_interrupted_serialization_keeps_previous_marketplace(self):
        published = self.write(self.data)
        target = Path(self.write("previous", "local.json"))
        with mock.patch.object(sys, "path", sys.path.copy()):
            main = runpy.run_path(str(LOCAL))["main"]
        with mock.patch.object(json, "dumps", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            main([str(LOCAL), published, self.code, str(target.parent / "absent"), str(target)])
        self.assertEqual(target.read_text(), "previous")

    def test_failed_replacement_keeps_previous_marketplace_and_removes_stage(self):
        published = self.write(self.data)
        overlay = self.write({"plugins": []}, "overlay.json")
        target = Path(self.write("previous", "local.json"))
        before = set(target.parent.iterdir())
        with mock.patch.object(sys, "path", sys.path.copy()):
            main = runpy.run_path(str(LOCAL))["main"]
        with mock.patch.object(os, "replace", side_effect=OSError("unavailable")), \
                mock.patch.object(sys, "stderr") as err:
            code = main([str(LOCAL), published, self.code, overlay, str(target)])
        self.assertEqual(code, 2)
        self.assertIn("cannot write", err.write.call_args[0][0])
        self.assertEqual(target.read_text(), "previous")
        self.assertEqual(set(target.parent.iterdir()), before)

    def write(self, data, name="m.json"):
        path = os.path.join(self.tmp.name, name)
        Path(path).write_text(data if isinstance(data, str) else json.dumps(data))
        return path

    def test_committed_file_is_valid(self):
        code, out, err = check()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("valid", out)
        self.assertEqual(self.data["name"], "agentik")
        self.assertEqual(sorted(p["name"] for p in self.data["plugins"]), TOOLS)
        for p in self.data["plugins"]:
            self.assertEqual(p["source"], "./plugins/%s/plugin" % p["name"])
            self.assertLess(len(p["description"]), 200)
        self.assertTrue(out.endswith(", 9 plugins, valid\n"), out)

    def on_file_urls(self):
        """The nine, on file:// urls, as `make local-marketplace` writes them,
        each on a planted checkout whose plugin.json matches."""
        data = dict(copy.deepcopy(self.data), plugins=objects(
            self.data["plugins"], lambda name: Path(self.code, "agentik-" + name).as_uri()))
        plant_all(self.code, data["plugins"])
        return data

    def test_suite_is_refused_in_local_and_published(self):
        suite = {"name": "suite", "description": "Legacy.",
                 "source": {"source": "git-subdir", "path": "plugins/suite",
                            "url": "https://github.com/agentik-dev/agentik-commons.git"}}
        code, out, err = self.broken(lambda d: d["plugins"].append(suite))
        self.assertEqual((code, out), (1, ""))
        data = self.on_file_urls()
        code, out, err = check("--local", self.write(data))
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith(", 9 plugins, valid\n"), out)
        local_suite = copy.deepcopy(suite)
        local_suite["source"]["url"] = Path(self.code, "agentik-suite").as_uri()
        data["plugins"].append(local_suite)
        code, out, err = check("--local", self.write(data))
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.rstrip("\n").endswith(
            ": plugins[9] (suite): suite is in a local file; this Mac installs the tools by name"), err)

    def broken(self, mutate):
        data = copy.deepcopy(self.data)
        mutate(data)
        return check(self.write(data))

    def test_each_broken_shape_exits_one(self):
        cases = {
            "name": lambda d: d.update(name="agentik-dev"),
            "owner": lambda d: d.pop("owner"),
            "eight": lambda d: d["plugins"].pop(),
            "ten": lambda d: d["plugins"].append(copy.deepcopy(d["plugins"][0])),
            "dup": lambda d: d["plugins"][1].update(name=d["plugins"][0]["name"]),
            "unknown": lambda d: d["plugins"][0].update(name="nosuch"),
            "object": lambda d: d["plugins"][0].update(source=objects(d["plugins"][:1])[0]["source"]),
            "prefix": lambda d: d["plugins"][0].update(source=d["plugins"][1]["source"]),
            "absolute": lambda d: d["plugins"][0].update(
                source=str(FILE.parents[1] / "plugins" / "session" / "plugin")),
            "leaves": lambda d: d["plugins"][0].update(source="./../plugins/session/plugin"),
            "file": lambda d: d["plugins"][0].update(source="file:///x/agentik-session"),
            "string": lambda d: d["plugins"][0].update(source="./plugin"),
            "version": lambda d: d["plugins"][0].update(version="1.2"),
            "list": lambda d: d.update(plugins={}),
        }
        for name, mutate in cases.items():
            code, out, err = self.broken(mutate)
            self.assertEqual((code, out), (1, ""), name)
            self.assertTrue(err.startswith("marketplace-check: "), name)
        err = self.broken(cases["version"])[2]
        self.assertTrue(err.rstrip("\n").endswith(
            ": plugins[0] (session): %s" % VERSION_SET), err)
        self.assertEqual(check(self.write("{"))[0], 1)
        self.assertEqual(check(self.write("[]"))[0], 1)

    def test_consult_is_a_public_tool(self):
        """Packet c0m-marketplace-entry R1 to R3: consult is listed, the published file
        lacking it or holding a further entry exits 1, and under `--local` a consult
        checkout whose description differs is its three lines."""
        at = [p["name"] for p in self.data["plugins"]].index("consult")
        code, out, err = self.broken(lambda d: d["plugins"].pop(at))
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err.splitlines(), [
            "marketplace-check: %s: plugins lacks consult" % os.path.join(self.tmp.name, "m.json")])
        code, out, err = self.broken(lambda d: d["plugins"].append(copy.deepcopy(EXTRA)))
        self.assertEqual((code, out), (1, ""))
        self.assertIn("plugins holds extra, not among the 9", err)
        data = self.on_file_urls()
        manifest = plant(self.code, "consult", "A drifted text.")
        code, out, err = check("--local", self.write(data))
        self.assertEqual((code, out), (1, ""))
        lines = err.splitlines()
        self.assertEqual(len(lines), 3, err)
        self.assertTrue(all(": plugins[%d] (consult): " % at in line for line in lines), err)
        self.assertTrue(lines[2].endswith("%s: %s" % (manifest, json.dumps("A drifted text."))), err)

    def test_spec_is_a_public_tool(self):
        """Packet s1m-marketplace-entry R1 to R3: spec is listed, at its component with
        agentik-spec's description and no version; the published file lacking it or
        holding a further entry exits 1; under `--local` a file written by
        scripts/local-marketplace over checkouts of the nine passes, and a spec
        checkout whose description differs is its three lines."""
        at = [p["name"] for p in self.data["plugins"]].index("spec")
        self.assertEqual(self.data["plugins"][at], {
            "name": "spec", "description": SPEC, "source": "./plugins/spec/plugin"})
        code, out, err = self.broken(lambda d: d["plugins"].pop(at))
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err.splitlines(), [
            "marketplace-check: %s: plugins lacks spec" % os.path.join(self.tmp.name, "m.json")])
        code, out, err = self.broken(lambda d: d["plugins"].append(copy.deepcopy(EXTRA)))
        self.assertEqual((code, out), (1, ""))
        self.assertIn("plugins holds extra, not among the 9", err)
        code_dir = os.path.join(self.tmp.name, "code")
        plant_all(code_dir, self.data["plugins"])
        written = os.path.join(self.tmp.name, "market", "marketplace.json")
        p = subprocess.run([sys.executable, str(LOCAL), str(FILE), code_dir,
                            os.path.join(self.tmp.name, "none.json"), written],
                           capture_output=True, text=True, cwd=ROOT)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        code, out, err = check("--local", written)
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith(", 9 plugins, valid\n"), out)
        manifest = plant(code_dir, "spec", "A drifted text.")
        code, out, err = check("--local", written)
        self.assertEqual((code, out), (1, ""))
        lines = err.splitlines()
        self.assertEqual(len(lines), 3, err)
        self.assertTrue(all(": plugins[%d] (spec): " % at in line for line in lines), err)
        self.assertTrue(lines[2].endswith("%s: %s" % (manifest, json.dumps("A drifted text."))), err)

    def test_a_name_that_is_a_dict_or_a_list_is_problem_lines_not_a_traceback(self):
        for name in ({"x": 1}, ["x"]):
            for args in ((), ("--local",)):
                data = self.on_file_urls() if args else copy.deepcopy(self.data)
                data["plugins"][0]["name"] = name
                code, out, err = check(*args, self.write(data))
                self.assertEqual((code, out), (1, ""), (name, args))
                self.assertNotIn("Traceback", err)
                self.assertTrue(err and all(ln.startswith("marketplace-check: ")
                                            for ln in err.splitlines()), (name, args, err))

    def test_local_wants_file_urls(self):
        self.assertEqual(check("--local", str(FILE))[0], 1)
        data = self.on_file_urls()
        path = self.write(data)
        self.assertEqual(check("--local", path)[0], 0)
        self.assertEqual(check(path)[0], 1)
        data["plugins"][0]["source"]["url"] = "file://host/x/agentik-" + data["plugins"][0]["name"]
        self.assertEqual(check("--local", self.write(data))[0], 1)

    def test_local_takes_a_well_formed_extra_entry(self):
        data = self.on_file_urls()
        data["plugins"].append({
            "name": "extra", "description": "A made-up plugin.",
            "source": {"source": "git-subdir", "path": "plugin",
                       "url": Path(self.code, "agentik-extra").as_uri()}})
        plant(self.code, "extra", "A made-up plugin.")
        code, out, err = check("--local", self.write(data))
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith(", 10 plugins, valid\n"), out)
        self.assertEqual(check(self.write(data))[0], 1)  # the published file: the nine only
        cases = {
            "https": lambda e: e["source"].update(
                url="https://github.com/agentik-dev/agentik-extra.git"),
            "path": lambda e: e["source"].update(path="."),
            "kind": lambda e: e["source"].update(source="github"),
            "segment": lambda e: e["source"].update(url="file:///code/agentik-other"),
            "version": lambda e: e.update(version="1.2"),
            "name": lambda e: e.update(name="Extra"),
            "repeat": lambda e: (e.update(name="session"), e["source"].update(
                url="file:///code/agentik-session")),
        }
        for name, mutate in cases.items():
            broken = copy.deepcopy(data)
            mutate(broken["plugins"][-1])
            code, out, err = check("--local", self.write(broken))
            self.assertEqual((code, out), (1, ""), name)
            self.assertTrue(err.startswith("marketplace-check: "), name)
            if name == "version":
                self.assertTrue(err.rstrip("\n").endswith(
                    ": plugins[9] (extra): %s" % VERSION_SET), err)
        del data["plugins"][0]  # the nine are still required
        self.assertEqual(check("--local", self.write(data))[0], 1)

    def test_usage_exits_two(self):
        for args in (("--bogus",), ("a", "b"), ("--local", "--local"),
                     (os.path.join(self.tmp.name, "missing.json"),)):
            code, out, _ = check(*args)
            self.assertEqual((code, out), (2, ""), args)
        self.assertEqual(check("--help")[0], 0)
        merge = subprocess.run([str(ROOT / "scripts" / "local-marketplace"), "a", "b", "c"],
                               capture_output=True, text=True)
        self.assertEqual((merge.returncode, merge.stdout), (2, ""))

    def make_local(self, overlay):
        """`make local-marketplace` with every input under the temp dir, the
        owner's overlay and the installed plugins of the real home never among them."""
        out = os.path.join(self.tmp.name, "market")
        code_dir = os.path.join(self.tmp.name, "code")
        if not os.path.exists(code_dir):
            plant_import(code_dir, self.data["plugins"])
        home = os.path.join(self.tmp.name, "home")
        p = subprocess.run(["make", "-s", "-C", str(ROOT), "local-marketplace",
                            "AGENTIK_MARKETPLACE_DIR=" + out, "AGENTIK_CODE=" + code_dir,
                            "PREFIX=" + home, "AGENTIK_MARKETPLACE_OVERLAY=" + overlay],
                           capture_output=True, text=True,
                           env=dict(os.environ, HOME=home, CLAUDE_CONFIG_DIR=os.path.join(home, ".claude")))
        return p, Path(out, ".claude-plugin", "marketplace.json"), code_dir

    def test_make_local_marketplace_absent_overlay(self):
        p, path, code_dir = self.make_local(os.path.join(self.tmp.name, "none.json"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(p.stdout.endswith(", 9 plugins, valid\n"), p.stdout)
        written = json.loads(path.read_text())
        urls = {p["name"]: p["source"]["url"] for p in written["plugins"]}
        # R45: the cutover takes an import alone, whose tools are components of the one repository
        self.assertEqual(urls, {t: Path(code_dir).as_uri() for t in TOOLS})
        expected = dict(self.data, plugins=[
            dict(p, source={"source": "git-subdir", "url": urls[p["name"]],
                            "path": p["source"][len("./"):]})
            for p in self.data["plugins"]])
        self.assertEqual(path.read_bytes(), (json.dumps(expected, indent=2) + "\n").encode())

    def test_make_local_marketplace_takes_the_components_of_head_alone(self):
        """The guards judge HEAD and the writer reads components.tsv from the disk (review of the
        rest, round 1, F4; hq ADRs 146 and 163): a table that is absent, no regular file or not
        HEAD's bytes is refused before any write, whether a marketplace file stands or not."""
        code = os.path.join(self.tmp.name, "code")
        plant_import(code, self.data["plugins"])
        plant_all(code, self.data["plugins"])       # plain folders in it that nobody judged
        none = os.path.join(self.tmp.name, "none.json")
        table, aside = Path(code, "components.tsv"), Path(self.tmp.name, "aside.tsv")
        text = table.read_text(encoding="utf-8")
        aside.write_text(text.replace("plugins/", "other/"), encoding="utf-8")
        shapes = {"absent": lambda: None, "a folder": table.mkdir,
                  "a fifo": lambda: os.mkfifo(str(table)),
                  "a link to nothing": lambda: table.symlink_to("gone.tsv"),
                  "a link to another table": lambda: table.symlink_to(aside),
                  "a changed prefix": lambda: table.write_bytes(aside.read_bytes()),
                  "a row more": lambda: table.write_text(text + "extra\tplugins/extra\tmade-up\n")}
        out = Path(self.tmp.name, "market", ".claude-plugin", "marketplace.json")
        for stands in (False, True):
            for name, make in shapes.items():
                with self.subTest(table=name, stands=stands):
                    shutil.rmtree(str(out.parent.parent), ignore_errors=True)
                    if stands:
                        out.parent.mkdir(parents=True)
                        out.write_text("old\n", encoding="utf-8")
                    if table.is_dir():
                        table.rmdir()
                    elif os.path.lexists(str(table)):
                        table.unlink()
                    make()
                    p, path, _ = self.make_local(none)
                    self.assertEqual(path, out)
                    self.assertNotEqual(p.returncode, 0, p.stdout)
                    self.assertIn("ancestry: refused: components-differ: %s: " % code, p.stderr)
                    self.assertEqual(p.stdout, "")
                    self.assertEqual(out.read_text(encoding="utf-8") if stands
                                     else out.parent.parent.exists(), "old\n" if stands else False)
        table.unlink()
        table.write_text(text, encoding="utf-8")    # HEAD's bytes again: it goes through
        p, path, _ = self.make_local(none)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual({e["source"]["url"] for e in json.loads(path.read_text())["plugins"]},
                         {Path(code).as_uri()})

    def test_make_local_marketplace_overlay_adds_extra(self):
        extra = {"name": "extra", "source": {
                     "source": "git-subdir", "path": "plugin",
                     "url": "https://github.com/agentik-dev/agentik-extra.git"},
                 "description": "A made-up plugin whose repo is not public."}
        plant(self.tmp.name, "extra", extra["description"])     # a checkout beside the import
        p, path, code_dir = self.make_local(self.write({"plugins": [extra]}, "overlay.json"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(p.stdout.endswith(", 10 plugins, valid\n"), p.stdout)
        plugins = json.loads(path.read_text())["plugins"]
        self.assertEqual(len(plugins), 10)
        self.assertEqual(plugins[9]["source"]["url"], Path(self.tmp.name, "agentik-extra").as_uri())
        extra["source"]["url"] = plugins[9]["source"]["url"]
        self.assertEqual(plugins, [
            dict(p, source={"source": "git-subdir", "url": Path(code_dir).as_uri(),
                            "path": p["source"][len("./"):]}) for p in self.data["plugins"]] + [extra])

    def test_make_local_marketplace_bad_overlay_fails(self):
        p, path, _ = self.make_local(os.path.join(self.tmp.name, "none.json"))
        self.assertEqual(p.returncode, 0, p.stderr)
        before = path.read_bytes()
        os.mkdir(os.path.join(self.tmp.name, "dir.json"))
        unwritten = {
            "not JSON": self.write("{", "o1.json"),
            "no plugins": self.write({"plugin": []}, "o2.json"),
            "a list": self.write([], "o3.json"),
            "plugins an object": self.write({"plugins": {}}, "o4.json"),
            "unreadable": os.path.join(self.tmp.name, "dir.json"),
        }
        for name, overlay in unwritten.items():
            p, _, _ = self.make_local(overlay)
            self.assertNotEqual(p.returncode, 0, name)
            self.assertIn("local-marketplace: ", p.stderr, name)
            self.assertEqual(path.read_bytes(), before, name)  # nothing new written
        session = next(e for e in self.data["plugins"] if e["name"] == "session")
        p, _, _ = self.make_local(self.write({"plugins": [session]}, "o5.json"))
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("plugin name session appears 2 times", p.stderr)

    def test_overlay_nan_refused(self):
        extra = {"name": "extra", "description": "@",
                 "source": {"source": "git-subdir", "path": "plugin",
                            "url": "https://github.com/agentik-dev/agentik-extra.git"}}
        described = json.dumps(self.data["plugins"][0]["description"])
        for constant in ("NaN", "Infinity", "-Infinity"):
            text = json.dumps({"plugins": [extra]}).replace('"@"', constant)
            p, path, _ = self.make_local(self.write(text, "overlay.json"))
            self.assertNotEqual(p.returncode, 0, constant)
            self.assertIn("local-marketplace: ", p.stderr, constant)
            self.assertIn("not JSON", p.stderr, constant)
            self.assertFalse(path.parent.exists(), constant)  # no folder made
            published = json.dumps(self.data).replace(described, constant, 1)
            code, out, err = check(self.write(published))
            self.assertEqual((code, out), (1, ""), constant)
            self.assertIn("not JSON", err, constant)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads a mode-000 folder")
    def test_overlay_in_an_unreadable_folder_refused(self):
        locked = os.path.join(self.tmp.name, "locked")
        os.mkdir(locked)
        overlay = self.write({"plugins": [EXTRA]}, os.path.join("locked", "overlay.json"))
        os.chmod(locked, 0)
        try:
            p, path, _ = self.make_local(overlay)
        finally:
            os.chmod(locked, 0o755)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("local-marketplace: cannot read ", p.stderr)
        self.assertFalse(path.parent.exists())  # no folder made


class NoEntryVersionTest(unittest.TestCase):
    """Packet m1, M1 to M7: no entry holds a `version`; plugin.json is the one pin."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.bare = json.loads(FILE.read_text())
        for plugin in self.bare["plugins"]:
            plugin.pop("version", None)
        self.code = os.path.join(self.tmp.name, "code")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, data, name="m.json"):
        path = os.path.join(self.tmp.name, name)
        Path(path).write_text(json.dumps(data))
        return path

    def nine_local(self):
        data = dict(self.bare, plugins=objects(
            self.bare["plugins"], lambda name: Path(self.code, "agentik-" + name).as_uri()))
        plant_all(self.code, data["plugins"])
        return data

    def test_m1_no_committed_entry_holds_a_version(self):
        data = json.loads(FILE.read_text())
        self.assertEqual([p["name"] for p in data["plugins"] if "version" in p], [])

    def test_m2_the_nine_without_a_version_are_valid(self):
        code, out, err = check(self.write(self.bare))
        self.assertEqual((code, err), (0, ""))
        self.assertIn("9 plugins, valid", out)

    def test_m3_a_version_on_an_entry_is_one_problem_line(self):
        for index, name in ((0, "session"), (6, "observer")):
            with self.subTest(name=name):
                data = json.loads(json.dumps(self.bare))
                self.assertEqual(data["plugins"][index]["name"], name)
                data["plugins"][index]["version"] = "1.2.3"
                code, out, err = check(self.write(data))
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(err.count("\n"), 1, err)
                self.assertIn("plugins[%d] (%s): version is set" % (index, name), err)
                self.assertIn("plugin.json", err)

    def test_m4_local_holds_the_same_rule(self):
        data = self.nine_local()
        code, out, err = check("--local", self.write(data))
        self.assertEqual((code, err), (0, ""))
        data["plugins"].append(dict(EXTRA, version="0.1.0", source=dict(
            EXTRA["source"], url=Path(self.code, "agentik-extra").as_uri())))
        plant(self.code, "extra", EXTRA["description"])
        code, out, err = check("--local", self.write(data))
        self.assertEqual(code, 1)
        self.assertEqual(err.count("\n"), 1, err)
        self.assertIn("plugins[9] (extra): version is set", err)

    def test_m5_local_marketplace_writes_no_version_an_overlays_dropped(self):
        published = self.write(json.loads(FILE.read_text()), "published.json")
        overlay = self.write({"plugins": [dict(EXTRA, version="0.1.0")]}, "overlay.json")
        out = os.path.join(self.tmp.name, "out", ".claude-plugin", "marketplace.json")
        os.makedirs(os.path.dirname(out))
        plant_all(self.code, json.loads(FILE.read_text())["plugins"] + [EXTRA])
        p = subprocess.run([sys.executable, str(LOCAL), published,
                            os.path.join(self.tmp.name, "code"), overlay, out],
                           capture_output=True, text=True, cwd=ROOT)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        written = json.loads(Path(out).read_text())
        self.assertEqual(len(written["plugins"]), 10)  # the nine and the overlay's
        self.assertEqual([e["name"] for e in written["plugins"] if "version" in e], [])
        self.assertEqual(check("--local", out)[0], 0)

    def test_m6_the_versions_compare_is_gone(self):
        self.assertFalse((ROOT / "scripts" / GONE).exists())
        self.assertFalse((ROOT / "tests" / "test_marketplace_versions.py").exists())
        make = (ROOT / "Makefile").read_text()
        self.assertNotIn(GONE, make)
        self.assertNotIn("\nversions:", make)
        phony = [line for line in make.splitlines() if line.startswith(".PHONY:")]
        self.assertTrue(phony)
        self.assertNotIn("versions", " ".join(phony).split())

    def test_m7_the_docs_name_one_pin(self):
        for name in ("README.md", "GUIDE.md"):
            text = (ROOT / name).read_text()
            with self.subTest(name=name):
                self.assertNotIn(GONE, text)
                self.assertNotIn(GONE_TARGET, text)
        self.assertNotIn("description, version}]", (ROOT / "GUIDE.md").read_text())
        self.assertIn("Every `version` is plugin.json's",
                      " ".join((ROOT / "scripts" / "marketplace-check").read_text().split()))


class DescriptionTest(unittest.TestCase):
    """Packet ux15-plugin-descs: the marketplace's description is the source. R1:
    `--local` holds each checkout's plugin.json to it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = json.loads(FILE.read_text())
        self.code = os.path.join(self.tmp.name, "code")
        self.nine = objects(self.data["plugins"], lambda name: Path(self.code, "agentik-" + name).as_uri())

    def tearDown(self):
        self.tmp.cleanup()

    def check_local(self):
        path = os.path.join(self.tmp.name, "m.json")
        Path(path).write_text(json.dumps(dict(self.data, plugins=self.nine)))
        return check("--local", path)

    def test_r1_matching_checkouts_pass(self):
        plant_all(self.code, self.nine)
        code, out, err = self.check_local()
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith(", 9 plugins, valid\n"), out)

    def test_r1_a_drifted_plugin_json_fails_naming_it_and_both_texts(self):
        plant_all(self.code, self.nine)
        at = [p["name"] for p in self.nine].index("relay")
        manifest = plant(self.code, "relay", "Resume a stopped run with /relay:resume")
        code, out, err = self.check_local()
        self.assertEqual((code, out), (1, ""))
        lines = err.splitlines()
        self.assertEqual(len(lines), 3, err)
        where = "plugins[%d] (relay): " % at
        self.assertTrue(all(where in line for line in lines), err)
        self.assertIn("description differs from the marketplace's", lines[0])
        self.assertTrue(lines[1].endswith(
            "marketplace: %s" % json.dumps(self.nine[at]["description"])), err)
        self.assertTrue(lines[2].endswith(
            "%s: %s" % (manifest, json.dumps("Resume a stopped run with /relay:resume"))), err)
        plant(self.code, "relay", None)  # no description at all is a drift too
        code, _, err = self.check_local()
        self.assertEqual(code, 1)
        self.assertTrue(err.splitlines()[2].endswith(": (none)"), err)

    def test_r1_a_missing_checkout_fails_with_its_own_line(self):
        plant_all(self.code, [p for p in self.nine if p["name"] != "agents"])
        at = [p["name"] for p in self.nine].index("agents")
        code, out, err = self.check_local()
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("plugins[%d] (agents): no checkout at %s"
                      % (at, Path(self.code, "agentik-agents")), err)

    def test_r1_an_unreadable_plugin_json_fails_with_its_own_line(self):
        plant_all(self.code, self.nine)
        manifest = Path(self.code, "agentik-session", "plugin", ".claude-plugin", "plugin.json")
        for text, said in (("{", "is not JSON"), ("[]", "is not an object")):
            manifest.write_text(text)
            code, out, err = self.check_local()
            self.assertEqual((code, out), (1, ""), text)
            self.assertEqual(len(err.splitlines()), 1, err)
            self.assertIn("plugins[0] (session): %s %s" % (manifest, said), err)
        manifest.unlink()
        code, out, err = self.check_local()
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("plugins[0] (session): cannot read %s" % manifest, err)


if __name__ == "__main__":
    unittest.main()
