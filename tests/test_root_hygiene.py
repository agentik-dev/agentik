"""Tests of scripts/root-hygiene: the root's scan covers the root's paths and the repo's own
commits, whole, against a tiny repo with imported components in a temporary folder."""

import json
import subprocess
import unittest

from test_import import ENV, PY, ROOT, Base, commit, git

ROOT_HYGIENE = ROOT / "scripts" / "root-hygiene"
COMMONS = ROOT / "packages" / "commons" / "scripts" / "hygiene"
TERM = "zorblax"   # a made-up private term
SIB = "frobnitz"   # a made-up private term of the sibling group


class RootHygieneBase(Base):
    def setUp(self):
        super().setUp()
        private = self.tmp / "private.tsv"
        private.write_text("person\t%s\nsibling\t%s\n" % (TERM, SIB))
        self.env = dict(ENV, AGENTIK_HYGIENE_PRIVATE=str(private))
        # an imported commit with a hit: scanned in its source, never again here
        self.leak = commit(self.one, {"leak.txt": "ask %s\n" % TERM}, "a source's own hit")
        # a source that declares its records out: its root allow file comes in by the merge
        commit(self.two, {".hygiene-allow": "records: out\n"}, "two declares")
        self.assertEqual(self.imp().returncode, 0)
        self.base = self.head()

    def head(self):
        return git(self.mono, "rev-parse", "HEAD")

    def run_hygiene(self, *args):
        return subprocess.run([PY, str(ROOT_HYGIENE), *args], cwd=str(self.mono), env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def last(self, out):
        return out.stdout.strip().splitlines()[-1]


class RangeTest(RootHygieneBase):
    def own(self, rng):
        locks = [row.split("\t")[2] for row in (self.mono / "import.lock").read_text().splitlines()
                 if not row.startswith("#")]
        return git(self.mono, "rev-list", rng, "--not", *locks).split()

    def test_an_imported_commit_with_a_hit_is_not_scanned(self):
        raw = subprocess.run([PY, str(COMMONS), "--require-private", "--commits", "HEAD"],
                             cwd=str(self.mono), env=self.env, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        self.assertEqual(raw.returncode, 1, raw.stdout + raw.stderr)
        out = self.run_hygiene("--require-private", "--range", "HEAD")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        own = self.own("HEAD")
        self.assertNotIn(self.leak, own)
        self.assertEqual(self.last(out), "commits: %d scanned, 0 with a hit" % len(own))
        self.assertNotIn(self.leak[:12], out.stdout)

    def test_an_own_commit_with_a_hit_in_a_root_file_is_red(self):
        commit(self.mono, {"notes.md": "fine\n"}, "a clean note")
        sha = commit(self.mono, {"notes.md": "ask %s\n" % TERM}, "a root file's hit")
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(self.last(out), "commits: 2 scanned, 1 with a hit: %s" % sha[:12])
        self.assertIn("%s  notes.md  person  1" % sha[:12], out.stdout)

    def test_an_own_commit_message_with_a_hit_is_red(self):
        sha = commit(self.mono, {"notes.md": "fine\n"}, "ask %s" % TERM)
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(self.last(out), "commits: 1 scanned, 1 with a hit: %s" % sha[:12])

    def test_a_hit_under_a_components_prefix_is_red_under_its_own_allowlist(self):
        """An own commit's path under a component is scanned by commons from that component's
        folder, under that component's allowlist at the range's tip, never the root's."""
        sha = commit(self.mono, {"plugins/one/more.txt": "ask %s\n" % TERM}, "a component's file")
        commit(self.mono, {"plugins/one/more.txt": "fine\n"}, "the term removed")
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(self.last(out), "commits: 2 scanned, 1 with a hit: %s" % sha[:12])
        self.assertIn("%s  plugins/one/more.txt  person  1" % sha[:12], out.stdout)
        commit(self.mono, {".hygiene-allow": "plugins/one/more.txt: person\n"}, "the root allows")
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        commit(self.mono, {"plugins/one/.hygiene-allow": "more.txt: person\n"}, "one allows")
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(self.last(out), "commits: 4 scanned, 0 with a hit")

    def test_a_component_commits_message_counts_once(self):
        sha = commit(self.mono, {"plugins/one/more.txt": "fine\n"}, "ask %s" % TERM)
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(out.stdout.count("(commit message)"), 1, out.stdout)
        self.assertEqual(self.last(out), "commits: 1 scanned, 1 with a hit: %s" % sha[:12])

    def merge(self, extra, message="merge side"):
        """An own merge of a side branch, whose resolution writes extra (path: text)."""
        git(self.mono, "checkout", "-q", "-b", "side")
        commit(self.mono, {"side.md": "side\n"}, "side work")
        git(self.mono, "checkout", "-q", "main")
        commit(self.mono, {"main.md": "main\n"}, "main work")
        git(self.mono, "merge", "-q", "--no-ff", "--no-commit", "side")
        commit(self.mono, extra, message)
        return self.head()

    def test_a_merge_resolutions_own_hit_is_red(self):
        """A hit written while resolving an own merge is red, though a later commit removes it."""
        sha = self.merge({"main.md": "main\nask %s\n" % TERM,
                          "plugins/one/more.txt": "ask %s\n" % TERM})
        commit(self.mono, {"main.md": "main\n", "plugins/one/more.txt": "fine\n"},
               "the terms removed")
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(self.last(out), "commits: 4 scanned, 1 with a hit: %s" % sha[:12])
        self.assertIn("%s  main.md  person  1" % sha[:12], out.stdout)
        self.assertIn("%s  plugins/one/more.txt  person  1" % sha[:12], out.stdout)
        self.assertEqual(self.run_hygiene("--require-private").returncode, 0)

    def test_a_merge_that_brings_its_parents_lines_alone_is_clean(self):
        git(self.mono, "checkout", "-q", "-b", "side")
        side = commit(self.mono, {"side.md": "ask %s\n" % TERM}, "a side hit")
        git(self.mono, "checkout", "-q", "main")
        commit(self.mono, {"main.md": "main\n"}, "main work")
        git(self.mono, "merge", "-q", "--no-ff", "-m", "merge side", "side")
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(self.last(out), "commits: 3 scanned, 1 with a hit: %s" % side[:12])

    def test_a_components_name_is_allowed_at_the_root_by_rule(self):
        """A sibling hit in a root file that is a name of components.tsv needs no allow row; any
        other sibling hit stays red."""
        table = (self.mono / "components.tsv").read_text()
        commit(self.mono, {"components.tsv": table + "respeak\tplugins/respeak\tsrc-respeak\n",
                           "notes.md": "the Respeak component\n"}, "a third component")
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(self.run_hygiene("--require-private").returncode, 0)
        sha = commit(self.mono, {"notes.md": "the respeak component, not %s\n" % SIB},
                     "a sibling word that names no component")
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(self.last(out), "commits: 2 scanned, 1 with a hit: %s" % sha[:12])
        self.assertIn("%s  notes.md  sibling  1" % sha[:12], out.stdout)
        out = self.run_hygiene("--require-private")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("notes.md  sibling  1", out.stdout)

    def test_the_tips_root_allowlist_excuses_a_root_hit(self):
        commit(self.mono, {"notes.md": "ask %s\n" % TERM}, "a root file's hit")
        commit(self.mono, {".hygiene-allow": "# the note names the made-up term\nnotes.md: person\n"},
               "allow the note")
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(self.last(out), "commits: 2 scanned, 0 with a hit")


class FailClosedTest(RootHygieneBase):
    """hq R4d: the component-name rule drops a sibling row only where its own read of the file
    finds the hit and every word of it is a component's name; a read that finds no match, or
    reads another file than the scan did, keeps the row (review 2's F1, its reproductions)."""

    def add_rm(self, name, data):
        """The tree scan with name present, then the range scan of its add and its removal."""
        (self.mono / name).write_bytes(data)
        tree = self.run_hygiene("--require-private")
        git(self.mono, "--literal-pathspecs", "add", "--", name)
        git(self.mono, "commit", "-q", "-m", "add")
        sha = self.head()
        git(self.mono, "--literal-pathspecs", "rm", "-q", "--", name)
        git(self.mono, "commit", "-q", "-m", "gone")
        return tree, self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base), sha

    def assert_red(self, out, row):
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn(row, out.stdout)

    def test_a_plain_name_is_red(self):
        tree, rng, sha = self.add_rm("plain.md", ("the %s tool\n" % SIB).encode())
        self.assert_red(tree, "plain.md  sibling  1")
        self.assert_red(rng, "%s  plain.md  sibling  1" % sha[:12])

    def test_a_name_with_pathspec_magic_is_red(self):
        tree, rng, sha = self.add_rm(":(top)notes.md", ("the %s tool\n" % SIB).encode())
        self.assert_red(tree, ":(top)notes.md  sibling  1")
        self.assert_red(rng, "%s  :(top)notes.md  sibling  1" % sha[:12])

    def test_a_utf16_file_with_a_byte_order_mark_is_red(self):
        """No NUL in its first 8 KB, so git diffs it as text and a UTF-8 read sees no word."""
        data = ("中" * 4200 + "\nthe %s tool\n" % SIB).encode("utf-16")
        tree, rng, sha = self.add_rm("wide.txt", data)
        self.assert_red(tree, "wide.txt  sibling  1")
        # in a range the row is the scanner's to give (its added lines are read as UTF-8): the
        # wrapper keeps every sibling row the scanner gives on the commit
        out = subprocess.run([PY, str(COMMONS), "--json", "--require-private", "--repo",
                              str(self.mono), "--commits", sha + "^!"], env=self.env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for r in json.loads(out.stdout)["files"]:
            if r["group"] == "sibling":
                self.assert_red(rng, "%s  %s  sibling  %d" % (sha[:12], r["path"], r["lines"]))

    def test_a_utf16_file_with_a_name_alone_is_dropped(self):
        """The rule decodes a UTF-16 file as the scanner does: a component's name passes."""
        table = (self.mono / "components.tsv").read_text()
        commit(self.mono, {"components.tsv": table + "respeak\tplugins/respeak\tsrc-respeak\n"},
               "a third component")
        data = ("中" * 4200 + "\nthe respeak component\n").encode("utf-16")
        tree, rng, sha = self.add_rm("wide.txt", data)
        self.assertNotIn("sibling", tree.stdout)
        self.assertNotIn("sibling", rng.stdout)

    def test_a_root_path_that_is_not_utf8_is_red_with_its_row(self):
        """A commit's path holding a byte that is not UTF-8 (made in the index alone: some file
        systems refuse the name) keeps its row, printed with git's bytes, and exits 1, not 2."""
        name = b"caf\xe9 notes.md"
        oid = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=str(self.mono),
                             input=("the %s tool\n" % SIB).encode(), stdout=subprocess.PIPE,
                             check=True).stdout.decode().strip()
        subprocess.run([b"git", b"update-index", b"--add", b"--cacheinfo",
                        b"100644," + oid.encode() + b"," + name], cwd=str(self.mono), check=True)
        git(self.mono, "commit", "-q", "-m", "a name that is not UTF-8")
        sha = self.head()
        subprocess.run([b"git", b"rm", b"-q", b"--cached", b"--", name], cwd=str(self.mono),
                       check=True)
        git(self.mono, "commit", "-q", "-m", "gone")
        out = subprocess.run([PY, str(ROOT_HYGIENE), "--require-private", "--range",
                              "%s..HEAD" % self.base], cwd=str(self.mono), env=self.env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn(sha[:12].encode() + b"  " + name + b"  sibling  1", out.stdout)


class SharedHistoryTest(RootHygieneBase):
    def test_a_source_sharing_anothers_history_is_read_at_its_own_prefix(self):
        """A source cloned from another: its import merge's parent is the other's locked commit
        too, and the merge brings that source's files alone (hq R4: not scanned again)."""
        subprocess.run(["git", "clone", "-q", str(self.one), str(self.tmp / "src-three")],
                       check=True)
        table = (self.mono / "components.tsv").read_text()
        commit(self.mono, {"components.tsv": table + "three\tplugins/three\tsrc-three\n"},
               "a third component, sharing one's history")
        self.assertEqual(self.imp().returncode, 0)
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertNotIn("plugins/three/leak.txt", out.stdout)


class TreeTest(RootHygieneBase):
    def test_root_paths_alone(self):
        out = self.run_hygiene()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        (self.mono / "plugins" / "one" / "more.txt").write_text("ask %s\n" % TERM)
        self.assertEqual(self.run_hygiene().returncode, 0)
        (self.mono / "notes.md").write_text("ask %s\n" % TERM)
        out = self.run_hygiene()
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("notes.md  person  1", out.stdout)
        self.assertNotIn("plugins/one", out.stdout)
        (self.mono / ".hygiene-allow").write_text("notes.md: person\n")
        self.assertEqual(self.run_hygiene().returncode, 0)

    def test_a_components_name_in_a_path_is_allowed_by_rule(self):
        table = (self.mono / "components.tsv").read_text()
        (self.mono / "components.tsv").write_text(table + "respeak\tplugins/respeak\tsrc\n")
        (self.mono / "respeak.md").write_text("respeak\n")
        out = self.run_hygiene("--require-private")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        (self.mono / "respeak.md").write_text("respeak %s\n" % SIB)
        self.assertEqual(self.run_hygiene("--require-private").returncode, 1)


if __name__ == "__main__":
    unittest.main()
