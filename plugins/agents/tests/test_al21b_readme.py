#!/usr/bin/python3
"""Row al21b, ruling 11: the README's section on a writing job's check.

    python3 tests/test_al21b_readme.py [Class]

Every fenced JSON job in the section is passed through the lane's own shape check
(`job.from_obj`), its caps judged against the user file's defaults (`config.DEFAULTS`, as
`fanout.check_plan` judges them) and its bound through `runs.check_bound`; no command is resolved,
no probe runs and nothing reads the live state root or user file. The section names each key of
`check`, each `why` the lane writes and what `verified` does not claim, and `README.md` is its
source's byte copy with both sums right.
"""
import hashlib
import json
import os
import re
import sys
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "plugin", "lib"))
from apilane import config as C  # noqa: E402
from apilane import job as J  # noqa: E402
from apilane import runs as R  # noqa: E402
from apilane import verify as V  # noqa: E402

HEADING = "### A writing job's check"
NOT_CLAIMED = ("`verified` says that the named commands exited 0 on the committed tree, in the "
               "sandbox; it says nothing about commands not named, the merge with other helpers' "
               "branches, the network, or a review.")
# The `why` values written outside `verify.WHYS`: `state:<state>` and `check-wrote:<refusal>`
# by verify.py's steps (`done(rec, "state:%s" ...)`, `done(crec, "check-wrote:%s" ...)`);
# `check-refused:<code>` (a refusal of the lane's runner, no mend turn) and `git` (the commit
# refused for git's held lock) are the fix round's of review 1 (B2, B5), listed here by hand;
# `check-no-start:<exit>` is al27's (a command never seen start that exits 126 or 127).
WHY_MORE = ("state:", "check-wrote:", "check-refused:", "check-no-start:", "git")


def readme():
    with open(os.path.join(REPO, "README.md"), "rb") as fh:
        return fh.read()


def section():
    text = readme().decode()
    at = text.find(HEADING)
    if at < 0:
        return ""
    end = text.find("\n## ", at)
    return text[at:] if end < 0 else text[at:end]


def jobs():
    return [json.loads(m) for m in re.findall(r"```json\n(.*?)\n```", section(), re.S)]


class ReadmeTest(unittest.TestCase):
    def test_byte_copy_and_sums(self):
        raw = readme()
        with open(os.path.join(REPO, "design", "readme", "source.md"), "rb") as fh:
            self.assertEqual(fh.read(), raw)
        sums = {}
        with open(os.path.join(REPO, "design", "readme", "rendered.sha256")) as fh:
            for line in fh.read().splitlines():
                digest, name = line.split("  ", 1)
                sums[name] = digest
        want = hashlib.sha256(raw).hexdigest()
        self.assertEqual(sums, {"design/readme/source.md": want, "README.md": want})

    def test_section_inside_the_api_lane(self):
        text = readme().decode()
        self.assertIn(HEADING, text)
        self.assertLess(text.index("## The API lane"), text.index(HEADING))
        self.assertLess(text.index(HEADING), text.index("## Where the rest is"))


class JobsTest(unittest.TestCase):
    def test_two_jobs_or_more(self):
        self.assertGreaterEqual(len(jobs()), 2)

    def test_each_job_passes_the_shape_check(self):
        lane = C.DEFAULTS
        for obj in jobs():
            with self.subTest(job=obj.get("id")):
                job = J.from_obj(obj)
                self.assertTrue(all(J.writes(s.type) for s in job.shards))
                self.assertTrue(J.has_check(job))
                for key, setting in (("wall_sec", "check_wall_sec"),
                                     ("memory_mb", "check_memory_mb")):
                    if job.check.get(key) is not None:
                        self.assertLessEqual(job.check[key], getattr(lane, setting))
                R.check_bound(job, lane)

    def test_go_job(self):
        go = [o for o in jobs() if any(a[0] == "go" for a in o["check"]["commands"])]
        self.assertEqual(len(go), 1)
        env = go[0]["check"]["env"]
        self.assertEqual(env["GOFLAGS"], "-mod=mod -buildvcs=false")
        self.assertEqual(env["GOPROXY"], "off")
        self.assertIn(env["GOMODCACHE"], go[0]["dirs"])

    def test_python_job(self):
        py = [o for o in jobs() if any("python3" in a[0] for a in o["check"]["commands"])]
        self.assertEqual(len(py), 1)
        for argv in py[0]["check"]["commands"]:
            self.assertTrue(os.path.isabs(argv[0]), argv)
            venv = os.path.dirname(os.path.dirname(argv[0]))
            self.assertIn(venv, py[0]["dirs"])


class WordsTest(unittest.TestCase):
    def test_each_key_of_check(self):
        text = section()
        for key in J.CHECK_KEYS:
            self.assertIn("`%s`" % key, text)

    def test_each_why(self):
        text = section()
        for why in V.WHYS + WHY_MORE:
            self.assertIn(("`%s" if why.endswith(":") else "`%s`") % why, text)

    def test_the_record_and_the_line(self):
        text = section()
        for words in ("`verify`", "`proof`", "`commands`", "verified, <n> commands, round <k>",
                      "edited, not verified (<why>)", "`check.unproved`", "`check.cap`",
                      "`check.command`", "`api.check_wall_sec`", "`api.check_memory_mb`"):
            self.assertIn(words, text)

    def test_what_verified_does_not_claim(self):
        self.assertIn(NOT_CLAIMED, section())


if __name__ == "__main__":
    unittest.main(verbosity=1)
