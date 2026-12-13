"""Packet c3-review, review 2's rulings: B1, each file's output folder checked by its real path
before the run; B2, every repo's subfolder is its name and its top's hash. Each test names its
acceptance row by the word its `-k` selects.

The fixtures are c3's: temp repos and a temp home with made-up names, and the stub harness on
the temp PATH. No test starts a model or runs an installed tool.
"""

import hashlib
import os
import subprocess

from tests.test_c1_check import write
from tests.test_c3_fix1 import TWO, FixBase
from tests.test_c3_review import FOUR
from consult import review  # noqa: E402  (test_c1_check puts plugin/lib on sys.path)


def folder_of(top):
    """The output subfolder B2 gives the repo at `top`."""
    real = os.path.realpath(top)
    return "%s-%s" % (os.path.basename(real), hashlib.sha256(real.encode("utf-8")).hexdigest()[:6])


def listing(folder):
    found = []
    for base, _, names in os.walk(folder):
        found += [os.path.relpath(os.path.join(base, n), folder) for n in names]
    return sorted(f for f in found if not f.startswith(".git" + os.sep))


class OutsideFix2(FixBase):
    """B1: review 2's two probes, an --out that is the parent of a top or of a records folder,
    with the top or the records folder at the output subfolder the run gives."""

    def made(self, name):
        path = os.path.join(self.tmp, name)
        os.makedirs(path)
        return path

    def test_outside_an_out_whose_subfolder_is_a_top_under_review_is_exit_2(self):
        reviewed = self.repo(files=FOUR, where=self.made("b"))
        out = self.made("parent")
        # the second top under review sits where the first's output subfolder falls
        victim = self.repo(name=review.subfolders([reviewed])[reviewed], files=TWO, where=out)
        files = dict((p, listing(p)) for p in (reviewed, victim))
        p = self.run_tool("review", "--yes", "--json", "--out", out,
                          os.path.join(reviewed, "CLAUDE.md"), os.path.join(victim, "CLAUDE.md"))
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn("inside the repo under review", p.stderr)
        self.assertIn(victim, p.stderr)
        self.assertEqual(self.calls(), [])
        self.assertEqual(dict((p, listing(p)) for p in (reviewed, victim)), files)

    def test_outside_an_out_whose_subfolder_is_a_records_folder_is_exit_2(self):
        holder = self.made("holder")
        subprocess.run(["git", "init", "-q", "-b", "main", holder], check=True)
        files = dict(FOUR)
        files[".hygiene-allow"] = "records: out\n"
        # a records folder takes its repo's folder name, so the file under review is at
        # `widgets/` in the top, and its output folder is `<out>/<subfolder>/widgets`
        files["widgets/CLAUDE.md"] = "# Widgets\n\nPaint each widget blue.\n"
        top = self.repo(files=files)
        self.git(top, "add", ".hygiene-allow")
        self.git(top, "commit", "-q", "-m", "declare")
        records = os.path.join(holder, review.subfolders([top])[top], "widgets")
        write(records, {"NOTES.md": "# Notes\n"})
        self.git(top, "config", "--local", "agentik.records", records)
        p = self.run_tool("review", "--yes", "--json", "--out", holder,
                          os.path.join(top, "widgets", "CLAUDE.md"))
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn(records, p.stderr)
        self.assertEqual(self.calls(), [])
        self.assertEqual(listing(records), ["NOTES.md"])


class ReplyFix2(FixBase):
    """B2: every subfolder is `<name>-<6 hex of sha256 of the top's real path>`, the dry run's too."""

    def test_reply_every_subfolder_is_its_name_and_its_tops_hash(self):
        top = self.repo(files=FOUR)
        p, got = self.review_json("--yes", "--out", self.out, os.path.join(top, "CLAUDE.md"))
        self.assertEqual(p.returncode, 0, got)
        self.assertEqual(got["checks"][0]["output"],
                         os.path.join(self.out, folder_of(top), "CLAUDE.md.review.md"))
        p = self.run_tool("review", "--dry-run", "--out", self.out, os.path.join(top, "CLAUDE.md"))
        self.assertIn("%s/CLAUDE.md: claude-md" % folder_of(top), p.stdout)

    def test_reply_a_name_that_carries_another_tops_hash_meets_no_other(self):
        b = os.path.join(self.tmp, "b")
        os.makedirs(b)
        later = os.path.join(b, "widgets")
        tops = []
        for where, name in (("a", "widgets"), ("c", folder_of(later)), ("b", "widgets")):
            os.makedirs(os.path.join(self.tmp, where), exist_ok=True)
            tops.append(self.repo(name=name, files=FOUR, where=os.path.join(self.tmp, where)))
        p, got = self.review_json("--yes", "--out", self.out,
                                  *[os.path.join(t, "CLAUDE.md") for t in tops])
        self.assertEqual(p.returncode, 0, got)
        outputs = [r["output"] for r in got["checks"]]
        self.assertEqual(len(set(outputs)), 3, outputs)
        self.assertEqual(outputs, [os.path.join(self.out, folder_of(t), "CLAUDE.md.review.md")
                                   for t in tops])
