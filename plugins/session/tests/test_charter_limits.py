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
