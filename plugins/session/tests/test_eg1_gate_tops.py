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
    """eg2 R6: the draft drops the overflowed list's `late.md`, so the preview names it and
    the write goes through only on the code typed at the terminal."""
    from test_eg2_gates_write import FakeTty, _no_tty, fake_host
    lout.mlist.write_text(_big(LISTED))
    draft = _w(lout.member / "draft.txt", LISTED)
    assert ig.gated(str(draft), lout.env)
    rc, out, err = _lane(lout, lout.mlist, draft)
    assert rc == 0, err
    assert "removes: late.md\n" in out, out
    errs = io.StringIO()
    rc = ig.gates_write(str(lout.mlist), str(draft), _expect(out), lout.env, str(lout.tmp),
                        io.StringIO(), errs, ancestors=lambda: [], tty=_no_tty)
    assert rc == 1 and "`late.md`" in errs.getvalue(), errs.getvalue()
    assert lout.mlist.read_text() == _big(LISTED)
    errs = io.StringIO()
    rc = ig.gates_write(str(lout.mlist), str(draft), _expect(out), lout.env, str(lout.tmp),
                        io.StringIO(), errs, ancestors=lambda: [], tty=FakeTty(),
                        host=fake_host())
    assert rc == 0, errs.getvalue()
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
    assert "removes: late.md\n" in out, out       # eg2 R6: the write takes the code
    from test_eg2_gates_write import FakeTty, _no_tty, fake_host
    assert ig.gates_write(str(ulist), str(draft), _expect(out), lin.env, str(lin.tmp),
                          io.StringIO(), io.StringIO(), ancestors=lambda: [], tty=_no_tty) == 1
    rc = ig.gates_write(str(ulist), str(draft), _expect(out), lin.env, str(lin.tmp),
                        io.StringIO(), io.StringIO(), ancestors=lambda: [], tty=FakeTty(),
                        host=fake_host())
    assert rc == 0
    assert not ig.gated(str(lin.home / "a.md"), lin.env)


def test_r4_a_draft_gated_by_more_than_the_overflow_is_still_refused(lout):
    lout.mlist.write_text(_big(LISTED))
    for draft in (lout.wlist, lout.home / ".claude" / "edit-gates"):
        rc, _, err = _lane(lout, lout.mlist, draft)
        assert rc == 1 and "is gated" in err, (draft, err)


# ---- fix 1, R7: a brace list is expanded before a target is judged ------------------------

from claude_session import shellreader as sr  # noqa: E402


def _got(b, line, cwd):
    return ig._bash_gated(_bash(line, cwd), b.env)


R7_DENIED = [("rm -rf {.git,}", ".", ".git"), ("mv .git{,.x}", ".", ".git"),
             ("rm .claude/edit-gate{s,}", ".", "edit-gates"),
             ("tee CLAUDE.m{d,} < /dev/null", "sub", "CLAUDE.md"),
             ("rm -rf {x,{.git,y}}", ".", ".git"),
             ("tee sub/{a,{CLAUDE,b}.md}", ".", "CLAUDE.md"),
             ("echo x > sub/CLAUDE.{md,txt}", ".", "CLAUDE.md")]


@pytest.mark.parametrize("line,where,names", R7_DENIED)
def test_r7_a_brace_list_is_judged_word_by_word_by_both_readings(lout, line, where, names):
    cwd = lout.member / where
    out = ig.check(_bash(line, cwd), lout.env)
    assert _decision(out)[0] == "deny", line
    assert names in _decision(out)[1], line
    got = _got(lout, line, cwd)
    assert got is not None and got[1] == ig.STRICT, line
    got = _got(lout, line + " '", cwd)          # an open quote: the loose reading alone
    assert got is not None and got[1] == ig.LOOSE and names in got[0], line
    assert any(names in w for _, w in sr.loose_targets(line)), line


def _expanded(line):
    """The words after each command word, as the target reading splits and expands them."""
    return [w for words, outs in sr._commands(line, expand=True) if outs is not None
            for w in words[1:]]


def test_r7_the_words_as_bash_gives_them():
    args = _expanded
    assert args("rm -rf {.git,}") == ["-rf", ".git"]
    assert args("mv .git{,.x}") == [".git", ".git.x"]
    assert args("echo a{b,c{d,e}}f") == ["abf", "acdf", "acef"]
    assert args("echo {a,b}{c,d}") == ["ac", "ad", "bc", "bd"]
    assert args("echo {1..3} {a..c} {x} {} a{b}c{d,e}") == [      # eg1 R13: a sequence too
        "1", "2", "3", "a", "b", "c", "{x}", "{}", "a{b}cd", "a{b}ce"]
    assert args("echo '{a,b}' \"{c,d}\" \\{e,f\\} {g\\,h} a'{'b,c}") == [
        "{a,b}", "{c,d}", "{e,f}", "{g,h}", "a{b,c}"]
    assert args("echo ${x,} ${y:-{a,b}}") == ["${x,}", "${y:-{a,b}}"]
    assert args("echo {'a b',c}") == ["a b", "c"]
    loose = [w for _, w in sr.loose_targets("tee a{b,c} 'd{e,f}' g\\{h,i\\}")]
    assert loose[:2] == ["ab", "ac"] and not {"de", "df", "gh", "gi"} & set(loose), loose


@pytest.mark.parametrize("line", ["tee 'CLAUDE.m{d,}'", 'tee "CLAUDE.m{d,}"',
                                  "tee CLAUDE.m\\{d,\\}", "tee 'CLAUDE.m{d..e}'",
                                  "tee 'CLAUDE.m{d,}' < /dev/null; echo {1..3}"])
def test_r7_a_quoted_brace_is_left_as_it_is(lout, line):     # eg1 R13: a sequence is expanded
    assert ig.check(_bash(line, lout.member / "sub"), lout.env) == {}, line


def _long(n=13):
    return "rm " + "{a,b}" * n           # 2 ** 13 = 8,192 words


def test_r7_a_line_past_4096_words_is_refused_where_a_list_is_in_force(lout):
    for line in (_long(), _long(40), "rm " + " ".join(["{a,b}{c,d}"] * 1100),
                 "echo x > " + "{a,b}" * 13):
        out = ig.check(_bash(line, lout.member), lout.env)
        assert _decision(out)[0] == "deny", line[:40]
        assert "4,096" in _decision(out)[1] and "brace" in _decision(out)[1]
    assert _decision(ig.check(_bash("rm " + "{a,b}" * 12, lout.member), lout.env))[0] is None


def test_r7_a_line_past_4096_words_passes_with_no_list_in_force(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    env = {"HOME": str(home), "XDG_STATE_HOME": str(tmp_path / "state"), "PATH": "/usr/bin:/bin"}
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    plain = tmp_path / "plain"
    plain.mkdir()
    for line in (_long(), _long(40)):
        assert ig.check(_bash(line, plain), env) == {}, line[:40]
    _w(home / ".claude" / "edit-gates", "~/x.md\n")
    assert _decision(ig.check(_bash(_long(), plain), env))[0] == "deny"


# ---- fix 1, R8: a `.git` holder with no list of its own takes no folder list out of force --

def _suite(tmp_path, monkeypatch):
    """Review 1's layout: in the home folder, `code/suite` holds a folder list naming
    `CLAUDE.md` and `*/CLAUDE.md`, and `code/suite/tool` is a checkout with no list."""
    b = _layout(tmp_path, monkeypatch, True)
    b.code = b.home / "code"
    b.suite = b.code / "suite"
    b.flist = _w(b.suite / ".claude" / "edit-gates", "CLAUDE.md\n*/CLAUDE.md\n")
    _w(b.suite / "CLAUDE.md", "x\n")
    (b.suite / "tool" / ".git").mkdir(parents=True)
    _w(b.suite / "tool" / "CLAUDE.md", "x\n")
    return b


def _write(b, p, cwd):
    return _decision(ig.check(_payload("Write", p, cwd=cwd), b.env))[0] or "allow"


def _held(b):
    for p in (b.suite / "CLAUDE.md", b.suite / "tool" / "CLAUDE.md", b.flist):
        assert ig.gated(str(p), b.env), p
        assert _write(b, p, b.suite) == "deny", p
    assert _decision(ig.check(_bash("echo > .claude/edit-gates", b.suite), b.env))[0] == "deny"
    held = b.code / ".claude" / "edit-gates"       # the placed holder made governed: refused
    assert ig.gated(str(held), b.env)
    assert _write(b, held, b.code) == "deny"
    assert _decision(ig.check(_bash("echo x > .claude/edit-gates", b.code), b.env))[0] == "deny"


@pytest.mark.parametrize("kind", ["empty", "init"])
def test_r8_a_git_placed_above_a_folder_list_takes_it_out_of_force_nowhere(
        tmp_path, monkeypatch, kind):
    b = _suite(tmp_path, monkeypatch)
    _held(b)
    if kind == "empty":
        _w(b.code / ".git", "")
    else:                                 # what `git init` leaves, no git process run
        _w(b.code / ".git" / "HEAD", "ref: refs/heads/main\n")
        (b.code / ".git" / "objects").mkdir()
        (b.code / ".git" / "refs" / "heads").mkdir(parents=True)
    _held(b)
    rows = ig.listing(b.env, str(b.suite / "tool"))
    assert any(r.startswith(f"{b.flist} (a folder's list") for r in rows), rows
    assert str(b.flist) in ig._in_force(str(b.suite), b.env)
    assert ig.count_here(b.env, str(b.suite)) == 2 + 1


def test_r8_a_governed_checkouts_inner_folder_holds_no_folder_list(lout):
    inner = lout.member / "inner"
    ilist = _w(inner / ".claude" / "edit-gates", "x.md\n")
    _w(inner / "x.md", "x\n")
    assert not ig.gated(str(inner / "x.md"), lout.env)
    assert not ig.gated(str(ilist), lout.env)
    lin_home = lout.home / "code" / "gov"          # the same inside the home folder
    (lin_home / ".git").mkdir(parents=True)
    _w(lin_home / ".claude" / "edit-gates", "none.md\n")
    glist = _w(lin_home / "inner" / ".claude" / "edit-gates", "x.md\n")
    assert not ig.gated(str(lin_home / "inner" / "x.md"), lout.env)
    assert not ig.gated(str(glist), lout.env)
    assert ig.folder_lists(str(lin_home / "inner" / "x.md"), lout.env, {}) == []
    wt_inner = lout.home / "code" / "member" / ".claude" / "worktrees" / "n2" / "inner"
    _w(wt_inner / ".claude" / "edit-gates", "x.md\n")    # a worktree's top, by its spelling
    assert not ig.gated(str(wt_inner / "x.md"), lout.env)


def test_r8_a_checkout_with_no_list_and_a_folder_list_inside_it(lin):
    tool = lin.home / "code" / "tool"
    (tool / ".git").mkdir(parents=True)
    flist = _w(tool / "sub" / ".claude" / "edit-gates", "a.md\n")
    assert ig.gated(str(tool / "sub" / "a.md"), lin.env)          # R8's cost: it now gates
    assert ig.gated(str(flist), lin.env)
    assert not ig.gated(str(tool / "sub" / "b.md"), lin.env)
    assert not ig.gated(str(tool / "a.md"), lin.env)
    _w(tool / ".claude" / "edit-gates", "none.md\n")              # governed: none again
    assert not ig.gated(str(tool / "sub" / "a.md"), lin.env)
    assert not ig.gated(str(flist), lin.env)


# ---- fix 1 part 2, R9: no `.git` entry is created in a folder that holds a list ------------

def _nest(tmp_path, monkeypatch):
    """Build 2's case: in the home folder `code/suite` holds a folder's list, and
    `code/suite/inner` its own list naming `SPEC.md`; `code/plain` holds no list."""
    b = _layout(tmp_path, monkeypatch, True)
    b.code = b.home / "code"
    b.suite = b.code / "suite"
    b.flist = _w(b.suite / ".claude" / "edit-gates", "CLAUDE.md\n")
    b.inner = b.suite / "inner"
    b.ilist = _w(b.inner / ".claude" / "edit-gates", "SPEC.md\n")
    _w(b.inner / "SPEC.md", "x\n")
    (b.code / "plain").mkdir()
    return b


def _inner_held(b):
    for p in (b.inner / "SPEC.md", b.ilist):
        assert ig.gated(str(p), b.env), p
        assert _write(b, p, b.inner) == "deny", p


R9_FROM_CODE = [": > {d}/.git", "touch {d}/.git", "mkdir {d}/.git", "mkdir -p {d}/.git/objects",
                "cp x {d}/.git", "mv x {d}/.git", "ln -s x {d}/.git", "tee {d}/.git < /dev/null",
                "install x {d}/.git", "install -d {d}/.git", ": > {d}/.gi{{t,}}",
                "touch {d}/.gi{{t,}}", "git init {d}", "git -C {d} init",
                "git init -b main {d}", "git clone https://example.invalid/x.git {d}",
                "git clone -b main /src/x {d}"]
R9_IN_IT = [": > .git", "touch .git", "mkdir .git", "git init", "git init .",
            "git init --initial-branch main"]


def test_r9_the_reproduction_a_git_beside_a_folder_list_takes_the_inner_lists_away(
        tmp_path, monkeypatch):
    b = _nest(tmp_path, monkeypatch)
    _inner_held(b)
    _w(b.suite / ".git", "")                 # what R9 refuses a helper, placed by hand
    assert not ig.gated(str(b.inner / "SPEC.md"), b.env)


@pytest.mark.parametrize("line", R9_FROM_CODE)
def test_r9_a_git_entry_created_in_a_listed_folder_is_denied(tmp_path, monkeypatch, line):
    b = _nest(tmp_path, monkeypatch)
    for cmd, cwd in ((line.format(d="suite"), b.code), (line.format(d=str(b.suite)), b.tmp)):
        out = ig.check(_bash(cmd, cwd), b.env)
        assert _decision(out)[0] == "deny", cmd
        why = _decision(out)[1]
        assert str(b.flist) in why and "by hand" in why, (cmd, why)
        got = _got(b, cmd, cwd)
        assert got is not None and got[1] == ig.STRICT, cmd
        got = _got(b, cmd + " '", cwd)          # an open quote: the loose reading alone
        assert got is not None and got[1] == ig.LOOSE, cmd
        _inner_held(b)
    assert not (b.suite / ".git").exists()


@pytest.mark.parametrize("line", R9_IN_IT)
def test_r9_in_the_listed_folder_itself(tmp_path, monkeypatch, line):
    b = _nest(tmp_path, monkeypatch)
    out = ig.check(_bash(line, b.suite), b.env)
    assert _decision(out)[0] == "deny", line
    assert str(b.flist) in _decision(out)[1]
    got = _got(b, line + " '", b.suite)
    assert got is not None and got[1] == ig.LOOSE, line
    _inner_held(b)


def test_r9_the_write_and_edit_tools(tmp_path, monkeypatch):
    b = _nest(tmp_path, monkeypatch)
    for p in (b.suite / ".git", b.suite / ".git" / "HEAD", b.suite / ".git" / "refs" / "x"):
        for tool in ("Write", "Edit"):
            out = ig.check(_payload(tool, p, cwd=b.code), b.env)
            assert _decision(out)[0] == "deny", (tool, p)
            assert str(b.flist) in _decision(out)[1] and "by hand" in _decision(out)[1]
    _inner_held(b)
    for p in (b.code / "plain" / ".git", b.code / "plain" / ".git" / "HEAD",
              b.member / ".git" / "HEAD", b.suite / "git", b.suite / ".gitignore"):
        assert _write(b, p, b.code) == "allow", p


@pytest.mark.parametrize("line", R9_FROM_CODE)
def test_r9_a_folder_with_no_list_or_with_a_git_passes(tmp_path, monkeypatch, line):
    b = _nest(tmp_path, monkeypatch)
    assert ig.check(_bash(line.format(d="plain"), b.code), b.env) == {}, line
    assert ig.check(_bash(line.format(d="member"), b.code), b.env) == {}, line
    (b.suite / ".git").mkdir()                    # the owner's checkout: untouched by R9
    assert ig.check(_bash(line.format(d="suite"), b.code), b.env) == {}, line


@pytest.mark.parametrize("line", R9_IN_IT)
def test_r9_in_a_checkout_and_in_an_unlisted_folder_passes(tmp_path, monkeypatch, line):
    b = _nest(tmp_path, monkeypatch)
    for cwd in (b.code / "plain", b.member, b.wt):
        assert ig.check(_bash(line, cwd), b.env) == {}, (line, cwd)


@pytest.mark.parametrize("line", ["git add sub/x.py", "git commit -m 'R9: a .git entry'",
                                  "git worktree add .claude/worktrees/n9 -b n9 main",
                                  "git status && git diff", "git -C sub init",
                                  "git clone /src/x vendor/x", "mkdir -p sub/new && touch sub/new/a"])
def test_r9_a_builders_ordinary_git_use_passes(tmp_path, monkeypatch, line):
    b = _nest(tmp_path, monkeypatch)
    for cwd in (b.member, b.wt):
        assert ig.check(_bash(line, cwd), b.env) == {}, (line, cwd)


def test_r9_the_public_target_lists_keep_their_kinds(tmp_path, monkeypatch):
    b = _nest(tmp_path, monkeypatch)
    assert sr.bash_targets("touch a && mkdir b && git init c", str(b.code), b.env) == []
    assert sr.loose_targets("touch a && mkdir b && git init c") == []


# ---- fix 2, R10: what a line creates is judged as a write --------------------------------

def _tpl(b, name="tpl", what="edit-gates"):
    """A folder outside the home folder holding `what` (an `edit-gates` file or a `.git`)."""
    d = b.tmp / name
    if what == ".git":
        _w(d / ".git" / "HEAD", "ref: refs/heads/main\n")
    elif what:
        _w(d / what, "x.md\n")
    else:
        d.mkdir(parents=True)
    return d


def _place(d, kind):
    if kind == "empty":
        _w(d / ".git", "")
    else:                                 # what `git init -q` leaves, no git process run
        _w(d / ".git" / "HEAD", "ref: refs/heads/main\n")
        (d / ".git" / "objects").mkdir()


def _r8_held(b):
    """Review 2's `r8` layout still holds: `suite/CLAUDE.md`, `inner/SPEC.md`, the inner list."""
    for p in (b.suite / "CLAUDE.md", b.inner / "SPEC.md", b.ilist):
        assert ig.gated(str(p), b.env), p


def _denied_by_both(b, cmd, cwd, names=None):
    out = ig.check(_bash(cmd, cwd), b.env)
    assert _decision(out)[0] == "deny", cmd
    if names:
        assert names in _decision(out)[1], (cmd, _decision(out)[1])
    got = _got(b, cmd, cwd)
    assert got is not None and got[1] == ig.STRICT, (cmd, got)
    got = _got(b, cmd + " '", cwd)              # an open quote: the loose reading alone
    assert got is not None and got[1] == ig.LOOSE, (cmd, got)


R10_LINES = ["touch .claude/edit-gates", "mkdir -p .claude/edit-gates",
             "install -d .claude/edit-gates", "touch .claude/edit-gate{{s,}}",
             "ln -s {src} .claude", "cp -R {src} .claude", "mv {src} .claude",
             "cp -R $X .claude", "ln -s {tmp}/nowhere .claude"]


@pytest.mark.parametrize("plant", ["none", "empty", "init"])
@pytest.mark.parametrize("line", R10_LINES)
def test_r10_a_list_file_is_not_made_in_a_placed_holder(tmp_path, monkeypatch, line, plant):
    b = _nest(tmp_path, monkeypatch)
    src = _tpl(b)
    if plant != "none":
        _place(b.code, plant)
    if line.startswith("touch"):                       # after `mkdir -p .claude`, allowed
        (b.code / ".claude").mkdir()
    _denied_by_both(b, line.format(src=src, tmp=b.tmp), b.code, "edit-gates")
    _r8_held(b)
    assert not (b.code / ".claude" / "edit-gates").exists()


@pytest.mark.parametrize("plant", ["empty", "init"])
def test_r10_a_claude_folder_alone_and_a_source_with_no_list_pass(tmp_path, monkeypatch, plant):
    b = _nest(tmp_path, monkeypatch)
    _place(b.code, plant)
    empty = _tpl(b, "bare", None)
    _w(b.code / "notes.txt", "x\n")                     # a file brings no entry
    for line in ("mkdir .claude", "mkdir -p .claude", f"cp -R {empty} .claude",
                 f"mv {empty} .claude", f"ln -s {empty} .claude", "cp notes.txt .claude"):
        assert ig.check(_bash(line, b.code), b.env) == {}, line
        assert _got(b, line + " '", b.code) is None, line


@pytest.mark.parametrize("line", R10_LINES)
def test_r10_the_same_forms_where_the_list_path_is_not_gated_pass(tmp_path, monkeypatch, line):
    b = _nest(tmp_path, monkeypatch)
    src = _tpl(b)
    free = b.tmp / "free"                               # outside the home folder, no checkout
    free.mkdir()
    assert not ig.gated(str(free / ".claude" / "edit-gates"), b.env)
    assert ig.check(_bash(line.format(src=src, tmp=b.tmp), free), b.env) == {}, line


# ---- fix 2, R11: `--bare`, `--mirror`, `GIT_DIR` and `--git-dir` name the entry ------------

R11_FROM_CODE = ["git init --bare suite/.git", "git init -q --bare suite/.git",
                 "git -C suite init --bare .git", "git clone --bare /src/x suite/.git",
                 "git clone -q --mirror /src/x suite/.git", "GIT_DIR=suite/.git git init",
                 "git --git-dir=suite/.git init", "git --git-dir suite/.git init",
                 "GIT_DIR=suite/.git git clone /src/x elsewhere"]


@pytest.mark.parametrize("line", R11_FROM_CODE)
def test_r11_a_bare_repository_or_a_git_dir_in_a_listed_folder_is_denied(
        tmp_path, monkeypatch, line):
    b = _nest(tmp_path, monkeypatch)
    _denied_by_both(b, line, b.code, "by hand")
    _inner_held(b)


@pytest.mark.parametrize("line", ["git init --bare .git", "GIT_DIR=.git git init",
                                  "git --git-dir=.git init ."])
def test_r11_in_the_listed_folder_itself(tmp_path, monkeypatch, line):
    b = _nest(tmp_path, monkeypatch)
    _denied_by_both(b, line, b.suite, "by hand")


@pytest.mark.parametrize("line", R11_FROM_CODE)
def test_r11_a_folder_with_no_list_or_with_a_git_passes(tmp_path, monkeypatch, line):
    b = _nest(tmp_path, monkeypatch)
    assert ig.check(_bash(line.replace("suite", "plain"), b.code), b.env) == {}, line
    (b.suite / ".git").mkdir()
    assert ig.check(_bash(line, b.code), b.env) == {}, line


# eg5 R6: `git stash` overwrites the worktree's files, the list among them, so it left this list
# for test_eg5_git_verbs.py's refused lines.
N8_ALLOWED = ["git add sub/x.py", "git commit -m 'a .git entry'", "git status", "git stash list",
              "git fetch", "git rebase main", "git gc", "git checkout -b n3", "git init",
              "git init .", "git -C . init", "git worktree add .claude/worktrees/n2",
              "git clone /src/x vendor/x", "git clone /src/x", "git -C sub init",
              "git submodule add /src/x vendor/y", "mkdir -p tests/fx && touch tests/fx/a",
              "touch .git", "echo x >> .git/info/exclude", "mkdir -p .git/hooks",
              "git diff && git log -1", "git init --bare ../scratch.git"]


@pytest.mark.parametrize("line", N8_ALLOWED)
def test_r11_review_2s_allowed_lines_stay_allowed(lin, line):
    for cwd in (lin.member, lin.wt):
        assert ig.check(_bash(line, cwd), lin.env) == {}, (line, cwd)


# ---- fix 2, R12: a recursive copy or move of a folder's contents ---------------------------

R12_LINES = ["cp -R {t}/. suite", "cp -a {t}/. suite", "cp -R {t}/ suite", "cp -r {t}/. suite/",
             "cp -R {t}/.* suite", "cp -R {t}/.g* suite", "mv {t}/.[g]* suite",
             "cp -R -t suite {t}/."]


@pytest.mark.parametrize("line", R12_LINES)
def test_r12_a_folders_contents_bring_no_git_into_a_listed_folder(tmp_path, monkeypatch, line):
    b = _nest(tmp_path, monkeypatch)
    t = _tpl(b, "tmpl", ".git")
    _denied_by_both(b, line.format(t=t), b.code, "by hand")
    _inner_held(b)


@pytest.mark.parametrize("line", R12_LINES)
def test_r12_a_source_with_no_git_passes_and_one_unread_is_denied(tmp_path, monkeypatch, line):
    b = _nest(tmp_path, monkeypatch)
    t = _tpl(b, "tmpl", "x.md")
    assert ig.check(_bash(line.format(t=t), b.code), b.env) == {}, line
    assert _got(b, line.format(t=t) + " '", b.code) is None, line
    if "*" not in line:
        _denied_by_both(b, line.format(t="$T"), b.code, "by hand")
    assert ig.check(_bash(line.format(t=_tpl(b, "other", ".git")).replace("suite", "plain"),
                          b.code), b.env) == {}, line


def test_r12_a_source_that_cannot_be_read_is_denied(tmp_path, monkeypatch):
    b = _nest(tmp_path, monkeypatch)
    t = _tpl(b, "tmpl", "x.md")
    t.chmod(0)
    try:
        if os.access(t, os.R_OK):                          # a superuser reads it anyway
            pytest.skip("the folder stays readable")
        _denied_by_both(b, f"cp -R {t}/. suite", b.code, "by hand")
    finally:
        t.chmod(0o755)


# ---- fix 2, R13: a sequence is expanded too ------------------------------------------------

R13_DENIED = [("tee CLAUDE.m{d..d} < /dev/null", "sub", "CLAUDE.md"),
              ("rm .claude/edit-gate{s..s}", ".", "edit-gates"),
              ("rm -rf .gi{t..t}", ".", ".git"), ("mv .gi{t..t} y", ".", ".git"),
              ("tee n{1..9}.md", "sub", "n7.md"), ("tee n{9..1..2}.md", "sub", "n7.md"),
              ("tee CLAUDE.m{b..f..2}", "sub", "CLAUDE.md"),
              ("tee CLAUDE.m{f..a}", "sub", "CLAUDE.md"),
              ("tee {x,CLAUDE.m{c..e}}", "sub", "CLAUDE.md"),
              ("echo x > n{07..7}.md", "sub", "n7.md"), ("tee n{+7..+7}.md", "sub", "n7.md")]


@pytest.mark.parametrize("line,where,names", R13_DENIED)
def test_r13_a_sequence_is_judged_word_by_word_by_both_readings(lout, line, where, names):
    _w(lout.mlist, LISTED + "sub/n7.md\n")
    _denied_by_both(lout, line, lout.member / where, names)
    assert any(names in w for _, w in sr.loose_targets(line)), line


R13_FORMS = ["x{1..3}", "x{3..1}", "x{-2..1}", "x{1..-2}", "x{+1..3}", "x{-0..2}", "x{9..11}",
             "x{a..c}", "x{c..a}", "x{d..d}", "x{Y..b}", "x{a..C}", "x{1..a}", "x{aa..b}",
             "x{!..#}", "x{1...2}", "x{1..2..}", "x{a,{b..c}}", "x{,{1..2}}", "x{1..2}{a..b}",
             "{1..2}", "x{0..2}y", "'x{1..2}'", "x\\{1..2}",
             "x{1..2}\\}", "x{1..2}}", "{{1..2}"]


R13_ODD = ["x{1..a}", "x{aa..b}", "x{!..#}", "x{1...2}", "x{1..2..}"]   # no sequence form
# A quoted or escaped end or dot (`x{\a..c}`, `x{a'..'c}`) is still read as a sequence:
# bash gives `x{a..c}`; the reading's more words only add targets (build 4's choice).


def test_r13_the_words_as_bin_bash_gives_them():
    import subprocess
    for form in R13_FORMS:
        out = subprocess.run(["/bin/bash", "-c", f"printf '%s\\n' {form}"],
                             capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"},
                             check=True).stdout.splitlines()
        got = _expanded(f"echo {form}")
        assert [w.replace(sr.BRACE_MARK, "") for w in got] == out, form
        assert any(sr.BRACE_MARK in w for w in got) == (form in R13_ODD), form


def test_r13_a_step_and_a_padded_sequence_take_a_newer_bashs_words_too():
    # bash 3.2 leaves a step as it is and pads no number; bash 4 and later expand both
    assert _expanded("echo n{1..10..3}") == ["n1", "n4", "n7", "n10"]
    assert _expanded("echo n{10..1..-4}") == ["n10", "n6", "n2"]
    assert _expanded("echo n{a..e..2}") == ["na", "nc", "ne"]
    assert _expanded("echo n{1..3..0}") == ["n1", "n2", "n3"]
    assert _expanded("echo n{01..3}") == ["n1", "n2", "n3", "n01", "n02", "n03"]
    assert _expanded("echo x{\\a..c}") == ["xa", "xb", "xc"]        # see R13_ODD's note


def test_r13_past_4096_words_by_a_sequence(lout):
    for line in ("rm x{1..5000}", "rm {1..100}{1..100}", "rm {a,b}{1..3000}",
                 "rm x{1..99999999999999}"):
        out = ig.check(_bash(line, lout.member), lout.env)
        assert _decision(out)[0] == "deny", line
        assert "4,096" in _decision(out)[1], line
    assert _decision(ig.check(_bash("rm x{1..64}{1..64}", lout.member), lout.env))[0] is None


def test_r13_a_brace_form_the_readings_cannot_expand_is_refused_where_a_list_is_in_force(
        lout, tmp_path, monkeypatch):
    for line in ("tee CLAUDE.m{d..ee}", "rm .claude/edit-gate{s..1}", "rm -rf .gi{t..tt}"):
        out = ig.check(_bash(line, lout.member / "sub"), lout.env)
        assert _decision(out)[0] == "deny", line
        assert "cannot expand" in _decision(out)[1], line
        got = _got(lout, line + " '", lout.member / "sub")
        assert got is not None and got[1] == ig.FORM, line
    assert ig.check(_bash("echo {d..ee} {1..a}", lout.member), lout.env) == {}
    home = tmp_path / "bare-home"
    home.mkdir()
    env = {"HOME": str(home), "XDG_STATE_HOME": str(tmp_path / "s2"), "PATH": "/usr/bin:/bin"}
    monkeypatch.setenv("HOME", str(home))
    plain = tmp_path / "plain"
    plain.mkdir()
    assert ig.check(_bash("tee CLAUDE.m{d..ee}", plain), env) == {}
