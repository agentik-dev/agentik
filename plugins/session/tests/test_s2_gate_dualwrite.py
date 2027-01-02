"""Row s2-live-wiring-gate-dualwrite (hq ADR 138): a finished gate job's `result.json`, then its
`gate_jobs` row in the machine's store, and the earlier results imported once. The store is
written only where its file stands already; where it does not, nothing is made or said. Each
queue, home and store is under the test's temp folder; the clock, the spawn and the load are
passed in."""
import contextlib
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from agentik_core import state_db
from claude_session import cli, gate

from _timing import scaled
from test_gate import ENV, World

STOP = b"--- a test\npanic: test timed out after 10m0s\n"
LOW, HIGH = (0.5, 0.5, 0.5), (20.0, 9.0, 9.0)
COLUMNS = ("job_id, repo_path, head_sha, label, command, state, exit_code, started_at, ended_at, "
           "seconds, log_path, result_json, land_on_green, caller, base_tree, head_tree, "
           "selection_reason, completed_components")


@pytest.fixture(autouse=True)
def installed_store(monkeypatch):
    """These jobs run from an installed Session tree under each fixture's HOME."""
    resolve = state_db.default_path

    def installed(env):
        file = Path(env["HOME"]) / ".local/share/agentik-session/tree/_vendor/agentik_core/state_db.py"
        with monkeypatch.context() as patch:
            patch.setattr(state_db, "__file__", str(file))
            return resolve(env)

    monkeypatch.setattr(state_db, "default_path", installed)


def store_path(w) -> Path:
    return w.home / ".local" / "state" / "agentik" / "state.db"


def make_store(w) -> Path:
    p = store_path(w)
    p.parent.mkdir(parents=True)
    state_db.open(str(p), create=True).close()
    return p


def rows(path) -> list:
    with contextlib.closing(sqlite3.connect(str(path))) as c:
        return c.execute("SELECT %s FROM gate_jobs ORDER BY job_id" % COLUMNS).fetchall()


def bare(db):
    """The store as a copy, a restore or Homebrew's SQLite leaves it: closed whole, with no
    `-wal` and no `-shm` beside it (S10)."""
    with contextlib.closing(sqlite3.connect(str(db), isolation_level=None)) as c:
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    for side in ("-wal", "-shm"):
        with contextlib.suppress(FileNotFoundError):
            os.unlink(str(db) + side)
    assert [p.name for p in db.parent.glob("state.db*")] == ["state.db"]


def world(tmp_path, name) -> World:
    (tmp_path / name).mkdir()
    return World(tmp_path / name)


def serve(w, first="a", said=b"", loads=LOW, **over):
    """One job, its caller `s1`, through the runner to the queue's end; its id."""
    def popen(argv, **kw):
        kw["stdout"].write(said)
        return w.popen(argv, **kw)
    e = gate.enqueue(w.root, str(w.repo), [first, "x"], ENV, [], 5400, "a label", "s1", w.t,
                     rerun=True)
    gate.serve(w.root, w.fx(idle=0, popen=popen, loads=lambda: loads, load=lambda: 0.0,
                            cores=lambda: 4, dirty=lambda repo: 0, head=lambda repo: "a" * 40,
                            tree=lambda repo: "b" * 40, **over))
    return e["id"]


def log_of(w, gid) -> str:
    return (gate.entry_dir(w.root, gid) / "log").read_text()


def plain(w, text: str) -> str:
    """`text` with the world's folder and its repo's key (a device and an inode) named."""
    return text.replace(gate.repo_key(str(w.repo)), "<key>").replace(str(w.root.parent), "<tmp>") \
        .replace(os.path.realpath(w.root.parent), "<tmp>")


def left(w) -> dict:
    """Every file of the gate, the inbox and the sessions but the logs, its mode and its text."""
    out = {}
    for p in sorted(w.root.rglob("*")):
        if p.is_file() and p.name != "log":
            out[str(p.relative_to(w.root))] = (stat.S_IMODE(p.stat().st_mode),
                                               plain(w, p.read_text()))
    return out


def tree(folder) -> list:
    return sorted(str(p.relative_to(folder)) for p in Path(folder).rglob("*"))


# ---- S2: no store, nothing made, nothing said ------------------------------------------------

@pytest.mark.parametrize("folder", ["absent", "there"])
def test_no_store_makes_none_and_says_nothing(tmp_path, folder):
    w = World(tmp_path)
    if folder == "there":
        store_path(w).parent.mkdir(parents=True)
    before = tree(w.home)
    gid = serve(w)
    assert w.result(gid)["exit"] == 0
    assert tree(w.home) == before
    assert "state.db" not in log_of(w, gid) and not any("state.db" in ln for ln in w.logs)
    # the same world with the file there writes the row: the silence above is the rule's
    if folder == "absent":
        store_path(w).parent.mkdir(parents=True)
    state_db.open(str(store_path(w)), create=True).close()
    gid = serve(w)
    assert [r[0] for r in rows(store_path(w))] == [gid]


def test_a_link_to_no_file_is_no_store(tmp_path):
    w = World(tmp_path)
    store_path(w).parent.mkdir(parents=True)
    store_path(w).symlink_to(w.home / "gone.db")
    gid = serve(w)
    assert not (w.home / "gone.db").exists() and "state.db" not in log_of(w, gid)
    (store_path(w)).unlink()
    state_db.open(str(store_path(w)), create=True).close()
    assert serve(w) == rows(store_path(w))[0][0]


def test_the_store_is_the_one_the_work_verbs_resolve(tmp_path):
    w = World(tmp_path)
    for env in ({"HOME": str(w.home)},
                {"HOME": str(w.home), "XDG_STATE_HOME": str(tmp_path / "xdg")},
                {"HOME": str(w.home), "AGENTIK_STATE_DB": str(tmp_path / "named" / "s.db")}):
        p = Path(state_db.default_path(env))
        p.parent.mkdir(parents=True)
        state_db.open(str(p), create=True).close()
        gid = serve(w, env=env)
        assert [r[0] for r in rows(p)] == [gid]


# ---- R1: the row after the file --------------------------------------------------------------

def test_finished_job_has_row_equal_to_file(tmp_path):
    w = World(tmp_path)
    db = make_store(w)
    w.plan["a"] = (61, 0)
    gid = serve(w)
    r = w.result(gid)
    path = str(gate.result_path(w.root, gid))
    assert rows(db) == [(gid, r["repo"], r["head"], r.get("label"), json.dumps(r["command"]),
                         "exit", 0, state_db.iso(r["started"]), state_db.iso(r["ended"]),
                         r["seconds"], r["log"], path, 0, "s1", None, None, None, None)]
    assert rows(db) == [state_db._gate_row(r, path)]
    assert "state.db" not in log_of(w, gid)


def test_a_store_with_no_side_files_gets_its_row(tmp_path):
    w = World(tmp_path)
    db = make_store(w)
    bare(db)
    gid = serve(w)
    assert [r[0] for r in rows(db)] == [gid] and "state.db" not in log_of(w, gid)


def test_red_cut_and_flake_rows(tmp_path):
    w = World(tmp_path)
    db = make_store(w)
    w.plan.update({"r": (10, 3), "c": (None, 0), "f": (100, 1)})
    red, cut = serve(w, "r"), serve(w, "c")
    flake = serve(w, "f", STOP, HIGH)
    again = w.result(flake)["rerun"]
    assert w.result(flake)["flake"] == "load" and w.result(again)["rerun_of"] == flake
    got = {r[0]: r for r in rows(db)}
    assert {g: r[5:7] for g, r in got.items()} == {
        red: ("exit", 3), cut: ("cut", 124), flake: ("exit", 1), again: ("exit", 1)}
    for g, r in got.items():
        assert r == state_db._gate_row(w.result(g), str(gate.result_path(w.root, g)))


def golden(code, seconds, cut=None, loads=LOW, **more) -> str:
    """The bytes the base's `_finish` (`agentik` 205ed4233) wrote for one job of these tests, its
    ids, folder and key named: read from a run of the base, never from this tree's `gate`."""
    return json.dumps({
        "id": "<at>-1", "repo": "<tmp>/repo", "command": ["a", "x"], "exit": code,
        "started": 1800000000.0, "ended": 1800000000.0 + seconds, "seconds": seconds,
        "log": "<tmp>/state/gate/<at>-1/log", "caller": "s1", "cut": cut, "head": "a" * 40,
        "key": "<key>", "load": {"start": list(loads), "end": list(loads)}, "beside": [],
        "dirty": {"start": 0, "end": 0}, "make_env": [], "waited": 0.0, "cpu_seconds": None,
        "tree": "b" * 40, "peak_mb": None, "cpu": 4, "mem_mb": 2048, **more}, indent=1) + "\n"


GOLDEN = {"green": golden(0, 61.0), "red": golden(3, 10.0), "cut": golden(124, 5406.0, "wall cut"),
          "flake": golden(1, 100.0, None, HIGH, ceiling=3.0, alongside=[], flake="load",
                          rerun="<at>-2")}


@pytest.mark.parametrize("name", ["green", "red", "cut", "flake"])
def test_file_bytes_unchanged_against_base(tmp_path, name):
    plan, said, loads = {"green": ((61, 0), b"", LOW), "red": ((10, 3), b"", LOW),
                         "cut": ((None, 0), b"", LOW), "flake": ((100, 1), STOP, HIGH)}[name]
    for kind in ("without", "with"):
        w = world(tmp_path, kind)
        w.plan["a"] = plan
        db = make_store(w) if kind == "with" else None
        gid = serve(w, "a", said, loads)
        p = gate.result_path(w.root, gid)
        assert re.sub(r"\d{8}-\d{6}-(\d+)", r"<at>-\1", plain(w, p.read_text())) \
            == GOLDEN[name], kind
        assert stat.S_IMODE(p.stat().st_mode) == 0o600
        assert db is None or gid in [r[0] for r in rows(db)]


@pytest.mark.parametrize("name", ["told", "flake"])
def test_the_row_comes_after_the_line_and_the_queue(tmp_path, monkeypatch, name):
    """S3: a store held for its whole timeout delays no waiter: at the upsert the result
    stands and the caller's line is not written yet, so the entry stands too, for the next runner
    (s2-gate-import-drift R10, R24); on the flake's road, which sends no line, it is out."""
    w = World(tmp_path)
    make_store(w)
    real, seen, pruned = state_db.upsert_gate_result, [], []
    def upsert(conn, result, path, **more):
        gid = result["id"]
        seen.append((gid, os.path.exists(path), (gate._queue(w.root) / f"{gid}.json").exists(),
                     (gate._inbox(w.root, "s1") / f"{gid}.json").exists(), gid in pruned))
        return real(conn, result, path, **more)
    prune = gate._prune
    monkeypatch.setattr(state_db, "upsert_gate_result", upsert)
    monkeypatch.setattr(gate, "_prune", lambda root, now: (
        pruned.extend(p.parent.name for p in gate.gate_dir(root).glob("*/result.json")),
        prune(root, now))[1])
    w.plan["a"] = (100, 1)
    gid = serve(w, "a", *((STOP, HIGH) if name == "flake" else ()))
    assert seen[0] == (gid, True, name == "told", False, False)
    assert len(seen) == (2 if name == "flake" else 1)


# ---- S12: a rerun that never ran ---------------------------------------------------------------

class Enough(Exception):
    pass


def flaked(w):
    """A load flake of the caller `s1` whose rerun is queued and no runner is left: both ids."""
    spawned = []
    def popen(argv, **kw):
        spawned.append(argv)
        if len(spawned) > 1:
            raise Enough
        kw["stdout"].write(STOP)
        return w.popen(argv, **kw)
    w.plan["a"] = (100, 1)
    e = gate.enqueue(w.root, str(w.repo), ["a", "x"], ENV, [], 5400, "a label", "s1", w.t,
                     rerun=True)
    with pytest.raises(Enough):
        gate.serve(w.root, w.fx(idle=0, popen=popen, loads=lambda: HIGH, load=lambda: 0.0,
                                cores=lambda: 4, dirty=lambda repo: 0, head=lambda repo: "a" * 40,
                                tree=lambda repo: "b" * 40))
    (gate.gate_dir(w.root) / "runner.json").unlink()
    again = w.result(e["id"])["rerun"]
    assert (gate._queue(w.root) / f"{again}.json").exists()
    assert not gate.result_path(w.root, again).exists()
    (gate.entry_dir(w.root, again) / "log").unlink()         # the spawn that raised opened it
    return e["id"], again


def sent(w, gid) -> bool:
    return (gate._inbox(w.root, "s1") / f"{gid}.json").exists()


def watched(w, monkeypatch, first, again) -> list:
    """At each open of the store: whether the rerun's entry is gone, whether the first's line is
    sent, and what the first's result reads."""
    real, seen = state_db.open, []
    def opened(path, **kw):
        seen.append((not (gate._queue(w.root) / f"{again}.json").exists(), sent(w, first),
                     (gate._load(gate.result_path(w.root, first)) or {}).get("flake")))
        return real(path, **kw)
    monkeypatch.setattr(state_db, "open", opened)
    return seen


def take_out(w, road, first, again):
    """The rerun taken out by the 30-minute bound in the runner, or by a drop of either id."""
    if road == "bound":
        w.t += gate.RERUN_WAIT
        gate.serve(w.root, w.fx(idle=0))
    else:
        rc, text = gate.drop(w.root, again if road == "drop" else first, fx=w.fx())
        assert rc == 0 and text.startswith(f"gate {first} ")


ROADS = ["bound", "drop", "drop of the first"]


@pytest.mark.parametrize("road", ROADS)
def test_a_rerun_taken_out_has_its_row_after_the_waiter_is_served(tmp_path, monkeypatch, road):
    w = World(tmp_path)
    db = make_store(w)
    first, again = flaked(w)
    assert [r[0] for r in rows(db)] == [first]
    seen = watched(w, monkeypatch, first, again)
    take_out(w, road, first, again)
    assert seen and set(seen) == {(True, True, "load, not rerun")}
    got = {r[0]: r for r in rows(db)}
    assert sorted(got) == sorted([first, again]) and got[again][5:7] == ("cut", 130)
    assert got[again] == state_db._gate_row(w.result(again), str(gate.result_path(w.root, again)))
    assert not (gate.entry_dir(w.root, again) / "log").exists()           # nothing to say


def test_a_rerun_whose_first_is_gone_has_its_row(tmp_path, monkeypatch):
    w = World(tmp_path)
    db = make_store(w)
    first, again = flaked(w)
    gate.result_path(w.root, first).unlink()
    seen = watched(w, monkeypatch, first, again)
    assert gate.drop(w.root, again, fx=w.fx())[0] == 0
    assert seen and set(seen) == {(True, False, None)}
    assert [r[5:7] for r in rows(db) if r[0] == again] == [("cut", 130)]


@pytest.mark.parametrize("road", ROADS)
def test_a_locked_store_delays_no_waiter_of_a_rerun(tmp_path, monkeypatch, road):
    monkeypatch.setattr(state_db, "BUSY_TIMEOUT_MS", 40)
    w = World(tmp_path)
    db = make_store(w)
    first, again = flaked(w)
    with contextlib.closing(sqlite3.connect(str(db), isolation_level=None)) as c:
        c.execute("BEGIN IMMEDIATE")
        seen = watched(w, monkeypatch, first, again)
        take_out(w, road, first, again)
    assert seen and set(seen) == {(True, True, "load, not rerun")}
    assert [r[0] for r in rows(db)] == [first] and w.result(again)["exit"] == 130
    said = log_of(w, again)
    assert said.startswith(f"gate {again}: state.db not written: ") and "locked" in said \
        and said.count("\n") == 1


def test_no_store_and_a_rerun_taken_out_says_nothing(tmp_path):
    w = World(tmp_path)
    first, again = flaked(w)
    before = tree(w.home)
    take_out(w, "drop", first, again)
    assert tree(w.home) == before and not (gate.entry_dir(w.root, again) / "log").exists()


def test_a_take_out_finished_by_the_next_pass_writes_no_row(tmp_path, monkeypatch):
    """The drop died after the rerun's result and before the line: the next pass sends the line
    and, having written no result, no row; the import mends it."""
    w = World(tmp_path)
    db = make_store(w)
    first, again = flaked(w)
    def dies(*a, **kw):
        raise Enough
    with monkeypatch.context() as m:
        m.setattr(gate, "_tell", dies)
        with pytest.raises(Enough):
            gate.drop(w.root, again, fx=w.fx())
    assert w.result(again)["exit"] == 130 and not sent(w, first)
    seen = watched(w, monkeypatch, first, again)
    gate.serve(w.root, w.fx(idle=0))
    assert sent(w, first) and not gate.entries(w.root)
    assert seen == [] and [r[0] for r in rows(db)] == [first]
    with contextlib.closing(state_db.open(str(db))) as c:
        assert state_db.import_results(c, str(gate.gate_dir(w.root))) == 2
    assert sorted(r[0] for r in rows(db)) == sorted([first, again])


# ---- R2: the store never changes a job -------------------------------------------------------

def same_as_without(tmp_path, spoil, why, code=0):
    """One job with no store and one with the store `spoil` left: the same files, modes and
    bytes, and one line of the log more, which names `why`. The second job's world and id."""
    bare, w = world(tmp_path, "bare"), world(tmp_path, "spoiled")
    db = make_store(w)
    for x in (bare, w):
        x.plan["a"] = (61, code)
    with contextlib.ExitStack() as after:
        spoil(db, after)
        one, two = serve(bare), serve(w)
    assert one == two and w.result(two)["exit"] == code
    assert left(w) == left(bare)
    assert f"sessions/s1/inbox/{two}.json" in left(w)
    told = [[plain(x, ln) for ln in gate.inbox_take(x.root, "s1", limit=5)] for x in (bare, w)]
    assert told[0] == told[1] and len(told[0]) == 1
    mine = plain(w, log_of(w, two))
    said = mine[len(plain(bare, log_of(bare, one))):]
    assert mine.startswith(plain(bare, log_of(bare, one)))
    assert said.startswith(f"gate {two}: state.db not written: ") and said.count("\n") == 1 \
        and said.endswith("\n") and why in said, said
    return w, two, db


@pytest.mark.parametrize("name", ["unavailable", "too_new", "not_a_store", "empty",
                                  "unwritable_folder", "any_other"])
def test_store_unavailable_job_unchanged(tmp_path, monkeypatch, name):
    def raises(err):
        def to(*a, **kw):
            raise err
        return to
    def spoil(db, after):
        if name == "unavailable":
            monkeypatch.setattr(state_db, "probe", lambda: ((3, 40, 0), True))
            monkeypatch.setattr(state_db, "open", raises(state_db.Unavailable("too old\nan SQLite")))
        elif name == "too_new":
            with contextlib.closing(sqlite3.connect(str(db))) as c:
                c.execute("INSERT INTO schema_version VALUES (99, 'x', 'x')")
                c.commit()
        elif name == "not_a_store":
            db.write_bytes(b"made-up words, no database " * 100)
        elif name == "empty":
            db.write_bytes(b"")
        elif name == "unwritable_folder":
            db.chmod(0o400)
            db.parent.chmod(0o500)
            after.callback(db.parent.chmod, 0o700)
        else:
            monkeypatch.setattr(state_db, "upsert_gate_result", raises(KeyError("made up")))
    why = {"unavailable": "too old an SQLite", "too_new": "above 3", "empty": "no schema"}
    _w, _gid, db = same_as_without(tmp_path, spoil, why.get(name, ""), code=3)
    if name == "empty":                                     # no schema is made in it either
        assert db.read_bytes() == b""


def test_store_locked_past_timeout_job_unchanged(tmp_path, monkeypatch):
    monkeypatch.setattr(state_db, "BUSY_TIMEOUT_MS", 40)
    def spoil(db, after):
        c = sqlite3.connect(str(db), isolation_level=None)
        after.callback(c.close)
        c.execute("BEGIN IMMEDIATE")
    w, gid, db = same_as_without(tmp_path, spoil, "locked")
    assert rows(db) == []
    with contextlib.closing(state_db.open(str(db))) as c:         # the import mends it
        assert state_db.import_results(c, str(gate.gate_dir(w.root))) == 1
    assert [r[0] for r in rows(db)] == [gid]


def test_row_refused_job_unchanged(tmp_path):
    _w, _gid, db = same_as_without(tmp_path, lambda db, after: None, "exit", code=2 ** 70)
    assert rows(db) == []


def test_a_version_1_store_is_left_to_activation(tmp_path):
    """The move to schema 3 may spend 30 s of git, which would hold every other job's end."""
    def spoil(db, after):
        import importlib.util
        fixture = Path(__file__).resolve().parents[3] / "packages/commons/tests/fixtures/state_db_schema1.py"
        spec = importlib.util.spec_from_file_location("schema1", fixture)
        one = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(one)
        db.unlink()
        one.open(db).close()
    _w, _gid, db = same_as_without(tmp_path, spoil, "schema version 1")
    assert state_db.version(db) == 1


# One job and one import over a path that is no regular file, in a child, so that a hang fails
# its test and does not stop the file. The socket is bound by its short name.
NO_FILE = """
import os, socket, sys
from pathlib import Path
from claude_session import gate
from test_s2_gate_dualwrite import log_of, make_store, serve, store_path, World
w = World(Path(sys.argv[1]))
p = store_path(w)
state_env = {"HOME": str(w.home), "AGENTIK_STATE_DB": str(p)}
p.parent.mkdir(parents=True)
os.chdir(str(p.parent))
if sys.argv[2] == "socket":
    s = socket.socket(socket.AF_UNIX)
    s.bind(p.name)
else:
    (os.mkdir if sys.argv[2] == "folder" else os.mkfifo)(p.name)
gid = serve(w, env=state_env)
print(w.result(gid)["exit"], "state.db" in log_of(w, gid), os.listdir("."))
try:
    gate.import_results(w.root, state_env)
except gate.GateError as err:
    print(str(err).startswith("no store at "), os.listdir("."))
"""


@pytest.mark.parametrize("kind", ["folder", "fifo", "socket"])
def test_a_path_that_is_no_file_is_no_store(tmp_path, kind):
    p = subprocess.run([sys.executable, "-c", NO_FILE, str(tmp_path), kind], capture_output=True,
                       text=True, timeout=scaled(20), stdin=subprocess.DEVNULL,
                       env={**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, sys.path))})
    assert p.stdout == "0 False ['state.db']\nTrue ['state.db']\n", p.stderr


# ---- R3: the import, once and again ----------------------------------------------------------

@pytest.fixture
def machine_(tmp_path, monkeypatch):
    """A world whose root is the verb's own, its home and its store in the temp folder."""
    w = World(tmp_path)
    monkeypatch.setenv("HOME", str(w.home))
    monkeypatch.setenv("XDG_STATE_HOME", str(w.home / ".local" / "state"))
    monkeypatch.delenv("AGENTIK_STATE_DB", raising=False)
    w.root = Path(cli.resolver.state_dir(os.environ))
    assert str(w.root).startswith(str(tmp_path))
    return w


def verb(capsys):
    capsys.readouterr()
    try:
        rc = cli.main(["gate", "import-results"])
    except SystemExit as e:
        rc = e.code
    got = capsys.readouterr()
    return rc, got.out, got.err


def test_import_results_verb_counts(machine_, capsys):
    w = machine_
    gids = [serve(w), serve(w)]                                   # before there is a store
    db = make_store(w)
    assert rows(db) == []
    assert verb(capsys) == (0, "imported 2\n", "")
    assert rows(db) == [state_db._gate_row(w.result(g), str(gate.result_path(w.root, g)))
                        for g in gids]


def test_import_over_a_store_with_no_side_files(machine_, capsys):
    gid = serve(machine_)
    db = make_store(machine_)
    bare(db)
    assert verb(capsys) == (0, "imported 1\n", "")
    assert [r[0] for r in rows(db)] == [gid]


def test_import_with_no_result_counts_none(machine_, capsys):
    make_store(machine_)
    assert verb(capsys) == (0, "imported 0\n", "")
    assert not gate.gate_dir(machine_.root).exists()


def test_import_twice_no_change(machine_, capsys):
    w = machine_
    db = make_store(w)
    early = serve(w)                                              # written by the runner
    with contextlib.closing(sqlite3.connect(str(db))) as c:
        c.execute("DELETE FROM gate_jobs")
        c.commit()
    late = serve(w)
    assert [r[0] for r in rows(db)] == [late]
    assert verb(capsys)[:2] == (0, "imported 2\n")
    first = rows(db)
    assert [r[0] for r in first] == [early, late]
    assert verb(capsys)[:2] == (0, "imported 2\n") and rows(db) == first


def test_unreadable_result_is_an_issue(machine_, capsys):
    w = machine_
    db = make_store(w)
    bad, good = serve(w), serve(w)
    with contextlib.closing(sqlite3.connect(str(db))) as c:
        c.execute("DELETE FROM gate_jobs")
        c.commit()
    gate.result_path(w.root, bad).write_text("{not json")
    assert verb(capsys)[:2] == (0, "imported 1\n")
    assert [r[0] for r in rows(db)] == [good]
    with contextlib.closing(sqlite3.connect(str(db))) as c:
        assert c.execute("SELECT path FROM import_issues").fetchall() == [
            (str(gate.result_path(w.root, bad)),)]


def test_import_with_no_store_exits_2_and_makes_none(machine_, capsys):
    w = machine_
    serve(w)
    before = tree(w.home)
    rc, out, err = verb(capsys)
    assert (rc, out) == (2, "") and "agentik work import-rows" in err and str(store_path(w)) in err
    assert tree(w.home) == before
    store_path(w).parent.mkdir(parents=True, exist_ok=True)
    store_path(w).write_bytes(b"")                                # a file that holds no store
    rc, out, err = verb(capsys)
    assert (rc, out) == (2, "") and "agentik work import-rows" in err
    assert store_path(w).read_bytes() == b""


@pytest.mark.parametrize("name", ["too_new", "locked"])
def test_import_the_store_refuses_exits_2(machine_, capsys, monkeypatch, name):
    w = machine_
    serve(w)
    db = make_store(w)
    monkeypatch.setattr(state_db, "BUSY_TIMEOUT_MS", 40)
    with contextlib.closing(sqlite3.connect(str(db), isolation_level=None)) as c:
        if name == "too_new":
            c.execute("INSERT INTO schema_version VALUES (99, 'x', 'x')")
        else:
            c.execute("BEGIN IMMEDIATE")
        rc, out, err = verb(capsys)
    assert (rc, out) == (2, "") and err.count("\n") == 1
    assert ("above 3" if name == "too_new" else "locked") in err


# ---- R4: a hook never opens the store --------------------------------------------------------

def test_hook_modules_import_no_state_db(tmp_path):
    """`claude_session.hooks`, and the gate it reads an inbox through, import with the store's
    module and `sqlite3` blocked."""
    code = ("import sys\n"
            "for name in ('agentik_core.state_db', 'agentik_core.work_cli', 'sqlite3'):\n"
            "    sys.modules[name] = None\n"
            "from claude_session import hooks, gate\n"
            "gate.inbox_take(%r, 's1')\n"
            "print('ok')\n" % str(tmp_path / "state"))
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                       timeout=scaled(60), env=dict(os.environ))
    assert (p.returncode, p.stdout) == (0, "ok\n"), p.stderr
