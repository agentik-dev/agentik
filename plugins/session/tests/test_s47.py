"""Packet S47: one running per key under a load ceiling. Every effect is faked through Fx
(the clock, spawn, the group kill, the load, the core count); git alone is real, in a
temporary directory, and one end-to-end pair runs real `sh` children under a temporary
state root."""
import json
import os
import signal
import subprocess
import time

import pytest

from _timing import scaled
from claude_session import gate, resolver
from test_gate import ENV, T0, World, job_line


class W(World):
    """World with more than one repo, and a load and a core count that a test sets."""

    def __init__(self, tmp_path):
        super().__init__(tmp_path)
        self.tmp = tmp_path
        self.load = 2.0
        self.cores = 16
        self.peak = 0
        self.hooks.append(self._peek)

    def fx(self, **over):
        over.setdefault("load", lambda: self.load)
        over.setdefault("cores", lambda: self.cores)
        return super().fx(**over)

    def _peek(self, world):
        r = gate.runner_info(self.root)
        if r and isinstance(r.get("running"), list):
            self.peak = max(self.peak, len(r["running"]))

    def dir(self, name):
        d = self.tmp / name
        d.mkdir(exist_ok=True)
        return str(d)

    def put_in(self, name, first, locks=(), wall=5400, caller=None, label=""):
        return gate.enqueue(self.root, self.dir(name), [first, "x"], ENV, list(locks), wall,
                            label, caller, self.t)

    def user(self, text):
        p = self.home / ".claude" / "agentik" / "profiles.yaml"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def order(self):
        return [s[0][0] for s in self.spawned]


@pytest.fixture
def w(tmp_path):
    return W(tmp_path)


def _git(*argv, cwd):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t",
                    "-c", "commit.gpgsign=false", *argv], cwd=cwd, env=env, check=True,
                   capture_output=True)


def _ident(path):
    st = os.stat(path)
    return f"{st.st_dev}:{st.st_ino}"


def _repo_and_worktree(tmp_path):
    repo, tree = tmp_path / "main", tmp_path / "tree"
    repo.mkdir()
    _git("init", "-q", cwd=repo)
    _git("config", "maintenance.auto", "false", cwd=repo)  # no background repack while cloned
    _git("config", "gc.auto", "0", cwd=repo)
    _git("commit", "-q", "--allow-empty", "-m", "x", cwd=repo)
    _git("worktree", "add", "-q", "-b", "side", str(tree), cwd=repo)
    return repo, tree


def _dead_runner(w, running, **more):
    g = w.root / "gate"
    g.mkdir(parents=True, exist_ok=True)
    (g / "runner.json").write_text(json.dumps({"pid": 99999999, "since": T0,
                                               "running": running, **more}))


def _live_runner(w, running, at=T0 - 1000):
    g = w.root / "gate"
    g.mkdir(parents=True, exist_ok=True)
    (g / "runner.json").write_text(json.dumps({"pid": os.getpid(), "since": T0,
                                               "running": running}))
    os.utime(g / "runner.json", (at, at))


# ---- ruling 1: the key ---------------------------------------------------------

def test_s47_a_worktree_shares_its_repos_key(w, tmp_path):
    repo, tree = _repo_and_worktree(tmp_path)
    sub = repo / "deep"
    sub.mkdir()
    want = _ident(repo / ".git")
    assert gate.repo_key(str(repo)) == want
    assert gate.repo_key(str(tree)) == want
    assert gate.repo_key(str(sub)) == want
    w.plan = {"a": (100, 0), "b": (5, 0)}
    a = gate.enqueue(w.root, str(repo), ["a"], ENV, [], 5400, "", None, w.t)
    b = gate.enqueue(w.root, str(tree), ["b"], ENV, [], 5400, "", None, w.t)
    assert a["key"] == b["key"] == want
    assert gate.serve(w.root, w.fx()) == 0
    assert w.result(b["id"])["started"] >= w.result(a["id"])["ended"]
    assert w.peak == 1


def test_s47_the_key_ignores_a_git_dir_in_the_environment(tmp_path, monkeypatch):
    repo, _ = _repo_and_worktree(tmp_path)
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "elsewhere"))
    assert gate.repo_key(str(repo)) == _ident(repo / ".git")


def test_s47_no_git_tree_keys_on_the_repo(w, tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    assert gate.repo_key(str(plain)) == _ident(plain)


@pytest.mark.parametrize("how", [OSError("no git"), subprocess.TimeoutExpired("git", 5),
                                 ValueError("bad"), "rc", "empty"])
def test_s47_git_failing_keys_on_the_repo_and_never_raises(tmp_path, monkeypatch, how):
    def run(*a, **kw):
        if isinstance(how, BaseException):
            raise how
        return subprocess.CompletedProcess(a, 128 if how == "rc" else 0, stdout="\n", stderr="")
    monkeypatch.setattr(gate.subprocess, "run", run)
    assert gate.repo_key(str(tmp_path)) == _ident(tmp_path)


def test_s47_an_entry_with_no_key_reads_its_repo(w):
    a = w.put_in("r", "a")
    q = w.root / "gate" / "queue" / f"{a['id']}.json"
    old = {k: v for k, v in a.items() if k not in ("key", "key_name")}
    q.write_text(json.dumps(old))
    e = gate.entries(w.root)[0]
    assert "key" not in e and gate.entry_key(e) == _ident(w.dir("r"))
    assert gate.entry_key({"key": "", "repo": "/r/x"}) == os.path.realpath("/r/x")
    assert gate.entry_key({"key": 7, "repo": "/r/x"}) == os.path.realpath("/r/x")
    assert isinstance(gate.entry_key({"id": "x"}), str)            # never raises
    assert isinstance(gate.entry_key({"repo": "a\0b"}), str)
    b = w.put_in("r", "b")
    w.plan = {"a": (30, 0), "b": (1, 0)}
    gate.serve(w.root, w.fx())
    assert w.result(b["id"])["started"] >= w.result(a["id"])["ended"] and w.peak == 1


# ---- rulings 1 to 3: the choice ------------------------------------------------

def test_s47_two_repos_run_together(w):
    w.plan = {"a": (120, 0), "b": (120, 0)}
    a, b = w.put_in("one", "a"), w.put_in("two", "b")
    assert gate.serve(w.root, w.fx()) == 0
    ra, rb = w.result(a["id"]), w.result(b["id"])
    assert rb["started"] < ra["ended"] and w.peak == 2
    assert (ra["exit"], rb["exit"], ra["seconds"], rb["seconds"]) == (0, 0, 120, 120)
    assert gate.entries(w.root) == []


def test_s47_one_key_is_one_running(w):
    w.plan = {"a": (100, 0), "b": (100, 0)}
    a, b = w.put_in("one", "a"), w.put_in("one", "b")
    gate.serve(w.root, w.fx())
    assert w.result(b["id"])["started"] >= w.result(a["id"])["ended"] and w.peak == 1


def test_s47_one_key_stays_fifo_past_a_lock(w, tmp_path):
    lock = tmp_path / "held.lock"
    lock.mkdir()
    w.plan = {"h": (5, 0), "y": (5, 0), "z": (5, 0)}
    h, y = w.put_in("one", "h", locks=[str(lock)], wall=600), w.put_in("one", "y")
    z = w.put_in("two", "z")

    def free(world):
        if world.t >= T0 + 30 and lock.exists():
            lock.rmdir()
    w.hooks.append(free)
    gate.serve(w.root, w.fx())
    assert w.order() == ["z", "h", "y"]      # z's key is free; y never passes h
    assert w.result(z["id"])["started"] == T0
    assert w.result(h["id"])["started"] >= T0 + 30
    assert w.result(y["id"])["started"] >= w.result(h["id"])["ended"]


def test_s47_a_younger_unlocked_entry_of_another_key_may_pass(w, tmp_path):
    lock = tmp_path / "held.lock"
    lock.mkdir()
    w.plan = {"h": (1, 0), "z": (1, 0)}
    h, z = w.put_in("one", "h", locks=[str(lock)], wall=30), w.put_in("two", "z")
    gate.serve(w.root, w.fx())
    assert w.order() == ["z"]
    assert w.result(h["id"])["exit"] == 126 and w.result(z["id"])["exit"] == 0


def test_s47_a_shared_lock_is_exclusive_across_keys(w, tmp_path):
    lock = str(tmp_path / "tlc.lock")                 # never made: the running entry names it
    w.plan = {"a": (200, 0), "b": (10, 0), "c": (10, 0)}
    a, b = w.put_in("one", "a", locks=[lock]), w.put_in("two", "b", locks=[lock])
    c = w.put_in("three", "c")
    gate.serve(w.root, w.fx())
    ra, rb, rc = w.result(a["id"]), w.result(b["id"]), w.result(c["id"])
    assert rb["started"] >= ra["ended"]
    assert rc["started"] < ra["ended"]                # a free key ran beside it
    assert w.order() == ["a", "c", "b"]


def test_s47_a_lock_a_running_entry_names_is_not_a_held_lock(w, tmp_path):
    # The running command makes its lock; the entry behind it waits on that entry, whose own
    # wall bounds it, so its wall does not tick and it is never cut 126.
    lock = tmp_path / "tlc.lock"
    w.plan = {"a": (300, 0), "b": (1, 0)}
    a = w.put_in("one", "a", locks=[str(lock)])
    b = w.put_in("two", "b", locks=[str(lock)], wall=30)

    def tlc(world):
        if gate.result_path(world.root, a["id"]).exists():
            if lock.exists():
                lock.rmdir()
        elif not lock.exists() and world.spawned:
            lock.mkdir()
    w.hooks.append(tlc)
    gate.serve(w.root, w.fx())
    assert (w.result(a["id"])["exit"], w.result(b["id"])["exit"]) == (0, 0)
    assert w.result(b["id"])["started"] >= w.result(a["id"])["ended"]


def test_s47_an_entry_behind_its_key_does_not_tick_its_lock_wall(w, tmp_path):
    # As S38's: an entry that could not start anyway is not waiting on the lock.
    lock = tmp_path / "held.lock"
    w.plan = {"a": (300, 0), "b": (1, 0)}
    a, b = w.put_in("one", "a"), w.put_in("one", "b", locks=[str(lock)], wall=30)

    def held(world):
        if world.t < T0 + 200 and not lock.exists() and world.spawned:
            lock.mkdir()
        elif world.t >= T0 + 300 and lock.exists():
            lock.rmdir()
    w.hooks.append(held)
    gate.serve(w.root, w.fx())
    assert w.result(b["id"])["exit"] == 0
    assert w.result(b["id"])["started"] >= w.result(a["id"])["ended"]


def test_s47_a_held_lock_with_a_free_key_is_cut_past_its_wall_beside_a_runner(w, tmp_path):
    lock = tmp_path / "held.lock"
    lock.mkdir()
    w.plan = {"a": (300, 0)}
    a, b = w.put_in("one", "a"), w.put_in("two", "b", locks=[str(lock)], wall=30)
    gate.serve(w.root, w.fx())
    rb = w.result(b["id"])
    assert (rb["exit"], rb["cut"]) == (126, "lock wait cut") and rb["ended"] - T0 <= 32
    assert w.result(a["id"])["exit"] == 0


# ---- ruling 4: the ceiling -----------------------------------------------------

def test_s47_above_the_ceiling_is_held_to_its_bound(w):
    w.load = 12.0                                     # 0.75 x 16; "under" is strict
    w.plan = {"a": (100, 0), "b": (100, 0)}
    a, b = w.put_in("one", "a"), w.put_in("two", "b")
    gate.serve(w.root, w.fx())
    ra, rb = w.result(a["id"]), w.result(b["id"])     # hw6 R5: each held 20 min at most
    assert ra["started"] == T0 + gate.HOLD_MAX and ra["over"] == "load"
    # sq1 I1: beside a's grant of 4 the judged load is 8, so b starts at the settle, not over
    assert rb["started"] == ra["started"] + gate.START_SETTLE and "over" not in rb


def test_s47_a_first_start_is_held_by_the_load_and_a_failed_read_holds_nothing(w, tmp_path):
    w.load = 99.0                                     # hw6 R5: the guard binds a first start
    w.plan = {"a": (10, 0)}
    a = w.put_in("one", "a")
    gate.serve(w.root, w.fx())
    assert w.result(a["id"])["started"] == T0 + gate.HOLD_MAX
    (tmp_path / "again").mkdir()
    w2 = W(tmp_path / "again")

    def boom():
        raise OSError("no load")
    w2.plan = {"a": (10, 0)}
    a2 = w2.put_in("one", "a")
    gate.serve(w2.root, w2.fx(load=boom))
    r = w2.result(a2["id"])
    assert r["started"] == T0 and r["guard_unread"] == "load" and "over" not in r


def test_s47_settle_between_starts(w):
    w.plan = {"a": (500, 0), "b": (10, 0), "c": (10, 0)}
    a, b, c = w.put_in("one", "a"), w.put_in("two", "b"), w.put_in("three", "c")
    gate.serve(w.root, w.fx())
    ra, rb, rc = w.result(a["id"]), w.result(b["id"]), w.result(c["id"])
    assert rb["started"] - ra["started"] == 60
    assert rc["started"] - rb["started"] == 60        # b ended at 70: the last start counts


def test_s47_a_command_that_cannot_start_is_not_a_start(w):
    w.plan = {"a": (500, 0), "bad": OSError("no such program"), "c": (1, 0)}
    a, bad, c = w.put_in("one", "a"), w.put_in("two", "bad"), w.put_in("three", "c")
    gate.serve(w.root, w.fx())
    assert w.result(bad["id"])["exit"] == 127
    assert w.result(bad["id"])["started"] - T0 == 60
    assert w.result(c["id"])["started"] - T0 == 60     # the failed start set no settle
    assert w.result(a["id"])["exit"] == 0


def test_s47_max_running(w):
    w.plan = {x: (1000, 0) for x in "abcd"}
    d = [w.put_in(n, x) for n, x in zip(("r1", "r2", "r3", "r4"), "abcd")]
    gate.serve(w.root, w.fx())
    assert w.peak == 3
    assert w.result(d[3]["id"])["started"] >= T0 + 1000
    assert gate.MAX_RUNNING == 3


def test_s47_a_failed_load_read_holds_nothing(w):
    def boom():
        raise OSError("no load")
    w.plan = {"a": (100, 0), "b": (100, 0)}
    a, b = w.put_in("one", "a"), w.put_in("two", "b")
    gate.serve(w.root, w.fx(load=boom))               # hw6 R5: `guard unread: load`
    rb = w.result(b["id"])
    assert rb["started"] == T0 + gate.START_SETTLE and w.peak == 2
    assert rb["guard_unread"] == "load"


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1.0, None, "2", True])
def test_s47_a_load_that_is_no_number_holds_nothing(w, bad):
    w.plan = {"a": (100, 0), "b": (100, 0)}
    a, b = w.put_in("one", "a"), w.put_in("two", "b")
    gate.serve(w.root, w.fx(load=lambda: bad))
    assert w.result(b["id"])["started"] < w.result(a["id"])["ended"]
    assert w.result(a["id"])["guard_unread"] == "load"


def test_s47_the_ceiling_defaults_to_three_quarters_of_the_cores(w):
    assert gate._ceiling({}, w.fx()) == 12.0
    w.cores = 4
    assert gate._ceiling({}, w.fx()) == 3.0
    assert gate._ceiling({"load_ceiling": 2.5}, w.fx()) == 2.5
    assert gate._ceiling({}, w.fx(cores=lambda: None)) == 0.75


# ---- ruling 8: the config ------------------------------------------------------

def test_s47_the_config_sets_both_keys(w):
    w.user("gate:\n  load_ceiling: 5.5\n  max_running: 2\n")
    env = {"HOME": str(w.home)}
    assert resolver.gate_config(env)["load_ceiling"] == 5.5
    assert resolver.gate_config(env)["max_running"] == 2
    w.plan = {x: (1000, 0) for x in "abc"}
    for n, x in zip(("r1", "r2", "r3"), "abc"):
        w.put_in(n, x)
    gate.serve(w.root, w.fx())
    assert w.peak == 2


def test_s47_the_config_ceiling_holds_a_start(w):
    w.user("gate:\n  load_ceiling: 1\n  load_hold_max: 300\n")
    w.plan = {"a": (100, 0), "b": (100, 0)}
    a, b = w.put_in("one", "a"), w.put_in("two", "b")
    gate.serve(w.root, w.fx())                        # load 2 over 1: each held 300 s
    assert w.result(a["id"])["started"] == T0 + 300 and w.result(a["id"])["over"] == "load"


@pytest.mark.parametrize("text", [
    "load_ceiling: lots", "load_ceiling: 0", "load_ceiling: -2", "load_ceiling: true",
    "load_ceiling: .inf", "load_ceiling: .nan", "max_running: 0", "max_running: 2.5",
    "max_running: true", "max_running: many"])
def test_s47_a_bad_value_reads_as_the_default_and_one_log_line(w, text):
    w.user(f"gate:\n  {text}\n")
    key = text.split(":")[0]
    env = {"HOME": str(w.home)}
    lines = []
    cfg = resolver.gate_config(env, lines.append)
    assert key not in cfg and len(lines) == 1 and key in lines[0]
    assert resolver.gate_config(env) == {"ntfy_url": None, "ntfy_topic": None, "wall": 5400,
                                         # nw5 R9: the kept check's three defaults;
                                         # hw8 C3: reclaim_unattended, shipped empty
                                         **{k: resolver.GATE_DEFAULTS[k] for k in
                                            ("check_drop", "check_links", "check_age",
                                             "reclaim_unattended")}}
    w.put_in("one", "a")
    gate.serve(w.root, w.fx())
    assert len([x for x in w.logs if key in x]) == 1


# ---- ruling 5: the runner's set ------------------------------------------------

def test_s47_a_wall_cut_leaves_the_other_running(w):
    # a is cut at 100, its grace runs to 105; b ends at 102, inside it, to the second.
    w.plan = {"a": (None, 0), "b": (42, 0)}
    a, b = w.put_in("one", "a", wall=100), w.put_in("two", "b")
    gate.serve(w.root, w.fx())
    ra, rb = w.result(a["id"]), w.result(b["id"])
    pa, pb = w.spawned[0][2].pid, w.spawned[1][2].pid
    assert [k for k in w.kills if k[0] == pa] == [(pa, signal.SIGTERM), (pa, signal.SIGKILL)]
    assert [k for k in w.kills if k[0] == pb] == [(pb, signal.SIGKILL)]      # its own finish's
    assert (ra["exit"], ra["cut"], rb["exit"], rb["cut"]) == (124, "wall cut", 0, None)
    assert rb["seconds"] == 42 and rb["ended"] == T0 + 102
    assert rb["ended"] < ra["ended"]


def test_s47_a_start_goes_on_during_a_cut(w):
    # b starts at 60 and c at 120, inside a's grace (118 to 123): the cut holds no start.
    w.plan = {"a": (None, 0), "b": (300, 0), "c": (1, 0)}
    a, b, c = w.put_in("one", "a", wall=118), w.put_in("two", "b"), w.put_in("three", "c")
    gate.serve(w.root, w.fx())
    assert w.result(c["id"])["started"] == T0 + 120
    assert w.result(a["id"])["exit"] == 124


def test_s47_each_child_keeps_its_log_result_inbox_and_ntfy(w):
    w.ntfy()
    w.plan = {"a": (100, 0), "b": (70, 3)}
    a = w.put_in("one", "a", caller="sess-a")
    b = w.put_in("two", "b", caller="sess-b")
    gate.serve(w.root, w.fx())
    for e, first, code in ((a, "a", 0), (b, "b", 3)):
        r = w.result(e["id"])
        assert r["exit"] == code
        with open(r["log"]) as fh:
            lines = fh.read().splitlines()
        assert lines[0] == f"gate {e['id']}: {e['repo']}: {first} x"
        assert f"out of {first}" in lines and lines[-1].startswith(f"gate {e['id']}: exit {code} in")
    assert (w.root / "sessions" / "sess-a" / "inbox" / f"{a['id']}.json").exists()
    assert (w.root / "sessions" / "sess-b" / "inbox" / f"{b['id']}.json").exists()
    assert len(w.posts) == 2
    assert all(s[1]["start_new_session"] is True for s in w.spawned)


def test_s47_runner_json_lists_the_set(w):
    seen = []

    def peek(world):
        r = gate.runner_info(world.root)
        if r:
            seen.append(r)
    w.hooks.append(peek)
    w.plan = {"a": (100, 0), "b": (100, 0)}
    a, b = w.put_in("one", "a"), w.put_in("two", "b")
    gate.serve(w.root, w.fx())
    assert all(list(s) == list(gate.RUNNER_KEYS) == ["pid", "since", "running"] for s in seen)
    pa, pb = w.spawned[0][2].pid, w.spawned[1][2].pid
    g = {"grant": {"cpu": 4, "mem_mb": 2048}}          # hw6 fix 1, A5: each job's own grant
    assert {"id": a["id"], "pgid": pa, **g} in seen[0]["running"]
    assert any(s["running"] == [{"id": a["id"], "pgid": pa, **g}, {"id": b["id"], "pgid": pb, **g}]
               for s in seen)
    assert any(s["running"] == [{"id": b["id"], "pgid": pb, **g}] for s in seen)
    assert any(s["running"] == [] for s in seen)
    assert all(s["pid"] == 777 for s in seen)


def test_s47_the_idle_exit_waits_for_the_set(w):
    a = w.put_in("one", "a")
    w.plan = {"a": (500, 0)}

    def vanish(world):
        if world.t >= T0 + 10:
            q = world.root / "gate" / "queue" / f"{a['id']}.json"
            if q.exists():
                q.unlink()
    w.hooks.append(vanish)
    gate.serve(w.root, w.fx(idle=60.0))
    assert w.result(a["id"])["exit"] == 0 and w.t >= T0 + 500


def test_s47_position_lists_the_entries_not_running(w):
    a, b, c = w.put_in("one", "a"), w.put_in("two", "b"), w.put_in("three", "c")
    _live_runner(w, [{"id": a["id"], "pgid": 1}, {"id": b["id"], "pgid": 2}])
    assert gate.position(w.root, a["id"]) == 0
    assert gate.position(w.root, c["id"]) == 1


def test_s47_recover_kills_each_of_the_set(w):
    a, b, c = (w.put_in("one", "a", caller="sess-1"), w.put_in("two", "b"),
               w.put_in("three", "c"))
    (w.root / "gate" / c["id"]).mkdir()
    (w.root / "gate" / c["id"] / "result.json").write_text(json.dumps({"id": c["id"], "exit": 0}))
    _dead_runner(w, [{"id": a["id"], "pgid": 4242}, {"id": b["id"], "pgid": 4343},
                     {"id": c["id"], "pgid": 4444}])
    assert gate.serve(w.root, w.fx()) == 0
    assert w.kills == [(4242, signal.SIGTERM), (4242, signal.SIGKILL),
                       (4343, signal.SIGTERM), (4343, signal.SIGKILL),
                       (4444, signal.SIGTERM), (4444, signal.SIGKILL)]
    for e in (a, b):
        r = w.result(e["id"])
        assert (r["exit"], r["cut"]) == (125, "runner died")
    assert w.result(c["id"])["exit"] == 0             # its result stands
    assert w.spawned == [] and gate.entries(w.root) == []
    assert (w.root / "sessions" / "sess-1" / "inbox" / f"{a['id']}.json").exists()
    assert not (w.root / "gate" / "runner.json").exists()


def test_s47_recover_reads_the_old_single_form(w):
    a = w.put_in("one", "a")
    _dead_runner(w, a["id"], pgid=4242)
    assert gate.serve(w.root, w.fx()) == 0
    assert w.kills == [(4242, signal.SIGTERM), (4242, signal.SIGKILL)]
    assert w.result(a["id"])["exit"] == 125 and w.spawned == []


@pytest.mark.parametrize("junk", [None, [], "nonsense", 7, ["x"], [{"id": "../../etc"}], [{}],
                                  [{"id": 3, "pgid": 4}], {"id": "x"}])
def test_s47_recover_skips_what_it_cannot_read(w, junk):
    _dead_runner(w, junk, pgid=4242)
    assert gate.serve(w.root, w.fx()) == 0
    assert w.kills == [] and not (w.root / "gate" / "runner.json").exists()


def test_s47_recover_with_no_group_still_closes_the_entry(w):
    a = w.put_in("one", "a")
    _dead_runner(w, [{"id": a["id"]}])
    assert gate.serve(w.root, w.fx()) == 0
    assert w.kills == [] and w.result(a["id"])["exit"] == 125


# ---- status --------------------------------------------------------------------

def test_s47_status_names_each_wait(w, tmp_path):
    lock = tmp_path / "held.lock"
    lock.mkdir()
    run = w.put_in("one", "r", label="the long one")
    bykey = w.put_in("one", "k")
    bylock = w.put_in("two", "l", locks=[str(lock)])
    byload = w.put_in("three", "n")
    _live_runner(w, [{"id": run["id"], "pgid": 1}])
    held = {byload["id"]: {"what": "load 20.54 at or over the ceiling 12.00", "since": T0}}
    (w.root / "gate" / gate.HOLDS).write_text(json.dumps(held))     # hw6 B4: the runner's
    st = gate.status(w.root, T0, fx=w.fx())
    lines = gate.status_lines(st)
    assert job_line("running", run).match(lines[0]) and " the long one" in lines[0]
    assert job_line("queued", bykey, ", position 1, waits on key one").match(lines[1])
    assert job_line("queued", bylock, f", position 2, waits on lock {lock}").match(lines[2])
    assert job_line("queued", byload, ", position 3, waits on load 20.54 at or over the ceiling "
                    f"12.00 since {gate._hm(T0)}").match(lines[3])


def test_s47_status_names_a_lock_a_running_entry_holds(w, tmp_path):
    lock = str(tmp_path / "tlc.lock")
    run, q = w.put_in("one", "r", locks=[lock]), w.put_in("two", "q", locks=[lock])
    _live_runner(w, [{"id": run["id"], "pgid": 1}])
    lines = gate.status_lines(gate.status(w.root, T0, fx=w.fx()))
    assert job_line("queued", q, f", position 1, waits on lock {lock}").match(lines[1])


def test_s47_status_says_a_failed_load_read_holds_nothing(w):
    def boom():
        raise OSError("no load")
    run, q = w.put_in("one", "r"), w.put_in("two", "q")
    _live_runner(w, [{"id": run["id"], "pgid": 1}])
    lines = gate.status_lines(gate.status(w.root, T0, fx=w.fx(load=boom)))
    assert job_line("queued", q, ", position 1").match(lines[1])      # hw6 R5


def test_s47_status_says_the_set_is_full_and_the_settle(w):
    es = [w.put_in(n, "r") for n in ("r1", "r2", "r3")]
    q = w.put_in("r4", "q")
    _live_runner(w, [{"id": e["id"], "pgid": 1} for e in es])
    lines = gate.status_lines(gate.status(w.root, T0, fx=w.fx()))
    assert job_line("queued", q, ", position 1, waits on running 3 of 3").match(lines[3])
    _live_runner(w, [{"id": es[0]["id"], "pgid": 1}], at=T0 - 20)
    lines = gate.status_lines(gate.status(w.root, T0, fx=w.fx()))
    assert ", waits on settle 40 s" in lines[1]


def test_s47_status_with_a_free_entry_says_no_wait(w):
    q = w.put_in("one", "q")
    st = gate.status(w.root, T0, fx=w.fx())
    assert job_line("queued", q, ", position 1").match(gate.status_lines(st)[0])
    assert st["queued"][0]["wait"] is None and st["running"] == []


def test_s47_status_json_running_is_a_list(w):
    a, b = w.put_in("one", "a", label="x"), w.put_in("two", "b")
    (w.root / "gate" / a["id"]).mkdir()
    at = T0 - 500
    os.utime(w.root / "gate" / a["id"], (at, at))
    _live_runner(w, [{"id": a["id"], "pgid": 1}, {"id": b["id"], "pgid": 2}], at=T0 - 7)
    st = gate.status(w.root, T0, fx=w.fx())
    assert [x["id"] for x in st["running"]] == [a["id"], b["id"]]
    assert list(st["running"][0]) == ["id", "repo", "label", "since", "seconds", "caller",
                                      "queued"]       # packet su4, R1
    assert (st["running"][0]["since"], st["running"][0]["seconds"]) == (at, 500)
    assert st["running"][1]["since"] == T0 - 7          # no directory yet: the runner's file
    assert st["queued"] == []
    assert json.loads(json.dumps(st)) == st


def test_s47_status_reads_a_live_old_runner(w):
    a, b = w.put_in("one", "a"), w.put_in("one", "b")
    _live_runner(w, a["id"])
    st = gate.status(w.root, T0, fx=w.fx())
    assert [x["id"] for x in st["running"]] == [a["id"]]
    assert [x["id"] for x in st["queued"]] == [b["id"]]


def test_s47_the_key_name_is_the_repos_not_dot_git(w):
    assert w.put_in("foo", "a")["key_name"] == "foo"
    assert w.put_in("foo.git", "b")["key_name"] == "foo.git"


# ---- the intake's acceptance, and one real pair ---------------------------------

def test_s47_client_gate_behind_a_long_gate_starts_at_once(w):
    # The readings: a two-minute gate waited 64 minutes behind a 96-minute one.
    w.load = 8.0                                      # under the ceiling, 12 on 16 cores
    w.plan = {"long": (96 * 60, 0), "client": (60, 0)}
    long_, client = w.put_in("big", "long", wall=9000), w.put_in("small", "client")
    gate.serve(w.root, w.fx())
    rl, rc = w.result(long_["id"]), w.result(client["id"])
    assert rc["started"] - rl["started"] == gate.START_SETTLE == 60
    assert rc["ended"] < T0 + 5 * 60 < rl["ended"]
    assert (rl["exit"], rc["exit"]) == (0, 0)


def test_s47_two_real_children_each_keep_their_own_log(tmp_path):
    w = W(tmp_path)
    clock = [T0]

    def sleep(s):
        clock[0] += 60.0                               # past the settle at the first poll
        time.sleep(0.01)
    a = gate.enqueue(w.root, w.dir("one"), ["sh", "-c", "echo from-one"], ENV, [], 86400, "", None, T0)
    b = gate.enqueue(w.root, w.dir("two"), ["sh", "-c", "echo from-two; exit 4"], ENV, [], 86400,
                     "", None, T0)
    fx = gate.Fx(now=lambda: clock[0], sleep=sleep, popen=subprocess.Popen, killpg=w.killpg,
                 post=w.post, log=w.logs.append, env={"HOME": str(w.home)}, idle=0.0,
                 poll=0.01, grace=0.01, load=lambda: 1.0, cores=lambda: 16)
    assert gate.serve(w.root, fx) == 0
    ra, rb = w.result(a["id"]), w.result(b["id"])
    assert (ra["exit"], rb["exit"]) == (0, 4)
    with open(ra["log"]) as fh:
        one = fh.read()
    with open(rb["log"]) as fh:
        two = fh.read()
    assert "from-one" in one and "from-two" not in one
    assert "from-two" in two and "from-one" not in two


# ---- Amendment 1: one lock, one repo, however spelled ---------------------------

def _case_insensitive(path):
    return os.path.exists(str(path).swapcase()) and os.path.samefile(path, str(path).swapcase())


def _no_git(monkeypatch, how=OSError("no git")):
    def run(*a, **kw):
        raise how
    monkeypatch.setattr(gate.subprocess, "run", run)


def _linked(tmp_path):
    real, link = tmp_path / "real", tmp_path / "link"
    real.mkdir()
    link.symlink_to(real)
    return real, link


def test_s47_a1_a_lock_keeps_one_identity_however_spelled(tmp_path):
    real, link = _linked(tmp_path)
    want = gate.lock_key(str(real / "tlc.lock"))
    assert gate.lock_key(str(link / "tlc.lock")) == want
    assert gate.lock_key(str(real / "x" / ".." / "tlc.lock")) == want
    assert gate.lock_key(str(real / "tlc.lock")) != gate.lock_key(str(real / "other.lock"))
    assert gate.lock_key(str(link / "no" / "such" / "tlc.lock")) == \
        gate.lock_key(str(real / "no" / "such" / "tlc.lock"))    # resolves what exists


def test_s47_a1_a_lock_reads_the_same_before_and_after_it_exists(tmp_path):
    real, link = _linked(tmp_path)
    before = gate.lock_key(str(link / "tlc.lock"))
    (real / "tlc.lock").mkdir()
    assert gate.lock_key(str(real / "tlc.lock")) == before


def test_s47_a1_a_lock_key_never_raises():
    assert isinstance(gate.lock_key("a\0b"), str)
    assert isinstance(gate.lock_key("/"), str)
    assert isinstance(gate.lock_key(""), str)


def test_s47_a1_a_locks_parent_in_another_case_is_one_lock(tmp_path):
    d = tmp_path / "Locks"
    d.mkdir()
    if not _case_insensitive(d):
        pytest.skip("a case-sensitive disk")
    assert gate.lock_key(str(tmp_path / "LOCKS" / "tlc.lock")) == gate.lock_key(str(d / "tlc.lock"))


def test_s47_a1_enqueue_canonicalises_its_locks(w, tmp_path):
    real, link = _linked(tmp_path)
    a = w.put_in("one", "a", locks=[str(link / "tlc.lock")])
    assert a["locks"] == [str(real / "tlc.lock")]


def test_s47_a1_one_lock_spelled_two_ways_is_exclusive(w, tmp_path):
    real, link = _linked(tmp_path)
    w.plan = {"a": (300, 0), "b": (5, 0)}
    a = w.put_in("one", "a", locks=[str(real / "tlc.lock")])
    b = w.put_in("two", "b", locks=[str(link / "tlc.lock")])
    gate.serve(w.root, w.fx())
    assert w.result(b["id"])["started"] >= w.result(a["id"])["ended"] and w.peak == 1


def test_s47_a1_an_older_entrys_lock_compares_too(w, tmp_path):
    # Written by the code before this one: `locks` as abspath left them, the link in place.
    real, link = _linked(tmp_path)
    w.plan = {"a": (300, 0), "b": (5, 0)}
    a = w.put_in("one", "a")
    old = dict(a, locks=[str(link / "tlc.lock")])
    (w.root / "gate" / "queue" / f"{a['id']}.json").write_text(json.dumps(old))
    b = w.put_in("two", "b", locks=[str(real / "tlc.lock")])
    gate.serve(w.root, w.fx())
    assert w.result(b["id"])["started"] >= w.result(a["id"])["ended"] and w.peak == 1


def test_s47_a1_a_lock_a_running_entry_names_does_not_tick_in_any_spelling(tmp_path):
    real, link = _linked(tmp_path)
    (real / "tlc.lock").mkdir()
    head = {"id": "h", "repo": str(tmp_path), "key": "9:9", "locks": [str(real / "tlc.lock")]}
    run = {"id": "r", "repo": str(tmp_path), "key": "8:8", "locks": [str(link / "tlc.lock")]}
    assert gate._lock_wait(head, [run]) is None
    assert gate._lock_wait(head, []) == str(real / "tlc.lock")


def test_s47_a1_the_key_is_the_common_dirs_device_and_inode(w, tmp_path):
    repo, tree = _repo_and_worktree(tmp_path)
    a = gate.enqueue(w.root, str(tree), ["a"], ENV, [], 5400, "", None, w.t)
    assert a["key"] == _ident(repo / ".git") and a["key"].count(":") == 1
    assert a["key_name"] == "tree"
    body = json.loads((w.root / "gate" / "queue" / f"{a['id']}.json").read_text())
    assert (body["key"], body["key_name"]) == (a["key"], "tree")


def test_s47_a1_one_repo_in_two_cases_is_one_key(w, tmp_path):
    repo, _ = _repo_and_worktree(tmp_path)
    upper = tmp_path / "MAIN"
    if not _case_insensitive(repo):
        pytest.skip("a case-sensitive disk")
    assert gate.repo_key(str(upper)) == gate.repo_key(str(repo))
    w.plan = {"a": (100, 0), "b": (5, 0)}
    a = gate.enqueue(w.root, str(repo), ["a"], ENV, [], 5400, "", None, w.t)
    b = gate.enqueue(w.root, str(upper), ["b"], ENV, [], 5400, "", None, w.t)
    assert a["key"] == b["key"]
    gate.serve(w.root, w.fx())
    assert w.result(b["id"])["started"] >= w.result(a["id"])["ended"] and w.peak == 1


def test_s47_a1_a_path_that_cannot_be_statted_keeps_the_realpath(tmp_path):
    real, link = _linked(tmp_path)
    assert gate.repo_key(str(link / "gone")) == str(real / "gone")
    assert gate.entry_key({"repo": str(link / "gone")}) == str(real / "gone")


def test_s47_a1_status_names_the_repo_of_the_key_it_waits_on(w, tmp_path):
    repo, tree = _repo_and_worktree(tmp_path)
    run = gate.enqueue(w.root, str(repo), ["r"], ENV, [], 5400, "", None, w.t)
    q = gate.enqueue(w.root, str(tree), ["q"], ENV, [], 5400, "", None, w.t)
    _live_runner(w, [{"id": run["id"], "pgid": 4000}])
    st = gate.status(w.root, T0, fx=w.fx())
    assert st["queued"][0]["key"] == run["key"]
    assert job_line("queued", q, ", position 1, waits on key main").match(
        gate.status_lines(st)[1])


@pytest.mark.parametrize("how", [OSError("no git"), subprocess.TimeoutExpired("git", 5)])
def test_s47_a1_a_fallback_shares_its_siblings_key(tmp_path, monkeypatch, how):
    repo, tree = _repo_and_worktree(tmp_path)
    want = gate.repo_key(str(repo))
    assert want == _ident(repo / ".git")
    _no_git(monkeypatch, how)
    assert gate.repo_key(str(repo)) == want
    assert gate.repo_key(str(tree)) == want                 # a worktree's .git is a file
    assert gate.entry_key({"repo": str(tree)}) == want


def test_s47_a1_an_entry_with_no_key_shares_its_siblings_key(w, tmp_path):
    repo, tree = _repo_and_worktree(tmp_path)
    w.plan = {"a": (100, 0), "b": (5, 0)}
    a = gate.enqueue(w.root, str(repo), ["a"], ENV, [], 5400, "", None, w.t)
    b = gate.enqueue(w.root, str(tree), ["b"], ENV, [], 5400, "", None, w.t)
    for e in (a, b):
        old = {k: v for k, v in e.items() if k not in ("key", "key_name")}
        (w.root / "gate" / "queue" / f"{e['id']}.json").write_text(json.dumps(old))
    assert gate.entry_key(gate.entries(w.root)[0]) == _ident(repo / ".git")
    gate.serve(w.root, w.fx())
    assert w.result(b["id"])["started"] >= w.result(a["id"])["ended"] and w.peak == 1


@pytest.mark.parametrize("body", ["junk\n", "gitdir: /no/such/dir\n", "gitdir: a\0b\n",
                                  b"\xff\xfe\n"])
def test_s47_a1_a_dot_git_file_it_cannot_read_falls_back_to_the_repo(tmp_path, monkeypatch, body):
    r = tmp_path / "r"
    r.mkdir()
    (r / ".git").write_bytes(body if isinstance(body, bytes) else body.encode())
    _no_git(monkeypatch)
    assert gate.repo_key(str(r)) == _ident(r)


def test_s47_a1_a_dot_git_that_is_no_file_never_blocks(tmp_path, monkeypatch):
    r = tmp_path / "r"
    r.mkdir()
    os.mkfifo(r / ".git")
    _no_git(monkeypatch)
    assert gate.repo_key(str(r)) == _ident(r)


def test_s47_a1_a_gitdir_with_no_commondir_is_its_own_common_dir(tmp_path, monkeypatch):
    # The shape of a submodule: git answers the gitdir itself.
    mod, sub = tmp_path / "modules" / "m", tmp_path / "sub"
    mod.mkdir(parents=True)
    sub.mkdir()
    (sub / ".git").write_text("gitdir: ../modules/m\n")
    _no_git(monkeypatch)
    assert gate.repo_key(str(sub)) == _ident(mod)


def test_s47_a1_a_commondir_may_be_absolute(tmp_path, monkeypatch):
    common, gd, tree = tmp_path / "c", tmp_path / "gd", tmp_path / "t"
    for d in (common, gd, tree):
        d.mkdir()
    (gd / "commondir").write_text(f"{common}\n")
    (tree / ".git").write_text(f"gitdir: {gd}\n")
    _no_git(monkeypatch)
    assert gate.repo_key(str(tree)) == _ident(common)


def test_s47_a1_the_name_of_an_older_entrys_key_is_its_repos():
    assert gate.key_name({"key_name": "foo", "repo": "/x/bar"}) == "foo"
    assert gate.key_name({"repo": "/x/bar"}) == "bar"
    assert gate.key_name({"key_name": 7, "repo": "/x/bar"}) == "bar"
    assert gate.key_name({}) == ""


class Crash(BaseException):
    """The runner dying where the fake raises it: nothing in the gate catches it."""


def test_s47_a1_the_id_is_written_before_the_spawn(w):
    a, b = w.put_in("one", "a"), w.put_in("two", "b")
    w.plan = {"a": (120, 0), "b": (1, 0)}
    seen = []

    def popen(argv, **kw):
        seen.append(gate.runner_info(w.root)["running"])
        return w.popen(argv, **kw)
    gate.serve(w.root, w.fx(popen=popen))
    g = {"grant": {"cpu": 4, "mem_mb": 2048}}          # hw6 fix 1, A5
    assert seen == [[{"id": a["id"], "pgid": None}],
                    [{"id": a["id"], "pgid": 4000, **g}, {"id": b["id"], "pgid": None}]]


@pytest.mark.parametrize("spawned", [False, True], ids=["before the spawn", "after the spawn"])
def test_s47_a1_a_crash_at_the_spawn_closes_125_and_never_runs_twice(w, spawned):
    a = w.put_in("one", "a", caller="sess-1")

    def popen(argv, **kw):
        if spawned:
            w.popen(argv, **kw)
        raise Crash()
    with pytest.raises(Crash):
        gate.serve(w.root, w.fx(popen=popen))
    assert gate.runner_info(w.root)["running"] == [{"id": a["id"], "pgid": None}]
    assert [x["id"] for x in gate.entries(w.root)] == [a["id"]]
    n = len(w.spawned)
    assert gate.serve(w.root, w.fx()) == 0
    r = w.result(a["id"])
    assert (r["exit"], r["cut"]) == (125, "runner died") and isinstance(r["seconds"], float)
    assert len(w.spawned) == n and w.kills == []              # no pgid, no kill
    assert gate.entries(w.root) == []
    with open(r["log"]) as fh:
        assert "no group to kill" in fh.read()
    assert (w.root / "sessions" / "sess-1" / "inbox" / f"{a['id']}.json").exists()


@pytest.mark.parametrize("pgid", [None, 0, 1, -1, True, "4242", 4242.0, [4242]])
def test_s47_a1_recovery_kills_no_group_it_cannot_name(w, pgid):
    a = w.put_in("one", "a")
    _dead_runner(w, [{"id": a["id"], "pgid": pgid}])
    assert gate.serve(w.root, w.fx()) == 0
    assert w.kills == [] and w.result(a["id"])["exit"] == 125 and w.spawned == []


def test_s47_a1_recovery_never_signals_its_own_group(w):
    a = w.put_in("one", "a")
    _dead_runner(w, [{"id": a["id"], "pgid": os.getpgrp()}])
    assert gate.serve(w.root, w.fx()) == 0
    assert w.kills == [] and w.result(a["id"])["exit"] == 125


def test_s47_a1_a_command_that_cannot_start_leaves_no_id_behind(w):
    a = w.put_in("one", "a")
    w.plan = {"a": OSError("no such file")}
    seen = []
    w.hooks.append(lambda world: seen.append(gate.runner_info(w.root)["running"]))
    gate.serve(w.root, w.fx())
    assert w.result(a["id"])["exit"] == 127 and seen and all(x == [] for x in seen)


def test_s47_a1_status_reads_an_entry_written_before_its_spawn(w):
    a = w.put_in("one", "a")
    _live_runner(w, [{"id": a["id"], "pgid": None}])
    (w.root / "gate" / a["id"]).mkdir()
    st = gate.status(w.root, T0, fx=w.fx())
    assert [x["id"] for x in st["running"]] == [a["id"]] and st["queued"] == []
    assert gate.position(w.root, a["id"]) == 0


def test_s47_a1_a_finish_kills_its_group_before_the_key_frees(w):
    a, b = w.put_in("one", "a"), w.put_in("one", "b")
    w.plan = {"a": (30, 7), "b": (5, 0)}
    at = []

    def killpg(pgid, sig):
        at.append((pgid, sig, gate.result_path(w.root, a["id"]).exists(), len(w.spawned)))
        w.killpg(pgid, sig)
    gate.serve(w.root, w.fx(killpg=killpg))
    assert at[0] == (4000, signal.SIGKILL, False, 1)
    assert [x[:2] for x in at] == [(4000, signal.SIGKILL), (4001, signal.SIGKILL)]
    assert w.result(a["id"])["exit"] == 7 and w.result(a["id"])["cut"] is None
    assert w.result(b["id"])["exit"] == 0


@pytest.mark.parametrize("err", [ProcessLookupError(), PermissionError()])
def test_s47_a1_a_finish_with_its_group_gone_closes_as_before(w, err):
    a, b = w.put_in("one", "a"), w.put_in("one", "b")
    w.plan = {"a": (5, 3), "b": (5, 0)}

    def killpg(pgid, sig):
        raise err
    assert gate.serve(w.root, w.fx(killpg=killpg)) == 0
    assert w.result(a["id"])["exit"] == 3 and w.result(b["id"])["exit"] == 0


def test_s47_a1_a_signalled_finish_keeps_its_code(w):
    a = w.put_in("one", "a")
    w.plan = {"a": (5, -9)}
    gate.serve(w.root, w.fx())
    assert w.result(a["id"])["exit"] == 137 and w.kills == [(4000, signal.SIGKILL)]


def test_s47_a1_a_real_grandchild_dies_with_its_finish(tmp_path):
    w = W(tmp_path)
    clock = [T0]
    kid = tmp_path / "kid"

    def sleep(s):
        clock[0] += s
        time.sleep(0.01)

    def gone(pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
        return out.stdout.strip().startswith("Z")
    a = gate.enqueue(w.root, w.dir("one"), ["sh", "-c", f"sleep 60 & echo $! > {kid}; exit 3"],
                     ENV, [], 60, "", None, T0)
    fx = gate.Fx(now=lambda: clock[0], sleep=sleep, popen=subprocess.Popen, post=w.post,
                 log=w.logs.append, env={"HOME": str(w.home)}, idle=0.0, poll=0.01, grace=0.01,
                 load=lambda: 1.0, cores=lambda: 16)
    pid = None
    try:
        assert gate.serve(w.root, fx) == 0
        pid = int(kid.read_text())
        deadline = time.monotonic() + scaled(5)
        while not gone(pid) and time.monotonic() < deadline:
            time.sleep(0.02)
        assert gone(pid)
        assert w.result(a["id"])["exit"] == 3
    finally:
        pid = pid or (int(kid.read_text()) if kid.exists() else None)
        if pid:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


# ---- Amendment 1: the mutants that lived ----------------------------------------

def test_s47_a1_a_head_seen_unlocked_starts_its_lock_wall_again(w, tmp_path):
    # Over the ceiling, an unlocked head does not start, so the lock can come back: the
    # wall counts from the second sighting, never the first.
    lock = tmp_path / "held.lock"
    lock.mkdir()
    w.load = 20.0
    w.plan = {"a": (1000, 0), "b": (5, 0)}
    w.put_in("one", "a")
    b = w.put_in("two", "b", locks=[str(lock)], wall=100)

    def flip(world):
        if T0 + 50 <= world.t < T0 + 60 and lock.exists():
            lock.rmdir()
        elif T0 + 60 <= world.t < T0 + 140 and not lock.exists():
            lock.mkdir()
        elif world.t >= T0 + 140 and lock.exists():
            lock.rmdir()
    w.hooks.append(flip)
    gate.serve(w.root, w.fx())
    assert w.result(b["id"])["exit"] == 0 and w.result(b["id"])["cut"] is None


def test_s47_a1_the_keys_git_has_a_timeout(tmp_path, monkeypatch):
    seen = {}

    def run(*a, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(a, 128, stdout="", stderr="")
    monkeypatch.setattr(gate.subprocess, "run", run)
    gate.repo_key(str(tmp_path))
    assert seen["timeout"] == gate.GIT_WAIT


def test_s47_a1_a_git_that_hangs_is_cut(tmp_path, monkeypatch):
    repo, _ = _repo_and_worktree(tmp_path)
    want = _ident(repo / ".git")
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "git").write_text("#!/bin/sh\nexec /bin/sleep 60\n")
    (fake / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(gate, "GIT_WAIT", 0.2)
    t0 = time.monotonic()
    assert gate.repo_key(str(repo)) == want
    assert time.monotonic() - t0 < scaled(10)


def test_s47_a1_an_entry_with_no_key_is_canonical(tmp_path):
    repo, _ = _repo_and_worktree(tmp_path)
    link = tmp_path / "link"
    link.symlink_to(repo)
    assert gate.entry_key({"repo": str(link)}) == _ident(repo / ".git")
    plain = tmp_path / "plain"
    plain.mkdir()
    other = tmp_path / "other"
    other.symlink_to(plain)
    assert gate.entry_key({"repo": str(other)}) == gate.repo_key(str(plain)) == _ident(plain)


def test_s47_a1_a_wall_of_exactly_the_limit_is_cut(w):
    w.plan = {"a": (100, 0)}
    a = w.put_in("one", "a", wall=30)
    at = []

    def killpg(pgid, sig):
        at.append((sig, w.t))
        w.killpg(pgid, sig)
    gate.serve(w.root, w.fx(killpg=killpg))
    assert at[0] == (signal.SIGTERM, T0 + 30) and w.result(a["id"])["exit"] == 124


# ---- Amendment 2: a lock's own name stays as typed, and compares as its volume does ------

def _live_link(tmp_path):
    target, held = tmp_path / "target", tmp_path / "held"
    target.write_text("")
    held.symlink_to(target)
    return target, held


def test_s47_a2_a_lock_that_was_a_live_link_runs_once_the_link_goes(w, tmp_path):
    # At 61fd2ad the entry stored the target, waited on it for good, and was cut 126.
    target, held = _live_link(tmp_path)
    w.plan = {"a": (1, 0)}
    a = w.put_in("one", "a", locks=[str(held)], wall=30)
    held.unlink()
    gate.serve(w.root, w.fx())
    assert w.result(a["id"])["exit"] == 0 and w.order() == ["a"] and target.exists()


def test_s47_a2_a_live_link_holds_its_entry_until_it_goes(w, tmp_path):
    _, held = _live_link(tmp_path)
    w.plan = {"a": (1, 0)}
    a = w.put_in("one", "a", locks=[str(held)])

    def letgo(world):
        if world.t >= T0 + 20 and held.is_symlink():
            held.unlink()
    w.hooks.append(letgo)
    gate.serve(w.root, w.fx())
    r = w.result(a["id"])
    assert r["exit"] == 0 and r["started"] >= T0 + 20


def test_s47_a2_enqueue_resolves_the_parent_only(w, tmp_path):
    real, link = _linked(tmp_path)
    (real / "target").write_text("")
    (real / "held").symlink_to(real / "target")
    a = w.put_in("one", "a", locks=[str(link / "held")])
    assert a["locks"] == [os.path.join(os.path.realpath(real), "held")]


def test_s47_a2_a_locks_key_keeps_its_own_name(tmp_path):
    target, held = tmp_path / "target", tmp_path / "held"
    before = gate.lock_key(str(held))
    target.write_text("")
    held.symlink_to(target)
    st = os.stat(tmp_path)
    assert gate.lock_key(str(held)) == before == f"{st.st_dev}:{st.st_ino}/held"
    assert gate.lock_key(str(held)) != gate.lock_key(str(target))


def _volume(monkeypatch, reads, platform="darwin"):
    asked = []

    def pathconf(path, name):
        asked.append((path, name))
        if isinstance(reads, Exception):
            raise reads
        return reads
    monkeypatch.setattr(gate.sys, "platform", platform)
    monkeypatch.setattr(gate.os, "pathconf", pathconf, raising=False)
    return asked


_SPELLINGS = [("tlc.lock", "TLC.lock"), ("nope/l", "NOPE/l"),
              ("café.lock", "café.lock"), ("café/l", "café/l"),
              ("É.lock", "é.lock")]


@pytest.mark.parametrize("a, b", _SPELLINGS)
def test_s47_a2_a_folding_volume_reads_one_lock(tmp_path, monkeypatch, a, b):
    _volume(monkeypatch, 0)
    assert gate.lock_key(str(tmp_path / a)) == gate.lock_key(str(tmp_path / b))


@pytest.mark.parametrize("a, b", _SPELLINGS)
@pytest.mark.parametrize("reads, platform", [(1, "darwin"), (OSError("no such name"), "darwin"),
                                             (0, "linux")],
                         ids=["case-sensitive", "oserror", "another-os"])
def test_s47_a2_a_volume_that_does_not_fold_keeps_them_apart(tmp_path, monkeypatch, reads,
                                                             platform, a, b):
    _volume(monkeypatch, reads, platform)
    assert gate.lock_key(str(tmp_path / a)) != gate.lock_key(str(tmp_path / b))


def test_s47_a2_no_pathconf_compares_as_typed(tmp_path, monkeypatch):
    _volume(monkeypatch, 0)
    monkeypatch.delattr(gate.os, "pathconf")
    assert gate.lock_key(str(tmp_path / "tlc.lock")) != gate.lock_key(str(tmp_path / "TLC.lock"))


def test_s47_a2_the_volume_is_asked_at_the_deepest_existing_dir(tmp_path, monkeypatch):
    asked = _volume(monkeypatch, 0)
    st = os.stat(tmp_path)
    key = gate.lock_key(str(tmp_path / "NOPE" / "Deep" / "L"))
    assert key == f"{st.st_dev}:{st.st_ino}/nope/deep/l"
    assert asked == [(os.path.realpath(tmp_path), 11)]
    assert gate.lock_key(str(tmp_path / "CAFE\u0301")) == f"{st.st_dev}:{st.st_ino}/caf\u00e9"


def test_s47_a2_the_stored_lock_and_its_exists_test_stay_as_typed(w, tmp_path, monkeypatch):
    _volume(monkeypatch, 0)
    a = w.put_in("one", "a", locks=[str(tmp_path / "TLC.lock")])
    assert a["locks"] == [os.path.join(os.path.realpath(tmp_path), "TLC.lock")]
    assert gate._locked(a) is None
    (tmp_path / "TLC.lock").mkdir()
    assert gate._locked(a) == a["locks"][0]


@pytest.mark.parametrize("reads, together", [(0, False), (1, True)],
                         ids=["folding", "case-sensitive"])
def test_s47_a2_two_cases_of_a_lock_across_keys(w, tmp_path, monkeypatch, reads, together):
    _volume(monkeypatch, reads)
    w.plan = {"a": (300, 0), "b": (5, 0)}
    a = w.put_in("one", "a", locks=[str(tmp_path / "tlc.lock")])
    b = w.put_in("two", "b", locks=[str(tmp_path / "TLC.lock")])
    gate.serve(w.root, w.fx())
    assert (w.result(b["id"])["started"] < w.result(a["id"])["ended"]) is together


def test_s47_a2_the_real_volume_reads_as_it_behaves(tmp_path):
    d = tmp_path / "Locks"
    d.mkdir()
    folds = gate.sys.platform == "darwin" and _case_insensitive(d)
    assert (gate.lock_key(str(d / "tlc.lock")) == gate.lock_key(str(d / "TLC.lock"))) == folds


def _named_entry(n, locks):
    return {"id": f"20260101-000000-{n}", "repo": "/r", "key": f"k{n}", "key_name": "n",
            "locks": locks, "command": ["x"]}


def test_s47_a2_a_parent_made_mid_pass_cannot_read_one_spelling_as_free(tmp_path):
    lock = str(tmp_path / "made" / "tlc.lock")
    h = gate._holds([_named_entry(2, [str(tmp_path / "other")]), _named_entry(3, [lock])],
                    [_named_entry(1, [lock])])
    assert next(h)[1] is None
    (tmp_path / "made").mkdir()                # the running command's own mkdir, between two reads
    assert next(h)[1] == ("lock", lock)


def test_s47_a2_a_parent_made_mid_read_does_not_tick_a_lock_wall(tmp_path, monkeypatch):
    lock = tmp_path / "made" / "tlc.lock"
    named = gate._named

    def mid(running):
        out = named(running)
        lock.mkdir(parents=True)
        return out
    monkeypatch.setattr(gate, "_named", mid)
    assert gate._lock_wait(_named_entry(2, [str(lock)]), [_named_entry(1, [str(lock)])]) is None


# Row s1-git-embedded-bare-repository, A5: the key where git takes no bare repository by folder.

def _planted(repo, tmp_path, *more):
    """A folder below `repo` with a bare repository's shape, whose config writes a marker."""
    planted, marker = repo / "part" / "store", tmp_path / "marker"
    planted.parent.mkdir(exist_ok=True)
    _git("init", "-q", "--bare", str(planted), cwd=tmp_path)
    program = tmp_path / "fsmonitor"
    program.write_text(f"#!/bin/sh\necho ran >> '{marker}'\n")
    program.chmod(0o755)
    _git("--git-dir", str(planted), "config", "core.fsmonitor", str(program), cwd=tmp_path)
    return planted, marker


def test_s1_a_checkout_a_worktree_and_a_bare_repository_keep_their_keys(tmp_path):
    repo, tree = _repo_and_worktree(tmp_path)
    assert gate.repo_key(str(repo)) == gate.repo_key(str(tree)) == _ident(repo / ".git")
    for name in ("src.git", "store"):
        bare, linked = tmp_path / name, tmp_path / (name + "-linked")
        _git("clone", "-q", "--bare", str(repo), str(bare), cwd=tmp_path)
        _git("--git-dir", str(bare), "worktree", "add", "-q", str(linked), "side", cwd=tmp_path)
        assert gate.repo_key(str(bare)) == gate.repo_key(str(linked)) == _ident(bare)


def test_s1_a_planted_repository_has_the_fallback_key_and_its_config_is_not_read(
        tmp_path, monkeypatch):
    repo, _ = _repo_and_worktree(tmp_path)
    planted, marker = _planted(repo, tmp_path)
    real, codes = subprocess.run, []

    def run(*a, **kw):
        p = real(*a, **kw)
        codes.append(p.returncode)
        return p
    monkeypatch.setattr(gate.subprocess, "run", run)
    assert gate.repo_key(str(planted)) == gate._fallback_key(str(planted)) == _ident(planted)
    assert codes == [128] and not marker.exists()


def test_s1_a_planted_folder_takes_no_other_repositorys_key(tmp_path):
    """Its `commondir` names another repository, whose jobs it would hold back."""
    repo, _ = _repo_and_worktree(tmp_path)
    other = tmp_path / "other"
    _git("init", "-q", str(other), cwd=tmp_path)
    planted = repo / "part"
    planted.mkdir()
    (planted / "HEAD").write_text("ref: refs/heads/main\n")
    (planted / "commondir").write_text(f"{other}/.git\n")
    assert gate.repo_key(str(planted)) == gate._fallback_key(str(planted)) == _ident(planted)
