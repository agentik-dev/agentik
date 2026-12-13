"""c1-proof-out: `trace`, `milestone` and their readers leave the tool. R1 the verbs, R2
the modules, R3 audit's tag, R4 the log."""

import importlib.util
import io
import json
import os
import re

import decisions
from decisions import adrlog, audit, cli, plug
from tests.test_d47_format2_reads import Base

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugin",
                   "lib", "decisions")
GONE = ("trace", "milestone", "gherkin", "cucumber", "results")
WORD = re.compile(r"\b(trace|milestone)\b")
# R4: a log shaped as cli-base's: one milestone-open and one milestone-accept line, made up
OPEN = {"event": "milestone-open", "milestone": 0, "date": "2026-01-05", "title": "First"}
ACCEPT = {"event": "milestone-accept", "milestone": 0, "date": "2026-01-06",
          "digest": "sha256:" + "0" * 64, "source": "the owner",
          "commits": {"features": None}, "log": 0, "proven": []}


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    code = decisions.main(["--no-input"] + list(argv), out=out, err=err)
    return code, out.getvalue(), err.getvalue()


class R1Verbs(Base):
    """R1: `trace`, `milestone` and `log --milestone` leave the parser and the help."""
    # c3 R1: a decision is prose, so the fixture is the prose form
    PROSE = True

    def ledgers(self):
        """A format-2 ledger, then a format-1 ledger."""
        two = os.path.join(self.repo(), "DECISIONS.md")
        one = os.path.join(self.tmp, "one.md")
        self.write(one, "# Decisions\n")
        return two, one

    def test_r1_the_verbs_and_flag_exit_2_as_unknown_on_either_format(self):
        for ledger in self.ledgers():
            for argv, said in ((["trace"], "no verb 'trace'"),
                               (["trace", "--lint"], "no verb 'trace'"),
                               (["milestone", "open", "1"], "no verb 'milestone'"),
                               (["log", "--milestone", "0"],
                                "unrecognized arguments: --milestone")):
                code, out, err = run_cli(argv[0], "--ledger", ledger, *argv[1:])
                self.assertEqual((code, out), (2, ""), (ledger, argv, err))
                self.assertIn(said, err, (ledger, argv))

    def test_r1_the_tables_name_neither_verb(self):
        for table in (cli.SUMMARY, cli.DETAIL, cli.EXITS):
            self.assertNotIn("trace", table)
            self.assertNotIn("milestone", table)
        grouped = [verb for _, verbs, _ in cli.GROUPS for verb in verbs]
        self.assertNotIn("trace", grouped)
        self.assertNotIn("milestone", grouped)
        self.assertNotIn("milestone", cli.TITLED)
        self.assertNotIn("trace", dict((n, s) for n, _, s in cli.GROUPS)["adr"])
        self.assertNotIn("--milestone", cli.DETAIL["log"])
        self.assertIsNone(WORD.search(" ".join(text for _, text in cli.EXITS["log"])))

    def test_r1_describe_json_lists_neither_verb(self):
        code, out, err = run_cli("describe", "--json")
        self.assertEqual((code, err), (0, ""))
        names = [verb["name"] for verb in json.loads(out)["verbs"]]
        self.assertNotIn("trace", names)
        self.assertNotIn("milestone", names)
        self.assertEqual(names, list(plug._subparsers(cli.build_parser()).choices))

    def test_r1_the_top_help_and_each_group_page_name_neither(self):
        for argv in [["help"], ["--help"]] + [["help", name] for name, _, _ in cli.GROUPS]:
            code, out, err = run_cli(*argv)
            self.assertEqual((code, err), (0, ""), argv)
            self.assertIsNone(WORD.search(out), (argv, WORD.findall(out)))

    def test_r1_log_names_no_milestone_in_its_help(self):
        code, out, err = run_cli("help", "log")
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("--milestone", out)


class R2Modules(Base):
    """R2: the five modules leave, and no staying module imports one."""

    def test_r2_the_five_modules_are_gone(self):
        for name in GONE:
            self.assertIsNone(importlib.util.find_spec("decisions." + name), name)
            self.assertFalse(os.path.exists(os.path.join(LIB, name + ".py")), name)

    def test_r2_no_staying_module_imports_one(self):
        imported = re.compile(r"^\s*(?:from \. import|from \.(%s) import|import decisions\.)"
                              % "|".join(GONE))
        for each in sorted(os.listdir(LIB)):
            if not each.endswith(".py"):
                continue
            with open(os.path.join(LIB, each), encoding="utf-8") as handle:
                for number, line in enumerate(handle, 1):
                    if not imported.match(line):
                        continue
                    names = re.split(r"[\s,]+", line.split("import", 1)[1].strip())
                    for name in GONE:
                        self.assertNotIn(name, names, "%s:%d" % (each, number))
                        self.assertNotIn("from .%s " % name, line, "%s:%d" % (each, number))


class R3Tag(Base):
    """R3: audit reads the tag that cites an ADR itself: `tag-adr`, `adr` by default; a
    front matter trace refused at the pin yields None."""

    def tag(self, front):
        return audit.adr_tag("---\nformat: 2\n%s---\n# Decisions\n" % front, self.tmp)

    def test_r3_audit_imports_no_removed_module(self):
        for name in GONE:
            self.assertFalse(name in vars(audit), name)

    def test_r3_the_tag_is_the_key_or_adr(self):
        self.assertEqual(self.tag(""), "adr")
        self.assertEqual(self.tag("tag-adr: req\n"), "req")
        self.assertEqual(self.tag("tag-adr: req\ntag-milestone: ms\nfeatures: specs, more\n"),
                         "req")

    def test_r3_a_front_matter_refused_at_the_pin_yields_none(self):
        for front in ("tag-adr: Req\n", "tag-adr: 9x\n", "tag-pending: adr\n",
                      "tag-adr: req\ntag-manual: req\n", "tag-pending: adr-wait\n",
                      "tag-reverses: un\ntag-manual: un-done\n", "features: /abs\n",
                      "features: a,b\n", "features: a, a\n", "features: \n"):
            self.assertIsNone(self.tag(front), front)


class R4Log(Base):
    """R4: the fold and the lint read past a milestone line; its own lint and views leave."""
    # c3 R1: a decision is prose, so the fixture is the prose form
    PROSE = True

    def milestones(self):
        """The fixture with cli-base's two milestone lines after its first ADR line,
        rendered; cwd in the repo."""
        repo = self.repo()
        path = os.path.join(self.decisions, adrlog.LOG)
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        accept = dict(ACCEPT, log=2)
        lines[1:1] = [adrlog.line(OPEN), adrlog.line(accept)]
        self.write(path, "\n".join(lines) + "\n")
        code, out, err = run_cli("render")
        self.assertEqual(code, 0, out + err)
        return repo

    def test_r4_render_check_and_the_lint_exit_0(self):
        self.milestones()
        for argv in (["render", "--check"], ["render", "--lint"]):
            code, out, err = run_cli(*argv)
            self.assertEqual(code, 0, (argv, out, err))

    def test_r4_read_accepts_both_lines_and_the_fold_reads_past_them(self):
        self.milestones()
        events = adrlog.read(os.path.join(self.decisions, adrlog.LOG))
        self.assertEqual([e["event"] for e in events[1:3]],
                         ["milestone-open", "milestone-accept"])
        state = adrlog.fold(self.decisions)
        self.assertFalse(hasattr(state, "milestones"))
        self.assertEqual(sorted(state.adrs), [1, 3, 5, 9, 11])

    def test_r4_log_n_prints_its_adrs_lines(self):
        self.milestones()
        code, out, err = run_cli("log", "3")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out, out)
        self.assertIn(" accept ADR 3 ", out.splitlines()[0])
        self.assertNotIn("milestone", out)

    def test_r4_the_milestone_lint_and_views_leave(self):
        for name in ("_milestones", "rebuilt", "before"):
            self.assertFalse(hasattr(adrlog, name), name)
            self.assertNotIn(name, adrlog.__all__)

    def test_r4_a_second_accept_is_no_lint_problem(self):
        """The milestone lint leaves: a milestone accepted twice no longer fails the lint."""
        self.milestones()
        path = os.path.join(self.decisions, adrlog.LOG)
        adrlog.append(path, dict(ACCEPT, log=2))
        code, out, err = run_cli("render", "--check")
        self.assertEqual(code, 0, out + err)
