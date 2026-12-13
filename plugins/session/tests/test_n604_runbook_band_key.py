"""Wish-list row n604 (rm-busy-hours review 1 N3): the RUNBOOK names every login whose
`status --json` keeps `band: {window}`, the ones `admission.draws_week` takes, not the `none`
one alone. Reads RUNBOOK.md only.
"""
from pathlib import Path

from claude_session import admission

RUNBOOK = Path(__file__).resolve().parent.parent / "RUNBOOK.md"


def test_the_runbook_names_the_week_only_five_hour_login_too():
    line = next(ln for ln in RUNBOOK.read_text(encoding="utf-8").splitlines()
                if "keeps `band: {window}`" in ln)
    assert "draws_week" in line and "`none` login" in line and "`five_hour`" in line, line
    assert admission.draws_week({"window": "five_hour", "P": None, "ceiling": None})
    assert admission.draws_week({"window": "none"})
    assert not admission.draws_week({"window": "five_hour", "P": 23, "ceiling": 97})
