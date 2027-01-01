"""Packet c1-check, the acceptance rows 1 to 6 and review 1's riders: each test names its row
by the word its `-k` selects (discovery, rows, unknown, report, readonly, copies, riders).

The fixtures are temp repos with made-up names. The two tools' commands are stubs on a temp
PATH that print the outputs `tests/fixtures/recorded.json` holds, recorded from real runs of
the installed tools; the five script checkers run for real, from the plugin's own copies. No
test runs an installed tool or reads the real home folder.
"""

import filecmp
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from tests._timing import scaled

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "plugin", "lib")
LAUNCHER = os.path.join(ROOT, "plugin", "bin", "agentik-consult")
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
with open(os.path.join(FIXTURES, "recorded.json"), encoding="utf-8") as fh:
    RECORDED = json.load(fh)
sys.path.insert(0, LIB)
from consult import check, doctor, table  # noqa: E402
from agentik_term import term  # noqa: E402

TOOLS = table.TOOLS
STUB = """#!%s
import json, os, sys, time
spec = json.load(open(os.environ["CONSULT_STUB_SPEC"]))
a = sys.argv[1:]
key = a[0] + ("-lint" if "--lint" in a else "-check" if a[0] == "render" else "")
e = spec.get(key, {})
if e.get("git"):
    import subprocess
    subprocess.run(["git", "ls-files", "-co"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
if e.get("escape") and os.fork() == 0:
    # a grandchild that leaves the process group and holds the pipes past the wall
    os.setsid()
    open(e["escape"], "w").write(str(os.getpid()))
    time.sleep(e["sleep"])
    os._exit(0)
time.sleep(e.get("sleep", 0))
sys.stdout.write(e.get("stdout", ""))
sys.stderr.write(e.get("stderr", ""))
sys.exit(e.get("exit", 0))
"""
CLEAN_SPEC = {
    "render-lint": RECORDED["render-lint clean"], "render-check": RECORDED["render-check clean"],
    "audit": RECORDED["audit clean"], "backlog": RECORDED["backlog clean"],
    "charter": {"exit": 0, "stdout": "", "stderr": ""},
}
HANDOFF = ("# Handoff\n\n<!-- %s: build order -->\n\n## Build order\n\n" % table.LEDGER_FOLDER + "| # | item | level | repo | where | state |\n"
           "|---|---|---|---|---|---|\n| 1 | the widget | S2 | widgets | here | open |\n")
README = ("# widgets\n\nPaints each widget in the colour its order asks for.\n\n"
          "Use it when a widget needs paint.\n\n```\nwidgets paint\nwidgets --help\n```\n\n"
          "Part of [the suite](https://github.com/agentik-dev).\n\n## Install\n\nBy hand.\n")
CHARTER = ("# Sitting 2026-01-02-1: widgets, paint\n\n| item | value |\n|---|---|\n"
           "| goal | paint |\n| budget | 10 |\n| pin | main |\n| window | one |\n"
           "| agents | none |\n\n## Done-ness\n\nnone\n\n## Handover\n\nnone\n\n"
           "## Next act\n\nnone\n")
SKILL = ("---\nname: paint\ndescription: Paint a widget.\nallowed-tools: Bash\n---\n\n"
         "Paint it.\n")
COMMAND = "---\ndescription: Paint a widget.\nallowed-tools: Bash\n---\n\nPaint it.\n"
CLEAN = {
    table.LEDGER: "# Ledger\n", "CLAUDE.md": "# Widgets\n", "HANDOFF.md": HANDOFF,
    "README.md": README, "history/sittings/2026-01-02-1.md": CHARTER,
    "plugin/skills/paint/SKILL.md": SKILL, "plugin/commands/paint.md": COMMAND,
    "widgets.py": "print('paint')\n",
    ".hygiene-allow": ("%s: sibling  # the ledger's name\nHANDOFF.md: sibling  # the marker\n"
                       ".hygiene-allow: sibling  # this file names them\n" % table.LEDGER),
}
# a lan address the hygiene scan finds, made of two parts so this file holds none
ADDRESS = "10.20" + ".30.40"
GIT = ["git", "-c", "user.name=Example", "-c", "user.email=dev",
       "-c", "commit.gpgsign=false"]


def write(top, files):
    for rel, text in files.items():
        path = os.path.join(top, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="consult-c1-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.stubs = os.path.join(self.tmp, "stubs")
        os.makedirs(self.home)
        os.makedirs(self.stubs)
        for name in TOOLS:
            self.stub(name, STUB % sys.executable)
        self.spec_path = os.path.join(self.tmp, "spec.json")
        self.spec(CLEAN_SPEC)
        self.env = {"HOME": self.home, "PATH": self.stubs + ":/usr/bin:/bin", "LANG": "C.UTF-8",
                    "AGENTIK_PYTHON": sys.executable, "CONSULT_STUB_SPEC": self.spec_path,
                    "AGENTIK_HYGIENE_PRIVATE": os.path.join(self.tmp, "private-list")}
        write(self.tmp, {"private-list": "# no row\n"})

    def stub(self, name, text):
        path = os.path.join(self.stubs, name)
        with open(path, "w") as fh:
            fh.write(text)
        os.chmod(path, 0o755)

    def spec(self, spec, **more):
        data = dict(spec, **more)
        with open(self.spec_path, "w") as fh:
            json.dump(data, fh)

    def repo(self, name="widgets", files=None, where=None):
        top = os.path.join(where or self.tmp, name)
        os.makedirs(top)
        subprocess.run(["git", "init", "-q", "-b", "main", top], check=True)
        write(top, CLEAN if files is None else files)
        return top

    def git(self, top, *args):
        subprocess.run(GIT + ["-C", top] + list(args), check=True, stdout=subprocess.DEVNULL)

    def run_tool(self, *argv, exe=LAUNCHER, cwd=None, **more):
        env = dict(self.env, **more)
        return subprocess.run([exe] + list(argv), env=env, cwd=cwd or self.home,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True, timeout=scaled(120))

    def check_json(self, *paths, **more):
        p = self.run_tool("check", "--json", *paths, **more)
        self.assertTrue(p.stdout, p.stderr)
        return p, json.loads(p.stdout)

    def in_process(self, paths, walls):
        out, err = io.StringIO(), io.StringIO()
        t = term.Term(out=out, err=err, env=self.env)
        code = check.run_check(t, paths, True, self.env, walls)
        t.flush()
        return code, json.loads(out.getvalue())


def rows_of(got, checker):
    return [r for r in got["checks"] if r["checker"] == checker]


class Discovery(Base):
    def test_discovery_sorts_each_file_to_its_kind(self):
        files = dict(CLEAN)
        files.update({"sub/CLAUDE.local.md": "x\n", "AGENTS.md": "x\n",
                      ".claude/rules/style.md": "x\n", table.LEDGER_FOLDER + "/log.jsonl": "{}\n",
                      "OPEN-QUESTIONS.md": "x\n", "NICE_TO_HAVE.md": "x\n",
                      "design/packets/p1.md": "x\n", "design/notes.md": "x\n", "DESIGN.md": "x\n",
                      "plugin/agents/helper.md": "x\n"})
        top = self.repo(files=files)
        _, got = self.check_json(top)
        kinds = {f["file"]: f["kind"] for f in got["files"]}
        self.assertEqual(kinds, {
            "CLAUDE.md": "claude-md", "sub/CLAUDE.local.md": "claude-md", "AGENTS.md": "agents-md",
            ".claude/rules/style.md": "rule", table.LEDGER: "ledger",
            table.LEDGER_FOLDER + "/log.jsonl": "ledger", "OPEN-QUESTIONS.md": "ledger",
            "HANDOFF.md": "backlog", "NICE_TO_HAVE.md": "backlog",
            "history/sittings/2026-01-02-1.md": "charter", "design/packets/p1.md": "packet",
            "design/notes.md": "design", "DESIGN.md": "design",
            "plugin/skills/paint/SKILL.md": "skill", "plugin/agents/helper.md": "agent",
            "plugin/commands/paint.md": "command", "README.md": "readme", "widgets.py": None,
            ".hygiene-allow": None})
        by_file = {f["file"]: f["checkers"] for f in got["files"]}
        self.assertEqual(by_file["widgets.py"], ["hygiene"])
        self.assertIn("readme-top", by_file["README.md"])
        self.assertIn("render-lint", by_file[table.LEDGER])

    def test_discovery_reads_a_records_folder_that_is_out(self):
        holder = os.path.join(self.tmp, "holder")
        os.makedirs(holder)
        subprocess.run(["git", "init", "-q", "-b", "main", holder], check=True)
        files = dict(CLEAN)
        del files["HANDOFF.md"]
        files[".hygiene-allow"] = "records: out\n"
        top = self.repo(files=files)
        self.git(top, "add", ".hygiene-allow")
        self.git(top, "commit", "-q", "-m", "declare")
        records = os.path.join(holder, "widgets")
        write(records, {"HANDOFF.md": HANDOFF})
        self.git(top, "config", "--local", "agentik.records", records)
        _, got = self.check_json(top)
        shown = [f for f in got["files"] if f["file"].endswith("HANDOFF.md")]
        self.assertEqual([(f["file"], f["kind"]) for f in shown],
                         [(os.path.join(records, "HANDOFF.md"), "backlog")])
        self.assertNotIn("hygiene", shown[0]["checkers"])
        doclint = [r["file"] for r in rows_of(got, "doclint")]
        self.assertEqual(doclint, [".", records])

    def test_discovery_a_linked_worktree_answers_its_own_top(self):
        top = self.repo()
        self.git(top, "add", ".")
        self.git(top, "commit", "-q", "-m", "one")
        linked = os.path.join(self.tmp, "linked")
        self.git(top, "worktree", "add", "-q", linked, "-b", "side")
        _, got = self.check_json(os.path.join(linked, "plugin"))
        self.assertEqual(set(r["repo"] for r in got["checks"]), {linked})

    def test_discovery_a_folder_of_two_checkouts_answers_both_once(self):
        shelf = os.path.join(self.tmp, "shelf")
        os.makedirs(shelf)
        b = self.repo("bravo", where=shelf)
        a = self.repo("alpha", where=shelf)
        os.makedirs(os.path.join(shelf, "loose"))
        _, got = self.check_json(shelf, a)
        repos = []
        for r in got["checks"]:
            if r["repo"] not in repos:
                repos.append(r["repo"])
        self.assertEqual(repos, [a, b])

    def test_discovery_a_repo_named_by_three_spellings_is_read_once(self):
        top = self.repo()
        link = os.path.join(self.tmp, "widgets-link")
        os.symlink(top, link)
        _, once = self.check_json(top)
        _, got = self.check_json(".", top, link, cwd=top)
        self.assertEqual(got["checks"], once["checks"])
        self.assertEqual(got["files"], once["files"])
        text = self.run_tool("check", ".", top, link, cwd=top)
        self.assertEqual(text.stdout.splitlines(), self.run_tool("check", top).stdout.splitlines())

    def test_discovery_a_path_outside_any_repo_exits_2(self):
        loose = os.path.join(self.tmp, "loose.txt")
        write(self.tmp, {"loose.txt": "x\n"})
        for path in (loose, os.path.join(self.tmp, "absent")):
            p = self.run_tool("check", path)
            self.assertEqual((p.returncode, p.stdout), (2, ""), path)
            self.assertEqual(len(p.stderr.splitlines()), 1, p.stderr)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads a mode 000 folder")
    def test_discovery_a_folder_that_cannot_be_listed_exits_2(self):
        locked = os.path.join(self.tmp, "locked")
        os.makedirs(os.path.join(locked, "inside"))
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o755)
        for path in (locked, os.path.join(locked, "inside")):
            p = self.run_tool("check", path)
            self.assertEqual((p.returncode, p.stdout), (2, ""), p.stderr)
            self.assertEqual(len(p.stderr.splitlines()), 1, p.stderr)


class Rows(Base):
    """Each checker's finding gives a fail row holding the checker's own line."""

    def test_rows_clean_fixture_is_one_ok_row_a_checker(self):
        top = self.repo()
        p, got = self.check_json(top)
        ids = [r["checker"] for r in got["checks"]]
        self.assertEqual(ids, ["render-lint", "render-check", "audit", "backlog-check",
                               "recordlint", "doclint", "charter-check", "description-bytes",
                               "readme-top", "hygiene"], got["checks"])
        self.assertEqual(set(r["status"] for r in got["checks"]), {"ok"}, got["checks"])
        self.assertEqual(p.returncode, 0)

    def finding(self, checker, spec=None, files=None):
        self.spec(CLEAN_SPEC, **(spec or {}))
        merged = dict(CLEAN)
        merged.update(files or {})
        self.made = getattr(self, "made", 0) + 1
        top = self.repo("widgets%d" % self.made, files=merged)
        p, got = self.check_json(top)
        self.assertEqual(p.returncode, 1, got["checks"])
        return rows_of(got, checker)

    def lines_of(self, rec, stream="stdout"):
        return [ln for ln in rec[stream].splitlines() if ln.strip()]

    def test_rows_render_lint_lines_and_the_over_line(self):
        rec = RECORDED["render-lint lint"]
        rows = self.finding("render-lint", {"render-lint": rec})
        self.assertEqual([r["line"] for r in rows if r["status"] == "fail"], self.lines_of(rec))
        rec = RECORDED["render-lint over"]
        rows = self.finding("render-lint", {"render-lint": rec})
        self.assertEqual([r["detail"] for r in rows], [self.lines_of(rec)[1]])

    def test_rows_render_check_stale_is_one_row(self):
        rows = self.finding("render-check", {"render-check": RECORDED["render-check stale"]})
        self.assertEqual(len(rows), 1, rows)
        self.assertEqual(rows[0]["status"], "fail")
        self.assertTrue(rows[0]["detail"].startswith("--- CLAUDE.md"), rows[0])

    def test_rows_audit_marks_are_notes_and_exit_0(self):
        self.spec(CLEAN_SPEC, audit=RECORDED["audit marks"])
        top = self.repo()
        p, got = self.check_json(top)
        rows = rows_of(got, "audit")
        self.assertEqual([r["status"] for r in rows], ["note", "note"])
        self.assertEqual([r["detail"][-len("nothing in the tree cites it"):] for r in rows][1:],
                         ["nothing in the tree cites it"])
        self.assertEqual(p.returncode, 0)

    def test_rows_backlog_red_row(self):
        rows = self.finding("backlog-check", {"backlog": RECORDED["backlog red"]})
        self.assertEqual([r["status"] for r in rows], ["fail"])
        self.assertIn("waiting: row 9", rows[0]["detail"])

    def test_rows_recordlint_exit_2_is_a_finding(self):
        bad = HANDOFF + "| 1 | again | S9 | widgets | here | open |\n"
        rows = self.finding("recordlint", files={"HANDOFF.md": bad})
        self.assertTrue(rows and all(r["status"] == "fail" for r in rows), rows)
        self.assertTrue(all(re.match(r"^\S+:\d+: \S+: ", r["line"]) for r in rows), rows)

    def test_rows_doclint_exit_2_is_a_finding(self):
        rows = self.finding("doclint", files={"history/sittings/2026-01-01-1.md": "# no\n"})
        self.assertTrue(rows and all(r["status"] == "fail" for r in rows), rows)
        self.assertTrue(all("history/sittings/2026-01-01-1.md" in r["line"] for r in rows))

    def test_rows_charter_stderr_lines_are_read(self):
        rec = RECORDED["charter refused"]
        rows = self.finding("charter-check", {"charter": rec})
        refused = [ln for ln in self.lines_of(rec, "stderr") if ": refused: " in ln]
        self.assertEqual([r["line"] for r in rows if r["status"] == "fail"], refused)
        self.assertEqual([r["status"] for r in rows if r["status"] != "fail"], ["warn"])
        rows = self.finding("charter-check", {"charter": RECORDED["charter unreadable"]})
        self.assertEqual([r["status"] for r in rows], ["fail"])

    def test_rows_description_bytes_and_readme_top(self):
        rows = self.finding("description-bytes",
                            files={"plugin/commands/paint.md": "---\nallowed-tools: Bash\n---\n"})
        self.assertEqual([r["status"] for r in rows], ["fail"])
        self.assertIn("no description", rows[0]["detail"])
        rows = self.finding("readme-top", files={"README.md": "# widgets\n"})
        self.assertTrue(rows and all(r["detail"].startswith("README.md: top: ") for r in rows))

    def test_rows_hygiene_a_file_a_row_and_no_matched_line(self):
        rows = self.finding("hygiene", files={"notes.txt": "the host is %s\n" % ADDRESS})
        fails = [r for r in rows if r["status"] == "fail"]
        self.assertEqual(len(fails), 1, rows)
        self.assertIn("notes.txt", fails[0]["detail"])
        self.assertNotIn(ADDRESS, json.dumps(rows))

    def test_rows_an_unrecognised_line_on_a_finding_exit_is_a_fail(self):
        odd = {"exit": 1, "stdout": "something the table does not know\n", "stderr": ""}
        rows = self.finding("render-lint", {"render-lint": odd})
        self.assertEqual([(r["status"], r["line"]) for r in rows],
                         [("fail", "something the table does not know")])

    def test_rows_an_unrecognised_line_is_never_dropped_by_any_entry(self):
        # R5: a line the entry does not know is a fail on a finding exit, a warn on a passing one
        odd = "an odd line"
        fail, warn = [("fail", odd, odd)], [("warn", odd, odd)]
        empty = {"audit": "{}", "backlog-check": '{"rows": []}', "hygiene": '{"files": []}',
                 "requirements-lint": '{"findings": []}'}  # c9-spec-kinds R3
        # cn1-consult-inprocess-m2 R1: recordlint, doclint and readme-top give their verdicts as
        # data and parse no line; description-bytes' stdout is its main's own lines alone
        stderr_only = ("description-bytes",)
        for c in table.TABLE:
            if c.parse is None:
                continue
            for finding, want in ((True, fail), (False, warn)):
                if finding and not c.finding:
                    continue
                code = (c.finding if finding else c.ok)[0]
                if c.id in stderr_only:
                    got = c.parse(None, code, "total 1 of 2 B\n", odd + "\n", finding)
                elif c.id in empty:
                    got = c.parse(None, code, empty[c.id], odd + "\n", finding)
                else:
                    got = c.parse(None, code, odd + "\n", "", finding)
                    got += c.parse(None, code, "", odd + "\n", finding)
                    want = want * 2
                self.assertEqual(got, want, (c.id, code))

    def test_rows_recordlint_and_doclint_exit_1_is_unknown(self):
        self.spec(CLEAN_SPEC)
        top = self.repo()
        run = table.Run("recordlint", ["recordlint", "--bogus"], ".", [], script="recordlint")
        checker = [c for c in table.TABLE if c.id == "recordlint"][0]
        from consult import discover
        rows, _ = check.one_run(discover.Repo(top, self.env), checker, run, self.env, {})
        self.assertEqual([r["status"] for r in rows], ["unknown"])
        run = table.Run("doclint", ["doclint", "--bogus"], ".", [], script="doclint")
        checker = [c for c in table.TABLE if c.id == "doclint"][0]
        rows, _ = check.one_run(discover.Repo(top, self.env), checker, run, self.env, {})
        self.assertEqual([r["status"] for r in rows], ["unknown"])


class Unknown(Base):
    def test_unknown_absent_tool_rows_carry_the_remedy_and_exit_3(self):
        os.remove(os.path.join(self.stubs, table.LEDGER_TOOL))
        top = self.repo()
        p, got = self.check_json(top)
        rows = [r for r in got["checks"] if r["status"] == "unknown"]
        self.assertEqual([r["checker"] for r in rows],
                         ["render-lint", "render-check", "audit", "backlog-check"])
        self.assertTrue(all(r["remedy"] == table.REMEDY[table.LEDGER_TOOL] for r in rows))
        self.assertEqual(p.returncode, 3)
        self.assertEqual(self.run_tool("check", top).returncode, 3)

    def test_unknown_exit_7_broken_json_and_a_wall(self):
        self.spec(CLEAN_SPEC, **{"render-lint": {"exit": 7}, "audit": {"stdout": "{not json"},
                                 "render-check": {"sleep": 5}})
        top = self.repo()
        start = time.monotonic()
        code, got = self.in_process([top], {"render-check": 1})
        self.assertLess(time.monotonic() - start, 30)
        status = {r["checker"]: r["status"] for r in got["checks"]}
        self.assertEqual((status["render-lint"], status["audit"], status["render-check"]),
                         ("unknown", "unknown", "unknown"))
        self.assertEqual(code, 3)

    def test_unknown_a_tool_found_inside_the_repo_under_review_is_not_run(self):
        # an empty or relative PATH entry, read from the repo's top, finds the repo's own file
        marker = os.path.join(self.tmp, "repo-tool-ran")
        files = dict(CLEAN)
        files[table.LEDGER_TOOL] = "#!/bin/sh\ntouch %s\nexit 0\n" % marker
        files[".hygiene-allow"] += "%s: sibling  # the tool's name\n" % table.LEDGER_TOOL
        top = self.repo(files=files)
        os.chmod(os.path.join(top, table.LEDGER_TOOL), 0o755)
        for path in (".:" + self.env["PATH"], ":" + self.env["PATH"]):
            p = self.run_tool("check", "--json", ".", cwd=top, PATH=path)
            got = json.loads(p.stdout)
            rows = [r for r in got["checks"] if r["status"] == "unknown"]
            self.assertEqual([r["checker"] for r in rows],
                             ["render-lint", "render-check", "audit", "backlog-check"], path)
            self.assertTrue(all("inside the repo under review" in r["detail"] for r in rows),
                            rows)
            # installing alone does not change which command is first on PATH, so the remedy
            # puts an installed one ahead of the repo's folder and names the install line only
            # as the way to get one
            ahead = ("put an installed %s ahead of the repo's folder on PATH; to get one: %s"
                     % (table.LEDGER_TOOL, table.REMEDY[table.LEDGER_TOOL]))
            self.assertEqual(set(r["remedy"] for r in rows), {ahead}, path)
            self.assertFalse(os.path.exists(marker), path)
            self.assertEqual(p.returncode, 3, [r for r in got["checks"] if r["status"] == "fail"])
        # the other tool, from the stubs' folder, runs by its absolute path
        session = rows_of(got, "charter-check")
        self.assertEqual(session[0]["command"][0], os.path.join(self.stubs, table.SESSION))

    def repo_with_its_own_tool(self, marker, name="widgets"):
        """A repo whose `bin/` holds a ledger tool that writes `marker` when it runs."""
        rel = "bin/" + table.LEDGER_TOOL
        files = dict(CLEAN)
        files[rel] = "#!/bin/sh\ntouch %s\nexit 0\n" % marker
        files[".hygiene-allow"] += "%s: sibling  # the tool's name\n" % rel
        top = self.repo(name=name, files=files)
        os.chmod(os.path.join(top, rel), 0o755)
        return top

    def test_unknown_a_path_entry_in_another_letter_case_is_inside_the_repo(self):
        probe = os.path.join(self.tmp, "case-probe")
        write(self.tmp, {"case-probe": ""})
        other = os.path.join(self.tmp, "CASE-PROBE")
        if not (os.path.exists(other) and os.path.samefile(probe, other)):
            self.skipTest("the temp folder's volume tells letter case apart")
        marker = os.path.join(self.tmp, "repo-tool-ran")
        top = self.repo_with_its_own_tool(marker)
        cases = [(os.path.join(self.tmp, "WIDGETS", "bin"), named)
                 for named in (top, os.path.join(self.tmp, "WIDGETS"))]
        # another mount path of the same volume, where the system has one (a firmlink)
        mount = "/System/Volumes/Data" + top
        if os.path.isdir(mount) and os.path.samefile(mount, top):
            cases.append((os.path.join(mount, "bin"), top))
        for entry, named in cases:
            p = self.run_tool("check", "--json", named, PATH=entry + ":" + self.env["PATH"])
            got = json.loads(p.stdout)
            rows = [r for r in got["checks"] if r["status"] == "unknown"]
            self.assertEqual([r["checker"] for r in rows],
                             ["render-lint", "render-check", "audit", "backlog-check"], named)
            self.assertTrue(all("inside the repo under review" in r["detail"] for r in rows),
                            rows)
            self.assertFalse(os.path.exists(marker), named)
            self.assertEqual(p.returncode, 3, named)

    def test_unknown_a_relative_path_entry_answers_from_checks_own_folder(self):
        # `bin` holds a different file in check's folder and in the repo's top: the one found
        # from check's folder runs, by its absolute path, and the repo's never does
        marker = os.path.join(self.tmp, "repo-tool-ran")
        top = self.repo_with_its_own_tool(marker)
        caller = os.path.join(self.tmp, "caller")
        os.makedirs(os.path.join(caller, "bin"))
        shutil.copy(os.path.join(self.stubs, table.LEDGER_TOOL), os.path.join(caller, "bin"))
        p = self.run_tool("check", "--json", top, cwd=caller, PATH="bin:" + self.env["PATH"])
        got = json.loads(p.stdout)
        self.assertFalse(os.path.exists(marker))
        lint = rows_of(got, "render-lint")
        self.assertEqual([r["status"] for r in lint], ["ok"], lint)
        self.assertEqual(lint[0]["command"][0], os.path.join(caller, "bin", table.LEDGER_TOOL))
        self.assertEqual(p.returncode, 0, [r for r in got["checks"] if r["status"] != "ok"])

    def test_unknown_a_child_that_leaves_its_group_holds_check_a_bounded_time(self):
        pid_file = os.path.join(self.tmp, "escaped.pid")

        def reap():
            try:
                with open(pid_file) as fh:
                    os.kill(int(fh.read()), signal.SIGKILL)
            except (OSError, ValueError):
                pass
        self.addCleanup(reap)
        self.spec(CLEAN_SPEC, **{"render-lint": {"escape": pid_file, "sleep": scaled(scaled(30))}})
        top = self.repo()
        start = time.monotonic()
        code, got = self.in_process([top], {"render-lint": 1})
        # the wall of 1 s and the bound on the pipes' read, with a generous margin; the
        # grandchild holds the pipes for at least twice the margin
        self.assertLess(time.monotonic() - start, scaled(15))
        self.assertEqual([r["status"] for r in rows_of(got, "render-lint")], ["unknown"])
        self.assertEqual(code, 3)

    def test_unknown_a_fail_beside_an_unknown_exits_1(self):
        self.spec(CLEAN_SPEC, **{"render-lint": {"exit": 7},
                                 "backlog": RECORDED["backlog red"]})
        p, got = self.check_json(self.repo())
        self.assertEqual(sorted(set(r["status"] for r in got["checks"])), ["fail", "ok", "unknown"])
        self.assertEqual(p.returncode, 1)


class Report(Base):
    def test_report_clean_is_one_line_and_exit_0(self):
        top = self.repo()
        p = self.run_tool("check", top)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(len(p.stdout.splitlines()), 1, p.stdout)
        self.assertTrue(p.stdout.startswith(top + ": "), p.stdout)
        self.assertIn("10 checkers run", p.stdout)

    def test_report_json_carries_the_keys_and_the_same_rows_and_exit(self):
        self.spec(CLEAN_SPEC, backlog=RECORDED["backlog red"])
        top = self.repo()
        p, got = self.check_json(top)
        self.assertEqual((got["schema"], got["ok"], got["tool"]), ("agentik.doctor/1", True, "consult"))
        keys = {"name", "status", "detail", "remedy", "repo", "kind", "checker", "file", "line",
                "command"}
        self.assertTrue(all(set(r) == keys for r in got["checks"]))
        self.assertIn("files", got)
        text = self.run_tool("check", top)
        self.assertEqual(text.returncode, p.returncode)
        for r in got["checks"]:
            if r["status"] != "ok":
                self.assertIn(r["name"], text.stdout)

    def test_report_agents_md_gives_no_note_and_exit_0(self):
        # packet c2-gaps R5: check's own rules read an AGENTS.md, so c1's note row is gone
        files = dict(CLEAN)
        files["AGENTS.md"] = "# Agents\n"
        top = self.repo(files=files)
        p, got = self.check_json(top)
        self.assertEqual([r for r in got["checks"] if r["status"] == "note"], [])
        self.assertEqual(p.returncode, 0)


class Readonly(Base):
    def snapshot(self, top):
        # every file and folder of the tree, .git whole included: a lock, an index extension or
        # a FETCH_HEAD written under .git shows as a change
        seen = {}
        for base, dirs, names in os.walk(top):
            for name in dirs:
                path = os.path.join(base, name)
                seen[path] = ("folder", os.lstat(path).st_mtime_ns)
            for name in names:
                path = os.path.join(base, name)
                st = os.lstat(path)
                with open(path, "rb") as fh:
                    seen[path] = (fh.read(), st.st_mtime_ns)
        return seen

    def test_readonly_a_finding_for_each_checker_changes_no_byte(self):
        self.spec(CLEAN_SPEC, **{"render-lint": RECORDED["render-lint lint"],
                                 "render-check": RECORDED["render-check stale"],
                                 "audit": RECORDED["audit marks"],
                                 "backlog": RECORDED["backlog red"],
                                 "charter": RECORDED["charter refused"]})
        files = dict(CLEAN)
        files.update({"README.md": "# widgets\n", "notes.txt": "host %s\n" % ADDRESS,
                      "HANDOFF.md": HANDOFF + "| 1 | again | S9 | widgets | here | open |\n",
                      "plugin/commands/paint.md": "---\nallowed-tools: Bash\n---\n",
                      "history/sittings/2026-01-01-1.md": "# no\n"})
        top = self.repo(files=files)
        self.git(top, "add", "README.md")
        before = self.snapshot(top)
        p, got = self.check_json(top)
        self.assertEqual(p.returncode, 1)
        failed = set(r["checker"] for r in got["checks"] if r["status"] == "fail")
        self.assertEqual(failed, {"render-lint", "render-check", "backlog-check", "recordlint",
                                  "doclint", "charter-check", "description-bytes", "readme-top",
                                  "hygiene"})
        self.assertEqual(self.snapshot(top), before)

    def test_readonly_the_repos_fsmonitor_command_never_runs(self):
        # the repo's core.fsmonitor names a script of its own: no git call of this tool, of the
        # five script copies or of the two tools (stubs that run git ls-files) may start it
        marker = os.path.join(self.tmp, "fsmonitor-ran")
        files = dict(CLEAN)
        files["tools/fsmon"] = "#!/bin/sh\ntouch %s\nexit 0\n" % marker
        top = self.repo(files=files)
        os.chmod(os.path.join(top, "tools", "fsmon"), 0o755)
        self.git(top, "add", "README.md")
        self.git(top, "config", "core.fsmonitor", os.path.join(top, "tools", "fsmon"))
        # the fixture holds: a plain read starts the program
        subprocess.run(["git", "-C", top, "ls-files", "-co"], env=self.env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.assertTrue(os.path.exists(marker))
        os.remove(marker)
        self.spec({k: dict(v, git=True) for k, v in CLEAN_SPEC.items()})
        p, got = self.check_json(top)
        self.assertEqual(len(rows_of(got, "hygiene")), 1, got["checks"])
        self.assertFalse(os.path.exists(marker), "the repo's fsmonitor command ran")

    def test_readonly_a_temp_home_gains_no_file_outside_the_cache(self):
        top = self.repo()
        self.run_tool("check", top)
        new = []
        for base, _, names in os.walk(self.home):
            new += [os.path.relpath(os.path.join(base, n), self.home) for n in names]
        self.assertEqual([f for f in new if not f.startswith(".cache/agentik/")], [])


class Copies(Base):
    def test_copies_equal_their_scripts(self):
        folder = os.path.join(LIB, "consult", "checkers")
        self.assertEqual(sorted(os.listdir(folder)), sorted(
            ["hygiene", "recordlint", "readme-top", "plugin-description-bytes", "doclint"]))
        for name in os.listdir(folder):
            self.assertTrue(filecmp.cmp(os.path.join(folder, name),
                                        os.path.join(ROOT, "scripts", name), shallow=False), name)

    def test_copies_no_ceiling_figure_of_another_tool_in_the_code(self):
        figures = re.compile(r"\b(3,?072|1,?024|4,?096|9,?216|6,?144|8,?192|24,?576)\b")
        folder = os.path.join(LIB, "consult")
        for name in os.listdir(folder):
            if name.endswith(".py"):
                with open(os.path.join(folder, name), encoding="utf-8") as fh:
                    self.assertIsNone(figures.search(fh.read()), name)

    def test_copies_check_runs_from_the_placed_command(self):
        prefix = os.path.join(self.tmp, "pfx")
        p = self.run_tool("install-cli", "--prefix", prefix)
        self.assertEqual(p.returncode, 0, p.stderr)
        placed = os.path.join(prefix, "bin", "agentik-consult")
        top = self.repo()
        p = self.run_tool("check", top, exe=placed)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


class Plug(Base):
    """R8: describe names the two tools as optional programs; doctor has a row for each."""

    def test_plug_describe_lists_check_and_the_two_tools(self):
        got = json.loads(self.run_tool("describe", "--json").stdout)
        self.assertEqual(got["verbs"][0]["name"], "check")
        self.assertEqual([(n["name"], n["kind"], n["optional"]) for n in got["needs"]],
                         [(name, "program", True) for name in TOOLS])

    def test_plug_doctor_rows_for_the_tools(self):
        rows = {name: (status, remedy) for name, status, _, remedy in doctor.run_checks(self.env)}
        self.assertEqual([rows[name][0] for name in TOOLS], ["ok"] * len(TOOLS))
        os.remove(os.path.join(self.stubs, table.SESSION))
        rows = {name: (status, remedy) for name, status, _, remedy in doctor.run_checks(self.env)}
        self.assertEqual(rows[table.SESSION], ("warn", table.REMEDY[table.SESSION]))


AUDIT = r"""
import os, sys
root = sys.argv[1]
def hook(event, args):
    if event in ("subprocess.Popen", "os.exec", "os.fork", "os.forkpty", "os.posix_spawn",
                 "os.spawn", "os.system", "socket.__new__", "socket.connect"):
        raise SystemExit("started: " + event)
    if event == "open" and len(args) > 1 and isinstance(args[0], str):
        mode = args[1] if isinstance(args[1], str) else ""
        flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0
        writes = any(c in mode for c in "wax+") or flags & (os.O_WRONLY | os.O_RDWR)
        if writes and os.path.realpath(args[0]).startswith(root):
            raise SystemExit("wrote: " + args[0])
sys.addaudithook(hook)
from consult import cli
sys.exit(cli.main(["describe", "--json"]))
"""


class Riders(Base):
    def test_riders_describe_starts_no_process_and_writes_nothing_beside_the_code(self):
        p = subprocess.run([sys.executable, "-B", "-c", AUDIT, ROOT], env=dict(
            self.env, PYTHONPATH=LIB), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, universal_newlines=True, timeout=scaled(30))
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertEqual(json.loads(p.stdout)["schema"], "agentik.describe/1")

    def test_riders_a_claude_past_the_timeout_gives_unknown_rows(self):
        self.stub("claude", "#!/bin/sh\nsleep 5\n")
        was = doctor.TIMEOUT
        doctor.TIMEOUT = 1
        self.addCleanup(setattr, doctor, "TIMEOUT", was)
        rows = {name: status for name, status, _, _ in doctor.run_checks(self.env)}
        self.assertEqual((rows["marketplace"], rows["plugin"]), ("unknown", "unknown"))

    def test_riders_an_unread_version_is_unknown(self):
        for body in ("exit 1", "exit 0"):
            self.stub("agentik-consult", "#!/bin/sh\n%s\n" % body)
            status = doctor.check_tool(self.env)[0]
            self.assertEqual(status, "unknown", body)

    def test_riders_version_verb_prints_what_the_option_prints(self):
        a, b = self.run_tool("version"), self.run_tool("--version")
        self.assertEqual((a.returncode, a.stdout, a.stderr), (0, b.stdout, ""))
        self.assertEqual(self.run_tool("version", "x").returncode, 2)
        self.assertIn("version", self.run_tool("--help").stdout)


if __name__ == "__main__":
    unittest.main()
