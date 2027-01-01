"""bs1b (agentik-hq design/35 item 13, design/36 item 10): `rows --handbacks` prints what a
ruling needs, `rows --lines` the ready rows' landing lines, and two or more ready rows of one
checkout become one train line where the session tool's `gate train` takes `--push`. Every
repo, row and tool is made under the temp folder, with made-up names; a fake `agentik-session`
stands first on `PATH`, so no test runs the installed one."""

import io
import json
import os
import shlex
import subprocess
import time
from unittest import mock

import decisions
import decisions.rows as rows_module
from decisions.rows import KEYS
from tests._timing import scaled
from tests.test_d39_backlog_check import GIT, commit, git
from tests.test_rw2_rows import Rows

FLAGS = " --push --install"
PUSH_HELP = "usage: agentik-session gate train REPO BRANCH SHA MERGE... [--push] [--install]\n"
BARE_HELP = "usage: agentik-session gate train REPO BRANCH SHA MERGE...\n"
# bs1b fix G1: sq2a-train's `gate train --help`, as its own parser prints it; it declares
# `--push` and `--install` only to refuse them
SQ2A_HELP = """\
usage: agentik session gate train [-h] [--session SID] [--wall SECONDS]
                                  [--push] [--install]
                                  [repo branch sha merge-file ...]

positional arguments:
  repo branch sha merge-file
                        the repo, then a branch, its head's sha and its merge
                        message's file for each car, in order; one car is
                        `gate land` of it

options:
  -h, --help            show this help message and exit
  --session SID         the session told of the result (default:
                        $CLAUDE_CODE_SESSION_ID)
  --wall SECONDS        cut the train after SECONDS (default: gate.wall, 5400)
  --push                refused: not a train's, yet
  --install             refused: not a train's, yet
"""
# a verb that takes both: the same usage, wrapped, and help that pushes and installs
TAKES_HELP = SQ2A_HELP.replace("refused: not a train's, yet", "push main past the train", 1) \
    .replace("refused: not a train's, yet", "install the plugin at main's head", 1)
# prose below the usage names the flag; the usage does not
PROSE_HELP = ("usage: agentik session gate train [-h] [repo branch sha merge-file ...]\n\n"
              "A later version takes [--push] and [--install].\n\noptions:\n"
              "  --push                pushes, one day\n")


def bold_record():
    """The first record's shape: twelve `**F<n> (...)**` findings, most with a fence of
    `## ` lines, one fence holding a bold label line, then `## Held`."""
    parts, titles = ["# a made-up row, review 1 (refuter)\n\n| item | value |\n|---|---|\n"
                     "| verdict | fix |\n\n## Findings\n\n"], []
    for n in range(1, 13):
        title = "F%d (%s): a made-up finding %d." % (n, "block" if n < 6 else "note", n)
        titles.append(title + " In words.")
        parts.append("**%s** In words.\n" % title)
        if n == 11:
            parts.append("```\n**Versions:** a made-up label line\n```\n\n")
        elif n not in (7, 9, 12):
            parts.append("```\n## old  made-up: exit=0\n## new  made-up: exit=1\n```\n\n")
    parts.append("## Held\n\n**F99 not a finding**\n")
    return "".join(parts), titles


def heading_record(prefix, count, comment, after):
    """The other three records' shape: `### <id>` findings, each with a fence whose lines
    open `# `, then a level-2 heading and, in one, an indented fence."""
    parts, titles = ["# Review 1 of a made-up row\n\n## What I ran\n\n## Findings\n\n"], []
    for n in range(1, count + 1):
        title = "%sF%d (S3): a made-up finding %d" % (prefix, n, n)
        titles.append(title)
        parts.append("### %s\n\nWhy.\n\n```\n%s\nmade-up probe\n#   1 made-up: key\n```\n\n"
                     % (title, comment))
    parts.append("## %s\n\n- a lead\n  ```\n  # inside a lead\n  ```\n\n### F9 not a finding\n"
                 % after)
    return "".join(parts), titles


RECORDS = [bold_record(),
           heading_record("R1-", 4, "# then made_up(env), then bound(...)",
                          "Notes (block nothing)"),
           heading_record("", 3, "# a stub tool `madeup` whose describe exits 1", "NICE leads"),
           heading_record("", 2, "# stub tool wv: key path.turns (28 columns)", "NICE leads")]

class Burst(Rows):
    """Rows of `pear` and of a second repo, `plum`, beside the home."""

    def setUp(self):
        super().setUp()
        self.plum = os.path.join(self.tmp, "plum")
        os.makedirs(self.plum)
        git(self.plum, "init", "-q")
        commit(self.plum, "start.txt")
        self.bin = os.path.join(self.tmp, "fake-bin")
        self.marker = os.path.join(self.tmp, "probe-marker")
        self.fake(0, PUSH_HELP)
        os.environ["PATH"] = self.bin + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin")

    def fake(self, code, text, sleep=0, noise=""):
        """The fake `agentik-session`: it writes a marker line and `noise` to stderr, then
        prints `text`."""
        help_file = os.path.join(self.tmp, "fake-help.txt")
        self.put(help_file, text)
        tool = os.path.join(self.bin, "agentik-session")
        self.put(tool, "#!/bin/sh\necho \"$@\" >> %s\n%s%scat %s\nexit %d\n" % (
            shlex.quote(self.marker), "echo %s >&2\n" % shlex.quote(noise) if noise else "",
            "sleep %d\n" % sleep if sleep else "",
            shlex.quote(help_file), code))
        os.chmod(tool, 0o755)

    def probed(self):
        if not os.path.exists(self.marker):
            return []
        with open(self.marker, encoding="utf-8") as handle:
            return handle.read().splitlines()

    def dated(self, repo, branch, name, when):
        """One commit of `name` on `branch` (made from main), committed at `when`; its sha."""
        git(repo, "checkout", "-q", "-b", branch, "main")
        self.put(os.path.join(repo, name), name + "\n")
        git(repo, "add", name)
        stamp = when + " 12:00:00 +0000"
        subprocess.run([GIT, "-C", repo, "-c", "user.name=f", "-c", "user.email=f", "-c",
                        "commit.gpgsign=false", "commit", "-q", "-m", "add " + name],
                       env=dict(os.environ, GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp),
                       check=True, capture_output=True)
        git(repo, "checkout", "-q", "main")
        return git(repo, "rev-parse", branch)

    def ready(self, name, repo="pear", when=None, merge=True):
        """A row of `repo` built, reviewed `closed` and, with `merge`, given its merge file;
        (tip, merge file)."""
        path = self.pear if repo == "pear" else self.plum
        tip = self.dated(path, name, name + ".txt", when or "2026-11-10")
        self.row(name, repo=repo)
        self.build(name, 1, tip)
        base = git(path, "merge-base", "main", name)
        self.review(name, 1, "%s..%s" % (base[:7], tip[:7]), ruling="closed")
        merge_file = os.path.join(os.path.realpath(self.root), name, "merge.txt")
        if merge:
            self.put(merge_file, "Merge %s: a made-up row\n" % name)
        return tip, merge_file

    def land(self, repo, name, tip, merge):
        return "agentik session gate land %s %s %s %s" % (os.path.realpath(repo), name, tip,
                                                           merge)

    def folder(self, name):
        return os.path.join(os.path.realpath(self.root), name)


class H1(Burst):
    """`--handbacks`: one block for each `built` or `to rule` row."""

    def test_h1_blocks(self):
        self.ready("a1-ready")
        built = self.on_branch("b1-built", "b1.txt")
        self.row("b1-built", branch="b1-built")
        self.build("b1-built", 1, built, gate="`20261113-0002 exit 0`")
        fixed = self.on_branch("c1-fix", "c1.txt")
        self.row("c1-fix", branch="c1-fix")
        self.build("c1-fix", 1, fixed)
        self.review("c1-fix", 1, "%s..%s" % (self.base("c1-fix")[:7], fixed[:7]), blocks="1",
                    ruling="fix")
        ruled = self.on_branch("d1-rule", "d1.txt")
        self.row("d1-rule", branch="d1-rule")
        self.build("d1-rule", 1, ruled)
        span = "%s..%s" % (self.base("d1-rule")[:7], ruled[:7])
        self.put(os.path.join(self.root, "d1-rule", "review-1.md"),
                 "# Review 1 of d1-rule\n\n| item | value |\n|---|---|\n| slice | `%s` |\n"
                 "| blocks | 2 |\n| ruling |  |\n\nProse.\n\n## Findings, in order\n\n"
                 "### F1 the first made-up finding\n\nWhy.\n\n**F2 (block, a made-up line)** "
                 "more words\n\n### F3 the third\n\n## After\n\n### F9 not a finding\n" % span)
        code, out, err = self.rows("--handbacks")
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "".join(line + "\n" for line in (
            "b1-built  built  %s" % os.path.join(self.folder("b1-built"), "build-1.md"),
            "  stage: first build", "  head: %s" % built, "  gate: 20261113-0002 exit 0",
            "d1-rule  to rule  %s" % os.path.join(self.folder("d1-rule"), "review-1.md"),
            "  slice: %s" % span, "  blocks: 2", "  ruling:",
            "  F1 the first made-up finding", "  F2 (block, a made-up line) more words",
            "  F3 the third")))
        self.assertEqual(self.probed(), [])

    def test_h1_cap(self):
        tip = self.on_branch("e1-many", "e1.txt")
        self.row("e1-many", branch="e1-many")
        self.build("e1-many", 1, tip)
        titles = "".join("### F%d %s\n\n" % (n, chr(ord("a") + n % 26) * 200) for n in range(40))
        self.put(os.path.join(self.root, "e1-many", "review-1.md"),
                 "# Review 1\n\n| item | value |\n|---|---|\n| slice | `%s..%s` |\n"
                 "| ruling | |\n\n## findings\n\n%s" % (self.base("e1-many")[:7], tip[:7], titles))
        code, out, err = self.rows("--handbacks")
        self.assertEqual(code, 0, err)
        self.assertLessEqual(len(out.encode("utf-8")), 1536)
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("e1-many  to rule  "), lines[0])
        shown = [line for line in lines if line.startswith("  F")]
        self.assertTrue(shown)
        for line in shown:
            self.assertEqual(len(line), 160, line)
            self.assertTrue(line.endswith("..."), line)
        self.assertEqual(lines[-1], "  and %d more" % (40 - len(shown)))
        self.assertEqual(len(lines), 1 + 2 + len(shown) + 1)
        # one more line would not fit under the bound
        self.assertGreater(len(out.encode("utf-8")) + 161, 1536)

    def test_h1_none(self):
        self.ready("a1-ready")
        code, out, err = self.rows("--handbacks")
        self.assertEqual((code, out), (0, "no hand-back to rule under %s\n"
                                       % os.path.realpath(self.root)), err)


    def walk(self, text):
        return rows_module.findings_of(text.splitlines())

    def test_g2_fenced_heading(self):
        """Review 1's P3: a `# ` line inside a fence of F1 ends nothing."""
        tip = self.on_branch("e1-code", "e1.txt")
        self.row("e1-code", branch="e1-code")
        self.build("e1-code", 1, tip)
        self.put(os.path.join(self.root, "e1-code", "review-1.md"),
                 "# Review 1\n\n| item | value |\n|---|---|\n| slice | `%s..%s` |\n"
                 "| ruling | |\n\n## Findings\n\n### F1 first\n\n```\n# a shell comment\n"
                 "make probe\n```\n\n### F2 second\n\n**F3 (lead, third)**\n"
                 % (self.base("e1-code")[:7], tip[:7]))
        code, out, err = self.rows("--handbacks")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.splitlines()[-3:], ["  F1 first", "  F2 second",
                                                 "  F3 (lead, third)"])

    def test_g2_unclosed_fence(self):
        """A fence left open swallows nothing: the walk reads on past it, unfenced."""
        self.assertEqual(self.walk("## Findings\n### F1 a\n```\nx\n### F2 b\n**F3 c**\n"),
                         ["F1 a", "F2 b", "F3 c"])
        self.assertEqual(self.walk("## Findings\n### F1 a\n~~~~\n```\n~~~\n### F2 b\n~~~~\n"
                                   "### F3 c\n## After\n### F9 not\n"), ["F1 a", "F3 c"])
        self.assertEqual(self.walk("## Findings\n### F1 a\n```"), ["F1 a"])

    def test_r1_unclosed_fence_with_comment(self):
        """Review 2's F1, the reviewer's probe: F2's own shape with the fence left open, its
        `# ` line ends nothing and no later title goes unsaid."""
        tip = self.on_branch("e1-open", "e1.txt")
        self.row("e1-open", branch="e1-open")
        self.build("e1-open", 1, tip)
        self.put(os.path.join(self.root, "e1-open", "review-1.md"),
                 "# Review 1\n\n| item | value |\n|---|---|\n| slice | `%s..%s` |\n"
                 "| ruling | |\n\n## Findings\n\n### F1 first\n\n```\n# a shell comment\n"
                 "make probe\n\n### F2 second\n\n**F3 (lead, third)**\n"
                 % (self.base("e1-open")[:7], tip[:7]))
        code, out, err = self.rows("--handbacks")
        self.assertEqual(code, 0, err)
        self.assertIn("  F2 second", out)
        self.assertEqual(out.splitlines()[-3:], ["  F1 first", "  F2 second",
                                                 "  F3 (lead, third)"])

    def test_g2_unclosed_then_closed_fence(self):
        """Review 2's F1: past a fence left open, a later fence that closes is still a fence,
        so no line inside it is a title, and no `# ` line inside the open one ends the walk."""
        for opener in ("````", "~~~"):
            self.assertEqual(self.walk(
                "## Findings\n### F1 a\n%s\n# left open\n### F2 b\n```\n# c\n### F9 not\n```\n"
                "### F3 c\n## Next\n**F4 d**\n" % opener), ["F1 a", "F2 b", "F3 c", "F4 d"],
                opener)

    def test_g2_real_records(self):
        """The shapes of the four real reviews review 1 names, with made-up words."""
        for text, titles in RECORDS:
            self.assertEqual(self.walk(text), titles)

    def test_g2_bound_says_how_many(self):
        """A record whose fenced findings pass the bound: each title shown or counted."""
        tip = self.on_branch("e1-long", "e1.txt")
        self.row("e1-long", branch="e1-long")
        self.build("e1-long", 1, tip)
        text, titles = RECORDS[0]
        self.put(os.path.join(self.root, "e1-long", "review-1.md"),
                 "# Review 1\n\n| item | value |\n|---|---|\n| slice | `%s..%s` |\n| ruling | |"
                 "\n\n%s" % (self.base("e1-long")[:7], tip[:7], text.replace(
                     "made-up", "made-up " + "w" * 90)))
        code, out, err = self.rows("--handbacks")
        self.assertEqual(code, 0, err)
        self.assertLessEqual(len(out.encode("utf-8")), 1536)
        lines = out.splitlines()
        shown = [line for line in lines if line.startswith("  F")]
        self.assertTrue(0 < len(shown) < len(titles), out)
        self.assertEqual(lines[-1], "  and %d more" % (len(titles) - len(shown)))


    def test_g3_body_bold_label(self):
        """Review 1's F6 (P4): a finding body's `**Where:**` lines are not titles."""
        tip = self.on_branch("e1-bold", "e1.txt")
        self.row("e1-bold", branch="e1-bold")
        self.build("e1-bold", 1, tip)
        self.put(os.path.join(self.root, "e1-bold", "review-1.md"),
                 "# Review 1\n\n| item | value |\n|---|---|\n| slice | `%s..%s` |\n"
                 "| ruling | |\n\n## Findings\n\n### F1 first\n\n**Where:** made/up.py:12, "
                 "the body of a finding\n\n**Reproduction:** run the made-up probe\n\n"
                 "**R2-F4, S3.** a later round's\n\n**N1, note** a note\n"
                 % (self.base("e1-bold")[:7], tip[:7]))
        code, out, err = self.rows("--handbacks")
        self.assertEqual(code, 0, err)
        self.assertNotIn("Where:", out)
        self.assertNotIn("Reproduction:", out)
        self.assertEqual(out.splitlines()[-3:], ["  F1 first", "  R2-F4, S3. a later round's",
                                                 "  N1, note a note"])


class H2(Burst):
    """`--lines`: the ready rows' landing lines, one a line, repo by repo, the oldest first."""

    def test_ready_age_is_read_inside_the_same_git_memo(self):
        self.ready("a1-ready")
        age = rows_module.age_of

        def observe(row, git):
            self.assertIsNotNone(decisions.common._GIT_MEMO.get())
            return age(row, git)

        with mock.patch.object(rows_module, "age_of", side_effect=observe) as observed:
            code, out, err = self.rows("--lines")
        self.assertEqual(code, 0, out + err)
        observed.assert_called_once()

    def test_h2_lines(self):
        code, out, err = self.rows("--lines")
        self.assertEqual((code, out), (0, ""), err)
        pear_tip, pear_merge = self.ready("p1-ready")
        plum_tip, plum_merge = self.ready("q1-ready", repo="plum")
        self.ready("r1-reviewed", merge=False)
        self.assertEqual(self.view()["r1-reviewed"]["state"], "reviewed")
        code, out, err = self.rows("--lines")
        self.assertEqual(code, 0, err)
        self.assertEqual(out, self.land(self.pear, "p1-ready", pear_tip, pear_merge) + FLAGS
                         + "\n" + self.land(self.plum, "q1-ready", plum_tip, plum_merge) + FLAGS
                         + "\n")


class H3(Burst):
    """The train: two ready rows of `pear`, the second row's first commit older."""

    def two(self):
        self.a = self.ready("a1-new", when="2026-11-12")
        self.b = self.ready("b1-old", when="2026-11-09")

    def train(self):
        parts = [os.path.realpath(self.pear), "b1-old", self.b[0], self.b[1], "a1-new",
                 self.a[0], self.a[1]]
        return "agentik session gate train " + " ".join(shlex.quote(p) for p in parts)

    def landings(self):
        return [self.land(self.pear, "b1-old", *self.b), self.land(self.pear, "a1-new", *self.a)]

    def test_h3_train(self):
        self.two()
        self.fake(0, BARE_HELP)
        _, before, _ = self.rows()
        self.fake(0, PUSH_HELP)
        code, out, err = self.rows("--lines")
        self.assertEqual((code, out), (0, self.train() + FLAGS + "\n"), err)
        self.assertEqual(self.probed(), ["gate train --help", "gate train --help"])
        code, out, err = self.rows()
        self.assertEqual((code, out), (0, before + "train pear: %s\n" % self.train()), err)
        code, out, err = self.rows("--json")
        got = json.loads(out)
        self.assertEqual(got["trains"], [{"repo": "pear", "rows": ["b1-old", "a1-new"],
                                          "command": self.train()}])
        self.assertEqual(got["rows"][0]["next"]["command"], self.landings()[1])
        self.assertEqual(got["rows"][1]["next"]["command"], self.landings()[0])
        self.assertEqual(len(self.probed()), 4)
        self.assertNotIn("trains", json.loads(self.rows("--json", "check")[1]))

    def no_train(self):
        code, out, err = self.rows("--lines")
        self.assertEqual((code, out), (0, "".join(line + FLAGS + "\n" for line in self.landings())),
                         err)
        code, out, err = self.rows("--json")
        self.assertEqual(json.loads(out)["trains"], [], err)
        self.assertNotIn("train ", self.rows()[1])

    def test_h3_no_push(self):
        self.two()
        self.fake(0, BARE_HELP)
        self.no_train()
        self.fake(2, PUSH_HELP)
        self.no_train()
        self.fake(0, PUSH_HELP, sleep=5)
        self.patch_bound(0.3)
        self.no_train()
        self.assertTrue(self.probed())
        gitonly = os.path.join(self.tmp, "git-only")
        os.makedirs(gitonly)
        os.symlink(GIT, os.path.join(gitonly, "git"))
        os.environ["PATH"] = gitonly + os.pathsep + "/usr/bin:/bin"
        os.remove(self.marker)
        self.no_train()
        self.assertEqual(self.probed(), [])

    def patch_bound(self, seconds):
        old = rows_module.PROBE_TIMEOUT
        rows_module.PROBE_TIMEOUT = seconds
        self.addCleanup(setattr, rows_module, "PROBE_TIMEOUT", old)

    def test_h3_no_probe(self):
        pear = self.ready("a1-pear")
        plum = self.ready("b1-plum", repo="plum")
        code, out, err = self.rows("--lines")
        self.assertEqual((code, out), (0, self.land(self.pear, "a1-pear", *pear) + FLAGS + "\n"
                                       + self.land(self.plum, "b1-plum", *plum) + FLAGS + "\n"),
                         err)
        self.assertEqual(json.loads(self.rows("--json")[1])["trains"], [])
        self.assertEqual(self.probed(), [])


    def test_g1_sq2a_help(self):
        """Review 1's F1: sq2a's usage holds `[--push]`, its option refuses it: landing lines."""
        self.two()
        self.fake(0, SQ2A_HELP)
        self.no_train()
        self.assertEqual(len(self.probed()), 3)

    def test_g1_usage_takes_push(self):
        """A usage wrapped over three lines holds `[--push]` on its second: the train line."""
        self.two()
        self.fake(0, TAKES_HELP)
        code, out, err = self.rows("--lines")
        self.assertEqual((code, out), (0, self.train() + FLAGS + "\n"), err)
        self.assertTrue(rows_module.push_in_usage(TAKES_HELP))
        self.assertFalse(rows_module.push_in_usage(TAKES_HELP.replace(" [--push]", "")))

    def test_g1_prose_never_counts(self):
        """`[--push]` and a `--push` option below a usage without it: landing lines."""
        self.two()
        self.fake(0, PROSE_HELP)
        self.no_train()


    def test_g3_check_never_probes(self):
        """Review 1's F3: `rows check` and `rows --json check` with two ready rows probe none."""
        self.two()
        self.assertEqual(self.rows("check")[0], 0)
        self.assertEqual(self.rows("--json", "check")[0], 0)
        self.assertEqual(self.probed(), [])

    def test_g3_stderr_to_null(self):
        """Review 1's F4: the probe's stderr reaches neither `rows`' err nor the caller's fd 2."""
        self.two()
        self.fake(0, PUSH_HELP, noise="made-up probe noise")
        caught = os.path.join(self.tmp, "fd2.txt")
        saved = os.dup(2)
        try:
            with open(caught, "w", encoding="utf-8") as handle:
                os.dup2(handle.fileno(), 2)
                code, out, err = self.rows("--lines")
        finally:
            os.dup2(saved, 2)
            os.close(saved)
        self.assertEqual((code, out, err), (0, self.train() + FLAGS + "\n", ""))
        with open(caught, encoding="utf-8") as handle:
            self.assertNotIn("made-up probe noise", handle.read())

    def test_g3_grandchild_bound(self):
        """Review 1's F5 (P2): a grandchild that leaves the group, stdout held, does not hold
        `rows` past the bound."""
        self.two()
        tool = os.path.join(self.bin, "agentik-session")
        self.put(tool, "#!/usr/bin/python3\nimport os, sys, time\n"
                       "if os.fork() == 0:\n    os.setsid()\n    time.sleep(60)\n"
                       "    os._exit(0)\ntime.sleep(30)\n")
        os.chmod(tool, 0o755)
        self.patch_bound(0.5)
        start = time.time()
        code, out, err = self.rows("--lines")
        self.assertLess(time.time() - start, scaled(3), "the probe outlived its bound")
        self.assertEqual((code, out), (0, "".join(line + FLAGS + "\n" for line in self.landings())),
                         err)

    def test_g3_branch_twice(self):
        """Review 1's F7 (P8): two ready rows naming one branch keep their landing lines."""
        self.two()
        tip = self.b[0]
        self.row("c1-twin", branch="b1-old")
        self.build("c1-twin", 1, tip)
        self.review("c1-twin", 1, "%s..%s" % (self.base("b1-old")[:7], tip[:7]),
                    ruling="closed")
        twin = os.path.join(self.folder("c1-twin"), "merge.txt")
        self.put(twin, "Merge b1-old: twin\n")
        code, out, err = self.rows("--lines")
        self.assertEqual((code, out), (0, "".join(line + FLAGS + "\n" for line in (
            self.land(self.pear, "b1-old", *self.b), self.land(self.pear, "b1-old", tip, twin),
            self.land(self.pear, "a1-new", *self.a)))), err)
        self.assertEqual(self.probed(), [])


class H4(Burst):
    """The four refusals, each exit 2."""

    def test_h4(self):
        self.ready("a1-ready")
        for argv, words in (
                (("--handbacks", "--lines"), "rows: --handbacks or --lines, one a call"),
                (("check", "--lines"), "rows check takes no --handbacks or --lines"),
                (("check", "--handbacks"), "rows check takes no --handbacks or --lines"),
                (("close", "a1-ready", "--lines"), "rows close takes no --handbacks or --lines"),
                (("close", "a1-ready", "--handbacks"),
                 "rows close takes no --handbacks or --lines")):
            code, out, err = self.rows(*argv)
            self.assertEqual((code, out), (2, ""), argv)
            self.assertIn(words, err, argv)
        for flag in ("--handbacks", "--lines"):
            code, out, err = self.rows("--json", flag)
            self.assertEqual(code, 2, err)
            got = json.loads(out)
            self.assertEqual((got["ok"], got["error"]["code"], got["error"]["message"]),
                             (False, "usage",
                              "rows: --handbacks and --lines print text; leave out --json"))
        self.assertEqual(self.probed(), [])


class H5(Burst):
    """The words: both flags in the help, every line at most 100 characters."""

    def test_h5_help(self):
        out = io.StringIO()
        self.assertEqual(decisions.main(["--help"], out=out, err=io.StringIO()), 0)
        top = out.getvalue()
        out = io.StringIO()
        self.assertEqual(decisions.main(["rows", "--help"], out=out, err=io.StringIO()), 0)
        # ux13 R2: both forms moved from the top help to the verb's
        self.assertIn("rows [check] [--json] [--root DIR] [REPO...]", out.getvalue())
        self.assertIn("rows --handbacks | --lines [--root DIR] [REPO...]", out.getvalue())
        for flag in ("--handbacks", "--lines", "--root DIR"):
            self.assertIn(flag, out.getvalue())
        for text in (top, out.getvalue(), decisions.cli.__doc__, rows_module.__doc__):
            self.assertTrue(all(len(line) <= 100 for line in text.splitlines()), text)
        self.assertEqual(len(KEYS), 22)
