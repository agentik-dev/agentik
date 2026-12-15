"""Row ob9-observer-describe: `describe --json`, the suite's one fixed read (the guide's 11.3, 11.7).

Each read runs in a child with a temp HOME, a temp XDG_CACHE_HOME and an empty PATH, so it
reads no live state and starts no program; the HOME is compared byte for byte after it.
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from observer import __version__, cli, guard

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# the keys the suite refuses an answer without (the guide's 11.3)
KEYS = ("schema", "ok", "tool", "version", "summary", "repo", "plugin", "needs", "verbs", "reads")


def call(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(list(argv))
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
    return code, out.getvalue(), err.getvalue()


def snapshot(top, skip):
    """Every file under `top` but those under `skip`, by relative path, with its bytes."""
    files = {}
    for folder, dirs, names in os.walk(top):
        if os.path.abspath(folder).startswith(skip):
            dirs[:] = []
            continue
        for name in names:
            path = os.path.join(folder, name)
            with open(path, "rb") as fh:
                files[os.path.relpath(path, top)] = fh.read()
        for name in dirs:
            files.setdefault(os.path.relpath(os.path.join(folder, name), top) + "/", b"")
    return files


def help_verbs():
    """The verbs the help index lists, in its order."""
    _code, out, _err = call("--help")
    lines = out.splitlines()
    start = lines.index("verbs:") + 1
    names = []
    for line in lines[start:]:
        if not line.strip():
            break
        names.append(line.split()[0])
    return names


class DescribeChild(unittest.TestCase):
    """The read as the suite runs it: a child process, stdin from /dev/null."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="observer-ob9-")
        cls.home = os.path.join(cls.tmp, "home")
        cls.cache = os.path.join(cls.home, ".cache")
        os.makedirs(os.path.join(cls.home, "Library", "Caches"))
        os.makedirs(cls.cache)
        with open(os.path.join(cls.home, ".profile"), "w", encoding="utf-8") as fh:
            fh.write("# a file the read leaves as it is\n")
        empty_path = os.path.join(cls.tmp, "bin")
        os.makedirs(empty_path)
        env = {"HOME": cls.home, "XDG_CACHE_HOME": cls.cache, "PATH": empty_path,
               "PYTHONDONTWRITEBYTECODE": "1", "LANG": "C.UTF-8"}
        before = snapshot(cls.home, os.path.join(cls.cache, "agentik"))
        prefix = os.path.join(cls.cache, "agentik", "pycache")
        started = time.monotonic()
        cls.done = subprocess.run(
            [sys.executable, "-X", "pycache_prefix=" + prefix, "-m", "observer", "describe", "--json"],
            cwd=ROOT, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        cls.seconds = time.monotonic() - started
        cls.after = snapshot(cls.home, os.path.join(cls.cache, "agentik"))
        cls.before = before

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def answer(self):
        self.assertEqual(self.done.returncode, 0, self.done.stderr.decode("utf-8", "replace"))
        text = self.done.stdout.decode("utf-8")
        self.assertTrue(text.endswith("\n"), "one object and a newline")
        obj, end = json.JSONDecoder().raw_decode(text)
        self.assertEqual(text[end:], "\n", "nothing after the one object")
        self.assertIsInstance(obj, dict)
        return obj

    def test_exit_0_one_object_every_key(self):
        obj = self.answer()
        for key in KEYS:
            self.assertIn(key, obj)
        self.assertEqual(obj["schema"], "agentik.describe/1")
        self.assertIs(obj["ok"], True)
        self.assertEqual(obj["tool"], "observer")
        self.assertEqual(obj["version"], __version__)
        self.assertEqual(obj["repo"], "agentik-dev/agentik-observer")
        self.assertEqual(obj["plugin"], "observer@agentik")
        for key in ("needs", "verbs", "reads"):
            self.assertIsInstance(obj[key], list, key)

    def test_the_summary_is_one_sentence_under_80(self):
        summary = self.answer()["summary"]
        self.assertIsInstance(summary, str)
        self.assertLess(len(summary), 80)
        self.assertTrue(summary.endswith("."))
        self.assertNotIn(". ", summary)
        self.assertNotIn("\n", summary)

    def test_verbs_in_help_order_describe_among_them_none_top(self):
        verbs = self.answer()["verbs"]
        names = [v["name"] for v in verbs]
        self.assertEqual(names, list(cli.VERBS))
        self.assertEqual(names, help_verbs())
        self.assertIn("describe", names)
        for verb in verbs:
            self.assertIs(verb["top"], False, verb["name"])
            self.assertIsInstance(verb["summary"], str)
            self.assertTrue(verb["summary"])

    def test_needs_one_program_row_each_of_the_guards(self):
        needs = self.answer()["needs"]
        self.assertEqual([n["name"] for n in needs], list(guard.PROGRAMS))
        for need in needs:
            self.assertEqual(need["kind"], "program")
            self.assertIsInstance(need["why"], str)
            self.assertTrue(need["why"])
            self.assertIs(need["optional"], need["name"] != "ps", need["name"])

    def test_reads_names_no_read(self):
        self.assertEqual(self.answer()["reads"], [])

    def test_under_one_second_no_escape_byte(self):
        self.answer()
        self.assertLess(self.seconds, 1.0)
        self.assertNotIn(b"\x1b", self.done.stdout)

    def test_the_home_is_unchanged_outside_the_cache(self):
        self.answer()
        self.assertEqual(self.after, self.before)


class DescribeUsage(unittest.TestCase):
    def test_describe_without_json_exits_2_on_one_line(self):
        for argv in (("describe",), ("describe", "extra"), ("describe", "--json", "extra"),
                     ("describe", "extra", "--json")):
            with self.subTest(argv=argv):
                code, out, err = call(*argv)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertIn("describe --json", err)

    def assert_refused(self, *argv):
        """`describe` with any argv but `describe --json` exits 2 on one line naming it (R9)."""
        code, out, err = call(*argv)
        self.assertEqual(code, 2, err)
        self.assertEqual(out, "")
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("describe --json", err)

    # B1: --plain with --json, where the global flags' own refusal came first
    def test_plain_before_describe_json_is_refused(self):
        self.assert_refused("--plain", "describe", "--json")

    def test_plain_after_describe_json_is_refused(self):
        self.assert_refused("describe", "--json", "--plain")

    def test_json_plain_before_describe_is_refused(self):
        self.assert_refused("--json", "--plain", "describe")

    # B2: another global flag with `describe --json`, where the object was printed
    def test_no_input_after_describe_json_is_refused(self):
        self.assert_refused("describe", "--json", "--no-input")

    def test_ascii_after_describe_json_is_refused(self):
        self.assert_refused("describe", "--json", "--ascii")

    def test_color_after_describe_json_is_refused(self):
        self.assert_refused("describe", "--json", "--color")

    def test_color_before_describe_json_is_refused(self):
        self.assert_refused("--color", "describe", "--json")

    def test_json_equals_true_is_refused(self):
        self.assert_refused("describe", "--json=true")

    def test_json_before_describe_is_refused(self):
        self.assert_refused("--json", "describe")

    def test_the_answer_in_process_is_the_childs(self):
        code, out, err = call("describe", "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["tool"], "observer")

    def test_help_lists_describe(self):
        self.assertIn("describe", help_verbs())
        code, out, _err = call("describe", "--help")
        self.assertEqual(code, 0)
        self.assertIn("usage: agentik-observer describe", out)
        code, out, _err = call("help", "describe")
        self.assertEqual(code, 0)
        self.assertIn("--json", out)


if __name__ == "__main__":
    unittest.main()
