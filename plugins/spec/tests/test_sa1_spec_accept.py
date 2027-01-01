"""Packet sa1-spec-accept: the setting `spec.accept`, the intake's limit where
`CLAUDE_SESSION_SERVICE` is set, and `status --check --send CHECKOUT`.

Every run is a child process in a temp git checkout with a temp home and the user's git
configuration switched off. The sender's `agentik` is a stand-in on the test's PATH that records
its working folder and its arguments; no test runs the session tool itself.
"""

import hashlib
import io
import json
import os
import subprocess
from unittest import mock

from spec import config, status, status_check
from tests.test_s2_intake import Checkout, desk, file_of
from tests._timing import scaled

SERVICE = {"CLAUDE_SESSION_SERVICE": "svc-0001"}
INTAKE = "spec:\n  accept: intake\n"
NOTICE = "spec:\n  accept: notice\n"


class Accept(Checkout):
    def setUp(self):
        Checkout.setUp(self)
        self.bin = os.path.join(self.tmp, "bin")
        self.record = os.path.join(self.tmp, "sent.txt")

    def settings(self, text, top=None):
        return self.write(config.repo_path(top or self.repo), text)

    def user(self, text):
        return self.write(config.user_path({"HOME": self.home}), text)

    def tree_hash(self):
        """One digest of every folder and file of the checkout, `.git` among them."""
        digest = hashlib.sha256()
        for name, data in sorted(self.snapshot(self.repo).items()):
            digest.update(name.encode("utf-8") + b"\0" + (data or b"") + b"\0")
        return digest.hexdigest()

    def described(self, *more, cwd=None):
        p = self.run_tool("describe", "config", "--json", *more, cwd=cwd)
        return p.returncode, json.loads(p.stdout)

    def fresh(self, name):
        """A new checkout taking the place of the test's own."""
        self.repo = self.checkout(name)
        self.req = os.path.join(self.repo, "requirements")
        self.live = os.path.join(self.req, "loans.md")
        self.keydir = os.path.join(self.req, "loans")
        self.log = os.path.join(self.keydir, "intake.jsonl")
        self.lives = [self.live]

    def stand_in(self, code=0, session=True):
        """`agentik` on PATH, recording `--` then its folder and each argument, one a line."""
        os.makedirs(self.bin, exist_ok=True)
        door = self.write(os.path.join(self.bin, "agentik"),
                          '#!/bin/sh\n{ echo --; pwd -P; printf "%%s\\n" "$@"; } >> "%s"\n'
                          'echo "line send: refused here" >&2\nexit %d\n'
                          % (self.record, code) if code else
                          '#!/bin/sh\n{ echo --; pwd -P; printf "%%s\\n" "$@"; } >> "%s"\n'
                          'echo 0123456789ab\n' % self.record)
        os.chmod(door, 0o755)
        if session:
            os.chmod(self.write(os.path.join(self.bin, "agentik-session"), "#!/bin/sh\nexit 9\n"),
                     0o755)
        return {"PATH": self.bin + ":/usr/bin:/bin"}

    def calls(self):
        if not os.path.exists(self.record):
            return []
        with open(self.record, encoding="utf-8") as fh:
            parts = fh.read().split("--\n")[1:]
        return [part.splitlines() for part in parts]

    def send(self, checkout, *more, cwd=None, **env):
        return self.run_tool("status", "--check", "--send", checkout, *more, cwd=cwd, **env)


class Line1TheKey(Accept):
    """The key: its default, the repo's layer, the refused values, the config read."""

    def test_no_configuration_reads_notice(self):
        code, got = self.described()
        self.assertEqual(code, 0)
        self.assertEqual((got["schema"], got["ok"], got["tool"]), ("agentik.config/1", True, "spec"))
        self.assertEqual([(row["name"], row["path"], row["present"], row["travels"])
                          for row in got["layers"]],
                         [("default", None, True, False),
                          ("user", config.user_path({"HOME": self.home}), False, True),
                          ("repo", config.repo_path(self.repo), False, False)])
        setting, = got["settings"]
        self.assertEqual(setting, {
            "key": "accept", "value": "notice", "default": "notice", "type": "string",
            "choices": ["notice", "intake"], "summary": config.SUMMARY,
            "source": {"layer": "default", "path": None, "line": None},
            "change": {"kind": "edit", "command": None,
                       "path": config.user_path({"HOME": self.home}),
                       "block": "accept: notice", "note": None},
            "live": True, "values": [{"layer": "default", "value": "notice"}]})
        self.assertEqual(got["warnings"], [])
        self.assertLess(len(config.SUMMARY), 100)
        self.assertEqual(config.accept(self.repo, {"HOME": self.home}), "notice")

    def test_the_repo_layer_sets_intake_above_the_user(self):
        self.user("accept: notice\n")
        path = self.settings("# the tree's service session\nother:\n  x: 1\n" + INTAKE)
        code, got = self.described()
        self.assertEqual(code, 0)
        setting, = got["settings"]
        self.assertEqual((setting["value"], setting["source"]),
                         ("intake", {"layer": "repo", "path": path, "line": 5}))
        self.assertEqual(setting["change"]["path"], path)
        self.assertEqual(setting["change"]["block"], "spec:\n  accept: intake")
        self.assertEqual([(v["layer"], v["value"]) for v in setting["values"]],
                         [("default", "notice"), ("user", "notice"), ("repo", "intake")])
        self.assertEqual(config.accept(self.repo, {"HOME": self.home}), "intake")

    def test_the_user_layer_alone_and_quoted_values(self):
        self.user('accept: "intake"  # mine\n')
        self.assertEqual(config.accept(self.repo, {"HOME": self.home}), "intake")
        self.settings("spec:\n  accept: 'notice'\n")
        self.assertEqual(config.accept(self.repo, {"HOME": self.home}), "notice")

    def test_convert_is_refused_as_not_in_this_version(self):
        path = self.settings("spec:\n  accept: convert\n")
        code, got = self.described()
        self.assertEqual((code, got["ok"], got["error"]["code"]), (2, False, "bad_value"))
        self.assertEqual(got["error"]["message"],
                         "%s:2: spec.accept holds `convert`, which is not in this version; it "
                         "takes notice or intake" % path)
        with self.assertRaises(config.BadValue):
            config.accept(self.repo, {"HOME": self.home})

    def test_any_other_value_is_refused(self):
        for value, shown in (("yes", "`yes`"), ("", "a value"), ("in take", "a value")):
            path = self.settings("spec:\n  accept: %s\n" % value)
            code, got = self.described()
            self.assertEqual((code, got["error"]["message"]), (2, "%s:2: spec.accept holds %s, "
                                                                  "which is not one of notice, "
                                                                  "intake" % (path, shown)), value)

    def test_with_a_key_and_the_warnings(self):
        path = self.settings("spec:\n  accept: intake\n  colour: red\n")
        code, got = self.described("accept")
        self.assertEqual((code, [s["key"] for s in got["settings"]]), (0, ["accept"]))
        self.assertEqual(got["warnings"], [{"key": "colour", "reason": "unknown", "value": None,
                                            "path": path, "line": 3}])
        self.assertEqual(self.described("width")[1]["settings"], [])
        self.settings("spec:\n\taccept: intake\n")
        code, got = self.described()
        self.assertEqual((code, got["settings"][0]["value"], got["warnings"][0]["reason"]),
                         (0, "notice", "unreadable"))

    def test_the_read_writes_nothing_and_the_other_forms_stay_refused(self):
        before = self.tree_hash()
        self.described()
        self.assertEqual(self.tree_hash(), before)
        for argv in (["describe", "config"], ["describe", "config", "--json", "a", "b"]):
            p = self.run_tool(*argv)
            self.assertEqual((p.returncode, p.stdout), (2, b""), argv)


class Line2TheService(Accept):
    """`intake` with CLAUDE_SESSION_SERVICE set, under each value."""

    def test_under_notice_it_is_held_and_writes_nothing(self):
        self.write(self.live, desk(1))
        for value in (None, NOTICE):
            if value:
                self.settings(value)
            before = self.tree_hash()
            p = self.refused(None, 1, **SERVICE)
            self.assertEqual(self.tree_hash(), before)
            self.assertEqual(p.stdout, b"")
            self.assertEqual(p.stderr.decode("utf-8"),
                             "intake: spec.accept is notice and CLAUDE_SESSION_SERVICE is set, so "
                             "a service session takes no revision in; `accept: intake` under "
                             "`spec:` in %s lets it\n" % config.repo_path(self.repo))
        for more in (["--json"], ["--dry-run"]):
            p = self.refused(None, 1, *more, **SERVICE)
            if more == ["--json"]:
                self.assertEqual(json.loads(p.stdout)["error"]["code"], "held")

    def test_under_intake_it_runs_as_today(self):
        self.settings(INTAKE)
        served = self.taken(desk(1), **SERVICE)
        self.assertTrue(os.path.exists(self.log))
        self.fresh("plain")
        self.assertEqual(self.taken(desk(1)).replace(self.repo, ""), served.replace(
            os.path.join(self.tmp, "widget"), ""))

    def test_a_refused_value_is_exit_2(self):
        self.settings("spec:\n  accept: convert\n")
        p = self.refused(desk(1), 2, **SERVICE)
        self.assertIn(b"not in this version", p.stderr)


class Line3APerson(Accept):
    """With the variable unset or empty, `intake` is the pin's under either value."""

    def test_unset_or_empty_under_either_value(self):
        self.fresh("reference")
        reference = self.taken(desk(1))
        for n, (value, env) in enumerate([(v, e) for v in (None, NOTICE, INTAKE, "spec:\n  "
                                                           "accept: convert\n")
                                          for e in ({}, {"CLAUDE_SESSION_SERVICE": ""})]):
            self.fresh("person-%d" % n)
            if value:
                self.settings(value)
            self.assertEqual(self.taken(desk(1), **env), reference, (value, env))


class Sender(Accept):
    """A service checkout to send to, and the setting `intake` in the test's checkout."""

    def setUp(self):
        Accept.setUp(self)
        self.service = self.checkout("service")
        self.settings(INTAKE)

    def expected(self, path, revision):
        return ("Revision %d of the requirements file %s is ready for intake.\n"
                "The intake is one command, run by itself and never joined to another:\n"
                "agentik spec intake %s\n"
                "Where it exits 0: agentik session line close <id> --as done --note "
                "'<the last line the intake printed>'\n"
                "Where it refuses: agentik session line close <id> --as declined --note "
                "'<the line of the refusal>'\n" % (revision, path, path))

    def in_process(self, *argv, **env):
        """`status` run in this process with `--repo`, under the test's environment and `env`:
        (exit, stdout, stderr)."""
        out, err = io.TextIOWrapper(io.BytesIO()), io.TextIOWrapper(io.BytesIO())
        with mock.patch.dict(os.environ, dict(self.env, **env), clear=True):
            code = status.main(list(argv) + ["--repo", self.repo], out, err)
        return code, out.buffer.getvalue(), err.buffer.getvalue()

    def line_file(self, revision=3):
        return os.path.join(self.repo, "history", "sessions", "spec-intake-loans-%d.md" % revision)


class Line4TheSender(Sender):
    """`status --check --send CHECKOUT` under `intake`."""

    def test_one_line_for_each_waiting_file(self):
        path = os.path.join(self.req, "loans.md")
        self.write(path, file_of("loans", 3))
        self.write(os.path.join(self.req, "shelves.md"), file_of("shelves", 1))
        self.write(os.path.join(self.req, "drafts.md"), file_of("drafts", 2, "draft"))
        p = self.send(self.service, **self.stand_in())
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
        sessions = os.path.join(self.repo, "history", "sessions")
        files = [os.path.join(sessions, "spec-intake-loans-3.md"),
                 os.path.join(sessions, "spec-intake-shelves-1.md")]
        self.assertEqual(self.calls(), [[self.repo, "session", "line", "send", "--file", f,
                                         self.service] for f in files])
        self.assertEqual(self.read(files[0]).decode("utf-8"), self.expected(path, 3))
        self.assertEqual(sorted(os.listdir(sessions)), [os.path.basename(f) for f in files])
        self.assertTrue(p.stdout.endswith(("spec: shelves revision 1: a line sent to %s, %s\n"
                                           % (self.service, files[1])).encode("utf-8")))

    def test_the_line_text_is_r4s_form_and_nothing_else(self):
        self.write(self.live, file_of("loans", 2))
        self.assertEqual(self.send(self.service, **self.stand_in()).returncode, 0)
        name = os.path.join(self.repo, "history", "sessions", "spec-intake-loans-2.md")
        text = self.read(name).decode("utf-8")
        self.assertEqual(text, self.expected(self.live, 2))
        self.assertEqual(len(text.splitlines()), 5)
        self.assertEqual(text.count("agentik spec intake "), 1)

    def test_the_records_folder_where_the_records_are_out(self):
        hq = self.checkout("holder")
        records = os.path.join(hq, "repos", "tool")
        os.makedirs(records)
        tool = self.checkout("tool")
        subprocess.run(["git", "-C", tool, "config", "--local", "agentik.records", records],
                       env=self.env, check=True, timeout=scaled(30))
        self.settings(INTAKE, top=hq)
        live = self.write(os.path.join(hq, "requirements", "loans.md"), file_of("loans", 1))
        p = self.send(self.service, cwd=tool, **self.stand_in())
        self.assertEqual(p.returncode, 0, p.stderr)
        name = os.path.join(records, "history", "sessions", "spec-intake-loans-1.md")
        self.assertEqual(self.calls(), [[tool, "session", "line", "send", "--file", name,
                                         self.service]])
        self.assertEqual(self.read(name).decode("utf-8"), self.expected(live, 1))
        self.assertFalse(os.path.exists(os.path.join(tool, "history")))


class Line5Once(Sender):
    def test_a_second_send_finds_the_file_and_sends_nothing(self):
        self.write(self.live, file_of("loans", 3))
        env = self.stand_in()
        self.assertEqual(self.send(self.service, **env).returncode, 0)
        before = self.tree_hash()
        p = self.send(self.service, **env)
        self.assertEqual((p.returncode, p.stderr), (0, b""))
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(self.tree_hash(), before)
        name = os.path.join(self.repo, "history", "sessions", "spec-intake-loans-3.md")
        self.assertTrue(p.stdout.endswith(("spec: loans revision 3: the line was sent before, "
                                           "%s; nothing is sent\n" % name).encode("utf-8")))

    def test_a_send_that_fails_leaves_no_file(self):
        self.write(self.live, file_of("loans", 3))
        before = self.tree_hash()
        p = self.send(self.service, **self.stand_in(code=4))
        self.assertEqual(p.returncode, 3)
        self.assertEqual(p.stderr, b"status: the line for loans revision 3 was not sent (exit 4: "
                                   b"line send: refused here)\n")
        self.assertEqual(self.tree_hash(), before)


class Line6Holds(Sender):
    def test_under_notice_nothing_is_sent_and_one_line_says_so(self):
        self.settings(NOTICE)
        self.write(self.live, file_of("loans", 3))
        check = self.run_tool("status", "--check").stdout
        before = self.tree_hash()
        p = self.send(self.service, **self.stand_in())
        self.assertEqual((p.returncode, p.stderr), (0, b""))
        self.assertEqual(p.stdout, check + b"spec: spec.accept is notice, so no line is sent "
                                           b"(1 waiting)\n")
        self.assertEqual((self.calls(), self.tree_hash()), ([], before))

    def test_no_session_tool_on_path_is_exit_3(self):
        self.write(self.live, file_of("loans", 3))
        before = self.tree_hash()
        for env in ({}, self.stand_in(session=False)):
            p = self.send(self.service, **env)
            self.assertEqual((p.returncode, p.stderr),
                             (3, b"status: no `agentik session` on PATH, so no line is sent\n"))
            self.assertEqual((self.calls(), self.tree_hash()), ([], before))

    def test_a_path_outside_the_plain_characters_is_refused_before_any_write(self):
        self.fresh("front desk")
        self.settings(INTAKE)
        self.write(self.live, file_of("loans", 3))
        before = self.tree_hash()
        p = self.send(self.service, **self.stand_in())
        self.assertEqual(p.returncode, 2)
        self.assertIn(b"holds a character outside letters, digits", p.stderr)
        self.assertEqual((self.calls(), self.tree_hash()), ([], before))

    def test_usage(self):
        for argv in (["--check", "--send"], ["--check", "--send", ""], ["--check", "--send=",
                                                                          ],
                     ["--check", "--send", "a", "--send", "b"],
                     ["--check", "--json", "--send", "a"]):
            p = self.run_tool("status", *argv)
            self.assertEqual(p.returncode, 2, argv)
            self.assertEqual(len(p.stderr.splitlines()), 1, argv)

    def test_check_without_send_is_unchanged(self):
        self.write(self.live, file_of("loans", 3))
        p = self.run_tool("status", "--check", **self.stand_in())
        self.assertEqual(p.returncode, 0)
        self.assertEqual(self.calls(), [])


# fix 1 (review 1): the repo's files that say `notice` in a form the small reader does not take
DOUBTS = ("---\nspec:\n  accept: notice\n", "spec: {accept: notice}\n",
          '"spec":\n  accept: notice\n', "this is no YAML at all\n")


class Fix1EveryFailure(Sender):
    """F1: any failure of the send removes the line's file and the folders made for it."""

    def resend(self):
        p = self.send(self.service, **self.stand_in())
        self.assertEqual((p.returncode, p.stderr), (0, b""))
        self.assertEqual(len(self.calls()), 1)
        self.assertTrue(os.path.exists(self.line_file()))

    def test_a_door_that_is_no_executable_format(self):
        self.write(self.live, file_of("loans", 3))
        before = self.tree_hash()
        env = self.stand_in()
        self.write(os.path.join(self.bin, "agentik"), b"\x00\x01\x02 no format\xff\n")
        p = self.send(self.service, **env)
        self.assertEqual(p.returncode, 3)
        self.assertTrue(p.stderr.startswith(b"status: no line sent: "), p.stderr)
        self.assertEqual(self.tree_hash(), before)
        self.assertFalse(os.path.lexists(os.path.join(self.repo, "history")))
        self.resend()

    def test_a_send_past_its_time(self):
        self.write(self.live, file_of("loans", 3))
        before = self.tree_hash()
        env = self.stand_in()
        os.chmod(self.write(os.path.join(self.bin, "agentik"), "#!/bin/sh\nexec sleep 5\n"), 0o755)
        with mock.patch.object(status_check, "TIMEOUT", 0.5):
            code, _, err = self.in_process("--check", "--send", self.service, **env)
        self.assertEqual(code, 3)
        self.assertIn(b"timed out", err)
        self.assertEqual(self.tree_hash(), before)
        self.resend()

    def test_an_interrupt(self):
        self.write(self.live, file_of("loans", 3))
        before = self.tree_hash()
        env, real, seen = self.stand_in(), subprocess.run, []

        def interrupted(argv, *more, **named):
            if argv[1:4] != ["session", "line", "send"]:
                return real(argv, *more, **named)
            seen.append(os.path.exists(argv[5]))
            raise KeyboardInterrupt

        with mock.patch.object(status_check.subprocess, "run", interrupted):
            with self.assertRaises(KeyboardInterrupt):
                self.in_process("--check", "--send", self.service, **env)
        self.assertEqual(seen, [True])
        self.assertEqual(self.tree_hash(), before)
        self.resend()


class Fix2Closed(Accept):
    """F2: a layer's file that is there and that the reader cannot read closes the limit."""

    def test_the_intake_refuses_and_names_the_file(self):
        self.user("accept: intake\n")
        for n, text in enumerate(DOUBTS):
            self.fresh("closed-%d" % n)
            path = self.settings(text)
            self.write(self.live, desk(1))
            p = self.refused(None, 1, **SERVICE)
            self.assertEqual(p.stderr.decode("utf-8"),
                             "intake: spec.accept cannot be read whole from %s (line 1) and "
                             "CLAUDE_SESSION_SERVICE is set, so a service session takes no "
                             "revision in; the file is read as `spec:` then `  accept: VALUE`\n"
                             % path, text)
            self.assertFalse(os.path.exists(self.log), text)

    def test_a_quoted_or_nested_key_and_the_user_layer_close_it_too(self):
        self.write(self.live, desk(1))
        for user, repo in (("accept: intake\n", "spec:\n  'accept': notice\n"),
                           ("accept: intake\n", "other:\n  accept: notice\nspec:\n"
                                                 "  accept: intake\n"),
                           ('"accept": notice\n', INTAKE)):
            self.user(user)
            self.settings(repo)
            p = self.refused(None, 1, **SERVICE)
            self.assertIn(b"cannot be read whole", p.stderr, (user, repo))

    def test_describe_config_shows_the_layer_unreadable(self):
        self.user("accept: intake\n")
        path = self.settings("spec: {accept: notice}\n")
        code, got = self.described()
        self.assertEqual(code, 0)
        setting, = got["settings"]
        self.assertEqual((setting["value"], setting["source"]),
                         ("notice", {"layer": "repo", "path": path, "line": 1}))
        self.assertEqual(got["warnings"], [{"key": None, "reason": "unreadable", "value": None,
                                            "path": path, "line": 1}])

    def test_a_person_is_unchanged(self):
        self.fresh("reference")
        reference = self.taken(desk(1))
        self.user("accept: intake\n")
        for n, text in enumerate(DOUBTS):
            for env in ({}, {"CLAUDE_SESSION_SERVICE": ""}):
                self.fresh("person-%d-%d" % (n, len(env)))
                self.settings(text)
                self.assertEqual(self.taken(desk(1), **env), reference, (text, env))


class Fix2Sender(Sender):
    def test_send_sends_nothing_and_one_line_says_why(self):
        self.user("accept: intake\n")
        self.write(self.live, file_of("loans", 3))
        for text in DOUBTS:
            path = self.settings(text)
            check = self.run_tool("status", "--check").stdout
            before = self.tree_hash()
            p = self.send(self.service, **self.stand_in())
            self.assertEqual((p.returncode, p.stderr), (0, b""), text)
            self.assertEqual(p.stdout, check + ("spec: spec.accept cannot be read whole from %s "
                                                "(line 1), so no line is sent (1 waiting)\n"
                                                % path).encode("utf-8"))
            self.assertEqual((self.calls(), self.tree_hash()), ([], before))


class Fix1Riding(Sender):
    """R8 and the small items that ride the round."""

    def test_describe_names_the_config_read_once(self):
        p = self.run_tool("describe", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        entry = {"kind": "config", "name": "settings", "argv": ["describe", "config", "--json"]}
        self.assertEqual(json.loads(p.stdout)["reads"].count(entry), 1)
        self.assertEqual(self.run_tool(*entry["argv"]).returncode, 0)

    def test_a_sessions_folder_linked_out_of_the_records_is_refused(self):
        self.write(self.live, file_of("loans", 3))
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        os.makedirs(os.path.join(self.repo, "history"))
        os.symlink(outside, os.path.join(self.repo, "history", "sessions"))
        before = self.snapshot(self.repo)
        p = self.send(self.service, **self.stand_in())
        self.assertEqual(p.returncode, 2)
        self.assertIn(b"leads out of the records folder", p.stderr)
        self.assertEqual((os.listdir(outside), self.calls(), self.snapshot(self.repo)),
                         ([], [], before))

    def test_a_file_made_just_before_the_create_reads_sent_before(self):
        self.write(self.live, file_of("loans", 3))
        name, real = self.line_file(), os.makedirs

        def racing(path, *more, **named):
            real(path, *more, **named)
            if path.endswith("sessions") and not os.path.exists(name):
                with open(name, "w", encoding="utf-8") as fh:
                    fh.write("another call's line\n")

        with mock.patch.object(status_check.os, "makedirs", racing):
            code, out, err = self.in_process("--check", "--send", self.service,
                                             **self.stand_in())
        self.assertEqual((code, err), (0, b""))
        self.assertTrue(out.endswith(("spec: loans revision 3: the line was sent before, %s; "
                                      "nothing is sent\n" % name).encode("utf-8")), out)
        self.assertEqual((self.calls(), self.read(name)), ([], b"another call's line\n"))

    def test_no_session_tool_with_nothing_waiting_is_exit_3(self):
        p = self.send(self.service)
        self.assertEqual((p.returncode, p.stderr),
                         (3, b"status: no `agentik session` on PATH, so no line is sent\n"))

    def test_the_path_test_ends_at_the_end(self):
        self.assertTrue(status_check.SAFE.match("/a/b.md"))
        self.assertIsNone(status_check.SAFE.match("/a/b.md\n"))


ESCAPED = (('spec:\n  "\\x61ccept": notice\n', 2), ('spec:\n  "\\u0061ccept": notice\n', 2),
           ('"sp\\x65c": {"\\x61ccept": notice}\n', 1),
           ('x: &x {"\\x61ccept": notice}\nspec:\n  <<: *x\n', 1))
# one file for each form outside the grammar, and the line that closes it
FORMS = (("spec:\n  'accept': notice\n", 2), ('spec:\n  "accept": notice\n', 2),
         ("other:\n  \"x\": 1\n" + INTAKE, 2), ("spec:\n  acc\\ept: notice\n", 2),
         ("other:\n  a\\b: 1\n" + INTAKE, 2)) + tuple(
    ("other:\n  x: %s1\n" % c + INTAKE, 2) for c in "{[&*!|>") + tuple(
    (INTAKE.replace("intake", c + "intake"), 2) for c in "{[&*!|>") + (
    ("spec:\n  <<: {}\n", 2), ("other:\n  <<: 1\n" + INTAKE, 2), ("spec:\n\taccept: notice\n", 2),
    ("other:\n \tx: 1\n" + INTAKE, 2), ("---\n" + INTAKE, 1), (INTAKE + "...\n", 3),
    ("--- # a note\n" + INTAKE, 1), (INTAKE + "---\nspec:\n  accept: intake\n", 3))


class Fix3Grammar(Accept):
    """F1 of review 2: the closed reading is by the grammar, not by a word."""

    def test_review_twos_four_files_refuse_the_intake(self):
        self.user("accept: intake\n")
        for n, (text, line) in enumerate(ESCAPED):
            self.fresh("escaped-%d" % n)
            path = self.settings(text)
            self.write(self.live, desk(1))
            p = self.refused(None, 1, **SERVICE)
            self.assertIn(("cannot be read whole from %s (line %d)" % (path, line)).encode(),
                          p.stderr, text)
            self.assertFalse(os.path.exists(self.log), text)
            code, got = self.described()
            setting, = got["settings"]
            self.assertEqual((code, setting["value"], setting["source"]),
                             (0, "notice", {"layer": "repo", "path": path, "line": line}), text)
            self.assertEqual([(w["reason"], w["line"]) for w in got["warnings"]],
                             [("unreadable", line)], text)

    def test_each_form_outside_the_grammar_closes(self):
        env = {"HOME": self.home}
        self.user("accept: intake\n")
        for text, line in FORMS:
            path = self.settings(text)
            warning = {"key": None, "reason": "unreadable", "path": path,
                       "line": line, "value": None}
            self.assertEqual(config.read_file(path, "spec"), (True, {}, [warning]), text)
            self.assertEqual(config.limit(self.repo, env), ("notice", ("repo", path, line)), text)
        self.settings(INTAKE)
        for text, line in (('"\\x61ccept": notice\n', 1), ("accept: |\n  notice\n", 1),
                           ("\taccept: notice\n", 1), ("---\naccept: notice\n", 1)):
            path = self.user(text)
            self.assertEqual(config.limit(self.repo, env), ("notice", ("user", path, line)), text)

    def test_reserved_keys_in_other_sections_close_service_intake(self):
        self.user("accept: intake\n")
        for key in ("accept", "spec"):
            with self.subTest(key=key):
                path = self.settings("other_tool:\n  %s: true\n" % key + INTAKE)
                self.assertEqual(config.limit(self.repo, {"HOME": self.home}),
                                 ("notice", ("repo", path, 2)))

    def test_the_plain_forms_read_as_written(self):
        env = {"HOME": self.home}
        self.assertEqual(config.limit(self.repo, env), ("notice", None))
        self.user("accept: intake  # mine\n")
        for value in ("notice", "intake"):
            for text in ("spec:\n  accept: %s\n", "spec:  # spec's own\n  accept: '%s'  # why\n",
                         "# shared\nrelay:\n  model: small  # for spec rows\n  tools:\n"
                         "    - lint\n    - name: x\n\nspec:\n    accept: \"%s\"\n"):
                path = self.settings(text % value)
                self.assertEqual(config.read_file(path, "spec")[2], [], text)
                self.assertEqual(config.limit(self.repo, env), (value, None), text)
        self.fresh("shared")
        self.settings("relay:\n  model: small  # for spec rows\nspec:\n  accept: intake  # yes\n")
        self.taken(desk(1), **SERVICE)
        self.assertTrue(os.path.exists(self.log))
