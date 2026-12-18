"""Row s2-bash-hook-invalid-cwd, R1 to R4: the Bash hook denies a call whose cwd is a non-empty
string that is not absolute or holds a NUL, before any coverage is read, with a reason naming
the cwd's fault (the owner's ruling `deny`; it overturns F4's pass).

Row s3-bash-hook-cwd-empty, R1 to R4: an empty cwd and a present cwd that is not a string are
denied the same way, and a missing absolute cwd reads the coverage of its nearest existing
parent.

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

from claude_session import hooks, lineguard  # noqa: E402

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


class EmptyOrNonStringCwdTest(unittest.TestCase):
    """Row s3-bash-hook-cwd-empty R1, R2: an empty cwd is denied, the reason naming it empty, and
    a present cwd that is not a string is denied, the reason naming its type, for the main
    session and a helper, with or without a command."""

    NON_STRINGS = ((5, "int"), (0, "int"), (1.5, "float"), (["w"], "list"), ([], "list"),
                   ({"w": 1}, "dict"), ({}, "dict"), (True, "bool"), (False, "bool"))

    def _denied(self, box, cwd, *said):
        for more in ({}, HELPER):
            for ti in ({"command": PASSING}, {"command": "git add -A"}, {}):
                with self.subTest(cwd=cwd, helper=bool(more), tool_input=ti):
                    got, reason = decision(box.run(PASSING, cwd=cwd, tool_input=ti, **more))
                    self.assertEqual(got, "deny")
                    for word in ("agentik-session: refused a Bash call", "cwd", *said):
                        self.assertIn(word, reason)
                    self.assertNotIn("sweep", reason)

    def test_empty_cwd_denied(self):
        with Box() as box:
            self._denied(box, "", "empty")

    def test_non_string_cwd_denied(self):
        with Box() as box:
            for cwd, kind in self.NON_STRINGS:
                self._denied(box, cwd, "not a string", kind)


class MissingCwdTest(unittest.TestCase):
    """Row s3-bash-hook-cwd-empty R3: a missing absolute cwd reads the coverage of its nearest
    existing parent (audit 3's probe), and is never refused for being missing."""

    def test_sweep_denied_before_and_after_the_folder_is_removed(self):
        with Box() as box:
            sub = Path(box.cwd) / "sub"
            sub.mkdir()
            for state in ("existing", "removed"):
                if state == "removed":
                    sub.rmdir()
                for cwd in (str(sub), str(sub) + "/"):
                    with self.subTest(state=state, cwd=cwd):
                        got, reason = decision(box.run("git add -A", cwd=cwd))
                        self.assertEqual(got, "deny")
                        self.assertIn("the sweep check", reason)
                        got, reason = decision(box.run("git push origin main", cwd=cwd, **HELPER))
                        self.assertEqual(got, "deny")
                        self.assertIn("a helper never pushes", reason)
                        self.assertNotEqual(decision(box.run(PASSING, cwd=cwd))[0], "deny")

    def test_walk_passes_every_missing_parent_and_is_lexical(self):
        with Box() as box:
            link = Path(box.cwd) / "link"
            link.symlink_to(Path(box.cwd).parent / "nowhere")
            for cwd in (box.cwd + "/a/b/c", str(link), str(link / "d")):
                with self.subTest(cwd=cwd):
                    self.assertEqual(decision(box.run("git add -A", cwd=cwd))[0], "deny")

    def test_line_guard_reads_the_same_coverage(self):
        """The Box stubs `lineguard.check`, so its judge is called by itself."""
        with Box() as box:
            sub = Path(box.cwd) / "sub"
            payload = {"cwd": str(sub), "tool_input": {"command": "git add -A"}}
            sub.mkdir()
            there = lineguard._judge(payload, box.env, "git add -A")
            sub.rmdir()
            self.assertEqual([hit[:3] for hit in there], [("sweep", "Commits", box.cwd)])
            self.assertEqual(lineguard._judge(payload, box.env, "git add -A"), there)

    def test_missing_outside_any_checkout_reads_no_coverage(self):
        with Box() as box:
            for cwd in (str(Path(box.cwd).parent / "gone" / "x"), "/no-such-folder-here/x"):
                for more in ({}, HELPER):
                    for line in (PASSING, "git add -A", "git push origin main"):
                        with self.subTest(cwd=cwd, helper=bool(more), line=line):
                            got, reason = decision(box.run(line, cwd=cwd, **more))
                            self.assertNotEqual(got, "deny", reason)

    def test_missing_in_an_uncovered_checkout_passes(self):
        with Box(covered=False) as box:
            self.assertNotEqual(decision(box.run("git add -A", cwd=box.cwd + "/gone"))[0], "deny")

    def test_only_the_cwd_walks(self):
        """R4: `lineguard.top_of` answers as before for a missing folder, so a missing folder
        the line names, and the `guard` verb's, read no coverage."""
        with Box() as box:
            gone, away = box.cwd + "/gone", str(Path(box.cwd).parent)
            self.assertIsNone(lineguard.top_of(gone, {}))
            for line in ("git -C %s add -A" % gone, "cd %s && git add -A" % gone):
                with self.subTest(line=line):
                    self.assertNotEqual(decision(box.run(line, cwd=away))[0], "deny")


class NothingElseMovesTest(unittest.TestCase):
    """R4: an absent cwd and a null one keep today's result: no coverage is read, so a sweep
    line passes, and the recursive `rm` check still refuses."""

    def _run(self, box, command, cwd, **more):
        if cwd is ABSENT:
            payload = {"session_id": "s1", "transcript_path": "/t.jsonl",
                       "hook_event_name": "PreToolUse", "tool_name": "Bash",
                       "tool_input": {"command": command}, "tool_use_id": "toolu_1", **more}
            return hooks.pre_tool_use(payload, box.env)
        return box.run(command, cwd=cwd, **more)

    def test_absent_and_null_keep_todays_result(self):
        with Box() as box:
            before = os.getcwd()
            os.chdir(Path(box.cwd).parent)
            try:
                for cwd in (ABSENT, None):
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

    def test_absent_cwd_with_no_command_passes(self):
        """n248: the no-command payloads of `MalformedInputTest`, with no cwd or a null one."""
        with Box() as box:
            for name, ti in MalformedInputTest.INPUTS:
                for cwd in (ABSENT, None):
                    for more in ({}, HELPER):
                        with self.subTest(input=name, null=cwd is None, helper=bool(more)):
                            payload = {"session_id": "s1", "transcript_path": "/t.jsonl",
                                       "hook_event_name": "PreToolUse", "tool_name": "Bash",
                                       "tool_use_id": "toolu_1", **more}
                            if cwd is not ABSENT:
                                payload["cwd"] = cwd
                            if ti is not MalformedInputTest.ABSENT_INPUT:
                                payload["tool_input"] = ti
                            got, reason = decision(hooks.pre_tool_use(payload, box.env))
                            self.assertNotEqual(got, "deny", reason)
                            self.assertIsNone(hooks._bash_checks(payload, box.env))


ABSENT = object()


if __name__ == "__main__":
    unittest.main()
