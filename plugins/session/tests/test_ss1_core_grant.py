"""Row ss1-gate-links-reuse-noqueue, R8 to R10: yamlsubset block list of flat block mappings
and resolver.gate_config parity, `--cpu` on `gate land`, `gate train` and `gate batch-merge`
(including 1-car train forwarding), and `history_class` skipping CPU readings capped at the
job's own granted cores. Every test uses temp roots and hermetic git."""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

SESSION_ROOT = Path(__file__).resolve().parents[1]
for _p in (SESSION_ROOT / "plugin" / "lib", SESSION_ROOT / "plugin" / "lib" / "_vendor"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from claude_session import cli, gate, machine, resolver  # noqa: E402
from claude_session.yamlsubset import YAMLSubsetError, dump, load  # noqa: E402

REAL_GIT = shutil.which("git")


def _cli_run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            rc = cli.main(list(argv))
        except SystemExit as exc:
            rc = exc.code if isinstance(exc.code, int) else 1
    return rc, out.getvalue(), err.getvalue()


class CoreGrantTest(unittest.TestCase):
    def setUp(self):
        self.top = Path(os.path.realpath(tempfile.mkdtemp(prefix="ss1-grant-")))
        self.addCleanup(shutil.rmtree, self.top, True)
        self.home = self.top / "home"
        self.state = self.top / "state"
        self.cfg = self.top / "config"
        for d in (self.home, self.state, self.cfg):
            d.mkdir(parents=True)
        self.env = {
            "HOME": str(self.home),
            "XDG_STATE_HOME": str(self.state),
            "XDG_CONFIG_HOME": str(self.cfg),
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "demo-author",
            "GIT_AUTHOR_EMAIL": "demo-author",
            "GIT_COMMITTER_NAME": "demo-author",
            "GIT_COMMITTER_EMAIL": "demo-author",
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "TMPDIR": str(self.top),
        }

    @property
    def root(self) -> Path:
        return resolver.state_dir(self.env)

    def test_r8_block_list_of_block_mappings_refusals_roundtrip_and_gate_config(self):
        block_text = (
            "gate:\n"
            "  classes:\n"
            "    - repo: demo\n"
            '      command: "*"\n'
            "      cpu: 4\n"
            "      mem_mb: 4096\n"
        )
        flow_text = (
            "gate:\n"
            "  classes:\n"
            '    - {repo: demo, command: "*", cpu: 4, mem_mb: 4096}\n'
        )
        doc = load(block_text)
        self.assertEqual(doc, load(flow_text))
        self.assertEqual(load(dump(doc)), doc)

        prof = self.home / ".claude" / "agentik" / "profiles.yaml"
        prof.parent.mkdir(parents=True, exist_ok=True)
        prof.write_text(block_text, encoding="utf-8")
        cfg_block = resolver.gate_config(self.env)
        prof.write_text(flow_text, encoding="utf-8")
        cfg_flow = resolver.gate_config(self.env)
        self.assertEqual(
            cfg_block["classes"],
            [{"repo": "demo", "command": "*", "cpu": 4, "mem_mb": 4096}],
        )
        self.assertEqual(cfg_block["classes"], cfg_flow["classes"])

        refusals = [
            ("a:\n  - k:\n      sub: 1\n", 3, "nested block"),
            ("a:\n  - x: 1\n    k:\n      sub: 1\n", 4, "nested block"),
            ("a:\n  - k: [1, 2]\n", 2, "flow collection"),
            ("a:\n  - x: 1\n    k: {sub: 1}\n", 3, "flow collection"),
            ("a:\n  - k: 1\n    k: 2\n", 3, "duplicate key"),
            ("a:\n  - k:\n", 2, "key with no value"),
            ("a:\n  - x: 1\n    k:\n", 3, "key with no value"),
            ("a:\n  - k: 1\n   m: 2\n", 3, "bad indentation"),
            ("a:\n  - k: 1\n      m: 2\n", 3, "bad indentation"),
            ("a:\n  -   k: 1\n    m: 2\n", 2, "bad indentation"),
            ("a:\n  - k: 1\n\tm: 2\n", 3, "tab"),
        ]
        for text, want_line, reason in refusals:
            with self.assertRaises(YAMLSubsetError, msg=text) as ctx:
                load(text)
            self.assertIn(reason, ctx.exception.reason)
            self.assertEqual(ctx.exception.line, want_line)

    def test_r9_cpu_on_land_train_and_batch_merge_and_bad_values(self):
        repo = self.top / "demo"
        repo.mkdir()
        subprocess.run(
            [REAL_GIT, "init", "-q", "-b", "main"],
            cwd=str(repo),
            env=self.env,
            check=True,
        )
        m1 = self.top / "m1.txt"
        m2 = self.top / "m2.txt"
        m1.write_text("Merge b1: one\n", encoding="utf-8")
        m2.write_text("Merge b2: two\n", encoding="utf-8")

        # Profile sets cpu: 2 so we prove --cpu overrides gate.classes too.
        prof = self.home / ".claude" / "agentik" / "profiles.yaml"
        prof.parent.mkdir(parents=True, exist_ok=True)
        prof.write_text(
            'gate:\n  classes:\n    - {repo: demo, command: "*", cpu: 2, mem_mb: 2048}\n',
            encoding="utf-8",
        )

        def fake_wait(root, gid, *a, **kw):
            return 0, {
                "id": gid,
                "repo": str(repo),
                "exit": 0,
                "seconds": 0.1,
                "cut": None,
                "log": str(self.top / "fake.log"),
            }

        calls = [
            (["gate", "land", "--cpu", "6", str(repo), "b1", "a" * 40, str(m1)], 6),
            (["gate", "train", "--cpu", "7", str(repo), "b1", "a" * 40, str(m1)], 7),
            (
                [
                    "gate",
                    "train",
                    "--cpu",
                    "5",
                    str(repo),
                    "b1",
                    "a" * 40,
                    str(m1),
                    "b2",
                    "b" * 40,
                    str(m2),
                ],
                5,
            ),
            (
                [
                    "gate",
                    "batch-merge",
                    "--cpu",
                    "8",
                    str(repo),
                    "b1",
                    "a" * 40,
                    str(m1),
                    "b2",
                    "b" * 40,
                    str(m2),
                ],
                8,
            ),
        ]
        for argv, want_cpu in calls:
            shutil.rmtree(self.state, ignore_errors=True)
            self.state.mkdir(parents=True)
            (self.top / "fake.log").write_text("land demo: ok aaaa, main readied\ntrain demo: ok bbbb, 2 cars, check id\n", encoding="utf-8")
            with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(
                gate, "spawn_serve", lambda root, popen=None: False
            ), mock.patch.object(gate, "wait", fake_wait):
                _cli_run(*argv)
                entries = gate.entries(self.root)
                self.assertEqual(len(entries), 1, argv)
                self.assertEqual(entries[0]["cpu"], want_cpu, argv)
                self.assertEqual(entries[0]["mem_mb"], 2048, argv)

        # Bad --cpu values exit 2 and queue nothing.
        shutil.rmtree(self.state, ignore_errors=True)
        self.state.mkdir(parents=True)
        for verb in ("land", "train", "batch-merge"):
            for bad in ("0", "-1", "abc", "1.5"):
                with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(
                    gate, "spawn_serve", lambda root, popen=None: False
                ):
                    rc, _, _ = _cli_run(
                        "gate", verb, "--cpu", bad, str(repo), "b1", "a" * 40, str(m1)
                    )
                    self.assertEqual(rc, 2, (verb, bad))
                    self.assertEqual(gate.entries(self.root), [])

    def test_r10_history_class_skips_capped_grant_and_keeps_below_above_and_old(self):
        repo = self.top / "demo"
        repo.mkdir()
        real = os.path.realpath(str(repo))
        cmd = ["go", "test"]

        def write_results(rows):
            shutil.rmtree(self.state, ignore_errors=True)
            self.state.mkdir(parents=True)
            for idx, r in enumerate(rows, 1):
                gid = f"20261215-12000{idx}-{idx}"
                d = gate.entry_dir(self.root, gid)
                d.mkdir(parents=True)
                doc = {"id": gid, "repo": real, "command": cmd, **r}
                (d / "result.json").write_text(json.dumps(doc), encoding="utf-8")

        # Capped run at 1 (ceil(9.5 / 10) == 1 == cpu) -> no cpu reading, default 4 applies; mem_mb kept.
        write_results([{"cpu_seconds": 9.5, "seconds": 10.0, "cpu": 1, "peak_mb": 800}])
        self.assertEqual(gate.history_class(self.root, real, cmd), {"mem_mb": 1000})
        self.assertEqual(
            gate.job_class(self.root, real, cmd),
            {"cpu": machine.DEFAULT_CLASS["cpu"], "mem_mb": 1000},
        )

        # Run at 2 of a grant of 4 -> gives 2.
        write_results(
            [
                {"cpu_seconds": 9.5, "seconds": 10.0, "cpu": 1, "peak_mb": 800},
                {"cpu_seconds": 18.0, "seconds": 10.0, "cpu": 4, "peak_mb": 800},
            ]
        )
        self.assertEqual(gate.history_class(self.root, real, cmd), {"cpu": 2, "mem_mb": 1000})
        self.assertEqual(gate.job_class(self.root, real, cmd), {"cpu": 2, "mem_mb": 1000})

        # Old result with no granted cpu key -> reads as before (1).
        write_results([{"cpu_seconds": 9.5, "seconds": 10.0, "peak_mb": 800}])
        self.assertEqual(gate.history_class(self.root, real, cmd), {"cpu": 1, "mem_mb": 1000})
        self.assertEqual(gate.job_class(self.root, real, cmd), {"cpu": 1, "mem_mb": 1000})

        # Malformed cpu/seconds/cpu_seconds never raise and fall back cleanly.
        write_results(
            [
                {"cpu_seconds": 10.0, "seconds": 10.0, "cpu": True},
                {"cpu_seconds": 10.0, "seconds": 10.0, "cpu": 0},
                {"cpu_seconds": 10.0, "seconds": 10.0, "cpu": "1"},
                {"cpu_seconds": 10.0, "seconds": 0},
                {"cpu_seconds": -5.0, "seconds": 10.0, "cpu": 2},
            ]
        )
        self.assertEqual(gate.history_class(self.root, real, cmd), {"cpu": 1})


if __name__ == "__main__":
    unittest.main()
