"""Wish-list row n610: the ready step of `gate land` and `gate train`, meeting a conflict on
plugin.json's version line, took main's line and stamped the next version above main's, below a
branch whose own version was higher (main 0.2.3, branch 0.3.2, landed 0.2.4). Where the branch's
version is above main's, the stamp is now given the branch's (`STAMP_VERSION`), so the landing
keeps it; otherwise the next above main's, as before. Each case is land3's made-up plugin `pear`
with the repo's own scripts/stamp and scripts/plugin-version-check, in a temp folder."""

import os
import shutil
import sys
from types import SimpleNamespace

import pytest

from claude_session import land, train
from test_land3_stamp import NICE_HEAD, pear_tests
from test_land4_ready import BRANCH, CHECK, MANIFEST, NICE, ROOT, Pear, ok

MAKEFILE = (CHECK + "STAMP_BASE ?= main\nstamp:\n\t@\"$$STAMP_PY\" \"$$STAMP_SCRIPT\" "
            "--base \"$(STAMP_BASE)\"$(if $(STAMP_VERSION), --version \"$(STAMP_VERSION)\")\n")
PVC = "scripts/plugin-version-check"


class Plum(Pear):
    """Pear whose Makefile passes STAMP_VERSION on, as the suite's repos do, with the repo's own
    plugin-version-check on main."""

    def __init__(self, tmp):
        super().__init__(tmp)
        (self.repo / "Makefile").write_text(MAKEFILE)
        dest = self.repo / PVC
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(str(ROOT / PVC), str(dest))
        os.chmod(str(dest), 0o755)
        self.git(self.repo, "add", "Makefile", PVC)
        self.git(self.repo, "commit", "-qm", "the version passed on, and the version check")


def behind(p, mine, theirs):
    """The branch at `mine`, main at `theirs`, each with a plugin change: plugin.json's version
    line conflicts."""
    sha = p.stamped(p.tree, mine, 4, {
        "plugin/lib/pear.py": "def pear():\n    return 2\n",
        "tests/test_pear.py": pear_tests(("test_a", "test_b", "test_c", "test_d"))},
        "| n4 | S4 | `pear.py` | the branch's | e | 2026-01-02, a builder |\n")
    p.stamped(p.repo, theirs, 5, {"tests/test_other.py": pear_tests(("test_x", "test_y")),
                                  "plugin/lib/other.py": "def other():\n    return 1\n"},
              "| n4 | S4 | `pear.py` | main's | e | 2026-01-02, a builder |\n")
    return sha


@pytest.mark.parametrize("mine, theirs, landed", [
    ("2.0.0-alpha.20", "2.0.0-alpha.8", "2.0.0-alpha.20"),    # the row: the branch's kept
    ("2.0.0-alpha.8", "2.0.0-alpha.9", "2.0.0-alpha.10"),     # below main's: as before
    ("2.0.0-alpha.8", "2.0.0-alpha.8", "2.0.0-alpha.9"),      # equal: as before
])
def test_n610_land_keeps_a_branch_version_above_mains(tmp_path, mine, theirs, landed):
    p = Plum(tmp_path)
    sha = behind(p, mine, theirs)
    rc, out, err = p.land(sha)
    new = p.git(p.repo, "rev-parse", "main^2")
    assert (rc, out) == (0, ok(sha, new, landed)), err
    assert '"version": "%s"' % landed in p.show("main", MANIFEST)
    assert "Status: version `v%s`" % landed in p.show("main", "README.md")
    assert "plugin-version-check: version %s, set at" % landed in err
    assert "`6` tests" in p.show("main", "README.md")


@pytest.mark.parametrize("mine, theirs, landed", [
    ("2.0.0-alpha.20", "2.0.0-alpha.8", "2.0.0-alpha.20"),
    ("2.0.0-alpha.8", "2.0.0-alpha.9", "2.0.0-alpha.10"),
])
def test_n610_train_car_keeps_a_branch_version_above_mains(tmp_path, monkeypatch, mine, theirs,
                                                          landed):
    p = Plum(tmp_path)
    sha = behind(p, mine, theirs)
    for name, value in p.env.items():
        if os.environ.get(name) != value:
            monkeypatch.setenv(name, value)
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "STAMP_VERSION"):
        monkeypatch.delenv(name, raising=False)
    car = SimpleNamespace(full=sha, branch=BRANCH, copy="", plugin="")
    train.ready_car(str(p.tree), car, p.main(), True)
    assert car.plugin == landed
    assert land.version_in(str(p.tree)) == landed
    assert p.git(p.tree, "status", "--porcelain") == ""


def test_n610_a_version_not_semver_shaped_is_no_floor(tmp_path):
    assert land.precedence("2.0.0-alpha.20") > land.precedence("2.0.0-alpha.8")
    assert land.precedence("1.0.0") > land.precedence("1.0.0-alpha.9")
    assert land.precedence("not a version") is None
    assert land.precedence("") is None


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
