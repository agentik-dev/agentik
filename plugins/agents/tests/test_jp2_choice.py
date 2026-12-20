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


if __name__ == "__main__":
    unittest.main()
