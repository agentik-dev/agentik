"""Tests of scripts/root-hygiene: the root's scan covers the root's paths and the repo's own
commits, whole, against a tiny repo with imported components in a temporary folder."""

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
