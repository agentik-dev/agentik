"""Wish-list rows of rw3-respeak-rows: a profile named in one layer and defined only in a higher
one (n5), a file nested past what the C composer survives (n12), the resolver's merge over many
keys (n23), and the render's edit-report strip below a list (n24). The plug cases run in
test_plug's temp HOME and temp project folder; the render cases run a fake runner in a temp folder.
Run: python3 -m unittest tests.test_rw3_respeak_rows -v
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_plug  # noqa: E402
import test_plug_rows  # noqa: E402
from _timing import scaled  # noqa: E402

Case = test_plug.Case
needs_yaml = test_plug_rows.needs_yaml
RENDER = os.path.join(test_plug.PLUGIN, "scripts", "respeak-render.sh")


@needs_yaml
class ProfileLayers(Case):
    """n5: `narrative.profile` is tested against the profiles merged up to its own layer."""

    def warned(self, obj):
        return [(w["key"], w["reason"], w["value"], w["path"], w["line"]) for w in obj["warnings"]]

    def test_n5_a_profile_only_a_higher_layer_defines_is_a_choice_warning(self):
        self.box.write(self.box.user_file, "narrative:\n  profile: mine\n")
        self.box.write(self.box.project_file, "profiles:\n  mine:\n    tech_level: 3\n")
        obj = self.config()
        s = self.setting(obj, "narrative.profile")
        self.assertEqual(s["value"], "peer-engineer")
        self.assertEqual([v["layer"] for v in s["values"]], ["default"])
        self.assertEqual(self.warned(obj), [("narrative.profile", "choice", "mine", self.box.user_file, 2)])

    def test_n5_a_profile_a_lower_layer_defines_is_no_warning(self):
        self.box.write(self.box.user_file, "profiles:\n  mine:\n    tech_level: 3\n")
        self.box.write(self.box.project_file, "narrative:\n  profile: mine\n")
        obj = self.config()
        self.assertEqual(self.setting(obj, "narrative.profile")["value"], "mine")
        self.assertEqual(obj["warnings"], [])

    def test_n5_a_profile_its_own_layer_defines_is_no_warning(self):
        self.box.write(self.box.user_file, "profiles:\n  mine:\n    tech_level: 3\nnarrative:\n  profile: mine\n")
        obj = self.config()
        self.assertEqual(self.setting(obj, "narrative.profile")["value"], "mine")
        self.assertEqual(obj["warnings"], [])

    def test_n5_a_scope_sees_its_file_s_profiles(self):
        self.box.write(self.box.project_file, "profiles:\n  mine:\n    tech_level: 3\n"
                       "scopes:\n  - paths: [\"docs/**\"]\n    narrative:\n      profile: mine\n")
        obj = self.config()
        self.assertEqual(obj["warnings"], [])

    # Review 1 F2: a scope whose paths miss the target sees the profiles of the scopes of its own
    # file that come before it, as the resolver does where it applies.
    SIBLING = ("scopes:\n  - paths: [\"**\"]\n    profiles:\n      mine:\n        tech_level: 3\n"
               "  - paths: [\"docs/**\"]\n    narrative:\n      profile: mine\n")

    def test_f2_a_profile_an_earlier_scope_defines_is_no_warning_from_the_root(self):
        self.box.write(self.box.project_file, self.SIBLING)
        obj = self.config()
        self.assertEqual(obj["warnings"], [])

    def test_f2_the_same_profile_resolves_from_docs(self):
        os.makedirs(os.path.join(self.box.proj, "docs"), exist_ok=True)
        self.box.write(self.box.project_file, self.SIBLING)
        obj = self.config(cwd=os.path.join(self.box.proj, "docs"))
        self.assertEqual(self.setting(obj, "narrative.tech_level")["value"], 3)
        self.assertEqual(obj["warnings"], [])


@needs_yaml
class DeepNesting(Case):
    """n12: a file nested deeper than the C composer survives answers `bad_file`, never a crash."""

    def deep(self, text):
        self.box.write(self.box.user_file, text)
        p, obj = self.box.json("describe", "config", "--json")
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIs(obj["ok"], False)
        self.assertEqual(obj["error"]["code"], "bad_file")

    def test_n12_fifty_thousand_flow_levels_are_a_bad_file(self):
        self.deep("a: " + "[" * 50000 + "]" * 50000 + "\n")

    def test_n12_fifty_thousand_flow_mappings_are_a_bad_file(self):
        self.deep("a: " + "{k: " * 50000 + "1" + "}" * 50000 + "\n")

    def test_n12_the_explain_read_ends_without_a_signal(self):
        self.box.write(self.box.user_file, "a: " + "[" * 50000 + "]" * 50000 + "\n")
        p = subprocess.run(["bash", test_plug.WRAPPER, "explain"], cwd=self.box.proj, env=self.box.env(),
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=scaled(60))
        self.assertGreaterEqual(p.returncode, 0, p.stderr[-400:])


class MergeSize(unittest.TestCase):
    """n23: the resolver's merge is linear in a layer's keys; the origins it keeps are unchanged."""

    @classmethod
    def setUpClass(cls):
        try:
            import yaml  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("this python3 has no PyYAML")
        cls.rc = test_plug.load("respeak_config_rw3", test_plug.RESOLVER)

    def layer(self, label, kind="user"):
        return self.rc.Layer(kind, label)

    def test_n23_twenty_thousand_keys_merge_in_linear_time(self):
        src = {"u%d" % i: 1 for i in range(20000)}
        nested = {"narrative": {"t%d" % i: {"x": i} for i in range(5000)}}
        cfg, origins, warnings = {}, {}, []
        start = time.process_time()
        self.rc.merge(cfg, src, "", self.layer("one"), origins, warnings)
        self.rc.merge(cfg, nested, "", self.layer("two"), origins, warnings)
        self.assertLess(time.process_time() - start, 3)
        self.assertEqual((origins["u19999"], origins["narrative.t4999.x"]), ("one", "two"))

    def test_n23_a_scalar_over_a_mapping_keeps_its_children(self):
        cfg, origins, warnings = {}, {}, []
        self.rc.merge(cfg, {"a": {"b": 1, "c": {"d": 2}}}, "", self.layer("one"), origins, warnings)
        self.rc.merge(cfg, {"a": 3}, "", self.layer("two"), origins, warnings)
        self.assertEqual(origins, {"a.b": "one", "a.c.d": "one"})
        self.assertEqual(len(warnings), 1)

    def test_n23_a_mapping_over_a_scalar_drops_the_scalar_s_origin(self):
        cfg, origins, warnings = {}, {}, []
        self.rc.merge(cfg, {"a": 1}, "", self.layer("one"), origins, warnings)
        self.rc.merge(cfg, {"a": {"b": 2}}, "", self.layer("two"), origins, warnings)
        self.assertEqual(origins, {"a.b": "two"})

    def test_n23_an_appended_list_over_a_mapping_then_a_mapping_again(self):
        cfg, origins, warnings = {}, {}, []
        self.rc.merge(cfg, {"gate": {"allow": {"x": {"y": 1}}}}, "", self.layer("one", "project"), origins, warnings)
        self.rc.merge(cfg, {"gate": {"allow": ["t"]}}, "", self.layer("two", "project"), origins, warnings)
        self.assertEqual(origins, {"gate.allow.x.y": "one", "gate.allow": "two"})
        self.rc.merge(cfg, {"gate": {"allow": {"z": 1}}}, "", self.layer("three", "project"), origins, warnings)
        self.assertEqual(origins, {"gate.allow.z": "three"})
        self.rc.merge(cfg, {"gate": {"exclude": {"x": 1}}}, "", self.layer("four", "project"), origins, warnings)
        self.rc.merge(cfg, {"gate": {"exclude": ["t"]}}, "", self.layer("five", "project"), origins, warnings)
        self.rc.merge(cfg, {"gate": {"exclude": "w"}}, "", self.layer("six", "project"), origins, warnings)
        self.assertEqual(origins["gate.exclude"], "six")
        self.assertNotIn("gate.exclude.x", origins)


def _python_with_yaml():
    return subprocess.run(["python3", "-c", "import yaml"], stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=scaled(30)).returncode == 0


FAKE = """#!/bin/sh
cat >/dev/null
python3 -c 'import json, os; print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": os.environ["FAKE_RESULT"]}))'
"""


@unittest.skipUnless(_python_with_yaml(), "the python3 on PATH has no PyYAML")
class ReportBelowAList(unittest.TestCase):
    """n24: a `---` below a list item is a thematic break, not a setext title, so the report
    above it still leaves the file; a paragraph's setext title below the report still keeps it."""

    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="respeak-rw3-")
        self.addCleanup(shutil.rmtree, self.work, True)
        os.makedirs(os.path.join(self.work, "bin"))
        os.makedirs(os.path.join(self.work, "cfg"))
        fake = os.path.join(self.work, "bin", "claude")
        with open(fake, "w") as f:
            f.write(FAKE)
        os.chmod(fake, 0o755)
        self.source = os.path.join(self.work, "tools.md")
        with open(self.source, "w") as f:
            f.write("# Tools\n\nThe tool runs.\n")
        self.out = os.path.join(self.work, "out.md")

    def render(self, reply):
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("RESPEAK_", "CLAUDE_", "RELAY_")) and k != "XDG_STATE_HOME"}
        env.update({"PATH": os.path.join(self.work, "bin") + ":" + os.environ.get("PATH", ""),
                    "HOME": self.work, "FAKE_RESULT": reply, "RESPEAK_LOAD_MAX": "100000",
                    "RESPEAK_CACHE_DIR": os.path.join(self.work, "cache"),
                    "CLAUDE_CONFIG_DIR": os.path.join(self.work, "cfg"),
                    "CLAUDE_PLUGIN_ROOT": test_plug.PLUGIN})
        p = subprocess.run(["bash", RENDER, "--mode", "technical", "--source", self.source, "--out", self.out],
                           cwd=self.work, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=scaled(60))
        self.assertEqual(p.returncode, 0, p.stderr)
        with open(self.out, encoding="utf-8") as f:
            return p, f.read()

    def test_n24_a_break_below_the_report_s_bullets_is_no_title(self):
        p, out = self.render("# Tools\n\nThe tool runs.\n\n---\n\nEdit report:\n\n- one sentence tightened\n"
                             "- one term kept\n---\n- no number changed\n")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(out, "# Tools\n\nThe tool runs.\n")
        self.assertIn(b"- no number changed", p.stderr)

    def test_n24_a_break_below_a_quote_is_no_title(self):
        p, out = self.render("# Tools\n\nThe tool runs.\n\n---\n\nEdit report:\n\n> one sentence tightened\n---\n")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(out, "# Tools\n\nThe tool runs.\n")

    def test_n24_a_paragraph_s_setext_title_below_the_report_keeps_it(self):
        reply = "# Tools\n\nThe tool runs.\n\n---\n\nEdit report: the next part covers usage.\n\nUsage\n---\n\nRun it.\n"
        p, out = self.render(reply)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(out, reply)

    # Review 1 F1: a line indented four spaces or a tab is a code line (or a list item's
    # continuation), never a paragraph's, so a `---` below it is a break, as at main.
    REPORT = "# Tools\n\nThe tool runs.\n\n---\n\nEdit report:\n\n"

    def stripped(self, tail):
        p, out = self.render(self.REPORT + tail)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(out, "# Tools\n\nThe tool runs.\n")

    def test_f1_a_code_line_under_a_bullet_above_a_break_is_no_title(self):
        self.stripped("- one change:\n\n    x = 1\n---\n")

    def test_f1_a_tab_indented_line_above_a_break_is_no_title(self):
        self.stripped("\tx = 1\n---\n")

    def test_f1_an_indented_line_alone_above_a_break_is_no_title(self):
        self.stripped("    x = 1\n---\n")

    def test_f1_a_paragraph_below_a_code_line_keeps_its_title(self):
        reply = self.REPORT + "    x = 1\nUsage\n---\n\nRun it.\n"
        p, out = self.render(reply)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(out, reply)


if __name__ == "__main__":
    unittest.main()
