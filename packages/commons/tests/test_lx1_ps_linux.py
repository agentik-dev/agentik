"""Row lx1-ps-linux: the process list is read where `ps -axwwE` is refused, as procps refuses it.

Stand-ins for `ps` named to scripts/agentik_install.py: PROCPS exits 1 with procps's own line on a
word that holds `E` and, for `axwwe`, prints its listing and the probe line; BROKEN exits 1 with
that line on both forms; PASS_ON refuses the first form the same way and passes the second to
/bin/ps, so a live process is read through `axwwe`. Nothing here reads the live home or writes
outside its temp folder."""
import os
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_agentik_install import load_module  # noqa: E402
from tests._timing import scaled  # noqa: E402

SAID = "error: unsupported option (BSD syntax)"
REFUSE = '#!/bin/sh\necho "$*" >> %s\ncase "$*" in *E*) echo "%s" >&2; echo >&2; echo " usage" >&2; exit 1 ;; esac\n'
PROBE = 'echo "2 /bin/sh AGENTIK_PRUNE_PROBE=$AGENTIK_PRUNE_PROBE"\n'
FIRST = "-axwwE -o pid=,command="
SECOND = "axwwe -o pid=,command="


def procps(log, listing):
    """procps's refusal of `-axwwE`; for `axwwe` the listing file and the probe line."""
    return (REFUSE % (shlex.quote(log), SAID) + '[ "$1" = axwwe ] || exit 3\n'
            + "cat %s\n" % shlex.quote(listing) + PROBE)


def broken(log):
    return REFUSE % (shlex.quote(log), SAID) + 'echo "%s" >&2\nexit 1\n' % SAID


def pass_on(log):
    return REFUSE % (shlex.quote(log), SAID) + 'exec /bin/ps "$@"\n'


def write(path, body):
    with open(path, "w") as fh:
        fh.write(body)
    os.chmod(path, 0o755)
    return str(path)


class Module(unittest.TestCase):
    """processes() and prune() of scripts/agentik_install.py against the stand-ins (R1, R5)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(os.path.realpath(tmp.name))
        self.share = self.dir / "share"
        self.share.mkdir()
        self.log = str(self.dir / "ps.log")
        self.listing = str(self.dir / "ps.txt")
        Path(self.listing).write_text("1 /sbin/init\n")
        self.mod = load_module()
        for n, name in enumerate(("a", "b", "c", "d", "new")):
            (self.share / name).mkdir()
            os.utime(self.share / name, (1000 + n, 1000 + n))

    def words(self):
        return Path(self.log).read_text().splitlines()

    def names(self):
        return sorted(os.listdir(self.share))

    def test_1_the_second_form_is_read_where_the_first_is_refused(self):
        ps = write(self.dir / "ps", procps(self.log, self.listing))
        text, why = self.mod.processes(ps)
        self.assertIsNone(why)
        self.assertIn("1 /sbin/init", text)
        self.assertEqual(self.words(), [FIRST, SECOND])

    def test_2_both_refused_carry_ps_and_its_line(self):
        ps = write(self.dir / "ps", broken(self.log))
        self.assertEqual(self.mod.processes(ps), (None, "%s exited 1: %s" % (ps, SAID)))
        self.assertEqual(self.words(), [FIRST, SECOND])

    def test_3_the_prune_prunes_through_the_second_form(self):
        Path(self.listing).write_text("7 python -I %s/b/agentik-x run\n" % self.share)
        ps = write(self.dir / "ps", procps(self.log, self.listing))
        code, lines = self.mod.prune(self.share, "new", keep=1, ps=ps)
        self.assertEqual(code, 0)
        self.assertEqual(self.names(), ["b", "new"])
        self.assertEqual(lines[-1], "prune-trees: removed 3, kept 2 (1 live, the newest 1)")

    def test_4_both_refused_keep_every_tree_and_say_why(self):
        ps = write(self.dir / "ps", broken(self.log))
        code, lines = self.mod.prune(self.share, "new", keep=1, ps=ps)
        self.assertEqual((code, lines), (0, ["prune-trees: %s exited 1: %s; keeping every tree" % (ps, SAID)]))
        self.assertEqual(len(self.names()), 5)

    def test_5_a_live_process_holds_its_tree_through_the_second_form(self):
        ps = write(self.dir / "ps", pass_on(self.log))
        tree = self.share / "b" / "agentik-x"
        live = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", str(tree)],
                                stdin=subprocess.DEVNULL)
        self.addCleanup(live.wait)
        self.addCleanup(live.kill)
        # until the exec, `ps` shows this process's own words for it, without the tree's path
        deadline = time.monotonic() + scaled(10)
        while str(tree) not in subprocess.run(["/bin/ps", "-ww", "-p", str(live.pid), "-o", "args="],
                                              capture_output=True, text=True).stdout:
            self.assertLess(time.monotonic(), deadline, "ps never showed the live process")
            time.sleep(0.02)
        code, lines = self.mod.prune(self.share, "new", keep=1, ps=ps)
        self.assertEqual(code, 0, lines)
        self.assertEqual(self.names(), ["b", "new"], lines)
        self.assertEqual(self.words(), [FIRST, SECOND])

    def test_6_a_first_form_that_reads_is_the_only_read(self):
        ps = write(self.dir / "ps", '#!/bin/sh\necho "$*" >> %s\n' % shlex.quote(self.log) + PROBE)
        text, why = self.mod.processes(ps)
        self.assertIsNone(why)
        self.assertEqual(self.words(), [FIRST])


if __name__ == "__main__":
    unittest.main()
