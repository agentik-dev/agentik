"""Two writers in a disposable requirements store, plus failed append recovery."""

import json
import os
import select
import subprocess
import sys
from unittest import mock

from tests.test_s2_intake import Checkout, DESK_2, REQLINT, desk, module
from tests._timing import scaled


# Pause the first writer after the copy or allocation decision but before append.
# The second reports contention only after the kernel refuses its nonblocking lock.
WRITER = """
import fcntl, os, stat, sys
sys.path.insert(0, sys.argv[1])
from spec import allocation, intake, journal
if sys.argv[2] == "first":
    append = journal.append_to
    def pause(fd, data):
        print("ready", flush=True)
        if sys.stdin.readline() != "commit\\n":
            raise RuntimeError("missing commit signal")
        append(fd, data)
    journal.append_to = pause
else:
    flock = fcntl.flock
    def contend(fd, flags):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            try:
                flock(fd, flags | fcntl.LOCK_NB)
            except BlockingIOError:
                print("waiting", flush=True)
            else:
                raise RuntimeError("second writer bypassed the first")
        return flock(fd, flags)
    fcntl.flock = contend
verb = intake if sys.argv[3] == "intake" else allocation
sys.exit(verb.main(sys.argv[4:], sys.stdout, sys.stderr, os.environ))
"""


class Writers(Checkout):
    def start(self, order, *argv):
        child = subprocess.Popen(
            [sys.executable, "-I", "-B", "-c", WRITER, os.path.dirname(REQLINT), order, *argv],
            cwd=self.repo, env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE)

        def close():
            if child.poll() is None:
                child.kill()
            if not child.stdout.closed:
                child.communicate(timeout=scaled(10))
        self.addCleanup(close)
        self.assertTrue(select.select([child.stdout], [], [], scaled(20))[0], order)
        signal = child.stdout.readline()
        if not signal:
            self.fail(child.communicate(timeout=scaled(10))[1])
        self.assertEqual(signal, b"ready\n" if order == "first" else b"waiting\n")
        return child

    def finish(self, first, other, expected):
        out, err = first.communicate(b"commit\n", timeout=scaled(20))
        self.assertEqual((first.returncode, err), (0, b""), out)
        out, err = other.communicate(timeout=scaled(20))
        self.assertEqual((other.returncode, err), (expected, b""), out)

    def revisions(self, second, expected):
        self.write(self.live, desk(1))
        first = self.start("first", "intake", self.live)
        self.write(self.live, second)
        other = self.start("other", "intake", self.live)
        self.finish(first, other, expected)
        return [json.loads(line)["revision"] for line in self.read(self.log).splitlines()]

    def test_same_revision_cannot_replace_the_first_copy(self):
        changed = desk(1).replace(b"Check-out", b"Checkout")
        self.assertNotEqual(changed, desk(1))
        self.assertEqual(self.revisions(changed, 1), [1])
        self.assertEqual(self.read(os.path.join(self.keydir, "1.md")), desk(1))

    def test_the_next_revision_uses_the_committed_history(self):
        self.assertEqual(self.revisions(DESK_2, 0), [1, 2])
        for number, data in ((1, desk(1)), (2, DESK_2)):
            self.assertEqual(self.read(os.path.join(self.keydir, "%d.md" % number)), data)

    def test_equal_allocations_are_collapsed_under_lock(self):
        self.taken(desk(1))
        argv = ("allocation", "loans", "R1.1", "--defer", "pending")
        self.finish(self.start("first", *argv), self.start("other", *argv), 0)
        self.assertEqual(json.loads(self.read(os.path.join(self.keydir, "allocation.jsonl")))["id"],
                         "R1.1")


class Recovery(Checkout):
    def setUp(self):
        super().setUp()
        module()
        from spec import allocation, intake
        self.allocation, self.intake_module = allocation, intake
        self.taken(desk(1))
        self.write(self.live, DESK_2)

    def failed_intake(self, fault):
        saved = self.read(self.log)
        real_write, real_sync = os.write, os.fsync

        def write(fd, data):
            if isinstance(data, bytes) and fault == "short":
                return real_write(fd, data[:7])
            return real_write(fd, data)

        def sync(fd):
            if fault == "flush" and os.path.samefile(self.log, fd):
                raise OSError("flush failed")
            real_sync(fd)
        with mock.patch.object(self.intake_module, "holder_of", return_value=self.repo), \
                mock.patch("os.write", write), mock.patch("os.fsync", sync):
            with self.assertRaises(self.intake_module.Refusal) as caught:
                self.intake_module.run([self.live], self.env)
        self.assertEqual(caught.exception.code, "write_failed")
        self.assertIn("short" if fault == "short" else "flush failed", str(caught.exception))
        self.assertEqual(self.read(self.log), saved)
        self.assertEqual(self.read(os.path.join(self.keydir, "1.md")), desk(1))
        self.taken(DESK_2)
        self.assertEqual(self.read(os.path.join(self.keydir, "2.md")), DESK_2)
        self.assertEqual([json.loads(line)["revision"] for line in self.read(self.log).splitlines()],
                         [1, 2])

    def test_short_intake_append(self):
        self.failed_intake("short")

    def test_failed_intake_flush(self):
        self.failed_intake("flush")

    def test_failed_allocation_flush_preserves_prior_line(self):
        path = os.path.join(self.keydir, "allocation.jsonl")
        good = self.allocation.line_bytes("loans", "R1.1", 1, "2026-12-01", {"deferred": "later"})
        self.allocation.append(path, good)
        with mock.patch("os.fsync", side_effect=OSError("flush failed")):
            with self.assertRaisesRegex(OSError, "flush failed"):
                self.allocation.append(path, good)
        self.assertEqual(self.read(path), good)

    def test_a_failed_append_cannot_truncate_another_writers_commit(self):
        path = os.path.join(self.keydir, "allocation.jsonl")
        line = self.allocation.line_bytes("loans", "R1.1", 1, "2026-12-01", {"deferred": "later"})
        self.write(path, line)
        # Pause this writer between measuring the file and a short write. A
        # second process either sees contention or has already committed.
        script = """
import fcntl, sys
sys.path.insert(0, sys.argv[1])
from spec import allocation
flock = fcntl.flock
def observe(fd, flags):
    try:
        flock(fd, flags | fcntl.LOCK_NB)
    except BlockingIOError:
        print("waiting", flush=True)
        flock(fd, flags)
fcntl.flock = observe
allocation.append(sys.argv[2], sys.stdin.buffer.readline())
print("committed", flush=True)
"""
        other = line.replace(b"later", b"second")
        real_write = os.write
        with subprocess.Popen([sys.executable, "-I", "-B", "-c", script,
                               os.path.dirname(REQLINT), path],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, env=self.env) as child:
            def short(fd, data):
                child.stdin.write(other)
                child.stdin.flush()
                self.assertTrue(select.select([child.stdout], [], [], scaled(20))[0])
                self.assertIn(child.stdout.readline(), (b"waiting\n", b"committed\n"))
                return real_write(fd, data[:7])

            try:
                with mock.patch("os.write", short), self.assertRaisesRegex(OSError, "short"):
                    self.allocation.append(path, line)
                _, err = child.communicate(timeout=scaled(20))
                self.assertEqual(child.returncode, 0, err)
            finally:
                if child.poll() is None:
                    child.kill()
        self.assertEqual(self.read(path), line + other)

    def test_no_progress_on_frozen_copy_leaves_the_history_unchanged(self):
        before = self.snapshot()
        with mock.patch.object(self.intake_module, "holder_of", return_value=self.repo), \
                mock.patch("os.write", side_effect=[0, AssertionError("retried an empty write")]):
            with self.assertRaises(self.intake_module.Refusal) as caught:
                self.intake_module.run([self.live], self.env)
        self.assertEqual(caught.exception.code, "write_failed")
        self.assertEqual(self.snapshot(), before)
