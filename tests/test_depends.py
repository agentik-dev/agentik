"""Tests of depends.tsv: the table of which component depends on which, held to components.tsv and
to what the components' files and bundles.tsv read of commons."""

import posixpath
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import importlock  # noqa: E402

COMPONENTS = "# name\tprefix\tsource\na\tpackages/a\tsrc-a\nb\tplugins/b\tsrc-b\nc\tplugins/c\tsrc-c\n"
COMMONS = "packages/commons"
# commons' folder in a file's text: `packages/commons`, or its two names joined on one line, as
# `"packages", "commons"` or `"packages" / "commons"`; or, joined from the folder beside it, a
# folder of commons, `"commons", "lib"`
NAMED = (r"""packages["']?[[:space:]]*[,/][[:space:]]*["']?commons([^[:alnum:]_-]|$)"""
         r"""|["']commons["'][[:space:]]*[,/][[:space:]]*["'](bin|lib|scripts)["']""")
# the same from a component beside commons: `../commons`, or `"..", "commons"`
BESIDE = r"""\.\.["']?[[:space:]]*[,/][[:space:]]*["']?commons([^[:alnum:]_-]|$)"""
RECORDS = ("history", "design", "decisions", "preferences")  # a component's folders of records


def is_text(path, prefix):
    """Whether a component's file is one of its records or its prose, which run nothing."""
    return path.endswith(".md") or path[len(prefix) + 1:].split("/")[0] in RECORDS


def commons_links(root, prefix):
    """A component's tracked links whose target is commons' folder or a path in it."""
    found = []
    for entry in importlock.git(root, "ls-files", "-s", "-z", "--", prefix)[1].split("\0"):
        if entry.startswith("120000 "):
            meta, path = entry.split("\t", 1)
            target = importlock.git(root, "cat-file", "blob", meta.split()[1])[1]
            target = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
            if "/%s/" % COMMONS in "/%s/" % target:
                found.append(path)
    return found


def commons_reads(root):
    """What reads commons, as {component: [the file that names its folder, the link that leads
    into it, or the bundle row]}."""
    found = {}
    for name, prefix, _folder in importlock.components(root):
        if prefix == COMMONS:
            continue
        beside = posixpath.dirname(prefix) == posixpath.dirname(COMMONS)
        named = NAMED + "|" + BESIDE if beside else NAMED
        code, out = importlock.git(root, "grep", "-l", "-z", "-E", "-e", named, "--", prefix,
                                   check=False)
        if code not in (0, 1):
            raise RuntimeError("git grep under %s: exit %d" % (prefix, code))
        reads = [p for p in out.split("\0") + commons_links(root, prefix)
                 if p and not is_text(p, prefix)]
        reads += ["bundles.tsv: " + row[1] for row in importlock.rows(root / "bundles.tsv")
                  if row[0] == name and (row[2] + "/").startswith(COMMONS + "/")]
        if reads:
            found[name] = reads
    return found


def unled(root):
    """Each of commons_reads whose component depends.tsv leads to commons by no edge."""
    table = importlock.read_depends(root)

    def leads(name):
        return any(dep == "commons" or leads(dep) for dep in table[name])
    return {name: reads for name, reads in commons_reads(root).items() if not leads(name)}


class RealTableTest(unittest.TestCase):
    """This repo's own depends.tsv: one row per component, no unknown name, no cycle."""

    def test_the_table_holds_to_components_tsv(self):
        table = importlock.read_depends(ROOT)
        names = [c[0] for c in importlock.components(ROOT)]
        self.assertEqual(list(table), names)

    def test_the_first_content(self):
        table = importlock.read_depends(ROOT)
        self.assertEqual(table["commons"], ())
        self.assertEqual(table["runner"], ("commons",))
        self.assertEqual(table["session"], ("commons", "runner"))
        self.assertEqual(table["relay"], ("commons", "runner"))
        self.assertEqual(table["harness"], ("commons",))
        self.assertEqual(table["agents"], ("commons",))
        for name in ("decisions", "spec", "consult", "observer", "respeak"):
            self.assertEqual(table[name], (), name)
        self.assertEqual(table["site"], ("commons", "respeak"))

    def test_what_reads_commons_leads_to_it(self):
        """A component whose tracked files name commons' folder, by `packages/commons` or by
        `../commons` from beside it, whose tracked links lead into it, or that bundles.tsv gives a
        source in it, leads to commons in depends.tsv, by its own row or through another's.

        It reads text and runs nothing, so it cannot see: a path found at run time (the site's
        Makefile takes commons' prefix from components.tsv by the component's name), built from
        variables or over several lines, given by an environment variable or found by a search
        upward; another spelling of the folder, in a file or in bundles.tsv (another case, a doubled
        slash, a `.` or a step back inside the path, one call for each name, commons' name alone
        after a variable); a link to a folder above commons, or to a link of another component that
        leads there; a module imported from a sys.path the caller set; a test that reads the whole
        repository; what an installed `agentik` runs; an untracked file; and a component's records
        and .md files, which it leaves out. A run of the component's tests in a tree with no
        packages/ folder shows such a read where a test reaches it. It holds only edges to
        commons: a read of any other component is not looked for."""
        self.assertEqual(unled(ROOT), {})

    def test_the_scan_finds_the_reads_there_are(self):
        reads = commons_reads(ROOT)
        for name, read in (("runner", "packages/agentik_runner/agentik_runner/land.py"),
                           ("session", "plugins/session/tests/test_s2_bash_hook.py"),
                           ("session", "bundles.tsv: agentik_core"),
                           ("harness", "plugins/harness/tests/test_k2_milestone_cli.py"),
                           ("harness", "bundles.tsv: agentik_core"),
                           ("site", "docs/scripts/test-makefile")):
            self.assertIn(read, reads.get(name, ()), name)


class CommonsReadsTest(unittest.TestCase):
    """The scan on a made-up repository: a depends on commons, b on a, c and d on nothing; a and
    d are beside commons."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "components.tsv").write_text(
            COMPONENTS + "commons\tpackages/commons\tsrc-commons\nd\tpackages/d\tsrc-d\n")
        (self.root / "depends.tsv").write_text("a\tcommons\nb\ta\nc\ncommons\nd\n")
        (self.root / "bundles.tsv").write_text("# plugin\tmember\tsource\n")
        subprocess.run(["git", "init", "-q", str(self.root)], check=True,
                       env=importlock.git_env())

    def tearDown(self):
        self._tmp.cleanup()

    def put(self, path, text):
        full = self.root / path
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(text)
        importlock.git(self.root, "add", path)

    def link(self, path, target):
        full = self.root / path
        full.parent.mkdir(parents=True, exist_ok=True)
        full.symlink_to(target)
        importlock.git(self.root, "add", path)

    def test_each_way_a_file_names_commons_is_found(self):
        for text in ("sh ../../packages/commons/scripts/sync\n", "X = 'packages/commons'\n",
                     'X = TOP / "packages" / "commons" / "lib"\n',
                     "X = join(TOP, 'packages', 'commons')\n",
                     'X = join(dirname(HERE), "commons", "lib")\n'):
            self.put("plugins/c/x", text)
            self.assertEqual(unled(self.root), {"c": ["plugins/c/x"]}, text)

    def test_a_path_from_beside_commons_is_found(self):
        for text in ("\tsh ../commons/scripts/sync --check .\n", "X = '../commons/lib'\n",
                     "cd ../commons\n", 'X = join(HERE, "..", "commons")\n'):
            self.put("packages/d/x", text)
            self.assertEqual(unled(self.root), {"d": ["packages/d/x"]}, text)
        self.put("packages/d/x", "../commons-x/lib ../a/lib x../commonsense\n")
        self.put("plugins/c/x", "../commons/lib\n")  # plugins/commons, which is not commons
        self.assertEqual(commons_reads(self.root), {})

    def test_a_tracked_link_into_commons_is_found(self):
        self.link("plugins/c/plugin/lib/core", "../../../../packages/commons/lib")
        self.link("packages/d/whole", "../commons")
        self.link("packages/a/core", "../commons/lib")
        self.assertEqual(unled(self.root), {"c": ["plugins/c/plugin/lib/core"],
                                            "d": ["packages/d/whole"]})
        self.assertEqual(commons_reads(self.root)["a"], ["packages/a/core"])

    def test_a_link_elsewhere_or_in_a_record_is_no_read(self):
        self.link("plugins/c/x", "../../packages/commons-x/lib")
        self.link("plugins/c/y", "../commons/lib")
        self.link("plugins/c/history/z", "../../../packages/commons/lib")
        self.assertEqual(commons_reads(self.root), {})

    def test_another_name_is_no_read(self):
        self.put("plugins/c/x", "agentik-commons' copy; packages/commons-x; packages/a\n")
        self.assertEqual(commons_reads(self.root), {})

    def test_a_bundle_source_in_commons_is_a_read(self):
        (self.root / "bundles.tsv").write_text("c\tm\tpackages/commons/lib/m\n"
                                               "b\ta\tpackages/a/a\n")
        self.assertEqual(unled(self.root), {"c": ["bundles.tsv: m"]})

    def test_an_edge_through_another_component_leads(self):
        for path in ("packages/a/x", "plugins/b/x"):
            self.put(path, "packages/commons\n")
        self.assertEqual(sorted(commons_reads(self.root)), ["a", "b"])
        self.assertEqual(unled(self.root), {})

    def test_records_and_prose_are_left_out(self):
        for path in ("README.md", "history/x", "design/x", "decisions/log.jsonl"):
            self.put("plugins/c/" + path, "packages/commons\n")
        self.assertEqual(commons_reads(self.root), {})
        self.put("plugins/c/plugin/design/x", "packages/commons\n")
        self.assertEqual(sorted(unled(self.root)), ["c"])


class TableFaultTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "components.tsv").write_text(COMPONENTS)

    def tearDown(self):
        self._tmp.cleanup()

    def table(self, text):
        (self.root / "depends.tsv").write_text("# name\tdepends on\n" + text)
        return importlock.read_depends(self.root)

    def assertFault(self, text, word):
        with self.assertRaises(ValueError) as cm:
            self.table(text)
        self.assertIn(word, str(cm.exception))

    def test_a_sound_table(self):
        self.assertEqual(self.table("a\nb\ta\nc\ta,b\n"),
                         {"a": (), "b": ("a",), "c": ("a", "b")})

    def test_rows_are_given_in_components_order(self):
        self.assertEqual(list(self.table("c\tb\nb\ta\na\t\n")), ["a", "b", "c"])

    def test_an_unknown_name_is_red(self):
        self.assertFault("a\nb\ta\nc\tzz\n", "zz")
        self.assertFault("a\nb\nc\nzz\ta\n", "zz")

    def test_a_cycle_is_red(self):
        self.assertFault("a\tc\nb\ta\nc\tb\n", "cycle")
        self.assertFault("a\ta\nb\nc\n", "cycle")

    def test_a_missing_row_is_red(self):
        self.assertFault("a\nb\ta\n", "c")

    def test_a_name_twice_is_red(self):
        self.assertFault("a\nb\ta\nc\nb\n", "twice")

    def test_a_missing_table_is_red(self):
        with self.assertRaises(ValueError):
            importlock.read_depends(self.root)


if __name__ == "__main__":
    unittest.main()
