"""Packet s1a-skeleton, the acceptance rows 1 to 4 and the stamp: each test names its row.

Every run is a child process with a temp HOME and a PATH of a stub `claude` and the system's
folders, so no test reads live state, spends quota or reaches the network. The plugin's
launcher runs the code under this interpreter (AGENTIK_PYTHON), so the suite under the dev
interpreter and again under /usr/bin/python3 tests each.
"""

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

from tests._timing import scaled
from tests.test_s2_intake import children_cpu

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAUNCHER = os.path.join(ROOT, "plugin", "bin", "agentik-spec")
LIB = os.path.join(ROOT, "plugin", "lib")
with open(os.path.join(ROOT, "plugin", ".claude-plugin", "plugin.json"), encoding="utf-8") as _fh:
    VERSION = json.load(_fh)["version"]

# R6: the rows doctor prints, by id, in order
IDS = ["python", "tool", "marketplace", "plugin"]
# R4: the verbs help lists, in order; the verbs of later packets are unknown until then
VERBS = ["lint", "intake", "status", "allocation", "raise", "propose", "accept", "reject",
         "statements",
         "render", "trace", "milestone", "log", "adopt", "doctor", "describe", "install-cli"]
NOT_BUILT = ()
STUB = """#!/bin/sh
case "$*" in
    "plugin marketplace list --json") printf '%s\\n' "$STUB_MARKETPLACES" ;;
    "plugin list --json") printf '%s\\n' "$STUB_PLUGINS" ;;
    *) exit 9 ;;
esac
"""
LISTED = '[{"name": "other", "source": "github"}, {"name": "agentik", "source": "github"}]'
# review 1 N2: a `claude` whose grandchild leaves the process group and keeps the pipe open
ESCAPES = """#!/bin/sh
"$STUB_PY" -c "import os, time; os.setsid(); time.sleep(%r)" &
sleep 30
""" % scaled(scaled(6))
# an audit hook that names each process the code would start (review 1 N3)
AUDIT = """import sys
def hook(event, args):
    if event in ("subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn",
                 "os.fork", "os.forkpty"):
        sys.stderr.write("started: %s\\n" % event)
sys.addaudithook(hook)
sys.path.insert(0, sys.argv[1])
from spec.cli import main
raise SystemExit(main(["describe", "--json"]))
"""
INSTALLED = '[{"id": "spec@agentik", "version": "0.1.0", "enabled": true}]'


class BuildInstructions(unittest.TestCase):
    def test_missing_python_targets_exist(self):
        with open(os.path.join(ROOT, "Makefile"), encoding="utf-8") as fh:
            rules = fh.read()
        messages = [line for line in rules.splitlines() if "minimum-Python check" in line]
        expected = ("test",)
        self.assertEqual(len(messages), len(expected))
        for rule, message in zip(expected, messages):
            with self.subTest(rule=rule):
                targets = re.findall(r"\bmake ([\w-]+)", message)
                for target in targets:
                    self.assertRegex(rules, rf"(?m)^{re.escape(target)}:")
                self.assertEqual(targets, [rule])
                self.assertIn(f"make {rule} FLOOR=/path/to/python3.9", message)


class Home(unittest.TestCase):
    """A temp home with a stub `claude` first on PATH."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="spec-test-")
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

    def files(self, root=None):
        root = self.home if root is None else root
        found = set()
        for top, _, names in os.walk(root):
            for name in names:
                found.add(os.path.relpath(os.path.join(top, name), root))
        return found


class Row1Surface(Home):
    def test_version_names_the_tool_and_the_version(self):
        p = self.run_tool("--version")
        self.assertEqual((p.returncode, p.stdout, p.stderr),
                         (0, "agentik-spec %s\n" % VERSION, ""))
        self.assertRegex(VERSION, r"^[0-9]+\.[0-9]+\.[0-9]+$")

    def test_unknown_verbs_exit_2_on_one_stderr_line(self):
        for word in ("nosuch", "--nosuch") + NOT_BUILT:
            p = self.run_tool(word)
            self.assertEqual(p.returncode, 2, word)
            self.assertEqual(p.stdout, "", word)
            self.assertEqual(len(p.stderr.splitlines()), 1, (word, p.stderr))

    def test_an_unknown_option_of_a_verb_exits_2_on_one_stderr_line(self):
        for argv in (["doctor", "--nosuch"], ["install-cli", "--nosuch"], ["--version", "x"]):
            p = self.run_tool(*argv)
            self.assertEqual((p.returncode, p.stdout), (2, ""), argv)
            self.assertEqual(len(p.stderr.splitlines()), 1, (argv, p.stderr))

    def test_help_lists_the_verbs_and_names_no_verb_not_built(self):
        p = self.run_tool("--help")
        self.assertEqual(p.returncode, 0)
        verbs = [ln.split()[0] for ln in p.stdout.splitlines()
                 if ln.startswith("  ") and ln.split() and not ln.split()[0][:1] in "-0123"]
        self.assertEqual(verbs[:len(VERBS)], VERBS)
        pages = [p.stdout]
        for verb in VERBS:
            v = self.run_tool(verb, "--help")
            self.assertEqual(v.returncode, 0, verb)
            pages.append(v.stdout)
        for page in pages:
            for word in NOT_BUILT:
                self.assertIsNone(re.search(r"\b%s\b" % word, page), (word, page))


class HelpWords(Home):
    def test_help_help_and_help_version_answer_as_the_top_help(self):
        # review 1 N9: the top help names `version` and `help`
        top = self.run_tool("--help")
        for word in ("help", "version"):
            p = self.run_tool("help", word)
            self.assertEqual((p.returncode, p.stdout, p.stderr), (0, top.stdout, ""), word)


class Row2Describe(Home):
    def test_describe_json_is_one_object_inside_1s_writing_only_the_cache(self):
        # review 1 N7: the temp folder and the plugin tree are watched too, not HOME alone
        before, plugin = self.files(self.tmp), self.files(os.path.join(ROOT, "plugin"))
        # the cold call's own processor time, which the work beside it does not stretch, then the
        # warm call's wall time
        self.assertFalse(os.path.exists(os.path.join(self.home, ".cache")))
        cpu = children_cpu()
        cold = self.run_tool("describe", "--json", TMPDIR=self.tmp)
        self.assertLess(children_cpu() - cpu, 1.0)
        start = time.monotonic()
        p = self.run_tool("describe", "--json", TMPDIR=self.tmp)
        self.assertLess(time.monotonic() - start, scaled(1.0))
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertEqual((cold.returncode, cold.stdout, cold.stderr), (0, p.stdout, ""))
        self.assertTrue(p.stdout.endswith("}\n") and p.stdout.count("\n") == 1)
        got = json.loads(p.stdout)
        self.assertEqual(got, {
            "schema": "agentik.describe/1", "ok": True, "tool": "spec", "version": VERSION,
            "summary": "Product requirements taken in; behaviour statements proved by tests.",
            "repo": "agentik-dev/agentik-spec", "plugin": "spec@agentik", "needs": [],
            "verbs": [{"name": "lint", "summary": "Check a requirements file's form.",
                       "top": False},
                      {"name": "intake",
                       "summary": "Take a ready revision of a requirements file in.",
                       "top": False},
                      {"name": "status",
                       "summary": "Show each requirement's state, or the revisions that wait.",
                       "top": False},
                      {"name": "allocation",
                       "summary": "Send requirement ids to statements, choices or a deferral.",
                       "top": False},
                      {"name": "raise",
                       "summary": "Record a proposal to the product side against requirement "
                       "ids.",
                       "top": False},
                      {"name": "propose", "summary": "Write a draft spec record, its lines given by "
                       "--statement and --retires.",
                       "top": False},
                      {"name": "accept",
                       "summary": "Accept draft spec records, each --except N.K left in a "
                       "new draft.",
                       "top": False},
                      {"name": "reject",
                       "summary": "Reject a draft spec record, its number kept.",
                       "top": False},
                      {"name": "statements",
                       "summary": "Print the statements in force as JSON.", "top": False},
                      {"name": "render",
                       "summary": "Write SPEC.md from the spec store, or check the store.",
                       "top": False},
                      {"name": "trace",
                       "summary": "Show which tests cite each statement in force.", "top": False},
                      {"name": "milestone",
                       "summary": "Open a milestone, or accept it on its tests' results.",
                       "top": False},
                      {"name": "log", "summary": "Print the spec store's events, oldest first.",
                       "top": False},
                      {"name": "adopt",
                       "summary": "Make the spec store from a ledger's statements export.",
                       "top": False},
                      {"name": "doctor", "summary": "Check the tool and what it needs.",
                       "top": False},
                      {"name": "describe", "summary": "Print what the suite reads of the tool.",
                       "top": False},
                      {"name": "install-cli", "summary": "Place the tool's command on PATH.",
                       "top": False}],
            "reads": [{"kind": "doctor", "name": "doctor", "argv": ["doctor", "--json"]},
                      {"kind": "status", "name": "revisions",
                       "argv": ["status", "--check", "--json"]},
                      {"kind": "config", "name": "settings",
                       "argv": ["describe", "config", "--json"]}],
        })
        self.assertLess(len(got["summary"]), 80)
        new = self.files(self.tmp) - before
        self.assertEqual([f for f in new if not f.startswith("home/.cache/agentik/")], [])
        self.assertEqual(self.files(os.path.join(ROOT, "plugin")), plugin)

    def test_describe_starts_no_process(self):
        # review 1 N3: an audit hook names any process the verb would start
        p = subprocess.run([sys.executable, "-B", "-I", "-c", AUDIT, LIB], env=self.env,
                           cwd=self.home, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True, timeout=scaled(60))
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertEqual(json.loads(p.stdout)["schema"], "agentik.describe/1")

    def test_describe_alone_and_with_another_word_exit_2(self):
        for argv in (["describe"], ["describe", "--json", "config"]):
            p = self.run_tool(*argv)
            self.assertEqual((p.returncode, p.stdout), (2, ""), argv)
            self.assertEqual(len(p.stderr.splitlines()), 1, (argv, p.stderr))
            self.assertIn("describe --json", p.stderr)


class Row3Doctor(Home):
    def doctor(self, *flags, **more):
        p = self.run_tool("doctor", *flags, **more)
        return p, (json.loads(p.stdout) if "--json" in flags else None)

    def test_doctor_json_carries_the_rows_by_id(self):
        p, got = self.doctor("--json")
        self.assertEqual(p.stdout.count("\n"), 1)
        self.assertEqual((got["schema"], got["ok"], got["tool"]), ("agentik.doctor/1", True, "spec"))
        self.assertEqual([c["name"] for c in got["checks"]], IDS)
        for c in got["checks"]:
            self.assertEqual(set(c), {"name", "status", "detail", "remedy"})
        status = {c["name"]: c["status"] for c in got["checks"]}
        self.assertEqual(status, {"python": "ok", "tool": "warn", "marketplace": "ok",
                                  "plugin": "ok"})
        self.assertEqual((got["failed"], got["warned"]), (0, 1))
        self.assertEqual(p.returncode, 0)

    def test_absent_from_the_lists_is_a_warn_with_the_remedy(self):
        p, got = self.doctor("--json", STUB_MARKETPLACES="[]", STUB_PLUGINS="[]")
        rows = {c["name"]: c for c in got["checks"]}
        self.assertEqual(rows["marketplace"]["status"], "warn")
        self.assertEqual(rows["marketplace"]["remedy"],
                         "claude plugin marketplace add agentik-dev/agentik")
        self.assertEqual(rows["plugin"]["status"], "warn")
        self.assertEqual(rows["plugin"]["remedy"], "claude plugin install spec@agentik")
        self.assertIn("may not list it yet", rows["plugin"]["detail"])
        self.assertEqual(p.returncode, 0)

    def test_no_claude_on_path_is_a_warn_on_both_rows(self):
        p, got = self.doctor("--json", PATH="/usr/bin:/bin")
        rows = {c["name"]: c["status"] for c in got["checks"]}
        self.assertEqual((rows["marketplace"], rows["plugin"]), ("warn", "warn"))
        self.assertEqual(p.returncode, 0)

    def test_an_unread_row_is_unknown_and_exits_3_with_json_and_without(self):
        p, got = self.doctor("--json", STUB_MARKETPLACES="not json")
        rows = {c["name"]: c for c in got["checks"]}
        self.assertEqual(rows["marketplace"]["status"], "unknown")
        self.assertEqual(got["unknown"], 1)
        self.assertEqual(p.returncode, 3)
        plain, _ = self.doctor(STUB_MARKETPLACES="not json")
        self.assertEqual(plain.returncode, 3)

    def test_a_list_holding_a_non_object_is_unknown(self):
        # review 1 N6: never "not listed"
        p, got = self.doctor("--json", STUB_PLUGINS="[1, 2, 3]",
                             STUB_MARKETPLACES='[{"name": "agentik"}, "agentik"]')
        rows = {c["name"]: c["status"] for c in got["checks"]}
        self.assertEqual((rows["marketplace"], rows["plugin"]), ("unknown", "unknown"))
        self.assertEqual(p.returncode, 3)

    def in_process(self, stub_text, timeout):
        """spec.doctor imported here, its TIMEOUT set to `timeout`, a stub `claude` first."""
        if LIB not in sys.path:
            sys.path.insert(0, LIB)
            self.addCleanup(sys.path.remove, LIB)
        from spec import doctor
        self.addCleanup(setattr, doctor, "TIMEOUT", doctor.TIMEOUT)
        doctor.TIMEOUT = timeout
        stub = os.path.join(self.stubs, "claude")
        with open(stub, "w") as fh:
            fh.write(stub_text)
        return doctor, dict(self.env, STUB_PY=sys.executable)

    def test_a_list_that_times_out_is_unknown_and_exits_3(self):
        # review 1 N4
        doctor, env = self.in_process("#!/bin/sh\nexec sleep 20\n", 1)
        from agentik_term import term
        out, err = io.StringIO(), io.StringIO()
        code = doctor.cmd_doctor(term.Term(out=out, err=err, env={}), as_json=True, env=env)
        rows = {c["name"]: c for c in json.loads(out.getvalue())["checks"]}
        for name in ("marketplace", "plugin"):
            self.assertEqual(rows[name]["status"], "unknown", rows[name])
            self.assertIn("timed out", rows[name]["detail"])
        self.assertEqual(code, 3)

    def test_a_grandchild_holding_the_pipe_ends_the_read_inside_its_bound(self):
        # review 1 N2: the drain after the kill is bounded, so the read ends inside 20 s
        doctor, env = self.in_process(ESCAPES, 1)
        start = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            doctor.bounded([os.path.join(self.stubs, "claude")], env)
        self.assertLess(time.monotonic() - start, scaled(5))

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
        placed = os.path.join(prefix, "bin", "agentik-spec")
        self.assertTrue(os.path.isfile(placed))
        p = self.run_tool("--version", exe=placed)
        self.assertEqual((p.returncode, p.stdout), (0, "agentik-spec %s\n" % VERSION))

    def test_make_install_on_a_dirty_tree_exits_2_and_places_nothing(self):
        if not shutil.which("make") or not shutil.which("git"):
            self.skipTest("no make or git")
        repo = os.path.join(self.tmp, "repo")
        shutil.copytree(os.path.join(ROOT, "plugin"), os.path.join(repo, "plugin"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(os.path.join(ROOT, "Makefile"), repo)
        env = dict(self.env, GIT_AUTHOR_NAME="test", GIT_COMMITTER_NAME="test",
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
    """R7: `make stamp` in a temp copy: the version line alone, as the landing reads it."""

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
                fh.write('{\n  "name": "spec",\n  "version": "%s",\n  "license": "MIT"\n}\n'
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

    def test_the_next_patch_above_main_writes_the_version_line_alone(self):
        self.branch_at("0.1.0", "0.1.0")
        p = self.stamp("STAMP_BASE=main")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.manifest(), "0.1.1")
        self.assertEqual(self.changed_lines(), ['-  "version": "0.1.0",', '+  "version": "0.1.1",'])
        self.assertEqual(self.git("status", "--porcelain"), " M plugin/.claude-plugin/plugin.json\n")
        again = self.stamp("STAMP_BASE=main")
        self.assertEqual((again.returncode, self.manifest()), (0, "0.1.1"))

    def test_an_empty_base_is_main_and_a_prerelease_moves_its_last_number(self):
        # review 1 N5: main and the branch differ, so a base read as HEAD gives alpha.2
        self.branch_at("1.0.0-alpha.3", "1.0.0-alpha.1")
        p = self.stamp("STAMP_BASE=")
        self.assertEqual((p.returncode, self.manifest()), (0, "1.0.0-alpha.4"), p.stderr)

    def test_stamp_version_is_taken_and_must_be_above_main(self):
        self.branch_at("0.1.0", "0.1.0")
        p = self.stamp("STAMP_VERSION=0.2.1")
        self.assertEqual((p.returncode, self.manifest()), (0, "0.2.1"), p.stderr)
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


if __name__ == "__main__":
    unittest.main()
