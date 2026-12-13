"""c4 (design/packets/c4-reads-after-s4f1.md in the records): review 1 of s4f1, notes N3 to
N6, and the rest of n228: `doctor` on a format-2 file with no `decisions/`, `migrate
--import`'s union line, `describe config`'s types, the paths a refusal names and a non-UTF-8
archive file. One class per ruling, R1 to R5. The fixtures are d47's and d65's, each a temp
repo; the project is the made-up spool daemon `spoold`."""

import json
import os
import subprocess

from decisions import doctor
from tests.test_d45_format_guard import snapshot
from tests.test_d47_format2_reads import Base as D47Base, name
from tests.test_d64_migrate_plan import git
from tests.test_d65_migrate_import import Base as D65Base
from tests.test_d66_archive_readers import Base as D66Base

FOLDERLESS = "%s: format 2 reads its ADRs from %s, and there is no such folder"


def flat(text):
    return " ".join(text.split())


class Bare(D47Base):

    def bare(self):
        """A git repo holding a format-2 DECISIONS.md, no `decisions/`, and a folder `sub/`."""
        repo = os.path.join(self.tmp, "bare")
        os.makedirs(os.path.join(repo, "sub"))
        subprocess.run(["git", "-C", repo, "init", "-q"], check=True)
        self.write(os.path.join(repo, "DECISIONS.md"), "---\nformat: 2\n---\n# Decisions\n")
        return repo


class R1(Bare):
    """N3: `doctor` on a format-2 file with no `decisions/` says what the verbs say."""

    def test_r1_doctor_names_the_missing_folder(self):
        repo = self.bare()
        os.chdir(repo)
        before = snapshot(repo)
        status, detail = doctor.check_ledger(None, repo)
        self.assertEqual((status, detail),
                         ("fail", FOLDERLESS % ("DECISIONS.md", "decisions/")))
        self.assertNotIn("is not read by", detail)
        self.assertEqual(snapshot(repo), before)


class R2(D65Base):
    """N4: `migrate --import` matches the union line whatever its spacing, as `init` does."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r2_union_line_matched_loosely",)

    def test_r2_union_line_matched_loosely(self):
        for label, line in (("two", "decisions/log.jsonl  merge=union"),
                            ("slash", "/decisions/log.jsonl merge=union"),
                            ("tab", "decisions/log.jsonl\tmerge=union")):
            with self.subTest(line=line):
                self.build(name=label)
                self.write(".gitattributes", "*.md text\n" + line + "\n")
                git(self.repo, "add", ".gitattributes")
                git(self.repo, "commit", "-q", "-m", "attributes")
                out = self.imported()
                self.assertEqual(self.read(".gitattributes").decode("utf-8"),
                                 "*.md text\n" + line + "\n")
                # the run writes no `.gitattributes`, so no line says it wrote it and the
                # scan line does not name it (e3 R5)
                self.assertNotIn("merge=union", out)
                self.assertFalse(any(line.startswith("migrate: wrote .gitattributes")
                                     for line in out.splitlines()), out)


class R3(D47Base):
    """N5, n228's rest: `describe config` gives each key its real type on format 2."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r3_cap_in_force_null_with_its_integer_type",
             "test_r3_format_is_set_by_the_ledger",)

    def settings(self):
        got = json.loads(self.ok("describe", "config", "--json"))
        return got, {s["key"]: s for s in got["settings"]}

    def test_r3_cap_in_force_null_with_its_integer_type(self):
        self.repo()
        _got, settings = self.settings()
        cap = settings["cap.in_force"]
        self.assertIsNone(cap["value"])
        self.assertEqual(cap["type"], "integer")   # the guide's seven types; null under any
        self.assertIsNone(cap["default"])
        self.assertEqual(cap["values"], [])

    def test_r3_format_is_set_by_the_ledger(self):
        repo = self.repo()
        got, settings = self.settings()
        form = settings["format"]
        ledger = os.path.join(repo, "DECISIONS.md")
        self.assertNotEqual(form["change"]["kind"], "fixed")
        self.assertEqual((form["value"], form["default"], form["type"]), (2, 1, "integer"))
        self.assertEqual(form["change"], {
            "kind": "edit", "command": None, "path": ledger, "block": "format: 2",
            "note": "An edit of the line converts no ADR; `agentik decisions migrate --import` "
                    "converts a format-1 ledger."})
        self.assertEqual(form["source"], {"layer": "repo", "path": ledger, "line": 2})
        self.assertEqual(form["values"], [{"layer": "default", "value": 1},
                                          {"layer": "repo", "value": 2, "path": ledger,
                                           "line": 2}])
        self.assertIn({"name": "repo", "path": ledger, "present": True, "travels": False},
                      got["layers"])
        layers = {layer["name"] for layer in got["layers"]}
        for setting in got["settings"]:
            self.assertIn(setting["source"]["layer"], layers)


class R4(Bare):
    """N5: a refusal names a path relative to the repo, or as the user gave it, never an
    absolute temp path."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r4_render_into_as_given",)

    def test_r4_folderless_from_a_subfolder(self):
        repo = self.bare()
        os.chdir(os.path.join(repo, "sub"))
        before = snapshot(repo)
        for ledger, said in (([], FOLDERLESS % ("DECISIONS.md", "decisions/")),
                             (["--ledger", "../DECISIONS.md"],
                              FOLDERLESS % ("../DECISIONS.md", "../decisions/"))):
            for argv in (["show", "1"], ["log"], ["render", "--check"]):
                code, out, err = self.run_cli(*(ledger + argv))
                self.assertEqual(code, 2, out + err)
                self.assertIn(said, flat(err))
                self.assertNotIn(self.tmp, out + err)
        self.assertEqual(snapshot(repo), before)

    def test_r4_doctor_from_a_subfolder(self):
        repo = self.bare()
        sub = os.path.join(repo, "sub")
        os.chdir(sub)
        status, detail = doctor.check_ledger("../DECISIONS.md", sub)
        self.assertEqual((status, detail),
                         ("fail", FOLDERLESS % ("../DECISIONS.md", "../decisions/")))

    def test_r4_render_into_as_given(self):
        repo = self.repo()
        os.makedirs(os.path.join(repo, "sub"))
        os.chdir(os.path.join(repo, "sub"))
        into = "../sub/../decisions/" + name(9)
        before = snapshot(repo)
        code, out, err = self.run_cli("--ledger", "../DECISIONS.md", "render", "--into", into)
        self.assertEqual(code, 2, out + err)
        self.assertIn("render: --into %s is in decisions, and render writes no file there; "
                      "nothing written" % into, flat(err))
        self.assertNotIn(self.tmp, out + err)
        self.assertEqual(snapshot(repo), before)


class R5(D66Base):
    """N6: a non-UTF-8 archive file is refused, naming the file."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r5_answered_md_non_utf8",
             "test_r5_from_a_subfolder",
             "test_r5_show_area_and_find_of_a_non_utf8_archive",
             "test_r5_show_n_of_a_non_utf8_archive",)

    def spoil(self, rel):
        with open(self.path(*rel.split("/")), "ab") as handle:
            handle.write(b"\n\xff\xfe broken\n")

    def refused_naming(self, rel, *argv):
        code, out, err = self.run_cli(*argv)
        self.assertEqual((code, out), (2, ""), err)
        said = flat(err)
        self.assertIn("%s: %s: not UTF-8" % (argv[0], rel), said)
        self.assertNotIn(self.tmp, said)

    def test_r5_show_n_of_a_non_utf8_archive(self):
        self.fixture()
        self.spoil("decisions/archive/DECISIONS.md")
        before = snapshot(self.repo)
        self.refused_naming("decisions/archive/DECISIONS.md", "show", "90")
        self.assertEqual(snapshot(self.repo), before)

    def test_r5_show_area_and_find_of_a_non_utf8_archive(self):
        self.fixture()
        self.spoil("decisions/archive/DECISIONS.md")
        self.refused_naming("decisions/archive/DECISIONS.md", "show", "--area", "Nope")
        self.refused_naming("decisions/archive/DECISIONS.md", "find", "printed")

    def test_r5_answered_md_non_utf8(self):
        self.fixture()
        self.write("decisions/archive/answered.md", "- 7. Answered.\n")
        self.spoil("decisions/archive/answered.md")
        self.refused_naming("decisions/archive/answered.md", "show", "77")

    def test_r5_from_a_subfolder(self):
        self.fixture()
        self.spoil("decisions/archive/DECISIONS.md")
        os.makedirs(self.path("sub"))
        os.chdir(self.path("sub"))
        code, out, err = self.run_cli("--ledger", "../DECISIONS.md", "show", "90")
        self.assertEqual(code, 2, out + err)
        self.assertIn("show: decisions/archive/DECISIONS.md: not UTF-8", flat(err))
        self.assertNotIn(self.tmp, err)
