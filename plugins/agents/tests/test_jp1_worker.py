#!/usr/bin/python3
"""Row s2-agents-job-provider, packet P2a: the job runner's worker takes a provider (W1 to W10).

    /usr/bin/python3 tests/test_jp1_worker.py [Class]

No test starts the real CLI or a model, sends a byte off the machine or reads the live home: the
CLI is a stub written here, every home is a temp folder or a made-up path, every stub listener
takes a loopback port from the system, and every key is made up.
"""
import hashlib
import importlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace as NS
from unittest import mock

sys.dont_write_bytecode = True
REPO = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(REPO, "plugin", "lib"))
import test_al2_wall as al2  # noqa: E402  (its real interpreter)
from _timing import scaled  # noqa: E402


def mod(name):
    return importlib.import_module("apilane." + name)


# ------------------------------------------------------------------ W1: today's worker, in full
# Every value below is written out: none is read from the code under test. The two long texts of
# a type, its role and the review's schema, are held by their sha256.
DENIED = ("~/.ssh/**", "~/.gnupg/**", "~/.aws/**", "~/.config/gh/**", "~/.kube/**",
          "~/.docker/**", "~/.netrc", "~/.config/claude-code/**", "~/.claude/**",
          "~/.claude.json", "~/.config/sops/**", "~/.git-credentials", "~/.npmrc", "~/.pypirc",
          "~/.config/gcloud/**", "~/.password-store/**", "~/.local/share/keyrings/**",
          "//proc/**")
READER = ["--tools", "Read,Grep,Glob", "--allowedTools", "Read", "Grep", "Glob",
          "--disallowedTools"] + ["%s(%s)" % (t, p) for p in DENIED
                                  for t in ("Read", "Grep", "Glob")]
WRITER = ["--tools", "Read,Edit", "--allowedTools", "Read", "Edit",
          "--disallowedTools"] + ["%s(%s)" % (t, p) for p in DENIED for t in ("Read", "Edit")] \
    + ["Write", "Bash", "WebFetch", "WebSearch", "Agent", "Task"]
SCHEMA_SHA = "35dc62fa9c0f82023c431b17bf928a2b80c4d817787b45bba643d71d008be93b"
ROLE_SHA = {
    "review": "1ade439ffd3beae39bd5a5129e5c7eef3fe84c0740e30917549e79bbb24e1884",
    "explore": "46d90d0baa6500d53e1438074c2c052994f3f4b41144292c67f3deaecdfde1a4",
    "analyze": "1e52e9412ab58cff7a66edfcdf87f58bfb26c115bfd5137962e4fe0fac0a7d26",
    "design": "30a88f95a8f24c4fe9c785da0b888d472efd93bf9ac6ace85541c2559b4f001e",
    "writer": "2603ab7779581c81dfa0bba986453ceda9bc33ad9ce31bf35ebfe680cfce53df",
}
# (type, fable): its tools' flags, the model, the effort, its role's name in ROLE_SHA
TYPES = {
    ("review", False): (READER, "claude-opus-5-6", "medium", "review"),
    ("review", True): (READER, "claude-fable-5-2", "medium", "review"),
    ("explore", False): (READER, "claude-sonnet-5-5", "low", "explore"),
    ("analyze", False): (READER, "claude-opus-5-6", "high", "analyze"),
    ("analyze", True): (READER, "claude-fable-5-2", "xhigh", "analyze"),
    ("design", False): (READER, "claude-opus-5-6", "high", "design"),
    ("design", True): (READER, "claude-fable-5-2", "xhigh", "design"),
    ("implement", False): (WRITER, "claude-opus-5-6", "high", "writer"),
    ("implement", True): (WRITER, "claude-fable-5-2", "xhigh", "writer"),
    ("mend", False): (WRITER, "claude-sonnet-5-5", "high", "writer"),
}
CLAUDE, RUN, JOB = "/made-up/bin/claude", "/made-up/home/run", "/made-up/home/job"


def hashed(argv):
    """`argv` with the schema's and the role's text, which is long, as `sha256:<hex>`."""
    out = list(argv)
    for flag in ("--json-schema", "--append-system-prompt"):
        if flag in out:
            i = out.index(flag) + 1
            out[i] = "sha256:" + hashlib.sha256(out[i].encode("utf-8")).hexdigest()
    return out


def command(kind, fable, money=("--max-budget-usd", "0.3704"), model=None, effort=None,
            turns=()):
    """The whole command line of one worker, from the table above."""
    tools, its_model, its_effort, role = TYPES[(kind, fable)]
    return ([CLAUDE, "--bare"] + tools
            + ["--permission-mode", "dontAsk", "--permission-prompts", "none"] + list(money)
            + ["--exclude-dynamic-system-prompt-sections", "--output-format", "stream-json",
               "--verbose", "--no-session-persistence", "--restricted",
               "--model", model or its_model, "--effort", effort or its_effort] + list(turns)
            + (["--json-schema", "sha256:" + SCHEMA_SHA] if kind == "review" else [])
            + ["--append-system-prompt", "sha256:" + ROLE_SHA[role], "--print", "--add-dir", JOB])


BASE_ENV = {
    "PATH": "/made-up/bin:/usr/bin", "HOME": "/made-up/home", "LANG": "en_US.UTF-8",
    "TERM": "dumb", "TMPDIR": "/made-up/home/run/tmp",
    "CLAUDE_CODE_TMPDIR": "/made-up/home/run", "CLAUDE_CONFIG_DIR": "/made-up/home/run/config",
    "ANTHROPIC_API_KEY": "made-up-lane-key", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
}
PROXY = {"HTTPS_PROXY": "http://proxy.example:3128", "https_proxy": "http://proxy.example:3128"}
CERTS = {"NODE_EXTRA_CA_CERTS": "/made-up/ca.pem"}


def twins(kind, *paths):
    """Each path's filter and its data-volume twin's."""
    return " ".join('(%s "%s") (%s "/System/Volumes/Data%s")' % (kind, p, kind, p) for p in paths)


H = "/made-up/home"
SECRETS_TODAY = [H + "/" + x for x in (
    ".config/sops", ".config/agentik/agents/secrets", ".ssh", ".gnupg", ".aws", ".config/gh",
    "Library/Keychains", ".claude")]
PROFILE = [
    "(version 1)", "(allow default)", '(deny file-write* (subpath "/"))',
    '(allow file-write* (literal "/dev/null") (literal "/dev/tty") (subpath "/dev/fd"))',
    "(deny file-read* file-write* %s)" % twins("subpath", "/Users", "/private/tmp", "/Volumes", H),
    "(allow file-read* %s)" % twins("subpath", JOB, "/made-up/bin"),
    "(allow file-read-metadata %s)" % twins("literal", H, "/made-up"),
    "(allow file-read* file-write* %s)" % twins("subpath", RUN),
    "(deny file-read* file-write* %s)" % twins("subpath", *SECRETS_TODAY),
]
# W8's change to the profile, the whole of it: one new line before the secret folders', for the
# suite's state (a home with no state folder handed), and the new folders at the end of theirs.
SECRETS_LINE = PROFILE.pop()
W8 = ['(deny file-read* file-write* (regex #"^/made-up/home/\\.local/state/agentik") '
      '(regex #"^/System/Volumes/Data/made-up/home/\\.local/state/agentik"))',
      SECRETS_LINE[:-1] + " " + twins("subpath", H + "/.config/agentik", H + "/.config/gcloud",
                                      H + "/.augment")
      + ' (regex #"^/made-up/home/\\.claude\\.json")'
      ' (regex #"^/System/Volumes/Data/made-up/home/\\.claude\\.json"))']
NETWORK = {"all": [], "none": ["(deny network*)"],
           "loopback": ["(deny network*)", '(allow network* (remote ip "localhost:*"))']}


class TodayTest(unittest.TestCase):
    """W1 (R2): with no provider the command line and the environment, byte for byte."""
    maxDiff = None

    def test_w1_the_command_line_of_every_type(self):
        types = mod("types")
        self.assertEqual({k for k, _ in TYPES}, set(types.TYPES))
        self.assertEqual({k for k, f in TYPES if f}, set(types.TYPES) - set(types.NO_FABLE))
        for kind, fable in TYPES:
            for shard in ([NS(type=kind, fable=True)] if fable else
                          [NS(type=kind), NS(type=kind, fable=False)]):
                got = mod("argv").build(shard, claude=CLAUDE, dirs=[JOB], run_dir=RUN,
                                        ceiling_usd=0.37037)
                self.assertEqual(hashed(got), command(kind, fable), (kind, fable))

    def test_w1_the_environment_with_and_without_a_proxy_and_a_certificate_file(self):
        for proxy in (None, "http://proxy.example:3128"):
            for ca in (None, "/made-up/ca.pem"):
                got = mod("env").build(key="made-up-lane-key", run_dir=RUN, home=H,
                                       path="/made-up/bin:/usr/bin", proxy=proxy, ca_file=ca)
                want = dict(BASE_ENV, **(PROXY if proxy else {}), **(CERTS if ca else {}))
                self.assertEqual(got, want, (proxy, ca))

    def test_w1_the_macos_profile_of_each_network_mode(self):
        for net, rules in NETWORK.items():
            got = mod("wall")._sandbox_exec_wrap([CLAUDE, "--bare"], read=[JOB], write=[RUN],
                                                 net=net, home=H)
            self.assertEqual(got[:2] + got[3:], ["/usr/bin/sandbox-exec", "-p", CLAUDE, "--bare"])
            self.assertEqual(got[2].split("\n"), PROFILE + W8 + rules, net)


# ------------------------------------------------------------------ a worker with an endpoint
CRED, HEADER = "made-up-credential-71c4e0", "made-up-header-value-93aa"
CALLER = {"MADE_UP_KEY": CRED, "MADE_UP_HEADER": HEADER, "MADE_UP_TEAM": "made-up-team"}
PLACEHOLDER = "agentik-no-credential"
URL = "http://127.0.0.1:45871/base"
SMALL = {"kind": "endpoint", "url": URL, "model": "made-up-model"}
FULL = dict(SMALL, credential_env="MADE_UP_KEY", max_concurrency=2, context_tokens=64000,
            headers_env={"x-made-up": "MADE_UP_HEADER", "x-team": "MADE_UP_TEAM"},
            max_output_tokens=8000, default_effort="low", max_effort="medium", fold_system=True,
            models_url="http://127.0.0.1:45871/v1/models", max_turns=12, max_total_tokens=90000,
            stream_idle_sec=600, compat_proxy=False, models={"review": "made-up-reviewer"})


def endpoint(entry=None, kind="explore", **more):
    """The value `run_shard(provider=)` takes, from a made-up entry of the table."""
    import agents_providers
    entry = dict(SMALL if entry is None else entry, **more)
    return mod("provider").make(agents_providers.Provider("made-up", entry, CALLER), kind)


class ValueTest(unittest.TestCase):
    """W2 (R1): from a provider of the table and a job type, the small value the worker takes."""

    def test_w2_the_value_and_the_type_s_own_model(self):
        got = endpoint(FULL, "review")
        self.assertEqual(
            (got.url, got.model, got.effort, got.max_turns, got.max_total_tokens,
             got.context_tokens, got.max_output_tokens, got.stream_idle_sec, got.credential,
             got.headers, got.port),
            (URL, "made-up-reviewer", "medium", 12, 90000, 64000, 8000, 600, CRED,
             {"x-made-up": HEADER, "x-team": "made-up-team"}, 45871))
        self.assertEqual(endpoint(FULL, "explore").model, "made-up-model")
        got = endpoint()
        self.assertEqual((got.max_turns, got.max_total_tokens, got.context_tokens,
                          got.max_output_tokens, got.stream_idle_sec, got.credential, got.headers),
                         (None, None, None, None, None, None, {}))

    def test_w2_anthropic_is_none_and_a_misdeclared_provider_raises_its_words(self):
        import agents_providers
        make, table = mod("provider").make, agents_providers.Provider
        self.assertIsNone(make(None, "explore"))
        self.assertIsNone(make(table("a", {"kind": "anthropic"}, {}), "explore"))
        for entry in (dict(SMALL, max_turns=0), {"kind": "anthropic", "url": URL}, {}):
            bad = table("made-up", entry, {})
            with self.assertRaises(ValueError) as said:
                make(bad, "explore")
            self.assertEqual(str(said.exception), bad.words())
        with self.assertRaises(ValueError):
            endpoint(kind="no-such-type")

    def test_w2_the_loopback_port_or_none(self):
        for url, port in (("http://localhost:45871", 45871), ("http://LOCALHOST", 80),
                          ("https://localhost", 443), ("http://[::1]:45871", 45871),
                          ("http://127.0.0.1", 80), ("http://models.example:45871", None),
                          ("http://192.0.2.7:45871", None),
                          ("http://127.0.0.1.example:45871", None),
                          ("http://localhost.example:45871", None)):
            self.assertEqual(endpoint(url=url).port, port, url)

    def test_w2_no_credential_and_no_header_value_in_its_text(self):
        got = endpoint(FULL, "review")
        for text in (repr(got), str(got), "%s" % (got,), "{}".format(got), repr([got])):
            self.assertNotIn(CRED, text)
            self.assertNotIn(HEADER, text)
            self.assertIn("made-up-reviewer", text)


# The stub the worker runs in these tests: its prompt is a JSON script on stdin. It writes what it
# was started with, then plays its steps: a line for stdout, text for stdout as it stands, a line
# for stderr, a pause, a process of its own in its group.
STUB = r'''#!@PYTHON@
import json, os, subprocess, sys, time
script = json.loads(sys.stdin.read())
with open(script["record"] + ".part", "w") as f:
    json.dump({"argv": sys.argv, "env": dict(os.environ)}, f)
os.rename(script["record"] + ".part", script["record"])
for step in script["steps"]:
    what, value = step
    if what == "out":
        sys.stdout.write((value if isinstance(value, str) else json.dumps(value)) + "\n")
        sys.stdout.flush()
    elif what == "raw":
        sys.stdout.write(value)
        sys.stdout.flush()
    elif what == "err":
        sys.stderr.write(value + "\n")
        sys.stderr.flush()
    elif what == "sleep":
        time.sleep(value)
    elif what == "child":
        p = subprocess.Popen(["/bin/sleep", "60"], stdout=subprocess.DEVNULL)
        with open(value, "w") as f:
            json.dump([os.getpid(), p.pid], f)
sys.exit(script.get("exit", 0))
'''
# the interpreter itself: macOS's /usr/bin/python3 is a shim that adds variables of its own. The
# system's, whichever runs this file: one inside a home does not load its own library behind the wall
PYTHON = al2.FAKE_PY
ANSWER = "The function at a.py:1 prints one letter and returns nothing to its caller."


def result(**more):
    """A result line as the CLI prints it, its cost the CLI's own sum for an unknown model."""
    return dict({"type": "result", "subtype": "success", "is_error": False, "result": ANSWER,
                 "total_cost_usd": 12, "session_id": "0a1b2c3d-0000-4000-8000-0123456789ab"},
                **more)


def message(mid, inp, out, read=0, made=0, text="made-up"):
    return {"type": "assistant", "message": {
        "id": mid, "content": [{"type": "text", "text": text}],
        "usage": {"input_tokens": inp, "cache_read_input_tokens": read,
                  "cache_creation_input_tokens": made, "output_tokens": out}}}


class World(unittest.TestCase):
    """A temp home, a job folder, the stub as `claude` and a `sops` that leaves a mark."""
    maxDiff = None

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="jp1-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.home, self.job, self.bin = (os.path.join(self.root, d) for d in
                                         ("home", "job", "bin"))
        for d in (self.home, self.job, self.bin):
            os.makedirs(d)
        with open(os.path.join(self.job, "a.py"), "w") as f:
            f.write("print('a')\n")
        self.claude, self.mark = os.path.join(self.bin, "claude"), os.path.join(self.root, "mark")
        for name, text in (("claude", STUB.replace("@PYTHON@", PYTHON)),
                           ("sops", "#!/bin/sh\n: > '%s'\n" % self.mark)):
            with open(os.path.join(self.bin, name), "w") as f:
                f.write(text)
            os.chmod(os.path.join(self.bin, name), 0o755)
        self.roots = NS(home=self.home,
                        config=os.path.join(self.home, ".config/agentik/agents/config.yaml"),
                        state=os.path.join(self.home, ".local/state/agentik-agents/api"),
                        store=os.path.join(self.home, ".config/agentik/agents/secrets/k.yaml"))
        self.run_dir = os.path.join(self.roots.state, "runs", "f1-01")
        self.rec, self.wraps, self.notes = os.path.join(self.root, "rec.json"), [], []

    def stand_in(self, argv, **kw):
        self.wraps.append(kw)
        return list(argv)

    def shard(self, steps, kind="explore", exit=0, fable=False):
        return NS(label="made-up", type=kind, fable=fable, prompt=json.dumps(
            {"record": self.rec, "steps": steps, "exit": exit}))

    def go(self, steps, *, kind="explore", exit=0, provider=None, proxy=None, key=None,
           fable=False, timeout=30, **kw):
        def no_key():
            raise AssertionError("the key was asked for")
        return mod("run").run_shard(
            self.shard(steps, kind, exit, fable), grant_usd=0.5, fanout="f1", number=1,
            session="made-up-session", roots=self.roots, lane=NS(proxy=proxy, ca_file=None),
            claude=self.claude, dirs=[self.job], timeout_sec=timeout, wrap=self.stand_in,
            key=key or (no_key if provider is not None else lambda: "made-up-lane-key"),
            note=lambda **n: self.notes.append(n), provider=provider, **kw)

    def read(self, path):
        with open(path) as f:
            return json.load(f)

    def run_json(self):
        return self.read(os.path.join(self.run_dir, "run.json"))


SYSTEM_ADDS = ("__CF_USER_TEXT_ENCODING",)      # macOS sets it at every exec


class EnvironmentTest(World):
    """W3 (R3): the whole environment a worker with an endpoint starts with."""

    def want(self, **more):
        return dict({
            "PATH": self.bin + ":/usr/bin:/bin:/usr/sbin:/sbin", "HOME": self.home,
            "LANG": "en_US.UTF-8", "TERM": "dumb", "TMPDIR": self.run_dir + "/tmp",
            "CLAUDE_CODE_TMPDIR": self.run_dir, "CLAUDE_CONFIG_DIR": self.run_dir + "/config",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}, **more)

    def started(self, provider, proxy=None):
        got = self.go([["out", result()]], provider=provider, proxy=proxy)
        self.assertEqual((got.state, got.reason), ("ok", None))
        return {k: v for k, v in self.read(self.rec)["env"].items() if k not in SYSTEM_ADDS}

    def test_w3_every_key_declared(self):
        got = self.started(endpoint(FULL, url="https://models.example/base"))
        headers = got.pop("ANTHROPIC_CUSTOM_HEADERS")
        self.assertEqual(sorted(headers.split("\n")),
                         ["x-made-up: " + HEADER, "x-team: made-up-team"])
        self.assertEqual(got, self.want(
            ANTHROPIC_API_KEY=CRED, ANTHROPIC_BASE_URL="https://models.example/base",
            CLAUDE_CODE_MAX_CONTEXT_TOKENS="64000", CLAUDE_CODE_MAX_OUTPUT_TOKENS="8000",
            ANTHROPIC_DEFAULT_HAIKU_MODEL="made-up-model", CLAUDE_STREAM_IDLE_TIMEOUT_MS="600000"))

    def test_w3_url_and_model_alone(self):
        self.assertEqual(self.started(endpoint()), self.want(
            ANTHROPIC_API_KEY=PLACEHOLDER, ANTHROPIC_BASE_URL=URL,
            ANTHROPIC_DEFAULT_HAIKU_MODEL="made-up-model"))

    def test_w3_a_proxy_for_another_host_alone(self):
        proxy = "http://proxy.example:3128"
        for url in (URL, "http://localhost:45871", "http://[::1]:45871"):
            got = self.started(endpoint(url=url), proxy)
            self.assertEqual([k for k in got if "proxy" in k.lower()], [], url)
        got = self.started(endpoint(url="http://models.example"), proxy)
        self.assertEqual((got["HTTPS_PROXY"], got["https_proxy"]), (proxy, proxy))

    def test_w3_nothing_of_the_caller_s_arrives_for_either_kind(self):
        planted = {k: "made-up-planted" for k in (
            "SOPS_AGE_KEY_FILE", "GOOGLE_APPLICATION_CREDENTIALS", "GITHUB_TOKEN",
            "SSH_AUTH_SOCK", "CLAUDE_CODE_OAUTH_TOKEN")}
        with mock.patch.dict(os.environ, planted):
            plain = self.started(None)
            mine = self.started(endpoint())
        self.assertEqual(plain, self.want(ANTHROPIC_API_KEY="made-up-lane-key"))
        self.assertEqual(sorted(set(mine) - set(plain)),
                         ["ANTHROPIC_BASE_URL", "ANTHROPIC_DEFAULT_HAIKU_MODEL"])
        self.assertNotIn("made-up-planted", mine.values())

    def test_w3_the_key_file_is_never_opened(self):
        def asked():
            raise AssertionError("the key was asked for")
        with mock.patch.dict(os.environ, {"PATH": self.bin + os.pathsep + os.environ["PATH"]}):
            for key in (asked, None):
                got = self.go([["out", result()]], provider=endpoint(), key=key)
                self.assertEqual((got.state, got.model), ("ok", "made-up-model"))
        self.assertFalse(os.path.exists(self.mark))


class CommandTest(unittest.TestCase):
    """W4 (R4, R5): the whole command line of a worker with an endpoint."""
    maxDiff = None

    def build(self, provider, kind, **kw):
        args = dict(claude=CLAUDE, dirs=[JOB], run_dir=RUN, provider=provider)
        return mod("argv").build_endpoint(NS(type=kind), **dict(args, **kw))

    def test_w4_a_reading_and_a_writing_type(self):
        for kind, entry, model, effort, turns in (
                ("review", FULL, "made-up-reviewer", "medium", ["--max-turns", "12"]),
                ("implement", FULL, "made-up-model", "medium", ["--max-turns", "12"]),
                ("explore", SMALL, "made-up-model", "low", []),
                ("implement", SMALL, "made-up-model", "high", [])):
            got = self.build(endpoint(entry, kind), kind)
            self.assertEqual(hashed(got), command(kind, False, money=(), model=model,
                                                  effort=effort, turns=turns), (kind, turns))
            self.assertNotIn("--max-budget-usd", got)

    def test_w4_the_effort_is_the_type_s_lowered_to_the_highest_declared(self):
        for kind, top, want in (("implement", "low", "low"), ("implement", "medium", "medium"),
                                ("implement", "max", "high"), ("review", "high", "medium"),
                                ("explore", "max", "low"), ("analyze", "high", "high")):
            got = self.build(endpoint(kind=kind, max_effort=top), kind)
            self.assertEqual(got[got.index("--effort") + 1], want, (kind, top))

    def test_w4_money_is_required_without_a_provider_and_refused_with_one(self):
        args = dict(claude=CLAUDE, dirs=[JOB], run_dir=RUN)
        with self.assertRaises(ValueError):
            mod("argv").build(NS(type="explore"), ceiling_usd=None, **args)
        for money in (0, 0.5):
            with self.assertRaises(ValueError):
                self.build(endpoint(), "explore", ceiling_usd=money)
        with self.assertRaises(ValueError):
            self.build(None, "explore")

    def test_w4_fable_or_another_type_s_value_raises(self):
        with self.assertRaisesRegex(ValueError, "fable"):
            mod("argv").build_endpoint(NS(type="review", fable=True), claude=CLAUDE, dirs=[JOB],
                                       run_dir=RUN, provider=endpoint(kind="review"))
        with self.assertRaises(ValueError):
            self.build(endpoint(kind="review"), "explore")


def gone(pid, sec=10):
    """True once no process has this id."""
    end = time.monotonic() + sec
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.02)
    return False


class CostTest(World):
    """W5 (R6): a worker on an endpoint costs nothing, and its record carries the tokens."""

    def test_w5_the_cli_s_figure_reaches_nothing(self):
        steps = [["out", message("m1", 100, 5, read=30, made=7)], ["out", result()]]
        got = self.go(steps, provider=endpoint())
        self.assertEqual((got.state, got.reason, got.cost_usd, got.estimated),
                         ("ok", None, 0.0, False))
        rec = self.run_json()
        self.assertEqual((rec["cost_usd"], rec["model"], rec["tokens"]),
                         (0.0, "made-up-model",
                          {"input": 100, "cache_read": 30, "cache_creation": 7, "output": 5}))
        self.assertEqual([n for n in self.notes if "billed" in n], [])
        self.assertTrue(self.notes)

    def test_w5_a_child_with_no_result_costs_nothing_either(self):
        got = self.go([["out", message("m1", 100, 5)]], provider=endpoint(), exit=1)
        self.assertEqual((got.state, got.cost_usd, got.estimated), ("failed", 0.0, False))
        self.assertEqual((self.run_json()["cost_usd"], self.run_json()["tokens"]["input"]),
                         (0.0, 100))
        got = self.go([["out", {"type": "result", "subtype": "success", "result": ANSWER}]],
                      provider=endpoint())
        self.assertEqual((got.state, got.reason, got.cost_usd), ("ok", None, 0.0))

    def test_w5_with_no_provider_both_are_as_today(self):
        got = self.go([["out", message("m1", 100, 5)], ["out", result()]])
        self.assertEqual((got.state, got.cost_usd, got.estimated), ("ok", 12.0, False))
        self.assertIn({"billed": 12.0}, self.notes)
        self.assertEqual(self.run_json()["cost_usd"], 12.0)
        self.assertNotIn("tokens", self.run_json())
        got = self.go([["out", message("m1", 100, 5)]], exit=1)
        self.assertEqual((got.state, got.cost_usd, got.estimated), ("failed", 0.5, True))


class CeilingTest(World):
    """W6, W7 (R7): the run ends past the tokens or the turns its provider allows."""

    def test_w6_each_message_counts_once_at_its_last_usage(self):
        pids = os.path.join(self.root, "pids.json")
        # m1's lines count 60 in all, not 150; m2 brings the sum to 100, the ceiling; m3 passes it
        steps = [["child", pids], ["out", message("m1", 40, 5)], ["out", message("m1", 40, 5)],
                 ["out", message("m1", 40, 10, read=8, made=2)], ["out", message("m2", 30, 10)]]
        got = self.go(steps + [["out", result()]], provider=endpoint(max_total_tokens=100))
        self.assertEqual((got.state, got.reason), ("ok", None))
        got = self.go(steps + [["out", message("m3", 1, 0)], ["sleep", 40], ["out", result()]],
                      provider=endpoint(max_total_tokens=100))
        self.assertEqual((got.state, got.reason, got.result_path, got.cost_usd, got.estimated),
                         ("ceiling", "ceiling:tokens", None, 0.0, False))
        rec = self.run_json()
        self.assertEqual((rec["state"], rec["reason"], rec["tokens"]),
                         ("ceiling", "ceiling:tokens",
                          {"input": 71, "cache_read": 8, "cache_creation": 2, "output": 20}))
        for pid in self.read(pids):
            self.assertTrue(gone(pid), pid)

    def test_x2_a_later_line_never_lowers_a_message_s_usage(self):
        empty = message("m1", 0, 0)
        empty["message"]["usage"] = {}
        # each count at its highest: 40, 8, 2 and 10, though no one line gave all four
        steps = [["out", message("m1", 40, 5, read=8, made=2)],
                 ["out", message("m1", 3, 10, read=1)], ["out", empty]]
        got = self.go(steps + [["out", result()]], provider=endpoint(max_total_tokens=60))
        self.assertEqual((got.state, got.reason), ("ok", None))
        self.assertEqual(self.run_json()["tokens"],
                         {"input": 40, "cache_read": 8, "cache_creation": 2, "output": 10})
        got = self.go(steps + [["out", message("m2", 1, 0)], ["out", result()]],
                      provider=endpoint(max_total_tokens=60))
        self.assertEqual((got.state, got.reason), ("ceiling", "ceiling:tokens"))

    def test_w6_a_result_behind_the_response_that_passed_is_no_ok(self):
        got = self.go([["out", message("m1", 101, 0)], ["out", result()]],
                      provider=endpoint(max_total_tokens=100))
        self.assertEqual((got.state, got.reason, got.result_path),
                         ("ceiling", "ceiling:tokens", None))

    def test_w6_no_ceiling_where_none_is_declared_and_a_bad_usage_counts_nothing(self):
        odd = message("m2", 1, 1)
        odd["message"]["usage"] = {"input_tokens": True, "output_tokens": "9",
                                   "cache_read_input_tokens": -4}
        steps = [["out", message("m1", 10 ** 9, 5)], ["out", odd], ["out", result()]]
        self.assertEqual(self.go(steps, provider=endpoint()).state, "ok")
        self.assertEqual(self.run_json()["tokens"],
                         {"input": 10 ** 9, "cache_read": 0, "cache_creation": 0, "output": 5})

    def test_w7_the_turns_ceiling_by_its_subtype(self):
        turns = result(subtype="error_max_turns", is_error=True, result=None)
        got = self.go([["out", turns]], provider=endpoint(max_turns=3), exit=1)
        self.assertEqual((got.state, got.reason, got.result_path),
                         ("ceiling", "ceiling:turns", None))
        money = dict(turns, subtype="error_max_budget_usd")
        verdict = mod("classify").verdict
        for env, want in ((dict(money, terminal_reason="budget_exhausted"), ("ceiling", None)),
                          (money, ("failed", "exit:1"))):
            self.assertEqual(verdict(env, 1, [self.job], False, raw="", key=None), want)


class LeakTest(World):
    """W10 (R10): a credential or a header's value a worker prints ends its turn as a leak."""

    def test_w10_the_credential_or_a_header_s_value(self):
        for secret in (CRED, HEADER):
            for steps in ([["out", "made-up text with " + secret], ["sleep", 40]],
                          [["err", "made-up text with " + secret], ["out", result()]],
                          [["out", result(result=ANSWER + secret)]]):
                got = self.go(steps, provider=endpoint(FULL))
                self.assertEqual((got.state, got.result_path), ("leak", None), steps)
                left = []
                for folder, _, names in os.walk(self.run_dir):
                    left += names
                    for name in names:
                        with open(os.path.join(folder, name)) as f:
                            self.assertNotIn(secret, f.read(), name)
                self.assertEqual(left, ["run.json"], steps)
                shutil.rmtree(self.run_dir)

    def test_x3_a_leak_reads_before_the_ceiling_the_same_response_passes(self):
        over, told = message("m1", 101, 0), message("m1", 101, 0, text="made-up " + CRED)
        both = json.dumps(over) + "\n" + json.dumps(told)      # one write, so one read
        for steps in ([["out", told]], [["out", both]], [["err", CRED], ["out", over]]):
            got = self.go(steps, provider=endpoint(FULL, max_total_tokens=100))
            self.assertEqual((got.state, got.reason, got.result_path), ("leak", None, None),
                             steps)
        got = self.go([["out", over]], provider=endpoint(FULL, max_total_tokens=100))
        self.assertEqual(got.state, "ceiling")

    def test_x3_the_longest_secret_cut_between_two_pieces_of_a_line(self):
        provider = endpoint(FULL)
        self.assertLess(min(map(len, provider.secrets)), len(CRED) - 1)
        with mock.patch.object(mod("run"), "PIECE", 1):     # each read of a line is a piece
            got = self.go([["raw", "made-up text with " + CRED[:-1]], ["sleep", 0.5],
                           ["raw", CRED[-1:] + "\n"], ["out", result()]], provider=provider)
        self.assertEqual((got.state, got.result_path), ("leak", None))

    def test_x3_an_age_key_is_looked_for_where_no_secret_is_named(self):
        provider = endpoint()
        self.assertEqual(provider.secrets, ())
        got = self.go([["err", "AGE-SECRET" + "-KEY-1MADEUPMADEUP"], ["out", result()]],
                      provider=provider)
        self.assertEqual((got.state, got.result_path), ("leak", None))

    def test_x3_a_header_s_value_in_the_form_json_writes_it(self):
        value = 'made-up "quoted" value \u00e9'
        with mock.patch.dict(CALLER, {"MADE_UP_HEADER": value}):
            provider = endpoint(headers_env={"x-made-up": "MADE_UP_HEADER"})
        for form in (json.dumps(value), json.dumps(value, ensure_ascii=False)):
            self.assertNotIn(value, form)
            got = self.go([["out", '{"type": "system", "made-up": %s}' % form],
                           ["out", result()]], provider=provider)
            self.assertEqual((got.state, got.result_path), ("leak", None), form)

    def test_w10_the_placeholder_is_no_secret(self):
        got = self.go([["err", PLACEHOLDER], ["out", result(result=ANSWER + PLACEHOLDER)]],
                      provider=endpoint())
        self.assertEqual((got.state, got.reason), ("ok", None))
        self.assertTrue(os.path.exists(os.path.join(self.run_dir, "events-1.jsonl")))


# ------------------------------------------------------------------ W8: the secret and state roots
NEW_ROOTS = (".config/agentik/agents/config.yaml", ".config/gcloud/made-up.json",
             ".augment/session.json", ".claude.json", ".claude.json.backup",
             ".local/state/agentik/made-up.json", ".local/state/agentik-agents/api/spend.json",
             ".local/state/agentik-other/deep/made-up.json")
# inside the wall: each path read, then opened for writing, then a new file made beside it
TRY = """
import json, os, sys
out = {}
for p in sys.argv[1:]:
    said = ""
    for what, flags in (("r", os.O_RDONLY), ("w", os.O_WRONLY | os.O_APPEND)):
        try:
            fd = os.open(p, flags)
            os.read(fd, 1) if what == "r" else os.write(fd, b"+")
            os.close(fd)
            said += what
        except OSError as e:
            said += "" if isinstance(e, PermissionError) else "?%s" % e
    out[p] = said
print(json.dumps(out))
"""


def on_macos(case):
    if mod("wall").backend() != "sandbox-exec":
        case.skipTest("needs macOS's own sandbox")


def put(path, text="made-up\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    return path


class RootsTest(unittest.TestCase):
    """W8 (R8): what no worker and no check reads or writes, behind the real sandbox."""
    maxDiff = None

    def setUp(self):
        on_macos(self)
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="jp1-w8-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.home = os.path.join(self.root, "home")
        self.state = os.path.join(self.home, ".local/state/agentik-agents/api")
        self.run_dir = os.path.join(self.state, "runs", "f1-01")
        self.files = [put(os.path.join(self.home, p)) for p in NEW_ROOTS]

    def wrap(self, argv, read=(), write=(), net="none", **kw):
        return mod("wall").wrap(argv, read=list(read), write=list(write), net=net,
                                home=kw.pop("home", self.home), **kw)

    def tried(self, paths, read=(), write=(), late=None, **kw):
        cmd = self.wrap([PYTHON, "-I", "-S", "-c", TRY] + list(paths), read, write, **kw)
        if late:
            late()
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=scaled(60), cwd="/")
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_w8_a_file_in_each_new_root_is_neither_read_nor_written(self):
        plain = [put(os.path.join(self.home, p)) for p in (
            ".config/plain.txt", ".claudeXjson", ".local/state/other/plain.txt")]
        late = [os.path.join(self.home, p) for p in (
            ".claude.json.later", ".local/state/agentik-later/made-up.json")]
        got = self.tried(self.files + late + plain, read=[self.home], write=[self.home],
                         late=lambda: [put(p) for p in late])
        self.assertEqual(got, dict({p: "" for p in self.files + late},
                                   **{p: "rw" for p in plain}))

    def test_w8_also_where_the_root_is_a_link_to_another_place(self):
        home, away = os.path.join(self.root, "linked"), os.path.join(self.root, "away")
        files = []
        for n, (link, leaf) in enumerate((
                (".config/agentik", "agents/config.yaml"), (".config/gcloud", "made-up.json"),
                (".augment", "session.json"), (".claude.json", None),
                (".claude.json.backup", None), (".local/state/agentik-agents", "spend.json"))):
            real = os.path.join(away, str(n))
            files.append(put(os.path.join(real, leaf) if leaf else real))
            os.makedirs(os.path.dirname(os.path.join(home, link)), exist_ok=True)
            os.symlink(real, os.path.join(home, link))
            files.append(os.path.join(home, link, leaf) if leaf else os.path.join(home, link))
        plain = put(os.path.join(away, "plain.txt"))
        got = self.tried(files + [plain], read=[home, away], write=[home, away], home=home)
        self.assertEqual(got, dict({p: "" for p in files}, **{plain: "rw"}))
        # the folder of every state is a link too
        other, held = os.path.join(self.root, "other"), os.path.join(self.root, "held")
        os.makedirs(os.path.join(other, ".local"))
        os.symlink(held, os.path.join(other, ".local/state"))
        files = [put(os.path.join(held, "agentik-agents/spend.json")),
                 put(os.path.join(held, "agentik-agents/api/runs/f1-01/a.txt"))]
        got = self.tried(files, read=[held], write=[os.path.dirname(files[1])], home=other)
        self.assertEqual(got, {files[0]: "", files[1]: "rw"})

    def test_w8_no_character_of_the_home_is_read_as_a_pattern(self):
        home = os.path.join(self.root, "h.o+m(e)[x]{2}^$|*? \u00e9")
        held = [put(os.path.join(home, p)) for p in NEW_ROOTS]
        plain = put(os.path.join(home, ".claudeXjson"))
        got = self.tried(held + [plain], read=[home], write=[home], home=home)
        self.assertEqual(got, dict({p: "" for p in held}, **{plain: "rw"}))

    def test_w8_the_run_folder_is_opened_again_and_its_neighbours_are_not(self):
        mine = put(os.path.join(self.run_dir, "tmp/a.txt"))
        job = put(os.path.join(self.state, "probe/job/notes.txt"))
        held = [put(os.path.join(self.state, p)) for p in (
            "runs/f1-02/run.json", "probe/walled/canary.txt", "probe/a.txt")]
        held.append(os.path.join(self.state, "spend.json"))
        got = self.tried([mine, job] + held, read=[os.path.dirname(job)], write=[self.run_dir])
        self.assertEqual(got, dict({p: "" for p in held}, **{mine: "rw", job: "r"}))
        # a folder made from the root down, each one on the way looked at first, as the CLI does
        deep = os.path.join(self.run_dir, "config/a/b")
        done = subprocess.run(self.wrap(["/bin/mkdir", "-p", deep], write=[self.run_dir]),
                              capture_output=True, text=True, timeout=scaled(60), cwd=self.run_dir)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertTrue(os.path.isdir(deep))

    def test_x3_a_state_folder_handed_whole_stays_held(self):
        folders = [os.path.join(self.home, ".local/state", n) for n in (
            "agentik", "agentik-agents", "agentik-other")]
        held = [f for f in self.files if "/.local/state/" in f]
        self.assertEqual(len(held), 3)
        plain = put(os.path.join(self.root, "plain.txt"))
        got = self.tried(held + [plain], read=folders + [plain], write=folders)
        self.assertEqual(got, dict({p: "" for p in held}, **{plain: "r"}))

    def test_x3_a_later_state_folder_where_the_folder_of_every_state_is_a_link(self):
        home, held = os.path.join(self.root, "other"), os.path.join(self.root, "held")
        os.makedirs(os.path.join(home, ".local"))
        os.makedirs(held)
        os.symlink(held, os.path.join(home, ".local/state"))
        late, plain = (os.path.join(held, p) for p in ("agentik-later/a.json", "later/a.json"))
        got = self.tried([late, plain], read=[held], write=[held], home=home,
                         late=lambda: [put(p) for p in (late, plain)])
        self.assertEqual(got, {late: "", plain: "rw"})

    def test_w8_a_git_folder_and_the_tag_stay_held_in_the_run_folder(self):
        git = put(os.path.join(self.run_dir, "tree/.git/config"))
        near = put(os.path.join(self.run_dir, "tree/a.txt"))
        tag = put(os.path.join(self.run_dir, "check-tag", "a" * 32))
        other = put(os.path.join(self.run_dir, "check-tag", "other"))
        got = self.tried([git, near, tag, other], write=[os.path.join(self.run_dir, "tree")],
                         contain=tag)
        self.assertEqual(got, {git: "r", near: "rw", tag: "r", other: ""})
        got = self.tried([git, near, tag, other], contain=tag, write=[
            self.run_dir, os.path.join(self.run_dir, "tree")])
        self.assertEqual((got[git], got[near], got[other]), ("r", "rw", "w"))

    def test_w8_a_check_and_the_probe_s_own_still_run_in_the_state_folder(self):
        tree = os.path.join(self.root, "tree")
        os.makedirs(tree)
        os.makedirs(self.run_dir)
        secret = os.path.join(self.state, "spend.json")
        code = ("import os,sys,tempfile\nopen(os.path.join(tempfile.gettempdir(),'a'),'w')"
                ".write('a')\nopen('b','w').write('b')\ntry: open(sys.argv[1]);print('read')\n"
                "except PermissionError: print('held')")
        got = mod("check").run([[PYTHON, "-I", "-S", "-c", code, secret]], worktree=tree,
                               run_dir=self.run_dir, dirs=[], wall_sec=30, memory_mb=1024,
                               round_no=1, home=self.home, path="/usr/bin:/bin")[0]
        self.assertEqual((got["exit"], got["cut"], got["tail"].strip()), (0, None, "held"), got)
        self.assertTrue(os.path.exists(os.path.join(tree, "b")))
        passed = mod("probe").check_pass(NS(home=self.home, state=self.state))
        self.assertEqual([c["name"] for c in passed["checks"] if not c["ok"]], [])


class HomeRulesTest(unittest.TestCase):
    """W8 on any platform: the refused job folders, and the Linux mounts as a list."""
    maxDiff = None

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="jp1-w8-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.home = os.path.join(self.root, "home")
        self.files = [put(os.path.join(self.home, p)) for p in NEW_ROOTS]

    def test_w8_a_job_folder_inside_or_above_a_new_root_is_refused(self):
        wall = mod("wall")
        for rel in (".config/agentik", ".config/agentik/agents", ".config", ".config/gcloud",
                    ".config/gcloud/in", ".augment", ".augment/in", ".claude.json.d",
                    ".claude.json.d/in", ".local", ".local/state", ".local/state/agentik",
                    ".local/state/agentik-agents/api/runs/f1-01", ".local/state/agentik-new"):
            os.makedirs(os.path.join(self.home, rel), exist_ok=True)
            with self.assertRaises(wall.WallError, msg=rel) as said:
                wall.check_dirs([os.path.join(self.home, rel)], home=self.home)
            self.assertEqual((said.exception.code, said.exception.fields["why"]),
                             ("wall.dir", "secret"), rel)
        for rel in (".local/state/other", ".local/share", "code/agentik"):
            path = os.path.join(self.home, rel)
            os.makedirs(path)
            self.assertEqual(wall.check_dirs([path], home=self.home), [path])
        away = os.path.join(self.root, "away")
        os.makedirs(os.path.join(away, "in"))
        os.symlink(away, os.path.join(self.home, ".local/state/agentik-linked"))
        for path in (away, os.path.join(away, "in")):
            with self.assertRaises(wall.WallError, msg=path):
                wall.check_dirs([path], home=self.home)

    def mounts(self, read=(), write=()):
        """(flag, source or None, destination) of each mount, in order."""
        wall = mod("wall")
        with mock.patch.object(wall, "_bwrap_top", lambda: []), \
                mock.patch.object(wall, "_bwrap_back", lambda: []):
            argv = wall._bwrap_wrap(["/made-up/bin/claude"], read=list(read), write=list(write),
                                    net="none", home=self.home)
        out, i = [], 0
        while argv[i] != "--":
            if argv[i] == "--tmpfs":
                out.append(("empty", None, argv[i + 1]))
            elif argv[i] in ("--ro-bind", "--bind"):
                out.append((argv[i][2:], argv[i + 1], argv[i + 2]))
            i += 1
        return out

    def test_w8_the_linux_mounts_hold_the_same(self):
        state = os.path.join(self.home, ".local/state/agentik-agents")
        run, job = state + "/api/runs/f1-01", state + "/api/probe/job"
        put(run + "/.git/config")
        os.makedirs(job)
        # a run folder alone: the home's own empty folder hides its neighbours
        got = self.mounts(read=[job], write=[run])
        self.assertEqual(got[-3:], [("ro-bind", job, job), ("bind", run, run),
                                    ("ro-bind", run + "/.git", run + "/.git")])
        self.assertIn(("empty", None, self.home), got)
        self.assertNotIn(("empty", None, state), got)
        # a folder above each root bound: each is covered, then what was handed comes back
        got = self.mounts(read=[self.home, job], write=[run])
        self.assertIn(("empty", None, state), got)
        at = got.index(("empty", None, os.path.join(self.home, ".local/state/agentik-other")))
        self.assertEqual(got[at + 1:at + 4], [
            ("ro-bind", job, job), ("bind", run, run),
            ("ro-bind", run + "/.git", run + "/.git")])
        for rel in (".config/agentik", ".config/gcloud", ".augment", ".local/state/agentik",
                    ".local/state/agentik-other"):
            self.assertIn(("empty", None, os.path.join(self.home, rel)), got)
        for rel in (".claude.json", ".claude.json.backup"):
            self.assertIn(("ro-bind", "/dev/null", os.path.join(self.home, rel)), got)
        self.assertGreater(got.index(("empty", None, self.home + "/.augment")), at + 3)

    def test_w8_the_read_hook_denies_a_local_agent_the_new_folders(self):
        hook = os.path.join(REPO, "plugin", "hooks", "local-read")
        home = os.path.join(self.root, "account")
        os.makedirs(home)

        def said(tool, **ti):
            event = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": ti,
                     "cwd": self.home, "agent_type": "agents:local-explore"}
            done = subprocess.run(["/bin/sh", hook], input=json.dumps(event), text=True,
                                  capture_output=True, timeout=scaled(30), env={
                                      "PATH": "/usr/bin:/bin", "HOME": home,
                                      "CLAUDE_PROJECT_DIR": self.home})
            return json.loads(done.stdout)["hookSpecificOutput"] if done.stdout else {}
        put(os.path.join(self.home, ".local/state/other/plain.txt"))
        for path in self.files:
            self.assertEqual(said("Read", file_path=path).get("permissionDecision"), "deny", path)
        for path in (".local/state/other/plain.txt", ".local/state/nothere", "agentik-agents/x"):
            self.assertEqual(said("Read", file_path=path), {}, path)
        for path in (".local/state", ".local"):
            self.assertIn("search a narrower folder", said("Grep", pattern="x", path=path)[
                "permissionDecisionReason"])
        # the account's own state folder, moved by a link into the workspace
        moved = os.path.dirname(put(os.path.join(self.home, "moved/api/spend.json")))
        os.makedirs(os.path.join(home, ".local/state"))
        os.symlink(os.path.dirname(moved), os.path.join(home, ".local/state/agentik-agents"))
        got = said("Read", file_path="moved/api/spend.json")
        self.assertIn("~/.local/state/agentik-agents", got["permissionDecisionReason"])


# ------------------------------------------------------------------ W9: the network of one port
CONNECT = """
import json, socket, sys
out = []
for host, port in json.loads(sys.argv[1]):
    try:
        if port is None:
            s = socket.socket(socket.AF_UNIX)
            s.settimeout(5)
            s.connect(host)
        else:
            s = socket.create_connection((host, port), timeout=5)
        out.append(s.recv(9).decode())
        s.close()
    except OSError as e:
        out.append(type(e).__name__)
print(json.dumps(out))
"""


# the same port by another protocol, then at two addresses that are not this machine's; each
# socket is bound to the loopback interface first, so no packet leaves the machine
ELSEWHERE = """
import json, socket, sys
port, out = int(sys.argv[1]), []
for kind, host in ((socket.SOCK_DGRAM, "127.0.0.1"), (socket.SOCK_STREAM, "127.0.0.2"),
                   (socket.SOCK_STREAM, "192.0.2.1")):
    s = socket.socket(socket.AF_INET, kind)
    s.setsockopt(socket.IPPROTO_IP, 25, socket.if_nametoindex("lo0"))     # IP_BOUND_IF
    s.settimeout(0.5)
    try:
        s.sendto(b"x", (host, port)) if kind == socket.SOCK_DGRAM else s.connect((host, port))
        out.append("sent")
    except PermissionError:
        out.append("refused")
    except OSError:
        out.append("tried")
    s.close()
print(json.dumps(out))
"""


class PortTest(World):
    """W9 (R9): a worker for a loopback endpoint reaches the one port of its url."""

    def listen(self, family, address):
        s = socket.socket(family)
        s.bind(address)
        s.listen(8)
        self.addCleanup(s.close)

        def serve():
            while True:
                try:
                    c, _ = s.accept()
                    c.sendall(b"answered")
                    c.close()
                except OSError:
                    return
        threading.Thread(target=serve, daemon=True).start()
        return s.getsockname()[1]

    def test_w9_the_declared_port_answers_and_nothing_else(self):
        on_macos(self)
        short = os.path.realpath(tempfile.mkdtemp(prefix="jp1-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, short, True)
        unix = os.path.join(short, "s")
        self.listen(socket.AF_UNIX, unix)
        for family, bound, hosts in ((socket.AF_INET, "127.0.0.1", ("127.0.0.1", "localhost")),
                                     (socket.AF_INET6, "::1", ("::1", "localhost"))):
            mine, other = (self.listen(family, (bound, 0)) for _ in range(2))
            for host in hosts:
                asked = [[host, mine], [host, other], [unix, None]]
                for net, want in (("loopback:%d" % mine,
                                   ["answered", "PermissionError", "PermissionError"]),
                                  ("all", ["answered"] * 3)):
                    cmd = mod("wall").wrap([PYTHON, "-I", "-S", "-c", CONNECT, json.dumps(asked)],
                                           read=[short], write=[], net=net, home=self.home)
                    done = subprocess.run(cmd, capture_output=True, text=True, timeout=scaled(60), cwd="/")
                    if net == "all":    # the control: without the rule each of the three answers
                        cmd = cmd[3:]
                        done = subprocess.run(cmd, capture_output=True, text=True, timeout=scaled(60))
                    self.assertEqual((json.loads(done.stdout or "0"), done.stderr), (want, ""),
                                     (host, net))

    def test_x3_the_port_by_udp_and_at_another_host_is_refused(self):
        on_macos(self)
        port = self.listen(socket.AF_INET, ("127.0.0.1", 0))
        cmd = mod("wall").wrap([PYTHON, "-I", "-S", "-c", ELSEWHERE, str(port)], read=[],
                               write=[], net="loopback:%d" % port, home=self.home)
        # the control is the same command without the wall: the kernel lets each one try
        for argv, want in ((cmd, ["refused"] * 3), (cmd[3:], ["sent", "tried", "tried"])):
            done = subprocess.run(argv, capture_output=True, text=True, timeout=scaled(60), cwd="/")
            self.assertEqual((json.loads(done.stdout or "0"), done.stderr), (want, ""))

    def test_w9_run_shard_picks_the_mode_by_the_url(self):
        for url, net in ((URL, "loopback:45871"), ("http://localhost:45872", "loopback:45872"),
                         ("https://[::1]", "loopback:443"), ("http://models.example", "all")):
            self.go([["out", result()]], provider=endpoint(url=url))
            self.assertEqual(self.wraps[-1]["net"], net, url)
        self.go([["out", result()]])
        self.assertEqual(self.wraps[-1]["net"], "all")

    def test_w9_a_port_out_of_range_or_another_mode_raises(self):
        wall = mod("wall")
        for name in ("sandbox-exec", "bwrap"):
            with mock.patch.object(wall, "backend", lambda: name):
                for net in ("loopback:0", "loopback:65536", "loopback:", "loopback:-1",
                            "loopback:80 ", "loopback:\u0661", "port:80", "other", "", None, 80):
                    with self.assertRaises(ValueError, msg=(name, net)):
                        wall.wrap([PYTHON], read=[], write=[], net=net, home=self.home)
        with mock.patch.object(wall, "backend", lambda: "bwrap"):
            with self.assertRaises(ValueError):     # the one port is held on macOS alone
                wall.wrap([PYTHON], read=[], write=[], net="loopback:80", home=self.home)

    def test_w9_a_loopback_form_the_rule_cannot_hold_is_refused(self):
        for url in ("http://127.0.0.2:45871", "http://127.1.2.3"):
            with self.assertRaisesRegex(ValueError, "127.0.0.1"):
                endpoint(url=url)

    def test_y1_a_host_not_written_plainly_or_that_is_this_machine_is_refused(self):
        here = ("url: a worker reaches an endpoint on this machine at localhost, 127.0.0.1 or "
                "[::1], not at ")
        form = "url: the host must be written plainly: "
        for words, hosts in (
                (here, ("127.0.0.1.", "0.0.0.0", "0.0.0.0.", "127.0.0.2", "127.255.255.255",
                        "localhost.", "x.localhost", "X.LocalHost.", "a_b.localhost", "[::]",
                        "[::ffff:127.0.0.1]", "[::ffff:7f00:1]", "[::127.0.0.1]",
                        "[::ffff:0.0.0.0]", "[0:0:0:0:0:0:0:1]", "[::0.0.0.1]")),
                # numbers a client's own parser reads, and ones no client does
                (form, ("127.1", "127.1.", "127.000.000.001", "2130706433", "0x7f000001",
                        "0177.0.0.1", "0127.0.0.1", "0", "0x", "0X", "0x.", "0x.0x.0x.0x",
                        "0x7f.1", "1.0x", "x.0x7F", "1.2.3", "127.0.0.256", "1.2.3.4.5",
                        "x.1")),
                # a backslash, which a client's url parser may read as a slash
                (form, ("\\127.0.0.1", "\\localhost", "localhost\\v1", "127.0.0.1\\v1",
                        "localhost\\", "a\\b.example", "[::1\\]")),
                # brackets that hold no address, or never close: some releases' urlsplit raises
                (form, ("[x]", "[::1", "[v1.x]")),
                # escapes, and characters outside ASCII
                (form, ("127%2e0.0.1", "%6cocalhost", "%4Cocalhost", "%00", "%20",
                        "\uff11\uff12\uff17\u30020.0.1", "local\u00adhost", "local\u2064host",
                        "localhos\u209c", "\U0001fbf1\U0001fbf2\U0001fbf7.0.0.1",
                        "b\u00fccher.example", "ma\u212ae.example")),
                # dots, other characters, and a zone
                (form, ("x..y", "x..localhost", "localhost..", ".localhost", ".", "a!b.example",
                        "[::1%25lo0]", "[2001:db8::1%25en0]"))):
            for host in hosts:
                for url in ("http://%s:45871/base" % host, "https://%s" % host):
                    with self.assertRaises(ValueError, msg=ascii(url)) as said:
                        endpoint(url=url)
                    self.assertTrue(str(said.exception).startswith(words),
                                    (ascii(url), str(said.exception)))
                    self.assertTrue(str(said.exception).isascii(), ascii(url))

    def test_y1_the_three_plain_forms_and_another_host(self):
        for port, hosts in (
                (45871, ("localhost", "LOCALHOST", "LocalHost", "127.0.0.1", "[::1]")),
                (None, ("example.com", "example.com.", "192.0.2.7", "192.0.2.7.",
                        "[2001:db8::1]", "127.example.com", "1.example", "a_b.example", "0xg",
                        "xn--bcher-kva.example", "notlocalhost", "localhost.example", "[::2]",
                        "[2001:db8::7f00:1]", "[2001:DB8::1]", "[::ffff:192.0.2.7]"))):
            for host in hosts:
                with mock.patch.object(socket, "getaddrinfo",
                                       side_effect=AssertionError("resolved")):
                    self.assertEqual(endpoint(url="http://%s:45871" % host).port, port, host)


if __name__ == "__main__":
    unittest.main()
