"""s2-live-wiring-settle-landing, the owner's ruling on update 19, Part 1.2 (b): a kept check is
taken only where its record ran with GIT_NO_REPLACE_OBJECTS=1, GIT_GRAFT_FILE absent or /dev/null
and no GIT_REPLACE_REF_BASE; a record from before the rule (no GIT_NO_REPLACE_OBJECTS) only where,
live, the repository holds no `refs/replace/` ref, loose or packed, and no `info/grafts`. Any
other record: the job runs its own check, the reason in its output. Every repo, queue and runner
is under the test's temp roots, and every value is made up."""
import os

import pytest

from test_nw5_check_proof import box, digest, git, ok, ran_own, remake  # noqa: F401

NRO, GRAFTS, BASE = "GIT_NO_REPLACE_OBJECTS", "GIT_GRAFT_FILE", "GIT_REPLACE_REF_BASE"


def would(box):
    rc, out, err = box.land("--dry-run")
    assert rc == 0, err
    return out + err


def legacy(box, gid):
    """The record as one written before the rule: no GIT_NO_REPLACE_OBJECTS, no graft file."""
    env = {k: v for k, v in box.record(gid)["env"].items() if k not in (NRO, GRAFTS)}
    box.rewrite(gid, env=env)


def replace_tip(box):
    """A `refs/replace` entry for the branch's tip, whose tree differs."""
    other = git(box.tree, "commit-tree", "main^{tree}", "-p", box.sha + "^", "-m", "other")
    git(box.path, "replace", box.sha, other)


def test_a_modern_record_is_taken(box):
    remake(box)
    gid = box.check()
    assert box.record(gid)["env"][NRO] == digest("1")
    assert "check: would take %s" % gid in would(box)
    rc, out, err = box.land()
    assert (rc, out, box.count()) == (0, ok(box, gid), 1), err


def test_a_modern_record_is_taken_with_a_replace_ref_live(box):
    remake(box)
    gid = box.check()
    replace_tip(box)
    assert "check: would take %s" % gid in would(box)


@pytest.mark.parametrize("name, value, why", [
    (NRO, "0", "ran with GIT_NO_REPLACE_OBJECTS not 1"),
    (GRAFTS, "/made-up/grafts", "ran with a GIT_GRAFT_FILE"),
    (BASE, "refs/made-up/", "ran with GIT_REPLACE_REF_BASE"),
], ids=["no-replace-0", "graft-file", "replace-ref-base"])
def test_a_record_that_ran_with_substitutes_is_refused(box, name, value, why):
    remake(box)
    gid = box.check()
    box.rewrite(gid, env={**box.record(gid)["env"], name: digest(value)})
    assert "check: would run its own (%s %s)" % (gid, why) in would(box)
    rc, out, err = box.land()
    assert rc == 0 and ran_own(err) and why in err, err
    assert box.count() == 2


def test_a_legacy_record_with_nothing_live_is_taken(box):
    remake(box)
    gid = box.check()
    legacy(box, gid)
    assert "check: would take %s" % gid in would(box)
    rc, out, err = box.land()
    assert (rc, out, box.count()) == (0, ok(box, gid), 1), err


def test_a_legacy_record_with_a_loose_replace_ref_is_refused(box):
    remake(box)
    gid = box.check()
    legacy(box, gid)
    replace_tip(box)
    assert (box.path / ".git" / "refs" / "replace" / box.sha).exists()
    text = would(box)
    assert "check: would run its own (%s predates GIT_NO_REPLACE_OBJECTS and a replace ref " \
        "is live (refs/replace/%s))" % (gid, box.sha) in text, text


def test_a_legacy_record_with_a_packed_replace_ref_is_refused(box):
    remake(box)
    gid = box.check()
    legacy(box, gid)
    replace_tip(box)
    git(box.path, "pack-refs", "--all")
    assert not (box.path / ".git" / "refs" / "replace" / box.sha).exists()
    assert "refs/replace/" + box.sha in (box.path / ".git" / "packed-refs").read_text()
    text = would(box)
    assert "(%s predates GIT_NO_REPLACE_OBJECTS and a replace ref is live" % gid in text, text


def test_a_legacy_record_with_a_grafts_file_is_refused(box):
    remake(box)
    gid = box.check()
    legacy(box, gid)
    grafts = box.path / ".git" / "info" / "grafts"
    grafts.parent.mkdir(exist_ok=True)
    grafts.write_text(box.sha + "\n")          # the tip read as a root: its tree is all it adds
    text = would(box)
    assert "check: would run its own (%s predates GIT_NO_REPLACE_OBJECTS and info/grafts " \
        "exists)" % gid in text, text
    rc, out, err = box.land()
    assert rc == 0 and ran_own(err), err
