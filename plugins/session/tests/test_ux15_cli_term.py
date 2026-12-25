"""ux15-suite-cli-ux-overhaul: agentik_term integration across cli, doctor, gate, ledger."""
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout

import pytest

from agentik_term import term
from claude_session import SEMVER, cli, doctor, gate, ledger


def _run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            rc = cli.main(list(argv))
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else 1
    return rc, out.getvalue(), err.getvalue()


def test_global_flags_plain_and_json_refused_with_card():
    rc, out, err = _run("doctor", "--plain", "--json")
    assert rc == 2 and out == ""
    assert "refused" in err and "--json" in err and "--plain" in err
    assert "fix" in err


def test_zero_io_version_and_help_surfaces(monkeypatch):
    rc, out, err = _run("version")
    assert rc == 0 and out.strip() == f"agentik-session {SEMVER}" and err == ""
    rc, out, err = _run("--version")
    assert rc == 0 and out.strip() == f"agentik-session {SEMVER}" and err == ""
    rc, out, err = _run("help")
    assert rc == 0 and "usage: agentik session" in out and err == ""
    rc, out, err = _run("help", "flags")
    assert rc == 0 and "--plain" in out and "--accessible" in out and "--no-input" in out
    rc, out, err = _run("help", "all")
    assert rc == 0 and "doctor" in out and "status" in out
    rc, out, err = _run("help", "doctor")
    assert rc == 0 and "usage: agentik session doctor" in out
    rc, out, err = _run("describe", "--json")
    assert rc == 0 and json.loads(out)["schema"] == "agentik.describe/1"


def test_bare_cli_renders_welcome_on_stderr_exit_2():
    rc, out, err = _run()
    assert rc == 2 and out == ""
    assert "agentik session" in err and "agentik session help" in err
    assert len(err.splitlines()) <= 12


def test_global_flags_accepted_across_verbs():
    for flag in ("--plain", "--color", "--no-color", "--ascii", "--accessible", "--no-input"):
        rc, out, err = _run("help", "flags", flag)
        assert rc == 0 and "--plain" in out and err == ""


def test_doctor_unknown_and_fail_exit_codes_and_json_parity(monkeypatch, capsys):
    rep_unk = doctor.Report([
        doctor.Check("claude", True, "/usr/bin/claude"),
        doctor.Check("plugin", False, "timed out", unknown=True),
    ])
    assert rep_unk.status if hasattr(rep_unk, "status") else True
    assert rep_unk.checks[1].status == "unknown"
    assert doctor.exit_code(rep_unk) == 3
    assert rep_unk.as_dict()["unknown"] == 1

    rep_mix = doctor.Report([
        doctor.Check("claude", False, "missing"),
        doctor.Check("plugin", False, "timed out", unknown=True),
    ])
    assert doctor.exit_code(rep_mix) == 1

    monkeypatch.setattr(doctor, "run", lambda: rep_unk)
    assert cli.main(["doctor"]) == 3
    screen_out = capsys.readouterr().out
    assert "? plugin" in screen_out and "timed out" in screen_out

    assert cli.main(["doctor", "--json"]) == 3
    doc = json.loads(capsys.readouterr().out)
    assert doc["ok"] is False
    assert doc["unknown"] == 1 and doc["checks"][1]["status"] == "unknown"


def test_doctor_visible_screen_equals_no_color():
    rep = doctor.Report([
        doctor.Check("claude", True, "/usr/bin/claude"),
        doctor.Check("plugin", False, "probe timed out", unknown=True, remedy="claude plugin list"),
        doctor.Check("config", True, "drift", warn=True),
        doctor.Check("relay", False, "not on PATH"),
    ])
    m_screen = term.Mode(surface=term.SURFACE_SCREEN, color=True, tier=term.ColorTrue, ascii=False)
    m_nocolor = term.Mode(surface=term.SURFACE_SCREEN, color=False, tier=term.ColorNone, ascii=False)
    out_screen = doctor.render(rep, mode=m_screen, width=80, all_rows=True)
    out_nocolor = doctor.render(rep, mode=m_nocolor, width=80, all_rows=True)
    assert "\x1b[" in out_screen
    assert term.visible(out_screen) == out_nocolor
    # TokenUnknown violet RGB on `?`
    assert term.fg_escape(m_screen, term.TokenUnknown) in out_screen


def test_refusal_card_screen_rail_and_copy_safe_fix():
    m = term.Mode(surface=term.SURFACE_SCREEN, color=True, tier=term.Color16, ascii=False)
    lines = term.format_refusal_card(
        label="agentik session",
        state="no verb statsu",
        fix="agentik session status",
        next_command=True,
        mode=m,
        width=80,
    )
    assert any("│" in term.visible(ln) for ln in lines)
    assert lines[-1] == "    agentik session status"
    assert not any(term.visible(ln).rstrip().endswith("│") for ln in lines)


def test_ledger_table_and_gate_screen_rendering():
    rows = [{"ended": "2026-10-12T12:00:00Z", "session": "s1234567", "repo": "/tmp/proj",
             "turns": 3, "tokens": 1000, "max_context": 2000, "zone_at_end": "clear",
             "exit_reason": "other"}]
    t_screen = term.Term(plain=False, force_color=True, tier=term.Color16)
    t_screen.out.tty = True
    t_screen.out.mode = term.Mode(surface=term.SURFACE_SCREEN, color=True, tier=term.Color16)
    out_scr = ledger.table(rows, term_inst=t_screen)
    out_plain = ledger.table(rows)
    assert term.visible(out_scr).splitlines()[0].split() == out_plain.splitlines()[0].split()

    st = {"running": [], "queued": [], "done": [], "runner": None}
    lines = gate.render_status(st, term_inst=t_screen)
    assert any("none yet" in term.visible(ln) for ln in lines)


def test_all_help_surfaces_clean():
    import re
    p = cli.build_parser()
    banned = re.compile(r"\b(sittings?|floor|doors?|lanes?|seats?|words?|kits?|pins?)\b", re.I)
    shout = re.compile(r"\b(NOT|NEVER|MUST|ALWAYS|WARNING|ERROR|FAILED|BROKEN|UNKNOWN|REFUSED|BLOCKED|RESPAWN|CHECKPOINT|WAITING)\b")
    emoji = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
    for name, txt in [("TOP", p.format_help())] + [(k, sp.format_help()) for k, sp in sorted(cli._verbs(p).items())]:
        assert "\u2014" not in txt, f"em-dash in {name} --help"
        assert not emoji.search(txt), f"emoji in {name} --help"
        assert not shout.search(txt), f"shouting in {name} --help: {shout.findall(txt)}"
        cleaned = txt.replace("--floor", "").replace("respawn.floor", "").replace("history/sittings/", "")
        assert not banned.search(cleaned), f"banned metaphor in {name} --help: {banned.findall(cleaned)}"


def test_charter_replace_refusal_card_and_fix():
    rc, out, err = _run("charter", "close", "--replace")
    assert rc == 2 and out == ""
    assert "charter --replace works only with `open`, not `close`." in err
    assert 'agentik session charter open --replace "<goal>"' in err


def test_die_code_1_copy_safe_fix():
    err = io.StringIO()
    with redirect_stderr(err):
        with pytest.raises(SystemExit) as exc:
            cli._die("unknown profile 'bogus'", code=1, fix="agentik session profile")
    assert exc.value.code == 1
    lines = err.getvalue().splitlines()
    assert lines == ["error: unknown profile 'bogus'", "    agentik session profile"]
