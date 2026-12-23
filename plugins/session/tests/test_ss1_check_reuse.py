"""Row ss1-gate-links-reuse-noqueue, R1 to R5: component check_links from components.tsv, safe
batch-merge scratch links, cross-session check reuse by uid and resolved tool digests rather than
PATH, AGENTIK_CPUS=1 in unattended.child_env, and bare_env keeping the push barrier's pairs alone
of the inherited git config variables (row ss1-gate-links-reuse-noqueue-2, R1, R2). Every test
uses temp roots and hermetic git."""

import hashlib
import io
import json
import os
import shutil
import stat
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

from agentik_runner import train as runner_train  # noqa: E402
from agentik_runner.land import GRAFTS, NO_REPLACE  # noqa: E402
from claude_session import cli, gate, land, resolver, train, unattended  # noqa: E402

RUNNER = SESSION_ROOT / "plugin" / "lib" / "agentik-session"
REAL_GIT = shutil.which("git")
REAL_MAKE = shutil.which("make")


def _exe(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)
    return path


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()[:16]


def _cli_run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            rc = cli.main(list(argv))
        except SystemExit as exc:
            rc = exc.code if isinstance(exc.code, int) else 1
    return rc, out.getvalue(), err.getvalue()


class HermeticBox:
    """A temp home, state root, fixture tool bins, main checkout and linked worktree."""

    def __init__(self):
        self.top = Path(os.path.realpath(tempfile.mkdtemp(prefix="ss1-reuse-")))
        self.home = self.top / "home"
        self.state = self.top / "state"
        self.cfg = self.top / "config"
        self.out = self.top / "out"
        for d in (self.home, self.state, self.cfg, self.out):
            d.mkdir(parents=True)
        self.bin_real = self.top / "tools-real"
        self.bin_a = self.top / "bin-a"
        self.bin_b = self.top / "bin-b"
        self._build_tools()
        self.base_env = {
            "HOME": str(self.home),
            "XDG_STATE_HOME": str(self.state),
            "XDG_CONFIG_HOME": str(self.cfg),
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "demo-author",
            "GIT_AUTHOR_EMAIL": "demo-author",
            "GIT_COMMITTER_NAME": "demo-author",
            "GIT_COMMITTER_EMAIL": "demo-author",
            "PATH": f"{self.bin_a}:/usr/bin:/bin",
            "TMPDIR": str(self.top),
            "LC_CTYPE": "UTF-8",
            **(
                {"__CF_USER_TEXT_ENCODING": os.environ["__CF_USER_TEXT_ENCODING"]}
                if "__CF_USER_TEXT_ENCODING" in os.environ
                else {}
            ),
        }
        self.repo = self.top / "demo"
        self.repo.mkdir()
        self.git(self.repo, "init", "-q", "-b", "main")
        mk = (
            "check:\n"
            f"\t@echo run >> {self.out}/count\n"
            f"\t@/usr/bin/env > {self.out}/env.$$CLAUDE_SESSION_GATE_JOB\n"
            "hygiene:\n\t@true\n"
            "hygiene-range:\n\t@true\n"
        )
        (self.repo / "Makefile").write_text(mk, encoding="utf-8")
        (self.repo / ".gitignore").write_text(
            "/.claude/worktrees/\n/.venv\n/.venv-floor\n", encoding="utf-8"
        )
        self.git(self.repo, "add", "Makefile", ".gitignore")
        self.git(self.repo, "commit", "-qm", "base")
        self.tree = self.repo / ".claude" / "worktrees" / "work"
        self.git(self.repo, "worktree", "add", "-q", "-b", "work", str(self.tree), "main")
        (self.tree / "work.txt").write_text("work\n", encoding="utf-8")
        self.git(self.tree, "add", "work.txt")
        self.git(self.tree, "commit", "-qm", "work")
        self.sha = self.git(self.tree, "rev-parse", "HEAD")
        self.msg = self.top / "merge.txt"
        self.msg.write_text("Merge work: demo change\n", encoding="utf-8")

    def _build_tools(self):
        self.bin_real.mkdir()
        self.bin_a.mkdir()
        self.bin_b.mkdir()
        _exe(
            self.bin_real / "make",
            f'#!/bin/sh\nif [ "$1" = "--version" ]; then echo "GNU Make 4.99-fixture"; exit 0; fi\nexec "{REAL_MAKE}" "$@"\n',
        )
        _exe(
            self.bin_real / "git",
            f'#!/bin/sh\nif [ "$1" = "--version" ]; then echo "git version 2.99-fixture"; exit 0; fi\nexec "{REAL_GIT}" "$@"\n',
        )
        _exe(
            self.bin_real / "python3",
            f'#!/bin/sh\nif [ "$1" = "--version" ]; then echo "Python 3.99-fixture"; exit 0; fi\nexec "{sys.executable}" "$@"\n',
        )
        _exe(
            self.bin_real / "go",
            '#!/bin/sh\nif [ "$1" = "version" ]; then echo "go version go1.99-fixture darwin/arm64"; exit 0; fi\nexit 0\n',
        )
        for name in ("make", "git", "python3", "go"):
            (self.bin_a / name).symlink_to(self.bin_real / name)
            (self.bin_b / name).symlink_to(self.bin_real / name)

    def close(self):
        shutil.rmtree(self.top, ignore_errors=True)

    def git(self, cwd: Path, *args: str) -> str:
        p = subprocess.run(
            [REAL_GIT, *args],
            cwd=str(cwd),
            env=self.base_env,
            check=True,
            capture_output=True,
            text=True,
        )
        return p.stdout.strip()

    @property
    def root(self) -> Path:
        return resolver.state_dir(self.base_env)

    def count(self) -> int:
        f = self.out / "count"
        return len(f.read_text(encoding="utf-8").splitlines()) if f.exists() else 0

    def run_in_job_check(self, gid="20261215-120000-1", extra_env=None) -> dict:
        d = gate.entry_dir(self.root, gid)
        d.mkdir(parents=True, exist_ok=True)
        cmd = [*gate.self_argv(), *gate.CHECK_JOB, os.path.realpath(str(self.tree))]
        env = {**self.base_env, **(extra_env or {}), gate.JOB_MARK: gid}
        with mock.patch.dict(os.environ, env, clear=True):
            code, _ = land.run_check(str(self.tree), self.root, gid)
        assert code == 0
        res = {
            "id": gid,
            "repo": os.path.realpath(str(self.tree)),
            "command": cmd,
            "exit": 0,
            "cut": None,
            "key": gate.repo_key(str(self.tree)),
            "head": self.sha,
            "dirty": {"start": 0, "end": 0},
            "make_env": [],
        }
        gate.result_path(self.root, gid).write_text(json.dumps(res), encoding="utf-8")
        return json.loads((d / "check.json").read_text(encoding="utf-8"))


class CheckLinksAndBatchMergeTest(unittest.TestCase):
    def setUp(self):
        self.box = HermeticBox()
        self.addCleanup(self.box.close)

    def test_r1_batch_merge_links_component_venvs_and_records_all_six(self):
        repo = self.box.repo
        (repo / "components.tsv").write_text(
            "# name\tprefix\tsource\n"
            "\n"
            "alpha\tplugins/a\tdemo-a\n"
            "beta\tplugins/b\tdemo-b\n",
            encoding="utf-8",
        )
        for sub in ("plugins/a", "plugins/b"):
            (repo / sub).mkdir(parents=True)
            (repo / sub / ".gitignore").write_text(".venv\n.venv-floor\n", encoding="utf-8")
        probe = self.box.out / "scratch_links.json"
        (repo / "Makefile").write_text(
            "check:\n"
            f'\t@"{sys.executable}" -c \'import json, os; names = [".venv", ".venv-floor", '
            '"plugins/a/.venv", "plugins/a/.venv-floor", "plugins/b/.venv", "plugins/b/.venv-floor"]; '
            f'open("{probe}", "w").write(json.dumps({{n: os.path.islink(n) for n in names}}))\' \n'
            "hygiene:\n\t@true\n"
            "hygiene-range:\n\t@true\n",
            encoding="utf-8",
        )
        self.box.git(
            repo,
            "add",
            "components.tsv",
            "plugins/a/.gitignore",
            "plugins/b/.gitignore",
            "Makefile",
        )
        self.box.git(repo, "commit", "-qm", "add components")
        # Create venvs in main checkout for plugins/a only; plugins/b has none.
        (repo / "plugins" / "a" / ".venv").mkdir()
        (repo / "plugins" / "a" / ".venv-floor").mkdir()

        shas, msgs = {}, {}
        for car in ("c1", "c2"):
            wt = repo / ".claude" / "worktrees" / car
            self.box.git(repo, "worktree", "add", "-q", "-b", car, str(wt), "main")
            (wt / f"{car}.txt").write_text(f"{car}\n", encoding="utf-8")
            self.box.git(wt, "add", f"{car}.txt")
            self.box.git(wt, "commit", "-qm", car)
            shas[car] = self.box.git(wt, "rev-parse", "HEAD")
            msgs[car] = self.box.top / f"msg-{car}.txt"
            msgs[car].write_text(f"Merge {car}: demo car\n", encoding="utf-8")

        gid = "20261215-120000-10"
        gate.entry_dir(self.box.root, gid).mkdir(parents=True)
        argv = [
            sys.executable,
            str(RUNNER),
            "gate",
            "train",
            "--in-job",
            str(repo),
            "c1",
            shas["c1"],
            str(msgs["c1"]),
            "c2",
            shas["c2"],
            str(msgs["c2"]),
        ]
        p = subprocess.run(
            argv,
            cwd=str(self.box.top),
            env={**self.box.base_env, gate.JOB_MARK: gid},
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        want_links = {
            ".venv": False,
            ".venv-floor": False,
            "plugins/a/.venv": True,
            "plugins/a/.venv-floor": True,
            "plugins/b/.venv": False,
            "plugins/b/.venv-floor": False,
        }
        self.assertEqual(json.loads(probe.read_text(encoding="utf-8")), want_links)
        rec = json.loads(
            (gate.entry_dir(self.box.root, gid) / "check.json").read_text(encoding="utf-8")
        )
        self.assertEqual(rec["links"], want_links)

    def test_r1_malformed_rows_bounds_unignored_and_user_override(self):
        d = self.box.top / "tsv-probe"
        d.mkdir()
        (d / "components.tsv").write_bytes(
            b"# header\n"
            b"\n"
            b"onlyonefield\n"
            b"empty\t\tsrc\n"
            b"abs\t/etc/venv\tsrc\n"
            b"dot\t.\tsrc\n"
            b"dot2\tplugins/./x\tsrc\n"
            b"up\t..\tsrc\n"
            b"up2\tplugins/../x\tsrc\n"
            b"slash\tplugins//x\tsrc\n"
            b"trail\tplugins/x/\tsrc\n"
            b"back\tplugins\\x\tsrc\n"
            b"nul\tplugins/\x00x\tsrc\n"
            b"ctrl\tplugins/\x1fx\tsrc\n"
            b"vt\tplugins/\x0bx\tsrc\n"
            b"c1\tplugins/\xc2\x85x\tsrc\n"
            b"good\tplugins/good\tsrc\n"
        )
        notes = []
        with mock.patch.dict(os.environ, self.box.base_env, clear=True):
            names = land.SessionChecks().links(str(d))
        self.assertEqual(
            names,
            [".venv", ".venv-floor", "plugins/good/.venv", "plugins/good/.venv-floor"],
        )
        cfg = resolver.gate_config(self.box.base_env, notes.append, tree=str(d))
        self.assertEqual(cfg["check_links"], names)
        self.assertEqual(len(notes), 14)
        for idx, expected_ln in enumerate(range(3, 17)):
            self.assertIn(f"line {expected_ln}", notes[idx])

        # Exact 65,536-byte file reads; 65,537-byte file falls back to root names + 1 note.
        row = b"ok\tplugins/ok\tsrc\n"
        pad = b"#" + b"x" * (65536 - len(row) - 2) + b"\n"
        exact = pad + row
        self.assertEqual(len(exact), 65536)
        (d / "components.tsv").write_bytes(exact)
        notes_ok = []
        self.assertEqual(
            resolver.gate_config(self.box.base_env, notes_ok.append, tree=str(d))["check_links"],
            [".venv", ".venv-floor", "plugins/ok/.venv", "plugins/ok/.venv-floor"],
        )
        self.assertEqual(notes_ok, [])

        (d / "components.tsv").write_bytes(b"#" + exact)
        notes_big = []
        self.assertEqual(
            resolver.gate_config(self.box.base_env, notes_big.append, tree=str(d))["check_links"],
            [".venv", ".venv-floor"],
        )
        self.assertEqual(len(notes_big), 1)

        # CRLF line endings (2-col and 3-col, blank line) and leading UTF-8 BOM read cleanly;
        # embedded CR inside a prefix is still rejected; FIFO and symlink fall back with 1 note.
        (d / "components.tsv").write_bytes(
            b"\xef\xbb\xbf# bom header\r\n\r\na\tplugins/a\r\nb\tplugins/b\tsrc\r\n"
            b"badcr\tplugins/x\ry\tsrc\r\n"
        )
        notes_crlf = []
        self.assertEqual(
            resolver.gate_config(self.box.base_env, notes_crlf.append, tree=str(d))["check_links"],
            [
                ".venv",
                ".venv-floor",
                "plugins/a/.venv",
                "plugins/a/.venv-floor",
                "plugins/b/.venv",
                "plugins/b/.venv-floor",
            ],
        )
        self.assertEqual(len(notes_crlf), 1)
        self.assertIn("line 5", notes_crlf[0])

        d_fifo = self.box.top / "tsv-fifo"
        d_fifo.mkdir()
        os.mkfifo(str(d_fifo / "components.tsv"))
        notes_fifo = []
        self.assertEqual(
            resolver.gate_config(self.box.base_env, notes_fifo.append, tree=str(d_fifo))["check_links"],
            [".venv", ".venv-floor"],
        )
        self.assertEqual(len(notes_fifo), 1)

        # User-set gate.check_links wins alone even when components.tsv exists.
        (d / "components.tsv").write_bytes(row)
        prof = self.box.home / ".claude" / "agentik" / "profiles.yaml"
        prof.parent.mkdir(parents=True, exist_ok=True)
        prof.write_text("gate:\n  check_links: [custom/.venv]\n", encoding="utf-8")
        self.assertEqual(
            resolver.gate_config(self.box.base_env, tree=str(d))["check_links"],
            ["custom/.venv"],
        )

        # scratch_add skips missing parent and unignored names without raising and logs notes.
        repo = self.box.repo
        (repo / "unignored-venv").mkdir()
        (repo / "missing-parent" / ".venv").mkdir(parents=True)
        (repo / "dir-only").mkdir()
        (repo / "dir-only" / ".gitignore").write_text(".venv/\n", encoding="utf-8")
        self.box.git(repo, "add", "dir-only/.gitignore")
        self.box.git(repo, "commit", "-qm", "dir-only ignore")
        (repo / "dir-only" / ".venv").mkdir()
        m0 = self.box.git(repo, "rev-parse", "HEAD")
        scratch = repo / ".claude" / "worktrees" / "train-safe"
        linked = []

        class CustomChecks(land.SessionChecks):
            def links(self, tree=None):
                return ["unignored-venv", "missing-parent/.venv", "dir-only/.venv"]

        with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as err_fh:
            with mock.patch.object(sys, "stderr", err_fh):
                try:
                    train.scratch_add(str(repo), str(scratch), m0, linked, checks=CustomChecks())
                finally:
                    runner_train.scratch_remove(str(repo), str(scratch), linked)
            err_fh.seek(0)
            err_text = err_fh.read()
        self.assertEqual(linked, [])
        for skipped in ("unignored-venv", "missing-parent/.venv", "dir-only/.venv"):
            self.assertIn(skipped, err_text)


class CheckReuseAndEnvScrubTest(unittest.TestCase):
    def setUp(self):
        self.box = HermeticBox()
        self.addCleanup(self.box.close)

    def test_r2_r3_path_differs_alone_keeps_record_and_dry_run_takes(self):
        gid = "20261215-120000-1"
        rec = self.box.run_in_job_check(gid, {"PATH": f"{self.box.bin_a}:/usr/bin:/bin"})
        self.assertEqual(rec["uid"], os.getuid())
        self.assertEqual(set(rec["tools"]), {"make", "git", "python3", "go"})
        for val in rec["tools"].values():
            self.assertIsInstance(val, str)
            self.assertEqual(len(val), 16)
        raw_json = (gate.entry_dir(self.box.root, gid) / "check.json").read_text(encoding="utf-8")
        self.assertNotIn("fixture", raw_json)
        self.assertNotIn(str(self.box.bin_real), raw_json)

        # Landing under bin_b (different PATH, same resolved tool realpaths & versions)
        env_b = {**self.box.base_env, "PATH": f"{self.box.bin_b}:/bin:/usr/bin"}
        p_dry = subprocess.run(
            [
                sys.executable,
                str(RUNNER),
                "gate",
                "land",
                "--dry-run",
                str(self.box.repo),
                "work",
                self.box.sha,
                str(self.box.msg),
            ],
            cwd=str(self.box.top),
            env=env_b,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(p_dry.returncode, 0, p_dry.stderr)
        self.assertIn(f"check: would take {gid}", p_dry.stdout.splitlines())

        lid = "20261215-120000-2"
        gate.entry_dir(self.box.root, lid).mkdir(parents=True, exist_ok=True)
        p = subprocess.run(
            [
                sys.executable,
                str(RUNNER),
                "gate",
                "land",
                "--in-job",
                str(self.box.repo),
                "work",
                self.box.sha,
                str(self.box.msg),
            ],
            cwd=str(self.box.top),
            env={**env_b, gate.JOB_MARK: lid},
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertTrue(p.stdout.strip().endswith(f", check {gid}"), p.stdout)
        self.assertEqual(self.box.count(), 1)

    def test_r3_tool_realpath_differs_and_absent_both_sides_matches(self):
        # Remove go from both bin_a and bin_b and pass isolated PATH without system go.
        (self.box.bin_a / "go").unlink()
        (self.box.bin_b / "go").unlink()
        gid = "20261215-120000-3"
        rec = self.box.run_in_job_check(gid, {"PATH": str(self.box.bin_a)})
        self.assertIsNone(rec["tools"]["go"])
        ours = self.box.git(self.box.repo, "rev-parse", "refs/heads/main")

        # Absent on both sides matches.
        with mock.patch.dict(
            os.environ, {**self.box.base_env, "PATH": str(self.box.bin_b)}, clear=True
        ):
            kept, why = land.kept_check(
                self.box.root,
                str(self.box.repo),
                str(self.box.tree),
                "work",
                self.box.sha,
                self.box.sha,
                ours,
            )
        self.assertEqual((kept, why), (gid, ""))

        # Replace bin_b/git symlink with a distinct real binary -> tool: git differs.
        (self.box.bin_b / "git").unlink()
        _exe(
            self.box.bin_b / "git",
            f'#!/bin/sh\nif [ "$1" = "--version" ]; then echo "git version 2.99-fixture"; exit 0; fi\nexec "{REAL_GIT}" "$@"\n',
        )
        with mock.patch.dict(
            os.environ, {**self.box.base_env, "PATH": str(self.box.bin_b)}, clear=True
        ):
            kept, why = land.kept_check(
                self.box.root,
                str(self.box.repo),
                str(self.box.tree),
                "work",
                self.box.sha,
                self.box.sha,
                ours,
            )
        self.assertEqual((kept, why), (None, "tool: git differs"))

    def test_r3_another_uid_and_old_record_and_agentik_env(self):
        gid = "20261215-120000-4"
        self.box.run_in_job_check(
            gid, {"PATH": f"{self.box.bin_a}:/usr/bin:/bin", "AGENTIK_MODE_FLAG": "alpha"}
        )
        ours = self.box.git(self.box.repo, "rev-parse", "refs/heads/main")
        env_b = {
            **self.box.base_env,
            "PATH": f"{self.box.bin_b}:/bin:/usr/bin",
            "AGENTIK_MODE_FLAG": "alpha",
        }

        # Another uid -> refused.
        with mock.patch.dict(os.environ, env_b, clear=True), mock.patch("os.getuid", return_value=os.getuid() + 1):
            kept, why = land.kept_check(
                self.box.root,
                str(self.box.repo),
                str(self.box.tree),
                "work",
                self.box.sha,
                self.box.sha,
                ours,
            )
        self.assertEqual((kept, why), (None, f"{gid} ran as another user"))

        # AGENTIK_* differing -> refused; GRANT_ENV differing -> kept.
        with mock.patch.dict(
            os.environ, {**env_b, "AGENTIK_MODE_FLAG": "beta"}, clear=True
        ):
            kept, why = land.kept_check(
                self.box.root,
                str(self.box.repo),
                str(self.box.tree),
                "work",
                self.box.sha,
                self.box.sha,
                ours,
            )
        self.assertEqual((kept, why), (None, "environment: AGENTIK_MODE_FLAG differs"))

        with mock.patch.dict(
            os.environ, {**env_b, "AGENTIK_CPUS": "8", "GOMAXPROCS": "8"}, clear=True
        ):
            kept, why = land.kept_check(
                self.box.root,
                str(self.box.repo),
                str(self.box.tree),
                "work",
                self.box.sha,
                self.box.sha,
                ours,
            )
        self.assertEqual((kept, why), (gid, ""))

        # Old record without uid or tools compares PATH as before.
        cpath = gate.entry_dir(self.box.root, gid) / "check.json"
        orig = json.loads(cpath.read_text(encoding="utf-8"))
        # Malformed uid (str, bool) or partial record (tools present without uid, or uid without tools) refused.
        same_env = {**self.box.base_env, "PATH": f"{self.box.bin_a}:/usr/bin:/bin", "AGENTIK_MODE_FLAG": "alpha"}
        for bad_rec, want_why in (
            ({**orig, "uid": str(os.getuid())}, f"{gid} ran as another user"),
            ({**orig, "uid": True}, f"{gid} ran as another user"),
            ({k: v for k, v in orig.items() if k != "uid"}, f"{gid} ran as another user"),
            ({k: v for k, v in orig.items() if k != "tools"}, "tool: make unreadable"),
            ({**orig, "tools": ["make"]}, "tool: make unreadable"),
            ({**orig, "tools": {**orig["tools"], "git": "0123456789abcde"}}, "tool: git unreadable"),
        ):
            cpath.write_text(json.dumps(bad_rec), encoding="utf-8")
            with mock.patch.dict(os.environ, same_env, clear=True):
                kept, why = land.kept_check(
                    self.box.root,
                    str(self.box.repo),
                    str(self.box.tree),
                    "work",
                    self.box.sha,
                    self.box.sha,
                    ours,
                )
            self.assertEqual((kept, why), (None, want_why))

        old = dict(orig)
        old.pop("uid", None)
        old.pop("tools", None)
        cpath.write_text(json.dumps(old), encoding="utf-8")
        with mock.patch.dict(os.environ, env_b, clear=True):
            kept, why = land.kept_check(
                self.box.root,
                str(self.box.repo),
                str(self.box.tree),
                "work",
                self.box.sha,
                self.box.sha,
                ours,
            )
        self.assertEqual((kept, why), (None, "environment: PATH differs"))

    def test_r3_unreadable_tool_at_landing_and_at_record(self):
        gid = "20261215-120000-5"
        self.box.run_in_job_check(gid, {"PATH": f"{self.box.bin_a}:/usr/bin:/bin"})
        ours = self.box.git(self.box.repo, "rev-parse", "refs/heads/main")

        # Tool exits non-zero on version check at landing -> tool: go unreadable.
        bad_bin = self.box.top / "bin-bad"
        bad_bin.mkdir()
        for name in ("make", "git", "python3"):
            (bad_bin / name).symlink_to(self.box.bin_real / name)
        _exe(bad_bin / "go", "#!/bin/sh\nexit 2\n")
        with mock.patch.dict(
            os.environ, {**self.box.base_env, "PATH": f"{bad_bin}:/usr/bin:/bin"}, clear=True
        ):
            kept, why = land.kept_check(
                self.box.root,
                str(self.box.repo),
                str(self.box.tree),
                "work",
                self.box.sha,
                self.box.sha,
                ours,
            )
        self.assertEqual((kept, why), (None, "tool: go unreadable"))

        # Tool printing empty output on exit 0 -> unreadable.
        empty_bin = self.box.top / "bin-empty"
        empty_bin.mkdir()
        for name in ("make", "git", "python3"):
            (empty_bin / name).symlink_to(self.box.bin_real / name)
        _exe(empty_bin / "go", "#!/bin/sh\nexit 0\n")
        self.assertEqual(
            land.tool_digest("go", {"PATH": str(empty_bin)}), land.TOOL_UNREADABLE
        )

        # Unreadable at the record (go version failed during run_check) -> refused even when go is ok now.
        gid2 = "20261215-120000-6"
        self.box.run_in_job_check(gid2, {"PATH": f"{bad_bin}:/usr/bin:/bin"})
        with mock.patch.dict(
            os.environ,
            {**self.box.base_env, "PATH": f"{self.box.bin_a}:/usr/bin:/bin"},
            clear=True,
        ):
            kept, why = land.kept_check(
                self.box.root,
                str(self.box.repo),
                str(self.box.tree),
                "work",
                self.box.sha,
                self.box.sha,
                ours,
            )
        self.assertEqual((kept, why), (None, "tool: go unreadable"))

    def _git_group(self, env):
        return {k: v for k, v in env.items() if land.git_config_env(k)}

    def _kept(self, env):
        ours = self.box.git(self.box.repo, "rev-parse", "refs/heads/main")
        with mock.patch.dict(os.environ, env, clear=True):
            return land.kept_check(
                self.box.root,
                str(self.box.repo),
                str(self.box.tree),
                "work",
                self.box.sha,
                self.box.sha,
                ours,
            )

    def test_r5_check_drops_git_config_vars_and_entry_keeps_push_barrier(self):
        """ss1-...-2 R1, R2: the check keeps the push barrier's pairs, renumbered, and drops
        every other inherited git config variable; a push inside `make check` is refused."""
        bare = self.box.top / "bare.git"
        self.box.git(self.box.top, "init", "-q", "--bare", str(bare))
        self.box.git(self.box.repo, "remote", "add", "origin", str(bare))
        push_bin = self.box.top / "bin-push"
        o = self.box.out
        _exe(
            push_bin / "make",
            '#!/bin/sh\nif [ "$1" = "--version" ]; then echo "GNU Make 4.99-fixture"; exit 0; fi\n'
            f'/usr/bin/env > "{o}/env.$CLAUDE_SESSION_GATE_JOB"\n'
            f'git push origin HEAD:refs/heads/probe > "{o}/push.out" 2> "{o}/push.err"\n'
            f'echo $? > "{o}/push.exit"\n'
            f'echo run >> "{o}/count"\nexit 0\n',
        )
        for name in ("git", "python3", "go"):
            (push_bin / name).symlink_to(self.box.bin_real / name)
        push_path = f"{push_bin}:/usr/bin:/bin"
        barrier = unattended.push_deny(
            {
                "GIT_CONFIG_COUNT": "1",
                "GIT_CONFIG_KEY_0": "color.ui",
                "GIT_CONFIG_VALUE_0": "always",
                "GIT_CONFIG_PARAMETERS": "'core.autocrlf=true'",
            },
            ["origin"],
        )
        caller_env = {**self.box.base_env, "PATH": push_path, **barrier}
        # Queued gate entry keeps the push barrier in split_env.
        kept_entry_env, _ = gate.split_env(caller_env)
        self.assertEqual(kept_entry_env.get("GIT_CONFIG_COUNT"), "3")
        self.assertEqual(
            kept_entry_env.get("GIT_CONFIG_VALUE_2"), unattended.DENIED_PUSH_URL
        )

        # Inside run_check / make check: the barrier's two pairs alone, renumbered from 0.
        want = {
            "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": "remote.origin.pushurl",
            "GIT_CONFIG_VALUE_0": "",
            "GIT_CONFIG_KEY_1": "remote.origin.pushurl",
            "GIT_CONFIG_VALUE_1": unattended.DENIED_PUSH_URL,
        }
        gid = "20261215-120000-7"
        rec = self.box.run_in_job_check(gid, {"PATH": push_path, **barrier})
        seen_lines = (o / f"env.{gid}").read_text(encoding="utf-8").splitlines()
        seen_env = dict(ln.split("=", 1) for ln in seen_lines if "=" in ln)
        self.assertEqual(self._git_group(seen_env), want)
        self.assertEqual(
            self._git_group(rec["env"]), {k: _digest(v) for k, v in want.items()}
        )
        for k in list(seen_env) + list(rec["env"]):
            self.assertNotIn(k, ("GIT_CONFIG_PARAMETERS",))
        self.assertNotIn("color.ui", seen_env.values())

        # The push inside the check is refused and the bare repository holds no probe.
        err = (o / "push.err").read_text(encoding="utf-8")
        self.assertNotEqual((o / "push.exit").read_text(encoding="utf-8").strip(), "0", err)
        self.assertIn(unattended.DENIED_PUSH_URL, err)
        probe = subprocess.run(
            [REAL_GIT, "--git-dir", str(bare), "show-ref", "--verify", "-q", "refs/heads/probe"],
            env=self.box.base_env,
        )
        self.assertNotEqual(probe.returncode, 0)

        # R2: a caller with the same barrier takes the record; one without it refuses it.
        self.assertEqual(self._kept(caller_env), (gid, ""))
        plain = {**self.box.base_env, "PATH": push_path}
        self.assertEqual(self._kept(plain), (None, "environment: GIT_CONFIG_COUNT differs"))

        # A record that digests any other git config name is refused and never taken.
        cpath = gate.entry_dir(self.box.root, gid) / "check.json"
        for name, value, why in (
            ("GIT_CONFIG_COUNT", "3", "GIT_CONFIG_COUNT"),
            ("GIT_CONFIG_PARAMETERS", "'core.autocrlf=true'", "GIT_CONFIG_PARAMETERS"),
            ("GIT_CONFIG_KEY_2", "color.ui", "GIT_CONFIG_KEY_2"),
        ):
            poisoned = dict(rec)
            poisoned["env"] = {**rec["env"], name: _digest(value)}
            cpath.write_text(json.dumps(poisoned), encoding="utf-8")
            self.assertEqual(self._kept(caller_env), (None, f"environment: {why} differs"))

    def test_m10_a_version_line_with_a_nonzero_exit_is_unreadable(self):
        gid = "20261215-120000-8"
        self.box.run_in_job_check(gid, {"PATH": f"{self.box.bin_a}:/usr/bin:/bin"})
        one_bin = self.box.top / "bin-one"
        one_bin.mkdir()
        for name in ("make", "git", "python3"):
            (one_bin / name).symlink_to(self.box.bin_real / name)
        _exe(one_bin / "go", '#!/bin/sh\necho "go version go1.99-fixture darwin/arm64"\nexit 1\n')
        self.assertEqual(land.tool_digest("go", {"PATH": str(one_bin)}), land.TOOL_UNREADABLE)
        env = {**self.box.base_env, "PATH": f"{one_bin}:/usr/bin:/bin"}
        self.assertEqual(self._kept(env), (None, "tool: go unreadable"))

    def test_m14_an_old_record_of_a_withheld_git_pair_is_refused_never_held(self):
        gid = "20261215-120000-9"
        path = f"{self.box.bin_a}:/usr/bin:/bin"
        rec = self.box.run_in_job_check(gid, {"PATH": path})
        header = ("http.https" + "://example.invalid/.extraheader",
                  "AUTHORIZATION: bearer " + "gh" + "p_" + "Aa1" * 13 + "Z")
        pair = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": header[0],
                "GIT_CONFIG_VALUE_0": header[1]}
        self.assertEqual(gate.split_env(pair), ({}, sorted(pair)))
        old = dict(rec)
        old["env"] = {**rec["env"], **{k: _digest(v) for k, v in pair.items()}}
        (gate.entry_dir(self.box.root, gid) / "check.json").write_text(
            json.dumps(old), encoding="utf-8")
        env = {**self.box.base_env, "PATH": path, **pair}
        self.assertEqual(self._kept(env), (None, "environment: GIT_CONFIG_COUNT differs"))


class PureChildEnvTest(unittest.TestCase):
    def test_r4_child_env_preserves_and_defaults_agentik_cpus(self):
        self.assertEqual(
            unattended.child_env({}, "claude-opus-4-6", 20, [])["AGENTIK_CPUS"], "1"
        )
        self.assertEqual(
            unattended.child_env({"AGENTIK_CPUS": "3"}, "claude-opus-4-6", 20, [])["AGENTIK_CPUS"],
            "3",
        )


def _group(*pairs, count=None):
    out = {"GIT_CONFIG_COUNT": str(len(pairs)) if count is None else count}
    for n, (k, v) in enumerate(pairs):
        out.update({f"GIT_CONFIG_KEY_{n}": k, f"GIT_CONFIG_VALUE_{n}": v})
    return out


EMPTY = ("remote.origin.pushurl", "")
DENY = ("remote.origin.pushurl", unattended.DENIED_PUSH_URL)
TOKEN = ("http.https" + "://example.invalid/.extraheader",
         "AUTHORIZATION: bearer " + "gh" + "p_" + "Aa1" * 13 + "Z")
COLOR = ("color.ui", "never")
# R9: remote names and counts of a secret's shape (`gate.SECRET_VALUE`), made-up values.
GH_REMOTE = "gh" + "p_" + "Aa1" * 6
SK_REMOTE = "sk" + "-ant-" + "Aa1" * 6
LONG_COUNTS = ("9999999997", "9999999999", "12345678901")
SECRET_COUNTS = ("gh" + "p_" + "Aa1" * 13 + "Z", "2 " + "gh" + "p_" + "Aa1" * 13 + "Z",
                 "https://u:p" + "@example.invalid/2")


def _barrier(*remotes):
    return [(f"remote.{r}.pushurl", v) for r in remotes for v in ("", unattended.DENIED_PUSH_URL)]


class PureBareEnvBarrierTest(unittest.TestCase):
    """ss1-...-2 R1: `bare_env` keeps exactly the pairs `gate._push_barrier` recognises."""

    def _git(self, env):
        base = {"PATH": "/usr/bin:/bin", "GIT_CONFIG_GLOBAL": "/dev/null"}
        with mock.patch.dict(os.environ, {**base, **env}, clear=True):
            got = land.bare_env()
        self.assertEqual(got.get("GIT_CONFIG_GLOBAL"), "/dev/null")
        return {k: v for k, v in got.items() if land.git_config_env(k)}

    def test_the_rulings_example(self):
        env = unattended.push_deny(
            {**_group(("color.ui", "always")), "GIT_CONFIG_PARAMETERS": "'core.autocrlf=true'"},
            ["origin"],
        )
        self.assertEqual(self._git(env), _group(EMPTY, DENY))

    def test_a_token_pair_before_between_and_after(self):
        for pairs in ((TOKEN, EMPTY, DENY), (EMPTY, TOKEN, DENY), (EMPTY, DENY, TOKEN),
                      (COLOR, EMPTY, TOKEN, DENY, COLOR)):
            self.assertEqual(self._git(_group(*pairs)), _group(EMPTY, DENY), pairs)
        self.assertEqual(self._git(unattended.push_deny(_group(TOKEN), ["origin"])),
                         _group(EMPTY, DENY))

    def test_two_remotes_keep_four_pairs_in_push_denys_order(self):
        env = unattended.push_deny(_group(COLOR), ["origin", "fork"])
        fork = [("remote.fork.pushurl", v) for v in ("", unattended.DENIED_PUSH_URL)]
        self.assertEqual(self._git(env), _group(EMPTY, DENY, *fork))

    def test_numbers_are_read_as_numbers(self):
        pairs = [COLOR] * 11
        pairs[2], pairs[10] = EMPTY, DENY       # ss1-...-3 R3: an empty pair after DENY goes
        self.assertEqual(self._git(_group(*pairs)), _group(EMPTY, DENY))

    def test_a_readable_count_written_otherwise_is_read_as_its_number(self):
        """ss1-...-3 R4 (review 3, N1): a count git reads but writes with leading zeros, a sign
        or a space is compared by its number: a refused pair at the count's own number is
        uncounted, so origin's two pairs alone are kept."""
        fork = "remote.fork.pushurl"
        for count, at in (("010", "10"), ("04", "4"), (" +4", "4")):
            env = {**_group(EMPTY, DENY, count=count), f"GIT_CONFIG_KEY_{at}": fork,
                   f"GIT_CONFIG_VALUE_{at}": unattended.DENIED_PUSH_URL}
            self.assertEqual(self._git(env), _group(EMPTY, DENY), count)

    def test_a_stale_empty_pair_after_its_remotes_refusal_goes(self):
        """ss1-...-3 R3: an empty pair after the last refused pair of the same remote is
        dropped; the remote compares as git compares a key, its two ends in any case and its
        name exactly. An empty pair of a remote with no refused pair, or one between two
        refused pairs of its remote, is kept."""
        fork_empty = ("remote.fork.pushurl", "")
        for pairs, want in (
                ((EMPTY, DENY, EMPTY), (EMPTY, DENY)),
                ((EMPTY, DENY, EMPTY, DENY), (EMPTY, DENY, EMPTY, DENY)),
                ((EMPTY, DENY, fork_empty), (EMPTY, DENY, fork_empty)),
                ((EMPTY, DENY, ("REMOTE.origin.PushURL", "")), (EMPTY, DENY)),
                ((EMPTY, DENY, ("remote.Origin.pushurl", "")),
                 (EMPTY, DENY, ("remote.Origin.pushurl", "")))):
            self.assertEqual(self._git(_group(*pairs)), _group(*want), pairs)
            self.assertEqual(self._git(_group(*pairs, count="4x")), _group(*want), pairs)

    def test_what_keeps_nothing(self):
        uncounted = {**_group(COLOR), "GIT_CONFIG_KEY_1": DENY[0], "GIT_CONFIG_VALUE_1": DENY[1]}
        self.assertEqual(self._git(uncounted), {})
        # R8: a count absent keeps nothing; a count present that no reader reads keeps the
        # barrier (`test_an_unreadable_count_keeps_the_barrier`).
        absent = {k: v for k, v in _group(EMPTY, DENY).items() if k != "GIT_CONFIG_COUNT"}
        self.assertEqual(self._git(absent), {})
        self.assertEqual(self._git({}), {})
        self.assertEqual(self._git({**_group(COLOR), "GIT_CONFIG_PARAMETERS": "'a.b=c'"}), {})

    def test_a_lone_half_and_another_value_under_the_key(self):
        lone = _group(EMPTY, DENY)
        del lone["GIT_CONFIG_VALUE_0"]
        self.assertEqual(self._git(lone), _group(DENY))
        other = _group(("remote.origin.pushurl", "/made/up"), DENY)
        self.assertEqual(self._git(other), _group(DENY))
        self.assertEqual(self._git(_group(EMPTY)), _group(EMPTY))
        self.assertEqual(self._git(_group(DENY, count=" +1")), _group(DENY))

    def test_an_unreadable_count_keeps_the_barrier(self):
        """ss1-...-2 R8: a `GIT_CONFIG_COUNT` present that `gate.GIT_NUMBER` does not read
        keeps every complete pair `gate._push_barrier` recognises, whatever its number, in
        the order of their numbers, renumbered from 0; a lone half is never kept."""
        for count in ("4x", "-1", "x", "", "\u0662", "00000000002"):
            self.assertEqual(self._git(_group(EMPTY, DENY, count=count)), _group(EMPTY, DENY),
                             count)
        mixed = _group(COLOR, EMPTY, TOKEN, DENY, COLOR, count="4x")
        self.assertEqual(self._git(mixed), _group(EMPTY, DENY))
        lone_key = {"GIT_CONFIG_COUNT": "4x", "GIT_CONFIG_KEY_0": EMPTY[0]}
        self.assertEqual(self._git(lone_key), {})
        lone_value = {"GIT_CONFIG_COUNT": "4x", "GIT_CONFIG_VALUE_0": DENY[1]}
        self.assertEqual(self._git(lone_value), {})
        self.assertEqual(self._git({**lone_key, "GIT_CONFIG_KEY_1": DENY[0],
                                    "GIT_CONFIG_VALUE_1": DENY[1]}), _group(DENY))

    def test_push_deny_over_a_count_of_eleven_digits_keeps_the_barrier(self):
        """ss1-...-2 R8: `push_deny` after a caller count of 9999999998 or more writes a count
        `gate.GIT_NUMBER` does not read, and pairs numbered past its ten digits."""
        for count in ("9999999998", "9999999999", "12345678901"):
            env = unattended.push_deny({"GIT_CONFIG_COUNT": count}, ["origin"])
            self.assertEqual(self._git(env), _group(EMPTY, DENY), count)
        env = unattended.push_deny({**_group(COLOR, count="12345678901")}, ["origin", "fork"])
        fork = [("remote.fork.pushurl", v) for v in ("", unattended.DENIED_PUSH_URL)]
        self.assertEqual(self._git(env), _group(EMPTY, DENY, *fork))

    def test_a_remote_named_like_a_token_keeps_its_barrier_under_a_long_count(self):
        """ss1-...-2 R9: `barrier_pairs` reads the caller's own environment, so a pair
        `gate.split_env` withholds by its value's shape, under a name `gate.GIT_PAIR` does not
        read, is still the barrier's."""
        for count in LONG_COUNTS:
            for remotes in ([GH_REMOTE], [SK_REMOTE], ["origin", GH_REMOTE, SK_REMOTE]):
                env = unattended.push_deny({"GIT_CONFIG_COUNT": count}, remotes)
                self.assertEqual(self._git(env), _group(*_barrier(*remotes)), (count, remotes))

    def test_a_count_of_a_secrets_shape_keeps_the_barrier(self):
        """ss1-...-2 R9: a `GIT_CONFIG_COUNT` `gate.split_env` withholds is present in the
        caller's environment and no count `gate.GIT_NUMBER` reads, so the barrier is kept."""
        for count in SECRET_COUNTS:
            self.assertEqual(self._git(_group(EMPTY, DENY, count=count)), _group(EMPTY, DENY))
            mixed = _group(COLOR, EMPTY, TOKEN, DENY, count=count)
            self.assertEqual(self._git(mixed), _group(EMPTY, DENY))

    def test_a_token_pair_never_reaches_the_check_under_a_long_or_secret_count(self):
        """ss1-...-2 R9: reading the caller's own environment lets no pair but the barrier's
        through, whatever the count and wherever the token's pair is numbered."""
        for count in LONG_COUNTS:
            before = str(int(count) - 1)
            caller = {"GIT_CONFIG_COUNT": count, "GIT_CONFIG_KEY_0": TOKEN[0],
                      "GIT_CONFIG_VALUE_0": TOKEN[1], f"GIT_CONFIG_KEY_{before}": TOKEN[0],
                      f"GIT_CONFIG_VALUE_{before}": TOKEN[1]}
            env = unattended.push_deny(caller, [GH_REMOTE])
            env.update({"GIT_CONFIG_KEY_99999999999": TOKEN[0],
                        "GIT_CONFIG_VALUE_99999999999": TOKEN[1]})
            got = self._git(env)
            self.assertEqual(got, _group(*_barrier(GH_REMOTE)), count)
            self.assertNotIn(TOKEN[1], got.values(), count)
        for count in SECRET_COUNTS:
            got = self._git(_group(TOKEN, EMPTY, DENY, TOKEN, count=count))
            self.assertEqual(got, _group(EMPTY, DENY))
            self.assertNotIn(TOKEN[1], got.values())

    def test_a_name_of_thousands_of_digits_raises_nothing(self):
        """ss1-...-2 R10: pair numbers are ordered by length, then text, never converted to an
        integer, so no name's digits pass the integer conversion's limit (Python 3.11 on)."""
        for digits in (4301, 10000):
            big = "1" * digits
            extra = {f"GIT_CONFIG_KEY_{big}": COLOR[0], f"GIT_CONFIG_VALUE_{big}": COLOR[1],
                     f"GIT_CONFIG_KEY_{big}2": DENY[0]}
            for count in ("2", "4x", "12345678901"):
                self.assertEqual(self._git({**_group(EMPTY, DENY, count=count), **extra}),
                                 _group(EMPTY, DENY), (digits, count))
            self.assertEqual(self._git({**_group(COLOR, count="1"), **extra}), {}, digits)
        # Under a count no reader reads, a barrier pair of any number is kept, in numeric order.
        ordered = {**_group(EMPTY, count="4x"),
                   "GIT_CONFIG_KEY_1" + "0" * 10000: DENY[0],
                   "GIT_CONFIG_VALUE_1" + "0" * 10000: DENY[1],
                   "GIT_CONFIG_KEY_" + "9" * 4301: EMPTY[0],
                   "GIT_CONFIG_VALUE_" + "9" * 4301: EMPTY[1]}
        self.assertEqual(self._git(ordered), _group(EMPTY, EMPTY, DENY))

    def test_the_barrier_outlives_every_check_drop_pattern(self):
        """Review 1, N3: `bare_env` under `gate.check_drop` patterns that match git's config
        names keeps the barrier's pairs whole."""
        env = {"PATH": "/usr/bin:/bin",
               **unattended.push_deny({**_group(COLOR), "GIT_CONFIG_PARAMETERS": "'a.b=c'"},
                                      ["origin"])}
        for drop in (("GIT_CONFIG_*",), ("GIT_*",), ("*",)):
            with mock.patch.dict(os.environ, env, clear=True):
                got = land.bare_env(drop)
            self.assertEqual({k: v for k, v in got.items() if land.git_config_env(k)},
                             _group(EMPTY, DENY), drop)
        self.assertEqual(got, {**_group(EMPTY, DENY),   # update 19 Part 1.2 (a): the two pins
                               NO_REPLACE: "1", GRAFTS: os.devnull,
                               "GIT_ADVICE": "0"})   # s2-gate-graft-advice R1


class BarrierPushUnderAnUnreadableCountTest(unittest.TestCase):
    """ss1-...-2 R8: where the caller's count is one `gate.GIT_NUMBER` does not read, a push in
    `check_env`'s environment to a bare repository in a temp folder is refused."""

    def setUp(self):
        self.top = Path(os.path.realpath(tempfile.mkdtemp(prefix="ss1-r8-")))
        self.addCleanup(shutil.rmtree, self.top, True)
        (self.top / "home").mkdir()
        self.base = {
            "HOME": str(self.top / "home"),
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "demo-author",
            "GIT_AUTHOR_EMAIL": "demo-author",
            "GIT_COMMITTER_NAME": "demo-author",
            "GIT_COMMITTER_EMAIL": "demo-author",
            "PATH": f"{Path(REAL_GIT).parent}:/usr/bin:/bin",
            "LC_ALL": "C",
        }
        self.bare = self.top / "bare.git"
        self.repo = self.top / "demo"
        self._git(self.top, "init", "-q", "--bare", str(self.bare))
        self._git(self.top, "init", "-q", "-b", "main", str(self.repo))
        self._git(self.repo, "commit", "-q", "--allow-empty", "-m", "base")
        self._git(self.repo, "remote", "add", "origin", str(self.bare))

    def _git(self, cwd, *args, env=None):
        return subprocess.run([REAL_GIT, *args], cwd=str(cwd), env=env or self.base,
                              capture_output=True, text=True, check=env is None)

    def test_the_check_refuses_the_push(self):
        cases = [unattended.push_deny({"GIT_CONFIG_COUNT": c}, ["origin"])
                 for c in ("9999999998", "9999999999", "12345678901")]
        cases.append(_group(EMPTY, DENY, count="00000000002"))
        for caller in cases:
            with mock.patch.dict(os.environ, {**self.base, **caller}, clear=True):
                env = land.check_env(str(self.repo), ())
            label = caller["GIT_CONFIG_COUNT"]
            self.assertEqual({k: v for k, v in env.items() if land.git_config_env(k)},
                             _group(EMPTY, DENY), label)
            urls = self._git(self.repo, "config", "--get-all", "remote.origin.pushurl", env=env)
            self.assertEqual(urls.stdout.splitlines(), ["", unattended.DENIED_PUSH_URL], label)
            push = self._git(self.repo, "push", "origin", "HEAD:refs/heads/probe", env=env)
            self.assertNotEqual(push.returncode, 0, label)
            self.assertIn(unattended.DENIED_PUSH_URL, push.stderr, label)
            ref = self._git(self.bare, "show-ref", "--verify", "-q", "refs/heads/probe",
                            env={**self.base})
            self.assertNotEqual(ref.returncode, 0, label)

    def test_the_check_refuses_a_push_to_a_remote_named_like_a_token(self):
        """ss1-...-2 R9: under a long count or a count of a secret's shape, the check holds
        each remote's two pairs, whatever its name looks like, and a push to it is refused."""
        for remote in (GH_REMOTE, SK_REMOTE):
            self._git(self.repo, "remote", "add", remote, str(self.bare))
        cases = [(unattended.push_deny({"GIT_CONFIG_COUNT": c}, remotes), remotes)
                 for c in LONG_COUNTS
                 for remotes in ([GH_REMOTE], [SK_REMOTE], ["origin", GH_REMOTE, SK_REMOTE])]
        cases += [(_group(EMPTY, DENY, count=c), ["origin"]) for c in SECRET_COUNTS]
        for caller, remotes in cases:
            with mock.patch.dict(os.environ, {**self.base, **caller}, clear=True):
                env = land.check_env(str(self.repo), ())
            label = (len(caller["GIT_CONFIG_COUNT"]), remotes)
            self.assertEqual({k: v for k, v in env.items() if land.git_config_env(k)},
                             _group(*_barrier(*remotes)), label)
            for remote in remotes:
                urls = self._git(self.repo, "config", "--get-all", f"remote.{remote}.pushurl",
                                 env=env)
                self.assertEqual(urls.stdout.splitlines(), ["", unattended.DENIED_PUSH_URL],
                                 label)
                push = self._git(self.repo, "push", remote, "HEAD:refs/heads/probe", env=env)
                self.assertNotEqual(push.returncode, 0, label)
                self.assertIn(unattended.DENIED_PUSH_URL, push.stderr, label)
                ref = self._git(self.bare, "show-ref", "--verify", "-q", "refs/heads/probe",
                                env={**self.base})
                self.assertNotEqual(ref.returncode, 0, label)

    def test_a_stale_empty_pair_after_the_barrier_opens_no_push(self):
        """ss1-...-3 R3 (review 3, section S): the barrier at 0 and 1, a stale empty pair of the
        same remote at 10000000000, under the counts `4x` and `00000000002`: the check holds
        the barrier's two pairs, git's list is `''` then the refused URL, and the push is
        refused with no ref made. Under the count `2` the stale pair is uncounted, as before."""
        self.maxDiff = None
        self._git(self.repo, "remote", "add", GH_REMOTE, str(self.bare))
        got, want = [], []
        for remote in (GH_REMOTE, "origin"):
            key = f"remote.{remote}.pushurl"
            for count in ("4x", "00000000002", "2"):
                bare = self.top / f"bare-{remote[:4]}-{count}.git"      # one per case
                self._git(self.top, "init", "-q", "--bare", str(bare))
                self._git(self.repo, "remote", "set-url", remote, str(bare))
                caller = {**_group(*_barrier(remote), count=count),
                          "GIT_CONFIG_KEY_10000000000": key, "GIT_CONFIG_VALUE_10000000000": ""}
                with mock.patch.dict(os.environ, {**self.base, **caller}, clear=True):
                    env = land.check_env(str(self.repo), ())
                urls = self._git(self.repo, "config", "--get-all", key, env=env)
                push = self._git(self.repo, "push", remote, "HEAD:refs/heads/probe", env=env)
                ref = self._git(bare, "show-ref", "--verify", "-q", "refs/heads/probe",
                                env={**self.base})
                got.append(((remote[:4], count),
                            {k: v for k, v in env.items() if land.git_config_env(k)},
                            urls.stdout.splitlines(), push.returncode != 0,
                            unattended.DENIED_PUSH_URL in push.stderr, ref.returncode == 0))
                want.append(((remote[:4], count), _group(*_barrier(remote)),
                             ["", unattended.DENIED_PUSH_URL], True, True, False))
        self.assertEqual(got, want)


if __name__ == "__main__":
    unittest.main()
