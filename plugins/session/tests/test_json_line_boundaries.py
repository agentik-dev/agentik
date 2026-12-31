"""A Unicode line separator is data inside a JSON string, even in JSON Lines."""
import json
import os

import pytest

from claude_session import admission, ledger, room, unattended


@pytest.fixture(params=["\u0085", "\u2028", "\u2029"])
def label(request):
    return "first" + request.param + "last"


def test_spawn_is_visible_and_gets_swept(label):
    sid = "sample-session"
    entry = {"kind": "spawn", "agentId": "a1", "description": label}
    path = admission.record(sid, json.dumps(entry), os.environ)
    admission.record(sid, '{"kind":"end"}', os.environ)
    rows = admission._rows(path)
    assert [r["kind"] for r in rows] == ["spawn", "end", "done"]
    assert rows[0]["description"] == label and rows[2]["swept"]
    assert room._regular_rows(path) == rows


def test_active_helper_is_visible_beside_an_ordinary_row(tmp_path, label):
    path = tmp_path / "ledger.jsonl"
    spawn = {"kind": "spawn", "description": label, "agentId": "a1"}
    path.write_bytes(b'{"kind":"start"}\r\n' + json.dumps(spawn, ensure_ascii=False).encode() + b"\n")
    assert room._regular_rows(path) == [{"kind": "start"}, spawn]


def test_session_and_restart_reports_keep_the_whole_label(tmp_path, label):
    ledger.append(tmp_path, {"session": "s1", "project": label})
    ledger.append_chain(tmp_path, {"kind": "restart", "chain": "sample", "repo": label})
    assert [r["project"] for r in ledger.read(tmp_path)] == [label]
    assert [r["repo"] for r in ledger.read_chains(tmp_path)] == [label]


def test_old_restart_stays_outside_the_cap(tmp_path, label):
    ledger.append_chain(tmp_path, {"kind": "restart", "chain": "sample", "repo": label,
                                   "at": "1970-01-01T00:00:01+00:00"})
    assert ledger.restarts_in(tmp_path, "sample", 200000) == 0


def test_unattended_stop_is_readable(tmp_path, label):
    path = tmp_path / "ledger.jsonl"
    stop = {"kind": "stop", "reason": label}
    path.write_text(json.dumps(stop, ensure_ascii=False) + "\n")
    assert unattended.read_ledger(path) == [stop]
    assert unattended._run_status(tmp_path, 0)["stop"]["reason"] == label


@pytest.mark.parametrize("line", [
    '{"kind":"restart","chain":"sample","kind":"stop"}',
    '{"kind":"restart","chain":"sample","chain":"other"}',
    '{"kind":"restart","chain":"sample","at":null,"at":"1970-01-01T00:00:01+00:00"}',
    '{"kind":"restart","chain":"sample","extra":' + '[' * 10000 + '0' + ']' * 10000 + '}',
], ids=["kind", "chain", "at", "depth"])
def test_unreadable_row_counts_for_named_chain_and_does_not_hide_later_rows(tmp_path, line):
    ledger.path(tmp_path).write_text(line + "\n")
    ledger.append_chain(tmp_path, {"kind": "stop", "chain": "sample"})
    ledger.append(tmp_path, {"session": "kept"})
    assert ledger.restarts_in(tmp_path, "sample", 200000) == 1
    assert ledger.restarts_in(tmp_path, "unrelated", 200000) == 0
    assert [r["kind"] for r in ledger.read_chains(tmp_path)] == ["stop"]
    assert [r["session"] for r in ledger.lines(tmp_path)] == ["kept"]
