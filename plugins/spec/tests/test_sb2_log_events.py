"""Packet sb2-proof, and the library's additions: the log's two milestone events, read,
written, folded and linted, `before`, and `store.display`, `store.of_view` and
`store.bounded_err`. Each test writes in its own temp folder only."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "plugin", "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from spec import record as rec  # noqa: E402
from spec import fs, speclog, store  # noqa: E402
from tests._timing import scaled  # noqa: E402

R1 = ("---\nspec: 1\ntitle: Dumps\nstatus: accepted\narea: Transport\ndate: 2026-12-01\n---\n"
      "# Spec record 1: Dumps\n\n## Statements\n"
      "- 1.1 `spoold` MUST serve `Diag.Dump` on TCP port `7070`.\n")
R2 = ("---\nspec: 2\ntitle: Socket\nstatus: accepted\narea: Transport\ndate: 2026-12-02\n---\n"
      "# Spec record 2: Socket\n\n## Statements\n"
      "- 2.1 `spoold` MUST serve `Diag.Dump` on `admin.sock` alone. (rewords 1.1)\n")
OPEN = {"event": "milestone-open", "milestone": 1, "date": "2026-12-01", "title": "First"}


def accepted(number_log):
    return {"event": "milestone-accept", "milestone": 1, "date": "2026-12-02",
            "digest": "sha256:00", "source": "me", "commits": {"features": None},
            "log": number_log, "proven": []}


class Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="spec-sb2-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.spec = os.path.join(self.tmp, "spec")
        os.makedirs(self.spec)
        self.log = os.path.join(self.spec, speclog.LOG)

    def record(self, name, text, date="2026-12-01"):
        with open(os.path.join(self.spec, name), "w", encoding="utf-8") as fh:
            fh.write(text)
        speclog.append(self.log, speclog.record("accept", rec.parse(text), text, date))

    def lines(self, *raw):
        with open(self.log, "a", encoding="utf-8") as fh:
            fh.write("".join(line + "\n" for line in raw))


class TheReader(Folder):
    def test_a_milestone_line_is_read_and_written_in_the_key_order(self):
        text = speclog.line(dict(reversed(list(accepted(1).items()))))
        self.assertEqual(list(json.loads(text)), ["event", "milestone", "date", "digest",
                                                  "source", "commits", "log", "proven"])
        self.assertEqual(speclog.line(dict(reversed(list(OPEN.items())))),
                         '{"event":"milestone-open","milestone":1,"date":"2026-12-01",'
                         '"title":"First"}')

    def test_each_unreadable_milestone_line_is_refused(self):
        good = speclog.line(accepted(0))
        for line, said in (
                (speclog.line(dict(OPEN, milestone=-1)), "milestone must be an integer"),
                (speclog.line(dict(OPEN, milestone=1000000000)), "at most 9 digits"),
                (speclog.line(dict(OPEN, milestone=True)), "milestone must be"),
                (speclog.line(dict(OPEN, title=" ")), "a title that is not blank"),
                (speclog.line(dict(OPEN, title="a b")), "holds a control character"),
                (good.replace('"digest":"sha256:00",', ""), "`sha256:` digest"),
                (good.replace('"source":"me",', ""), "needs a source"),
                (good.replace('"log":0', '"log":-1'), "log must be an integer"),
                (good.replace('{"features":null}', '[]'), "commits must be an object")):
            with open(self.log, "w", encoding="utf-8") as fh:
                fh.write(line + "\n")
            with self.assertRaises(speclog.Unreadable) as caught:
                speclog.read(self.log)
            self.assertIn(said, str(caught.exception), line)
            self.assertEqual(caught.exception.line, 1)

    def test_the_highest_milestone_number_is_read(self):
        self.lines(speclog.line(dict(OPEN, milestone=999999999)))
        self.assertEqual(speclog.read(self.log)[0]["milestone"], 999999999)


class TheFold(Folder):
    def test_duplicate_accepts_keep_original_lines_and_ignore_other_repeats(self):
        other = dict(accepted(0), milestone=11)
        events = [OPEN, OPEN, accepted(1), other, other, accepted(1), accepted(1)]
        repeats = speclog.duplicate_milestone_accepts(events, 1)
        self.assertEqual([(r.first, r.line) for r in repeats], [(3, 6), (3, 7)])

    def test_the_fold_keeps_the_milestones_apart_from_the_records(self):
        self.record("0001-dumps.md", R1)
        self.lines(speclog.line(OPEN))
        self.record("0002-socket.md", R2.replace("status: accepted", "status: accepted"))
        self.lines(speclog.line(accepted(2)))
        state = speclog.fold(self.spec)
        self.assertEqual(sorted(state.logged), [1, 2])
        self.assertEqual([n for n, _ in speclog.numbered(state.events)], [1, 3])
        self.assertEqual(state.milestones[1][0], "First")
        self.assertEqual(state.milestones[1][1][0], 2)
        self.assertEqual(state.milestones[1][2][0], 4)
        self.assertEqual(state.converted, {})
        self.assertEqual(sorted(state.live), ["2.1"])
        then = speclog.before(state, 2)
        self.assertEqual(sorted(then.live), ["1.1"])
        self.assertEqual(sorted(speclog.before(state, 0).live), [])

    def test_the_lint_names_each_milestone_fault(self):
        self.record("0001-dumps.md", R1)
        self.lines(speclog.line(accepted(0)), speclog.line(OPEN), speclog.line(OPEN),
                   speclog.line(accepted(9)), speclog.line(accepted(1)))
        self.assertEqual(speclog.lint(self.spec), [
            "log.jsonl:2: milestone 1 is accepted, and no earlier line opens it",
            "log.jsonl:4: milestone 1 is opened again; its first milestone-open line is "
            "line 3",
            "log.jsonl:5: milestone 1 is accepted again; its first milestone-accept line is "
            "line 2",
            "log.jsonl:5: the milestone-accept line names log 9, which is not below its own "
            "line number 5",
            "log.jsonl:6: milestone 1 is accepted again; its first milestone-accept line is "
            "line 2"])

    def test_a_sound_milestone_is_no_problem(self):
        self.record("0001-dumps.md", R1)
        self.lines(speclog.line(OPEN), speclog.line(accepted(2)))
        self.assertEqual(speclog.lint(self.spec), [])


class TheLibrary(Folder):
    def test_stage_under_masks_that_restrict_the_probe_directory(self):
        path = os.path.join(self.spec, "new")
        for mask in (0o111, 0o222, 0o777):
            with self.subTest(mask=mask):
                subprocess.run([sys.executable, "-B", "-c",
                                "from spec import store; store.commit_texts([('new', 'content')])"],
                               cwd=self.spec, env={**os.environ, "PYTHONPATH": LIB},
                               umask=mask, check=True, timeout=scaled(10))
                self.assertEqual(os.stat(path).st_mode & 0o777, 0o666 & ~mask)
                self.assertEqual(os.listdir(self.spec), ["new"])
                os.remove(path)

    def test_staging_preserves_modes_without_changing_the_process_mask(self):
        new, old = (os.path.join(self.tmp, name) for name in ("new", "old"))
        with open(old, "xb") as handle:
            default = os.fstat(handle.fileno()).st_mode & 0o777
        os.chmod(old, 0o640)
        with mock.patch.object(os, "umask", side_effect=AssertionError):
            store.commit_texts([(new, "new"), (old, "updated")])
        self.assertEqual(os.stat(new).st_mode & 0o777, default)
        self.assertEqual(os.stat(old).st_mode & 0o777, 0o640)

    def test_git_timeout_closes_both_pipes_without_another_read(self):
        timeout = subprocess.TimeoutExpired("git", 2)
        with mock.patch.object(subprocess, "Popen") as start, mock.patch.object(os, "killpg"):
            child = start.return_value
            child.communicate.side_effect = timeout
            with self.assertRaises(subprocess.TimeoutExpired) as caught:
                store.bounded_err(["git"], 2)
        self.assertIs(caught.exception, timeout)
        child.communicate.assert_called_once_with(timeout=2)
        child.stdout.close.assert_called_once_with()
        child.stderr.close.assert_called_once_with()
        child.wait.assert_called_once_with(timeout=mock.ANY)

    def test_display_is_relative_below_the_folder_else_absolute(self):
        inside = os.path.join(self.tmp, "features", "a.feature")
        self.assertEqual(store.display(inside, self.tmp), os.path.join("features", "a.feature"))
        self.assertEqual(store.display("/", self.tmp), "/")

    def test_root_contains_descendants_but_not_itself(self):
        self.assertTrue(fs.within(os.sep, self.tmp))
        self.assertFalse(fs.within(os.sep, os.sep))

    def test_sibling_prefix_and_link_to_it_are_outside(self):
        sibling = self.spec + "-other"
        link = os.path.join(self.spec, "link")
        os.mkdir(sibling)
        os.symlink(sibling, link)
        self.assertFalse(fs.within(self.spec, link))
        self.assertEqual(fs.relative(sibling, self.spec), sibling)

    def test_leading_dots_in_a_filename_are_not_parent_traversal(self):
        self.assertEqual(store.display(os.path.join(self.tmp, "..local"), self.tmp), "..local")

    def test_of_view_is_the_store_of_the_checkout(self):
        env = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
               "HOME": self.tmp, "PATH": "/usr/bin:/bin"}
        subprocess.run(["git", "-C", self.tmp, "init", "-q", "-b", "main"], env=env,
                       check=True, timeout=scaled(30))
        found = store.of_view(os.path.join(self.tmp, store.VIEW))
        self.assertEqual(found.top, self.tmp)
        self.assertEqual(found.log, self.log)

    def test_bounded_err_gives_both_streams_and_kills_past_its_bound(self):
        code, out, err = store.bounded_err(["/bin/sh", "-c", "echo out; echo err >&2; exit 3"],
                                           10)
        self.assertEqual((code, out, err), (3, "out\n", "err\n"))
        with self.assertRaises(subprocess.TimeoutExpired):
            store.bounded_err(["/bin/sh", "-c", "sleep 5"], 0.2)


if __name__ == "__main__":
    unittest.main()
