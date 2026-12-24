"""Packet r1-m4-check-seam, M4-R1 and M4-R3: `land.land` and `train.train` reach the check only
through a `checks` object, session's `land.SessionChecks` by default. Its six methods pass
their arguments through unchanged, `place` (row s2aa-gate-checkout) to the checkout's maker where the key is on, and
`run` and `scan_env` to the check and the scans' environment in the checkout it gave; a recording `checks` sees, in a made-up
repo in a temp folder (its own HOME, state root and git identity, a temp gate folder), the
calls and arguments the functions saw at session main, in the same order, and no `kept` call
where there is no gate folder. Run in process, so each module global a landing rebinds is
put back after the test."""

import os
import signal

import pytest

from agentik_runner import land as runner_land, train as runner_train
from claude_session import land, train
from test_land4_ready import BRANCH, Crate
from test_sq2a_train import Train, plain_cars

GID = "20261210-000000-9"
LAND_GLOBALS = ("REACHED", "STANDS", "LEFT", "UNSCANNED", "READIED", "PLUGIN", "KEPT")
TRAIN_GLOBALS = ("STEP", "CAR", "MOVED", "FIRST", "TRIED", "CLEANING", "REPO", "CARS")


class Recording:
    """A `checks` that records each call and answers as it is told."""

    def __init__(self, kept=(None, "no record"), code=0, links=()):
        self.calls, self._kept, self._code, self._links = [], kept, code, list(links)

    def links(self, tree=None):
        self.calls.append(("links",) + (() if tree is None else (tree,)))
        return list(self._links)

    def kept(self, *args):
        self.calls.append(("kept",) + args)
        return self._kept

    def run(self, *args):
        self.calls.append(("run",) + args)
        return self._code, None

    def dry(self, *args):
        self.calls.append(("dry",) + args)
        return "check: recorded"

    def place(self, *args):
        self.calls.append(("place",) + args)
        return None

    def scan_env(self, *args):
        self.calls.append(("scan_env",) + args)
        return None


@pytest.fixture
def held(monkeypatch):
    """The landing's and the train's module globals, put back after the test."""
    for name in LAND_GLOBALS:
        monkeypatch.setattr(runner_land, name, getattr(runner_land, name))
    for name in TRAIN_GLOBALS:
        monkeypatch.setattr(runner_train, name, getattr(runner_train, name))
    return monkeypatch


def take_env(monkeypatch, env):
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE") + land.MAKE_VARS:
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        if os.environ.get(name) != value:
            monkeypatch.setenv(name, value)


# 1. SessionChecks passes each call through unchanged.

def test_session_checks_pass_arguments_through(monkeypatch):
    seen = []

    def rec(name, answer):
        def fn(*args, **kwargs):
            seen.append((name, args, kwargs))
            return answer
        return fn

    monkeypatch.setattr(land, "check_config", rec("check_config", ("d", ["L1", "L2"], 7)))
    monkeypatch.setattr(land, "kept_check", rec("kept_check", ("k", "")))
    monkeypatch.setattr(land, "run_check", rec("run_check", (0, 12)))
    monkeypatch.setattr(land, "dry_check", rec("dry_check", "check: x"))
    monkeypatch.setattr(land, "check_in", rec("check_in", (0, 13)))
    c = land.SessionChecks()
    assert c.links() == ["L1", "L2"]
    assert c.kept("r", "p", "t", "b", "g", "h", "o") == ("k", "")
    assert c.run("t", "r", "id", "log") == (0, 12)
    assert c.run("t") == (0, 12)
    assert c.run("/t", "r", "id", "log", "made") == (0, 13)
    assert c.dry("r", "p", "t", "b", "g", "h", True, False) == "check: x"
    assert seen == [("check_config", (), {}),
                    ("kept_check", ("r", "p", "t", "b", "g", "h", "o"), {}),
                    ("run_check", ("t", "r", "id", "log"), {}),
                    ("run_check", ("t", None, None, None), {}),
                    ("check_in", ("made", "/t", "r", "id", "log"), {}),
                    ("dry_check", ("r", "p", "t", "b", "g", "h", True, False), {})]


def test_session_checks_pass_place_through(monkeypatch):
    """`place` asks the key at the main it is given; on, its arguments reach `checkout.make`."""
    from agentik_runner import checkout
    seen, on = [], [False]
    monkeypatch.setattr(land, "commit_form", lambda *args: seen.append(args) or on[0])
    monkeypatch.setattr(land, "check_config", lambda tree=None: ("d", ["of " + tree], 7))

    def make(*args, links, note):
        seen.append(args + (links("the checkout"), note))
        return "placed"

    monkeypatch.setattr(checkout, "make", make)
    assert land.SessionChecks().place("p", "s", "m", "r", "id", "log") is None
    on[0] = True
    assert land.SessionChecks().place("p", "s", "m", "r", "id", "log") == "placed"
    assert seen == [("p", "m"), ("p", "m"),
                    ("p", "s", "m", "r", "id", ["of the checkout"], land.note)]


def test_session_checks_place_where_the_key_is_refused(monkeypatch, capfd):
    """P3-4: one line that says why, and the checkout; a checkout that cannot be made raises."""
    from agentik_runner import checkout

    def refused(*args):
        raise checkout.CheckoutError(2, "the key is no key")

    monkeypatch.setattr(land, "commit_form", refused)
    monkeypatch.setattr(land, "_make_checkout", lambda *args: args)
    assert land.SessionChecks().place("p", "s", "m", "r", "id", "log") == ("p", "s", "m", "r", "id")
    line, = capfd.readouterr().err.splitlines()
    assert line.startswith("land-step: checkout: ") and "the key is no key" in line
    monkeypatch.setattr(land, "_make_checkout", refused)
    with pytest.raises(checkout.CheckoutError):
        land.SessionChecks().place("p", "s", "m", "r", "id", "log")


def test_session_checks_scan_env_is_the_checkouts(monkeypatch):
    class Made:
        def environment(self, env, barrier, drop=(), scan=False):
            return env, barrier, drop, scan

    monkeypatch.setattr(land, "barrier_pairs", lambda env: "the barrier")
    env, barrier, drop, scan = land.SessionChecks().scan_env(Made())
    assert env["PATH"] == os.environ["PATH"]
    assert (barrier, drop, scan) == ("the barrier", (), True)


def test_the_seam_has_six_methods():
    six = ["dry", "kept", "links", "place", "run", "scan_env"]
    for seam in (runner_land.PlainChecks, land.SessionChecks, Recording):
        assert sorted(n for n in vars(seam) if not n.startswith("_")) == six


def test_the_default_is_session_checks(monkeypatch):
    made = []

    class Spy(land.SessionChecks):
        def __init__(self):
            made.append(self)

    monkeypatch.setattr(land, "SessionChecks", Spy)
    monkeypatch.setattr(runner_land, "worktrees", lambda repo: (_ for _ in ()).throw(land.Red("repo")))
    with pytest.raises(land.Red):
        land.land("/nowhere", "b", "s", "/nowhere/msg")
    monkeypatch.setattr(runner_train, "reads", lambda repo, cars: (_ for _ in ()).throw(land.Red("x")))
    with pytest.raises(land.Red):
        train.train("/nowhere", [], "crate")
    monkeypatch.setattr(runner_land, "run", lambda *a, **k: 1)
    with pytest.raises(land.Red):
        train.scratch_add("/nowhere", "/nowhere/s", "m0", [])
    assert len(made) == 3
    # M6-R11 (M5-N4): session's two mains, given checks=None, hand the core's a SessionChecks
    seen = []
    monkeypatch.setattr(runner_land, "main", lambda *a, checks: seen.append(checks))
    monkeypatch.setattr(runner_train, "main", lambda *a, checks: seen.append(checks))
    land.main(["/nowhere", "b", "s", "/nowhere/msg"], checks=None)
    train.main(["/nowhere", "crate"], checks=None)
    assert len(made) == 5 and seen == made[3:]


# 2. land.land: the calls today's functions see.

def landing(tmp_path, held, stamp=False):
    t = Crate(tmp_path, stamp=stamp)
    take_env(held, t.env)
    sha = t.work({"f1": "one\n"})
    return t, sha, os.path.realpath(str(t.tree)), str(tmp_path / "gates"), str(tmp_path / "log")


@pytest.fixture(params=["seam", "functions"])
def road(request, held):
    """`seam` passes the recording `checks`; `functions` passes none and puts the recording's
    methods in place of the four functions themselves, the road session main took, so one
    expected list holds for both: the seam's calls are today's."""
    def bind(rec):
        if request.param == "seam":
            return {"checks": rec}
        held.setattr(land, "check_config", lambda tree=None: ("drop", rec.links(tree), 0))
        held.setattr(land, "kept_check", rec.kept)
        held.setattr(land, "run_check", rec.run)
        held.setattr(land, "dry_check", rec.dry)
        held.setattr(land.SessionChecks, "place", lambda self, *args: rec.place(*args))
        return {}
    return bind


def check_notes(err):
    return [ln for ln in err.splitlines() if ln.startswith("land-step: check:")]


def test_land_dry_run_no_stamp(tmp_path, held, road, capfd):
    t, sha, tree, root, log = landing(tmp_path, held)
    rec = Recording()
    assert land.land(str(t.repo), BRANCH, sha, str(t.msg), log, True, root, GID, False,
                     **road(rec)) is True
    assert rec.calls == [("dry", root, str(t.repo), tree, BRANCH, sha, sha, False, False)]
    assert capfd.readouterr().out.splitlines()[-1] == "check: recorded"


def test_land_dry_run_stamp(tmp_path, held, road, capfd):
    t, sha, tree, root, log = landing(tmp_path, held, stamp=True)
    rec = Recording()
    assert land.land(str(t.repo), BRANCH, sha, str(t.msg), log, True, root, GID, True,
                     **road(rec)) is True
    assert rec.calls == [("dry", root, str(t.repo), tree, BRANCH, sha, sha, True, True)]
    assert capfd.readouterr().out.splitlines()[-1] == "check: recorded"


def test_land_kept_check_runs_none(tmp_path, held, road, capfd):
    t, sha, tree, root, log = landing(tmp_path, held)
    ours = t.main()
    rec = Recording(kept=("20261210-000000-8", ""))
    land.land(str(t.repo), BRANCH, sha, str(t.msg), log, False, root, GID, False, **road(rec))
    assert rec.calls == [("place", str(t.repo), sha, ours, root, GID, log),
                         ("kept", root, str(t.repo), tree, BRANCH, sha, sha, ours)]
    assert runner_land.KEPT == "20261210-000000-8"
    assert check_notes(capfd.readouterr().err) == [
        "land-step: check: kept 20261210-000000-8, make check exit 0 on this tree in %s with "
        "main at %s" % (tree, ours)]
    assert t.git(t.repo, "rev-parse", "main^2") == sha


def test_land_own_check_after_no_kept(tmp_path, held, road, capfd):
    t, sha, tree, root, log = landing(tmp_path, held)
    ours = t.main()
    rec = Recording()
    land.land(str(t.repo), BRANCH, sha, str(t.msg), log, False, root, GID, False, **road(rec))
    assert rec.calls == [("place", str(t.repo), sha, ours, root, GID, log),
                         ("kept", root, str(t.repo), tree, BRANCH, sha, sha, ours),
                         ("run", tree, root, GID, log)]
    assert check_notes(capfd.readouterr().err) == ["land-step: check: runs its own (no record)"]


def test_land_no_gate_folder_takes_no_kept(tmp_path, held, road, capfd):
    t, sha, tree, root, log = landing(tmp_path, held)
    ours = t.main()
    rec = Recording(kept=("20261210-000000-8", ""))
    land.land(str(t.repo), BRANCH, sha, str(t.msg), log, False, None, GID, False, **road(rec))
    assert rec.calls == [("place", str(t.repo), sha, ours, None, GID, log),
                         ("run", tree, None, GID, log)]
    assert check_notes(capfd.readouterr().err) == []


def test_land_fresh_takes_no_kept(tmp_path, held, road, capfd):
    t, sha, tree, root, log = landing(tmp_path, held)
    ours = t.main()
    rec = Recording(kept=("20261210-000000-8", ""))
    land.land(str(t.repo), BRANCH, sha, str(t.msg), log, False, root, GID, True, **road(rec))
    assert rec.calls == [("place", str(t.repo), sha, ours, root, GID, log),
                         ("run", tree, root, GID, log)]
    assert check_notes(capfd.readouterr().err) == ["land-step: check: runs its own (--fresh)"]


def test_land_red_own_check_stops_before_the_merge(tmp_path, held, road):
    t, sha, tree, root, log = landing(tmp_path, held)
    m0 = t.main()
    rec = Recording(code=2)
    with pytest.raises(land.Red) as red:
        land.land(str(t.repo), BRANCH, sha, str(t.msg), log, False, root, GID, False,
                  **road(rec))
    assert (red.value.step, red.value.code, red.value.unrun) == ("check", 2, "")
    assert [c[0] for c in rec.calls] == ["place", "kept", "run"] and t.main() == m0


def test_land_main_passes_its_checks_down(tmp_path, held):
    t, sha, tree, root, log = landing(tmp_path, held)
    seen = []
    held.setattr(signal, "signal", lambda *a: None)
    held.setattr(runner_land, "land", lambda *a, **k: seen.append((a, k)) or True)
    rec = Recording()
    assert land.main([str(t.repo), BRANCH, sha, str(t.msg)], log, True, root, GID, False,
                     checks=rec) == 0
    assert seen == [((os.path.realpath(str(t.repo)), BRANCH, sha, str(t.msg), log, True, root,
                      GID, False), {"checks": rec})]


# 3. train.scratch_add and train.train: the links, then one run.

def test_train_links_then_one_run(tmp_path, held, road, capfd):
    t = Train(tmp_path, stamp=False)
    take_env(held, t.env)
    plain_cars(t)
    (t.repo / "venv-like").mkdir()
    (t.repo / ".git" / "info" / "exclude").write_text("venv-like\n")
    root, log = str(tmp_path / "gates"), str(tmp_path / "log")
    cars = [train.Car(b, t.shas[b], str(t.msgs[b])) for b in ("b1", "b2")]
    rec = Recording(links=["venv-like", "absent"])
    seen = []
    real_add = runner_train.scratch_add

    def add(repo, path, m0, linked, checks=None):
        real_add(repo, path, m0, linked, **({} if checks is None else {"checks": checks}))
        seen.append((sorted(os.listdir(path)), list(linked)))

    held.setattr(runner_train, "scratch_add", add)
    assert train.train(str(t.repo), cars, "crate", log, root, t.gid, **road(rec)) == 0
    scratch = os.path.join(str(t.repo), ".claude", "worktrees", "train-" + t.gid)
    assert rec.calls == [("links", str(t.repo)),
                         ("place", str(t.repo), t.main(), t.m0, root, t.gid, log),
                         ("run", scratch, root, t.gid, log)]
    assert "venv-like" in seen[0][0] and seen[0][1] == ["venv-like"]
    assert not os.path.lexists(scratch)
    out = capfd.readouterr().out
    assert out.splitlines()[-1] == "train crate: ok %s, 2 cars, check %s" % (t.main(), t.gid)


def test_train_red_check_moves_nothing(tmp_path, held, road, capfd):
    t = Train(tmp_path, stamp=False)
    take_env(held, t.env)
    plain_cars(t)
    m0 = t.main()
    cars = [train.Car(b, t.shas[b], str(t.msgs[b])) for b in ("b1", "b2")]
    rec = Recording(code=2)
    with pytest.raises(land.Red) as red:
        train.train(str(t.repo), cars, "crate", None, None, t.gid, **road(rec))
    assert (red.value.step, red.value.code) == ("check", 2)
    assert [c[0] for c in rec.calls] == ["links", "place", "run"] and t.main() == m0
    assert "train-step: check: runs its own (a train)" in capfd.readouterr().err


def test_train_main_passes_its_checks_down(tmp_path, held):
    t = Train(tmp_path, stamp=False)
    take_env(held, t.env)
    plain_cars(t)
    seen = []
    held.setattr(signal, "signal", lambda *a: None)
    held.setattr(runner_train, "train", lambda *a, **k: seen.append((a, k)) or 0)
    rec = Recording()
    assert train.main(t.words(), None, "root", t.gid, checks=rec) == 0
    assert len(seen) == 1 and seen[0][1] == {"checks": rec}
    assert seen[0][0][0] == os.path.realpath(str(t.repo)) and seen[0][0][3:] == (
        None, "root", t.gid)


# 4. M4-R2: land.main drops land.DROPPED, the eight names its inline tuple held.

def test_land_main_drops_the_eight_names(tmp_path, held):
    t, sha, tree, root, log = landing(tmp_path, held)
    eight = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
             "MAKEFLAGS", "MFLAGS", "GNUMAKEFLAGS", "MAKEFILES", "MAKELEVEL")
    assert land.DROPPED == eight
    left = []
    held.setattr(signal, "signal", lambda *a: None)
    held.setattr(runner_land, "resolve_repo", lambda arg: arg)
    held.setattr(runner_land, "land", lambda *a, **k: left.extend(n for n in eight
                                                            if n in os.environ) or True)
    for name in eight:
        held.setenv(name, "x")
    assert land.main([str(t.repo), BRANCH, sha, str(t.msg)], log, True, root, GID, False) == 0
    assert left == []
