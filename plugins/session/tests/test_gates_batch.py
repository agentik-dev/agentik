"""Row s2-gates-batch-approval: `gates batch`, one approval by the owner for a batch of gated
files. Each test builds its own home, state root and scratch checkout; the terminal is a fake or a
pseudo-terminal the test makes, and the process table is faked."""
from __future__ import annotations

import io
import json
import os
import random
import re
import select
import shutil
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from claude_session import cli, gatelists, gatesbatch as gb, gatesconfirm
from test_eg2_gates_write import CHILD, CODE, LIB, _git, _no_ask, fake_host

GATES = "a/*\nb/*\nc/**\ndocs/spec/*\nplain.md\nconf.json\n"
OLD = {"a/one.md": ("one\nsame\n", 0o640), "a/two.md": ("two\n", 0o755)}
NEW = {"a/one.md": "one, new\nsame\n", "a/two.md": "two\nand more\n", "b/three.md": "three\n",
       "c/d/four.md": "four\nfour\n"}
FILES = list(NEW)


class Tty:
    """A terminal that takes a few bytes at a time; its answer is `answer(code)`, after `then`."""

    def __init__(self, answer=lambda c: c + b"\n", then=None):
        self.said, self.answer, self.then, self.asked = b"", answer, then, 0

    def __call__(self):
        self.asked += 1
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def write(self, b):
        part = bytes(b[:997]) if isinstance(b, memoryview) else b
        self.said += part
        return len(part)

    def readline(self, n=-1):
        if self.then:
            self.then()
        return self.answer(CODE.search(self.said).group(1))

    @property
    def text(self):
        return self.said.decode("utf-8")


class Box:
    def __init__(self, tmp):
        self.tmp, self.home = tmp, tmp / "home"
        self.top, self.drafts = self.home / "code" / "shop", tmp / "drafts"
        self.state = tmp / "state"
        self.env = {"HOME": str(self.home), "XDG_STATE_HOME": str(self.state),
                    "PATH": "/usr/bin:/bin"}
        self.manifest = tmp / "batch.json"
        self.drafts.mkdir(parents=True)

    def start(self):
        """The checkout's first commit, made once and copied for each test."""
        (self.top / ".claude").mkdir(parents=True)
        (self.top / ".claude" / "edit-gates").write_text(GATES)
        (self.top / "b").mkdir()
        for name, (text, mode) in OLD.items():
            self.put(name, text, mode)
        _git(self.top, "init", "-q", "--template=")
        _git(self.top, "add", ".")
        _git(self.top, "commit", "-q", "-m", "the start")

    def put(self, name, text, mode=0o644):
        p = self.top / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text if isinstance(text, bytes) else text.encode())
        p.chmod(mode)
        return p

    def draft(self, n, text):
        p = self.drafts / f"{n}.draft"
        p.write_bytes(text if isinstance(text, bytes) else text.encode())
        return p

    def write(self, files=None, notes=(), **over):
        files = NEW if files is None else files
        entries = []
        for n, (name, text) in enumerate(files.items()):
            e = {"file": name, "from": str(self.draft(n, text))}
            if name in dict(notes):
                e["note"] = dict(notes)[name]
            entries.append(e)
        self.doc = dict({"schema": gb.SCHEMA, "top": str(self.top), "files": entries}, **over)
        self.manifest.write_text(json.dumps(self.doc))

    def run(self, expect=None, tty=_no_ask, env=None, host=None, ancestors=lambda: []):
        out, err = io.StringIO(), io.StringIO()
        rc = gb.gates_batch(str(self.manifest), expect, self.env if env is None else env,
                            str(self.tmp), out, err, ancestors=ancestors, tty=tty,
                            host=fake_host() if host is None else host)
        return rc, out.getvalue(), err.getvalue()

    def hash(self):
        rc, out, err = self.run()
        assert rc == 0, err
        return re.search(r"^hash: ([0-9a-f]{64})$", out, re.M).group(1)

    def tree(self):
        """Every path below the checkout but `.git`: kind, mode, bytes."""
        got = {}
        for d, dirs, names in os.walk(self.top):
            if ".git" in dirs:
                dirs.remove(".git")
            for n in dirs + names:
                p = Path(d) / n
                st = p.lstat()
                got[str(p.relative_to(self.top))] = (
                    stat.S_IFMT(st.st_mode), stat.S_IMODE(st.st_mode),
                    p.read_bytes() if stat.S_ISREG(st.st_mode) else None)
        return got

    def refused(self, *words):
        """A preview that is refused with `words` and writes nothing."""
        before = self.tree()
        rc, out, err = self.run()
        assert rc == 1 and out == "" and "nothing written" in err, (rc, out, err)
        for w in words:
            assert w in err, err
        assert self.tree() == before
        return err


@pytest.fixture(scope="module")
def started(tmp_path_factory):
    box = Box(tmp_path_factory.mktemp("started") / "b")
    box.start()
    return box.top


@pytest.fixture
def b(tmp_path, monkeypatch, started):
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    box = Box(Path(os.path.realpath(tmp_path)))
    shutil.copytree(started, box.top)
    monkeypatch.setenv("HOME", str(box.home))
    monkeypatch.setattr(gb, "head_of", lambda top: ("main", "0" * 40))   # git is asked below, once
    box.write()
    return box


def written(b):
    for name, text in NEW.items():
        p = b.top / name
        assert p.read_text() == text
        assert stat.S_IMODE(p.stat().st_mode) == (OLD[name][1] if name in OLD else 0o644)
    assert not [n for n in os.listdir(b.top) if n.startswith(gb.STAGED)]


# ---- G2, G4: one code writes the batch; a session can only preview -------------------------------

def test_one_code_writes_every_file_and_keeps_each_mode(b):
    tty = Tty()
    rc, out, err = b.run(b.hash(), tty)
    assert (rc, err, tty.asked) == (0, "", 1)
    assert out.startswith(f"gates: wrote 4 files in {b.top}\n") and "b/three.md (new)" in out
    assert len(CODE.findall(tty.said)) == 1
    written(b)


def test_the_preview_in_a_session_opens_no_terminal_and_writes_nothing(b):
    before = b.tree()
    rc, out, err = b.run(env=dict(b.env, CLAUDECODE="1"), ancestors=lambda: ["claude"])
    assert rc == 0 and err == ""
    rows = out.splitlines()
    assert re.fullmatch("hash: [0-9a-f]{64}", rows[-3])
    assert rows[-2] == (f"on the owner's yes: agentik session gates batch {b.manifest} --expect "
                        + rows[-3][6:])
    assert rows[-1].startswith("asks: one code for 4 files")
    assert b.tree() == before and not b.state.exists()


@pytest.mark.parametrize("env,names", [({"CLAUDECODE": "1"}, []), ({"CODEX_THREAD_ID": "x"}, []),
                                       ({}, ["zsh", "claude"])])
def test_expect_in_a_session_is_refused_with_the_terminal_unopened(b, env, names):
    h, before = b.hash(), b.tree()
    rc, _, err = b.run(h, _no_ask, dict(b.env, **env), ancestors=lambda: names)
    assert rc == 1 and "terminal of your own" in err
    assert b.tree() == before


@pytest.mark.parametrize("answer", [lambda c: b"ZZZZZZ\n", lambda c: b"\n", lambda c: b"",
                                    lambda c: c.lower() + b"\n"])
def test_any_other_answer_writes_nothing(b, answer):
    h, before = b.hash(), b.tree()
    rc, _, err = b.run(h, Tty(answer))
    assert rc == 1 and "nothing written" in err and b.tree() == before


@pytest.mark.parametrize("look,code", [(1, False), (2, False), (3, True)])
def test_an_agent_at_the_terminal_is_seen_before_the_code_and_after_the_answer(b, look, code):
    """The terminal is judged before anything is shown, just before the code and after it."""
    looks, plain = [], fake_host()["procs"]()

    def procs():
        looks.append(1)
        return plain + ([(300, 1, "ttys009", "claude")] if len(looks) >= look else [])
    h, before, tty = b.hash(), b.tree(), Tty()
    host = dict(fake_host(), procs=procs)
    host["exe"] = lambda pid, f=fake_host()["exe"]: "/x/claude" if pid == 300 else f(pid)
    rc, _, err = b.run(h, tty, host=host)
    assert rc == 1 and "attached to that terminal" in err
    assert bool(CODE.search(tty.said)) == code and b.tree() == before
    assert bool(tty.said) == (look > 1)


def test_no_option_stands_in_for_the_code(b, capsys):
    for extra in (["--code", "ABC234"], ["--yes"], ["--force"]):
        with pytest.raises(SystemExit):
            cli.main(["gates", "batch", str(b.manifest), "--expect", "0" * 64, *extra])
    capsys.readouterr()


def test_the_command_line_reaches_the_verb(b, monkeypatch, capsys):
    for k, v in b.env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("CLAUDECODE", "1")
    assert cli.main(["gates", "batch", str(b.manifest), "--preview"]) == 0
    h = re.search("^hash: (.*)$", capsys.readouterr().out, re.M).group(1)
    before = b.tree()
    assert cli.main(["gates", "batch", str(b.manifest), "--expect", h]) == 1
    assert "agent's session" in capsys.readouterr().err and b.tree() == before


PTY_CHILD = CHILD.split("sys.exit(")[0] + """
from claude_session import gatesbatch
sys.exit(gatesbatch.gates_batch(a["manifest"], a["expect"], a["env"], a["cwd"], sys.stdout,
                                sys.stderr))
"""


def test_under_a_real_terminal_typed_ahead_input_is_discarded(b):
    import fcntl
    import struct
    import termios
    h = b.hash()
    master, slave = os.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 100, 0, 0))
    os.write(master, b"typed too early\n")
    args = {"lib": str(LIB), "pty": os.ttyname(slave), "manifest": str(b.manifest), "expect": h,
            "env": b.env, "cwd": str(b.tmp), "ancestors": []}
    p = subprocess.Popen([sys.executable, "-c", PTY_CHILD, json.dumps(args)], stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    seen, sent, end = b"", False, time.monotonic() + 30
    try:
        while time.monotonic() < end and p.poll() is None:
            if select.select([master], [], [], 0.1)[0]:
                seen += os.read(master, 4096)
            m = CODE.search(seen)
            if m and not sent and seen.rstrip().endswith(b"nothing):"):
                os.write(master, m.group(1) + b"\n")
                sent = True
        out, err = p.communicate(timeout=10)
    finally:
        if p.poll() is None:
            p.kill()
        os.close(master)
        os.close(slave)
    assert p.returncode == 0, (seen, err)
    code = CODE.search(seen).group(1)
    assert code not in out + err
    assert "==" not in seen.decode().splitlines()[-2]      # no line on the window's size
    record, = (b.state / "agentik-session" / "gates").iterdir()
    assert code.decode() not in record.read_text()
    assert json.loads(record.read_text())["terminal"] == args["pty"][len("/dev/"):]
    written(b)


# ---- G1: the manifest and its refusals -----------------------------------------------------------

def _entry(b, **over):
    b.doc["files"][0].update(over)
    b.manifest.write_text(json.dumps(b.doc))


@pytest.mark.parametrize("over,words", [
    ({"extra": "x"}, "unknown key 'extra'"), ({"file": "/etc/x"}, "not a plain path"),
    ({"file": "a/../a/one.md"}, "not a plain path"), ({"file": "a//one.md"}, "not a plain path"),
    ({"file": "./a/one.md"}, "not a plain path"), ({"file": "a/one\n.md"}, "control character"),
    ({"file": "a/\ud800"}, "is not text"), ({"file": 3}, "is not text"),
    ({"from": "drafts/x"}, "not a whole, plain path"), ({"from": "/x/\u202e"}, "control character"),
    ({"note": "n" * 61}, "over 60 characters"), ({"note": ["x"]}, "is not text"),
    ({"from": "/no/such/draft"}, "cannot be read"), ({"file": ""}, "not a plain path")])
def test_an_entry_is_refused_by_its_form(b, over, words):
    _entry(b, **over)
    b.refused(words)


def test_an_entry_without_a_draft_is_refused(b):
    del b.doc["files"][0]["from"]
    b.manifest.write_text(json.dumps(b.doc))
    b.refused("entry 1 has no 'from'")


@pytest.mark.parametrize("over,words", [
    ({"more": 1}, "unknown key 'more'"), ({"schema": "agentik.gates-batch/2"}, "schema is not"),
    ({"top": "code/shop"}, "not a whole, plain path"), ({"files": []}, "names no file"),
    ({"files": ["a/one.md"]}, "entry 1 is not an object"), ({"files": {}}, "names no file"),
    ({"top": "/"}, "not the top of a checkout")])
def test_a_manifest_is_refused_by_its_form(b, over, words):
    b.manifest.write_text(json.dumps(dict(b.doc, **over)))
    b.refused(words)


@pytest.mark.parametrize("raw,words", [
    (b"{", "not JSON"), (b"[]", "not a JSON object"), (b"\xff\xfe", "not JSON"),
    (b'{"schema": "x", "schema": "y"}', "repeats the key 'schema'"),
    (b'{"files": [{"file": "a", "file": "b"}]}', "repeats the key 'file'")])
def test_a_manifest_that_cannot_be_read_is_refused(b, raw, words):
    b.manifest.write_bytes(raw)
    b.refused(words)


def test_every_reason_is_named(b):
    b.write({"free.md": "x\n", "a/one.md": b"\xff\n", "a/two.md": "x\n"})
    err = b.refused("free.md is not gated", "the draft is not UTF-8")
    assert "a/two.md" not in err


@pytest.mark.parametrize("name,text,words", [
    (".claude/edit-gates", GATES + "more\n", "a list of gated files"),
    ("free.md", "x\n", "not gated"), ("conf.json", "{", "not valid JSON"),
    ("plain.md", "<!-- BEGIN GENERATED: x -->\n2\n<!-- END GENERATED: x -->\n", "generated block"),
    ("a/one.md", b"\xff", "the draft is not UTF-8"), ("a/bad.md", "x\n", "the file is not UTF-8"),
    ("a/dir", "x\n", "not a regular file")])
def test_a_file_is_refused_by_the_rules_of_one_write(b, name, text, words):
    b.put("plain.md", "<!-- BEGIN GENERATED: x -->\n1\n<!-- END GENERATED: x -->\n")
    b.put("a/bad.md", b"\xfe\n")
    (b.top / "a" / "dir").mkdir()
    b.write({name: text})
    b.refused(words)


def test_a_gated_draft_is_refused(b):
    b.write({"a/one.md": "x\n"})
    _entry(b, **{"from": str(b.top / "a" / "two.md")})
    b.refused("is gated; a draft is an ungated file")


def test_a_file_whose_folder_a_list_names_is_taken(b):
    """A landing's screen reads `docs/spec/*` as naming `docs/spec/proposed` and all in it."""
    name = "docs/spec/proposed/0001-x.md"
    assert not gatelists.gated(str(b.top / name), b.env)
    b.write({name: "x\n"})
    assert b.run(b.hash(), Tty())[0] == 0
    assert (b.top / name).read_text() == "x\n"


@pytest.mark.parametrize("part", ["file", "folder"])
def test_a_link_below_top_is_refused(b, part):
    away = b.tmp / "away"
    away.mkdir()
    (away / "x.md").write_text("x\n")
    if part == "file":
        (b.top / "a" / "x.md").symlink_to(away / "x.md")
    else:
        (b.top / "c").symlink_to(away)
    b.write({"a/x.md" if part == "file" else "c/x.md": "y\n"})
    b.refused("symbolic link")


def test_a_file_of_another_checkout_is_refused(b):
    (b.top / "c" / "in").mkdir(parents=True)
    _git(b.top / "c" / "in", "init", "-q")
    b.write({"c/in/x.md": "x\n", ".claude/worktrees/w/a/x.md": "x\n"})
    err = b.refused("its checkout is")
    assert err.count("its checkout is") == 2


def test_a_top_that_is_no_checkout_is_refused(b):
    b.write(top=str(b.top / "a"))
    b.refused("not the top of a checkout")


def test_two_entries_for_one_file_are_refused(b):
    b.write({"a/one.md": "x\n"})
    b.doc["files"] *= 2
    b.manifest.write_text(json.dumps(b.doc))
    b.refused("named twice")
    if gatelists._case_blind(str(b.top)):
        b.write({"a/one.md": "x\n", "A/One.md": "y\n"})
        b.refused("named twice")


def test_a_file_that_is_another_entrys_folder_is_refused(b):
    b.write({"c/x": "x\n", "c/x/y": "y\n"})
    b.refused("is a file of the batch, not a folder")


@pytest.mark.parametrize("past", [False, True])
def test_the_limits(b, past):
    n = int(past)
    b.write({f"a/n{i}.md": "x\n" for i in range(gb.MAX_FILES + n)})
    b.refused("over 40") if past else b.hash()
    b.write({"a/n.md": "x\n" * (gb.MAX_ROWS - 1 + n)})         # one row more: the @@ row
    b.refused("over 3000 lines") if past else b.hash()
    b.write({"a/n.md": "\t" * (gb.MAX_TEXT // 4 - 16 + 16 * n)})     # one line, 4 bytes a tab
    b.refused("over 256 KiB of text") if past else b.hash()
    big = b.put("a/big.md", "x" * 1023 + "\n")
    big.write_text(("x" * 1023 + "\n") * 1024 + "x" * n)
    b.write({"a/big.md": big.read_text()[:-2] + "y" + ("\n" if not past else "")})
    if past:
        b.refused("over 1024 KiB")
    else:
        b.hash()


def test_a_named_pipe_for_a_draft_is_refused_and_not_waited_on(b):
    os.mkfifo(b.tmp / "pipe")
    _entry(b, **{"from": str(b.tmp / "pipe")})
    b.refused("not a regular file")


# ---- G2: what the hash covers --------------------------------------------------------------------

def test_the_hash_moves_with_each_thing_it_covers(b):
    seen = [b.hash()]

    def moved():
        h = b.hash()
        assert h not in seen
        seen.append(h)
    b.write(notes=[("a/one.md", "a note")])
    moved()
    (b.top / "a" / "one.md").chmod(0o600)
    moved()
    (b.top / "a" / "one.md").write_text("one!\nsame\n")
    moved()
    (b.drafts / "0.draft").write_text("one, newer\n")
    moved()
    other = b.tmp / "drafts" / "other.draft"
    other.write_text("one, newer\n")
    _entry(b, **{"from": str(other)})
    moved()
    b.doc["files"].pop()
    b.manifest.write_text(json.dumps(b.doc))
    moved()
    link = b.home / "code" / "link"
    link.symlink_to(b.top)
    b.doc["top"] = str(link)
    b.manifest.write_text(json.dumps(b.doc))
    moved()
    assert f"== real path: {b.top}\n" in b.run()[1].replace("\n~ ", "")


# ---- G3: the display -----------------------------------------------------------------------------

def decoded(text):
    return re.sub(r"\\(\\|x..|u....|U.{8})",
                  lambda m: "\\" if m.group(1) == "\\" else chr(int(m.group(1)[1:], 16)), text)


def test_every_code_point_comes_back():
    for n in range(0x110000):
        ch = chr(n)
        s = gb.shown(ch + "x")
        assert decoded(s) == ch + "x" and decoded(gb.shown(ch)) == ch, hex(n)
        assert not re.search("[\x00-\x1f\x7f-\x9f]", s)


@pytest.mark.parametrize("n", [0x34F, 0x115F, 0x180B, 0x2800, 0x3164, 0xFE0F, 0xFFA0, 0xE0100])
def test_a_letter_or_symbol_that_shows_as_nothing_is_written_in_hex(n):
    assert gb.shown(chr(n) + "x") in ("\\u%04xx" % n, "\\U%08xx" % n)


def test_random_lines_come_back():
    rng = random.Random(233)
    chars = "\\\\\\xuU0129af \t\r\x1b\u202e\u200b\u00a0\u3164\ue000\U000e0001é漢"
    for _ in range(60000):
        line = "".join(rng.choice(chars) for _ in range(rng.randrange(14)))
        assert decoded(gb.shown(line)) == line


@pytest.mark.parametrize("ch,text", [("\t", "\\t"), ("\t", "\\x09"), ("\x1b", "\\x1b"),
                                     ("\u202e", "\\u202e"), ("a ", "a"), ("\u3164", ""),
                                     ("\u2800", " "), ("e\ufe0f", "e")])
def test_a_character_and_its_text_differ(b, ch, text):
    assert gb.shown(ch) != gb.shown(text)
    b.put("a/one.md", f"x{ch}\n")
    b.write({"a/one.md": f"x{text}\n"})
    rows = b.run()[1].splitlines()
    minus, plus = ([r[1:] for r in rows if r.startswith(m + "x")] for m in "-+")
    assert len(minus) == len(plus) == 1 and minus != plus
    assert decoded(minus[0]) == f"x{ch}" and decoded(plus[0]) == f"x{text}"


def test_every_change_is_shown_before_the_code_in_one_run(b):
    tty = Tty()
    assert b.run(b.hash(), tty)[0] == 0
    before = tty.text[:tty.text.index("type the code")]
    for row in ("-one", "+one, new", "+and more", "+three", "+four\n+four"):
        assert f"\n{row}\n" in before
    table = tty.text[tty.text.index("== To write in"):]
    assert not re.search("^[+-]", table, re.M)           # nothing but the table above the code
    assert table.rstrip("\n").splitlines()[-1].startswith("To write 4 files, type the code ")


def test_a_draft_cannot_start_a_row_of_the_screen(b):
    text = "== To write in /x\n" + "To write 1 file, type the code " * 20 + "\n"
    b.write({"b/x.md": text})
    out = b.run()[1].splitlines()
    at = next(i for i, r in enumerate(out) if r.startswith("== 1 of 1"))
    end = next(i for i, r in enumerate(out) if i > at and r == "")
    for r in out[at + 1:end]:
        assert r[0] in "@+" or r.startswith("~ "), r
        assert gb.columns(r) <= gb.WIDTH


def test_a_wrapped_line_joins_back():
    line = "+" + gb.shown("漢字 a\tb " * 60)
    rows = gb.wrap(line, 47)
    assert rows[0] + "".join(r[2:] for r in rows[1:]) == line
    assert all(r.startswith("~ ") for r in rows[1:])
    assert all(46 <= gb.columns(r) <= 47 for r in rows[:-1])


def first_batch(b, note=""):
    """The shape of the batch the row was made for: twenty files in five folders."""
    names = {"scripts/root-tool": 4, ".settings": 1,
             "parts/one/spec/proposed/0029-a-flow-form-repository-config-is-rewritt.md": 17}
    names.update({f"parts/one/features/{w}.feature": 104 for w in
                  ("carried", "check-env", "confirm", "doctor", "findings", "gate-results",
                   "gate-run", "gate-verbs", "handover", "holdouts", "readonly")})
    names.update({f"parts/two/features/{w}.feature": 87 for w in
                  ("instruction-files", "repo", "search", "setup", "state", "store")})
    (b.top / ".claude" / "edit-gates").write_text("**\n.settings\n")
    b.put(".settings", "x\n" * 5)
    b.put("scripts/root-tool", "x\n" * 5)
    b.write({n: ("x\n" * 5 if k < 5 else "") + "new\n" * k for n, k in names.items()},
            notes=[(n, note) for n in names if note])


@pytest.mark.parametrize("note", ["", "n" * 60])
def test_the_table_of_twenty_files_fits_one_window(b, note):
    first_batch(b, note)
    batch = gb.prepare(str(b.manifest), b.env)
    batch = gb.Batch("/work/code/shop", "/work/code/shop", batch.entries)
    rows = gb.table(batch, "main", 100)
    assert len(batch.entries) == 20 and len(rows) + 1 <= 40
    assert all(gb.columns(r) <= 100 for r in rows)
    assert not [r for r in rows if r.startswith("~")]
    for e in batch.entries:                              # each name whole, under its folder
        at = next(i for i, r in enumerate(rows) if e.name in r.split())
        above = [r for r in rows[:at] if r and not r.startswith((" ", "=")) and not r[0].isdigit()]
        assert above[-1].split(" (")[0] == ("/".join(e.folder) + "/" if e.folder else "top folder")
    text = "\n".join(rows)
    assert "escaped" not in text and "non-ASCII" not in text and "-0" not in text
    assert ("session's own note" in text) == bool(note) and text.count(note or "| ") == 20 * bool(note)
    assert sum(r.startswith("   | ") for r in rows) == 2 * bool(note)     # the two long names'
    last = gb.screen(batch, "main", (100, 40)).splitlines()[-1]
    assert not last.startswith("==")
    code = f"To write {gb.files_word(20)}, type the code ABCDEF and press return (anything else writes nothing): "
    assert len(code) + 6 <= 100


def test_a_table_past_the_window_says_so_just_above_the_code(b):
    batch = gb.prepare(str(b.manifest), b.env)
    need = len(gb.table(batch, "main", 100)) + 1
    assert not gb.screen(batch, "main", (100, need)).splitlines()[-1].startswith("==")
    assert gb.screen(batch, "main", (100, need - 1)).splitlines()[-1] == (
        f"== The list is {need} lines and this window shows {need - 1}: scroll up to read it all.")
    assert "not known" in gb.screen(batch, "main", None).splitlines()[-1]


def test_flags_and_notes(b):
    b.write({"a/one.md": "one\n\tsame\nmoré\\n\n", "b/three.md": ""},
            notes=[("a/one.md", "after\x1b[2K | \\x")])
    out = b.run()[1]
    row = next(r for r in out.splitlines() if " one.md" in r and "|" in r)
    assert row == " 1 one.md  changed  +2 -1  escaped 1 non-ASCII 1  | after\\x1b[2K | \\\\x"
    assert " 2 three.md  new" in out and "== the file is empty" in out
    assert "c/" not in out


def test_a_new_folder_and_a_last_line_with_no_end_are_said(b):
    b.write({"c/d/four.md": "four"})
    out = b.run()[1]
    assert "\nc/d/ (new folder)\n" in out and "\n+four\n\\ No newline at end of file\n" in out


# ---- G5, G6: the write ---------------------------------------------------------------------------

@pytest.mark.parametrize("when", ["before", "asked"])
@pytest.mark.parametrize("which", ["draft", "target", "mode", "appeared", "note"])
def test_a_change_since_the_preview_voids_the_batch(b, which, when):
    def change():
        if which == "draft":
            (b.drafts / "3.draft").write_text("four\nfour!")
        elif which == "target":
            (b.top / "a/two.md").write_text("twO\n")
        elif which == "mode":
            (b.top / "a/two.md").chmod(0o700)
        elif which == "appeared":
            (b.top / "b/three.md").write_text("mine\n")
        else:
            _entry(b, note="other")
    h, tty = b.hash(), Tty(then=change if when == "asked" else None)
    if when == "before":
        change()
        before = b.tree()
    else:
        before = None
    rc, _, err = b.run(h, tty)
    assert rc == 1 and "changed" in err and "preview again" in err, err
    assert bool(CODE.search(tty.said)) == (when == "asked")
    if before is not None:
        assert b.tree() == before
    assert (b.top / "a/one.md").read_text() == OLD["a/one.md"][0]
    assert not (b.top / "c").exists()


def _at(monkeypatch, k, act, where="_one"):
    """Runs `act(entry)` as the write reaches entry `k`: before its checks (`_one`), or between
    them and the rename (`place`)."""
    calls = []
    if where == "_one":
        real = gb.Writer._one

        def one(self, e, name):
            if FILES.index(e.file) == k:
                act(e, self, name)
            return real(self, e, name)
        monkeypatch.setattr(gb.Writer, "_one", one)
        return
    real_place = gb.place

    def place(top_fd, staged, fd, name, new):
        calls.append(1)
        if len(calls) == k + 1:
            act(name, top_fd, staged)
        return real_place(top_fd, staged, fd, name, new)
    monkeypatch.setattr(gb, "place", place)


def _stops(b, *words):
    h = b.hash()
    rc, out, err = b.run(h, Tty())
    assert rc == 1 and out == "" and "stopped at" in err, (out, err)
    for name in NEW:                                     # each file's state is named
        assert re.search(f"^  {re.escape(name)}: ", err, re.M), err
    for w in words:
        assert w in err, err
    assert not b.state.exists()
    return err


K = pytest.mark.parametrize("k", range(4))


@K
def test_a_failed_rename_puts_all_back(b, monkeypatch, k):
    def fail(*_):
        raise OSError(5, "Input/output error")
    _at(monkeypatch, k, fail, "place")
    before = b.tree()
    err = _stops(b, "Input/output error")
    assert err.count(": as before") == 4 and b.tree() == before


@K
@pytest.mark.parametrize("how", ["text", "mode", "second name", "other file"])
def test_an_edited_staged_file_puts_all_back(b, monkeypatch, k, how):
    def edit(e, w, name):
        p = b.top / name
        if how == "text":
            p.write_bytes(e.new + b"!")
        elif how == "mode":
            p.chmod(0o777)
        elif how == "second name":
            os.link(p, b.tmp / "second")
        else:
            text, mode = p.read_bytes(), stat.S_IMODE(p.stat().st_mode)
            p.rename(b.tmp / "first")
            p.write_bytes(text)
            p.chmod(mode)
    _at(monkeypatch, k, edit)
    before = b.tree()
    _stops(b, "its staged copy was changed")
    assert b.tree() == before


@K
def test_a_staged_file_edited_beside_its_rename_puts_all_back(b, monkeypatch, k):
    _at(monkeypatch, k, lambda name, top, staged: (b.top / staged).write_bytes(b"NOT SHOWN\n"),
        "place")
    before = b.tree()
    _stops(b, "does not hold its draft after the write")
    assert b.tree() == before


@K
@pytest.mark.parametrize("where", ["_one", "place"])
def test_a_folder_replaced_by_a_link_puts_all_back(b, monkeypatch, k, where):
    folder = b.top / Path(FILES[k]).parent
    moved = b.tmp / "moved"

    def swap(*_):
        folder.rename(moved)
        folder.symlink_to(moved)
    _at(monkeypatch, k, swap, where)
    before = b.tree()
    err = _stops(b)
    folder.unlink()
    moved.rename(folder)
    after = b.tree()
    if k == 3:                                           # the new folder is the one that was moved
        assert "c/d/: this new folder is left" in err
        assert {n: v for n, v in after.items() if n not in ("c", "c/d")} == before
    else:
        assert after == before


@pytest.mark.parametrize("k", [0, 2])
def test_a_folder_replaced_by_one_that_holds_the_draft_puts_all_back(b, monkeypatch, k):
    folder, name = b.top / Path(FILES[k]).parent, Path(FILES[k]).name
    moved = b.tmp / "moved"

    def swap(*_):
        folder.rename(moved)
        b.put(FILES[k], NEW[FILES[k]], OLD.get(FILES[k], ("", 0o644))[1])
    _at(monkeypatch, k, swap, "place")
    before = b.tree()
    _stops(b, "its folder was replaced")
    (folder / name).unlink()
    folder.rmdir()
    moved.rename(folder)
    assert b.tree() == before


@pytest.mark.parametrize("k", [2, 3])
@pytest.mark.parametrize("where", ["_one", "place"])
def test_a_file_that_appears_at_an_absent_target_is_kept(b, monkeypatch, k, where):
    p = b.top / FILES[k]
    _at(monkeypatch, k, lambda *_: p.write_text("mine\n"), where)
    before = b.tree()
    _stops(b)
    assert p.read_text() == "mine\n"
    p.unlink()
    after = b.tree()
    if k == 3:                                           # its folder is not empty, so it is left
        after = {n: v for n, v in after.items() if n not in ("c", "c/d")}
    assert after == before


@pytest.mark.parametrize("k", [0, 1])
def test_a_target_changed_just_before_its_rename_puts_the_others_back(b, monkeypatch, k):
    p = b.top / FILES[k]
    _at(monkeypatch, k, lambda *_: p.write_text("mine\n"))
    before = b.tree()
    err = _stops(b, "it changed", f"{FILES[k]}: holds other text")
    after = b.tree()
    assert after.pop(FILES[k])[2] == b"mine\n"
    before.pop(FILES[k])
    assert after == before and "as before" in err


def test_a_read_only_folder_ends_part_written_and_names_each_state(b, monkeypatch):
    if os.geteuid() == 0:
        pytest.skip("root writes in it")
    a = b.top / "a"
    _at(monkeypatch, 1, lambda *_: a.chmod(0o555))
    try:
        err = _stops(b, "a/one.md: holds its approved draft; not put back (Permission denied)",
                     "a/two.md: as before", "b/three.md: as before", "c/d/four.md: as before")
        assert "Permission denied" in err.splitlines()[0]
    finally:
        a.chmod(0o755)
    assert (a / "one.md").read_text() == NEW["a/one.md"]
    assert (a / "two.md").read_text() == OLD["a/two.md"][0] and not (b.top / "c").exists()
    assert "3 to write" not in err
    out = b.run()[1]                                     # a new preview and a new code finish it
    assert "one.md  already as drafted" in out and "asks: one code for 3 files" in out
    monkeypatch.undo()
    assert b.run(b.hash(), Tty())[0] == 0
    written(b)


STOP_CHILD = r"""
import json, os, signal, sys
a = json.loads(sys.argv[1])
sys.path[:0] = a["path"]
from claude_session import gatesbatch as gb
from test_gates_batch import Tty, fake_host
real, calls = gb.place, []
def place(*args):
    real(*args)
    calls.append(1)
    if len(calls) == a["k"] + 1:
        os.kill(os.getpid(), a["signal"])
gb.place = place
sys.exit(gb.gates_batch(a["manifest"], a["expect"], a["env"], a["cwd"], sys.stdout, sys.stderr,
                        ancestors=lambda: [], tty=Tty(), host=fake_host()))
"""


def _stopped(b, k, sig):
    args = {"path": [str(LIB), str(LIB / "_vendor"), str(Path(__file__).parent)], "k": k,
            "signal": int(sig), "manifest": str(b.manifest), "expect": b.hash(), "env": b.env,
            "cwd": str(b.tmp)}
    return subprocess.run([sys.executable, "-c", STOP_CHILD, json.dumps(args)], timeout=60,
                          capture_output=True, text=True, stdin=subprocess.DEVNULL)


@K
def test_a_kill_after_a_rename_leaves_whole_files_and_the_next_run_says_so(b, k):
    h = b.hash()
    p = _stopped(b, k, signal.SIGKILL)
    assert p.returncode == -signal.SIGKILL, p.stderr
    for n, name in enumerate(FILES):
        f = b.top / name
        if n <= k:
            assert f.read_text() == NEW[name]
        else:
            assert f.read_text() == OLD[name][0] if name in OLD else not f.exists()
    left = [n for n in os.listdir(b.top) if n.startswith(gb.STAGED)]
    assert len(left) == 3 - k
    if left:
        err = b.refused(*left)
        assert "a stopped batch left" in err
        rc, _, again = b.run(h, _no_ask)
        assert rc == 1 and left[0] in again
        for n in left:
            (b.top / n).unlink()
    rc, _, err = b.run(h, _no_ask)
    assert rc == 1 and f"{k + 1} of 4 files already as drafted" in err
    if k < 3:
        assert b.run(b.hash(), Tty())[0] == 0
    written(b)


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT, signal.SIGHUP])
def test_a_signal_during_the_write_waits_for_its_end(b, sig):
    p = _stopped(b, 1, sig)
    assert "wrote 4 files" in p.stdout or p.returncode == -sig, p.stderr
    written(b)
    assert len(list((b.state / "agentik-session" / "gates").iterdir())) == 1


def test_no_backup_or_second_name_is_on_the_disk_during_the_write(b, monkeypatch):
    seen = []

    def look(e, w, name):
        olds = {t.encode() for t, _ in OLD.values()}
        for n in os.listdir(b.top):
            if n.startswith(gb.STAGED):
                p = b.top / n
                seen.append(n)
                assert p.read_bytes() not in olds and p.stat().st_nlink == 1
    for k in range(4):
        _at(monkeypatch, k, look)
    assert b.run(b.hash(), Tty())[0] == 0 and seen


# ---- G7: the record ------------------------------------------------------------------------------

HEAD_OF = gb.head_of


def test_the_record_of_an_approval(b, monkeypatch):
    monkeypatch.setattr(gb, "head_of", HEAD_OF)
    h, tty = b.hash(), Tty()
    rc, out, _ = b.run(h, tty)
    assert rc == 0
    path, = (b.state / "agentik-session" / "gates").iterdir()
    assert f"record: {path}\n" in out and stat.S_IMODE(path.stat().st_mode) == 0o600
    assert re.fullmatch(r"\d{8}T\d{6}Z-" + h[:12] + r"\.json", path.name)
    doc = json.loads(path.read_text())
    assert doc["hash"] == h and doc["top"] == doc["real_top"] == str(b.top)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=b.top, capture_output=True, text=True)
    assert doc["branch"] == "main" and doc["head"] == head.stdout.strip() != ""
    assert doc["terminal"] == "ttys009" and doc["version"]
    assert [f["file"] for f in doc["files"]] == FILES
    import hashlib
    assert doc["files"][0]["new"] == hashlib.sha256(NEW["a/one.md"].encode()).hexdigest()
    assert doc["files"][0]["old"] == hashlib.sha256(OLD["a/one.md"][0].encode()).hexdigest()
    assert doc["files"][2]["old"] is None
    assert CODE.search(tty.said).group(1).decode() not in path.read_text()


def test_a_record_that_cannot_be_written_warns_and_keeps_the_files(b):
    h = b.hash()
    b.state.write_text("in the way\n")
    rc, out, err = b.run(h, Tty())
    assert rc == 0 and "warning: the files are written, but no record" in err
    assert "record:" not in out
    written(b)


def test_a_batch_already_written_is_refused(b):
    assert b.run(b.hash(), Tty())[0] == 0
    b.refused("every file is already as drafted")
