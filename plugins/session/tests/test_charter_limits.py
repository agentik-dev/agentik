"""Row 263. Optional limits warn without changing charter refusals."""
import pytest

from claude_session import charter, rules


OWNER = "- Delay release; covers row 7; by owner, 2026-12-12; until standing"
EVENT = "- Hold edits; covers path lib; by the owner, 2026-12-12, message 12; until review"
OFF = {"priority": {"enabled": False}, "pacing": {"enabled": False}}


def text(*lines):
    return ("## Limits\n" + "\n".join(lines) + "\n\n## While waiting\n- none\n").encode()


@pytest.mark.parametrize("line", [
    "- prose", OWNER.replace("row 7", "session"), OWNER.replace("owner", "worker"),
    OWNER.replace("standing", "review"), OWNER.replace("12-12", "02-30"),
    EVENT.replace("path lib", " "), EVENT.replace("the owner", " "),
    EVENT.replace(", message 12", ""), EVENT.replace("until review", "until "),
])
def test_shape_even_without_priority(line):
    assert any("Limits" in w for w in charter.warnings(text(line), OFF))


def test_mixed_and_repeated_parts():
    for raw in [text(OWNER, "- none"), text(), text(OWNER) + text(EVENT)]:
        assert any("Limits" in w for w in charter.warnings(raw, OFF))


def test_free_scope_and_legacy():
    for raw in (text("- none"), text(OWNER, EVENT, "- No edit; covers draft B; by worker, 2026-11-01; until review"),
                b"## While waiting\n- none\n"):
        assert not charter.warnings(raw, OFF)


def test_open_and_show(tmp_path):
    path = charter.open(tmp_path, "prepare", {}, None)
    initial = path.read_text()
    assert "## Limits\n- none\n\n## Waits on the owner" in initial
    assert charter.read(tmp_path, path)["limits"] == []
    path.write_text(initial.replace("## Limits\n- none", "## Limits\n" + OWNER))
    doc = charter.read(tmp_path, path)
    assert doc["limits"] == [{"line": initial.splitlines().index("## Limits") + 2, "text": OWNER}]
    assert OWNER in charter.show_text({"repos": [doc], "skipped": []})
    path.write_text(initial.replace("## Limits\n- none\n\n", ""))
    assert charter.read(tmp_path, path)["limits"] is None


def test_continuity_rule_is_shared():
    assert "word for word" in rules.WORK


# ---- Review 3's follow-up to B2: a fenced example is no limit and no heading ---------------

FENCE_CASES = {
    "example limit": ("```md\n## Limits\n" + OWNER + "\n```\n", None),
    "example body": ("## Limits\n~~~\n" + OWNER + "\n~~~\n- none\n", []),
    "example heading": ("## Limits\n~~~\n## Other\n~~~\n" + OWNER + "\n", [(5, OWNER)]),
    "inline span": ("```sample```\n## Limits\n" + OWNER + "\n", [(3, OWNER)]),
    "real heading ends": ("## Limits\n" + OWNER + "\n# Later\n- prose\n", [(2, OWNER)]),
}


@pytest.mark.parametrize("label", FENCE_CASES)
def test_fenced_examples_are_no_limits(label):
    body, expected = FENCE_CASES[label]
    raw = (body + "\n## Next act\nRESPAWN: work\n").encode()
    assert charter.limits(raw) == expected
    assert charter.limit_shape(raw) == []


def test_the_three_guides_give_both_endings_and_codex_each_line():
    from pathlib import Path
    root = Path(charter.__file__).resolve().parents[3]
    for rel in ("RUNBOOK.md", "CODEX.md", "plugin/skills/session/SKILL.md"):
        text = (root / rel).read_text()
        assert "`- limit ended: <restriction>; <evidence>`" in text, rel
        assert "`- limit ended: <restriction>; covers <scope>; <evidence>`" in text, rel
    skill = " ".join((root / "plugin/skills/session/SKILL.md").read_text().split())
    assert "In Codex each line gives every step" in skill                     # N3: CHECKPOINT
    assert "In Codex this line too gives every step" in skill                  # N3: EXIT
