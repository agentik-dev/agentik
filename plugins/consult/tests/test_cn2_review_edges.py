"""Row cn2-review-edges: the wish-list rows n13 to n21 for `review`; each test names its row.
Packet c5-ledger-prose removed n16's case (the rubric's RFC 2119 rule, its R3) and n18's
(`retires`, its R1).

The fixtures are c3's and c4's: temp repos and a temp home with made-up names, the harness and
the ledger tool as stubs on the temp PATH. No test starts a model or runs an installed tool.
"""

import os
import re
import sys
import time
from unittest import mock

from tests.test_c1_check import CLEAN_SPEC, RECORDED
from tests.test_c3_review import FOUR, GOOD, ReviewBase, answer, fenced
from tests.test_c4_ledger import DIR, FORMAT2, LED, LedgerBase, MERGE
from tests.test_c4_ledger import GOOD as LEDGER_GOOD
from consult import review_core, check, ledger, review  # noqa: E402  (test_c1_check puts plugin/lib on sys.path)


class N19Folder(LedgerBase):
    def test_n19_the_records_folder_is_exit_2_naming_the_ledger(self):
        top = self.repo(files=dict(FORMAT2, **{DIR + "/proposed/0009-x.md": "x\n"}))
        for path in (os.path.join(top, DIR), os.path.join(top, DIR) + os.sep,
                     os.path.join(top, DIR, "proposed")):
            p = self.run_tool("review", "--yes", "--out", self.out, path)
            self.assertEqual(p.returncode, 2, (path, p.stderr))
            self.assertIn("name " + os.path.join(top, LED), p.stderr)
            self.assertEqual(p.stdout, "")
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.tool_calls(), [])

    def test_n19_a_letter_case_variant_of_the_records_folder_is_that_folder(self):
        top = self.repo(files=dict(FORMAT2, **{DIR + "/proposed/0009-x.md": "x\n"}))
        title = os.path.join(top, DIR[:1].upper() + DIR[1:])
        if not os.path.isdir(title) or not os.path.samefile(title, os.path.join(top, DIR)):
            self.skipTest("a case-sensitive volume: a case variant is another folder or none")
        for path in (title, os.path.join(top, DIR.upper()),
                     os.path.join(top, DIR.upper(), "proposed")):
            p = self.run_tool("review", "--yes", "--out", self.out, path)
            self.assertEqual(p.returncode, 2, (path, p.stderr))
            self.assertIn("name " + os.path.join(top, LED), p.stderr)
            self.assertEqual(p.stdout, "")
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.tool_calls(), [])


class N17N18Proposals(LedgerBase):
    FLAGS = ("--title", "--stands", "--choice", "--option", "--recommend")

    def test_n17_each_field_passes_as_flag_equals_value(self):
        p = ledger.proposal(1, dict(MERGE, title="-1 colour log"))
        words = ledger.new_words(p)
        self.assertIn("--title=-1 colour log", words)
        self.assertIn("--recommend=Merge: one place to change it.", words)
        self.assertEqual([w for w in words if w in self.FLAGS], [])
        self.assertIn(" new --title='-1 colour log' ", ledger.shown_new(p))

    def test_n17_new_gets_a_field_that_starts_with_a_dash_in_one_word(self):
        top = self.repo(files=FORMAT2)
        said = "-1.2 and 3.1 both log each colour."
        self.harness(stdout=answer(fenced(dict(LEDGER_GOOD, proposals=[dict(MERGE, stands=said)]))))
        p, got = self.review_ledger(top)
        self.assertEqual(p.returncode, 0, got)
        [c] = self.tool_calls("new")
        self.assertIn("--stands=" + said, c["raw"])


class N21DryAudit(LedgerBase):
    def test_n21_the_dry_run_says_whether_audit_answers_for_format_2(self):
        top = self.repo(files=FORMAT2)
        p = self.run_tool("review", "--dry-run", os.path.join(top, LED))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertRegex(p.stdout, re.escape(LED) + r": audit \S+ audit --json --ledger \S+: "
                         r"its audit answers for this format-2 ledger\n")
        self.spec(CLEAN_SPEC, audit=RECORDED["audit format-2"])
        p, got = self.review_json("--dry-run", os.path.join(top, LED))
        self.assertEqual(p.returncode, 0, p.stderr)
        [f] = got["files"]
        self.assertFalse(f["audit"]["answers"])
        self.assertIn("its audit gives no answer for this format-2 ledger: ", f["audit"]["state"])
        self.assertEqual([c["argv"][0] for c in self.tool_calls()], ["audit", "audit"])
        self.assertEqual(self.calls(), [])


GIT_BEFORE_2_28 = """#!/bin/sh
case " $* " in *" init "*" -b "*) echo "error: unknown switch \\`b'" >&2; exit 129;; esac
exec /usr/bin/git "$@"
"""


class N20TempCopy(LedgerBase):
    def test_n20_the_copy_needs_no_init_b_and_lives_outside_the_output_folder(self):
        top = self.repo(files=FORMAT2)
        self.stub("git", GIT_BEFORE_2_28)
        stale = os.path.join(self.out, ".ledger-k3j9x0")
        os.makedirs(stale)
        p, got = self.review_ledger(top)
        self.assertEqual(p.returncode, 0, got)
        news = self.tool_calls("new")
        self.assertEqual(len(news), 2)
        out = os.path.realpath(self.out) + os.sep
        for c in news:
            self.assertFalse(os.path.realpath(c["cwd"]).startswith(out), c["cwd"])
            self.assertEqual(c["branch"], ["main"])
            self.assertFalse(os.path.exists(c["cwd"]))
        self.assertTrue(os.path.isdir(stale))
        self.assertEqual(got["stale"], [stale])
        self.assertIn(stale, p.stderr)
        p = self.run_tool("review", "--yes", "--out", self.out, os.path.join(top, LED))
        self.assertIn(stale, p.stderr)
        self.assertTrue(os.path.isdir(stale))

    def test_n20_a_failure_in_the_copy_removes_it(self):
        top = self.repo(files=FORMAT2)
        self.stub("git", "#!/bin/sh\nexit 1\n")
        made = []
        real = ledger.tempfile.mkdtemp

        def mkdtemp(**kw):
            made.append(real(**kw))
            return made[-1]
        with mock.patch.object(ledger.tempfile, "mkdtemp", mkdtemp):
            with self.assertRaises(ledger.Copy):
                ledger.temp_copy(top, self.env, [top])
        self.assertEqual(len(made), 1)
        self.assertFalse(os.path.exists(made[0]))


class N13Hash(ReviewBase):
    def test_n13_a_write_to_an_ignored_file_or_gits_own_files_is_seen(self):
        files = dict(FOUR, **{".gitignore": "secret.txt\n", "secret.txt": "old\n"})
        for n, target in enumerate(("secret.txt", ".git/refs/heads/side", ".git/HEAD",
                                    ".git/index", ".git/hooks/pre-commit")):
            top = self.repo("widgets%d" % n, files=files)
            self.git(top, "add", "-A")
            self.harness(stdout=answer(fenced(GOOD)), write=os.path.join(top, target))
            p, got = self.review_json("--yes", "--out", os.path.join(self.tmp, "out%d" % n),
                                      os.path.join(top, "CLAUDE.md"))
            self.assertEqual(p.returncode, 1, (target, got))
            [r] = got["checks"]
            self.assertEqual(r["status"], "fail", target)
            self.assertIn(target, r["changed"])

    def test_n13_a_quiet_run_still_changes_nothing_it_hashes(self):
        top = self.repo(files=dict(FOUR, **{".gitignore": "secret.txt\n", "secret.txt": "x\n"}))
        self.git(top, "add", "-A")
        before = review.snapshot(top, self.env)
        self.assertIn("secret.txt", before)
        self.assertIn(".git/index", before)
        self.assertIn(".git/HEAD", before)
        p, _ = self.review_json("--yes", "--out", self.out, os.path.join(top, "CLAUDE.md"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(review.snapshot(top, self.env), before)


LEAVER = """#!%s
import json, os, subprocess, sys
spec = json.load(open(os.environ["CONSULT_HARNESS_SPEC"]))
subprocess.Popen([sys.executable, "-c", "import sys, time; time.sleep(1.0); "
                  "open(sys.argv[1], 'a').write('late\\\\n')", spec["late"]],
                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                 stderr=subprocess.DEVNULL, close_fds=True)
sys.stdout.write(spec["stdout"])
"""


class N14Group(ReviewBase):
    def test_n14_a_child_the_harness_leaves_writing_is_ended_or_seen(self):
        top = self.repo(files=FOUR)
        target = os.path.join(top, "widgets.py")
        self.stub("agentik-harness", LEAVER % sys.executable)
        self.harness(stdout=answer(fenced(GOOD)), late=target)
        p, got = self.review_json("--yes", "--out", self.out, os.path.join(top, "CLAUDE.md"))
        [r] = got["checks"]
        self.assertIn(r["status"], ("ok", "fail"), (p.stderr, r))
        time.sleep(1.5)
        with open(target) as fh:
            late = "late" in fh.read()
        self.assertFalse(late and r["status"] == "ok", (late, r))


class N15PromptSize(LedgerBase):
    def test_n15_a_prompt_over_the_word_bound_is_refused_with_a_line(self):
        top = self.repo(files=dict(FOUR, **{"CLAUDE.md": "# Widgets\n\n" + "Paint. " * 200000}))
        p, got = self.review_json("--yes", "--out", self.out, os.path.join(top, "CLAUDE.md"))
        [r] = got["checks"]
        self.assertEqual(r["status"], "unknown")
        self.assertRegex(r["detail"], r"the prompt is [\d,]+ B, over the [\d,]+ B one command "
                         r"word can hold here")
        self.assertIn("not on stdin or from a file", r["detail"])
        self.assertEqual(self.calls(), [])

    def test_n15_the_word_bound_counts_the_command_and_the_environment(self):
        small = review_core.word_room(["x"], {})
        self.assertGreater(small, 1000)
        self.assertLess(review_core.word_room(["x"], {"A": "b" * 5000}), small - 5000)

    def test_n15_an_audit_cut_at_the_runners_bound_is_said(self):
        top = self.repo(files=FORMAT2)
        self.spec(CLEAN_SPEC, audit={"stdout": "x" * check.OUT_BYTES + "y" * 100})
        p, got = self.review_ledger(top)
        [r] = got["checks"]
        self.assertEqual(r["status"], "unknown")
        self.assertIn("the audit's output was cut at its 1 MiB bound", r["detail"])
        self.assertEqual(self.calls(), [])
        out, line, cut = ledger.run_audit(os.path.join(top, LED), top, self.env, [top])
        self.assertTrue(cut)
        self.assertEqual(len(out.encode("utf-8")), check.OUT_BYTES)
        self.spec(CLEAN_SPEC)
        self.assertFalse(ledger.run_audit(os.path.join(top, LED), top, self.env, [top])[2])
