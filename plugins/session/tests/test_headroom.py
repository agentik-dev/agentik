"""The optional macOS banner never supplies file text to the terminal."""
import json
import os
import time
from pathlib import Path

import pytest

from claude_session import headroom


@pytest.fixture
def feed(tmp_path, monkeypatch):
    monkeypatch.setattr(headroom, "_MAC", True)
    monkeypatch.setattr(headroom.time, "time", lambda: 1000)
    home = tmp_path.resolve()
    path = home / "Library/Application Support/Headroom/alerts.json"
    path.parent.mkdir(parents=True)
    path.write_text('{"schema":1,"at":1000,"alerts":["disk_low","ramdisk_high"]}')
    path.chmod(0o600)
    return path, lambda: headroom.with_warning("band", {"HOME": str(home)})


def test_fresh_and_atomic_replacement(feed):
    path, show = feed
    assert show() == "band · Headroom · Low disk space +1"
    temp = path.with_suffix(".tmp")
    temp.write_text('{"schema":1,"at":910,"alerts":["thermal"]}')
    temp.chmod(0o600)
    temp.replace(path)
    assert show() == "band · Headroom · Thermal pressure"
    path.unlink()
    assert show() == "band"


@pytest.mark.parametrize("change", [
    {"alerts": []}, {"alerts": "disk_low"}, {"alerts": ["disk_low", "disk_low"]},
    {"alerts": ["thermal", "\033[31m"]}, {"alerts": [{}]}, {"alerts": [None]},
    {"at": 909}, {"at": 1001}, {"at": 1000.0}, {"at": 10 ** 400}, {"at": True},
    {"schema": True}, {"schema": 2}, {"schema": 1.0},
])
def test_invalid_document(feed, change):
    path, show = feed
    path.write_text(json.dumps({"schema": 1, "at": 1000, "alerts": ["thermal"], **change}))
    assert show() == "band"


@pytest.mark.parametrize("data", [
    b"", b"\xff", b"{", b"null", b"[]",
    b'{"schema":1,"at":999,"at":1000,"alerts":["thermal"]}',
])
def test_malformed(feed, data):
    path, show = feed
    path.write_bytes(data)
    assert show() == "band"


@pytest.mark.parametrize("kind", ["fifo", "directory", "symlink", "parent", "hardlink",
                                  "group", "other", "owner", "short"])
def test_unsafe_or_unreadable(feed, kind, monkeypatch):
    path, show = feed
    dest = path.with_suffix(".other")
    if kind in ("fifo", "directory"):
        path.unlink()
        (os.mkfifo if kind == "fifo" else os.mkdir)(path, 0o600)
    elif kind == "symlink":
        path.rename(dest)
        path.symlink_to(dest)
    elif kind == "parent":
        directory = path.parent
        other = directory.with_name("other")
        directory.rename(other)
        directory.symlink_to(other)
    elif kind == "hardlink":
        os.link(path, dest)
    elif kind in ("group", "other"):
        path.chmod(0o640 if kind == "group" else 0o604)
    elif kind == "owner":
        monkeypatch.setattr(os, "getuid", lambda: -1)
    else:
        monkeypatch.setattr(os, "read", lambda fd, n: b"{")
    assert show() == "band"


def test_byte_limit(feed, monkeypatch):
    path, show = feed
    path.write_bytes(path.read_bytes().ljust(1024))
    read, sizes = os.read, []

    def counted(fd, n):
        sizes.append(n)
        return read(fd, n)

    monkeypatch.setattr(os, "read", counted)
    assert show().endswith("Low disk space +1")
    with path.open("ab") as f:
        f.write(b" ")
    assert show() == "band"
    assert sizes == [1024]


def test_session_status_text_only(monkeypatch, tmp_path, capsys):
    from claude_session import cli, codex_chain
    monkeypatch.setattr(headroom, "_MAC", True)
    home = tmp_path.resolve()
    monkeypatch.setenv("HOME", str(home))
    path = home / "Library/Application Support/Headroom/alerts.json"
    path.parent.mkdir(parents=True)
    doc = {"band": "band", "available": True}
    monkeypatch.setattr(codex_chain, "status", lambda *args: (doc, ["band", "context"], 0))
    args = ["status", "--host", "codex"]
    assert cli.main(args + ["--json"]) == 0
    before = capsys.readouterr().out
    path.write_text(json.dumps({"schema": 1, "at": int(time.time()), "alerts": ["memory_pressure"]}))
    path.chmod(0o600)
    assert cli.main(args) == 0
    assert capsys.readouterr().out.startswith("band · Headroom · Memory pressure\ncontext\n")
    assert cli.main(args + ["--json"]) == 0
    assert capsys.readouterr().out == before


def test_claude_transcript_and_launch_band(feed, capsys, monkeypatch):
    from claude_session import cli, codex_chain
    path, show = feed
    home = path.parents[3]
    monkeypatch.setenv("HOME", str(home))
    fixture = Path(__file__).parent / "fixtures/meter/under-80.jsonl"
    args = ["status", "--host", "claude", "--transcript", str(fixture)]
    assert cli.main(args) == 0
    assert capsys.readouterr().out.rstrip().endswith("Headroom · Low disk space +1")
    assert cli.main(args + ["--json"]) == 0
    assert "Headroom" not in capsys.readouterr().out
    chain = codex_chain.Chain("sample", [], "go", home, None, {})
    chain.env = {"HOME": str(home)}
    assert chain._band().endswith("Headroom · Low disk space +1")


def test_other_platforms_skip_feed(feed, monkeypatch):
    _, show = feed
    monkeypatch.setattr(headroom, "_MAC", False)
    monkeypatch.setattr(headroom, "_read", lambda path: pytest.fail("unexpected feed read"))
    assert show() == "band"
