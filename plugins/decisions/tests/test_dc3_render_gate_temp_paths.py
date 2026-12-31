"""dc3-render-gate-temp-paths: a decisions verb puts a file it writes on the owner's
edit-gates list only when the file is user-scoped (hq ADR 124), so a trial `render` into a
scratch folder outside the home folder and any checkout leaves the owner's list unchanged,
wherever the system's temp folder is.

Rows: `r1` the layers that do not change; `r2` the bug at the writing verbs; `r3` the
scratch spellings as a table; `r4` the `render --lint` warning on a stray line of the
owner's list; `b1` and `b2` the batch read's blocks, a home folder's file spelled another way
(letter case, the firmlink, NFD) placed by the file system; `m07` to `m17` the scratch
links that kill its surviving mutants. Every class rests on the hermetic base, with `tempfile.tempdir` pinned to a
folder that holds none of the targets, so the s4f4 temp exemption covers none of them. A
checkout is a folder holding a `.git` folder; no test starts a process. The project is the
made-up spool daemon `spoold`; every path outside the temp folders is made up and never
created."""

import io
import os
import shutil
import signal
import tempfile
from unittest import mock

import decisions
from decisions import render
from decisions.render import BEGIN, END
from tests._timing import scaled
from tests.hermetic import SAMPLE, Hermetic
from tests.test_d48_format2_writes import DRAFTS_PROSE

GATES = os.path.join(".claude", "edit-gates")
MARKED = BEGIN + "\n" + END + "\n"
SAID = "now on the edit-gates list"
# R3: the scratch spellings; none of them exists, and none is a real session's folder
SCRATCH = ("/private/tmp/spoold-scratch/s/1/scratchpad/CLAUDE.md",
           "/tmp/spoold-scratch/s/1/scratchpad/CLAUDE.md",
           "/var/tmp/spoold-scratch/CLAUDE.md",
           "/private/var/tmp/spoold-scratch/CLAUDE.md",
           "/private/var/folders/zz/spoold0000gn/T/spoold/CLAUDE.md",
           "/spoold-nowhere/CLAUDE.md",
           "/private/tmp/spoold-scratch/s/1/scratchpad/decisions/[0-9]*.md")


class Hung(Exception):
    """A call cut by the test's timer; not an `OSError`, which `gate_warnings` drops."""


def no_process(*args, **kwargs):
    raise OSError("a dc3 test starts no process")


class Base(Hermetic):
    """A temp home, and beside it a scratch folder in no checkout; the system's temp folder
    pinned to a third folder that holds neither."""

    def setUp(self):
        super().setUp()
        root = self.root = os.path.realpath(tempfile.mkdtemp(prefix="decisions-dc3-"))
        self.addCleanup(shutil.rmtree, root, True)
        self.scratch = os.path.join(root, "scratch")
        pinned = os.path.join(root, "pinned")
        os.makedirs(self.scratch)
        os.makedirs(pinned)
        for patcher in (mock.patch.object(tempfile, "tempdir", pinned),
                        mock.patch("subprocess.Popen", no_process)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.scratch)
        self.home = os.environ["HOME"]
        self.owner = os.path.join(self.home, GATES)

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)

    def read(self, path):
        with open(path, encoding="utf-8", newline="") as handle:
            return handle.read()

    def lines(self, gates):
        if not os.path.exists(gates):
            return []
        return [line.strip() for line in self.read(gates).splitlines()
                if line.strip() and not line.startswith("#")]

    def lists(self, *roots):
        """Every edit-gates list under `roots` (the home and the scratch by default)."""
        return sorted(os.path.join(d, n) for r in (roots or (self.home, self.scratch))
                      for d, _, names in os.walk(r) for n in names if n == "edit-gates")

    def gate(self, target, base=None):
        """(list written, warning text) of `list_gate` on `target`."""
        err = io.StringIO()
        return render.list_gate(target, err=err, base=base), err.getvalue()

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        code = decisions.main(["--no-input"] + list(argv), out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def ok(self, *argv):
        code, out, err = self.run_cli(*argv)
        self.assertEqual(code, 0, out + err)
        return out

    def lint(self):
        """(exit, the stderr lines naming an edit-gates list) of `render --lint`."""
        ledger = os.path.join(self.scratch, "spoold", "DECISIONS.md")
        if not os.path.exists(ledger):
            os.makedirs(os.path.dirname(ledger))
            shutil.copy(SAMPLE, ledger)
        code, _, err = self.run_cli("render", "--lint", "--ledger", ledger)
        return code, [line for line in err.splitlines() if "edit-gates" in line]


class R1Unchanged(Base):
    """The layers R1 keeps: each passes at the base and after."""

    def test_r1_a_checkout_in_the_scratch_folder_lists_in_its_own_list(self):
        repo = os.path.join(self.scratch, "spoold")
        os.makedirs(os.path.join(repo, ".git"))
        found = self.gate(os.path.join(repo, "decisions", "log.jsonl"))
        self.assertEqual(found, (os.path.join(repo, GATES), ""))
        self.assertEqual(self.lines(found[0]), ["decisions/log.jsonl"])
        self.assertEqual(self.lists(), [found[0]])

    def test_r1_the_owners_folder_lists_in_the_owners_list(self):
        found = self.gate(os.path.join(self.home, ".claude", "CLAUDE.md"))
        self.assertEqual(found, (self.owner, ""))
        self.assertEqual(self.lines(self.owner), ["~/.claude/CLAUDE.md"])

    def test_r1_a_config_folder_outside_home_lists_in_its_own_list(self):
        moved = os.path.join(self.scratch, "conf")
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": moved}):
            found = self.gate(os.path.join(moved, "CLAUDE.md"))
        self.assertEqual(found, (os.path.join(moved, "edit-gates"), ""))
        self.assertEqual(self.lines(found[0]), [os.path.join(moved, "CLAUDE.md")])
        self.assertFalse(os.path.exists(self.owner))

    def test_r1_a_folder_below_home_lists_in_that_folders_list(self):
        folder = os.path.join(self.home, "work", "spoold")
        found = self.gate(os.path.join(folder, "DECISIONS.md"))
        self.assertEqual(found, (os.path.join(folder, GATES), ""))
        self.assertEqual(self.lines(found[0]), ["DECISIONS.md"])
        self.assertFalse(os.path.exists(self.owner))

    def test_r1_with_base_the_folder_layer_lists_in_bases_list(self):
        anchor = os.path.join(self.home, "work", "spoold")
        found = self.gate(os.path.join(anchor, "decisions", "[0-9]*.md"), base=anchor)
        self.assertEqual(found, (os.path.join(anchor, GATES), ""))
        self.assertEqual(self.lines(found[0]), ["decisions/[0-9]*.md"])
        self.assertFalse(os.path.exists(self.owner))

    def test_r1_a_file_directly_in_home_lists_in_the_owners_list(self):
        found = self.gate(os.path.join(self.home, "AGENTS.md"))
        self.assertEqual(found, (self.owner, ""))
        self.assertEqual(self.lines(self.owner), ["~/AGENTS.md"])

    def test_r1_a_test_fixture_folder_is_on_no_list(self):
        for root in (self.home, self.scratch):
            for folder in ("tests", "testdata", "fixtures"):
                target = os.path.join(root, "spoold", folder, "CLAUDE.md")
                with self.subTest(target=target):
                    self.assertEqual(self.gate(target), (None, ""))
        self.assertEqual(self.lists(), [])

    def test_r1_a_scratch_link_into_home_lists_in_the_folders_list(self):
        # a target spelled in the scratch folder whose real path is below the home folder:
        # the folder layer, found from the real path, as at the base
        notes = os.path.join(self.home, "notes")
        os.makedirs(notes)
        link = os.path.join(self.scratch, "notes-link")
        os.symlink(notes, link)
        found = self.gate(os.path.join(link, "CLAUDE.md"))
        self.assertEqual(found, (os.path.join(link, GATES), ""))
        self.assertEqual(self.lines(os.path.join(notes, GATES)), ["CLAUDE.md"])
        self.assertFalse(os.path.exists(self.owner))


class R2Verbs(Base):
    """The bug at the writing verbs: red at the base."""

    def format1(self):
        ledger = os.path.join(self.scratch, "spoold", "DECISIONS.md")
        os.makedirs(os.path.dirname(ledger))
        shutil.copy(SAMPLE, ledger)
        target = os.path.join(self.scratch, "copy", "CLAUDE.md")
        self.write(target, "# Notes\n" + MARKED)
        return ledger, target

    def test_r2_a_format1_render_into_scratch_leaves_an_absent_list_absent(self):
        ledger, target = self.format1()
        code, out, err = self.run_cli("render", "--into", target, "--ledger", ledger)
        self.assertEqual(code, 0, out + err)
        self.assertNotEqual(self.read(target), "# Notes\n" + MARKED)  # the block was written
        self.assertNotIn(SAID, out)
        self.assertEqual(err, "")
        self.assertFalse(os.path.exists(self.owner))
        self.assertEqual(self.lists(), [])

    def test_r2_a_format1_render_into_scratch_keeps_a_held_list_byte_for_byte(self):
        ledger, target = self.format1()
        held = render.GATES_HEAD + "~/.claude/CLAUDE.md\n~/notes/AGENTS.md\n"
        self.write(self.owner, held)
        code, out, err = self.run_cli("render", "--into", target, "--ledger", ledger)
        self.assertEqual(code, 0, out + err)
        self.assertNotIn(SAID, out)
        self.assertEqual(self.read(self.owner), held)

    def format2(self):
        ledger = os.path.join(self.scratch, "spoold", "DECISIONS.md")
        os.makedirs(os.path.dirname(ledger))
        self.ok("init", "--format", "2", "--ledger", ledger)
        if os.path.exists(self.owner):  # the base's init lists them; R2 tests what follows
            os.remove(self.owner)
        folder = os.path.join(os.path.dirname(ledger), "decisions")
        self.write(os.path.join(folder, "proposed", "0003-draft.md"), DRAFTS_PROSE[3])
        return ledger, folder

    def test_r2_a_format2_render_outside_home_lists_nothing_in_the_owners_list(self):
        ledger, _ = self.format2()
        out = self.ok("render", "--ledger", ledger)
        self.assertNotIn(SAID, out)
        self.assertFalse(os.path.exists(self.owner))
        self.assertEqual(self.lists(), [])

    def test_r2_a_format2_accept_outside_home_lists_nothing_in_the_owners_list(self):
        ledger, folder = self.format2()
        out = self.ok("accept", "3", "--source", "s", "--ledger", ledger)
        self.assertTrue(any(n.startswith("0003-") for n in os.listdir(folder)), out)
        self.assertNotIn(SAID, out)
        self.assertFalse(os.path.exists(self.owner))
        self.assertEqual(self.lists(), [])


class R3Table(Base):
    """`list_gate` on each scratch spelling: None, no warning and no list; red at the base."""

    def test_r3_each_scratch_spelling_is_on_no_list(self):
        for target in SCRATCH:
            with self.subTest(target=target):
                self.assertEqual(self.gate(target), (None, ""))
                self.assertFalse(os.path.exists(self.owner))
        self.assertEqual(self.lists(), [])


class R4Lint(Base):
    """`render --lint` names a stray line of the owner's list, on stderr, its exit kept."""

    STRAY = ("/private/tmp/spoold-scratch/s/1/scratchpad/a.md", "/spoold-nowhere/CLAUDE.md")

    def test_r4_two_stray_lines_get_the_new_warning_and_a_checkouts_line_the_old(self):
        before = self.lint()[0]
        repo = os.path.join(self.scratch, "pear")
        os.makedirs(os.path.join(repo, ".git"))
        self.write(self.owner, render.GATES_HEAD + "\n".join(
            self.STRAY + ("~/.claude/CLAUDE.md", os.path.join(repo, "AGENTS.md"))) + "\n")
        code, warned = self.lint()
        self.assertEqual(code, before)
        self.assertEqual(len(warned), 3, warned)
        new = [w for w in warned if "lies outside the home folder and any checkout" in w]
        self.assertEqual(len(new), 2, warned)
        for n, line in zip((4, 5), self.STRAY):
            self.assertIn(
                "edit-gates:%d: `%s` lies outside the home folder and any checkout; no verb "
                "lists such a file, and deleting the line lifts its gate" % (n, line),
                "\n".join(new))
        old = [w for w in warned if w not in new]
        self.assertIn(":7: `%s` lies under " % os.path.join(repo, "AGENTS.md"), old[0])

    def test_r4_a_home_line_a_relative_line_and_a_nul_line_get_none(self):
        self.write(self.owner, "~/elsewhere/x\nrelative/x\n/spoold-nowhere/a\0b\n"
                   "~/.claude/hooks/**\n")
        self.assertEqual(self.lint()[1], [])


class R8HomeRoot(Base):
    """R8: a home of `/` is the root, so every absolute target is below it, as at the base,
    and no answer depends on the working folder. `_gate_line`, `_stray` and `gate_warnings`
    alone: they write nothing, so nothing is written under `/.claude`; R8's red at the first
    build's head. R9: the root is not below itself, so a file directly in it is the owner's
    and `--lint`'s walk up ends there; red at the second build's head."""

    # review 1's two targets, each made up and never created; the base's answer with `HOME`
    # of `/` read as the root, the folder layer
    TARGETS = (("/spoold-nowhere/DECISIONS.md",
                ("/spoold-nowhere/.claude/edit-gates", "DECISIONS.md")),
               ("/opt/spoold/notes/CLAUDE.md",
                ("/opt/spoold/notes/.claude/edit-gates", "CLAUDE.md")))

    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"HOME": "/"})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        self.folders = ("/", self.scratch)

    def answers(self, call):
        """`call()` from each working folder, in order."""
        found = []
        for folder in self.folders:
            os.chdir(folder)
            found.append(call())
        return found

    def test_r8_review_1s_targets_get_the_bases_answer_from_each_working_folder(self):
        for target, base in self.TARGETS:
            with self.subTest(target=target):
                self.assertEqual(self.answers(lambda: render._gate_line(target)),
                                 [base, base])

    def test_r8_a_target_under_a_working_folders_claude_is_not_the_owners(self):
        target = os.path.join(self.scratch, ".claude", "CLAUDE.md")
        self.assertEqual(self.answers(lambda: render._gate_line(target)),
                         [(os.path.join(self.scratch, ".claude", GATES), "CLAUDE.md")] * 2)

    def test_r8_no_absolute_line_is_stray_under_a_home_of_root(self):
        for target, _ in self.TARGETS:
            with self.subTest(target=target):
                self.assertEqual(self.answers(lambda: render._stray(target, "")),
                                 [False, False])

    def test_r9_a_file_directly_in_a_home_of_root_is_the_owners_as_tilde(self):
        # review 2's B2: the home folder itself is not below the home folder
        target = "/spoold-root.md"
        moved = os.path.join(self.scratch, "cfg")
        for config, owner in ((None, "/.claude"), (moved, moved)):
            with self.subTest(config=config):
                if config is not None:
                    os.environ["CLAUDE_CONFIG_DIR"] = config
                self.assertEqual(self.answers(lambda: render._gate_line(target)),
                                 [(os.path.join(owner, "edit-gates"), "~/spoold-root.md")] * 2)
        self.assertFalse(os.path.exists(os.path.join(moved, "edit-gates")))

    def test_r9_lint_ends_under_a_home_of_root_from_each_working_folder(self):
        # review 2's B1: `_lower_layer` walks up from an owner's line and stops at the root;
        # the owner's list is moved to the scratch folder, so nothing is read or written
        # under `/.claude`, and an in-process timer turns a hang into a failure
        moved = os.path.join(self.scratch, "cfg")
        self.write(os.path.join(moved, "edit-gates"), "# list\n/spoold-nowhere/x.md\n")
        os.environ["CLAUDE_CONFIG_DIR"] = moved
        ledger = os.path.join(self.scratch, "DECISIONS.md")

        def hung(signum, frame):
            raise Hung("gate_warnings did not end within %g s" % scaled(5))

        old = signal.signal(signal.SIGALRM, hung)
        self.addCleanup(signal.signal, signal.SIGALRM, old)
        self.addCleanup(signal.setitimer, signal.ITIMER_REAL, 0)

        def lint():
            signal.setitimer(signal.ITIMER_REAL, scaled(5))
            try:
                return render.gate_warnings(ledger)
            except Hung as why:
                return str(why)
            finally:
                signal.setitimer(signal.ITIMER_REAL, 0)
        self.assertEqual(self.answers(lint), [[], []])


FIRMLINK = "/System/Volumes/Data"


def names_the_same(one, other):
    """`one` and `other` both exist and are one file or folder."""
    try:
        return os.path.samefile(one, other)
    except OSError:
        return False


class Spellings(Base):
    """The home folder by other spellings that name it on this volume: its own name in the
    other letter case, and its real path through the `/System/Volumes/Data` firmlink; each
    test skips a spelling the volume does not take. An NFC home beside it, `h\u00f4me`,
    spelled in NFD."""

    def setUp(self):
        super().setUp()
        self.notes = os.path.join(self.home, "notes")
        os.makedirs(self.notes)
        self.agents = os.path.join(self.home, "AGENTS.md")
        self.write(self.agents, "# Agents\n")
        self.nfc = os.path.join(self.root, "h\u00f4me")
        self.nfd = os.path.join(self.root, "ho\u0302me")
        os.makedirs(os.path.join(self.nfc, "notes"))

    def spellings(self, home=None):
        """{name: spelling} of the home folder, the spellings this volume takes alone."""
        home = home or self.home
        found = {"case": os.path.join(os.path.dirname(home),
                                      os.path.basename(home).swapcase()),
                 "firmlink": FIRMLINK + os.path.realpath(home)}
        found = {k: v for k, v in found.items() if v != home and names_the_same(v, home)}
        if not found:
            self.skipTest("this volume takes no other spelling of the home folder")
        return found

    def nfd_home(self):
        if not names_the_same(self.nfd, self.nfc):
            self.skipTest("this volume tells NFD from NFC")

    def expand(self, line, home=None):
        return (home or self.home) + line[1:] if line.startswith("~/") else line

    def clear(self):
        for gates in self.lists(self.home, self.scratch, self.nfc):
            os.remove(gates)


class B1SpelledHome(Spellings):
    """Batch read B1 and its note 6: a target below the home folder, or the home folder or
    the config folder spelled another way, is placed by the file system, never by its
    spelling; red at the third build's head, where each goes on no list."""

    def test_b1_a_target_below_home_spelled_another_way_lists_in_its_folders_list(self):
        for name, home in self.spellings().items():
            for folder in ("notes", os.path.join("new", "deeper")):  # held, then absent
                with self.subTest(spelling=name, folder=folder):
                    target = os.path.join(home, folder, "CLAUDE.md")
                    self.assertEqual(self.gate(target),
                                     (os.path.join(home, folder, GATES), ""))
                    canonical = os.path.join(self.home, folder, GATES)
                    self.assertEqual(self.lines(canonical), ["CLAUDE.md"])
                    self.assertFalse(os.path.exists(self.owner))
                    self.clear()

    def test_b1_a_file_directly_in_home_spelled_another_way_is_the_owners(self):
        for name, home in self.spellings().items():
            with self.subTest(spelling=name):
                found = self.gate(os.path.join(home, "AGENTS.md"))
                self.assertTrue(names_the_same(found[0], self.owner), found)
                lines = self.lines(self.owner)
                self.assertEqual(len(lines), 1, lines)
                self.assertTrue(names_the_same(self.expand(lines[0]), self.agents), lines)
                self.clear()

    def test_b1_the_owners_folder_spelled_another_way_is_the_owners(self):
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        os.makedirs(os.path.join(self.home, ".claude"))
        for name, home in self.spellings().items():
            with self.subTest(spelling=name):
                found = self.gate(os.path.join(home, ".claude", "CLAUDE.md"))
                self.assertTrue(names_the_same(found[0], self.owner), found)
                self.assertEqual(len(self.lines(self.owner)), 1)
                self.assertEqual(self.lists(), [self.owner])
                self.clear()

    def test_b1_home_spelled_another_way_still_places_the_usual_spelling(self):
        for name, home in self.spellings().items():
            with self.subTest(spelling=name), mock.patch.dict(os.environ, {"HOME": home}):
                self.assertEqual(self.gate(os.path.join(self.notes, "CLAUDE.md")),
                                 (os.path.join(self.notes, GATES), ""))
                self.assertEqual(self.lines(os.path.join(self.notes, GATES)), ["CLAUDE.md"])
                found = self.gate(self.agents)
                self.assertTrue(names_the_same(found[0], self.owner), found)
                self.assertEqual(len(self.lines(self.owner)), 1)
                self.clear()

    def test_b1_nfd_and_nfc_spellings_of_home_are_one_folder(self):
        self.nfd_home()
        for home, spelled in ((self.nfc, self.nfd), (self.nfd, self.nfc)):
            with self.subTest(home=ascii(home)), mock.patch.dict(os.environ, {"HOME": home}):
                target = os.path.join(spelled, "notes", "CLAUDE.md")
                self.assertEqual(self.gate(target),
                                 (os.path.join(spelled, "notes", GATES), ""))
                self.assertEqual(self.lines(os.path.join(self.nfc, "notes", GATES)),
                                 ["CLAUDE.md"])
                self.clear()

    def test_b1_a_config_folder_outside_home_spelled_another_way_is_the_owners(self):
        # note 6: the config folder held, then absent below a held folder
        made = os.path.join(self.scratch, "conf")
        os.makedirs(made)
        for config, spelled in ((made, os.path.join(self.scratch, "CONF")),
                                (os.path.join(self.scratch, "Gone", "conf"),
                                 os.path.join(self.scratch, "gONE", "conf"))):
            if not names_the_same(made, os.path.join(self.scratch, "CONF")):
                self.skipTest("this volume tells letter case apart")
            with self.subTest(config=config), \
                    mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": config}):
                found = self.gate(os.path.join(spelled, "CLAUDE.md"))
                self.assertEqual(found, (os.path.join(config, "edit-gates"), ""))
                self.assertEqual(len(self.lines(found[0])), 1)
                self.assertFalse(os.path.exists(self.owner))
                os.remove(found[0])

    def test_b1_an_absent_config_folder_in_nfc_takes_its_nfd_spelling(self):
        self.nfd_home()
        config = os.path.join(self.scratch, "caf\u00e9", "conf")
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": config}):
            found = self.gate(os.path.join(self.scratch, "cafe\u0301", "conf", "CLAUDE.md"))
        self.assertEqual(found, (os.path.join(config, "edit-gates"), ""))
        self.assertFalse(os.path.exists(self.owner))

    def test_b1_an_absent_folder_is_not_below_itself_in_another_spelling(self):
        folder = os.path.join(self.scratch, "Gone", "conf")
        spelled = os.path.join(self.scratch, "gONE", "conf")
        if not names_the_same(self.home, self.spellings().get("case", "")):
            self.skipTest("this volume tells letter case apart")
        self.assertTrue(render._below(os.path.join(spelled, "x.md"), folder))
        self.assertFalse(render._below(spelled, folder))
        self.assertFalse(render._below(folder, folder))

    def test_b1_a_scratch_link_to_home_spelled_another_way_lists_in_the_folders_list(self):
        # the link's own text spells the home folder in the other case, so its real path
        # does too: the real path's folders are matched by the file system as well
        for name, home in self.spellings().items():
            with self.subTest(spelling=name):
                link = os.path.join(self.scratch, "notes-%s" % name)
                os.symlink(os.path.join(home, "notes"), link)
                self.assertEqual(self.gate(os.path.join(link, "CLAUDE.md")),
                                 (os.path.join(link, GATES), ""))
                self.assertEqual(self.lines(os.path.join(self.notes, GATES)), ["CLAUDE.md"])
                self.assertFalse(os.path.exists(self.owner))
                self.clear()

    def test_b1_a_render_into_home_spelled_another_way_lists_and_says_so(self):
        ledger = os.path.join(self.scratch, "spoold", "DECISIONS.md")
        os.makedirs(os.path.dirname(ledger))
        shutil.copy(SAMPLE, ledger)
        for name, home in self.spellings().items():
            with self.subTest(spelling=name):
                target = os.path.join(home, "notes", "CLAUDE.md")
                self.write(target, "# Notes\n" + MARKED)
                out = self.ok("render", "--into", target, "--ledger", ledger)
                self.assertIn(SAID, out)
                self.assertEqual(self.lines(os.path.join(self.notes, GATES)), ["CLAUDE.md"])
                self.clear()


class B2SpelledLint(Spellings):
    """Batch read B2: `render --lint` gives no stray-line warning for a live owner's line
    that names a home folder's or a config folder's file in another spelling, so it never
    tells the owner to lift a working gate; red at the third build's head."""

    def test_b2_an_owners_line_naming_a_home_file_another_way_is_not_stray(self):
        lines = []
        for home in self.spellings().values():
            lines += [os.path.join(home, "notes", "CLAUDE.md"), os.path.join(home, "AGENTS.md")]
        self.write(self.owner, render.GATES_HEAD + "\n".join(lines) + "\n")
        self.assertEqual(self.lint()[1], [])

    def test_b2_an_owners_line_in_nfd_under_an_nfc_home_is_not_stray(self):
        self.nfd_home()
        with mock.patch.dict(os.environ, {"HOME": self.nfc}):
            self.write(os.path.join(self.nfc, GATES), "%s\n%s\n" % (
                os.path.join(self.nfd, "notes", "CLAUDE.md"),
                os.path.join(self.nfd, "AGENTS.md")))
            self.assertEqual(self.lint()[1], [])

    def test_b2_an_owners_line_under_a_config_folder_spelled_another_way_is_not_stray(self):
        config = os.path.join(self.scratch, "conf")
        spelled = os.path.join(self.scratch, "CONF")
        os.makedirs(config)
        if not names_the_same(config, spelled):
            self.skipTest("this volume tells letter case apart")
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": config}):
            self.write(os.path.join(config, "edit-gates"),
                       os.path.join(spelled, "CLAUDE.md") + "\n")
            self.assertEqual(self.lint()[1], [])


class Links(Base):
    """A file link from the scratch folder into a place a verb lists: each passes at the
    third build's head and fails under the batch read's surviving mutant it names."""

    def link(self, real, text="# Notes\n"):
        self.write(real, text)
        spelled = os.path.join(self.scratch, "link-%s" % os.path.basename(real))
        os.symlink(real, spelled)
        return spelled

    def test_m07_a_link_into_a_config_folder_outside_home_is_the_owners(self):
        config = os.path.join(self.scratch, "conf")
        spelled = self.link(os.path.join(config, "CLAUDE.md"))
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": config}):
            found = self.gate(spelled)
        self.assertEqual(found, (os.path.join(config, "edit-gates"), ""))
        lines = self.lines(found[0])
        self.assertEqual([os.path.realpath(line) for line in lines],
                         [os.path.join(config, "CLAUDE.md")])
        self.assertFalse(os.path.exists(self.owner))

    def test_m17_a_link_to_a_file_directly_in_home_is_the_owners(self):
        real = os.path.join(self.home, "AGENTS.md")
        found = self.gate(self.link(real))
        self.assertEqual(found, (self.owner, ""))
        lines = self.lines(self.owner)
        self.assertEqual(len(lines), 1, lines)
        line = self.home + lines[0][1:] if lines[0].startswith("~/") else lines[0]
        self.assertEqual(os.path.realpath(line), os.path.realpath(real))

    def test_m13_an_owners_line_under_a_config_folder_outside_home_is_not_stray(self):
        config = os.path.join(self.scratch, "conf")
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": config}):
            self.write(os.path.join(config, "edit-gates"),
                       os.path.join(config, "CLAUDE.md") + "\n")
            self.assertEqual(self.lint()[1], [])

    def test_m15_m16_an_owners_line_linking_into_a_checkout_is_not_stray(self):
        repo = os.path.join(self.scratch, "pear")
        os.makedirs(os.path.join(repo, ".git"))
        spelled = self.link(os.path.join(repo, "AGENTS.md"))
        self.write(self.owner, spelled + "\n")
        self.assertEqual(self.lint()[1], [])


if __name__ == "__main__":
    import unittest
    unittest.main()
