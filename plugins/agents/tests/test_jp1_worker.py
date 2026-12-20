#!/usr/bin/python3
"""Row s2-agents-job-provider, packet P2a: the job runner's worker takes a provider (W1 to W10).

    /usr/bin/python3 tests/test_jp1_worker.py [Class]

No test starts the real CLI or a model, sends a byte off the machine or reads the live home: the
CLI is a stub written here, every home is a temp folder or a made-up path, every stub listener
takes a loopback port from the system, and every key is made up.
"""
import hashlib
import importlib
import os
import sys
import unittest
from types import SimpleNamespace as NS

sys.dont_write_bytecode = True
REPO = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(REPO, "plugin", "lib"))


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
    ("review", False): (READER, "claude-opus-5-5", "medium", "review"),
    ("review", True): (READER, "claude-fable-5-2", "medium", "review"),
    ("explore", False): (READER, "claude-sonnet-5-5", "low", "explore"),
    ("analyze", False): (READER, "claude-opus-5-5", "high", "analyze"),
    ("analyze", True): (READER, "claude-fable-5-2", "xhigh", "analyze"),
    ("design", False): (READER, "claude-opus-5-5", "high", "design"),
    ("design", True): (READER, "claude-fable-5-2", "xhigh", "design"),
    ("implement", False): (WRITER, "claude-opus-5-5", "high", "writer"),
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
            self.assertEqual(got[2].split("\n"), PROFILE + rules, net)


if __name__ == "__main__":
    unittest.main()
