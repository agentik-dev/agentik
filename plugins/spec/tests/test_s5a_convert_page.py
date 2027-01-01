"""Packet s5a-convert, the page: docs/spec-convert.md's worked example runs as it is written.

The fixture is made by `tests/convert_fixture.py` in a temp folder named `kettle-app`, a git
checkout with a temp home and the user's git configuration switched off. Each `$ agentik spec
...` line of the example's blocks runs there, in order, and prints the lines under it: its
stdout, then its stderr, where only `accept` writes, one line of the allocation. A check that
prints a finding exits 1, every other run 0.
"""

import json
import os
import shlex
import subprocess

from tests import convert_fixture
from tests.test_s2_intake import LAUNCHER, ROOT, Temp
from tests._timing import scaled

PAGE = os.path.join(ROOT, "docs", "spec-convert.md")
FINDINGS = (": owed since revision ", ": not in force: ", ": unread: ", ": no proposal: ")


def section(heading, path=PAGE):
    """The lines of the page's `## heading` section, up to the next `## ` heading outside a
    fenced block; split on `\\n` alone."""
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().split("\n")
    start = lines.index("## " + heading) + 1
    found, fenced = [], False
    for line in lines[start:]:
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced and line.startswith("## "):
            break
        found.append(line)
    return found


def example():
    """The worked example's runs, in order: (argv, the lines printed)."""
    runs, fenced = [], False
    for line in section("A worked example"):
        if line.startswith("```"):
            fenced = not fenced
        elif fenced and line.startswith("$ "):
            runs.append((shlex.split(line[2:]), []))
        elif fenced:
            runs[-1][1].append(line)
    return runs


class Holder(Temp):
    """The fixture's checkout, and runs of the tool in it."""

    def setUp(self):
        Temp.setUp(self)
        self.repo = convert_fixture.make(os.path.join(self.tmp, convert_fixture.NAME),
                                         env=self.env)

    def run_tool(self, *argv):
        return subprocess.run([LAUNCHER] + list(argv), cwd=self.repo, env=self.env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=scaled(60))


class TheWorkedExample(Holder):
    def test_the_pages_example_runs_as_written_and_ends_with_four_states(self):
        runs = example()
        self.assertEqual(len(runs), 14)
        live = os.path.join(self.repo, "requirements", "orders.md")
        with open(live, "rb") as fh:
            before = fh.read()
        for argv, printed in runs:
            self.assertEqual(argv[:2], ["agentik", "spec"])
            p = self.run_tool(*argv[2:])
            out, err = p.stdout.decode("utf-8"), p.stderr.decode("utf-8")
            code = 1 if any(f in out for f in FINDINGS) else 0
            self.assertEqual(p.returncode, code, (argv, out, err))
            for line in err.split("\n")[:-1]:
                self.assertTrue(line.startswith("accept: allocation: "), (argv, err))
            self.assertEqual(out + err, "".join(x + "\n" for x in printed), argv)
        p = self.run_tool("allocation", "--check", "orders")
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
        self.assertNotIn(b": owed since", p.stdout)
        p = self.run_tool("status", "orders", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        states = [(i["id"], i["state"]) for i in json.loads(p.stdout)["keys"][0]["ids"]]
        self.assertEqual(states, [("R1.1", "specified"), ("R2.1", "specified"),
                                  ("R3.1", "deferred"), ("R3.2", "question")])
        with open(live, "rb") as fh:
            self.assertEqual(fh.read(), before)


class TheFixture(Holder):
    def test_the_fixture_is_one_key_taken_in_with_one_statement_in_force(self):
        p = self.run_tool("statements", "--json")
        listed = json.loads(p.stdout)
        self.assertEqual(listed["repo"], "kettle-app")
        self.assertEqual([s["id"] for s in listed["statements"]], ["1.1"])
        self.assertIn(" MUST ", listed["statements"][0]["text"])
        p = self.run_tool("allocation", "--check")
        self.assertEqual(p.returncode, 1)
        self.assertTrue(p.stdout.decode("utf-8").endswith(
            "allocation: orders revision 1: 0 allocated, 0 by choices alone, 0 deferred, "
            "0 to a proposal, 0 held, 4 owed\n"))
        self.assertFalse(os.path.exists(os.path.join(self.repo, "requirements", "orders",
                                                     "allocation.jsonl")))

    def test_the_script_makes_the_checkout_in_a_folder_and_refuses_one_not_empty(self):
        target = os.path.join(self.tmp, "made", "kettle-app")
        script = os.path.join(ROOT, "tests", "convert_fixture.py")
        p = subprocess.run(["/usr/bin/python3", script, target], env=self.env,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=scaled(90))
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
        self.assertEqual(p.stdout.decode("utf-8"), "convert_fixture: made %s\n" % target)
        self.assertTrue(os.path.isfile(os.path.join(target, "SPEC.md")))
        p = subprocess.run(["/usr/bin/python3", script, target], env=self.env,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=scaled(30))
        self.assertEqual((p.returncode, p.stdout), (2, b""))
        self.assertIn(b"is not empty", p.stderr)

    def test_the_script_switches_off_the_users_git_configuration(self):
        template = os.path.join(self.tmp, "template")
        os.makedirs(template)
        with open(os.path.join(template, "MARKER-OF-THE-USER-TEMPLATE"), "w") as fh:
            fh.write("a file of the user's git template\n")
        home = os.path.join(self.tmp, "user-home")
        os.makedirs(home)
        with open(os.path.join(home, ".gitconfig"), "w") as fh:
            fh.write("[init]\n\ttemplateDir = %s\n" % template)
        env = dict(self.env, HOME=home)
        del env["GIT_CONFIG_GLOBAL"], env["GIT_CONFIG_NOSYSTEM"]
        p = subprocess.run(["git", "init", "-q", os.path.join(self.tmp, "plain")], env=env,
                           stdin=subprocess.DEVNULL, timeout=scaled(30))
        self.assertEqual(p.returncode, 0)
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "plain", ".git",
                                                    "MARKER-OF-THE-USER-TEMPLATE")))
        target = os.path.join(self.tmp, "made", "kettle-app")
        p = subprocess.run(["/usr/bin/python3", os.path.join(ROOT, "tests", "convert_fixture.py"),
                            target], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=scaled(90))
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
        for top, _dirs, files in os.walk(target):
            self.assertNotIn("MARKER-OF-THE-USER-TEMPLATE", files, top)


class ThePage(Holder):
    def test_the_page_holds_the_procedure_the_outcomes_the_table_and_the_never(self):
        with open(PAGE, encoding="utf-8") as fh:
            page = fh.read()
        for words in ("## The procedure", "## The four outcomes of an id",
                      "## Priority to keyword", "## What the session never does",
                      "## A worked example", "--defer <reason>", "--proposal P<n>",
                      "--to <repo>/<N.K>", "agentik decisions propose"):
            with self.subTest(words=words):
                self.assertIn(words, page)
        steps = [ln for ln in section("The procedure") if ln[:3] in ("1. ", "2. ", "3. ", "4. ",
                                                                  "5. ", "6. ", "7. ")]
        self.assertEqual(len(steps), 7)
        self.assertNotIn("\u2014", page)

    def test_the_readme_names_the_skill_and_two_pages_link_the_page(self):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            readme = fh.read()
        self.assertIn("| the skill `convert` |", readme)
        self.assertIn("[docs/spec-convert.md](docs/spec-convert.md)", readme)
        for name in ("spec-allocation.md", "spec-store.md"):
            with open(os.path.join(ROOT, "docs", name), encoding="utf-8") as fh:
                self.assertEqual(fh.read().count("](spec-convert.md)"), 1, name)
