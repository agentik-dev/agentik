"""Row s1-codex-owner-confirm, R3: `agentik issue send`'s approval is an owner's confirmation, so
it refuses inside an agent's session, Codex among them: a variable of the prefix `CODEX_` or a
process named `codex` above this one, case folded, refuses with exit 2 before any screen. The
table is the inbox's (`MARKERS`, `FAMILIES` less `OWNER_NAMES`, `AGENTS`), imported. A person's
terminal with no agent's mark still reaches the screen. `ps` is a stub on a made-up PATH; the
terminal device is a pseudo-terminal of the test's own."""
import ast
import os
import shutil
import tempfile
import unittest
from unittest import mock

from agentik_suite import inbox, send
from agentik_term import catalogue
from tests.test_s1_codex_confirm import under_parent

DATA = b"A title\n\nThe body.\n"
REAL_OPEN = os.open


class Approve(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="s1-send-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bin = os.path.join(self.tmp, "bin")
        os.mkdir(self.bin)
        self.ps_log = os.path.join(self.tmp, "ps.log")
        self.ancestors("zsh", "login")
        self.master, self.slave = os.openpty()
        self.addCleanup(os.close, self.master)
        self.addCleanup(os.close, self.slave)

        def fake_open(path, flags, *rest):
            if path == "/dev/tty":
                return os.dup(self.slave)
            return REAL_OPEN(path, flags, *rest)

        self.screened = []

        def fake_screen(*args):
            self.screened.append(args)
            return "screened"

        for p in (mock.patch.object(send.os, "open", side_effect=fake_open),
                  mock.patch.object(send, "_screen", side_effect=fake_screen)):
            p.start()
            self.addCleanup(p.stop)

    def ancestors(self, *names):
        """The stub `ps`: this process, then each name as the parent of the one before."""
        rows, pid = [], os.getpid()
        for i, name in enumerate(names):
            rows.append("%d %d %s" % (pid, 900 + i, "python3" if i == 0 else names[i - 1]))
            pid = 900 + i
        rows.append("%d 1 %s" % (pid, names[-1]))
        path = os.path.join(self.bin, "ps")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\necho ran >> '%s'\n/bin/cat <<'EOF'\n%s\nEOF\n"
                     % (self.ps_log, "\n".join(rows)))
        os.chmod(path, 0o755)

    def env(self, **extra):
        return dict({"PATH": self.bin, "HOME": self.tmp, "CLAUDE_CONFIG_DIR": self.tmp}, **extra)

    def approve(self, **extra):
        return send.approve(DATA, "example/repo", "someone", [], self.env(**extra), None)

    def refused(self, mid, **extra):
        with self.assertRaises(send.Refusal) as caught:
            self.approve(**extra)
        self.assertEqual((caught.exception.code, caught.exception.mid), (2, mid))
        self.assertEqual(self.screened, [])

    def test_a_codex_variable_refuses_before_any_screen(self):
        for name in ("CODEX_THREAD_ID", "CODEX_SANDBOX"):
            with self.subTest(name=name):
                self.refused("err.issue.send.inside", **{name: "1"})

    def test_a_codex_ancestor_refuses_before_any_screen(self):
        for agent in ("codex", "Codex", "/opt/x/bin/codex", "-codex"):
            with self.subTest(agent=agent):
                self.ancestors("zsh", agent, "login")
                self.refused("err.issue.send.parent")

    def test_claude_is_still_refused(self):
        self.refused("err.issue.send.inside", CLAUDECODE="1")
        self.ancestors("zsh", "claude", "login")
        self.refused("err.issue.send.parent")

    def test_a_person_with_no_agents_mark_reaches_the_screen(self):
        self.ancestors("zsh", "codexbar", "login")
        self.assertEqual(self.approve(MYCODEX_X="1", CODEXX="1"), "screened")
        self.assertEqual(len(self.screened), 1)
        self.assertTrue(os.path.exists(self.ps_log))

    def test_r6_an_interpreter_whose_argv_cannot_be_read_refuses(self):
        """R6: this process is an interpreter; where its argv cannot be read, send refuses."""
        self.ancestors("zsh", "launchd")
        with mock.patch.object(inbox, "argv_of", lambda pid: None):
            self.refused("err.issue.send.ps")

    def test_the_table_is_the_inboxs_imported(self):
        with mock.patch.object(inbox, "AGENTS", inbox.AGENTS + ("madeupagent",)):
            self.ancestors("zsh", "madeupagent")
            self.refused("err.issue.send.parent")
        with mock.patch.object(inbox, "FAMILIES", inbox.FAMILIES + ("MADEUP_",)):
            self.refused("err.issue.send.inside", MADEUP_X="1")
        with open(send.__file__, encoding="utf-8") as fh:
            text = fh.read()
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                self.assertNotIn(node.value, ("codex", "CODEX_", "CLAUDECODE"))

    def test_the_refusals_name_an_agents_session_not_claude_alone(self):
        found = catalogue.load(os.path.join(os.path.dirname(catalogue.__file__), "messages.md"))
        for mid in ("err.issue.send.inside", "err.issue.send.parent"):
            with self.subTest(mid=mid):
                self.assertNotIn("Claude", found[mid])
                self.assertIn("agent", found[mid])


class RealPs(unittest.TestCase):
    """R4 (review 1 F1): with the real `ps`, a Codex parent shown with its arguments or as an
    interpreter's script refuses before any screen, by the inbox's one reading of a listing."""

    def test_a_codex_parent_with_arguments_or_under_an_interpreter_refuses(self):
        for shown in ("codex exec", "node <dir>/codex", "codex", "Codex"):
            with self.subTest(shown=shown):
                self.assertEqual(under_parent(self, "send", shown), "err.issue.send.parent")

    def test_a_person_reaches_the_screen(self):
        self.assertEqual(under_parent(self, "send"), "screened")
        self.assertEqual(under_parent(self, "send", "codexbar"), "screened")

    def test_r5_a_persons_codex_home_passes(self):
        """R5: `CODEX_HOME` is set in a person's shell as `CLAUDE_CONFIG_DIR` is."""
        self.assertEqual(under_parent(self, "send", None, "CODEX_HOME=/x"), "screened")
        self.assertEqual(under_parent(self, "send", None, "CODEX_HOME=/x", "CODEX_THREAD_ID=t"),
                         "err.issue.send.inside")


    def test_r6_an_interpreters_codex_in_a_folder_with_a_space_refuses(self):
        for which in ("python3", "node"):
            with self.subTest(which=which):
                self.assertEqual(under_parent(self, "send", which + " <dir with space>/codex"),
                                 "err.issue.send.parent")
                self.assertEqual(under_parent(self, "send", which + " <dir with space>/tool"),
                                 "screened")

    def test_send_reads_the_listing_by_the_inboxs_one_copy(self):
        with open(send.__file__, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        used = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
                and isinstance(n.value, ast.Name) and n.value.id == "inbox"}
        self.assertTrue({"PS_ROWS", "ancestry", "_base"} <= used, used)
        defined = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
        self.assertFalse(defined & {"_base", "_interpreter", "_scripts", "hosted"}, defined)


if __name__ == "__main__":
    unittest.main()
