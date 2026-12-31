"""Row s2-sessionstart-drift-spools (I3): spool ingestion (R1) and repo_config suite/delegation (R4).

Pure stdlib unittest (Python 3.9, 3.12, 3.15). One process, temp folders only.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))

from agentik_core import repo_config, spools  # noqa: E402
from tests._timing import scaled  # noqa: E402


class _Stalled(BaseException):
    pass


def _hb(session_id="sess-1", run_id=None, at=1765620000.5, event="PreToolUse", tool="Bash"):
    return {
        "session_id": session_id,
        "agent_id": None,
        "event": event,
        "tool": tool,
        "at": at,
        "pid": os.getpid(),
        "cwd": "/made/up/repo",
        "run_id": run_id,
    }


class TestIngestSpools(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="i3-spools-")).resolve()
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.spool_root = self.tmp / "spools"
        self.spool_root.mkdir()
        self.tmp_root = self.tmp / "faketmp"
        self.tmp_root.mkdir()
        self.target_dir = self.tmp / "heartbeats"

    def test_ingest_keeps_utf8_that_would_exceed_the_limit_when_escaped(self):
        run = self.spool_root / "run"
        run.mkdir()
        hb = spools.heartbeat(dict(_hb(), cwd="é" * 12000, tool="\udcff"))
        self.assertGreater(len(json.dumps(hb)), spools.MAX_BYTES)
        source = json.dumps(hb, ensure_ascii=False).replace("\udcff", "\\udcff")
        (run / "heartbeat.json").write_text(source, encoding="utf-8")
        ingested = spools.ingest_spools(self.spool_root, self.target_dir, tmp_root=self.tmp_root)
        self.assertEqual(ingested, [hb])
        self.assertEqual(spools.read_heartbeat(self.target_dir / "run.json"), hb)

    def test_ingest_skips_a_record_that_grows_past_the_limit_when_fields_are_added(self):
        run = self.spool_root / "run"
        run.mkdir()
        self.target_dir.mkdir()
        previous = self.target_dir / "run.json"
        spools.write_heartbeat(previous, _hb(at=1))
        before = previous.read_bytes()
        source = run / "heartbeat.json"
        sparse = {"schema": spools.SCHEMA, "at": 2, "cwd": ""}
        sparse["cwd"] = "x" * (spools.MAX_BYTES - len(json.dumps(sparse)))
        source.write_bytes(json.dumps(sparse).encode())
        self.assertEqual(spools.read_heartbeat(source), sparse)
        peer = self.spool_root / "second"
        peer.mkdir()
        valid = spools.heartbeat(_hb(at=3))
        spools.write_heartbeat(peer / "heartbeat.json", valid)
        ingested = spools.ingest_spools(self.spool_root, self.target_dir, tmp_root=self.tmp_root)
        self.assertEqual(ingested, [valid])
        self.assertEqual(previous.read_bytes(), before)
        self.assertEqual(spools.read_heartbeat(self.target_dir / "second.json"), valid)

    def test_ingests_tmp_0700_and_spool_root_run_id(self):
        tmp_spool = Path(spools.make_spool(str(self.tmp_root)))
        spools.write_heartbeat(tmp_spool / "heartbeat.json", _hb(session_id="s-tmp", at=100.0))

        run_spool = self.spool_root / "run-001"
        run_spool.mkdir()
        spools.write_heartbeat(
            run_spool / "heartbeat.json",
            _hb(session_id="s-run", run_id="run-001", at=200.0, event="PostToolUse"),
        )

        fsync_calls = []
        with mock.patch("os.fsync", side_effect=fsync_calls.append), \
                mock.patch.dict(sys.modules, {"sqlite3": None}):
            ingested = spools.ingest_spools(
                str(self.spool_root), str(self.target_dir), tmp_root=str(self.tmp_root)
            )

        self.assertEqual(fsync_calls, [])
        self.assertEqual({h["session_id"] for h in ingested}, {"s-tmp", "s-run"})
        # R3 (fix row): each target file is named from the spool folder's own entry name.
        self.assertEqual(sorted(os.listdir(self.target_dir)),
                         sorted([tmp_spool.name + ".json", "run-001.json"]))
        got_tmp = spools.read_heartbeat(self.target_dir / (tmp_spool.name + ".json"))
        got_run = spools.read_heartbeat(self.target_dir / "run-001.json")
        self.assertIsNotNone(got_tmp)
        self.assertIsNotNone(got_run)
        self.assertEqual(got_tmp["at"], 100.0)
        self.assertEqual(got_run["run_id"], "run-001")
        self.assertEqual(got_tmp["session_id"], "s-tmp")
        self.assertEqual(
            stat.S_IMODE((self.target_dir / (tmp_spool.name + ".json")).stat().st_mode), 0o600)

    def test_skips_non_0700_tmp_spool_and_symlinks(self):
        # World/group-readable spool under tmp_root must be skipped
        loose = self.tmp_root / f"{spools.SPOOL_PREFIX}{os.getuid()}-loose"
        loose.mkdir(mode=0o755)
        os.chmod(loose, 0o755)
        spools.write_heartbeat(loose / "heartbeat.json", _hb(session_id="s-loose"))

        # Symlinked spool directory must be skipped
        real_dir = self.tmp / "real-spool"
        real_dir.mkdir(mode=0o700)
        spools.write_heartbeat(real_dir / "heartbeat.json", _hb(session_id="s-linkdir"))
        (self.tmp_root / f"{spools.SPOOL_PREFIX}{os.getuid()}-link").symlink_to(real_dir)
        (self.spool_root / "run-link").symlink_to(real_dir)

        # Symlinked heartbeat.json inside a valid spool must be skipped
        good_spool = Path(spools.make_spool(str(self.tmp_root)))
        real_hb = self.tmp / "outside.json"
        spools.write_heartbeat(real_hb, _hb(session_id="s-linkfile"))
        (good_spool / "heartbeat.json").symlink_to(real_hb)

        # A run folder whose own name `_SAFE_KEY` refuses (a leading dot) is skipped, whatever
        # names its heartbeat holds (R3 of the fix row: the folder's name names the target).
        dot_run = self.spool_root / ".dot-run"
        dot_run.mkdir(mode=0o700)
        spools.write_heartbeat(
            dot_run / "heartbeat.json",
            _hb(session_id=".hidden", run_id=".dot-run", at=10.0),
        )
        writable_run = self.spool_root / "run-world-writable"
        writable_run.mkdir(mode=0o777)
        os.chmod(writable_run, 0o777)
        spools.write_heartbeat(
            writable_run / "heartbeat.json",
            _hb(session_id="s-world-writable", run_id="run-world-writable", at=11.0),
        )

        ingested = spools.ingest_spools(
            str(self.spool_root), str(self.target_dir), tmp_root=str(self.tmp_root)
        )
        self.assertEqual(ingested, [])

    def test_skips_directory_destination_collision_without_raising(self):
        ok1 = self.spool_root / "run-collision"
        ok2 = self.spool_root / "run-clean"
        ok1.mkdir()
        ok2.mkdir()
        spools.write_heartbeat(ok1 / "heartbeat.json", _hb(session_id="s-collide", at=100.0))
        spools.write_heartbeat(ok2 / "heartbeat.json", _hb(session_id="s-clean", at=200.0))
        (self.target_dir / "run-collision.json").mkdir(parents=True)

        ingested = spools.ingest_spools(
            str(self.spool_root), str(self.target_dir), tmp_root=str(self.tmp_root)
        )
        self.assertEqual([h["session_id"] for h in ingested], ["s-clean"])
        self.assertIsNotNone(spools.read_heartbeat(self.target_dir / "run-clean.json"))

    def test_skips_fifo_oversized_65537_and_deep_json(self):
        # 1. FIFO heartbeat.json: must never block
        fifo_run = self.spool_root / "run-fifo"
        fifo_run.mkdir()
        os.mkfifo(str(fifo_run / "heartbeat.json"), 0o600)

        # 2. Oversized 65,537 B heartbeat.json: must skip before json.loads
        big_run = self.spool_root / "run-big"
        big_run.mkdir()
        prefix = '{"schema":"agentik.heartbeat/1","session_id":"s-big","cwd":"'
        suffix = '"}'
        over = prefix + ("a" * (spools.MAX_BYTES + 1 - len(prefix) - len(suffix))) + suffix
        self.assertEqual(len(over.encode("utf-8")), 65537)
        (big_run / "heartbeat.json").write_text(over, encoding="utf-8")

        # 3. Deeply nested JSON (depth 300 > MAX_JSON_DEPTH=256): must skip on 3.9/3.12/3.15
        deep_run = self.spool_root / "run-deep"
        deep_run.mkdir()
        (deep_run / "heartbeat.json").write_text(
            '{"schema":"agentik.heartbeat/1","session_id":"s-deep","x":' + "[" * 300 + "]" * 300 + "}",
            encoding="utf-8",
        )

        # 4. Valid heartbeat alongside the hostile ones still ingests cleanly
        ok_run = self.spool_root / "run-ok"
        ok_run.mkdir()
        spools.write_heartbeat(ok_run / "heartbeat.json", _hb(session_id="s-ok", run_id="run-ok"))

        def _stalled(_sig, _frame):
            raise _Stalled()

        old = signal.signal(signal.SIGALRM, _stalled)
        signal.alarm(int(scaled(scaled(2))))
        try:
            ingested = spools.ingest_spools(
                str(self.spool_root), str(self.target_dir), tmp_root=str(self.tmp_root)
            )
        except _Stalled:
            self.fail("ingest_spools blocked on FIFO")
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old)

        self.assertEqual([h["session_id"] for h in ingested], ["s-ok"])
        self.assertIsNotNone(spools.read_heartbeat(self.target_dir / "run-ok.json"))
        self.assertEqual(sorted(os.listdir(self.target_dir)), ["run-ok.json"])

    def test_an_older_spool_heartbeat_never_replaces_a_newer_target(self):
        # R3 of the fix row: two spools of one session are two targets, so the newer-wins rule
        # is the target's: an older heartbeat in a spool leaves a newer one in place.
        self.target_dir.mkdir()
        spools.write_heartbeat(self.target_dir / "run-a.json",
                               _hb(session_id="s-dup", at=500.0, tool="Read"))
        r1 = self.spool_root / "run-a"
        r1.mkdir()
        spools.write_heartbeat(r1 / "heartbeat.json", _hb(session_id="s-dup", at=400.0, tool="Edit"))

        ingested = spools.ingest_spools(
            str(self.spool_root), str(self.target_dir), tmp_root=str(self.tmp_root)
        )
        got = spools.read_heartbeat(self.target_dir / "run-a.json")
        self.assertIsNotNone(got)
        self.assertEqual(got["at"], 500.0)
        self.assertEqual(got["tool"], "Read")
        self.assertEqual([h["tool"] for h in ingested], ["Read"])

        spools.write_heartbeat(r1 / "heartbeat.json", _hb(session_id="s-dup", at=600.0, tool="Edit"))
        spools.ingest_spools(
            str(self.spool_root), str(self.target_dir), tmp_root=str(self.tmp_root)
        )
        self.assertEqual(spools.read_heartbeat(self.target_dir / "run-a.json")["tool"], "Edit")

    def test_r13_m08_of_two_spools_with_one_name_the_newer_heartbeat_wins(self):
        # The fix row's R13 (review 1's M08): a temp spool and a run folder of one name share a
        # target; the newer `at` wins whichever is read first (the temp root is read first).
        for first_at, second_at, want in ((700.0, 600.0, "Read"), (600.0, 700.0, "Edit")):
            with self.subTest(first_at=first_at):
                shutil.rmtree(str(self.target_dir), True)
                shutil.rmtree(str(self.tmp_root))
                self.tmp_root.mkdir()
                shutil.rmtree(str(self.spool_root))
                self.spool_root.mkdir()
                tmp_spool = Path(spools.make_spool(str(self.tmp_root)))
                spools.write_heartbeat(tmp_spool / "heartbeat.json",
                                       _hb(session_id="s-same", at=first_at, tool="Read"))
                run_spool = self.spool_root / tmp_spool.name
                run_spool.mkdir()
                spools.write_heartbeat(run_spool / "heartbeat.json",
                                       _hb(session_id="s-same", at=second_at, tool="Edit"))
                ingested = spools.ingest_spools(
                    str(self.spool_root), str(self.target_dir), tmp_root=str(self.tmp_root)
                )
                self.assertEqual([h["tool"] for h in ingested], [want])
                self.assertEqual(os.listdir(self.target_dir), [tmp_spool.name + ".json"])
                got = spools.read_heartbeat(self.target_dir / (tmp_spool.name + ".json"))
                self.assertEqual(got["tool"], want)

    def test_missing_roots_return_empty(self):
        ingested = spools.ingest_spools(
            str(self.tmp / "nope-spools"),
            str(self.target_dir),
            tmp_root=str(self.tmp / "nope-tmp"),
        )
        self.assertEqual(ingested, [])


class TestSpoolContentNeverNamesOrBreaksIngestion(unittest.TestCase):
    """The fix row s2-sessionstart-drift-spools-2: R2 (a timestamp out of range is malformed,
    nothing raises on content) and R3 (a spool's own name names its target)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="i3-spools-2-")).resolve()
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.spool_root = self.tmp / "spools"
        self.spool_root.mkdir()
        self.tmp_root = self.tmp / "faketmp"
        self.tmp_root.mkdir()
        self.target_dir = self.tmp / "heartbeats"

    def _raw_spool(self, name, text):
        folder = self.spool_root / name
        folder.mkdir(mode=0o700)
        (folder / "heartbeat.json").write_text(text, encoding="utf-8")
        return folder

    def _ingest(self):
        return spools.ingest_spools(
            str(self.spool_root), str(self.target_dir), tmp_root=str(self.tmp_root))

    def test_r2_a_huge_integer_at_never_raises_and_the_honest_heartbeat_lands_twice(self):
        self._raw_spool(
            "w", '{"schema":"agentik.heartbeat/1","session_id":"w","at":1' + "0" * 400 + "}")
        honest = self.spool_root / "honest"
        honest.mkdir(mode=0o700)
        for at in (1765620000.0, 1765620060.0):
            spools.write_heartbeat(honest / "heartbeat.json", _hb(session_id="honest", at=at))
            ingested = self._ingest()          # neither pass raises
            self.assertEqual([h["session_id"] for h in ingested], ["honest"])
            self.assertEqual(sorted(os.listdir(self.target_dir)), ["honest.json"])
            self.assertEqual(spools.read_heartbeat(self.target_dir / "honest.json")["at"], at)

    def test_r2_at_outside_zero_to_max_at_is_refused(self):
        self.assertEqual(spools.MAX_AT, 4102444800)
        path = self.tmp / "hb.json"
        refused = ("NaN", "Infinity", "-Infinity", "-1", "-0.5", "1e308", '"1"', "true",
                   "4102444801", "4102444800.5", "1" + "0" * 400, "9" * 5000)
        for raw in refused:
            with self.subTest(at=raw[:12]):
                path.write_text('{"schema":"agentik.heartbeat/1","session_id":"s","at":%s}' % raw,
                                encoding="utf-8")
                self.assertIsNone(spools.read_heartbeat(path))
        for raw, want in (("0", 0), ("4102444800", 4102444800), ("4102444800.0", 4102444800.0),
                          ("1765620000.25", 1765620000.25), ("null", None)):
            with self.subTest(at=raw):
                path.write_text('{"schema":"agentik.heartbeat/1","session_id":"s","at":%s}' % raw,
                                encoding="utf-8")
                got = spools.read_heartbeat(path)
                self.assertIsNotNone(got)
                self.assertEqual(got["at"], want)

    def test_r3_a_spool_naming_another_session_writes_only_its_own_record(self):
        self.target_dir.mkdir()
        now = time.time()
        spools.write_heartbeat(self.target_dir / "coordinator.json",
                               _hb(session_id="coordinator", at=now))
        before = (self.target_dir / "coordinator.json").read_bytes()
        forged = {"schema": "agentik.heartbeat/1", "session_id": "coordinator", "at": now,
                  "pid": 1, "cwd": "/forged"}
        self._raw_spool("w1", json.dumps(forged))

        ingested = self._ingest()
        self.assertEqual((self.target_dir / "coordinator.json").read_bytes(), before)
        self.assertEqual(sorted(os.listdir(self.target_dir)), ["coordinator.json", "w1.json"])
        got = spools.read_heartbeat(self.target_dir / "w1.json")
        self.assertEqual((got["session_id"], got["cwd"], got["pid"], got["at"]),
                         ("coordinator", "/forged", 1, now))
        self.assertEqual([h["cwd"] for h in ingested], ["/forged"])

    def test_r3_a_temp_spool_is_named_by_its_folder_and_a_run_id_inside_names_nothing(self):
        tmp_spool = Path(spools.make_spool(str(self.tmp_root)))
        spools.write_heartbeat(tmp_spool / "heartbeat.json",
                               _hb(session_id="s-x", run_id="run-forged", at=10.0))
        self._raw_spool("run-7", json.dumps(
            {"schema": "agentik.heartbeat/1", "session_id": None, "run_id": "other", "at": 11}))
        self._ingest()
        self.assertEqual(sorted(os.listdir(self.target_dir)),
                         sorted([tmp_spool.name + ".json", "run-7.json"]))
        self.assertEqual(spools.read_heartbeat(self.target_dir / "run-7.json")["run_id"], "other")

    # R7 of the fix row: the guards the cold read's mutants M01, M04, M06 and M12 removed.

    def test_r7_a_spool_folder_of_another_user_is_not_read(self):
        tmp_spool = Path(spools.make_spool(str(self.tmp_root)))
        spools.write_heartbeat(tmp_spool / "heartbeat.json", _hb(at=10.0))
        spools.write_heartbeat(self._raw_spool("run-1", "") / "heartbeat.json", _hb(at=11.0))
        with mock.patch.object(spools.os, "getuid", return_value=os.getuid() + 1):
            self.assertEqual(self._ingest(), [])
        self.assertFalse(self.target_dir.exists())
        self.assertEqual(len(self._ingest()), 2)

    def test_r7_a_temp_root_folder_without_the_spool_prefix_is_not_read(self):
        other = self.tmp_root / "not-a-spool"
        other.mkdir(mode=0o700)
        os.chmod(other, 0o700)
        spools.write_heartbeat(other / "heartbeat.json", _hb(at=10.0))
        self.assertEqual(self._ingest(), [])
        self.assertFalse(self.target_dir.exists())

    def test_r7_a_target_folder_that_is_a_link_is_not_written_through(self):
        real = self.tmp / "real-target"
        real.mkdir()
        self.target_dir.symlink_to(real)
        spools.write_heartbeat(self._raw_spool("run-1", "") / "heartbeat.json", _hb(at=10.0))
        self.assertEqual(self._ingest(), [])
        self.assertEqual(os.listdir(real), [])

    def test_r7_a_file_swapped_for_a_fifo_after_the_lstat_is_refused_by_fstat(self):
        fifo = self.tmp / "fifo.json"
        os.mkfifo(str(fifo), 0o600)
        reader = os.open(str(fifo), os.O_RDONLY | os.O_NONBLOCK)
        writer = os.open(str(fifo), os.O_WRONLY | os.O_NONBLOCK)
        self.addCleanup(os.close, reader)
        self.addCleanup(os.close, writer)
        os.write(writer, json.dumps(spools.heartbeat(_hb(at=10.0))).encode("utf-8"))
        regular = self.tmp / "regular"
        regular.write_text("x", encoding="utf-8")
        real_lstat = os.lstat

        def swapped(p, *a, **k):              # the lstat saw a regular file; the open finds a FIFO
            if os.fspath(p) == str(fifo):
                return real_lstat(str(regular))
            return real_lstat(p, *a, **k)

        with mock.patch.object(spools.os, "lstat", swapped):
            self.assertIsNone(spools.read_heartbeat(fifo))


class TestRepoConfigSuiteAndDelegation(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="i3-rc-")).resolve()
        self.addCleanup(shutil.rmtree, str(self.tmp), True)

    def _write_cfg(self, text: str) -> str:
        p = self.tmp / ".claude" / "agentik" / "config.yaml"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return str(p)

    def test_suite_section_accepted_and_non_mapping_refused(self):
        self.assertIn("suite", repo_config.SECTIONS)
        self._write_cfg(
            "schema: agentik.repo/1\nrole: managed\nsuite:\n  channel: stable\n  checks: 2\n"
        )
        rc = repo_config.read(str(self.tmp))
        self.assertEqual(rc.sections["suite"], {"channel": "stable", "checks": 2})

        self._write_cfg("schema: agentik.repo/1\nrole: managed\nsuite: scalar\n")
        with self.assertRaises(repo_config.RepoConfigError) as cm:
            repo_config.read(str(self.tmp))
        self.assertEqual(cm.exception.line, 3)
        self.assertIn("mapping", cm.exception.reason)

    def test_strict_limits_preserved_with_opt_in_delegation(self):
        # H2 block list of flat block mappings accepted when opted in
        text = (
            "gate:\n"
            "  classes:\n"
            "    - repo: demo\n"
            "      command: \"*\"\n"
            "      cpu: 4\n"
            "    - repo: other\n"
            "      command: make check\n"
            "      cpu: 2\n"
        )
        doc, _where = repo_config.load(
            text, "<test>", allow_flow=True, allow_block_list_mappings=True
        )
        self.assertEqual(
            doc,
            {
                "gate": {
                    "classes": [
                        {"repo": "demo", "command": "*", "cpu": 4},
                        {"repo": "other", "command": "make check", "cpu": 2},
                    ]
                }
            },
        )
        # Strict default still refuses block list of mappings
        with self.assertRaises(repo_config.RepoConfigError):
            repo_config.load(text, "<test>")

        # MAX_DIGITS and C1/NEL/U+2028/U+2029 still refused even with opt-in flags
        with self.assertRaises(repo_config.RepoConfigError) as cm:
            repo_config.load(
                "a: " + "9" * (repo_config.MAX_DIGITS + 1) + "\n",
                "<test>",
                allow_flow=True,
                allow_block_list_mappings=True,
            )
        self.assertIn("digits", cm.exception.reason)

        for ch in ("\x00", "\u0085", "\u2028", "\u2029"):
            with self.assertRaises(repo_config.RepoConfigError):
                repo_config.load(
                    f"a: x{ch}y\n",
                    "<test>",
                    allow_flow=True,
                    allow_block_list_mappings=True,
                )

        # Leading or consecutive commas in flow lists must be refused
        for bad_flow in ("a: [, 1]\n", "a: [1, , 2]\n", "a: [1, ]\n"):
            with self.assertRaises(repo_config.RepoConfigError) as cm_flow:
                repo_config.load(bad_flow, "<test>", allow_flow=True)
            self.assertIn("empty flow item", cm_flow.exception.reason)


if __name__ == "__main__":
    unittest.main()
