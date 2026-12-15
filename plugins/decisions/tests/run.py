#!/usr/bin/env python3
"""The suite, refusing an unlisted skip (ADV6-5).

    tests/run.py [--skips-allow FILE] [--jobs N] [module ...]

Discovers `tests` from `.` when no module is named, runs it with
`TextTestRunner(verbosity=1)`, then prints `skips: <n> allowed`, or one
`skips: <reason> counted <n>, pinned <m>` line per miss and exits 1.  Each
`tests/skips.allow` line pins `<count> <reason>` (ADV10-4): under discovery
every count matches exactly, in either direction; a named-module run counts
at most the pin.  A line without a count, or a failing suite, exits 1 too.
Every expected failure and unexpected success prints one `expected: <test id>
is an expected failure|an unexpected success` line and exits 1 (ADV11-5).

p1a: `--jobs N` (default `DECISIONS_TEST_JOBS`, else 1) above 1 runs each test
module in its own process, at most N at a time, the longest file first; a name
that is not a whole module, or a name given twice, makes the run serial.  A
module is the discovered or requested top-level one whose load found the test,
never its class's module, and its process loads it as this run did: a discovered
one with discovery's pattern and top-level folder, so a package's `load_tests`
recipe runs and each test keeps its id; a module that failed to import or skipped itself at
import runs in this process, as the serial run runs it; a module whose process
loads another count of tests than this run did is one error and one `ERROR:
<module>: <n> tests in its process, <m> as this run loaded it` line.  Each
process runs without DECISIONS_TEST_JOBS, so a test that runs this file runs it
serially, and keeps the caller's TMPDIR: tempfile's names are unique across
processes, and a private, longer TMPDIR moved a 160-character line of
test_bs1b's past its cut.  Each process's stdout and stderr, its dots and its
failures' tracebacks, are relayed whole as it ends, as bytes, so output that is
not UTF-8 ends no run.  `--outcomes FILE` writes one sorted `<test id>\t<outcome>` line per test, the parity proof's list.  The
summary (`Ran <n> tests in <s>s`, then `OK`, `FAILED (...)` or `NO TESTS RAN`)
is the sum of the processes', as this interpreter's TextTestRunner writes it,
and the skip and expected rules above
read the sums.  A process that ends without its result is one error, and one
`ERROR: <module>: its process ended <code> without a result` line; one that
ends with a code other than 0 after its result is one error, and one `ERROR:
<module>: its process ended <code>` line.  INT,
TERM or HUP ends every process, prints what each running one wrote so far,
then ends this one with the signal; one that comes as a process starts waits
until that process is recorded, so it is ended too.  With N of 1 the run is the one serial
process it always was, and `--outcomes` writes nothing.
"""

import argparse
import importlib.util
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import warnings

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gates import PYFLAKES_ABSENT, SKIPS_ALLOW, AllowError, read_allow

JOBS_ENV = "DECISIONS_TEST_JOBS"
PATTERN = "test*.py"  # discovery's, as main() discovers
STOPS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)


class Sums(object):
    """A result's lists, as `main` reads them, summed over the module processes."""

    def __init__(self):
        self.testsRun = 0
        self.skipped = []
        self.failures = []
        self.errors = []
        self.expectedFailures = []
        self.unexpectedSuccesses = []
        self.outcomes = []

    def add(self, part):
        self.testsRun += part["run"]
        self.skipped += [(Named(t), r) for t, r in part["skipped"]]
        self.failures += [(Named(t), "") for t in part["failures"]]
        self.errors += [(Named(t), "") for t in part["errors"]]
        self.expectedFailures += [(Named(t), "") for t in part["expected"]]
        self.unexpectedSuccesses += [Named(t) for t in part["unexpected"]]
        self.outcomes += part["outcomes"]

    def wasSuccessful(self):
        return not (self.failures or self.errors or self.unexpectedSuccesses)


class Named(object):
    def __init__(self, tid):
        self._id = tid

    def id(self):
        return self._id


def whole_modules(names):
    """Whether each name is a module and none repeats (F1): the parallel path runs whole
    modules, each once, so a test id, a class or a repeat takes the serial path."""
    if len(set(names)) != len(names):
        return False
    for name in names:
        try:
            if importlib.util.find_spec(name) is None:
                return False
        except (ImportError, AttributeError, ValueError):
            return False
    return True


class Grouping(unittest.TestLoader):
    """A loader that marks each suite `loadTestsFromModule` returns with its module's name,
    so a test is placed by the module whose load found it, never by its class's module
    (p1a R2)."""

    def loadTestsFromModule(self, module, *args, **kwargs):
        suite = super(Grouping, self).loadTestsFromModule(module, *args, **kwargs)
        try:
            suite.p1a_module = module.__name__
        except AttributeError:
            pass
        return suite


def flat(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            for each in flat(test):
                yield each
        else:
            yield test


def plan(suite, names):
    """The discovered or requested top-level modules (R2): `(groups, here)`, each group a
    module's name and the count of tests this run loaded from it, `here` the parts the
    loader made without a module, a module that failed to import or skipped itself at
    import, which this process runs as the serial run does (R3); None when a part has
    neither, or a module comes twice, and the run is then serial."""
    groups, here, seen = [], [], set()
    parts = list(suite)
    for at, part in enumerate(parts):
        tests = list(flat(part)) if isinstance(part, unittest.TestSuite) else [part]
        if tests and all(type(test).__module__ == "unittest.loader" for test in tests):
            here.append(part)
            continue
        if not tests:
            continue
        name = names[at] if names else getattr(part, "p1a_module", None)
        if name is None or name in seen:
            return None
        seen.add(name)
        groups.append((name, len(tests)))
    return groups, here


class Outcomes(unittest.TextTestResult):
    """TextTestResult that keeps each test id's outcome, a failed subtest its test's."""

    RANK = ("ok", "skip", "expected-failure", "unexpected-success", "fail", "error")

    def __init__(self, *args, **kwargs):
        super(Outcomes, self).__init__(*args, **kwargs)
        self.outcome = {}

    def mark(self, test, word):
        tid = getattr(test, "test_case", test).id()
        old = self.outcome.get(tid)
        if old is None or self.RANK.index(word) >= self.RANK.index(old):
            self.outcome[tid] = word

    def addSuccess(self, test):
        super(Outcomes, self).addSuccess(test)
        self.mark(test, "ok")

    def addSkip(self, test, reason):
        super(Outcomes, self).addSkip(test, reason)
        self.mark(test, "skip")

    def addExpectedFailure(self, test, err):
        super(Outcomes, self).addExpectedFailure(test, err)
        self.mark(test, "expected-failure")

    def addUnexpectedSuccess(self, test):
        super(Outcomes, self).addUnexpectedSuccess(test)
        self.mark(test, "unexpected-success")

    def addFailure(self, test, err):
        super(Outcomes, self).addFailure(test, err)
        self.mark(test, "fail")

    def addError(self, test, err):
        super(Outcomes, self).addError(test, err)
        self.mark(test, "error")

    def addSubTest(self, test, subtest, err):
        super(Outcomes, self).addSubTest(test, subtest, err)
        if err is not None:
            self.mark(test, "fail" if issubclass(err[0], test.failureException) else "error")


def run_suite(suite):
    """A suite, as TextTestRunner runs it, its errors printed, its summary left to the
    parent; returns its part of the sums."""
    stream = unittest.runner._WritelnDecorator(sys.stderr)
    result = Outcomes(stream, True, 1)
    with warnings.catch_warnings():
        if not sys.warnoptions:
            warnings.simplefilter("default")
            warnings.filterwarnings("module", category=DeprecationWarning,
                                    message=r"Please use assert\w+ instead.")
        result.startTestRun()
        try:
            suite(result)
        finally:
            result.stopTestRun()
    result.printErrors()
    sys.stderr.flush()
    sys.stdout.flush()
    return {"loaded": suite.countTestCases(),
            "run": result.testsRun,
            "skipped": [[t.id(), r] for t, r in result.skipped],
            "failures": [t.id() for t, _ in result.failures],
            "errors": [t.id() for t, _ in result.errors],
            "expected": [t.id() for t, _ in result.expectedFailures],
            "unexpected": [t.id() for t in result.unexpectedSuccesses],
            "outcomes": sorted(result.outcome.items())}


def discovered(name):
    """A module's tests as discovery loaded them (R8): with discovery's pattern, from a
    loader whose top-level folder is this one, and a package marked as being loaded, as
    discovery marks it, so unittest's `load_tests` recipe for a package runs and each test
    keeps the serial run's id."""
    loader = unittest.TestLoader()
    loader._top_level_dir = os.path.abspath(os.getcwd())
    module = importlib.import_module(name)
    if hasattr(module, "__path__"):
        loader._loading_packages.add(name)
    return loader.loadTestsFromModule(module, pattern=PATTERN)


def worker(out, module, found):
    """One module, in its own process: as discovery loaded it when `found`, else as a
    requested name loads."""
    suite = discovered(module) if found else unittest.TestLoader().loadTestsFromName(module)
    part = run_suite(suite)
    with open(out, "w") as fh:
        json.dump(part, fh)
    return 0


def relay(fh, dest):
    """A process's output file to this one's stream as bytes, so output that is not UTF-8
    ends no run (R4); a stream with no buffer takes it decoded, each bad byte replaced."""
    fh.seek(0)
    data = fh.read()
    dest.flush()
    raw = getattr(dest, "buffer", None)
    if raw is None:
        dest.write(data.decode("utf-8", "replace"))
    else:
        raw.write(data)
        raw.flush()
    dest.flush()


def parallel(groups, local, jobs, found):
    """Runs the parts the loader made without a module in this process, then each module
    in its own process, `jobs` at a time; a module whose process loads another count of
    tests than this run did is one error (R2); `found` when discovery found the modules
    (R8). Returns the Sums."""
    sums = Sums()
    if local:
        sums.add(run_suite(unittest.TestSuite(local)))
    loaded = dict(groups)
    modules = [name for name, _ in groups]
    top = tempfile.mkdtemp(prefix="decisions-run-")
    env = dict(os.environ)
    env.pop(JOBS_ENV, None)
    here = os.path.abspath(__file__)
    size = {}
    for name in modules:
        path = os.path.join(*name.split(".")) + ".py"
        size[name] = os.path.getsize(path) if os.path.exists(path) else 0
    queue = sorted(modules, key=lambda n: -size[n])
    running = {}

    def stop(signum, _frame):
        for proc, _ in running.values():
            try:
                proc.terminate()
            except OSError:
                pass
        for proc, (_name, _own, files) in running.values():
            proc.wait()
            # what each running process wrote so far reaches the log (n275 N1)
            for fh, dest in zip(files, (sys.stdout, sys.stderr)):
                relay(fh, dest)
        shutil.rmtree(top, True)
        signal.signal(signum, signal.SIG_DFL)
        os.kill(os.getpid(), signum)

    for sig in STOPS:
        if signal.getsignal(sig) is not signal.SIG_IGN:
            signal.signal(sig, stop)
    try:
        n = 0
        while queue or running:
            while queue and len(running) < jobs:
                name = queue.pop(0)
                n += 1
                own = os.path.join(top, str(n))
                os.mkdir(own)
                files = [open(os.path.join(own, x), "w+b") for x in ("out", "err")]
                # a signal waits until the process is in `running`, so stop() ends it;
                # the worker unblocks the mask it inherits
                mask = signal.pthread_sigmask(signal.SIG_BLOCK, STOPS)
                try:
                    proc = subprocess.Popen(
                        [sys.executable, here, "--worker", os.path.join(own, "part.json")]
                        + (["--found"] if found else []) + [name],
                        env=env, stdout=files[0], stderr=files[1])
                    running[proc.pid] = (proc, (name, own, files))
                finally:
                    signal.pthread_sigmask(signal.SIG_SETMASK, mask)
            pid, status = os.wait()
            if pid not in running:
                continue
            proc, (name, own, files) = running.pop(pid)
            proc.returncode = os.waitstatus_to_exitcode(status) \
                if hasattr(os, "waitstatus_to_exitcode") else status
            for fh, dest in zip(files, (sys.stdout, sys.stderr)):
                relay(fh, dest)
                fh.close()
            try:
                with open(os.path.join(own, "part.json")) as fh:
                    part = json.load(fh)
                sums.add(part)
                if part["loaded"] != loaded[name]:
                    lost = "%s: %d tests in its process, %d as this run loaded it" % (
                        name, part["loaded"], loaded[name])
                    sys.stderr.write("ERROR: %s\n" % lost)
                    sys.stderr.flush()
                    sums.errors.append((Named(lost), ""))
                if proc.returncode != 0:
                    # the serial run exits with this code; never green on several (R9)
                    lost = "%s: its process ended %s" % (name, proc.returncode)
                    sys.stderr.write("ERROR: %s\n" % lost)
                    sys.stderr.flush()
                    sums.errors.append((Named(lost), ""))
            except (OSError, ValueError):
                lost = "%s: its process ended %s without a result" % (name, proc.returncode)
                sys.stderr.write("ERROR: %s\n" % lost)
                sys.stderr.flush()
                sums.errors.append((Named(lost), ""))
            shutil.rmtree(own, True)
    finally:
        shutil.rmtree(top, True)
    return sums


class Summed(unittest.TextTestResult):
    """The summed lists, for the runner's closing lines; each process printed its own
    errors, so only the blank line before them is left."""

    def printErrors(self):
        if self.dots or self.showAll:
            self.stream.writeln()
            self.stream.flush()


def summary(result, taken):
    """TextTestRunner's closing lines for the summed result, as this interpreter's own
    runner writes them (`NO TESTS RAN` or `OK` for no test), with the run's time."""
    stream = io.StringIO()
    runner = unittest.TextTestRunner(stream=stream, verbosity=1)

    def summed(*args, **kwargs):
        made = Summed(*args, **kwargs)
        for name in ("testsRun", "skipped", "failures", "errors", "expectedFailures",
                     "unexpectedSuccesses"):
            setattr(made, name, getattr(result, name))
        return made

    runner.resultclass = summed
    runner.run(lambda _result: None)
    text = re.sub(r"(?m)^(Ran \d+ tests? in )\d+\.\d+s$",
                  lambda m: "%s%.3fs" % (m.group(1), taken), stream.getvalue(), 1)
    sys.stderr.write(text)
    sys.stderr.flush()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="run")
    parser.add_argument("--skips-allow", dest="skips_allow", default=SKIPS_ALLOW)
    parser.add_argument("--jobs", type=int, default=None)
    parser.add_argument("--worker", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--found", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--outcomes", default=None, help=argparse.SUPPRESS)
    parser.add_argument("modules", nargs="*")
    args = parser.parse_args(argv)
    # module names resolve from `.`, as discovery's top level does
    sys.path.insert(0, os.getcwd())
    if args.worker:
        signal.pthread_sigmask(signal.SIG_UNBLOCK, STOPS)  # blocked as parallel() started it
        return worker(args.worker, args.modules[0], args.found)
    jobs = args.jobs
    if jobs is None:
        try:
            jobs = int(os.environ.get(JOBS_ENV) or 1)
        except ValueError:
            jobs = 1
    loader = Grouping()
    if args.modules:
        suite = loader.loadTestsFromNames(args.modules)
    else:
        suite = loader.discover("tests", pattern=PATTERN, top_level_dir=".")
    planned = plan(suite, args.modules) if jobs > 1 and whole_modules(args.modules) else None
    if planned is not None:
        start = time.perf_counter()
        result = parallel(planned[0], planned[1], jobs, not args.modules)
        summary(result, time.perf_counter() - start)
        if args.outcomes:
            with open(args.outcomes, "w") as fh:
                for tid, word in sorted(result.outcomes):
                    fh.write("%s\t%s\n" % (tid, word))
    else:
        result = unittest.TextTestRunner(verbosity=1).run(suite)
    sys.stderr.flush()
    try:
        pinned = read_allow(args.skips_allow)
    except AllowError as exc:
        print("skips: %s" % exc)
        return 1
    # pyflakes absent is the gates' skip, never the suite's
    pinned.pop(PYFLAKES_ABSENT, None)
    counted = {}
    for _test, reason in result.skipped:
        counted[reason] = counted.get(reason, 0) + 1
    misses = []
    for reason in sorted(set(counted) | set(pinned)):
        n, m = counted.get(reason, 0), pinned.get(reason, 0)
        if n > m or (n < m and not args.modules):
            misses.append("skips: %s counted %d, pinned %d" % (reason, n, m))
    for test, _trace in result.expectedFailures:
        misses.append("expected: %s is an expected failure" % test.id())
    for test in result.unexpectedSuccesses:
        misses.append("expected: %s is an unexpected success" % test.id())
    for line in misses:
        print(line)
    if not misses:
        print("skips: %d allowed" % len(result.skipped))
    return 0 if result.wasSuccessful() and not misses else 1


if __name__ == "__main__":
    sys.exit(main())
