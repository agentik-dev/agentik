"""Row eg5-expect-hosts R6 (the owner's ruling on D5): the edit gate judges a file of a checkout
or a worktree against the union of the list on disk and `refs/heads/main:.claude/edit-gates`,
read from the common directory's object store with no process spawned, so replacing a
worktree's list on disk never drops a pattern of `main`. Every repository is a scratch one,
made with `git -C <folder> init` and `git worktree add` under the test's own temp folder."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from claude_session import instructionguard as ig, mainlist
from test_g2b_gates import _decision, _payload

LIST = "# what main gates\nCLAUDE.md\ndocs/**\n"


def _git(folder, *words, check=True):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull})
    return subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t",
                           "-c", "commit.gpgsign=false", *words],
                          env=env, check=check, capture_output=True)


@pytest.fixture
def box(tmp_path, monkeypatch):
    """A member checkout on `main` with a committed list, and a worktree of it at
    `<member>/.claude/worktrees/w1` on its own branch."""
    root = Path(os.path.realpath(tempfile.mkdtemp(prefix="union-", dir=tmp_path)))

    class B:
        pass
    b = B()
    b.root = root
    b.home = tmp_path / "home"
    b.home.mkdir()
    b.env = {"HOME": str(b.home), "PATH": "/usr/bin:/bin"}
    monkeypatch.setenv("HOME", str(b.home))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    b.member = root / "member"
    b.member.mkdir()
    _git(b.member, "init", "-q", "-b", "main")
    (b.member / ".claude").mkdir()
    b.mlist = b.member / ".claude" / "edit-gates"
    b.mlist.write_text(LIST)
    (b.member / "CLAUDE.md").write_text("member\n")
    _git(b.member, "add", ".claude/edit-gates", "CLAUDE.md")
    _git(b.member, "commit", "-q", "-m", "the list")
    b.wt = b.member / ".claude" / "worktrees" / "w1"
    _git(b.member, "worktree", "add", "-q", "-b", "feat", str(b.wt))
    b.wlist = b.wt / ".claude" / "edit-gates"
    yield b
    shutil.rmtree(root, ignore_errors=True)


def _shown(folder, spec="main:.claude/edit-gates"):
    return _git(folder, "show", spec).stdout


# ---- the reader ------------------------------------------------------------------------------

def test_the_reader_gives_mains_list_from_loose_objects(box):
    got, why = mainlist.main_list(str(box.wt))
    assert why is None and got == _shown(box.member) == LIST.encode()
    assert mainlist.main_list(str(box.member)) == (LIST.encode(), None)


def test_the_reader_follows_deltas_in_a_pack_and_packed_refs(box):
    text = LIST
    for n in range(12):                   # versions close enough for git to store as deltas
        text += f"area{n}/**\n"
        box.mlist.write_text(text)
        _git(box.member, "commit", "-q", "-am", f"v{n}")
    _git(box.member, "repack", "-a", "-d", "-f", "--depth=50", "--window=50", "-q")
    _git(box.member, "pack-refs", "--all")
    _git(box.member, "prune")
    objects = box.member / ".git" / "objects"
    assert not [p for p in objects.iterdir() if len(p.name) == 2], "loose objects remain"
    assert not (box.member / ".git" / "refs" / "heads" / "main").exists()
    got, why = mainlist.main_list(str(box.wt))
    assert why is None and got == _shown(box.member) == text.encode()


def test_the_reader_reads_a_sha256_repository(box):
    r = box.root / "sha256"
    r.mkdir()
    if _git(r, "init", "-q", "-b", "main", "--object-format=sha256", check=False).returncode:
        pytest.skip("this git makes no sha256 repository")
    (r / ".claude").mkdir()
    (r / ".claude" / "edit-gates").write_text(LIST)
    _git(r, "add", ".claude/edit-gates")
    _git(r, "commit", "-q", "-m", "x")
    assert mainlist.main_list(str(r)) == (LIST.encode(), None)


def test_no_main_and_no_list_in_main_count_nothing(box):
    other = box.root / "other"
    other.mkdir()
    _git(other, "init", "-q", "-b", "trunk")
    (other / "x").write_text("x\n")
    _git(other, "add", "x")
    _git(other, "commit", "-q", "-m", "x")
    assert mainlist.main_list(str(other)) == (None, None)
    _git(other, "branch", "main")
    assert mainlist.main_list(str(other)) == (None, None)       # main holds no list
    assert mainlist.main_list(str(box.root)) == (None, None)    # no repository at all


def test_a_missing_object_is_a_failed_read(box):
    blob = _git(box.member, "rev-parse", "main:.claude/edit-gates").stdout.decode().strip()
    (box.member / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
    got, why = mainlist.main_list(str(box.wt))
    assert got is None and why and blob in why


# ---- the union -------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["emptied", "removed", "comments"])
def test_a_worktrees_list_replaced_on_disk_keeps_mains_patterns(box, how):
    f = box.wt / "CLAUDE.md"
    d = box.wt / "docs" / "a.md"
    assert ig.gated(str(f), box.env) and ig.gated(str(d), box.env)
    if how == "emptied":
        box.wlist.write_text("")
    elif how == "removed":
        box.wlist.unlink()
    else:
        box.wlist.write_text("# nothing here\n")
    assert ig.gated(str(f), box.env), how
    assert ig.gated(str(d), box.env), how
    assert not ig.gated(str(box.wt / "src" / "x.py"), box.env)
    out = ig.check(_payload("Edit", f, cwd=box.wt), box.env)
    assert _decision(out)[0] == "deny"


def test_the_main_checkouts_own_list_emptied_keeps_mains_committed_patterns(box):
    box.mlist.write_text("")
    assert ig.gated(str(box.member / "CLAUDE.md"), box.env)


def test_a_pattern_the_worktree_adds_counts_too(box):
    box.wlist.write_text(LIST + "SPEC.md\n")
    assert ig.gated(str(box.wt / "SPEC.md"), box.env)
    assert not ig.gated(str(box.member / "SPEC.md"), box.env)


def test_mains_list_past_the_cap_gates_every_file_under_the_top(box):
    box.mlist.write_text("CLAUDE.md\n" + "#" * (ig.LIST_CAP + 10) + "\n")
    _git(box.member, "commit", "-q", "-am", "padded")
    box.wlist.write_text("")
    box.mlist.write_text("CLAUDE.md\n")
    p = str(box.wt / "src" / "x.py")
    assert ig.gated(p, box.env)
    assert not ig.gated(p, box.env, over=False)
    out = ig.check(_payload("Edit", box.wt / "src" / "x.py", cwd=box.wt), box.env)
    dec, why = _decision(out)
    assert dec == "deny" and str(ig.LIST_CAP) in why.replace(",", "")


def test_mains_list_that_cannot_be_read_fails_closed(box):
    blob = _git(box.member, "rev-parse", "main:.claude/edit-gates").stdout.decode().strip()
    (box.member / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
    assert ig.gated(str(box.wt / "src" / "x.py"), box.env)
    out = ig.check(_payload("Edit", box.wt / "src" / "x.py", cwd=box.wt), box.env)
    dec, why = _decision(out)
    assert dec == "deny" and "cannot be read" in why


def test_the_union_spawns_no_process(box, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("the edit gate spawned a process")
    monkeypatch.setattr(subprocess, "Popen", boom)
    monkeypatch.setattr(os, "posix_spawn", boom, raising=False)
    box.wlist.write_text("")
    assert ig.gated(str(box.wt / "CLAUDE.md"), box.env)
