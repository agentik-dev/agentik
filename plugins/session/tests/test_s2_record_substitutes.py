"""s2-live-wiring-settle-landing, the hardening round (B1, F1): the owner's ruling on update 19,
Part 1.2 (b) holds for every reuse of a check record, `gate publish`'s record proof as much as a
landing's kept check. A record that ran with GIT_NO_REPLACE_OBJECTS other than 1, a graft file
other than the null file, or any GIT_REPLACE_REF_BASE proves nothing; a record from before the
rule (no GIT_NO_REPLACE_OBJECTS) proves only with no `refs/replace/` ref live; and wherever a
record does not pin the null graft file, a live `info/grafts` refuses it. Each case has its
control, the same record with nothing altered or nothing live, which is taken. Every repo,
queue and runner is under the test's temp roots, and every value is made up."""
import pytest

from test_nw5_check_proof import box, digest, git, remake  # noqa: F401
from test_sq4_tree_proof import bare_main, forward, pub, publish_, pushed, red_proof  # noqa: F401

NRO, GRAFTS, BASE = "GIT_NO_REPLACE_OBJECTS", "GIT_GRAFT_FILE", "GIT_REPLACE_REF_BASE"

# Stage 2's (d) table, its four rows, and F1's record: (id, the record's env edit, what is live).
ALTERED = [
    ("no-replace-0", {NRO: "0"}, None),
    ("graft-file", {GRAFTS: "/made-up/grafts"}, None),
    ("replace-ref-base", {BASE: "refs/made-up/"}, None),
    ("legacy-replace-ref", {NRO: None, GRAFTS: None}, "replace"),
    ("pins-no-graft-file", {NRO: "1", GRAFTS: None}, "grafts"),
]
# The controls: the same records with nothing altered or nothing live.
UNBROKEN = [
    ("modern", {}, None),
    ("legacy-nothing-live", {NRO: None, GRAFTS: None}, None),
    ("pins-no-graft-file-nothing-live", {NRO: "1", GRAFTS: None}, None),
]


def edit(box, gid, change):
    env = dict(box.record(gid)["env"])
    for name, value in change.items():
        if value is None:
            env.pop(name, None)
        else:
            env[name] = digest(value)
    box.rewrite(gid, env=env)


def make_live(box, what, sha):
    """A replace ref for `sha` (a commit of main's tree under another subject), or a grafts
    file naming `sha` a root; both in the box's own repo."""
    if what == "replace":
        other = git(box.path, "commit-tree", sha + "^{tree}", "-p", sha + "^", "-m", "made-up")
        git(box.path, "replace", sha, other)
    elif what == "grafts":
        grafts = box.path / ".git" / "info" / "grafts"
        grafts.parent.mkdir(exist_ok=True)
        grafts.write_text(sha + "\n")


def kept(box, change, live):
    remake(box)
    gid = box.check()
    edit(box, gid, change)
    make_live(box, live, box.sha)
    rc, out, err = box.land("--dry-run")
    assert rc == 0, err
    return gid, out + err


def published(pub, change, live, *flags):
    gid = pub.check()
    edit(pub, gid, change)
    before, s = bare_main(pub), forward(pub)
    make_live(pub, live, s)
    return gid, before, s, publish_(pub, *flags)


@pytest.mark.parametrize("change, live", [c[1:] for c in ALTERED], ids=[c[0] for c in ALTERED])
def test_the_kept_check_refuses_an_altered_record(box, change, live):
    gid, text = kept(box, change, live)
    assert "check: would run its own (%s " % gid in text, text
    assert "would take %s" % gid not in text, text


@pytest.mark.parametrize("change, live", [c[1:] for c in UNBROKEN], ids=[c[0] for c in UNBROKEN])
def test_the_kept_check_takes_the_unbroken_record(box, change, live):
    gid, text = kept(box, change, live)
    assert "check: would take %s" % gid in text, text


def test_the_kept_check_names_why_a_record_pinning_no_graft_file_is_refused(box):
    gid, text = kept(box, {NRO: "1", GRAFTS: None}, "grafts")
    assert "check: would run its own (%s pins no GIT_GRAFT_FILE and info/grafts exists)" % gid \
        in text, text


@pytest.mark.parametrize("change, live", [c[1:] for c in ALTERED], ids=[c[0] for c in ALTERED])
def test_publish_refuses_an_altered_record(pub, change, live):
    gid, before, s, (rc, out, err) = published(pub, change, live, "--dry-run")
    assert rc == 1 and red_proof(pub, out, before), (rc, out, err)
    assert "the check record %s" % gid not in err, err


@pytest.mark.parametrize("change, live", [c[1:] for c in UNBROKEN], ids=[c[0] for c in UNBROKEN])
def test_publish_takes_the_unbroken_record(pub, change, live):
    gid, before, s, (rc, out, err) = published(pub, change, live)
    assert rc == 0 and pushed(pub, s, out, err), (rc, out, err)
    assert "publish-step: proof: the check record %s of main's tree" % gid in err, err

