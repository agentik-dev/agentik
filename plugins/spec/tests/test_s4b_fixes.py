"""Two fixes of the allocation found on packet s4b-raise's path: a statements list's `removed`
entry whose `by` lacks the `statement` key is a bad list, and a value holding a lone surrogate
(Unicode category Cs, what a byte that is not UTF-8 becomes in an argument) is no line of text.

Every run of the verb is a child process in a temp home, inside a git checkout the test makes
under its temp folder, with the user's git configuration switched off.
"""

from tests.test_s2_intake import desk
from tests.test_s4a_allocation_check import ALL_BUT_HELD, Check


class TheStatementKey(Check):
    def test_a_by_with_no_statement_key_is_a_bad_list(self):
        self.take(desk(1))
        self.all_to("counter/2.2", ALL_BUT_HELD)
        a = self.stmts("counter", ["1.1"], removed={"2.2": {"record": 3, "kind": "retires"}})
        self.usage("desk", "--statements", a,
                   said="is no agentik.spec.statements/1 object of `agentik spec statements "
                        "--json`")
        a = self.stmts("counter", ["1.1"], removed={"2.2": {"record": 3, "kind": "retires",
                                                            "statement": None}})
        self.assertEqual(self.checked(1, "desk", "--statements", a).splitlines()[0],
                         "allocation: desk: R1.1: not in force: counter/2.2, retired by spec "
                         "record 3")


class TheLoneSurrogate(Check):
    """A byte that is not UTF-8 in an argument is a lone surrogate to Python (category Cs)."""

    BYTE = b"waits for the \xff kiosk"

    def test_the_writer_refuses_a_reason_with_a_byte_that_is_not_utf8(self):
        self.take(desk(1))
        for more in ((), ("--dry-run",), ("--json",)):
            with self.subTest(more=more):
                p = self.denied(2, "desk", "R1.1", "--defer", self.BYTE, *more)
                self.assertIn(b"--defer takes a reason of one line", p.stderr)
                self.assertNotIn(b"Traceback", p.stderr)

    def test_raise_refuses_a_value_with_a_byte_that_is_not_utf8(self):
        self.take(desk(1))
        for argv in (("--from", self.BYTE, "--reason", "b"),
                     ("--from", "a", "--reason", self.BYTE),
                     ("--from", "a", "--reason", "b", "--against", b"R1.\xff"),
                     ("--from", "a", "--reason", "b", "--proposed",
                      b"The desk shall print a \xff slip.")):
            for more in ((), ("--dry-run",), ("--json",)):
                with self.subTest(argv=argv, more=more):
                    before = self.snapshot()
                    p = self.run_tool("raise", "desk", "--kind", "remark", *(argv + more))
                    self.assertEqual(p.returncode, 2, p.stderr)
                    self.assertEqual(len(p.stderr.splitlines()), 1, p.stderr)
                    self.assertIn(b"no byte that is not UTF-8", p.stderr)
                    self.assertEqual(self.snapshot(), before)

    def test_the_reader_refuses_a_deferred_value_holding_a_lone_surrogate(self):
        good = self.line("R1.1", 1, {"statements": ["counter/3.1"]})
        bad = good.replace(b'"statements":["counter/3.1"]', b'"deferred":"a\\ud800b"')
        self.write(self.alog, good + bad)
        with self.assertRaises(self.allocation.Refusal) as caught:
            self.allocation.read_log(self.alog, "desk")
        self.assertIn("line 2's `deferred` is not one line of text", caught.exception.message)
