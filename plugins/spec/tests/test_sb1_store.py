"""Packet sb1-store: the spec store, its lint, and `propose`, `accept`, `reject`, `statements`
and `render`.

Every run of a verb is a child process in a temp home, inside a git repository the test makes
under its temp folder, with the user's git configuration switched off; no test reads this
repository's own configuration or a folder outside its temp folder. The one in-process run, the
write that fails half way, sets the same environment around it.
"""

import fcntl
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "plugin", "lib")
LAUNCHER = os.path.join(ROOT, "plugin", "bin", "agentik-spec")
PAGE = os.path.join(ROOT, "docs", "spec-store.md")
DATE = "2026-12-01"
SOURCE = "the owner, in review"
FROZEN_1 = "spec/0001-diagnostics-go-through-the-admin-socket.md"
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from spec import record as rec  # noqa: E402
from spec import speclog, store  # noqa: E402
from tests.test_s2_intake import children_cpu  # noqa: E402
from tests._timing import scaled  # noqa: E402

R1 = ("- 1.1 `spoold` MUST serve `Diag.Dump` only on the Unix socket `admin.sock`.\n"
      "- 1.2 `spoold` MUST refuse a peer whose UID is not in `admin_uids` with `not_admin`.\n")
R2 = ("- 2.1 `spoold` MUST answer `Diag.Dump` on the Unix socket `admin.sock` alone. "
      "(rewords 1.1)\n"
      "- 2.2 `spoold` SHOULD cut a dump at `dump_max_bytes`.\n"
      "- retires 1.2\n")
HEAD = ("---\nformat: spec/1\n---\n# Spec\n\n<!-- Generated from spec/ by `agentik spec "
        "render`; never edit this file. -->\n\n## In force\n")
VIEW_1 = HEAD + ("\n### Transport\n- 1.1 `spoold` MUST serve `Diag.Dump` only on the Unix "
                 "socket `admin.sock`.\n- 1.2 `spoold` MUST refuse a peer whose UID is not in "
                 "`admin_uids` with `not_admin`.\n")
VIEW_2 = HEAD + ("\n### Transport\n- 2.1 `spoold` MUST answer `Diag.Dump` on the Unix socket "
                 "`admin.sock` alone.\n- 2.2 `spoold` SHOULD cut a dump at `dump_max_bytes`.\n")


class Temp(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="spec-store-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.env = {"HOME": self.home, "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8",
                    "AGENTIK_PYTHON": sys.executable, "TMPDIR": self.tmp,
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                    "AGENTIK_SPEC_DATE": DATE, "GIT_AUTHOR_NAME": "tester",
                    "GIT_AUTHOR_EMAIL": "tester", "GIT_COMMITTER_NAME": "tester",
                    "GIT_COMMITTER_EMAIL": "tester"}
        self.repo = self.checkout("widget")

    def checkout(self, name):
        path = os.path.join(self.tmp, name)
        os.makedirs(path)
        self.git(path, "init", "-q", "-b", "main")
        return path

    def git(self, path, *args):
        subprocess.run(["git", "-C", path] + list(args), env=self.env, check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=scaled(30))

    def run_tool(self, *argv, cwd=None, **more):
        return subprocess.run([LAUNCHER] + list(argv), cwd=cwd or self.repo,
                              env=dict(self.env, **more), stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=scaled(60))

    def ok(self, *argv, **more):
        p = self.run_tool(*argv, **more)
        self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))
        return p.stdout.decode("utf-8")

    def path(self, *parts):
        return os.path.join(self.repo, *parts)

    def read(self, *parts):
        with open(self.path(*parts), "rb") as fh:
            return fh.read().decode("utf-8")

    def write(self, rel, text):
        full = self.path(rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as fh:
            fh.write(text.encode("utf-8"))

    def draft(self, number):
        drafts = self.path("spec", "proposed")
        found = [n for n in os.listdir(drafts) if n.startswith("%04d-" % number)]
        self.assertEqual(len(found), 1, found)
        return os.path.join("spec", "proposed", found[0])

    def propose(self, title, area="Transport", lines=None, *more):
        self.ok("propose", "--title", title, "--area", area, *more)
        number = max(int(n[:4]) for n in os.listdir(self.path("spec", "proposed")))
        rel = self.draft(number)
        if lines is not None:
            text = self.read(rel)
            self.write(rel, text[:text.index("Replace this line")] + lines)
        return number, rel

    def listing(self, top=None):
        """Every file and folder of the checkout but `.git`'s own, with its bytes, and the
        names directly in `.git`."""
        top = top or self.repo
        found = {}
        for folder, dirs, files in os.walk(top):
            if folder == top:
                dirs[:] = [d for d in dirs if d != ".git"]
                dot = os.path.join(top, ".git")
                found[".git/"] = sorted(os.listdir(dot)) if os.path.isdir(dot) else None
            rel = os.path.relpath(folder, top)
            found[rel + "/"] = sorted(dirs)
            for name in files:
                try:
                    with open(os.path.join(folder, name), "rb") as fh:
                        found[os.path.join(rel, name)] = fh.read()
                except PermissionError:
                    found[os.path.join(rel, name)] = None
        return found

    def first(self):
        self.propose("Diagnostics go through the admin socket", "Transport", R1)
        self.ok("accept", "1", "--source", SOURCE)

    def second(self):
        self.first()
        self.propose("Dumps are bounded", "Transport", R2)
        self.ok("accept", "2", "--source", SOURCE)

    def refused(self, argv, code, said, **more):
        before = self.listing()
        p = self.run_tool(*argv, **more)
        self.assertEqual(p.returncode, code, (p.stdout, p.stderr))
        self.assertIn(said, p.stderr.decode("utf-8"))
        self.assertEqual(self.listing(), before, "a refusal wrote")
        return p


class TheWorkedExample(Temp):
    """Section 3 lines 1 and 2: the three records, `SPEC.md` after each."""

    def test_the_first_propose_makes_the_store_and_accept_records_it(self):
        out = self.ok("propose", "--title", "Diagnostics go through the admin socket",
                      "--area", "Transport")
        self.assertIn("made the spec store", out)
        self.assertEqual(self.read("SPEC.md"), HEAD)
        self.assertEqual(self.read(".gitattributes"), "spec/log.jsonl merge=union\n")
        rel = self.draft(1)
        self.assertEqual(os.path.basename(rel), "0001-diagnostics-go-through-the-admin-socket.md")
        text = self.read(rel)
        self.assertTrue(text.startswith("---\nspec: 1\ntitle: Diagnostics go through the admin "
                                        "socket\nstatus: proposed\narea: Transport\ndate: %s\n"
                                        "---\n# Spec record 1: " % DATE), text)
        self.write(rel, text[:text.index("Replace this line")] + R1)
        out = self.ok("accept", "1", "--source", SOURCE)
        self.assertTrue(out.startswith("Recorded: spec record 1.\n  1.1 added: "), out)
        self.assertIn("now on the edit-gates list .claude/edit-gates", out)
        self.assertEqual(self.read("SPEC.md"), VIEW_1)
        frozen = self.read("spec", "0001-diagnostics-go-through-the-admin-socket.md")
        self.assertIn("status: accepted\narea: Transport\ndate: %s\nsource: %s\n---\n"
                      % (DATE, SOURCE), frozen)
        events = speclog.read(self.path("spec", "log.jsonl"))
        self.assertEqual(len(events), 1)
        self.assertEqual(list(events[0]), ["event", "spec", "date", "digest", "adds", "retires",
                                           "source"])
        self.assertEqual(events[0]["digest"], rec.digest(frozen))
        self.assertFalse(os.listdir(self.path("spec", "proposed")))
        self.assertEqual(self.run_tool("render", "--check").returncode, 0)
        self.assertEqual(self.read(".claude", "edit-gates").split("\n")[2:],
                         ["SPEC.md", "spec/log.jsonl", "spec/[0-9]*.md", ""])

    def test_the_second_record_rewords_one_and_retires_another(self):
        self.second()
        self.assertEqual(self.read("SPEC.md"), VIEW_2)
        first = self.read("spec", "0001-diagnostics-go-through-the-admin-socket.md")
        self.assertIn("\nstatus: superseded\n", first)
        self.assertEqual(self.run_tool("render", "--check").returncode, 0)
        answer = json.loads(self.ok("statements", "--json", "--all"))
        self.assertEqual(list(answer)[:5], ["schema", "ok", "tool", "repo", "statements"])
        self.assertEqual((answer["schema"], answer["repo"]),
                         ("agentik.spec.statements/1", "widget"))
        self.assertEqual([(s["id"], s["rewords"], s["replaces"]) for s in answer["statements"]],
                         [("2.1", ["1.1"], []), ("2.2", [], [])])
        self.assertEqual([(r["id"], r["record"], r["by"]) for r in answer["removed"]], [
            ("1.1", 1, {"record": 2, "kind": "rewords", "statement": "2.1"}),
            ("1.2", 1, {"record": 2, "kind": "retires", "statement": None})])
        plain = json.loads(self.ok("statements", "--json"))
        self.assertNotIn("removed", plain)
        self.assertEqual(plain["statements"], answer["statements"])

    def test_the_third_draft_is_rejected_and_its_number_stays_taken(self):
        self.second()
        self.propose("Dumps over TCP", "Transport")
        out = self.ok("reject", "3", "--reason", "the listener is gone")
        self.assertEqual(out.split("\n")[0], "reject: spec record 3 Dumps over TCP is rejected, "
                         "at spec/0003-dumps-over-tcp.md; its number stays taken")
        text = self.read("spec", "0003-dumps-over-tcp.md")
        self.assertIn("status: rejected", text)
        self.assertNotIn("Replace this line", text)
        last = speclog.read(self.path("spec", "log.jsonl"))[-1]
        self.assertEqual(last, {"event": "reject", "spec": 3, "date": DATE,
                                "digest": rec.digest(text), "source": "the listener is gone"})
        self.assertEqual(self.read("SPEC.md"), VIEW_2)
        self.assertEqual(self.run_tool("render", "--check").returncode, 0)
        n, _ = self.propose("Next")
        self.assertEqual(n, 4)

    def test_preview_prints_the_batch_and_the_diff_and_writes_nothing(self):
        self.first()
        self.propose("Dumps are bounded", "Transport",
                     R2.replace("`dump_max_bytes`.", "dump_max_bytes, test_dump on 2026-01-01."))
        before = self.listing()
        p = self.run_tool("accept", "2", "--preview", cwd=self.path("spec"))
        out = p.stdout.decode("utf-8")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(out.startswith("Accept: 1 spec record, 2 statements.\n"
                                       "spec record 2 Dumps are bounded (Transport)\n"), out)
        self.assertIn("  [the date 2026-01-01: a statement says what holds, not when; test_dump is "
                      "shaped like a test name]\n", out)
        self.assertIn("  rewords 1.1; retires 1.2\n", out)
        self.assertIn("--- SPEC.md\n+++ SPEC.md (after)\n", out)
        self.assertEqual(self.listing(), before)
        p = self.run_tool("accept", "2", "--source", SOURCE)
        self.assertEqual(p.returncode, 0)
        self.assertIn("accept: warning: statement 2.2: test_dump is shaped like a test name",
                      p.stderr.decode("utf-8"))

    def test_statements_with_no_store_answers_empty_lists(self):
        for argv, want in ((("--json",), {"statements": []}),
                           (("--json", "--all"), {"statements": [], "removed": []})):
            answer = json.loads(self.ok("statements", *argv))
            self.assertEqual({k: answer[k] for k in want}, want)
        self.refused(["statements"], 2, "--json")
        self.assertFalse(os.path.exists(self.path("SPEC.md")))

    def test_a_store_the_fold_cannot_read_is_the_error_object(self):
        self.first()
        with open(self.path("spec", "log.jsonl"), "ab") as fh:
            fh.write(b"[1]\n")
        p = self.run_tool("statements", "--json")
        self.assertEqual(p.returncode, 2)
        answer = json.loads(p.stdout)
        self.assertEqual((answer["ok"], answer["error"]["code"]), (False, "bad_store"))
        self.assertIn("log.jsonl:2: not a JSON object", answer["error"]["message"])

    def test_render_writes_a_view_that_differs_and_says_when_it_is_current(self):
        self.first()
        self.write("SPEC.md", "---\nformat: spec/1\nbranch: main\n---\nhand\n")
        self.assertIn("render: wrote SPEC.md", self.ok("render"))
        self.assertEqual(self.read("SPEC.md"), VIEW_1.replace("spec/1\n", "spec/1\nbranch: main\n"))
        self.assertIn("render: SPEC.md is current", self.ok("render"))

    def test_no_allocation_line_where_the_requirements_folder_has_no_key(self):
        os.makedirs(self.path("requirements"))
        self.propose("Diagnostics go through the admin socket", "Transport", R1)
        p = self.run_tool("accept", "1", "--source", SOURCE)
        self.assertEqual(p.returncode, 0)
        said = p.stderr.decode("utf-8")
        self.assertFalse([x for x in said.split("\n") if x.startswith("accept: allocation")],
                         said)
        self.assertNotIn("not built", said)


class TheRefusals(Temp):
    """Section 3 line 3: each refusal, its exit and its sentence, nothing written."""

    def setUp(self):
        Temp.setUp(self)
        self.first()

    def test_accept_refuses_each_case(self):
        cases = [
            ("- 2.1 `x` MUST hold.\n", ["2", "2"], "Spec record 2 is named twice in the batch."),
            ("- 2.1 `x` has no keyword.\n", ["2"], "Statement 2.1 is refused: no RFC 2119 "
             "keyword"),
            ("- 2.1 `x` MUST and MAY hold.\n", ["2"], "2 RFC 2119 keywords (MUST, MAY)"),
            ("- 2.1 `x` MUST hold, verified by a test.\n", ["2"], "a `verified by` clause"),
            ("- 2.1 `x` MUST hold. (rewords 2.2)\n- 2.2 `y` MAY hold.\n", ["2"],
             "Spec record 2 removes its own statement 2.2."),
            ("- retires 1.7\n", ["2"], "Spec record 2 removes 1.7, which is not in force."),
            ("", ["2"], "Spec record 2 adds no statement and removes none."),
            ("- 2.0 the whole text.\n", ["2"], "Spec record 2 adds 2.0, which only `agentik "
             "spec adopt` writes."),
            ("- 2.1 `x` MUST hold.\n\n## Coverage\n- context: a reason\n", ["2"],
             "Spec record 2 holds a `## Coverage` section"),
            (None, ["2"], "Spec record 2 still holds the skeleton's placeholder line"),
            ("- 2.1 `x` MUST hold.\n", ["1"], "Spec record 1 is in the log already."),
            ("- 2.1 `x` MUST hold.\n", ["2", "9"], "No draft spec record 9 is in spec/proposed/."),
        ]
        _, rel = self.propose("Second", "Transport")
        skeleton = self.read(rel)
        head = skeleton[:skeleton.index("Replace this line")]
        for lines, numbers, said in cases:
            with self.subTest(said=said):
                self.write(rel, skeleton if lines is None else head + lines)
                self.refused(["accept"] + numbers + ["--source", SOURCE], 1, said)
                self.refused(["accept"] + numbers + ["--preview"], 1, said)

    def test_a_draft_not_named_for_its_number(self):
        _, rel = self.propose("Second", "Transport", "- 2.1 `x` MUST hold.\n")
        text = self.read(rel).replace("spec: 2\n", "spec: 7\n").replace("record 2:", "record 7:")
        text = text.replace("- 2.1", "- 7.1")
        self.write(rel, text)
        self.refused(["accept", "2", "--source", SOURCE], 1,
                     "The draft spec/proposed/0002-second.md must hold spec record 2 and be "
                     "named 0002-<slug>.md.")
        self.refused(["reject", "2", "--reason", "r"], 1, "must hold spec record 2")

    def test_a_number_held_by_a_file_of_spec_is_refused_by_the_lint(self):
        self.write("spec/0002-stray.md", self.read("spec", "0001-diagnostics-go-through-the-"
                                                   "admin-socket.md"))
        self.refused(["accept", "2", "--source", SOURCE], 2, "spec record 1: one number names")
        self.assertEqual(speclog.check_accept(
            speclog.fold_events({2: rec.parse(self.read("spec", "0002-stray.md")
                                        .replace("spec: 1", "spec: 2")
                                        .replace("record 1:", "record 2:")
                                        .replace("- 1.", "- 2."))}, []),
            rec.parse(self.read("spec", "0002-stray.md").replace("spec: 1", "spec: 2")
                      .replace("record 1:", "record 2:").replace("- 1.", "- 2."))),
            ["Spec record 2's number is held already by a file in spec/."])

    def test_usage_refusals(self):
        self.propose("Second", "Transport", "- 2.1 `x` MUST hold.\n")
        for argv, said in (
                (["accept", "2"], "name who accepted with --source"),
                (["accept", "2", "--source", "s", "--preview"], "takes no --source"),
                (["accept", "--source", "s"], "name one or more draft numbers"),
                (["accept", "x2", "--source", "s"], "is not a spec record number"),
                (["accept", "1234567890", "--source", "s"], "is not a spec record number"),
                (["accept", "2", "--source", "  "], "--source names it on one line"),
                (["reject", "2"], "say why with --reason"),
                (["reject", "2", "3", "--reason", "r"], "name one draft number"),
                (["propose", "--title", "t"], "needs --title and --area"),
                (["propose", "--renumber", "2", "--title", "t"], "takes no --title"),
                (["propose", "--title", "t", "--area", "a", "--adr", "0"], "--adr takes a number"),
                (["render", "--bogus"], "no option `--bogus`"),
                (["render", "--repo", os.path.join(self.tmp, "nowhere")], "is no folder"),
                (["render", "--repo", self.home], "is in no git working tree")):
            with self.subTest(argv=argv):
                self.refused(argv, 2, said)

    def test_reject_refuses_each_case(self):
        self.refused(["reject", "5", "--reason", "r"], 1, "No draft spec record 5 is in "
                     "spec/proposed/.")
        self.refused(["reject", "1", "--reason", "r"], 1, "Spec record 1 is in the log already.")
        _, rel = self.propose("Second", "Transport",
                              "- 2.1 `x` MUST hold.\n\n## Coverage\n- context: c\n")
        self.refused(["reject", "2", "--reason", "r"], 1, "holds a `## Coverage` section")
        self.write(rel, self.read(rel).split("\n## Coverage")[0] + "\nnot an operation\n")
        self.refused(["reject", "2", "--reason", "r"], 1, "not an operation")

    def test_no_store_names_propose(self):
        other = self.checkout("other")
        for argv in (["accept", "1", "--source", "s"], ["reject", "1", "--reason", "r"],
                     ["render"], ["render", "--check"], ["propose", "--renumber", "1"]):
            with self.subTest(argv=argv):
                p = self.run_tool(*argv, "--repo", other)
                self.assertEqual(p.returncode, 2)
                self.assertIn("`agentik spec propose` makes one", p.stderr.decode("utf-8"))
        self.assertEqual(os.listdir(other), [".git"])

    def test_a_view_of_another_form_and_a_spec_that_is_no_folder(self):
        other = self.checkout("other")
        with open(os.path.join(other, "SPEC.md"), "w") as fh:
            fh.write("# notes\n")
        p = self.run_tool("propose", "--title", "t", "--area", "a", "--repo", other)
        self.assertEqual(p.returncode, 2)
        self.assertIn("is not a spec store's view", p.stderr.decode("utf-8"))
        os.remove(os.path.join(other, "SPEC.md"))
        with open(os.path.join(other, "spec"), "w") as fh:
            fh.write("x\n")
        p = self.run_tool("propose", "--title", "t", "--area", "a", "--repo", other)
        self.assertEqual(p.returncode, 2)
        self.assertIn("spec is no folder", p.stderr.decode("utf-8"))


class TheInvariants(Temp):
    """Section 3 line 4: each invariant broken by a hand edit, named by `render --check`,
    exit 1, and refusing `accept` and `reject`, exit 2."""

    def setUp(self):
        Temp.setUp(self)
        self.second()
        self.propose("Third", "Transport", "- 3.1 `x` MUST hold.\n")
        self.clean = self.listing()

    def check(self, said):
        p = self.run_tool("render", "--check")
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertIn(said, p.stdout.decode("utf-8"))
        self.assertRegex(p.stderr.decode("utf-8"), r"^render: [0-9]+ problems?\n$")
        self.refused(["accept", "3", "--source", SOURCE], 2, said)
        self.refused(["accept", "3", "--preview"], 2, said)
        self.refused(["reject", "3", "--reason", "r"], 2, said)

    def edit(self, rel, old, new):
        text = self.read(rel)
        self.assertIn(old, text)
        self.write(rel, text.replace(old, new, 1))

    def test_i1_a_hand_edit_of_a_frozen_record(self):
        self.edit("spec/0002-dumps-are-bounded.md", "area: Transport", "area: Other")
        self.check("spec record 2: its file differs from the digest logged at log.jsonl:2")

    def test_i1_a_second_accept_line(self):
        log = self.read("spec", "log.jsonl")
        self.write("spec/log.jsonl", log + log.split("\n")[1] + "\n")
        self.check("log.jsonl:3: a second digest line for spec record 2, whose first is line 2")

    def test_i1_a_hand_edit_of_the_log(self):
        self.edit("spec/log.jsonl", '"adds":["2.1","2.2"]', '"adds":["2.1"]')
        self.check("spec record 2: log.jsonl:2 lists adds [2.1]; retires [1.1, 1.2], where "
                   "its file has adds [2.1, 2.2]; retires [1.1, 1.2]")

    def test_i2_a_deleted_record(self):
        os.remove(self.path("spec", "0002-dumps-are-bounded.md"))
        self.check("spec record 2: logged at log.jsonl:2, and no file holds it")

    def test_i2_a_file_with_no_line_and_a_misnamed_file(self):
        os.rename(self.path("spec", "0002-dumps-are-bounded.md"), self.path("spec", "2-dumps.md"))
        self.check("spec record 2: the file 2-dumps.md must be named 0002-<slug>.md")

    def test_i3_a_number_taken_twice(self):
        shutil.copy(self.path(self.draft(3)), self.path("spec", "proposed", "0003-again.md"))
        self.check("spec record 3: one number names proposed/0003-again.md, proposed/0003-third.md")

    def test_i4_a_statement_removed_twice(self):
        text = ("---\nspec: 4\ntitle: Again\nstatus: accepted\narea: Transport\ndate: %s\n"
                "---\n# Spec record 4: Again\n\n## Statements\n- retires 1.2\n" % DATE)
        self.write("spec/0004-again.md", text)
        log = self.read("spec", "log.jsonl")
        self.write("spec/log.jsonl", log + speclog.line(speclog.record(
            "accept", rec.parse(text), text, DATE, SOURCE)) + "\n")
        self.check("spec record 4: removes 1.2, which spec record 2 removes already")

    def test_i4_a_removal_logged_before_the_accept_line_of_what_it_removes(self):
        lines = self.read("spec", "log.jsonl").split("\n")
        self.assertEqual(len(lines), 3)
        self.write("spec/log.jsonl", "\n".join([lines[1], lines[0], lines[2]]))
        self.check("spec record 2: its line log.jsonl:1 comes before spec record 1's accept "
                   "line log.jsonl:2, yet it removes 1.1, 1.2")

    def test_i5_a_hand_edit_of_the_view(self):
        self.edit("SPEC.md", "- 2.2", "- 2.3")
        self.check("SPEC.md: it differs from its render")

    def test_a_status_line_that_differs_from_the_fold(self):
        self.edit("spec/0001-diagnostics-go-through-the-admin-socket.md", "status: superseded",
                  "status: accepted")
        self.check("spec record 1: status: accepted, where the log makes it superseded")

    def test_a_blank_line_and_an_unreadable_line_of_the_log(self):
        log = self.read("spec", "log.jsonl")
        self.write("spec/log.jsonl", log + "\n")
        self.check("log.jsonl:3: a blank line, which readers skip; delete it")
        self.write("spec/log.jsonl", log + '{"event":"import","spec":9}\n')
        self.check("log.jsonl:3: the event 'import' is not one of accept, reject, adopt, "
                   "milestone-open, milestone-accept")


class TheLogsReader(Temp):
    """The log's reader is the source's: a line is split on `\\n` alone and left to
    `json.loads`, so a CRLF line end and a raw U+2028, U+2029 or U+0085 inside a string are
    read."""

    def setUp(self):
        Temp.setUp(self)
        self.second()
        self.statements = json.loads(self.ok("statements", "--json", "--all"))

    def reads(self):
        self.ok("render", "--check")
        self.assertEqual(json.loads(self.ok("statements", "--json", "--all")), self.statements)
        self.ok("propose", "--title", "Next", "--area", "Transport")

    def test_a_log_whose_lines_end_in_crlf(self):
        log = self.read("spec", "log.jsonl")
        self.write("spec/log.jsonl", log.replace("\n", "\r\n"))
        self.reads()

    def test_a_raw_line_break_of_another_kind_inside_a_source(self):
        log = self.read("spec", "log.jsonl")
        for char in ("\u2028", "\u2029", "\x85"):
            with self.subTest(char=hex(ord(char))):
                said = '"source":"%s"' % SOURCE
                self.assertEqual(log.count(said), 2)
                self.write("spec/log.jsonl", log.replace(said, '"source":"the owner,%sin review"'
                                                         % char))
                self.reads()


class TheCheckouts(Temp):
    """Section 3 line 5: a linked worktree and another branch refused; `propose` there."""

    def setUp(self):
        Temp.setUp(self)
        self.first()
        self.propose("Second", "Transport", "- 2.1 `x` MUST hold.\n")
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "-q", "-m", "store")

    def test_a_linked_worktree(self):
        linked = os.path.join(self.tmp, "linked")
        self.git(self.repo, "worktree", "add", "-q", "-b", "other", linked)
        before = self.listing(linked)
        for argv in (["accept", "2", "--source", SOURCE], ["reject", "2", "--reason", "r"]):
            p = self.run_tool(*argv, cwd=linked)
            self.assertEqual(p.returncode, 2)
            self.assertIn("this checkout is a linked worktree on branch other, and %s runs only "
                          "in the main working tree on branch main; nothing written" % argv[0],
                          p.stderr.decode("utf-8"))
        self.assertEqual(self.listing(linked), before)
        p = self.run_tool("propose", "--title", "From the side", "--area", "Transport",
                          cwd=linked)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(os.path.exists(os.path.join(linked, "spec", "proposed",
                                                    "0003-from-the-side.md")))
        self.assertEqual(self.run_tool("accept", "2", "--preview", cwd=linked).returncode, 0)

    def test_renumber_is_refused_in_a_linked_worktree(self):
        linked = os.path.join(self.tmp, "linked")
        self.git(self.repo, "worktree", "add", "-q", "-b", "side", linked)
        p = self.run_tool("propose", "--title", "W", "--area", "Transport", cwd=linked)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(os.path.exists(os.path.join(linked, "spec", "proposed", "0003-w.md")))
        for title in ("m3", "m4", "m5"):
            self.ok("propose", "--title", title, "--area", "Transport")
        main, side = self.listing(), self.listing(linked)
        p = self.run_tool("propose", "--renumber", "3", cwd=linked)
        self.assertEqual(p.returncode, 2, p.stdout)
        self.assertEqual(p.stderr.decode("utf-8"),
                         "propose --renumber: this checkout is a linked worktree on branch side, "
                         "and propose --renumber runs only in the main working tree on branch "
                         "main; nothing written\n")
        self.assertEqual(self.listing(), main)
        self.assertEqual(self.listing(linked), side)

    def test_another_branch_and_a_detached_head(self):
        self.git(self.repo, "checkout", "-q", "-b", "side")
        self.refused(["accept", "2", "--source", SOURCE], 2,
                     "this checkout is the main working tree on branch side")
        self.git(self.repo, "checkout", "-q", "--detach")
        self.refused(["reject", "2", "--reason", "r"], 2, "with a detached HEAD")
        self.ok("propose", "--title", "Detached", "--area", "Transport")

    def test_the_branch_the_view_names(self):
        self.git(self.repo, "checkout", "-q", "-b", "trunk")
        self.write("SPEC.md", self.read("SPEC.md").replace("format: spec/1\n",
                                                           "format: spec/1\nbranch: trunk\n"))
        self.ok("accept", "2", "--source", SOURCE)


class TheLock(Temp):
    def setUp(self):
        Temp.setUp(self)
        self.first()
        self.lock = self.path(".git", store.LOCK)

    def test_a_live_holder_is_waited_on_then_named(self):
        fd = os.open(self.lock, os.O_CREAT | os.O_RDWR)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        os.write(fd, b"%d\n" % os.getpid())
        before = self.listing()
        start = time.monotonic()
        p = self.run_tool("propose", "--title", "t", "--area", "a", AGENTIK_SPEC_LOCK_WAIT="0.3")
        self.assertEqual(p.returncode, 2)
        self.assertGreater(time.monotonic() - start, 0.3)
        self.assertIn("lock agentik-spec.lock is held by pid %d" % os.getpid(),
                      p.stderr.decode("utf-8"))
        self.assertEqual(self.listing(), before)

    def test_a_dead_holders_lock_is_taken_with_one_line(self):
        child = subprocess.Popen(["/bin/sh", "-c", "exit 0"])
        child.wait()
        with open(self.lock, "w") as fh:
            fh.write("%d\n" % child.pid)
        p = self.run_tool("propose", "--title", "t", "--area", "a")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stderr.decode("utf-8"),
                         "propose: took over agentik-spec.lock from dead pid %d\n" % child.pid)
        self.assertFalse(os.path.exists(self.lock))

    def test_two_processes_take_two_numbers(self):
        procs = [subprocess.Popen([LAUNCHER, "propose", "--title", "t%d" % i, "--area", "a"],
                                  cwd=self.repo, env=self.env, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE) for i in range(2)]
        for proc in procs:
            proc.communicate(timeout=scaled(60))
            self.assertEqual(proc.returncode, 0)
        self.assertEqual(sorted(os.listdir(self.path("spec", "proposed"))),
                         ["0002-t0.md", "0003-t1.md"] if os.path.exists(
                             self.path("spec", "proposed", "0002-t0.md"))
                         else ["0002-t1.md", "0003-t0.md"])
        self.assertFalse(os.path.exists(self.lock))


class TheWriter(Temp):
    def test_a_write_that_fails_half_way_leaves_every_file_as_it_was(self):
        self.second()
        self.propose("Third", "Transport", "- 3.1 `x` MUST hold. (rewords 2.1)\n- retires 2.2\n")
        before = self.listing()
        real, calls = os.replace, []

        def failing(src, dst):
            calls.append(dst)
            if len(calls) == 3:
                raise OSError(28, "No space left on device")
            return real(src, dst)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch("os.replace", failing):
            code = store.main("accept", ["3", "--source", SOURCE, "--repo", self.repo], out, err,
                              env=dict(self.env))
        self.assertEqual(code, 2, err.getvalue())
        self.assertIn("unwritable", err.getvalue())
        self.assertGreater(len(calls), 2)
        self.assertEqual(self.listing(), before)
        self.assertEqual(self.ok("accept", "3", "--source", SOURCE).split("\n")[0],
                         "Recorded: spec record 3.")

    def modes(self):
        found = {}
        for folder, dirs, files in os.walk(self.repo):
            if folder == self.repo:
                dirs[:] = [d for d in dirs if d != ".git"]
            for name in files:
                path = os.path.join(folder, name)
                found[os.path.relpath(path, self.repo)] = os.stat(path).st_mode & 0o7777
        return found

    def temps(self):
        return sorted(os.path.relpath(os.path.join(folder, name), self.repo)
                      for folder, dirs, files in os.walk(self.repo)
                      for name in files if name.startswith(store.TEMP_PREFIX))

    def superseding_batch(self):
        """Record 1 accepted and read-only; drafts 2 to 4 reword 1.1, retire 1.2 and reword
        2.1, so the batch leaves record 1 superseded."""
        self.first()
        os.chmod(self.path(FROZEN_1), 0o444)
        self.propose("Second", "Transport", "- 2.1 `x` MUST hold. (rewords 1.1)\n")
        self.propose("Third", "Transport", "- retires 1.2\n")
        self.propose("Fourth", "Transport", "- 4.1 `y` MUST hold. (rewords 2.1)\n")

    def accept_failing(self, failing):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch("os.replace", failing):
            code = store.main("accept", ["2", "3", "4", "--source", SOURCE, "--repo", self.repo],
                              out, err, env=dict(self.env))
        return code, err.getvalue()

    def test_a_read_only_record_gets_its_bytes_its_mode_and_its_inode_back(self):
        self.superseding_batch()
        inode = os.stat(self.path(FROZEN_1)).st_ino
        before, modes = self.listing(), self.modes()
        real = os.replace

        def failing(src, dst):
            if os.path.basename(dst) == "log.jsonl":
                raise OSError(13, "Permission denied")
            return real(src, dst)
        code, said = self.accept_failing(failing)
        self.assertEqual(code, 2, said)
        self.assertIn("nothing written", said)
        self.assertEqual(self.listing(), before)
        self.assertEqual(self.modes(), modes)
        self.assertEqual(os.stat(self.path(FROZEN_1)).st_ino, inode)
        self.assertEqual(self.temps(), [])
        self.ok("render", "--check")

    def test_a_restore_that_fails_names_each_file_left_changed_and_each_kept_name(self):
        self.superseding_batch()
        old = self.read(FROZEN_1)
        real, failed = os.replace, []

        def failing(src, dst):
            if failed or os.path.basename(dst) == "log.jsonl":
                failed.append(dst)
                raise OSError(13, "Permission denied")
            return real(src, dst)
        code, said = self.accept_failing(failing)
        self.assertEqual(code, 2, said)
        self.assertNotIn("nothing written", said)
        self.assertEqual(len(failed), 2, failed)
        kept = self.temps()
        self.assertEqual(len(kept), 1, kept)
        self.assertIn(kept[0], said)
        self.assertIn(FROZEN_1, said)
        self.assertIn("status: superseded", self.read(FROZEN_1))
        self.assertEqual(self.read(kept[0]), old)
        self.assertEqual(sorted(os.listdir(self.path("spec"))),
                         sorted([os.path.basename(FROZEN_1), "log.jsonl", "proposed"]
                                + [os.path.basename(n) for n in kept if n.startswith("spec/")]))

    def test_commit_texts_cleans_up_on_any_exception_and_raises_it_again(self):
        self.first()
        before = self.listing()
        texts = [(self.path("spec", "proposed", "0002-x.md"), "fine\n"),
                 (self.path("SPEC.md"), "T\udcff\n")]
        with self.assertRaises(UnicodeEncodeError):
            store.commit_texts(texts)
        self.assertEqual(self.listing(), before)
        real, calls = os.replace, []

        def interrupted(src, dst):
            calls.append(dst)
            if len(calls) == 2:
                raise RuntimeError("interrupted")
            return real(src, dst)
        texts = [(self.path("SPEC.md"), "changed\n"), (self.path("spec", "log.jsonl"), "x\n")]
        with mock.patch("os.replace", interrupted), self.assertRaises(RuntimeError):
            store.commit_texts(texts)
        self.assertEqual(self.listing(), before)

    def test_propose_removes_the_folders_it_made_on_any_failure(self):
        before = self.listing()
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch.object(store, "commit_texts", side_effect=RuntimeError("x")), \
                self.assertRaises(RuntimeError):
            store.main("propose", ["--title", "T", "--area", "A", "--repo", self.repo], out,
                       err, env=dict(self.env))
        self.assertEqual(self.listing(), before)


class TheArguments(Temp):
    """A value that is not UTF-8 is refused where it is read: exit 2, one line naming the
    flag, and the checkout's listing and bytes as they were."""

    def refused_bytes(self, argv, flag):
        before = self.listing()
        p = self.run_tool(*argv)
        said = p.stderr.decode("utf-8")
        self.assertEqual(p.returncode, 2, said)
        self.assertNotIn("Traceback", said)
        self.assertEqual(len(said.splitlines()), 1, said)
        self.assertIn(flag, said)
        self.assertEqual(self.listing(), before)

    def test_each_flag_with_a_byte_that_is_not_utf8(self):
        self.refused_bytes([b"propose", b"--title", b"T\xff", b"--area", b"A"], "--title")
        self.refused_bytes([b"propose", b"--title", b"T", b"--area", b"A\xff"], "--area")
        self.assertFalse(os.path.exists(self.path("spec")))
        self.first()
        self.propose("Second", "Transport", "- 2.1 `x` MUST hold.\n")
        self.refused_bytes([b"reject", b"2", b"--reason", b"n\xff"], "--reason")
        self.refused_bytes([b"accept", b"2", b"--source", b"o\xff"], "--source")


class TheRenumber(Temp):
    def test_renumber_moves_the_draft_and_its_ids(self):
        self.first()
        self.propose("Second", "Transport", "- 2.1 `x` MUST hold. (rewords 1.1)\n"
                     "- 2.2 `y` MAY hold.\n")
        self.propose("Third", "Transport")
        out = self.ok("propose", "--renumber", "2")
        self.assertEqual(out, "propose: draft spec record 2 is now spec record 4, at "
                         "spec/proposed/0004-second.md\n")
        text = self.read("spec", "proposed", "0004-second.md")
        self.assertIn("spec: 4\n", text)
        self.assertIn("# Spec record 4: Second\n", text)
        self.assertIn("- 4.1 `x` MUST hold. (rewords 1.1)\n- 4.2 `y` MAY hold.\n", text)
        self.assertFalse(os.path.exists(self.path("spec", "proposed", "0002-second.md")))
        self.ok("propose", "--renumber", "3")
        self.assertIn("`- 5.1 sentence`", self.read("spec", "proposed", "0005-third.md"))
        self.refused(["propose", "--renumber", "9"], 2, "no draft spec record 9")


class TheSurface(Temp):
    def test_describe_lists_the_verbs_in_order(self):
        answer = json.loads(self.ok("describe", "--json"))
        self.assertEqual([v["name"] for v in answer["verbs"]],
                         ["lint", "intake", "status", "allocation", "raise", "propose",
                          "accept", "reject", "statements", "render", "trace", "milestone", "log",
                          "adopt", "doctor", "describe", "install-cli"])
        self.assertFalse(any(v["top"] for v in answer["verbs"]))
        for verb in ("propose", "accept", "reject", "statements", "render"):
            with self.subTest(verb=verb):
                self.assertIn("usage: agentik spec %s" % verb, self.ok(verb, "--help"))

    def test_the_gate_list_keeps_its_lines_and_skips_a_fixtures_folder(self):
        self.write(".claude/edit-gates", "# mine\r\nother/file")
        self.write(".gitattributes", "*.md text")
        self.first()
        self.assertEqual(self.read(".claude", "edit-gates"),
                         "# mine\r\nother/file\nSPEC.md\nspec/log.jsonl\nspec/[0-9]*.md\n")
        self.assertEqual(self.read(".gitattributes"), "*.md text\nspec/log.jsonl merge=union\n")
        os.makedirs(os.path.join(self.tmp, "fixtures"))
        self.repo = self.checkout(os.path.join("fixtures", "kept"))
        self.first()
        self.assertFalse(os.path.exists(self.path(".claude")))

    def test_render_check_on_200_records_and_2000_statements_ends_inside_2_s(self):
        os.makedirs(self.path("spec"))
        events, records = [], {}
        for n in range(1, 201):
            title = "Record %d" % n
            body = "".join("- %d.%d `item_%d` MUST hold %d.\n" % (n, k, k, k)
                           for k in range(1, 11))
            text = ("---\nspec: %d\ntitle: %s\nstatus: accepted\narea: Area %d\ndate: %s\n"
                    "source: s\n---\n# Spec record %d: %s\n\n## Statements\n%s"
                    % (n, title, n % 7, DATE, n, title, body))
            self.write("spec/%04d-record-%d.md" % (n, n), text)
            records[n] = rec.parse(text)
            events.append(speclog.record("accept", records[n], text, DATE, "s"))
        self.write("spec/log.jsonl", "".join(speclog.line(e) + "\n" for e in events))
        self.write("SPEC.md", speclog.live_view("---\nformat: spec/1\n---\n",
                                                speclog.fold_events(records, events)))
        cpu = children_cpu()
        p = self.run_tool("render", "--check")
        took = children_cpu() - cpu
        self.assertEqual(p.returncode, 0, p.stdout[:300])
        self.assertLess(took, 2.0)


class TheParserAndTheLog(unittest.TestCase):
    def test_store_callers_can_catch_batch_and_adoption_refusals(self):
        from spec import accept, adopt
        with self.assertRaises(store.Refusal) as repeated:
            accept.Cut(None, [1, 1], [])
        self.assertEqual(repeated.exception.exit, 1)
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(store.Refusal) as missing:
                adopt.read(os.path.join(folder, "missing"))
        self.assertEqual(missing.exception.code, "bad_export")

    TEXT = ("---\nspec: 3\ntitle: T\nstatus: proposed\narea: A\ndate: 2026-12-01\n---\n"
            "# Spec record 3: T\n\n## Statements\n- 3.1 `x` MUST hold.\n")

    def test_the_front_matter_refusals(self):
        for old, new, line in (("---\nspec", "﻿---\nspec", 1),
                               ("area: A\n", "area: A\nowner: b\n", 6),
                               ("area: A\n", "area: A\nadr: 1234567890\n", 6),
                               ("area: A\n", "area: A\nproof: some\n", 6),
                               ("2026-12-01", "2026-02-30", 6),
                               ("spec: 3", "spec: 3" + "0" * 1000000, 2),
                               ("area: A\n", "area: A\narea: B\n", 6)):
            with self.subTest(new=new[:30]):
                start = time.process_time()
                with self.assertRaises(rec.Malformed) as caught:
                    rec.parse(self.TEXT.replace(old, new, 1))
                self.assertEqual(caught.exception.line, line)
                self.assertLess(time.process_time() - start, 1.0)

    def test_a_line_ends_at_newline_alone(self):
        text = self.TEXT.replace("MUST hold.", "MUST hold  here\x85 too.")
        self.assertEqual(rec.parse(text).adds["3.1"], "`x` MUST hold  here\x85 too.")

    def test_the_digest_leaves_the_status_line_out(self):
        self.assertEqual(rec.digest(self.TEXT), rec.digest(rec.with_status(self.TEXT, "rejected")))
        self.assertNotEqual(rec.digest(self.TEXT), rec.digest(self.TEXT.replace("A\n", "B\n")))

    def test_the_writer_escapes_every_line_break(self):
        event = {"source": "a\nb c\x85d\re", "event": "reject", "spec": 1, "date": DATE,
                 "digest": "sha256:x"}
        text = speclog.line(event)
        self.assertEqual(len(text.splitlines()), 1)
        self.assertTrue(text.startswith('{"event":"reject","spec":1,"date"'))
        self.assertEqual(json.loads(text)["source"], event["source"])

    def test_the_reader_refuses_each_unreadable_line(self):
        good = '{"event":"accept","spec":1,"date":"d","digest":"sha256:x","adds":[]}'
        for line, said in (("[1]", "not a JSON object"),
                           ('{"event":"accept","event":"reject"}', "given twice"),
                           ('{"event":"import","spec":1}', "is not one of accept, reject"),
                           (good.replace("sha256:x", "x"), "digest"),
                           (good.replace('"date":"d",', ""), "needs a date"),
                           (good.replace('"spec":1', '"spec":true'), "spec must be"),
                           (good.replace('"spec":1', '"spec":0'), "spec must be"),
                           (good.replace('"d"', '"d\x01"'), "not JSON"),
                           ("{", "not JSON")):
            with self.subTest(line=line):
                with tempfile.TemporaryDirectory() as tmp:
                    path = os.path.join(tmp, "log.jsonl")
                    with open(path, "wb") as fh:
                        fh.write((good + "\n" + line + "\n").encode("utf-8"))
                    with self.assertRaises(speclog.Unreadable) as caught:
                        speclog.read(path)
                    self.assertEqual(caught.exception.line, 2)
                    self.assertIn(said, caught.exception.message)

    def test_resolve_follows_a_rewording_and_drops_a_retirement(self):
        one = rec.parse(self.TEXT.replace("3", "1").replace("- 1.1 `x` MUST hold.\n",
                                                            "- 1.1 `x` MUST hold.\n"
                                                            "- 1.2 `y` MAY hold.\n"))
        two = rec.parse(self.TEXT.replace("3", "2").replace(
            "- 2.1 `x` MUST hold.\n", "- 2.1 `x` MUST hold. (rewords 1.1)\n- retires 1.2\n"))
        events = [speclog.record("accept", one, "a", DATE), speclog.record("accept", two, "b",
                                                                            DATE)]
        state = speclog.fold_events({1: one, 2: two}, events)
        self.assertEqual(speclog.resolve("1.1", state), {"2.1"})
        self.assertEqual(speclog.resolve("1.2", state), set())
        self.assertEqual(speclog.resolve(1, state), {"2.1"})
        self.assertEqual(state.status(1), "superseded")
        with self.assertRaises(TypeError):
            speclog.resolve(True, state)

    def test_the_precision_check(self):
        self.assertEqual(rec.precise('`spoold` MUST serve "MAY" and `MUST`.'), ([], []))
        self.assertEqual(rec.precise("`x` MUST-NOT go.")[0][0][:17], "no RFC 2119 keywo")
        warned = rec.precise("x MUST hold on 2026-01-01. TestThing runs.")[1]
        self.assertEqual(len(warned), 4, warned)


class ThePage(Temp):
    """Section 3 line 6: every whole file of the page passes `render --check`."""

    FILE = re.compile(r"^File `([^`]+)`:\n\n```[a-z]*\n(.*?)^```\n", re.MULTILINE | re.DOTALL)

    def test_the_worked_example_of_the_page_passes(self):
        with open(PAGE, encoding="utf-8") as fh:
            page = fh.read()
        files = self.FILE.findall(page)
        names = [name for name, _ in files]
        for name in ("SPEC.md", "spec/log.jsonl", "spec/0001-diagnostics-go-through-the-admin-"
                     "socket.md", "spec/0002-dumps-are-bounded.md", "spec/0003-dumps-over-tcp.md"):
            self.assertIn(name, names)
        for name, text in files:
            self.write(name, text)
        p = self.run_tool("render", "--check")
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertEqual(dict(files)["SPEC.md"], VIEW_2)


if __name__ == "__main__":
    unittest.main()
