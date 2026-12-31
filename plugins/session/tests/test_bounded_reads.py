"""Bounded readers must distinguish a short read from the end of the record."""
import os

import pytest

from claude_session import admission, gate, line_inbox


@pytest.fixture(autouse=True)
def short_reads(monkeypatch):
    read = os.read
    monkeypatch.setattr(os, "read", lambda fd, n: read(fd, min(n, 2)))


@pytest.mark.parametrize("raw, expected", [(b'{"count":12}', {"count": 12}), (b"{}broken", None)])
def test_band_reads_to_eof(raw, expected):
    path = admission.directory(os.environ) / admission.BAND
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    assert admission.read_band(os.environ) == expected


@pytest.mark.parametrize("raw, expected", [(b'{"count":12}', {"count": 12}), (b"{}broken", None)])
def test_foreground_inbox_reads_to_eof(tmp_path, raw, expected):
    path = tmp_path / "pointer.json"
    path.write_bytes(raw)
    assert line_inbox._read(path) == expected


def test_live_records_keep_complete_utf8_text(tmp_path):
    text = '{"label":"café"}'
    (tmp_path / "one.json").write_text(text, encoding="utf-8")
    assert admission.api_records(tmp_path) == [text]


def test_spend_reads_to_eof(tmp_path):
    text = '{"day_usd":3.4}'
    (tmp_path / admission.SPEND_NAME).write_text(text)
    assert admission.api_spend(tmp_path / "live" / "example") == text


def test_gate_tail_keeps_last_failure_and_store_warning(tmp_path):
    log = tmp_path / "build.log"
    warning = f"gate demo: {gate.STORE_NOT_WRITTEN} (fixture)"
    log.write_text(f"FAIL earlier\nFAIL last\n{warning}\n")
    assert gate.fail_text(str(log), "demo") == "FAIL last"
    assert gate.store_failed_line({"id": "demo", "log": str(log)}) == warning
