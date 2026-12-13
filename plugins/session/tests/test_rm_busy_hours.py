"""Packet rm-busy-hours: the busy-hours schedule goes. No `demand` is written (R1), a `none`
admit answers with no `band` (R2), `status` prints no schedule words (R3), and the module, the
shipped file and doctor's row are gone while a user's leftover file is ignored (R4). The status
lines keep the word `band`. Every state here is made up, under the per-test temp HOME conftest
gives."""
from __future__ import annotations

import importlib.util
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from importlib import resources
from pathlib import Path

import pytest

from claude_session import admission, cli, doctor, hooks, resolver

ROOT = Path(__file__).resolve().parent.parent
UTC = timezone.utc
NOW = datetime(2026, 10, 30, 20, 0, tzinfo=UTC)
WEEK = datetime(2026, 11, 6, 21, 0, tzinfo=UTC)
SID = "rmbh-sess-0000-1111"
ASK = {"subagentType": "general-purpose", "model": "opus", "parentModel": "claude-opus-5-5",
       "background": True, "fork": False, "tool_use_id": "toolu_9", "rateLimits": None, "resume": False}
OLD_DEMAND = {"band": "avoid", "until": "2099-01-01T00:00:00+00:00",
              "next": {"good": "2099-01-01T06:00:00+00:00", "best": "2099-01-01T03:00:00+00:00"}}


def iso(t: datetime) -> str:
    return t.astimezone(UTC).isoformat(timespec="seconds")


def reading(minutes_ago: float, p7: float) -> dict:
    return {"ts": iso(NOW - timedelta(minutes=minutes_ago)), "session": SID, "kind": "reading",
            "rateLimits": [{"kind": "seven_day", "percentUsed": p7, "resetsAt": iso(WEEK)}]}


def none_rows() -> list:
    """A `none` login: the week up a whole point over 30 minutes with no five-hour entry."""
    return [reading(61, 61), reading(45, 61), reading(30, 62)]


def ledger(rows) -> None:
    d = admission.directory(os.environ)
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    (d / admission.LEDGER).write_text("".join(json.dumps(r) + "\n" for r in rows))


def write_band(b: dict) -> None:
    d = admission.directory(os.environ)
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    (d / admission.BAND).write_text(json.dumps(b))


def leftover() -> Path:
    """A user's bands file from an older version, at `~/.config/agentik/session/bands.yaml`,
    one that version's doctor warned on."""
    p = Path(os.environ["HOME"]) / ".config" / "agentik" / "session" / "bands.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("tz: [\n")
    return p


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            rc = cli.main(list(argv))
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else 1
    return rc, out.getvalue(), err.getvalue()


@pytest.fixture
def metered(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    monkeypatch.delenv("CLAUDE_SESSION_CONFIG", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    repo = tmp_path / "repo"
    repo.mkdir()
    e = dict(os.environ)
    hooks.session_start({"session_id": SID, "cwd": str(repo)}, e)
    hooks.post_tool_use({"session_id": SID, "transcript_path": str(ROOT / "tests/fixtures/meter/under-80.jsonl")}, e)
    return resolver.session_dir(resolver.state_dir(e), SID)


def _demand_anywhere(b) -> bool:
    if not isinstance(b, dict):
        return False
    return "demand" in b or any(_demand_anywhere(v) for v in (b.get("accounts") or {}).values())


# ---- R1: `demand` is no longer written; an older band.json with one still reads ----------

def test_r1_admit_and_record_write_no_demand(monkeypatch):
    seen = []
    real_decide, real_write = admission.decide, admission._write_band
    monkeypatch.setattr(admission, "decide", lambda *a, **k: seen.append(a[4]) or real_decide(*a, **k))
    monkeypatch.setattr(admission, "_write_band", lambda d, now, s, env: seen.append(s) or real_write(d, now, s, env))
    ledger(none_rows())
    answer = admission.admit(SID, json.dumps(ASK), os.environ, NOW)
    assert answer["window"] == "none"
    b = admission.read_band(os.environ)
    assert b["window"] == "none" and not _demand_anywhere(b)
    admission.record(SID, json.dumps({"kind": "end"}), os.environ, NOW)
    assert not _demand_anywhere(admission.read_band(os.environ))
    assert len(seen) == 3 and not any("demand" in s for s in seen)
    assert not hasattr(admission, "_demand_once")


def test_r1_a_band_json_an_older_version_wrote_with_demand_still_reads():
    b = {"window": "none", "P7": 62, "until": iso(WEEK), "bound": "seven_day", "running": 3,
         "mode": "observe", "at": iso(NOW), "demand": OLD_DEMAND,
         "accounts": {"k": {"window": "none", "P7": 62, "demand": OLD_DEMAND}}, "sessions": {SID: "k"}}
    write_band(b)
    got = admission.read_band(os.environ)
    assert got == b
    plain = {k: v for k, v in b.items() if k not in ("demand", "accounts", "sessions")}
    assert admission.band_line(got, NOW) == admission.band_line(plain, NOW)
    assert admission.band_line(got, NOW).startswith("no 5h window · 7d 62% · week resets Fri 21:00")


# ---- R2: a `none` admit answers with no `band` and no schedule notes ----------------------

def test_r2_a_none_answer_has_no_band_key():
    leftover()
    ledger(none_rows())
    answer = admission.admit(SID, json.dumps(ASK), os.environ, NOW)
    assert answer["window"] == "none"
    assert set(answer) == {"verdict", "mode", "text", "peak", "window", "resume_at"}


# ---- R3: status prints no schedule words; --json keeps `band: {window}` alone ------------

def test_r3_status_prints_no_schedule_line(metered):
    rc, plain, _ = run("status")
    assert rc == 0
    write_band({"window": "none", "at": iso(datetime.now(UTC)), "mode": "observe", "demand": OLD_DEMAND})
    rc, out, _ = run("status")
    assert rc == 0 and out.startswith(plain)
    assert not any(line.startswith("band:") for line in out.splitlines())
    assert "avoid" not in out and "next good" not in out


def test_r3_status_json_has_no_band_demand(metered):
    plain = json.loads(run("status", "--json")[1])
    assert "band" not in plain
    write_band({"window": "none", "demand": OLD_DEMAND})
    got = json.loads(run("status", "--json")[1])
    assert got["band"] == {"window": "none"}
    write_band({"window": "five_hour", "P": None, "ceiling": None, "demand": OLD_DEMAND})
    assert json.loads(run("status", "--json")[1])["band"] == {"window": "five_hour"}


def test_r3_the_schedule_s_words_are_gone_and_draws_week_stays():
    for name in ("band_status", "_band_when", "_band_base", "_band_to"):
        assert not hasattr(admission, name), name
    assert admission.draws_week({"window": "none"})


# ---- R4: the module, the shipped file and doctor's row go; a leftover file is ignored ----

def test_r4_no_module_no_shipped_file_no_package_data():
    assert importlib.util.find_spec("claude_session.demand") is None
    assert not (resources.files("claude_session") / "bands.yaml").is_file()
    assert "bands.yaml" not in (ROOT / "pyproject.toml").read_text()
    assert not hasattr(doctor, "_check_bands")


def test_r4_a_leftover_user_file_is_ignored_by_doctor_and_status(metered, tmp_path):
    e = {**os.environ, "PATH": str(tmp_path)}
    clean = [(c.name, c.detail) for c in doctor.run(e, tmp_path).checks]
    rc0, plain, _ = run("status")
    leftover()
    rep = doctor.run(e, tmp_path)
    assert [(c.name, c.detail) for c in rep.checks] == clean
    assert not any("bands" in c.name or "bands" in str(c.detail) for c in rep.checks)
    rc, out, err = run("status")
    assert (rc, out) == (rc0, plain) and "bands" not in out + err
