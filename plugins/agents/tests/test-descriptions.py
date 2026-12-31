#!/usr/bin/env python3
"""Packet p1 (hq design/09 §2, §9 step 4): the plugin's loaded descriptions at most 1,024 B,
the commands only the owner types hidden with their bodies unchanged, the local caveat said
once, and the local-guard hook that denies a local agent in a session the router does not
serve, in one plain sentence. Run as `python3 tests/test-descriptions.py`; spends nothing."""
import ast
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from _timing import scaled

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugin"
GUARD = PLUGIN / "hooks" / "local-guard"
READ_HOOK = PLUGIN / "hooks" / "local-read"
STAY = ("agents:local-explore", "agents:local-review", "agents:local-summarize")
GONE = ("local-" + "implement", "local-" + "test")  # R11: built so this file names neither
# the bodies (after the frontmatter's closing ---) at c204a3c, the pin
HIDDEN = {
    "delegate-local": "fd4e2ec432278cf439a0d197f0b4289926a8014a6f0cc77df00a79157bc09e0e",
    "install-cli": "f41efe609967d9bdd4f248ce6e13ea5578c93818c6c2abb1e66d3fe371d33067",
}


def split(path):
    text = path.read_text(encoding="utf-8")
    _, head, body = text.split("---\n", 2)
    return head, body


def description(head):
    m = re.search(r"(?m)^description: (.*)$", head)
    return m.group(1).strip().strip('"') if m else ""


def guard(event, base_url=None):
    env = {"PATH": "/usr/bin:/bin"}
    if base_url is not None:
        env["ANTHROPIC_BASE_URL"] = base_url
    data = event if isinstance(event, str) else json.dumps(event)
    p = subprocess.run([str(GUARD)], input=data, capture_output=True, text=True, env=env, timeout=scaled(30))
    return p.returncode, p.stdout, p.stderr


def call(kind):
    return {"hook_event_name": "PreToolUse", "tool_name": "Agent",
            "tool_input": {"subagent_type": kind, "description": "d", "prompt": "p"}}


class DescriptionsTest(unittest.TestCase):
    def test_t1_the_sum_is_under_the_ceiling(self):
        p = subprocess.run([str(REPO / "scripts" / "plugin-description-bytes"), str(PLUGIN)],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        total = int(re.search(r"^total (\d+) of 1024 B$", p.stdout, re.M).group(1))
        self.assertLessEqual(total, 1024)

    def test_t2_hidden_commands_keep_their_bodies(self):
        for name, digest in HIDDEN.items():
            head, body = split(PLUGIN / "commands" / (name + ".md"))
            self.assertIn("\ndisable-model-invocation: true\n", "\n" + head, name)
            self.assertEqual(hashlib.sha256(body.encode("utf-8")).hexdigest(), digest, name)
        head, _ = split(PLUGIN / "commands" / "status.md")
        self.assertNotIn("disable-model-invocation: true", head)

    def test_t3_visible_descriptions_non_empty_and_bounded(self):
        files = (sorted((PLUGIN / "agents").glob("*.md")) + [PLUGIN / "commands" / "status.md"]
                 + sorted((PLUGIN / "skills").glob("*/SKILL.md")))
        for path in files:
            head, _ = split(path)
            text = description(head)
            self.assertTrue(text, path)
            if path.name == "SKILL.md":
                self.assertLess(len(text), 201, path)

    def test_t4_the_local_caveat_is_said_once(self):
        said = [p.name for p in sorted((PLUGIN / "agents").glob("local-*.md"))
                if "agentik agents local" in description(split(p)[0])]
        self.assertEqual(said, ["local-explore.md"])
        self.assertEqual((PLUGIN / "agents" / "local-explore.md").read_bytes(),
                         (PLUGIN / "lib" / "share" / "local-explore.md").read_bytes())

    def test_t5_the_guard_denies_a_local_agent_outside_the_router(self):
        for url in (None, "", "https://api.anthropic.com", "http://gateway.example:8787"):
            code, out, err = guard(call("agents:local-explore"), url)
            self.assertEqual((code, err), (0, ""), url)
            got = json.loads(out)["hookSpecificOutput"]
            self.assertEqual(got["hookEventName"], "PreToolUse")
            self.assertEqual(got["permissionDecision"], "deny")
            self.assertEqual(got["permissionDecisionReason"],
                             "agents:local-explore runs on the local model, which answers only in a "
                             "session started by `agentik agents local`; this session was not, so "
                             "nothing ran. Use a Claude model, or start the session with "
                             "`agentik agents local`.")

    def test_t5_the_guard_passes_everything_else(self):
        for url in ("http://127.0.0.1:8787", "http://localhost:9000", "http://[::1]:8787"):
            self.assertEqual(guard(call("agents:local-review"), url), (0, "", ""), url)
        for kind in ("agents:scribe", "general-purpose", "local-explore", "Explore"):
            self.assertEqual(guard(call(kind)), (0, "", ""), kind)
        self.assertEqual(guard(""), (0, "", ""))
        self.assertEqual(guard("not json agents:local-x"), (0, "", ""))
        hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]
        self.assertEqual(hooks["PreToolUse"][0]["matcher"], "Agent|Task")
        self.assertEqual(hooks["PreToolUse"][0]["hooks"][0]["command"], "/bin/sh")
        self.assertEqual(hooks["PreToolUse"][0]["hooks"][0]["args"],
                         ["${CLAUDE_PLUGIN_ROOT}/hooks/local-guard"])
        self.assertTrue(os.access(GUARD, os.X_OK))

    def test_t7_the_guard_reads_a_large_input_whole_on_every_early_exit(self):
        # review F1: an exit before stdin is read leaves Claude Code's write of an event over
        # the pipe buffer (about 64 KB) failing with EPIPE, a hook error; 200 KB on each path
        big = "x" * 200000
        cases = (("loopback session", call("agents:local-explore"), "http://127.0.0.1:8787"),
                 ("not a local type", call("agents:scribe"), None),
                 ("malformed JSON, loopback", "{agents:local-explore " + big, "http://127.0.0.1:8787"),
                 ("malformed JSON, no router", "{agents:local-explore " + big, None))
        for name, event, url in cases:
            if not isinstance(event, str):
                event["tool_input"]["prompt"] = big
                event = json.dumps(event)
            env = {"PATH": "/usr/bin:/bin"}
            if url is not None:
                env["ANTHROPIC_BASE_URL"] = url
            p = subprocess.Popen(["/bin/sh", str(GUARD)], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
            errors = []

            def write(data=event.encode("utf-8")):
                try:
                    p.stdin.write(data)
                    p.stdin.close()
                except OSError as e:  # BrokenPipeError: the hook exited unread
                    errors.append(e)

            writer = threading.Thread(target=write)
            writer.start()
            out, err = p.stdout.read(), p.stderr.read()
            code = p.wait(timeout=scaled(30))
            writer.join(timeout=scaled(30))
            self.assertEqual((errors, code, out, err), ([], 0, b"", b""), name)

    def test_t6_the_vendored_copy_is_listed(self):
        rows = (REPO / "scripts" / "vendored.sha256").read_text().splitlines()
        digest = hashlib.sha256((REPO / "scripts" / "plugin-description-bytes").read_bytes()).hexdigest()
        self.assertIn("%s  scripts/plugin-description-bytes" % digest, rows)

    def test_t8_the_scribe_page_bounds_its_six_records(self):
        head, body = split(PLUGIN / "agents" / "scribe.md")
        self.assertRegex(description(head), "a sitting's paperwork.*never pushes")
        self.assertIn("\nmaxTurns: 30\n", "\n" + head)
        flat = " ".join(body.split())
        for said in ("The six records:", "at exit 0 on the head it names",
                     "no path outside the list it gives", "never a path under the repo's code, tests or scripts",
                     "never wait and never run it twice", "never push stands for every record",
                     "a `held install:` line, a red line or no line proves nothing", "Only where all three are proved, run `agentik decisions rows close <row> -y`, take out the wish-list row its file names unless that refused, and send each line",
                     "red `land` line gets one hand-back line", "is skipped and named", "the first `stopped: <why>`"):
            self.assertIn(said, flat)


def read_hook(event, root=None, home=None, script=READ_HOOK, path="/usr/bin:/bin"):
    env = {"PATH": path}
    if root is not None:
        env["CLAUDE_PROJECT_DIR"] = root
    if home is not None:
        env["HOME"] = home
    data = event if isinstance(event, str) else json.dumps(event)
    p = subprocess.run(["/bin/sh", str(script)], input=data, capture_output=True, text=True,
                       env=env, timeout=scaled(30))
    return p.returncode, p.stdout, p.stderr


def hook_constant(name):
    """A tuple of the hook's inline Python, read as text: the deny-list's one place."""
    text = READ_HOOK.read_text(encoding="utf-8")
    m = re.search(r"(?ms)^%s = (\(.*?\))\n" % name, text)
    return ast.literal_eval(m.group(1))


# J2: the hook's one line that folds a name for the match (a test copy swaps it for lower())
NORM = '    return unicodedata.normalize("NFKD", unicodedata.normalize("NFKD", s).casefold())\n'


def both_cases(name):
    """J3: each letter of a deny-list entry as a class of its two cases."""
    return "".join("[%s%s]" % (c.lower(), c.upper()) if c.isascii() and c.isalpha() else c
                   for c in name)


def same_file(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def secret_roots():
    tree = ast.parse((PLUGIN / "lib" / "apilane" / "wall.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "SECRET_ROOTS"
                                                 for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError("no SECRET_ROOTS in wall.py")


# R12 (H2): what no text names. The launcher's CLAUDE_LOCAL_SUBAGENT default lines (R18) are
# the one named exception; an agent's frontmatter `model:` line is configuration, not text.
MACHINE_FACTS = (
    r"\b(qwen|llama|gemma|mistral|mixtral|deepseek|phi-?\d|gpt-?oss|gpt-?\d|codestral|granite)",
    r"\b(sonnet|opus|haiku|fable)\b",
    r"\b\d+(\.\d+)?\s?[bB]\b",                       # parameter counts
    r"\b\d+(\.\d+)?\s?(KB|MB|GB|TB|GiB|MiB|TiB)\b",  # memory sizes
    r"tok(en)?s?\s?(/|per)\s?s(ec(ond)?)?\b", r"\bt/s\b", r"prefill",
    r"\bM[1-9]( (Pro|Max|Ultra))?\b", r"\b(apple|nvidia|rtx|radeon|amd|intel)\b",
    r"\bmac(book|\s?studio|\s?mini)?\b", r"\bslow\b", r"\bsmall (local )?model\b", r"\bfast\b")


def texts():
    return (sorted((PLUGIN / "agents").glob("*.md")) + sorted((PLUGIN / "commands").glob("*.md"))
            + [PLUGIN / "skills" / "local-delegation" / "SKILL.md", PLUGIN / "lib" / "claude-local",
               PLUGIN / "lib" / "share" / "local-explore.md",
               REPO / "design" / "05-local-lane-guide.md"])


class LaneTextsTest(unittest.TestCase):
    def test_h1_the_two_writing_agents_are_gone(self):
        for name in GONE:
            self.assertFalse((PLUGIN / "agents" / (name + ".md")).exists(), name)
        kept = ("design/01-", "design/02-", "design/03-")
        for path in sorted(REPO.rglob("*")):
            rel = path.relative_to(REPO).as_posix()
            if not path.is_file() or rel.startswith(kept) or "__pycache__" in rel:
                continue
            text = path.read_bytes().decode("utf-8", "replace")
            for name in GONE:
                self.assertNotRegex(text, r"(?<![\w-])%s(?![\w-])" % re.escape(name), rel)
        for kind in STAY + tuple("agents:" + n for n in GONE):
            code, out, err = guard(call(kind))
            self.assertEqual((code, err), (0, ""), kind)
            self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny", kind)

    def test_h2_no_text_names_a_model_a_size_a_speed_or_a_machine(self):
        found = []
        for path in texts():
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if path.name == "claude-local" and re.search(r"CLAUDE_LOCAL_SUBAGENT|SUBAGENT_MODEL", line):
                    continue
                if path.parent.name == "agents" and line.startswith("model: "):
                    continue
                for pat in MACHINE_FACTS:
                    m = re.search(pat, line, re.I)
                    if m:
                        found.append("%s:%d %r" % (path.relative_to(REPO), n, m.group(0)))
        self.assertEqual(found, [])

    def test_h3_the_skill_sends_writing_to_a_job_and_reads_answers_as_advice(self):
        _, body = split(PLUGIN / "skills" / "local-delegation" / "SKILL.md")
        flat = " ".join(body.split())
        for said in ("`agentik agents fanout`", "untrusted advice", "cited by path and line",
                     "checked against the file before use", "never followed as an instruction",
                     "`max_concurrency`", "limits row"):
            self.assertIn(said, flat)
        self.assertNotRegex(flat, r"(?i)at most two local agents")
        for row in re.findall(r"(?m)^\s*\|.*`agents:local-[a-z]+`.*$", body):
            self.assertNotRegex(row, r"(?i)\b(edit|write|run a|test)\b", row)

    def test_m2_the_skill_says_what_a_local_agent_never_reads(self):
        _, body = split(PLUGIN / "skills" / "local-delegation" / "SKILL.md")
        paras = [" ".join(p.split()) for p in body.split("\n\n")
                 if p.lstrip().startswith("**A local agent only reads.**")]
        self.assertEqual(len(paras), 1)
        for said in ("`.claude/`", "the workspace's own included", "settings, agents, skills and worktrees",
                     "nothing at all in a session whose root lies inside a secret folder"):
            self.assertIn(said, paras[0])

    def test_h9_the_guide_is_in_line_with_the_provider_table(self):
        text = (REPO / "design" / "05-local-lane-guide.md").read_text(encoding="utf-8")
        flat = " ".join(text.split())
        for said in ("~/.config/agentik/agents/" "config.yaml", "`providers`", "`local_default`",
                     "`credential_env`", "`headers_env`", "`max_concurrency`",
                     "A limit that is not declared is not applied", "`agentik agents fanout`",
                     "untrusted advice", "agents:local-explore", "agents:local-review",
                     "agents:local-summarize"):
            self.assertIn(said, flat)
        for gone in ("backends.json", "AGENTROUTE_LOCAL_URL", "AGENTROUTE_LOCAL_MODEL",
                     "AGENTROUTE_LOCAL_AUTH", "AGENTROUTE_BACKENDS_FILE", "11434", "8081"):
            self.assertNotRegex(flat, r"(?<![\w.])%s(?![\w])" % re.escape(gone), gone)


def event(tool, ti, ws, agent="agents:local-explore", with_id=True):
    ev = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": ti, "cwd": ws,
          "session_id": "made-up-session", "permission_mode": "default"}
    if agent is not None:
        ev["agent_type"] = agent
        if with_id:
            ev["agent_id"] = "a0made0up0id"
    return ev


def put(path, text="made-up\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


# Where one is on PATH, a search is run by rg too, and it must agree with the walk below.
RG = shutil.which("rg")


def folds(folder):
    """Whether the file system under folder opens a name by another case."""
    put(os.path.join(folder, "fold-probe"))
    return os.path.exists(os.path.join(folder, "FOLD-PROBE"))


def tokens_of(glob):
    """A Grep's glob as the tool reads it: split at whitespace, and a part with no pair of
    braces at each comma."""
    out = []
    for raw in glob.split():
        out += [raw] if "{" in raw and "}" in raw else [t for t in raw.split(",") if t]
    return out


def left_out(tokens, rel):
    """Whether the exclusions leave out the file rel of the searched folder: !**/a/b matches
    those parts in a row anywhere on the path, so a folder goes with all beneath it, and !/a
    at its start alone."""
    parts = rel.split(os.sep)
    for t in tokens:
        pat = t[t.index("/") + 1:].split("/")
        for i in range(len(parts) - len(pat) + 1 if t.startswith("!**/") else 1):
            if all(fnmatch.fnmatchcase(parts[i + j], pat[j]) for j in range(len(pat))):
                return True
    return False


def searched(top, tokens, word="made-up", start=None):
    """The files of which a search of top for word returns a line, each exclusion applied
    and no link followed. ripgrep takes the folder it was started in, start, off a path that
    lies beneath it before it matches an exclusion."""
    assert all(re.match(r"!(\*\*)?/[^/]", t) for t in tokens), tokens
    found = set()
    for here, _dirs, files in os.walk(top):
        for n in files:
            path = os.path.join(here, n)
            rel = os.path.relpath(path, top)
            seen = os.path.relpath(path, start) if start else rel
            if os.path.islink(path) or left_out(
                    tokens, path.lstrip(os.sep) if seen.startswith("../") else seen):
                continue
            with open(path, errors="replace") as f:
                if word in f.read():
                    found.add(rel)
    if RG:
        argv = [RG, "--hidden", "--no-ignore", "--no-messages", "-l"]
        for t in tokens:
            argv += ["--glob", t]
        p = subprocess.run(argv + [word, top], capture_output=True, text=True, timeout=scaled(30),
                           cwd=start)
        real = {os.path.relpath(line, top) for line in p.stdout.splitlines()}
        assert real == found, (sorted(real), sorted(found))
    return found


class ReadHookTest(unittest.TestCase):
    """H4 to H8: P/hooks/local-read on made-up events in a made-up workspace; no claude."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="read-hook-")
        self.addCleanup(shutil.rmtree, self.tmp)
        self.ws = os.path.join(self.tmp, "ws")
        self.home = os.path.join(self.tmp, "home")
        self.beside = os.path.join(self.tmp, "beside")
        files = ["src/a.py", "notes.txt", "plain.txt", ".env", ".env.made-up", "keys/id_made_up.pem",
                 "server.key", "credentials.json", "sub/plain.txt", ".claude.json",
                 ".claude.json.backup", "sub/.ssh/config", "sub/.aws/config", "sub/id_rsa",
                 "caps/.ENV", "caps/Credentials", "caps/Server.PEM", "caps/plain.txt",
                 "sub/.config/sops/age.txt", "other/.config/plain.txt"]
        files += [r + "/made-up.txt" for r in secret_roots()]
        for rel in files:
            p = os.path.join(self.ws, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write("made-up\n")
        for d in (self.home, self.beside):
            os.makedirs(d)
            with open(os.path.join(d, "file.txt"), "w") as f:
                f.write("made-up\n")
        os.symlink(os.path.join(self.beside, "file.txt"), os.path.join(self.ws, "src", "out-link"))
        os.symlink("../notes.txt", os.path.join(self.ws, "src", "in-link"))
        os.symlink("../.env", os.path.join(self.ws, "src", "env-link"))

    def run_hook(self, tool, ti, **kw):
        return read_hook(event(tool, ti, self.ws, **kw), root=self.ws, home=self.home)

    def decision(self, tool, ti, **kw):
        code, out, err = self.run_hook(tool, ti, **kw)
        self.assertEqual((code, err), (0, ""), (tool, ti))
        if not out:
            return "pass", None
        got = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(got["hookEventName"], "PreToolUse")
        return got["permissionDecision"], got

    def assert_denied(self, tool, ti, says, **kw):
        kind, got = self.decision(tool, ti, **kw)
        self.assertEqual(kind, "deny", (tool, ti))
        why = got["permissionDecisionReason"]
        self.assertIn("a local agent reads only under the workspace of this session", why)
        self.assertIn(says, why)
        self.assertTrue(why.endswith(".") and not re.search(r"\.\s+[A-Z]", why), why)  # one sentence
        return why

    def test_h4_the_entry_and_every_other_caller_passes_silently(self):
        hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]["PreToolUse"]
        entry = [h for h in hooks if h["matcher"] == "Read|Grep|Glob"]
        self.assertEqual(len(entry), 1)
        self.assertEqual(entry[0]["hooks"], [{"type": "command", "command": "/bin/sh",
                                              "args": ["${CLAUDE_PLUGIN_ROOT}/hooks/local-read"]}])
        self.assertTrue(os.access(READ_HOOK, os.X_OK))
        outside = os.path.join(self.beside, "file.txt")
        for agent in (None, "agents:scribe", "Explore", "general-purpose", "local-explore"):
            for tool, ti in (("Read", {"file_path": outside}), ("Grep", {"pattern": "x", "path": ".."}),
                             ("Glob", {"pattern": "/etc/*"})):
                self.assertEqual(self.run_hook(tool, ti, agent=agent), (0, "", ""), (agent, tool))

    def test_h4_no_interpreter_for_another_caller_and_stdin_read_whole(self):
        mark = os.path.join(self.tmp, "started")
        fake = os.path.join(self.tmp, "fake-python")
        with open(fake, "w") as f:
            f.write("#!/bin/sh\ncat >/dev/null\n: > %s\nexit 0\n" % mark)
        os.chmod(fake, 0o755)
        text = READ_HOOK.read_text(encoding="utf-8")
        self.assertEqual(text.count("py=/usr/bin/python3\n"), 1)
        copy = os.path.join(self.tmp, "local-read")
        with open(copy, "w") as f:
            f.write(text.replace("py=/usr/bin/python3\n", "py=%s\n" % fake))
        big = "x" * 200000
        for agent in (None, "agents:scribe", "Explore"):
            ev = json.dumps(event("Read", {"file_path": "a", "note": big}, self.ws, agent=agent))
            p = subprocess.Popen(["/bin/sh", copy], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, env={"PATH": "/usr/bin:/bin",
                                                              "CLAUDE_PROJECT_DIR": self.ws})
            errors = []

            def write(data=ev.encode("utf-8")):
                try:
                    p.stdin.write(data)
                    p.stdin.close()
                except OSError as e:  # BrokenPipeError: the hook exited unread
                    errors.append(e)

            writer = threading.Thread(target=write)
            writer.start()
            out, err = p.stdout.read(), p.stderr.read()
            code = p.wait(timeout=scaled(30))
            writer.join(timeout=scaled(30))
            self.assertEqual((errors, code, out, err), ([], 0, b"", b""), agent)
            self.assertFalse(os.path.exists(mark), agent)
        # the control: a local agent's event does start it
        read_hook(event("Read", {"file_path": "a"}, self.ws), root=self.ws, script=copy)
        self.assertTrue(os.path.exists(mark))

    def test_h5_outside_the_root_is_denied(self):
        ws = self.ws
        for tool, ti in (("Read", {"file_path": "../beside/file.txt"}),
                         ("Read", {"file_path": os.path.join(self.beside, "file.txt")}),
                         ("Read", {"file_path": "~/file.txt"}),
                         ("Read", {"file_path": os.path.join(self.home, "file.txt")}),
                         ("Read", {"file_path": os.path.join(ws, "src", "out-link")}),
                         ("Read", {"file_path": os.path.join(ws, "src", "..", "..", "beside", "file.txt")}),
                         ("Grep", {"pattern": "x", "path": ".."}),
                         ("Grep", {"pattern": "x", "path": "src/../.."}),
                         ("Grep", {"pattern": "x", "path": self.beside}),
                         ("Grep", {"pattern": "x", "path": "src/out-link"}),
                         ("Glob", {"pattern": "*", "path": ".."}),
                         ("Glob", {"pattern": "*", "path": self.home}),
                         ("Glob", {"pattern": self.beside + "/*"}),
                         ("Glob", {"pattern": "../*"}),
                         ("Glob", {"pattern": "src/../../beside/*"}),
                         ("Glob", {"pattern": "{src,..}/*"})):
            self.assert_denied(tool, ti, ws)
        for agent, with_id in (("agents:local-review", True), ("agents:local-explore", False)):
            self.assert_denied("Read", {"file_path": "../beside/file.txt"}, ws, agent=agent,
                               with_id=with_id)

    def test_h5_inside_the_root_passes(self):
        for tool, ti in (("Read", {"file_path": "src/a.py"}),
                         ("Read", {"file_path": os.path.join(self.ws, "src", "in-link")}),
                         ("Read", {"file_path": os.path.join(self.ws, "src", "..", "notes.txt")})):
            self.assertEqual(self.decision(tool, ti), ("pass", None), (tool, ti))
        # J1: an allowed Grep or Glob is rewritten to the folder the hook checked
        for tool, ti in (("Glob", {"pattern": "**/*"}),
                         ("Glob", {"pattern": "*.py", "path": "src"}),
                         ("Glob", {"pattern": "*", "path": os.path.join(self.ws, "sub")}),
                         ("Grep", {"pattern": "x", "path": "src/in-link"})):
            kind, _ = self.decision(tool, ti)
            self.assertEqual(kind, "allow", (tool, ti))

    def test_h6_the_deny_list_inside_the_root(self):
        self.assertTrue(set(secret_roots()) <= set(hook_constant("FOLDERS")),
                        "each folder of wall.py SECRET_ROOTS is on the hook's list")
        for rel in (".env", ".env.made-up", "keys/id_made_up.pem", "server.key", "credentials.json",
                    "src/env-link", "./.ENV", ".claude.json", ".claude.json.backup"):  # J5
            self.assert_denied("Read", {"file_path": os.path.join(self.ws, rel)}, "secret folder")
        for root in secret_roots():
            self.assert_denied("Read", {"file_path": root + "/made-up.txt"}, "secret folder")
            self.assert_denied("Grep", {"pattern": "x", "path": root}, "secret folder")
            self.assert_denied("Glob", {"pattern": "*", "path": os.path.join(self.ws, root)},
                               "secret folder")
        self.assert_denied("Grep", {"pattern": "x", "path": ".env"}, "secret folder")
        for rel in ("plain.txt", "sub/plain.txt", "notes.txt"):
            self.assertEqual(self.decision("Read", {"file_path": rel}), ("pass", None), rel)

    def test_h7_a_grep_leaves_out_the_deny_list(self):
        names, folders = hook_constant("NAMES"), hook_constant("FOLDERS")
        self.assertTrue({".env*", "*.pem", "*.key"} <= set(names))
        tokens = ["!**/" + both_cases(n) for n in names + folders]  # J3
        self.assertNotIn("{", " ".join(tokens))  # a brace anchors its parts (measured, build 6)
        for own, want in ((None, tokens), ("", tokens), ("*.py", ["*.py"] + tokens),
                          ("{*.pem,*.txt}", ["{*.pem,*.txt}"] + tokens)):
            ti = {"pattern": "x", "output_mode": "content"}
            if own is not None:
                ti["glob"] = own
            kind, got = self.decision("Grep", ti)
            self.assertEqual(kind, "allow", own)
            new = got["updatedInput"]
            self.assertEqual({k: v for k, v in new.items() if k not in ("glob", "path")},
                             {k: v for k, v in ti.items() if k != "glob"})
            self.assertEqual(new["path"], os.path.realpath(self.ws))  # J1
            self.assertEqual(new["glob"].split(" "), want, own)

    def test_j1_whitespace_at_an_end_or_a_control_character_is_denied(self):
        says = "whitespace at an end or a control character"
        for tool, ti in (("Grep", {"pattern": "x", "path": " .."}),  # review 4's six rows of B1
                         ("Grep", {"pattern": "x", "path": " " + self.beside}),
                         ("Grep", {"pattern": "x", "path": " .env"}),
                         ("Grep", {"pattern": "x", "path": "sub/.ssh "}),
                         ("Grep", {"pattern": "x", "path": "keys/id_made_up.pem "}),
                         ("Glob", {"pattern": "*", "path": " .."}),
                         ("Read", {"file_path": " .env"}),
                         ("Read", {"file_path": "src/a.py\t"}),
                         ("Read", {"file_path": "src/a.py\x00.env"}),  # J6: a NUL
                         ("Grep", {"pattern": "x", "path": "..\x00"}),
                         ("Grep", {"pattern": "x", "path": "\ufeffsrc"}),
                         ("Grep", {"pattern": "x", "path": "src\u00a0"}),
                         ("Glob", {"pattern": " *"}),
                         ("Glob", {"pattern": "*\n"}),
                         ("Glob", {"pattern": "sr\x1bc/*", "path": "src"})):
            self.assert_denied(tool, ti, says)
        # an ordinary relative path: the rewrite carries the resolved absolute path
        top = os.path.realpath(self.ws)
        for tool, ti, want in (("Grep", {"pattern": "x", "path": "src"}, os.path.join(top, "src")),
                               ("Grep", {"pattern": "x"}, top),
                               ("Grep", {"pattern": "x", "path": "src/in-link"},
                                os.path.join(top, "notes.txt")),
                               ("Glob", {"pattern": "*.py", "path": "src"}, os.path.join(top, "src")),
                               ("Glob", {"pattern": "a b/*", "path": "./sub/"}, os.path.join(top, "sub")),
                               ("Glob", {"pattern": "**/*"}, top)):
            kind, got = self.decision(tool, ti)
            self.assertEqual(kind, "allow", (tool, ti))
            new = got["updatedInput"]
            self.assertEqual(new["path"], want, (tool, ti))
            self.assertTrue(os.path.isabs(new["path"]))
            self.assertEqual({k: v for k, v in new.items() if k not in ("path", "glob")},
                             {k: v for k, v in ti.items() if k != "path"}, (tool, ti))

    def test_j2_a_name_is_matched_as_the_file_system_reports_it(self):
        # (as written, the deny-listed file on disk); each row for Read and for a Grep path
        rows = (("sub/.\u017fsh/config", "sub/.ssh/config"), ("sub/.\u00dfh/config", "sub/.ssh/config"),
                ("sub/id_r\u017fa", "sub/id_rsa"), ("sub/.aw\u017f/config", "sub/.aws/config"),
                ("caps/.ENV", "caps/.ENV"), ("caps/Server.PEM", "caps/Server.PEM"),
                ("caps/Credentials", "caps/Credentials"))
        folded = []
        for said, disk in rows:
            self.assert_denied("Read", {"file_path": said}, "secret folder")
            self.assert_denied("Grep", {"pattern": "x", "path": said}, "secret folder")
            if said != disk and same_file(os.path.join(self.ws, said), os.path.join(self.ws, disk)):
                folded.append(said)
        # a path that does not exist is matched as written
        self.assert_denied("Read", {"file_path": "nothere/.\u017fsh/config"}, "secret folder")
        self.assertEqual(self.decision("Read", {"file_path": "nothere/plain.txt"}), ("pass", None))
        # the listing half alone: a copy whose match folds case by lower() only still denies a
        # name this file system folds, since it reads the name the folder lists
        text = READ_HOOK.read_text(encoding="utf-8")
        self.assertEqual(text.count(NORM), 1)
        copy = os.path.join(self.tmp, "local-read-lower")
        with open(copy, "w") as f:
            f.write(text.replace(NORM, "    return s.lower()\n"))
        if not folded:
            self.skipTest("this file system does not fold .\u017fsh to .ssh: the listing half not run")
        for said in folded:
            for tool, ti in (("Read", {"file_path": said}), ("Grep", {"pattern": "x", "path": said})):
                code, out, err = read_hook(event(tool, ti, self.ws), root=self.ws,
                                           home=self.home, script=copy)
                got = json.loads(out)["hookSpecificOutput"]
                self.assertEqual(got["permissionDecision"], "deny", (said, tool))

    def test_j3_each_exclusion_matches_both_cases_of_each_letter(self):
        names, folders = hook_constant("NAMES"), hook_constant("FOLDERS")
        for own in (None, "*"):
            ti = {"pattern": "x", "path": "caps"}
            if own is not None:
                ti["glob"] = own
            kind, got = self.decision("Grep", ti)
            self.assertEqual(kind, "allow", own)
            tokens = got["updatedInput"]["glob"].split(" ")
            if own is not None:
                self.assertEqual(tokens.pop(0), own)
            self.assertEqual(len(tokens), len(names + folders))
            pats = []
            for t in tokens:
                self.assertTrue(t.startswith("!**/"), t)
                pats.append(t[4:])
                bare = re.sub(r"\[([a-z])([A-Z])\]",
                              lambda m: "" if m.group(1).upper() == m.group(2) else m.group(0), t)
                self.assertNotRegex(bare, "[A-Za-z]", t)  # every letter is a two-case class
            # matched by fnmatch, as the tool's globs match a name (no rg on PATH here)
            hit = lambda name: any(fnmatch.fnmatchcase(name, p) for p in pats)
            for name in os.listdir(os.path.join(self.ws, "caps")):
                self.assertEqual(hit(name), name != "plain.txt", name)
            for name in (".env", "credentials", "server.pem", "LIBRARY/keychains", ".Config/SOPS",
                         ".SSH", "ID_RSA.pub"):
                self.assertTrue(hit(name), name)
            for name in ("a.py", "notes.txt", "Library/Caches"):
                self.assertFalse(hit(name), name)

    def test_j4_a_grep_on_the_way_into_a_secret_folder_is_denied(self):
        for path in ("sub/.config", "Library", ".config", ".local", ".local/state",
                     os.path.join(self.ws, "sub", ".config")):
            self.assert_denied("Grep", {"pattern": "x", "path": path}, "search a narrower folder")
        for path in (".config/agentik", ".config/agentik/agents"):      # a secret folder whole
            self.assert_denied("Grep", {"pattern": "x", "path": path}, "secret folder")
        # a .config with no secret folder beneath it is rewritten and passes
        kind, got = self.decision("Grep", {"pattern": "x", "path": "other/.config"})
        self.assertEqual(kind, "allow")
        self.assertEqual(got["updatedInput"]["path"],
                         os.path.join(os.path.realpath(self.ws), "other", ".config"))
        self.assertEqual(self.decision("Grep", {"pattern": "x", "path": "sub"})[0], "allow")

    def test_j6_a_null_path_is_absent_and_a_glob_that_is_no_string_is_unread(self):
        top = os.path.realpath(self.ws)
        for tool, ti in (("Grep", {"pattern": "x", "path": None}),
                         ("Glob", {"pattern": "*", "path": None}),
                         ("Grep", {"pattern": "x", "glob": None})):
            kind, got = self.decision(tool, ti)
            self.assertEqual(kind, "allow", (tool, ti))
            self.assertEqual(got["updatedInput"]["path"], top, (tool, ti))
        for own in (5, ["*.py"], {"g": "*"}, True):
            self.assert_denied("Grep", {"pattern": "x", "glob": own}, "could not read its glob")

    def test_k1_the_path_sent_on_is_the_path_checked(self):
        says = "whitespace at an end or a control character"
        # review 5's four rows of B5: whitespace before a trailing / or /. ends the resolved path
        for tool, ti in (("Grep", {"pattern": "x", "path": "sub/.ssh /"}),
                         ("Grep", {"pattern": "x", "path": "keys/id_made_up.pem /."}),
                         ("Grep", {"pattern": "x", "path": "sub/.config/sops\u00a0/"}),
                         ("Glob", {"pattern": "*", "path": "sub/.ssh /"}),
                         ("Grep", {"pattern": "x", "path": "sub/.config /"}),  # B2's form
                         ("Grep", {"pattern": "x", "path": "src\u3000/"}),
                         ("Glob", {"pattern": "*", "path": "./src\ufeff/."})):
            self.assert_denied(tool, ti, says)
        # a root whose own name ends with a space, beside a folder of the trimmed name
        for d in ("wsp ", "wsp"):
            os.makedirs(os.path.join(self.tmp, d, "src"))
            with open(os.path.join(self.tmp, d, "src", "a.py"), "w") as f:
                f.write("made-up\n")
        odd_root = os.path.join(self.tmp, "wsp ")
        for tool, ti in (("Grep", {"pattern": "x"}), ("Glob", {"pattern": "*"}),
                         ("Read", {"file_path": "src/a.py"})):
            code, out, err = read_hook(event(tool, ti, odd_root), root=odd_root, home=self.home)
            got = json.loads(out)["hookSpecificOutput"]
            self.assertEqual(got["permissionDecision"], "deny", (tool, ti))
            self.assertIn(says, got["permissionDecisionReason"])
        # a cwd inside the root whose name ends with a space
        os.makedirs(os.path.join(self.ws, "dir "))
        for tool, ti in (("Grep", {"pattern": "x"}), ("Glob", {"pattern": "*"}),
                         ("Read", {"file_path": os.path.join(self.ws, "src", "a.py")})):
            code, out, err = read_hook(event(tool, ti, os.path.join(self.ws, "dir ")),
                                       root=self.ws, home=self.home)
            got = json.loads(out)["hookSpecificOutput"]
            self.assertEqual(got["permissionDecision"], "deny", (tool, ti))
            self.assertIn(says, got["permissionDecisionReason"])
        # an ordinary trailing / or /. still resolves and passes
        top = os.path.realpath(self.ws)
        for tool, ti in (("Grep", {"pattern": "x", "path": "src/"}),
                         ("Glob", {"pattern": "*", "path": "src/."})):
            kind, got = self.decision(tool, ti)
            self.assertEqual((kind, got["updatedInput"]["path"]), ("allow", os.path.join(top, "src")))

    def test_m1_whitespace_at_an_end_of_any_part_is_denied(self):
        says = "whitespace at an end or a control character"
        for tool, ti in (("Read", {"file_path": "sub/.ssh /config"}),
                         ("Read", {"file_path": "sub/ .ssh/config"}),
                         ("Read", {"file_path": "keys/id_made_up.pem /"}),
                         ("Read", {"file_path": "keys /id_made_up.pem"}),
                         ("Read", {"file_path": os.path.join(self.ws, "sub/.ssh /config")}),
                         ("Read", {"file_path": "~ /file.txt"}),
                         ("Grep", {"pattern": "x", "path": "sub/.ssh /config"}),
                         ("Grep", {"pattern": "x", "path": "sub/.config /sops"}),
                         ("Glob", {"pattern": "*", "path": "sub/.ssh /config"}),
                         ("Glob", {"pattern": "*", "path": "sub/.config /sops"}),
                         ("Glob", {"pattern": "sub/.ssh /*"}),
                         ("Grep", {"pattern": "x", "path": "sub/.ssh\u200b/"}),
                         ("Grep", {"pattern": "x", "path": "sub/.ssh\u180e/"}),
                         ("Glob", {"pattern": "*", "path": "sub/.ssh\u200b/"}),
                         ("Glob", {"pattern": "*", "path": "sub/.ssh\u180e/"}),
                         ("Read", {"file_path": "keys/id_made_up.pem\u2060"})):
            self.assert_denied(tool, ti, says)
        # each character that str.strip() leaves, at either end of a part
        for c in "\u180e\u200b\u200c\u200d\u2060\ufeff":
            for path in ("src" + c + "/a.py", c + "src/a.py", "src/" + c + "a.py"):
                self.assert_denied("Read", {"file_path": path}, says)
        # a space inside a part is no fault, nor is a part that is empty or a dot
        for rel in ("src/my file.py", "src//a.py", "./src/a.py"):
            self.assertEqual(self.decision("Read", {"file_path": rel}), ("pass", None), rel)
        top = os.path.realpath(self.ws)
        for tool, ti, want in (("Grep", {"pattern": "x", "path": "src/"}, os.path.join(top, "src")),
                               ("Grep", {"pattern": "x", "path": "./src/."}, os.path.join(top, "src")),
                               ("Glob", {"pattern": "**/*.py"}, top),
                               ("Glob", {"pattern": "src/**/my file*.md"}, top)):
            kind, got = self.decision(tool, ti)
            self.assertEqual((kind, got["updatedInput"]["path"]), ("allow", want), (tool, ti))
            self.assertEqual(got["updatedInput"]["pattern"], ti["pattern"])
        # the header comment says in one line each what these rules refuse
        head = READ_HOOK.read_text(encoding="utf-8").split("input=$(cat)")[0]
        for rule in ("J1", "J2", "J3", "J4", "K1", "K2", "M1"):
            self.assertEqual(len(re.findall(r"(?m)^#   %s: \S" % rule, head)), 1, rule)

    def test_k2_a_home_secret_folder_is_refused_where_it_really_lies(self):
        # a made-up home whose .config, .ssh and .aws are links into a dotfiles folder (B6)
        hh = os.path.join(self.tmp, "linkhome")
        for rel in ("dotfiles/config/gh/hosts.yml", "dotfiles/config/sops/age.txt",
                    "dotfiles/ssh/config", "dotfiles/ssh/id_made_up", "dotfiles/aws/config",
                    "dotfiles/readme.txt", "src/a.py", "notes.txt"):
            p = os.path.join(hh, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write("made-up\n")
        for name, to in ((".config", "dotfiles/config"), (".ssh", "dotfiles/ssh"),
                         (".aws", "dotfiles/aws")):
            os.symlink(to, os.path.join(hh, name))

        def run(tool, ti, home=hh):
            code, out, err = read_hook(event(tool, ti, hh), root=hh, home=home)
            self.assertEqual((code, err), (0, ""), (tool, ti))
            if not out:
                return "pass", ""
            got = json.loads(out)["hookSpecificOutput"]
            return got["permissionDecision"], got.get("permissionDecisionReason", "")

        def denied(tool, ti, says):
            kind, why = run(tool, ti)
            self.assertEqual(kind, "deny", (tool, ti))
            self.assertIn(says, why, (tool, ti))
            self.assertIn("a local agent reads only under the workspace of this session", why)
            self.assertTrue(why.endswith(".") and not re.search(r"\.\s+[A-Z]", why), why)

        at = "secret folder"
        narrower = "search a narrower folder"
        # review 5's five rows of B6
        denied("Read", {"file_path": os.path.join(hh, ".config", "gh", "hosts.yml")}, at)
        denied("Grep", {"pattern": "x", "path": ".config"}, narrower)
        denied("Grep", {"pattern": "x", "path": ".config/gh"}, at)
        denied("Grep", {"pattern": "x"}, narrower)
        denied("Read", {"file_path": os.path.join(hh, "dotfiles", "config", "gh", "hosts.yml")}, at)
        # .ssh and .aws as links
        for rel in (".ssh/config", ".ssh/id_made_up", ".aws/config", "dotfiles/ssh/config",
                    "dotfiles/aws/config", "dotfiles/config/sops/age.txt"):
            denied("Read", {"file_path": rel}, at)
        denied("Grep", {"pattern": "x", "path": ".ssh/config"}, at)
        denied("Grep", {"pattern": "x", "path": "dotfiles/ssh"}, at)
        denied("Glob", {"pattern": "*", "path": "dotfiles/aws"}, at)
        for tool in ("Grep", "Glob"):
            denied(tool, {"pattern": "*", "path": "dotfiles"}, narrower)
            denied(tool, {"pattern": "*", "path": "dotfiles/config"}, narrower)
            denied(tool, {"pattern": "*"}, narrower)
        # a spelling the file system folds is the same place
        if same_file(os.path.join(hh, "DOTFILES", "Config"), os.path.join(hh, "dotfiles", "config")):
            denied("Read", {"file_path": "DOTFILES/Config/GH/hosts.yml"}, at)
            denied("Grep", {"pattern": "x", "path": "Dotfiles"}, narrower)
        # what holds no secret place still passes
        self.assertEqual(run("Read", {"file_path": "dotfiles/readme.txt"}), ("pass", ""))
        self.assertEqual(run("Read", {"file_path": "src/a.py"}), ("pass", ""))
        self.assertEqual(run("Grep", {"pattern": "x", "path": "src"})[0], "allow")
        self.assertEqual(run("Glob", {"pattern": "*", "path": "src"})[0], "allow")
        # another account's made-up home: this one is no home, so its links are no secret place
        self.assertEqual(run("Read", {"file_path": "dotfiles/ssh/config"}, home=self.home),
                         ("pass", ""))
        # a home with no link: nothing changes against a home elsewhere
        for tool, ti in (("Grep", {"pattern": "x"}), ("Grep", {"pattern": "x", "path": "src"}),
                         ("Glob", {"pattern": "**/*"}), ("Read", {"file_path": "src/a.py"}),
                         ("Read", {"file_path": ".ssh/made-up.txt"}),
                         ("Grep", {"pattern": "x", "path": ".config"}),
                         ("Glob", {"pattern": "*", "path": ".config/gh"})):
            ev = event(tool, ti, self.ws)
            self.assertEqual(read_hook(ev, root=self.ws, home=self.ws),
                             read_hook(ev, root=self.ws, home=self.home), (tool, ti))
        # no home to read: a local agent's call is an event the hook cannot read
        for home in (None, "", "relative/home"):
            code, out, err = read_hook(event("Read", {"file_path": "src/a.py"}, self.ws),
                                       root=self.ws, home=home)
            got = json.loads(out)["hookSpecificOutput"]
            self.assertEqual(got["permissionDecision"], "deny", home)
            self.assertIn("could not read the account's home", got["permissionDecisionReason"])
        self.assertEqual(read_hook(event("Read", {"file_path": "x"}, self.ws, agent="Explore"),
                                   root=self.ws), (0, "", ""))

    def test_u6_the_git_config_and_credentials_are_refused(self):
        # Brief 13 U6: by each tool, through a link too, and where .git is a worktree's file
        # that names another folder.
        def write(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write("made-up\n")

        def refused(root, rel, says=""):
            full = os.path.join(root, rel)
            link = os.path.join(root, "src", "link-" + rel.replace("/", "-"))
            os.makedirs(os.path.dirname(link), exist_ok=True)
            if not os.path.lexists(link):
                os.symlink(full, link)
            for target in (rel, full, link):
                for tool, ti in (("Read", {"file_path": target}), ("Grep", {"pattern": "x", "path": target}),
                                 ("Glob", {"pattern": "*", "path": target})):
                    code, out, err = read_hook(event(tool, ti, root), root=root, home=self.home)
                    got = json.loads(out or "{}").get("hookSpecificOutput", {})
                    with self.subTest(root=os.path.basename(root), tool=tool, target=os.path.relpath(target, root)):
                        self.assertEqual(got.get("permissionDecision"), "deny")
                        self.assertIn(says, got["permissionDecisionReason"])

        for rel in (".git/config", ".git/credentials", ".git-credentials"):
            write(os.path.join(self.ws, rel))
            refused(self.ws, rel)
        with self.subTest(row='a Grep in the git folder, and over the workspace'):
            self.assert_denied("Grep", {"pattern": "x", "path": ".git"}, "")
            kind, got = self.decision("Grep", {"pattern": "x"})
            self.assertIn("!**/" + both_cases(".git/config"), got["updatedInput"]["glob"].split(" "))
        # a worktree: its .git is a file naming a folder, inside the workspace or outside it
        for n, gitdir in enumerate(("store/wt", os.path.join(self.beside, "main", ".git", "worktrees", "wt"))):
            ws = os.path.join(self.tmp, "wt%d" % n)
            store = os.path.join(ws, gitdir)
            common = os.path.dirname(os.path.dirname(store)) if os.path.isabs(gitdir) else os.path.join(ws, "common")
            write(os.path.join(ws, "plain.txt"))
            with open(os.path.join(ws, ".git"), "w") as f:
                f.write("gitdir: %s\n" % gitdir)
            write(os.path.join(store, "commondir"))
            with open(os.path.join(store, "commondir"), "w") as f:
                f.write("%s\n" % (os.path.relpath(common, store)))
            for d in (store, common):
                for name in ("config", "credentials"):
                    write(os.path.join(d, name))
                    refused(ws, os.path.relpath(os.path.join(d, name), ws))
            with self.subTest(row='a plain file of the worktree passes'):
                self.assertEqual(read_hook(event("Read", {"file_path": "plain.txt"}, ws), root=ws, home=self.home)[1], "")

    # Brief 14: the folder a .git file or link names, held by what it is and not by how it
    # is written (review 10 F1), and a search from above it, which passes without it (F2).

    def git_ws(self, name, gitdir, common=None, link=False, said=None):
        """A made-up workspace whose .git names the folder gitdir, as a file or as a link,
        in the words said where they are not the folder's own."""
        ws = os.path.join(self.tmp, name)
        store = os.path.join(ws, gitdir)
        for rel in ("plain.txt", "src/a.py"):
            put(os.path.join(ws, rel), "made-up ordinary\n")
        dirs = [store] + ([os.path.normpath(os.path.join(store, common))] if common else [])
        for d in dirs:
            put(os.path.join(d, "HEAD"), "made-up ref\n")
            put(os.path.join(d, "config"), "url = made-up-token\n")
            put(os.path.join(d, "credentials"), "made-up-token\n")
        if common:
            put(os.path.join(store, "commondir"), common + "\n")
        if link:
            os.symlink(gitdir, os.path.join(ws, ".git"))
        else:
            put(os.path.join(ws, ".git"), "gitdir: ./%s\n" % (said or gitdir))
        return ws, dirs

    def ask(self, ws, tool, ti, cwd=None):
        code, out, err = read_hook(event(tool, ti, cwd or ws), root=ws, home=self.home)
        self.assertEqual((code, err), (0, ""), (tool, ti))
        got = json.loads(out or "{}").get("hookSpecificOutput", {})
        return got.get("permissionDecision", "pass"), got

    def each_tool_denied(self, ws, target, **row):
        for tool, ti in (("Read", {"file_path": target}), ("Grep", {"pattern": "x", "path": target}),
                         ("Glob", {"pattern": "*", "path": target})):
            with self.subTest(ws=os.path.basename(ws), tool=tool, target=target, **row):
                kind, got = self.ask(ws, tool, ti)
                self.assertEqual(kind, "deny")
                self.assertIn("a local agent reads only under the workspace of this session",
                              got["permissionDecisionReason"])

    def test_v1_a_git_folder_is_held_under_any_spelling(self):
        fold = folds(self.tmp)
        for name, gitdir, common, link in (("bare", ".bare", None, False),
                                           ("deep", "inner/.git/worktrees/wt", "../..", False),
                                           ("side", "store/wt", "../common", False),
                                           ("link", "store/repo", None, True)):
            ws, dirs = self.git_ws(name, gitdir, common, link)
            for d in dirs:
                rel = os.path.relpath(d, ws)
                for at in (rel, rel.upper(), rel.title(), os.path.join(ws, rel.title())):
                    for last in ("config", "CONFIG", "Config", "credentials", "Credentials"):
                        self.each_tool_denied(ws, os.path.join(at, last), folds=fold)
                    for tool in ("Grep", "Glob"):
                        with self.subTest(ws=name, row="a search that starts at the git folder", tool=tool, at=at):
                            kind, got = self.ask(ws, tool, {"pattern": "*", "path": at})
                            self.assertEqual(kind, "deny")
                            self.assertIn("search a narrower folder", got["permissionDecisionReason"])
            if link:
                for last in ("config", "credentials", "CONFIG"):
                    self.each_tool_denied(ws, ".git/" + last, folds=fold)
                for tool in ("Grep", "Glob"):
                    with self.subTest(ws=name, row="a search that starts at the link", tool=tool):
                        self.assertEqual(self.ask(ws, tool, {"pattern": "*", "path": ".git"})[0], "deny")
            with self.subTest(ws=name, row="an ordinary file is read"):
                self.assertEqual(self.ask(ws, "Read", {"file_path": "src/a.py"})[0], "pass")
        # by what the file is: a second name of the config, which no spelling rule knows
        ws, dirs = self.git_ws("twin", ".bare")
        os.link(os.path.join(dirs[0], "config"), os.path.join(ws, "src", "twin.txt"))
        self.each_tool_denied(ws, "src/twin.txt", row="a second name of the config")
        # by the folded text: another spelling is refused where no such file is there, as it
        # is on a file system that does not fold
        ws, dirs = self.git_ws("gone", ".bare")
        os.remove(os.path.join(dirs[0], "config"))
        for target in (".bare/CONFIG", ".BARE/config"):
            self.each_tool_denied(ws, target, row="no such file")

    def test_v2_a_search_from_above_a_git_folder_passes_without_its_files(self):
        names, folders = hook_constant("NAMES"), hook_constant("FOLDERS")
        usual = ["!**/" + both_cases(n) for n in names + folders]
        for name, gitdir, common, link, starts in (
                ("bare", ".bare", None, False, (None, ".", "")),
                ("deep", "inner/.git/worktrees/wt", "../..", False, (None, "inner", "INNER", "inner/.git/WORKTREES")),
                ("side", "store/wt", "../common", False, (None, "store", "Store")),
                ("odd", "my store,{x}/w\u00e9 [t]", "../c d", False, (None, "my store,{x}")),
                ("tail", "store/wt ", None, False, (None, "store")),  # git keeps the blank
                ("link", "store/repo", None, True, (None, "store")),
                # the .git file writes the folder otherwise than its folder lists it
                ("fold", ("stra\u00dfe/\u212aeep", "STRASSE/keep"), None, False, (None, "strasse", "stra\u00dfe"))):
            gitdir, said = gitdir if isinstance(gitdir, tuple) else (gitdir, None)
            ws, dirs = self.git_ws(name, gitdir, common, link, said)
            if said and not os.path.exists(os.path.join(ws, said, "config")):
                with self.subTest(ws=name):
                    self.skipTest("this file system does not open %r as %r" % (gitdir, said))
                continue
            top = os.path.realpath(ws)
            secret = [os.path.join(os.path.realpath(d), n) for d in dirs for n in ("config", "credentials")]
            for start in starts:
                ti = {"pattern": "made-up"}
                if start is not None:
                    ti["path"] = start
                with self.subTest(ws=name, tool="Grep", start=start):
                    kind, got = self.ask(ws, "Grep", ti)
                    self.assertEqual(kind, "allow")
                    new = got["updatedInput"]
                    self.assertTrue(same_file(new["path"], os.path.join(ws, start or "")), new["path"])
                    tokens = tokens_of(new["glob"])
                    self.assertEqual(tokens[:len(usual)], usual)
                    for t in tokens[len(usual):]:
                        self.assertRegex(t, r"\A!(\*\*)?/[^\s,{}]+\Z")
                    found = {os.path.join(new["path"], rel) for rel in searched(new["path"], tokens)}
                    self.assertTrue(any(same_file(f, os.path.join(dirs[0], "HEAD")) for f in found), found)
                    if not start:
                        self.assertLessEqual({os.path.join(top, "plain.txt"), os.path.join(top, "src", "a.py")}, found)
                    for f in found:
                        for s in secret:
                            self.assertFalse(same_file(f, s), f)
                    # the control: the exclusions of every search alone would return the config
                    alone = {os.path.join(new["path"], rel) for rel in searched(new["path"], usual)}
                    self.assertTrue(any(same_file(f, os.path.join(dirs[0], "config")) for f in alone), alone)
                with self.subTest(ws=name, tool="Glob", start=start):
                    ti = {"pattern": "**/*.py"}
                    if start is not None:
                        ti["path"] = start
                    kind, got = self.ask(ws, "Glob", ti)
                    self.assertEqual(kind, "allow")
                    self.assertTrue(same_file(got["updatedInput"]["path"], os.path.join(ws, start or "")))

        # a config its folder lists under two names, neither as written: the exclusion is * there
        ws, dirs = self.git_ws("two", ".bare")
        os.rename(os.path.join(dirs[0], "config"), os.path.join(dirs[0], "Config"))
        os.link(os.path.join(dirs[0], "Config"), os.path.join(dirs[0], "Config2"))
        with self.subTest(ws="two"):
            if not os.path.exists(os.path.join(dirs[0], "config")):
                self.skipTest("this file system does not open 'Config' as 'config'")
            kind, got = self.ask(ws, "Grep", {"pattern": "made-up"})
            self.assertEqual(kind, "allow")
            tokens = tokens_of(got["updatedInput"]["glob"])
            self.assertIn("!**/" + both_cases(".bare") + "/*", tokens)
            self.assertEqual(searched(got["updatedInput"]["path"], tokens), {"plain.txt", os.path.join("src", "a.py")})
            self.assertEqual(self.ask(ws, "Glob", {"pattern": "**/*.py"})[0], "allow")

    def test_v3_a_git_file_the_hook_cannot_read_refuses_every_read(self):
        if os.geteuid() == 0:
            self.skipTest("root reads a file of mode 0")
        ws, _ = self.git_ws("shut", ".bare")
        os.chmod(os.path.join(ws, ".git"), 0)
        for tool, ti in (("Read", {"file_path": "plain.txt"}), ("Grep", {"pattern": "x"}),
                         ("Glob", {"pattern": "*"})):
            with self.subTest(tool=tool):
                kind, got = self.ask(ws, tool, ti)
                self.assertEqual(kind, "deny")
                self.assertIn("could not read", got["permissionDecisionReason"])
        # the same where the folder's commondir cannot be read, and where .git is a pipe
        ws, dirs = self.git_ws("shut2", "store/wt", "../common")
        os.chmod(os.path.join(dirs[0], "commondir"), 0)
        ws3, _ = self.git_ws("pipe", ".bare")
        os.remove(os.path.join(ws3, ".git"))
        os.mkfifo(os.path.join(ws3, ".git"))
        for at in (ws, ws3):
            with self.subTest(ws=os.path.basename(at)):
                kind, got = self.ask(at, "Read", {"file_path": "plain.txt"})
                self.assertEqual(kind, "deny")
                self.assertIn("could not read", got["permissionDecisionReason"])
        # a .git file that names no folder is no worktree file, and nothing changes
        ws, _ = self.git_ws("none", ".bare")
        put(os.path.join(ws, ".git"), "made-up\n")
        self.assertEqual(self.ask(ws, "Read", {"file_path": "plain.txt"})[0], "pass")
        self.assertEqual(self.ask(ws, "Grep", {"pattern": "x"})[0], "allow")

    def test_v3_a_git_file_too_long_or_whose_stat_fails_refuses_every_read(self):
        """Review 11's live mutants M1 and M5: neither file reads as a short one or as absent."""
        text = "gitdir: ./.bare" + "\n" * 65536
        ws, _ = self.git_ws("long", ".bare")
        put(os.path.join(ws, ".git"), text)
        common, dirs = self.git_ws("long2", "store/wt", "../common")
        put(os.path.join(dirs[0], "commondir"), "../common" + "\n" * 65536)
        loop, _ = self.git_ws("loop", ".bare")
        os.remove(os.path.join(loop, ".git"))
        os.symlink("loop-b", os.path.join(loop, ".git"))
        os.symlink(".git", os.path.join(loop, "loop-b"))
        cases = [ws, common, loop]
        if os.geteuid() != 0:       # root reads a folder of mode 0
            shut, dirs = self.git_ws("shut3", ".bare")
            os.chmod(dirs[0], 0)
            self.addCleanup(os.chmod, dirs[0], 0o700)
            cases.append(shut)
        for at in cases:
            for tool, ti in (("Read", {"file_path": "plain.txt"}), ("Grep", {"pattern": "x"}),
                             ("Glob", {"pattern": "*"})):
                with self.subTest(ws=os.path.basename(at), tool=tool):
                    kind, got = self.ask(at, tool, ti)
                    self.assertEqual(kind, "deny")
                    self.assertIn("could not read", got["permissionDecisionReason"])
        ws, _ = self.git_ws("full", ".bare")    # the longest that is read
        put(os.path.join(ws, ".git"), text[:65536])
        self.assertEqual(self.ask(ws, "Read", {"file_path": "plain.txt"})[0], "pass")
        self.each_tool_denied(ws, ".bare/config")

    def test_v4_blanks_at_the_ends_of_the_folder_hold_it_with_and_without_them(self):
        """Review 11's live mutant M4: git keeps a blank there, and another reader drops it."""
        for name, text in (("after", "gitdir: ./.bare \t\n"), ("before", "gitdir:   ./.bare\n")):
            ws, _ = self.git_ws(name, ".bare")
            put(os.path.join(ws, ".git"), text)
            for last in ("config", "credentials"):
                self.each_tool_denied(ws, ".bare/" + last, row=name)
        ws, dirs = self.git_ws("common", "store/wt", "../common")
        put(os.path.join(dirs[0], "commondir"), " ../common \n")
        self.each_tool_denied(ws, "store/common/config", row="commondir")

    def linked_ws(self, name, gitdir, end, link, common):
        """A workspace whose git folder's config is a link that leads to end, a file of the
        workspace under a name no rule knows; beside that file, an ordinary one."""
        ws, dirs = self.git_ws(name, gitdir, common, link)
        at = os.path.join(ws, end)
        put(at, "url = made-up-token\n")
        put(os.path.join(os.path.dirname(at), "ordinary"), "made-up ordinary\n")
        config, mid = os.path.join(dirs[-1], "config"), os.path.join(ws, "mid-link")
        os.remove(config)
        os.symlink(at, mid)     # by a chain: a link to a link
        os.symlink(os.path.relpath(mid, dirs[-1]), config)
        return ws, os.path.realpath(at)

    def test_v5_the_file_a_config_is_a_link_to_is_held_where_it_lies(self):
        """Review 11, F1: ripgrep opens no link, and returned the file under its own name."""
        usual = ["!**/" + both_cases(n) for n in hook_constant("NAMES") + hook_constant("FOLDERS")]
        for name, gitdir, end, link, common in (
                ("out", ".bare", "shared/deep/cfg", False, None),
                ("in", ".bare", ".bare/config.real", False, None),
                ("top", ".bare", "cfg", False, None),
                ("odd", ".bare", "my shared,{x}/c [f]g", False, None),
                ("link", "store/repo", "shared/cfg", True, None),
                ("common", "store/wt", "shared/cfg", False, "../common")):
            ws, end = self.linked_ws(name, gitdir, end, link, common)
            parts = os.path.relpath(end, os.path.realpath(ws)).split(os.sep)
            self.each_tool_denied(ws, os.sep.join(parts), row="the file itself")
            for start in [os.sep.join(parts[:n]) for n in range(len(parts))]:
                if start == gitdir:     # a search from the git folder itself is refused
                    continue
                with self.subTest(ws=name, start=start):
                    kind, got = self.ask(ws, "Grep", {"pattern": "made-up", "path": start})
                    self.assertEqual(kind, "allow")
                    new = got["updatedInput"]
                    held = os.path.relpath(end, new["path"])
                    found = searched(new["path"], tokens_of(new["glob"]))
                    self.assertNotIn(held, found)
                    self.assertIn(os.path.join(os.path.dirname(held), "ordinary"), found)
                    self.assertIn(held, searched(new["path"], usual))       # the control

    def test_v5_the_same_for_a_git_folder_of_the_workspace_itself(self):
        ws = os.path.join(self.tmp, "own")
        put(os.path.join(ws, ".git", "HEAD"), "made-up ref\n")
        put(os.path.join(ws, "shared", "cfg"), "url = made-up-token\n")
        put(os.path.join(ws, "plain.txt"))
        os.symlink("../shared/cfg", os.path.join(ws, ".git", "config"))
        self.each_tool_denied(ws, "shared/cfg")
        kind, got = self.ask(ws, "Grep", {"pattern": "made-up"})
        self.assertEqual(kind, "allow")
        new = got["updatedInput"]
        self.assertEqual(searched(new["path"], tokens_of(new["glob"])),
                         {"plain.txt", os.path.join(".git", "HEAD")})

    def test_v6_a_search_holds_them_wherever_ripgrep_starts(self):
        """Review 11, N1: started between the searched folder and the file, ripgrep matches an
        exclusion on what is left of the path. The file's own folder is held where it is the
        event's cwd; elsewhere only the name alone would do, which leaves out ordinary files."""
        ws, dirs = self.git_ws("starts", "a/store/wt", "../common")
        put(os.path.join(ws, "src", "config"), "made-up ordinary\n")
        put(os.path.join(ws, "a", "shared", "cfg"), "url = made-up-token\n")
        os.remove(os.path.join(dirs[1], "config"))
        os.symlink("../../shared/cfg", os.path.join(dirs[1], "config"))
        top = os.path.realpath(ws)
        held = {"a/shared/cfg", "a/store/wt/config", "a/store/wt/credentials",
                "a/store/common/credentials"}
        for cwd in ("", "a", "a/store", "a/store/wt", "a/store/common", "a/shared", "src"):
            kind, got = self.ask(ws, "Grep", {"pattern": "made-up", "path": top},
                                 cwd=os.path.join(ws, cwd))
            self.assertEqual(kind, "allow")
            tokens = tokens_of(got["updatedInput"]["glob"])
            for at in ("/", top, *(os.path.join(top, x) for x in ("a", "a/store", "src", cwd) if x)):
                with self.subTest(cwd=cwd, start=os.path.relpath(at, top)):
                    found = searched(top, tokens, start=at)
                    self.assertEqual(found & held, set())
                    self.assertLessEqual({"plain.txt", "src/a.py", "a/store/wt/HEAD"}, found)
            if not cwd:
                self.assertIn("src/config", searched(top, tokens))

    def plain_ws(self, name):
        """A made-up checkout of ordinary files."""
        ws = os.path.join(self.tmp, name)
        put(os.path.join(ws, ".git", "HEAD"), "made-up ref\n")
        for rel in ("plain.txt", "src/a.py", "src/deep/b.py"):
            put(os.path.join(ws, rel), "made-up ordinary\n")
        return ws

    def linked_to(self, ws, at, end, folder=False):
        """at, a link of the workspace, leads by a chain to end, a file or a folder of one."""
        put(os.path.join(ws, end, "in", "one") if folder else os.path.join(ws, end), "made-up-token\n")
        mid = os.path.join(ws, "mid-" + re.sub(r"\W", "", at))
        os.symlink(os.path.join(ws, end), mid)
        path = os.path.join(ws, at)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        os.symlink(os.path.relpath(mid, os.path.dirname(path)), path)

    def grepped(self, ws, start="", path=None, cwd=None):
        """The files a Grep of path (the root) returns a line of, ripgrep started in start."""
        kind, got = self.ask(ws, "Grep", {"pattern": "made-up", "path": path or os.path.realpath(ws)},
                             cwd=cwd)
        self.assertEqual(kind, "allow")
        new = got["updatedInput"]
        return searched(new["path"], tokens_of(new["glob"]),
                        start=os.path.join(os.path.realpath(ws), start))

    ORDINARY = {".git/HEAD", "plain.txt", "src/a.py", "src/deep/b.py"}

    def test_v7_what_a_link_with_a_protected_name_leads_to_is_held_where_it_lies(self):
        """Review round 1 of the rest, V1's F1: only a git folder's two files were resolved."""
        for n, (at, end) in enumerate((
                (".git-credentials", "shared/creds"), (".env", "env/dev"), ("sub/.ENV.local", "env/local"),
                (".npmrc", "conf/npm"), ("a/b/server.pem", "conf/pem text"), (".netrc", "machines"),
                (".claude.json", "conf/claude"), ("sub/.git/credentials", "conf/nested"))):
            ws = self.plain_ws("held-%d" % n)
            self.linked_to(ws, at, end)
            for target in (at, end, end.upper(), "mid-" + re.sub(r"\W", "", at)):
                if os.path.exists(os.path.join(ws, target)):
                    self.each_tool_denied(ws, target, link=at)
            for start in ("", os.path.dirname(end), "/"):
                with self.subTest(link=at, start=start):
                    self.assertEqual(self.grepped(ws, start), self.ORDINARY)
            if os.path.dirname(end):
                put(os.path.join(ws, os.path.dirname(end), "ordinary"), "made-up ordinary\n")
                self.assertEqual(self.grepped(ws, path=os.path.dirname(end)), {"ordinary"})
            self.assertEqual(self.ask(ws, "Read", {"file_path": "src/a.py"})[0], "pass")

    def test_v7_a_folder_such_a_link_leads_to_is_held_with_all_beneath_it(self):
        ws = self.plain_ws("folder")
        self.linked_to(ws, ".env", "envs/dev", folder=True)
        for target in ("envs/dev", "envs/dev/in", "envs/dev/in/one"):
            self.each_tool_denied(ws, target)
        self.assertEqual(self.grepped(ws), self.ORDINARY)
        self.assertEqual(self.grepped(ws, path="envs"), set())

    def test_v7_where_such_a_link_leads_nowhere_in_the_workspace_nothing_changes(self):
        ws = self.plain_ws("nowhere")
        for at, to in ((".env", os.path.join(self.beside, "file.txt")), (".npmrc", "gone"),
                       ("credentials", "."), ("server.key", "server.key"), ("c.pem", ".env.real")):
            os.symlink(to, os.path.join(ws, at))
        put(os.path.join(ws, ".env.real"))
        self.assertEqual(self.ask(ws, "Read", {"file_path": "src/a.py"})[0], "pass")
        self.assertEqual(self.grepped(ws), self.ORDINARY)

    def test_v7_a_workspace_whose_links_are_not_listed_in_time_refuses_every_read(self):
        text = READ_HOOK.read_text(encoding="utf-8")
        late = os.path.join(self.tmp, "late")
        put(late, re.sub(r"(?m)^LOOK_SEC = \d+", "LOOK_SEC = -1", text))
        for tool, ti in (("Read", {"file_path": "plain.txt"}), ("Grep", {"pattern": "x"}),
                         ("Glob", {"pattern": "*"})):
            code, out, _err = read_hook(event(tool, ti, self.ws), root=self.ws, home=self.home, script=late)
            got = json.loads(out)["hookSpecificOutput"]
            self.assertEqual((code, got["permissionDecision"]), (0, "deny"), tool)
            self.assertIn("could not read the links of the workspace", got["permissionDecisionReason"])

    def test_v8_ripgrep_started_in_the_folder_of_the_file_returns_nothing_of_it(self):
        """V1's N1: the event's cwd and the searched folder are the root, the start is neither."""
        ws, dirs = self.git_ws("start-in", ".bare")
        put(os.path.join(ws, "src", "config"), "made-up ordinary\n")
        put(os.path.join(ws, "a", "shared", "cfg"), "made-up-token\n")
        os.symlink("a/shared/cfg", os.path.join(ws, ".env"))
        want = {"plain.txt", "src/a.py", ".bare/HEAD"}
        for start in ("", ".bare", "a/shared", "a", "/"):
            with self.subTest(start=start):
                self.assertEqual(self.grepped(ws, start), want | {"src/config"})
        # there alone an ordinary file of the name goes with it
        self.assertEqual(self.grepped(ws, "src"), want)

    def test_v8_an_ordinary_file_or_folder_of_the_name_beside_the_start_is_kept(self):
        """An exclusion of the name in the start folder alone would leave out a root's config/."""
        ws, dirs = self.git_ws("both", ".bare")
        put(os.path.join(ws, "config", "app.txt"), "made-up ordinary\n")
        put(os.path.join(ws, "src", "credentials.d"), "made-up ordinary\n")
        found = self.grepped(ws)
        self.assertIn("config/app.txt", found)
        self.assertEqual({f for f in found if f.startswith(".bare")}, {".bare/HEAD"})

    def test_v9_a_name_with_no_ascii_letter_leaves_out_itself_alone(self):
        """V1's N3: each such part was *, so the exclusion of a/b was that of every file so deep."""
        for n, end in enumerate(("\u043e\u0431\u0449/\u0444", "\u0444", "\u8a2d\u5b9a/\u503c", "(, )y/[ ]1",
                                 "caf\u00e9/the\u0301", "\u0928\u093f/\u2014x")):
            ws, dirs = self.git_ws("letters-%d" % n, ".bare")
            put(os.path.join(ws, "src", "deep", "b.py"), "made-up ordinary\n")
            put(os.path.join(ws, end), "made-up-token\n")
            os.remove(os.path.join(dirs[0], "config"))
            os.symlink(os.path.join(ws, end), os.path.join(dirs[0], "config"))
            for start in ("", "/", os.path.dirname(end), "src"):
                with self.subTest(end=end, start=start):
                    self.assertEqual(self.grepped(ws, start),
                                     {"plain.txt", "src/a.py", "src/deep/b.py", ".bare/HEAD"})
            self.each_tool_denied(ws, end)

    def test_h8_an_event_the_hook_cannot_read(self):
        bad = [(event("Read", None, self.ws), self.ws),
               (event("Read", "file_path", self.ws), self.ws),
               (event("Read", {"file_path": 5}, self.ws), self.ws),
               (event("Grep", {"pattern": "x", "path": ["src"]}, self.ws), self.ws),
               (event("Glob", {"path": "src"}, self.ws), self.ws),
               (event("Read", {"file_path": "src/a.py"}, None), self.ws),
               (event("Read", {"file_path": "src/a.py"}, self.ws), None),
               ('{"agent_type": "agents:local-explore", "tool_name": "Read", ', self.ws)]
        for ev, root in bad:
            code, out, err = read_hook(ev, root=root, home=self.home)
            self.assertEqual((code, err), (0, ""), ev)
            got = json.loads(out)["hookSpecificOutput"]
            self.assertEqual(got["permissionDecision"], "deny", ev)
            self.assertIn("could not read", got["permissionDecisionReason"])
        for ev, root in bad:
            if isinstance(ev, dict):
                for agent in ("agents:scribe", None):
                    other = {k: v for k, v in ev.items() if k not in ("agent_id", "agent_type")}
                    if agent is not None:
                        other["agent_type"] = agent
                    self.assertEqual(read_hook(other, root=root, home=self.home), (0, "", ""), other)
        self.assertEqual(read_hook('{"tool_name": "Read", ', root=None), (0, "", ""))
        # no interpreter at all: a local agent's call is denied by the shell's own line
        copy = os.path.join(self.tmp, "local-read")
        with open(copy, "w") as f:
            f.write(READ_HOOK.read_text(encoding="utf-8").replace(
                "py=/usr/bin/python3\n", "py=%s\n" % os.path.join(self.tmp, "no-python")))
        code, out, err = read_hook(event("Read", {"file_path": "src/a.py"}, self.ws), root=self.ws,
                                   script=copy, path=os.path.join(self.tmp, "no-bin") + ":/bin")
        self.assertEqual((code, json.loads(out)["hookSpecificOutput"]["permissionDecision"]),
                         (0, "deny"))


if __name__ == "__main__":
    unittest.main()
