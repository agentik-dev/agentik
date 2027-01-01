"""Signal the wrapper only after the child has reported readiness."""
from pathlib import Path
import os
import select
import signal
import subprocess
import tempfile
import unittest
from _timing import scaled

DEADLINE = Path(__file__).resolve().parents[1] / "plugin/scripts/respeak-deadline.sh"


class Deadline(unittest.TestCase):
    def test_signal_status_and_cleanup(self):
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            with self.subTest(sig=sig), tempfile.TemporaryDirectory() as tmp:
                with subprocess.Popen(
                        ["bash", DEADLINE, "10", "sh", "-c", "echo ready; exec sleep 12"],
                        env={"TMPDIR": tmp, "PATH": os.defpath}, stdout=subprocess.PIPE,
                        stdin=subprocess.DEVNULL, start_new_session=True) as proc:
                    self.assertTrue(select.select([proc.stdout], [], [], 5)[0])
                    self.assertEqual(proc.stdout.readline(), b"ready\n")
                    self.assertEqual(len(list(Path(tmp).iterdir())), 1)
                    proc.send_signal(sig)
                    self.assertEqual(proc.wait(timeout=6), 128 + sig)
                    self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_invalid_scratch_output_does_not_start_or_clean_up_the_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake = root / "mktemp"
            fake.write_text('#!/bin/sh\nprintf "%s\\n" "$TMPDIR"\n')
            fake.chmod(0o700)
            marker = root / "fired"
            marker.write_text("keep")
            child = root / "started"
            result = subprocess.run(["bash", DEADLINE, "5", "touch", child],
                                    env={"TMPDIR": tmp, "PATH": tmp + os.pathsep + os.defpath},
                                    capture_output=True, timeout=scaled(10))
            self.assertEqual(result.returncode, 2)
            self.assertFalse(child.exists())
            self.assertEqual(marker.read_text(), "keep")


if __name__ == "__main__":
    unittest.main()
