"""The marks of a ledger (row mr2-decisions, review 1's F1 to F3, hq 2026-12-12-10; the
bounded lookup of draft hq ADR 142 since): a folder holds a ledger only where its own listing
has `DECISIONS.md` and `decisions` byte for byte, never by a case-insensitive volume's answer
for `decisions.md`; a run from a ledger's `decisions/archive` acts on that ledger."""

import hashlib
import io
import json
import os
import shutil
import subprocess
import tempfile

import decisions
from decisions import ledger
from tests.hermetic import SAMPLE, Hermetic

NEW = ["new", "--title", "Pin the interpreter", "--stands", "It runs.", "--choice",
       "Pin or follow?", "--option", "Pin: Keeps one.", "--option", "Follow: Tracks.",
       "--recommend", "Pin."]


def git(top, *argv):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t"]
                   + list(argv), cwd=top, check=True, capture_output=True, timeout=30)


def put(path, text=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if text is None:
        shutil.copy(SAMPLE, path)
    else:
        with open(path, "w") as f:
            f.write(text)


def mark(folder):
    """`folder` holds a ledger's marks: `DECISIONS.md` and a `decisions` folder."""
    put(os.path.join(folder, "DECISIONS.md"))
    os.makedirs(os.path.join(folder, "decisions", "proposed"), exist_ok=True)


def register(top, *sources):
    """`top`'s marketplace file, each of `sources` a plugin's `source` (the bounded lookup's
    registered paths, draft hq ADR 142)."""
    os.makedirs(os.path.join(top, ".claude-plugin"), exist_ok=True)
    with open(os.path.join(top, ".claude-plugin", "marketplace.json"), "w") as f:
        json.dump({"name": "fixture-market", "owner": {"name": "fixture"},
                   "plugins": [{"name": "p%d" % i, "source": s}
                               for i, s in enumerate(sources)]}, f)


def case_insensitive(folder):
    """True where the volume of `folder` answers for a name in another case."""
    probe = os.path.join(folder, "mr2-Probe")
    with open(probe, "w"):
        pass
    try:
        return os.path.exists(os.path.join(folder, "MR2-pROBE"))
    finally:
        os.remove(probe)


class TempRepo(Hermetic):
    """A temp git repo at `self.top`; no test of its own."""

    def setUp(self):
        super().setUp()
        self.top = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.top)
        git(self.top, "init", "-q", self.top)
        self.cwd = os.getcwd()
        self.addCleanup(os.chdir, self.cwd)

    def at(self, *parts):
        return os.path.join(self.top, *parts)

    def snap(self):
        seen = {}
        for d, dirs, files in os.walk(self.top):
            if ".git" in dirs:
                dirs.remove(".git")
            for f in files:
                p = os.path.join(d, f)
                with open(p, "rb") as h:
                    seen[os.path.relpath(p, self.top)] = hashlib.sha1(h.read()).hexdigest()
        return seen

    def run_verb(self, cwd, *argv):
        """(exit, the files it changed) of one verb run from `cwd`, committed after."""
        before = self.snap()
        os.chdir(cwd)
        out, err = io.StringIO(), io.StringIO()
        try:
            code = decisions.main(list(argv), out=out, err=err)
        except SystemExit as exc:
            code = exc.code
        finally:
            os.chdir(self.cwd)
        after = self.snap()
        git(self.top, "add", "-A")
        git(self.top, "commit", "-qm", argv[0], "--allow-empty")
        changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
        return code, changed, out.getvalue() + err.getvalue()


class MarkerRule(TempRepo):

    # F1: the marker by its exact name

    def test_a_folder_holding_decisions_md_is_no_ledger(self):
        put(self.at("DECISIONS.md"))
        page = self.at("docs", "tools", "decisions.md")
        put(page, "# The decisions tool\n\nA page of the docs site.\n")
        if case_insensitive(self.top):
            # the trap this test guards: the volume answers for the other case
            self.assertTrue(os.path.isfile(self.at("docs", "tools", "DECISIONS.md")))
        self.assertEqual(ledger.where(cwd=self.at("docs", "tools")), self.at("DECISIONS.md"))

    def test_a_component_ledger_passes_over_a_decisions_md_below_it(self):
        register(self.top, "./plugins/comp/plugin")
        mark(self.at("plugins", "comp"))
        put(self.at("plugins", "comp", "docs", "decisions.md"), "# A page\n")
        self.assertEqual(ledger.where(cwd=self.at("plugins", "comp", "docs")),
                         self.at("plugins", "comp", "DECISIONS.md"))

    def test_new_from_beside_a_decisions_md_leaves_the_page(self):
        put(self.at("DECISIONS.md"))
        put(self.at("README.md"), "# r\n")
        put(self.at("docs", "tools", "decisions.md"), "# The decisions tool\n\nA page.\n")
        git(self.top, "add", "-A")
        git(self.top, "commit", "-qm", "init")
        code, changed, said = self.run_verb(self.at("docs", "tools"), *NEW)
        self.assertEqual(code, 0, said)
        self.assertEqual([c for c in changed if c.startswith("docs" + os.sep)], [], changed)
        self.assertIn("DECISIONS.md", changed)

    # F2: a `decisions` folder of a ledger is never a ledger's root

    def test_the_archive_belongs_to_the_ledger_above_it(self):
        put(self.at("DECISIONS.md"))
        put(self.at("decisions", "archive", "DECISIONS.md"))
        os.makedirs(self.at("decisions", "archive", "deeper"))
        for cwd in (self.at("decisions", "archive"), self.at("decisions", "archive", "deeper"),
                    self.at("decisions")):
            self.assertEqual(ledger.where(cwd=cwd), self.at("DECISIONS.md"), cwd)

    def test_a_component_archive_belongs_to_the_component(self):
        comp = self.at("plugins", "comp")
        register(self.top, "./plugins/comp/plugin")
        put(os.path.join(comp, "DECISIONS.md"))
        put(os.path.join(comp, "decisions", "archive", "DECISIONS.md"))
        self.assertEqual(ledger.where(cwd=os.path.join(comp, "decisions", "archive")),
                         os.path.join(comp, "DECISIONS.md"))

    def test_the_verbs_from_the_archive_act_on_its_ledger(self):
        put(self.at("DECISIONS.md"))
        put(self.at("README.md"), "# r\n")
        git(self.top, "add", "-A")
        git(self.top, "commit", "-qm", "init")
        code, _, said = self.run_verb(self.top, "migrate", "--import")
        self.assertEqual(code, 0, said)
        self.assertTrue(os.path.isfile(self.at("decisions", "archive", "DECISIONS.md")))
        archive = self.at("decisions", "archive")
        inside = os.path.join("decisions", "archive") + os.sep
        for argv in (["render"], ["propose", "--title", "A draft", "--area", "Build"], NEW):
            code, changed, said = self.run_verb(archive, *argv)
            self.assertEqual(code, 0, (argv[0], said))
            self.assertEqual([c for c in changed if c.startswith(inside)], [], (argv[0], changed))
