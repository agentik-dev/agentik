"""`agentik work status` through the harness, which carries the records resolver (row
s2-work-cutover, W58): a repository that keeps its records out of its tree has its cut row's page
read there, one that keeps them has it read on the row's branch. All of it is made up."""
from __future__ import annotations

import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentik_harness import cli as harness_cli

PAGE = "# Page\n\n## Done-ness\n- [ ] %s\n\n## Next act\n%s\n"


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test Author", "-c", "user.email=test"]
                   + list(args), check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def commit(repo: Path, files: dict) -> None:
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
        git(repo, "add", rel)
    git(repo, "commit", "-q", "-m", "files")


class TestWorkStatusRecordsHome(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        home = self.tmp / "home"
        home.mkdir()
        own = {"HOME": str(home), "GIT_CONFIG_NOSYSTEM": "1", "TERM": "dumb",
               "XDG_STATE_HOME": str(home / "state"), "XDG_CONFIG_HOME": str(home / "config"),
               "XDG_CACHE_HOME": str(home / "cache"),
               "AGENTIK_STATE_DB": str(self.tmp / "own" / "state.db")}
        self.env = dict(own, PATH=os.environ.get("PATH", "/usr/bin:/bin"))
        quiet = mock.patch.dict(os.environ, own)
        quiet.start()
        self.addCleanup(quiet.stop)
        self.repo = self.tmp / "demo-hq"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        commit(self.repo, {"history/rows/r1/row.md":
                           "# Row r1: a made-up row\n\n| item | value |\n|---|---|\n| repo | hq |\n"
                           "| level | S2 |\n| from | a plan |\n| base | main |\n| done | |\n"})
        git(self.repo, "checkout", "-q", "-b", "r1")
        commit(self.repo, {"history/sittings/2025-12-11-1.md": PAGE % ("on the branch", "go on")})
        git(self.repo, "checkout", "-q", "main")
        self.assertTrue(json.loads(self.verb("import-rows", str(self.repo)))["ok"])

    def verb(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        rc = harness_cli.main(["work"] + list(argv) + ["--json"], out=out, err=err, env=self.env)
        self.assertEqual(rc, 0, out.getvalue() + err.getvalue())
        return out.getvalue()

    def test_only_list_advertises_a_status_filter(self):
        for verb in ("status", "list"):
            out = io.StringIO()
            with mock.patch("sys.stdout", out), self.assertRaises(SystemExit) as stop:
                harness_cli.build_parser().parse_args(["work", verb, "--help"])
            self.assertEqual(stop.exception.code, 0)
            self.assertEqual("--status" in out.getvalue(), verb == "list")

        out, err = io.StringIO(), io.StringIO()
        rc = harness_cli.main(["work", "status", "--status", "closed"], out=out, err=err,
                              env=self.env)
        self.assertEqual(rc, 2)
        self.assertIn("work list --status", err.getvalue())

    def cut(self):
        row, = json.loads(self.verb("status"))["rows"]
        self.assertEqual(row["state"], "building")
        return row["cut"]["charter"], row["cut"]["unchecked"], row["cut"]["next_act"]

    def test_a_repository_that_keeps_its_records(self):
        self.assertEqual(self.cut(), (
            "history/sittings/2025-12-11-1.md", ["- [ ] on the branch"], "go on"))

    def test_a_repository_whose_records_are_out(self):
        commit(self.repo, {".hygiene-allow": "records: out\n"})
        self.assertEqual(self.cut(), (None, None, None))      # declared, and no key names them
        holder = self.tmp / "store-hq"
        kept = holder / "repos" / self.repo.name
        kept.mkdir(parents=True)
        git(holder, "init", "-q", "-b", "main")
        git(self.repo, "config", "agentik.records", str(kept))
        page = kept / "history" / "sittings" / "2025-12-12-2-r1.md"
        page.parent.mkdir(parents=True)
        page.write_text(PAGE % ("kept out", "read it here"), encoding="utf-8")
        self.assertEqual(self.cut(), (
            "history/sittings/2025-12-12-2-r1.md", ["- [ ] kept out"], "read it here"))


if __name__ == "__main__":
    unittest.main()
