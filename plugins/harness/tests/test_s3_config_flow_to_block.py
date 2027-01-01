"""Row s3-config-flow-to-block: `agentik init --upgrade [DIR]` and `agentik doctor --fix [DIR]`
rewrite one repository's flow-form `.claude/agentik/config.yaml` as block YAML, and plain `doctor`
warns of such a file. These tests prove the harness draft spec record 29, statements 29.1 to 29.7,
each named by the test that cites it. Every repository is made up, in a temp folder; the process
listing is `inbox.HOST`'s, replaced, so no test reads this process's ancestors."""

import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentik_suite import inbox
from agentik_suite.cli import main as suite_main
from tests._timing import scaled

SESSION = Path(__file__).resolve().parents[2] / "session" / "plugin" / "lib"
LAUNCHER = Path(__file__).resolve().parents[1] / "plugin" / "bin" / "agentik-harness"
SYSTEM_PATH = "/usr/bin:/bin"
PERSON = ["zsh", "login"]
REL = ".claude/agentik/config.yaml"
OLD = "# ours\nsession:\n  c: {a: 1, b: x}  # why\nstructural: [one, 'two, #3']\n"
NEW = ("# ours\nsession:\n  c:  # why\n    a: 1\n    b: x\nstructural:\n  - one\n"
       "  - 'two, #3'\n")
VERBS = (("init", "--upgrade"), ("doctor", "--fix"))


class Base(unittest.TestCase):

    def setUp(self):
        super().setUp()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="s3-flow-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.repo = os.path.join(self.tmp, "quince")
        self.below = os.path.join(self.repo, "a", "b")
        self.bare = os.path.join(self.tmp, "bare")
        for d in (self.home, self.below, self.bare):
            os.makedirs(d)
        self.git("init", "-q")
        self.put(OLD)
        self.ancestors(PERSON)

    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        return subprocess.run(["git", "-C", self.repo] + list(args), env=env, check=True,
                              capture_output=True, text=True).stdout

    def ancestors(self, names):
        patch = mock.patch.dict(inbox.HOST, {"ancestors": lambda: names and list(names)})
        patch.start()
        self.addCleanup(patch.stop)

    def put(self, text, rel=REL):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def get(self, rel=REL):
        with open(os.path.join(self.repo, rel), encoding="utf-8") as fh:
            return fh.read()

    def env(self, **more):
        env = {"HOME": self.home, "PATH": SYSTEM_PATH, "AGENTIK_SKIP_SOURCE_PULL": "1",
               "XDG_CACHE_HOME": os.path.join(self.tmp, "cache"),
               "XDG_STATE_HOME": os.path.join(self.tmp, "state"),
               "XDG_CONFIG_HOME": os.path.join(self.tmp, "config")}
        env.update(more)
        return env

    def run_at(self, cwd, *words, **more):
        out, err = io.StringIO(), io.StringIO()
        old = os.getcwd()
        os.chdir(cwd)
        try:
            rc = suite_main(list(words), env=self.env(**more), out=out, err=err)
        finally:
            os.chdir(old)
        return rc, out.getvalue(), err.getvalue()


class A4TheVerbs(Base):

    def test_both_verbs_write_in_a_repository_below_its_top_and_by_dir(self):
        """Statements 29.1 and 29.2."""
        for verb in VERBS:
            for cwd, words in ((self.repo, ()), (self.below, ()), (self.bare, (self.repo,)),
                               (self.bare, ("../quince/a",))):
                with self.subTest(verb=verb, cwd=cwd, words=words):
                    self.put(OLD)
                    rc, out, err = self.run_at(cwd, *(verb + words))
                    self.assertEqual((rc, self.get()), (0, NEW), out + err)
                    self.assertIn("othing is staged or committed", out)
                    self.assertIn("  c: {a: 1, b: x}  # why", out)
                    self.assertIn("    a: 1", out)

    def test_it_writes_nothing_else_and_stages_nothing(self):
        """Statement 29.2."""
        self.git("add", REL)
        os.chmod(os.path.join(self.repo, REL), 0o600)
        was = sorted(os.walk(self.repo))
        index = self.git("ls-files", "-s")
        self.assertEqual(self.run_at(self.repo, "init", "--upgrade")[0], 0)
        self.assertEqual(self.git("ls-files", "-s"), index)
        now = [(d, f, [n for n in names if d != self.repo + "/.git"]) for d, f, names in
               sorted(os.walk(self.repo))]
        self.assertEqual(now, [(d, f, [n for n in names if d != self.repo + "/.git"])
                               for d, f, names in was])
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.repo, REL)).st_mode), 0o600)

    def test_a_dry_run_prints_the_lines_and_writes_nothing(self):
        """Statement 29.3."""
        for verb in VERBS:
            for cwd in (self.repo, self.below):
                with self.subTest(verb=verb, cwd=cwd):
                    rc, out, err = self.run_at(cwd, *(verb + ("--dry-run",)))
                    self.assertEqual((rc, self.get()), (0, OLD), out + err)
                    self.assertIn("Nothing is written", out)
                    for line in ("  c: {a: 1, b: x}  # why", "  c:  # why", "    b: x",
                                 "structural: [one, 'two, #3']", "  - 'two, #3'"):
                        self.assertIn(line + "\n", out)
                    self.assertNotIn("ours", out)

    def test_json(self):
        for verb in VERBS:
            for dry in (True, False):
                with self.subTest(verb=verb, dry=dry):
                    self.put(OLD)
                    rc, out, err = self.run_at(self.repo, *(verb + ("--json",) + (("--dry-run",) if dry else ())))
                    self.assertEqual((rc, err), (0, ""))
                    self.assertEqual(json.loads(out), {
                        "schema": "agentik.config-upgrade/1", "ok": True, "dry_run": dry,
                        "path": os.path.join(self.repo, REL), "written": not dry,
                        "changes": [
                            {"line": 3, "old": "  c: {a: 1, b: x}  # why",
                             "new": ["  c:  # why", "    a: 1", "    b: x"]},
                            {"line": 4, "old": "structural: [one, 'two, #3']",
                             "new": ["structural:", "  - one", "  - 'two, #3'"]}]})

    def test_nothing_to_rewrite(self):
        for verb in VERBS:
            for text in (NEW, None):
                with self.subTest(verb=verb, text=text):
                    if text is None:
                        os.unlink(os.path.join(self.repo, REL))
                    else:
                        self.put(text)
                    rc, out, err = self.run_at(self.repo, *verb)
                    self.assertEqual(rc, 0, out + err)
                    self.assertIn("nothing was written", out)
                    doc = json.loads(self.run_at(self.repo, *(verb + ("--json",)))[1])
                    self.assertEqual((doc["written"], doc["changes"]), (False, []))
                    if text is not None:
                        self.assertEqual(self.get(), text)
                    else:
                        self.assertFalse(os.path.lexists(os.path.join(self.repo, REL)))

    def refused(self, cwd, *words, **more):
        rc, out, err = self.run_at(cwd, *words, **more)
        self.assertEqual((rc, out), (2, ""), err)
        return " ".join(err.split())

    def test_outside_a_repository_or_with_the_wrong_words(self):
        for verb in VERBS:
            with self.subTest(verb=verb):
                self.assertIn("repository", self.refused(self.bare, *verb))
                self.assertIn("gone", self.refused(self.bare, *(verb + ("gone",))))
                self.assertIn("second", self.refused(self.bare, *(verb + (self.repo, "second"))))
        self.refused(self.repo, "init", "--upgrade", "--kind", "hq")
        self.refused(self.repo, "doctor", "--fix", "--all")
        self.refused(self.repo, "doctor", "--fix", "--host", "claude")
        self.refused(self.repo, "doctor", "--dry-run")
        self.refused(self.repo, "doctor", "--upgrade")
        self.refused(self.repo, "init", "--fix")
        self.assertEqual(self.get(), OLD)

    def test_a_value_block_form_cannot_hold(self):
        """Statement 29.4."""
        text = "session:\n  a: {b: 1}\n  c: {}\n"
        self.put(text)
        path = os.path.join(self.repo, REL)
        was = os.stat(path)
        for verb in VERBS:
            for more in ((), ("--dry-run",)):
                with self.subTest(verb=verb, more=more):
                    self.assertIn(REL + ":3:", self.refused(self.repo, *(verb + more)).replace(" ", ""))
        now = os.stat(path)
        self.assertEqual((self.get(), now.st_mtime_ns, now.st_ctime_ns, now.st_ino),
                         (text, was.st_mtime_ns, was.st_ctime_ns, was.st_ino))

    def test_a_link_is_refused(self):
        path = os.path.join(self.repo, REL)
        os.rename(path, os.path.join(self.repo, "kept.yaml"))
        os.symlink("../../kept.yaml", path)
        for verb in VERBS:
            self.assertIn("link", self.refused(self.repo, *verb))
        self.assertEqual(self.get("kept.yaml"), OLD)

    @unittest.skipIf(os.geteuid() == 0, "root writes in any folder")
    def test_a_write_that_fails_is_exit_1(self):
        folder = os.path.dirname(os.path.join(self.repo, REL))
        os.chmod(folder, 0o555)
        try:
            for verb in VERBS:
                rc, out, err = self.run_at(self.repo, *verb)
                self.assertEqual((rc, out), (1, ""), err)
                self.assertIn("as it was", " ".join(err.split()))
        finally:
            os.chmod(folder, 0o755)
        self.assertEqual((self.get(), os.listdir(folder)), (OLD, ["config.yaml"]))

    def test_the_command_by_its_launcher(self):
        for verb in VERBS:
            self.put(OLD)
            got = subprocess.run([str(LAUNCHER)] + list(verb), cwd=self.repo, env=self.env(),
                                 capture_output=True, text=True, timeout=scaled(60))
            self.assertEqual((got.returncode, self.get()), (0, NEW), got.stdout + got.stderr)

    def test_help_and_completion_name_the_flags(self):
        for verb, flag in VERBS:
            with self.subTest(verb=verb):
                for words in ((verb, "--help"), ("help", verb)):
                    rc, out, err = self.run_at(self.bare, *words)
                    self.assertEqual(rc, 0, err)
                    self.assertGreaterEqual(out.count(flag), 2, out)  # the usage line, the flag's row
                    self.assertIn("--dry-run", out)
                doc = json.loads(self.run_at(self.bare, verb, "--help", "--json")[1])
                self.assertTrue({flag, "--dry-run"} <= set(doc["flags"]))
                rows = self.run_at(self.bare, "completion", "words", "--", verb, "--")[1].splitlines()
                said = dict(r.split("\t") for r in rows)
                self.assertTrue(said[flag] and said["--dry-run"], rows)

    def test_an_empty_dir_is_refused(self):
        """R9: an unset variable in a script names no repository."""
        for verb in VERBS:
            for more in ((), ("--dry-run",), ("--json",)):
                with self.subTest(verb=verb, more=more):
                    rc, out, err = self.run_at(self.repo, *(verb + ("",) + more))
                    self.assertEqual((rc, self.get()), (2, OLD), out + err)
                    self.assertIn("folder", out + err)

    def test_a_repository_whose_name_ends_in_a_blank(self):
        """R8, review 1's F2: the file written, and the list read, are its own."""
        for blank in (" ", "\n", "\t"):
            for verb in VERBS:
                with self.subTest(blank=blank, verb=verb):
                    plain = os.path.join(self.tmp, "pear")
                    self.repo = plain + blank
                    for top in (plain, self.repo):
                        shutil.rmtree(top, True)
                        os.makedirs(os.path.join(top, ".claude", "agentik"))
                        with open(os.path.join(top, REL), "w", encoding="utf-8") as fh:
                            fh.write(OLD)
                    self.git("init", "-q")
                    self.put(REL + "\n", ".claude/edit-gates")
                    rc, out, err = self.run_at(self.repo, *verb, CLAUDECODE="1")
                    self.assertEqual((rc, self.get()), (2, OLD), out + err)
                    rc, out, err = self.run_at(self.repo, *verb)
                    self.assertEqual((rc, self.get()), (0, NEW), out + err)
                    self.assertEqual(Path(plain, REL).read_text(encoding="utf-8"), OLD)

    def test_a_mistyped_verb_is_never_offered_as_one_that_writes(self):
        err = self.refused(self.repo, "docter", "--fix")
        self.assertNotIn("doctor --fix", err)
        self.assertIn("doctor --fix --dry-run", self.refused(self.repo, "docter", "--fix", "--dry-run"))


class A4PlainDoctor(Base):

    def checks(self, cwd):
        rc, out, err = self.run_at(cwd, "doctor", "--json")
        doc = json.loads(out)
        return rc, doc, [c for c in doc["checks"] if c["name"] == "repo config"]

    def test_a_warn_names_the_command(self):
        """Statement 29.7."""
        for cwd in (self.repo, self.below):
            with self.subTest(cwd=cwd):
                rc, doc, found = self.checks(cwd)
                self.assertEqual(len(found), 1, doc["checks"])
                self.assertEqual(found[0]["status"], "warn")
                self.assertIn("init --upgrade " + self.repo, found[0]["remedy"])
                self.assertIn("3, 4", found[0]["detail"])
                rc2, out, err = self.run_at(cwd, "doctor")
                self.assertIn("init --upgrade", out + err)
                self.assertIn("repo config", out)
                self.assertEqual(self.get(), OLD)
                self.put(NEW)  # the warn alone changes no exit
                self.assertEqual((self.checks(cwd)[0], self.run_at(cwd, "doctor")[0]), (rc, rc2))
                self.put(OLD)

    def test_a_value_it_cannot_rewrite_is_a_warn_with_no_command(self):
        self.put("session: {}\n")
        found = self.checks(self.repo)[2]
        self.assertEqual([(c["status"], c["remedy"]) for c in found], [("warn", None)])
        self.assertIn(":1:", found[0]["detail"])

    def test_no_check_where_nothing_is_to_rewrite(self):
        self.assertEqual(self.checks(self.bare)[2], [])
        self.put(NEW)
        self.assertEqual(self.checks(self.repo)[2], [])
        os.unlink(os.path.join(self.repo, REL))
        self.assertEqual(self.checks(self.repo)[2], [])


class A5TheGateList(Base):

    def words(self, err):
        return " ".join(err.split())

    def held(self, **more):
        for verb in VERBS:
            rc, out, err = self.run_at(self.below, *verb, **more)
            self.assertEqual((rc, out, self.get()), (2, "", OLD), err)
            self.assertIn("edit-gate", err)
            self.assertIn(" ".join(verb + (self.repo,)), self.words(err))
            rc, out, err = self.run_at(self.below, *(verb + ("--dry-run",)), **more)
            self.assertEqual((rc, self.get()), (0, OLD), err)

    def written(self, **more):
        for verb in VERBS:
            self.put(OLD)
            rc, out, err = self.run_at(self.below, *verb, **more)
            self.assertEqual((rc, self.get()), (0, NEW), err)
        self.put(OLD)

    def test_refused_in_an_agent_s_session_where_the_list_names_the_file(self):
        """Statement 29.5."""
        for line in (REL, ".claude/agentik/*", "**/config.yaml", ".claude/**", ".claude/*",
                     "  .claude/agentik/*.yaml  ", "config.yaml", ".claude/",
                     ".CLAUDE/Agentik/CONFIG.yaml", "CONFIG.YAML", ".Claude/*/Config.yaml",
                     ".claude/agentik/[!A-Z]onfig.yaml"):
            with self.subTest(line=line):
                self.put("# the list\nMakefile\n%s\n" % line, ".claude/edit-gates")
                self.held(CLAUDECODE="1")
                self.written()

    def test_each_marker_of_an_agent_s_session(self):
        """Statement 29.5."""
        self.put(REL + "\n", ".claude/edit-gates")
        for name in inbox.MARKERS + ("GEMINI_CLI", "AUGMENT_AGENT"):
            with self.subTest(name=name):
                self.held(**{name: "1"})
        self.written(CLAUDE_CONFIG_DIR=self.home)
        for names in (["zsh", "claude", "login"], None):
            with self.subTest(names=names):
                self.ancestors(names)
                self.held()

    def test_written_where_the_list_does_not_name_it(self):
        """Statement 29.6."""
        self.written(CLAUDECODE="1")  # no list
        self.put("# %s\nMakefile\n.claude/agentik/other.yaml\n*/edit-gates\n" % REL, ".claude/edit-gates")
        self.written(CLAUDECODE="1")

    def test_the_list_the_config_names_counts(self):
        """Statement 29.5."""
        global OLD, NEW
        kept = OLD, NEW
        OLD, NEW = OLD + "edit_gates: gates/list\n", NEW + "edit_gates: gates/list\n"
        try:
            self.put(OLD)
            self.put(REL + "\n", "gates/list")
            self.held(CLAUDECODE="1")
        finally:
            OLD, NEW = kept

    def test_a_list_that_cannot_be_read_refuses_an_agent(self):
        os.mkdir(os.path.join(self.repo, ".claude", "edit-gates"))
        self.held(CLAUDECODE="1")
        self.written()


PAD = "# pad\n" * 12000  # past the gate's 64 KiB
OWN = ".claude/edit-gates"
COPY = OWN + " as refs/heads/main holds it"
USERS = os.path.join("home", ".claude", "edit-gates")  # the user's own list


class World:
    """One shape: a made-up HOME with the repository `quince` in `~/code`, and what differs."""

    def __init__(self, tmp):
        self.home = os.path.join(tmp, "home")
        self.code = os.path.join(self.home, "code")
        self.top = os.path.join(self.code, "quince")
        self.old, self.new = OLD, NEW
        self.more = {}       # the run's environment, beside HOME
        self.cwd = None      # where the verb runs: the top
        self.words = ()      # its DIR
        self.edit = None     # the file as an Edit spells it: its path below the top
        self.repository(self.top)

    def git(self, top, *args):
        env = {"HOME": self.home, "PATH": SYSTEM_PATH, "GIT_CONFIG_NOSYSTEM": "1"}
        return subprocess.run(["git", "-C", top, "-c", "user.name=a", "-c", "user.email=a"]
                              + list(args), env=env, check=True, capture_output=True, text=True).stdout

    def repository(self, top, *flags):
        os.makedirs(top, exist_ok=True)
        self.git(top, "init", "-q", "-b", "main", *flags)

    def put(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def list(self, folder, text):
        return self.put(os.path.join(folder, OWN), text)

    def on_main(self, top, text=REL + "\n", branch="Makefile\n"):
        """`main` holds a list of `text`; the checkout is on a branch whose list is `branch`."""
        self.list(top, text)
        self.git(top, "add", "-f", OWN)
        self.git(top, "commit", "-qm", "the list")
        self.git(top, "checkout", "-q", "-b", "other")
        if branch is None:
            os.unlink(os.path.join(top, OWN))
        else:
            self.list(top, branch)

    def gone(self, top, name):
        """Take the loose object `name` out of the repository at `top`."""
        oid = self.git(top, "rev-parse", name).strip()
        os.unlink(os.path.join(top, ".git", "objects", oid[:2], oid[2:]))


def own(text):
    def make(w):
        w.list(w.top, text)
    return make


def own_cannot_be_read(w):
    os.mkdir(os.path.join(w.top, ".claude"))
    os.mkdir(os.path.join(w.top, OWN))


def own_leads_nowhere(w):
    os.mkdir(os.path.join(w.top, ".claude"))
    os.symlink("gone", os.path.join(w.top, OWN))


def main_list(text=REL + "\n", branch="Makefile\n"):
    def make(w):
        w.on_main(w.top, text, branch)
    return make


def main_in_a_linked_worktree(w):
    """Review 1's F1."""
    w.on_main(w.top)
    other = os.path.join(w.home, "code", "quince-2")
    w.git(w.top, "worktree", "add", "-q", "-b", "br", other)
    w.list(other, "Makefile\n")
    w.top = other


def main_packed(w):
    w.on_main(w.top)
    w.git(w.top, "pack-refs", "--all")
    w.git(w.top, "repack", "-adq")


def main_object_gone(name):
    def make(w):
        w.on_main(w.top, "Makefile\n")
        w.gone(w.top, name)
    return make


def main_replaced(w):
    """`git replace` shows git another list than the one `main` holds."""
    w.on_main(w.top)
    w.put(os.path.join(w.top, "x"), "Makefile\n")
    other = w.git(w.top, "hash-object", "-w", "x").strip()
    w.git(w.top, "replace", w.git(w.top, "rev-parse", "main:" + OWN).strip(), other)


def main_linked(w):
    os.mkdir(os.path.join(w.top, ".claude"))
    os.symlink("../l", os.path.join(w.top, OWN))
    w.git(w.top, "add", "-f", OWN)
    w.git(w.top, "commit", "-qm", "x")
    w.git(w.top, "checkout", "-q", "-b", "other")
    os.unlink(os.path.join(w.top, OWN))


def main_ref_damaged(w):
    w.put(os.path.join(w.top, ".git", "refs", "heads", "main"), "no object id\n")


def main_in_a_reftable(w):
    shutil.rmtree(w.top)
    w.repository(w.top, "--ref-format=reftable")


def main_git_will_not_read(w):
    w.on_main(w.top)
    outer = os.path.join(w.code, "outer")
    w.repository(outer)
    w.on_main(outer, "sub/" + REL + "\n")
    os.unlink(os.path.join(outer, ".git", "HEAD"))
    w.top = os.path.join(outer, "sub")
    w.repository(w.top)


def named(text):
    def make(w):
        w.old, w.new = (t + "edit_gates: gates/list\n" for t in (OLD, NEW))
        path = os.path.join(w.top, "gates", "list")
        if text is None:
            os.makedirs(path)
        else:
            w.put(path, text)
    return make


def outer(text, sub="sub", copy=False):
    def make(w):
        over = os.path.join(w.code, "outer")
        w.repository(over)
        if copy:
            w.on_main(over, text)
        elif text is None:
            os.makedirs(os.path.join(over, OWN))
        else:
            w.list(over, text)
        w.top = os.path.join(over, sub)
        w.repository(w.top)
    return make


def outer_empty(w):
    """A `.git` folder above that is no repository."""
    os.mkdir(os.path.join(w.code, ".git"))


def above(text, *more):
    def make(w):
        if text is None:
            os.makedirs(os.path.join(w.code, OWN))
        else:
            w.list(w.code, text)
        for rel, line in more:
            w.list(os.path.join(w.home, rel), line)
    return make


def member_worktree(on_code, on_member=None):
    """The checkout is `<member>/.claude/worktrees/w`."""
    def make(w):
        w.git(w.top, "commit", "-q", "--allow-empty", "-m", "x")
        at = os.path.join(w.top, ".claude", "worktrees", "w")
        w.git(w.top, "worktree", "add", "-q", "-b", "br", at)
        if on_member:
            w.list(w.top, on_member)
        if on_code:
            w.list(w.code, on_code)
        w.top = at
    return make


def user(text, folder=None):
    """The user's own list; TOP and HH in its text are the repository and the home folder."""
    def make(w):
        if folder:
            w.more["CLAUDE_CONFIG_DIR"] = folder.replace("HH", w.home)
        at = os.path.join(w.home, folder.split("/", 1)[1]) if folder else os.path.join(w.home, ".claude")
        if text is None:
            os.makedirs(os.path.join(at, "edit-gates"))
        else:
            w.put(os.path.join(at, "edit-gates"), text.replace("TOP", w.top).replace("HH", w.home))
    return make


def home_by_a_link(text):
    """HOME is a link; the line is read against it, and the file's real path is elsewhere."""
    def make(w):
        link = w.home + "-link"
        os.symlink(w.home, link)
        w.more["HOME"] = link
        w.put(os.path.join(w.home, ".claude", "edit-gates"), text.replace("HH", link))
        w.edit = os.path.join(link, "code", "quince", REL)
    return make


def home_in_another_case(w):
    w.more["HOME"] = os.path.join(os.path.dirname(w.home), "HOME")
    w.list(w.code, "quince/" + REL + "\n")


def by_a_link(how):
    """A list names the file by a link to the repository, and the run goes through the link."""
    def make(w):
        other = os.path.join(w.home, "links")
        w.list(other, "l/" + REL + "\n")
        link = os.path.join(other, "l")
        if how == "below":
            os.makedirs(os.path.join(w.top, "a"))
        os.symlink(w.top, link)
        w.edit = os.path.join(link, REL)
        if how == "PWD":
            w.cwd, w.more["PWD"] = link, link
        else:
            w.cwd, w.words = other, ("l/a" if how == "below" else "l",)
    return make


def content(w):
    head = "schema: agentik.repo/1\nrole: content\n"
    w.old, w.new = (head + "structural: [a]\n", head + "structural:\n  - a\n")


# (the shape, whether the session plugin's gate refuses an Edit of the file, the list the refusal
# of an agent's run names or None where it is written, what makes it)
SHAPES = (
    ("no list", False, None, lambda w: None),
    ("the list names it", True, OWN, own(REL + "\n")),
    ("the list names another", False, None, own("Makefile\n# %s\n.claude/agentik/other.yaml\n" % REL)),
    ("the list, a class that holds only as written", True, OWN, own(".claude/agentik/[!A-Z]onfig.yaml\n")),
    ("the list past the bound", True, OWN, own("Makefile\n" + PAD)),
    ("the list is a folder", False, OWN, own_cannot_be_read),
    ("the list is a link to nothing", False, OWN, own_leads_nowhere),
    ("main's list, the branch's lacks the line", True, COPY, main_list()),
    ("main's list, none on disk", True, COPY, main_list(branch=None)),
    ("main's list, a linked worktree", True, COPY, main_in_a_linked_worktree),
    ("main's list, all packed", True, COPY, main_packed),
    ("main's list names another", False, None, main_list("Makefile\n")),
    ("main's list past the bound", True, COPY, main_list("Makefile\n" + PAD)),
    ("main's list, its blob gone", True, COPY, main_object_gone("main:" + OWN)),
    ("main's list, its tree gone", True, COPY, main_object_gone("main:.claude")),
    ("main's list, its commit gone", True, COPY, main_object_gone("main")),
    ("main's list behind a replacement", True, COPY, main_replaced),
    ("main's list is a link", True, COPY, main_linked),
    ("main's ref is damaged", True, COPY, main_ref_damaged),
    ("main's ref in a reftable", True, COPY, main_in_a_reftable),
    ("main's list in a repository git refuses", True, COPY, main_git_will_not_read),
    ("the config's list names it", False, "gates/list", named(REL + "\n")),
    ("the config's list names another", False, None, named("Makefile\n")),
    ("the config's list past the bound", False, "gates/list", named("Makefile\n" + PAD)),
    ("the config's list is a folder", False, "gates/list", named(None)),
    ("an outer repository's list", True, "outer/" + OWN, outer("sub/" + REL + "\n")),
    ("an outer repository's list, a glob", True, "outer/" + OWN, outer("**/agentik/*\n")),
    ("an outer repository's list, a name with a class in it", True, "outer/" + OWN,
     outer("s[1]/" + REL + "\n", sub="s[1]")),
    ("an outer repository's list names another", False, None, outer("%s\n*.yaml\n/sub/%s\n" % (REL, REL))),
    ("an outer repository's list past the bound", True, "outer/" + OWN, outer("Makefile\n" + PAD)),
    ("an outer repository's list is a folder", False, "outer/" + OWN, outer(None)),
    ("an outer repository's main's list", True, "outer/" + COPY, outer("sub/" + REL + "\n", copy=True)),
    ("an outer list, ./ and a name with a blank before it", True, "outer/" + OWN,
     outer("./ pear/*/agentik/config.yaml\n", sub=" pear")),
    ("the outer's main's list, ./ and a name with a blank before it", True, "outer/" + COPY,
     outer("./ pear/*/agentik/config.yaml\n", sub=" pear", copy=True)),
    ("an outer list, a line with a blank at its end", True, "outer/" + OWN,
     outer("sub/*/agentik/config.yaml \t\n")),
    ("an outer .git that is no repository", False, None, outer_empty),
    ("a folder's list above", True, "code/" + OWN, above("*/%s\n" % REL)),
    ("a folder's list names another", False, None, above("pear/%s\n%s\n" % (REL, REL))),
    ("a folder's list past the bound", True, "code/" + OWN, above("Makefile\n" + PAD)),
    ("a folder's list is a folder", False, "code/" + OWN, above(None)),
    ("a folder's list above a repository with its own", True, "code/" + OWN,
     above("quince/%s\n" % REL, ("code/quince", "Makefile\n"))),
    ("a folder's list above a member's worktree", True, "code/" + OWN, member_worktree("quince/%s\n" % REL)),
    ("a member's list does not reach its worktree", False, None, member_worktree(None, "**/config.yaml\n")),
    ("the user's list", True, USERS, user("TOP/%s\n" % REL)),
    ("the user's list, ~/ and a glob", True, USERS, user("~/code/*/%s\n" % REL)),
    ("the user's list names another", False, None, user("~/code/pear/%s\n%s\n" % (REL, REL))),
    ("the user's list past the bound", True, USERS, user("/x\n" + PAD)),
    ("the user's list is a folder", False, USERS, user(None)),
    ("the user's list moved", True, os.path.join("home", "moved", "edit-gates"), user("TOP/%s\n" % REL, "HH/moved")),
    ("the user's list moved by ~/", True, "/moved/edit-gates", user("TOP/%s\n" % REL, "~/moved")),
    ("HOME a link, the user's list", True, "-link/.claude/edit-gates", home_by_a_link("~/code/quince/%s\n" % REL)),
    ("HOME a link, the user's list, a glob", True, "-link/.claude/edit-gates", home_by_a_link("~/code/*/%s\n" % REL)),
    ("HOME a link, the user's list, an absolute glob", True, "-link/.claude/edit-gates",
     home_by_a_link("HH/code/**/config.yaml\n")),
    ("a run in a link to the repository", True, "links/" + OWN, by_a_link("PWD")),
    ("DIR a link to the repository", True, "links/" + OWN, by_a_link("DIR")),
    ("DIR below a link to the repository", True, "links/" + OWN, by_a_link("below")),
    ("role: content with no list", False, "role: content", content),
)
CASE_BLIND = (("HOME in another letter case", True, "code/" + OWN, home_in_another_case),)


class R7EveryList(Base):
    """Each shape is made once, and the session plugin's own gate (`instructionguard.gated`, what its
    hook asks of an Edit) is run beside the two verbs. This test alone loads both."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(SESSION))
        try:
            from claude_session import instructionguard, mainlist  # noqa: F401
        finally:
            sys.path.remove(str(SESSION))
        cls.guard = instructionguard

    def shapes(self):
        blind = os.path.lexists(self.home.upper())
        for n, (label, refuses, shown, make) in enumerate(SHAPES + (CASE_BLIND if blind else ())):
            tmp = os.path.join(self.tmp, "w%d" % n)
            os.makedirs(tmp)
            w = World(tmp)
            make(w)
            self.repo = w.top
            self.put(w.old)
            yield label, w, refuses, shown

    def ran(self, w, verb, **more):
        self.put(w.old)
        rc, out, err = self.run_at(w.cwd or w.top, *(verb + w.words), HOME=w.more.get("HOME", w.home),
                                   **dict({k: v for k, v in w.more.items() if k != "HOME"}, **more))
        return rc, self.get(), out + err

    def test_the_suite_s_gate_and_the_verbs(self):
        """Statements 29.5 and 29.6: no shape where the gate refuses the Edit and a verb writes."""
        seen = 0
        for label, w, refuses, shown in self.shapes():
            env = self.env(**dict({"HOME": w.home}, **w.more))
            got = self.guard.gated(w.edit or os.path.join(w.top, REL), env)
            with self.subTest(shape=label, of="the gate"):
                self.assertEqual(got, refuses)
            seen += 1
            for verb in VERBS:
                rc, text, said = self.ran(w, verb, CLAUDECODE="1")
                with self.subTest(shape=label, verb=verb):
                    if shown is None:
                        self.assertFalse(got)
                        self.assertEqual((rc, text), (0, w.new), said)
                        continue
                    self.assertEqual((rc, text), (2, w.old), said)
                    self.assertIn("".join(shown.split()), "".join(said.split()))
                    self.assertIn("".join(verb), "".join(said.split()))
                    self.assertIn("".join(w.top.split()), "".join(said.split()))
        self.assertGreaterEqual(seen, len(SHAPES))

    def test_a_person_s_run_reads_no_list(self):
        """Statement 29.6: whatever the lists say, a person's run writes."""
        for label, w, _, _ in self.shapes():
            for verb in VERBS:
                rc, text, said = self.ran(w, verb)
                with self.subTest(shape=label, verb=verb):
                    self.assertEqual((rc, text), (0, w.new), said)

    def test_the_harness_loads_no_code_of_the_session_plugin(self):
        code = ("import io, sys\nfrom agentik_suite.cli import main\n"
                "rc = main(['init', '--upgrade'], env={'HOME': %r, 'PATH': %r, 'CLAUDECODE': '1'},"
                " out=io.StringIO(), err=io.StringIO())\n"
                "print(rc, sorted(m for m in sys.modules if m.startswith('claude_session')))" % (self.home, SYSTEM_PATH))
        got = subprocess.run([sys.executable, "-B", "-c", code], cwd=self.repo, capture_output=True, text=True,
                             env=self.env(PYTHONPATH=str(LAUNCHER.parents[1] / "lib")), timeout=scaled(60))
        self.assertEqual((got.stdout, self.get()), ("0 []\n", NEW), got.stderr)


# R13 (review 2's F3): a line no Python's fnmatch reads alike, a reversed range; (the list, what makes it)
UNMATCHED = (
    ("the repository's own list", OWN, lambda r: own("%s/x\n" % r)),
    ("a folder's list", "code/" + OWN, lambda r: above("%s*/x\n" % r)),
    ("an outer repository's list", "outer/" + OWN, lambda r: outer("%s/x\n" % r)),
    ("the user's list", USERS, lambda r: user("~/code/%s*/x\n" % r)),
)


class R13ALineThatCannotBeMatched(Base):
    """A list line with a reversed range, about another file: exit 2, the list named, no traceback,
    the file byte-equal; a range in its order, the control, is read and the file written."""

    ran = R7EveryList.ran

    def each(self, ranged="[w-2]"):
        for n, (label, shown, make) in enumerate(UNMATCHED):
            tmp = os.path.join(self.tmp, "u%d" % n)
            os.makedirs(tmp)
            w = World(tmp)
            make(ranged)(w)
            self.repo = w.top
            self.put(w.old)
            yield label, w, shown

    def test_refused_by_every_list(self):
        seen = 0
        for label, w, shown in self.each():
            for verb in VERBS:
                rc, text, said = self.ran(w, verb, CLAUDECODE="1")
                with self.subTest(shape=label, verb=verb):
                    self.assertNotIn("Traceback", said)
                    self.assertEqual((rc, text), (2, w.old), said)
                    self.assertIn("".join(shown.split()), "".join(said.split()))
                    self.assertIn("[w-2]", said)
                    seen += 1
        self.assertEqual(seen, 2 * len(UNMATCHED))

    def test_a_range_reversed_by_the_case_fold_alone_is_refused(self):
        """Review 3's F1 (R17): the command also reads a line folded, so a class in its order as
        written and reversed once folded is refused under every Python too."""
        for ranged in ("[Z-a]", "[A-_]", "[!Z-a]", "[\u00b5-\u00c0]"):
            with tempfile.TemporaryDirectory(dir=self.tmp) as tmp, mock.patch.object(self, "tmp", tmp):
                for label, w, shown in self.each(ranged):
                    for verb in VERBS:
                        rc, text, said = self.ran(w, verb, CLAUDECODE="1")
                        with self.subTest(ranged=ranged, shape=label, verb=verb):
                            self.assertEqual((rc, text), (2, w.old), said)
                            self.assertIn("".join(shown.split()), "".join(said.split()))
                            self.assertIn("no Python matches the line alike", " ".join(said.split()))

    def test_control_a_range_in_its_order_folded_too_is_read(self):
        for label, w, _ in self.each("[A-Z]"):
            for verb in VERBS:
                rc, text, said = self.ran(w, verb, CLAUDECODE="1")
                with self.subTest(shape=label, verb=verb):
                    self.assertEqual((rc, text), (0, w.new), said)

    def test_control_a_range_in_its_order_is_read(self):
        for label, w, _ in self.each("[2-w]"):
            for verb in VERBS:
                rc, text, said = self.ran(w, verb, CLAUDECODE="1")
                with self.subTest(shape=label, verb=verb):
                    self.assertEqual((rc, text), (0, w.new), said)


if __name__ == "__main__":
    unittest.main()
