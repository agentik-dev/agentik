"""agentik_core.spools: heartbeat files and worker spool folders (hq ADRs 138, 147).

One process, no thread, temp folders only. The heartbeat's 1 ms budget is printed as the median
of 1,000 writes, never asserted. Python 3.9 floor.
"""
import ast
import json
import os
import signal
import socket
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

from agentik_core import spools  # noqa: E402
from tests._timing import scaled  # noqa: E402

PAYLOAD = {"session_id": "made-up-session", "agent_id": None, "event": "PreToolUse",
           "tool": "Bash", "at": 1765620000.125, "pid": 4242, "cwd": "/made/up/path",
           "run_id": None}
KEYS = ["schema", "session_id", "agent_id", "event", "tool", "at", "pid", "cwd", "run_id"]


class Stalled(BaseException):
    """The alarm's exception: no `except OSError` in the code under test catches it."""


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()

    def tearDown(self):
        self._tmp.cleanup()


class TestHeartbeat(Base):
    def test_writer_size_limit_applies_before_replacement(self):
        path = self.tmp / "hb.json"
        empty = spools.heartbeat({"cwd": ""})
        overhead = len(json.dumps(empty, separators=(",", ":")).encode())
        exact = dict(empty, cwd="x" * (spools.MAX_BYTES - overhead))
        spools.write_heartbeat(path, exact)
        self.assertEqual(path.stat().st_size, spools.MAX_BYTES)
        with self.assertRaises(OSError):
            spools.write_heartbeat(path, dict(exact, cwd=exact["cwd"] + "x"))
        self.assertEqual(spools.read_heartbeat(path), exact)
        self.assertEqual(list(self.tmp.iterdir()), [path])

    def test_short_writes_publish_one_complete_heartbeat(self):
        path = self.tmp / "hb.json"
        write = os.write
        with mock.patch.object(spools.os, "write", side_effect=lambda fd, data: write(fd, data[:7])):
            spools.write_heartbeat(path, PAYLOAD)
        self.assertEqual(spools.read_heartbeat(path), {"schema": spools.SCHEMA, **PAYLOAD})

    def test_stalled_write_keeps_previous_heartbeat_and_removes_staging_file(self):
        path = self.tmp / "hb.json"
        spools.write_heartbeat(path, PAYLOAD)
        before = path.read_bytes()
        write = os.write
        sizes = iter((7, 0))

        def stall(fd, data):
            return write(fd, data[:next(sizes)])

        with mock.patch.object(spools.os, "write", side_effect=stall):
            with self.assertRaisesRegex(OSError, "no progress"):
                spools.write_heartbeat(path, dict(PAYLOAD, event="Stop"))
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(list(self.tmp.iterdir()), [path])

    def test_r7_the_heartbeat_object(self):
        p = self.tmp / "hb.json"
        spools.write_heartbeat(str(p), PAYLOAD)
        got = json.loads(p.read_text())
        self.assertEqual(list(got), KEYS)
        self.assertEqual(got["schema"], "agentik.heartbeat/1")
        self.assertEqual({k: got[k] for k in PAYLOAD}, PAYLOAD)
        self.assertEqual(spools.read_heartbeat(str(p)), got)
        self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)

    def test_r7_missing_fields_are_null(self):
        p = self.tmp / "hb.json"
        spools.write_heartbeat(str(p), {"session_id": "s", "event": "Stop"})
        got = spools.read_heartbeat(str(p))
        self.assertEqual(list(got), KEYS)
        self.assertIsNone(got["tool"])

    def test_r7_read_returns_none_for_bad_or_absent(self):
        self.assertIsNone(spools.read_heartbeat(str(self.tmp / "absent.json")))
        bad = self.tmp / "bad.json"
        bad.write_text("{half")
        self.assertIsNone(spools.read_heartbeat(str(bad)))
        other = self.tmp / "other.json"
        other.write_text(json.dumps({"schema": "something/1"}))
        self.assertIsNone(spools.read_heartbeat(str(other)))

    def test_r14_a_deep_file_is_no_heartbeat(self):
        """A file nested 30,000 deep, under MAX_BYTES, gives None on every 3.x, never a raise."""
        spool = spools.make_spool(str(self.tmp))
        p = os.path.join(spool, "hb.json")
        depth = 30000
        with open(p, "w") as f:
            f.write("[" * depth + "]" * depth)
        self.assertLessEqual(os.path.getsize(p), spools.MAX_BYTES)
        self.assertIsNone(spools.read_heartbeat(p))
        with open(p, "w") as f:
            f.write('{"schema":"agentik.heartbeat/1","x":' + "[" * depth + "]" * depth + "}")
        self.assertLessEqual(os.path.getsize(p), spools.MAX_BYTES)
        self.assertIsNone(spools.read_heartbeat(p))

    def test_r14_the_depth_bound_is_the_same_on_every_3x(self):
        """A heartbeat whose field nests 64 or 256 deep in all reads; 257 is no heartbeat."""
        spool = spools.make_spool(str(self.tmp))
        p = os.path.join(spool, "hb.json")
        for depth, readable in ((64, True), (spools.MAX_JSON_DEPTH, True),
                                (spools.MAX_JSON_DEPTH + 1, False)):
            inner = depth - 1                   # the heartbeat object is one level itself
            with open(p, "w") as f:
                f.write('{"schema":"agentik.heartbeat/1","s":"[[[\\"{{","x":'
                        + "[" * inner + "]" * inner + "}")
            got = spools.read_heartbeat(p)
            if readable:
                self.assertIsNotNone(got, depth)
                self.assertEqual(got["s"], '[[["{{')
            else:
                self.assertIsNone(got, depth)

    def test_r11_a_fifo_is_no_heartbeat_and_never_blocks(self):
        spool = spools.make_spool(str(self.tmp))
        p = os.path.join(spool, "hb.json")
        os.mkfifo(p, 0o600)

        def stalled(_sig, _frame):
            raise Stalled()

        old = signal.signal(signal.SIGALRM, stalled)
        signal.alarm(int(scaled(scaled(1))))
        t0 = time.monotonic()
        try:
            got = spools.read_heartbeat(p)
        except Stalled:
            self.fail("read_heartbeat blocked on a FIFO until the alarm")
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old)
        self.assertIsNone(got)
        self.assertLess(time.monotonic() - t0, scaled(1.0))

    def test_r11_a_link_a_folder_or_a_socket_is_no_heartbeat(self):
        real = self.tmp / "real.json"
        spools.write_heartbeat(str(real), PAYLOAD)
        self.assertIsNotNone(spools.read_heartbeat(str(real)))
        link = self.tmp / "hb.json"
        link.symlink_to(real)
        self.assertIsNone(spools.read_heartbeat(str(link)))
        folder = self.tmp / "folder.json"
        folder.mkdir()
        self.assertIsNone(spools.read_heartbeat(str(folder)))
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(str(self.tmp))   # bound by its bare name: a socket's path has a limit, TMPDIR none
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            s.bind("s.json")
            self.assertTrue(stat.S_ISSOCK(os.lstat(str(self.tmp / "s.json")).st_mode))
            self.assertIsNone(spools.read_heartbeat(str(self.tmp / "s.json")))
        finally:
            s.close()

    def test_r7_a_thousand_writes(self):
        """Each read between writes parses; no temp file is left; the median is printed."""
        p = self.tmp / "hb.json"
        took = []
        for i in range(1000):
            payload = dict(PAYLOAD, at=1765620000.0 + i)
            t0 = time.perf_counter()
            spools.write_heartbeat(str(p), payload)
            took.append(time.perf_counter() - t0)
            got = spools.read_heartbeat(str(p))
            self.assertIsNotNone(got)
            self.assertEqual(got["at"], 1765620000.0 + i)
        self.assertEqual(os.listdir(str(self.tmp)), ["hb.json"])
        self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
        took.sort()
        median = (took[499] + took[500]) / 2
        sys.stderr.write("\nheartbeat write median of 1000: %.3f ms\n" % (median * 1000))

    def test_r7_a_failed_write_leaves_no_temp(self):
        p = self.tmp / "hb.json"
        with self.assertRaises(TypeError):
            spools.write_heartbeat(str(p), dict(PAYLOAD, tool=object()))
        self.assertEqual(os.listdir(str(self.tmp)), [])


class TestHeartbeatHardening(Base):
    """R4 (s2-hardening-post-8091): 65,536-byte cap before decode, typed error tuple,
    explicit isinstance checks on every heartbeat field, and propagation of unexpected errors."""

    def test_short_read_is_not_end_of_file(self):
        path = self.tmp / "hb.json"
        spools.write_heartbeat(path, PAYLOAD)
        read = os.read
        with mock.patch.object(os, "read", side_effect=lambda fd, n: read(fd, min(7, n))):
            self.assertEqual(spools.read_heartbeat(path), spools.heartbeat(PAYLOAD))

    def test_short_read_checks_the_entire_file_before_parsing(self):
        path = self.tmp / "hb.json"
        prefix = json.dumps(spools.heartbeat(PAYLOAD)).encode()
        read = os.read
        for suffix in (b" trailing", b" " * spools.MAX_BYTES):
            with self.subTest(length=len(suffix)):
                path.write_bytes(prefix + suffix)
                with mock.patch.object(os, "read", side_effect=lambda fd, n: read(fd, min(len(prefix), n))):
                    self.assertIsNone(spools.read_heartbeat(path))

    def test_r4_cap_at_65536_bytes_never_calls_json_loads(self):
        p = self.tmp / "hb.json"
        prefix = '{"schema":"agentik.heartbeat/1","cwd":"'
        suffix = '"}'
        exact = prefix + ("a" * (spools.MAX_BYTES - len(prefix) - len(suffix))) + suffix
        self.assertEqual(len(exact.encode("utf-8")), 65536)
        p.write_text(exact, encoding="utf-8")
        got = spools.read_heartbeat(str(p))
        self.assertIsNotNone(got)

        over = prefix + ("a" * (spools.MAX_BYTES + 1 - len(prefix) - len(suffix))) + suffix
        self.assertEqual(len(over.encode("utf-8")), 65537)
        p.write_text(over, encoding="utf-8")
        loads_calls = []
        with mock.patch.object(spools.json, "loads", side_effect=loads_calls.append):
            self.assertIsNone(spools.read_heartbeat(str(p)))
        self.assertEqual(loads_calls, [])

    def test_r4_typed_exception_tuple_and_propagating_errors(self):
        self.assertEqual(
            spools.READ_ERRORS,
            (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError),
        )
        p = self.tmp / "hb.json"
        p.write_bytes(b"\xff\xfe\xfd")
        self.assertIsNone(spools.read_heartbeat(str(p)))

        spools.write_heartbeat(str(p), PAYLOAD)
        for err_cls in (TypeError, AttributeError):
            with self.subTest(err=err_cls.__name__):
                with mock.patch.object(spools.json, "loads", side_effect=err_cls("unexpected")):
                    with self.assertRaises(err_cls):
                        spools.read_heartbeat(str(p))

    def test_r4_explicit_isinstance_checks_on_fields(self):
        p = self.tmp / "hb.json"
        for raw in ("[]", '"text"', "42", "true", "null",
                    '{"schema":123}', '{"schema":null}', '{"schema":"other/1"}'):
            p.write_text(raw, encoding="utf-8")
            self.assertIsNone(spools.read_heartbeat(str(p)), raw)

        # Absent fields, null fields, int `at`, finite float `at`, and int `pid` all read.
        for good in (
            {"schema": spools.SCHEMA},
            dict({"schema": spools.SCHEMA}, **{k: None for k in spools.FIELDS}),
            dict({"schema": spools.SCHEMA}, **dict(PAYLOAD, at=1765620000)),
            dict({"schema": spools.SCHEMA}, **dict(PAYLOAD, at=1765620000.5)),
        ):
            p.write_text(json.dumps(good), encoding="utf-8")
            self.assertEqual(spools.read_heartbeat(str(p)), good)

        # `pid` must be int and not bool.
        for bad_pid in (True, False, 1.5, "42", [], {}):
            p.write_text(json.dumps({"schema": spools.SCHEMA, "pid": bad_pid}), encoding="utf-8")
            self.assertIsNone(spools.read_heartbeat(str(p)), repr(bad_pid))

        # `at` must be int or finite float, and not bool.
        for bad_at in (True, False, "100", [], {}):
            p.write_text(json.dumps({"schema": spools.SCHEMA, "at": bad_at}), encoding="utf-8")
            self.assertIsNone(spools.read_heartbeat(str(p)), repr(bad_at))
        for non_finite in ("Infinity", "-Infinity", "NaN"):
            p.write_text('{"schema":"%s","at":%s}' % (spools.SCHEMA, non_finite),
                         encoding="utf-8")
            self.assertIsNone(spools.read_heartbeat(str(p)), non_finite)

        # The other six fields must be str (when present and non-null).
        str_fields = ("session_id", "agent_id", "event", "tool", "cwd", "run_id")
        for field in str_fields:
            for bad_val in (0, 42, 1.5, True, False, ["x"], {"k": "v"}):
                p.write_text(json.dumps({"schema": spools.SCHEMA, field: bad_val}),
                             encoding="utf-8")
                self.assertIsNone(spools.read_heartbeat(str(p)), (field, bad_val))

    def test_r4_unterminated_escaped_quotes_scan_linearly(self):
        p = self.tmp / "redos.json"
        for suffix in (b"", b"\\", b"\n"):
            p.write_bytes(b'"' + b'\\"' * 32000 + suffix)
            t0 = time.process_time()   # the scan's own work, not the machine's load
            self.assertIsNone(spools.read_heartbeat(str(p)))
            self.assertLess(time.process_time() - t0, 0.5)


class TestSpool(Base):
    def test_r7_spool_is_a_private_mkdtemp_folder(self):
        a = spools.make_spool(str(self.tmp))
        b = spools.make_spool(str(self.tmp))
        self.assertNotEqual(a, b)
        for d in (a, b):
            st = os.stat(d)
            self.assertEqual(os.path.dirname(d), str(self.tmp))
            self.assertEqual(stat.S_IMODE(st.st_mode), 0o700)
            self.assertEqual(st.st_uid, os.getuid())

    def test_r7_spool_root_absent_is_not_made(self):
        with self.assertRaises(OSError):
            spools.make_spool(str(self.tmp / "absent"))
        self.assertFalse((self.tmp / "absent").exists())

    def test_r7_never_imports_state_db(self):
        src = (ROOT / "lib" / "agentik_core" / "spools.py").read_text()
        names = set()
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.Import):
                names.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                names.add(node.module or "")
                names.update(a.name for a in node.names)
        self.assertFalse(any("state_db" in n or n == "sqlite3" for n in names), names)


if __name__ == "__main__":
    unittest.main()
