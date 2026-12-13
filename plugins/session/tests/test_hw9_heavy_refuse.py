"""Packet hw9-heavy-refuse: a tree's heavy tellings are logged, and once its log is read clean
(`helpers.heavy_read` of twenty or more, every entry hit in the lines read) a helper's direct
heavy run is refused under `helpers.wait: refuse`; `agentik session heavy` reads the log.

Every state is under the per-test temp roots (conftest); no test starts a `claude` or a `make`.
The trees are made-up folders under the test's temp path.
"""
import hashlib
import io
import json
import os
import stat
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from claude_session import cli, hooks, plug, resolver, store
from claude_session.resolver import ResolveError, resolve

SID = "hw9-session-0001"
HELPER = "agent-hw9-a"
LIST = ["make *", "go test ./..."]
RULE = ("Queue the run with agentik session gate run <dir> --label <row> -- <command> (add "
        "--within 100 to wait once), write gate | <id> running in your hand-back and end your "
        "turn; the result reaches the coordinator.")
HEAVY = ("agentik-session: this run is listed as heavy for this repo: queue it with agentik "
         "session gate run")
TOLD = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": HEAVY}}
KEYS = {"at", "tree", "session", "agent", "entries", "line", "cwd", "act"}


def refused(entry):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason":
                                   f"agentik-session: a helper's heavy run is refused ({entry}). "
                                   + RULE},
            "systemMessage": "agentik-session: denied a helper's heavy run."}


def _env():
    return {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_SESSION_ID"}


def _sdir(sid=SID):
    return resolver.session_dir(resolver.state_dir(os.environ), sid)


def _log(tree):
    real = os.path.realpath(str(tree))
    key = hashlib.sha256(real.encode()).hexdigest()[:16]
    return resolver.state_dir(os.environ) / "heavy" / f"{key}.jsonl"


def _session(value, tree, heavy=LIST, read=None, sid=SID, request=True):
    s = {"profile": "frontier", "posture": "signal", "helpers": {"wait": value}}
    if heavy is not None:
        s["helpers"]["heavy"] = heavy
    if read is not None:
        s["helpers"]["heavy_read"] = read
    store._write_private(_sdir(sid) / "resolved.json", json.dumps({"session": s}))
    if request:
        resolver.save_request(_sdir(sid), tree, "frontier", None)


_N = [0]


def call(command, agent=HELPER, background=None, sid=SID, cwd="/tmp"):
    _N[0] += 1
    ti = {"command": command}
    if background is not None:
        ti["run_in_background"] = background
    p = {"session_id": sid, "tool_name": "Bash", "tool_use_id": f"toolu_hw9_{_N[0]:04d}",
         "tool_input": ti, "cwd": cwd}
    if agent:
        p["agent_id"] = agent
    return hooks.pre_tool_use(p, _env())


def _line(entries, act="told", tree="/t", **over):
    return json.dumps(dict({"at": 1.0, "tree": tree, "session": SID, "agent": HELPER,
                            "entries": entries, "line": "make check", "cwd": "/t", "act": act},
                           **over))


def _fill(tree, rows):
    """The tree's log holding `rows`, each a list of entries or a raw text."""
    p = _log(tree)
    p.parent.mkdir(parents=True, exist_ok=True)
    real = os.path.realpath(tree)
    p.write_text("".join((r if isinstance(r, str) else _line(r, tree=real)) + "\n" for r in rows))
    return p


def _judged(tree):
    """Twenty lines that hit each entry of LIST."""
    return _fill(tree, [["make *"]] * 19 + [["go test ./..."]])


def _lines(p):
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


@pytest.fixture
def tree(tmp_path):
    t = tmp_path / "trees" / "alpha"
    t.mkdir(parents=True)
    return t


# ---- line 1, H2: a telling is logged ---------------------------------------------------------

def test_h2_log_a_telling_is_logged(tree):
    _session("refuse", tree, read=0)
    cmd = "make check && go test ./... && make lint ARG=" + "y" * 400
    assert call(cmd, cwd=str(tree)) == TOLD
    p = _log(tree)
    (d,) = _lines(p)
    assert set(d) == KEYS and d["act"] == "told" and d["entries"] == LIST
    assert d["line"] == cmd[:300] and d["tree"] == os.path.realpath(tree)
    assert d["session"] == SID and d["agent"] == HELPER and d["cwd"] == str(tree)
    assert stat.S_IMODE(p.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(p.stat().st_mode) == 0o600


# ---- line 2, H1: one tree, one log -----------------------------------------------------------

def test_h1_tree_one_log_for_one_tree(tree, tmp_path):
    link = tmp_path / "link-alpha"
    link.symlink_to(tree)
    other = tmp_path / "trees" / "beta"
    other.mkdir()
    _session("refuse", tree, sid="hw9-session-000a")
    _session("refuse", link, sid="hw9-session-000b")
    _session("refuse", other, sid="hw9-session-000c")
    for sid in ("hw9-session-000a", "hw9-session-000b", "hw9-session-000c"):
        assert call("make check", sid=sid) == TOLD
    assert [d["session"] for d in _lines(_log(tree))] == ["hw9-session-000a", "hw9-session-000b"]
    assert [d["session"] for d in _lines(_log(other))] == ["hw9-session-000c"]
    assert len(list(_log(tree).parent.iterdir())) == 2


# ---- line 3, H1: no tree, no hit, the main thread, allow -------------------------------------

def test_h1_none_logs_nothing(tree):
    _session("refuse", tree, request=False)
    assert call("make check") == TOLD
    _session("refuse", tree)
    assert call("echo make check") == {}
    assert call("make check", agent=None) == {}
    _session("allow", tree)
    assert call("make check") == {}
    assert not (resolver.state_dir(os.environ) / "heavy").exists()


# ---- line 4, H4: the key ---------------------------------------------------------------------

@pytest.fixture
def world(tmp_path):
    home, repo, state = tmp_path / "home", tmp_path / "repo", tmp_path / "state"
    for d in (home, repo, state):
        d.mkdir()
    env = {"HOME": str(home), "XDG_STATE_HOME": str(state)}

    def put(body):
        p = repo / ".claude/agentik/config.yaml"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    return env, repo, put


def test_h4_key_resolves_from_a_layer(world):
    env, repo, put = world
    put("session:\n  helpers:\n    wait: refuse\n    heavy: [make *]\n    heavy_read: 20\n")
    assert resolve(repo, "hw9", env).sections["session"]["helpers"] == {
        "wait": "refuse", "heavy": ["make *"], "heavy_read": 20}


@pytest.mark.parametrize("value", ["true", "1.5", "'20'", "-1"])
def test_h4_key_a_bad_value_is_refused(world, value):
    env, repo, put = world
    put(f"session:\n  helpers:\n    wait: refuse\n    heavy_read: {value}\n")
    with pytest.raises(ResolveError,
                       match=r"helpers\.heavy_read must be a whole number of 0 or more"):
        resolve(repo, "hw9", env)


def test_h4_key_has_its_type_and_summary():
    assert "heavy_read" in resolver.HELPERS_KEYS
    assert plug.TYPES["helpers.heavy_read"] == "integer"
    assert len(plug.SUMMARIES["helpers.heavy_read"]) < 100


# ---- line 5, H5: a judged tree refuses -------------------------------------------------------

def test_h5_refused_over_a_judged_log(tree):
    _session("refuse", tree, read=20)
    p = _judged(tree)
    assert call("go test ./... && make check") == refused("make *")
    d = _lines(p)
    assert len(d) == 21 and d[-1]["act"] == "refused" and d[-1]["entries"] == LIST


# ---- line 6, H3: near a judgment, told -------------------------------------------------------

NEAR = {
    "19 of 19": (19, [["make *"]] * 18 + [["go test ./..."]], LIST),
    "20 over 19": (20, [["make *"]] * 18 + [["go test ./..."]], LIST),
    "hit at 21": (20, [["make *"]] * 20 + [["go test ./..."]], LIST),
    "added after": (20, [["make *"]] * 19 + [["go test ./..."]], LIST + ["cargo test*"]),
    "line 7 spoilt": (20, [["make *"]] * 6 + ["{not json"] + [["make *"]] * 12
                      + [["go test ./..."]], LIST),
    # review 1 F7: a JSON line without H2's keys, or with entries that are no strings, at 20
    "line 20 keyless": (20, [["make *"]] * 19 + ['{"entries": ["go test ./..."]}'], LIST),
    "line 20 not strings": (20, [["make *"]] * 19 + [_line([1, "go test ./..."])], LIST),
}


@pytest.mark.parametrize("case", sorted(NEAR))
def test_h3_near_is_told_and_logged(tree, case):
    n, rows, heavy = NEAR[case]
    _session("refuse", tree, heavy=heavy, read=n)
    p = _fill(tree, rows)
    assert call("make check") == TOLD
    lines = p.read_text().splitlines()
    assert len(lines) == len(rows) + 1 and json.loads(lines[-1])["act"] == "told"


def test_h3_near_the_judgment_is_pure():
    good = [_line(["make *"])] * 19 + [_line(["go test ./..."])]
    assert hooks.heavy_judged(good, 20, LIST, "/t") is None
    assert hooks.heavy_judged(good, 25, LIST, "/t") == "the log holds 20 lines, under 25"
    assert hooks.heavy_judged(good, 19, LIST, "/t") == "helpers.heavy_read is 19, under 20"
    assert hooks.heavy_judged(good[:6] + ["x"] + good[7:], 20, LIST, "/t") == (
        "line 7 does not parse")                       # review 2 H1, as at a7c05330
    other = _line(["make *"], tree="/elsewhere")
    assert hooks.heavy_judged(good[:6] + [other] + good[7:], 20, LIST, "/t") == (
        "the first 20 lines hold 19 tellings, under 20")
    assert hooks.heavy_judged(good, 20, LIST + ["b*"], "/t") == (
        "b* is hit in none of the first 20 lines")
    assert hooks.heavy_judged(None, 20, LIST, "/t") == "the log is unreadable"
    assert hooks.heavy_judged([], 20, LIST, "/t") == "the log holds 0 lines, under 20"
    assert hooks.heavy_judged(good, 20, LIST, "/elsewhere") == (
        "the first 20 lines hold 0 tellings, under 20")


# ---- review 1 G1, review 2 H1 and H2: what a line of the log is -----------------------------
# A line that does not parse with H2's keys and the writer's types leaves the list unjudged
# (H3, as at a7c05330); a whole line that is not this tree's telling is skipped; a line of this
# tree is a telling, and only its entries in the list as it stands hit.

UNPARSED = {
    "the review's probe": json.dumps({"at": "x", "tree": "/elsewhere", "session": 7, "agent": None,
                                      "entries": ["go test ./..."], "line": None, "cwd": 3,
                                      "act": "bogus"}),
    "at a string": {"at": "x"},
    "at a bool": {"at": True},
    "session a number": {"session": 7},
    "agent null": {"agent": None},
    "line null": {"line": None},
    "cwd a number": {"cwd": 3},
    "entries empty": {"entries": []},
    "torn": "TORN",
    "blank": "",
}
SKIPPED = {
    "another tree": {"tree": "/elsewhere"},
    "a foreign act": {"act": "bogus"},
}
FOREIGN = dict(UNPARSED, **SKIPPED)


def _foreign(tree, case):
    v = FOREIGN[case]
    if isinstance(v, str):
        whole = _line(["go test ./..."], tree=os.path.realpath(tree))
        return whole[:len(whole) // 2] if v == "TORN" else v
    over = dict(v)
    entries = over.pop("entries", ["go test ./..."])
    return _line(entries, tree=over.pop("tree", os.path.realpath(tree)), **over)


@pytest.mark.parametrize("case", sorted(FOREIGN))
def test_g1_a_foreign_line_brings_no_refusal(tree, case):
    _session("refuse", tree, read=20)
    p = _fill(tree, [["make *"]] * 19 + [_foreign(tree, case)])
    assert call("make check") == TOLD
    assert json.loads(p.read_text().splitlines()[-1])["act"] == "told"


@pytest.mark.parametrize("case", sorted(SKIPPED))
def test_g1_a_foreign_line_is_not_counted(tree, case, monkeypatch):
    """A whole line that is not this tree's telling is skipped, not counted: twenty tellings
    around it in the first 21 lines still judge the tree, and `heavy` names it."""
    _session("refuse", tree, read=21)
    _fill(tree, [["make *"]] * 4 + [_foreign(tree, case)] + [["make *"]] * 15
          + [["go test ./..."]])
    assert call("make check") == refused("make *")
    rc, out, _ = _cli(["heavy"], SID, monkeypatch)
    assert rc == 0 and "read: 21, judged" in out.splitlines()
    assert "not counted: line 5" in out.splitlines()
    assert "make *: 19 in the first 21, 20 in all" in out.splitlines()


@pytest.mark.parametrize("case", sorted(UNPARSED))
def test_h1_a_line_that_does_not_parse_leaves_the_list_unjudged(tree, case, monkeypatch):
    """Review 2 H1: twenty tellings around a line that does not parse are told, never refused,
    and `heavy` names the line as a7c05330 did."""
    _session("refuse", tree, read=21)
    _fill(tree, [["make *"]] * 4 + [_foreign(tree, case)] + [["make *"]] * 15
          + [["go test ./..."]])
    assert call("make check") == TOLD
    rc, out, _ = _cli(["heavy"], SID, monkeypatch)
    assert rc == 0 and "read: 21, not judged: line 5 does not parse" in out.splitlines()
    assert "not counted: line 5" in out.splitlines()


# The reviewer's probes of review 2 (F1 to F3), each red at 64e19a2c where it says so.
TORN = '{"at": 1.0, "tree": "/t", "sess'
PADS = {"torn": lambda t: TORN, "blank": lambda t: "",
        "foreign_tree": lambda t: _line(["make *"], tree="/elsewhere-tree"),
        "bogus_act": lambda t: _line(["make *"], tree=os.path.realpath(t), act="bogus")}


@pytest.mark.parametrize("pad", sorted(PADS))
def test_r2_pad_inside_n_refuses(tree, pad):
    """N 21 over 21 lines, line 7 no telling, the other 20 tellings hit each entry: a torn or
    blank line leaves the list unjudged (told); another tree's line or a foreign act is skipped
    and the twenty judge as they would alone (refused, as over the twenty at N 20)."""
    rows = [["make *"]] * 6 + [["make *"]] * 13 + [["go test ./..."]]
    _session("refuse", tree, read=20)
    _fill(tree, rows)
    alone = call("make check")
    assert alone == refused("make *")
    _session("refuse", tree, read=21)
    _fill(tree, rows[:6] + [PADS[pad](tree)] + rows[6:])
    assert call("make check") == (TOLD if pad in ("torn", "blank") else alone)


def test_r2_torn_last_line_counts_as_a_line(tree):
    """20 tellings then a torn last line without newline (a write cut short); N 21: told."""
    _session("refuse", tree, read=21)
    p = _fill(tree, [["make *"]] * 19 + [["go test ./..."]])
    with open(p, "a") as f:
        f.write(TORN)
    assert call("make check") == TOLD


def test_r2_list_shrunk(tree):
    """Review 2 H2: the list drops `go test ./...` after the mark; still refused."""
    _session("refuse", tree, heavy=["make *"], read=20)
    _fill(tree, [["make *"]] * 19 + [["go test ./..."]])
    assert call("make check") == refused("make *")


def test_r2_list_shrunk_both_entries(tree):
    """Lines naming both entries; the list drops one: each line counts, `make *` hits."""
    _session("refuse", tree, heavy=["make *"], read=20)
    _fill(tree, [["make *", "go test ./..."]] * 25)
    assert call("make check") == refused("make *")


def test_r2_not_counted_line_bound(tree, monkeypatch):
    """Review 2 H3: N 5000 over 5000 torn lines; the `not counted` line within HEAVY_LINE,
    `--json` naming HEAVY_AFTER lines and counting the rest."""
    _session("refuse", tree, read=5000)
    _fill(tree, [TORN] * 5000)
    rc, out, _ = _cli(["heavy"], SID, monkeypatch)
    nc = [x for x in out.splitlines() if x.startswith("not counted: ")]
    assert len(nc) == 1 and nc[0].startswith("not counted: line 1, line 2, ")
    assert nc[0].endswith(" more") and len(nc[0]) <= hooks.HEAVY_LINE
    shown = nc[0].count("line ")
    assert nc[0].endswith(f" and {5000 - shown} more")
    assert max(len(x) for x in out.splitlines()) <= 640
    rc, js, _ = _cli(["heavy", "--json"], SID, monkeypatch)
    d = json.loads(js)
    assert d["not_counted"] == list(range(1, hooks.HEAVY_AFTER + 1))
    assert d["not_counted_more"] == 5000 - hooks.HEAVY_AFTER and len(js) < 4096


# ---- lines 7 and 8: `say`, and a wait clause first -------------------------------------------

def test_h5_say_tells_over_a_judged_log(tree):
    _session("say", tree, read=20)
    p = _judged(tree)
    assert call("make check") == TOLD and _lines(p)[-1]["act"] == "told"


def test_h5_wait_first_denies_as_at_the_pin(tree):
    _session("refuse", tree, read=20)
    p = _judged(tree)
    before = p.read_text()
    out = call("make check", background=True)
    assert out["hookSpecificOutput"]["permissionDecisionReason"] == (
        f"agentik-session: an agent is never the wait (a background shell). {RULE}")
    assert out["systemMessage"] == "agentik-session: denied a helper's wait."
    assert p.read_text() == before


# ---- line 9: a gate line is no heavy run -----------------------------------------------------

@pytest.mark.parametrize("cmd", [
    "agentik session gate run /tmp/wt-alpha --label r -- make check",
    "agentik session gate run /tmp/wt-alpha --label r --within 100 -- /bin/sh -c "
    "'make stamp > /tmp/r-stamp-1.log 2>&1'"])
def test_h5_gate_line_passes_untold(tree, cmd):
    _session("refuse", tree, heavy=["make *"], read=20)
    p = _fill(tree, [["make *"]] * 20)
    before = p.read_text()
    assert call(cmd) == {} and p.read_text() == before


# ---- line 10: a fault passes -----------------------------------------------------------------

@pytest.mark.parametrize("kind", ["folder", "fifo", "unreadable", "symlink"])
def test_h5_fault_passes(tree, kind, tmp_path):
    _session("refuse", tree, read=20)
    p = _log(tree)
    p.parent.mkdir(parents=True, exist_ok=True)
    outside = tmp_path / "outside.jsonl"
    if kind == "folder":
        p.mkdir()
    elif kind == "fifo":
        os.mkfifo(p)
    elif kind == "symlink":                 # review 1 F8: a judged log behind a symlink
        _judged(tree).rename(outside)
        p.symlink_to(outside)
        before = outside.read_text()
    else:
        _judged(tree)
        p.chmod(0)
    try:
        assert call("make check") == TOLD
    finally:
        if kind == "unreadable":
            p.chmod(0o600)
    if kind == "symlink":
        assert outside.read_text() == before


# ---- review 1 G3: a telling is never written outside the state root -------------------------

@pytest.mark.parametrize("kind", ["symlink", "file"])
def test_g3_the_folder_is_the_state_roots(tree, kind, tmp_path):
    """`<state>/heavy` a symlink to a folder outside the root that holds a judged log: no line
    is written there and nothing is refused on it; a regular file there: told, never raised."""
    _session("refuse", tree, read=20)
    folder = resolver.state_dir(os.environ) / "heavy"
    folder.parent.mkdir(parents=True, exist_ok=True)
    outside = tmp_path / "outside-heavy"
    if kind == "symlink":
        p = _judged(tree)
        p.parent.rename(outside)
        folder.symlink_to(outside)
        before = {f.name: f.read_text() for f in outside.iterdir()}
    else:
        folder.write_text("")
    assert call("make check") == TOLD
    if kind == "symlink":
        assert {f.name: f.read_text() for f in outside.iterdir()} == before
    else:
        assert folder.read_text() == ""


# ---- line 11, H2: the cap --------------------------------------------------------------------

@pytest.mark.parametrize("size,grows", [(2 * 1024 * 1024 - 1, True), (2 * 1024 * 1024, False),
                                        (2 * 1024 * 1024 + 1, False)])
def test_h2_cap_appends_nothing(tree, size, grows):
    """review 1 F2: a log at exactly 2 MiB takes nothing, and at one byte each side."""
    _session("refuse", tree)
    p = _log(tree)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * size)
    assert call("make check") == TOLD and (p.stat().st_size > size) is grows
    after = p.stat().st_size
    if grows:
        assert after > 2 * 1024 * 1024
        assert call("make check") == TOLD and p.stat().st_size == after


# ---- line 12, H6: the read -------------------------------------------------------------------

def _cli(argv, env_sid=None, monkeypatch=None):
    if env_sid:
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", env_sid)
    else:
        monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = cli.main(argv)
    return rc, out.getvalue(), err.getvalue()


def test_h6_read_prints_the_log(tree, monkeypatch):
    _session("refuse", tree, read=20)
    real = os.path.realpath(tree)
    p = _fill(tree, [["make *"]] * 19 + [["go test ./..."]] + [["make *"]] * 3
              + [_line(["make *"], tree=real, line="make \x1b[2Jcheck\x07"),   # review 1 F8
                 _line(["make *"], tree=real, line="make " + "z" * 2000),      # review 1 F5
                 "{torn \x1b" + "q" * 400])
    rc, out, _ = _cli(["heavy"], SID, monkeypatch)
    assert rc == 0
    lines = out.splitlines()
    assert lines[0] == f"tree: {real}"
    assert lines[1] == f"log: {p}, 26 lines"
    assert lines[2] == "read: 20, judged"
    assert "make *: 19 in the first 20, 24 in all" in lines
    assert "go test ./...: 1 in the first 20, 1 in all" in lines
    assert lines[-6:-3] == [f"  {k} told make *: make check" for k in (21, 22, 23)]
    assert lines[-3] == "  24 told make *: make ?[2Jcheck?"
    assert lines[-2] == "  25 told make *: make " + "z" * 295
    assert lines[-1] == "  26 not counted: {torn ?" + "q" * 293
    assert not any(ch in out for ch in "\x1b\x07")
    rc, out, _ = _cli(["heavy", "--json"], SID, monkeypatch)
    d = json.loads(out)
    assert rc == 0 and d["schema"] == "agentik.session.heavy/1" and d["judged"] is True
    assert d["lines"] == 26 and d["read"] == 20 and len(d["after"]) == 6
    assert d["entries"] == [{"pattern": "make *", "read": 19, "all": 24},
                            {"pattern": "go test ./...", "read": 1, "all": 1}]
    assert len(d["after"][4]["line"]) == 300 and d["after"][5]["counted"] is False


def test_h6_read_every_line_is_printable(tree, tmp_path, monkeypatch):
    """review 1 F4: a control character in the tree's path, or in an entry, is printed as `?`."""
    odd = tmp_path / "trees" / "be\x1bta"
    odd.mkdir()
    _session("refuse", odd, heavy=["make \x07*"], read=20)
    rc, out, _ = _cli(["heavy"], SID, monkeypatch)
    assert rc == 0 and out.startswith(f"tree: {os.path.realpath(tmp_path)}/trees/be?ta\n")
    assert "\x1b" not in out and "\x07" not in out and "make ?*: 0 in the first 20" in out


def test_h6_no_log_yet_and_unreadable_differ(tree, monkeypatch):
    """review 1 F6: a tree with no log yet holds 0 lines; a log that cannot be read is unreadable."""
    _session("refuse", tree, read=20)
    for made in (False, True):              # no folder yet, then a folder with no log in it
        if made:
            _log(tree).parent.mkdir(parents=True)
        rc, out, _ = _cli(["heavy"], SID, monkeypatch)
        assert rc == 0 and "read: 20, not judged: the log holds 0 lines, under 20" in (
            out.splitlines())
    p = _judged(tree)
    p.chmod(0)
    try:
        rc, out, _ = _cli(["heavy"], SID, monkeypatch)
    finally:
        p.chmod(0o600)
    assert rc == 0 and "read: 20, not judged: the log is unreadable" in out.splitlines()


def test_h6_read_not_judged_says_why(tree, monkeypatch):
    _session("refuse", tree)
    _fill(tree, [["make *"]] * 50)
    rc, out, _ = _cli(["heavy"], SID, monkeypatch)
    assert rc == 0
    assert "read: 0, not judged: helpers.heavy_read is 0, under 20" in out.splitlines()
    assert len([x for x in out.splitlines() if x.startswith("  ")]) == 40


def test_h6_read_no_session_exits_1(tree, monkeypatch):
    rc, out, err = _cli(["heavy"], None, monkeypatch)
    assert rc == 1 and out == "" and len(err.strip().splitlines()) == 1
    _session("refuse", tree, request=False)
    rc, out, err = _cli(["heavy"], SID, monkeypatch)
    assert rc == 1 and out == "" and len(err.strip().splitlines()) == 1
