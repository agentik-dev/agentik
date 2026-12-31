"""Row s2-gate-import-drift (hq ADR 138): the finished gate jobs whose result is not in the
machine's store are counted where a person sees them, `gate status` and `doctor`; a job whose
own write to the store failed says so on its result line's stderr; `gate import-results
--check` counts and writes nothing. Each queue, home and store is under the test's temp folder;
the count's time limit is lowered here."""
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from agentik_core import state_db
from agentik_term import term
from claude_session import cli, commit, deliver, doctor, gate, land, resolver

from test_doctor import machine  # noqa: F401 - the fixture
from test_gate import ENV, World
from test_s2_gate_dualwrite import installed_store  # noqa: F401 - the fixture
from test_s2_gate_dualwrite import COLUMNS, HIGH, STOP, make_store, rows, serve, store_path, tree

DRIFT = re.compile(r"^gate: (\d+) finished jobs? (is|are) not in the store \(state\.db\); "
                   r"agentik session gate import-results$")
HEADER = re.compile(r"^\s*\S+\s+(healthy|degraded|unhealthy|unknown)\b")
UNREAD = re.compile(r"^gate: the store \(state\.db\) could not be read, so the finished jobs "
                    r"not in it are not counted: .+$")


@pytest.fixture
def m_(tmp_path, monkeypatch):
    """A world whose root is the CLI's own, its home and its store in the temp folder; no
    runner is started and the clock stands."""
    w = World(tmp_path)
    monkeypatch.setenv("HOME", str(w.home))
    monkeypatch.setenv("XDG_STATE_HOME", str(w.home / ".local" / "state"))
    monkeypatch.delenv("AGENTIK_STATE_DB", raising=False)
    w.root = Path(cli.resolver.state_dir(os.environ))
    assert str(w.root).startswith(str(tmp_path))
    monkeypatch.setattr(gate, "spawn_serve", lambda root, popen=None: False)
    monkeypatch.setattr(cli, "_disk_largest", lambda env, root: None)
    now = w.t + 600
    monkeypatch.setattr(time, "time", lambda: now)
    return w


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            rc = cli.main(list(argv))
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else 1
    return rc, out.getvalue(), err.getvalue()


def forget(db):
    """The store with no `gate_jobs` row, as a store made after the jobs ran leaves it."""
    with contextlib.closing(sqlite3.connect(str(db))) as c:
        c.execute("DELETE FROM gate_jobs")
        c.commit()


def digest(folder) -> dict:
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(Path(folder).rglob("*")) if p.is_file()}


def holder(db):
    """A writer that holds the store whole: WAL readers wait on it (`locking_mode`)."""
    c = sqlite3.connect(str(db), isolation_level=None, check_same_thread=False)
    c.execute("PRAGMA locking_mode = EXCLUSIVE")
    c.execute("BEGIN EXCLUSIVE")
    c.execute("DELETE FROM gate_jobs WHERE job_id = 'none'")
    return c


# ---- A1: the count, in `gate status` ---------------------------------------------------------

def test_status_counts_what_the_store_lacks_and_is_the_base_at_zero(m_):
    w = m_
    serve(w), serve(w)
    base = run("gate", "status")
    assert base[0] == 0 and "state.db" not in base[1] + base[2]
    db = make_store(w)                                       # 2 results, no row of either
    rc, out, err = run("gate", "status")
    assert (rc, err) == (0, base[2])
    assert out.startswith(base[1]) and DRIFT.match(out[len(base[1]):].rstrip("\n"))
    assert out[len(base[1]):].count("\n") == 1 and DRIFT.match(out.splitlines()[-1]).group(1) == "2"
    assert run("gate", "import-results")[:2] == (0, "imported 2\n")
    assert run("gate", "status") == base                     # after the verb: the base's bytes
    forget(db)
    with contextlib.closing(sqlite3.connect(str(db))) as c:  # one row back: the count is 1
        row = state_db._gate_row(w.result(sorted(os.listdir(gate.gate_dir(w.root)))[0]), "x")
        c.execute("INSERT INTO gate_jobs (%s) VALUES (%s)" % (COLUMNS, ",".join("?" * 18)), row)
        c.commit()
    assert DRIFT.match(run("gate", "status")[1].splitlines()[-1]).group(1) == "1"


def test_status_at_zero_and_with_no_store_is_the_base(m_):
    w = m_
    base = run("gate", "status")
    make_store(w)
    assert run("gate", "status") == base                     # a store, no job: 0
    serve(w)                                                 # the dual write: its row, 0
    with_job = run("gate", "status")
    assert "state.db" not in with_job[1] and len(rows(store_path(w))) == 1
    os.unlink(store_path(w))
    assert run("gate", "status") == with_job                 # no store: as today


def test_status_json_is_unchanged(m_):
    w = m_
    serve(w)
    base = run("gate", "status", "--json")
    forget(make_store(w))
    assert run("gate", "status", "--json") == base


# ---- A1: the count, in `doctor` --------------------------------------------------------------

def test_doctor_counts_and_is_the_base_at_zero(machine, tmp_path, monkeypatch):  # noqa: F811
    env = machine.env
    monkeypatch.setattr(time, "time", lambda: 1.8e9)
    root = Path(resolver.state_dir(env))
    (tmp_path / "w").mkdir()
    w = World(tmp_path / "w")
    w.root = root
    serve(w), serve(w)

    def read():
        """The exit and the text, the header's count of the rows aside: a row moves it."""
        rep = doctor.run(env, machine.repo)
        return doctor.exit_code(rep), "\n".join(
            ln for ln in doctor.render(rep, width=400).splitlines() if not HEADER.match(ln))
    base = read()
    db = Path(gate.store_path(env))
    db.parent.mkdir(parents=True, exist_ok=True)
    state_db.open(str(db), create=True).close()
    rc, text = read()
    assert rc == base[0]
    new = [ln for ln in text.splitlines() if ln not in base[1].splitlines()]
    assert len(new) == 2 and "gate-store" in new[0] and "2 finished jobs" in new[0], text
    assert new[1].split() == ["fix:", "agentik", "session", "gate", "import-results"], text
    with contextlib.closing(state_db.open(str(db), create=True)) as c:
        state_db.import_results(c, str(gate.gate_dir(root)))
    assert read() == base
    os.unlink(db)
    assert read() == base
    db.write_bytes(b"not a store, a damaged file " * 40)
    rc, text = read()
    new = [ln for ln in text.splitlines() if ln not in base[1].splitlines()]
    assert rc == base[0] and "gate-store" in new[0] and text.count("fix:") == base[1].count("fix:"), text
    assert "could not be read" in " ".join(" ".join(new).split()), text


# ---- A2: a job's own failed write, on its result line's stderr -------------------------------

def test_a_failed_store_write_is_one_line_on_the_result_lines_stderr(m_, monkeypatch):
    w = m_
    make_store(w)
    good = serve(w)
    assert run("gate", "wait", good) == (0, gate.wait_line(w.result(good)) + "\n", "")
    real = state_db.upsert_gate_result

    def refuse(*a, **k):
        raise KeyError("made up")
    monkeypatch.setattr(state_db, "upsert_gate_result", refuse)
    bad = serve(w)
    monkeypatch.setattr(state_db, "upsert_gate_result", real)
    ours, theirs = w.result(bad), w.result(good)
    assert ours["exit"] == theirs["exit"] == 0 and set(ours) == set(theirs)
    assert [r[0] for r in rows(store_path(w))] == [good]
    rc, out, err = run("gate", "wait", bad)
    assert (rc, out) == (0, gate.wait_line(ours) + "\n")
    assert err.count("\n") == 1 and err.startswith(f"gate {bad}: state.db not written: ")
    rc, out, err = run("gate", "wait", bad, "--json")
    assert rc == 0 and err.startswith(f"gate {bad}: state.db not written: ")
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        assert cli._gate_within_wait(w.root, {"id": bad}, 5) == 0
    assert out.getvalue() == gate.wait_line(ours) + "\n"
    assert err.getvalue().count("\n") == 1 and "state.db not written" in err.getvalue()


# ---- A3: --check writes nothing, and its codes -----------------------------------------------

def test_check_counts_and_writes_nothing(m_):
    w = m_
    serve(w)
    before = tree(w.home)
    rc, out, err = run("gate", "import-results", "--check")
    assert (rc, out) == (2, "") and "no store" in err and err.count("\n") == 1
    assert tree(w.home) == before
    store_path(w).parent.mkdir(parents=True, exist_ok=True)
    store_path(w).write_bytes(b"")                           # a file that holds no store
    assert run("gate", "import-results", "--check")[0] == 2
    assert store_path(w).read_bytes() == b""
    os.unlink(store_path(w))
    db = store_path(w)
    state_db.open(str(db), create=True).close()
    serve(w)
    forget(db)
    with contextlib.closing(sqlite3.connect(str(db), isolation_level=None)) as c:
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    store, folder = db.read_bytes(), digest(gate.gate_dir(w.root))
    rc, out, err = run("gate", "import-results", "--check")
    assert (rc, err) == (1, "") and DRIFT.match(out.rstrip("\n")).group(1) == "2"
    assert db.read_bytes() == store and digest(gate.gate_dir(w.root)) == folder
    assert rows(db) == []
    assert run("gate", "import-results")[:2] == (0, "imported 2\n")
    assert run("gate", "import-results", "--check") == (0, "not imported 0\n", "")


def test_check_on_a_store_that_cannot_be_read_exits_2(m_):
    w = m_
    serve(w)
    db = make_store(w)
    with contextlib.closing(sqlite3.connect(str(db), isolation_level=None)) as c:
        c.execute("INSERT INTO schema_version VALUES (99, 'x', 'x')")
    rc, out, err = run("gate", "import-results", "--check")
    assert (rc, out) == (2, "") and err.count("\n") == 1 and "could not be read" in err


# ---- A4: read only, inside the limit; a store that cannot be read is one line ----------------

def test_the_count_opens_the_store_read_only(m_, monkeypatch):
    w = m_
    serve(w)
    forget(make_store(w))
    real, seen = state_db.open, []

    def opened(path, **kw):
        seen.append(kw.get("readonly"))
        return real(path, **kw)
    monkeypatch.setattr(state_db, "open", opened)
    assert DRIFT.match(run("gate", "status")[1].splitlines()[-1])
    assert run("gate", "import-results", "--check")[0] == 1
    assert seen and set(seen) == {True}


def test_a_held_store_answers_inside_the_limit(m_, monkeypatch):
    w = m_
    serve(w)
    db = make_store(w)
    forget(db)
    base = run("gate", "status")
    monkeypatch.setattr(gate, "DRIFT_LIMIT", 0.2)
    assert gate.DRIFT_LIMIT < 1 and state_db.BUSY_TIMEOUT_MS >= 1000
    c = holder(db)
    try:
        t0 = time.monotonic()
        rc, out, err = run("gate", "status")
        took = time.monotonic() - t0
    finally:
        c.close()
    assert took < 1.0, took
    assert rc == 0 and UNREAD.match(out.splitlines()[-1]), out
    assert DRIFT.match(base[1].splitlines()[-1])
    assert out.splitlines()[:-1] == base[1].splitlines()[:-1]


def test_a_slow_open_is_cut_at_the_limit(m_, monkeypatch):
    w = m_
    serve(w)
    forget(make_store(w))
    monkeypatch.setattr(gate, "DRIFT_LIMIT", 0.1)
    real = state_db.open

    def slow(path, **kw):
        time.sleep(0.6)
        return real(path, **kw)
    monkeypatch.setattr(state_db, "open", slow)
    t0 = time.monotonic()
    got = gate.store_drift(w.root, os.environ)
    assert time.monotonic() - t0 < 0.5
    assert got[0] is None and "0.1" in got[1]
    rc, out, err = run("gate", "import-results", "--check")
    assert rc == 2 and "could not be read" in err


@pytest.mark.parametrize("how", ["damaged", "too_new", "link", "unreadable"])
def test_a_store_that_cannot_be_read_is_one_line(m_, how, tmp_path):
    w = m_
    serve(w)
    db = make_store(w)
    forget(db)
    base = run("gate", "status")
    if how == "damaged":
        db.write_bytes(b"not a store at all " * 100)
        for side in ("-wal", "-shm"):
            with contextlib.suppress(FileNotFoundError):
                os.unlink(str(db) + side)
    elif how == "too_new":
        with contextlib.closing(sqlite3.connect(str(db), isolation_level=None)) as c:
            c.execute("INSERT INTO schema_version VALUES (99, 'x', 'x')")
    elif how == "link":
        moved = tmp_path / "elsewhere.db"
        os.rename(db, moved)
        db.symlink_to(moved)
    else:
        if os.geteuid() == 0:
            pytest.skip("root reads a 000 file")
        os.chmod(db, 0)
    try:
        rc, out, err = run("gate", "status")
    finally:
        os.chmod(db, 0o600) if how == "unreadable" else None
    assert (rc, err) == (0, base[2])
    assert out.splitlines()[:-1] == base[1].splitlines()[:-1]
    assert UNREAD.match(out.splitlines()[-1]), out


# ---- A5: no hook runs the count ---------------------------------------------------------------

def test_no_hook_module_names_the_count():
    lib = Path(gate.__file__).parent
    assert "store_drift" in (lib / "gate.py").read_text()
    for name in ("hooks.py", "pretool.py", "waiter.py", "lineguard.py", "guardread.py"):
        p = lib / name
        if p.exists():
            assert "store_drift" not in p.read_text() and "drift_line" not in p.read_text(), name


# ---- build 2: --check compares each result with its row ----------------------------------------

CONFLICT = re.compile(r"^gate: (\d+) finished jobs? (?:differs from its row|differ from their rows) "
                      r"in the store \(state\.db\): (.+); agentik session gate import-results$")
REFUSED = re.compile(r"^gate: (\d+) finished jobs? cannot be compared with the store "
                     r"\(state\.db\), and gate import-results mends none of them: (.+)$")
CHECK = ("gate", "import-results", "--check")


def edit(w, gid, **over):
    """`gid`'s result.json with the keys of `over` set."""
    gate.result_path(w.root, gid).write_text(json.dumps({**w.result(gid), **over}))


def set_row(db, gid, **over):
    with contextlib.closing(sqlite3.connect(str(db))) as c:
        for column, value in over.items():
            c.execute(f"UPDATE gate_jobs SET {column} = ? WHERE job_id = ?", (value, gid))
        c.commit()


def imported(w, n=2):
    """`n` finished jobs, each with its row; the store and the ids."""
    db = make_store(w)
    gids = [serve(w) for _ in range(n)]
    assert run(*CHECK) == (0, "not imported 0\n", "")
    return db, gids


CONFLICTS = {"repo": ("row", {"repo_path": "/made/up"}, "repo"),
             "repo_null_in_the_row": ("row", {"repo_path": None}, "repo"),
             "repo_null_in_the_file": ("file", {"repo": None}, "repo"),
             "head": ("row", {"head_sha": "c" * 40}, "head"),
             "head_null_in_the_row": ("row", {"head_sha": None}, "head"),
             "head_null_in_the_file": ("file", {"head": None}, "head"),
             "exit": ("row", {"exit_code": 1}, "exit"),
             "exit_null_in_the_row": ("row", {"exit_code": None}, "exit"),
             "exit_null_in_the_file": ("file", {"exit": None}, "exit"),
             "all": ("row", {"repo_path": None, "head_sha": "d", "exit_code": 9},
                     "repo, head, exit")}


@pytest.mark.parametrize("name", list(CONFLICTS))
def test_a_row_that_differs_is_a_conflict_until_the_import(m_, name):
    """B1, B2 (a conflict alone) and B4."""
    side, over, fields = CONFLICTS[name]
    db, (gid, other) = imported(m_)
    set_row(db, gid, **over) if side == "row" else edit(m_, gid, **over)
    rc, out, err = run(*CHECK)
    assert (rc, err, out.count("\n")) == (1, "", 1), out
    assert CONFLICT.match(out.rstrip("\n")).groups() == ("1", f"{gid} ({fields})")
    assert run("gate", "status")[1].count("state.db") == 0       # R6: ids alone
    assert run("gate", "import-results")[:2] == (0, "imported 2\n")
    assert run(*CHECK) == (0, "not imported 0\n", "")


def test_a_field_the_check_does_not_name_is_no_conflict(m_):
    db, (gid, other) = imported(m_)
    set_row(db, gid, label="another", seconds=1.5)
    assert run(*CHECK) == (0, "not imported 0\n", "")
    set_row(db, other, label="another", exit_code=1)
    assert CONFLICT.match(run(*CHECK)[1].rstrip("\n")).groups() == ("1", f"{other} (exit)")


def test_conflicts_name_five_jobs_and_then_how_many_more(m_):
    db, gids = imported(m_, 7)
    for gid in gids[:5]:
        set_row(db, gid, exit_code=3)
    line = CONFLICT.match(run(*CHECK)[1].rstrip("\n"))
    assert line.groups() == ("5", ", ".join(f"{g} (exit)" for g in sorted(gids[:5])))
    for gid in gids:
        set_row(db, gid, exit_code=3)
    line = CONFLICT.match(run(*CHECK)[1].rstrip("\n"))
    assert line.groups() == ("7", ", ".join(f"{g} (exit)" for g in sorted(gids)[:5])
                             + " and 2 more")


def test_jobs_with_no_row_and_conflicts_are_two_counts_on_two_lines(m_):
    """B2: both at once; either alone is in the tests above and in build 1's."""
    db, gids = imported(m_, 3)
    with contextlib.closing(sqlite3.connect(str(db))) as c:
        c.execute("DELETE FROM gate_jobs WHERE job_id IN (?, ?)", gids[:2])
        c.commit()
    set_row(db, gids[2], head_sha=None)
    rc, out, err = run(*CHECK)
    first, second = out.splitlines()
    assert (rc, err) == (1, "")
    assert DRIFT.match(first).group(1) == "2"
    assert CONFLICT.match(second).groups() == ("1", f"{gids[2]} (head)")


# B3: each file has an older row of its id in the store, so the count of ids alone passes it.
REFUSALS = {"another_id": lambda d: json.dumps({**d, "id": "made-up-id"}),
            "damaged": lambda d: "{not json",
            "not_an_object": lambda d: "[1, 2]",
            "not_text": lambda d: b"\xff\xfe{}",
            "too_large": lambda d: json.dumps({**d, "x": "y" * state_db.MAX_RESULT_BYTES}),
            "too_deep": lambda d: json.dumps({**d, "x": 0})[:-2] + "[" * 300 + "]" * 300 + "}",
            "exit_text": lambda d: json.dumps({**d, "exit": "0"}),
            "exit_too_large": lambda d: json.dumps({**d, "exit": 2 ** 70}),
            "no_id": lambda d: json.dumps({k: v for k, v in d.items() if k != "id"}),
            "a_label_the_store_cannot_bind": lambda d: json.dumps({**d, "label": "\ud800"})}


@pytest.mark.parametrize("name", list(REFUSALS))
def test_a_file_the_import_cannot_take_is_named_and_never_passed(m_, name):
    db, (gid, other) = imported(m_)
    text = REFUSALS[name](m_.result(gid))
    p = gate.result_path(m_.root, gid)
    p.write_bytes(text if isinstance(text, bytes) else text.encode())
    for _ in range(2):                               # before the import, and after: it mends none
        rc, out, err = run(*CHECK)
        assert (rc, err, out.count("\n")) == (1, "", 1), out
        n, named = REFUSED.match(out.rstrip("\n")).groups()
        assert n == "1" and named.startswith(f"{gid} (") and other not in named
        assert ("made-up-id" in named) == (name == "another_id")
        assert run("gate", "import-results")[0] == 0
    with contextlib.closing(sqlite3.connect(str(db))) as c:
        refused = c.execute("SELECT count(*) FROM import_issues").fetchone()[0]
    assert (refused == 0) == (name == "another_id")  # the import's own word on the same file


def test_a_link_and_no_file_at_a_results_place(m_, tmp_path):
    """The import follows a link, so the check compares through it; what is no file is no
    finished job, to it as to the import (R12)."""
    db, (gid, other) = imported(m_)
    p = gate.result_path(m_.root, gid)
    os.rename(p, tmp_path / "moved.json")
    p.symlink_to(tmp_path / "moved.json")
    assert run(*CHECK) == (0, "not imported 0\n", "")
    set_row(db, gid, exit_code=4)
    assert CONFLICT.match(run(*CHECK)[1].rstrip("\n")).group(2) == f"{gid} (exit)"
    os.unlink(p)
    os.mkfifo(p)
    assert run(*CHECK) == (0, "not imported 0\n", "")


def test_a_folders_name_makes_no_second_line(m_):
    imported(m_)
    d = gate.gate_dir(m_.root) / "a\nb\x1b[31m"
    d.mkdir()
    (d / "result.json").write_text("{not json")
    rc, out, _ = run(*CHECK)
    assert rc == 1 and len(out.splitlines()) == 2 and "\x1b" not in out
    assert DRIFT.match(out.splitlines()[0]) and REFUSED.match(out.splitlines()[1])


def test_the_compare_writes_nothing(m_):
    """B5, with a conflict, a refused file and a job with no row at once."""
    db, gids = imported(m_, 4)
    set_row(db, gids[0], exit_code=3)
    gate.result_path(m_.root, gids[1]).write_text("{not json")
    with contextlib.closing(sqlite3.connect(str(db), isolation_level=None)) as c:
        c.execute("DELETE FROM gate_jobs WHERE job_id = ?", (gids[2],))
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    store, folder, names = db.read_bytes(), digest(gate.gate_dir(m_.root)), tree(m_.home)
    rc, out, err = run(*CHECK)
    assert (rc, err, len(out.splitlines())) == (1, "", 3)
    assert db.read_bytes() == store and digest(gate.gate_dir(m_.root)) == folder
    assert set(tree(m_.home)) - set(names) <= {
        str(db.relative_to(m_.home)) + side for side in ("-wal", "-shm")}


def test_the_check_has_its_own_limit(m_, monkeypatch):
    """B6: 30 s, lowered here; past it exit 2 with the line. `status` keeps its own."""
    imported(m_)
    assert (gate.CHECK_LIMIT, gate.DRIFT_LIMIT) == (30.0, 1.0)
    real = state_db._read_bounded

    def slow(path, *a):
        time.sleep(0.3)
        return real(path, *a)
    monkeypatch.setattr(state_db, "_read_bounded", slow)
    monkeypatch.setattr(gate, "DRIFT_LIMIT", 0.25)           # under one read: not the check's
    assert run(*CHECK) == (0, "not imported 0\n", "")
    monkeypatch.setattr(gate, "CHECK_LIMIT", 0.1)
    t0 = time.monotonic()
    rc, out, err = run(*CHECK)
    assert time.monotonic() - t0 < 0.29
    assert (rc, out, err.count("\n")) == (2, "", 1)
    assert "could not be read" in err and "0.1 s" in err


def test_status_and_doctor_read_no_results_contents(m_, monkeypatch):
    """B6: the count of ids stands where every read of a result.json raises."""
    db, gids = imported(m_)
    forget(db)

    def no(*a, **k):
        raise AssertionError("a result.json was read")
    for name in ("_read_bounded", "_import_one", "_gate_row"):
        monkeypatch.setattr(state_db, name, no)
    monkeypatch.setattr(gate, "CHECK_LIMIT", 0.0)
    assert DRIFT.match(run("gate", "status")[1].splitlines()[-1]).group(1) == "2"
    real = io.open

    def opened(file, *a, **k):
        return no() if str(file).endswith("result.json") else real(file, *a, **k)
    monkeypatch.setattr("builtins.open", opened)
    monkeypatch.setattr(io, "open", opened)
    assert gate.store_drift(m_.root, os.environ) == (2, None)
    assert "2 finished jobs" in str(doctor._check_gate_store(os.environ))
    assert run(*CHECK)[0] == 2                               # the check does read them


def test_three_thousand_imported_jobs_are_checked_in_time(m_, monkeypatch):
    """B7: under 10 s; the number is printed for the record."""
    db, (gid,) = imported(m_, 1)
    one = m_.result(gid)
    for i in range(2999):
        d = gate.gate_dir(m_.root) / f"made-up-{i:04}"
        d.mkdir()
        (d / "result.json").write_text(json.dumps({**one, "id": d.name}, indent=1))
    assert run("gate", "import-results")[:2] == (0, "imported 3000\n")
    t0 = time.monotonic()
    got = run(*CHECK)
    took = time.monotonic() - t0
    print(f"B7: 3000 jobs in {took:.2f} s")
    assert got == (0, "not imported 0\n", "")
    assert took < 10, took
    set_row(db, "made-up-2998", exit_code=1)                 # each file was read, the last too
    assert CONFLICT.match(run(*CHECK)[1].rstrip("\n")).groups() == ("1", "made-up-2998 (exit)")


# ---- build 3, R10: a waiter at work while the runner ends -------------------------------------

REAL_TIME = time.time                # the fixture's clock stands; a mark's wait reads this one
WAITER = """
import functools, pathlib, sys, time
from claude_session import cli, gate
seen, took = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
def sleep(s):                        # it read no result: the job may start now
    seen.touch()
    time.sleep(s)
wait = functools.partial(gate.wait, poll=0.01, sleep=sleep)
def waited(*a, **kw):
    got = wait(*a, **kw)
    waited.at = time.monotonic()
    return got
gate.wait, gate.spawn_serve = waited, lambda root, popen=None: False
rc = cli.main(sys.argv[3:])
sys.stdout.flush()
took.write_text(str(time.monotonic() - waited.at))
sys.exit(rc)
"""


def queue(w, chain=None):
    env = {**ENV, "CLAUDE_SESSION_CHAIN": chain} if chain else ENV
    return gate.enqueue(w.root, str(w.repo), ["a", "x"], env, [], 5400, "a label", "s1", w.t)["id"]


def work(w):
    """The runner, in this process, to the queue's end."""
    gate.serve(w.root, w.fx(idle=0, loads=lambda: (0.5, 0.5, 0.5), load=lambda: 0.0,
                            cores=lambda: 4, dirty=lambda repo: 0, head=lambda repo: "a" * 40,
                            tree=lambda repo: "b" * 40))


def spoil(db, how, after):
    """The store as `how` names it, until `after` closes."""
    if how == "too_new":
        with contextlib.closing(sqlite3.connect(str(db), isolation_level=None)) as c:
            c.execute("INSERT INTO schema_version VALUES (99, 'x', 'x')")
    elif how == "writer":
        c = sqlite3.connect(str(db), isolation_level=None)
        after.callback(c.close)
        c.execute("BEGIN IMMEDIATE")
    elif how == "exclusive":
        after.callback(holder(db).close)


def slow_store(monkeypatch, seconds=0.3):
    """The store write starts late, so that a waiter reads the result first whatever the load."""
    real = gate.store_version

    def late(path):
        time.sleep(seconds)
        return real(path)
    monkeypatch.setattr(gate, "store_version", late)


def finished_under_a_waiter(w, tmp_path, *more):
    """A real `gate wait` process that waits before the job starts: its exit, stdout and stderr,
    the job's id, and the seconds from the result it read to its end."""
    gid = queue(w)
    seen, took = tmp_path / "seen", tmp_path / "took"
    child = subprocess.Popen([sys.executable, "-c", WAITER, str(seen), str(took), "gate", "wait",
                              gid, *more], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True)
    try:
        until = time.monotonic() + 30
        while not seen.exists() and child.poll() is None and time.monotonic() < until:
            time.sleep(0.01)
        assert seen.exists(), child.communicate(timeout=5)
        work(w)
        out, err = child.communicate(timeout=30)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
    return child.returncode, out, err, gid, float(took.read_text())


@pytest.mark.parametrize("how", ["writer", "exclusive", "too_new"])
def test_a_waiter_at_work_prints_the_failed_store_write(m_, monkeypatch, tmp_path, how):
    """C1: the process waits while the runner ends."""
    db = make_store(m_)
    slow_store(monkeypatch)
    with contextlib.ExitStack() as after:
        spoil(db, how, after)
        rc, out, err, gid, _ = finished_under_a_waiter(m_, tmp_path)
    assert (rc, out) == (0, gate.wait_line(m_.result(gid)) + "\n")
    assert err.count("\n") == 1 and err.startswith(f"gate {gid}: state.db not written: "), err


@pytest.mark.parametrize("store", ["good", "none"])
def test_a_waiter_at_work_is_not_held_by_a_store_that_answers(m_, tmp_path, store):
    if store == "good":
        make_store(m_)
    rc, out, err, gid, took = finished_under_a_waiter(m_, tmp_path)
    assert (rc, out, err) == (0, gate.wait_line(m_.result(gid)) + "\n", "")
    print(f"C1: {store} store, {took:.3f} s from the result to the waiter's end")
    assert took < 1.0, took                      # 0.2 s on a quiet machine; the bound is 2.5 s


class Killed(BaseException):
    pass


def unmarked(w, monkeypatch, age=0.0):
    """A finished job whose runner died before its store write ended, `age` seconds ago."""
    with monkeypatch.context() as m:
        def dies(*a):
            raise Killed
        m.setattr(gate, "_store_row", dies)
        gid = queue(w)
        with pytest.raises(Killed):
            work(w)
    (gate.gate_dir(w.root) / "runner.json").unlink()
    at = REAL_TIME() - age
    os.utime(gate.result_path(w.root, gid), (at, at))
    monkeypatch.setattr(time, "time", REAL_TIME)
    return gid


def timed(*argv):
    t0 = time.monotonic()
    got = run(*argv)
    return got, time.monotonic() - t0


def test_a_dead_runner_costs_a_waiter_the_bound_once(m_, monkeypatch):
    monkeypatch.setattr(state_db, "BUSY_TIMEOUT_MS", 100)            # the bound: 1.1 s
    gid = unmarked(m_, monkeypatch)
    want = (0, gate.wait_line(m_.result(gid)) + "\n", "")
    got, took = timed("gate", "wait", gid)
    assert got == want and 0.8 < took < 3, took
    got, took = timed("gate", "wait", gid)
    assert got == want and took < 0.5, took


@pytest.mark.parametrize("age", [2.6, 3600.0, -3600.0])
def test_a_job_from_before_the_mark_is_not_waited_for(m_, monkeypatch, age):
    """The bound is the store's busy timeout and one second, 2.5 s; a result as far in the
    future, the clock set back, is not waited for either."""
    assert state_db.BUSY_TIMEOUT_MS == 1500
    gid = unmarked(m_, monkeypatch, age)

    def no(s):
        raise AssertionError(f"slept {s}")
    monkeypatch.setattr(time, "sleep", no)
    assert run("gate", "wait", gid) == (0, gate.wait_line(m_.result(gid)) + "\n", "")


@pytest.mark.parametrize("chain", [None, "a-chain"])
@pytest.mark.parametrize("how", ["good", "none", "writer", "exclusive", "too_new", "raises"])
def test_the_inbox_and_the_post_come_once_after_the_store(m_, monkeypatch, how, chain):
    """C2: at the inbox line and at the post the row stands, or the log's line does."""
    w = m_
    w.ntfy()
    monkeypatch.setattr(state_db, "BUSY_TIMEOUT_MS", 40)
    db = make_store(w) if how != "none" else None
    if how == "raises":
        def refuse(*a, **k):
            raise KeyError("made up")
        monkeypatch.setattr(state_db, "upsert_gate_result", refuse)
    gid = queue(w, chain)
    log, told = gate.entry_dir(w.root, gid) / "log", []

    def state(what):
        told.append((what, "state.db not written" in log.read_text(),
                     how == "good" and gid in [r[0] for r in rows(db)]))
    write, post = gate.inbox_write, w.post
    monkeypatch.setattr(gate, "inbox_write", lambda *a, **k: (state("inbox"), write(*a, **k))[1])
    monkeypatch.setattr(w, "post", lambda *a, **k: (state("post"), post(*a, **k))[1])
    with contextlib.ExitStack() as after:
        spoil(db, how, after)
        work(w)
    failed = how not in ("good", "none")
    assert told == [("inbox", failed, how == "good"), ("post", failed, how == "good")]
    box = gate.chain_inbox(w.root, chain) if chain else gate._inbox(w.root, "s1")
    assert [p.name for p in box.glob("*.json")] == [f"{gid}.json"] and len(w.posts) == 1
    assert gate.entries(w.root) == [] and w.result(gid)["exit"] == 0


@pytest.mark.parametrize("chain", [None, "a-chain"])
def test_the_entry_leaves_after_the_store_write_and_a_chains_after_its_line(m_, monkeypatch, chain):
    """Build 7, H3: until the store's row is written a runner that dies has told nobody, and the
    entry beside its result is where the next one finds that. It then leaves before the line, as
    before R10; a chain's stays until its line is written, so `gate wait --chain` never answers
    that the chain has neither."""
    w = m_
    seen, real, write = [], gate._store_row, gate.inbox_write

    def note(what):
        seen.append((what, [e["id"] for e in gate.entries(w.root)]))
    monkeypatch.setattr(gate, "_store_row", lambda *a: (note("row"), real(*a))[1])
    monkeypatch.setattr(gate, "inbox_write", lambda *a: (note("line"), write(*a))[1])
    gid = queue(w, chain)
    work(w)
    assert seen == [("row", [gid]), ("line", [gid] if chain else [])]
    assert gate.entries(w.root) == []


# ---- build 3, R11: each place that prints a job's result line ---------------------------------

PLACES = {}


def place(f):
    PLACES[f.__name__] = f
    return f


@pytest.fixture
def told(m_, monkeypatch):
    """A finished job of a chain whose store write failed, and what stands in for a wait."""
    make_store(m_)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    with monkeypatch.context() as m:
        def refuse(*a, **k):
            raise KeyError("made up")
        m.setattr(state_db, "upsert_gate_result", refuse)
        gid = queue(m_, "a-chain")
        work(m_)
    result = m_.result(gid)
    assert gate.store_failed_line(result) == f"gate {gid}: state.db not written: 'made up'"
    monkeypatch.setattr(gate, "wait", lambda root, gid, **kw: (0, result))
    return m_, result


def call(f, *a):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        f(*a)
    return out.getvalue(), err.getvalue()


@place
def wait(w, r, m):
    return run("gate", "wait", r["id"])[1:], "out", None


@place
def wait_json(w, r, m):
    return run("gate", "wait", r["id"], "--json")[1:], None, json.dumps(r, indent=2) + "\n"


@place
def run_wait(w, r, m):
    return run("gate", "run", str(w.repo), "--wait", "--", "b")[1:], "out", None


@place
def run_within(w, r, m):
    return run("gate", "run", str(w.repo), "--within", "5", "--", "b")[1:], "out", None


@place
def run_no_queue(w, r, m):
    return run("gate", "run", str(w.repo), "--no-queue", "--", "b")[1:], "out", None


@place
def run_no_queue_json(w, r, m):
    return (run("gate", "run", str(w.repo), "--no-queue", "--json", "--", "b")[1:], None,
            json.dumps({"busy": False, **r}) + "\n")


@place
def run_check_kept(w, r, m):
    m.setattr(land, "kept_for_run", lambda root, repo: (r["id"], None))
    return call(cli._gate_kept, w.root, str(w.repo)), "out", None


@place
def drop_of_a_finished_job(w, r, m):
    return run("gate", "drop", r["id"])[1:], "out", gate.wait_line(r) + "\n"


@place
def status_chain(w, r, m):
    return run("gate", "status", "--chain", "a-chain")[1:], "out", None


@place
def gate_land(w, r, m):
    return run("gate", "land", str(w.repo), "b", "abc", "msg")[1:], "err", None


@place
def gate_train(w, r, m):
    return run("gate", "train", str(w.repo), "b", "a1", "m1", "c", "a2", "m2")[1:], "err", None


@place
def commit_check(w, r, m):
    m.setattr(commit, "_gate_job", lambda *a: (0, r))
    return call(commit._gate_check, str(w.repo), ["x"], {}, None, 60), "err", ""


@place
def commit_queued(w, r, m):
    m.setattr(commit, "_gate_job", lambda *a: (0, r))
    m.setattr(commit, "_require_kept", lambda env: None)
    m.setattr(commit, "precheck", lambda cwd, paths, dry_run: str(w.repo))
    return (call(commit._queued, str(w.repo), ["x"], "make check", "msg", {}, None, 60, False),
            "err", "commit repo: red gate exit 1\n")


@place
def deliver_install(w, r, m):
    return (call(deliver._make_install, str(w.repo), w.root, dict(os.environ), "a-name"),
            "err", "")


@pytest.mark.parametrize("name", list(PLACES))
def test_each_result_line_has_the_failed_store_write_on_stderr(told, monkeypatch, name):
    """C3: one line, on stderr, beside the job's line; stdout is what it was."""
    w, r = told
    (out, err), side, stdout = PLACES[name](w, r, monkeypatch)
    line, failed = gate.wait_line(r), gate.store_failed_line(r)
    assert err.splitlines().count(failed) == 1, err
    assert "state.db" not in out
    assert stdout is None or out == stdout
    if side is not None:
        assert line in {"out": out, "err": err}[side]


def test_a_drop_whose_own_store_write_fails_says_so(m_, monkeypatch):
    """C3: `gate drop` of a queued job writes the row itself."""
    make_store(m_)

    def refuse(*a, **k):
        raise KeyError("made up")
    monkeypatch.setattr(state_db, "upsert_gate_result", refuse)
    gid = queue(m_)
    rc, out, err = run("gate", "drop", gid)
    assert (rc, out) == (0, gate.wait_line(m_.result(gid)) + "\n")
    assert err == f"gate {gid}: state.db not written: 'made up'\n"
    assert run("gate", "drop", "20270101-000000-99")[0] == 2


def test_a_line_of_another_job_or_of_the_command_is_not_the_jobs(told):
    """C5 (M3): the mark holds the job's id."""
    w, r = told
    log = Path(r["log"])
    log.write_text("state.db not written: made up\ngate 20270101-000000-99: state.db not written: "
                   "another\n")
    assert run("gate", "wait", r["id"])[2] == ""
    with open(log, "a") as fh:
        fh.write(f"gate {r['id']}: state.db not written: its own\nstate.db not written: later\n")
    assert run("gate", "wait", r["id"])[2] == f"gate {r['id']}: state.db not written: its own\n"


# ---- build 3, R12: "finished" is the import's test --------------------------------------------

@pytest.mark.parametrize("what,n", [("link", 1), ("dangling", 0), ("folder", 0)])
def test_the_count_doctor_the_check_and_the_import_agree(m_, tmp_path, what, n):
    """C4: a result.json that is no plain file, beside a job whose row stands."""
    db, (gid, other) = imported(m_)
    with contextlib.closing(sqlite3.connect(str(db))) as c:
        c.execute("DELETE FROM gate_jobs WHERE job_id = ?", (gid,))
        c.commit()
    p = gate.result_path(m_.root, gid)
    os.rename(p, tmp_path / "moved.json")
    if what == "folder":
        p.mkdir()
    else:
        p.symlink_to(tmp_path / ("moved.json" if what == "link" else "gone.json"))
    last = run("gate", "status")[1].splitlines()[-1]
    row = doctor._check_gate_store(os.environ)
    rc, out, err = run(*CHECK)
    if n:
        assert DRIFT.match(last).group(1) == "1" and "1 finished job is" in str(row)
        assert (rc, out, err) == (1, last + "\n", "")
    else:
        assert "state.db" not in last and row is None
        assert (rc, out, err) == (0, "not imported 0\n", "")
    assert run("gate", "import-results")[:2] == (0, f"imported {1 + n}\n")
    assert len(rows(db)) == 1 + n
    assert run(*CHECK) == (0, "not imported 0\n", "")
    assert doctor._check_gate_store(os.environ) is None


# ---- build 3, R13: the mutants that lived ------------------------------------------------------

def test_a_job_that_ends_during_the_check_has_its_row(m_, monkeypatch):
    """M2: the rows are read after the files."""
    db, (gid,) = imported(m_, 1)
    saved = rows(db)[0]
    forget(db)
    real = state_db._import_one

    def ends(conn, p):
        with contextlib.closing(sqlite3.connect(str(db))) as c:
            c.execute("INSERT INTO gate_jobs (%s) VALUES (%s)"
                      % (COLUMNS, ",".join("?" * len(saved))), saved)
            c.commit()
        return real(conn, p)
    monkeypatch.setattr(state_db, "_import_one", ends)
    assert run(*CHECK) == (0, "not imported 0\n", "")


def test_doctors_row_for_a_store_it_cannot_read_is_a_note(m_):
    """M8: a `note`; the count is a `warn`."""
    serve(m_)
    db = make_store(m_)
    row = doctor._check_gate_store(os.environ)
    assert (row.ok, row.warn, row.note) == (True, True, False)
    spoil(db, "too_new", None)
    row = doctor._check_gate_store(os.environ)
    assert (row.ok, row.warn, row.note) == (True, False, True) and row.remedy is None


# ---- build 4, R18: a finished job stands once while the runner writes the store's row ---------

@contextlib.contextmanager
def in_the_store_write(w, monkeypatch, store="none"):
    """The runner, a thread of this process, held by an event at the start of its first store
    write: the job's result stands and the runner's file still names it. `store`: none, or one a
    writer holds whole."""
    inside, go, runner, fault = threading.Event(), threading.Event(), [], []
    real = gate.store_version

    def at_the_store(path):
        if threading.current_thread() in runner and not inside.is_set():
            inside.set()
            assert go.wait(60)
        return real(path)

    def serve_():
        try:
            gate.serve(w.root, w.fx(idle=0, pid=os.getpid(), loads=lambda: (0.5, 0.5, 0.5),
                                    load=lambda: 0.0, cores=lambda: 4, dirty=lambda repo: 0,
                                    head=lambda repo: "a" * 40, tree=lambda repo: "b" * 40))
        except BaseException as err:                    # noqa: BLE001 - told below
            fault.append(err)
            inside.set()
    monkeypatch.setattr(gate, "store_version", at_the_store)
    monkeypatch.setattr(state_db, "BUSY_TIMEOUT_MS", 40)
    monkeypatch.setattr(gate, "DRIFT_LIMIT", 0.2)
    with contextlib.ExitStack() as after:
        if store == "held":
            after.callback(holder(make_store(w)).close)
        runner.append(threading.Thread(target=serve_, daemon=True))
        runner[0].start()
        try:
            assert inside.wait(60) and not fault, fault
            yield
        finally:
            go.set()
            runner[0].join(60)
        assert not runner[0].is_alive() and not fault, fault


def add(w, name=None, chain=None, first="b", wall=60, **kw):
    """A job of the folder `name`, or of the world's own."""
    repo = w.repo if name is None else w.repo.parent / name
    repo.mkdir(exist_ok=True)
    env = {**ENV, "CLAUDE_SESSION_CHAIN": chain} if chain else ENV
    return gate.enqueue(w.root, str(repo), [first, "x"], env, [], wall, "a label", "s1", w.t,
                        **kw)["id"]


def lists(st, gid) -> list:
    return [k for k in ("running", "queued", "done") for x in st[k] if x["id"] == gid]


def queued(st, gid) -> dict:
    (x,) = [x for x in st["queued"] if x["id"] == gid]
    return x


def user(w, text):
    p = w.home / ".claude" / "agentik" / "profiles.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def table(w, st) -> list:
    t = term.Term(plain=False, force_color=False, tier=term.ColorNone)
    t.out.tty = True
    t.out.mode = term.Mode(surface=term.SURFACE_SCREEN, color=False, tier=term.ColorNone)
    return [term.visible(ln) for ln in gate.render_status(st, root=w.root, term_inst=t)]


@pytest.mark.parametrize("chain", [None, "a-chain"])
@pytest.mark.parametrize("store", ["none", "held"])
def test_a_finished_job_is_under_done_alone_in_each_form(m_, monkeypatch, store, chain):
    """main's rule (0c53048d8), for as long as the store's write takes."""
    w = m_
    gid = queue(w, chain)
    with in_the_store_write(w, monkeypatch, store):
        assert w.result(gid)["exit"] == 0 and gid in gate._running_ids(w.root)
        for more in ([], ["--repo", str(w.repo)]):
            rc, out, err = run("gate", "status", *more)
            (line,) = [x for x in out.splitlines() if gid in x]
            assert rc == 0 and "running" not in line and "queued" not in line, out + err
            rc, out, err = run("gate", "status", "--json", *more)
            assert (rc, lists(json.loads(out), gid)) == (0, ["done"]), out + err
        (line,) = [x for x in table(w, gate.status(w.root, w.now())) if gid in x]
        assert "green" in line and "running" not in line
    assert lists(gate.status(w.root, w.now()), gid) == ["done"]


@pytest.mark.parametrize("chain", [None, "a-chain"])
@pytest.mark.parametrize("store", ["none", "held"])
def test_what_waits_on_the_finished_job_still_says_so(m_, monkeypatch, store, chain):
    """F2: the runner starts nothing until its store write ends."""
    w = m_
    user(w, "gate:\n  max_running: 1\n")
    gid = queue(w, chain)
    same, other = add(w), add(w, "other")
    with in_the_store_write(w, monkeypatch, store):
        st = gate.status(w.root, w.now())
        assert lists(st, gid) == ["done"]
        assert (queued(st, same)["wait"], queued(st, same)["position"]) == ("key repo", 1)
        assert (queued(st, other)["wait"], queued(st, other)["position"]) \
            == ("running 1 of 1", 2)
        assert queued(gate.status(w.root, w.now(), repo=str(w.repo)), same)["wait"] == "key repo"
        strict = gate.status(w.root, w.now(), strict=True)       # main's rule: both active lists
        assert lists(strict, gid) == ["running", "done"]
        assert queued(strict, same)["wait"] == "key repo"
        out = run("gate", "status")[1]
        assert "waits on key repo" in out and "waits on running 1 of 1" in out
    assert w.result(same)["exit"] == w.result(other)["exit"] == 0


def test_the_settle_counts_from_the_finished_jobs_start(m_, monkeypatch):
    """F2: its folder's time is its result's, so the start is read from the result."""
    w = m_
    w.plan = {"a": (40, 0)}
    first, other = queue(w), add(w, "other")
    with in_the_store_write(w, monkeypatch):
        ran = w.now() - w.result(first)["started"]
        assert 40 <= ran < gate.START_SETTLE
        assert queued(gate.status(w.root, w.now()), other)["wait"] == f"settle {60 - ran:g} s"


def test_a_light_job_still_waits_on_the_finished_landing_of_its_repository(m_, monkeypatch):
    """F2: a landing holds each light job of its key, whatever its worktree; its result has its
    command."""
    w = m_
    first, other = queue(w), add(w, "other", light=True)
    key = json.loads((gate._queue(w.root) / f"{first}.json").read_text())["key"]
    for gid, more in ((first, {"command": ["a", *gate.LAND_JOB, "r", "b", "s", "m"]}),
                      (other, {"key": key})):
        p = gate._queue(w.root) / f"{gid}.json"
        p.write_text(json.dumps({**json.loads(p.read_text()), **more}))
    with in_the_store_write(w, monkeypatch):
        st = gate.status(w.root, w.now())
        assert (lists(st, first), queued(st, other)["wait"]) == (["done"], "key repo")


@pytest.mark.parametrize("body", ["{", "[]", '{"id": "20270115-000000-9", "key": "KEY"}'])
def test_a_result_of_another_job_or_cut_short_names_no_repository(m_, body):
    """F2: such a result is not the job's."""
    w = m_
    gid, next_ = add(w), add(w)
    gate._mkdir(gate.entry_dir(w.root, gid))
    path = gate._queue(w.root) / f"{gid}.json"
    gate._write_private(gate.result_path(w.root, gid),
                        body.replace("KEY", json.loads(path.read_text())["key"]))
    gate._unlink(path)
    gate._write_private(gate.gate_dir(w.root) / "runner.json", json.dumps(
        {"pid": os.getpid(), "since": w.t, "running": [{"id": gid, "pgid": 1}]}))
    st = gate.status(w.root, w.now())
    assert (lists(st, gid), lists(st, next_)) == (["running"], ["queued"])
    assert "key" not in (queued(st, next_)["wait"] or "")


def test_an_entry_beside_its_result_takes_no_place(m_):
    """E3: what a dead runner left, which the next one only drops."""
    w = m_
    left, next_ = add(w), add(w)
    gate._mkdir(gate.entry_dir(w.root, left))
    gate._write_private(gate.result_path(w.root, left), json.dumps(
        {"id": left, "repo": str(w.repo), "exit": 0, "ended": w.t, "seconds": 1.0}))
    assert (gate.position(w.root, left), gate.position(w.root, next_)) == (0, 1)


@pytest.mark.parametrize("store", ["none", "held"])
def test_a_chains_finished_job_stands_once_and_its_line_is_not_taken(m_, monkeypatch, store):
    """E3: `gate status --chain`, both forms, and the session start's line of open jobs."""
    w = m_
    gid = queue(w, "a-chain")
    with in_the_store_write(w, monkeypatch, store):
        jobs = json.loads(run("gate", "status", "--chain", "a-chain", "--json")[1])["jobs"]
        assert [(j["id"], j["state"]) for j in jobs] == [(gid, "ended")]
        out = run("gate", "status", "--chain", "a-chain")[1].splitlines()
        assert out[0] == "gate: no job of chain a-chain is open"
        assert [x.endswith("; waiting") for x in out if gid in x] == [True]
        assert gate.open_line(w.root, "a-chain", w.now()) == (
            f"gate: 1 job of this chain is open: {gid} a label ended, its line to come")
    assert run("gate", "status", "--chain", "a-chain")[1].splitlines()[1].endswith("; waiting")
    gate.inbox_take(w.root, "s1", chain="a-chain")
    assert run("gate", "status", "--chain", "a-chain")[1].splitlines()[1].endswith("; taken")


# ---- build 6, R22: a runner that dies in its store write loses no line ------------------------

def box_of(w, chain):
    box = gate.chain_inbox(w.root, chain) if chain else gate._inbox(w.root, "s1")
    return sorted(p.name[:-5] for p in box.glob("*.json"))


def dies_at(monkeypatch, owner, name, w, **over):
    """The runner killed as it calls `owner.name`."""
    def dies(*a, **k):
        raise Killed
    with monkeypatch.context() as m:
        m.setattr(owner, name, dies)
        with pytest.raises(Killed):
            serve_all(w, **over)
    assert (gate.gate_dir(w.root) / "runner.json").exists()


def serve_all(w, **over):
    kw = dict(idle=0, loads=lambda: (0.5, 0.5, 0.5), load=lambda: 0.0, cores=lambda: 4,
              dirty=lambda repo: 0, head=lambda repo: "a" * 40, tree=lambda repo: "b" * 40)
    gate.serve(w.root, w.fx(**{**kw, **over}))


def telling(w, monkeypatch, db, gid) -> list:
    """At each inbox line and each post: which, whether the row stands, whether the entry does."""
    told, write, post = [], gate.inbox_write, w.post

    def note(what):
        told.append((what, gid in [r[0] for r in rows(db)],
                     (gate._queue(w.root) / f"{gid}.json").exists()))
    monkeypatch.setattr(gate, "inbox_write", lambda *a, **k: (note("inbox"), write(*a, **k))[1])
    monkeypatch.setattr(w, "post", lambda *a, **k: (note("post"), post(*a, **k))[1])
    return told


@pytest.mark.parametrize("chain", [None, "a-chain"])
@pytest.mark.parametrize("by", ["recover", "step"])
def test_a_runner_dead_in_its_store_write_loses_no_line(m_, monkeypatch, by, chain):
    """G1, G2: the next runner writes the row, then sends the line and the post, then takes the
    entry out: `_recover` for a job the dead runner's file names, `_step` for an entry whose
    result stands and no file names."""
    w = m_
    w.ntfy()
    db = make_store(w)
    gid = queue(w, chain)
    entry = gate._queue(w.root) / f"{gid}.json"
    raw = entry.read_bytes()
    dies_at(monkeypatch, state_db, "upsert_gate_result", w)
    assert w.result(gid)["exit"] == 0 and (box_of(w, chain), w.posts, rows(db)) == ([], [], [])
    if by == "step":                                    # as the death of another runner leaves it
        gate._write_private(entry, raw.decode())
        (gate.gate_dir(w.root) / "runner.json").unlink()
    told = telling(w, monkeypatch, db, gid)
    work(w)
    assert told == [("inbox", True, True), ("post", True, True)]
    assert box_of(w, chain) == [gid] and len(w.posts) == 1 and len(w.spawned) == 1
    assert gate.entries(w.root) == [] and w.result(gid)["exit"] == 0


@pytest.mark.parametrize("chain", [None, "a-chain"])
def test_the_line_and_the_post_go_out_once(m_, monkeypatch, chain):
    """G3: two runners that recover at once tell a job once; a runner that died after it told a
    job is recovered with no second line, though the first was taken."""
    w = m_
    w.ntfy()
    db = make_store(w)
    gid = queue(w, chain)
    dies_at(monkeypatch, state_db, "upsert_gate_result", w)
    told = telling(w, monkeypatch, db, gid)
    with monkeypatch.context() as m, in_the_store_write(w, m, "good"):
        work(w)                                         # the second, while the first recovers
        assert told == []
    assert [x[0] for x in told] == ["inbox", "post"]
    work(w)
    assert [x[0] for x in told] == ["inbox", "post"] and gate.entries(w.root) == []

    del told[:]
    gid = queue(w, chain)
    entry = gate._queue(w.root) / f"{gid}.json"
    raw = entry.read_bytes()
    dies_at(monkeypatch, gate, "_drop_checkout", w)     # its line and its post are out
    gate._write_private(entry, raw.decode())            # and its entry not yet taken out
    assert [x[0] for x in told] == ["inbox", "post"]
    assert len(gate.inbox_take(w.root, "s1", limit=9, chain=chain)) == 2
    work(w)
    assert [x[0] for x in told] == ["inbox", "post"] and box_of(w, chain) == []
    assert gate.entries(w.root) == [] and len(w.posts) == 2


def test_a_recovery_leaves_a_live_drop_its_own_line(m_, monkeypatch):
    """G3: a result with no mark whose `gate drop` is still at its store write is the drop's to
    tell; once the drop is dead it is the recovery's."""
    w = m_
    w.ntfy()
    told = telling(w, monkeypatch, make_store(w), gid := queue(w))
    gate._mkdir(gate.entry_dir(w.root, gid))
    gate._write_private(gate.result_path(w.root, gid), json.dumps(
        {"id": gid, "repo": str(w.repo), "exit": 130, "ended": w.t, "caller": "s1"}))
    for held, want in ((True, []), (False, ["inbox", "post"])):
        gate._write_private(gate.gate_dir(w.root) / "runner.json", json.dumps(
            {"pid": 1, "since": w.t, "running": [{"id": gid, "pgid": None}]}))
        with gate._hand(w.root, gid) if held else contextlib.nullcontext():
            gate._recover(w.root, w.fx(), gate._config(w.fx().env, w.logs.append))
        assert [x[0] for x in told] == want


def test_a_flakes_line_still_waits_for_its_reruns(m_, monkeypatch):
    """A flake's result whose runner died in the store write has its row, and no line of its
    own: the rerun's is the one."""
    w = m_
    w.ntfy()
    db = make_store(w)

    def popen(argv, **kw):
        kw["stdout"].write(STOP)
        w.plan["a"] = (100, 0 if w.spawned else 1)
        return w.popen(argv, **kw)
    gid = gate.enqueue(w.root, str(w.repo), ["a", "x"], ENV, [], 5400, "a label", "s1", w.t,
                       rerun=True)["id"]
    dies_at(monkeypatch, state_db, "upsert_gate_result", w, popen=popen, loads=lambda: HIGH)
    again = w.result(gid)["rerun"]
    serve_all(w, popen=popen)
    assert w.result(again)["exit"] == 0
    assert sorted(r[0] for r in rows(db)) == sorted([gid, again])
    assert box_of(w, None) == [again] and len(w.posts) == 1


def test_a_chains_wait_reads_the_line_of_a_runner_that_died(m_, monkeypatch):
    """G4: the waiter meets the entry beside its result; its first sleep lets the next runner
    work."""
    w = m_
    for k, v in (("CLAUDE_SESSION_CHAIN", "a-chain"), ("CLAUDE_CODE_SESSION_ID", "s1")):
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("CLAUDE_SESSION_HELPER", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_ENTRYPOINT", raising=False)
    make_store(w)
    gid = queue(w, "a-chain")
    dies_at(monkeypatch, state_db, "upsert_gate_result", w)
    slept = []

    def sleep(s):
        slept.append(s)
        assert len(slept) < 3
        work(w)
    monkeypatch.setattr(time, "sleep", sleep)
    rc, out, err = run("gate", "wait", "--chain", "--timeout", "30")
    assert (rc, err) == (0, "") and out.startswith("gate: 1 line of chain a-chain waiting"), err
    assert len(slept) == 1
    (line,) = gate.inbox_take(w.root, "s1", chain="a-chain")
    assert gid in line and "exit 0" in line


# ---- build 7, R24: a dead drop's job, and one closed without a start, lose no line ------------

def dropped(w, monkeypatch, gid, at_the_store):
    """`gate drop` of `gid`, `at_the_store()` run inside its store write."""
    real = state_db.upsert_gate_result

    def upsert(*a, **k):
        m.undo()                                        # the runner's own write is the real one
        at_the_store()
        return real(*a, **k)
    with monkeypatch.context() as m:
        m.setattr(state_db, "upsert_gate_result", upsert)
        return gate.drop(w.root, gid, w.fx(), alive=lambda pid: False)


def killed():
    raise Killed


def named(w, gid):
    """The file of a dead runner that had `gid` in hand."""
    gate._write_private(gate.gate_dir(w.root) / "runner.json", json.dumps(
        {"pid": 999999, "since": w.t, "running": [{"id": gid, "pgid": None}]}))


def once(w, told, db, gid, chain):
    """One row, one line, one post, now and after two more runners; nothing of the job is left."""
    for _ in range(3):
        assert [x[:2] for x in told] == [("inbox", True), ("post", True)]
        assert (box_of(w, chain), len(w.posts), [r[0] for r in rows(db)]) == ([gid], 1, [gid])
        assert os.listdir(gate._queue(w.root)) in ([], ["queue.lock"])
        work(w)


@pytest.mark.parametrize("chain", [None, "a-chain"])
def test_a_drop_dead_in_its_store_write_loses_no_line(m_, monkeypatch, chain):
    """H1: the next runner tells it at the dead drop's mark, which stands until it is told."""
    w = m_
    w.ntfy()
    db = make_store(w)
    gid = queue(w, chain)
    with pytest.raises(Killed):
        dropped(w, monkeypatch, gid, killed)
    assert w.result(gid)["exit"] == 130 and (box_of(w, chain), w.posts, rows(db)) == ([], [], [])
    told, marks, write = telling(w, monkeypatch, db, gid), [], gate.inbox_write
    monkeypatch.setattr(gate, "inbox_write", lambda *a, **k: (
        marks.append(gate.drop_path(w.root, gid).exists()), write(*a, **k))[1])
    work(w)
    assert marks == [True]
    once(w, told, db, gid, chain)


@pytest.mark.parametrize("chain", [None, "a-chain"])
@pytest.mark.parametrize("again", ["", "a runner", "a drop"])
def test_a_drop_that_dies_after_a_recovery_loses_no_line(m_, monkeypatch, again, chain):
    """H2: the recovery leaves the job to the live drop and takes its entry out, so once the drop
    is dead its mark alone names the job: a runner that dies as it tells it, or a second drop
    that waited on the first, leaves the mark."""
    w = m_
    w.ntfy()
    db = make_store(w)
    gid = queue(w, chain)
    named(w, gid)
    told = telling(w, monkeypatch, db, gid)

    def recovered():
        work(w)
        assert told == [] and gate.entries(w.root) == []
        raise Killed
    with pytest.raises(Killed):
        dropped(w, monkeypatch, gid, recovered)
    if again == "a runner":
        dies_at(monkeypatch, state_db, "upsert_gate_result", w)
        (gate.gate_dir(w.root) / "runner.json").unlink()
    elif again == "a drop":                             # it read no result before it waited
        entry = gate._queue(w.root) / f"{gid}.json"
        real, seen = gate._load, []

        def load(path, *a, **k):
            if path == gate.result_path(w.root, gid) and not seen:
                seen.append(path)
                return None
            return real(path, *a, **k)
        entry.write_text("{}")
        with monkeypatch.context() as m:
            m.setattr(gate, "_load", load)
            assert gate.drop(w.root, gid, w.fx())[0] == 0 and seen
        entry.unlink()
    assert told == [] and gate.drop_path(w.root, gid).exists()
    work(w)
    once(w, told, db, gid, chain)


@pytest.mark.parametrize("chain", [None, "a-chain"])
@pytest.mark.parametrize("how", ["cancel", "lock"])
def test_a_job_closed_without_a_start_loses_no_line(m_, monkeypatch, tmp_path, how, chain):
    """H3: no runner's file names a job that never started; its entry does, beside its result."""
    w = m_
    w.ntfy()
    db = make_store(w)
    lock = tmp_path / "held.lock"
    lock.write_text("")
    env = {**ENV, "CLAUDE_SESSION_CHAIN": chain} if chain else ENV
    gid = gate.enqueue(w.root, str(w.repo), ["a", "x"], env, [str(lock)] if how == "lock" else [],
                       1, "a label", "s1", w.t)["id"]
    if how == "cancel":
        gate.cancel(w.root, gid)
    dies_at(monkeypatch, state_db, "upsert_gate_result", w)
    assert w.result(gid)["exit"] == {"cancel": 130, "lock": 126}[how] and w.spawned == []
    assert (box_of(w, chain), w.posts, rows(db)) == ([], [], [])
    told = telling(w, monkeypatch, db, gid)
    work(w)
    once(w, told, db, gid, chain)
    assert w.spawned == []


@pytest.mark.parametrize("chain", [None, "a-chain"])
@pytest.mark.parametrize("by", ["recover", "step"])
def test_a_live_drop_tells_its_job_once_beside_a_runner(m_, monkeypatch, by, chain):
    """H4: a runner that recovers, or looks for work, while the drop is at its store write."""
    w = m_
    w.ntfy()
    db = make_store(w)
    gid = queue(w, chain)
    told = telling(w, monkeypatch, db, gid)

    def beside():
        if by == "recover":
            named(w, gid)
            work(w)
        else:
            assert not gate._step(w.root, w.fx(), {}, gate._Set(w.t))
            assert [e["id"] for e in gate.entries(w.root)] == [gid]
        assert told == []
    assert dropped(w, monkeypatch, gid, beside)[0] == 0
    once(w, told, db, gid, chain)


def test_ten_jobs_have_one_row_one_line_and_one_post_each(m_, monkeypatch):
    w = m_
    w.ntfy()
    db = make_store(w)
    gids = [add(w, f"r{n}") for n in range(10)]
    gate.cancel(w.root, gids[3])
    assert gate.drop(w.root, gids[7], w.fx())[0] == 0
    for _ in range(3):
        work(w)
        assert box_of(w, None) == sorted(r[0] for r in rows(db)) == sorted(gids)
        assert len(w.posts) == 10 and len(w.spawned) == 8
        assert gate.entries(w.root) == []


def amend(w, gid, **more):
    p = gate._queue(w.root) / f"{gid}.json"
    p.write_text(json.dumps({**json.loads(p.read_text()), **more}))


@pytest.mark.parametrize("started", [True, False])
def test_a_finished_jobs_entry_holds_nothing(m_, monkeypatch, tmp_path, started):
    """H5: the entry stands for as long as the store's write takes, and every read is as if it
    had left at its result: its lock, its repository where it never started, its place."""
    w = m_
    lock = str(tmp_path / "a.lock")
    gid, same, other = add(w), add(w), add(w, "other")
    amend(w, gid, locks=[lock])
    amend(w, other, locks=[lock])
    if not started:
        gate.cancel(w.root, gid)
    with in_the_store_write(w, monkeypatch):
        assert [e["id"] for e in gate.entries(w.root)] == [gid, same, other]
        st = gate.status(w.root, w.now())
        assert lists(st, gid) == ["done"]
        assert [(x["id"], x["position"]) for x in st["queued"]] == [(same, 1), (other, 2)]
        assert queued(st, same)["wait"] == ("key repo" if started else None)
        assert "lock" not in (queued(st, other)["wait"] or "")
        assert [gate.position(w.root, x) for x in (gid, same, other)] == [0, 1, 2]
        assert gate.busy_slot(w.root, gate.entry_key({"repo": str(w.repo)}), False,
                              w.now())["ahead"] == [same]
        assert gate.chain_status_lines(w.root, "a-chain", w.now()) \
            == ["gate: no job of chain a-chain is open"]
        out = run("gate", "status")[1]
        assert len([x for x in out.splitlines() if gid in x]) == 1 and lock not in out


def test_a_finished_reclaim_and_a_finished_job_hold_no_other_verb(m_, monkeypatch):
    """H5: `machine reclaim --queue` queues one, and `deliver` is not held by the ended job."""
    w = m_
    gid = add(w)
    amend(w, gid, reclaim=True)
    monkeypatch.setattr(deliver, "_processes", lambda env: ("", None))
    held = [deliver.hold(str(w.repo), w.root, dict(os.environ))]
    assert gid in held[0] and gate.reclaim_open(w.root)["id"] == gid
    with in_the_store_write(w, monkeypatch):
        assert [e["id"] for e in gate.entries(w.root)] == [gid]
        assert gate.reclaim_open(w.root) is None
        assert deliver.hold(str(w.repo), w.root, dict(os.environ)) is None


# ---- the row's repository is read with git before the job's result ----------------------------

TARGET = ("SELECT (SELECT identity FROM repositories WHERE id = target_repo_id) FROM gate_jobs "
          "WHERE job_id = ?")


def target_of(db, gid):
    with contextlib.closing(sqlite3.connect(str(db))) as c:
        return c.execute(TARGET, (gid,)).fetchone()[0]


def slow_git(monkeypatch, tmp_path, delay) -> Path:
    """A `git` first on PATH that takes `delay` s for the store's call that names a repository
    (`state_db.repo_identity`, not the queue's own), and writes a line for each such call."""
    folder, calls = tmp_path / "slow-git", tmp_path / "git-calls"
    folder.mkdir()
    git = folder / "git"
    git.write_text("#!/bin/sh\ncase \"$*\" in --no-optional-locks*--git-common-dir) echo call >> '%s'; sleep %s;; "
                   "esac\nexec '%s' \"$@\"\n" % (calls, delay, shutil.which("git")))
    git.chmod(0o755)
    monkeypatch.setenv("PATH", "%s:%s" % (folder, os.environ["PATH"]))
    return calls


def late_writer(monkeypatch, db, after):
    """Another writer takes the store's lock once the runner has opened the store, so the
    runner's own write ends at the busy timeout."""
    real, held = state_db.open, []

    def opened(path, *a, **kw):
        conn = real(path, *a, **kw)
        if not kw.get("readonly") and not held:
            held.append(sqlite3.connect(str(db), isolation_level=None))
            after.callback(held[0].close)
            held[0].execute("BEGIN IMMEDIATE")
        return conn
    monkeypatch.setattr(state_db, "open", opened)
    return held


@pytest.mark.parametrize("delay", ["1.5", "3"])
def test_a_waiter_at_work_prints_the_failed_store_write_with_a_slow_git(
        m_, monkeypatch, tmp_path, delay):
    """R10 whatever git takes: the runner's store write is not held by a git call."""
    db = make_store(m_)
    calls = slow_git(monkeypatch, tmp_path, delay)
    slow_store(monkeypatch)
    with contextlib.ExitStack() as after:
        held = late_writer(monkeypatch, db, after)
        rc, out, err, gid, _ = finished_under_a_waiter(m_, tmp_path)
    assert (rc, out) == (0, gate.wait_line(m_.result(gid)) + "\n")
    assert err.count("\n") == 1 and err.startswith(f"gate {gid}: state.db not written: "), err
    assert len(held) == 1 and calls.read_text() == "call\n"


@pytest.mark.parametrize("delay", ["1.5", "3"])
def test_a_chains_line_is_not_held_by_a_slow_git(m_, monkeypatch, tmp_path, delay):
    """A good store: the chain's line within 0.5 s of the result, the row with its repository."""
    db = make_store(m_)
    calls = slow_git(monkeypatch, tmp_path, delay)
    gid = queue(m_, "a-chain")
    work(m_)
    line = gate.chain_inbox(m_.root, "a-chain") / f"{gid}.json"
    after = line.stat().st_mtime - gate.result_path(m_.root, gid).stat().st_mtime
    assert 0 <= after < 0.5, after
    assert calls.read_text() == "call\n"
    assert target_of(db, gid) == os.path.realpath(m_.repo)


def asked(monkeypatch, w):
    """Each ask for a job's repository: whether a result with no mark stood then."""
    real, seen = state_db.gate_target, []

    def ask(path, *, timeout=None):
        seen.append(any(not (d / gate.STORE_ENDED).exists() for d in
                        (p.parent for p in gate.gate_dir(w.root).glob("*/result.json"))))
        return real(path, timeout=timeout)
    monkeypatch.setattr(state_db, "gate_target", ask)
    return seen


@pytest.mark.parametrize("road", ["run", "no_start", "caller", "drop", "rerun"])
def test_a_jobs_repository_is_read_once_before_its_result(m_, monkeypatch, road):
    w = m_
    db = make_store(w)
    seen = asked(monkeypatch, w)
    gid = queue(w)
    if road == "no_start":
        w.plan["a"] = OSError("made up")
    if road == "caller":
        gate.cancel(w.root, gid)
    if road == "rerun":                                 # one taken out of the queue
        amend(w, gid, rerun_of="20261029-120000-9", flaked=w.t)
    if road in ("drop", "rerun"):
        assert gate.drop(w.root, gid, w.fx())[0] == 0
    else:
        work(w)
    assert seen == [False] and target_of(db, gid) == os.path.realpath(w.repo)


def test_a_dead_runners_result_has_its_row_with_no_git(m_, monkeypatch):
    """The next runner finds the result there: its row has no repository until the import."""
    w = m_
    db = make_store(w)
    gid = queue(w)
    dies_at(monkeypatch, state_db, "upsert_gate_result", w)
    seen = asked(monkeypatch, w)
    work(w)
    assert seen == [] and [r[0] for r in rows(db)] == [gid] and target_of(db, gid) is None
    assert run("gate", "import-results")[:2] == (0, "imported 1\n")
    assert target_of(db, gid) == os.path.realpath(w.repo)


def test_no_store_asks_git_nothing(m_, monkeypatch):
    seen = asked(monkeypatch, m_)
    queue(m_)
    work(m_)
    assert seen == []
