"""Runner reply parsing and output replacement without launching a runner."""
import contextlib
import io
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from _timing import scaled

SCRIPTS = Path(__file__).resolve().parents[1] / "plugin/scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    import respeak_io
    import respeak_reply
finally:
    sys.path.pop(0)


class Reply(unittest.TestCase):
    def test_replacement_never_grants_new_access(self):
        for old, mask, expected in ((0o600, 0o022, 0o600), (0o640, 0o077, 0o600),
                                    (0o400, 0o022, 0o400), (None, 0o027, 0o640),
                                    (None, 0o111, 0o666), (None, 0o777, 0)):
            with self.subTest(old=old, mask=mask), tempfile.TemporaryDirectory() as root:
                dest = Path(root) / "out"
                if old is not None:
                    dest.write_bytes(b"original")
                    dest.chmod(old)
                subprocess.run([sys.executable, "-B", "-c",
                                "import respeak_io; respeak_io.replace_bytes('out', b'new')"],
                               cwd=root, env={**os.environ, "PYTHONPATH": str(SCRIPTS)},
                               umask=mask, check=True, timeout=scaled(10))
                self.assertEqual(stat.S_IMODE(dest.stat().st_mode), expected)
                dest.chmod(0o600)
                self.assertEqual(dest.read_bytes(), b"new")
                self.assertEqual(list(dest.parent.iterdir()), [dest])

    def test_mode_read_failure_preserves_the_original(self):
        with tempfile.TemporaryDirectory() as root:
            dest = Path(root) / "out"
            dest.write_bytes(b"original")
            lstat = os.lstat

            def unreadable(path, *args, **kwargs):
                if path == str(dest):
                    raise PermissionError("cannot inspect")
                return lstat(path, *args, **kwargs)

            with mock.patch.object(os, "lstat", unreadable):
                with self.assertRaises(PermissionError):
                    respeak_io.replace_bytes(str(dest), b"new")
            self.assertEqual(dest.read_bytes(), b"original")
            self.assertEqual(list(dest.parent.iterdir()), [dest])

    def test_failure_preserves_destination_and_cleans_staging(self):
        with tempfile.TemporaryDirectory() as root:
            dest = Path(root) / "out"
            dest.write_bytes(b"original")
            with mock.patch.object(respeak_io.os, "replace", side_effect=OSError("full")):
                with self.assertRaisesRegex(OSError, "full"):
                    respeak_io.replace_bytes(str(dest), b"new")
            self.assertEqual(dest.read_bytes(), b"original")
            self.assertEqual(list(dest.parent.iterdir()), [dest])

    def test_report_below_list(self):
        with tempfile.TemporaryDirectory() as root:
            source, raw, dest = (Path(root) / name for name in ("source", "raw", "dest"))
            source.write_bytes(b"# Notes\n")
            raw.write_bytes(br'{"result":"# Notes\n- item\n\n---\nEdit report: shortened\n"}')
            with contextlib.redirect_stderr(io.StringIO()) as err:
                respeak_reply.extract(str(raw), str(dest), "", "0", "quota", str(source), "technical")
            self.assertEqual(dest.read_bytes(), b"# Notes\n- item\n")
            self.assertIn("shortened", err.getvalue())

    def test_a_source_that_is_not_utf8_keeps_the_render(self):
        for mode in ("technical", "eli5"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as root:
                source, raw, dest = (Path(root) / name for name in ("source", "raw", "dest"))
                source.write_bytes(b"# Caf\xe9\n\n```\na  b\n```\n")
                raw.write_bytes(br'{"result":"# Notes\n\n```\na b\n```\n"}')
                respeak_reply.extract(str(raw), str(dest), "", "0", "quota", str(source), mode)
                kept = b"a  b" if mode == "technical" else b"a b"
                self.assertEqual(dest.read_bytes(), b"# Notes\n\n```\n" + kept + b"\n```\n")

    def test_restore_fence_line_endings(self):
        with tempfile.TemporaryDirectory() as root:
            source, raw, dest = (Path(root) / name for name in ("source", "raw", "dest"))
            source.write_bytes(b"Old\n\n  ~~~~\r\n  cmd\r\n  ~~~~\r\n\nMore\n")
            raw.write_bytes(br'{"result":"New\n\n  ~~~~\ncmd\n  ~~~~\n\nMore\n"}')
            respeak_reply.extract(str(raw), str(dest), "", "0", "quota", str(source), "technical")
            self.assertEqual(dest.read_bytes(), source.read_bytes().replace(b"Old", b"New"))
