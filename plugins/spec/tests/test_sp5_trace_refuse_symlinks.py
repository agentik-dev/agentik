"""sp5: `trace` and `trace --lint` refuse a symbolic link under a folder they read, by name,
never following it and never passing over it in silence; a store reached through a linked
path still traces; a trace whose folders exist and hold no scenario fails. The fixture is
test_sb2_trace's temp repo of the made-up print daemon `spoold`."""

import os
import shutil

from tests.test_sb2_trace import DUMPS, OUTPUT, Base, opened

LINK = "is a symbolic link"
EMPTY = "no scenario was read"
# A feature whose one scenario carries a tag `trace --lint` refuses, so that a read of it shows.
FAULT = """Feature: Faults

  @spec-x
  Scenario: A malformed citation
    Then nothing
"""


class Away(Base):
    """The fixture with a faulty feature outside the repo, and the refusal's assertion."""

    def setUp(self):
        super().setUp()
        self.fixture()
        opened(self.repo, 2)
        self.away = os.path.join(self.tmp, "elsewhere")
        os.makedirs(self.away)
        with open(os.path.join(self.away, "away.feature"), "w", encoding="utf-8") as handle:
            handle.write(FAULT)

    def moved(self):
        """The repo's features folder moved outside the repo, with the faulty feature added;
        its new path."""
        moved = os.path.join(self.tmp, "outside", "features")
        os.makedirs(os.path.dirname(moved))
        shutil.move(os.path.join(self.repo, "features"), moved)
        shutil.copy(os.path.join(self.away, "away.feature"), moved)
        return moved

    def link(self, target, rel):
        os.makedirs(os.path.dirname(os.path.join(self.repo, rel)), exist_ok=True)
        os.symlink(target, os.path.join(self.repo, rel))

    def assertRefused(self, rel, *argv):
        """Each form of `trace` exits non-zero with a line naming `rel` as a link, and reads
        nothing through it."""
        for form in (("trace",) + argv, ("trace", "--lint") + argv,
                     ("trace", "--lint", "features") + argv):
            with self.subTest(form=form):
                code, out, err = self.run_cli(*form)
                self.assertNotEqual(code, 0, out + err)
                said = [line for line in (out + err).splitlines() if LINK in line]
                self.assertTrue(said, out + err)
                self.assertTrue(all(line.startswith(rel + ":") for line in said), said)
                self.assertNotIn("malformed", out + err)
                self.assertNotIn("away.feature:4", out + err)

class Linked(Away):
    """R1: a linked `.feature` file, or a linked folder, under a folder that is read."""

    def test_r1_a_link_inside_the_folder_to_a_file_there(self):
        self.link("dumps.feature", "features/alias.feature")
        self.assertRefused("features/alias.feature")

    def test_r1_a_link_to_a_file_outside(self):
        self.link(os.path.join(self.away, "away.feature"), "features/away.feature")
        self.assertRefused("features/away.feature")

    def test_r1_a_linked_folder_holding_a_feature(self):
        self.link(self.away, "features/mirror")
        self.assertRefused("features/mirror")

    def test_r1_a_dangling_link(self):
        self.link(os.path.join(self.away, "gone.feature"), "features/gone.feature")
        self.assertRefused("features/gone.feature")

    def test_r1_a_link_under_a_second_folder(self):
        self.front("features: features, holdouts")
        self.write("holdouts/held.feature", DUMPS)
        self.link(os.path.join("..", "features", "dumps.feature"), "holdouts/twin.feature")
        for form in (("trace",), ("trace", "--lint"), ("trace", "--lint", "holdouts")):
            with self.subTest(form=form):
                code, out, err = self.run_cli(*form)
                self.assertNotEqual(code, 0, out + err)
                self.assertIn("holdouts/twin.feature:1: ", out + err)
                self.assertIn(LINK, out + err)

    def test_r1_a_link_of_another_name_is_not_read_and_not_refused(self):
        self.link(os.path.join(self.away, "away.feature"), "features/notes.txt")
        self.assertEqual(self.run_cli("trace"), (0, OUTPUT, ""))

    def test_r1_a_file_link_in_a_real_subfolder(self):
        """F1: the walk refuses a `.feature` link below a real subfolder, not only at the top."""
        self.link(os.path.join(self.away, "away.feature"), "features/sub/away.feature")
        self.assertRefused("features/sub/away.feature")

    def test_r1_a_folder_link_in_a_real_subfolder(self):
        self.link(self.away, "features/sub/mirror")
        self.assertRefused("features/sub/mirror")

    def test_r1_a_hard_link_is_read_once_by_trace(self):
        """F2: the examining walk reads a hard-linked pair of files once, as the old walk did."""
        os.link(os.path.join(self.repo, "features", "dumps.feature"),
                os.path.join(self.repo, "features", "twin.feature"))
        self.assertEqual(self.run_cli("trace"), (0, OUTPUT, ""))
        self.assertEqual(self.run_cli("trace", "--lint")[:2], (0, ""))


class LinkedRoot(Base):
    """R2: a store whose checkout is reached through a linked path still traces."""

    def test_r2_a_repo_through_a_linked_path(self):
        self.fixture()
        opened(self.repo, 2)
        mirror = os.path.join(self.tmp, "mirror")
        os.symlink(self.tmp, mirror)
        through = os.path.join(mirror, "spoold")
        self.assertEqual(self.run_cli("trace", "--repo", through), (0, OUTPUT, ""))
        code, out, err = self.run_cli("trace", "--lint", "--repo", through)
        self.assertEqual((code, out), (0, ""), err)
        self.assertNotIn(LINK, err)
        code, out, err = self.run_cli("trace", "--lint", os.path.join(through, "features"))
        self.assertEqual((code, out), (0, ""), err)
        os.chdir(through)
        self.assertEqual(self.run_cli("trace"), (0, OUTPUT, ""))

    def test_r2_lint_from_inside_a_repo_through_a_linked_path(self):
        """The folders above the one read are examined from the store's top down, so the
        link above that top is never refused."""
        self.fixture()
        opened(self.repo, 2)
        mirror = os.path.join(self.tmp, "mirror")
        os.symlink(self.tmp, mirror)
        through = os.path.join(mirror, "spoold")
        os.chdir(through)
        for form in (("trace", "--lint"), ("trace", "--lint", "features"),
                     ("trace", "--lint", os.path.join(through, "features")),
                     ("trace", "--repo", through, "--lint", os.path.join(through, "features"))):
            with self.subTest(form=form):
                code, out, err = self.run_cli(*form)
                self.assertEqual((code, out), (0, ""), err)
                self.assertNotIn(LINK, err)


class LinkedAbove(Away):
    """N1 and O1 (update 22 Q3): a features folder that is itself a link, a `features:` path
    through a linked folder, and a linked folder named as `--lint`'s PATH are refused by
    name, never followed."""

    def assertNamed(self, rel, *forms):
        for form in forms:
            with self.subTest(form=form):
                code, out, err = self.run_cli(*form)
                self.assertNotEqual(code, 0, out + err)
                said = [line for line in (out + err).splitlines() if LINK in line]
                self.assertTrue(said, out + err)
                self.assertTrue(all(line.startswith(rel + ":1: ") for line in said), said)
                self.assertNotIn("away.feature:4", out + err)
                self.assertNotIn("dumps.feature", out + err)

    def test_n1_a_features_folder_that_is_a_link(self):
        os.symlink(self.moved(), os.path.join(self.repo, "features"))
        self.assertRefused("features")

    def test_n1_a_features_folder_that_is_a_dangling_link(self):
        shutil.rmtree(os.path.join(self.repo, "features"))
        os.symlink(os.path.join(self.tmp, "gone"), os.path.join(self.repo, "features"))
        self.assertRefused("features")

    def test_n1_a_features_key_through_a_linked_folder(self):
        os.symlink(os.path.dirname(self.moved()), os.path.join(self.repo, "sub"))
        self.front("features: sub/features")
        self.assertNamed("sub", ("trace",), ("trace", "--lint"),
                         ("trace", "--lint", "sub/features"),
                         ("trace", "--lint", os.path.join(self.repo, "sub", "features")))

    def test_o1_lint_names_a_linked_folder_below_features(self):
        self.link(self.away, "features/mirror")
        self.assertNamed("features/mirror", ("trace", "--lint", "features/mirror"),
                         ("trace", "--lint", os.path.join(self.repo, "features", "mirror")),
                         ("trace", "--lint", "features/mirror/"))


class LinkedAboveBySpelling(Away):
    """Review 3's F1: the repo root is found on `--lint`'s PATH by identity, not by spelling,
    so a linked features folder named through another spelling of the root (a different
    letter case on a case-insensitive volume; the `/System/Volumes/Data` firmlink) is refused
    by name and never read."""

    def spelled(self, path):
        """Skip unless `path` exists and is the repo's own folder by `os.stat` identity."""
        if not os.path.exists(path) or not os.path.samefile(path, self.repo):
            self.skipTest("this volume does not reach the repo as %s" % path)

    def assertRefusedAt(self, root):
        os.symlink(self.moved(), os.path.join(self.repo, "features"))
        code, out, err = self.run_cli("trace", "--lint", os.path.join(root, "features"))
        self.assertNotEqual(code, 0, out + err)
        self.assertTrue([line for line in (out + err).splitlines() if LINK in line], out + err)
        self.assertNotIn("dumps.feature", out + err)
        self.assertNotIn("away.feature:4", out + err)

    def test_f1_the_root_in_another_letter_case(self):
        parent, name = os.path.split(self.repo)
        root = os.path.join(parent, name.swapcase())
        self.spelled(root)
        self.assertRefusedAt(root)

    def test_f1_the_root_through_the_data_firmlink(self):
        root = "/System/Volumes/Data" + self.repo
        self.spelled(root)
        self.assertRefusedAt(root)


class NoScenario(Base):
    """R3: folders that exist and hold no scenario fail; no folder at all keeps today's 0."""

    def assertEmpty(self, *forms):
        for form in forms:
            with self.subTest(form=form):
                code, out, err = self.run_cli(*form)
                self.assertNotEqual(code, 0, out + err)
                self.assertIn(EMPTY, out + err)

    def test_r3_an_empty_features_folder(self):
        self.fixture(features=False)
        opened(self.repo, 2)
        os.makedirs(os.path.join(self.repo, "features"))
        self.assertEmpty(("trace",), ("trace", "--lint"), ("trace", "--lint", "features"),
                         ("trace", "--milestone", "2"))

    def test_r3_a_feature_of_no_scenario(self):
        self.fixture(features=False)
        opened(self.repo, 2)
        self.write("features/bare.feature", "Feature: Nothing yet\n")
        self.assertEmpty(("trace",), ("trace", "--lint"), ("trace", "--lint", "features"))

    def test_r3_two_folders_of_no_scenario(self):
        self.fixture(features=False)
        opened(self.repo, 2)
        self.front("features: features, holdouts")
        os.makedirs(os.path.join(self.repo, "features"))
        os.makedirs(os.path.join(self.repo, "holdouts"))
        self.assertEmpty(("trace",), ("trace", "--lint"))

    def test_r3_no_features_folder_keeps_todays_answer(self):
        self.fixture(features=False)
        opened(self.repo, 2)
        self.assertEqual(self.run_cli("trace", "--lint")[:2], (0, ""))
        self.assertEqual(self.run_cli("trace")[0], 0)

    def test_r3_one_scenario_is_enough(self):
        self.fixture(features=False)
        opened(self.repo, 2)
        self.write("features/dumps.feature", DUMPS)
        code, out, err = self.run_cli("trace", "--lint")
        self.assertEqual(code, 0, out + err)
        self.assertNotIn(EMPTY, out + err)
