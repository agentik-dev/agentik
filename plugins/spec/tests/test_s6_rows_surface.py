"""The surface of `allocation --check ... --rows FILE`: the usage lines and the help of
`allocation`, the page `docs/spec-allocation.md`, "The check", and the readme name the option,
the `no row:` line, the closed rows' line and the JSON keys; the page holds the fixed words of
every refusal of the rows file. The page and the help name the command of the tool that holds the
build rows that prints the rows file, and the check reads an object of that command's shape and
refuses its object with `ok` false; here that object is a fixture, and no other tool is started.
Each run of the tool is a child process in a temp home.
"""

import ast
import json
import os
import re
import subprocess
import unittest

from tests.test_s2_intake import LAUNCHER, ROOT, Temp
from tests.test_s6_rows_check import Rows
from tests._timing import scaled

USAGE = "agentik spec allocation --check [<key>] [--statements FILE]... --rows FILE [--json]"
COMMAND = "agentik decisions rows --json --closed"
PIPE = COMMAND + " | agentik spec allocation --check --rows -"
NO_ROOT = "allocation: standard input is no agentik.rows/1 object"
# The usage line of the form with --rows, as a pattern over one command line.
USAGE_FORM = re.compile(r"agentik spec allocation --check( [^-\s]\S*)?( --statements \S+)*"
                        r" --rows \S+( --json)?")


def flat(text):
    return " ".join(text.split())


def read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as fh:
        return fh.read()


def the_check():
    text = read("docs", "spec-allocation.md")
    return text.split("\n## The check\n", 1)[1].split("\n## ", 1)[0]


def rows_refusals():
    """The message of each `Refusal(` of the rows file's reader and of the option: the format
    string, or the constant it names."""
    tree = ast.parse(read("plugin", "lib", "spec", "allocation.py"))
    constants = dict((node.targets[0].id, node.value.value) for node in tree.body
                     if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
                     and isinstance(node.targets[0], ast.Name))
    found = []
    for fn in tree.body:
        if not isinstance(fn, ast.FunctionDef) or fn.name not in ("parse_check", "read_rows",
                                                                   "_row_named"):
            continue
        for node in ast.walk(fn):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "Refusal":
                message = node.args[0]
                if isinstance(message, ast.BinOp):
                    message = message.left
                if isinstance(message, ast.Name):
                    found.append(constants[message.id])
                elif isinstance(message, ast.Constant) and (fn.name != "parse_check"
                                                            or "--rows" in message.value):
                    found.append(message.value)
            elif isinstance(node, ast.Return) and fn.name == "_row_named":
                for part in ast.walk(node):
                    if isinstance(part, ast.Constant) and isinstance(part.value, str):
                        found.append(part.value)
    return found


class TheHelp(Temp):
    def test_the_usage_lines_and_the_help_name_the_option_the_line_and_the_keys(self):
        p = subprocess.run([LAUNCHER, "allocation", "--help"], env=self.env, cwd=self.tmp,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=scaled(60))
        self.assertEqual(p.returncode, 0, p.stderr)
        help_ = flat(p.stdout.decode("utf-8"))
        for words in (USAGE, "agentik spec allocation --check [<key>] [--statements FILE]... "
                             "[--json]",
                      "`no row: <repo>/<N.K>`", "agentik.rows/1",
                      "the JSON of the tool that holds the build rows, `" + COMMAND + "`;",
                      "`closed`",
                      "A listing: the exit is the exit without it.", "`no_row`", "`closed_rows`",
                      "a log, list or rows file that cannot be read"):
            with self.subTest(words=words):
                self.assertIn(words, help_)
        self.assertIn(USAGE.replace("agentik spec", "agentik-spec"), read("plugin", "lib",
                                                                           "spec", "cli.py"))


class ThePageOfTheCheck(unittest.TestCase):
    def test_the_page_names_the_option_the_lines_and_the_keys(self):
        part = flat(the_check())
        for words in (USAGE, "agentik spec allocation --check [<key>] [--statements FILE]... "
                             "[--json]",
                      "no row: <repo>/<N.K>",
                      "no row: closed rows not read, the file has no closed list",
                      "`FILE` holds one object of schema `agentik.rows/1`, the JSON in which the "
                      "tool that holds the build rows prints them",
                      "after the `unallocated:` lines and before the closing lines",
                      "the exit is the exit without `--rows`",
                      "With `--rows`, the object also has `no_row`", "`closed_rows`",
                      "With no `--rows` none of this is printed",
                      "``no option `--rows` here``"):
            with self.subTest(words=words):
                self.assertIn(words, part)

    def test_the_page_holds_the_fixed_words_of_every_refusal_of_the_rows_file(self):
        part = flat(the_check())
        cell = [ln for ln in the_check().split("\n") if ln.startswith("| 2 |")]
        self.assertEqual(len(cell), 1)
        found = 0
        for message in rows_refusals():
            words = re.split(r"[;] agentik spec allocation --help$", message)[0]
            for piece in re.split(r"%[sd]", words):
                piece = piece.strip(" ;:`(),")
                if len(piece) > 2:
                    found += 1
                    with self.subTest(piece=piece):
                        self.assertIn(piece, part, message)
                        self.assertIn(piece, cell[0], message)
        self.assertGreaterEqual(found, 12)

    def test_a_refusal_left_out_of_the_page_fails_the_walk(self):
        part = flat(the_check()).replace("has no `statements` key", "has no cell")
        missing = [m for m in rows_refusals() if "has no `statements` key" in m
                   and "has no `statements` key" not in part]
        self.assertEqual(len(missing), 1)

    def test_the_page_names_the_command_that_prints_the_rows_file(self):
        part = flat(the_check())
        for words in ("the JSON in which the tool that holds the build rows prints them, by `"
                      + COMMAND + "`;",
                      "In the checkout that holds the build rows, the check reads them from a "
                      "pipe: ``` " + PIPE + " ```",
                      "That command reads the folder of row folders of the checkout it runs in, "
                      "or the one its `--root DIR` names, so a session in another checkout gives "
                      "the check a file that command wrote.",
                      "Where the command finds no such folder, its object has `ok` false, and the "
                      "check refuses it at exit 2: `" + NO_ROOT + "`.",
                      "this check, run by the holder's `make check`, which gives it `--rows` by "
                      "the pipe above where its checkout holds the rows, stays the one that "
                      "refuses"):
            with self.subTest(words=words):
                self.assertIn(words, part)

    def test_the_pages_command_line_parses_against_the_usage_lines(self):
        blocks = re.findall(r"\n```\n(.*?)\n```\n", the_check(), re.S)
        piped = [b for b in blocks if " | " in b]
        self.assertEqual(piped, [PIPE])
        writer, reader = piped[0].split(" | ")
        self.assertEqual(writer, COMMAND)
        self.assertTrue(USAGE_FORM.fullmatch(reader), reader)
        self.assertTrue(USAGE_FORM.fullmatch(USAGE.replace("[<key>]", "desk").replace(
            "[--statements FILE]...", "--statements a.json --statements b.json").replace(
            "FILE", "-").replace("[--json]", "--json")))
        for wrong in ("agentik spec allocation --rows -",
                      "agentik spec allocation --check --rows",
                      "agentik spec allocation --check --rows - --dry-run"):
            with self.subTest(wrong=wrong):
                self.assertIsNone(USAGE_FORM.fullmatch(wrong))

    def test_the_readme_gives_the_form(self):
        readme = read("README.md")
        self.assertIn("`allocation --check`", readme)
        self.assertIn("since 0.17 with `--rows FILE`, an `agentik.rows/1` object of the build "
                      "rows, each statement a line names and no row names "
                      "(`no row: <repo>/<N.K>`)", readme)


def measured(rows, closed):
    """An object of the shape the command prints: every top-level key, each row with its 22
    keys and each closed row with its four; the values are made up."""
    keys = ("asks", "branch", "cut", "depends_on", "dirty", "from", "gate", "head", "level",
            "next", "owed", "past", "record", "ruling", "stale", "tip", "waits", "worktree")
    made = []
    for name, state, statements in rows:
        row = dict((k, None) for k in keys)
        row.update({"row": name, "repo": "app-a", "state": state, "statements": statements})
        made.append(row)
    return {"schema": "agentik.rows/1", "ok": True, "asks": [], "home": "/x",
            "root": "/x/history/rows", "skipped": [], "trains": [], "rows": made,
            "closed": [{"row": name, "repo": "app-a", "done": "2026-01-05",
                        "statements": statements} for name, statements in closed]}


class TheCommandsObject(Rows):
    def run_stdin(self, data, *argv):
        return subprocess.run([LAUNCHER, "allocation", "--check"] + list(argv), cwd=self.repo,
                              env=self.env, input=data, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=scaled(60))

    def test_an_object_of_the_commands_shape_is_read(self):
        obj = measured([("count-shown", "open", ["counter/2.1"]), ("count-sent", "ready", [])],
                       [("count-kept", ["till/4.1"])])
        self.assertEqual(len(obj["rows"][0]), 22)
        self.assertEqual(sorted(obj["closed"][0]), ["done", "repo", "row", "statements"])
        self.assertEqual(sorted(obj), ["asks", "closed", "home", "ok", "root", "rows", "schema",
                                       "skipped", "trains"])
        p = self.run_stdin(json.dumps(obj).encode(), *self.lists, "--rows", "-")
        self.assertEqual((p.returncode, p.stderr), (1, b""))
        listed = [x for x in p.stdout.decode("utf-8").split("\n") if x.startswith("no row: ")]
        self.assertEqual(listed, ["no row: counter/2.2"])

    def test_the_commands_object_with_no_folder_of_rows_is_refused(self):
        obj = {"schema": "agentik.rows/1", "ok": False,
               "error": {"code": "no-root", "message": "no folder of rows here"}}
        p = self.run_stdin(json.dumps(obj).encode(), *self.lists, "--rows", "-")
        self.assertEqual((p.returncode, p.stdout), (2, b""))
        self.assertEqual(p.stderr.decode("utf-8").split("\n")[0], NO_ROOT)
