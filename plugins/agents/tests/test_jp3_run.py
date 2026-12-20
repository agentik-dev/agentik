#!/usr/bin/python3
"""Row s2-agents-job-provider, packet P2b's second half: the run of a job on a declared provider
(K1 to K11).

    /usr/bin/python3 tests/test_jp3_run.py [Class]

Every worker is a stub child. No test starts the real CLI or a model, opens a key file, sends a
byte anywhere or reads the live home: each home, checkout and user file is in a temp folder, and
every name, url and key is made up. No listener is opened.
"""
import json
import os
import re
import sys
import threading
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_jp2_choice as jp2  # noqa: E402  (its temp home, checkout and user file)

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
    elif what == "write":
        with open(value[0], "w") as f:
            f.write(value[1])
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
                t.join(30)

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
          r'("[^"]*"|[0-9.]+)', r'"\1": "<\1>"'), (r"\bpid [0-9]+", "pid <pid>"),
         (r"\bat [0-9a-f]{7}\b", "at <sha>"))


class K1Today(Run):
    """Recorded at the base, before any change: a whole run of a reading job and of a writing job
    with a check and a mend turn, neither naming a provider. Every value is written out, none is
    read from the code; a time, a pid, a commit and the temp folder are masked. A shard's thread
    ends beside the lane's own: so its last line on stderr is left out, and each event is read in
    its own shard's order, without its number."""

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


TODAY = \
    {'reading': [0,
                 'ok          $0.25    '
                 '<tmp>/home/.local/state/agentik-agents/api/runs/k1-read-01/result.json  '
                 'part-1\n',
                 ['fan-out k1-read: 1 shard, budget $20.00, worst case $20.00; today $0.00 of '
                  '$50.00 spent',
                  '  01 review   claude-opus-5-5          grant $20.00, ceiling $14.81  part-1',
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
                  '  01 implement claude-opus-5-5          grant $20.00, ceiling $14.81  part-1',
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
                                'model': 'claude-opus-5-5',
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
                                'model': 'claude-opus-5-5',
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
                                                                      'model': 'claude-opus-5-5',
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
                                                            'model': 'claude-opus-5-5',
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
                                                           'model': 'claude-opus-5-5',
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
                                                                       'model': 'claude-opus-5-5',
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
                                                             'model': 'claude-opus-5-5',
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
                                                            'model': 'claude-opus-5-5',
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
                                                                 'model': 'claude-opus-5-5',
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
                                                                  'model': 'claude-opus-5-5',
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
                                            'model': 'claude-opus-5-5',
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
                                             'model': 'claude-opus-5-5',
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


if __name__ == "__main__":
    unittest.main()
