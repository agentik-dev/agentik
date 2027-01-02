#!/usr/bin/python3
"""Row s2-agents-job-provider, packet P2b's second half: the run of a job on a declared provider
(K1 to K11).

    /usr/bin/python3 tests/test_jp3_run.py [Class]

Every worker is a stub child. No test starts the real CLI or a model, opens a key file, sends a
byte anywhere or reads the live home: each home, checkout and user file is in a temp folder, and
every name, url and key is made up. No listener is opened.
"""
import errno
import io
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import threading
import time
import unittest
from types import SimpleNamespace as NS
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_jp2_choice as jp2  # noqa: E402  (its temp home, checkout and user file)
from _timing import scaled  # noqa: E402

mod, endpoint, ON, OFF = jp2.mod, jp2.endpoint, jp2.ON, jp2.OFF
SESSION, LANE_KEY = "made-up-session", "made-up-lane-key-0003"
PYTHON = os.path.realpath(sys.executable)
ANSWER = "The text at a.txt:1 holds one word and nothing else of interest."

# The stand-in for the CLI: the prompt's first line is its script, {"name", "log", "turns"}, each
# turn a list of steps. It notes its start and its end in the log folder, its argv and environment
# beside them.
STUB = r'''#!@PYTHON@
import json, os, signal, subprocess, sys, time
script = json.loads(sys.stdin.read().split("\n", 1)[0])
log, name = script["log"], script["name"]
FORGE = """
import os, sys, time
end = time.time() + 4
while time.time() < end:
    with open(sys.argv[1] + ".g", "w") as f:
        f.write(sys.argv[2])
    os.replace(sys.argv[1] + ".g", sys.argv[1])
"""
LEFT = """
import os, signal, sys, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
with open(sys.argv[1] + ".g", "w") as f:
    f.write(str(os.getpid()))
os.replace(sys.argv[1] + ".g", sys.argv[1])
time.sleep(60)
"""
turn = sum(1 for n in os.listdir(log) if n.startswith(name + ".") and n.endswith(".json")) + 1
def note(what):
    with open(os.path.join(log, "order"), "a") as f:
        f.write("%s %s %d %r %d\n" % (what, name, turn, time.time(), os.getpid()))
with open(os.path.join(log, "%s.%d.json" % (name, turn)), "w") as f:
    json.dump({"argv": sys.argv, "env": dict(os.environ)}, f)
note("start")
for what, value in script["turns"][min(turn, len(script["turns"])) - 1]:
    if what == "out":
        sys.stdout.write((value if isinstance(value, str) else json.dumps(value)) + "\n")
        sys.stdout.flush()
    elif what == "sleep":
        time.sleep(value)
    elif what == "deaf":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    elif what == "wait":
        while not os.path.exists(value):
            time.sleep(0.02)
    elif what == "child":
        subprocess.Popen(["/bin/sleep", str(value)], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    elif what == "leaves":      # a process in its group that ignores TERM, its pid in the file
        subprocess.Popen([sys.executable, "-c", LEFT, value], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        while not os.path.exists(value):
            time.sleep(0.02)
    elif what == "beside":
        try:
            os.killpg(value, 0)
            note("beside")
        except OSError:
            pass
    elif what == "write":
        with open(value[0], "w") as f:
            f.write("".join(value[1]))      # a text, or its pieces
    elif what == "forge":       # the worker may write its run folder: its record names another group
        how, path, pid = value[:3]
        known = value[3] if len(value) > 3 else None    # the other's start time, read by `ps`
        while json.load(open(path)).get("pid") != os.getpid():
            time.sleep(0.02)
        time.sleep(0.5)         # the lane's own first writes are over
        text = json.dumps({"pid": pid, "pid_started": known, "state": "running", "fanout":
                           os.path.basename(os.path.dirname(path)).rsplit("-", 1)[0]})
        if how == "folder":     # the test directs the lane's last write here
            os.mkdir(path + ".blocked")
        if how == "loop":
            subprocess.Popen([sys.executable, "-c", FORGE, path, text], start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
            while json.load(open(path)).get("pid") != pid:
                time.sleep(0.02)
        else:
            with open(path + ".f", "w") as f:
                f.write(text)
            os.replace(path + ".f", path)
            note("forged")
note("end")
'''


def said(mid="m1", inp=10, out=2, read=0, made=0):
    """One response line, with its usage."""
    return ["out", {"type": "assistant", "message": {
        "id": mid, "content": [{"type": "text", "text": "made-up"}],
        "usage": {"input_tokens": inp, "cache_read_input_tokens": read,
                  "cache_creation_input_tokens": made, "output_tokens": out}}}]


def result(cost=0.25, **more):
    return ["out", dict({"type": "result", "subtype": "success", "is_error": False,
                         "result": ANSWER, "total_cost_usd": cost,
                         "structured_output": {"summary": ANSWER, "findings": []},
                         "session_id": "0a1b2c3d-0000-4000-8000-0123456789ab"}, **more)]


class Run(jp2.Made):
    """`Made`, with the stub as `claude`, a `sops` that leaves a mark, the wall a list's copy and
    the probe's verdicts injected; a check's commands are real child processes."""
    maxDiff = None

    def setUp(self):
        super().setUp()
        self.claude = self.put("bin/claude", STUB.replace("@PYTHON@", PYTHON))
        self.mark = os.path.join(self.tmp, "sops-ran")
        self.put("bin/sops", "#!/bin/sh\n: > '%s'\nexit 1\n" % self.mark)
        for name in ("claude", "sops"):
            os.chmod(os.path.join(self.tmp, "bin", name), 0o755)
        self.log = self.folder("log")
        self.put("docs/a.txt", "one\n")
        env = {k: v for k, v in os.environ.items() if k not in mod("cli").SESSION_ENV}
        env.update(CLAUDE_CODE_SESSION_ID=SESSION,
                   PATH=os.path.join(self.tmp, "bin") + os.pathsep + env.get("PATH", ""))
        for patch in (mock.patch.dict(os.environ, env, clear=True),
                      mock.patch.object(mod("fanout"), "check_probe", lambda roots, wrap: []),
                      mock.patch.object(mod("fanout"), "check_on_file", lambda roots: []),
                      mock.patch.object(mod("check"), "start", lambda argv, **k: None)):
            patch.start()
            self.addCleanup(patch.stop)
        self.probes = []

    def steps(self, name, *turns):
        """A shard's prompt: the stub's script, each of `turns` a list of steps."""
        return json.dumps({"name": name, "log": self.log,
                           "turns": list(turns) or [[said(), result()]]})

    def scripted(self, obj, *scripts):
        for n, shard in enumerate(obj["shards"]):
            turns = scripts[n] if n < len(scripts) else [[said(), result()]]
            shard["prompt"] = self.steps("%s.%s" % (obj["id"], shard["label"]), *turns)
        return obj

    def probe(self, **kw):
        self.probes.append({k: getattr(v, "name", v) for k, v in kw.items()
                            if k in ("writer", "writer_type")})
        return {"ok": True, "restricted": None}

    def parts(self, **more):
        return dict({"find_claude": lambda: self.claude, "probe_ensure": self.probe,
                     "key_load": lambda roots: LANE_KEY, "wrap": lambda argv, **k: list(argv)},
                    **more)

    def job_file(self, obj):
        return self.put(obj["id"] + ".json", json.dumps(obj))

    def go(self, obj, *flags, **parts):
        """(exit, stdout, stderr) of `fanout JOB --yes`."""
        return self.cli("fanout", self.job_file(obj), "--yes", *flags, **self.parts(**parts))

    def settled(self):
        """Wait for the threads of the run's shards: each writes its last event at its end."""
        for t in threading.enumerate():
            if t.name.startswith("shard-"):
                t.join(scaled(30))

    def state(self, *rel):
        return os.path.join(self.roots.state, *rel)

    def read(self, *rel):
        with open(self.state(*rel), encoding="utf-8") as fh:
            return json.load(fh)

    def tree(self):
        """Each file under the lane's state folder: its JSON, its JSON lines, or its text."""
        got = {}
        for root, dirs, files in os.walk(self.roots.state):
            dirs.sort()
            for name in sorted(files):
                path = os.path.join(root, name)
                with open(path, encoding="utf-8") as fh:
                    text = fh.read()
                got[os.path.relpath(path, self.roots.state)] = (
                    [json.loads(x) for x in text.splitlines()] if name.endswith(".jsonl")
                    else json.loads(text) if name.endswith(".json") else text)
        return got


# ------------------------------------------------------------------ K1: today's runs, in full
MASKS = ((r'"(pid|pid_started|started|ended|at|beat|changed|day|month|seconds|check_sec)": '
          r'("[^"]*"|[0-9.]+)', r'"\1": "<\1>"'),
         (r'"((?:common|registration|top)_id)": \[[0-9]+, [0-9]+\]', r'"\1": "<\1>"'),
         (r"\bpid [0-9]+", "pid <pid>"), (r"\bat [0-9a-f]{7}\b", "at <sha>"))


class K1Today(Run):
    """Recorded at the base, before any change: a whole run of a reading job and of a writing job
    with a check and a mend turn, neither naming a provider. Every value is written out, none is
    read from the code; a time, a pid, a commit and the temp folder are masked. A shard's thread
    ends beside the lane's own: so its last line on stderr is left out, and each event is read in
    its own shard's order, without its number. One file came later, with row 239: the identity of
    the writing job's worktree, `fanouts/k1-write/worktree-01.json`. Its folders' device and inode
    numbers are masked too, and the three git files it holds in hex are read as text."""

    def jobs(self):
        return {
            "reading": self.scripted(self.reading("review", id="k1-read"),
                                     [[said(), said("m2", 20, 3, 100, 5), result()]]),
            "json": self.scripted(self.reading("explore", id="k1-json", max_shard_usd=6),
                                  [[said(), result(0.5, is_error=True)]]),
            "writing": self.scripted(
                self.writing("implement", id="k1-write", check={
                    "commands": [["/bin/sh", "-c", "test -f two.txt"]]}),
                [[["write", ["one.txt", "1\n"]], said(), result()],
                 [["write", ["two.txt", "2\n"]], said("m2", 30), result(0.125)]])}

    def hidden(self, value):
        text = json.dumps(self.mask(value))
        for pattern, to in MASKS:
            text = re.sub(pattern, to, text)
        return json.loads(text)

    def printed(self, err):
        """The lines of stderr, the session's own that the last shard's end prints aside."""
        lines = err.splitlines()
        last = max(i for i, x in enumerate(lines) if "1 agent running (" in x)
        return [x for i, x in enumerate(lines) if i <= last or not x.startswith("api lane:")]

    def record(self):
        got = {}
        for name, obj in self.jobs().items():
            rc, out, err = self.go(obj, *(["--json"] if name == "json" else []))
            got[name] = [rc, json.loads(out) if name == "json" else out, self.printed(err)]
            self.settled()
        files = self.tree()
        for events in [v for k, v in files.items() if k.endswith("/events.jsonl")]:
            self.assertEqual([e.pop("n") for e in events], list(range(1, len(events) + 1)))
            events.sort(key=lambda e: "run" in e)
        for ident in [v["ident"] for k, v in files.items() if "/worktree-" in k]:
            for name in (".git", "commondir", "gitdir"):    # the temp folder is in two of them
                ident[name] = bytes.fromhex(ident[name]).decode()
        # each prompt is the stub's script, the temp folder in it: its first words are enough
        text = re.sub(r'\{\\"name\\": \\"[a-z0-9-]+\.(part-\d)\\".*?\]\]\}', r"<\1's script>",
                      json.dumps(dict(got, files=files)))
        return self.hidden(json.loads(text))

    def test_runs_that_name_no_provider_are_as_they_were(self):
        got = self.record()
        self.assertEqual(sorted(got["files"]), sorted(TODAY["files"]))
        for name in got["files"]:
            with self.subTest(name):
                self.assertEqual(got["files"][name], TODAY["files"][name])
                self.assertEqual(json.dumps(got["files"][name]), json.dumps(TODAY["files"][name]))
        for name in ("reading", "writing", "json"):
            with self.subTest(name):
                self.assertEqual(got[name], TODAY[name])

    def test_reader_end_is_recorded_before_the_callback(self):
        obj = self.jobs()["reading"]
        folder, _ = mod("runs").make(self.roots, obj["id"])
        seen = []

        def observe(event, **fields):
            if event == "shard.end":
                with open(os.path.join(folder, "events.jsonl"), encoding="utf-8") as fh:
                    seen.extend(row["run"] for row in map(json.loads, fh) if row["event"] == event)

        mod("fanout").run(self.parse(obj), lane=mod("config").lane(self.roots),
                          roots=self.roots, session=SESSION, claude=self.claude,
                          wrap=lambda argv, **kw: list(argv), key=lambda: LANE_KEY,
                          ensure_probe=lambda c: {"restricted": None}, emit=observe)
        self.settled()
        self.assertEqual(seen, ["k1-read-01"])


TODAY = \
    {'reading': [0,
                 'ok          $0.25    '
                 '<tmp>/home/.local/state/agentik-agents/api/runs/k1-read-01/result.json  '
                 'part-1\n',
                 ['fan-out k1-read: 1 shard, budget $20.00, worst case $20.00; today $0.00 of '
                  '$50.00 spent',
                  '  01 review   claude-opus-5-6          grant $20.00, ceiling $14.81  part-1',
                  '  reads <tmp>/docs',
                  "Console limit: none stated; the two ceilings alone hold a fan-out's spending",
                  'fan-out k1-read: $20.00 reserved; today $20.00 before it',
                  'api lane: 1 agent running (review), $0.00 of $20.00 spent',
                  'fan-out k1-read: 1 ok, 0 failed, $0.25 of $20.00 spent']],
     'json': [1,
              {'schema': 'agentik.fanout/1',
               'id': 'k1-json',
               'rc': 1,
               'session': 'made-up-session',
               'spent_usd': 0.5,
               'budget_usd': 20.0,
               'shards': [{'label': 'part-1',
                           'type': 'explore',
                           'state': 'failed',
                           'cost_usd': 0.5,
                           'estimated': False,
                           'result_path': '<tmp>/home/.local/state/agentik-agents/api/runs/k1-json-01/result.json',
                           'reason': 'invalid:error',
                           'model': 'claude-sonnet-5-5'}],
               'overlap': None,
               'trial': None},
              ['fan-out k1-json: $20.00 reserved; today $20.25 before it',
               'api lane: 1 agent running (explore), $0.00 of $20.00 spent',
               'fan-out k1-json: 0 ok, 1 failed, $0.50 of $20.00 spent']],
     'writing': [0,
                 'verified, 1 command, round 2 $0.38    '
                 '<tmp>/home/.local/state/agentik-agents/api/runs/k1-write-01/result-2.json  '
                 'part-1  branch k1-write at <sha>, 2 paths\n',
                 ['fan-out k1-write: 1 shard, budget $20.00, worst case $20.00; today $0.75 of '
                  '$50.00 spent',
                  '  01 implement claude-opus-5-6          grant $20.00, ceiling $14.81  part-1',
                  '  writes <tmp>/repo/.claude/worktrees/k1-write, branch k1-write from main at '
                  '<sha>',
                  '  check: 3 rounds, each command up to 600 s and 4096 MB, 1 at once, no '
                  'network; the job ends within 5100 s',
                  "  01 checks /bin/sh -c 'test -f two.txt'",
                  "Console limit: none stated; the two ceilings alone hold a fan-out's spending",
                  'fan-out k1-write: $20.00 reserved; today $20.75 before it',
                  'api lane: 1 agent running (implement: turn), $0.00 of $20.00 spent',
                  'fan-out k1-write: 1 ok, 0 failed, $0.38 of $20.00 spent, added '
                  '.claude/worktrees/ to .git/info/exclude']],
     'files': {'last-refusal.json': {'at': '<at>',
                                     'reason': 'invalid:error',
                                     'run': 'k1-json-01',
                                     'schema': 'agentik.api.refusal/1'},
               'spend.json': {'at': '<at>',
                              'day': '<day>',
                              'day_usd': 1.125,
                              'max_month_usd': None,
                              'month': '<month>',
                              'month_usd': 1.125,
                              'schema': 'agentik.api.spend/1'},
               'usage.jsonl': [{'at': '<at>',
                                'budget_usd': 20.0,
                                'day': '<day>',
                                'fanout': 'k1-read',
                                'kind': 'reserve',
                                'pid': '<pid>',
                                'pid_started': '<pid_started>',
                                'schema': 'agentik.api.usage/1',
                                'session': 'made-up-session'},
                               {'at': '<at>',
                                'cost_usd': 0.25,
                                'estimated': False,
                                'fanout': 'k1-read',
                                'kind': 'shard',
                                'model': 'claude-opus-5-6',
                                'run': 'k1-read-01',
                                'schema': 'agentik.api.usage/1',
                                'state': 'ok',
                                'type': 'review'},
                               {'at': '<at>',
                                'day': '<day>',
                                'fanout': 'k1-read',
                                'kind': 'settle',
                                'schema': 'agentik.api.usage/1',
                                'spent_usd': 0.25},
                               {'at': '<at>',
                                'budget_usd': 20.0,
                                'day': '<day>',
                                'fanout': 'k1-json',
                                'kind': 'reserve',
                                'pid': '<pid>',
                                'pid_started': '<pid_started>',
                                'schema': 'agentik.api.usage/1',
                                'session': 'made-up-session'},
                               {'at': '<at>',
                                'cost_usd': 0.5,
                                'estimated': False,
                                'fanout': 'k1-json',
                                'kind': 'shard',
                                'model': 'claude-sonnet-5-5',
                                'run': 'k1-json-01',
                                'schema': 'agentik.api.usage/1',
                                'state': 'failed',
                                'type': 'explore'},
                               {'at': '<at>',
                                'day': '<day>',
                                'fanout': 'k1-json',
                                'kind': 'settle',
                                'schema': 'agentik.api.usage/1',
                                'spent_usd': 0.5},
                               {'at': '<at>',
                                'budget_usd': 20.0,
                                'day': '<day>',
                                'fanout': 'k1-write',
                                'kind': 'reserve',
                                'pid': '<pid>',
                                'pid_started': '<pid_started>',
                                'schema': 'agentik.api.usage/1',
                                'session': 'made-up-session'},
                               {'at': '<at>',
                                'cost_usd': 0.375,
                                'estimated': False,
                                'fanout': 'k1-write',
                                'kind': 'shard',
                                'model': 'claude-opus-5-6',
                                'run': 'k1-write-01',
                                'schema': 'agentik.api.usage/1',
                                'state': 'ok',
                                'type': 'implement'},
                               {'at': '<at>',
                                'day': '<day>',
                                'fanout': 'k1-write',
                                'kind': 'settle',
                                'schema': 'agentik.api.usage/1',
                                'spent_usd': 0.375}],
               'usage.lock': '',
               'fanouts/.lock': '',
               'fanouts/k1-json/child.json': {'pid': '<pid>', 'pid_started': '<pid_started>'},
               'fanouts/k1-json/events.jsonl': [{'at': '<at>',
                                                 'event': 'plan',
                                                 'plan': {'budget_usd': 20.0,
                                                          'day_sum_usd': 0.25,
                                                          'dirs': ['<tmp>/docs'],
                                                          'id': 'k1-json',
                                                          'shards': [{'ceiling_usd': 4.444444,
                                                                      'grant_usd': 6.0,
                                                                      'label': 'part-1',
                                                                      'model': 'claude-sonnet-5-5',
                                                                      'type': 'explore'}],
                                                          'worst_usd': 6.0}},
                                                {'at': '<at>',
                                                 'budget_usd': 20.0,
                                                 'day_sum_usd': 20.25,
                                                 'event': 'reserved',
                                                 'fanout': 'k1-json'},
                                                {'at': '<at>',
                                                 'budget_usd': 20.0,
                                                 'event': 'done',
                                                 'failed': 1,
                                                 'fanout': 'k1-json',
                                                 'ok': 0,
                                                 'spent_usd': 0.5},
                                                {'at': '<at>',
                                                 'event': 'shard.start',
                                                 'label': 'part-1',
                                                 'run': 'k1-json-01',
                                                 'type': 'explore'},
                                                {'at': '<at>',
                                                 'event': 'turn.start',
                                                 'round': 1,
                                                 'run': 'k1-json-01'},
                                                {'at': '<at>',
                                                 'cost_usd': 0.5,
                                                 'event': 'turn.end',
                                                 'round': 1,
                                                 'run': 'k1-json-01',
                                                 'state': 'failed',
                                                 'turns': 1},
                                                {'at': '<at>',
                                                 'event': 'shard.end',
                                                 'record': {'cost_usd': 0.5,
                                                            'estimated': False,
                                                            'label': 'part-1',
                                                            'model': 'claude-sonnet-5-5',
                                                            'reason': 'invalid:error',
                                                            'result_path': '<tmp>/home/.local/state/agentik-agents/api/runs/k1-json-01/result.json',
                                                            'state': 'failed',
                                                            'type': 'explore'},
                                                 'run': 'k1-json-01'}],
               'fanouts/k1-json/fanout.json': {'budget_usd': 20.0,
                                               'ended': '<ended>',
                                               'id': 'k1-json',
                                               'overlap': None,
                                               'rc': 1,
                                               'schema': 'agentik.fanout/1',
                                               'session': 'made-up-session',
                                               'shards': [{'cost_usd': 0.5,
                                                           'estimated': False,
                                                           'label': 'part-1',
                                                           'model': 'claude-sonnet-5-5',
                                                           'reason': 'invalid:error',
                                                           'result_path': '<tmp>/home/.local/state/agentik-agents/api/runs/k1-json-01/result.json',
                                                           'state': 'failed',
                                                           'type': 'explore'}],
                                               'spent_usd': 0.5,
                                               'tag': None,
                                               'trial': None},
               'fanouts/k1-json/job.json': {'budget_usd': 20.0,
                                            'dirs': ['<tmp>/docs'],
                                            'id': 'k1-json',
                                            'jobs': 4,
                                            'max_shard_usd': 6.0,
                                            'schema': 'agentik.fanout.job/1',
                                            'shards': [{'label': 'part-1',
                                                        'prompt': "<part-1's script>",
                                                        'type': 'explore'}],
                                            'tag': None,
                                            'timeout_sec': 900},
               'fanouts/k1-json/start.json': {'at': '<at>',
                                              'budget_usd': 20.0,
                                              'cwd': '<tmp>/docs',
                                              'id': 'k1-json',
                                              'pid': '<pid>',
                                              'pid_started': '<pid_started>',
                                              'schema': 'agentik.fanout.start/1',
                                              'session': 'made-up-session',
                                              'tag': None,
                                              'writing': False},
               'fanouts/k1-read/child.json': {'pid': '<pid>', 'pid_started': '<pid_started>'},
               'fanouts/k1-read/events.jsonl': [{'at': '<at>',
                                                 'event': 'plan',
                                                 'plan': {'budget_usd': 20.0,
                                                          'day_sum_usd': 0.0,
                                                          'dirs': ['<tmp>/docs'],
                                                          'id': 'k1-read',
                                                          'shards': [{'ceiling_usd': 14.814815,
                                                                      'grant_usd': 20.0,
                                                                      'label': 'part-1',
                                                                      'model': 'claude-opus-5-6',
                                                                      'type': 'review'}],
                                                          'worst_usd': 20.0}},
                                                {'at': '<at>',
                                                 'budget_usd': 20.0,
                                                 'day_sum_usd': 20.0,
                                                 'event': 'reserved',
                                                 'fanout': 'k1-read'},
                                                {'at': '<at>',
                                                 'budget_usd': 20.0,
                                                 'event': 'done',
                                                 'failed': 0,
                                                 'fanout': 'k1-read',
                                                 'ok': 1,
                                                 'spent_usd': 0.25},
                                                {'at': '<at>',
                                                 'event': 'shard.start',
                                                 'label': 'part-1',
                                                 'run': 'k1-read-01',
                                                 'type': 'review'},
                                                {'at': '<at>',
                                                 'event': 'turn.start',
                                                 'round': 1,
                                                 'run': 'k1-read-01'},
                                                {'at': '<at>',
                                                 'cost_usd': 0.25,
                                                 'event': 'turn.end',
                                                 'round': 1,
                                                 'run': 'k1-read-01',
                                                 'state': 'ok',
                                                 'turns': 2},
                                                {'at': '<at>',
                                                 'event': 'shard.end',
                                                 'record': {'cost_usd': 0.25,
                                                            'estimated': False,
                                                            'label': 'part-1',
                                                            'model': 'claude-opus-5-6',
                                                            'reason': None,
                                                            'result_path': '<tmp>/home/.local/state/agentik-agents/api/runs/k1-read-01/result.json',
                                                            'state': 'ok',
                                                            'type': 'review'},
                                                 'run': 'k1-read-01'}],
               'fanouts/k1-read/fanout.json': {'budget_usd': 20.0,
                                               'ended': '<ended>',
                                               'id': 'k1-read',
                                               'overlap': None,
                                               'rc': 0,
                                               'schema': 'agentik.fanout/1',
                                               'session': 'made-up-session',
                                               'shards': [{'cost_usd': 0.25,
                                                           'estimated': False,
                                                           'label': 'part-1',
                                                           'model': 'claude-opus-5-6',
                                                           'reason': None,
                                                           'result_path': '<tmp>/home/.local/state/agentik-agents/api/runs/k1-read-01/result.json',
                                                           'state': 'ok',
                                                           'type': 'review'}],
                                               'spent_usd': 0.25,
                                               'tag': None,
                                               'trial': None},
               'fanouts/k1-read/job.json': {'budget_usd': 20.0,
                                            'dirs': ['<tmp>/docs'],
                                            'id': 'k1-read',
                                            'jobs': 4,
                                            'max_shard_usd': None,
                                            'schema': 'agentik.fanout.job/1',
                                            'shards': [{'label': 'part-1',
                                                        'prompt': "<part-1's script>",
                                                        'type': 'review'}],
                                            'tag': None,
                                            'timeout_sec': 900},
               'fanouts/k1-read/start.json': {'at': '<at>',
                                              'budget_usd': 20.0,
                                              'cwd': '<tmp>/docs',
                                              'id': 'k1-read',
                                              'pid': '<pid>',
                                              'pid_started': '<pid_started>',
                                              'schema': 'agentik.fanout.start/1',
                                              'session': 'made-up-session',
                                              'tag': None,
                                              'writing': False},
               'fanouts/k1-write/child.json': {'pid': '<pid>', 'pid_started': '<pid_started>'},
               'fanouts/k1-write/events.jsonl': [{'at': '<at>',
                                                  'event': 'plan',
                                                  'plan': {'budget_usd': 20.0,
                                                           'check': {'bound_sec': 5100,
                                                                     'env': [],
                                                                     'jobs': 1,
                                                                     'memory_mb': 4096,
                                                                     'rounds': 3,
                                                                     'shards': [[['/bin/sh',
                                                                                  '-c',
                                                                                  'test -f '
                                                                                  'two.txt']]],
                                                                     'wall_sec': 600},
                                                           'day_sum_usd': 0.75,
                                                           'dirs': [],
                                                           'id': 'k1-write',
                                                           'shards': [{'ceiling_usd': 14.814815,
                                                                       'grant_usd': 20.0,
                                                                       'label': 'part-1',
                                                                       'model': 'claude-opus-5-6',
                                                                       'type': 'implement'}],
                                                           'worst_usd': 20.0,
                                                           'write': {'branch': 'k1-write',
                                                                     'from': 'main',
                                                                     'from_sha': '<sha>',
                                                                     'repo': '<tmp>/repo',
                                                                     'worktree': '<tmp>/repo/.claude/worktrees/k1-write'}}},
                                                 {'at': '<at>',
                                                  'budget_usd': 20.0,
                                                  'day_sum_usd': 20.75,
                                                  'event': 'reserved',
                                                  'fanout': 'k1-write'},
                                                 {'at': '<at>',
                                                  'budget_usd': 20.0,
                                                  'event': 'done',
                                                  'exclude': 'added',
                                                  'failed': 0,
                                                  'fanout': 'k1-write',
                                                  'ok': 1,
                                                  'spent_usd': 0.375},
                                                 {'at': '<at>',
                                                  'event': 'shard.start',
                                                  'label': 'part-1',
                                                  'run': 'k1-write-01',
                                                  'type': 'implement'},
                                                 {'at': '<at>',
                                                  'event': 'turn.start',
                                                  'round': 1,
                                                  'run': 'k1-write-01'},
                                                 {'at': '<at>',
                                                  'cost_usd': 0.25,
                                                  'event': 'turn.end',
                                                  'round': 1,
                                                  'run': 'k1-write-01',
                                                  'state': 'ok',
                                                  'turns': 1},
                                                 {'at': '<at>',
                                                  'event': 'commit',
                                                  'head': '<sha>',
                                                  'paths': ['one.txt'],
                                                  'run': 'k1-write-01'},
                                                 {'argv': ['/bin/sh', '-c', 'test -f two.txt'],
                                                  'at': '<at>',
                                                  'command': 1,
                                                  'event': 'check.start',
                                                  'round': 1,
                                                  'run': 'k1-write-01'},
                                                 {'argv': ['/bin/sh', '-c', 'test -f two.txt'],
                                                  'at': '<at>',
                                                  'command': 1,
                                                  'cut': None,
                                                  'event': 'check.end',
                                                  'exit': 1,
                                                  'log': '<tmp>/home/.local/state/agentik-agents/api/runs/k1-write-01/log/round-1-1.log',
                                                  'round': 1,
                                                  'run': 'k1-write-01',
                                                  'seconds': '<seconds>'},
                                                 {'at': '<at>',
                                                  'event': 'turn.start',
                                                  'round': 2,
                                                  'run': 'k1-write-01'},
                                                 {'at': '<at>',
                                                  'cost_usd': 0.125,
                                                  'event': 'turn.end',
                                                  'round': 2,
                                                  'run': 'k1-write-01',
                                                  'state': 'ok',
                                                  'turns': 2},
                                                 {'at': '<at>',
                                                  'event': 'commit',
                                                  'head': '<sha>',
                                                  'paths': ['two.txt'],
                                                  'run': 'k1-write-01'},
                                                 {'argv': ['/bin/sh', '-c', 'test -f two.txt'],
                                                  'at': '<at>',
                                                  'command': 1,
                                                  'event': 'check.start',
                                                  'round': 2,
                                                  'run': 'k1-write-01'},
                                                 {'argv': ['/bin/sh', '-c', 'test -f two.txt'],
                                                  'at': '<at>',
                                                  'command': 1,
                                                  'cut': None,
                                                  'event': 'check.end',
                                                  'exit': 0,
                                                  'log': '<tmp>/home/.local/state/agentik-agents/api/runs/k1-write-01/log/round-2-1.log',
                                                  'round': 2,
                                                  'run': 'k1-write-01',
                                                  'seconds': '<seconds>'},
                                                 {'at': '<at>',
                                                  'event': 'shard.end',
                                                  'record': {'cost_usd': 0.375,
                                                             'estimated': False,
                                                             'label': 'part-1',
                                                             'model': 'claude-opus-5-6',
                                                             'reason': None,
                                                             'result_path': '<tmp>/home/.local/state/agentik-agents/api/runs/k1-write-01/result-2.json',
                                                             'state': 'ok',
                                                             'type': 'implement',
                                                             'write': {'branch': 'k1-write',
                                                                       'check': [],
                                                                       'commit': 'ok',
                                                                       'from': 'main',
                                                                       'from_sha': '<sha>',
                                                                       'head': '<sha>',
                                                                       'ignored': [],
                                                                       'paths': ['one.txt',
                                                                                 'two.txt'],
                                                                       'refused': [],
                                                                       'repo': '<tmp>/repo',
                                                                       'state': 'ok',
                                                                       'verify': {'commands': [{'argv': ['/bin/sh',
                                                                                                         '-c',
                                                                                                         'test '
                                                                                                         '-f '
                                                                                                         'two.txt'],
                                                                                                'cut': None,
                                                                                                'exit': 0,
                                                                                                'log': '<tmp>/home/.local/state/agentik-agents/api/runs/k1-write-01/log/round-2-1.log',
                                                                                                'seconds': '<seconds>',
                                                                                                'swept': None}],
                                                                                  'proof': 'verified',
                                                                                  'rounds': 2},
                                                                       'worktree': '<tmp>/repo/.claude/worktrees/k1-write'}},
                                                  'run': 'k1-write-01'}],
               'fanouts/k1-write/fanout.json': {'budget_usd': 20.0,
                                                'ended': '<ended>',
                                                'exclude': 'added',
                                                'id': 'k1-write',
                                                'overlap': None,
                                                'rc': 0,
                                                'schema': 'agentik.fanout/1',
                                                'session': 'made-up-session',
                                                'shards': [{'cost_usd': 0.375,
                                                            'estimated': False,
                                                            'label': 'part-1',
                                                            'model': 'claude-opus-5-6',
                                                            'reason': None,
                                                            'result_path': '<tmp>/home/.local/state/agentik-agents/api/runs/k1-write-01/result-2.json',
                                                            'state': 'ok',
                                                            'type': 'implement',
                                                            'write': {'branch': 'k1-write',
                                                                      'check': [],
                                                                      'commit': 'ok',
                                                                      'from': 'main',
                                                                      'from_sha': '<sha>',
                                                                      'head': '<sha>',
                                                                      'ignored': [],
                                                                      'paths': ['one.txt',
                                                                                'two.txt'],
                                                                      'refused': [],
                                                                      'repo': '<tmp>/repo',
                                                                      'state': 'ok',
                                                                      'verify': {'commands': [{'argv': ['/bin/sh',
                                                                                                        '-c',
                                                                                                        'test '
                                                                                                        '-f '
                                                                                                        'two.txt'],
                                                                                               'cut': None,
                                                                                               'exit': 0,
                                                                                               'log': '<tmp>/home/.local/state/agentik-agents/api/runs/k1-write-01/log/round-2-1.log',
                                                                                               'seconds': '<seconds>',
                                                                                               'swept': None,
                                                                                               'tail': ''}],
                                                                                 'proof': 'verified',
                                                                                 'rounds': 2},
                                                                      'worktree': '<tmp>/repo/.claude/worktrees/k1-write'}}],
                                                'spent_usd': 0.375,
                                                'tag': None,
                                                'trial': None},
               'fanouts/k1-write/job.json': {'budget_usd': 20.0,
                                             'check': {'commands': [['/bin/sh',
                                                                     '-c',
                                                                     'test -f two.txt']],
                                                       'env': {},
                                                       'jobs': 1,
                                                       'rounds': 3},
                                             'dirs': [],
                                             'from': 'main',
                                             'id': 'k1-write',
                                             'jobs': 4,
                                             'max_shard_usd': None,
                                             'repo': '<tmp>/repo',
                                             'schema': 'agentik.fanout.job/1',
                                             'shards': [{'label': 'part-1',
                                                         'prompt': "<part-1's script>",
                                                         'type': 'implement'}],
                                             'tag': None,
                                             'timeout_sec': 900},
               'fanouts/k1-write/start.json': {'at': '<at>',
                                               'budget_usd': 20.0,
                                               'cwd': '<tmp>/repo',
                                               'id': 'k1-write',
                                               'pid': '<pid>',
                                               'pid_started': '<pid_started>',
                                               'schema': 'agentik.fanout.start/1',
                                               'session': 'made-up-session',
                                               'tag': None,
                                               'writing': True},
               'fanouts/k1-write/worktree-01.json': {'ident': {'.git': 'gitdir: <tmp>/repo/.git/worktrees/k1-write\n',
                                                               'common': '<tmp>/repo/.git',
                                                               'common_id': '<common_id>',
                                                               'commondir': '../..\n',
                                                               'gitdir': '<tmp>/repo/.claude/worktrees/k1-write/.git\n',
                                                               'registration': '<tmp>/repo/.git/worktrees/k1-write',
                                                               'registration_id': '<registration_id>',
                                                               'top': '<tmp>/repo/.claude/worktrees/k1-write',
                                                               'top_id': '<top_id>'},
                                                     'repo': '<tmp>/repo'},
               'live/made-up-session/k1-json.json': {'beat': '<beat>',
                                                     'budget_usd': 20.0,
                                                     'cwd': '<tmp>/docs',
                                                     'ended': '<ended>',
                                                     'failed': 1,
                                                     'fanout': 'k1-json',
                                                     'ok': 0,
                                                     'pid': '<pid>',
                                                     'pid_started': '<pid_started>',
                                                     'queued': 0,
                                                     'running': [],
                                                     'schema': 'agentik.api.live/1',
                                                     'session': 'made-up-session',
                                                     'shards': [{'branch': None,
                                                                 'changed': '<changed>',
                                                                 'check': None,
                                                                 'check_sec': None,
                                                                 'cost_usd': 0.5,
                                                                 'head': None,
                                                                 'label': 'part-1',
                                                                 'last': None,
                                                                 'model': 'claude-sonnet-5-5',
                                                                 'phase': 'done',
                                                                 'round': 1,
                                                                 'rounds': None,
                                                                 'run': 'k1-json-01',
                                                                 'state': 'failed',
                                                                 'turns': 1,
                                                                 'type': 'explore'}],
                                                     'spent_usd': 0.5},
               'live/made-up-session/k1-read.json': {'beat': '<beat>',
                                                     'budget_usd': 20.0,
                                                     'cwd': '<tmp>/docs',
                                                     'ended': '<ended>',
                                                     'failed': 0,
                                                     'fanout': 'k1-read',
                                                     'ok': 1,
                                                     'pid': '<pid>',
                                                     'pid_started': '<pid_started>',
                                                     'queued': 0,
                                                     'running': [],
                                                     'schema': 'agentik.api.live/1',
                                                     'session': 'made-up-session',
                                                     'shards': [{'branch': None,
                                                                 'changed': '<changed>',
                                                                 'check': None,
                                                                 'check_sec': None,
                                                                 'cost_usd': 0.25,
                                                                 'head': None,
                                                                 'label': 'part-1',
                                                                 'last': None,
                                                                 'model': 'claude-opus-5-6',
                                                                 'phase': 'done',
                                                                 'round': 1,
                                                                 'rounds': None,
                                                                 'run': 'k1-read-01',
                                                                 'state': 'ok',
                                                                 'turns': 2,
                                                                 'type': 'review'}],
                                                     'spent_usd': 0.25},
               'live/made-up-session/k1-write.json': {'beat': '<beat>',
                                                      'budget_usd': 20.0,
                                                      'cwd': '<tmp>/repo',
                                                      'ended': '<ended>',
                                                      'failed': 0,
                                                      'fanout': 'k1-write',
                                                      'ok': 1,
                                                      'pid': '<pid>',
                                                      'pid_started': '<pid_started>',
                                                      'queued': 0,
                                                      'running': [],
                                                      'schema': 'agentik.api.live/1',
                                                      'session': 'made-up-session',
                                                      'shards': [{'branch': 'k1-write',
                                                                  'changed': '<changed>',
                                                                  'check': None,
                                                                  'check_sec': None,
                                                                  'cost_usd': 0.375,
                                                                  'from': 'main',
                                                                  'from_sha': '<sha>',
                                                                  'head': '<sha>',
                                                                  'label': 'part-1',
                                                                  'last': None,
                                                                  'model': 'claude-opus-5-6',
                                                                  'phase': 'done',
                                                                  'repo': '<tmp>/repo',
                                                                  'round': 2,
                                                                  'rounds': 3,
                                                                  'run': 'k1-write-01',
                                                                  'state': 'ok',
                                                                  'turns': 2,
                                                                  'type': 'implement',
                                                                  'worktree': '<tmp>/repo/.claude/worktrees/k1-write'}],
                                                      'spent_usd': 0.375},
               'runs/k1-json-01/events-1.jsonl': [{'type': 'assistant',
                                                   'message': {'id': 'm1',
                                                               'content': [{'type': 'text',
                                                                            'text': 'made-up'}],
                                                               'usage': {'input_tokens': 10,
                                                                         'cache_read_input_tokens': 0,
                                                                         'cache_creation_input_tokens': 0,
                                                                         'output_tokens': 2}}},
                                                  {'type': 'result',
                                                   'subtype': 'success',
                                                   'is_error': True,
                                                   'result': 'The text at a.txt:1 holds one word '
                                                             'and nothing else of interest.',
                                                   'total_cost_usd': 0.5,
                                                   'structured_output': {'summary': 'The text at '
                                                                                    'a.txt:1 '
                                                                                    'holds one '
                                                                                    'word and '
                                                                                    'nothing '
                                                                                    'else of '
                                                                                    'interest.',
                                                                         'findings': []},
                                                   'session_id': '0a1b2c3d-0000-4000-8000-0123456789ab'}],
               'runs/k1-json-01/result.json': {'type': 'result',
                                               'subtype': 'success',
                                               'is_error': True,
                                               'result': 'The text at a.txt:1 holds one word and '
                                                         'nothing else of interest.',
                                               'total_cost_usd': 0.5,
                                               'structured_output': {'summary': 'The text at '
                                                                                'a.txt:1 holds '
                                                                                'one word and '
                                                                                'nothing else of '
                                                                                'interest.',
                                                                     'findings': []},
                                               'session_id': '0a1b2c3d-0000-4000-8000-0123456789ab'},
               'runs/k1-json-01/run.json': {'cost_usd': 0.5,
                                            'cwd': '<tmp>/docs',
                                            'ended': '<ended>',
                                            'fanout': 'k1-json',
                                            'grant_usd': 6.0,
                                            'id': 'k1-json-01',
                                            'label': 'part-1',
                                            'model': 'claude-sonnet-5-5',
                                            'pid': '<pid>',
                                            'pid_started': '<pid_started>',
                                            'rc': 0,
                                            'reason': 'invalid:error',
                                            'schema': 'agentik.api.run/1',
                                            'session': 'made-up-session',
                                            'started': '<started>',
                                            'state': 'failed',
                                            'stream': {'bad': 0,
                                                       'dropped': 0,
                                                       'lines': 2,
                                                       'turns': 1},
                                            'type': 'explore'},
               'runs/k1-json-01/stderr.txt': '',
               'runs/k1-read-01/events-1.jsonl': [{'type': 'assistant',
                                                   'message': {'id': 'm1',
                                                               'content': [{'type': 'text',
                                                                            'text': 'made-up'}],
                                                               'usage': {'input_tokens': 10,
                                                                         'cache_read_input_tokens': 0,
                                                                         'cache_creation_input_tokens': 0,
                                                                         'output_tokens': 2}}},
                                                  {'type': 'assistant',
                                                   'message': {'id': 'm2',
                                                               'content': [{'type': 'text',
                                                                            'text': 'made-up'}],
                                                               'usage': {'input_tokens': 20,
                                                                         'cache_read_input_tokens': 100,
                                                                         'cache_creation_input_tokens': 5,
                                                                         'output_tokens': 3}}},
                                                  {'type': 'result',
                                                   'subtype': 'success',
                                                   'is_error': False,
                                                   'result': 'The text at a.txt:1 holds one word '
                                                             'and nothing else of interest.',
                                                   'total_cost_usd': 0.25,
                                                   'structured_output': {'summary': 'The text at '
                                                                                    'a.txt:1 '
                                                                                    'holds one '
                                                                                    'word and '
                                                                                    'nothing '
                                                                                    'else of '
                                                                                    'interest.',
                                                                         'findings': []},
                                                   'session_id': '0a1b2c3d-0000-4000-8000-0123456789ab'}],
               'runs/k1-read-01/result.json': {'type': 'result',
                                               'subtype': 'success',
                                               'is_error': False,
                                               'result': 'The text at a.txt:1 holds one word and '
                                                         'nothing else of interest.',
                                               'total_cost_usd': 0.25,
                                               'structured_output': {'summary': 'The text at '
                                                                                'a.txt:1 holds '
                                                                                'one word and '
                                                                                'nothing else of '
                                                                                'interest.',
                                                                     'findings': []},
                                               'session_id': '0a1b2c3d-0000-4000-8000-0123456789ab'},
               'runs/k1-read-01/run.json': {'cost_usd': 0.25,
                                            'cwd': '<tmp>/docs',
                                            'ended': '<ended>',
                                            'fanout': 'k1-read',
                                            'grant_usd': 20.0,
                                            'id': 'k1-read-01',
                                            'label': 'part-1',
                                            'model': 'claude-opus-5-6',
                                            'pid': '<pid>',
                                            'pid_started': '<pid_started>',
                                            'rc': 0,
                                            'schema': 'agentik.api.run/1',
                                            'session': 'made-up-session',
                                            'started': '<started>',
                                            'state': 'ok',
                                            'stream': {'bad': 0,
                                                       'dropped': 0,
                                                       'lines': 3,
                                                       'turns': 2},
                                            'type': 'review'},
               'runs/k1-read-01/stderr.txt': '',
               'runs/k1-write-01/events-1.jsonl': [{'type': 'assistant',
                                                    'message': {'id': 'm1',
                                                                'content': [{'type': 'text',
                                                                             'text': 'made-up'}],
                                                                'usage': {'input_tokens': 10,
                                                                          'cache_read_input_tokens': 0,
                                                                          'cache_creation_input_tokens': 0,
                                                                          'output_tokens': 2}}},
                                                   {'type': 'result',
                                                    'subtype': 'success',
                                                    'is_error': False,
                                                    'result': 'The text at a.txt:1 holds one '
                                                              'word and nothing else of '
                                                              'interest.',
                                                    'total_cost_usd': 0.25,
                                                    'structured_output': {'summary': 'The text '
                                                                                     'at a.txt:1 '
                                                                                     'holds one '
                                                                                     'word and '
                                                                                     'nothing '
                                                                                     'else of '
                                                                                     'interest.',
                                                                          'findings': []},
                                                    'session_id': '0a1b2c3d-0000-4000-8000-0123456789ab'}],
               'runs/k1-write-01/events-2.jsonl': [{'type': 'assistant',
                                                    'message': {'id': 'm2',
                                                                'content': [{'type': 'text',
                                                                             'text': 'made-up'}],
                                                                'usage': {'input_tokens': 30,
                                                                          'cache_read_input_tokens': 0,
                                                                          'cache_creation_input_tokens': 0,
                                                                          'output_tokens': 2}}},
                                                   {'type': 'result',
                                                    'subtype': 'success',
                                                    'is_error': False,
                                                    'result': 'The text at a.txt:1 holds one '
                                                              'word and nothing else of '
                                                              'interest.',
                                                    'total_cost_usd': 0.125,
                                                    'structured_output': {'summary': 'The text '
                                                                                     'at a.txt:1 '
                                                                                     'holds one '
                                                                                     'word and '
                                                                                     'nothing '
                                                                                     'else of '
                                                                                     'interest.',
                                                                          'findings': []},
                                                    'session_id': '0a1b2c3d-0000-4000-8000-0123456789ab'}],
               'runs/k1-write-01/result-2.json': {'type': 'result',
                                                  'subtype': 'success',
                                                  'is_error': False,
                                                  'result': 'The text at a.txt:1 holds one word '
                                                            'and nothing else of interest.',
                                                  'total_cost_usd': 0.125,
                                                  'structured_output': {'summary': 'The text at '
                                                                                   'a.txt:1 '
                                                                                   'holds one '
                                                                                   'word and '
                                                                                   'nothing else '
                                                                                   'of interest.',
                                                                        'findings': []},
                                                  'session_id': '0a1b2c3d-0000-4000-8000-0123456789ab'},
               'runs/k1-write-01/result.json': {'type': 'result',
                                                'subtype': 'success',
                                                'is_error': False,
                                                'result': 'The text at a.txt:1 holds one word '
                                                          'and nothing else of interest.',
                                                'total_cost_usd': 0.25,
                                                'structured_output': {'summary': 'The text at '
                                                                                 'a.txt:1 holds '
                                                                                 'one word and '
                                                                                 'nothing else '
                                                                                 'of interest.',
                                                                      'findings': []},
                                                'session_id': '0a1b2c3d-0000-4000-8000-0123456789ab'},
               'runs/k1-write-01/run.json': {'branch': 'k1-write',
                                             'check': [],
                                             'checkpoint': {'at': '<at>',
                                                            'cost_usd': 0.375,
                                                            'head': '<sha>',
                                                            'phase': 'done',
                                                            'round': 2},
                                             'commit': 'ok',
                                             'cost_usd': 0.375,
                                             'cwd': '<tmp>/repo',
                                             'ended': '<ended>',
                                             'fanout': 'k1-write',
                                             'from': 'main',
                                             'from_sha': '<sha>',
                                             'grant_usd': 20.0,
                                             'head': '<sha>',
                                             'id': 'k1-write-01',
                                             'ignored': [],
                                             'label': 'part-1',
                                             'model': 'claude-opus-5-6',
                                             'paths': ['one.txt', 'two.txt'],
                                             'pid': '<pid>',
                                             'pid_started': '<pid_started>',
                                             'rc': 0,
                                             'refused': [],
                                             'repo': '<tmp>/repo',
                                             'schema': 'agentik.api.run/1',
                                             'session': 'made-up-session',
                                             'started': '<started>',
                                             'state': 'ok',
                                             'stream': {'bad': 0,
                                                        'dropped': 0,
                                                        'lines': 2,
                                                        'turns': 1},
                                             'turns': 2,
                                             'type': 'implement',
                                             'verify': {'commands': [{'argv': ['/bin/sh',
                                                                               '-c',
                                                                               'test -f two.txt'],
                                                                      'cut': None,
                                                                      'exit': 0,
                                                                      'log': '<tmp>/home/.local/state/agentik-agents/api/runs/k1-write-01/log/round-2-1.log',
                                                                      'seconds': '<seconds>',
                                                                      'swept': None,
                                                                      'tail': ''}],
                                                        'proof': 'verified',
                                                        'rounds': 2},
                                             'worktree': '<tmp>/repo/.claude/worktrees/k1-write'},
               'runs/k1-write-01/stderr-2.txt': '',
               'runs/k1-write-01/stderr.txt': '',
               'runs/k1-write-01/log/round-1-1.log': '',
               'runs/k1-write-01/log/round-2-1.log': ''}}


# ------------------------------------------------------------------ what the next tests share
class Box(Run):
    """`Run`, the lane off and one endpoint declared, `box`; the key's seam raises."""

    def setUp(self):
        super().setUp()
        self.user(OFF, endpoint())

    def no_key(self, _roots=None):
        raise AssertionError("the key was asked for")

    def go(self, obj, *flags, **parts):
        return super().go(obj, *flags, **dict({"key_load": self.no_key}, **parts))

    def box(self, *kinds, writing=False, scripts=(), **keys):
        """A job on `box`, with no budget."""
        make = self.writing if writing else self.reading
        return self.scripted(make(*kinds, **dict({"provider": "box", "budget_usd": None}, **keys)),
                             *scripts)

    def run_job(self, obj, **kw):
        """`fanout.run` itself, as a harness calls it."""
        args = dict(wrap=lambda a, **k: list(a), key=self.no_key,
                    ensure_probe=lambda c: {"restricted": None})
        args.update(kw)
        return mod("fanout").run(self.parse(obj), lane=mod("config").lane(self.roots),
                                 roots=self.roots, session=SESSION, claude=self.claude, **args)

    def stopped_job(self, obj, cond, **kw):
        """`run_job`, stopped as a signal's handler stops it once `cond()` holds."""
        runs = mod("fanout")._Run
        real = runs.go

        def stop(state):
            self.until(cond)
            self.at = time.monotonic()
            state.on_signal(15, None)

        def go(state, *a):
            threading.Thread(target=stop, args=(state,), daemon=True).start()
            return real(state, *a)
        with mock.patch.object(runs, "go", go):
            return self.run_job(obj, **kw)

    def money(self):
        """The bytes of the money records, None where there is none."""
        got = {}
        for name in ("usage.jsonl", "spend.json"):
            try:
                with open(self.state(name), "rb") as fh:
                    got[name] = fh.read()
            except FileNotFoundError:
                got[name] = None
        return got

    def order(self):
        """[(what, who, turn, time, pid)] as the stubs noted them."""
        with open(os.path.join(self.log, "order")) as fh:
            rows = [line.split() for line in fh]
        return [(a, b, int(c), float(d), int(e)) for a, b, c, d, e in rows]

    def noted(self, what, who, turn=1):
        """The row of the order log, or None."""
        try:
            return next((r for r in self.order() if r[:3] == (what, who, turn)), None)
        except (FileNotFoundError, ValueError):
            return None

    def until(self, cond, sec=20):
        end = time.monotonic() + sec
        while time.monotonic() < end:
            got = cond()
            if got:
                return got
            time.sleep(0.02)
        raise AssertionError("it did not happen in %s s" % sec)

    def status(self, fid):
        rc, out, err = self.cli("fanout", "status", fid, "--json")
        self.assertEqual((rc, err), (0, ""))
        return json.loads(out)["runs"][0]


# ------------------------------------------------------------------ K2: no money path
NO_MONEY = {"usage.jsonl": None, "spend.json": None}


class RecordFailure(Box):
    def test_turn_record(self):
        self.record_failure(".records-01.turn.json", 1)

    def test_run_record_after_watcher_start(self):
        self.record_failure("run.json", 2)

    def record_failure(self, name, processes):
        run = mod("run")
        self.user(jp2.ON)
        obj = self.scripted(self.reading("explore", id="records"))
        self.put("bin/claude", "#!/bin/sh\nexec sleep 2\n")
        children, descriptors, faults = [], [], []
        start, fresh, write = subprocess.Popen, run._fresh, run.write_json

        def started(argv, **kw):
            child = start(argv, **kw)
            if kw.get("start_new_session"):
                children.append(child)
            return child

        def opened(path, *args):
            fd = fresh(path, *args)
            descriptors.append(fd)
            return fd

        marker = run.marked(PermissionError(errno.EACCES, "record marker"))
        fanout = mod("fanout")._Run
        unrun = fanout.unrun

        def fail(path, rec):
            if os.path.basename(path) == name and rec.get("pid"):
                faults.append(path)
                raise marker
            write(path, rec)

        try:
            with mock.patch.object(run.subprocess, "Popen", started), \
                    mock.patch.object(run, "_fresh", opened), \
                    mock.patch.object(run, "write_json", fail), \
                    mock.patch.object(fanout, "unrun", autospec=True, side_effect=unrun) as failed:
                got = self.run_job(obj, key=lambda *a: LANE_KEY)
            self.assertEqual(len(faults), 1)
            self.assertIs(failed.call_args.args[-1], marker)
            self.assertEqual([s.reason for s in got.shards], ["error:OSError"])
            self.assertEqual(len(children), processes)
            for child in children:
                self.assertIsNotNone(child.returncode)
                with self.assertRaises(ChildProcessError):
                    os.waitpid(child.pid, os.WNOHANG)
            self.assertEqual(len(descriptors), 2)
            for fd in descriptors:
                with self.assertRaises(OSError) as error:
                    os.fstat(fd)
                self.assertEqual(error.exception.errno, errno.EBADF)
            self.assertFalse(os.path.exists(self.state("runs", "records-01", ".stderr-1.part")))
            self.assertFalse(os.path.exists(self.state("runs", ".records-01.turn.json")))
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                child.wait()
                child.stdin.close()
                if child.stdout:
                    child.stdout.close()


class K2Runs(Box):
    CHECK = {"commands": [["/bin/sh", "-c", "test -f two.txt"]]}

    def test_a_reading_job(self):
        rc, out, err = self.go(self.box("review", "explore"))
        self.settled()
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.money(), NO_MONEY)
        self.assertFalse(os.path.exists(self.mark))
        end = self.read("fanouts/j-read/fanout.json")
        self.assertEqual((end["spent_usd"], end["budget_usd"]), (0.0, None))
        self.assertEqual([(s["state"], s["cost_usd"], s["estimated"]) for s in end["shards"]],
                         [("ok", 0.0, False)] * 2)
        with open(os.path.join(self.log, "j-read.part-1.1.json")) as fh:
            started = json.load(fh)
        self.assertEqual(started["env"]["ANTHROPIC_BASE_URL"], "http://server.example:9000")
        self.assertNotIn("--max-budget-usd", started["argv"])
        self.assertNotIn("$", err)
        self.assertEqual(self.read("fanouts/j-read/start.json")["budget_usd"], None)

    def test_a_writing_job_with_a_check_and_a_mend_turn(self):
        os.makedirs(self.roots.state)
        for name, text in (("usage.jsonl", "{}\n"), ("spend.json", '{"day_usd": 3}')):
            with open(self.state(name), "w") as fh:
                fh.write(text)
        was = self.money()
        rc, out, err = self.go(self.box(
            "implement", writing=True, check=self.CHECK, budget_usd=7, max_shard_usd=1, scripts=[
                [[["write", ["one.txt", "1\n"]], said(), result(12)],
                 [["write", ["two.txt", "2\n"]], said("m2", 30), result(12)]]]))
        self.settled()
        self.assertEqual(rc, 0, out + err)
        self.assertIn("verified, 1 command, round 2", out)
        self.assertEqual(self.money(), was)
        rec = self.read("runs/j-write-01/run.json")
        self.assertEqual((rec["cost_usd"], rec["grant_usd"], rec["verify"]["proof"]),
                         (0.0, 0.0, "verified"))
        self.assertNotIn("estimated", rec)
        self.assertEqual(self.read("fanouts/j-write/fanout.json")["budget_usd"], None)
        self.assertFalse(os.path.exists(self.mark))

    def test_what_ends_a_helpers_rounds(self):
        """No grant does: each round runs, to the last the check allows."""
        rc, out, _err = self.go(self.box(
            "implement", writing=True, check={"commands": [["/bin/sh", "-c", "exit 1"]],
                                              "rounds": 3},
            scripts=[[[["write", ["%d.txt" % n, "x\n"]], said(), result()] for n in (1, 2, 3)]]))
        self.assertEqual(rc, 1)
        verify = self.read("runs/j-write-01/run.json")["verify"]
        self.assertEqual((verify["why"], verify["rounds"]), ("rounds", 3), out)

    def test_the_plans_start_of_a_check_command_is_the_runs_too(self):
        """Each command is started once a job, by the plan, for both kinds of provider."""
        self.user(ON, endpoint())
        self.assertEqual(len(mod("fanout")._STARTED), 0)
        for name, go in ((None, Run.go), ("anthropic", Run.go), ("box", Box.go)):
            with self.subTest(name):
                begun = []

                def start(argv, **_k):
                    begun.append(argv)
                    return {"exit": 0}
                with mock.patch.object(mod("check"), "start", start):
                    go(self, self.box("implement", writing=True, id="s-%s" % str(name).lower(),
                                      provider=name, budget_usd=12, check=self.CHECK))
                self.assertEqual(len(begun), 1)

    def test_the_same_id_twice(self):
        self.assertEqual(self.go(self.box())[0], 0)
        rc, _out, err = self.go(self.box())
        self.assertEqual(rc, 2)
        self.assertIn("the fan-out id j-read is taken", err)
        path = self.job_file(self.box())
        rc, out, _err = self.cli("fanout", "plan", path, "--json")
        self.assertEqual([r["code"] for r in json.loads(out)["refusals"]], ["id.taken"])
        # with no folder of the verb's, the lane's own records say it
        shutil.rmtree(self.state("fanouts"))
        never = mock.Mock(side_effect=AssertionError("something ran"))
        with self.assertRaises(Exception) as got:
            self.run_job(self.box(), run_shard=never)
        self.assertEqual(getattr(got.exception, "code", got.exception), "id.used")
        rc, out, _err = self.cli("fanout", "plan", path, "--json")
        self.assertEqual([r["code"] for r in json.loads(out)["refusals"]], ["id.used"])

    def test_no_path_that_books_reaches_the_day(self):
        """The paths that book a grant: a shard's end, a worker that could not run, a raise after
        the start (`halt`) and a stop. An endpoint job reaches each, and none is the ledger's."""
        never = mock.Mock(side_effect=AssertionError("a money record was touched"))
        went = []

        def raising(event, **_f):
            went.append(event)
            if event == "shard.start":
                raise RuntimeError("the caller's line")

        def no_worker(_shard, **_kw):
            raise OSError("no worker")
        with mock.patch.multiple(mod("ledger"), reserve=never, book=never, settle=never,
                                 day=never, month=never, _append=never), \
                mock.patch.object(mod("month"), "mark", never):
            self.assertEqual(self.run_job(self.box(id="b-end")).spent_usd, 0.0)
            with self.assertRaisesRegex(RuntimeError, "the caller's line"):
                self.run_job(self.box(id="b-raise"), emit=raising)
            got = self.run_job(self.box(id="b-fail"), run_shard=no_worker).shards[0]
            self.assertEqual((got.state, got.cost_usd, got.estimated), ("failed", 0.0, False))
            stopped = self.stopped_job(
                self.box("review", "review", id="b-stop", jobs=1, scripts=[
                    [[said(), ["sleep", 60]]]]), lambda: self.noted("start", "b-stop.part-1"))
        self.assertEqual(went, ["plan", "started", "shard.start", "shard.end"])
        self.assertEqual([(s.state, s.cost_usd, s.estimated) for s in stopped.shards],
                         [("failed", 0.0, False), ("skipped", 0.0, False)])
        never.assert_not_called()
        self.assertEqual(self.money(), NO_MONEY)


# a lane in a process of its own, its stubs this file's
DRIVER = """
import json, os, sys
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
from types import SimpleNamespace as NS
from apilane import check, cli, fanout, runs
roots, how, argv = NS(**json.loads(sys.argv[2])), json.loads(sys.argv[3]), sys.argv[4:]
fanout.check_probe = lambda roots, wrap: []
fanout.check_on_file = lambda roots: []
check.start = lambda argv, **k: None
def no_key(_roots):
    raise AssertionError("the key was asked for")
def probe(**kw):
    if how.get("die") == "before":
        os._exit(7)
    return {"ok": True, "restricted": None}
parts = cli.Parts()
parts.wall_backend = lambda: "a-wall"
parts.find_claude = lambda: how["claude"]
parts.key_load, parts.probe_ensure = no_key, probe
parts.wrap = lambda argv, **k: list(argv)
write = runs.write
def written(r, fid, name, obj):
    write(r, fid, name, obj)
    if name == "start.json" and how.get("die") == "after":
        os._exit(7)
runs.write = written
if how.get("die") == "told":        # killed as soon as the keeper knows the group: no watcher yet
    import time
    from apilane import places
    began = places.Place.began
    def told(self, child):
        began(self, child)
        with open(how["mark"], "w") as f:
            f.write(str(child.pid))
        os.kill(os.getpid(), 9)
        while True:                 # another thread may take the kill: this one goes no step past it
            time.sleep(1)
    places.Place.began = told
if "last" in how:                   # a turn's last write of its run.json: late, or it fails
    import time
    from apilane import run
    real = run.write_json
    def last(path, rec):
        if os.path.basename(path) == "run.json" and rec.get("ended") and (
                len(rec.get("tokens_by_turn") or []) == how.get("turn", 1)):
            with open(how["mark"], "w") as f:
                json.dump(rec["tokens"], f)
            if how["last"] == "fails":
                raise run.marked(OSError(28, "made up"))
            time.sleep(how["last"])
        real(path, rec)
    run.write_json = last
sys.exit(cli.main(argv, roots=roots, parts=parts))
"""


class Lanes(Box):
    def lane(self, **how):
        """The command of a lane in a process of its own, its words to follow."""
        return [sys.executable, "-I", "-B", self.put("driver.py", DRIVER), jp2.LIB,
                json.dumps(vars(self.roots)), json.dumps(dict(how, claude=self.claude))]

    def detach(self, obj, *flags, **how):
        """(exit, stdout, stderr) of `fanout JOB --detach --yes`, the child a `DRIVER`."""
        out, err, cli = io.StringIO(), io.StringIO(), mod("cli")
        parts = cli.Parts()
        for name, fn in dict(self.parts(key_load=self.no_key),
                             wall_backend=lambda: "a-wall").items():
            setattr(parts, name, fn)
        rc = cli.main(["fanout", self.job_file(obj), "--detach", "--yes", *flags],
                      roots=self.roots, parts=parts, stdin=io.StringIO(), stdout=out, stderr=err,
                      child=self.lane(**how))
        return rc, out.getvalue(), err.getvalue()


class K2Detached(Lanes):
    def test_a_detached_job_runs_to_its_end(self):
        rc, out, err = self.detach(self.box())
        self.assertEqual((rc, out), (0, "j-read\n"), err)
        self.assertNotIn("$", err)
        self.until(lambda: os.path.exists(self.state("fanouts/j-read/fanout.json")), 40)
        end = self.read("fanouts/j-read/fanout.json")
        self.assertEqual((end["rc"], end["spent_usd"]), (0, 0.0))
        self.assertEqual(self.money(), NO_MONEY)
        self.assertFalse(os.path.exists(self.mark))
        rc, out, err = self.cli("fanout", "wait", "j-read")
        self.assertEqual(rc, 0)
        self.assertIn("1 ok, 0 failed, on a provider with no price", err)

    def test_a_child_that_dies_after_its_start_record_and_before_it(self):
        runs, real = mod("runs"), mod("runs").read

        def read(*a, **k):
            """The start record once its writer is gone: a parent that reads it in the moment
            before the child's end says rightly that the job started."""
            got = real(*a, **k)
            pid = ((got or {}).get("start") or {}).get("pid")
            try:
                os.kill(pid, 0)
                return {}
            except (ProcessLookupError, TypeError):
                return got
        with mock.patch.object(runs, "read", read):
            rc, out, err = self.detach(self.box(id="d-after"), "--json", die="after")
        self.assertEqual((rc, json.loads(out)["code"]), (1, "detach.lost"), err)
        self.assertNotIn("$", err)
        rc, out, err = self.detach(self.box(id="d-before"), "--json", die="before")
        self.assertEqual((rc, json.loads(out)["code"]), (7, "detach.ended"), err)
        self.assertFalse(os.path.exists(self.state("fanouts/d-before")))

# ------------------------------------------------------------------ K3: places in one process
class Places(Lanes):
    def key(self, url="http://server.example:9000"):
        return mod("places").server(NS(url=url))

    def hold(self, url="http://server.example:9000"):
        """One place of a server, held by this test as another lane holds it."""
        place = mod("places").Places(self.roots.state).take(
            self.key(url), 1, stop=threading.Event())
        self.addCleanup(place.free)
        return place

    def spans(self):
        """{who: (start, end)} of each worker's first turn."""
        return {who: (at, self.noted("end", who)[3])
                for what, who, turn, at, _pid in self.order() if (what, turn) == ("start", 1)}


SLOW = [[said(), ["sleep", 1.0], result()]]


class K3Places(Places):
    def test_two_shards_on_one_place_run_in_turn_each_with_its_own_clock(self):
        got = self.run_job(self.box("review", "review", scripts=[SLOW, SLOW], timeout_sec=1.8))
        self.assertEqual([s.state for s in got.shards], ["ok", "ok"])
        one, two = sorted(self.spans().values())
        self.assertGreaterEqual(two[0], one[1])

    def test_two_shards_on_two_places_overlap(self):
        self.user(OFF, endpoint(max_concurrency=2))
        self.run_job(self.box("review", "review", scripts=[SLOW, SLOW]))
        one, two = sorted(self.spans().values())
        self.assertLess(two[0], one[1])

    def test_a_mend_turn_takes_a_place_again_and_no_turn_holds_two(self):
        places, log, held = mod("places"), [], []
        take, free = places.Places.take, places.Place.free

        def taken(me, *a, **k):
            place = take(me, *a, **k)
            held.append(place)
            log.append(len(held))
            return place

        def freed(place):
            if place in held:
                held.remove(place)
            free(place)
        with mock.patch.object(places.Places, "take", taken), \
                mock.patch.object(places.Place, "free", freed):
            got = self.run_job(self.box(
                "implement", writing=True, check=K2Runs.CHECK, scripts=[
                    [[["write", ["one.txt", "1\n"]], said(), result()],
                     [["write", ["two.txt", "2\n"]], said(), result()]]]))
        self.assertEqual((got.rc, log, held), (0, [1, 1], []))

    def test_the_turns_of_a_lane_take_a_place_in_the_order_they_came(self):
        """The first that waits looks seldom, the second often; the place is the first's."""
        held, places, got = self.hold(), mod("places").Places(self.roots.state), []

        def wait(name, sec, missed):
            place = places.take(self.key(), 1, stop=NS(
                is_set=lambda: False, wait=lambda _s: (missed.set(), time.sleep(sec))))
            got.append(name)
            place.free()
        threads = []
        for name, sec in (("first", 0.5), ("second", 0.02)):
            missed = threading.Event()
            threads.append(threading.Thread(target=wait, args=(name, sec, missed), daemon=True))
            threads[-1].start()
            self.assertTrue(missed.wait(scaled(10)))        # it has looked, and found none free
        held.free()
        for t in threads:
            t.join(scaled(10))
        self.assertEqual(got, ["first", "second"])

    def test_a_servers_port_is_its_schemes_own_where_none_is_written(self):
        for url, want in (("https://server.example", "https://server.example:443"),
                          ("http://server.example", "http://server.example:80"),
                          ("https://server.example:80", "https://server.example:80")):
            self.assertEqual(self.key(url), want)

    def test_two_providers_do_not_wait_for_each_other(self):
        self.user(OFF, endpoint(), endpoint("two", url="http://server.example:9001"))
        self.ask("agents:\n  types:\n    review: box\n    explore: two\n")
        self.run_job(self.box("review", "review", "explore", provider=None, budget_usd=9,
                              scripts=[SLOW, SLOW]))
        spans = self.spans()
        self.assertLess(spans["j-read.part-3"][0],
                        min(spans["j-read.part-%d" % n][1] for n in (1, 2)))

    def test_what_a_worker_leaves_in_its_group_is_ended_with_its_place(self):
        self.run_job(self.box(scripts=[[[["child", 60], said(), result()]]]))
        with self.assertRaises(OSError):
            os.killpg(self.noted("start", "j-read.part-1")[4], 0)


# ------------------------------------------------------------------ K4: places across processes
class Waits(Places):
    def start(self, obj, **how):
        """The job in a lane of its own process."""
        out = open(os.path.join(self.tmp, obj["id"] + ".out"), "w")
        self.addCleanup(out.close)
        lane = subprocess.Popen(self.lane(**how) + ["fanout", self.job_file(obj), "--yes"],
                                stdout=out, stderr=out, stdin=subprocess.DEVNULL,
                                start_new_session=True)

        def end():
            if lane.poll() is None:
                lane.terminate()
            lane.wait(scaled(30))
        self.addCleanup(end)
        return lane

    def free(self, url="http://server.example:9000"):
        """True where a place of the server is free now."""
        fd = mod("places").Places(self.roots.state)._try(self.key(url), 1)
        if fd is not None:
            os.close(fd)
        return fd is not None

    def alive(self, group):
        try:
            os.killpg(group, 0)
            return True
        except OSError:
            return False

    def held(self, fid, *more, **keys):
        """A job whose worker runs until the file `<fid>.go` is there."""
        return self.box(id=fid, scripts=[[[*more, said(), ["wait", self.gate(fid)], result()]]],
                        **keys)

    def gate(self, fid):
        return os.path.join(self.tmp, fid + ".go")

    def open(self, fid):
        self.put(fid + ".go", "")

    def waits(self, fid):
        """True once the live record of the job says that a shard of it waits for a place."""
        return any(v.get("phase") == "place" for v in self.live(fid).get("shards") or [])

    def live(self, fid):
        try:
            return self.read("live", SESSION, fid + ".json")
        except (OSError, ValueError):
            return {}


class K4Lanes(Waits):
    def test_a_second_lane_on_the_same_server_waits_and_on_another_port_it_does_not(self):
        self.user(OFF, endpoint(), endpoint("same", url="http://SERVER.example:9000/v2"),
                  endpoint("other", url="http://server.example:9001"))
        self.start(self.held("h1"))
        self.until(lambda: self.noted("start", "h1.part-1"))
        two, three = self.start(self.box(id="h2", provider="same")), self.start(
            self.box(id="h3", provider="other"))
        self.assertEqual(three.wait(scaled(20)), 0)
        self.until(lambda: self.waits("h2"))
        self.assertIsNone(self.noted("start", "h2.part-1"))
        time.sleep(0.5)
        name = mod("places")._name(self.key())
        self.assertEqual(sorted(n for n in os.listdir(self.state("places")) if name in n),
                         [name + ".1", name + ".gate"])     # a wait makes no file
        self.open("h1")
        self.assertEqual(two.wait(scaled(20)), 0)
        self.assertGreaterEqual(self.noted("start", "h2.part-1")[3],
                                self.noted("end", "h1.part-1")[3])

    def test_a_killed_lanes_place_comes_back_once_its_worker_is_gone(self):
        """The worker ignores TERM, so it lives for the watcher's whole grace."""
        one = self.start(self.held("k1", ["deaf", 1]))
        pid = self.until(lambda: self.noted("start", "k1.part-1"))[4]
        self.until(lambda: self.read("runs/k1-01/run.json")["pid"] == pid)
        two = self.start(self.box(id="k2", scripts=[[[["beside", pid], said(), result()]]]))
        self.until(lambda: self.waits("k2"))
        one.kill()
        one.wait(scaled(10))
        time.sleep(1.0)
        os.killpg(pid, 0)           # it still runs, so the control below says something
        self.assertIsNone(self.noted("start", "k2.part-1"))
        self.assertEqual(two.wait(scaled(30)), 0)
        self.assertIsNone(self.noted("beside", "k2.part-1"))

    def test_a_smaller_limit_in_a_later_job_is_that_jobs(self):
        self.user(OFF, endpoint(max_concurrency=2))
        for fid in ("m1", "m2"):
            self.start(self.held(fid))
            self.until(lambda: self.noted("start", fid + ".part-1"))
        self.user(OFF, endpoint(max_concurrency=1))
        three = self.start(self.box(id="m3"))
        self.until(lambda: self.waits("m3"))
        self.open("m1")             # the first place is free, and the second is held
        self.until(lambda: self.noted("end", "m1.part-1"))
        time.sleep(0.6)
        self.assertIsNone(self.noted("start", "m3.part-1"))
        self.open("m2")
        self.assertEqual(three.wait(scaled(20)), 0)

    def test_a_stop_during_the_wait_ends_the_job_at_once(self):
        self.hold()
        for writing in (False, True):
            with self.subTest(writing=writing):
                fid = "s-%d" % writing
                got = self.stopped_job(self.box(
                    *(["implement"] if writing else ["review"]), writing=writing, id=fid,
                    timeout_sec=60), lambda: self.waits(fid))
                took = time.monotonic() - self.at
                self.assertLess(took, 1.5)
                self.assertEqual([(s.state, s.reason) for s in got.shards],
                                 [("skipped", "stopped")])
                self.assertIsNone(self.noted("start", fid + ".part-1"))

    def test_a_stop_while_a_mend_turn_waits(self):
        """Its first turn ran, so it is no skipped shard: it ends as one stopped in its check."""
        self.user(OFF, endpoint())
        held = threading.Thread(target=lambda: (self.until(
            lambda: self.noted("end", "j-write.part-1")), time.sleep(0.4), self.hold()))
        held.start()
        got = self.stopped_job(self.box("implement", writing=True, check={
            "commands": [["/bin/sh", "-c", "sleep 1; exit 1"]]}, scripts=[
                [[["write", ["one.txt", "1\n"]], said(), result()]]]), lambda: self.waits("j-write"))
        self.assertLess(time.monotonic() - self.at, 1.5)
        held.join(scaled(10))
        self.assertEqual([(s.state, s.reason, s.cost_usd, s.estimated) for s in got.shards],
                         [("failed", "signal:SIGTERM", 0.0, False)])
        self.assertEqual((got.write[0]["commit"], got.write[0]["verify"]["why"]),
                         ("ok", "stopped"))
        self.assertIsNone(self.noted("start", "j-write.part-1", 2))

    def test_a_file_that_is_not_the_lanes_own_is_refused(self):
        never = mock.Mock(side_effect=AssertionError("a worker ran"))
        name = mod("places")._name(self.key())
        target = self.put("target", "x")
        folder = self.state("places")
        plants = {"link": lambda p: os.symlink(target, p), "folder": os.mkdir,
                  "fifo": os.mkfifo, "second name": lambda p: os.link(target, p)}
        for what, plant in plants.items():
            for at in (name + ".1", name + ".gate", name + ".2"):
                with self.subTest(what, at=at):
                    shutil.rmtree(self.roots.state, True)
                    os.makedirs(folder, 0o700)
                    plant(os.path.join(folder, at))
                    with self.assertRaises(mod("places").PlaceError) as got:
                        self.run_job(self.box(), run_shard=never)
                    self.assertEqual((got.exception.code, got.exception.fields["path"]),
                                     ("place.file", os.path.join(folder, at)))
                    self.assertIn(at, mod("messages").say("place.file", **got.exception.fields))
        shutil.rmtree(self.roots.state, True)
        os.makedirs(self.roots.state)
        os.symlink(self.folder("elsewhere"), folder)
        with self.assertRaises(mod("places").PlaceError):
            self.run_job(self.box(), run_shard=never)
        os.unlink(folder)
        for mode in (0o770, 0o702):     # a folder that another account may write
            with self.subTest(oct(mode)):
                os.mkdir(folder)
                os.chmod(folder, mode)
                with self.assertRaises(mod("places").PlaceError) as got:
                    self.run_job(self.box(), run_shard=never)
                self.assertEqual((got.exception.code, got.exception.fields["path"]),
                                 ("place.file", folder))
                os.rmdir(folder)
        # one that is planted once the job runs: its shard fails and no worker starts
        with mock.patch.object(mod("places").Places, "check", lambda *a: None):
            os.makedirs(folder, 0o700)
            os.symlink(target, os.path.join(folder, name + ".1"))
            got = self.run_job(self.box(), run_shard=never).shards[0]
        self.assertEqual((got.state, got.reason, got.cost_usd, got.estimated),
                         ("failed", "error:place.file", 0.0, False))
        with open(target) as fh:
            self.assertEqual(fh.read(), "x")


# ------------------------------------------------------------------ what a worker writes is not believed
FIRST = """
import sys, threading, time
sys.path.insert(0, sys.argv[1])
from apilane import places
mine = places.Places(sys.argv[2])
for n in range(200):
    while time.time() < float(sys.argv[3]) + n * 0.01:
        pass
    try:
        mine.check({"http://server.example:%d" % (n + 1)})
    except places.PlaceError as e:
        print(n, e.code, e.fields["why"], flush=True)
"""


class Z3FirstUse(Waits):
    def test_two_processes_at_a_servers_first_use(self):
        """Each server's files are made by both at one moment, and neither is refused."""
        at = str(time.time() + 1.0)
        two = [subprocess.Popen([sys.executable, "-I", "-B", "-c", FIRST, jp2.LIB, self.roots.state,
                                 at], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
               for _ in range(2)]
        self.assertEqual([p.communicate(timeout=60)[0] for p in two], ["", ""])
        self.assertEqual([p.returncode for p in two], [0, 0])
        self.assertEqual(len(os.listdir(self.state("places"))), 400)

    def test_an_open_that_goes_on_failing_is_refused_and_any_other_fault_at_once(self):
        places = mod("places")
        for code, most in ((errno.ENOENT, places.OPEN_TRIES), (errno.EACCES, 1)):
            with self.subTest(errno.errorcode[code]):
                tries = []

                def opened(name, flags, mode=0o777, **k):
                    if not flags & os.O_CREAT:
                        return real(name, flags, mode, **k)
                    tries.append(name)
                    raise OSError(code, os.strerror(code))
                real = os.open
                with mock.patch.object(places.os, "open", opened), \
                        self.assertRaises(places.PlaceError) as got:
                    places.Places(self.roots.state).check([self.key()])
                self.assertEqual((got.exception.code, got.exception.fields["why"], len(tries)),
                                 ("place.file", os.strerror(code), most))


class Z1Group(Waits):
    """The worker may write its run folder. The group the lane ends, and the one a keeper waits
    on, is that of the child the lane started, whatever run.json says."""

    def stranger(self):
        """A process group the lane never started."""
        p = subprocess.Popen(["/bin/sleep", "60"], start_new_session=True)
        self.addCleanup(lambda: (p.kill(), p.wait()))
        return p

    def forged(self, how, fid, pid, *then):
        return self.box(id=fid, scripts=[[[
            ["forge", [how, self.state("runs", fid + "-01", "run.json"), pid]], *then,
            said(), result()]]])

    def lives(self, p):
        with self.assertRaises(subprocess.TimeoutExpired, msg="the lane ended another's group"):
            p.wait(0.5)

    def test_a_record_the_worker_wrote_names_no_group_at_a_turns_end(self):
        for how in ("folder", "loop"):
            with self.subTest(how):
                other, fid = self.stranger(), "z-" + how
                stage = mod("fs").staging_path
                blocked = []

                def staging(path):
                    if path.endswith("/run.json") and os.path.isdir(path + ".blocked"):
                        blocked.append(path)
                        return path + ".blocked"
                    return stage(path)

                with mock.patch.object(mod("fs"), "staging_path", staging):
                    self.run_job(self.forged(how, fid, other.pid))
                self.assertEqual(bool(blocked), how == "folder")
                self.lives(other)
                with self.assertRaises(OSError):
                    os.killpg(self.noted("start", fid + ".part-1")[4], 0)

    def test_nor_at_a_stop(self):
        other = self.stranger()
        got = self.stopped_job(self.forged("once", "z-stop", other.pid, ["sleep", 60]),
                               lambda: self.noted("forged", "z-stop.part-1"))
        self.assertEqual([s.reason for s in got.shards], ["signal:SIGTERM"])
        self.lives(other)
        with self.assertRaises(OSError):
            os.killpg(self.noted("start", "z-stop.part-1")[4], 0)


class S2Keyed(Z1Group):
    """R41: a key-billed worker writes another group's number and start time into its run.json;
    no stop, no turn's end and no detached stop signals that group, and the worker's own ends."""

    def keyed(self, fid, *then):
        self.user(jp2.ON)
        other = self.stranger()
        known = mod("proc").started(other.pid)
        obj = self.scripted(self.reading("review", id=fid), [[
            ["forge", ["once", self.state("runs", fid + "-01", "run.json"), other.pid, known]],
            *then, said(), result()]])
        return other, obj

    def test_at_a_turns_end(self):
        other, obj = self.keyed("k-end")
        self.run_job(obj, key=lambda *a, **k: LANE_KEY)
        self.lives(other)

    def test_at_a_stop(self):
        other, obj = self.keyed("k-stop", ["deaf", 1], ["sleep", 60])
        got = self.stopped_job(obj, lambda: self.noted("forged", "k-stop.part-1"),
                               key=lambda *a, **k: LANE_KEY)
        self.assertEqual([s.reason for s in got.shards], ["signal:SIGTERM"])
        self.lives(other)
        with self.assertRaises(OSError):
            os.killpg(self.noted("start", "k-stop.part-1")[4], 0)

    def test_at_a_stop_in_a_mend_turn(self):
        """Review round 1 of the rest, V2's B1: the lane knew the first turn's process alone, so
        its stop signalled nothing and the worker lived for the turn's own 5 s."""
        self.user(jp2.ON)
        other = self.stranger()
        known = mod("proc").started(other.pid)
        obj = self.scripted(self.writing("implement", id="k-mend", check=K2Runs.CHECK), [
            [["write", ["one.txt", "1\n"]], said(), result()],
            [["deaf", 1], ["forge", ["once", self.state("runs", "k-mend-01", "run.json"),
                                     other.pid, known]], ["sleep", 60]]])
        told, runs = [], mod("fanout")._Run
        real = runs.stop_all

        def stop_all(state):
            real(state)
            told.extend(s.signalled for s in state.slots)
        with mock.patch.object(runs, "stop_all", stop_all):
            got = self.stopped_job(obj, lambda: self.noted("forged", "k-mend.part-1", 2),
                                   key=lambda *a, **k: LANE_KEY)
        self.assertEqual([s.reason for s in got.shards], ["signal:SIGTERM"])
        mine = self.noted("start", "k-mend.part-1", 2)[4]
        self.assertEqual(told, [mine])
        self.lives(other)
        with self.assertRaises(OSError):
            os.killpg(mine, 0)

    def test_at_a_detached_stop(self):
        other, obj = self.keyed("k-gone", ["sleep", 60])
        lane = threading.Thread(target=self.run_job, args=(obj,),
                                kwargs={"key": lambda *a, **k: LANE_KEY}, daemon=True)
        lane.start()
        self.until(lambda: self.noted("forged", "k-gone.part-1"), 20)
        mine = self.noted("start", "k-gone.part-1")[4]
        n = mod("runs").end_groups(self.roots, "k-gone", mod("proc").alive)
        lane.join(scaled(30))
        self.lives(other)
        self.assertEqual(n, 1)
        with self.assertRaises(OSError):
            os.killpg(mine, 0)


# S4: the keeper's own text, its `os.killpg` a stand-in: the group lives on `LATE` s after its KILL
LATE_KILL = """
import os, sys, time
real, said = os.killpg, []
def killpg(group, sig):
    if sig == 9:
        said.append(time.monotonic())
        with open(sys.argv[2], "w") as f:
            f.write(repr(time.time()))
    elif said and time.monotonic() - said[0] > float(sys.argv[3]):
        raise ProcessLookupError()
    else:
        real(group, 0)
os.killpg = killpg
"""


def ended(pipe, sec):
    """True once every process that holds the pipe's other end has gone, inside `sec`."""
    return bool(select.select([pipe], [], [], sec)[0])


class S2Named(unittest.TestCase):
    """Review 7, F1: a detached stop of a job, and a resume of it, take that job's helpers alone:
    never those of a resume of it, or of a job whose id begins with its id and a dash."""

    def setUp(self):
        self.runs = jp2.mod("runs")
        state = jp2.tempfile.mkdtemp(prefix="s2-")
        self.addCleanup(shutil.rmtree, state, True)
        self.roots, self.pids = NS(state=state), {}
        for n, name in enumerate(("a-01", "a-02", "a-b-01", "a-r2-01", "a-1-01", "a-trial",
                                  "c-r2-01")):
            folder = os.path.join(state, "runs", name)
            os.makedirs(folder)
            self.pids[name] = 1000001 + n       # made up: `killpg` below is a recorder
            with open(self.runs.turn_at(folder), "w") as f:
                json.dump({"pid": self.pids[name], "pid_started": "then"}, f)

    def stopped(self, fid):
        sent, gone = [], set()

        def killpg(pid, sig):
            sent.append((pid, sig))
            gone.add(pid)
        n = self.runs.end_groups(self.roots, fid, lambda pid, at: pid not in gone, killpg=killpg)
        self.assertEqual(n, len(sent))
        return sorted(name for name, pid in self.pids.items() if (pid, signal.SIGTERM) in sent)

    def test_a_detached_stop_signals_its_own_jobs_helpers(self):
        self.assertEqual(self.stopped("a"), ["a-01", "a-02"])
        self.assertEqual(self.stopped("a-r2"), ["a-r2-01"])
        self.assertEqual(self.stopped("a-1"), ["a-1-01"])

    def test_a_resume_waits_for_its_own_jobs_helpers(self):
        for fid, want in (("a", "a-01"), ("a-b", "a-b-01"), ("c", None)):
            run = {"id": fid, "end": {"at": "then"}, "start": {}}
            with mock.patch.object(self.runs, "state", lambda run, alive: "ended"):
                self.assertEqual(mod("resume").live(self.roots, run, lambda pid, at: True), want)


class S3Keeper(unittest.TestCase):
    """S3: the keeper is told the group's number and its leader's start time, and before its KILL
    it reads whether the process of that number, where there is one, has that start time."""

    def setUp(self):
        self.places = jp2.mod("places")
        self.dir = jp2.tempfile.mkdtemp(prefix="s3-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def group(self):
        p = subprocess.Popen(["/bin/sleep", "60"], start_new_session=True)
        self.addCleanup(lambda: (p.kill(), p.wait()))
        return p

    def keeper(self, group, known, wait=0.3, prelude="", *more):
        k = subprocess.Popen([PYTHON, "-I", "-S", "-c", prelude + self.places.KEEPER, str(wait)]
                             + list(more), stdin=subprocess.PIPE, env={}, cwd="/",
                             start_new_session=True)
        self.addCleanup(lambda: k.poll() is None and (k.kill(), k.wait()))
        k.stdin.write(("%d %s\n" % (group.pid, known)).encode())
        k.stdin.flush()
        time.sleep(0.3)
        k.stdin.close()     # the lane is gone
        return k

    def test_the_group_told_is_ended(self):
        g = self.group()
        k = self.keeper(g, mod("proc").started(g.pid))
        self.assertEqual(g.wait(scaled(5)), -signal.SIGKILL)
        self.assertEqual(k.wait(scaled(5)), 0)

    def test_a_number_handed_to_a_stranger_is_not_signalled(self):
        """The process now at the number told started at another time: it is another's."""
        g = self.group()
        k = self.keeper(g, "Thu Jan 1 00:00:00 1970")
        self.assertEqual(k.wait(scaled(5)), 0)          # the place is given back
        with self.assertRaises(subprocess.TimeoutExpired, msg="the keeper ended a stranger"):
            g.wait(0.5)

    def leaderless(self):
        """(the group's number, the pipe a member of it holds): its leader has exited and is reaped."""
        p = subprocess.Popen(["/bin/sh", "-c", "sleep 60 & exit 0"], start_new_session=True,
                             stdout=subprocess.PIPE)
        self.addCleanup(p.stdout.close)
        self.addCleanup(lambda: ended(p.stdout, 0) or os.killpg(p.pid, signal.SIGKILL))
        p.wait()
        self.assertIsNone(mod("proc").started(p.pid))
        self.assertFalse(ended(p.stdout, 0.2))
        return p

    def watcher(self, group, known):
        w = subprocess.Popen([PYTHON, "-I", "-c", mod("run").WATCHER, str(group.pid), "0.3", known],
                             stdin=subprocess.PIPE, env={}, start_new_session=True)
        w.stdin.close()     # the lane is gone
        self.assertEqual(w.wait(scaled(10)), 0)

    def test_a_group_whose_leader_was_gone_before_its_start_time_was_read_is_ended(self):
        """Review 7, F2: the lane tells an empty start time, and no process has the number."""
        g = self.leaderless()
        k = self.keeper(g, "")
        self.assertTrue(ended(g.stdout, scaled(5)), "the keeper left a member running")
        self.assertEqual(k.wait(scaled(5)), 0)

    def test_the_watcher_ends_such_a_group_too(self):
        g = self.leaderless()
        self.watcher(g, "")
        self.assertTrue(ended(g.stdout, scaled(5)), "the watcher left a member running")

    def test_with_no_start_time_told_a_process_of_the_number_is_not_signalled(self):
        g = self.group()
        k = self.keeper(g, "")
        self.assertEqual(k.wait(scaled(5)), 0)
        self.watcher(g, "")
        with self.assertRaises(subprocess.TimeoutExpired, msg="a process not known was ended"):
            g.wait(0.5)

    def test_after_its_kill_the_place_is_held_until_the_group_is_gone(self):
        """S4, `keeper-no-second-wait`: a group that is not gone at the next look after the KILL
        still holds the place, up to the wait again."""
        g = self.group()
        mark = os.path.join(self.dir, "killed")
        k = self.keeper(g, mod("proc").started(g.pid), 2.0, LATE_KILL, mark, "1.0")
        self.assertEqual(k.wait(scaled(10)), 0)
        with open(mark) as f:
            held = time.time() - float(f.read())
        self.assertGreater(held, 0.9)


class Z2Keeper(Waits):
    def test_a_killed_lanes_place_is_held_until_its_worker_is_gone_and_no_longer(self):
        """Four lanes, each killed in a turn of a worker that ignores TERM, so it lives for the
        watcher's whole grace; the record names the keeper's own group (0), or one that is gone."""
        gone = subprocess.Popen(["/usr/bin/true"])
        gone.wait()
        cases, lanes = {}, {}
        for n, (turn, pid) in enumerate(((1, 0), (1, gone.pid), (2, 0), (2, gone.pid))):
            cases["g%d" % n] = (turn, pid, "http://server.example:%d" % (9010 + n))
        self.user(OFF, *[endpoint(fid, url=url) for fid, (_t, _p, url) in cases.items()])
        for fid, (turn, pid, _url) in cases.items():
            last = [["deaf", 1], ["forge", ["once", self.state("runs", fid + "-01", "run.json"),
                                            pid]], ["sleep", 60]]
            keys = {"provider": fid, "id": fid}
            lanes[fid] = self.start(self.box(scripts=[[last]], **keys) if turn == 1 else self.box(
                "implement", writing=True, check={"commands": [["/bin/sh", "-c", "exit 1"]]},
                scripts=[[[["write", ["one.txt", "1\n"]], said(), result()], last]], **keys))
        for fid, (turn, _pid, _url) in cases.items():
            self.until(lambda: self.noted("forged", fid + ".part-1", turn), 40)
        for lane in lanes.values():
            lane.kill()
        for lane in lanes.values():
            lane.wait(scaled(10))
        left = {fid: self.noted("start", fid + ".part-1", case[0])[4]
                for fid, case in cases.items()}
        ended, end = {}, time.monotonic() + scaled(30)
        for group in left.values():
            self.assertTrue(self.alive(group))
        while left and time.monotonic() < end:
            for fid, group in list(left.items()):
                if self.free(cases[fid][2]):
                    self.assertFalse(self.alive(group), "%s: free beside its worker" % fid)
                    del left[fid]
                elif not self.alive(group):
                    ended.setdefault(fid, time.monotonic())
                    self.assertLess(time.monotonic() - ended[fid], 2.0,
                                    "%s: held with its worker gone" % fid)
            time.sleep(0.05)
        self.assertEqual(left, {})

    def test_a_lane_killed_before_it_told_a_group(self):
        """The 7 s of R32, from the lane's end: a worker may have been started and not told of."""
        url = "http://server.example:9020"
        lane = subprocess.Popen([sys.executable, "-I", "-B", "-c", (
            "import sys, threading, time\nsys.path.insert(0, sys.argv[1])\n"
            "from apilane import places\n"
            "p = places.Places(sys.argv[2]).take(sys.argv[3], 1, stop=threading.Event())\n"
            "print('held', flush=True)\ntime.sleep(60)\n"), jp2.LIB, self.roots.state,
            self.key(url)], stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (lane.kill(), lane.wait(), lane.stdout.close()))
        self.assertEqual(lane.stdout.readline(), "held\n")
        time.sleep(1.5)
        lane.kill()
        lane.wait(scaled(10))
        at = time.monotonic()
        self.until(lambda: self.free(url), 15)
        took = time.monotonic() - at
        self.assertGreater(took, 6.5)
        self.assertLess(took, 9.0)

    def test_with_no_keeper_no_turn_starts(self):
        """R32: a killed lane would give the place back beside its worker."""
        real = subprocess.Popen

        def popen(argv, *a, **k):
            if argv[0] == sys.executable:
                raise OSError(35, "made up")
            return real(argv, *a, **k)
        with mock.patch.object(mod("places"), "subprocess", NS(
                Popen=popen, PIPE=subprocess.PIPE, DEVNULL=subprocess.DEVNULL)):
            got = self.run_job(self.box()).shards[0]
        self.assertEqual((got.state, got.reason), ("failed", "error:place.keeper"))
        self.assertIsNone(self.noted("start", "j-read.part-1"))
        self.assertTrue(self.free("http://server.example:9000"))


class V1Left(Waits):
    """R38: however the lane ends, what a worker left in its group is ended, a process that ignores
    TERM too, and the place comes back inside the bound of the code."""

    def bound(self):
        """The keeper's, from the lane's end: its wait, then as long again after its KILL."""
        return 2 * (mod("run").GRACE_SEC + mod("places").MARGIN_SEC)

    def mine(self, pid):
        """Ended with the test, whatever it found: a process one of these workers left."""
        def end():
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        self.addCleanup(end)
        return pid

    def lives(self, pid):
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False

    def left(self, sig, turn=1):
        """(the lane, the pid of what its worker left), `sig` sent to the lane while it ends that:
        the worker of `turn` is over, and the 5 s between TERM and KILL run."""
        mark = os.path.join(self.tmp, "left")
        last = [["leaves", mark], said(), result()]
        obj = self.box(id="v", scripts=[[last]]) if turn == 1 else self.box(
            "implement", writing=True, id="v",
            check={"commands": [["/bin/sh", "-c", "exit 1"]]},
            scripts=[[[["write", ["one.txt", "1\n"]], said(), result()], last]])
        lane = self.start(obj)
        self.until(lambda: os.path.exists(mark), 40)
        with open(mark) as fh:
            pid = self.mine(int(fh.read()))

        def over():
            rec = self.read("runs/v-01/run.json")
            return rec["state"] != "running" and len(rec.get("tokens_by_turn") or []) == turn
        self.until(over)
        time.sleep(0.3)
        self.assertTrue(self.lives(pid))
        self.assertFalse(self.free())
        self.assertIsNone(lane.poll())
        lane.send_signal(sig)
        lane.wait(scaled(30))
        return lane, pid

    def stopped(self, turn):
        _lane, pid = self.left(signal.SIGTERM, turn)
        # sooner than a keeper's KILL: the lane sent its own before it ended
        self.until(lambda: not self.lives(pid), mod("run").GRACE_SEC)
        self.until(self.free, self.bound())

    def test_a_stop_ends_it_before_the_lane_does(self):
        self.stopped(1)

    def test_a_stop_in_a_mend_turn_does_too(self):
        self.stopped(2)

    def test_the_keeper_ends_it_where_the_lane_is_killed(self):
        _lane, pid = self.left(signal.SIGKILL)
        self.until(self.free, self.bound() + 5)
        self.assertFalse(self.lives(pid), "the place is free beside what the worker left")

    def test_a_worker_with_no_watcher_yet(self):
        """Killed once the keeper was told and before the watcher's start: the worker lives on, and
        the keeper ends it before it lets the place go."""
        self.put("bin/claude", "#!%s\nimport signal, time\nsignal.signal(signal.SIGTERM, "
                 "signal.SIG_IGN)\ntime.sleep(60)\n" % PYTHON)
        os.chmod(self.claude, 0o755)
        mark = os.path.join(self.tmp, "told")
        lane = self.start(self.box(), die="told", mark=mark)
        self.assertEqual(lane.wait(scaled(30)), -9)
        with open(mark) as fh:
            pid = self.mine(int(fh.read()))
        self.assertTrue(self.lives(pid))
        self.assertFalse(self.free())
        self.until(self.free, self.bound() + 5)
        self.assertFalse(self.lives(pid), "the place is free beside its worker")

    def test_a_group_the_keeper_saw_end_is_never_signalled(self):
        """The keeper's own text, its `killpg` one that finds no group at the second look and one at
        every look after: that number is another's by then."""
        places = mod("places")
        said_ = os.path.join(self.tmp, "killpg")
        keeper = subprocess.Popen([sys.executable, "-I", "-S", "-c", (
            "import os, sys\nlooks = []\ndef killpg(group, sig):\n    looks.append(sig)\n"
            "    with open(%r, 'a') as f:\n        f.write('%%d %%d\\n' %% (group, sig))\n"
            "    if len(looks) == 2:\n        raise ProcessLookupError(3, 'made up')\n"
            "os.killpg = killpg\n" % said_) + places.KEEPER, "0.3"], stdin=subprocess.PIPE)
        self.addCleanup(lambda: (keeper.kill(), keeper.wait()))
        keeper.stdin.write(b"4242\n")
        keeper.stdin.flush()

        def looked():
            with open(said_) as fh:
                return fh.read().splitlines()
        self.until(lambda: os.path.exists(said_) and len(looked()) >= 2)
        time.sleep(0.5)
        keeper.stdin.close()        # the lane is gone
        self.assertEqual(keeper.wait(scaled(10)), 0)
        self.assertEqual(looked(), ["4242 0"] * 2)

    def test_the_lane_signals_no_stranger_with_a_reaped_childs_number(self):
        other = subprocess.Popen(["/bin/sleep", "60"], start_new_session=True)
        self.addCleanup(lambda: (other.kill(), other.wait()))
        reaped = NS(pid=other.pid, returncode=0, poll=lambda: 0)
        mod("places")._end(reaped, 0.3)
        with self.assertRaises(subprocess.TimeoutExpired, msg="it ended another's process"):
            other.wait(0.5)
        self.assertIsNone(mod("fanout")._Run._group(NS(free=True), NS(child=reaped)))

    def test_a_turn_that_ended_by_itself_leaves_none(self):
        """No stop: the KILL of the lane's own end of the group, and the job is over with it."""
        mark = os.path.join(self.tmp, "left")
        got = self.run_job(self.box(scripts=[[[["leaves", mark], said(), result()]]]))
        with open(mark) as fh:
            pid = self.mine(int(fh.read()))
        self.assertEqual(got.shards[0].state, "ok")
        self.assertFalse(self.lives(pid))
        self.assertTrue(self.free())

    def test_a_stop_ends_a_worker_that_ignores_it(self):
        """The turn still runs: the lane's KILL comes before the lane's end."""
        lane = self.start(self.box(id="d", scripts=[[[["deaf", 1], ["write", [
            os.path.join(self.tmp, "deaf"), ""]], ["sleep", 60]]]]))
        self.until(lambda: os.path.exists(os.path.join(self.tmp, "deaf")))
        pid = self.mine(self.noted("start", "d.part-1")[4])
        lane.terminate()
        lane.wait(scaled(30))
        # sooner than the watcher's KILL, which comes a grace after the lane's end
        self.until(lambda: not self.lives(pid), mod("run").GRACE_SEC - 2)

    def test_the_keeper_is_told_before_the_record_names_a_process(self):
        """A lane killed at any later step leaves a keeper that knows the group."""
        run, places, seen = mod("run"), mod("places"), []
        write, began = run.write_json, places.Place.began

        def written(path, obj):
            if os.path.basename(path) == "run.json" and "pid" in obj:
                seen.append("record")
            return write(path, obj)

        def told(place, child):
            began(place, child)
            seen.append("keeper")
        with mock.patch.object(run, "write_json", written), \
                mock.patch.object(places.Place, "began", told):
            self.run_job(self.box())
        self.assertEqual(seen[:2], ["keeper", "record"])


# ------------------------------------------------------------------ K5: the wait, counted and said
class K5Waits(Waits):
    def test_the_jobs_bound_does_not_count_the_wait(self):
        place = self.hold()
        threading.Timer(2.0, place.free).start()
        got = self.run_job(self.box("implement", writing=True, timeout_sec=1.5, check={
            "commands": [["/bin/sh", "-c", "exit 0"]]}, scripts=[
                [[["write", ["one.txt", "1\n"]], said(), result()]]]), bound_sec=1.5)
        self.assertEqual((got.rc, got.write[0]["verify"]["proof"]), (0, "verified"))

    def test_the_bound_still_holds_what_is_no_wait(self):
        got = self.run_job(self.box("implement", writing=True, check={
            "commands": [["/bin/sh", "-c", "sleep 30"]]}, scripts=[
                [[["write", ["one.txt", "1\n"]], said(), result()]]]), bound_sec=1.0)
        self.assertEqual(got.write[0]["verify"]["why"], "bound")

    def test_status_its_json_and_watch_say_so(self):
        place = self.hold()
        lane = self.start(self.box(id="w1"))
        self.until(lambda: self.waits("w1"))
        row = self.status("w1")
        self.assertEqual(row["waiting"], [{"run": "w1-01", "type": "review", "label": "part-1",
                                           "provider": "box"}])
        self.assertEqual((row["running"], row["queued"], row["shards_total"]), ([], 0, 1))
        self.assertEqual((row["helpers"][0]["phase"], row["helpers"][0]["waits"]),
                         ("place", "box"))
        rc, out, _err = self.cli("fanout", "status", "w1")
        self.assertIn("0 running, 1 waiting for a place on box", out.splitlines()[0])
        self.assertNotIn("$0.00 of", out)
        self.assertIn("  part-1 (review): waits for a place on box", out)
        self.assertIn("1 waiting for a place on box", mod("report").line(SESSION, self.roots))
        threading.Timer(1.0, place.free).start()
        said_ = {}
        watchers = [threading.Thread(target=lambda f=flags: said_.update(
            {f: self.cli("fanout", "watch", "w1", *f)})) for flags in ((), ("--json",))]
        for t in watchers:
            t.start()
        for t in watchers:
            t.join(scaled(30))
        self.assertEqual(lane.wait(scaled(20)), 0)
        self.assertIn("- place.wait run=w1-01 label=part-1: waits for a place on box",
                      said_[()][1].splitlines())
        rows = [json.loads(x) for x in said_[("--json",)][1].splitlines()]
        self.assertEqual([r for r in rows if r["event"] == "place.wait"], [
            {"event": "place.wait", "run": "w1-01", "type": "review", "label": "part-1",
             "provider": "box"}])
        row = self.status("w1")
        self.assertEqual((row["waiting"], row["helpers"][0]["state"]), ([], "ok"))


# ------------------------------------------------------------------ K6: the provider's secrets
CRED, HEAD = 'made-up"credential-0001', 'made-up"header-0002'


class K6Secrets(Box):
    """Each case is run twice: on the lane's key, as today, and on the endpoint."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, {jp2.KEY_VAR: CRED, jp2.HEAD_VAR: HEAD})
        patch.start()
        self.addCleanup(patch.stop)
        self.user(ON, endpoint(credential_env=jp2.KEY_VAR, headers_env={"X-Made-Up": jp2.HEAD_VAR}))
        self.n = 0

    def forms(self):
        return [CRED, HEAD, json.dumps(CRED)[1:-1], json.dumps(HEAD)[1:-1]]

    def ran(self, secret, **keys):
        """The shards' records and the trial's of a writing job; its printed text holds none."""
        self.n += 1
        own = dict({"provider": None, "budget_usd": 20} if secret == LANE_KEY else {},
                   id="x%d" % self.n)
        obj = self.box(*(keys.pop("kinds", None) or ["implement"]), writing=True,
                       **dict(keys, **own))
        go = Run.go if secret == LANE_KEY else Box.go
        rc, out, err = go(self, obj)
        self.settled()
        self.assertEqual(rc, 1, out + err)
        self.assertNotIn(secret, out + err)
        end = self.read("fanouts", obj["id"], "fanout.json")
        return [s["write"] for s in end["shards"]], end["trial"]

    def test_a_worker_that_writes_one_into_a_file(self):
        # the stub's script rides in its prompt, and a prompt that holds the secret is withheld
        # (design/66 2.6), so the script holds the secret's two halves and the stub joins them
        def case(secret):
            half = len(secret) // 2
            w = self.ran(secret, scripts=[[[["write", ["one.txt", [
                "a " + secret[:half], secret[half:] + "\n"]]], said(), result()]]])[0][0]
            self.assertEqual(self.commits(w), 0)
            return w["commit"], w["state"], w["refused"]
        want = case(LANE_KEY)
        self.assertEqual(want, ("none", "leak", ["one.txt"]))
        for secret in self.forms():
            with self.subTest(secret):
                self.assertEqual(case(secret), want)

    def commits(self, w):
        got = subprocess.run(["git", "-C", self.repo, "rev-list", "--count",
                              "main.." + w["branch"]], capture_output=True, text=True)
        return int(got.stdout or 0)

    def tool_that(self, text, secret):
        self.put("made-up-secret", "out: " + secret + "\n")
        path = self.put("bin/leaky", "#!/bin/sh\n" + text % os.path.join(
            self.tmp, "made-up-secret"))
        os.chmod(path, 0o755)
        return path

    def test_a_check_that_prints_one(self):
        def case(secret):
            w = self.ran(secret, check={"commands": [[self.tool_that("cat '%s'; exit 1\n",
                                                                      secret)]]},
                         scripts=[[[["write", ["one.txt", "1\n"]], said(), result()]]])[0][0]
            self.assertIsNone(self.noted("start", "x%d.part-1" % self.n, 2))    # no mend turn saw it
            self.assertIsNone(w["verify"]["commands"][0]["tail"])
            return w["state"], w["verify"]["why"], w["verify"]["commands"][0]["cut"]
        want = case(LANE_KEY)
        self.assertEqual(want, ("leak", "state:leak", "leak"))
        for secret in self.forms():
            with self.subTest(secret):
                self.assertEqual(case(secret), want)

    def test_one_split_over_two_reads_of_a_checks_output(self):
        sink, key = mod("check")._Sink, "made-up-" + "k" * 60
        for at in range(1, len(key)):
            got = sink((HEAD, key))
            got.add(("out: " + key[:at]).encode())
            self.assertFalse(got.leaked)
            got.add((key[at:] + "\n").encode())
            self.assertTrue(got.leaked, "split after %d characters" % at)

    def test_the_check_tools_answer(self):
        text = mod("verify").tool_text
        keys = tuple(self.forms())
        for key, tail, leaks in ([(keys, f, True) for f in keys] + [
                (keys, "plain", False), ((), "AGE-SECRET" + "-KEY-1", True), ((), "plain", False)]):
            got, bad = text([0], [["x"]], [{"exit": 0, "seconds": 1.0, "tail": tail}], None, key)
            self.assertEqual((bad, "refused: leak" in got, tail in got), (leaks, leaks, not leaks))

    def test_the_trial_merge(self):
        def case(secret):
            text = "case \"$PWD\" in *%s) cp '%%s' three.txt;; esac\n" % mod("trial").SUFFIX
            tool = self.tool_that(text, secret)
            _w, trial = self.ran_trial(secret, tool)
            return trial["verify"]["proof"], trial["verify"]["why"]
        want = case(LANE_KEY)
        self.assertIn("leak", want[1])
        for secret in self.forms():
            with self.subTest(secret):
                self.assertEqual(case(secret), want)

    def ran_trial(self, secret, tool):
        self.n += 1
        own = dict({"provider": None, "budget_usd": 20} if secret == LANE_KEY else {})
        obj = self.box("implement", "implement", writing=True, id="t%d" % self.n,
                       check={"commands": [[tool]]}, scripts=[
                           [[["write", ["%s.txt" % n, "1\n"]], said(), result()]]
                           for n in ("one", "two")], **own)
        (Run.go if secret == LANE_KEY else Box.go)(self, obj)
        end = self.read("fanouts", obj["id"], "fanout.json")
        return [s["write"] for s in end["shards"]], end["trial"]


# ------------------------------------------------------------------ K7, K8: the records
class K7Records(Box):
    def test_each_turns_counts_and_their_sum(self):
        self.go(self.box("implement", writing=True, check=K2Runs.CHECK, scripts=[
            [[["write", ["one.txt", "1\n"]], said(inp=10, out=2, read=3, made=4), result()],
             [["write", ["two.txt", "2\n"]], said("m1", 30, 5), said("m2", 1, 1), result()]]]))
        self.settled()
        rec = self.read("runs/j-write-01/run.json")
        self.assertEqual(rec["tokens_by_turn"], [
            {"turn": 1, "input": 10, "cache_read": 3, "cache_creation": 4, "output": 2},
            {"turn": 2, "input": 31, "cache_read": 0, "cache_creation": 0, "output": 6}])
        total = {"input": 41, "cache_read": 3, "cache_creation": 4, "output": 8}
        self.assertEqual(rec["tokens"], total)
        end = self.read("fanouts/j-write/fanout.json")
        self.assertEqual((end["tokens"], end["shards"][0]["tokens"]), (total, total))
        row = self.status("j-write")
        self.assertEqual((row["tokens"], row["helpers"][0]["tokens"]), (total, total))

    def test_the_output_a_server_gives_on_the_result_line_alone(self):
        """A real server's form: each message's lines say 0 for output, and the turn's `result`
        line has the count. Each count is the higher of that line's and the messages' sum."""
        def usage(inp, read, made, out):
            return {"usage": {"input_tokens": inp, "cache_read_input_tokens": read,
                              "cache_creation_input_tokens": made, "output_tokens": out}}
        turns = [[["write", ["one.txt", "1\n"]], said("a", 1008, 0), said("a", 1008, 0),
                  said("b", 979, 0, 1056), result(**usage(1987, 1056, 0, 1868))],
                 [["write", ["two.txt", "2\n"]], said("c", 30, 0, 7, 5),
                  result(**usage(20, 9, 0, 12))]]
        self.user(OFF, endpoint(max_total_tokens=3100))     # 3043 in the messages of turn 1
        rc, out, _err = self.go(self.box("implement", writing=True, check=K2Runs.CHECK,
                                         scripts=[turns]), "--json")
        self.settled()
        self.assertEqual(rc, 0, out)
        rec = self.read("runs/j-write-01/run.json")
        self.assertEqual(rec["tokens_by_turn"], [
            {"turn": 1, "input": 1987, "cache_read": 1056, "cache_creation": 0, "output": 1868},
            {"turn": 2, "input": 30, "cache_read": 9, "cache_creation": 5, "output": 12}])
        total = {"input": 2017, "cache_read": 1065, "cache_creation": 5, "output": 1880}
        row = self.status("j-write")
        self.assertEqual([rec["tokens"], json.loads(out)["shards"][0]["tokens"], row["tokens"],
                          row["helpers"][0]["tokens"]], [total] * 4)

    def test_a_result_line_that_does_not_count(self):
        """One whose `usage` holds no count, and one that came after the lane ended the turn."""
        odd = {"input_tokens": True, "cache_read_input_tokens": -1, "output_tokens": "9"}
        self.user(OFF, endpoint(max_total_tokens=50))
        self.go(self.box("review", "review", "review", scripts=[
            [[said(), result(usage=odd)]], [[said(), result(usage=["made-up"])]],
            [[["deaf", 1], said(inp=100), ["sleep", 1],
              result(usage={"input_tokens": 500, "output_tokens": 999})]]]))
        self.settled()
        shards = self.read("fanouts/j-read/fanout.json")["shards"]
        self.assertEqual([(s["state"], s["tokens"]["input"], s["tokens"]["output"])
                          for s in shards], [("ok", 10, 2), ("ok", 10, 2), ("ceiling", 100, 2)])

    def test_two_result_lines(self):
        """R39: the last one read before the lane ended the turn stands; a later one is nothing."""
        def usage(inp, out):
            return result(usage={"input_tokens": inp, "output_tokens": out})
        self.user(OFF, endpoint(max_total_tokens=50))
        self.go(self.box("review", "review", scripts=[
            [[said(), usage(40, 5), usage(20, 7)]],
            [[["deaf", 1], said(), usage(10, 5), said("m2", 100), ["sleep", 1],
              usage(500, 999)]]]))
        self.settled()
        shards = self.read("fanouts/j-read/fanout.json")["shards"]
        self.assertEqual([(s["state"], s["tokens"]["input"], s["tokens"]["output"])
                          for s in shards], [("ok", 20, 7), ("ceiling", 110, 5)])

    def test_a_turn_past_the_ceiling(self):
        self.user(OFF, endpoint(max_total_tokens=50))
        rc, out, _err = self.go(self.box("review", "review", scripts=[
            [[said(inp=100), ["sleep", 30], result()]]]))
        self.assertEqual(rc, 1)
        shards = self.read("fanouts/j-read/fanout.json")["shards"]
        self.assertEqual([(s["state"], s["reason"]) for s in shards],
                         [("ceiling", "ceiling:tokens"), ("ok", None)])
        self.assertEqual(shards[0]["tokens"]["input"], 100)
        # the next turn counts from nothing: the ceiling is a turn's
        rc, out, _err = self.go(self.box("implement", writing=True, check=K2Runs.CHECK, scripts=[
            [[["write", ["one.txt", "1\n"]], said(inp=40), result()],
             [["write", ["two.txt", "2\n"]], said(inp=40), result()]]]))
        self.assertEqual(rc, 0, out)

    def test_the_providers_name(self):
        self.user(ON, endpoint(), "  paid:\n    kind: anthropic\n")
        for name, go, keys in (("box", Box.go, {}), ("paid", Run.go, {"budget_usd": 20}),
                               ("anthropic", Run.go, {"budget_usd": 20})):
            with self.subTest(name):
                fid = "n-" + name
                self.assertEqual(go(self, self.box(id=fid, provider=name, **keys))[0], 0)
                self.settled()
                self.assertEqual([self.read(*p.split("/"))["provider"] for p in (
                    "runs/%s-01/run.json" % fid, "fanouts/%s/start.json" % fid,
                    "fanouts/%s/fanout.json" % fid)], [name] * 3)
                row = self.status(fid)
                self.assertEqual((row["provider"], row["helpers"][0]["provider"]), (name, name))
                self.assertEqual(row.get("kind"), "endpoint" if name == "box" else None)
                self.assertIn("provider " + name, self.cli("fanout", "status", fid)[1])

    def test_a_running_turns_record_names_it(self):
        seen = []

        def look():
            got = [r.get("provider") for r in [self.read("runs/j-read-01/run.json")]
                   if r["state"] == "running"]
            seen.extend(got)
            return "box" in got
        self.stopped_job(self.box(scripts=[[[said(), ["sleep", 60]]]]), lambda: self.noted(
            "start", "j-read.part-1") and look())
        self.assertIn("box", seen)

    def test_an_older_record_reads_as_before(self):
        self.user(ON, endpoint())
        self.assertEqual(Run.go(self, self.box(id="old", provider=None, budget_usd=20))[0], 0)
        row = self.status("old")
        for key in ("provider", "kind", "waiting", "tokens"):
            self.assertNotIn(key, row)
            self.assertNotIn(key, row["helpers"][0])


# ------------------------------------------------------------------ K10: what was shown runs
class K10Shown(Lanes):
    TWO = endpoint("two", url="http://server.example:9001")
    MOVES = (("box", "anthropic"), ("box", "two"), ("anthropic", "box"))

    def setUp(self):
        super().setUp()
        self.user(ON, endpoint(), self.TWO)

    def chose(self, name, where="here"):
        self.ask("agents:\n  provider: %s\n" % name, where)

    def moving(self, name):
        """The plan's part: the repository's file names `name` once the plan is made."""
        def plan(job, **kw):
            got = mod("fanout").plan(job, **kw)
            self.chose(name)
            return got
        return plan

    def refused_whole(self, was, now, rc, said_, fid="j-read"):
        self.assertNotEqual(rc, 0)
        self.assertEqual(said_.count("was shown on the provider"), 1, said_)
        self.assertIn("the shard part-1 was shown on the provider %s and would now run on %s"
                      % (was, now), said_)
        self.assertEqual(self.probes, [])
        self.assertFalse(os.path.exists(self.state("places")))
        self.assertFalse(os.path.exists(self.state("fanouts", fid)))
        self.assertFalse(os.path.exists(self.state("runs", fid + "-01")))
        self.assertIsNone(self.noted("start", fid + ".part-1"))
        self.assertEqual(self.money(), NO_MONEY)

    def test_a_run_and_a_detached_child(self):
        for was, now in self.MOVES:
            obj = self.box(provider=None, budget_usd=20)
            with self.subTest("run", was=was, now=now):
                self.chose(was)
                rc, _out, err = self.go(obj, plan=self.moving(now))
                self.refused_whole(was, now, rc, err)
            with self.subTest("detach", was=was, now=now):
                self.chose(was)
                real = mod("fanout").plan
                with mock.patch.object(mod("fanout"), "plan", real):
                    rc, _out, err = self.detach(obj, plan=self.moving(now))
                self.refused_whole(was, now, rc, err)

    def detach(self, obj, *flags, plan=None, **how):
        if plan is None:
            return super().detach(obj, *flags, **how)
        with mock.patch.object(self, "parts", lambda **k: dict(
                Run.parts(self, **k), plan=plan)):
            return super().detach(obj, *flags, **how)

    def test_the_second_shard_alone_moves(self):
        self.chose("box")

        def plan(job, **kw):
            got = mod("fanout").plan(job, **kw)
            self.ask("agents:\n  provider: box\n  types:\n    explore: two\n")
            return got
        rc, _out, err = self.go(self.box("review", "explore", provider=None, budget_usd=20),
                                plan=plan)
        self.assertEqual(rc, 2)
        self.assertIn("the shard part-2 was shown on the provider box and would now run on two", err)
        self.assertEqual(self.probes, [])
        self.assertFalse(os.path.exists(self.log + "/order"))

    def test_the_default_and_a_file_that_then_names_one(self):
        rc, _out, err = self.go(self.box(provider=None, budget_usd=20), plan=self.moving("box"))
        self.refused_whole("anthropic", "box", rc, err)
        os.remove(os.path.join(self.here, jp2.CONFIG))
        rc, _out, err = self.detach(self.box(provider=None, budget_usd=20), plan=self.moving("box"))
        self.refused_whole("anthropic", "box", rc, err)

    def test_a_resume(self):
        bad = [[["write", ["one.txt", "1\n"]], said(), result(is_error=True)]]
        for n, (was, now) in enumerate((("box", "anthropic"), ("box", "two"), (None, "box"))):
            with self.subTest(was=was, now=now):
                fid = "r%d" % n
                path = os.path.join(self.repo, jp2.CONFIG)
                if was:
                    self.chose(was, "repo")
                elif os.path.exists(path):
                    os.remove(path)
                go = Box.go if was else Run.go
                obj = self.box("implement", writing=True, id=fid, provider=None, budget_usd=20,
                               scripts=[bad])
                self.assertEqual(go(self, obj)[0], 1)
                self.settled()
                self.chose(now, "repo")
                shutil.rmtree(self.state("places"), True)
                self.probes, money = [], self.money()
                rc, _out, err = self.cli("fanout", "resume", fid, "--yes", **self.parts())
                self.assertEqual(self.money(), money)
                with mock.patch.object(self, "money", lambda: NO_MONEY):
                    self.refused_whole(was or "anthropic", now, rc, err, fid + "-r2")
                # and with the file as it was, the resume runs
                if was:
                    self.chose(was, "repo")
                    rc, _out, err = self.cli("fanout", "resume", fid, "--yes",
                                             **self.parts(key_load=self.no_key))
                    self.assertIn("provider %s" % was, err)
                    self.assertEqual(self.read("fanouts", fid + "-r2", "start.json")["provider"],
                                     was)

    PAID = "  box:\n    kind: anthropic\n"
    ENDPOINT, BILLED = "box (kind endpoint)", "box (kind anthropic, key-billed)"

    def kinds(self):
        """(the user's `box` as it was shown, as it is then, the words of both), each way."""
        return ((endpoint(), self.PAID, self.ENDPOINT, self.BILLED),
                (self.PAID, endpoint(), self.BILLED, self.ENDPOINT))

    def test_a_provider_whose_kind_changed_under_its_name(self):
        """R36: the user's own file gives `box` another kind once the plan is shown."""
        for first, then, was, now in self.kinds():
            def plan(job, **kw):
                got = mod("fanout").plan(job, **kw)
                self.user(ON, then)
                return got
            for how in (self.go, self.detach):
                for provider in ("box", None):      # named by the job, then by the repository
                    with self.subTest(how.__name__, was=was, provider=provider):
                        self.user(ON, first)
                        self.chose("box")
                        obj = self.box(provider=provider, budget_usd=20)
                        rc, _out, err = how(obj, plan=plan, **(
                            {"key_load": lambda roots: LANE_KEY} if how == self.go else {}))
                        self.refused_whole(was, now, rc, err)

    def test_a_resume_after_the_kind_changed(self):
        """The same at a resume; a job file from before `kinds` is judged by its start record. The
        endpoint job's budget is under a key-billed one's floor, and the move is what is said."""
        bad = [[["write", ["one.txt", "1\n"]], said(), result(is_error=True)]]
        key = {"key_load": lambda roots: LANE_KEY}
        for n, (first, then, was, now) in enumerate(self.kinds()):
            for old in (False, True):
                with self.subTest(was=was, old=old):
                    fid = "c%d-%d" % (n, old)
                    self.user(ON, first)
                    self.assertEqual(self.go(self.box(
                        "implement", writing=True, id=fid, scripts=[bad],
                        budget_usd=1 if first == endpoint() else 20), **key)[0], 1)
                    self.settled()
                    path = self.state("fanouts", fid, "job.json")
                    job = self.read("fanouts", fid, "job.json")
                    self.assertEqual(job.pop("kinds"), [was.split()[2].strip("),")])
                    if old:
                        with open(path, "w") as fh:
                            json.dump(job, fh)
                    shutil.rmtree(self.state("places"), True)
                    self.user(ON, then)
                    self.probes, money = [], self.money()
                    rc, _out, err = self.cli("fanout", "resume", fid, "--yes", **self.parts())
                    self.assertEqual(self.money(), money)
                    with mock.patch.object(self, "money", lambda: NO_MONEY):
                        self.refused_whole(was, now, rc, err, fid + "-r2")
                    self.user(ON, first)        # and as it was, the resume runs
                    rc, _out, err = self.cli("fanout", "resume", fid, "--yes", **self.parts())
                    self.settled()
                    self.assertEqual(self.read("fanouts", fid + "-r2", "start.json")["provider"],
                                     "box", err)

    BAD = [[["write", ["one.txt", "1\n"]], said(), result(is_error=True)]]

    def moved(self, fid, was, now, *flags, **parts):
        """A resume of `fid` is refused as moved: no worker, no key asked, the money as it was."""
        shutil.rmtree(self.state("places"), True)
        self.probes, money, new = [], self.money(), fid.partition("-r")[0] + "-r%d" % (
            int(fid.partition("-r")[2] or 1) + 1)
        rc, _out, err = self.cli("fanout", "resume", fid, "--yes", *flags, **self.parts(
            key_load=self.no_key, **parts))
        self.settled()
        self.assertEqual(self.money(), money)
        with mock.patch.object(self, "money", lambda: NO_MONEY):
            self.refused_whole(was, now, rc, err, new)

    def test_the_kind_changed_between_a_resumes_read_and_its_plan(self):
        """The resume compared the kinds, the file then changes, and the plan is shown after it."""
        real = mod("resume").plan
        for n, (first, then, was, now) in enumerate(self.kinds()):
            def plan(*a, **k):
                got = real(*a, **k)
                self.user(ON, then)
                return got
            fid = "g%d" % n
            self.user(ON, first)
            self.assertEqual(self.go(self.box(
                "implement", writing=True, id=fid, scripts=[self.BAD], budget_usd=20),
                key_load=lambda roots: LANE_KEY)[0], 1)
            self.settled()
            with self.subTest(was=was), mock.patch.object(mod("resume"), "plan", plan):
                self.moved(fid, was, now)

    def test_only_a_label_an_earlier_job_kept(self):
        """`--only` on a helper the first job finished: its kind is that job's, from its own record
        where the job file was written before `kinds`."""
        good = [[["write", ["two.txt", "2\n"]], said(), result()]]
        key = {"key_load": lambda roots: LANE_KEY}
        for n, (first, then, was, now) in enumerate(self.kinds()):
            for old in (False, True):
                fid = "k%d%d" % (n, old)
                self.user(ON, first)
                self.assertEqual(self.go(self.box(
                    "implement", "implement", writing=True, id=fid, budget_usd=30,
                    scripts=[good, self.BAD]), **key)[0], 1)
                self.settled()
                self.assertEqual(self.cli("fanout", "resume", fid, "--yes",
                                          **self.parts(**key))[0], 1)
                self.settled()
                for name in (fid, fid + "-r2") if old else ():
                    job = self.read("fanouts", name, "job.json")
                    del job["kinds"]
                    with open(self.state("fanouts", name, "job.json"), "w") as fh:
                        json.dump(job, fh)
                self.user(ON, then)
                with self.subTest(was=was, old=old):
                    self.moved(fid + "-r2", was, now, "--only", "part-1", "--prompt-file",
                               self.put("more.txt", self.steps(fid + "-r3.part-1", *self.BAD)))

    def test_an_unchanged_file_runs(self):
        self.chose("box")
        self.assertEqual(self.go(self.box(provider=None, budget_usd=20))[0], 0)
        rc, out, err = self.detach(self.box(id="d1", provider=None, budget_usd=20))
        self.assertEqual((rc, out), (0, "d1\n"), err)
        self.until(lambda: os.path.exists(self.state("fanouts/d1/fanout.json")), 40)


# ------------------------------------------------------------------ K11: the probe, what moves nothing
class K11Plan(Box):
    def test_an_endpoint_job_asks_for_the_passes_of_a_key_billed_one(self):
        self.user(ON, endpoint())
        for n, (kinds, writing) in enumerate(((("review", "explore"), False),
                                              (("implement", "mend"), True))):
            got = []
            for name, go in (("box", Box.go), ("anthropic", Run.go)):
                self.probes = []
                go(self, self.box(*kinds, writing=writing, id="p%d-%s" % (n, name), provider=name,
                                  budget_usd=20))
                got.append(self.probes)
            self.assertEqual(got[0], got[1])
            self.assertTrue(got[0])

    def test_an_anthropic_entry_that_declares_models(self):
        models = "    models:\n      review: made-up-id\n"
        self.user(ON, "  paid:\n    kind: anthropic\n" + models, "  plain:\n    kind: anthropic\n",
                  "  anthropic:\n    kind: anthropic\n" + models)
        line = ("  not used, since a key-billed job keeps today's models and limits: models of the "
                "provider %s")
        for name, shown in (("paid", True), ("anthropic", True), ("plain", False), (None, False)):
            with self.subTest(name):
                obj = self.reading(provider=name)
                plan = self.plan(obj)
                self.assertEqual(plan.get("unused"), {name: ["models"]} if shown else None)
                self.assertEqual(plan["shards"][0]["model"], "claude-opus-5-6")
                out = self.cli("fanout", "plan", self.job_file(obj))[1]
                self.assertEqual(line % name in out.splitlines(), shown, out)


COUNTER = r"""
import json, os, signal, sys, time
def res(i, o):
    return {"type": "result", "subtype": "success", "is_error": False, "result": "a",
            "usage": {"input_tokens": i, "output_tokens": o}}
def msg(i, o, tool=False):
    return {"type": "assistant", "message": {"id": "m1", "usage": {"input_tokens": i,
            "output_tokens": o}, "content": [{"type": "tool_use", "name": "Read",
            "input": {"file_path": "a.txt"}}] if tool else []}}
first, on_term, mark = json.loads(sys.argv[1])
def on(*_a):
    if on_term:
        sys.stdout.write(json.dumps(res(*on_term)) + "\n")
        sys.stdout.flush()
    os._exit(0)
signal.signal(signal.SIGTERM, on)
sys.stdin.read()
sys.stdout.write("".join(json.dumps(msg(*a) if len(a) == 3 else res(*a)) + "\n" for a in first))
sys.stdout.flush()
open(mark, "w").close()
time.sleep(60)
"""


class S1Counts(unittest.TestCase):
    """R40: a result line counts where the lane read it out of the pipe before the stop, though it
    is handled after it; one read later counts for nothing; no count is under the messages'."""
    def setUp(self):
        self.run_mod = jp2.mod("run")
        self.dir = jp2.tempfile.mkdtemp(prefix="s1-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def turn(self, first, on_term, stop_in_note):
        mark = os.path.join(self.dir, "up")
        child = subprocess.Popen([PYTHON, "-I", "-c", COUNTER, json.dumps([first, on_term, mark])],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
        self.addCleanup(lambda: child.poll() is None and os.killpg(child.pid, signal.SIGKILL))
        stop = threading.Event()

        def note(**_k):
            if stop_in_note:        # the lane is busy with the line before: the stop comes now
                stop.set()
        if not stop_in_note:
            def later():
                while not os.path.exists(mark):
                    time.sleep(0.02)
                time.sleep(0.3)
                stop.set()      # as the lane's stop: the flag, then TERM from another thread
                os.killpg(child.pid, signal.SIGTERM)
            threading.Thread(target=later, daemon=True).start()
        fd = os.open(os.path.join(self.dir, "events.jsonl"),
                     os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        box = self.run_mod._read_turn(child, b"go", None, 30, fd, note=note, stop=stop)
        got = self.run_mod.turn_tokens(box["usage"], box["last_result"])
        return got["input"], got["output"]

    def test_a_line_read_before_the_stop_and_handled_after_it_counts(self):
        self.assertEqual(self.turn([(10, 1, True), (10, 5)], None, True), (10, 5))

    def test_a_line_printed_on_the_stops_term_counts_for_nothing(self):
        self.assertEqual(self.turn([(10, 1, False)], (500, 999), False), (10, 1))
        self.assertEqual(self.turn([(10, 1, False), (10, 5)], (500, 999), False), (10, 5))

    def test_a_line_of_zeros_after_a_stop_puts_no_count_under_the_messages(self):
        self.assertEqual(self.turn([(10, 1, False)], (0, 0), False), (10, 1))
        self.assertEqual(self.turn([(40, 3, True), (10, 5)], (0, 0), True), (40, 5))


class S1Final(Waits):
    """R40, `checks-7`: a stop gives a helper its result while its turn still writes the record.
    The job's record and the helper's hold the same counts, or neither holds one and it is said."""
    NONE = ("run f-01 (part-1): the token counts of a turn were not written, so none are given "
            "for it or for the job")
    FIRST = {"input": 10, "cache_read": 0, "cache_creation": 0, "output": 2}

    def stopped(self, obj, turn=1, **how):
        """(run.json, fanout.json, what the lane printed, the seconds from the stop to its end)."""
        self.user(OFF, endpoint())
        mark = os.path.join(self.tmp, "last")
        lane = self.start(obj, mark=mark, turn=turn, **how)
        name = "f.part-1"
        self.until(lambda: self.noted("start", name, turn), 40)
        self.until(lambda: self.read_events(turn), 40)      # the message was read before the stop
        at = time.monotonic()
        lane.send_signal(signal.SIGTERM)
        self.assertEqual(lane.wait(scaled(20)), 1)
        took = time.monotonic() - at
        if how:
            self.assertTrue(os.path.exists(mark), "the turn did not come to its last write")
        with open(os.path.join(self.tmp, "f.out")) as f:
            text = f.read()
        return self.read("runs/f-01/run.json"), self.read("fanouts/f/fanout.json"), text, took

    def read_events(self, turn):
        try:
            with open(self.state("runs/f-01/events-%d.jsonl" % turn)) as f:
                return "input_tokens" in f.read()
        except OSError:
            return False

    def reading_job(self):
        return self.box(id="f", scripts=[[[said(), ["sleep", 60]]]])

    def writing_job(self):
        return self.box("implement", id="f", writing=True, check=K2Runs.CHECK, scripts=[
            [[["write", ["one.txt", "1\n"]], said(), result()], [said("m2", 30, 5), ["sleep", 60]]]])

    def whole(self, rec, end, text, want):
        shard = end["shards"][0]
        self.assertEqual(shard["reason"], "signal:SIGTERM")
        self.assertEqual((rec["tokens"], shard["tokens"], end["tokens"]), (want, want, want))
        self.assertEqual(self.status("f")["helpers"][0]["tokens"], want)
        self.assertNotIn("were not written", text)
        with open(self.state("fanouts/f/events.jsonl")) as f:
            events = [json.loads(x) for x in f]
        self.assertEqual([e["record"]["tokens"] for e in events if e["event"] == "shard.end"],
                         [want])

    def none(self, end, text):
        shard = end["shards"][0]
        self.assertEqual((shard["reason"], shard["tokens"], end["tokens"]),
                         ("signal:SIGTERM", None, None))
        self.assertIn(self.NONE, text.splitlines())
        self.assertIsNone(self.status("f")["helpers"][0]["tokens"])

    def test_a_turn_written_at_once(self):
        rec, end, text, _ = self.stopped(self.reading_job())
        self.whole(rec, end, text, self.FIRST)

    def test_a_turn_written_late(self):
        rec, end, text, _ = self.stopped(self.reading_job(), last=1.0)
        self.whole(rec, end, text, self.FIRST)
        self.assertEqual((rec["state"], rec["rc"] is None), ("failed", False))

    def test_a_later_turn_written_late(self):
        rec, end, text, _ = self.stopped(self.writing_job(), turn=2, last=1.0)
        self.whole(rec, end, text, dict(self.FIRST, input=40, output=7))

    def test_a_turn_whose_write_does_not_end(self):
        _rec, end, text, took = self.stopped(self.reading_job(), last=60)
        self.none(end, text)
        self.assertLess(took, scaled(mod("runs").STOP_SEC))     # a detached stop does not read it as deaf

    def test_a_turn_whose_write_fails(self):
        rec, end, text, _ = self.stopped(self.reading_job(), last="fails")
        self.none(end, text)
        self.assertEqual((rec["state"], rec["reason"], rec["tokens"]),
                         ("failed", "error:OSError", None))

    def again(self, fails):
        """(run.json, fanout.json, what the lane printed): a mend turn that resumes its session is
        500/50, its last write of run.json fails once where `fails`, and the lane runs the same
        round again, fresh."""
        run, real, failed = mod("run"), mod("run").write_json, []
        stub, mark = self.put("stub.py", STUB.replace("@PYTHON@", PYTHON)), os.path.join(self.tmp, "resumed")
        self.put("bin/claude", "#!%s\n" % PYTHON + (
            "import json, os, sys\n"
            "if '--resume' not in sys.argv:\n"
            "    os.execv(%r, [%r, %r] + sys.argv[1:])\n"
            "sys.stdin.read()\nopen(%r, 'a').close()\n"
            "for line in %r:\n    print(json.dumps(line), flush=True)\n") % (
                PYTHON, PYTHON, stub, mark, [said("m2", 500, 50)[1], result()[1]]))
        os.chmod(self.claude, 0o755)

        def write(path, rec):
            if (fails and not failed and path.endswith("run.json") and rec.get("ended")
                    and len(rec.get("tokens_by_turn") or []) == 2):
                failed.append(rec["tokens"]["input"])
                raise run.marked(OSError(28, "made up"))
            real(path, rec)
        obj = self.box("implement", id="f", writing=True, check=K2Runs.CHECK, scripts=[
            [[["write", ["one.txt", "1\n"]], said(), result()],
             [["write", ["two.txt", "2\n"]], said("m3", 30, 5), result()]]])
        with mock.patch.object(run, "write_json", write), \
                mock.patch.object(mod("probe"), "resume_verdict", lambda rec: True):
            _rc, out, err = self.go(obj)
        self.settled()
        self.assertTrue(os.path.exists(mark), "no turn resumed its session")
        self.assertEqual(failed, [510] if fails else [])
        return self.read("runs/f-01/run.json"), self.read("fanouts/f/fanout.json"), out + err

    def test_a_resumed_turn_whose_write_fails_and_that_is_run_again(self):
        """Review round 1 of the rest, V2's B2: the fresh turn's write is good, and its sum left
        out the turn before it (40/7), with nothing said."""
        rec, end, text = self.again(True)
        self.assertEqual([t["input"] for t in rec["tokens_by_turn"]], [10, 30])
        self.assertEqual((rec["tokens"], end["shards"][0]["tokens"], end["tokens"]), (None,) * 3)
        self.assertIn(self.NONE, text.splitlines())
        self.assertIsNone(self.status("f")["helpers"][0]["tokens"])

    def test_a_resumed_turn_whose_write_is_good(self):
        rec, end, text = self.again(False)      # the control of the one above
        want = dict(self.FIRST, input=510, output=52)
        self.assertEqual((rec["tokens"], end["shards"][0]["tokens"], end["tokens"]), (want,) * 3)
        self.assertNotIn("were not written", text)

    def test_two_helpers_the_first_with_no_counts(self):
        """V2's N3: with one helper a job has no sum whatever the lane does. Here nothing more is
        written to the first one's run.json once its last write failed, as on a full disk, so that
        record keeps the sum of its first turn alone; the second helper's counts are whole."""
        run, runs, failed = mod("run"), mod("fanout")._Run, []
        real, rewrite = run.write_json, runs._rewrite_run

        def write(path, rec):
            if path.endswith("f-01/run.json") and rec.get("ended") and len(rec["tokens_by_turn"]) == 2:
                failed.append(rec["tokens"]["input"])
                raise run.marked(OSError(28, "made up"))
            real(path, rec)

        def full(state, name, change):
            return None if failed and name == "f-01" else rewrite(state, name, change)
        obj = self.box("implement", "implement", id="f", writing=True, check=K2Runs.CHECK, scripts=[
            [[["write", ["one.txt", "1\n"]], said(), result()], [said("m2", 30, 5), result()]],
            [[["write", ["two.txt", "2\n"]], said("m1", 7, 1), result()]]])
        with mock.patch.object(run, "write_json", write), \
                mock.patch.object(runs, "_rewrite_run", full):
            _rc, out, err = self.go(obj)
        self.settled()
        self.assertEqual(failed, [40])
        self.assertEqual(self.read("runs/f-01/run.json")["tokens"], self.FIRST)
        end, second = self.read("fanouts/f/fanout.json"), dict(self.FIRST, input=7, output=1)
        self.assertEqual([s["tokens"] for s in end["shards"]], [None, second])
        self.assertIsNone(end["tokens"])
        self.assertEqual([x for x in (out + err).splitlines() if "token counts" in x], [self.NONE])
        self.assertEqual([h["tokens"] for h in self.status("f")["helpers"]], [None, second])

    def test_a_later_turn_whose_write_fails(self):
        """The first turn's counts alone would be too few, in either record."""
        rec, end, text, _ = self.stopped(self.writing_job(), turn=2, last="fails")
        self.none(end, text)
        self.assertIsNone(rec["tokens"])


if __name__ == "__main__":
    unittest.main()
