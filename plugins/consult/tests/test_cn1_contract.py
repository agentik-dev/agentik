"""The contract of plugin/lib/consult/inprocess.py (row cn1-consult-inprocess-m2 R13): each script
checker keeps and alters no process-wide state between calls. One test walks the table's in-process
checkers, the shipped copies, and compares what the process holds before the load, after it and after
each call; the others plant one breach at a time in a copy of each checker, and the same walk names it.
"""

import atexit
import gc
import locale
import logging
import os
import shutil
import signal
import sys
import tempfile
import threading
import unittest
import warnings
from unittest import mock

from tests.test_c1_check import ADDRESS, CLEAN, HANDOFF, LIB, Base
from consult import check, discover, inprocess, table  # noqa: E402

CHECKERS = os.path.join(LIB, "consult", "checkers")
# each in-process checker of the table: its script, the function its call enters, arguments with
# no verdict, and the files that give it a finding
WALKED = {
    "recordlint": ("recordlint", "check", ["OTHER.md"],
                   {"HANDOFF.md": HANDOFF + "| 1 | again | S9 | widgets | here | open |\n"}),
    "doclint": ("doclint", "lint", ["--repo", "nowhere"],
                {"history/sittings/2026-01-01-1.md": "# no\n"}),
    "description-bytes": ("plugin-description-bytes", "main", ["nowhere"],
                          {"plugin/commands/paint.md": "---\nallowed-tools: Bash\n---\n"}),
    "readme-top": ("readme-top", "check", ["ABSENT.md"], {"README.md": "# widgets\n"}),
    "hygiene": ("hygiene", "main", ["--bogus"], {"notes.txt": "the host is %s\n" % ADDRESS}),
}
# what a checker's own module may keep: a memo whose key alone gives its value. hygiene's holds
# each scanned folder's path below its work tree's top, which is "" for a top
MEMOS = {"hygiene": "_PREFIX"}


def held(value):
    """`value` by its identity, and by its content where it has one that can change in place."""
    if isinstance(value, type):
        return id(value), repr(sorted(vars(value).items()))
    if hasattr(value, "__defaults__"):
        return id(value), repr((value.__defaults__, value.__kwdefaults__, vars(value)))
    if isinstance(value, (dict, list, set, bytearray)):
        return id(value), repr(value)
    return id(value)


def logger_state(log):
    return (log.level, log.disabled, log.propagate, [id(h) for h in log.handlers],
            [id(f) for f in log.filters])


def process_state():
    """What the process holds that a call could leave changed, by a name a failure shows."""
    gc.collect()
    out = {"sys." + n: id(getattr(sys, n)) for n in
           ("stdin", "stdout", "stderr", "excepthook", "displayhook")}
    for name in ("STDOUT", "STDERR"):
        # no name and no tuple here holds the stream itself: it would be one more holder of it
        out[name.lower() + " attributes"] = {
            k: id(v) for k, v in vars(getattr(inprocess, name)).items() if k != "target"}
        out[name.lower() + " kept"] = sorted(
            (type(r).__name__, id(r)) for r in gc.get_referrers(getattr(inprocess, name)))
    out["stream class"] = held(inprocess.Forward)
    out["logging"] = {n: logger_state(log) for n, log in logging.root.manager.loggerDict.items()
                      if isinstance(log, logging.Logger)}
    out["logging"][""] = logger_state(logging.root), logging.root.manager.disable
    mask = os.umask(0o077)
    os.umask(mask)
    out["umask"] = mask
    out["signals"] = {n: signal.getsignal(n) for n in signal.valid_signals()}
    out["folder"], out["environment"] = os.getcwd(), dict(os.environ)
    out["path"], out["warnings"] = list(sys.path), list(warnings.filters)
    out["locale"], out["recursion"] = locale.setlocale(locale.LC_ALL), sys.getrecursionlimit()
    out["threads"] = sorted(t.ident for t in threading.enumerate())
    out["exits"], out["trace"] = atexit._ncallbacks(), (sys.gettrace(), sys.getprofile())
    return out


class Walk(Base):
    def setUp(self):
        super(Walk, self).setUp()
        self.changed = []

    def committed(self, name, more):
        top = self.repo(name, files=dict(CLEAN, **more))
        self.git(top, "add", ".")
        self.git(top, "commit", "-q", "-m", "one")
        return top

    def compare(self, when, before, after):
        self.changed += ["%s: %s" % (when, k) for k in sorted(set(before) | set(after))
                         if before.get(k) != after.get(k)]

    def walk(self, checker_id, tops, usage=None):
        """Load the checker afresh and call it once a repository of `tops`, then once with `usage`
        in the first; the rows' statuses, a call each. `self.changed` names what the load or a call
        left changed in the process, and what a call left changed in the checker's own module."""
        checker = [c for c in table.TABLE if c.id == checker_id][0]
        script = WALKED[checker_id][0]
        real, seen = inprocess.load, []

        def load(name):
            mod = real(name)
            if not seen and (sys.stdout, sys.stderr) != (inprocess.STDOUT, inprocess.STDERR):
                self.changed.append("load: a stream put in place")
            seen.append(mod)
            return mod

        def module():
            return {"module " + k: held(v) for k, v in vars(seen[0]).items()
                    if k not in ("__builtins__", MEMOS.get(checker_id))}

        calls = []
        for top in tops:
            repo = discover.Repo(top, self.env)
            calls += [(repo, run) for run in checker.runs(repo)]
        self.assertEqual(len(calls), len(tops))
        if usage is not None:
            calls.append((calls[0][0], table.Run(checker_id, [script] + usage, ".", [],
                                                 script=script)))
        statuses = []
        with mock.patch.dict(inprocess.LOADED, clear=True), \
                mock.patch.object(inprocess, "load", load):
            before = process_state()
            with inprocess.as_child(check.child_env(self.env), tops[0]):
                load(script)
            after, own = process_state(), module()
            self.compare("load", before, after)
            for number, (repo, run) in enumerate(calls, 1):
                rows, _ = check.one_run(repo, checker, run, self.env, {})
                statuses.append(sorted(set(r["status"] for r in rows)))
                when, before, was = "call %d" % number, after, own
                after, own = process_state(), module()
                self.compare(when, before, after)
                self.compare(when, was, own)
            self.assertTrue(all(mod is seen[0] for mod in seen))
            memo = MEMOS.get(checker_id)
            self.memo = dict(getattr(seen[0], memo)) if memo else {}
        return statuses


class Shipped(Walk):
    def test_contract_each_shipped_checker_keeps_and_alters_nothing_between_calls(self):
        self.assertEqual(sorted(c.id for c in table.TABLE if c.call), sorted(WALKED),
                         "each checker run in process is walked here")
        self.assertEqual(sorted(os.listdir(CHECKERS)), sorted(w[0] for w in WALKED.values()))
        clean = self.committed("clean", {})
        for checker_id, (_, _, usage, files) in WALKED.items():
            with self.subTest(checker=checker_id):
                self.changed = []
                finding = self.committed(checker_id, files)
                got = self.walk(checker_id, [clean, finding, clean], usage)
                self.assertEqual(got, [["ok"], ["fail"], ["ok"], ["unknown"]])
                self.assertEqual(self.changed, [])
                self.assertEqual(self.memo, {clean: "", finding: ""} if checker_id in MEMOS else {})


class Planted(Walk):
    """The walk sees each breach, in every checker: the control of the test above."""

    CALL = ("\nimport sys as _sys, logging as _logging\n_own = %s\n_kept = []\n\n\n"
            "def %s(*args):\n    %s\n    return _own(*args)\n")

    def breach(self, text, *named):
        """`text` planted in a copy of each checker, at its load where it starts with a newline
        and else first in the function its call enters: a walk of two calls names `named`."""
        top = self.committed("clean", {})
        for checker_id, (script, function, _, _) in WALKED.items():
            with self.subTest(checker=checker_id):
                self.changed = []
                where = os.path.join(tempfile.mkdtemp(dir=self.tmp), "checkers")
                shutil.copytree(CHECKERS, where)
                with open(os.path.join(where, script), "a", encoding="utf-8") as fh:
                    fh.write(text if text.startswith("\n")
                             else self.CALL % (function, function, text))
                with mock.patch.object(inprocess, "CHECKERS", where):
                    self.walk(checker_id, [top, top])
                for name in named:
                    self.assertIn(name, self.changed)

    def test_contract_a_stream_kept_from_the_load_is_named(self):
        self.breach("\nimport sys as _sys\n\n\ndef _say(text, to=_sys.stdout):\n    to.write(text)\n",
                    "load: stdout kept")

    def test_contract_a_stream_method_kept_from_the_load_is_named(self):
        self.breach("\nimport sys as _sys\n_say = _sys.stderr.write\n", "load: stderr kept")

    def test_contract_a_stream_the_load_puts_in_place_is_named(self):
        self.breach("\nimport io as _io, sys as _sys\n_sys.stderr = _io.StringIO()\n",
                    "load: a stream put in place")

    def test_contract_a_stream_kept_from_a_call_is_named(self):
        self.breach("_kept.append(_sys.stderr)", "call 1: stderr kept", "call 2: module _kept")

    def test_contract_a_handler_added_in_a_call_is_named(self):
        """Review 4's F1 (a): a handler more on a module's logger a call."""
        name = "consult-planted"
        log = logging.getLogger(name)
        self.addCleanup(logging.root.manager.loggerDict.pop, name)
        self.addCleanup(log.handlers.clear)
        self.breach("_logging.getLogger('%s').addHandler(_logging.StreamHandler())" % name,
                    "call 1: logging", "call 1: stderr kept", "call 2: logging")

    def test_contract_an_assignment_to_a_streams_attribute_is_named(self):
        """Review 4's F1 (b): a `write` put in the place of the stream's own."""
        def restore():
            for stream in (inprocess.STDOUT, inprocess.STDERR):
                vars(stream).pop("write", None)

        self.addCleanup(restore)
        self.breach("_w = _sys.stdout.write; _sys.stdout.write = lambda text: _w(text)",
                    "call 1: stdout attributes", "call 2: stdout attributes")

    def test_contract_a_setting_of_the_process_is_named(self):
        limit = sys.getrecursionlimit()
        self.addCleanup(sys.setrecursionlimit, limit)
        self.breach("_sys.setrecursionlimit(_sys.getrecursionlimit() + 1)",
                    "call 1: recursion", "call 2: recursion")


if __name__ == "__main__":
    unittest.main()
