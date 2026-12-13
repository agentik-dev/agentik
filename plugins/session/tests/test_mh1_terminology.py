"""Step mh1-terminology-and-guards: standard engineering terminology and anti-metaphor rule."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugin"
SKILL = PLUGIN / "skills" / "session" / "SKILL.md"
COMMANDS = PLUGIN / "commands"


def test_skill_terminology_and_prose_rule():
    text = SKILL.read_text(encoding="utf-8")
    assert "\n## Terminology & Prose Rule\n" in text
    section = text.split("\n## Terminology & Prose Rule\n", 1)[1].split("\n## ", 1)[0]
    for required in (
        "metaphor_budget: 0",
        "session",
        "handoff",
        "task",
        "spec",
        "message",
        "status bar",
        "test queue",
        "charter",
        "line",
        "gate",
        "U+2014",
    ):
        assert required in section, required
    for banned_prose in ("window", "door", "seat", "sitting"):
        assert banned_prose in section, banned_prose
    assert "\u2014" not in text


def test_commands_clarify_plain_synonyms_and_keep_bounds():
    expectations = {
        "checkpoint.md": ("session handoff", "session"),
        "profile.md": ("session handoff", "session"),
        "gate.md": ("test and merge queue", "session"),
    }
    for name, terms in expectations.items():
        path = COMMANDS / name
        text = path.read_text(encoding="utf-8")
        assert "\u2014" not in text
        assert len(text.splitlines()) < 30
        flat = " ".join(text.split())
        for term in terms:
            assert term in flat, (name, term)


def test_plugin_description_bytes_within_ceiling():
    script = ROOT / "scripts" / "plugin-description-bytes"
    proc = subprocess.run(
        [sys.executable, str(script), str(PLUGIN)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    last = proc.stdout.strip().splitlines()[-1]
    assert " of 1024 B" in last, proc.stdout
    used = int(last.split()[1])
    assert used <= 1024, proc.stdout
