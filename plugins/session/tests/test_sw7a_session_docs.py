"""Wish-list rows n95, n511 and n524: the README's source says what the loop, the guard read
and a launched `start` do. The README follows it through `make readme`; the check's freshness
line holds the two together."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "design" / "readme" / "source.md"
sys.path.insert(0, str(ROOT / "plugin" / "lib"))

from claude_session import unattended  # noqa: E402

NUMBERS = {1: "one", 2: "two", 3: "three"}


def section(title: str) -> str:
    text = SOURCE.read_text()
    m = re.search(r"^## " + re.escape(title) + r"\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    assert m, title
    return m.group(1)


def test_n95_the_loop_section_says_acceptance_lines_continuations_and_effort():
    loop = section("The unattended loop")
    assert "acceptance lines" in loop
    assert "continuation" in loop
    assert "`--effort`" in loop and "`effort`" in loop and "`builder`" in loop
    assert "`%s`" % unattended.BUILDER_EFFORT in loop
    assert "%s at most" % NUMBERS[unattended.CONTINUATIONS] in loop
    assert "red `acceptance`" in loop


def test_n511_the_hook_line_names_the_guard_read():
    hooks = [ln for ln in section("Commands and skills").splitlines()
             if ln.startswith("Hooks (")]
    assert len(hooks) == 1
    assert "`agentik session guard`" in hooks[0]
    assert "refused" in hooks[0] and "arms each" in hooks[0]


def test_n524_start_restarts_at_a_respawn_close_under_the_launcher():
    start = [ln for ln in section("Profiles").splitlines()
             if ln.startswith("- `agentik session start <profile>`")]
    assert len(start) == 1
    line = start[0]
    assert "launcher" in line and "RESPAWN" in line and "`run.prompt`" in line
    assert "`--no-launcher`" in line
    assert "`CLAUDE_SESSION_DEPTH`" in line
