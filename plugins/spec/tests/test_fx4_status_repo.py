"""`agentik spec status ... --repo DIR`: in both forms of `status`, `DIR` takes the place of the
working folder for finding the records holder and, where no `--statements` is given, the
checkout's own spec store. Run from an unrelated folder with `--repo DIR`, each form gives the
bytes and the exit it gives from inside `DIR`, a path it prints among them; with no `--repo`
every output is as it was. A `--repo` given twice or with no value, and a `DIR` that is no
folder or in no git checkout, are exit 2 on one line.

Every run is a child process in a temp git checkout with a temp home and the user's git
configuration switched off.
"""

import json
import os
import subprocess
import sys
import unicodedata

from spec import record, speclog, store
from tests import states_fixture
from tests.sb2_fixture import make
from tests.test_s2_intake import file_of
from tests.test_s4d_status_json import KEY, Status, with_lists
from tests.test_s4d_status_page import doc, section
from tests._timing import scaled

CHECK = (["--check"], ["--check", "--json"])
LIB = os.path.join(states_fixture.ROOT, "plugin", "lib")


def forms(key, lists):
    """The states' four forms that write nothing, each with the lists given."""
    return [argv + lists for argv in ([], [key], ["--json"], [key, "--json"])]


class Repo(Status):
    def setUp(self):
        Status.setUp(self)
        self.away = os.path.join(self.tmp, "away")
        os.makedirs(self.away)

    def same(self, argv, inside=None, repo=None, cwd=None):
        """The run of `status argv` inside `inside` (the checkout's top where None), and the run
        with `--repo` (`inside` where `repo` is None) from `cwd` (an unrelated folder where
        None), as one (exit, stdout, stderr); nothing written by either."""
        inside = inside or self.repo
        before = self.snapshot()
        p = self.run_tool("status", *argv, cwd=inside)
        q = self.run_tool("status", *(argv + ["--repo", repo or inside]), cwd=cwd or self.away)
        self.assertEqual((q.returncode, q.stdout, q.stderr), (p.returncode, p.stdout, p.stderr),
                         argv)
        self.assertEqual(self.snapshot(), before)
        return p

    def store_of(self, top, cited="1.1"):
        """An own spec store at `top`: one record whose statement 1.1 a feature cites."""
        with open(os.path.join(top, store.VIEW), "w", encoding="utf-8") as fh:
            fh.write("---\nformat: %s\n---\n" % store.FORMAT)
        text = make(1, ["- 1.1 The oven MUST hold its heat."], title="The oven")
        self.write(os.path.join(top, "spec", "0001-decision.md"), text)
        speclog.append(os.path.join(top, "spec", speclog.LOG),
                       speclog.record("accept", record.parse(text), text, "2027-01-01"))
        self.write(os.path.join(top, "features", "oven.feature"),
                   "Feature: The oven\n\n  @spec-%s\n  Scenario: It holds\n    Then it is hot\n"
                   % cited)


class Line1Check(Repo):
    """`status --check [--json] --repo DIR`, with one revision waiting and with none."""

    def test_one_waiting_and_none(self):
        self.desk()
        self.write(self.live, file_of("loans", 3))
        for argv in CHECK:
            p = self.same(argv)
            self.assertEqual(p.returncode, 0)
        self.assertEqual(json.loads(self.same(["--check", "--json"]).stdout)["waiting"][0]["path"],
                         self.live)
        self.assertTrue(self.same(["--check"]).stdout.endswith(
            b"; run: agentik spec intake requirements/loans.md\n"))
        self.write(self.live, file_of("loans", 1))
        for argv in CHECK:
            self.assertEqual(self.same(argv).returncode, 0)
        self.assertEqual(json.loads(self.same(["--check", "--json"]).stdout)["waiting"], [])

    def test_an_unreadable_file_is_shown_as_from_inside(self):
        self.write(os.path.join(self.req, "broken.md"), file_of("broken").replace(b"format:",
                                                                                  b"form:"))
        self.assertEqual(self.same(["--check"]).stdout,
                         b"spec: requirements/broken.md: front matter unreadable\n")


class Line2States(Repo):
    """`status`, `status <key>`, `status --json`, `status <key> --json` with `--repo DIR`."""

    def test_the_desk_and_two_folders_of_states(self):
        lists = self.desk() + self.load("order")
        for argv in forms("loans", with_lists(lists)) + forms(KEY, with_lists(lists)):
            self.assertEqual(self.same(argv).returncode, 0, argv)
        other = self.checkout("bakehouse")
        more = states_fixture.copy_into(os.path.join(other, "requirements", KEY), "stale")
        for argv in forms(KEY, with_lists(more)):
            p = self.same(argv, inside=other)
            self.assertEqual(p.returncode, 0, argv)
        with open(os.path.join(states_fixture.TOP, "stale", "status.json"), "rb") as fh:
            self.assertEqual(self.same([KEY, "--json"] + with_lists(more), inside=other).stdout,
                             fh.read())

    def test_a_checkout_with_its_own_store_read_with_no_statements(self):
        top = self.checkout("oven-app")
        states_fixture.copy_into(os.path.join(top, "requirements", KEY), "specified")
        self.store_of(top)
        for argv in forms(KEY, []):
            self.assertEqual(self.same(argv, inside=top).returncode, 0, argv)
        obj = json.loads(self.same(["--json"], inside=top).stdout)
        self.assertEqual((obj["lists"], obj["unread"]), (["oven-app"], []))

    def test_a_key_with_no_intake_log_is_refused_as_from_inside(self):
        self.desk()
        for argv in (["absent"], ["absent", "--json"]):
            p = self.same(argv)
            self.assertEqual(p.returncode, 2)
            self.assertIn(os.path.join(self.req, "absent").encode(), p.stderr)

    def test_with_no_repo_the_working_folder_is_read(self):
        lists = self.desk()
        inside = self.run_tool("status", "loans", "--json", *with_lists(lists))
        self.assertEqual(inside.returncode, 0, inside.stderr)
        away = self.run_tool("status", "loans", "--json", *with_lists(lists), cwd=self.away)
        self.assertEqual(away.returncode, 2)
        self.assertIn(b"is in no git checkout, so it has no records holder", away.stderr)


class TheFolderGiven(Repo):
    """`DIR` relative, with a trailing slash, and a folder under the checkout's top: what the
    store's verbs take for their `--repo`."""

    def test_relative_trailing_slash_and_subfolder(self):
        lists = with_lists(self.desk())
        self.write(self.live, file_of("loans", 3))
        docs = os.path.join(self.repo, "docs")
        os.makedirs(docs)
        name = os.path.basename(self.repo)
        for argv in list(CHECK) + forms("loans", lists):
            for repo in (name, name + "/", name + "//"):
                self.same(argv, repo=repo, cwd=self.tmp)
            self.same(argv, inside=docs, repo=os.path.join(name, "docs"), cwd=self.tmp)
            self.assertEqual(self.run_tool("statements", "--json", "--repo",
                                           os.path.join(name, "docs"), cwd=self.tmp).returncode,
                             0)
        line = self.same(["--check"], inside=docs).stdout.decode("utf-8")
        self.assertTrue(line.endswith("intake %s\n" % self.live), line)

    def test_a_link_to_the_checkout(self):
        link = os.path.join(self.away, "link")
        os.symlink(self.repo, link)
        self.write(self.live, file_of("loans", 1))
        for argv in CHECK:
            self.same(argv, inside=link, repo=link)


class Refusals(Repo):
    """Each refusal of `--repo` is exit 2 on one line, in the store's words where they fit,
    with the error object under `--json`; nothing written."""

    def one_line(self, argv, cwd=None):
        before = self.snapshot()
        p = self.run_tool("status", *argv, cwd=cwd or self.away)
        line = p.stderr.decode("utf-8")
        self.assertEqual((p.returncode, line.count("\n")), (2, 1), (argv, line))
        self.assertTrue(line.startswith("status: ") and "Traceback" not in line, line)
        if "--json" in argv:
            obj = json.loads(p.stdout)
            self.assertEqual((obj["ok"], obj["error"]["message"]),
                             (False, line[len("status: "):-1]))
            self.assertEqual(obj["schema"], "agentik.spec.status-check/1" if "--check" in argv
                             else "agentik.spec.status/1")
        else:
            self.assertEqual(p.stdout, b"")
        self.assertEqual(self.snapshot(), before)
        return line[len("status: "):]

    def stores(self, argv):
        """The store's line for `statements --json` with the same `--repo` words."""
        p = self.run_tool("statements", "--json", *argv, cwd=self.away)
        self.assertEqual(p.returncode, 2, p.stderr)
        return p.stderr.decode("utf-8")[len("statements: "):].replace(
            "agentik spec statements --help", "agentik spec status --help")

    def test_each_refusal_in_every_form(self):
        self.desk()
        absent = os.path.join(self.tmp, "absent")
        a_file = self.write(os.path.join(self.tmp, "a-file"), b"x\n")
        loose = os.path.join(self.tmp, "loose")
        os.makedirs(os.path.join(loose, "requirements"))
        self.write(os.path.join(loose, "requirements", "fresh.md"), file_of("fresh"))
        cases = [["--repo", self.repo, "--repo", self.repo],
                 ["--repo=" + self.repo, "--repo", self.repo], ["--repo"], ["--repo", "--json"],
                 ["--repo", absent], ["--repo=" + absent], ["--repo", a_file]]
        for form in ([], ["loans"], ["--check"]):
            for words in cases:
                for js in ([], ["--json"]):
                    argv = form + js + words
                    with self.subTest(argv=argv):
                        said = self.one_line(argv)
                        if "--json" not in words:
                            self.assertEqual(said, self.stores(words))
            for js in ([], ["--json"]):
                said = self.one_line(form + js + ["--repo", loose])
                self.assertEqual(said, "%s is in no git checkout, so it has no records holder\n"
                                 % loose)
        self.assertEqual(self.one_line(["--repo", absent]), "%s is no folder\n" % absent)
        self.assertIn("needs a value and the next word is `--json`",
                      self.one_line(["--check", "--repo", "--json"]))

    def test_an_empty_dir_in_both_spellings_and_both_forms(self):
        """`--repo=` and `--repo ''` are refused in the words of no value, from inside a
        checkout and from a folder in none."""
        self.desk()
        words = self.stores(["--repo"])
        self.assertEqual(words, "--repo needs a value; agentik spec status --help\n")
        for cwd in (self.repo, self.away):
            for form in ([], ["--check"]):
                for js in ([], ["--json"]):
                    for empty in (["--repo", ""], ["--repo="]):
                        argv = form + js + empty
                        with self.subTest(argv=argv, cwd=cwd):
                            self.assertEqual(self.one_line(argv, cwd=cwd), words)
        page = " ".join(doc("spec-status.md").split())
        self.assertIn("(`--repo=` or `--repo ''`), in their words for no value (`--repo needs a "
                      "value`)", page)

    def test_check_beside_repo_is_allowed_and_beside_a_key_is_not(self):
        self.desk()
        for argv in (["--check", "loans", "--repo", self.repo],
                     ["--check", "--write", "--repo", self.repo],
                     ["--check", "--statements", "x", "--repo", self.repo],
                     ["--check", "--json", "--repo", self.repo, "loans"]):
            self.one_line(argv)
        for argv in (["--check", "--repo", self.repo], ["--repo", self.repo, "--check"]):
            self.assertEqual(self.run_tool("status", *argv, cwd=self.away).returncode, 0)

    def test_a_records_holder_unset_reads_as_from_inside(self):
        # a checkout whose records are declared and unset is a checkout: `--check` reads as
        # from inside it, and the states' form is refused as from inside it
        self.write(os.path.join(self.repo, ".hygiene-allow"), b"records: out\n")
        for argv in list(CHECK) + [["--json"]]:
            self.same(argv)


# a run of `status` in a child, with an audit hook over every open, listing and change of
# working folder: each path under the working folder it was started in is printed on stderr
AUDIT = """import json, os, sys
sys.path.insert(0, sys.argv[1])
here = os.path.realpath(os.getcwd()) + os.sep
hits = []
def hook(event, args):
    if event in ("open", "os.listdir", "os.scandir", "os.chdir") and args \\
            and isinstance(args[0], (str, bytes)):
        path = os.path.realpath(os.path.join(here, os.fsdecode(args[0])))
        if event == "os.chdir" or (path + os.sep).startswith(here):
            hits.append([event, path])
sys.addaudithook(hook)
from spec.cli import main
code = main(["status"] + sys.argv[2:])
sys.stderr.write("\\n" + json.dumps(hits) + "\\n")
raise SystemExit(code)
"""


class Line3Write(Repo):
    """`status <key> --write --repo DIR` writes inside `DIR` alone."""

    def test_the_file_written_is_the_one_written_from_inside(self):
        lists = with_lists(self.load("order"))
        path = os.path.join(self.req, KEY, "STATUS.md")
        listing = sorted(os.listdir(self.away))
        p = self.run_tool("status", KEY, "--write", "--repo", self.repo, *lists, cwd=self.away)
        self.assertEqual((p.returncode, p.stdout, p.stderr),
                         (0, b"status: wrote requirements/bakery/STATUS.md\n", b""))
        with open(os.path.join(states_fixture.TOP, "order", "STATUS.md"), "rb") as fh:
            self.assertEqual(self.read(path), fh.read())
        self.assertEqual(sorted(os.listdir(self.away)), listing)
        before = os.stat(path)
        p = self.run_tool("status", KEY, "--write", "--repo", self.repo, *lists, cwd=self.away)
        self.assertEqual((p.returncode, p.stdout),
                         (0, b"status: requirements/bakery/STATUS.md is current\n"))
        after = os.stat(path)
        self.assertEqual((after.st_ino, after.st_mtime_ns), (before.st_ino, before.st_mtime_ns))
        written = self.read(path)
        os.unlink(path)
        q = self.run_tool("status", KEY, "--write", *lists)
        self.assertEqual((q.returncode, q.stdout, self.read(path)),
                         (0, b"status: wrote requirements/bakery/STATUS.md\n", written))
        self.assertEqual(sorted(os.listdir(self.away)), listing)

    def test_with_no_key_each_key_is_written_inside_dir(self):
        lists = with_lists(self.desk() + self.load("order"))
        p = self.run_tool("status", "--write", "--repo", self.repo, *lists, cwd=self.away)
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
        self.assertEqual(p.stdout, b"status: wrote requirements/bakery/STATUS.md\n"
                                   b"status: wrote requirements/loans/STATUS.md\n")
        self.assertEqual(os.listdir(self.away), [])


class Line4NothingOfTheWorkingFolder(Repo):
    """With a working folder that holds its own `requirements/` and store, a run with `--repo`
    opens, lists and changes to no file or folder of it."""

    def audited(self, argv, cwd):
        script = self.write(os.path.join(self.tmp, "tool", "audited.py"), AUDIT)
        p = subprocess.run([sys.executable, script, LIB] + argv, cwd=cwd,
                           env=dict(self.env, PYTHONDONTWRITEBYTECODE="1"),
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=scaled(60))
        said = p.stderr.decode("utf-8").rsplit("\n", 2)
        return p.returncode, p.stdout, said[0], json.loads(said[1])

    def test_every_form_opens_nothing_of_the_working_folder(self):
        self.desk()
        self.write(self.live, file_of("loans", 3))
        self.store_of(self.repo)
        top = self.checkout("oven-app")
        states_fixture.copy_into(os.path.join(top, "requirements", KEY), "specified")
        self.write(os.path.join(top, "requirements", KEY + ".md"), file_of(KEY, 3))
        self.store_of(top)
        for argv in list(CHECK) + forms(KEY, []) + [[KEY, "--write"], ["--write"]]:
            with self.subTest(argv=argv):
                code, out, err, hits = self.audited(argv + ["--repo", top], self.repo)
                self.assertEqual(code, 0, err)
                self.assertEqual(hits, [])
        # the hook sees the working folder's files where no `--repo` is given
        code, out, err, hits = self.audited(["--check"], self.repo)
        self.assertIn(["open", self.live], hits)


class Line5Surface(Repo):
    """The usage lines, the help, the pages and the readme name the option; `describe`'s
    reads are as they were."""

    def test_the_help_and_the_pages(self):
        p = self.run_tool("status", "--help")
        self.assertEqual(p.returncode, 0, p.stderr)
        help_ = " ".join(p.stdout.decode("utf-8").split())
        for words in ("[--json | --write] [--repo DIR]", "status --check [--json] [--repo DIR]",
                      "in place of the working folder"):
            self.assertIn(words, help_)
        page = " ".join(doc("spec-status.md").split())
        for words in ("agentik spec status --check [--json] [--repo DIR]",
                      "`--repo DIR`, in either form, reads from `DIR` in place of the working "
                      "folder", "`--check` beside `--repo` is allowed", "`--repo is given twice`",
                      "`<DIR> is no folder`"):
            self.assertIn(words, page)
        part = section(doc("requirements-1.md"), "Revisions that wait: `status --check`")
        self.assertIn("`agentik spec status --check [--json] [--repo DIR]`", part)
        self.assertIn("with `--repo DIR` it is made from `DIR`", part)
        with open(os.path.join(states_fixture.ROOT, "README.md"), encoding="utf-8") as fh:
            readme = fh.read()
        self.assertIn("`agentik spec status --check [--json] [--repo DIR]`", readme)

    def test_describe_reads_are_as_they_were(self):
        p = self.run_tool("describe", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["reads"], [
            {"kind": "doctor", "name": "doctor", "argv": ["doctor", "--json"]},
            {"kind": "status", "name": "revisions", "argv": ["status", "--check", "--json"]},
            {"kind": "config", "name": "settings", "argv": ["describe", "config", "--json"]}])


def no_features(top):
    """The own store at `top` made to name a `features` folder that does not exist."""
    with open(os.path.join(top, store.VIEW), "w", encoding="utf-8") as fh:
        fh.write("---\nformat: %s\nfeatures: nothere\n---\n" % store.FORMAT)


class TheOwnStoresRefusal(Repo):
    """A path the own store's read names, in a refusal among them, is shown from `DIR` as
    from inside it; the store's own verbs print what they printed before."""

    def test_a_features_folder_that_is_missing_is_named_as_from_inside(self):
        self.desk()
        self.store_of(self.repo)
        no_features(self.repo)
        for argv in forms("loans", []):
            p = self.same(argv)
            self.assertEqual(p.returncode, 2, argv)
            self.assertIn(b"the key features names nothere, which is not a folder\n", p.stderr)

    def test_the_stores_verbs_name_it_as_they_did(self):
        self.desk()
        self.store_of(self.repo)
        no_features(self.repo)
        missing = os.path.join(self.repo, "nothere")
        p = self.run_tool("statements", "--json", "--proof", "--repo", self.repo, cwd=self.away)
        message = "statements: the key features names %s, which is not a folder" % missing
        self.assertEqual((p.returncode, p.stdout, p.stderr), (
            2, ('{"schema": "agentik.spec.statements/1", "ok": false, "tool": "spec", "error": '
                '{"code": "usage", "message": %s, "remedy": null}}\n'
                % json.dumps(message)).encode("utf-8"), (message + "\n").encode("utf-8")))
        p = self.run_tool("trace", "--repo", self.repo, cwd=self.away)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (
            2, b"", ("trace: the key features names %s, which is not a folder\n"
                     % missing).encode("utf-8")))


NO_CWD = """import os, sys
sys.path.insert(0, sys.argv[1])
class AskedForTheWorkingFolder(BaseException):
    pass
def asked(*args):
    raise AskedForTheWorkingFolder()
os.getcwd = os.getcwdb = asked
from spec.cli import main
raise SystemExit(main(["status"] + sys.argv[2:]))
"""


class NoCallAsksForTheWorkingFolder(Repo):
    """With an absolute `--repo`, no call `status` makes asks for the working folder: in a
    child whose `os.getcwd` raises, every form gives the bytes it gives inside `DIR`."""

    def blind(self, argv):
        script = self.write(os.path.join(self.tmp, "tool", "blind.py"), NO_CWD)
        p = subprocess.run([sys.executable, script, LIB] + argv, cwd=self.away,
                           env=dict(self.env, PYTHONDONTWRITEBYTECODE="1"),
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=scaled(60))
        return p.returncode, p.stdout, p.stderr

    def inside(self, argv, top):
        p = self.run_tool("status", *argv, cwd=top)
        return p.returncode, p.stdout, p.stderr

    def test_every_form(self):
        top = self.checkout("oven-app")
        states_fixture.copy_into(os.path.join(top, "requirements", KEY), "specified")
        self.write(os.path.join(top, "requirements", KEY + ".md"), file_of(KEY, 3))
        self.write(os.path.join(top, "requirements", "zz.md"), "---\nnot closed\n")
        self.store_of(top)
        for argv in list(CHECK) + forms(KEY, []):
            with self.subTest(argv=argv):
                self.assertEqual(self.blind(argv + ["--repo", top]), self.inside(argv, top))
        text = self.inside([KEY], top)[1]
        path = os.path.join(top, "requirements", KEY, "STATUS.md")
        self.assertEqual(self.blind([KEY, "--write", "--repo", top]),
                         (0, b"status: wrote requirements/%s/STATUS.md\n" % KEY.encode(), b""))
        self.assertEqual(self.read(path), text)
        for argv in ([KEY, "--write"], ["--write"]):
            self.assertEqual(self.blind(argv + ["--repo", top]), self.inside(argv, top))
        self.assertEqual(self.read(path), text)
        no_features(top)
        for argv in forms(KEY, []):
            with self.subTest(argv=argv):
                said = self.blind(argv + ["--repo", top])
                self.assertEqual(said, self.inside(argv, top))
                self.assertEqual(said[0], 2)


def folds(tmp, made, given):
    """Whether the file system of `tmp` takes the name `given` for a folder made as `made`."""
    probe = os.path.join(tmp, made)
    os.makedirs(probe)
    try:
        return os.path.isdir(os.path.join(tmp, given)) and \
            os.path.samefile(probe, os.path.join(tmp, given))
    finally:
        os.rmdir(probe)


CAFE = unicodedata.normalize("NFC", "café")


class AnotherSpelling(Repo):
    """On a file system that folds case or Unicode normalization, a `DIR` in another spelling
    of the checkout gives the bytes and the exit of a run inside it."""

    def waiting_and_unreadable(self, top):
        states_fixture.copy_into(os.path.join(top, "requirements", KEY), "specified")
        self.write(os.path.join(top, "requirements", KEY + ".md"), file_of(KEY, 3))
        self.write(os.path.join(top, "requirements", "zz.md"), "---\nnot closed\n")

    def each_form(self, top, given):
        for argv in list(CHECK) + forms(KEY, []):
            with self.subTest(argv=argv, given=given):
                p = self.same(argv, inside=top, repo=given)
                if argv == ["--check"]:
                    self.assertEqual(p.stdout.count(b" requirements/"), 2, p.stdout)

    def test_in_another_case(self):
        if not folds(self.tmp, "Fold-Probe", "fOLD-pROBE"):
            self.skipTest("the temp folder's file system does not fold case")
        self.waiting_and_unreadable(self.repo)
        self.each_form(self.repo, os.path.join(self.tmp, "WIDGET"))
        self.each_form(self.repo, os.path.join(self.tmp, "Widget") + os.sep)

    def test_in_the_decomposed_form(self):
        nfd = unicodedata.normalize("NFD", CAFE)
        if not folds(self.tmp, CAFE + "-probe", nfd + "-probe"):
            self.skipTest("the temp folder's file system does not fold Unicode normalization")
        top = self.checkout(CAFE)
        self.waiting_and_unreadable(top)
        self.each_form(top, os.path.join(self.tmp, nfd))

    def test_a_folder_in_no_checkout_is_named_as_from_inside(self):
        if not folds(self.tmp, "Fold-Probe", "fOLD-pROBE"):
            self.skipTest("the temp folder's file system does not fold case")
        loose = os.path.join(self.tmp, "loose")
        os.makedirs(loose)
        p = self.run_tool("status", cwd=loose)
        self.assertEqual(p.stderr, ("status: %s is in no git checkout, so it has no records "
                                    "holder\n" % loose).encode("utf-8"))
        for argv in ([], ["--json"], ["--check"], ["--check", "--json"], [KEY]):
            with self.subTest(argv=argv):
                q = self.run_tool("status", *(argv + ["--repo", os.path.join(self.tmp, "LOOSE")]),
                                  cwd=self.away)
                self.assertEqual((q.returncode, q.stderr), (2, p.stderr))
