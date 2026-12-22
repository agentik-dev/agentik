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
import sqlite3
import time
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from agentik_core import state_db
from claude_session import cli, doctor, gate, resolver

from test_doctor import machine  # noqa: F401 - the fixture
from test_gate import World
from test_s2_gate_dualwrite import make_store, rows, serve, store_path, tree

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
        c.execute("INSERT INTO gate_jobs VALUES (%s)" % ",".join("?" * 14),
                  state_db._gate_row(w.result(sorted(os.listdir(gate.gate_dir(w.root)))[0]),
                                     "x"))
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
    state_db.open(str(db)).close()
    rc, text = read()
    assert rc == base[0]
    new = [ln for ln in text.splitlines() if ln not in base[1].splitlines()]
    assert len(new) == 2 and "gate-store" in new[0] and "2 finished jobs" in new[0], text
    assert new[1].split() == ["fix:", "agentik", "session", "gate", "import-results"], text
    with contextlib.closing(state_db.open(str(db))) as c:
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
    state_db.open(str(db)).close()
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
    """The import follows a link, so the check compares through it; what is no file is named."""
    db, (gid, other) = imported(m_)
    p = gate.result_path(m_.root, gid)
    os.rename(p, tmp_path / "moved.json")
    p.symlink_to(tmp_path / "moved.json")
    assert run(*CHECK) == (0, "not imported 0\n", "")
    set_row(db, gid, exit_code=4)
    assert CONFLICT.match(run(*CHECK)[1].rstrip("\n")).group(2) == f"{gid} (exit)"
    os.unlink(p)
    os.mkfifo(p)
    rc, out, _ = run(*CHECK)
    assert rc == 1 and REFUSED.match(out.rstrip("\n")).group(2).startswith(f"{gid} (")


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
