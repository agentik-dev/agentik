"""Tests for I1 harness CLI dispatch (`work`, `findings`, `state`, `repo`, `target`, `search`)."""
from __future__ import annotations

import io
import json
import os
import re
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentik_harness import VERSION
from agentik_harness import cli as harness_cli

SGR_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
I1_VERBS = ("work", "findings", "state", "repo", "target", "search")


def _clean_env(home: Path) -> dict:
    return {
        "HOME": str(home),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "TERM": "xterm-256color",
        "XDG_STATE_HOME": str(home / ".local" / "state"),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_CACHE_HOME": str(home / ".cache"),
    }


def _git(repo: Path, *args: str) -> str:
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(repo.parent),
        "GIT_AUTHOR_NAME": "Test Author",
        "GIT_AUTHOR_EMAIL": "test",
        "GIT_COMMITTER_NAME": "Test Author",
        "GIT_COMMITTER_EMAIL": "test",
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    proc = subprocess.run(
        ["git", "-C", str(repo)] + list(args),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_git_repo(path: Path, files: dict | None = None) -> None:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-b", "main")
    for rel, body in (files or {"README.md": "# Demo\n"}).items():
        fp = path / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(body, encoding="utf-8")
    _git(path, "add", ".")
    _git(path, "commit", "-m", "initial")


class TestI1HarnessCliDispatch(unittest.TestCase):
    def test_verbs_registered_and_version_0_5_22(self):
        for verb in I1_VERBS:
            self.assertIn(verb, harness_cli.HARNESS_ONLY_VERBS)
            self.assertIn(verb, harness_cli.HARNESS_ONLY_SUMMARIES)
            self.assertIn(verb, harness_cli.VERBS)

        plugin_json = Path(__file__).resolve().parents[1] / "plugin" / ".claude-plugin" / "plugin.json"
        declared = json.loads(plugin_json.read_text(encoding="utf-8"))["version"]
        self.assertEqual(VERSION, declared)
        parts = tuple(int(x) for x in VERSION.split("-", 1)[0].split(".")[:3])
        self.assertGreaterEqual(parts, (0, 5, 22))

    def test_help_zero_network_io_and_plain_json_refusal(self):
        with tempfile.TemporaryDirectory() as tmp_s:
            tmp = Path(tmp_s).resolve()
            env = _clean_env(tmp)

            def _boom(*args, **kwargs):
                raise AssertionError("unexpected network call on --help")

            with mock.patch.object(socket, "create_connection", side_effect=_boom), \
                    mock.patch("urllib.request.urlopen", side_effect=_boom):
                for verb in I1_VERBS:
                    out, err = io.StringIO(), io.StringIO()
                    rc = harness_cli.main([verb, "--help"], out=out, err=err, env=env)
                    self.assertEqual(rc, 0, msg="%s --help failed: %s" % (verb, err.getvalue()))
                    self.assertIn(verb, out.getvalue())

                    out_h, err_h = io.StringIO(), io.StringIO()
                    rc_h = harness_cli.main(["help", verb], out=out_h, err=err_h, env=env)
                    self.assertEqual(rc_h, 0, msg="help %s failed: %s" % (verb, err_h.getvalue()))

                    out_p, err_p = io.StringIO(), io.StringIO()
                    rc_p = harness_cli.main([verb, "--plain", "--json"], out=out_p, err=err_p, env=env)
                    self.assertEqual(rc_p, 2)

                    out_b, err_b = io.StringIO(), io.StringIO()
                    rc_b = harness_cli.main([verb, "--bogus-flag", "--json"], out=out_b, err=err_b, env=env)
                    self.assertEqual(rc_b, 2)
                    self.assertEqual(err_b.getvalue(), "", msg="%s --bogus-flag --json wrote stderr" % verb)
                    bdoc = json.loads(out_b.getvalue())
                    self.assertFalse(bdoc["ok"])

    def test_end_to_end_dispatch_all_six_verbs(self):
        with tempfile.TemporaryDirectory() as tmp_s:
            tmp = Path(tmp_s).resolve()
            env = _clean_env(tmp)
            db = tmp / "state" / "state.db"
            db.parent.mkdir(parents=True)

            hq = tmp / "demo-hq"
            _init_git_repo(hq, {
                ".claude/agentik/config.yaml": "schema: agentik.repo/1\nrole: product\n",
                "history/rows/r1/row.md": (
                    "# Row r1: sample work item\n\n"
                    "| item | value |\n|---|---|\n| repo | demo |\n| level | S2 |\n| done | |\n"
                ),
                "NICE_TO_HAVE.md": (
                    "# Wish\n\n## CLI\n\n"
                    "| id | level | area | finding | evidence | from |\n"
                    "|---|---|---|---|---|---|\n"
                    "| n1 | S4 | cli | polish output | none | r1 |\n"
                ),
            })

            # 1. work import-rows & work list --json
            out, err = io.StringIO(), io.StringIO()
            rc = harness_cli.main(["work", "import-rows", str(hq), "--db", str(db), "--json"], out=out, err=err, env=env)
            self.assertEqual(rc, 0, err.getvalue())
            self.assertTrue(json.loads(out.getvalue())["ok"])

            out, err = io.StringIO(), io.StringIO()
            rc = harness_cli.main(["work", "list", "--db", str(db), "--json"], out=out, err=err, env=env)
            self.assertEqual(rc, 0, err.getvalue())
            wdoc = json.loads(out.getvalue())
            self.assertEqual(wdoc["schema"], "agentik.rows/1")
            self.assertEqual(len(wdoc["rows"]), 1)
            self.assertEqual(list(wdoc["rows"][0])[22:],
                             ["records_repo", "lifecycle_status", "stage"])

            # 2. findings list --json & findings level
            out, err = io.StringIO(), io.StringIO()
            rc = harness_cli.main(["findings", "list", "--db", str(db), "--json"], out=out, err=err, env=env)
            self.assertEqual(rc, 0, err.getvalue())
            self.assertEqual(json.loads(out.getvalue())["schema"], "agentik.decisions.backlog/1")

            out, err = io.StringIO(), io.StringIO()
            rc = harness_cli.main(
                ["findings", "level", "n1", "S3", "--reason", "good polish", "--db", str(db), "--json"],
                out=out, err=err, env=env,
            )
            self.assertEqual(rc, 0, err.getvalue())
            self.assertEqual(json.loads(out.getvalue())["level"], "S3")

            # 3. state export
            out, err = io.StringIO(), io.StringIO()
            rc = harness_cli.main(["state", "export", str(hq), "--db", str(db), "--json"], out=out, err=err, env=env)
            self.assertEqual(rc, 0, err.getvalue())
            self.assertTrue((hq / "state" / "snapshot-open.json").is_file())

            # 4. repo status
            out_c, err_c = io.StringIO(), io.StringIO()
            out_n, err_n = io.StringIO(), io.StringIO()
            rc_c = harness_cli.main(["repo", "status", str(hq), "--db", str(db)], out=out_c, err=err_c,
                                    env=dict(env, FORCE_COLOR="1"))
            rc_n = harness_cli.main(["repo", "status", str(hq), "--db", str(db)], out=out_n, err=err_n,
                                    env=dict(env, NO_COLOR="1"))
            self.assertEqual(rc_c, 0, err_c.getvalue())
            self.assertEqual(rc_n, 0, err_n.getvalue())
            self.assertEqual(SGR_RE.sub("", out_c.getvalue()), out_n.getvalue())

            # 5. target add & target status
            ext = tmp / "demo-ext"
            _init_git_repo(ext)
            out, err = io.StringIO(), io.StringIO()
            rc = harness_cli.main(
                ["target", "add", "ext1", str(ext), "--product-repo", str(hq), "--json"],
                out=out, err=err, env=env,
            )
            self.assertEqual(rc, 0, err.getvalue())
            out, err = io.StringIO(), io.StringIO()
            rc = harness_cli.main(
                ["target", "status", "ext1", "--product-repo", str(hq), "--json"],
                out=out, err=err, env=env,
            )
            self.assertEqual(rc, 0, err.getvalue())

            # 6. search & malformed FTS5 exit 2
            out, err = io.StringIO(), io.StringIO()
            rc = harness_cli.main(
                ["search", "sample", "--repo", str(hq), "--db", str(db), "--json"],
                out=out, err=err, env=env,
            )
            self.assertEqual(rc, 0, err.getvalue())
            self.assertGreaterEqual(len(json.loads(out.getvalue())["hits"]), 1)

            out, err = io.StringIO(), io.StringIO()
            rc = harness_cli.main(
                ["search", '"unterminated', "--repo", str(hq), "--db", str(db), "--json"],
                out=out, err=err, env=env,
            )
            self.assertEqual(rc, 2)
            self.assertEqual(err.getvalue(), "")

    def run_verb(self, *argv, rc=0):
        out, err = io.StringIO(), io.StringIO()
        got = harness_cli.main(list(argv), out=out, err=err, env=self.env)
        self.assertEqual(got, rc, out.getvalue() + err.getvalue())
        return out.getvalue()

    def cutover(self, imported=True):
        """A records repository of one open row, one closed row and a build order; the store is
        the one `AGENTIK_STATE_DB` names."""
        tmp_s = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_s.cleanup)
        self.tmp = Path(tmp_s.name).resolve()
        (self.tmp / "home").mkdir()
        self.db = self.tmp / "own" / "state.db"
        self.env = dict(_clean_env(self.tmp / "home"), AGENTIK_STATE_DB=str(self.db))
        self.hq = self.tmp / "demo-hq"
        row = ("# Row %s: a made-up row\n\n| item | value |\n|---|---|\n| repo | hq |\n"
               "| level | S2 |\n| from | %s |\n| done | %s |\n")
        _init_git_repo(self.hq, {
            "history/rows/r1/row.md": row % ("r1", "HANDOFF 1", ""),
            "history/rows/r2/row.md": row % ("r2", "a plan", "2025-12-01 abcdef1"),
            "history/rows/r1/build-1.md": "# Build 1\n\n| item | value |\n|---|---|\n"
                                          "| stage | first build |\n| head | none |\n",
            "HANDOFF.md": "# Open work\n\n## Build order\n\n"
                          "| # | item | level | repo | where | state |\n|---|---|---|---|---|---|\n"
                          "| 1 | the first | S1 | hq | `history/rows/r1/row.md` | open |\n"})
        if imported:
            self.assertTrue(json.loads(self.run_verb(
                "work", "import-rows", str(self.hq), "--json"))["ok"])
            self.assertTrue(self.db.is_file())

    def test_work_order_dispatch(self):
        self.cutover()
        doc = json.loads(self.run_verb("work", "order", "--repo", "demo-hq", "--json"))
        self.assertEqual([(s["n"], s["title"]) for s in doc["steps"]], [(1, "the first")])

    def test_work_order_markdown_dispatch(self):
        self.cutover()
        text = self.run_verb("work", "order", "--markdown")
        self.assertIn("| 1 | the first | S1 | hq | `history/rows/r1/row.md` | open |\n", text)

    def test_state_backup_dispatch(self):
        self.cutover()
        dest = self.tmp / "backup.db"
        self.assertTrue(json.loads(self.run_verb("state", "backup", str(dest), "--json"))["ok"])
        self.assertEqual(dest.read_bytes()[:15], b"SQLite format 3")
        inside = self.hq / "backup.db"
        self.run_verb("state", "backup", str(inside), "--json", rc=2)
        self.assertFalse(inside.exists())

    def test_work_status_handbacks_dispatch(self):
        self.cutover()
        self.assertIn("r1  built", self.run_verb("work", "status", "--handbacks"))

    def test_work_status_lines_dispatch(self):
        self.cutover()
        self.assertEqual(self.run_verb("work", "status", "--lines"), "")

    def test_work_status_check_dispatch(self):
        self.cutover()
        text = self.run_verb("work", "status", "--check", rc=1)
        self.assertIn("r1  stale: level S2 differs from HANDOFF 1's S1", text)

    def test_work_status_closed_dispatch(self):
        self.cutover()
        doc = json.loads(self.run_verb("work", "status", "--closed", "--json"))
        self.assertEqual([r["row"] for r in doc["closed"]], ["r2"])

    def test_work_import_dry_run_dispatch(self):
        self.cutover(imported=False)
        doc = json.loads(self.run_verb("work", "import-rows", str(self.hq), "--dry-run", "--json"))
        self.assertEqual((doc["ok"], doc["dry_run"], doc["sources"]["row"]), (True, True, 2))
        self.assertFalse(self.db.parent.exists())

    def test_work_import_replay_dispatch(self):
        self.cutover(imported=False)
        doc = json.loads(self.run_verb("work", "import-rows", str(self.hq), "--replay", "--json"))
        self.assertEqual((doc["ok"], doc["replay"], len(doc["steps"])), (True, True, 4))
        self.assertFalse(self.db.parent.exists())

    def test_state_import_dispatch(self):
        with tempfile.TemporaryDirectory() as tmp_s:
            tmp = Path(tmp_s).resolve()
            env = _clean_env(tmp)
            hq = tmp / "demo-hq"
            _init_git_repo(hq, {"history/rows/r1/row.md": (
                "# Row r1: sample work item\n\n"
                "| item | value |\n|---|---|\n| level | S2 |\n| done | |\n")})

            def run(*argv):
                out, err = io.StringIO(), io.StringIO()
                rc = harness_cli.main(list(argv) + ["--json"], out=out, err=err, env=env)
                return rc, json.loads(out.getvalue()), err.getvalue()

            one, two, three = (str(tmp / n / "state.db") for n in ("one", "two", "three"))
            self.assertEqual(run("work", "import-rows", str(hq), "--db", one)[0], 0)
            self.assertEqual(run("state", "export", str(hq), "--db", one)[0], 0)

            rc, doc, err = run("state", "import", str(hq), "--db", two)
            self.assertEqual(rc, 0, err)
            self.assertEqual(doc["schema"], "agentik.state.import/1")
            self.assertEqual(doc["counts"]["work_items_added"], 1)
            self.assertEqual(doc["names_held"], [])
            rc, doc, err = run("work", "list", "--db", two)
            self.assertEqual([r["row"] for r in doc["rows"]], ["r1"])

            # The flag reaches the verb: a product's snapshot is restored under no other name.
            rc, doc, err = run("state", "import", str(hq), "--records-repo=-other", "--db", three)
            self.assertEqual(rc, 2, err)
            self.assertEqual(doc["error"]["code"], "product_mismatch")
            self.assertIn("-other", doc["error"]["message"])

    def test_state_help_names_both_verbs(self):
        with tempfile.TemporaryDirectory() as tmp_s:
            env = _clean_env(Path(tmp_s).resolve())
            out, err = io.StringIO(), io.StringIO()
            self.assertEqual(harness_cli.main(["state", "--help"], out=out, err=err, env=env), 0)
            self.assertIn("import", out.getvalue())
            self.assertIn("export", out.getvalue())
            self.assertIn("restore", harness_cli.HARNESS_ONLY_SUMMARIES["state"])


if __name__ == "__main__":
    unittest.main()
