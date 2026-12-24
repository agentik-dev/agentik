"""Row mr2-consult: discovery inside a component of a larger repository, by the bounded lookup
(draft hq ADR 142; hq's ruling of 2026-12-12-12, rules 1 to 7 with 2a and 5a, its eighteen
cases, and its two tests of the exact marks and the deepest candidate).

A path's top for consult is the deepest candidate that holds a ledger's marks (the ledger's
file and its folder) or a spec store's (SPEC.md and `spec/`) and contains the path, else the
git top. The candidates are the git top and the paths the repo's own marketplace file registers
as plugin sources, with their ancestors below the top; no other folder is ever a candidate.
"""

import json
import os
import threading
import time
import unittest
from unittest import mock

from tests._timing import scaled
from tests.test_c1_check import Base, CLEAN, write
from consult import discover, review, table  # noqa: E402  (test_c1_check puts plugin/lib on sys.path)

MARKET = ".claude-plugin/marketplace.json"
# the spec store's folder beside SPEC.md
STORE_FOLDER = "spec"


def market(*sources):
    """A marketplace file whose plugins have `sources`, in order."""
    return json.dumps({"name": "example", "owner": {"name": "example"},
                       "plugins": [{"name": "p%d" % n, "source": source}
                                   for n, source in enumerate(sources)]}) + "\n"


def under(at, files):
    return {(at + "/" if at else "") + rel: text for rel, text in files.items()}


def ledger_marks(at):
    """The files that give the folder `at` (from the top; "" the top) a ledger's marks."""
    return under(at, {table.LEDGER: "# Ledger\n", table.LEDGER_FOLDER + "/0001-a.md": "# 1. A\n"})


def store_marks(at):
    """The files that give the folder `at` a spec store's marks."""
    return under(at, {table.SPEC_FILE: "# Spec\n", STORE_FOLDER + "/0001-a.md": "# a\n"})


class ComponentTop(Base):
    def made(self, top_files, sub_files):
        files = dict(top_files)
        files.update({"sub/" + rel: text for rel, text in sub_files.items()})
        return self.repo(files=files)

    def kinds(self, got):
        return {f["file"]: f["kind"] for f in got["files"]}

    def repos(self, got):
        return set(r["repo"] for r in got["checks"])

    def test_a_components_ledger_takes_its_kind_from_its_folder(self):
        top = self.made(dict(CLEAN, **{MARKET: market("./sub/plugin")}),
                        {table.LEDGER: "# Ledger\n", table.LEDGER_FOLDER + "/0001-a.md": "# 1. A\n",
                         "CLAUDE.md": "# Sub\n", "plugin/tool.py": "print('sub')\n"})
        sub = os.path.join(top, "sub")
        for named in (sub, os.path.join(sub, "plugin")):
            _, got = self.check_json(named)
            self.assertEqual(self.repos(got), {sub}, named)
            kinds = self.kinds(got)
            self.assertEqual(kinds.get(table.LEDGER), "ledger", named)
            self.assertEqual(kinds.get("CLAUDE.md"), "claude-md", named)
            self.assertNotIn("HANDOFF.md", kinds, named)

    def test_a_ledger_at_the_top_keeps_its_kind_from_the_top(self):
        top = self.made(CLEAN, {table.LEDGER: "# Ledger\n"})
        for named in (top, os.path.join(top, "plugin")):
            _, got = self.check_json(named)
            self.assertEqual(self.repos(got), {top}, named)
            kinds = self.kinds(got)
            self.assertEqual(kinds.get(table.LEDGER), "ledger", named)
            self.assertIsNone(kinds.get("sub/" + table.LEDGER), named)

    def test_a_components_spec_store_takes_its_kinds_from_its_folder(self):
        top = self.made({"README.md": "# top\n", MARKET: market("./sub/plugin")},
                        {table.SPEC_FILE: "# Spec\n", "spec/0001-a.md": "# a\n"})
        _, got = self.check_json(os.path.join(top, "sub", "spec"))
        self.assertEqual(self.repos(got), {os.path.join(top, "sub")})
        kinds = self.kinds(got)
        self.assertEqual((kinds.get(table.SPEC_FILE), kinds.get("spec/0001-a.md")),
                         ("spec", "spec"))

    def test_top_of_stops_at_the_git_top_and_falls_back_to_it(self):
        top = self.made({"README.md": "# top\n", MARKET: market("./sub/plugin")},
                        {"plugin/tool.py": "x\n"})
        write(self.tmp, ledger_marks(""))  # a ledger above the repository
        here = os.path.join(top, "sub", "plugin")
        self.assertEqual(discover.top_of(here, self.env), top)
        self.assertEqual(discover.top_of(top, self.env), top)
        write(top, ledger_marks("sub"))
        self.assertEqual(discover.top_of(here, self.env), os.path.join(top, "sub"))
        self.assertIsNone(discover.top_of(self.home, self.env))


class Cases:
    """The ruling page's cases. `R` registers `./plugins/a/plugin` and `./plugins/b/plugin`;
    `plugins/a` and `plugins/b` hold the marks `self.marks` makes; `R` holds them where a case
    says. Each case asks `top_of` and `repos_of`, with no path named but the start folder."""

    SOURCES = ("./plugins/a/plugin", "./plugins/b/plugin")

    def fixture(self, top_marks=False, marketplace=None, a_marks=None, more=None, name="R"):
        files = {"README.md": "# R\n", "plugins/a/plugin/lib/tool.py": "x\n"}
        if marketplace is not False:
            files[MARKET] = market(*self.SOURCES) if marketplace is None else marketplace
        files.update(self.marks("plugins/a") if a_marks is None else a_marks)
        files.update(self.marks("plugins/b"))
        if top_marks:
            files.update(self.marks(""))
        files.update(more or {})
        return self.repo(name=name, files=files)

    def answer(self, top, start, expected):
        here = os.path.join(top, start) if start else top
        os.makedirs(here, exist_ok=True)
        want = os.path.join(top, expected) if expected else top
        self.assertEqual(discover.top_of(here, self.env), want, start)
        self.assertEqual(discover.repos_of([here], self.env), [want], start)

    def case_1(self):
        self.answer(self.fixture(), "plugins/a/plugin/lib", "plugins/a")

    def case_6(self):
        top = self.fixture(top_marks=True, more=self.marks("other/c"))
        self.answer(top, "other/c", "")

    def case_8(self):
        self.answer(self.fixture(marketplace=False), "plugins/a", "")
        # a file that does not parse, and a source that is an object, register nothing
        self.answer(self.fixture(marketplace="{ not json\n", name="R2"), "plugins/a", "")
        objects = json.dumps({"name": "example", "plugins": [
            {"name": "p0", "source": {"source": "github", "repo": "example/a"}}]})
        self.answer(self.fixture(marketplace=objects, name="R3"), "plugins/a", "")

    def case_11(self):
        self.answer(self.fixture(a_marks={"plugins/a/" + self.FILE: "# alone\n"}), "plugins/a", "")

    def exact_marks(self):
        # rule 4: a candidate holding the file and the folder in another letter case holds no
        # marks, on any volume
        top = self.fixture(a_marks={
            "plugins/a/" + self.FILE.lower(): "# lower\n",
            "plugins/a/" + self.FOLDER.capitalize() + "/0001-a.md": "# 1\n"})
        self.answer(top, "plugins/a", "")


class TheBoundedLookupOfALedger(Cases, Base):
    marks = staticmethod(ledger_marks)
    FILE = table.LEDGER
    FOLDER = table.LEDGER_FOLDER

    def test_case_01_a_folder_below_a_registered_source(self):
        self.case_1()

    def test_case_02_a_registered_component(self):
        self.answer(self.fixture(), "plugins/b", "plugins/b")

    def test_case_03_an_archive_below_the_ledgers_folder_holding_a_ledger(self):
        # review 1 of mr2-consult, F1, in a component: a run at or below the archive in the ledger's folder
        # that holds the ledger's file reads the component, and review refuses it as a part
        archive = "plugins/a/" + table.LEDGER_FOLDER + "/archive"
        top = self.fixture(more={archive + "/" + table.LEDGER: "# old\n\n## In force\n"})
        self.answer(top, archive, "plugins/a")
        here = os.path.join(top, archive)
        for path in (here, os.path.join(here, table.LEDGER)):
            with self.assertRaises(review.Usage, msg=path) as got:
                review.targets([path], self.env, [])
            self.assertEqual(got.exception.args[0], "usage.review_ledger_part", path)

    def test_case_04_a_test_fixture_with_the_marks(self):
        top = self.fixture(more=self.marks("plugins/a/tests/fixtures/x"))
        self.answer(top, "plugins/a/tests/fixtures/x", "plugins/a")

    def test_case_05_a_docs_page_named_as_the_ledger_in_lower_case(self):
        # review 1 of mr2-consult, F2, in a component: on a volume that ignores letter case
        # the page answers to the ledger's name, and its folder is still no candidate
        top = self.fixture(more={"plugins/a/docs/" + table.LEDGER.lower(): "# the page\n"})
        self.answer(top, "plugins/a/docs", "plugins/a")

    def test_case_06_an_unregistered_folder_with_the_marks(self):
        self.case_6()

    def test_case_07_an_unregistered_folder_in_a_top_with_no_marks(self):
        self.answer(self.fixture(more=self.marks("other/c")), "other/c", "")

    def test_case_08_no_marketplace_file(self):
        self.case_8()

    def test_case_09_a_source_that_leaves_the_repo_or_is_absolute(self):
        # each bad source but the first two names a folder inside the repo that holds the
        # marks, so a candidate made of it would be the answer
        root = os.path.join(self.tmp, "R")
        sources = self.SOURCES + ("../outside", "/abs", "../R/other/c",
                                  os.path.join(root, "other", "d"), "/other/c")
        top = self.fixture(marketplace=market(*sources),
                           more=dict(self.marks("other/c"), **self.marks("other/d")))
        self.assertEqual(top, root)
        self.answer(top, "plugins/a", "plugins/a")
        self.answer(top, "other/c", "")
        self.answer(top, "other/d", "")

    def test_case_10_a_linked_work_tree(self):
        top = self.fixture()
        self.git(top, "add", "-A")
        self.git(top, "commit", "-qm", "x")
        linked = os.path.join(self.tmp, "linked")
        self.git(top, "worktree", "add", "-q", linked, "-b", "side")
        self.answer(linked, "plugins/a", "plugins/a")

    def test_case_11_the_file_without_the_folder(self):
        self.case_11()

    def test_case_12_the_top(self):
        self.answer(self.fixture(top_marks=True), "", "")

    # rule 2a (added to the ruling page after the ledger component's review 3): a hostile or
    # broken marketplace file registers nothing and raises nothing, and no verb prints a
    # traceback because of it
    def no_traceback(self, top, start):
        p = self.run_tool("check", "--json", os.path.join(top, start))
        self.assertNotIn("Traceback", p.stderr, start)

    def test_case_13_json_nested_100000_deep(self):
        top = self.fixture(marketplace="[" * 100000 + "]" * 100000)
        self.answer(top, "plugins/a", "")
        self.no_traceback(top, "plugins/a")

    def test_case_14_a_source_holding_a_nul_character(self):
        top = self.fixture(marketplace=market("./plugins/b\x00/plugin", "./plugins/a/plugin"))
        self.answer(top, "plugins/a", "plugins/a")
        self.no_traceback(top, "plugins/a")

    def test_case_15_a_file_larger_than_the_bound(self):
        data = json.loads(market(*self.SOURCES))
        data["pad"] = "x" * 1048577
        top = self.fixture(marketplace=json.dumps(data))
        self.assertGreater(os.path.getsize(os.path.join(top, MARKET)), 1048576)
        began = time.monotonic()
        self.assertEqual(discover.top_of(os.path.join(top, "plugins/a"), self.env), top)
        self.assertLess(time.monotonic() - began, scaled(2.5))
        self.answer(top, "plugins/a", "")

    def test_case_16_plugins_not_a_list_and_entries_not_objects(self):
        self.answer(self.fixture(marketplace=json.dumps({"plugins": "./plugins/a/plugin"})),
                    "plugins/a", "")
        odd = json.dumps({"plugins": [5, {"source": "./plugins/a/plugin"},
                                      {"source": "./plugins/a/plugin"},
                                      {"source": "./plugins/a/plugin/lib/tool.py"}, "x", None]})
        top = self.fixture(marketplace=odd, name="R2")
        self.answer(top, "plugins/a", "plugins/a")
        self.no_traceback(top, "plugins/a")

    def test_case_17_a_start_folder_typed_in_another_letter_case(self):
        # review 3 of mr2-consult, F1 (rule 5a): containment is by the folder's identity
        ledger = "---\nformat: 2\n---\n# Ledger\n"
        top = self.fixture(a_marks=dict(ledger_marks("plugins/a"),
                                        **{"plugins/a/" + table.LEDGER: ledger}))
        if not case_blind(top):
            self.skipTest("the volume of the temporary folder tells letter case apart")
        self.git(top, "add", "-A")
        self.git(top, "commit", "-qm", "x")
        want = os.path.join(top, "plugins", "a")
        for typed in ("Plugins/A", "PLUGINS/a/Plugin/LIB", "plugins/A"):
            here = os.path.join(top, typed)
            self.assertEqual(discover.top_of(here, self.env), want, typed)
            self.assertEqual(discover.repos_of([here], self.env), [want], typed)
        _, got = self.check_json(os.path.join(top, "Plugins", "A"))
        self.assertEqual(set(r["repo"] for r in got["checks"]), {want})
        # review reads the component's ledger by either spelling, as the same target
        named = review.targets([os.path.join(want, table.LEDGER)], self.env, [])
        self.assertEqual(named[0][:2], (want, table.LEDGER))
        typed = os.path.join(top, "Plugins", "A", table.LEDGER)
        self.assertEqual(review.targets([typed], self.env, []), named)

    def test_case_18_a_marketplace_file_that_is_a_named_pipe(self):
        top = self.fixture(marketplace=False)
        pipe = os.path.join(top, MARKET)
        os.makedirs(os.path.dirname(pipe))
        os.mkfifo(pipe)
        opened, got = [], []
        real_open, real_os_open = open, os.open

        def spy_open(path, *args, **kw):
            opened.append(path)
            return real_open(path, *args, **kw)

        def spy_os_open(path, *args, **kw):
            opened.append(path)
            return real_os_open(path, *args, **kw)

        def ask():
            got.append(discover.top_of(os.path.join(top, "plugins", "a"), self.env))

        with mock.patch("builtins.open", spy_open), mock.patch("os.open", spy_os_open):
            asking = threading.Thread(target=ask, daemon=True)
            asking.start()
            asking.join(scaled(scaled(2.5)))
        if asking.is_alive():
            # a reader blocked on the pipe: a writer that opens and closes it lets it go
            os.close(real_os_open(pipe, os.O_WRONLY | os.O_NONBLOCK))
            asking.join(scaled(5))
            self.fail("top_of blocked on a marketplace file that is a named pipe")
        self.assertEqual(got, [top])
        self.assertNotIn(pipe, [os.fsdecode(p) if isinstance(p, bytes) else p for p in opened])

    def test_a_marketplace_file_that_is_a_symbolic_link_registers_nothing(self):
        # Row mr3e-converge R6 (review 4 of row mr2-harness, N2): "a regular file", read with
        # lstat and O_NOFOLLOW as harness reads it; a link to a valid file registers nothing.
        top = self.fixture()
        path = os.path.join(top, MARKET)
        target = os.path.join(os.path.dirname(path), "elsewhere.json")
        os.rename(path, target)
        os.symlink(target, path)
        self.assertEqual(discover.registered(top), [])
        self.answer(top, "plugins/a", "")

    def test_the_marks_are_compared_exactly(self):
        self.exact_marks()

    def test_the_deepest_candidate_is_the_answer(self):
        # two nested candidates hold the marks, and so does the top; the shallower one is
        # registered first in one file and last in the other
        nested = dict(self.marks("plugins/a/plugin"), **self.marks(""))
        for n, sources in enumerate((("./plugins/a", "./plugins/a/plugin"),
                                     ("./plugins/a/plugin", "./plugins/a"))):
            top = self.fixture(marketplace=market(*sources), more=nested, name="R%d" % n)
            self.answer(top, "plugins/a/plugin/lib", "plugins/a/plugin")
            self.answer(top, "plugins/a/plugin", "plugins/a/plugin")
            self.answer(top, "plugins/a", "plugins/a")
            self.answer(top, "plugins", "")


class TheBoundedLookupOfASpecStore(Cases, Base):
    marks = staticmethod(store_marks)
    FILE = table.SPEC_FILE
    FOLDER = STORE_FOLDER

    def test_case_01_a_folder_below_a_registered_source(self):
        self.case_1()

    def test_case_06_an_unregistered_folder_with_the_marks(self):
        self.case_6()

    def test_case_08_no_marketplace_file(self):
        self.case_8()

    def test_case_11_the_file_without_the_folder(self):
        self.case_11()

    def test_the_marks_are_compared_exactly(self):
        self.exact_marks()


def case_blind(folder):
    """Whether the volume `folder` is on answers a name in any letter case."""
    probe = os.path.join(folder, "Case-Probe")
    with open(probe, "w") as fh:
        fh.write("x\n")
    try:
        return os.path.exists(os.path.join(folder, "case-probe"))
    finally:
        os.remove(probe)


class TheReproductions(Base):
    """Reviews 1 and 2 of mr2-consult at a repo's top and in a component: an archived ledger
    and a page named as the ledger in another letter case make no top."""

    def archived(self):
        top = self.repo(files={
            table.LEDGER: "---\nformat: 2\n---\n# Ledger\n",
            table.LEDGER_FOLDER + "/0001-a.md": "# 1. A\n",
            table.LEDGER_FOLDER + "/archive/" + table.LEDGER: "# the old ledger, format 1\n\n"
                                                              "## In force\n",
            "CLAUDE.md": "# C\n"})
        self.git(top, "add", "-A")
        self.git(top, "commit", "-qm", "x")
        return top

    def test_an_archived_ledger_folder_belongs_to_the_ledger_above_it(self):
        top = self.archived()
        arch = os.path.join(top, table.LEDGER_FOLDER, "archive")
        for here in (arch, os.path.dirname(arch)):
            self.assertEqual(discover.top_of(here, self.env), top, here)
        self.assertEqual(discover.repos_of([arch], self.env), [top])

    def test_review_of_an_archived_ledger_refuses_as_the_base_did(self):
        top = self.archived()
        arch = os.path.join(top, table.LEDGER_FOLDER, "archive")
        for path in (arch, os.path.join(arch, table.LEDGER)):
            with self.assertRaises(review.Usage) as got:
                review.targets([path], self.env, [])
            self.assertEqual(got.exception.args[0], "usage.review_ledger_part", path)

    def test_a_marker_in_another_letter_case_makes_no_top(self):
        top = self.repo(files={"README.md": "# top\n",
                               "docs/tools/" + table.LEDGER.lower(): "# the page\n",
                               "docs/tools/index.md": "# tools\n"})
        tools = os.path.join(top, "docs", "tools")
        if not case_blind(tools):
            self.skipTest("the volume of the temporary folder tells letter case apart")
        self.assertEqual(discover.top_of(tools, self.env), top)

    def test_an_archived_ledger_folder_in_another_letter_case_belongs_to_the_ledger_above_it(self):
        # review 2 of mr2-consult, F1: the ledger's folder in another letter case is no
        # candidate, in the repo, in a linked work tree and inside a component
        top = self.archived()
        if not case_blind(top):
            self.skipTest("the volume of the temporary folder tells letter case apart")
        linked = os.path.join(self.tmp, "linked")
        self.git(top, "worktree", "add", "-q", linked, "-b", "side")
        mono = self.repo(name="mono", files={
            "README.md": "# mono\n", MARKET: market("./plugins/x/plugin"),
            "plugins/x/" + table.LEDGER: "---\nformat: 2\n---\n# Ledger\n",
            "plugins/x/" + table.LEDGER_FOLDER + "/0001-a.md": "# 1. A\n",
            "plugins/x/" + table.LEDGER_FOLDER + "/archive/" + table.LEDGER: "# old\n\n## In force\n",
            "plugins/x/CLAUDE.md": "# C\n"})
        self.git(mono, "add", "-A")
        self.git(mono, "commit", "-qm", "x")
        component = os.path.join(mono, "plugins", "x")
        folder = table.LEDGER_FOLDER
        for owner in (top, linked, component):
            for spelling in (os.path.join(folder.capitalize(), "archive"),
                             os.path.join(folder.upper(), "Archive")):
                arch = os.path.join(owner, spelling)
                self.assertEqual(discover.top_of(arch, self.env), owner, arch)
                self.assertEqual(discover.repos_of([arch], self.env), [owner], arch)
                # the folder refuses as its lower-case spelling does; the file in it is refused
                # by its kind, read from the path's text, as the base b4d941a9e refused it
                for path, refusal in ((arch, "usage.review_ledger_part"),
                                      (os.path.join(arch, table.LEDGER), "usage.review_kind")):
                    with self.assertRaises(review.Usage, msg=path) as got:
                        review.targets([path], self.env, [])
                    self.assertEqual(got.exception.args[0], refusal, path)

    # F3: the declaration is read through commons' copy of agentik_records.py, which reads it
    # in the nearest folder holding .hygiene-allow up to the git top (row mr2-commons; the
    # copy converged in row mr3e-converge)
    def test_a_components_records_declaration_is_read_from_its_top(self):
        top = self.repo(files={"README.md": "# top\n", MARKET: market("./sub/plugin"),
                               "sub/" + table.LEDGER: "# Ledger\n",
                               "sub/" + table.LEDGER_FOLDER + "/0001-a.md": "# 1. A\n",
                               "sub/.hygiene-allow": "records: out\n", "sub/README.md": "# r\n"})
        self.git(top, "add", "-A")
        self.git(top, "commit", "-qm", "x")
        sub = discover.top_of(os.path.join(top, "sub"), self.env)
        self.assertEqual(sub, os.path.join(top, "sub"))
        repo = discover.Repo(sub, self.env)
        self.assertEqual((repo.records_state, repo.records_why), ("unset", "no-key"))


if __name__ == "__main__":
    unittest.main()
