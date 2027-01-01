"""Row cn1-check-doctor: the wish-list rows n1, n2, n3, n6, n7, n8, n11 and n12; each test
names its row. The fixtures are c0's and c1's: temp homes, stubs on a temp PATH, made-up names."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

from tests import test_c0_skeleton as c0
from tests import test_c1_check as c1
from tests import test_c2_gaps as c2
from consult import discover  # noqa: E402  (test_c1_check puts plugin/lib on sys.path)
from tests._timing import scaled  # noqa: E402


class N3Plugin(c0.Home):
    def test_n3_the_plugin_row_says_the_marketplace_lists_it(self):
        p = self.run_tool("doctor", "--json", STUB_PLUGINS="[]")
        row = {c["name"]: c for c in json.loads(p.stdout)["checks"]}["plugin"]
        self.assertEqual((row["status"], row["detail"]), (
            "warn", "consult@agentik not installed; the agentik marketplace lists it "
            "(claude plugin install consult@agentik)"))


class N2Tool(c0.Home):
    def placed(self):
        prefix = os.path.join(self.tmp, "pfx")
        p = self.run_tool("install-cli", "--prefix", prefix)
        self.assertEqual(p.returncode, 0, p.stderr)
        share = os.path.join(prefix, "share", "agentik-consult")
        trees = [d for d in os.listdir(share) if not d.startswith(".")]
        self.assertEqual(len(trees), 1, trees)
        return os.path.join(prefix, "bin"), os.path.join(share, trees[0])

    def tool_row(self, bin_):
        p = self.run_tool("doctor", "--json", PATH=self.stubs + ":" + bin_ + ":/usr/bin:/bin")
        return {c["name"]: c for c in json.loads(p.stdout)["checks"]}["tool"]

    def test_n2_the_same_code_at_this_version_is_ok(self):
        bin_, _ = self.placed()
        row = self.tool_row(bin_)
        self.assertEqual(row["status"], "ok", row)

    def test_n2_a_stale_tree_at_the_same_version_is_a_warn(self):
        bin_, tree = self.placed()
        with open(os.path.join(tree, "consult", "table.py"), "a") as fh:
            fh.write("# an older line\n")
        row = self.tool_row(bin_)
        self.assertEqual((row["status"], row["remedy"]), ("warn", "/consult:install-cli"), row)
        self.assertIn("same version %s" % c0.VERSION, row["detail"])
        self.assertIn(tree, row["detail"])

    def test_n2_a_folder_of_the_tree_that_cannot_be_listed_is_unknown(self):
        """review 1 B2: a folder the walk cannot list was never compared, as an unreadable
        file was not: unknown, never a warn that its files differ."""
        bin_, tree = self.placed()
        folder = os.path.join(tree, "consult", "rubrics")
        os.chmod(folder, 0)
        self.addCleanup(os.chmod, folder, 0o755)
        row = self.tool_row(bin_)
        self.assertEqual(row["status"], "unknown", row)
        self.assertIn("could not be compared", row["detail"])


class N6Arguments(c1.Base):
    def test_n6_check_double_dash_names_a_path_that_starts_with_a_dash(self):
        top = self.repo(name="-x")
        p = self.run_tool("check", "--json", "--", "-x", cwd=self.tmp)
        self.assertNotEqual(p.returncode, 2, p.stderr)
        got = json.loads(p.stdout)
        self.assertEqual({r["repo"] for r in got["checks"]}, {top})
        # after `--` every word is a path: `--json` there names a folder that is in no repo
        p = self.run_tool("check", "--", "-x", "--json", cwd=self.tmp)
        self.assertEqual(p.returncode, 2)
        self.assertIn("--json is in no git repository", p.stderr)

    def test_review_takes_a_dash_prefixed_path_after_the_separator(self):
        top = self.repo(name="-x")
        p = self.run_tool("review", "--dry-run", "--json", "--", "-x/CLAUDE.md", cwd=self.tmp)
        self.assertEqual(p.returncode, 0, p.stderr)
        [row] = json.loads(p.stdout)["files"]
        self.assertEqual((row["repo"], row["file"]), (top, "CLAUDE.md"))

    def test_help_after_the_separator_is_a_path(self):
        top = self.repo(name="--help")
        for args in (("check",), ("review", "--dry-run")):
            p = self.run_tool(*args, "--json", "--", "--help", cwd=self.tmp)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual({r["repo"] for r in json.loads(p.stdout)["files"]}, {top})


class N7Mutations(c1.Base):
    """n7: one test for each of review 1's mutations that left the suite green."""

    def test_n7_a_child_runs_in_a_session_of_its_own(self):
        code, out, _ = c1.check.bounded(
            [sys.executable, "-c", "import os; print(os.getsid(0), os.getpid())"],
            self.tmp, c1.check.child_env(self.env), 30)
        sid, pid = out.split()
        self.assertEqual((code, sid), (0, pid))

    def test_n7_a_child_gets_git_optional_locks_off(self):
        self.assertEqual(c1.check.child_env(self.env).get("GIT_OPTIONAL_LOCKS"), "0")

    def test_n7_a_child_gets_pythondontwritebytecode(self):
        self.assertEqual(c1.check.child_env(self.env).get("PYTHONDONTWRITEBYTECODE"), "1")

    def test_n7_a_script_checker_runs_under_dash_b(self):
        # cn1-consult-inprocess-m2 R1: a script checker runs in this process, compiled in
        # memory; its row's command is its own argv, and no bytecode is written beside it
        top = self.repo()
        _, got = self.in_process([top], {})
        scripts = [r for r in got["checks"] if r["checker"] in ("doclint", "hygiene")]
        self.assertTrue(scripts, got["checks"])
        for r in scripts:
            self.assertEqual(r["command"][0], r["checker"], r)
        folder = os.path.join(c1.LIB, "consult", "checkers")
        self.assertEqual(sorted(os.listdir(folder)), sorted(
            ["hygiene", "recordlint", "readme-top", "plugin-description-bytes", "doclint"]))


class N8Machine(c1.Base):
    def test_n8_the_edit_gates_warning_shows_once_a_run_apart_from_the_repos(self):
        warned = c1.RECORDED["render-lint warning"]
        self.spec(c1.CLEAN_SPEC, **{"render-lint": warned, "render-check": dict(
            c1.CLEAN_SPEC["render-check"], stderr=warned["stderr"])})
        tops = [self.repo(name=n) for n in ("widgets", "gadgets")]
        line = warned["stderr"].strip()
        _, got = self.in_process(tops, {})
        rows = [r for r in got["checks"] if r["detail"] == line]
        self.assertEqual([(r["name"], r["status"], r["repo"]) for r in rows],
                         [("machine", "warn", None)])
        p = self.run_tool("check", *tops)
        self.assertEqual(p.stdout.count(line), 1, p.stdout)
        self.assertLess(p.stdout.index(line), p.stdout.index(tops[0]))

    def test_n8_check_repo_keeps_the_edit_gates_line_a_warn_for_review_and_ledger(self):
        """review 1 B3: only `check`'s run shows the machine-level line; the rows `review` and
        `ledger` take from check_repo keep the status warn, and their prompt line with it."""
        from consult import review
        warned = c1.RECORDED["render-lint warning"]
        self.spec(c1.CLEAN_SPEC, **{"render-lint": warned, "render-check": dict(
            c1.CLEAN_SPEC["render-check"], stderr=warned["stderr"])})
        tops = [self.repo(name=n) for n in ("widgets", "gadgets")]
        line = warned["stderr"].strip()
        rows = [r for r in c1.check.check_repo(tops[0], self.env, {}, tops)[0]
                if r["detail"] == line]
        self.assertEqual([r["status"] for r in rows], ["warn", "warn"], rows)
        for r in rows:
            self.assertEqual(review.row_line(r), "- warn, %s: %s" % (r["checker"], line))


class N11Spaced(c1.Base):
    def test_n11_the_spaced_form_with_neither_command_gives_the_hyphen_forms_note(self):
        got = {}
        for name, form in (("spaced", "agentik frob paint"), ("hyphen", "agentik-frob paint")):
            top = self.repo(name=name, files=c2.with_top("# W\n\n`%s`\n" % form))
            _, report = self.check_json(top)
            got[name] = c2.consult(report)
        self.assertEqual(got["spaced"], got["hyphen"])
        self.assertEqual(got["spaced"], [("note", "agentik-frob is not on PATH, so 1 reference(s) "
                                          "to its verbs are not checked: CLAUDE.md:3")])


class N12RecordsFolders(c1.Base):
    """n12: in a folder of checkouts, a tool in a second repo's records folder is never run."""

    def two_repos(self, tool_text):
        """widgets, then gadgets, whose records are out in a holder whose bin/ holds the
        ledger tool, first on PATH."""
        widgets = self.repo(name="widgets")
        files = dict(c1.CLEAN)
        del files["HANDOFF.md"]
        files[".hygiene-allow"] = "records: out\n"
        gadgets = self.repo(name="gadgets", files=files)
        self.git(gadgets, "add", ".hygiene-allow")
        self.git(gadgets, "commit", "-q", "-m", "declare")
        holder = os.path.join(self.tmp, "holder")
        os.makedirs(holder)
        subprocess.run(["git", "init", "-q", "-b", "main", holder], check=True)
        records = os.path.join(holder, "gadgets")
        c1.write(records, {"HANDOFF.md": c1.HANDOFF, "bin/" + c1.table.LEDGER_TOOL: tool_text})
        os.chmod(os.path.join(records, "bin", c1.table.LEDGER_TOOL), 0o755)
        self.git(gadgets, "config", "--local", "agentik.records", records)
        self.env["PATH"] = os.path.join(records, "bin") + ":" + self.env["PATH"]
        return widgets, gadgets, records

    def test_n12_the_runner_takes_every_repos_records_folder(self):
        marker = os.path.join(self.tmp, "records-tool-ran")
        widgets, gadgets, records = self.two_repos("#!/bin/sh\ntouch %s\nexit 0\n" % marker)
        _, got = self.in_process([widgets, gadgets], {})
        self.assertFalse(os.path.exists(marker))
        lint = [r for r in c1.rows_of(got, "render-lint") if r["repo"] == widgets]
        self.assertEqual([r["status"] for r in lint], ["unknown"], lint)
        self.assertIn("inside the repo under review %s" % records, lint[0]["detail"])

    def test_n12_the_describe_cache_takes_each_referring_repos_folders(self):
        self.spec(c1.CLEAN_SPEC, describe=c1.RECORDED["describe"])
        widgets, gadgets, records = self.two_repos(c1.STUB % sys.executable)
        ctx = c1.check.context(self.env, [widgets, gadgets])
        first, _ = ctx.verbs(c1.table.LEDGER_TOOL, discover.Repo(widgets, self.env))
        self.assertTrue(first)
        second, why = ctx.verbs(c1.table.LEDGER_TOOL, discover.Repo(gadgets, self.env))
        self.assertIsNone(second)
        self.assertIn("inside the repo under review %s" % records, why)


# review 1 B1: what uv says when the offline build cannot resolve its build requirements; its
# cold-cache error never says "offline"
OFFLINE_MISSES = ("not found in the cache", "network was disabled", "offline")


class N1Wheel(unittest.TestCase):
    """n1: a wheel built from the tree, offline, imports the command and reports the version."""

    def test_n1_a_wheel_imports_the_command_at_the_real_version(self):
        self.build_and_import({})

    def test_n1_an_empty_uv_cache_skips_the_wheel_test(self):
        """review 1 B1: in a temp HOME whose uv cache is empty the build backend cannot be
        resolved offline; the wheel test skips, it never fails."""
        if not shutil.which("uv"):
            self.skipTest("no uv to build a wheel with")
        tmp = tempfile.mkdtemp(prefix="consult-n1-cold-")
        self.addCleanup(shutil.rmtree, tmp, True)
        cold = {"HOME": os.path.join(tmp, "home"), "UV_CACHE_DIR": os.path.join(tmp, "cache")}
        os.makedirs(cold["HOME"])
        os.makedirs(cold["UV_CACHE_DIR"])
        with self.assertRaises(unittest.SkipTest):
            self.build_and_import(cold)

    def build_and_import(self, more):
        uv = shutil.which("uv")
        if not uv:
            self.skipTest("no uv to build a wheel with")
        tmp = tempfile.mkdtemp(prefix="consult-n1-")
        self.addCleanup(shutil.rmtree, tmp, True)
        # a copy of what the build reads, so the build writes nothing in this tree
        src = os.path.join(tmp, "src")
        os.makedirs(src)
        shutil.copy(os.path.join(c0.ROOT, "pyproject.toml"), src)
        shutil.copytree(os.path.join(c0.ROOT, "plugin"), os.path.join(src, "plugin"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        out = os.path.join(tmp, "dist")
        p = subprocess.run([uv, "build", "--wheel", "--offline", "--out-dir", out, src],
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True, timeout=scaled(100),
                           env=dict(os.environ, UV_NO_PROGRESS="1", **more))
        if p.returncode != 0 and any(said in p.stderr for said in OFFLINE_MISSES):
            self.skipTest("the build backend is not in uv's cache: " + p.stderr[-200:])
        self.assertEqual(p.returncode, 0, p.stderr)
        wheel = [f for f in os.listdir(out) if f.endswith(".whl")]
        site = os.path.join(tmp, "site")
        with zipfile.ZipFile(os.path.join(out, wheel[0])) as z:
            z.extractall(site)
            names = z.namelist()
        for rel in ("agentik_install.py", "agentik_records.py", "agentik_term/messages.md",
                    "consult/checkers/hygiene", "consult/rubrics/skill.md"):
            self.assertIn(rel, names)
        probe = ("import sys; sys.path.insert(0, sys.argv[1]); import consult; "
                 "from consult.cli import main; print(consult.VERSION)")
        p = subprocess.run([sys.executable, "-I", "-B", "-c", probe, site],
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True, timeout=scaled(30))
        self.assertEqual((p.returncode, p.stdout.strip()), (0, c0.VERSION), p.stderr)


if __name__ == "__main__":
    unittest.main()
