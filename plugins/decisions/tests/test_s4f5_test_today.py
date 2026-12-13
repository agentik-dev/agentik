"""s4f5 (design/packets/s4f5-test-today.md): no test fails because the run crosses
midnight. R1: the tool reads today's date at `common.today()` alone, looked up at call
time. R2: no test module reads the clock at import. The fixtures are d53's (the question of the made-up print daemon `spoold`) and
expire's (a temp repo with a dated NICE_TO_HAVE.md)."""

import ast
import datetime
import glob
import os
import unittest
from unittest import mock

from decisions import common
from tests import test_d53_format2_questions as d53
from tests import test_expire

DAY = datetime.date(2031, 3, 4)
HERE = os.path.dirname(os.path.abspath(__file__))
# A call of one of these reads the clock: `date.today()`, `datetime.now()`, `time.strftime(...)`.
CLOCK = ("today", "now", "utcnow")
TIME = ("strftime", "time", "localtime", "gmtime")


def clock_reads(node):
    """Each call under `node` that reads the clock."""
    for call in ast.walk(node):
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute):
            name, owner = call.func.attr, call.func.value
            if name in CLOCK or (name in TIME and isinstance(owner, ast.Name) and owner.id == "time"):
                yield call


def import_time_reads(path):
    """`path:line` of each module-level assignment in `path` that reads the clock."""
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), path)
    found = []
    for stmt in tree.body:
        if isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            found += ["%s:%d" % (os.path.basename(path), c.lineno) for c in clock_reads(stmt)]
    return found


class R1Answer(d53.Fixture):
    """R1: one patch of `common.today` dates the line `answer` writes."""
    # c3 R1: a decision is prose, so the fixture is the prose form
    PROSE = True

    def test_r1_answer_writes_the_patched_day(self):
        with mock.patch.object(common, "today", return_value=DAY):
            self.made(accept=(3,))
            self.ok(*d53.new_argv())
            self.ok("answer", "4", "--pick", "Keep TCP", "--area", "Transport", "--source",
                    "2027-01-02")
        self.assertEqual(self.read(os.path.join(self.decisions, "answered.md")),
                         "- 4. Diagnostics socket: Keep TCP (2031-03-04; 2027-01-02)\n")


class R1Expire(test_expire.Fixture):
    """R1: one patch of `common.today` sets the day `expire` reads ages against."""

    def test_r1_expire_takes_the_patched_day(self):
        with mock.patch.object(common, "today", return_value=DAY):
            v = self.view()
        self.assertEqual(v["today"], "2031-03-04")
        ages = {e["line"]: e["age"] for e in v["repos"][0]["expired"]}
        self.assertEqual(ages[10], (DAY - test_expire.TODAY).days + 15)


class R2Scan(unittest.TestCase):
    """R2: no module of tests/ reads the clock at import; a fixture fixes the day."""

    def test_r2_no_test_module_reads_the_clock_at_import(self):
        found = []
        for path in sorted(glob.glob(os.path.join(HERE, "*.py"))):
            found += import_time_reads(path)
        self.assertEqual(found, [])

    def test_r2_the_scan_finds_each_form(self):
        source = ("import datetime, time\nA = datetime.date.today().isoformat()\n"
                  "B = datetime.datetime.now()\nC = time.strftime('%Y')\nD = 'today'\n"
                  "def f():\n    return datetime.date.today()\n")
        tree = ast.parse(source)
        self.assertEqual([c.lineno for s in tree.body if isinstance(s, ast.Assign)
                          for c in clock_reads(s)], [2, 3, 4])
