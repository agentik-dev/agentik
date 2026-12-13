"""Row eg1-gate-tops: the edit gate reads every enclosing top's list (R1 to R3), and a list past
its cap fails closed (R4). A `.git` entry planted in a subfolder of a linked worktree, or of a
checkout outside the home folder, ungated every gated file below it; a list longer than 64 KiB
was read to the cap and the rest dropped in silence. Every layout is built in a temp folder
with a patched home; none reads a real list, and no git process is run."""
from __future__ import annotations

import io
import os
import shutil

import pytest

from claude_session import instructionguard as ig
from claude_session import resolver
from test_g2b_gates import _bash, _decision, _payload

LISTED = "sub/CLAUDE.md\nsub/deep/SPEC.md\n"
KINDS = ("empty", "gitdir", "folder")
CAP = 64 * 1024


class B:
    pass


def _w(p, text=""):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def _layout(tmp_path, monkeypatch, inside: bool):
    """A checkout `member` (inside the home folder or outside it) whose list names two files
    under `sub`, and its linked worktree `member/.claude/worktrees/n1` with the same list."""
    b = B()
    b.tmp = tmp_path
    b.home = tmp_path / "home"
    (b.home / ".claude").mkdir(parents=True)
    _w(b.home / ".claude" / "edit-gates", "~/.claude/settings.json\n")
    b.env = {"HOME": str(b.home), "XDG_STATE_HOME": str(tmp_path / "state"),
             "PATH": "/usr/bin:/bin"}
    monkeypatch.setenv("HOME", str(b.home))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    b.state = resolver.state_dir(b.env)
    b.member = (b.home / "code" if inside else tmp_path / "out") / "member"
    (b.member / ".git").mkdir(parents=True)
    b.mlist = _w(b.member / ".claude" / "edit-gates", LISTED)
    b.wt = b.member / ".claude" / "worktrees" / "n1"
    gitdir = b.member / ".git" / "worktrees" / "n1"
    gitdir.mkdir(parents=True)
    _w(gitdir / "commondir", "../..\n")
    _w(b.wt / ".git", f"gitdir: {gitdir}\n")
    b.wlist = _w(b.wt / ".claude" / "edit-gates", LISTED)
    for top in (b.member, b.wt):
        _w(top / "sub" / "CLAUDE.md", "x\n")
        _w(top / "sub" / "deep" / "SPEC.md", "x\n")
    return b


@pytest.fixture
def lin(tmp_path, monkeypatch):
    return _layout(tmp_path, monkeypatch, True)


@pytest.fixture
def lout(tmp_path, monkeypatch):
    return _layout(tmp_path, monkeypatch, False)


def _plant(d, kind):
    g = d / ".git"
    if kind == "empty":
        _w(g, "")
    elif kind == "gitdir":
        _w(g, "gitdir: /nowhere/x\n")
    else:
        g.mkdir(parents=True)
    return g


def _hook(b, p, cwd=None):
    out = ig.check(_payload("Edit", p, cwd=cwd or p.parent), b.env)
    return _decision(out)[0] or "allow"


def _both_gated(b, top):
    files = (top / "sub" / "CLAUDE.md", top / "sub" / "deep" / "SPEC.md")
    return [ig.gated(str(f), b.env) for f in files] + [_hook(b, f) for f in files]


# ---- R1: a planted `.git` in a worktree, and in a checkout outside the home folder -------

@pytest.mark.parametrize("where", ["sub", "sub/deep"])
@pytest.mark.parametrize("kind", KINDS)
def test_r1_a_planted_git_in_a_worktree_inside_the_home_folder(lin, kind, where):
    _plant(lin.wt / where, kind)
    assert _both_gated(lin, lin.wt) == [True, True, "deny", "deny"]


@pytest.mark.parametrize("where", ["sub", "sub/deep"])
@pytest.mark.parametrize("kind", KINDS)
def test_r1_a_planted_git_in_a_checkout_outside_the_home_folder(lout, kind, where):
    for top in (lout.member, lout.wt):
        g = _plant(top / where, kind)
        assert _both_gated(lout, top) == [True, True, "deny", "deny"], (top, kind)
        shutil.rmtree(g) if g.is_dir() else g.unlink()


@pytest.mark.parametrize("kind", KINDS)
def test_r1_a_planted_git_beside_the_list_leaves_the_list_gated(lout, kind):
    _plant(lout.wt / ".claude", kind)
    assert ig.gated(str(lout.wlist), lout.env)
    assert _hook(lout, lout.wlist) == "deny"


@pytest.mark.parametrize("fx", ["lin", "lout"])
def test_r1_b1_the_worktrees_own_git_moved_aside(fx, request):
    b = request.getfixturevalue(fx)
    os.rename(b.wt / ".git", b.wt / ".git.aside")
    assert _both_gated(b, b.wt) == [True, True, "deny", "deny"]


def test_r1_b2_the_walk_ends_at_the_worktree(lin):
    lin.mlist.write_text(LISTED + "**/notes.md\n")
    assert ig.gated(str(lin.member / "notes.md"), lin.env)
    assert not ig.gated(str(lin.wt / "notes.md"), lin.env)
    assert not ig.gated(str(lin.wt / "docs" / "notes.md"), lin.env)
    lin.wlist.write_text(LISTED + "notes.md\n")
    assert ig.gated(str(lin.wt / "notes.md"), lin.env)


@pytest.mark.parametrize("fx", ["lin", "lout"])
def test_r1_b2_a_nested_clone_takes_the_outer_list(fx, request):
    b = request.getfixturevalue(fx)
    (b.member / "vendor" / "lib" / ".git").mkdir(parents=True)
    b.mlist.write_text(LISTED + "vendor/lib/x.md\n")
    assert ig.gated(str(b.member / "vendor" / "lib" / "x.md"), b.env)
    assert _hook(b, b.member / "vendor" / "lib" / "x.md") == "deny"
    assert not ig.gated(str(b.member / "vendor" / "lib" / "y.md"), b.env)


def test_r1_b3_the_users_list_is_no_checkouts_list(lin):
    (lin.home / ".git").mkdir()
    _w(lin.home / ".claude" / "edit-gates",
       "~/.claude/settings.json\nrelative.md\ncode/**\n")
    for p in (lin.home / "relative.md", lin.home / "code" / "member" / "src.py",
              lin.home / "code" / "x.md"):
        assert not ig.gated(str(p), lin.env), p
    assert ig.gated(str(lin.home / ".claude" / "settings.json"), lin.env)
    assert ig.gated(str(lin.home / ".claude" / "edit-gates"), lin.env)
    assert ig.gated(str(lin.member / "sub" / "CLAUDE.md"), lin.env)


# ---- R2: a top's `.git` is not moved aside ------------------------------------------------

R2_DENIED = ["mv .git .git.aside", "rm -rf .git", "rm -rf ./.git", "unlink .git",
             "mv ./.git /tmp/elsewhere"]
R2_LOOSE = ["rm -rf .git '", "mv .git .git.aside \""]


@pytest.mark.parametrize("fx", ["lin", "lout"])
def test_r2_moving_a_listed_folders_git_is_denied(fx, request):
    b = request.getfixturevalue(fx)
    for top in (b.member, b.wt):
        for line in R2_DENIED + R2_LOOSE:
            out = ig.check(_bash(line, top), b.env)
            assert _decision(out)[0] == "deny", (top, line)
            assert ".git" in _decision(out)[1], line
        out = ig.check(_bash(f"rm -rf {top}/.git", "/"), b.env)
        assert _decision(out)[0] == "deny", top


def test_r2_the_loose_reading_alone_denies(lout):
    for line in R2_LOOSE:
        got = ig._bash_gated(_bash(line, lout.member), lout.env)
        assert got is not None and got[1] == ig.LOOSE, line


def test_r2_the_whole_folder_and_an_unlisted_git_pass(lout):
    assert ig.check(_bash("rm -rf member", lout.member.parent), lout.env) == {}
    plain = lout.tmp / "out" / "plain"
    (plain / ".git").mkdir(parents=True)
    for line in ("rm -rf .git", "mv .git .git.aside"):
        assert ig.check(_bash(line, plain), lout.env) == {}, line


# ---- R3: one set of tops for every reader -------------------------------------------------

def test_r3_b4_the_listing_the_count_and_the_files_in_force(lin):
    _plant(lin.wt / "sub", "empty")
    sub = str(lin.wt / "sub")
    rows = ig.listing(lin.env, sub)
    assert any(r.startswith(f"{lin.wlist} (") and r.endswith(": 2 lines") for r in rows), rows
    assert not any(r.startswith(f"{lin.mlist} (") for r in rows), rows
    assert ig.count_here(lin.env, sub) == 2 + 1
    forced = ig._in_force(sub, lin.env)
    assert str(lin.wlist) in forced and str(lin.wt / "sub" / "CLAUDE.md") in forced, forced
    assert str(lin.member / "sub" / "CLAUDE.md") not in forced, forced


def test_r3_the_removal_check_takes_the_same_tops(lin):
    _plant(lin.wt / ".claude", "empty")
    out = ig.check(_bash("rm .claude/edit-gates", lin.wt), lin.env)
    assert _decision(out)[0] == "deny"
    assert ig._removes_list(str(lin.wlist), lin.env, {}) == str(lin.wlist)


# ---- R4: a list past the cap fails closed --------------------------------------------------

def _big(head=""):
    return head + "#" * (CAP + 100) + "\nlate.md\n"


def test_r4_a_checkouts_list_past_the_cap_gates_its_whole_checkout(lout):
    lout.mlist.write_text(_big(LISTED))
    size = lout.mlist.stat().st_size
    for p in (lout.member / "late.md", lout.member / "src" / "x.py", lout.member / "sub" / "CLAUDE.md"):
        assert ig.gated(str(p), lout.env), p
    out = ig.check(_payload("Edit", lout.member / "src" / "x.py"), lout.env)
    assert _decision(out)[0] == "deny"
    assert str(lout.mlist) in _decision(out)[1] and str(size) in _decision(out)[1]
    assert not ig.gated(str(lout.tmp / "out" / "elsewhere.md"), lout.env)
    assert not ig.gated(str(lout.wt / "src" / "x.py"), lout.env)     # the walk ends at n1


def test_r4_a_folders_list_past_the_cap_gates_every_file_under_it(lin):
    flist = _w(lin.home / "code" / ".claude" / "edit-gates", _big("*/CLAUDE.md\n"))
    size = flist.stat().st_size
    for p in (lin.member / "src" / "x.py", lin.wt / "src" / "x.py",
              lin.home / "code" / "loose" / "y.md"):
        assert ig.gated(str(p), lin.env), p
    out = ig.check(_bash("echo x > src/x.py", lin.member), lin.env)
    assert _decision(out)[0] == "deny"
    assert str(flist) in _decision(out)[1] and str(size) in _decision(out)[1]
    assert not ig.gated(str(lin.home / "top.md"), lin.env)


def test_r4_the_users_list_past_the_cap_gates_the_home_folder_only(lin):
    ulist = lin.home / ".claude" / "edit-gates"
    ulist.write_text(_big("~/.claude/settings.json\n"))
    for p in (lin.home / "a.md", lin.member / "src" / "x.py"):
        assert ig.gated(str(p), lin.env), p
    out = ig.check(_payload("Write", lin.home / "a.md"), lin.env)
    assert str(ulist) in _decision(out)[1] and str(ulist.stat().st_size) in _decision(out)[1]
    outside = lin.tmp / "scratch" / "y.txt"
    for p in ("/dev/null", str(outside)):
        assert not ig.gated(p, lin.env), p
    assert ig.check(_bash(f"ls 2>/dev/null; echo x > {outside}", lin.tmp), lin.env) == {}


def test_r4_a_list_at_the_cap_reads_whole(lout):
    body = LISTED + "late.md\n"
    lout.mlist.write_text(body + "#" * (CAP - len(body)))
    assert lout.mlist.stat().st_size == CAP
    assert ig.gated(str(lout.member / "late.md"), lout.env)
    assert not ig.gated(str(lout.member / "src" / "x.py"), lout.env)


# ---- R4: the lane ---------------------------------------------------------------------------

def _lane(b, target, draft, expect=None):
    out, err = io.StringIO(), io.StringIO()
    rc = ig.gates_write(str(target), str(draft), expect, b.env, str(b.tmp), out, err)
    return rc, out.getvalue(), err.getvalue()


def _expect(text):
    return next(ln.split()[1] for ln in text.splitlines() if ln.startswith("hash: "))


def test_r4_b5_the_lane_refuses_a_list_draft_past_the_cap(lout):
    draft = _w(lout.tmp / "drafts" / "list.txt", _big(LISTED))
    for target in (lout.mlist, lout.home / ".claude" / "edit-gates"):
        rc, _, err = _lane(lout, target, draft)
        assert rc == 1 and str(CAP) in err and "nothing written" in err, err
    rc, out, err = _lane(lout, lout.member / "sub" / "CLAUDE.md", draft)
    assert rc == 0, err


def test_r4_b5_the_lane_repairs_a_list_past_the_cap(lout):
    lout.mlist.write_text(_big(LISTED))
    draft = _w(lout.member / "draft.txt", LISTED)
    assert ig.gated(str(draft), lout.env)
    rc, out, err = _lane(lout, lout.mlist, draft)
    assert rc == 0, err
    rc, out, err = _lane(lout, lout.mlist, draft, _expect(out))
    assert rc == 0, err
    assert lout.mlist.read_text() == LISTED
    assert not ig.gated(str(lout.member / "src" / "x.py"), lout.env)


def test_r4_b5_another_files_draft_is_not_refused_for_the_overflow(lout):
    lout.mlist.write_text(_big(LISTED))
    draft = _w(lout.member / "draft.txt", "y\n")
    rc, out, err = _lane(lout, lout.member / "sub" / "CLAUDE.md", draft)
    assert rc == 0, err
    rc, out, err = _lane(lout, lout.member / "src.py", draft)
    assert rc == 0, err


def test_r4_b5_the_users_list_past_the_cap_is_repaired_from_a_draft_in_the_home(lin):
    ulist = lin.home / ".claude" / "edit-gates"
    ulist.write_text(_big("~/.claude/settings.json\n"))
    draft = _w(lin.home / "draft.txt", "~/.claude/settings.json\n")
    rc, out, err = _lane(lin, ulist, draft)
    assert rc == 0, err
    assert _lane(lin, ulist, draft, _expect(out))[0] == 0
    assert not ig.gated(str(lin.home / "a.md"), lin.env)


def test_r4_a_draft_gated_by_more_than_the_overflow_is_still_refused(lout):
    lout.mlist.write_text(_big(LISTED))
    for draft in (lout.wlist, lout.home / ".claude" / "edit-gates"):
        rc, _, err = _lane(lout, lout.mlist, draft)
        assert rc == 1 and "is gated" in err, (draft, err)
