"""Exercise the real measurement CLI offline with two isolated readers and a saved draft."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from _timing import scaled


PLUGIN = Path(__file__).resolve().parents[1] / "plugin"
MEASURE = PLUGIN / "scripts/respeak-measure.py"
GUIDE = "Run `demo check` to preview the files.\nDo not delete the originals.\n"
REFERENCE = "`demo check` lists changes.\nExit code 0 means the inputs are valid.\n"
JUDGE = {"name": "fixture", "version": "1", "method": "manual comparison"}


class Review(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.project = self.home / "project"
        self.doc = self.project / "docs" / "start.md"
        self.user = self.home / ".claude/respeak/config.yaml"
        self.policy = self.project / ".claude/respeak/config.yaml"
        self.folder = self.doc.parent / ".respeak.yaml"
        self.saved = self.project / "judgment.json"
        self.write(self.doc, GUIDE)
        (self.project / ".git").mkdir()
        self.env = dict(PATH=os.defpath, HOME=str(self.home), CLAUDE_CONFIG_DIR=str(self.user.parents[1]),
                        PYTHONDONTWRITEBYTECODE="1")

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def run_cli(self, *args, rc=0):
        p = subprocess.run([sys.executable, "-B", str(MEASURE), "docs/start.md", "--json", *args],
                           env=self.env, cwd=self.project, capture_output=True, text=True, timeout=scaled(15))
        self.assertEqual(p.returncode, rc, p.stderr + p.stdout[:300])
        self.assertNotIn("Traceback", p.stderr)
        if rc == 2:
            self.assertFalse(p.stdout)
            return p.stderr
        return json.loads(p.stdout)

    def review(self, mode="shared", genre="first-use guide", judgment=None, audience=None, rc=0):
        args = ["--review", mode, "--genre", genre]
        if audience:
            args.extend(["--audience", audience])
        if judgment is not None:
            self.write(self.saved, json.dumps(judgment))
            args.extend(["--judgment", str(self.saved)])
        return self.run_cli(*args, rc=rc)

    def test_default_is_measurement_and_review_has_no_implicit_verdict(self):
        before = list(self.project.rglob("*"))
        ordinary, = self.run_cli()
        self.assertNotIn("review", ordinary)
        original, = self.run_cli("--config", str(PLUGIN / "config/respeak.config.yaml"))
        packet = self.review()
        self.assertEqual(original, packet["measurement"])
        self.assertTrue(packet["advisory"])
        review = packet["review"]
        self.assertIsNone(review["evaluator"])
        self.assertEqual(review["binding"]["audience"], "peer-engineer")
        self.assertEqual(review["binding"]["file_sha256"], hashlib.sha256(GUIDE.encode()).hexdigest())
        self.assertEqual(set(review["assessments"]),
                         {"reader_fit", "order", "wording", "voice", "reader_success", "facts"})
        self.assertTrue(all(x["decision"] == "unreviewed" for x in review["assessments"].values()))
        self.assertEqual(before, list(self.project.rglob("*")))
        self.assertEqual(self.doc.read_text(), GUIDE)
        self.run_cli("--review", "shared", "--genre", "guide", "--fail-on", "error", rc=2)

    def test_two_personal_policies_cannot_change_shared_report(self):
        baseline = self.review()
        effective = []
        for profile in ("exec", "author"):
            self.write(self.user, "narrative: {profile: " + profile + "}\n")
            self.env["RESPEAK_PACKS"] = "core-clarity"
            private = self.review("effective")
            self.assertTrue(private["policy"]["private"])
            self.assertEqual(private["review"]["binding"]["audience"], profile)
            self.assertEqual(private["policy"]["packs"], ["core-clarity"])
            self.assertEqual(private["policy"]["origins"]["style.packs"], "RESPEAK_PACKS")
            effective.append(private["policy"]["sha256"])
            self.assertEqual(self.review(), baseline)
        self.assertNotEqual(*effective)
        self.write(self.folder.with_name(".respeak.local.yaml"), "narrative: {tech_level: 2}\n")
        self.write(self.policy.with_name("config.local.yaml"), "narrative: {default_mode: eli5}\n")
        self.assertEqual(self.review(), baseline)
        self.assertEqual(self.review("effective")["policy"]["narrative"]["tech_level"], 2)
        self.assertNotIn(str(self.home), json.dumps(baseline))

    def test_project_scope_and_folder_explain_precedence(self):
        self.write(self.policy, "style: {packs: [core-clarity]}\nnarrative: {profile: exec}\n"
                   "scopes:\n  - paths: ['docs/**']\n    narrative: {default_mode: eli5}\n")
        first = self.review()["policy"]
        self.assertEqual(first["packs"], ["core-clarity"])
        self.assertEqual(first["narrative"]["default_mode"], "eli5")
        self.assertIn("#scopes[", first["origins"]["narrative.default_mode"])
        self.write(self.folder, "narrative: {profile: author}\n")
        last = self.review()["policy"]
        self.assertEqual(last["narrative"]["default_mode"], "technical")
        self.assertIn("docs/.respeak.yaml", last["origins"]["narrative.default_mode"])
        self.assertNotEqual(first["sha256"], last["sha256"])

    def test_malformed_settings_are_visible_only_in_their_scope(self):
        self.write(self.user, "[broken")
        self.review()
        self.review("effective", rc=2)
        self.write(self.policy, "narrative: [")
        self.assertIn("configuration", self.review(rc=2))
        self.write(self.policy, "narrative: {profile: no-such-profile}")
        self.assertIn("profile", self.review(rc=2))

    def test_shared_is_portable_and_does_not_open_personal_packs(self):
        packet = self.review()
        self.env.update(RESPEAK_CONFIG=str(self.home / "missing.yaml"),
                        RESPEAK_PACKS="missing", CLAUDE_PLUGIN_ROOT=str(self.home / "other"))
        self.write(self.policy.with_name("config.local.yaml"), "[broken")
        self.assertEqual(self.review(), packet)
        self.write(self.policy, "style: {packs: [../personal]}\n")
        self.assertIn("shipped pack", self.review(rc=2))

    def test_prose_advice_does_not_replace_the_gate(self):
        self.write(self.doc, "The fix lands tomorrow.\n")
        out = self.review()
        self.assertGreater(out["measurement"]["suggest_hits"], 0)
        self.assertEqual(out["review"]["assessments"]["wording"]["decision"], "unreviewed")
        self.write(self.doc, "One two three four five six.\n")
        self.write(self.policy, "style: {budgets: {max_sentence_words: 3}}\n")
        self.assertGreater(self.review()["measurement"]["budget_failures"], 0)
        self.run_cli("--config", str(self.policy), "--fail-on", "warn", rc=1)

    def judged(self, genre="first-use guide"):
        review = self.review(genre=genre)["review"]
        review["evaluator"] = JUDGE
        return review

    def test_unchanged_reference_and_independent_reader_check(self):
        self.write(self.doc, REFERENCE)
        review = self.judged("command reference")
        keep = dict(first_line=1, last_line=1, quote=REFERENCE.splitlines()[0], confidence=0.96,
                    decision="keep", reason="The command and outcome are on the same line.")
        review["assessments"] = {"order": keep, "reader_success": dict(
            keep, decision="passed", evidence="Fixture reader located the command.")}
        packet = self.review(genre="command reference", judgment=review)
        axes = packet["review"]["assessments"]
        self.assertEqual(axes["order"], keep)
        self.assertEqual(axes["facts"]["decision"], "unreviewed")
        self.assertEqual(axes["reader_success"]["decision"], "passed")
        self.assertEqual(self.doc.read_text(), REFERENCE)

    def test_fluent_error_and_reversed_negation_need_factual_evidence(self):
        for wrong, correction in [("Run `demo erase` to preview the files.", "Use `demo check`."),
                                  ("Delete the originals.", "Restore the prohibition.")]:
            with self.subTest(wrong=wrong):
                self.write(self.doc, wrong)
                review = self.judged()
                self.assertEqual(review["assessments"]["facts"]["decision"], "unreviewed")
                edit = dict(first_line=1, last_line=1, quote=wrong, confidence=1, decision="edit",
                            reason="This conflicts with the fixture procedure.")
                review["assessments"] = {"wording": dict(edit, edit=correction),
                                         "facts": dict(edit, decision="failed", evidence=GUIDE)}
                out = self.review(judgment=review)
                self.assertEqual(out["review"]["assessments"]["facts"]["decision"], "failed")
                self.assertEqual(self.doc.read_text(), wrong)

    def test_binding_and_evidence_are_checked_before_reuse(self):
        review = self.judged()
        review["assessments"] = {"reader_fit": dict(first_line=1, last_line=1,
            quote=GUIDE.splitlines()[0], confidence=.8, decision="keep", reason="Starts with the task.")}
        self.review(judgment=review)
        for bad in ({"quote": "different"}, {"last_line": 10}, {"confidence": True},
                    {"decision": "edit"}, {"decision": "passed"}):
            entry = dict(review["assessments"]["reader_fit"], **bad)
            self.review(judgment=dict(review, assessments={"reader_fit": entry}), rc=2)
        self.review(audience="maintainers", judgment=review, rc=2)
        self.review(genre="reference", judgment=review, rc=2)
        self.review("effective", judgment=review, rc=2)
        self.write(self.doc, GUIDE + "\n")
        self.review(judgment=review, rc=2)
        self.write(self.doc, GUIDE)
        self.write(self.folder, "narrative: {tech_level: 5}\n")
        self.review(judgment=review, rc=2)

    def test_a_wrong_audience_is_separate_from_truth_and_reader_success(self):
        self.write(self.doc, REFERENCE)
        review = self.review(audience="beginners")["review"]
        review["evaluator"] = JUDGE
        change = dict(first_line=1, last_line=1, quote=REFERENCE.splitlines()[0],
                      confidence=.7, decision="edit", edit="Explain when to run the check.",
                      reason="A first-time reader needs the purpose before the command.")
        review["assessments"] = {"reader_fit": change}
        packet = self.review(audience="beginners", judgment=review)
        axes = packet["review"]["assessments"]
        self.assertEqual(axes["reader_fit"], change)
        self.assertEqual(axes["facts"]["decision"], "unreviewed")
        self.assertEqual(axes["reader_success"]["decision"], "unreviewed")
        claim = dict(change, decision="passed")
        del claim["edit"]
        review["assessments"]["facts"] = claim
        self.assertIn("evidence", self.review(audience="beginners", judgment=review, rc=2))

    def test_shared_report_ignores_the_launch_directory(self):
        """F1 of the Respeak review: the shared mode takes CLAUDE_CONFIG_DIR alone from the
        environment, so a CLAUDE_PROJECT_DIR whose folder holds other settings changes nothing."""
        baseline = self.review()
        other = self.home / "elsewhere"
        self.write(other / ".claude/respeak/config.yaml", "narrative: {profile: exec, tech_level: 1}\n")
        self.env["CLAUDE_PROJECT_DIR"] = str(other)
        self.assertEqual(self.review(), baseline)


class ConfigFolderAwayFromHome(unittest.TestCase):
    """F1 of the Respeak review: CLAUDE_CONFIG_DIR is a `.claude` folder outside HOME, its
    config file is personal, and the draft is below that folder's parent. A shared review never
    reads that file as the project's policy."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        work = Path(tmp.name).resolve()
        self.home = work / "home"
        self.home.mkdir()
        alt = work / "alt"
        self.personal = alt / ".claude/respeak/config.yaml"
        self.personal.parent.mkdir(parents=True)
        self.personal.write_text("narrative: {profile: exec, tech_level: 1}\n", encoding="utf-8")
        self.draft = alt / "notes/draft.md"
        self.draft.parent.mkdir(parents=True)
        self.draft.write_text(GUIDE, encoding="utf-8")
        self.moved = work / "moved.yaml"
        self.env = dict(PATH=os.defpath, HOME=str(self.home), CLAUDE_CONFIG_DIR=str(alt / ".claude"),
                        PYTHONDONTWRITEBYTECODE="1")

    def shared(self):
        p = subprocess.run([sys.executable, "-B", str(MEASURE), "draft.md", "--json", "--review", "shared",
                            "--genre", "first-use guide"], env=self.env, cwd=self.draft.parent,
                           capture_output=True, text=True, timeout=scaled(15))
        self.assertEqual(p.returncode, 0, p.stderr + p.stdout[:300])
        return json.loads(p.stdout)

    def test_the_personal_file_stays_out_of_the_shared_report(self):
        report = self.shared()
        self.assertEqual(report["policy"]["layers"], ["plugin"])
        self.assertNotEqual(report["policy"]["narrative"].get("profile"), "exec")
        self.personal.rename(self.moved)
        self.assertEqual(self.shared(), report)
