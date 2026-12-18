"""sp5 R5: `milestone accept`, and `milestone open` where it reads the tests, refuse a
symbolic link under a folder they read, by name, by the examination `trace` uses; an
acceptance whose folders exist and hold no scenario is refused. The fixture is
test_sb2_milestone_accept's fixture D, the made-up print daemon `spoold`."""

import os
import shutil

from tests.sb2_fixture import snapshot
from tests.test_sb2_milestone_accept import Base

LINK = "The path is a symbolic link"
EMPTY = "no scenario was read under features"
# A feature tagged for milestone 2 whose one scenario fails a lint, so that a read of it shows.
AWAY = """@milestone-2
Feature: Faults

  @spec-x
  Scenario: A malformed citation
    Then nothing
"""


class Away(Base):
    """The refusal's assertion over each form, each on a fresh fixture `fresh` builds."""

    def assertRefused(self, target, rel):
        """Each form, on a fresh fixture: `milestone accept` refuses with one reason naming
        `rel` as a link, writing nothing; the view and `--title` exit non-zero naming it,
        writing nothing."""
        for flag in ("--no-results", "--results"):
            with self.subTest(flag=flag):
                self.fresh(target, rel)
                said = self.reasons(*((flag,) if flag == "--no-results"
                                      else (flag, self.report())))
                self.assertEqual([line for line in said if LINK in line],
                                 ["%s:1: %s; the milestone refuses a link and does not "
                                  "follow it." % (rel, LINK)], said)
                self.assertFalse([line for line in said if "away.feature:" in line
                                  and LINK not in line], said)
        for argv in (("milestone", "open", "2"), ("milestone", "open", "3", "--title", "T")):
            with self.subTest(argv=argv):
                self.fresh(target, rel)
                said = self.refused(*argv)
                self.assertIn(rel + ":1: " + LINK, said)


class Linked(Away):
    """A linked `.feature` file, or a linked folder, under the features folder, committed."""

    def fresh(self, target, rel):
        """Fixture D in a fresh temp folder, with `rel` linked to `target` and committed;
        `target` names `{away}` for a folder outside the repo holding `away.feature`."""
        self.build_d()
        away = os.path.join(self.tmp, "elsewhere")
        os.makedirs(away)
        with open(os.path.join(away, "away.feature"), "w", encoding="utf-8") as handle:
            handle.write(AWAY)
        os.symlink(target.format(away=away), os.path.join(self.repo, rel))
        self.committed()

    def test_r5_a_link_to_a_file_outside(self):
        self.assertRefused(os.path.join("{away}", "away.feature"), "features/away.feature")

    def test_r5_a_linked_folder_holding_a_feature(self):
        self.assertRefused("{away}", "features/mirror")

    def test_r5_a_link_inside_the_folder_to_a_file_there(self):
        self.assertRefused("diag.feature", "features/alias.feature")

    def test_r5_no_link_still_accepts(self):
        self.build_d()
        before = snapshot(self.tmp)
        self.assertEqual(self.accepted("--no-results")["milestone"], 2)
        self.assertNotEqual(snapshot(self.tmp), before)



class LinkedAbove(Away):
    """N1 (update 22 Q3): a features folder that is itself a link, and a `features:` path
    through a linked folder, are refused by name, never followed."""

    def fresh(self, target, rel):
        """Fixture D in a fresh temp folder, its features folder moved outside the repo with
        the faulty feature added; `rel` (`features`, or `sub` with the key `features:
        sub/features`) linked to the folder that holds it, and committed."""
        self.build_d()
        moved = os.path.join(self.tmp, "outside", "features")
        os.makedirs(os.path.dirname(moved))
        shutil.move(os.path.join(self.repo, "features"), moved)
        with open(os.path.join(moved, "away.feature"), "w", encoding="utf-8") as handle:
            handle.write(AWAY)
        if rel == "sub":
            self.edit("SPEC.md", "format: spec/1\n", "format: spec/1\nfeatures: sub/features\n",
                      commit=False)
        os.symlink(moved if rel == "features" else os.path.dirname(moved),
                   os.path.join(self.repo, rel))
        self.committed()

    def test_n1_a_features_folder_that_is_a_link(self):
        self.assertRefused(None, "features")

    def test_n1_a_features_key_through_a_linked_folder(self):
        self.assertRefused(None, "sub")


class NoScenario(Base):
    """A milestone whose folders exist and hold no scenario is refused by a line saying so."""

    def test_r5_a_feature_of_no_scenario(self):
        self.build_d()
        self.write("features/diag.feature", "@milestone-2\nFeature: Nothing yet\n")
        self.committed()
        said = self.reasons("--no-results")
        self.assertIn(EMPTY + "; a milestone that reads none is refused", said)

    def test_r5_an_empty_features_folder(self):
        self.build_d()
        os.remove(os.path.join(self.repo, "features", "diag.feature"))
        self.committed()
        os.makedirs(os.path.join(self.repo, "features"), exist_ok=True)
        said = self.reasons("--no-results")
        self.assertIn(EMPTY + "; a milestone that reads none is refused", said)

    def test_r5_the_view_of_no_scenario_is_not_refused(self):
        self.build_d()
        self.write("features/diag.feature", "Feature: Nothing yet\n")
        code, out, err = self.run_cli("milestone", "open", "2")
        self.assertEqual(code, 0, out + err)
