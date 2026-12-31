"""Tests for wish-list rows n2 to n13 of the plug reads (plugin/bin/agentik-respeak and
plugin/scripts/respeak-plug.py): a mapping or a list where the shipped file has the other shape,
a YAML merge key, a value outside its choices, a hung doctor, the launcher's environment, a file
with many keys or deep nesting, and the read with no RESPEAK_PYTHON. Each case runs in
test_plug's temp HOME and temp project folder.
Run: python3 -m unittest tests.test_plug_rows -v
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_plug  # noqa: E402
from _timing import scaled  # noqa: E402

Case, LAUNCHER, PLUG = test_plug.Case, test_plug.LAUNCHER, test_plug.PLUG


def _yaml_in_a_new_home():
    """True when this interpreter imports PyYAML with a temp HOME, as the launched reads run.
    Apple's /usr/bin/python3 often has it in the user's site folder alone."""
    home = tempfile.mkdtemp(prefix="respeak-yaml-")
    try:
        return subprocess.run([test_plug.PY, "-c", "import yaml"], env={"HOME": home, "PATH": "/usr/bin:/bin"},
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=scaled(30)).returncode == 0
    finally:
        shutil.rmtree(home, ignore_errors=True)


YAML = _yaml_in_a_new_home()
needs_yaml = unittest.skipUnless(YAML, "this python3 has no PyYAML outside the user's HOME")


@needs_yaml
class Shapes(Case):
    """n2, n3, n4, n5, n6: what a user file's odd shapes print."""

    def user(self, text):
        self.box.write(self.box.user_file, text)
        obj = self.config()
        self.held(obj)
        return obj

    def warned(self, obj):
        return sorted((w["key"], w["reason"], w["line"]) for w in obj["warnings"])

    def test_n2_an_empty_mapping_is_no_value(self):
        obj = self.user("narrative:\n  tech_level: {}\n")
        s = self.setting(obj, "narrative.tech_level")
        self.assertIsNone(s["value"])
        self.assertEqual(s["type"], "integer")
        self.assertEqual((s["source"]["layer"], s["source"]["path"], s["source"]["line"]),
                         ("user", self.box.user_file, 2))
        for o in obj["settings"]:
            self.assertNotIsInstance(o["value"], dict, o["key"])

    def test_n6_a_mapping_on_a_leaf_keeps_the_setting(self):
        obj = self.user("narrative:\n  tech_level: {a: 1}\n")
        self.assertEqual(len(obj["settings"]), 120)  # four leaves per shipped profile; three corpus pointers became style.packs and style.extra_corpora
        s = self.setting(obj, "narrative.tech_level")
        self.assertIsNone(s["value"])
        self.assertEqual((s["source"]["layer"], s["source"]["line"]), ("user", 2))
        self.assertEqual(self.warned(obj), [("narrative.tech_level.a", "unknown", 2)])

    def test_n3_a_list_over_a_mapping_is_ignored(self):
        obj = self.user("narrative: [1, 2]\n")
        self.assertEqual(self.warned(obj), [("narrative", "ignored", 1)])

    def test_n4_a_merge_key_has_its_line(self):
        obj = self.user("b: &b\n  tech_level: 7\nnarrative:\n  <<: *b\n")
        s = self.setting(obj, "narrative.tech_level")
        self.assertEqual(s["value"], 7)
        self.assertEqual((s["source"]["layer"], s["source"]["line"]), ("user", 2))
        self.assertEqual(s["values"][-1]["line"], 2)

    def test_n4_a_key_of_its_own_wins_over_the_merge(self):
        obj = self.user("b: &b\n  tech_level: 7\nnarrative:\n  <<: *b\n  tech_level: 8\n")
        s = self.setting(obj, "narrative.tech_level")
        self.assertEqual((s["value"], s["source"]["line"]), (8, 5))

    def test_n5_a_value_outside_its_choices(self):
        obj = self.user("narrative:\n  default_mode: bogus\n")
        rows = [w for w in obj["warnings"] if w["reason"] == "choice"]
        self.assertEqual([(w["key"], w["value"], w["line"]) for w in rows],
                         [("narrative.default_mode", "bogus", 2)])

    def test_n5_a_profile_that_does_not_exist(self):
        obj = self.user("narrative:\n  profile: nosuch\n")
        s = self.setting(obj, "narrative.profile")
        self.assertEqual(s["value"], "peer-engineer")
        self.assertEqual([v["layer"] for v in s["values"]], ["default"])
        rows = [(w["key"], w["reason"], w["value"], w["line"]) for w in obj["warnings"]]
        self.assertEqual(rows, [("narrative.profile", "choice", "nosuch", 2)])

    def test_n5_a_known_value_is_no_warning(self):
        obj = self.user("narrative:\n  default_mode: eli5\n  profile: peer-engineer\n")
        self.assertEqual(obj["warnings"], [])


class Sizes(Case):
    """n11, n12: a file with many keys answers fast; deep nesting answers the contract's error."""

    def test_n11_lines_finds_each_key_in_linear_time(self):
        """The plug's own line lookup: 20,000 top keys, each looked up once. The resolver's merge
        is not timed here (respeak-config.py)."""
        import yaml
        plug = test_plug.load("respeak_plug_lines", PLUG)
        path = self.box.write(self.box.user_file, "".join("u%d: 1\n" % i for i in range(20000)))
        lines = plug.Lines(yaml)
        start = time.process_time()
        found = [lines.line(path, ["u%d" % i]) for i in range(20000)]
        self.assertLess(time.process_time() - start, 5)
        self.assertEqual(found, list(range(1, 20001)))

    @needs_yaml
    def test_n12_deep_nesting_is_a_bad_file(self):
        text = "a:\n" + "".join("  " * i + "k%d:\n" % i for i in range(1, 1200)) + "  " * 1200 + "v: 1\n"
        self.box.write(self.box.user_file, text)
        p, obj = self.box.json("describe", "config", "--json")
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIs(obj["ok"], False)
        self.assertEqual(obj["error"]["code"], "bad_file")


class Launcher(Case):
    """n8, n9, n10: the launcher's environment."""

    def test_n8_cdpath_and_a_relative_path(self):
        p = subprocess.run(["bash", "-c", "plugin/bin/agentik-respeak --version"],
                           cwd=test_plug.REPO, env=self.box.env(CDPATH="."),
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=scaled(60))
        with open(test_plug.MANIFEST) as f:
            version = json.load(f)["version"]
        self.assertEqual(p.stdout.decode(), "agentik-respeak %s\n" % version, p.stderr)

    def test_n9_a_pythonpath_json_does_not_shadow(self):
        d = os.path.join(self.box.root, "shadow")
        self.box.write(os.path.join(d, "json.py"), 'print("shadowed")\n')
        p, obj = self.box.json("describe", "--json", PYTHONPATH=d)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(obj["schema"], "agentik.describe/1")

    @needs_yaml
    def test_n10_a_foreign_plugin_root_is_replaced(self):
        other = os.path.join(self.box.root, "other-plugin")
        os.makedirs(other)
        p, obj = self.box.json("describe", "config", "--json", CLAUDE_PLUGIN_ROOT=other)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertGreater(len(obj["settings"]), 100)
        self.assertEqual(obj["layers"][0]["path"], test_plug.SHIPPED)


@needs_yaml
class Unpinned(Case):
    """n13: the read with no RESPEAK_PYTHON prints what the pinned read prints."""

    def test_n13_config_read_without_respeak_python(self):
        self.box.write(self.box.user_file, "narrative:\n  tech_level: 5\n")
        # the first python3 on PATH is this interpreter, found by the launcher's own search
        shim = os.path.join(self.box.bin, "python3")
        self.box.write(shim, '#!/bin/sh\nexec "%s" "$@"\n' % test_plug.PY)
        os.chmod(shim, 0o755)
        env = self.box.env(PATH=self.box.bin + ":/usr/bin:/bin")
        del env["RESPEAK_PYTHON"]
        p = subprocess.run([LAUNCHER, "describe", "config", "--json"], cwd=self.box.proj, env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=scaled(60))
        obj = json.loads(p.stdout.decode("utf-8"))
        if not obj["ok"] and obj["error"]["code"] == "missing_need":
            self.skipTest("no python3 with PyYAML on /usr/bin:/bin")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.held(obj)
        pinned = self.config()
        self.assertEqual(obj, pinned)
        s = self.setting(obj, "narrative.tech_level")
        self.assertEqual((s["value"], s["source"]["layer"], s["source"]["line"]), (5, "user", 2))


HUNG = """#!/bin/sh
case "$*" in
  "--version") echo $$ > "%s"; exec sleep %g ;;
  *) exit 1 ;;
esac
"""


@needs_yaml
class HungDoctor(Case):
    """n7: a check that hangs is answered alone; the checks that ended are kept; nothing is left."""

    def test_n7_a_hung_claude(self):
        plug = test_plug.load("respeak_plug_rows", PLUG)
        pidfile = os.path.join(self.box.root, "pid")
        stub = os.path.join(self.box.bin, "claude")
        self.box.write(stub, HUNG % (pidfile, scaled(40)))
        os.chmod(stub, 0o755)
        env = self.box.env(PATH=self.box.bin + ":/usr/bin:/bin")
        out = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(plug, "DOCTOR_TIMEOUT", 3), \
                contextlib.redirect_stdout(out):
            start = time.monotonic()
            rc = plug.doctor_main()
        self.assertLess(time.monotonic() - start, scaled(15))
        obj = json.loads(out.getvalue())
        self.assertIs(obj["ok"], True, obj)
        names = [c["name"] for c in obj["checks"]]
        self.assertEqual(names, list(plug.DOCTOR_CHECKS))
        status = {c["name"]: c["status"] for c in obj["checks"]}
        self.assertNotEqual(status["python"], "unknown")
        self.assertEqual(status["claude"], "unknown")
        self.assertEqual(rc, 3)
        with open(pidfile) as f:
            pid = int(f.read().strip())
        until = time.monotonic() + scaled(0.2)
        with self.assertRaises(ProcessLookupError):
            while time.monotonic() < until:
                os.kill(pid, 0)
                time.sleep(0.02)
            os.kill(pid, 0)


if __name__ == "__main__":
    unittest.main()
