"""Packet lr4-stranded: the sweep that finds a line nobody closed, whatever box it is in
(design/42 §3 D, items 15 and 16).

Every case runs in the per-test temp HOME and state root (conftest) with temp checkouts under
`tmp_path`; no live state, box or map is read. The names are made up: `alpha` is the addressee
and the answerer, `beta` a sender, `gamma` a repo alpha answers for."""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from claude_session import lines, stranded

from test_in3_line import call, checkout, ctx, forge, send, state, two  # noqa: F401
from test_lr2_answers import files, map_file, three, write_map  # noqa: F401
from test_lr3_standing import _break, verb

DAY = 86400
HOUR = 3600
ID = "0123456789ab"


@pytest.fixture(autouse=True)
def plain(monkeypatch):
    for k in ("CLAUDE_CODE_ENTRYPOINT", "CLAUDE_PROJECT_DIR", "CLAUDE_SESSION_HELPER"):
        monkeypatch.delenv(k, raising=False)


def put(to, frm, name, /, folder="", age=2 * DAY, **fields) -> Path:
    """A pointer of `age` in `to`'s box, in `folder`."""
    p = forge(to, frm, name=name, **{"sent": time.time() - age, **fields})
    if folder:
        (p.parent / folder).mkdir(exist_ok=True)
        p = p.rename(p.parent / folder / p.name)
    return p


def text_line(to, frm, name, **kw) -> Path:
    return put(to, frm, name, form="text", file=None, **{"from": None}, **kw)


def rows(capsys, *argv) -> list:
    rc, out, err = verb(capsys, "list", "--stranded", "--json", *argv)
    assert rc == 0, err
    return json.loads(out)["rows"]


def said(capsys, *argv) -> list:
    rc, out, err = verb(capsys, "list", "--stranded", *argv)
    assert rc == 0, err
    return out.splitlines()


def five(tmp_path, alpha, beta, age=2 * DAY) -> dict:
    """Each of the five kinds, in alpha's box and in a gone checkout's: id to its state."""
    put(alpha, beta, "a" * 12, age=age)
    put(alpha, beta, "b" * 12, lines.TAKEN, age=age)
    put(alpha, beta, "c" * 12, lines.AGAIN, age=age)
    (lines.box(state(), str(alpha.resolve())) / f"{'c' * 12}.opened").touch()
    text_line(alpha, beta, "d" * 12, age=age)
    put(alpha, beta, "e" * 12, age=age, closes="f" * 12)
    put(alpha, beta, "1" * 12, lines.ASIDE, age=age)
    delta = checkout(tmp_path, "delta")
    put(delta, beta, "2" * 12, age=age)
    shutil.rmtree(delta)
    return {"a" * 12: "waiting", "b" * 12: "taken", "c" * 12: "opened", "d" * 12: "waiting",
            "e" * 12: "waiting", "1" * 12: "set aside", "2" * 12: "waiting",
            None: "checkout gone"}


# Acceptance 1, A1: the five kinds, AGE, a clean box, a read and nothing more.

def test_a1_a_row_for_each_of_the_five_kinds(two, tmp_path, capsys):
    alpha, beta = two
    want = five(tmp_path, alpha, beta)
    got = rows(capsys, "--all")
    assert {r["id"]: r["state"] for r in got} == want and len(got) == len(want)
    assert all(set(r) - {"why"} == {"id", "state", "age", "box", "sender", "head"} for r in got)
    by = {r["id"]: r for r in got}
    a = str(alpha.resolve())
    assert by["a" * 12] == {"id": "a" * 12, "state": "waiting", "age": "2d", "box": a,
                            "sender": str(beta.resolve()), "head": "a plain head"}
    assert by["d" * 12]["sender"] == lines.NO_SENDER
    assert by[None]["box"] == str((tmp_path / "code").resolve() / "delta") \
        or by[None]["box"].endswith("delta")
    assert by[None]["age"] == "2d" and by[None]["sender"] is by[None]["head"] is None
    assert by["1" * 12]["sender"] is by["1" * 12]["head"] is None and by["1" * 12]["why"]


def test_a1_none_aged_is_listed_under_age_and_the_other_two_are(two, tmp_path, capsys):
    alpha, beta = two
    five(tmp_path, alpha, beta, age=23 * HOUR)
    assert {(r["id"], r["state"]) for r in rows(capsys, "--all")} \
        == {("1" * 12, "set aside"), (None, "checkout gone")}


@pytest.mark.parametrize("age,older,listed", [
    (2 * HOUR, "1h", True), (2 * HOUR, "3h", False), (2 * HOUR, "119m", True),
    (2 * HOUR, "7300s", False), (3 * DAY, "2d", True), (3 * DAY, "4d", False),
    (30 * HOUR, None, True), (5, "0s", True)])
def test_a1_older(two, capsys, age, older, listed):
    alpha, beta = two
    put(alpha, beta, ID, age=age)
    put(alpha, beta, "b" * 12, lines.TAKEN, age=age)
    text_line(alpha, beta, "d" * 12, age=age)
    got = rows(capsys, *(() if older is None else ("--older", older)))
    assert len(got) == (3 if listed else 0)


@pytest.mark.parametrize("bad", ["", "1", "d", "-1d", "1.5d", "1w", "1d ", "1D", "١d",
                                 "9" * 10 + "d", "9" * 5000 + "s", "nan", "1d1h", "1d\n"])
def test_a1_a_bad_older_is_refused(two, capsys, bad):
    alpha, beta = two
    put(alpha, beta, ID)
    rc, out, err = verb(capsys, "list", "--stranded", f"--older={bad}")
    assert rc == 2 and out == "" and "is no age" in err and len(err) < 2000


@pytest.mark.parametrize("argv", [("--older", "1d"), ("--all",)])
def test_a1_older_and_all_want_stranded(two, capsys, argv):
    rc, out, err = verb(capsys, "list", *argv)
    assert rc == 2 and out == "" and "--stranded" in err


def test_a1_a_clean_box_lists_nothing(two, tmp_path, capsys, monkeypatch):
    alpha, beta = two
    assert rows(capsys) == rows(capsys, "--all") == said(capsys) == []      # no state root
    for lid in (send(beta, alpha), send(beta, alpha, "# another")):
        assert lid in ctx(call("UserPromptSubmit", alpha))
        lines.close(state(), str(alpha.resolve()), lid, "done")
    text_line(alpha, beta, "d" * 12, folder=lines.TAKEN)                    # printed notices
    put(alpha, beta, "e" * 12, lines.AGAIN, closes="f" * 12)
    put(alpha, beta, "c" * 12, lines.CLOSED, closed={"as": "done", "at": 1.0, "note": None})
    assert rows(capsys, "--older", "1h") == said(capsys) == []
    assert rows(capsys, "--older", "1h", "--all") == []


def test_a1_it_reads_only(two, tmp_path, capsys):
    alpha, beta = two
    five(tmp_path, alpha, beta)
    put(alpha, beta, "3" * 12, head=7)                  # a take would set it aside
    put(alpha, beta, "4" * 12, lines.CLOSED, age=90 * DAY,
        closed={"as": "done", "at": 1.0, "note": None})
    box = lines.box(state(), str(alpha.resolve()))
    (box / lines.ASIDE / "5.json").write_bytes(b"\xff{")

    def seen():
        return {str(p): (p.lstat().st_ino, p.lstat().st_mtime_ns, p.lstat().st_mode,
                         p.read_bytes() if p.is_file() else None)
                for p in [state(), *state().rglob("*")]}
    was = seen()
    for argv in ((), ("--all",), ("--older", "0s"), ("--all", "--json")):
        rc, out, err = verb(capsys, "list", "--stranded", *argv)
        assert rc == 0 and out, err
    assert seen() == was


def test_a1_a_waiting_line_a_take_would_set_aside_is_set_aside(two, capsys):
    """As `list` reads it: no pointer's fields, another checkout's, closed where it waits."""
    alpha, beta = two
    put(alpha, beta, "3" * 12, age=5, head=7)
    put(alpha, beta, "4" * 12, age=5, to=str(beta.resolve()))
    put(alpha, beta, "5" * 12, age=5, closed={"as": "done", "at": 1.0, "note": None})
    put(alpha, beta, "6" * 12, age=5, file="/nowhere/x.md")
    put(alpha, beta, "7" * 12, age=5)
    got = {r["id"]: (r["state"], r.get("why"), r["sender"], r["head"]) for r in rows(capsys)}
    assert got == {k * 12: ("set aside", w, None, None) for k, w in (
        ("3", lines.NO_POINTER), ("4", lines.ELSEWHERE), ("5", lines.NO_POINTER),
        ("6", lines.OUTSIDE))}


def test_a1_a_printed_request_whose_sender_moved_is_still_taken(two, capsys):
    """Its take judged it; `show` and the count call it taken, and so does the sweep."""
    alpha, beta = two
    put(alpha, beta, ID, lines.TAKEN, file="/nowhere/x.md")
    shutil.rmtree(beta)
    assert [(r["id"], r["state"]) for r in rows(capsys)] == [(ID, "taken")]


def test_a1_a_box_whose_checkout_became_a_worktree_is_gone(two, tmp_path, capsys):
    alpha, beta = two
    delta = checkout(tmp_path, "delta")
    put(delta, beta, ID, lines.CLOSED, closed={"as": "done", "at": 1.0, "note": None})
    assert rows(capsys, "--all") == []
    shutil.rmtree(delta / ".git")
    (delta / ".git").write_text("gitdir: /nowhere\n")
    got = rows(capsys, "--all")
    assert [(r["id"], r["state"], r["box"]) for r in got] \
        == [(None, "checkout gone", str(delta.resolve()))]
    assert rows(capsys) == []


# Acceptance 2, A2: the answerer's scope, every box, a map's fault, the object.

def scoped(alpha, beta, gamma):
    put(alpha, beta, "a" * 12)
    put(gamma, beta, "b" * 12)
    put(beta, alpha, "c" * 12)


def test_a2_the_answerers_scope_is_the_map(three, capsys, monkeypatch):
    alpha, beta, gamma = three
    scoped(alpha, beta, gamma)
    assert {r["id"]: r["box"] for r in rows(capsys)} \
        == {"a" * 12: str(alpha.resolve()), "b" * 12: str(gamma.resolve())}
    for co, lid in ((beta, "c" * 12), (gamma, "b" * 12)):
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(co))
        assert [r["id"] for r in rows(capsys)] == [lid]
    map_file().unlink()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(alpha))
    assert [r["id"] for r in rows(capsys)] == ["a" * 12]


def test_a2_an_answered_repo_that_is_gone_is_in_its_answerers_scope(three, capsys):
    alpha, beta, gamma = three
    scoped(alpha, beta, gamma)
    shutil.rmtree(gamma)
    assert {(r["id"], r["state"]) for r in rows(capsys)} == {
        ("a" * 12, "waiting"), ("b" * 12, "waiting"), (None, "checkout gone")}


def test_a2_all_covers_every_box_from_any_folder(three, tmp_path, capsys, monkeypatch):
    alpha, beta, gamma = three
    scoped(alpha, beta, gamma)
    assert {r["id"] for r in rows(capsys, "--all")} == {"a" * 12, "b" * 12, "c" * 12}
    nowhere = tmp_path / "nowhere"
    nowhere.mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(nowhere))
    assert {r["id"] for r in rows(capsys, "--all")} == {"a" * 12, "b" * 12, "c" * 12}
    rc, out, err = verb(capsys, "list", "--stranded")
    assert rc == 2 and out == "" and "in no checkout" in err


@pytest.mark.parametrize("how", ["tab", "mode0", "fifo", "folder"])
def test_a2_a_map_fault_covers_the_checkout_alone_and_says_so(three, capsys, how):
    alpha, beta, gamma = three
    scoped(alpha, beta, gamma)
    _break(how)
    try:
        rc, out, err = verb(capsys, "list", "--stranded", "--json")
        assert rc == 0 and [r["id"] for r in json.loads(out)["rows"]] == ["a" * 12]
        assert "answers.yaml" in err and "this checkout alone" in err \
            and len(err.splitlines()) == 1
        rc, out, err = verb(capsys, "list", "--stranded", "--all")
        assert rc == 0 and err == "" and len(out.splitlines()) == 3      # no map is read
    finally:
        os.chmod(map_file().parent, 0o755)


def test_a2_json_holds_the_texts_rows(two, tmp_path, capsys):
    alpha, beta = two
    five(tmp_path, alpha, beta)
    rc, out, err = verb(capsys, "list", "--stranded", "--all", "--json")
    got = json.loads(out)
    assert got["schema"] == "agentik.session.stranded/1" and got["older"] == DAY
    assert got["checkout"] is None and got["unread"] == []
    assert [stranded.text(r) for r in got["rows"]] == said(capsys, "--all") and len(got["rows"]) == 8
    for r, ln in zip(got["rows"], said(capsys, "--all")):
        for k in ("id", "state", "age", "box", "sender", "head", "why"):
            assert r.get(k) is None or r[k] in ln
    assert json.loads(verb(capsys, "list", "--stranded", "--json")[1])["checkout"] \
        == str(alpha.resolve())
    line = next(ln for ln in said(capsys) if ln.startswith("a" * 12))
    assert line == f"{'a' * 12}  waiting 2d  in {alpha.resolve()}  from {beta.resolve()}: a plain head"


def test_a2_the_plain_list_is_as_it_was(two, capsys):
    alpha, beta = two
    put(alpha, beta, ID)
    assert set(json.loads(verb(capsys, "list", "--json")[1])) == {"checkout", "to", "sent"}


# Acceptance 3, A3: closed where it is, by a shell in the answered repo; no verb moves it.

def test_a3_a_shell_in_the_answered_repo_closes_a_line_stranded_there(three, capsys, monkeypatch):
    alpha, beta, gamma = three
    put(gamma, beta, ID)
    put(gamma, beta, "b" * 12, lines.AGAIN)
    rc, out, err = verb(capsys, "close", ID, "--as", "done")
    assert rc == 2 and files(gamma)[ID][0] == ""            # not from the answerer's own
    for k in ("CLAUDE_PROJECT_DIR", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_ENTRYPOINT"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.chdir(gamma)
    for lid in (ID, "b" * 12):
        rc, out, err = verb(capsys, "close", lid, "--as", "done")
        assert rc == 0, err
        assert files(gamma)[lid][0] == lines.CLOSED
        assert files(beta)[out.strip()][1]["closes"] == lid
    assert not files(alpha)


def test_a3_the_sweep_lists_it_until_it_is_closed(three, capsys, monkeypatch):
    alpha, beta, gamma = three
    put(gamma, beta, ID)
    assert [r["id"] for r in rows(capsys)] == [ID] and files(gamma)[ID][0] == ""
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(gamma))
    assert verb(capsys, "close", ID, "--as", "done")[0] == 0
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(alpha))
    assert rows(capsys) == []


# Acceptance 4, A4: a shown notice reads `opened`; it is a notice first.

def test_a4_a_shown_notice_is_a_notice(two, capsys, monkeypatch):
    alpha, beta = two
    text_line(alpha, beta, "d" * 12, folder=lines.TAKEN)
    put(alpha, beta, "e" * 12, lines.AGAIN, closes="f" * 12)
    text_line(alpha, beta, "1" * 12)
    for lid in ("d" * 12, "e" * 12, "1" * 12):
        assert verb(capsys, "show", lid)[0] == 0
    assert {it["state"] for it in json.loads(verb(capsys, "list", "--json")[1])["to"]} == {"opened"}
    assert [(r["id"], r["state"]) for r in rows(capsys)] == [("1" * 12, "waiting")]


# Acceptance 5, A5: any number and any shape, and the good rows stay.

NUMBERS = ["1" + "0" * 400, "-1" + "0" * 400, "1" + "0" * 3900, "NaN", "Infinity", "-Infinity",
           "1e308", "-1e308", "1e-320", "-0.0", "true", "null", '"x"', "[]", "{}", '"\\u0000"',
           '"\\ud800"']
FIELDS = ["sent", "closed", "closes", "for", "by", "to", "from", "file", "head", "id", "form"]


@pytest.mark.parametrize("raw", NUMBERS, ids=lambda r: r[:6])
def test_a5_any_value_in_any_field_raises_nothing(two, capsys, raw):
    alpha, beta = two
    n, kept = 0, put(alpha, beta, ID)
    for f in ("", lines.TAKEN, lines.AGAIN, lines.CLOSED, lines.ASIDE):
        for field in FIELDS:
            n += 1
            p = put(alpha, beta, f"{n:012x}", f, **{field: "@@"})
            p.write_text(p.read_text().replace('"@@"', raw))
    for argv in ((), ("--all",)):
        got = {r["id"]: r for r in rows(capsys, *argv)}
        assert got[ID]["state"] == "waiting" and kept.exists()
        assert all(len(r["age"]) < 16 for r in got.values())
        assert all(len(ln) < 1000 for ln in said(capsys, *argv))
        aside = [r for r in got.values() if r["state"] == "set aside"]
        assert aside and all(r["sender"] is r["head"] is None and r["why"] for r in aside)


SHAPES = {"brackets": b"[" * 4000, "braces": b'{"a":' * 700, "empty": b"", "nul": b"\0" * 90,
          "list": b"[]", "long": b'{"a": "' + b"x" * 100000 + b'"}', "bytes": b"\xff\xfe",
          "digits": b"9" * 4090}


@pytest.mark.parametrize("shape", sorted(SHAPES))
@pytest.mark.parametrize("folder", ["", lines.TAKEN, lines.CLOSED, lines.ASIDE])
def test_a5_any_shape_on_disk_raises_nothing(two, capsys, shape, folder):
    alpha, beta = two
    put(alpha, beta, ID)
    put(alpha, beta, "b" * 12, folder).write_bytes(SHAPES[shape])
    got = {r["id"]: r for r in rows(capsys)}
    assert got[ID]["state"] == "waiting"
    if folder != lines.CLOSED:
        assert got["b" * 12]["state"] == "set aside" and got["b" * 12]["why"] \
            == (lines.TOO_LONG if shape == "long" else lines.NO_POINTER)
    assert rows(capsys, "--all") and verb(capsys, "list")[0] == 0
    assert verb(capsys, "list", "--json")[0] == 0 and verb(capsys, "show", "b" * 12)[0] in (0, 2)


def test_a5_a_name_that_breaks_a_line_is_one_clean_row(two, capsys):
    alpha, beta = two
    p = put(alpha, beta, ID)
    p.rename(p.parent / "x\n0 y\x1b[31m.json")
    put(alpha, beta, "b" * 12, head="one\x1b[31m\ntwo", **{"from": str(beta.resolve())})
    out = said(capsys)
    assert len(out) == 2 and not any("\x1b" in ln or "two" in ln for ln in out)


def test_a5_odd_things_in_a_box_take_no_row_away(two, tmp_path, capsys):
    alpha, beta = two
    box = put(alpha, beta, ID).parent
    os.mkfifo(box / f"{'b' * 12}.json")
    (box / f"{'c' * 12}.json").mkdir()
    os.symlink("/nowhere", box / f"{'d' * 12}.json")
    (box / lines.TAKEN).write_text("a file where a folder would be")
    os.symlink(box / lines.ASIDE, box / lines.ASIDE)
    (box.parent / "a-file").write_text("x")
    os.symlink("/nowhere", box.parent / "dead")
    os.symlink(box.parent / "loop", box.parent / "loop")
    (box.parent / "empty-0123456789abcdef").mkdir()
    assert [r["id"] for r in rows(capsys)] == [r["id"] for r in rows(capsys, "--all")] == [ID]


def test_a5_a_box_whose_lines_name_no_checkout_is_shown_by_its_folder(two, capsys):
    alpha, beta = two
    b = state() / lines.DIR / "delta-0123456789abcdef"
    b.mkdir(parents=True)
    (b / f"{ID}.json").write_text(json.dumps({"to": str(alpha.resolve())}))
    (b / f"{'b' * 12}.json").write_text("[")
    got = rows(capsys, "--all")
    assert [(r["id"], r["state"], r["box"]) for r in got] == [
        (x, "set aside", b.name) for x in (ID, "b" * 12)]
    assert rows(capsys) == []


@pytest.mark.parametrize("where", ["lines", "box", "taken"])
@pytest.mark.parametrize("mode", [0, 0o400, 0o100])
def test_a5_a_folder_it_cannot_read_is_said(two, capsys, where, mode):
    alpha, beta = two
    put(alpha, beta, "b" * 12, lines.TAKEN)
    box = put(beta, alpha, ID).parent
    d = {"lines": box.parent, "box": lines.box(state(), str(alpha.resolve())),
         "taken": lines.box(state(), str(alpha.resolve())) / lines.TAKEN}[where]
    os.chmod(d, mode)
    try:
        rc, out, err = verb(capsys, "list", "--stranded", "--all", "--json")
        assert rc == 0 and json.loads(out)["unread"] == [str(d)]
        assert str(d) in err and len(err.splitlines()) == 1
        if where != "lines":
            assert [r["id"] for r in json.loads(out)["rows"]] == [ID]
    finally:
        os.chmod(d, 0o755)


def test_a5_a_line_taken_while_the_sweep_reads_is_not_set_aside(two, capsys, monkeypatch):
    alpha, beta = two
    put(alpha, beta, ID)
    real = lines._load

    def moved(p):
        if p.parent.name != lines.TAKEN and p.exists():
            (p.parent / lines.TAKEN).mkdir(exist_ok=True)
            p.rename(p.parent / lines.TAKEN / p.name)
        return real(p)
    monkeypatch.setattr(lines, "_load", moved)
    assert "set aside" not in [r["state"] for r in rows(capsys)]


def test_a5_a_map_fault_where_stderr_cannot_be_written_exits_0(three, tmp_path):
    alpha, beta, gamma = three
    scoped(alpha, beta, gamma)
    _break("tab")
    tool = Path(__file__).resolve().parent.parent / "plugin" / "bin" / "agentik-session"
    for redirect in ("2</dev/null", "2>&-"):
        r = subprocess.run(["/bin/sh", "-c", f'"$0" line list --stranded {redirect}', str(tool)],
                           stdout=subprocess.PIPE, env=dict(os.environ), cwd=alpha, timeout=60)
        assert r.returncode == 0 and len(r.stdout.splitlines()) == 1, (redirect, r)


# Review 1 (brief 2): F1 to F7 and its second note, each red at 4dbb186a.

def abox(x) -> Path:
    return lines.box(state(), str(Path(x).resolve()))


def swept(capsys, *argv) -> tuple:
    """(the rows as id and state, `unread`, stderr's lines) of one sweep."""
    rc, out, err = verb(capsys, "list", "--stranded", "--json", *argv)
    assert rc == 0, err
    got = json.loads(out)
    return [(r["id"], r["state"]) for r in got["rows"]], got["unread"], err.splitlines()


@pytest.fixture
def shut(tmp_path):
    """A mode set on a path for one test."""
    done = []

    def to(p, mode=0):
        done.append(p)
        os.chmod(p, mode)
        return p
    yield to
    for p in reversed(done):
        os.chmod(p, 0o755)


REFUSED = {"denied": lambda t: t / "locked" / "x", "long": lambda t: "y" * 300,
           "dead": lambda t: t / "nowhere", "loop": lambda t: "d" * 12 + ".json"}


@pytest.mark.parametrize("folder", ["", lines.TAKEN, lines.AGAIN, lines.CLOSING, lines.ASIDE])
@pytest.mark.parametrize("how", sorted(REFUSED))
@pytest.mark.parametrize("argv", [(), ("--all",)])
def test_f1_an_entry_whose_stat_is_refused_is_skipped_alone(two, tmp_path, capsys, shut, how,
                                                             folder, argv):
    alpha, beta = two
    put(alpha, beta, ID, folder)
    put(alpha, beta, "b" * 12, lines.ASIDE)
    (tmp_path / "locked").mkdir()
    bad = abox(alpha) / folder / f"{'d' * 12}.json"
    os.symlink(REFUSED[how](tmp_path), bad)
    shut(tmp_path / "locked")
    got, unread, err = swept(capsys, *argv)
    assert {x for x, _ in got} == {ID, "b" * 12} and len(got) == 2
    assert unread == [str(bad)] and len(err) == 1 and str(bad) in err[0]


@pytest.mark.parametrize("how", ["denied", "long"])
def test_f1_the_list_and_the_take_keep_the_rest_too(two, tmp_path, capsys, shut, how):
    alpha, beta = two
    lid = send(beta, alpha)
    (tmp_path / "locked").mkdir()
    os.symlink(REFUSED[how](tmp_path), abox(alpha) / f"{'d' * 12}.json")
    shut(tmp_path / "locked")
    assert [it["id"] for it in json.loads(verb(capsys, "list", "--json")[1])["to"]] == [lid]
    assert lid in ctx(call("UserPromptSubmit", alpha))


@pytest.mark.parametrize("folder", ["", lines.TAKEN, lines.CLOSED])
def test_f1_a_pointer_that_cannot_be_opened_is_said(two, capsys, shut, folder):
    alpha, beta = two
    put(alpha, beta, ID)
    p = shut(put(alpha, beta, "b" * 12, folder))
    got, unread, err = swept(capsys)
    assert (ID, "waiting") in got and unread == [str(p)] and len(err) == 1
    assert (("b" * 12, "set aside") in got) == (folder != lines.CLOSED)


def test_f1_a_pointer_locked_away_mid_read_is_no_false_row(two, capsys, monkeypatch):
    alpha, beta = two
    put(alpha, beta, ID)
    monkeypatch.setattr(lines, "_load", lambda p: p.unlink(missing_ok=True))
    assert swept(capsys) == ([], [], [])


@pytest.mark.parametrize("argv", [(), ("--all",)])
@pytest.mark.parametrize("mode", [0, 0o400, 0o600])
def test_f2_a_state_root_that_cannot_be_searched_is_said(two, capsys, shut, mode, argv):
    alpha, beta = two
    put(alpha, beta, ID)
    root = shut(state(), mode)
    got, unread, err = swept(capsys, *argv)
    assert got == [] and unread == [str(root)] and len(err) == 1 and str(root) in err[0]


def test_f2_a_state_root_that_is_searched_and_not_listed_is_read(two, capsys, shut):
    alpha, beta = two
    put(alpha, beta, ID)
    shut(state(), 0o100)
    assert swept(capsys, "--all") == ([(ID, "waiting")], [], [])


@pytest.mark.parametrize("what", ["file", "fifo", "dead", "loop"])
@pytest.mark.parametrize("where", ["root", "lines"])
def test_f2_a_state_root_or_lines_that_is_no_folder_is_said(two, capsys, where, what):
    d = state() if where == "root" else state() / lines.DIR
    if d.exists():
        shutil.rmtree(d)
    d.parent.mkdir(parents=True, exist_ok=True)
    {"file": lambda: d.write_text("x"), "fifo": lambda: os.mkfifo(d),
     "dead": lambda: os.symlink("/nowhere", d), "loop": lambda: os.symlink(d, d)}[what]()
    for argv in ((), ("--all",)):
        got, unread, err = swept(capsys, *argv)
        assert got == [] and unread == [str(d)] and len(err) == 1


def test_f2_a_missing_one_is_an_empty_machine(two, capsys):
    for d in (state(), state() / lines.DIR):
        shutil.rmtree(d, ignore_errors=True)
        assert swept(capsys) == swept(capsys, "--all") == ([], [], [])
        state().mkdir(parents=True, exist_ok=True)
    assert swept(capsys, "--all") == ([], [], [])


def test_f2_a_folder_gone_or_shut_after_it_was_asked_is_not_clean(two, capsys, monkeypatch):
    alpha, beta = two
    put(alpha, beta, ID)

    def no(d):
        raise PermissionError(13, "no")
    monkeypatch.setattr(os, "listdir", no)
    assert swept(capsys, "--all")[:2] == ([], [str(state() / lines.DIR)])


@pytest.mark.parametrize("head", ["see this:", "a: b: :", ":", "x ::", "::: ", "", "plain"])
def test_f3_the_texts_head_is_the_objects(two, capsys, head):
    alpha, beta = two
    put(alpha, beta, ID, head=head)
    (ln,), (r,) = said(capsys), rows(capsys)
    frame = f"{ID}  waiting 2d  in {alpha.resolve()}  from {beta.resolve()}"
    assert ln == (f"{frame}: {r['head']}" if r["head"] else frame)
    assert r["head"] == head.strip()


@pytest.mark.parametrize("name", ["e\x1b[31mvil\n0 fake", "b‮idi", "n l\x85"])
def test_f4_the_swept_checkouts_own_path_is_cleaned(two, tmp_path, capsys, monkeypatch, name):
    co = checkout(tmp_path, name)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(co))
    b = abox(co)
    b.mkdir(parents=True)
    (b / f"{ID}.json").write_text("[")
    rc, out, err = verb(capsys, "list", "--stranded")
    clean = lines._clean(str(co.resolve()))
    assert out == f"{ID}  set aside 0s  in {clean}  (no pointer)\n" and err == ""
    assert [r["box"] for r in rows(capsys)] == [clean]


def test_f4_no_path_is_printed_uncleaned_on_stderr(two, tmp_path, capsys, monkeypatch):
    alpha, beta = two
    b = put(alpha, beta, ID).parent
    os.symlink("/nowhere", b / "n\x1b[31m\nfake.json")
    rc, out, err = verb(capsys, "list", "--stranded")
    assert rc == 0 and len(err.splitlines()) == 1 and "\x1b" not in err
    nowhere = tmp_path / "no\x1b[31m\nwhere"
    nowhere.mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(nowhere))
    rc, out, err = verb(capsys, "list", "--stranded")
    assert rc == 2 and "in no checkout" in err and "\x1b" not in err \
        and len(err.splitlines()) == 1


@pytest.mark.parametrize("left", ["bad pointer", "sessions", "empty", "closed"])
def test_f5_a_mapped_checkout_that_is_gone_has_its_row(three, capsys, left):
    alpha, beta, gamma = three
    p = put(gamma, beta, ID)
    was, b = str(gamma.resolve()), abox(gamma)
    if left == "bad pointer":
        p.write_text("[")
    elif left == "closed":
        (b / lines.CLOSED).mkdir()
        p.rename(b / lines.CLOSED / p.name).write_text("[")
    else:
        p.unlink()
        if left == "sessions":
            (b / "sessions").mkdir()
    assert "checkout gone" not in [r["state"] for r in rows(capsys)]
    shutil.rmtree(gamma)
    got = rows(capsys)
    assert [(r["id"], r["state"]) for r in got] \
        == [(None, "checkout gone")] + [(ID, "set aside")] * (left == "bad pointer")
    assert {r["box"] for r in got} == {was}
    assert "-  checkout gone" in said(capsys)[0]


@pytest.mark.parametrize("how", ["no git", "worktree", "file", "link"])
def test_f5_a_mapped_checkout_that_is_no_longer_one(three, tmp_path, capsys, how):
    alpha, beta, gamma = three
    was = str(gamma.resolve())
    (abox(gamma) / "sessions").mkdir(parents=True)
    if how in ("no git", "worktree"):
        shutil.rmtree(gamma / ".git")
        if how == "worktree":
            (gamma / ".git").write_text("gitdir: /nowhere\n")
    else:
        moved = tmp_path / "code" / "moved"
        gamma.rename(moved)
        os.symlink(moved, gamma) if how == "link" else gamma.write_text("x")
    assert [(r["state"], r["box"]) for r in rows(capsys)] == [("checkout gone", was)]


@pytest.mark.parametrize("name", ["GAMMA", "straße", "İz", "ŉa", "ée", "gamma"])
def test_f5_a_mapped_checkout_that_stands_has_none(two, tmp_path, capsys, name):
    """However its name folds: what is asked of the disk is the map's spelling, not the key."""
    alpha, beta = two
    co = checkout(tmp_path, name)
    write_map({"answer": (alpha, [co])})
    (abox(co) / "sessions").mkdir(parents=True)
    assert swept(capsys) == ([], [], [])
    put(co, beta, ID).write_text("[")
    assert swept(capsys)[0] == [(ID, "set aside")]
    shutil.rmtree(co)
    assert swept(capsys)[0] == [(None, "checkout gone"), (ID, "set aside")]


@pytest.mark.parametrize("from_", ["", lines.TAKEN, lines.AGAIN])
def test_f6_a_close_cut_between_its_renames_is_a_request_not_closed(two, capsys, monkeypatch,
                                                                    from_):
    alpha, beta = two
    put(alpha, beta, ID, from_, age=9 * DAY)
    (abox(alpha) / f"{ID}.opened").touch()
    real = os.link

    def cut(a, b, **kw):
        if Path(b).parent.name == lines.CLOSED:
            raise KeyboardInterrupt
        return real(a, b, **kw)
    monkeypatch.setattr(os, "link", cut)
    with pytest.raises(KeyboardInterrupt):
        lines.close(state(), str(alpha.resolve()), ID, "done")
    monkeypatch.setattr(os, "link", real)
    assert (abox(alpha) / lines.CLOSING / f"{ID}.json").exists()
    for argv in ((), ("--all",)):
        (r,) = rows(capsys, *argv)
        assert (r["id"], r["state"], r["age"], r["sender"], r["head"]) \
            == (ID, "taken", "9d", str(beta.resolve()), "a plain head")
    assert rows(capsys, "--older", "10d") == []


def test_f6_what_else_is_in_closing(two, capsys):
    """A notice is no request; a bad one is set aside; one whose close went through is closed."""
    alpha, beta = two
    text_line(alpha, beta, "d" * 12, folder=lines.CLOSING)
    put(alpha, beta, "e" * 12, lines.CLOSING, closes="f" * 12)
    put(alpha, beta, "a" * 12, lines.CLOSING, head=7)
    put(alpha, beta, "b" * 12, lines.CLOSING)
    put(alpha, beta, "b" * 12, lines.CLOSED, closed={"as": "done", "at": 1.0, "note": None})
    put(alpha, beta, "c" * 12, lines.CLOSING, file="/nowhere/x.md")
    assert swept(capsys)[0] == [("a" * 12, "set aside"), ("c" * 12, "taken")]


STEPS = [("", lines.TAKEN), (lines.TAKEN, lines.AGAIN), ("", lines.ASIDE), ("", lines.CLOSING),
         (lines.TAKEN, lines.CLOSING), (lines.AGAIN, lines.ASIDE), (lines.CLOSING, lines.ASIDE)]


@pytest.mark.parametrize("src,dest", STEPS)
@pytest.mark.parametrize("sent", [None, True])
@pytest.mark.parametrize("when", ["before", "after"])
def test_f7_one_line_has_one_row_whatever_is_renamed(two, capsys, monkeypatch, src, dest, sent,
                                                     when):
    alpha, beta = two
    p = put(alpha, beta, ID, src, **({} if sent is None else {"sent": "x"}))
    os.utime(p, (time.time() - 2 * DAY,) * 2)
    real = lines._load

    def step():
        if p.exists():
            (abox(alpha) / dest).mkdir(exist_ok=True)
            p.rename(abox(alpha) / dest / p.name)

    def moved(q):
        if when == "before":
            step()
        got = real(q)
        step()
        return got
    monkeypatch.setattr(lines, "_load", moved)
    (r,) = rows(capsys)
    assert r["id"] == ID and not p.exists()
    good = sent is None and dest != lines.ASIDE
    assert r["state"] == ("taken" if good else "set aside")


def test_f7_a_line_closed_while_the_sweep_reads_has_no_row(two, capsys, monkeypatch):
    alpha, beta = two
    put(alpha, beta, ID)
    real = lines._load

    def closed(p):
        got = real(p)
        monkeypatch.setattr(lines, "_load", real)
        lines.close(state(), str(alpha.resolve()), ID, "done")
        return got
    monkeypatch.setattr(lines, "_load", closed)
    assert rows(capsys) == []


def test_f7_a_line_moved_twice_past_the_read_keeps_one_row(two, capsys, monkeypatch):
    alpha, beta = two
    p = put(alpha, beta, ID)
    real, at = lines._load, [p]

    def moved(q):
        got = real(q)
        f = {"": lines.TAKEN, lines.TAKEN: lines.AGAIN, lines.AGAIN: "elsewhere"}
        to = abox(alpha) / f[q.parent.name if q.parent != abox(alpha) else ""]
        to.mkdir(exist_ok=True)
        at.append(q.rename(to / q.name))
        return got
    monkeypatch.setattr(lines, "_load", moved)
    assert swept(capsys)[0] == [(ID, "taken")] and len(at) == 4


def test_f7_of_two_files_with_one_id_the_good_one_is_the_row(two, capsys):
    alpha, beta = two
    put(alpha, beta, ID, lines.ASIDE)
    put(alpha, beta, ID)
    assert swept(capsys)[0] == [(ID, "waiting")]
    put(alpha, beta, ID, age=5)                             # under AGE: the one set aside
    assert swept(capsys)[0] == [(ID, "set aside")]


@pytest.mark.parametrize("argv", [(), ("--all",)])
def test_note2_a_link_in_lines_is_passed_over(three, tmp_path, capsys, argv):
    alpha, beta, gamma = three
    put(alpha, beta, ID, age=5)
    put(alpha, beta, "b" * 12)
    away = tmp_path / "away"
    away.mkdir()
    (away / f"{'c' * 12}.json").write_text("[")
    links = {abox(gamma): abox(alpha), abox(alpha).parent / "x-0123456789abcdef": away,
             abox(alpha).parent / "dead": Path("/nowhere")}
    for ln, to in links.items():
        os.symlink(to, ln)
    got, unread, err = swept(capsys, *argv)
    assert got == [("b" * 12, "waiting")]
    assert unread == sorted(map(str, links if argv else [abox(gamma)]))     # said, never clean


def test_note2_a_linked_folder_of_a_box_is_passed_over(two, tmp_path, capsys):
    alpha, beta = two
    put(alpha, beta, ID)
    put(beta, alpha, "b" * 12, lines.TAKEN)
    os.symlink(abox(beta) / lines.TAKEN, abox(alpha) / lines.TAKEN)
    assert swept(capsys)[:2] == ([(ID, "waiting")], [str(abox(alpha) / lines.TAKEN)])
