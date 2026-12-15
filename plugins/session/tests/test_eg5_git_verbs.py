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


# ---- R12 F4: bundled flags, a long flag's unique prefix, an alias of `-c`; else refused -------

REFUSED_F4 = [
    "git reset --har", "git reset --ha HEAD~1", "git reset --mer", "git reset --kee",
    "git checkout -qf feat", "git checkout -fq feat", "git switch -qf feat", "git switch -fq feat",
    "git checkout --forc feat", "git checkout --fo feat", "git switch --disc feat",
    "git switch --dis feat", "git switch --forc feat", "git switch -qm feat",
    "git restore --staged --worktre CLAUDE.md", "git restore --stag --work CLAUDE.md",
    "git restore -qW CLAUDE.md", "git restore -Ss HEAD -W CLAUDE.md",
    "git -c alias.r='reset --hard' r", "git -c alias.co='checkout -f' co feat",
    "git -c Alias.R=stash r", "git -c alias.r='checkout --' r CLAUDE.md",
    "git -c alias.a='-c x.y=z reset --hard' a", "git -c alias.b=a -c alias.a='reset --hard' b",
    "git -c alias.r='!git reset --hard' r", "git -c alias.x=x x",
    "git --config-env=alias.r=V r", "git --config-env alias.r=V r",
    "git reset --frobnicate", "git checkout --frobnicate feat", "git switch --zzz feat",
    "git restore --zzz CLAUDE.md", "git checkout -qz feat", "git reset --re",
]
PASSED_F4 = [
    "git reset --sof HEAD~1", "git reset -q --soft", "git reset --mix", "git checkout -qb n5",
    "git checkout -qbn6", "git switch -qc n7", "git switch --cre n8", "git switch --det main",
    "git restore --stag CLAUDE.md", "git restore -qS CLAUDE.md", "git -c alias.st=status st",
    "git -c alias.r='reset --hard' status",
]   # `git -c alias.r='reset --soft' r` is refused: the loose reading cannot split the alias


@pytest.mark.parametrize("line", REFUSED_F4)
def test_r12_f4_a_bundled_abbreviated_or_aliased_verb_is_refused(box, line):
    for cwd in (box.member, box.wt):
        dec, why = _decision(ig.check(_bash(line, cwd), box.env))
        assert dec == "deny", (line, cwd)


@pytest.mark.parametrize("line", PASSED_F4)
def test_r12_f4_the_same_spellings_that_write_no_gated_path_pass(box, line):
    for cwd in (box.member, box.wt):
        assert ig.check(_bash(line, cwd), box.env) == {}, (line, cwd)


def test_r12_f4_the_reader_resolves_what_git_resolves():
    over = shellreader.git_overwrites
    assert over(["reset", "--har"])[3] and not over(["reset", "--sof"])[3]
    assert over(["checkout", "-qf", "feat"]) == ([], ["feat"], [], True)
    assert over(["restore", "--stag", "--worktre", "CLAUDE.md"]) == ([], ["CLAUDE.md"], [], False)
    assert over(["restore", "--stag", "CLAUDE.md"]) == ([], [], [], False)
    assert over(["checkout", "-qbn6"]) == ([], [], [], False)
    assert over(["-c", "alias.r=reset --hard", "r"])[3]
    assert over(["-C", "sub", "-c", "alias.r=reset --hard", "r"])[0] == ["sub"]
    assert over(["reset", "--m"])[3]          # `--merge` or `--mixed`: git refuses, so does the reader


def test_r6_the_readings_public_lists_are_unchanged():
    assert shellreader.loose_targets("git -C sub rm -q x; git checkout HEAD -- y") == [
        ("remove", "sub/x"), ("remove", "y")]
    assert shellreader.bash_targets("git reset --hard; git checkout HEAD -- y", "/w", {}) == [
        ("remove", "/w/y")]



# ---- R19 (review 2 G1): a forced checkout that makes a branch overwrites the tree too ----------

REFUSED_R19 = [
    "git checkout -f -b n9", "git checkout -fbn9", "git checkout -f -B n9",
    "git checkout -f --orphan n9", "git checkout -f -b n9 main", "git checkout -b n9 -f",
    "git checkout --force -B n9", "git checkout --forc -b n9", "git checkout -qfB n9",
    "git checkout -f --orph n9", "git checkout --merge -b n9", "git checkout -m --orphan=n9",
]


@pytest.mark.parametrize("line", REFUSED_R19)
def test_r19_a_forced_checkout_that_makes_a_branch_is_refused(box, line):
    for cwd in (box.member, box.wt):
        dec, why = _decision(ig.check(_bash(line, cwd), box.env))
        assert dec == "deny", (line, cwd)


def test_r19_the_reader_reads_it_as_a_whole_tree_write():
    over = shellreader.git_overwrites
    for line in REFUSED_R19:
        assert over(line.split()[1:])[3], line
    assert not over(["checkout", "-b", "n9"])[3] and not over(["checkout", "--orphan", "n9"])[3]
    assert not over(["checkout", "-qB", "n9", "main"])[3]


# ---- R20 (review 2 N5): `git switch --orphan` empties the tree, the gated files with it --------

REFUSED_R20 = ["git switch --orphan n9", "git switch --orph n9", "git switch -q --orphan=n9"]


@pytest.mark.parametrize("line", REFUSED_R20)
def test_r20_an_orphan_switch_is_refused(box, line):
    for cwd in (box.member, box.wt):
        dec, why = _decision(ig.check(_bash(line, cwd), box.env))
        assert dec == "deny", (line, cwd)


def test_r20_the_reader_reads_it_as_a_whole_tree_write():
    over = shellreader.git_overwrites
    for line in REFUSED_R20:
        assert over(line.split()[1:])[3], line
    assert not over(["switch", "-c", "n9"])[3] and not over(["switch", "--no-orphan", "main"])[3]
