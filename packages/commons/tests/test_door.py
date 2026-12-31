"""bin/agentik hands every line it has no tool for to agentik-harness first, falling back to
agentik-suite (packet ak2 R2, R4; packet sc13-door R1 to R6; design/45): a first word with an
agentik-<word> goes to that tool, anything else goes to the control plane as typed, bare
included; the door looks on PATH, then in its own folder; with neither installed it answers
--version, help and a name itself, with usage and recovery details. Each run is the door with an
env of exactly HOME (a temp folder) and PATH (folders of made-up stubs, then /usr/bin:/bin)."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOOR = ROOT / "bin" / "agentik"
SYSTEM = "/usr/bin:/bin"
# a stub prints its own name, then each arg between brackets, then exits with {code}
STUB = '#!/bin/sh\nprintf "%s" "${{0##*/}}"\nfor a in "$@"; do printf "[%s]" "$a"; done\necho\nexit {code}\n'
ENTRY = "agentik-dev/agentik"
NEXT_CMD = "git clone https://github.com/%s && agentik/plugins/harness/setup" % ENTRY
NEXT = "  next\n    %s" % NEXT_CMD
FIX = "  fix\n    %s" % NEXT_CMD
FORMER_CLONES = ("agentik-commons/setup", "agentik-harness/setup")
USAGE_SPEC = "agentik [<verb or tool> [args...]] | agentik help [<verb or tool>] | agentik --version"
USAGE = "usage: " + USAGE_SPEC
USAGE_CARD = (
    "x agentik     invalid arguments\n"
    "  usage       %s\n"
    "  changed     nothing ran\n"
    "  fix\n"
    "    agentik help\n" % USAGE_SPEC
)
SETUP = "#!/bin/sh\necho setup ran\n"


def not_a_name(arg):
    return (
        "x agentik     %s is not a valid tool name\n"
        "  expected    lowercase ASCII letters, digits and hyphens\n"
        "  changed     nothing ran\n"
        "  fix\n"
        "    agentik help\n" % arg
    )


def missing_card(name, fix=FIX):
    return (
        "x agentik     %s is not installed\n"
        "  detail      agentik suite is not installed\n"
        "  changed     nothing ran\n"
        "%s\n" % (name, fix)
    )


class DoorTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.realpath(tmp.name)
        self.stubs = os.path.join(self.home, "stubs")
        os.mkdir(self.stubs)

    def stub(self, name, code=0, folder=None):
        path = os.path.join(folder or self.stubs, name)
        with open(path, "w") as fh:
            fh.write(STUB.format(code=code))
        os.chmod(path, 0o755)
        return path

    def run_door(self, *args, path=None, door=DOOR, cwd=None):
        env = {"HOME": self.home, "PATH": path or "%s:%s" % (self.stubs, SYSTEM),
               "XDG_CACHE_HOME": os.path.join(self.home, "cache")}
        p = subprocess.run([str(door), *args], capture_output=True, text=True, env=env, timeout=60,
                           cwd=cwd or self.home)
        return p.returncode, p.stdout, p.stderr

    def placed(self):
        """A folder off PATH that holds a copy of the door."""
        folder = os.path.join(self.home, "placed")
        os.mkdir(folder)
        door = shutil.copy(str(DOOR), os.path.join(folder, "agentik"))
        return folder, door

    # acceptance 1
    def test_1_every_flag_first_and_a_word_with_no_tool_reach_the_suite(self):
        self.stub("agentik-suite", code=5)
        for args in (("--version",), ("--version", "--json"), ("--json",), ("--no-color", "doctor"),
                     ("help", "--json"), ("help", "doctor", "extra"), ("--help", "--version"),
                     ("Config",), ("-q",), ("a_b", "x"), ("setup", "--dry-run"), ("nosuch", "a b", "")):
            want = "agentik-suite" + "".join("[%s]" % a for a in args) + "\n"
            self.assertEqual(self.run_door(*args), (5, want, ""), args)

    # acceptance 3
    def test_3_bare_reaches_the_suite_with_no_word(self):
        self.stub("agentik-suite", code=5)
        self.assertEqual(self.run_door(), (5, "agentik-suite\n", ""))
        for args in (("help",), ("-h",), ("--help",)):
            self.assertEqual(self.run_door(*args), (5, "agentik-suite[%s]\n" % args[0], ""), args)

    # acceptance 4
    def test_4_the_suite_beside_the_door_off_path(self):
        folder, door = self.placed()
        self.stub("agentik-suite", code=6, folder=folder)
        self.assertEqual(self.run_door("doctor", path=SYSTEM, door=door), (6, "agentik-suite[doctor]\n", ""))
        self.assertEqual(self.run_door(path=SYSTEM, door=door), (6, "agentik-suite\n", ""))
        self.stub("agentik-suite", code=7)
        self.assertEqual(self.run_door("doctor", door=door), (7, "agentik-suite[doctor]\n", ""))
        # started by its name from PATH, the door's own folder is that PATH entry
        code, out, _ = self.run_door("doctor", path="%s:%s" % (folder, SYSTEM), door="agentik")
        self.assertEqual((code, out), (6, "agentik-suite[doctor]\n"))

    # acceptance 5
    def test_5_a_tool_beside_the_door_off_path(self):
        folder, door = self.placed()
        self.stub("agentik-x", code=4, folder=folder)
        self.assertEqual(self.run_door("x", "a b", path=SYSTEM, door=door), (4, "agentik-x[a b]\n", ""))
        self.assertEqual(self.run_door("help", "x", path=SYSTEM, door=door), (4, "agentik-x[--help]\n", ""))
        self.stub("agentik-x", code=8)
        self.assertEqual(self.run_door("x", door=door), (8, "agentik-x\n", ""))

    # acceptance 6
    def test_6_no_suite_a_name_with_no_tool_and_the_next_line_runs(self):
        for args in (("nosuch",), ("nosuch", "--x", "y"), ("help", "nosuch")):
            self.assertEqual(self.run_door(*args), (3, "", missing_card("nosuch")), args)
        # the copy-safe fix line, pasted into a shell in any folder: a stub git that makes the clone
        with open(os.path.join(self.stubs, "git"), "w") as fh:
            fh.write('#!/bin/sh\n[ "$1 $2" = "clone https://github.com/%s" ] || exit 9\n'
                     'mkdir -p agentik/plugins/harness && printf "#!/bin/sh\\nexit 0\\n" > agentik/plugins/harness/setup\n'
                     'chmod +x agentik/plugins/harness/setup\n' % ENTRY)
        os.chmod(os.path.join(self.stubs, "git"), 0o755)
        work = os.path.join(self.home, "anywhere")
        os.mkdir(work)
        p = subprocess.run(["sh", "-c", NEXT_CMD], cwd=work, capture_output=True, text=True,
                           env={"HOME": self.home, "PATH": "%s:%s" % (self.stubs, SYSTEM)}, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(os.path.isfile(os.path.join(work, "agentik", "plugins", "harness", "setup")))

    # acceptance 7
    def test_7_no_suite_the_doors_own_answers(self):
        for args in ((), ("help",), ("-h",), ("--help",)):
            code, out, err = self.run_door(*args)
            self.assertEqual((code, err), (0, NEXT + "\n"), args)
            self.assertTrue(out.startswith(USAGE + "\n"), args)
            self.assertIn("no agentik-* tool on PATH", out)
        self.assertEqual(self.run_door("--version"), (0, "agentik 0.6.0 (no suite installed)\n", ""))
        for args in (("--json",), ("--version", "--json"), ("-q", "x"), ("help", "--json"),
                     ("help", "x", "y")):
            self.assertEqual(self.run_door(*args), (2, "", USAGE_CARD), args)
        for word in ("Config", "a_b", "x.y", "Z-9"):
            self.assertEqual(self.run_door(word), (2, "", not_a_name(word)), word)
            self.assertEqual(self.run_door("help", word), (2, "", not_a_name(word)), word)
        for word in ("\x1b[31mred", "a b", "x/y", "", "é", "x\ny", "x;y"):
            code, out, err = self.run_door(word)
            self.assertEqual((code, out, err), (2, "", not_a_name("that argument")), repr(word))

    # acceptance 8
    def test_8_a_tool_on_path_still_wins(self):
        self.stub("agentik-suite")
        self.stub("agentik-x", code=4)
        self.assertEqual(self.run_door("x", "a b", ""), (4, "agentik-x[a b][]\n", ""))
        self.assertEqual(self.run_door("help", "x")[:2], (4, "agentik-x[--help]\n"))
        self.assertEqual(self.run_door("help", "--json", "x", "y")[:2], (4, "agentik-x[--help]\n"))
        self.assertEqual(self.run_door("help", "y")[:2], (0, "agentik-suite[help][y]\n"))
        self.assertEqual(self.run_door("suite", "config")[:2], (0, "agentik-suite[config]\n"))

    # acceptance 9
    def test_9_the_door_shape_and_version(self):
        data = DOOR.read_bytes()
        self.assertTrue(os.access(DOOR, os.X_OK))
        self.assertEqual(subprocess.run(["sh", "-n", str(DOOR)]).returncode, 0)
        self.assertLess(len(data.splitlines()), 120)
        self.assertRegex(data.decode("ascii"), r"(?m)^VERSION=0\.6\.0$")
        self.assertFalse(re.search(rb"[^\t\n\x20-\x7e]", data), "an escape byte or a mark")

    def unset_path(self, shell):
        """The door under SHELL with no PATH in its env, started by its path from a folder that
        holds a stub tool and a stub suite; with the shell's own lookup of the tool there."""
        _, door = self.placed()
        here = os.path.join(self.home, "here")
        os.mkdir(here)
        self.stub("agentik-x", code=4, folder=here)
        self.stub("agentik-suite", code=5, folder=here)
        env = {"HOME": self.home}
        own = subprocess.run([shell, "-c", "command -v agentik-x"], cwd=here, env=env,
                             capture_output=True, text=True, timeout=60)
        p = subprocess.run([shell, door, "x"], cwd=here, env=env, capture_output=True, text=True,
                           timeout=60)
        return own.returncode == 0, (p.returncode, p.stdout, p.stderr)

    # review 1 F2: an unset PATH is searched as nothing
    def test_f2_an_unset_path_under_ksh(self):
        ksh = shutil.which("ksh", path=SYSTEM)
        if not ksh:
            self.skipTest("no ksh on this machine")
        own, got = self.unset_path(ksh)
        self.assertFalse(own, "ksh's own lookup finds nothing with PATH unset")
        self.assertEqual(got, (3, "", missing_card("x")))

    def test_f2_an_unset_path_under_bin_sh(self):
        own, got = self.unset_path("/bin/sh")
        if own:  # the shell set a PATH of its own that reaches the folder: the door agrees
            self.assertEqual(got[:2], (4, "agentik-x\n"))
        else:
            self.assertEqual(got[0], 3)
        # an empty PATH keeps the pin's meaning, the current folder
        here = os.path.join(self.home, "here")
        self.assertEqual(self.run_door("x", path=":", cwd=here)[:2], (4, "agentik-x\n"))

    # review 1 F3: a found path that opens with `-`
    def test_f3_a_folder_that_starts_with_a_dash(self):
        os.mkdir(os.path.join(self.home, "-x"))
        os.mkdir(os.path.join(self.home, "-l"))
        self.stub("agentik-x", code=4, folder=os.path.join(self.home, "-x"))
        self.stub("agentik-suite", code=5, folder=os.path.join(self.home, "-l"))
        path = "-x:-l:" + SYSTEM
        self.assertEqual(self.run_door("x", "a", path=path, cwd=self.home), (4, "agentik-x[a]\n", ""))
        self.assertEqual(self.run_door("doctor", path=path, cwd=self.home), (5, "agentik-suite[doctor]\n", ""))
        # the door's own folder, started by a path that opens with `-`
        shutil.copy(str(DOOR), os.path.join(self.home, "-x", "agentik"))
        p = subprocess.run(["/bin/sh", "--", "-x/agentik", "x"], cwd=self.home, capture_output=True,
                           text=True, env={"HOME": self.home, "PATH": SYSTEM}, timeout=60)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (4, "agentik-x\n", ""))

    # review 1 F4: the list shows no folder that holds a byte a terminal reads
    def test_f4_the_list_shows_no_escape_byte(self):
        odd = os.path.join(self.home, "odd\x1b[31m dir")
        os.mkdir(odd)
        door = shutil.copy(str(DOOR), os.path.join(odd, "agentik"))
        self.stub("agentik-x", folder=odd)
        self.stub("agentik-y")
        for path in (SYSTEM, "%s:%s" % (odd, SYSTEM)):
            code, out, err = self.run_door(path=path, door=door)
            self.assertEqual(code, 0, err)
            self.assertNotIn("\x1b", out + err, path)
            rows = [line.split(None, 1) for line in out.splitlines() if line.startswith("  ")]
            self.assertEqual(rows, [["x", "that folder"]], path)
        code, out, _ = self.run_door(path="%s:%s" % (self.stubs, SYSTEM), door=door)
        rows = [line.split(None, 1) for line in out.splitlines() if line.startswith("  ")]
        self.assertEqual(rows, [["y", os.path.join(self.stubs, "agentik-y")], ["x", "that folder"]])

    def test_harness_is_preferred_over_suite_with_fallback(self):
        self.stub("agentik-harness", code=4)
        self.stub("agentik-suite", code=5)
        self.stub("agentik-x", code=6)
        # bare, flags, help fallback, and unknown verbs go to agentik-harness first
        self.assertEqual(self.run_door(), (4, "agentik-harness\n", ""))
        for args in (("--version",), ("--help",), ("help",), ("help", "doctor"), ("doctor",),
                     ("status", "--json"), ("setup", "--dry-run"), ("Config",), ("--json",)):
            want = "agentik-harness" + "".join("[%s]" % a for a in args) + "\n"
            self.assertEqual(self.run_door(*args), (4, want, ""), args)
        # named tools still win, including explicit `suite` and `harness`
        self.assertEqual(self.run_door("x", "a"), (6, "agentik-x[a]\n", ""))
        self.assertEqual(self.run_door("help", "x"), (6, "agentik-x[--help]\n", ""))
        self.assertEqual(self.run_door("suite", "doctor"), (5, "agentik-suite[doctor]\n", ""))
        self.assertEqual(self.run_door("help", "suite"), (5, "agentik-suite[--help]\n", ""))
        self.assertEqual(self.run_door("harness", "statusline"), (4, "agentik-harness[statusline]\n", ""))
        self.assertEqual(self.run_door("help", "harness"), (4, "agentik-harness[--help]\n", ""))
        # agentik-harness beside the door beats agentik-suite on PATH
        folder, door = self.placed()
        self.stub("agentik-harness", code=8, folder=folder)
        os.unlink(os.path.join(self.stubs, "agentik-harness"))
        self.assertEqual(self.run_door("doctor", door=door), (8, "agentik-harness[doctor]\n", ""))
        # removing agentik-harness falls back cleanly to agentik-suite
        os.unlink(os.path.join(folder, "agentik-harness"))
        self.assertEqual(self.run_door("doctor", door=door), (5, "agentik-suite[doctor]\n", ""))
        self.assertEqual(self.run_door(door=door), (5, "agentik-suite\n", ""))

    def test_make_install_refuses_directory_in_place_of_shim(self):
        prefix = Path(self.home, "test prefix")
        shim = prefix / "bin" / "agentik-suite"
        shim.mkdir(parents=True)
        result = subprocess.run(["make", "-C", str(ROOT), "install", "PREFIX=" + str(prefix)],
                                capture_output=True, text=True, timeout=60,
                                env={"HOME": self.home, "PATH": SYSTEM})
        self.assertEqual(list(shim.iterdir()), [])
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((shim.parent / "agentik").exists())

    def test_make_install_places_door_forward_only_and_suite_shim(self):
        prefix = os.path.join(self.home, "prefix")
        env = {"HOME": self.home, "PATH": SYSTEM}
        p = subprocess.run(["make", "-C", str(ROOT), "install", "PREFIX=" + prefix],
                           capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        door = os.path.join(prefix, "bin", "agentik")
        shim = os.path.join(prefix, "bin", "agentik-suite")
        self.assertEqual(Path(door).read_bytes(), DOOR.read_bytes())
        self.assertTrue(os.access(shim, os.X_OK))
        self.assertEqual(subprocess.run(["sh", "-n", shim]).returncode, 0)
        # shim prefers sibling agentik-harness beside itself, else falls back to PATH
        self.stub("agentik-harness", code=7, folder=os.path.join(prefix, "bin"))
        ran = subprocess.run([shim, "doctor", "--json"], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual((ran.returncode, ran.stdout), (7, "agentik-harness[doctor][--json]\n"))
        os.unlink(os.path.join(prefix, "bin", "agentik-harness"))
        self.stub("agentik-harness", code=9)
        ran = subprocess.run([shim, "status"], capture_output=True, text=True,
                             env={"HOME": self.home, "PATH": "%s:%s" % (self.stubs, SYSTEM)}, timeout=60)
        self.assertEqual((ran.returncode, ran.stdout), (9, "agentik-harness[status]\n"))
        # make install never downgrades a newer door
        newer = "#!/bin/sh\n# agentik: the front door\nVERSION=9.9.9\n"
        Path(door).write_text(newer)
        p = subprocess.run(["make", "-C", str(ROOT), "install", "PREFIX=" + prefix],
                           capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(Path(door).read_text(), newer)

    def test_the_guides_rows(self):
        guide = (ROOT / "GUIDE.md").read_text()
        section = guide[guide.index("## §10"):guide.index("**The floor")]
        self.assertIn("`x agentik     <name> is not installed`", section)
        self.assertIn("`    %s`" % NEXT_CMD, section)
        self.assertNotIn("is not installed here", section)
        self.assertNotIn("agentik-dev/agentik-<tool>", section)


class DoorLine(unittest.TestCase):
    """With no control plane, a clone's setup in cwd is printed by its path, else the clone line."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.env = {"HOME": self.tmp, "PATH": SYSTEM}

    def door(self, cwd, *args):
        p = subprocess.run([str(DOOR), *(args or ("nosuch",))], capture_output=True, text=True, env=self.env,
                           cwd=cwd, timeout=60)
        return p.stderr.splitlines()[-1]

    def clone(self, where, rel="plugins/harness/setup"):
        path = os.path.join(where, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(SETUP)
        os.chmod(path, 0o755)
        return where

    def runs(self, line, cwd):
        self.assertTrue(line.startswith("    "), line)
        p = subprocess.run(["/bin/sh", "-c", line[4:]], capture_output=True, text=True, cwd=cwd,
                           env=self.env, timeout=60)
        return p.returncode, p.stdout

    def test_no_clone_here_is_the_clone_line(self):
        self.assertEqual(self.door(self.tmp), "    " + NEXT_CMD)
        self.assertEqual(self.door(self.tmp, "--help"), "    " + NEXT_CMD)

    def test_a_clone_here_is_its_setup_by_its_path(self):
        clone = self.clone(os.path.join(self.tmp, "agentik"))
        for args in (("nosuch",), ("--help",)):
            line = self.door(self.tmp, *args)
            self.assertEqual(line, "    %s/plugins/harness/setup" % clone, args)
            self.assertEqual(self.runs(line, self.tmp), (0, "setup ran\n"))
            self.assertEqual(self.runs(line, "/"), (0, "setup ran\n"))

    def test_in_the_clone_itself(self):
        clone = self.clone(os.path.join(self.tmp, "agentik"))
        line = self.door(clone)
        self.assertEqual(line, "    %s/plugins/harness/setup" % clone)
        self.assertEqual(self.runs(line, clone), (0, "setup ran\n"))

    def test_a_path_with_a_space_is_given_from_here(self):
        where = os.path.join(self.tmp, "a b")
        self.clone(os.path.join(where, "agentik"))
        line = self.door(where)
        self.assertEqual(line, "    agentik/plugins/harness/setup")
        self.assertEqual(self.runs(line, where), (0, "setup ran\n"))

    def test_a_setup_that_cannot_run_goes_through_sh(self):
        for where, shown in ((self.tmp, "%s/agentik/plugins/harness/setup" % self.tmp),
                             (os.path.join(self.tmp, "a b"), "agentik/plugins/harness/setup")):
            target = os.path.join(where, "agentik", "plugins", "harness", "setup")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w") as fh:
                fh.write(SETUP)
            for args in (("nosuch",), ("--help",)):
                line = self.door(where, *args)
                self.assertEqual(line, "    sh " + shown, args)
                self.assertEqual(self.runs(line, where), (0, "setup ran\n"))

    def test_former_clones_are_ignored(self):
        for rel in FORMER_CLONES:
            folder, _, script = rel.partition("/")
            clone = self.clone(os.path.join(self.tmp, folder), rel=script)
            for args in (("nosuch",), ("--help",)):
                self.assertEqual(self.door(self.tmp, *args), "    " + NEXT_CMD, (rel, args))
            self.assertEqual(self.door(clone), "    " + NEXT_CMD, rel)

    def test_a_folder_with_no_setup_stands_in_the_way(self):
        os.makedirs(os.path.join(self.tmp, "agentik", "notes"))
        for args in (("nosuch",), ("--help",)):
            p = subprocess.run([str(DOOR), *args], capture_output=True, text=True, env=self.env, cwd=self.tmp,
                               timeout=60)
            lines = p.stderr.splitlines()
            self.assertEqual([x for x in lines if x.strip() in ("fix", "next")], [], lines)
            self.assertIn("  blocking    ", lines[-1])
            self.assertIn("blocks cloning", lines[-1])
            self.assertLessEqual(len(lines[-1]), 80)


if __name__ == "__main__":
    unittest.main()
