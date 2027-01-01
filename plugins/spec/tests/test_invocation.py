"""Environment isolation through the public CLI in one interpreter."""

import io
from importlib import metadata
import json
import os
from pathlib import Path
import tempfile
from unittest import mock

import reqlint
import spec
from spec import cli, config, environment, proof, status_check, store, store_io
from tests.sb2_fixture import Hermetic, git, snapshot
from tests._timing import scaled


class Invocation(Hermetic):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)
        self.calls = []
        for number, setting in enumerate(("notice", "intake"), 1):
            repo = self.root / str(number)
            repo.mkdir()
            git(repo, "init", "-q", "-b", "main")
            env = dict(os.environ, HOME=str(self.root / ("home%d" % number)),
                       AGENTIK_SPEC_DATE="2026-10-0%d" % number, AGENTIK_PARENT_ENV="1")
            path = Path(config.user_path(env))
            path.parent.mkdir(parents=True)
            path.write_text("accept: %s\n" % setting, encoding="utf-8")
            self.calls.append((repo, env, setting))

    def invoke(self, env, *args, expected=0):
        out, err = io.StringIO(), io.StringIO()
        before = dict(env)
        code = cli.main(list(map(str, args)), out=out, err=err, env=env)
        self.assertEqual(code, expected, err.getvalue() + out.getvalue())
        self.assertEqual(env, before)
        return out.getvalue(), err.getvalue()

    def test_config_and_send_use_only_the_invoking_home(self):
        for repo, env, setting in self.calls:
            with self.subTest(setting=setting), mock.patch.object(
                    status_check, "session_tool", return_value=None) as lookup:
                os.chdir(repo)
                before = snapshot(self.root)
                out, _ = self.invoke(env, "describe", "config", "--json")
                self.assertEqual(json.loads(out)["settings"][0]["value"], setting)
                out, err = self.invoke(env, "status", "--check", "--send", repo,
                                       expected=3 if setting == "intake" else 0)
                self.assertIn("no line is sent", out + err)
                if setting == "notice":
                    lookup.assert_not_called()
                else:
                    self.assertEqual(lookup.call_args.args[0]["HOME"], env["HOME"])
                self.assertEqual(snapshot(self.root), before)

    def test_both_store_and_proof_write_only_the_named_repo_with_its_date(self):
        for repo, env, _ in self.calls:
            other = next(path for path, _, _ in self.calls if path != repo)
            before = snapshot(str(other))
            self.invoke(env, "propose", "--title", "Job", "--area", "Queue", "--repo", repo)
            draft, = (repo / "spec/proposed").glob("*.md")
            self.assertIn("date: " + env[store.DATE_VARIABLE], draft.read_text(encoding="utf-8"))
            self.invoke(env, "milestone", "open", "1", "--title", "Queue", "--repo", repo)
            event = json.loads((repo / "spec/log.jsonl").read_text(encoding="utf-8"))
            self.assertEqual(event["date"], env[store.DATE_VARIABLE])
            self.assertEqual(snapshot(str(other)), before)

    def test_nested_failures_restore_the_enclosing_context(self):
        outer = {store.DATE_VARIABLE: "2026-01-07"}
        with environment.using(outer):
            for module, verb in ((store, "propose"), (proof, "trace")):
                with mock.patch.object(store, "place", side_effect=RuntimeError):
                    with self.assertRaises(RuntimeError):
                        module.main(verb, [], io.StringIO(), io.StringIO(), env={})
                self.assertEqual(store.today(), outer[store.DATE_VARIABLE])

    def test_doctor_gets_the_invocation_after_launcher_restoration(self):
        for _, env, _ in self.calls:
            with mock.patch("spec.doctor.run_checks", return_value=[]) as checks:
                self.invoke(env, "doctor", "--json")
            received, = checks.call_args.args
            self.assertNotIn("AGENTIK_PARENT_ENV", received)
            self.assertEqual(received["HOME"], env["HOME"])

    def test_verbs_restore_the_process_defaults_after_refusal(self):
        for module, verb in ((store, "propose"), (proof, "trace")):
            with self.subTest(verb=verb):
                code = module.main(verb, ["--bad"], io.StringIO(), io.StringIO(),
                                   env={"HOME": "other"})
                self.assertEqual(code, 2)
                self.assertEqual(store_io._git_env().get("HOME"), os.environ["HOME"])

    def test_overlapping_commands_read_their_own_settings(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        both = Barrier(2, timeout=scaled(10))

        def read(_repo):
            both.wait()
            observed = store.today()
            both.wait()
            raise store.Refusal(observed)

        def call(module, verb, env):
            err = io.StringIO()
            self.assertEqual(module.main(verb, [], io.StringIO(), err, env=env), 2)
            self.assertIn(env[store.DATE_VARIABLE], err.getvalue())

        with mock.patch.object(store, "place", side_effect=read), ThreadPoolExecutor(2) as pool:
            store_call = pool.submit(call, store, "propose", self.calls[0][1])
            proof_call = pool.submit(call, proof, "trace", self.calls[1][1])
            store_call.result()
            proof_call.result()

    def test_flag_titles_are_written_verbatim_in_the_selected_store(self):
        for (repo, env, _), words, title in zip(self.calls,
                                                (("--title", "-h"), ("--title=--help",)),
                                                ("-h", "--help")):
            other = next(path for path, _, _ in self.calls if path != repo)
            before = snapshot(other)
            self.invoke(env, "propose", *words, "--area", "Queue", "--repo", repo)
            draft, = (repo / "spec/proposed").glob("*.md")
            self.assertIn("title: " + title + "\n", draft.read_text(encoding="utf-8"))
            self.assertEqual(snapshot(other), before)

    def test_missing_value_does_not_dispatch_to_help_or_check(self):
        repo, env, _ = self.calls[0]
        os.chdir(repo)
        before = snapshot(self.root)
        for words, option in (
                (("propose", "--title", "--help", "--area", "Queue"), "--title"),
                (("allocation", "key", "R1.1", "--defer", "--check"), "--defer"),
                (("status", "--statements", "--check"), "--statements")):
            with self.subTest(words=words):
                out, err = self.invoke(env, *words, expected=2)
                self.assertEqual(out, "")
                self.assertIn(option + " needs a value", err)
        self.assertEqual(snapshot(self.root), before)

    def test_json_in_a_literal_does_not_request_an_error_envelope(self):
        repo, env, _ = self.calls[0]
        os.chdir(repo)
        before = snapshot(self.root)
        for words in (("intake", "--", "--json"),
                      ("status", "--repo=--json"),
                      ("allocation", "key", "R1.1", "--defer=--json"),
                      ("raise", "key", "--kind", "remark", "--from", "a", "--reason=--json")):
            with self.subTest(words=words):
                out, err = self.invoke(env, *words, expected=2)
                self.assertEqual(out, "")
                self.assertTrue(err)
        self.assertEqual(snapshot(self.root), before)

    def test_long_option_after_reason_is_a_usage_error_without_a_write(self):
        repo, env, _ = self.calls[0]
        os.chdir(repo)
        before = snapshot(repo)
        out, err = self.invoke(env, "raise", "key", "--kind", "remark", "--from", "a",
                               "--reason", "--json", expected=2)
        self.assertIn("--reason needs a value", err)
        self.assertEqual(json.loads(out)["error"]["code"], "usage")
        self.assertEqual(snapshot(repo), before)

    def test_linter_option_operands_are_paths_in_both_entry_points(self):
        repo, env, _ = self.calls[0]
        os.chdir(repo)
        Path("empty.md").write_text("", encoding="utf-8")
        for flag in ("--history", "--proposals"):
            for operand in ("--json", "--help", "-h"):
                with self.subTest(flag=flag, operand=operand):
                    argv = ["empty.md", flag, operand]
                    out, err = io.StringIO(), io.StringIO()
                    self.assertEqual(reqlint.main(argv, out, err), 2)
                    self.assertEqual(out.getvalue(), "")
                    self.assertIn(operand, err.getvalue())
                    self.assertEqual(self.invoke(env, "lint", *argv, expected=2),
                                     ("", err.getvalue()))


class Version(Hermetic):
    def test_missing_manifest_and_unknown_distribution(self):
        with mock.patch("builtins.open", side_effect=FileNotFoundError), \
                mock.patch.object(metadata, "version", side_effect=metadata.PackageNotFoundError):
            self.assertEqual(spec._version(), "0.0.0-unknown")

    def test_unexpected_metadata_errors_surface(self):
        with mock.patch("builtins.open", side_effect=FileNotFoundError), \
                mock.patch.object(metadata, "version", side_effect=AttributeError):
            with self.assertRaises(AttributeError):
                spec._version()
