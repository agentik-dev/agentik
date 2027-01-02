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


class TestPlantedFolder(unittest.TestCase):
    """Row s1-git-embedded-bare-repository, review 14 F2: `_git` starts through gitguard, so a
    folder of a bare repository's shape in a charter's folder (way W1) is refused and the
    program its config names runs for no verb."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.marks = base / "marks"
        self.marks.mkdir()
        run = base / "run"
        run.write_text('#!/bin/sh\necho "$0 $*" >> %s/ran\ncat\n' % self.marks)
        run.chmod(0o755)
        p = base / "top" / "p"
        p.parent.mkdir()
        self.git("init", "-q", "--bare", "--template=", str(p))
        self.tree = p / "tree"
        self.tree.mkdir()
        (self.tree / "c.md").write_text("one\n")
        inner = ["--git-dir=" + str(p), "--work-tree=" + str(self.tree)]
        self.git(*inner, "config", "core.bare", "false")
        self.git(*inner, "config", "core.worktree", "tree")
        self.git(*inner, "add", "c.md")
        self.git(*inner, "commit", "-q", "-m", "1")
        (self.tree / "c.md").write_text("two\n")
        self.git(*inner, "commit", "-q", "-am", "2")
        for k, v in (("core.fsmonitor", run), ("filter.x.clean", run), ("diff.x.textconv", run),
                     ("diff.external", run), ("hook.x.command", run),
                     ("hook.x.event", "reference-transaction")):
            self.git(*inner, "config", k, str(v))
        (self.tree / ".gitattributes").write_text("* filter=x diff=x\n")
        subprocess.run(["git", "-C", str(self.tree), "--literal-pathspecs", "diff-tree", "-r",
                        "--relative", "HEAD~1", "HEAD"], capture_output=True,
                       env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
        self.assertTrue((self.marks / "ran").exists(), "the control: the plant did not run")
        (self.marks / "ran").unlink()

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@x", *args],
                       capture_output=True, check=True)

    def test_each_verb_refuses_and_runs_nothing(self):
        t = str(self.tree)
        for args in (("rev-parse", "HEAD"), ("ls-tree", "-z", "-l", "HEAD", "--", "."),
                     ("log", "-1", "--format=%H", "HEAD", "--", "c.md"),
                     ("diff-tree", "-r", "--relative", "--no-renames", "HEAD~1", "HEAD"),
                     ("cat-file", "blob", "HEAD:c.md")):
            with self.subTest(args=args[0]):
                with self.assertRaises(ValueError):
                    continuity._git(t, *args)
                self.assertFalse((self.marks / "ran").exists())

    def test_keeps_its_own_settings(self):
        seen = {}

        def fake(argv, **kw):
            seen.update(argv=argv, env=kw["env"])
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        real = continuity.subprocess.run
        continuity.subprocess.run = fake
        try:
            os.environ["GIT_DIR"] = "/elsewhere"
            os.environ["GIT_CONFIG_PARAMETERS"] = "'x.y=z'"
            continuity._git(str(self.tree), "rev-parse", "HEAD")
        finally:
            continuity.subprocess.run = real
            os.environ.pop("GIT_DIR")
            os.environ.pop("GIT_CONFIG_PARAMETERS")
        self.assertIn("safe.bareRepository=explicit", seen["argv"])
        self.assertEqual(seen["argv"][-3:], ["--literal-pathspecs", "rev-parse", "HEAD"])
        env = seen["env"]
        self.assertEqual((env["GIT_NO_REPLACE_OBJECTS"], env["GIT_GRAFT_FILE"], env["LC_ALL"],
                          env["GIT_NO_LAZY_FETCH"]), ("1", os.devnull, "C", "1"))
        self.assertEqual(sorted(k for k in env if k.startswith("GIT_")),
                         ["GIT_GRAFT_FILE", "GIT_NO_LAZY_FETCH", "GIT_NO_REPLACE_OBJECTS"])
