"""Row ss1-gate-links-reuse-noqueue, R7 (hq ADR 154): `gate run --no-queue` contention probe
with exit precedence 2 > 1 > 3 > 0, `--json` busy payload, stored green never taken, and every
test isolated under temp roots and hermetic git."""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

SESSION_ROOT = Path(__file__).resolve().parents[1]
for _p in (SESSION_ROOT / "plugin" / "lib", SESSION_ROOT / "plugin" / "lib" / "_vendor"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from claude_session import cli, gate, land, resolver  # noqa: E402

REAL_GIT = shutil.which("git")


def _cli_run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            rc = cli.main(list(argv))
        except SystemExit as exc:
            rc = exc.code if isinstance(exc.code, int) else 1
    return rc, out.getvalue(), err.getvalue()


class NoQueueProbeTest(unittest.TestCase):
    def setUp(self):
        self.top = Path(os.path.realpath(tempfile.mkdtemp(prefix="ss1-noq-")))
        self.addCleanup(shutil.rmtree, self.top, True)
        self.home = self.top / "home"
        self.state = self.top / "state"
        self.cfg = self.top / "config"
        self.out = self.top / "out"
        for d in (self.home, self.state, self.cfg, self.out):
            d.mkdir(parents=True)
        self.env = {
            **{
                k: v
                for k, v in os.environ.items()
                if not k.startswith(("CLAUDE", "GIT_", "MAKE", "RELAY_", "AGENTIK_"))
            },
            "HOME": str(self.home),
            "XDG_STATE_HOME": str(self.state),
            "XDG_CONFIG_HOME": str(self.cfg),
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "demo-author",
            "GIT_AUTHOR_EMAIL": "demo-author",
            "GIT_COMMITTER_NAME": "demo-author",
            "GIT_COMMITTER_EMAIL": "demo-author",
            "LC_CTYPE": os.environ.get("LC_CTYPE") or "UTF-8",
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "TMPDIR": str(self.top),
        }
        self.repo = self.top / "demo"
        self.other = self.top / "other"
        for r in (self.repo, self.other):
            r.mkdir()
            self._git(r, "init", "-q", "-b", "main")
            (r / "Makefile").write_text(
                f"check:\n\t@echo run >> {self.out}/count\n", encoding="utf-8"
            )
            (r / ".gitignore").write_text(".claude/worktrees/\n", encoding="utf-8")
            self._git(r, "add", "Makefile", ".gitignore")
            self._git(r, "commit", "-qm", "base")
        self.wt = self.repo / ".claude" / "worktrees" / "w1"
        self._git(self.repo, "worktree", "add", "-q", "-b", "w1", str(self.wt), "main")

    def _git(self, cwd: Path, *args: str) -> str:
        p = subprocess.run(
            [REAL_GIT, *args],
            cwd=str(cwd),
            env=self.env,
            check=True,
            capture_output=True,
            text=True,
        )
        return p.stdout.strip()

    @property
    def root(self) -> Path:
        return resolver.state_dir(self.env)

    def _serve_sync(self, root, popen=None):
        if not gate.entries(root):
            return False
        calm = {
            "cores": {"total": 64},
            "load": [0.0, 0.0, 0.0],
            "memory": {"total_mb": 262144, "free_mb": 200000, "pressure": "normal"},
            "disks": [{"mount": "/", "total_gb": 1000.0, "free_gb": 500.0, "holds": ["job"]}],
            "faults": [],
        }
        fx = gate.Fx(
            env=dict(os.environ),
            idle=0,
            poll=0.02,
            load=lambda: 0.0,
            loads=lambda: (0.0, 0.0, 0.0),
            snapshot=lambda paths: calm,
            sample=lambda pgids: {},
        )
        gate.serve(root, fx)
        return True

    def test_r7_exit_2_usage_errors_even_when_slot_is_busy(self):
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(
            gate, "spawn_serve", lambda root, popen=None: False
        ):
            busy_entry = gate.enqueue(
                self.root,
                str(self.repo),
                ["/usr/bin/true"],
                dict(self.env),
                [],
                60,
                "existing",
                None,
                time.time(),
            )
            cases = [
                ["gate", "run", str(self.repo), "--no-queue", "--within", "5", "--", "/usr/bin/true"],
                ["gate", "run", str(self.repo), "--no-queue", "--wait", "--", "/usr/bin/true"],
                ["gate", "run", str(self.repo), "--json", "--", "/usr/bin/true"],
                ["gate", "run", str(self.repo), "--no-queue"],
                ["gate", "run", str(self.top / "missing"), "--no-queue", "--", "/usr/bin/true"],
                ["gate", "run", str(self.repo), "--no-queue", "--jvm", "--", "/usr/bin/true"],
            ]
            for argv in cases:
                rc, out, err = _cli_run(*argv)
                self.assertEqual(rc, 2, argv)
                self.assertEqual(out, "", argv)
                self.assertNotIn("unrecognized arguments", err, argv)
                self.assertEqual([e["id"] for e in gate.entries(self.root)], [busy_entry["id"]])

            # Dirty --check under busy slot also exits 2.
            (self.wt / "dirty.txt").write_text("x\n", encoding="utf-8")
            rc, out, _ = _cli_run("gate", "run", str(self.wt), "--check", "--no-queue")
            self.assertEqual((rc, out), (2, ""))
            self.assertEqual([e["id"] for e in gate.entries(self.root)], [busy_entry["id"]])

    def test_r7_exit_3_busy_slot_plain_and_json_and_priority_position(self):
        now = time.time()
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(
            gate, "spawn_serve", lambda root, popen=None: False
        ):
            j_other = gate.enqueue(
                self.root, str(self.other), ["/usr/bin/true"], dict(self.env), [], 60, "", None, now
            )
            j1 = gate.enqueue(
                self.root, str(self.repo), ["/usr/bin/true"], dict(self.env), [], 60, "", None, now + 1
            )
            j2 = gate.enqueue(
                self.root, str(self.repo), ["/usr/bin/true"], dict(self.env), [], 60, "", None, now + 2
            )
            before_ids = [j_other["id"], j1["id"], j2["id"]]

            # Linked worktree shares repo_key with self.repo -> busy, position 4.
            rc, out, _ = _cli_run(
                "gate", "run", str(self.wt), "--no-queue", "--", "/usr/bin/true"
            )
            self.assertEqual(rc, 3)
            self.assertEqual(
                out, "busy: 2 of this repo's jobs ahead, position 4; queued nothing\n"
            )
            self.assertEqual([e["id"] for e in gate.entries(self.root)], before_ids)

            # With --priority, pick_order places it at demo's first waiting slot (position 2).
            rc_p, out_p, _ = _cli_run(
                "gate", "run", str(self.wt), "--no-queue", "--priority", "--", "/usr/bin/true"
            )
            self.assertEqual(rc_p, 3)
            self.assertEqual(
                out_p, "busy: 2 of this repo's jobs ahead, position 2; queued nothing\n"
            )

            # Under --json, prints one object {"busy": true, "position": p, "ahead": [ids]}.
            rc_j, out_j, _ = _cli_run(
                "gate", "run", str(self.wt), "--no-queue", "--json", "--", "/usr/bin/true"
            )
            self.assertEqual(rc_j, 3)
            self.assertEqual(
                json.loads(out_j),
                {"busy": True, "position": 4, "ahead": [j1["id"], j2["id"]]},
            )
            self.assertEqual([e["id"] for e in gate.entries(self.root)], before_ids)

    def test_r7_exit_0_free_slot_runs_green_and_ignores_stored_kept_check(self):
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(
            gate, "spawn_serve", self._serve_sync
        ):
            # Queue and run a standard --check first to leave a stored green check.json.
            rc1, _, err1 = _cli_run("gate", "run", str(self.wt), "--check")
            self.assertEqual(rc1, 0, err1)
            self.assertEqual(len((self.out / "count").read_text(encoding="utf-8").splitlines()), 1)

            # Confirm plain `gate run --check` would take the kept record without running again.
            rc_kept, out_kept, _ = _cli_run("gate", "run", str(self.wt), "--check")
            self.assertEqual(rc_kept, 0)
            self.assertTrue(out_kept.startswith("kept "), out_kept)
            self.assertEqual(len((self.out / "count").read_text(encoding="utf-8").splitlines()), 1)

            # `--no-queue` ignores the stored green record, runs make check fresh, and exits 0.
            rc_nq, out_nq, err_nq = _cli_run(
                "gate", "run", str(self.wt), "--check", "--no-queue"
            )
            self.assertEqual(rc_nq, 0, err_nq)
            self.assertFalse(out_nq.startswith("kept "), out_nq)
            self.assertIn(": exit 0 in ", out_nq)
            self.assertEqual(len((self.out / "count").read_text(encoding="utf-8").splitlines()), 2)

    def test_r7_exit_1_free_slot_red_job_and_cut_codes_map_to_1(self):
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(
            gate, "spawn_serve", self._serve_sync
        ):
            rc, out, err = _cli_run(
                "gate",
                "run",
                str(self.repo),
                "--no-queue",
                "--",
                "/bin/sh",
                "-c",
                "echo 'ERROR: probe failed'; echo tail-marker; exit 7",
            )
            self.assertEqual(rc, 1, err)
            lines = out.splitlines()
            self.assertGreaterEqual(len(lines), 2)
            self.assertIn(": exit 7 in ", lines[0])
            self.assertIn("tail-marker", lines)

        # Simulate wall cut (124) and runner died (125): strict_code != 0 maps to exit 1.
        for code in (124, 125):
            shutil.rmtree(gate._queue(self.root), ignore_errors=True)
            with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(
                gate, "spawn_serve", lambda root, popen=None: False
            ), mock.patch.object(
                gate,
                "wait",
                return_value=(
                    0,
                    {
                        "id": "20261215-120000-99",
                        "repo": str(self.repo),
                        "exit": code,
                        "seconds": 1.0,
                        "cut": "wall cut" if code == 124 else "runner died",
                        "log": str(self.top / "no.log"),
                    },
                ),
            ):
                rc_c, out_c, _ = _cli_run(
                    "gate", "run", str(self.repo), "--no-queue", "--", "/usr/bin/true"
                )
                self.assertEqual(rc_c, 1, (code, out_c))

    def _snapshot(self, folder: Path) -> dict:
        return {
            str(p.relative_to(folder)): p.read_bytes() if p.is_file() else None
            for p in sorted(folder.rglob("*"))
        } if folder.exists() else {}

    def test_r3_no_queue_with_in_job_is_a_usage_error(self):
        """ss1-...-2 R3: `--no-queue` with `--in-job` exits 2 before the slot is probed and
        before any `make` runs, busy slot or free, green Makefile or red."""
        fake = self.top / "fake-bin"
        fake.mkdir()
        (fake / "make").write_text(
            f'#!/bin/sh\necho "$@" >> "{self.out}/make-ran"\nexec /usr/bin/make "$@"\n',
            encoding="utf-8",
        )
        (fake / "make").chmod(0o755)
        gid = "20261216-120000-41"
        env = {**self.env, "PATH": f"{fake}:{self.env['PATH']}", gate.JOB_MARK: gid}
        green = (self.wt / "Makefile").read_text(encoding="utf-8")
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(
            gate, "spawn_serve", lambda root, popen=None: False
        ):
            for name, text in (("green", green), ("red", "check:\n\t@exit 9\n")):
                (self.wt / "Makefile").write_text(text, encoding="utf-8")
                self._git(self.wt, "add", "Makefile")
                self._git(self.wt, "commit", "-q", "--allow-empty", "-m", name)
                for busy in (True, False):
                    shutil.rmtree(gate._queue(self.root), ignore_errors=True)
                    if busy:
                        gate.enqueue(self.root, str(self.repo), ["/usr/bin/true"],
                                     dict(self.env), [], 60, "existing", None, time.time())
                    before = self._snapshot(gate._queue(self.root))
                    for argv in (["--check", "--in-job", "--no-queue"],
                                 ["--in-job", "--no-queue"]):
                        rc, out, err = _cli_run("gate", "run", str(self.wt), *argv)
                        where = (busy, name, argv)
                        self.assertEqual((rc, out), (2, ""), (where, err))
                        self.assertEqual(len(err.strip().splitlines()), 1, (where, err))
                        self.assertIn("--no-queue", err, where)
                        self.assertIn("--in-job", err, where)
                        self.assertFalse((self.out / "make-ran").exists(), where)
                        self.assertFalse((self.out / "count").exists(), where)
                        self.assertFalse(
                            (gate.entry_dir(self.root, gid) / land.CHECK_FILE).exists(), where)
                        self.assertEqual(self._snapshot(gate._queue(self.root)), before, where)

    def _probe(self, *argv):
        """`gate run <repo> --no-queue -- /usr/bin/true`, nothing served and the wait at once:
        a call that queues returns 0 rather than waiting without end."""
        done = {"id": "20261216-120000-99", "repo": str(self.repo), "exit": 0, "seconds": 0.0,
                "cut": None, "log": str(self.top / "no.log")}
        with mock.patch.object(gate, "spawn_serve", lambda root, popen=None: False), \
                mock.patch.object(gate, "wait", return_value=(0, done)):
            return _cli_run("gate", "run", str(self.repo), "--no-queue", *argv,
                            "--", "/usr/bin/true")

    def test_m18_no_queue_never_takes_an_open_entry(self):
        with mock.patch.dict(os.environ, self.env, clear=True):
            tree = gate.clean_tree(os.path.realpath(str(self.repo)))
            self.assertIsNotNone(tree)
            e = gate.enqueue(self.root, str(self.repo), ["/usr/bin/true"], dict(self.env), [],
                             60, "", None, time.time(), tree=tree)
            rc, out, err = self._probe()
            self.assertEqual(rc, 3, out + err)
            self.assertNotIn("open ", out + err)
            self.assertEqual(
                out, "busy: 1 of this repo's jobs ahead, position 2; queued nothing\n")
            self.assertEqual([x["id"] for x in gate.entries(self.root)], [e["id"]])

    def test_m23_a_running_entry_alone_makes_the_slot_busy(self):
        with mock.patch.dict(os.environ, self.env, clear=True):
            e = gate.enqueue(self.root, str(self.repo), ["/usr/bin/true"], dict(self.env), [],
                             60, "", None, time.time())
            (gate.gate_dir(self.root) / "runner.json").write_text(json.dumps(
                {"pid": os.getpid(), "running": [{"id": e["id"], "pgid": os.getpid()}]}),
                encoding="utf-8")
            self.assertEqual(gate._running_ids(self.root), [e["id"]])
            rc, out, err = self._probe("--json")
            self.assertEqual(rc, 3, out + err)
            self.assertEqual(json.loads(out)["ahead"], [e["id"]])
            self.assertEqual([x["id"] for x in gate.entries(self.root)], [e["id"]])

    def test_m26_an_entry_with_its_result_does_not_make_the_slot_busy(self):
        with mock.patch.dict(os.environ, self.env, clear=True):
            e = gate.enqueue(self.root, str(self.repo), ["/usr/bin/true"], dict(self.env), [],
                             60, "", None, time.time())
            gate.result_path(self.root, e["id"]).parent.mkdir(parents=True, exist_ok=True)
            gate.result_path(self.root, e["id"]).write_text(
                json.dumps({"id": e["id"], "exit": 0}), encoding="utf-8")
            key = gate.repo_key(os.path.realpath(str(self.repo)))
            self.assertIsNone(gate.busy_slot(self.root, key, False, time.time()))
            rc, out, err = self._probe()
            self.assertEqual(rc, 0, out + err)
            self.assertNotIn("busy", out)

    def test_r7_help_names_no_queue_and_its_four_exits(self):
        with mock.patch.dict(os.environ, self.env, clear=True):
            rc, out, _ = _cli_run("gate", "run", "--help")
        self.assertEqual(rc, 0)
        self.assertIn("--no-queue", out)
        for code in ("0", "1", "2", "3"):
            self.assertIn(code, out)


if __name__ == "__main__":
    unittest.main()
