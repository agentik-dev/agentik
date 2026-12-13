"""Packet rj2-rejoin (design/43 items 4 to 9): `agentik session run --rejoin` makes one first
start the resume of a sitting whose window closed, under the chain's saved start.

Every case runs in the per-test temp HOME and state root (conftest) on test_chain's fake
effects, with a made-up process list, so no test starts claude or reads a live process's."""
import fcntl
import hashlib
import json
import os
import signal
import time
from pathlib import Path

import pytest

from claude_session import chain, gate, harness, hooks, ledger, meter, models, resolver

from test_chain import (RESPAWN_TEXT, T0, _cli, _lines, _state, end, fake,  # noqa: F401
                        respawn_seq)
from test_rs2_start_launcher import CHAIN, PROFILE, PROMPT, _start, desk  # noqa: F401

DEAD = {"pid": 2 ** 22 + 12345, "started": 5.0}
SID = "11111111-2222-3333-4444-555555555555"
ARGS = ["--model", "opus[1m]", "--effort", "high", "first words"]
REAL, EFFECTS = time.time, chain.Effects


@pytest.fixture(autouse=True)
def _nothing_named_runs_as_at_the_pin(monkeypatch):
    """Packet ux3-run-starter R2, R4: these chains start in a temp folder with no
    history/sittings/ and nothing named, which `run` now reads as starter (its own tests are
    test_ux3_run_starter.py); here each runs as before, as in a set-up folder (st1 C4)."""
    from claude_session import cli
    monkeypatch.setattr(cli, "run_starter", lambda cwd, env: False)


@pytest.fixture(autouse=True)
def plain(monkeypatch):
    for k in ("CLAUDE_CODE_ENTRYPOINT", "CLAUDE_PROJECT_DIR", "CLAUDE_CONFIG_DIR"):
        monkeypatch.setenv(k, "x")
        monkeypatch.delenv(k)
    monkeypatch.setattr(harness, "claude_process", lambda *a, **kw: os.getpid())


def home(name="c1") -> Path:
    return _state() / "respawn" / name


def doc(name, where="c1"):
    return json.loads((home(where) / name).read_text())


def edit(name, where="c1", **over):
    (home(where) / name).write_text(json.dumps({**doc(name, where), **over}))


def sdir(sid) -> Path:
    return resolver.session_dir(_state(), sid)


def opener(sid, pid=None) -> Path:
    """The record of the process `pid`, this one by default, that has `sid` open."""
    return sdir(sid) / "processes" / f"{os.getpid() if pid is None else pid}.json"


def opened(sid, doc, pid=None):
    opener(sid, pid).parent.mkdir(exist_ok=True)
    opener(sid, pid).write_text(doc if isinstance(doc, str) else json.dumps(doc))


def hup(desk):                                                                 # noqa: F811
    return (5, lambda f, p: desk.chains[-1].got.append(signal.SIGHUP))


class Line:
    """A terminal under the fake effects: launches, closed windows and rejoins."""

    def __init__(self, desk, monkeypatch):                                     # noqa: F811
        self.desk, self.mp = desk, monkeypatch

    def plans(self, *plans, ps=None, at=None):
        self.mp.setattr(chain, "Effects", EFFECTS)
        fx = self.desk.plans(*plans)
        real, fx.ps, fx.events = fx.spawn, ps if ps is not None else [(1, 0, "init")], []
        if at is not None:
            fx.t = at

        def spawn(argv, env):
            fx.events.append(("spawn", len(_lines("rejoin"))))
            if argv[1] != "--resume":
                return real(argv, env)
            p = real([argv[0], "--session-id", *argv[2:]], env)
            p.argv = list(argv)
            return p
        fx.spawn, fx.processes = spawn, lambda: fx.ps
        return fx

    def sitting(self, sid):
        """The files the sitting's hooks leave: its request, transcript and meter."""
        sdir(sid).mkdir(parents=True, exist_ok=True)
        t = self.desk.work / f"{sid}.jsonl"
        t.write_text("")
        (sdir(sid) / "request.json").write_text(json.dumps({"transcript_path": str(t)}))
        (sdir(sid) / meter.METER).write_text(json.dumps(
            {"model": "claude-opus-5-5", "window": 1_000_000, "context": 229111,
             "started": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(T0))}))
        return sid

    def lost(self, name="c1", plan=None, args=ARGS, flags=(), hang=True, verb=None):
        """A chain whose window closed: its launcher gone, its last sitting's id."""
        fx = self.plans(*(plan or [[hup(self.desk), end(9)]]))
        if verb is not None:
            verb()
        else:
            _cli("run", "--chain", name, *flags, "--", *args)
        name = self.desk.chains[-1].name
        (home(name) / "launcher.json").write_text(json.dumps(DEAD))
        self.mp.setattr(time, "time", REAL)
        for p in fx.procs:
            self.sitting(p.sid)
        return fx.procs[-1].sid

    def rejoin(self, *argv, plans=None, ps=None, at=T0 + 3600, fx=None):
        fx = fx or self.plans(*(plans or [[end(30)]]), ps=ps, at=at)
        rc, out, err = _cli("run", "--rejoin", *argv)
        return rc, err + "".join(f"{l}\n" for l in fx.said), fx


@pytest.fixture
def line(desk, monkeypatch):                                                   # noqa: F811
    return Line(desk, monkeypatch)


def refused(got, *words):
    rc, said, fx = got
    assert rc == 2 and fx.procs == [] and not _lines("rejoin"), (rc, said)
    assert len(said.strip().splitlines()) == 1, said
    for w in words:
        assert w in said, said
    return said


def closed(sid, desk, at):                                                     # noqa: F811
    desk.charter.write_text(RESPAWN_TEXT)
    os.utime(desk.charter, (at, at))
    raw = json.dumps({"session": sid, "written": at, "charter": str(desk.charter)}).encode()
    (sdir(sid) / hooks.MARKER).write_bytes(raw)
    (sdir(sid) / hooks.CONFIRMED).write_text(json.dumps(
        {"marker_sha256": hashlib.sha256(raw).hexdigest(), "at": at}))
    (sdir(sid) / hooks.TURN_ENDED).write_text(json.dumps({"at": at + 1}))


# ---- A1: the verb ----------------------------------------------------------------------------

@pytest.mark.parametrize("more", [["--chain", "c1"], ["--cap", "3"], ["--floor", "0"],
                                  ["--settle", "0"], ["-n"], ["words"], ["--", "words"],
                                  ["--", "--model", "opus"]], ids=" ".join)
@pytest.mark.parametrize("with_sid", [True, False])
def test_a1_any_other_argument_is_refused(line, more, with_sid):
    sid = line.lost()
    if more == ["words"] and not with_sid:
        refused(line.rejoin("words"), "no chain's sitting is words")            # it reads as a SID
        return
    refused(line.rejoin(*([sid] if with_sid else []), *more), "--rejoin takes a session id alone")


@pytest.mark.parametrize("how,needle", [("tty", "not a terminal"), ("chain", CHAIN),
                                        ("claude", "CLAUDECODE"), ("depth", "CLAUDE_SESSION_DEPTH"),
                                        ("path", "no `claude` on PATH")])
def test_a1_where_run_refuses(line, monkeypatch, how, needle):
    sid = line.lost()
    line.desk.tty = how != "tty"
    if how != "tty":
        k, v = {"chain": (CHAIN, "c1"), "claude": ("CLAUDECODE", "1"), "path": ("PATH", "/nonexistent"),
                "depth": ("CLAUDE_SESSION_DEPTH", "1")}[how]
        monkeypatch.setenv(k, v)
    refused(line.rejoin(sid), needle)


@pytest.mark.parametrize("with_sid", [True, False])
def test_a1_only_from_the_saved_folder_and_configuration(line, monkeypatch, tmp_path, with_sid):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "zz-saved")
    sid = line.lost()
    argv = [sid] if with_sid else []
    other = tmp_path / "other"
    other.mkdir()
    work = os.getcwd()
    monkeypatch.chdir(other)
    said = refused(line.rejoin(*argv), "another folder" if with_sid else "no chain started in this folder")
    assert work not in said                                                     # no saved value
    monkeypatch.chdir(work)
    for v in ("other", "", None):
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", v) if v is not None else \
            monkeypatch.delenv("CLAUDE_CONFIG_DIR")
        said = refused(line.rejoin(*argv), "CLAUDE_CONFIG_DIR" if with_sid else "can be rejoined")
        assert "zz-saved" not in said
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "zz-saved")
    assert line.rejoin(*argv)[0] == 0


def test_a1_run_s_arguments_still_refuse_it(line):
    sid = line.lost()
    for flag in ("--rejoin", "--resume", "--session-id"):
        rc, _, err = _cli("run", "--chain", "c2", "--", flag, sid, "go")
        assert rc == 2 and flag in err


# ---- A2: which chain -------------------------------------------------------------------------

def test_a2_a_sid_names_its_chain(line):
    a, b = line.lost("c1"), line.lost("c2")
    rc, said, fx = line.rejoin(a)
    assert rc == 0 and fx.procs[0].argv[1:3] == ["--resume", a] and fx.procs[0].env[CHAIN] == "c1"
    assert doc("sitting.json", "c2")["session"] == b


def test_a2_a_sid_no_chain_names(line):
    old = line.lost()
    new = line.lost()
    assert old != new
    refused(line.rejoin(old), "the chain c1 has started again since", f"its sitting now is {new}")
    refused(line.rejoin(SID), f"no chain's sitting is {SID}")
    for bad in ("../up", "", "a b", "x" * 200):
        refused(line.rejoin(bad), "is not a session id")


def stop_at(sid, name, at, reason="hangup"):
    """The chain's newest line: its sitting's stop at `at`."""
    ledger.append_chain(_state(), {"kind": "stop", "chain": name, "session": sid, "reason": reason,
                                   "launched": doc("sitting.json", name)["launched"],
                                   "sitting_seconds": 9, "at": time.strftime(
                                       "%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(at))})


NOW = T0 + 3600


def test_a2_the_newest_of_three(line):
    sids = {n: line.lost(n) for n in ("c1", "c2", "c3")}
    stop_at(sids["c1"], "c1", NOW - 300, "crash")
    stop_at(sids["c2"], "c2", NOW - 200, "terminated")
    stop_at(sids["c3"], "c3", NOW - 100, "no-marker")                           # never unasked
    rc, said, fx = line.rejoin(at=NOW)
    assert rc == 0 and fx.procs[0].argv[2] == sids["c2"] and "c2: rejoining" in said


@pytest.mark.parametrize("age,taken", [(86399, True), (86401, False)])
def test_a2_the_24_hours(line, age, taken):
    sid = line.lost()
    stop_at(sid, "c1", NOW - age)
    rc, said, fx = line.rejoin(at=NOW)
    assert (rc, len(fx.procs)) == ((0, 1) if taken else (2, 0)), said
    if not taken:
        assert f"c1: stopped by hangup 24 h 0 min ago: agentik session run --rejoin {sid}" in said


def test_a2_the_list(line, tmp_path, monkeypatch):
    sids = {n: line.lost(n) for n in ("c1", "c2", "c3", "c4")}
    stop_at(sids["c1"], "c1", NOW - 3 * 86400)
    stop_at(sids["c2"], "c2", NOW - 4000, "no-marker")
    ledger.path(_state()).write_text("".join(
        l + "\n" for l in ledger.path(_state()).read_text().splitlines() if '"c3"' not in l))
    (home("c4") / "start.json").unlink()                                        # cannot be rejoined
    rc, said, fx = line.rejoin(at=NOW)
    assert rc == 2 and fx.procs == [] and not _lines("rejoin")
    assert said.splitlines()[1:] == [
        f"  c1: stopped by hangup 3 days ago: agentik session run --rejoin {sids['c1']}",
        f"  c2: stopped by no-marker 1 h 6 min ago: agentik session run --rejoin {sids['c2']}",
        f"  c3: no stop line: agentik session run --rejoin {sids['c3']}"]
    assert "these can be rejoined" in said.splitlines()[0]


def test_a2_none_here(line, tmp_path, monkeypatch):
    refused(line.rejoin(), "no chain started in this folder can be rejoined")
    line.lost()
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.chdir(other)
    refused(line.rejoin(), "no chain started in this folder can be rejoined")


def test_a2_a_stop_of_an_older_launch_is_not_this_one_s(line):
    """A relaunch writes no line: the newest line is the older launch's stop."""
    line.lost()
    new = line.lost()
    rows = [json.loads(l) for l in ledger.path(_state()).read_text().splitlines()]
    rows = [r for r in rows if r.get("session") != new]                          # killed outright
    ledger.path(_state()).write_text("".join(json.dumps(r) + "\n" for r in rows))
    rc, said, fx = line.rejoin(at=NOW)
    assert rc == 2 and f"c1: no stop line: agentik session run --rejoin {new}" in said
    rc, said, fx = line.rejoin(new, at=NOW)                                      # with a SID it goes on
    assert rc == 0 and "(no stop line)" in said
    assert (_lines("rejoin")[0]["stop"], _lines("rejoin")[0]["stop_at"]) == (None, None)


# ---- A3: item 6's refusals, in order ---------------------------------------------------------

def _alive():
    return {"pid": os.getpid(), "started": chain.proc_started(os.getpid())}


ORDER = [                               # (the fault, the refusal's words); each worse than the next
    (lambda l, s: (home() / "start.json").unlink(), "how it was started is not saved"),
    (lambda l, s: edit("start.json", launched=1.0), "another launch's"),
    (lambda l, s: edit("start.json", cwd="/zz"), "another folder"),
    (lambda l, s: edit("start.json", config_dir="/zz"), "CLAUDE_CONFIG_DIR"),
    (lambda l, s: (home() / "launcher.json").write_text(json.dumps(_alive())), "its launcher is running"),
    (lambda l, s: setattr(l, "held", open(home() / "lock", "a")) or
     fcntl.flock(l.held, fcntl.LOCK_EX | fcntl.LOCK_NB), "already runs"),
    (lambda l, s: (l.desk.work / f"{s}.jsonl").unlink(), "transcript is not where"),
    (lambda l, s: closed(s, l.desk, T0 + 50), "the sitting had closed"),
    (lambda l, s: opened(s, _alive()), "has the sitting open"),
    (lambda l, s: None, "names the sitting on its command line"),
]


@pytest.mark.parametrize("n", range(len(ORDER)))
def test_a3_each_refusal_is_the_first_that_fails(line, n):
    sid = line.lost(flags=["--floor", "0"])
    for make, _ in reversed(ORDER[n:]):                     # and every later one fails too
        make(line, sid)
    refused(line.rejoin(sid, ps=[(1, 0, "init"), (77, 1, f"claude --resume {sid}")]), ORDER[n][1])


def test_a3_the_start_s_forms(line):
    sid = line.lost()
    good = (home() / "start.json").read_text()
    for bad in ("{", "[]", json.dumps({**json.loads(good), "format": 2}),
                json.dumps({**json.loads(good), "args": None})):
        (home() / "start.json").write_text(bad)
        refused(line.rejoin(sid), "not saved")
    (home() / "start.json").write_text(good)
    for k, v in (("launched", "5"), ("launched", None), ("at", None), ("at", 1e300)):
        was = doc("sitting.json")
        edit("sitting.json", **{k: v})
        refused(line.rejoin(sid), "another launch's")
        edit("sitting.json", **was)
    assert line.rejoin(sid)[0] == 0


def test_a3_a_launcher_that_cannot_be_told_is_the_lock_s(line, monkeypatch):
    for how in (lambda: (home() / "launcher.json").unlink(),
                lambda: edit("launcher.json", pid=os.getpid(), started=None),
                lambda: edit("launcher.json", pid=os.getpid(), started=5.0)):   # a pid reused
        sid = line.lost()
        how()
        with open(home() / "lock", "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            refused(line.rejoin(sid), "already runs")
        assert line.rejoin(sid)[0] == 0
        ledger.path(_state()).unlink()


def test_a3_the_closed_sitting_s_refusal_gives_the_start_line(line, monkeypatch):
    monkeypatch.setenv(PROFILE, "frontier")
    sid = line.lost(flags=["--floor", "0"])
    monkeypatch.delenv(PROFILE)
    closed(sid, line.desk, T0 + 50)
    refused(line.rejoin(sid), "so the chain goes on with a fresh start: "
            "agentik session run --profile frontier --chain c1 --floor 0 -- --model "   # ux3 R3
            "'opus[1m]' --effort high 'first words'")


@pytest.mark.parametrize("how", ["floor", "cap", "stop-file", "charter", "unconfirmed"])
def test_a3_a_sitting_the_launcher_went_on_holding_is_rejoined(line, how):
    sid = line.lost(flags={"floor": ["--floor", "600"], "cap": ["--floor", "0", "--cap", "0"]}
                    .get(how, ["--floor", "0"]))
    closed(sid, line.desk, T0 + 50)
    if how == "stop-file":
        (home() / "STOP").write_text("")
        os.utime(home() / "STOP", (T0 + 60, T0 + 60))
    elif how == "charter":
        line.desk.charter.write_text("# Sitting\n\n## Next act\nGo on.\n")
    elif how == "unconfirmed":
        (sdir(sid) / hooks.CONFIRMED).unlink()
    # (e) is read at the stop, 9 s into the sitting, and not now, an hour on
    rc, said, fx = line.rejoin(sid, plans=[[end(1)]])
    assert fx.procs[0].argv[1:3] == ["--resume", sid], said


def test_a3_the_cap_is_read_at_the_stop(line):
    """Two restarts in the 24 hours before the stop held it; a day on they count no more."""
    sid = line.lost(flags=["--floor", "0", "--cap", "2"])
    for h in (20, 22):
        ledger.append_chain(_state(), {"kind": "restart", "chain": "c1", "at": time.strftime(
            "%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(T0 - h * 3600))})
    closed(sid, line.desk, T0 + 50)
    assert line.rejoin(sid, at=T0 + 10 * 3600, plans=[[end(1)]])[2].procs


@pytest.mark.parametrize("cap", ["1", "2"])
def test_a3_a_sitting_the_launcher_had_restarted_is_closed(line, cap):
    """Review 1, F2: the restart line is written and a signal stops the launcher in the close's
    pass, before the successor: at the cap's last restart too."""
    fx = line.plans(respawn_seq(line.desk.charter) + [end(7200)], [end(3)])
    real = fx.append

    def append(state, entry):
        got = real(state, entry)
        if entry["kind"] == "restart":
            line.desk.chains[-1].got.append(signal.SIGHUP)
        return got
    fx.append = append
    _cli("run", "--chain", "c1", "--floor", "0", "--cap", cap, "--", *ARGS)
    (home() / "launcher.json").write_text(json.dumps(DEAD))
    line.mp.setattr(time, "time", REAL)
    assert [r["kind"] for r in ledger.read_chains(_state())] == ["restart", "stop"]
    (p,) = fx.procs
    line.sitting(p.sid)
    assert chain.rejoinable(_state(), "c1", p.sid, dict(os.environ)) is False
    refused(line.rejoin(p.sid, at=T0 + 9000), "the sitting had closed", "agentik session run --chain c1")


def test_a3_another_sitting_s_restart_at_the_cap_still_holds(line):
    """The successor of the cap's last restart closed too: the launcher held it, so it is rejoined."""
    c = line.desk.charter
    sid = line.lost(plan=[respawn_seq(c) + [end(7200)], [hup(line.desk), end(9)]],
                    flags=["--floor", "0", "--cap", "1"])
    closed(sid, line.desk, T0 + 7300)
    assert line.rejoin(sid, plans=[[end(1)]], at=T0 + 9000)[2].procs


def test_a3_with_no_stop_line_the_floor_is_read_now(line):
    sid = line.lost(flags=["--floor", "600"])
    closed(sid, line.desk, T0 + 50)
    ledger.path(_state()).unlink()
    refused(line.rejoin(sid, at=T0 + 3600), "had closed")
    assert line.rejoin(sid, at=T0 + 500, plans=[[end(1)]])[2].procs


@pytest.mark.parametrize("where", [opener, lambda sid: sdir(sid) / "process.json"],
                         ids=["processes", "process.json"])
def test_a3_the_record_and_the_list(line, where):
    sid = line.lost()
    opener(sid).parent.mkdir()
    rec = where(sid)
    me = _alive()
    rec.write_text(json.dumps(me))
    refused(line.rejoin(sid), f"process {os.getpid()} has the sitting open")
    assert rec.exists()
    for gone in (DEAD, {**me, "started": 5.0}, {"pid": True}, [], {}):
        rec.write_text(json.dumps(gone))
        assert line.rejoin(sid, plans=[[end(1)]])[2].procs, gone
        (home() / "launcher.json").write_text(json.dumps(DEAD))
        ledger.path(_state()).unlink()
    rec.unlink(missing_ok=True)
    refused(line.rejoin(sid, ps=[(1, 0, "init"), (77, 1, f"claude --session-id {sid} x")]),
            "process 77 names the sitting")
    fx = line.plans([end(1)])
    fx.processes = lambda: None
    refused(line.rejoin(sid, fx=fx), "the process list cannot be read")


def test_a3_any_live_opener_refuses_and_a_dead_one_is_dropped(line):
    """Review 1, F1: each opener counts, an older install's record as one more."""
    sid = line.lost()
    old = sdir(sid) / "process.json"
    opened(sid, DEAD, DEAD["pid"])
    opened(sid, {"pid": os.getppid(), "started": 5.0}, os.getppid())            # a pid reused
    opened(sid, "{", 7)                                     # unreadable: no opener, and left
    opened(sid, _alive(), 9)                                # a temporary's name is not read
    opener(sid, 9).rename(opener(sid).parent / f".{os.getpid()}.json.x1")
    old.write_text(json.dumps(_alive()))
    refused(line.rejoin(sid), f"process {os.getpid()} has the sitting open")
    assert sorted(n for n in os.listdir(opener(sid).parent) if n[0] != ".") == ["7.json"]
    assert old.exists()
    old.write_text(json.dumps(DEAD))
    opened(sid, DEAD, 1)
    opened(sid, _alive())
    refused(line.rejoin(sid), f"process {os.getpid()} has the sitting open")
    assert opener(sid).exists()
    opener(sid).unlink()
    assert line.rejoin(sid)[0] == 0
    assert old.exists()                                     # its own process's alone to remove


def test_a3_openers_that_cannot_be_listed_refuse(line):
    sid = line.lost()
    opener(sid).parent.write_text("")
    refused(line.rejoin(sid), "Not a directory")


def test_a3_this_verb_s_own_line_is_passed_over_and_no_other(line):
    sid, me = line.lost(), os.getpid()
    own = f"agentik session run --rejoin {sid}"
    tree = [(1, 0, "init"), (50, 1, f"sh -c {own}"), (me, 50, f"python {own}")]
    refused(line.rejoin(sid, ps=[*tree, (60, 1, own)]), "process 60 names")       # another's rejoin
    assert line.rejoin(sid, ps=[(1, 1, "init"), *tree[1:]])[0] == 0


@pytest.mark.parametrize("flag", ["--rej", "--rejoi", "--rejoin"])
def test_a3_this_process_is_passed_over_by_its_id_and_never_by_words(line, flag):
    """Review 1, F4: argparse takes a shortened flag, and the test reads no words."""
    sid = line.lost()
    fx = line.plans([end(5)], at=T0 + 3600)
    fx.ps = [(1, 0, "init"), (50, 1, f"a wrapper of {sid}"),
             (os.getpid(), 50, f"python agentik-session run {flag} {sid}")]
    assert _cli("run", flag, sid)[0] == 0 and fx.procs[0].argv[2] == sid, fx.said


def test_a3_a_start_time_not_said_is_an_open_record(line, monkeypatch):
    sid = line.lost()
    opened(sid, _alive())
    monkeypatch.setattr(chain, "proc_started", lambda pid: None)
    refused(line.rejoin(sid), "has the sitting open")


def test_a3_the_tests_are_read_again_under_the_lock(line):
    """Two rejoins that both chose the chain: the second finds what the first left."""
    sid = line.lost()
    fx = line.plans([end(1)], at=NOW)
    calls = []

    def processes():
        calls.append(1)
        if len(calls) == 2:
            return [(77, 1, f"claude --resume {sid}")]
        return [(1, 0, "init")]
    fx.processes = processes
    refused(line.rejoin(fx=fx), "process 77 names")
    assert len(calls) == 2
    fx = line.plans([end(1)], at=NOW)
    fx.processes = lambda: edit("sitting.json", session=SID) or [(1, 0, "init")]
    refused(line.rejoin(fx=fx), "has started again since")


def test_a3_the_real_process_list():
    rows = chain.Effects().processes()
    (mine,) = [r for r in rows if r[0] == os.getpid()]
    assert mine[1] == os.getppid() and "python" in mine[2].lower()


def start(sid, **over):
    hooks.session_start({"session_id": sid, "hook_event_name": "SessionStart", "cwd": os.getcwd(),
                         "source": "resume", "transcript_path": os.path.join(os.getcwd(), "t"),
                         **over}, dict(os.environ))


def ends(sid):
    hooks.session_end({"session_id": sid, "cwd": os.getcwd(), "reason": "other"}, dict(os.environ))


def test_a3_a_second_opener_by_the_picker_is_still_seen_when_the_first_ends(line, monkeypatch):
    """Review 1, F1: A opens, B opens from the resume list (no id on its line), A ends."""
    sid, b = line.lost(), os.getppid()
    request = (sdir(sid) / "request.json").read_text()
    start(sid)                                                                  # A, this process
    monkeypatch.setattr(harness, "claude_process", lambda *a, **kw: b)
    start(sid)                                                                  # B, alive throughout
    monkeypatch.setattr(harness, "claude_process", lambda *a, **kw: os.getpid())
    ends(sid)
    (sdir(sid) / "request.json").write_text(request)
    refused(line.rejoin(sid, ps=[(1, 0, "init"), (b, 1, "claude --resume")]),
            f"process {b} has the sitting open")
    monkeypatch.setattr(harness, "claude_process", lambda *a, **kw: b)
    ends(sid)
    assert line.rejoin(sid, ps=[(1, 0, "init")])[0] == 0


def test_a3_each_process_writes_and_removes_its_own_alone(fake, monkeypatch):   # noqa: F811
    start(SID)
    mine, was = opener(SID), opener(SID).read_bytes()
    old = sdir(SID) / "process.json"
    for there in (_alive(), DEAD, {"pid": 7, "started": None}, "x"):
        old.write_text(json.dumps(there))
        monkeypatch.setattr(harness, "claude_process", lambda *a, **kw: os.getppid())
        start(SID)                                          # a second resume while the first is open
        start(SID)                                          # and its compaction
        assert mine.read_bytes() == was and json.loads(opener(SID, os.getppid()).read_text()) == {
            "pid": os.getppid(), "started": chain.proc_started(os.getppid())}
        ends(SID)
        assert mine.read_bytes() == was and not opener(SID, os.getppid()).exists()
        assert json.loads(old.read_text()) == there
        monkeypatch.setattr(harness, "claude_process", lambda *a, **kw: None)
        start(SID)
        ends(SID)                                           # no process found: nothing is touched
        assert mine.read_bytes() == was and json.loads(old.read_text()) == there
    monkeypatch.setattr(harness, "claude_process", lambda *a, **kw: os.getpid())
    old.write_text(json.dumps(_alive()))                    # an older install's, by this process
    start(SID)
    assert old.exists()
    ends(SID)
    assert not old.exists() and not mine.parent.exists()


def test_a3_a_write_whose_folder_an_ending_process_took_is_made_again(fake, monkeypatch):   # noqa: F811
    real, calls = hooks.store._write_private, []

    def gone(path, text):
        if path == opener(SID):
            calls.append(1)
            if len(calls) == 1:
                raise FileNotFoundError(2, "gone")
        return real(path, text)
    monkeypatch.setattr(hooks.store, "_write_private", gone)
    start(SID)
    assert opener(SID).exists() and len(calls) == 2


def test_a3_a_start_that_is_killed_writes_none(fake, monkeypatch):             # noqa: F811
    def killed(*a):
        raise SystemExit(1)
    monkeypatch.setattr(hooks, "_start", killed)
    with pytest.raises(SystemExit):
        start(SID)
    assert not opener(SID).parent.exists()


# ---- A4: the start ---------------------------------------------------------------------------

def test_a4_the_exact_spawn(line):
    sid = line.lost(args=["--add-dir", "/d", "--model=opus[1m]", "--settings", "{}", "first", "--name",
                          "n", "words"])
    rc, said, fx = line.rejoin(sid)
    (p,) = fx.procs
    assert p.argv == [str(line.desk.bin / "claude"), "--resume", sid, "--model", "claude-opus-5-5[1m]",
                      "--add-dir", "/d", "--settings", "{}", "--name", "n"]


def test_a4_the_three_cases_of_the_model(line):
    sid = line.lost()
    table = chain.model_table(os.getcwd(), dict(os.environ))

    def model(meter_doc, rec=None):
        (sdir(sid) / meter.METER).write_text(json.dumps(meter_doc))
        (sdir(sid) / hooks.MODEL_REC).write_text(json.dumps(rec or {}))
        return chain.rejoin_model(sdir(sid), table)
    assert model({"model": "claude-opus-5-5", "window": 200000}) == "claude-opus-5-5"
    assert model({"model": "claude-opus-5-5", "window": 1_000_000}) == "claude-opus-5-5[1m]"
    assert model({"model": "claude-opus-5-5[1m]", "window": 1_000_000}) == "claude-opus-5-5[1m]"
    for unknown in ("gpt-9", meter.SYNTHETIC, None, 7, ""):
        assert model({"model": unknown}, {"model": "claude-sonnet-5"}) == "claude-sonnet-5"
        assert model({"model": unknown}, {"model": "gpt-9"}) is None
    assert models.family("claude-haiku-4-5", table) and model(
        {"model": "claude-haiku-4-5"}, {"model": "claude-sonnet-5"}) == "claude-haiku-4-5"
    (sdir(sid) / meter.METER).unlink()
    (sdir(sid) / hooks.MODEL_REC).unlink()
    fx = line.rejoin(sid)[2]                                # never the start line's
    assert fx.procs[0].argv[2:] == [sid, "--effort", "high"]


def test_a4_the_environment_and_the_guards_are_the_saved_profile_s(line, monkeypatch,
                                                                  temp_state_roots):
    (temp_state_roots / ".claude" / "agentik" / "profiles.yaml").write_text(
        "profiles:\n  mine:\n    respawn: {settle: 77}\n")
    monkeypatch.setenv(PROFILE, "mine")
    sid = line.lost(flags=["--cap", "3"])
    edit("start.json", names={"RJ2_NAME": "v"})
    monkeypatch.setenv(PROFILE, "frontier")                 # the rejoining shell's
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "x")       # scrubbed
    monkeypatch.setenv("RJ2_SHELL", "shell")
    rc, said, fx = line.rejoin(sid)
    env, c = fx.procs[0].env, line.desk.chains[-1]
    assert (env[PROFILE], env["RJ2_NAME"], env["RJ2_SHELL"], env[CHAIN]) == ("mine", "v", "shell", "c1")
    assert "CLAUDE_CODE_SESSION_ID" not in env
    assert (c.g["settle"], c.g["cap"]) == (77, 3)
    assert [r["profile"] for r in _lines("rejoin") + _lines("stop")[-1:]] == ["mine", "mine"]
    assert "agentik session run --profile mine --chain c1 --cap 3 --" in said   # ux3 R3
    assert doc("guards.json")["settle"] == 77


def test_a4_no_saved_profile_is_unset(line, monkeypatch):
    sid = line.lost()
    monkeypatch.setenv(PROFILE, "frontier")
    fx = line.rejoin(sid)[2]
    assert PROFILE not in fx.procs[0].env and _lines("rejoin")[0]["profile"] is None
    assert doc("start.json")["profile"] is None


def test_a4_the_rejoin_line_is_before_the_spawn(line):
    sid = line.lost()
    stop = _lines("stop")[-1]
    rc, said, fx = line.rejoin(sid)
    assert fx.events == [("spawn", 1)]
    (r,) = _lines("rejoin")
    assert {k: r[k] for k in ("chain", "session", "stop", "stop_at", "repo")} == {
        "chain": "c1", "session": sid, "stop": "hangup", "stop_at": stop["at"], "repo": "work"}
    assert r["launched"] == doc("start.json")["launched"] == doc("sitting.json")["launched"] == \
        _lines("stop")[-1]["launched"] == T0 + 3600
    _, out, _ = _cli("report", "--chains")
    assert any("rejoin" in l and "after hangup" in l for l in out.splitlines())


def test_a4_no_spawn_where_the_line_is_not_written(line):
    sid = line.lost()
    (sdir(sid) / hooks.CALLS).mkdir()
    (sdir(sid) / hooks.CALLS / "t1").write_text("{}")
    was = {n: (home() / n).read_bytes() for n in ("start.json", "launcher.json", "sitting.json")}
    fx = line.plans([end(1)], at=T0 + 3600)
    real = fx.append

    def full(state, entry):
        if entry["kind"] == "rejoin":
            raise OSError("disk full")
        return real(state, entry)
    fx.append = full
    refused(line.rejoin(sid, fx=fx), "the rejoin line was not written (disk full); nothing starts")
    assert was == {n: (home() / n).read_bytes() for n in was} and len(_lines("stop")) == 1
    assert (sdir(sid) / hooks.CALLS / "t1").exists()
    assert line.rejoin(sid)[0] == 0                         # and it can still be rejoined


def test_a4_the_sitting_is_the_same_and_keeps_the_one_it_follows(line):
    c = line.desk.charter
    sid = line.lost(plan=[respawn_seq(c) + [end(7200)], [hup(line.desk), end(9)]], flags=["--floor", "0"])
    prev = doc("sitting.json")["from"]
    assert prev not in (None, sid)
    for f, n in ((home() / "state.json", "state"), (home() / "fill.json", "fill"), (home() / "cap.json", "cap")):
        f.write_text(json.dumps({"from_session": prev, "session": prev, "x": n}))
    was = {f: (home() / f).read_bytes() for f in ("state.json", "fill.json", "cap.json")}
    assert line.rejoin(sid)[0] == 0
    d = doc("sitting.json")
    assert (d["session"], d["from"], d["at"]) == (sid, prev, T0 + 3600)
    assert was == {f: (home() / f).read_bytes() for f in was}                    # nothing handed


def test_a4_a_rejoin_that_dies_at_its_first_word_can_be_made_again(line):
    """Review 1, F3: sitting.json is written beside start.json, before anything is said."""
    sid = line.lost()
    fx = line.plans([end(5)], at=T0 + 3600)

    def say(l):
        raise OSError(5, "Input/output error")
    fx.say = say
    with pytest.raises(OSError):
        line.rejoin(sid, fx=fx)
    assert fx.procs == []
    assert doc("sitting.json")["launched"] == doc("start.json")["launched"] == T0 + 3600
    (home() / "launcher.json").write_text(json.dumps(DEAD))
    assert line.rejoin(sid, at=T0 + 4000)[0] == 0


def test_a4_a_rejoin_whose_sitting_json_is_not_written_can_be_made_again(line, monkeypatch):
    sid = line.lost()
    was = (home() / "start.json").read_bytes()
    real = gate.write_sitting

    def full(*a, **kw):
        raise OSError("disk full")
    monkeypatch.setattr(gate, "write_sitting", full)
    rc, said, fx = line.rejoin(sid)
    assert rc == 0 and len(fx.procs) == 1 and said.count("sitting.json was not written") == 1
    assert (home() / "start.json").read_bytes() == was
    monkeypatch.setattr(gate, "write_sitting", real)
    (home() / "launcher.json").write_text(json.dumps(DEAD))
    assert line.rejoin(sid, at=T0 + 8000)[0] == 0


def test_a4_calls_and_dead_jobs_are_cleared(line):
    sid = line.lost()
    for d, n, rec in ((hooks.CALLS, "t1", {"at": T0}), (hooks.CALLS, "t2", "broken"),
                      (hooks.JOBS, "t3", {"at": T0, "task": "bdead"}), (hooks.JOBS, "t4", {"at": T0, "task": None}),
                      (hooks.JOBS, "t5", {"at": T0, "task": "blive"}), (hooks.JOBS, "t6", "broken")):
        (sdir(sid) / d).mkdir(exist_ok=True)
        (sdir(sid) / d / n).write_text(rec if rec == "broken" else json.dumps(rec))
    seen = []
    plan = [(1, lambda f, p: seen.extend(sorted(x.name for d in (hooks.CALLS, hooks.JOBS)
                                                for x in (sdir(sid) / d).iterdir()))), end(30)]
    assert line.rejoin(sid, plans=[plan], ps=[(9, 1, "tail -f tasks/blive.output")])[0] == 0
    assert seen == ["t5"]


def test_a4_a_charter_closed_before_restarts_fresh_after_the_floor(line):
    """Held by the floor when the window shut; the floor counts from the rejoin (item 9) and
    the charter's time from the sitting's own first start."""
    sid = line.lost(flags=["--floor", "600"])
    closed(sid, line.desk, T0 + 5)
    fx = line.plans([end(9000)], [end(1)], at=T0 + 3600)
    rc, said, fx = line.rejoin(sid, fx=fx)
    old, new = fx.procs
    assert old.argv[1:3] == ["--resume", sid] and [s for _, s in old.signals] == [signal.SIGTERM]
    assert 600 <= old.signals[0][0] - (T0 + 3600) < 660
    assert new.argv[1] == "--session-id" and new.argv[2] != sid
    assert new.argv[3:] == ["--model", "opus[1m]", "--effort", "high", "first words"]
    (r,) = _lines("restart")
    assert (r["from_session"], r["to_session"], r["seq"]) == (sid, new.sid, 1)
    assert 600 <= r["sitting_seconds"] < 660
    assert doc("sitting.json")["from"] == sid and "restart(s)" in said
    assert len(_lines("rejoin")) == 1


def test_a4_start_s_restart_sends_its_restart_arguments(line):
    sid = line.lost(verb=lambda: _start("orchestrator-opus", "--max-turns", "5", "--", "do the first thing"))
    name = line.desk.chains[-1].name
    saved = doc("start.json", name)
    closed(sid, line.desk, T0 + 5)
    fx = line.plans([end(9000)], [end(1)], at=T0 + 3600)
    rc, said, fx = line.rejoin(sid, fx=fx)
    old, new = fx.procs
    assert "do the first thing" not in old.argv and old.argv[-2:] == ["--max-turns", "5"]
    assert "--append-system-prompt" not in saved["args"] or "--append-system-prompt" in old.argv
    assert new.argv[3:] == saved["args_again"] and PROMPT in new.argv
    assert all(new.env[k] == old.env[k] == v for k, v in saved["names"].items())
    after = doc("start.json", name)
    assert {**after, "launched": 0} == {**saved, "launched": 0} and after["launched"] == T0 + 3600


def test_a4_the_count_goes_on_from_the_newest_restart_line(line):
    c = line.desk.charter
    sid = line.lost(plan=[respawn_seq(c) + [end(7200)], respawn_seq(c) + [end(7200)], [hup(line.desk), end(9)]],
                    flags=["--floor", "0"])
    assert [r["seq"] for r in _lines("restart")] == [1, 2]
    fx = line.plans(respawn_seq(c) + [end(7200)], [end(1)], at=T0 + 30000)
    rc, said, fx = line.rejoin(sid, fx=fx)
    assert [r["seq"] for r in _lines("restart")] == [1, 2, 3] and _lines("stop")[-1]["restarts"] == 3
    # a fresh launch's first sitting: the older launch's newest line is no count of its own
    sid = line.lost(flags=["--floor", "0"])
    line.rejoin(sid)
    assert _lines("stop")[-1]["restarts"] == 0


@pytest.mark.parametrize("rc_child,marked", [(1, False), (1, True), (0, False)])
def test_a4_a_resume_that_ends_at_once_is_said_and_not_made_again(line, rc_child, marked):
    sid = line.lost(flags=["--floor", "600"])
    if marked:
        closed(sid, line.desk, T0 + 5)
    rc, said, fx = line.rejoin(sid, plans=[[end(1, rc_child)]])
    assert rc == rc_child and len(fx.procs) == 1
    assert f"the resume ended after 2 s, exit {rc_child}" in said and "not made again" in said
    assert "the chain stopped (" + ("crash" if marked else "no-marker") in said
    assert "agentik session run --chain c1 --floor 600 -- --model" in said
    assert len(_lines("rejoin")) == 1


def test_a4_a_resume_that_does_not_start(line):
    sid = line.lost()
    fx = line.plans([end(1)], at=T0 + 3600)

    def none(argv, env):
        raise OSError("no such file")
    fx.spawn = none
    rc, said, fx = line.rejoin(sid, fx=fx)
    assert rc == 1 and "claude did not start" in said and _lines("stop")[-1]["reason"] == "spawn"
    (home() / "launcher.json").write_text(json.dumps(DEAD))
    assert line.rejoin(sid)[0] == 0


def test_a4_a_hangup_in_the_rejoined_window_can_be_rejoined_again(line):
    sid = line.lost()
    rc, said, fx = line.rejoin(sid, plans=[[(1, hup(line.desk)[1]), end(3)]])
    assert "ended after" not in said and _lines("stop")[-1]["reason"] == "hangup"
    (home() / "launcher.json").write_text(json.dumps(DEAD))
    rc, said, fx = line.rejoin(at=T0 + 4000)
    assert rc == 0 and fx.procs[0].argv[1:3] == ["--resume", sid] and len(_lines("rejoin")) == 2


def test_a4_a_rejoin_killed_outright_has_no_stop_line(line):
    """The stop of the launch before it is the same sitting's, and not its own."""
    sid = line.lost()
    line.rejoin(sid)
    (home() / "launcher.json").write_text(json.dumps(DEAD))
    rows = ledger.path(_state()).read_text().splitlines()
    assert json.loads(rows[-1])["kind"] == "stop"
    ledger.path(_state()).write_text("".join(l + "\n" for l in rows[:-1]))
    rc, said, fx = line.rejoin()
    assert rc == 2 and f"c1: no stop line: agentik session run --rejoin {sid}" in said
    assert "(no stop line)" in line.rejoin(sid)[1]


def test_a4_the_saved_start_is_kept_but_for_its_launch(line):
    sid = line.lost(flags=["--cap", "3", "--floor", "0"])
    edit("start.json", names={"RJ2_NAME": "v"})
    was = doc("start.json")
    line.rejoin(sid)
    assert doc("start.json") == {**was, "launched": T0 + 3600} and was["launched"] < T0 + 60


def test_a4_a_stop_file_of_the_old_launch_is_ignored(line):
    sid = line.lost()
    (home() / "STOP").write_text("")
    os.utime(home() / "STOP", (T0 + 100, T0 + 100))
    fx = line.plans(respawn_seq(line.desk.charter) + [end(7200)], [end(1)], at=T0 + 3600)
    edit("start.json", flags={"floor": 0})
    rc, said, fx = line.rejoin(sid, fx=fx)
    assert len(fx.procs) == 2, said


# ---- A5: what it says, and the two clocks ----------------------------------------------------

def test_a5_the_line_before_the_start(line):
    sid = line.lost()
    stop_at(sid, "c1", T0 + 3600 - 4000)
    rc, said, fx = line.rejoin(sid)
    assert fx.said[0] == (f"c1: rejoining the sitting {sid} (stopped by hangup 1 h 6 min ago); "
                          "the context the resume reads: 229,111 tokens")
    (sdir(sid) / meter.METER).unlink()
    (home() / "launcher.json").write_text(json.dumps(DEAD))
    assert line.rejoin(sid)[2].said[0].endswith("the context the resume reads: not known")


def test_a5_the_start_line_at_a_stop_is_the_saved_one(line):
    sid = line.lost()
    said = line.rejoin(sid)[1]
    assert said.splitlines()[-1] == ("agentik session run --chain c1 -- --model 'opus[1m]' --effort "
                                     "high 'first words'")


def test_a5_both_clocks_at_the_stop(line):
    sid = line.lost()
    line.rejoin(sid, plans=[[end(120)]])
    assert 118 <= _lines("stop")[-1]["sitting_seconds"] <= 122                   # from the rejoin
    c = line.desk.chains[-1]
    assert c._first_start == {sid: T0}                                           # the meter's


# ---- A6: the hook and the verb ---------------------------------------------------------------

@pytest.mark.parametrize("flags,expected", [([], True), (["--floor", "0"], False),
                                            (["--floor", "0", "--cap", "0"], True)])
def test_a6_the_hook_s_line_and_the_verb_agree(line, flags, expected):
    sid = line.lost(flags=flags)
    closed(sid, line.desk, T0 + 50)
    assert chain.rejoinable(_state(), "c1", sid, dict(os.environ)) is expected
    if expected:
        assert line.rejoin(sid, plans=[[end(1)]])[2].procs
    else:
        refused(line.rejoin(sid), "had closed")


def test_a6_a_fault_is_the_other_words(line, monkeypatch):
    sid = line.lost(flags=["--floor", "0"])
    closed(sid, line.desk, T0 + 50)
    monkeypatch.setattr(resolver, "resolve", lambda *a, **kw: 1 / 0)
    assert chain.rejoinable(_state(), "c1", sid, dict(os.environ)) is False

    def broken(*a, **kw):
        raise resolver.ResolveError("no such profile")
    monkeypatch.setattr(resolver, "resolve", broken)
    refused(line.rejoin(sid), "no such profile")
