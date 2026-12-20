#!/usr/bin/python3
"""Row s2-agents-job-provider, packet P2b's first half: which provider a job's shards get, and
the plan that says so (J1 to J9).

    /usr/bin/python3 tests/test_jp2_choice.py [Class]

No test starts the real CLI or a model, opens a key file, sends a byte anywhere or reads the live
home: every home, checkout and user file is in a temp folder, and every name, url and key is made
up. A plan takes no listener, so no port is opened.
"""
import importlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace as NS
from unittest import mock

sys.dont_write_bytecode = True
REPO = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
LIB = os.path.join(REPO, "plugin", "lib")
sys.path.insert(0, LIB)


def mod(name):
    return importlib.import_module("apilane." + name)


CONFIG = ".claude/agentik/config.yaml"
ON, OFF = "api:\n  enabled: true\n", "api:\n  enabled: false\n"
GIT_ENV = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_AUTHOR_NAME": "A", "GIT_AUTHOR_EMAIL": "a",
           "GIT_COMMITTER_NAME": "A", "GIT_COMMITTER_EMAIL": "a"}
KEY_VAR, HEAD_VAR = "MADE_UP_KEY", "MADE_UP_HEADER"
SECRET, HEADER = "made-up-credential-0001", "made-up-header-value-0002"


def endpoint(name="box", url="http://server.example:9000", model="made-up-32b", **keys):
    """One endpoint's lines under `providers:`."""
    rows = {"kind": "endpoint", "url": url, "model": model, **keys}
    out = "  %s:\n" % name
    for k, v in rows.items():
        if isinstance(v, dict):
            out += "    %s:\n" % k + "".join("      %s: %s\n" % i for i in v.items())
        else:
            out += "    %s: %s\n" % (k, {True: "true", False: "false"}.get(v, v)
                                     if isinstance(v, bool) else v)
    return out


class Made(unittest.TestCase):
    """A temp home with its user file, a checkout the caller stands in, a job folder, and a
    listed repository with one commit on `main`."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="jp2-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.folder("home")
        self.here, self.docs = self.folder("here"), self.folder("docs")
        self.folder("here/.git")
        self.roots = NS(home=self.home,
                        config=os.path.join(self.home, ".config/agentik/agents/config.yaml"),
                        state=os.path.join(self.home, ".local/state/agentik-agents/api"),
                        store=os.path.join(self.home, ".config/agentik/agents/secrets/k.yaml"))
        self.repo = self.folder("repo")
        self.git("init", "-q", "-b", "main")
        self.put("repo/a.txt", "one\n")
        self.git("add", "a.txt")
        self.git("commit", "-q", "-m", "one")
        self.tool = self.put("bin/tool", "#!/bin/sh\nexit 0\n")
        os.chmod(self.tool, 0o755)
        env = {k: v for k, v in os.environ.items() if not k.startswith("AGENTROUTE")}
        env.update({KEY_VAR: SECRET, HEAD_VAR: HEADER})
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        was = os.getcwd()
        self.addCleanup(os.chdir, was)
        os.chdir(self.here)
        self.user(ON)

    def folder(self, rel):
        path = os.path.join(self.tmp, rel)
        os.makedirs(path, exist_ok=True)
        return path

    def put(self, rel, text):
        path = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def git(self, *argv):
        subprocess.run(["git", "-C", self.repo, *argv], check=True, capture_output=True,
                       env=dict(os.environ, **GIT_ENV))

    def user(self, head=ON, *providers, repos=True):
        """The user's file: the `api` block, the listed repository and the providers."""
        self.put("home/.config/agentik/agents/config.yaml",
                 head + ("  write_repos: [%s]\n" % self.repo if repos else "")
                 + ("providers:\n" + "".join(providers) if providers else ""))

    def ask(self, text, where="here"):
        """The repository's file of the checkout `where`; its path."""
        return self.put(where + "/" + CONFIG, text)

    def reading(self, *kinds, **keys):
        job = {"id": "j-read", "budget_usd": 20, "dirs": [self.docs],
               "shards": [{"label": "part-%d" % n, "type": k, "prompt": "read it"}
                          for n, k in enumerate(kinds or ("review",), 1)]}
        job.update(keys)
        return {k: v for k, v in job.items() if v is not None}

    def writing(self, *kinds, **keys):
        return self.reading(*(kinds or ("implement",)), **dict(
            {"id": "j-write", "dirs": [], "repo": self.repo, "from": "main"}, **keys))

    def parse(self, obj):
        return mod("job").from_obj(obj)

    def plan(self, obj, refusals=None):
        job = obj if isinstance(obj, tuple) else self.parse(obj)
        lane = mod("config").lane(self.roots)
        return mod("fanout").plan(job, lane=lane, roots=self.roots, refusals=refusals)

    def refused(self, obj):
        """(code, fields) of the plan's first refusal, raised."""
        with self.assertRaises(Exception) as got:
            self.plan(obj)
        self.assertIsInstance(getattr(got.exception, "code", None), str, repr(got.exception))
        return got.exception.code, got.exception.fields

    def listed(self, obj):
        """(the plan, [each refusal's code]) with a list for `refusals`."""
        refs = []
        return self.plan(obj, refs), [r.code for r in refs]

    def mask(self, value):
        text = value if isinstance(value, str) else json.dumps(value)
        text = text.replace(self.tmp, "<tmp>")
        text = re.sub(r"\b[0-9a-f]{40}\b", "<sha>", text)
        text = re.sub(r'"ends_by": "[^"]*"', '"ends_by": "<at>"', text)
        return text if isinstance(value, str) else json.loads(text)

    def cli(self, *argv, stdin="", **parts):
        """(exit, stdout, stderr) of the verb, its wall a name alone and each part as given."""
        cli = mod("cli")
        made = cli.Parts()
        made.wall_backend = lambda: "a-wall"
        for name, fn in parts.items():
            setattr(made, name, fn)
        out, err = io.StringIO(), io.StringIO()
        rc = cli.main(list(argv), roots=self.roots, parts=made, stdin=io.StringIO(stdin),
                      stdout=out, stderr=err)
        return rc, out.getvalue(), err.getvalue()


# ------------------------------------------------------------------ J1: today's jobs, in full
class J1Today(Made):
    """Recorded at the base, before any change: jobs that name no provider, with a repository file
    that has no `agents` section. Every value is written out, none is read from the code."""
    maxDiff = None

    def jobs(self):
        return {
            "reading": self.reading("review", "explore", "analyze", id="j1-read", budget_usd=28,
                                    tag="t", max_shard_usd=12),
            "writing": self.writing("implement", "mend", id="j1-write"),
            "check": self.writing("implement", id="j1-check", check={
                "commands": [[self.tool, "fast"]], "env": {"CI": "1"}, "rounds": 2})}

    def off(self):
        """The refusals of `test_al4_off_golden.py`'s kind: each verb while the lane is off."""
        job = self.put("job.json", json.dumps(self.jobs()["reading"]))
        verbs = {"run": ["fanout", job, "--yes"], "dry": ["fanout", job, "--dry-run"],
                 "detach": ["fanout", job, "--detach", "--yes"], "plan": ["fanout", "plan", job],
                 "plan json": ["fanout", "plan", job, "--json"], "usage": ["fanout"],
                 "resume": ["fanout", "resume", "j0"], "short": ["fanout", "--budget-usd", "5", "p"],
                 "api": ["api"], "api status": ["api", "status"], "api probe": ["api", "probe"],
                 "api key": ["api", "key", "set"]}
        return {name: list(self.cli(*argv)) for name, argv in verbs.items()}

    def record(self):
        got = {}
        self.ask("schema: agentik.repo/1\nrole: managed\nrelay:\n  anything: 1\n")
        self.ask("schema: agentik.repo/1\nrole: managed\n", "repo")
        for name, obj in self.jobs().items():
            job = self.parse(obj)
            plan = self.plan(job)
            path = self.put(name + ".json", json.dumps(obj))
            seen = self.cli("fanout", "plan", path, "--json")
            got[name] = {"to_obj": mod("job").to_obj(job), "plan": plan,
                         "cli": list(self.cli("fanout", "plan", path)),
                         "json": [seen[0], json.loads(seen[1]), seen[2]]}
        for name, obj in {
                "no budget": self.reading(budget_usd=None), "past the bound": self.reading(
                    budget_usd=31), "no type": self.reading("nosuch"),
                "unlisted": self.writing(repo=self.docs),
                "no branch": self.writing(**{"from": "nosuch"})}.items():
            path = self.put("refused.json", json.dumps(obj))
            got["refused: " + name] = list(self.cli("fanout", "plan", path))
        for name, head in (("off", OFF), ("no api", "local:\n  subagent: x\n")):
            self.put("home/.config/agentik/agents/config.yaml", head)
            got["off: " + name] = self.off()
        os.remove(self.roots.config)
        got["off: no file"] = self.off()
        return self.mask(got)

    def test_jobs_that_name_no_provider_are_as_they_were(self):
        got = self.record()
        self.assertEqual({n.partition(":")[0] if n[:4] == "off:" else n for n in got}, set(TODAY))
        for name in got:
            with self.subTest(name):
                want = TODAY["off" if name[:4] == "off:" else name]
                self.assertEqual(got[name], want)
                self.assertEqual(json.dumps(got[name]), json.dumps(want))    # the keys' order too


TODAY = {}
TODAY['reading'] = \
    {'to_obj': {'schema': 'agentik.fanout.job/1',
                'id': 'j1-read',
                'tag': 't',
                'budget_usd': 28.0,
                'dirs': ['<tmp>/docs'],
                'shards': [{'label': 'part-1', 'type': 'review', 'prompt': 'read it'},
                           {'label': 'part-2', 'type': 'explore', 'prompt': 'read it'},
                           {'label': 'part-3', 'type': 'analyze', 'prompt': 'read it'}],
                'max_shard_usd': 12.0,
                'jobs': 4,
                'timeout_sec': 900},
     'plan': {'id': 'j1-read',
              'budget_usd': 28.0,
              'day_sum_usd': 0.0,
              'worst_usd': 28.0,
              'dirs': ['<tmp>/docs'],
              'shards': [{'label': 'part-1',
                          'type': 'review',
                          'model': 'claude-opus-5-5',
                          'grant_usd': 12.0,
                          'ceiling_usd': 8.888889},
                         {'label': 'part-2',
                          'type': 'explore',
                          'model': 'claude-sonnet-5-5',
                          'grant_usd': 6.0,
                          'ceiling_usd': 4.444444},
                         {'label': 'part-3',
                          'type': 'analyze',
                          'model': 'claude-opus-5-5',
                          'grant_usd': 10.0,
                          'ceiling_usd': 7.407407}],
              'warn': [{'code': 'soft.fanout',
                        'budget_usd': 28.0,
                        'max_fanout_usd': 20.0,
                        'hard_usd': 30.0}]},
     'cli': [0,
             'fan-out j1-read: 3 shards, budget $28.00, worst case $28.00; today $0.00 of $50.00 '
             'spent\n'
             '  warning: a budget of $28.00 is above the fan-out ceiling of $20.00; it runs, up '
             'to the hard bound of $30.00\n'
             '  01 review   claude-opus-5-5          grant $12.00, ceiling $8.89  part-1\n'
             '  02 explore  claude-sonnet-5-5        grant $6.00, ceiling $4.44  part-2\n'
             '  03 analyze  claude-opus-5-5          grant $10.00, ceiling $7.41  part-3\n'
             '  reads <tmp>/docs\n'
             "Console limit: none stated; the two ceilings alone hold a fan-out's spending\n",
             'dry run: the run itself would refuse: agentik agents: no API key is stored at '
             '<tmp>/home/.config/agentik/agents/secrets/k.yaml. At a terminal, run: agentik '
             'agents api key set\n'],
     'json': [2,
              {'schema': 'agentik.fanout/1',
               'plan': {'id': 'j1-read',
                        'budget_usd': 28.0,
                        'day_sum_usd': 0.0,
                        'worst_usd': 28.0,
                        'dirs': ['<tmp>/docs'],
                        'shards': [{'label': 'part-1',
                                    'type': 'review',
                                    'model': 'claude-opus-5-5',
                                    'grant_usd': 12.0,
                                    'ceiling_usd': 8.888889},
                                   {'label': 'part-2',
                                    'type': 'explore',
                                    'model': 'claude-sonnet-5-5',
                                    'grant_usd': 6.0,
                                    'ceiling_usd': 4.444444},
                                   {'label': 'part-3',
                                    'type': 'analyze',
                                    'model': 'claude-opus-5-5',
                                    'grant_usd': 10.0,
                                    'ceiling_usd': 7.407407}],
                        'warn': [{'code': 'soft.fanout',
                                  'budget_usd': 28.0,
                                  'max_fanout_usd': 20.0,
                                  'hard_usd': 30.0}],
                        'probes': {'cli_version': None,
                                   'reader': 'owed',
                                   'writer': 'unneeded',
                                   'check': 'unneeded'},
                        'bound': {'rounds': 1, 'sec': 900, 'ends_by': '<at>'},
                        'key': 'missing'},
               'refusals': [{'schema': 'agentik.fanout.error/1',
                             'code': 'key.none',
                             'fields': {'store': '<tmp>/home/.config/agentik/agents/secrets/k.yaml'},
                             'text': 'agentik agents: no API key is stored at '
                                     '<tmp>/home/.config/agentik/agents/secrets/k.yaml. At a '
                                     'terminal, run: agentik agents api key set',
                             'fix': 'agentik agents fanout --help'}]},
              'agentik agents: no API key is stored at '
              '<tmp>/home/.config/agentik/agents/secrets/k.yaml. At a terminal, run: agentik '
              'agents api key set\n']}
TODAY['writing'] = \
    {'to_obj': {'schema': 'agentik.fanout.job/1',
                'id': 'j1-write',
                'tag': None,
                'budget_usd': 20.0,
                'dirs': [],
                'shards': [{'label': 'part-1', 'type': 'implement', 'prompt': 'read it'},
                           {'label': 'part-2', 'type': 'mend', 'prompt': 'read it'}],
                'max_shard_usd': None,
                'jobs': 4,
                'timeout_sec': 900,
                'repo': '<tmp>/repo',
                'from': 'main'},
     'plan': {'id': 'j1-write',
              'budget_usd': 20.0,
              'day_sum_usd': 0.0,
              'worst_usd': 20.0,
              'dirs': [],
              'shards': [{'label': 'part-1',
                          'type': 'implement',
                          'model': 'claude-opus-5-5',
                          'grant_usd': 15.384615,
                          'ceiling_usd': 11.396011},
                         {'label': 'part-2',
                          'type': 'mend',
                          'model': 'claude-sonnet-5-5',
                          'grant_usd': 4.615385,
                          'ceiling_usd': 3.418803}],
              'write': [{'repo': '<tmp>/repo',
                         'worktree': '<tmp>/repo/.claude/worktrees/j1-write-01',
                         'branch': 'j1-write-01',
                         'from': 'main',
                         'from_sha': '<sha>'},
                        {'repo': '<tmp>/repo',
                         'worktree': '<tmp>/repo/.claude/worktrees/j1-write-02',
                         'branch': 'j1-write-02',
                         'from': 'main',
                         'from_sha': '<sha>'}]},
     'cli': [0,
             'fan-out j1-write: 2 shards, budget $20.00, worst case $20.00; today $0.00 of '
             '$50.00 spent\n'
             '  01 implement claude-opus-5-5          grant $15.38, ceiling $11.40  part-1\n'
             '  02 mend     claude-sonnet-5-5        grant $4.62, ceiling $3.42  part-2\n'
             '  writes <tmp>/repo/.claude/worktrees/j1-write-01, branch j1-write-01 from main at '
             '<sha>\n'
             '  writes <tmp>/repo/.claude/worktrees/j1-write-02, branch j1-write-02 from main at '
             '<sha>\n'
             "Console limit: none stated; the two ceilings alone hold a fan-out's spending\n",
             'dry run: the run itself would refuse: agentik agents: no API key is stored at '
             '<tmp>/home/.config/agentik/agents/secrets/k.yaml. At a terminal, run: agentik '
             'agents api key set\n'],
     'json': [2,
              {'schema': 'agentik.fanout/1',
               'plan': {'id': 'j1-write',
                        'budget_usd': 20.0,
                        'day_sum_usd': 0.0,
                        'worst_usd': 20.0,
                        'dirs': [],
                        'shards': [{'label': 'part-1',
                                    'type': 'implement',
                                    'model': 'claude-opus-5-5',
                                    'grant_usd': 15.384615,
                                    'ceiling_usd': 11.396011},
                                   {'label': 'part-2',
                                    'type': 'mend',
                                    'model': 'claude-sonnet-5-5',
                                    'grant_usd': 4.615385,
                                    'ceiling_usd': 3.418803}],
                        'write': [{'repo': '<tmp>/repo',
                                   'worktree': '<tmp>/repo/.claude/worktrees/j1-write-01',
                                   'branch': 'j1-write-01',
                                   'from': 'main',
                                   'from_sha': '<sha>'},
                                  {'repo': '<tmp>/repo',
                                   'worktree': '<tmp>/repo/.claude/worktrees/j1-write-02',
                                   'branch': 'j1-write-02',
                                   'from': 'main',
                                   'from_sha': '<sha>'}],
                        'probes': {'cli_version': None,
                                   'reader': 'owed',
                                   'writer': 'owed',
                                   'check': 'unneeded'},
                        'bound': {'rounds': 1, 'sec': 900, 'ends_by': '<at>'},
                        'key': 'missing'},
               'refusals': [{'schema': 'agentik.fanout.error/1',
                             'code': 'key.none',
                             'fields': {'store': '<tmp>/home/.config/agentik/agents/secrets/k.yaml'},
                             'text': 'agentik agents: no API key is stored at '
                                     '<tmp>/home/.config/agentik/agents/secrets/k.yaml. At a '
                                     'terminal, run: agentik agents api key set',
                             'fix': 'agentik agents fanout --help'}]},
              'agentik agents: no API key is stored at '
              '<tmp>/home/.config/agentik/agents/secrets/k.yaml. At a terminal, run: agentik '
              'agents api key set\n']}
TODAY['check'] = \
    {'to_obj': {'schema': 'agentik.fanout.job/1',
                'id': 'j1-check',
                'tag': None,
                'budget_usd': 20.0,
                'dirs': [],
                'shards': [{'label': 'part-1', 'type': 'implement', 'prompt': 'read it'}],
                'max_shard_usd': None,
                'jobs': 4,
                'timeout_sec': 900,
                'repo': '<tmp>/repo',
                'from': 'main',
                'check': {'commands': [['<tmp>/bin/tool', 'fast']],
                          'env': {'CI': '1'},
                          'rounds': 2,
                          'jobs': 1}},
     'plan': {'id': 'j1-check',
              'budget_usd': 20.0,
              'day_sum_usd': 0.0,
              'worst_usd': 20.0,
              'dirs': [],
              'shards': [{'label': 'part-1',
                          'type': 'implement',
                          'model': 'claude-opus-5-5',
                          'grant_usd': 20.0,
                          'ceiling_usd': 14.814815}],
              'write': {'repo': '<tmp>/repo',
                        'worktree': '<tmp>/repo/.claude/worktrees/j1-check',
                        'branch': 'j1-check',
                        'from': 'main',
                        'from_sha': '<sha>'},
              'check': {'wall_sec': 600,
                        'memory_mb': 4096,
                        'rounds': 2,
                        'jobs': 1,
                        'env': ['CI'],
                        'bound_sec': 3600,
                        'shards': [[['<tmp>/bin/tool', 'fast']]]}},
     'cli': [0,
             'fan-out j1-check: 1 shard, budget $20.00, worst case $20.00; today $0.00 of $50.00 '
             'spent\n'
             '  01 implement claude-opus-5-5          grant $20.00, ceiling $14.81  part-1\n'
             '  writes <tmp>/repo/.claude/worktrees/j1-check, branch j1-check from main at '
             '<sha>\n'
             '  check: 2 rounds, each command up to 600 s and 4096 MB, 1 at once, no network; '
             'the job ends within 3600 s\n'
             '  check sets CI\n'
             '  01 checks <tmp>/bin/tool fast\n'
             "Console limit: none stated; the two ceilings alone hold a fan-out's spending\n",
             "check: the probe's check pass is owed here; the run makes it first and refuses the "
             'job where it fails.\n'
             'dry run: the run itself would refuse: agentik agents: no API key is stored at '
             '<tmp>/home/.config/agentik/agents/secrets/k.yaml. At a terminal, run: agentik '
             'agents api key set\n'],
     'json': [2,
              {'schema': 'agentik.fanout/1',
               'plan': {'id': 'j1-check',
                        'budget_usd': 20.0,
                        'day_sum_usd': 0.0,
                        'worst_usd': 20.0,
                        'dirs': [],
                        'shards': [{'label': 'part-1',
                                    'type': 'implement',
                                    'model': 'claude-opus-5-5',
                                    'grant_usd': 20.0,
                                    'ceiling_usd': 14.814815}],
                        'write': {'repo': '<tmp>/repo',
                                  'worktree': '<tmp>/repo/.claude/worktrees/j1-check',
                                  'branch': 'j1-check',
                                  'from': 'main',
                                  'from_sha': '<sha>'},
                        'check': {'wall_sec': 600,
                                  'memory_mb': 4096,
                                  'rounds': 2,
                                  'jobs': 1,
                                  'env': ['CI'],
                                  'bound_sec': 3600,
                                  'shards': [[['<tmp>/bin/tool', 'fast']]]},
                        'probes': {'cli_version': None,
                                   'reader': 'owed',
                                   'writer': 'owed',
                                   'check': 'owed'},
                        'bound': {'rounds': 1, 'sec': 3600, 'ends_by': '<at>'},
                        'key': 'missing'},
               'refusals': [{'schema': 'agentik.fanout.error/1',
                             'code': 'key.none',
                             'fields': {'store': '<tmp>/home/.config/agentik/agents/secrets/k.yaml'},
                             'text': 'agentik agents: no API key is stored at '
                                     '<tmp>/home/.config/agentik/agents/secrets/k.yaml. At a '
                                     'terminal, run: agentik agents api key set',
                             'fix': 'agentik agents fanout --help'}]},
              "check: the probe's check pass is owed here; the run makes it first and refuses "
              'the job where it fails.\n'
              'agentik agents: no API key is stored at '
              '<tmp>/home/.config/agentik/agents/secrets/k.yaml. At a terminal, run: agentik '
              'agents api key set\n']}
TODAY['refused: no budget'] = \
    [2,
     '',
     'agentik agents: the job\'s budget_usd is wrong: missing. Nothing ran; "agentik agents '
     'fanout --help" gives the job form.\n']
TODAY['refused: past the bound'] = \
    [2,
     '',
     "agentik agents: a budget of $31.00 is past the fan-out's hard bound of $30.00, 1.5 times "
     'its ceiling of $20.00. Nothing ran; lower the budget.\n']
TODAY['refused: no type'] = \
    [2,
     '',
     'agentik agents: nosuch is not a shard type; the types are review, explore, analyze, '
     'design, implement and mend. Nothing ran.\n']
TODAY['refused: unlisted'] = \
    [2,
     '',
     'agentik agents: <tmp>/docs is not a repo the writing type may write (unlisted); '
     'api.write_repos lists each by its top. Nothing ran.\n']
TODAY['refused: no branch'] = \
    [2,
     '',
     'agentik agents: nosuch is not a local branch of <tmp>/repo. Nothing ran; name one in the '
     "job's from.\n"]
# the same with `enabled: false`, with no `api` key and with no file
OFF_JSON = (
    '{"code": "off", "fields": {"config": "~/.config/agentik/agents/config.yaml", "verb":'
    ' "fanout"}, "fix": "agentik agents api status", "schema": "agentik.fanout.error/1", '
    '"text": "agentik agents fanout: the API lane is off on this machine. To turn it on, '
    'add \\"api:\\" and, indented under it, \\"enabled: true\\" to ~/.config/agentik/agents/c'
    'onfig.yaml; then \\"agentik agents api status\\" lists the steps left."}\n'
)
OFF_WORDS = (
    'agentik agents %s: the API lane is off on this machine. To turn it on, add "api:" '
    'and, indented under it, "enabled: true" to ~/.config/agentik/agents/config.yaml; '
    'then "agentik agents api status" lists the steps left.\n'
)
TODAY["off"] = {
    'run': [2, '', OFF_WORDS % 'fanout'],
    'dry': [2, '', OFF_WORDS % 'fanout'],
    'detach': [2, '', OFF_WORDS % 'fanout'],
    'plan': [2, '', OFF_WORDS % 'fanout'],
    'plan json': [2, OFF_JSON, OFF_WORDS % 'fanout'],
    'usage': [2, '', OFF_WORDS % 'fanout'],
    'resume': [2, '', OFF_WORDS % 'fanout'],
    'short': [2, '', OFF_WORDS % 'fanout'],
    'api': [2, '', OFF_WORDS % 'api'],
    'api status': [2, '', OFF_WORDS % 'api status'],
    'api probe': [2, '', OFF_WORDS % 'api probe'],
    'api key': [2, '', OFF_WORDS % 'api key set'],
}


# ------------------------------------------------------------------ J2: the bundle's import
class J2Import(Made):
    def test_the_reader_is_imported_only_where_a_repository_file_is_read(self):
        self.user(ON, endpoint())
        code = ("import json, os, sys\nfrom types import SimpleNamespace as NS\n"
                "sys.path.insert(0, %r)\nimport agents_plug, agents_providers\n"
                "from apilane import choose, cli, config, fanout, job, report\n"
                "roots = NS(**json.loads(sys.argv[1]))\nasked = json.loads(sys.argv[2])\n"
                "seen = lambda: 'agentik_core' in sys.modules\nout = [seen()]\n"
                "for folder in sys.argv[3:]:\n    os.chdir(folder)\n"
                "    fanout.plan(job.from_obj(asked), lane=config.lane(roots), roots=roots)\n"
                "    out.append(seen())\n"
                "import agentik_core\nprint(json.dumps([out, agentik_core.__file__]))\n" % LIB)
        self.ask("agents:\n  provider: box\n")
        bare = self.folder("bare")
        self.folder("bare/.git")
        run = subprocess.run([sys.executable, "-I", "-B", "-c", code, json.dumps(vars(self.roots)),
                              json.dumps(self.reading()), bare, self.here],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        seen, where = json.loads(run.stdout)
        self.assertEqual(seen, [False, False, True])
        self.assertEqual(os.path.realpath(where),
                         os.path.join(LIB, "_vendor", "agentik_core", "__init__.py"))


# ------------------------------------------------------------------ J3: the order of choice
class J3Choice(Made):
    ALL = tuple(endpoint(n, model="m-" + n) for n in ("a", "b", "c"))

    def setUp(self):
        super().setUp()
        self.user(ON, *self.ALL)

    def chosen(self, obj):
        return [(s.get("provider"), s.get("chosen_by")) for s in self.plan(obj)["shards"]]

    def test_the_jobs_key(self):
        job = mod("job")
        got = self.parse(self.reading(provider="a"))
        self.assertEqual(got.provider, "a")
        self.assertEqual(job.to_obj(got)["provider"], "a")
        self.assertEqual(job.from_obj(job.to_obj(got)), got)
        self.assertNotIn("provider", job.to_obj(self.parse(self.reading())))
        for value, why in ((3, "kind"), (["a"], "kind"), (True, "kind"), ("", "empty")):
            with self.subTest(value), self.assertRaises(job.JobError) as e:
                self.parse(self.reading(provider=value))
            self.assertEqual((e.exception.code, e.exception.fields),
                             ("job.shape", {"field": "provider", "why": why}))
        with self.assertRaises(job.JobError) as e:
            job.from_obj(dict(self.reading(), provider=None))
        self.assertEqual(e.exception.fields, {"field": "provider", "why": "kind"})

    def test_each_step_alone_and_against_the_next(self):
        self.assertEqual(self.chosen(self.reading()), [(None, None)])
        path = self.ask("agents:\n  provider: c\n")
        self.assertEqual(self.chosen(self.reading()), [("c", path + ":2")])
        self.ask("agents:\n  types:\n    review: b\n")
        self.assertEqual(self.chosen(self.reading()), [("b", path + ":3")])
        self.ask("agents:\n  provider: c\n  types:\n    review: b\n")
        self.assertEqual(self.chosen(self.reading("review", "explore")),
                         [("b", path + ":4"), ("c", path + ":2")])
        self.assertEqual(self.chosen(self.reading("review", "explore", provider="a")),
                         [("a", "job"), ("a", "job")])

    def test_which_repository_is_asked(self):
        docs = self.ask("agents:\n  provider: a\n", "docs")
        self.folder("docs/.git")
        self.assertEqual(self.chosen(self.reading()), [(None, None)], "a folder of dirs was asked")
        repo = self.ask("agents:\n  provider: b\n", "repo")
        here = self.ask("agents:\n  provider: c\n")
        self.assertEqual(self.chosen(self.writing()), [("b", repo + ":2")])
        os.chdir(self.folder("here/deep/er"))
        self.assertEqual(self.chosen(self.reading()), [("c", here + ":2")])
        tree = self.put("tree/.git", "gitdir: /made-up\n")      # a linked worktree's own file
        self.ask("agents:\n  provider: a\n", "tree")
        os.chdir(os.path.dirname(tree))
        self.assertEqual(self.chosen(self.reading())[0][0], "a")
        os.chdir(self.tmp)                                      # in no checkout
        self.ask("agents:\n  provider: a\n", ".")
        self.assertEqual(self.chosen(self.reading()), [(None, None)])
        self.assertTrue(docs)

    def test_a_type_no_job_type_has(self):
        path = self.ask("agents:\n  types:\n    review: a\n    reveiw: b\n")
        self.assertEqual(self.refused(self.reading()), (
            "provider.type", {"path": path, "line": 4, "type": "reveiw"}))
        self.assertIn(path + ":4 ", mod("messages").say("provider.type", path=path, line=4,
                                                        type="reveiw"))

    def test_a_name_that_is_not_declared_names_the_file_that_asked(self):
        for text, by in (("agents:\n  provider: nosuch\n", ":2"),
                         ("agents:\n  types:\n    review: nosuch\n", ":3")):
            path = self.ask(text)
            code, fields = self.refused(self.reading())
            self.assertEqual((code, fields), ("provider.undeclared", {
                "name": "'nosuch'", "by": path + by, "config": self.roots.config}))
            said = mod("messages").say(code, **fields)
            self.assertIn(path + by, said)
            self.assertIn(self.roots.config, said)
        self.assertEqual(self.refused(self.reading(provider="nosuch"))[1]["by"], "job")

    def test_a_repository_file_that_cannot_be_read_is_not_passed_over(self):
        path = os.path.join(self.here, CONFIG)
        outside = self.put("outside/agentik/config.yaml", "agents:\n  provider: a\n")

        def folder():
            os.makedirs(path)

        def out():
            os.symlink(os.path.dirname(os.path.dirname(outside)), os.path.join(self.here, ".claude"))

        def dangling():
            os.symlink(self.tmp + "/gone", os.path.join(self.here, ".claude"))
        cases = {"a flow value": (lambda: self.ask("agents: {provider: a}\n"), 1),
                 "another key": (lambda: self.ask("agents:\n  provider: a\n  url: x\n"), 3),
                 "an unknown section": (lambda: self.ask("nosuch:\n  a: b\n"), 1),
                 "a folder": (folder, None), "a link out": (out, None),
                 "a dangling link": (dangling, None)}
        for name, (make, line) in cases.items():
            with self.subTest(name):
                at = os.path.join(self.here, ".claude")
                os.unlink(at) if os.path.islink(at) else shutil.rmtree(at, True)
                make()
                code, fields = self.refused(self.reading())
                self.assertEqual((code, fields["path"], fields["line"]),
                                 ("provider.file", path, line))
                self.assertEqual(self.chosen(self.reading(provider="b")), [("b", "job")])

    def test_the_harnesss_variable_and_the_routers_default_declare_nothing(self):
        made = {"box": {"kind": "endpoint", "url": "http://other.example:1", "model": "x"},
                "a": {"kind": "endpoint", "url": "http://other.example:1", "model": "x"}}
        with mock.patch.dict(os.environ, {"AGENTROUTE_BACKENDS": json.dumps(made)}):
            self.assertEqual(self.refused(self.reading(provider="box"))[0], "provider.undeclared")
            self.assertEqual(self.plan(self.reading(provider="a"))["shards"][0]["model"], "m-a")
        self.put("home/.config/agentik/agents/config.yaml",
                 ON + "local_default: a\nproviders:\n" + self.ALL[0])
        self.assertEqual(self.chosen(self.reading()), [(None, None)])

    def test_a_strangers_file_opens_nothing_and_its_text_is_escaped(self):
        marker = self.put("marker", "x")
        opened, on = [], [True]

        def hook(event, args):
            if on[0] and event == "open":
                opened.append(str(args[0]))
        sys.addaudithook(hook)
        try:
            for name in (marker, "../../marker", "http://server.example/x", KEY_VAR):
                self.ask("agents:\n  provider: '%s'\n" % name)
                self.assertEqual(self.refused(self.reading())[0], "provider.undeclared")
        finally:
            on[0] = False
        self.assertTrue(any(p.endswith(CONFIG) for p in opened))
        self.assertNotIn(marker, [os.path.realpath(p) for p in opened])
        self.ask('agents:\n  provider: "\\u001b[31mred\\u009b\\u202e' + "x" * 500 + '"\n')
        code, fields = self.refused(self.reading())
        said = mod("messages").say(code, **fields)
        self.assertTrue(all(c.isprintable() for c in said), ascii(said))
        self.assertIn("\\x1b[31mred", said)
        self.assertLess(len(said), 600)
        plan, _refs = self.listed(self.reading())
        self.assertTrue(plan["shards"][0]["provider"].isprintable())

    def test_a_folders_name_is_escaped_too(self):
        here = self.folder("odd\x1b[2Jname")
        self.folder("odd\x1b[2Jname/.git")
        self.ask("agents:\n  provider: a\n", "odd\x1b[2Jname")
        os.chdir(here)
        plan = self.plan(self.reading())
        self.assertTrue(plan["shards"][0]["chosen_by"].isprintable())

    def test_a_fault_of_the_users_file_is_said(self):
        self.put("home/.config/agentik/agents/config.yaml", ON + "providers: box\n")
        self.assertEqual(self.refused(self.reading(provider="box"))[0], "config.fault")

    def test_a_resumed_job_keeps_its_provider(self):
        """`resume.plan`'s object, from a stopped job's records, with a budget and with none."""
        sha = subprocess.run(["git", "-C", self.repo, "rev-parse", "main"], check=True,
                             capture_output=True, text=True).stdout.strip()
        for n, (budget, want) in enumerate(((None, None), (1, 1.0))):
            job = self.parse(self.writing(id="r%d" % n, provider="a", budget_usd=budget))
            at = "home/.local/state/agentik-agents/api/fanouts/%s/" % job.id
            folder = mod("runs").folder(self.roots, job.id)
            self.assertEqual(os.path.realpath(os.path.dirname(os.path.join(self.tmp, at, "x"))),
                             os.path.realpath(folder))
            self.put(at + "job.json", json.dumps(mod("job").to_obj(job)))
            self.put(at + "start.json", json.dumps({
                "schema": mod("runs").START_SCHEMA, "id": job.id, "pid": 1, "pid_started": "x",
                "session": "none", "budget_usd": budget}))
            new, info = mod("resume").plan(self.roots, job.id, alive=lambda *_a: False)
            got = self.parse(new)
            self.assertEqual((got.provider, got.budget_usd, info["budget_usd"], info["base"]),
                             ("a", want, want, sha))
            self.assertTrue(mod("cli")._resume_lines(info))
            self.assertEqual(self.chosen(got), [("a", "job")])

    def test_the_detached_child_chooses_the_same(self):
        """The child plans from the text it is handed, in the folder and the variables it inherits."""
        self.ask("agents:\n  provider: c\n  types:\n    review: b\n")
        self.ask("agents:\n  provider: a\n", "repo")
        plans = self.put("child.py", (
            "import json, sys\nfrom types import SimpleNamespace as NS\nsys.path.insert(0, %r)\n"
            "from apilane import config, fanout, job\nroots = NS(**json.loads(sys.argv[1]))\n"
            "plan = fanout.plan(job.load('-'), lane=config.lane(roots), roots=roots)\n"
            "json.dump(plan, open(sys.argv[2], 'w'))\n" % LIB))
        for obj in (self.reading("review", "explore", budget_usd=20), self.writing(),
                    self.reading(id="j-own", provider="a", budget_usd=None)):
            with self.subTest(obj["id"]):
                job, said = self.parse(obj), os.path.join(self.tmp, obj["id"] + ".plan")
                rc = mod("cli").detach_run(
                    job, self.roots, io.StringIO(), lambda _t: None, False,
                    child=[sys.executable, "-I", "-B", plans, json.dumps(vars(self.roots)), said])
                self.assertEqual(rc, 2)         # it ended with no start record: it only planned
                with open(said) as fh:
                    child = json.load(fh)
                self.assertEqual(child, json.loads(json.dumps(self.plan(job))))
                self.assertTrue(all(s["chosen_by"] for s in child["shards"]))


# ------------------------------------------------------------------ J4, J5: the plan, the budget
class J4Plan(Made):
    maxDiff = None

    def setUp(self):
        super().setUp()
        self.user(ON, endpoint(max_total_tokens=200000, models={"explore": "made-up-7b"}),
                  endpoint("paid").replace("endpoint", "anthropic").split("    url")[0])

    def test_an_endpoint_jobs_plan(self):
        path = self.ask("agents:\n  provider: box\n")
        plan = self.plan(self.reading("review", "explore", max_shard_usd=3))
        self.assertEqual(plan, {
            "id": "j-read", "dirs": [self.docs], "kind": "endpoint",
            "unused": {"budget_usd": 20.0, "max_shard_usd": 3.0},
            "shards": [
                {"label": "part-1", "type": "review", "model": "made-up-32b",
                 "max_total_tokens": 200000, "provider": "box", "chosen_by": path + ":2"},
                {"label": "part-2", "type": "explore", "model": "made-up-7b",
                 "max_total_tokens": 200000, "provider": "box", "chosen_by": path + ":2"}]})
        self.assertEqual(mod("messages").plan(plan, mod("config").lane(self.roots)).split("\n"), [
            "fan-out j-read: 2 shards on a provider with no price: no money is reserved or counted",
            "  not used, since the provider has no price: budget_usd $20.00, max_shard_usd $3.00",
            "  01 review   made-up-32b              up to 200000 tokens a turn  part-1",
            "     provider box, chosen by %s:2" % path,
            "  02 explore  made-up-7b               up to 200000 tokens a turn  part-2",
            "     provider box, chosen by %s:2" % path,
            "  reads " + self.docs])

    def test_several_endpoints_in_one_job(self):
        self.user(ON, endpoint(), endpoint("two", model="other"))
        self.ask("agents:\n  provider: box\n  types:\n    explore: two\n")
        self.assertEqual([s["model"] for s in self.plan(
            self.reading("review", "explore"))["shards"]], ["made-up-32b", "other"])

    def test_a_key_billed_job_a_repository_chose_is_shown(self):
        path = self.ask("agents:\n  types:\n    review: paid\n")
        plan = self.plan(self.reading("review", "explore"))
        self.assertEqual([(s["provider"], s["chosen_by"]) for s in plan["shards"]],
                         [("paid", path + ":3"), ("anthropic", "default")])
        self.assertTrue(all(s["grant_usd"] > 0 for s in plan["shards"]))
        self.assertNotIn("kind", plan)
        text = mod("messages").plan(plan, mod("config").lane(self.roots))
        self.assertIn("     provider paid, chosen by %s:3\n" % path, text)
        self.assertIn("     provider anthropic, chosen by default\n", text)

    def test_both_kinds_in_one_job_are_refused(self):
        self.ask("agents:\n  types:\n    review: box\n")
        code, fields = self.refused(self.reading("review", "explore"))
        self.assertEqual((code, fields), ("provider.kinds", {"anthropic": "anthropic",
                                                             "endpoint": "box"}))
        self.assertIn("split it into two jobs", mod("messages").say(code, **fields))
        plan, codes = self.listed(self.reading("review", "explore"))
        self.assertEqual((plan["kind"], codes), ("mixed", ["provider.kinds"]))

    def test_a_job_with_no_budget(self):
        self.assertNotIn("unused", self.plan(self.reading(provider="box", budget_usd=None)))
        for name in ("anthropic", "paid"):
            with self.subTest(name):
                obj = self.reading(provider=name, budget_usd=None)
                self.assertEqual(self.refused(obj), ("job.shape", {
                    "field": "budget_usd", "why": "missing"}))
                self.assertEqual(self.listed(obj)[1], ["job.shape"])
        with self.assertRaises(mod("job").JobError) as e:
            self.parse(self.reading(budget_usd=None))
        self.assertEqual(e.exception.fields, {"field": "budget_usd", "why": "missing"})


# ------------------------------------------------------------------ J6: the plan's refusals
class J6Refusals(Made):
    def refusal(self, code, *words, obj=None, **keys):
        """The one refusal of a job on `box`, its code and its text's words; no value in it."""
        self.user(ON, endpoint(**keys))
        got, fields = self.refused(obj or self.reading(provider="box"))
        self.assertEqual(got, code)
        said = mod("messages").say(got, **fields)
        self.assertNotIn("?", said)
        for word in words:
            self.assertIn(word, said)
        for value in (SECRET, HEADER, "short-1", "short-2"):
            self.assertNotIn(value, said + repr(fields))
        self.assertEqual(self.listed(obj or self.reading(provider="box"))[1], [code])
        return fields

    def test_a_misdeclared_provider(self):
        self.refusal("provider.misdeclared", "box", "nosuch", nosuch="x")
        self.refusal("provider.misdeclared", "MADE_UP_UNSET", credential_env="MADE_UP_UNSET")
        with mock.patch.dict(os.environ, {KEY_VAR: SECRET + " "}):
            self.refusal("provider.misdeclared", KEY_VAR, credential_env=KEY_VAR)
        self.refusal("provider.misdeclared", "url", url="http://127.1:9000")

    def test_a_loopback_url_on_linux(self):
        with mock.patch.object(mod("wall"), "backend", lambda: "bwrap"):
            for host in ("127.0.0.1", "localhost", "'[::1]'"):
                url = "http://%s:9000" % host.strip("'")
                self.refusal("provider.linux", "box", "Linux", url=url)
            self.user(ON, endpoint())
            self.assertEqual(self.plan(self.reading(provider="box"))["kind"], "endpoint")
        with mock.patch.object(mod("wall"), "backend", lambda: "sandbox-exec"):
            self.user(ON, endpoint(url="http://127.0.0.1:9000"))
            self.assertEqual(self.plan(self.reading(provider="box"))["kind"], "endpoint")

    def test_a_compat_proxy(self):
        self.refusal("provider.compat", "box", "compat_proxy", compat_proxy=True)
        self.user(ON, endpoint(compat_proxy=False))
        self.assertEqual(self.plan(self.reading(provider="box"))["kind"], "endpoint")

    def test_a_secret_too_short_to_look_for(self):
        for value in ("short-1", "Bearer short-2"):
            with mock.patch.dict(os.environ, {KEY_VAR: value}):
                self.refusal("provider.short", "box", "8 characters", credential_env=KEY_VAR)
        with mock.patch.dict(os.environ, {HEAD_VAR: "short-1"}):
            self.refusal("provider.short", "box", headers_env={"X-Made-Up": HEAD_VAR})
        with mock.patch.dict(os.environ, {KEY_VAR: "eight-ch"}):
            self.user(ON, endpoint(credential_env=KEY_VAR, headers_env={"X-Made-Up": HEAD_VAR}))
            self.assertEqual(self.plan(self.reading(provider="box"))["kind"], "endpoint")

    def test_fable_on_an_endpoint(self):
        obj = self.reading(provider="box")
        obj["shards"][0]["fable"] = True
        self.refusal("provider.fable", "box", "part-1", "Fable", obj=obj)

    def test_every_refusal_is_listed_in_order(self):
        self.user(ON, endpoint(url="http://127.0.0.1:9000", compat_proxy=True,
                               credential_env=KEY_VAR), endpoint("bad", nosuch="x"))
        self.ask("agents:\n  provider: box\n  types:\n    mend: nosuch\n    nosuch: box\n", "repo")
        obj = self.writing("implement", "mend", "implement", repo=self.repo, **{"from": "gone"})
        obj["shards"][0]["fable"] = True
        with mock.patch.object(mod("wall"), "backend", lambda: "bwrap"), \
                mock.patch.dict(os.environ, {KEY_VAR: "short-1"}):
            plan, codes = self.listed(obj)
        self.assertEqual(codes, ["provider.type", "provider.linux", "provider.compat",
                                 "provider.short", "provider.fable", "provider.undeclared",
                                 "write.from"])
        self.assertEqual(plan["kind"], "unknown")
        self.assertEqual(self.listed(self.reading(provider="bad"))[1], ["provider.misdeclared"])


# ------------------------------------------------------------------ J7, J8: the switch, the money
class J7Switch(Made):
    def setUp(self):
        super().setUp()
        self.mark = os.path.join(self.tmp, "sops-ran")
        os.chmod(self.put("stubs/sops", "#!/bin/sh\n: > '%s'\nexit 1\n" % self.mark), 0o755)
        patch = mock.patch.dict(os.environ, {
            "PATH": os.path.join(self.tmp, "stubs") + os.pathsep + os.environ.get("PATH", "")})
        patch.start()
        self.addCleanup(patch.stop)
        self.user(OFF, endpoint())

    def asked(self, obj, *argv):
        return self.cli("fanout", "plan", self.put("job.json", json.dumps(obj)), *argv)

    def test_an_endpoint_jobs_plan_passes_and_never_asks_for_the_key(self):
        never = mock.Mock(side_effect=AssertionError("the key was asked for"))
        key = mod("key")
        with mock.patch.multiple(key, missing=never, present=never, load=never):
            for obj in (self.reading(provider="box", budget_usd=None),
                        self.writing(provider="box", budget_usd=None)):
                rc, out, err = self.asked(obj)
                self.assertEqual((rc, err), (0, ""))
                self.assertIn("provider box, chosen by the job", out)
                rc, out, err = self.asked(obj, "--json")
                got = json.loads(out)
                self.assertEqual((rc, got["refusals"], err), (0, [], ""))
                self.assertEqual((got["plan"]["kind"], got["plan"]["key"]),
                                 ("endpoint", "unneeded"))
        self.assertFalse(os.path.exists(self.mark))

    def test_a_key_billed_job_is_refused_as_off(self):
        want = mod("messages").say("lane.off", config=self.roots.config)
        for obj in (self.reading(), self.reading(provider="anthropic")):
            rc, out, err = self.asked(obj)
            self.assertEqual((rc, out, err), (2, "", want + "\n"))
            got = json.loads(self.asked(obj, "--json")[1])
            self.assertEqual(got["refusals"][0]["code"], "lane.off")

    def test_the_api_verbs_keep_todays_answer(self):
        for argv in (["api"], ["api", "status"], ["api", "probe"], ["api", "key", "set"]):
            with self.subTest(argv):
                self.assertEqual(self.mask(list(self.cli(*argv))), TODAY["off"][" ".join(
                    argv[:2])])

    def test_with_no_endpoint_the_fan_out_is_off_as_today(self):
        job = self.put("job.json", json.dumps(self.reading(provider="box", budget_usd=None)))
        for providers in ((), (endpoint("paid").replace("endpoint", "anthropic").split(
                "    url")[0],)):
            self.user(OFF, *providers)
            self.assertEqual(self.mask(list(self.cli("fanout", "plan", job))),
                             TODAY["off"]["plan"])

    def test_a_repository_the_users_file_does_not_list(self):
        code, fields = self.refused(self.writing(provider="box", repo=self.docs))
        self.assertEqual((code, fields["why"]), ("write.repo", "unlisted"))
        self.user(OFF, endpoint(), repos=False)
        self.assertEqual(self.refused(self.writing(provider="box"))[0], "write.off")

    def test_no_sum_and_no_floor_is_read(self):
        os.makedirs(self.roots.state)
        with open(os.path.join(self.roots.state, "usage.jsonl"), "w") as fh:
            fh.write(json.dumps({"kind": "reserve", "fanout": "j-read", "budget_usd": 9e9,
                                 "day": "2026-01-01"}) + "\nnot json\n")
        never = mock.Mock(side_effect=AssertionError("a sum or a floor was read"))
        with mock.patch.multiple(mod("ledger"), day=never, month=never), \
                mock.patch.object(mod("month"), "notices", never), \
                mock.patch.object(mod("types"), "floor", never), \
                mock.patch.object(mod("runs"), "logged", never):
            plan = self.plan(self.reading(provider="box", budget_usd=0.01))
            rc, out, _err = self.asked(self.reading(provider="box", budget_usd=1e6), "--json")
        self.assertEqual(plan["unused"], {"budget_usd": 0.01})
        self.assertEqual((rc, json.loads(out)["refusals"]), (0, []))
        for key in ("budget_usd", "day_sum_usd", "worst_usd", "month", "warn", "raised"):
            self.assertNotIn(key, plan)


# ------------------------------------------------------------------ J9: a run is refused whole
class J9Unbuilt(Made):
    def test_a_run_on_an_endpoint_ends_before_anything_is_done(self):
        self.user(ON, endpoint())
        job = self.put("job.json", json.dumps(self.reading(provider="box", budget_usd=None)))
        never = mock.Mock(side_effect=AssertionError("something ran"))
        parts = dict.fromkeys(("find_claude", "probe_ensure", "key_load", "key_present", "run",
                               "started", "alive"), never)
        want = mod("messages").say("provider.unbuilt", id="j-read")
        with mock.patch.multiple(mod("key"), missing=never, load=never):
            for argv in ([], ["--yes"], ["--detach", "--yes"]):
                with self.subTest(argv):
                    self.assertEqual(self.cli("fanout", job, *argv, **parts), (2, "", want + "\n"))
            rc, out, err = self.cli("fanout", job, "--yes", "--json", **parts)
            self.assertEqual((rc, err), (2, want + "\n"))
            self.assertEqual(json.loads(out)["code"], "provider.unbuilt")
            with self.assertRaises(mod("fanout").FanoutError) as got:
                mod("fanout").run(self.parse(self.reading(provider="box")), roots=self.roots,
                                  lane=mod("config").lane(self.roots), session="s",
                                  claude="/made-up/claude", run_shard=never, wrap=never, key=never,
                                  ensure_probe=never, started=never, check_probe=never)
        self.assertEqual(got.exception.code, "provider.unbuilt")
        self.assertFalse(os.path.lexists(self.roots.state))


if __name__ == "__main__":
    unittest.main()
