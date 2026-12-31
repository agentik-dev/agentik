"""The same checklist must survive a handoff and stay out of action text."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from agentik_core import continuity  # noqa: E402


class TestStoredParents(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name).resolve()
        self.note = self.repo / "2026-01-01-1.md"
        self.grafts = self.repo / ".git" / "info" / "grafts"
        self.git("init", "-q")
        self.base = self.save("initial")

    def git(self, *args):
        env = {"PATH": os.environ["PATH"], "HOME": str(self.repo), "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_AUTHOR_NAME": "Fixture", "GIT_COMMITTER_NAME": "Fixture",
               "GIT_AUTHOR_EMAIL": "test", "GIT_COMMITTER_EMAIL": "test"}
        return subprocess.check_output(["git", *args], cwd=self.repo, env=env, text=True,
                                       stderr=subprocess.PIPE, timeout=5).strip()

    def save(self, items):
        self.note.write_text("## Done-ness\n" + items + "\n")
        self.git("add", self.note.name)
        self.git("commit", "-qm", "save")
        return self.git("rev-parse", "HEAD")

    def test_graft_cannot_hide_intervening_work_before_or_after_checkpoint(self):
        self.save("- [ ] retained")
        tip = self.save("later")
        self.grafts.write_text(f"{tip} {self.base}\n")
        draft = b"## Done-ness\nfinal\n"
        with self.assertRaisesRegex(ValueError, "open work"):
            continuity.verify(self.note, draft, base=self.base, require_change=True)
        continuity.verify(self.note, draft + b"- [x] retained\n", base=self.base)
        self.save("final")
        with self.assertRaisesRegex(ValueError, "open work"):
            continuity.verify(self.note, draft, base=self.base, published=True)

    def test_graft_cannot_substitute_an_unrelated_launch_base(self):
        other = self.git("commit-tree", "HEAD^{tree}", "-m", "unrelated")
        tip = self.save("later")
        self.grafts.write_text(f"{tip} {other}\n")
        with self.assertRaisesRegex(ValueError, "cannot verify prior charter"):
            continuity.verify(self.note, b"final", base=other)
        continuity.verify(self.note, b"final", base=self.base)


class TestRestartChecklists(unittest.TestCase):
    header = "## Next act\n"

    def test_indented_restart_marker_keeps_the_whole_obligation(self):
        for indent, marker in ((" ", "RESPAWN:"), ("  ", "RESPAWN."), ("   ", "RESPAWN")):
            with self.subTest(marker=marker):
                before = self.header + indent + marker + " - [ ] pending\n" + indent + "  detail\n"
                self.assertEqual(continuity.open_lines(before), [2])
                with self.assertRaisesRegex(ValueError, "open work"):
                    continuity.check([before, self.header + "Inspect results"])
                with self.assertRaisesRegex(ValueError, "open work"):
                    continuity.check([before, before.replace("detail", "changed")])
                continuity.check([before, self.header + "- [x] pending detail\n"])

    def test_nested_restart_task_cannot_disappear_with_its_parent_checked(self):
        parent = self.header + "RESPAWN: - [ ] parent\n"
        before = parent + "    RESPAWN: + [ ] child\n"
        self.assertEqual(continuity.open_lines(before), [2, 3])
        with self.assertRaisesRegex(ValueError, "open work"):
            continuity.check([before, parent.replace("[ ]", "[x]")])
        continuity.check([before, before.replace("[ ]", "[x]")])

    def test_no_checklist_text_is_an_instruction(self):
        for indent in ("", " ", "  ", "   ", "    ", "\t"):
            for item in ("- [ ]", "+ [X]", "* [x]", "1. [ ]", "2) [ ]"):
                with self.subTest(indent=indent, item=item):
                    text = self.header + indent + "RESPAWN: " + item + " task\n  detail\n\nVerify\n"
                    self.assertEqual(continuity.prose(text).split(), ["##", "Next", "act", "Verify"])

    def test_indented_examples_are_hidden_but_do_not_create_obligations(self):
        for indent in ("    ", "\t"):
            text = self.header + indent + "RESPAWN: - [ ] example"
            self.assertEqual(continuity.open_lines(text), [])
            self.assertNotIn("example", continuity.prose(text))

    def test_inline_backticks_do_not_hide_the_rest_of_the_charter(self):
        for span in ("```done```", "  ````was `x````", "``` text `` in a span ```"):
            with self.subTest(span=span):
                text = ("## Handover\n" + span + "\n## Done-ness\n- [ ] retain\n"
                        + self.header + "RESPAWN: Verify\n")
                self.assertEqual(continuity.open_lines(text), [4])
                self.assertIn("RESPAWN: Verify", continuity.prose(text))
                with self.assertRaisesRegex(ValueError, "open work"):
                    continuity.check([text, text.replace("- [ ] retain\n", "")])
                continuity.check([text, text.replace("[ ]", "[x]")])

    def test_genuine_fences_still_hide_examples(self):
        for marker, info in (("```", "md"), ("````", ""), ("~~~", "example `x`")):
            with self.subTest(marker=marker):
                start = self.header + marker + info + "\n- [ ] example\nRESPAWN: sample\n"
                self.assertEqual(continuity.prose(start).strip(), self.header.strip())
                text = start + marker + marker[0] + "\n- [ ] retain\n"
                self.assertEqual(continuity.open_lines(text), [6])
                self.assertNotIn("sample", continuity.prose(text))

    def test_ordinary_text_is_unchanged(self):
        for line in ("  RESPAWN: inspect", "  RESPAWNING - [ ] plain", "  Say RESPAWN: - [ ] plain"):
            self.assertEqual(continuity.prose(self.header + line), self.header + line)
