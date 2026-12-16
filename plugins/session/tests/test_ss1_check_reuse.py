"""Row ss1-gate-links-reuse-noqueue, R1 to R5: component check_links from components.tsv, safe
batch-merge scratch links, cross-session check reuse by uid and resolved tool digests rather than
PATH, AGENTIK_CPUS=1 in unattended.child_env, and bare_env dropping inherited git config
variables while gate entries keep the push barrier. Every test uses temp roots and hermetic git."""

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

    def test_r5_check_drops_git_config_vars_and_entry_keeps_push_barrier(self):
        barrier = unattended.push_deny(
            {
                "GIT_CONFIG_COUNT": "1",
                "GIT_CONFIG_KEY_0": "color.ui",
                "GIT_CONFIG_VALUE_0": "always",
                "GIT_CONFIG_PARAMETERS": "'core.autocrlf=true'",
            },
            ["origin"],
        )
        caller_env = {**self.box.base_env, **barrier}
        # Queued gate entry keeps the push barrier in split_env.
        kept_entry_env, _ = gate.split_env(caller_env)
        self.assertEqual(kept_entry_env.get("GIT_CONFIG_COUNT"), "3")
        self.assertEqual(
            kept_entry_env.get("GIT_CONFIG_VALUE_2"), unattended.DENIED_PUSH_URL
        )

        # Inside run_check / make check, none of the four git config variable kinds are present.
        gid = "20261215-120000-7"
        rec = self.box.run_in_job_check(gid, barrier)
        seen_lines = (self.box.out / f"env.{gid}").read_text(encoding="utf-8").splitlines()
        seen_env = dict(ln.split("=", 1) for ln in seen_lines if "=" in ln)
        for k in list(seen_env) + list(rec["env"]):
            self.assertNotIn(k, ("GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS"))
            self.assertFalse(k.startswith("GIT_CONFIG_KEY_"), k)
            self.assertFalse(k.startswith("GIT_CONFIG_VALUE_"), k)

        # An old record that digested one of these names is refused and never taken.
        ours = self.box.git(self.box.repo, "rev-parse", "refs/heads/main")
        cpath = gate.entry_dir(self.box.root, gid) / "check.json"
        poisoned = dict(rec)
        poisoned["env"] = {**rec["env"], "GIT_CONFIG_COUNT": _digest("3")}
        cpath.write_text(json.dumps(poisoned), encoding="utf-8")
        with mock.patch.dict(os.environ, caller_env, clear=True):
            kept, why = land.kept_check(
                self.box.root,
                str(self.box.repo),
                str(self.box.tree),
                "work",
                self.box.sha,
                self.box.sha,
                ours,
            )
        self.assertEqual((kept, why), (None, "environment: GIT_CONFIG_COUNT differs"))


class PureChildEnvTest(unittest.TestCase):
    def test_r4_child_env_preserves_and_defaults_agentik_cpus(self):
        self.assertEqual(
            unattended.child_env({}, "claude-opus-4-6", 20, [])["AGENTIK_CPUS"], "1"
        )
        self.assertEqual(
            unattended.child_env({"AGENTIK_CPUS": "3"}, "claude-opus-4-6", 20, [])["AGENTIK_CPUS"],
            "3",
        )


if __name__ == "__main__":
    unittest.main()
