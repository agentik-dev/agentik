"""Packet c0-skeleton, the acceptance rows 1 to 4 and the stamp: each test names its row.

Every run is a child process with a temp HOME and a PATH of a stub `claude` and the system's
folders, so no test reads live state, spends quota or reaches the network. The plugin's
launcher runs the code under this interpreter (AGENTIK_PYTHON), so the suite under the dev
interpreter and again under /usr/bin/python3 tests each.
"""

import json
import os
import resource
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from tests._timing import scaled

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAUNCHER = os.path.join(ROOT, "plugin", "bin", "agentik-consult")
with open(os.path.join(ROOT, "plugin", ".claude-plugin", "plugin.json"), encoding="utf-8") as fh:
    VERSION = json.load(fh)["version"]
sys.path.insert(0, os.path.join(ROOT, "plugin", "lib"))
from consult.table import TOOLS  # noqa: E402

# c1-check R8: a row for each of the two tools whose checkers `check` runs
IDS = ["python", "tool", "marketplace", "plugin"] + list(TOOLS) + ["agentik-harness exec"]
STUB = """#!/bin/sh
case "$*" in
    "plugin marketplace list --json") printf '%s\\n' "$STUB_MARKETPLACES" ;;
    "plugin list --json") printf '%s\\n' "$STUB_PLUGINS" ;;
    *) exit 9 ;;
esac
"""
LISTED = '[{"name": "other", "source": "github"}, {"name": "agentik", "source": "github"}]'
INSTALLED = '[{"id": "consult@agentik", "version": "0.1.0", "enabled": true}]'


def children_cpu():
    """The processor time of the children this process has waited for."""
    used = resource.getrusage(resource.RUSAGE_CHILDREN)
    return used.ru_utime + used.ru_stime


def describe_inside_1s(test):
    """`describe --json` twice in a home with no bytecode cache: the cold call's own processor
    time, which the work beside it does not stretch, then the warm call's wall time. The second
    call's process, its output the first's."""
    test.assertFalse(os.path.exists(os.path.join(test.home, ".cache")))
    before = children_cpu()
    cold = test.run_tool("describe", "--json")
    test.assertLess(children_cpu() - before, 1.0)
    start = time.monotonic()
    warm = test.run_tool("describe", "--json")
    test.assertLess(time.monotonic() - start, scaled(1.0))
    test.assertEqual((warm.returncode, warm.stdout, warm.stderr),
                     (cold.returncode, cold.stdout, cold.stderr))
    return warm


class Home(unittest.TestCase):
    """A temp home with a stub `claude` first on PATH."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="consult-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.stubs = os.path.join(self.tmp, "stubs")
        os.makedirs(self.home)
        os.makedirs(self.stubs)
        stub = os.path.join(self.stubs, "claude")
        with open(stub, "w") as fh:
            fh.write(STUB)
        os.chmod(stub, 0o755)
        self.env = {"HOME": self.home, "PATH": self.stubs + ":/usr/bin:/bin",
                    "AGENTIK_PYTHON": sys.executable, "LANG": "C.UTF-8",
                    "STUB_MARKETPLACES": LISTED, "STUB_PLUGINS": INSTALLED}

    def run_tool(self, *argv, exe=LAUNCHER, **more):
        env = dict(self.env, **more)
        return subprocess.run([exe] + list(argv), env=env, cwd=self.home, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=scaled(60))

    def files(self):
        found = set()
        for top, _, names in os.walk(self.home):
            for name in names:
                found.add(os.path.relpath(os.path.join(top, name), self.home))
        return found


class Catalogue(Home):
    def test_unreadable_catalogue_stops_before_install(self):
        plugin = os.path.join(self.tmp, "plugin")
        shutil.copytree(os.path.join(ROOT, "plugin"), plugin)
        os.unlink(os.path.join(plugin, "lib", "agentik_term", "messages.md"))
        prefix = os.path.join(self.tmp, "destination")
        result = self.run_tool("install-cli", "--prefix", prefix,
                               exe=os.path.join(plugin, "bin", "agentik-consult"))
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertFalse(os.path.exists(prefix))
        self.assertIn("messages.md", result.stderr)
        self.assertIn("the requested command did not run", result.stderr)
        self.assertIn("reinstall the plugin", result.stderr)
        self.assertIn("  next        reinstall the plugin\n", result.stderr)


class Row1Surface(Home):
    def test_version_names_the_tool_and_the_version(self):
        p = self.run_tool("--version")
        self.assertEqual((p.returncode, p.stdout, p.stderr),
                         (0, "agentik-consult %s\n" % VERSION, ""))

    def test_unknown_verbs_exit_2_on_one_stderr_line(self):
        for word in ("nosuch", "--nosuch"):
            p = self.run_tool(word)
            self.assertEqual(p.returncode, 2, word)
            self.assertEqual(p.stdout, "", word)
            self.assertEqual(len(p.stderr.splitlines()), 1, (word, p.stderr))

    def test_bare_review_without_a_terminal_refuses_on_one_line(self):
        p = self.run_tool("review")
        self.assertEqual((p.returncode, p.stdout), (2, ""))
        self.assertEqual(len(p.stderr.splitlines()), 1)
        self.assertIn("person's command", p.stderr)

    def test_help_names_no_verb_not_built(self):
        p = self.run_tool("--help")
        self.assertEqual(p.returncode, 0)
        for verb in ("doctor", "describe", "install-cli"):
            self.assertIn(verb, p.stdout)
        verbs = [ln.split()[0] for ln in p.stdout.splitlines() if ln.startswith("  ") and ln.split()]
        self.assertIn("check", verbs)  # c1-check
        self.assertIn("review", verbs)  # c3-review
        for verb in ("doctor", "describe", "install-cli"):
            p = self.run_tool(verb, "--help")
            self.assertEqual(p.returncode, 0, verb)


class Row2Describe(Home):
    def test_describe_json_is_one_object_inside_1s_writing_only_the_cache(self):
        before = self.files()
        p = describe_inside_1s(self)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertTrue(p.stdout.endswith("}\n") and p.stdout.count("\n") == 1)
        got = json.loads(p.stdout)
        self.assertEqual(got["schema"], "agentik.describe/1")
        self.assertIs(got["ok"], True)
        self.assertEqual((got["tool"], got["version"], got["repo"], got["plugin"]),
                         ("consult", VERSION, "agentik-dev/agentik-consult", "consult@agentik"))
        self.assertLess(len(got["summary"]), 80)
        self.assertEqual([n["name"] for n in got["needs"]], list(TOOLS))  # c1-check R8
        self.assertEqual([v["name"] for v in got["verbs"]],
                         ["check", "review", "doctor", "describe", "install-cli"])
        self.assertTrue(all(v["top"] is False for v in got["verbs"]))
        self.assertEqual(got["reads"], [{"kind": "doctor", "name": "doctor",
                                         "argv": ["doctor", "--json"]}])
        new = self.files() - before
        self.assertEqual([f for f in new if not f.startswith(".cache/agentik/")], [])

    def test_describe_alone_and_with_another_word_exit_2(self):
        for argv in (["describe"], ["describe", "--json", "config"]):
            p = self.run_tool(*argv)
            self.assertEqual((p.returncode, p.stdout), (2, ""), argv)
            self.assertIn("describe --json", p.stderr)


class Row3Doctor(Home):
    def doctor(self, *flags, **more):
        p = self.run_tool("doctor", *flags, **more)
        return p, (json.loads(p.stdout) if "--json" in flags else None)

    def test_doctor_json_carries_the_rows_by_id(self):
        p, got = self.doctor("--json")
        self.assertEqual(p.stdout.count("\n"), 1)
        self.assertEqual((got["schema"], got["ok"], got["tool"]), ("agentik.doctor/1", True, "consult"))
        self.assertEqual([c["name"] for c in got["checks"]], IDS)
        for c in got["checks"]:
            self.assertEqual(set(c), {"name", "status", "detail", "remedy"})
        status = {c["name"]: c["status"] for c in got["checks"]}
        self.assertEqual(status, dict({"python": "ok", "tool": "warn", "marketplace": "ok",
                                       "plugin": "ok", "agentik-harness exec": "warn"},
                                      **{name: "warn" for name in TOOLS}))
        self.assertEqual(p.returncode, 0)

    def test_absent_from_the_lists_is_a_warn_with_the_remedy(self):
        p, got = self.doctor("--json", STUB_MARKETPLACES="[]", STUB_PLUGINS="[]")
        rows = {c["name"]: c for c in got["checks"]}
        self.assertEqual(rows["marketplace"]["status"], "warn")
        self.assertEqual(rows["marketplace"]["remedy"],
                         "claude plugin marketplace add agentik-dev/agentik")
        self.assertEqual(rows["plugin"]["status"], "warn")
        self.assertEqual(rows["plugin"]["remedy"], "claude plugin install consult@agentik")
        self.assertEqual(p.returncode, 0)

    def test_an_unread_row_is_unknown_and_exits_3_with_json_and_without(self):
        p, got = self.doctor("--json", STUB_MARKETPLACES="not json")
        rows = {c["name"]: c for c in got["checks"]}
        self.assertEqual(rows["marketplace"]["status"], "unknown")
        self.assertEqual(got["unknown"], 1)
        self.assertEqual(p.returncode, 3)
        plain, _ = self.doctor(STUB_MARKETPLACES="not json")
        self.assertEqual(plain.returncode, 3)

    def test_a_failing_list_is_unknown(self):
        p, got = self.doctor("--json", STUB_PLUGINS="{}")
        self.assertEqual({c["name"]: c["status"] for c in got["checks"]}["plugin"], "unknown")
        self.assertEqual(p.returncode, 3)

    def test_the_tool_on_path_at_this_version_is_ok(self):
        p = self.run_tool("install-cli", "--prefix", os.path.join(self.tmp, "pfx"))
        self.assertEqual(p.returncode, 0, p.stderr)
        bin_ = os.path.join(self.tmp, "pfx", "bin")
        p, got = self.doctor("--json", PATH=self.stubs + ":" + bin_ + ":/usr/bin:/bin")
        tool = {c["name"]: c for c in got["checks"]}["tool"]
        self.assertEqual(tool["status"], "ok", tool)
        self.assertEqual(p.returncode, 0)


class Row4Install(Home):
    def test_install_cli_places_a_command_that_prints_the_version(self):
        prefix = os.path.join(self.tmp, "pfx")
        p = self.run_tool("install-cli", "--prefix", prefix)
        self.assertEqual(p.returncode, 0, p.stderr)
        placed = os.path.join(prefix, "bin", "agentik-consult")
        self.assertTrue(os.path.isfile(placed))
        p = self.run_tool("--version", exe=placed)
        self.assertEqual((p.returncode, p.stdout), (0, "agentik-consult %s\n" % VERSION))

    def test_make_install_on_a_dirty_tree_exits_2_and_places_nothing(self):
        if not shutil.which("make") or not shutil.which("git"):
            self.skipTest("no make or git")
        repo = os.path.join(self.tmp, "repo")
        shutil.copytree(os.path.join(ROOT, "plugin"), os.path.join(repo, "plugin"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(os.path.join(ROOT, "Makefile"), repo)
        env = {k: v for k, v in self.env.items()}
        env.update(GIT_AUTHOR_NAME="test", GIT_COMMITTER_NAME="test",
                   GIT_AUTHOR_EMAIL="test", GIT_COMMITTER_EMAIL="test",
                   GIT_CONFIG_NOSYSTEM="1")

        def git(*args):
            subprocess.run(["git"] + list(args), cwd=repo, env=env, check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        git("init", "-q")
        git("add", ".")
        git("commit", "-q", "-m", "a temp repo")
        with open(os.path.join(repo, "Makefile"), "a") as fh:
            fh.write("\n")
        prefix = os.path.join(self.tmp, "pfx")
        p = subprocess.run(["make", "-s", "install", "PREFIX=" + prefix, "PY=" + sys.executable],
                           cwd=repo, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True, timeout=scaled(60))
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("install: refused", p.stderr)
        self.assertFalse(os.path.exists(prefix))


class Stamp(Home):
    """`make stamp` in a temp copy: the version line alone, as the landing reads it."""

    def setUp(self):
        super().setUp()
        if not shutil.which("make") or not shutil.which("git"):
            self.skipTest("no make or git")
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, "plugin", ".claude-plugin"))
        os.makedirs(os.path.join(self.repo, "scripts"))
        shutil.copy(os.path.join(ROOT, "Makefile"), self.repo)
        shutil.copy(os.path.join(ROOT, "scripts", "stamp"), os.path.join(self.repo, "scripts"))
        self.genv = dict(self.env, GIT_AUTHOR_NAME="test", GIT_COMMITTER_NAME="test",
                         GIT_AUTHOR_EMAIL="test", GIT_COMMITTER_EMAIL="test",
                         GIT_CONFIG_NOSYSTEM="1")
        self.git("init", "-q")
        self.git("checkout", "-q", "-b", "main")

    def git(self, *args):
        return subprocess.run(["git"] + list(args), cwd=self.repo, env=self.genv, check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              universal_newlines=True).stdout

    def manifest(self, version=None):
        path = os.path.join(self.repo, "plugin", ".claude-plugin", "plugin.json")
        if version is not None:
            with open(path, "w") as fh:
                fh.write('{\n  "name": "consult",\n  "version": "%s",\n  "license": "MIT"\n}\n'
                         % version)
        with open(path) as fh:
            return json.load(fh)["version"]

    def commit(self, message):
        self.git("add", ".")
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def stamp(self, *more):
        return subprocess.run(["make", "-s", "stamp", "PY=" + sys.executable] + list(more),
                              cwd=self.repo, env=self.genv, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=scaled(60))

    def changed_lines(self):
        diff = self.git("diff", "-U0", "HEAD")
        return [ln for ln in diff.splitlines()
                if ln[:1] in "+-" and not ln.startswith(("+++", "---"))]

    def branch_at(self, main_version, branch_version):
        self.manifest(main_version)
        self.commit("main")
        self.git("checkout", "-q", "-b", "row")
        self.manifest(branch_version)
        self.commit("row")

    def test_the_next_patch_above_main(self):
        self.branch_at("0.1.0", "0.1.0")
        p = self.stamp("STAMP_BASE=main")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.manifest(), "0.1.1")
        self.assertEqual(self.changed_lines(), ['-  "version": "0.1.0",', '+  "version": "0.1.1",'])
        self.assertEqual(self.git("status", "--porcelain"), " M plugin/.claude-plugin/plugin.json\n")
        again = self.stamp("STAMP_BASE=main")
        self.assertEqual((again.returncode, self.manifest()), (0, "0.1.1"))

    def test_an_empty_base_is_main_and_a_prerelease_moves_its_last_number(self):
        self.branch_at("1.0.0-alpha.3", "1.0.0-alpha.3")
        p = self.stamp("STAMP_BASE=")
        self.assertEqual((p.returncode, self.manifest()), (0, "1.0.0-alpha.4"), p.stderr)

    def test_stamp_version_is_taken_and_must_be_above_main(self):
        self.branch_at("0.1.0", "0.1.0")
        p = self.stamp("STAMP_VERSION=0.2.0")
        self.assertEqual((p.returncode, self.manifest()), (0, "0.2.0"), p.stderr)
        self.manifest("0.1.0")
        p = self.stamp("STAMP_VERSION=0.1.0")
        self.assertEqual((p.returncode, self.manifest()), (2, "0.1.0"))

    def test_a_version_above_main_is_kept(self):
        self.branch_at("0.1.0", "0.3.0")
        p = self.stamp()
        self.assertEqual((p.returncode, self.manifest()), (0, "0.3.0"), p.stderr)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_a_base_with_no_manifest_keeps_the_version(self):
        with open(os.path.join(self.repo, "README.md"), "w") as fh:
            fh.write("a repo\n")
        self.commit("main")
        self.git("checkout", "-q", "-b", "row")
        self.manifest("0.1.0")
        self.commit("row")
        p = self.stamp()
        self.assertEqual((p.returncode, self.manifest()), (0, "0.1.0"), p.stderr)
        self.assertEqual(self.git("status", "--porcelain"), "")


class StampBelowTheTop(Home):
    """`make stamp` where the plugin's folder is one folder below the git top, as a component
    of a larger repository: the base's manifest is the component's, read from its folder."""

    git, commit, changed_lines = Stamp.git, Stamp.commit, Stamp.changed_lines

    def setUp(self):
        super().setUp()
        if not shutil.which("make") or not shutil.which("git"):
            self.skipTest("no make or git")
        self.repo = os.path.join(self.tmp, "repo")
        self.comp = os.path.join(self.repo, "plugins", "consult")
        os.makedirs(os.path.join(self.comp, "plugin", ".claude-plugin"))
        os.makedirs(os.path.join(self.comp, "scripts"))
        shutil.copy(os.path.join(ROOT, "Makefile"), self.comp)
        shutil.copy(os.path.join(ROOT, "scripts", "stamp"), os.path.join(self.comp, "scripts"))
        self.genv = dict(self.env, GIT_AUTHOR_NAME="test", GIT_COMMITTER_NAME="test",
                         GIT_AUTHOR_EMAIL="test", GIT_COMMITTER_EMAIL="test",
                         GIT_CONFIG_NOSYSTEM="1")
        self.git("init", "-q")
        self.git("checkout", "-q", "-b", "main")

    def manifest(self, version=None, folder=None):
        path = os.path.join(folder or self.comp, "plugin", ".claude-plugin", "plugin.json")
        if version is not None:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as fh:
                fh.write('{\n  "name": "consult",\n  "version": "%s",\n  "license": "MIT"\n}\n'
                         % version)
        with open(path) as fh:
            return json.load(fh)["version"]

    def stamp(self, *more):
        return subprocess.run(["make", "-s", "stamp", "PY=" + sys.executable] + list(more),
                              cwd=self.comp, env=self.genv, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=scaled(60))

    def test_the_next_patch_above_the_components_version_at_the_base(self):
        self.manifest("0.1.0")
        self.commit("main")
        self.git("checkout", "-q", "-b", "row")
        p = self.stamp("STAMP_BASE=main")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.manifest(), "0.1.1")
        self.assertEqual(self.changed_lines(), ['-  "version": "0.1.0",', '+  "version": "0.1.1",'])
        self.assertEqual(self.git("status", "--porcelain"),
                         " M plugins/consult/plugin/.claude-plugin/plugin.json\n")

    def test_a_manifest_at_the_top_is_not_the_components(self):
        self.manifest("0.1.0")
        self.manifest("5.0.0", folder=self.repo)
        self.commit("main")
        self.git("checkout", "-q", "-b", "row")
        p = self.stamp("STAMP_BASE=main")
        self.assertEqual((p.returncode, self.manifest()), (0, "0.1.1"), p.stderr)
        self.assertEqual(self.manifest(folder=self.repo), "5.0.0")


if __name__ == "__main__":
    unittest.main()
