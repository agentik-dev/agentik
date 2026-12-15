"""Row eg5-expect-hosts R6 (the owner's ruling on D5): a git line that overwrites a gated path
(`reset`, `checkout`, `restore`, `switch -f`, `stash`, `revert`) is refused, by both readings,
in a checkout and in its worktree. A verb whose written paths the gate cannot name from the line
(a whole-tree reset, a stash, a revert, a folder or glob pathspec) is refused where a list in
force there gates, or may gate, a file under the folder git writes."""
from __future__ import annotations

import pytest

from claude_session import instructionguard as ig, shellreader
from test_eg5_main_union import _git, box  # noqa: F401 - the fixture
from test_g2b_gates import _bash, _decision

REFUSED = [
    "git reset --hard", "git reset --hard HEAD~1", "git reset --merge", "git reset --keep HEAD",
    "git checkout -- CLAUDE.md", "git checkout HEAD~1 -- CLAUDE.md", "git checkout HEAD CLAUDE.md",
    "git checkout CLAUDE.md", "git checkout -- .", "git checkout -f main", "git checkout --force feat",
    "git checkout -- docs", "git checkout main -- docs/a.md", "git checkout -p",
    "git restore CLAUDE.md", "git restore --source=HEAD~1 CLAUDE.md", "git restore -s HEAD docs/a.md",
    "git restore .", "git restore --staged --worktree CLAUDE.md", "git restore -W -- docs",
    "git switch -f main", "git switch --discard-changes feat", "git switch --force feat",
    "git stash", "git stash push -m wip", "git stash -u", "git stash pop", "git stash apply",
    "git stash save x", "git revert HEAD", "git revert --no-commit HEAD",
    "bash -c 'git reset --hard'", "true && git stash", "git -c a.b=c reset --hard",
]
PASSED = [
    "git reset", "git reset --soft HEAD~1", "git reset HEAD -- CLAUDE.md", "git reset -q",
    "git checkout -b n3", "git switch main", "git switch -c n4", "git checkout -- src/x.py",
    "git restore src/x.py", "git restore --staged CLAUDE.md", "git restore -- src",
    "git stash list", "git stash show -p", "git stash drop", "git revert --quit",
    "git status", "git log -1", "git commit -m 'git reset --hard'",
]


@pytest.mark.parametrize("line", REFUSED)
def test_r6_a_git_line_that_overwrites_a_gated_path_is_refused(box, line):
    for cwd in (box.member, box.wt):
        dec, why = _decision(ig.check(_bash(line, cwd), box.env))
        assert dec == "deny", (line, cwd)


@pytest.mark.parametrize("line", PASSED)
def test_r6_a_git_line_that_writes_no_gated_path_passes(box, line):
    for cwd in (box.member, box.wt):
        assert ig.check(_bash(line, cwd), box.env) == {}, (line, cwd)


def test_r6_a_whole_tree_verb_names_the_list_and_the_verb(box):
    dec, why = _decision(ig.check(_bash("git reset --hard", box.wt), box.env))
    assert dec == "deny"
    assert "git reset" in why and str(box.wt / ".claude" / "edit-gates") in why


def test_r6_by_dash_c_and_after_cd_from_another_folder(box):
    for line in (f"git -C {box.wt} reset --hard", f"cd {box.wt} && git stash",
                 f"git -C {box.member} checkout -- CLAUDE.md",
                 f"git --git-dir={box.member}/.git --work-tree={box.wt} reset --hard",
                 f"git --work-tree {box.wt} checkout -- CLAUDE.md"):
        assert _decision(ig.check(_bash(line, box.root), box.env))[0] == "deny", line


def test_r6_the_worktrees_list_gone_mains_patterns_still_refuse(box):
    box.wlist.unlink()
    for line in ("git reset --hard", "git checkout -- CLAUDE.md", "git restore docs/a.md"):
        assert _decision(ig.check(_bash(line, box.wt), box.env))[0] == "deny", line


def test_r6_a_repository_with_no_list_passes(box):
    plain = box.root / "plain"
    plain.mkdir()
    _git(plain, "init", "-q", "-b", "main")
    for line in ("git reset --hard", "git stash", "git checkout -- CLAUDE.md", "git revert HEAD"):
        assert ig.check(_bash(line, plain), box.env) == {}, line


def test_r6_the_readings_public_lists_are_unchanged():
    assert shellreader.loose_targets("git -C sub rm -q x; git checkout HEAD -- y") == [
        ("remove", "sub/x"), ("remove", "y")]
    assert shellreader.bash_targets("git reset --hard; git checkout HEAD -- y", "/w", {}) == [
        ("remove", "/w/y")]
