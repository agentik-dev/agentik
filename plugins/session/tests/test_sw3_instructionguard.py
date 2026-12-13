"""Row sw3-instructionguard: the strict reading's credit against the loose reading's targets.

A strict word cancels a loose target only where both name one file the same way: a relative
word in the folder the strict reading read it in, and a run of pieces (a word with a blank)
only in the strict word's folder. Each line below writes a gated file in bash; the strict
reading missed that write before sw2a's n174 fix (`<(echo a)#c` read to it as a comment), so
the loose reading was the one that had to see it; since that fix the strict reading reads it."""
from __future__ import annotations

import os

import pytest

from claude_session import hooks
from test_g2b_gates import _bash, _decision, box  # noqa: F401  (the fixture)


@pytest.fixture
def here(box):  # noqa: F811
    """A folder outside the checkout, with two folders of its own."""
    h = box.tmp / "box"
    (h / "sub").mkdir(parents=True)
    (h / "notes").mkdir()
    (box.repo / "notes").mkdir()
    return h


def _answer(box, line, cwd):  # noqa: F811
    out = hooks.pre_tool_use(_bash(line, cwd), box.env)
    return _decision(out)


def _denied(box, line, cwd, path):  # noqa: F811
    decision, reason = _answer(box, line, cwd)
    assert decision == "deny", line
    assert "`" + os.path.normpath(str(path)) + "`" in reason, (line, reason)


# ---- n179: a strict word the loose reading never lists is no credit ----------------------

def test_n179_an_absolute_strict_word_does_not_cancel_a_relative_loose_one(box, here):  # noqa: F811
    line = (f"python3 -c \"open('{here}/CLAUDE.md','w')\"; cd {box.repo}; "
            "cat <(echo a)#c; cp a CLAUDE.md")
    _denied(box, line, here, box.repo / "CLAUDE.md")


# ---- n189: the credit is keyed by the folder as well as the path ---------------------------

def test_n189_as_worded_is_denied(box, here):  # noqa: F811
    line = (f"time -p if cd sub; then :; fi; : > ../CLAUDE.md; cd {box.repo} && "
            "bash -lc 'cp a CLAUDE.md'")
    _denied(box, line, here, box.repo / "CLAUDE.md")


def test_n189_a_word_read_in_another_folder_does_not_cancel(box, here):  # noqa: F811
    line = (f"if cd sub; then :; fi; : > ../CLAUDE.md; cd {box.wt}; "
            "cat <(echo a)#c; cp a CLAUDE.md")
    _denied(box, line, here, box.wt / "CLAUDE.md")


# ---- review 2, F1: n190's root through five redirection spellings --------------------------
# bash writes `<repo>/CLAUDE.md` for each line. Before sw2a's n174 fix the strict reading
# missed the `tee` (`<(echo a)#c` read as a comment) and each line passed, since `_spent` keys
# a run by its path alone (n190, its own row). With n174 fixed the strict reading reads the
# `tee` whole, so each line is denied; `_spent`'s keying stays open for a strict miss of
# another shape.

F1_HEADS = ["cd notes; echo x >| \"{x}\"",
            "cd notes; echo x > \"{repo}/notes/a\"\" CLAUDE.md\"",
            "cd notes; echo x > \"{repo}/notes/a \"CLAUDE.md",
            "cd notes; echo x > {repo}/notes/a\\ CLAUDE.md",
            "cd notes; echo x >& \"{x}\"",
            "cd notes; bash -c \"echo x > \\\"{x}\\\"\""]


@pytest.mark.parametrize("head", F1_HEADS)
def test_review_2_f1_a_redirection_spelling_with_a_hidden_tee_is_denied(box, here, head):  # noqa: F811
    x = f"{box.repo}/notes/a CLAUDE.md"
    line = (head.format(repo=box.repo, x=x) +
            f"; cd {box.repo}; cat <(echo a)#c; tee {box.repo}/notes/a CLAUDE.md")
    _denied(box, line, box.repo, box.repo / "CLAUDE.md")


# ---- what the credit still passes ----------------------------------------------------------

PASS = ["cd notes; cp a CLAUDE.md", "cd notes; cp a ./CLAUDE.md", "cd notes; cp a \"CLAUDE.md\"",
        "cd notes && tee \"x CLAUDE.md\" < a",
        "cd notes; echo x > \"{repo}/notes/x CLAUDE.md\"",
        "cd notes; tee \"{repo}/notes/x CLAUDE.md\" < a", "cp a notes/CLAUDE.md",
        "cd {repo}/notes; cp a CLAUDE.md", "cd notes; tee 'x CLAUDE.md' < a; cd ..; cp a b"]

# review 1, F1: a `cd` the loose reading does not follow, before a quoted absolute word with a
# blank; each passed at the pin and must pass still
PASS += ["(cd notes; tee \"{repo}/notes/x CLAUDE.md\" < a)",
         "D=notes; cd $D; tee \"{repo}/notes/x CLAUDE.md\" < a",
         "cd \"$PWD/notes\"; tee \"{repo}/notes/x CLAUDE.md\" < a",
         "if cd notes; then tee \"{repo}/notes/x CLAUDE.md\" < a; fi",
         "cd -P notes; tee \"{repo}/notes/x CLAUDE.md\" < a",
         "if cd notes; then tee \"{repo}/notes/old AGENTS.md\" < a; fi",
         "while cd notes; do tee \"{repo}/notes/x CLAUDE.md\" < a; break; done",
         "{{ cd notes; tee \"{repo}/notes/x CLAUDE.md\" < a; }}",
         "(cd notes; echo x > \"{repo}/notes/x CLAUDE.md\"; tee \"{repo}/notes/x CLAUDE.md\" < a)"]

# review 2, F2: text like a redirection inside a quoted argument; each passed at the pin
PASS += ["git commit -m 'redirect > \"notes/x CLAUDE.md\"'; touch notes/x; tee \"notes/x CLAUDE.md\" < a",
         "echo 'a > \"notes/x CLAUDE.md\"'; cp a notes/x; tee \"notes/x CLAUDE.md\" < a",
         "echo x > notes/x; tee \"notes/x CLAUDE.md\" < a; echo '> \"notes/x CLAUDE.md\"'",
         "tee \"notes/x CLAUDE.md\" notes/x < a; echo '> \"notes/x CLAUDE.md\"'"]


@pytest.mark.parametrize("line", PASS)
def test_a_line_the_strict_reading_reads_whole_still_passes(box, here, line):  # noqa: F811
    assert _answer(box, line.format(repo=box.repo), box.repo) == (None, None), line
