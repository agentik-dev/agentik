#!/usr/bin/env python3
"""Packet p1 (hq design/09 §2, §9 step 4): the plugin's loaded descriptions at most 1,024 B,
the commands only the owner types hidden with their bodies unchanged, the local caveat said
once, and the local-guard hook that denies a local agent in a session the router does not
serve, in one plain sentence. Run as `python3 tests/test-descriptions.py`; spends nothing."""
import ast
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
    p = subprocess.run([str(GUARD)], input=data, capture_output=True, text=True, env=env, timeout=30)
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
            code = p.wait(timeout=30)
            writer.join(timeout=30)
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
                       env=env, timeout=30)
    return p.returncode, p.stdout, p.stderr


def hook_constant(name):
    """A tuple of the hook's inline Python, read as text: the deny-list's one place."""
    text = READ_HOOK.read_text(encoding="utf-8")
    m = re.search(r"(?ms)^%s = (\(.*?\))\n" % name, text)
    return ast.literal_eval(m.group(1))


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


class ReadHookTest(unittest.TestCase):
    """H4 to H8: P/hooks/local-read on made-up events in a made-up workspace; no claude."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="read-hook-")
        self.addCleanup(shutil.rmtree, self.tmp)
        self.ws = os.path.join(self.tmp, "ws")
        self.home = os.path.join(self.tmp, "home")
        self.beside = os.path.join(self.tmp, "beside")
        files = ["src/a.py", "notes.txt", "plain.txt", ".env", ".env.made-up", "keys/id_made_up.pem",
                 "server.key", "credentials.json", "sub/plain.txt"]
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
            code = p.wait(timeout=30)
            writer.join(timeout=30)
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
                         ("Read", {"file_path": os.path.join(self.ws, "src", "..", "notes.txt")}),
                         ("Glob", {"pattern": "**/*"}),
                         ("Glob", {"pattern": "*.py", "path": "src"}),
                         ("Glob", {"pattern": "*", "path": os.path.join(self.ws, "sub")})):
            self.assertEqual(self.decision(tool, ti), ("pass", None), (tool, ti))
        kind, _ = self.decision("Grep", {"pattern": "x", "path": "src/in-link"})
        self.assertEqual(kind, "allow")

    def test_h6_the_deny_list_inside_the_root(self):
        self.assertTrue(set(secret_roots()) <= set(hook_constant("FOLDERS")),
                        "each folder of wall.py SECRET_ROOTS is on the hook's list")
        for rel in (".env", ".env.made-up", "keys/id_made_up.pem", "server.key", "credentials.json",
                    "src/env-link", "./.ENV"):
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
        tokens = ["!**/" + n for n in names + folders]
        self.assertNotIn("{", " ".join(tokens))  # a brace anchors its parts (measured, build 6)
        for own, want in ((None, tokens), ("", tokens), ("*.py", ["*.py"] + tokens),
                          ("{*.pem,*.txt}", ["{*.pem,*.txt}"] + tokens)):
            ti = {"pattern": "x", "output_mode": "content"}
            if own is not None:
                ti["glob"] = own
            kind, got = self.decision("Grep", ti)
            self.assertEqual(kind, "allow", own)
            new = got["updatedInput"]
            self.assertEqual({k: v for k, v in new.items() if k != "glob"},
                             {k: v for k, v in ti.items() if k != "glob"})
            self.assertEqual(new["glob"].split(" "), want, own)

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
