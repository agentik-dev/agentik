"""Row s2-bash-hook-invalid-cwd, R1 to R4: the Bash hook denies a call whose cwd is a non-empty
string that is not absolute or holds a NUL, before any coverage is read, with a reason naming
the cwd's fault (the owner's ruling `deny`; it overturns F4's pass).

Every case is a payload through `hooks.pre_tool_use` under a temporary home (the Box of
`test_s2_bash_hook`), with `lineguard.check` stubbed to pass, so each refusal shown here is the
cwd check's own. The names are made up and never run.
"""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

from test_s2_bash_hook import HELPER, Box, decision  # noqa: E402

from claude_session import hooks  # noqa: E402

PASSING = "git status"                      # a line every check passes, covered or not
RELATIVE = ("w", "./w", "sub/dir", "../w", "~/w")


def nul_cwd(box) -> str:
    return box.cwd + "\0x"


class RelativeCwdTest(unittest.TestCase):
    """R1: a relative cwd is denied; the same line under an absolute cwd passes."""

    def test_relative_cwd_denied(self):
        with Box() as box:
            for cwd in RELATIVE:
                with self.subTest(cwd=cwd):
                    got, reason = decision(box.run(PASSING, cwd=cwd))
                    self.assertEqual(got, "deny")
                    self.assertIn("cwd", reason)
                    self.assertIn("not an absolute path", reason)
                    self.assertIn("refused", reason)
                    self.assertIn(repr(cwd), reason)

    def test_absolute_cwd_passes(self):
        with Box() as box:
            self.assertNotEqual(decision(box.run(PASSING))[0], "deny")
            self.assertNotEqual(decision(box.run(PASSING, cwd=box.cwd))[0], "deny")

    def test_denied_before_coverage_is_read(self):
        with Box() as box, mock.patch.object(hooks, "_covered",
                                             side_effect=AssertionError("read")) as cov:
            for cwd in ("w", nul_cwd(box)):
                with self.subTest(cwd=cwd):
                    got, reason = decision(box.run("git add -A", cwd=cwd))
                    self.assertEqual(got, "deny")
                    self.assertIn("cwd", reason)
                    self.assertNotIn("guard", reason)
            cov.assert_not_called()


class NulCwdTest(unittest.TestCase):
    """R2: a cwd holding a NUL is denied, the NUL named and shown escaped, never raw."""

    def test_nul_cwd_denied_escaped(self):
        with Box() as box:
            for cwd in (nul_cwd(box), "\0", "w\0"):
                with self.subTest(cwd=cwd):
                    out = box.run(PASSING, cwd=cwd)
                    got, reason = decision(out)
                    self.assertEqual(got, "deny")
                    self.assertIn("cwd", reason)
                    self.assertIn("NUL", reason)
                    self.assertIn("refused", reason)
                    self.assertNotIn("\0", reason)
                    self.assertNotIn("\0", out.get("systemMessage") or "")
                    self.assertIn("\\x00", reason)


class EveryCallerTest(unittest.TestCase):
    """R3: a helper's call and the main session's, whatever lineguard's rules cover."""

    def test_helper_and_main_covered_or_not(self):
        for covered in (True, False):
            with Box(covered=covered) as box:
                for who, more in (("main", {}), ("helper", HELPER)):
                    for cwd in ("w", nul_cwd(box)):
                        with self.subTest(covered=covered, who=who, cwd=cwd):
                            got, reason = decision(box.run(PASSING, cwd=cwd, **more))
                            self.assertEqual(got, "deny")
                            self.assertIn("cwd", reason)
                    with self.subTest(covered=covered, who=who, cwd="absolute"):
                        self.assertNotEqual(decision(box.run(PASSING, **more))[0], "deny")


class MalformedInputTest(unittest.TestCase):
    """Review 1's F1: the cwd test comes before the command is read, so a relative or NUL cwd
    is denied where `tool_input` is absent, is not a dict, or holds a `command` that is not a
    string."""

    ABSENT_INPUT = object()
    INPUTS = (("absent", ABSENT_INPUT), ("string", "git add -A"),
              ("list", ["git", "add", "-A"]), ("command list", {"command": ["git", "add"]}),
              ("command int", {"command": 5}), ("command absent", {}))

    def test_bad_cwd_denied_whatever_the_input(self):
        with Box() as box:
            for name, ti in self.INPUTS:
                for cwd in ("w", nul_cwd(box)):
                    for more in ({}, HELPER):
                        with self.subTest(input=name, cwd=cwd, helper=bool(more)):
                            payload = {"session_id": "s1", "transcript_path": "/t.jsonl",
                                       "hook_event_name": "PreToolUse", "tool_name": "Bash",
                                       "tool_use_id": "toolu_1", "cwd": cwd, **more}
                            if ti is not self.ABSENT_INPUT:
                                payload["tool_input"] = ti
                            got, reason = decision(hooks.pre_tool_use(payload, box.env))
                            self.assertEqual(got, "deny")
                            self.assertIn("cwd", reason)
                            self.assertIn("refused", reason)


class NothingElseMovesTest(unittest.TestCase):
    """R4: an empty-string cwd, an absent cwd and a non-string cwd keep today's result: no
    coverage is read, so a sweep line passes, and the recursive `rm` check still refuses."""

    def _run(self, box, command, cwd, **more):
        if cwd is ABSENT:
            payload = {"session_id": "s1", "transcript_path": "/t.jsonl",
                       "hook_event_name": "PreToolUse", "tool_name": "Bash",
                       "tool_input": {"command": command}, "tool_use_id": "toolu_1", **more}
            return hooks.pre_tool_use(payload, box.env)
        return box.run(command, cwd=cwd, **more)

    def test_empty_absent_non_string_keep_todays_result(self):
        with Box() as box:
            before = os.getcwd()
            os.chdir(Path(box.cwd).parent)
            try:
                for cwd in ("", ABSENT, None, 5, ["w"], {"w": 1}):
                    for more in ({}, HELPER):
                        with self.subTest(cwd=cwd, helper=bool(more)):
                            for line in (PASSING, "git add -A"):
                                got, reason = decision(self._run(box, line, cwd, **more))
                                self.assertNotEqual(got, "deny", reason)
                            got, reason = decision(self._run(box, "rm -rf $X", cwd, **more))
                            self.assertEqual(got, "deny")
                            self.assertNotIn("cwd", reason)
                            payload = {"tool_input": {"command": PASSING}, **more}
                            if cwd is not ABSENT:
                                payload["cwd"] = cwd
                            self.assertIsNone(hooks._bash_checks(payload, box.env))
            finally:
                os.chdir(before)


ABSENT = object()


if __name__ == "__main__":
    unittest.main()
