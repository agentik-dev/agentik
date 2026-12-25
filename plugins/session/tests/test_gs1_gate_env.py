"""gs1-gate-env: a gate entry holds no secret. A name that reads as a secret's and a value of a
known token shape are withheld from the entry and the job, the check's proof reads the caller
the same way, and `gate show` prints an entry with no value. Every value here is made up, put
together from parts so that no scan reads one as real, and every queue, runner and repo is
under the test's temp roots."""
import hashlib
import json
import os

import pytest

from agentik_runner.land import GRAFTS, NO_REPLACE
from claude_session import cli, gate, land, resolver, unattended

from test_gate import World
from test_nw5_check_proof import box, git, run                  # noqa: F401  (box: the fixture)
from test_sq4_tree_proof import forward, pub, publish_, pushed   # noqa: F401  (pub: the fixture)
from test_ss1_check_reuse import (COLOR, DENY, EMPTY, GH_REMOTE, SECRET_COUNTS, SK_REMOTE, TOKEN,
                                  _barrier, _group)

A40 = "Aa1" * 13 + "Z"
GHP = "gh" + "p_" + A40
MADE = {"GH_TOKEN": "made-up-one-7181", "CLAUDE_CODE_MESSAGING_TOKEN": "made-up-two-7182",
        "X_API_KEY": "made-up-three-7183", "INNOCENT": GHP}
STAY = {"SOPS_AGE_KEY_FILE": "/made/up/keys.txt", "SSH_AUTH_SOCK": "/made/up/agent.sock",
        "TOKENIZERS_PARALLELISM": "false"}
NAMES = sorted(MADE)


def digest(v):
    return hashlib.sha256(v.encode()).hexdigest()[:16]


def held_nowhere(root, values=tuple(MADE.values())):
    """No file under the state root, dot files and locks counted, holds a value or its digest;
    the number of files read."""
    n = 0
    for d, _, files in os.walk(root):
        for f in files:
            data = open(os.path.join(d, f), "rb").read()
            n += 1
            for v in values:
                assert v.encode() not in data, f
                assert digest(v).encode() not in data, f
    return n


def entry(root, gid):
    return json.loads((gate._queue(root) / f"{gid}.json").read_text())


def put(w, env, **kw):
    return gate.enqueue(w.root, str(w.repo), ["a", "x"], env, [], 5400, "", None, w.t, **kw)


# ---- G1: the one function ------------------------------------------------------------------

@pytest.mark.parametrize("name", [
    "GH_TOKEN", "gh_token", "CLAUDE_CODE_OAUTH_TOKEN", "TOKEN", "TOKEN_A", "APP_SECRET",
    "SECRET_B", "SMTP_PASSWORD", "A_PASSWD", "KEY_PASSPHRASE", "A_CREDENTIAL", "A_CREDENTIALS",
    "A_APIKEY", "X_API_KEY", "API_KEY", "AWS_ACCESS_KEY_ID", "DEPLOY_PRIVATE_KEY",
    "SECRET_KEY_BASE", "AWS_SECRET_ACCESS_KEY", "Anthropic_Api_Key",
    "DB_PASS", "db_pass", "MYSQL_PWD"])                 # the last three: found in use
def test_g1_a_name_that_reads_as_a_secrets(name):
    assert gate.withheld(name, "x") is True and gate.withheld(name) is True
    for end in ("_FILE", "_PATH", "_DIR", "_SOCK", "_file"):
        assert gate.withheld(name + end, "/made/up") is False


@pytest.mark.parametrize("name", [
    "SOPS_AGE_KEY_FILE", "SSH_AUTH_SOCK", "PATH", "TOKENIZERS_PARALLELISM", "SOPS_AGE_KEY",
    "SIGN_KEY", "MAX_THINKING_TOKENS", "PWD", "OLDPWD", "PASS", "PASS_A", "COMPASS", "KEYBOARD",
    "MY_TOKENISER", "KEY_API", "API_B_KEY", "SECRETARY", "CLAUDE_CODE_SESSION_ID",
    gate.JOB_MARK, gate.CHAIN_VAR, land.FRESH, *gate.MAKE_ENV, *gate.GRANT_ENV, "HOME", ""])
def test_g1_a_name_that_stays(name):
    assert gate.withheld(name, "/usr/bin:/bin") is False and gate.withheld(name) is False


AT = chr(64)                        # put in by hand, so no line of this file reads as an address
URL = "://made"


@pytest.mark.parametrize("value", [
    *("gh" + c + "_" + A40 for c in "pousr"), "github" + "_pat_" + A40 + "_" + A40,
    "gh" + "s_12345_eyJ0.eyJp.c2ln" + A40, "sk-" + "ant-api03-" + A40, "xox" + "b-123456789012-x",
    "AK" + "IA" + "Z" * 16, "-----BEGIN " + "OPENSSH PRIVATE KEY-----\nx",
    "-----BEGIN " + "PRIVATE KEY-----", "-----BEGIN " + "PGP PRIVATE KEY BLOCK-----",
    "https" + URL + ":pw" + AT + "example.invalid/x", "redis" + "://:pw" + AT + "example.invalid",
    "a,postgres" + URL + ":p" + AT + "w" + AT + "db.invalid/x b", "Bearer gh" + "p_" + A40,
    "AGE-SECRET-" + "KEY-1" + "Q" * 20])
def test_g1_a_value_of_a_known_shape(value):
    for name in ("INNOCENT", "A_FILE", "A_PATH", "SOPS_AGE_KEY"):
        assert gate.withheld(name, value) is True


@pytest.mark.parametrize("value", [
    "", "/usr/bin:/bin", "ghp_", "ghp_short", "ghostly_" + A40, "task-" + "ant-farm-of-things",
    "https://example.invalid:8080/a" + AT + "b", "https://example.invalid/a:b" + AT + "c",
    "git" + AT + "example.invalid:x/y",
    "ssh://git" + AT + "example.invalid:22/x", "https://user" + AT + "example.invalid",
    "-----BEGIN CERTIFICATE-----",
    "AKIA", "xoxo-hugs", 7, None])
def test_g1_a_value_that_stays(value):
    assert gate.withheld("INNOCENT", value) is False


def test_g1_the_split_keeps_order_and_sorts_the_names():
    env = {"Z": "1", **MADE, **STAY, "A": "2"}
    assert gate.split_env(env) == ({"Z": "1", **STAY, "A": "2"}, NAMES)
    assert gate.split_env({}) == ({}, [])


# ---- G2: the entry, the requeue, the job ---------------------------------------------------

def test_g2_an_entry_and_its_requeue_hold_no_value(tmp_path):
    w = World(tmp_path)
    e = put(w, {"PATH": "/bin", **MADE, **STAY})
    on = entry(w.root, e["id"])
    assert on["env"] == {"PATH": "/bin", **STAY} and on["withheld"] == NAMES and on == e
    r = gate._requeue(w.root, on, 50.0)
    on2 = entry(w.root, r["id"])
    assert on2["env"] == on["env"] and on2["withheld"] == NAMES
    assert held_nowhere(tmp_path) >= 3
    assert set(gate.grant_env(on)) == {"PATH", *STAY, gate.JOB_MARK, *gate.GRANT_ENV,
                                       NO_REPLACE, GRAFTS,  # update 19 Part 1.2 (a)
                                       "GIT_ADVICE"}  # s2-gate-graft-advice R1


def test_g2_an_entry_with_nothing_withheld_keeps_the_pins_keys(tmp_path):
    w = World(tmp_path)
    e = put(w, {"PATH": "/bin", **STAY})
    assert list(e) == [*gate.ENTRY_KEYS, *gate.CLASS_KEYS]
    assert "withheld" not in gate._requeue(w.root, e, 50.0)


def test_g2_an_older_entrys_rerun_holds_no_value(tmp_path):
    w = World(tmp_path)
    e = put(w, {"PATH": "/bin"})
    e["env"].update(MADE)                                       # as an older plugin wrote it
    e["withheld"] = ["B_TOKEN", 7]
    r = gate._requeue(w.root, e, 50.0)
    assert r["env"] == {"PATH": "/bin"} and r["withheld"] == sorted([*MADE, "B_TOKEN"])
    held_nowhere(tmp_path)
    for odd in (None, ["x"]):                                   # no mapping: carried as it was
        assert gate._requeue(w.root, {**e, "env": odd}, 50.0)["env"] == odd


def test_g2_the_job_runs_without_them_and_the_rest_reach_it(box, monkeypatch):
    for k, v in {**MADE, **STAY}.items():
        monkeypatch.setenv(k, v)
    rc, out, err = run("gate", "run", str(box.path), "--", "/usr/bin/env")
    assert rc == 0, err
    gid = out.split()[1]
    log = (gate.entry_dir(box.root, gid) / "log").read_text()
    names = {ln.split("=", 1)[0] for ln in log.splitlines()} & {*STAY, "PATH", *MADE}
    assert names == {*STAY, "PATH"}
    assert json.loads(gate.result_path(box.root, gid).read_text())["exit"] == 0
    assert held_nowhere(box.root) >= 3


def test_g2_a_check_and_a_landing_leave_no_value(box, monkeypatch):
    for k, v in {**MADE, **STAY}.items():
        monkeypatch.setenv(k, v)
    seen = []
    real = gate._write_private
    monkeypatch.setattr(gate, "_write_private", lambda p, text: (seen.append(text),
                                                                 real(p, text))[1])
    gid = box.check()
    assert box.record(gid)["exit"] == 0 and not set(box.record(gid)["env"]) & set(MADE)
    assert "SOPS_AGE_KEY_FILE" in box.record(gid)["env"]
    rc, out, err = box.land("--fresh")
    assert rc == 0, err
    assert held_nowhere(box.root) >= 4 and len(seen) > 4
    assert not any(v in t or digest(v) in t for t in seen for v in MADE.values())


# ---- G3: the proof -------------------------------------------------------------------------

def test_g3_a_publish_with_a_token_in_the_caller_takes_the_record(pub, monkeypatch):
    for k, v in MADE.items():
        monkeypatch.setenv(k, v)
    pub.check()
    s = forward(pub)
    rc, out, err = publish_(pub)
    assert rc == 0 and pushed(pub, s, out, err), err


def test_g3_a_token_gone_or_new_since_the_check_voids_nothing(pub, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", MADE["GH_TOKEN"])
    pub.check()
    s = forward(pub)
    monkeypatch.delenv("GH_TOKEN")
    monkeypatch.setenv("X_API_KEY", MADE["X_API_KEY"])
    rc, out, err = publish_(pub)
    assert rc == 0 and pushed(pub, s, out, err), err


def test_g3_a_landing_takes_the_check_queued_with_a_token(box, monkeypatch):
    for k, v in MADE.items():
        monkeypatch.setenv(k, v)
    gid = box.check()
    rc, out, err = box.land()
    assert rc == 0 and out.endswith(", check %s\n" % gid), err
    assert box.count() == 1


def test_g3_a_record_from_before_the_change_is_not_voided_by_it(pub, monkeypatch):
    """Such a record digests the withheld names: one withheld by its name is not compared; one
    withheld by its value alone is compared with the caller's own value, as before."""
    monkeypatch.setenv("INNOCENT", MADE["INNOCENT"])
    gid = pub.check()
    old = {**pub.record(gid)["env"], "GH_TOKEN": digest("gone"), "INNOCENT": digest(GHP)}
    pub.rewrite(gid, env=old)
    assert land.kept_for_run(pub.root, str(pub.tree)) == (gid, "")
    pub.rewrite(gid, env={**old, "INNOCENT": digest("another")})
    got, why = land.kept_for_run(pub.root, str(pub.tree))
    assert got is None and why == "environment: INNOCENT differs"
    pub.rewrite(gid, env=old)
    s = forward(pub)
    rc, out, err = publish_(pub)
    assert rc == 0 and pushed(pub, s, out, err), err


def test_g3_a_name_that_is_not_withheld_still_voids(box, monkeypatch):
    monkeypatch.setenv("SIGN_KEY", "one")
    gid = box.check()
    monkeypatch.setenv("SIGN_KEY", "two")
    assert land.kept_for_run(box.root, str(box.tree)) == (None, "environment: SIGN_KEY differs")
    monkeypatch.setenv("SIGN_KEY", GHP)                 # plain at the check, a token now
    assert land.kept_for_run(box.root, str(box.tree)) == (None, "environment: SIGN_KEY differs")
    monkeypatch.setenv("SIGN_KEY", "one")
    assert land.kept_for_run(box.root, str(box.tree)) == (gid, "")


# ---- G4, G5: `gate show` -------------------------------------------------------------------

@pytest.fixture
def still(box, monkeypatch):
    """The box with no runner; a start of one by `show` is a failure."""
    monkeypatch.setattr(gate, "spawn_serve", lambda root, popen=None: False)
    for k, v in {**MADE, **STAY}.items():
        monkeypatch.setenv(k, v)
    return box


def tree_of(root):
    return {os.path.join(d, f): open(os.path.join(d, f), "rb").read()
            for d, _, fs in os.walk(root) for f in fs}


def show(box, gid, monkeypatch):
    before = tree_of(box.root)
    monkeypatch.setattr(gate, "spawn_serve", lambda root, popen=None: 1 / 0)
    rc, out, err = run("gate", "show", gid)
    same = tree_of(box.root) == before                          # read-only; no diff is printed
    assert same
    return rc, out, err


def test_g4_a_queued_entry_by_its_names(still, monkeypatch):
    gid = run("gate", "run", str(still.tree), "--label", "row", "--", "true")[1].split()[1]
    on = entry(still.root, gid)
    rc, out, err = show(still, gid, monkeypatch)
    doc = json.loads(out)
    assert (rc, err) == (0, "")
    names = doc.pop("env_names")
    assert names == sorted(on["env"]) and {*STAY, "PATH"} <= set(names)
    assert doc.pop("withheld") == NAMES and doc.pop("head") == still.sha
    assert doc == {k: v for k, v in on.items() if k not in ("env", "withheld")}
    assert not any(v in out for v in (*MADE.values(), *STAY.values(), os.environ["PATH"]))
    new = still.commit("more.txt", "x\n")                       # the head is read now
    assert json.loads(show(still, gid, monkeypatch)[1])["head"] == new


def test_g4_a_folder_that_is_gone_or_unreadable_has_no_head(still, monkeypatch):
    gone = still.tmp / "gone"
    gone.mkdir()
    gid = run("gate", "run", str(gone), "--", "true")[1].split()[1]
    gone.rmdir()
    assert json.loads(show(still, gid, monkeypatch)[1])["head"] is None
    p = gate._queue(still.root) / f"{gid}.json"
    monkeypatch.chdir(still.path)                               # never the cwd's head
    for odd in (None, "", 7):
        p.write_text(json.dumps({**json.loads(p.read_text()), "repo": odd}))
        assert json.loads(show(still, gid, monkeypatch)[1])["head"] is None


def test_g5_an_older_entry_is_shown_without_values_and_runs_as_before(box, monkeypatch):
    stub = gate.spawn_serve
    monkeypatch.setattr(gate, "spawn_serve", lambda root, popen=None: False)
    gid = run("gate", "run", str(box.path), "--", "/usr/bin/env")[1].split()[1]
    p = gate._queue(box.root) / f"{gid}.json"
    old = entry(box.root, gid)
    old["env"].update(MADE)
    old.pop("withheld", None)
    p.write_text(json.dumps(old))
    rc, out, _ = show(box, gid, monkeypatch)
    doc = json.loads(out)
    assert rc == 0 and set(doc["env_names"]) & set(MADE) == set(MADE) and doc["withheld"] == []
    assert "env" not in doc and not any(v in out for v in MADE.values())
    for odd in (None, ["x"]):                                   # an env that is no mapping
        p.write_text(json.dumps({**old, "env": odd}))
        assert json.loads(show(box, gid, monkeypatch)[1])["env_names"] == []
    p.write_text(json.dumps(old))
    stub(box.root)
    log = (gate.entry_dir(box.root, gid) / "log").read_text()
    assert {ln.split("=", 1)[0] for ln in log.splitlines()} & set(MADE) == set(MADE)


def test_g4_a_done_job_prints_its_result(box, monkeypatch):
    gid = run("gate", "run", str(box.path), "--", "true")[1].split()[1]
    want = json.loads(gate.result_path(box.root, gid).read_text())
    rc, out, err = show(box, gid, monkeypatch)
    assert (rc, err) == (0, "") and json.loads(out) == want
    # its result wins over an entry not yet dropped, and holds no `env` whoever wrote it
    (gate._queue(box.root) / f"{gid}.json").write_text(json.dumps({"id": gid, "env": MADE}))
    gate.result_path(box.root, gid).write_text(json.dumps({**want, "env": MADE}))
    assert json.loads(show(box, gid, monkeypatch)[1]) == want


def test_g4_an_id_or_a_root_it_does_not_know_exits_2_and_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, "spawn_serve", lambda root, popen=None: 1 / 0)
    root = resolver.state_dir(os.environ)
    (tmp_path / "x.json").write_text(json.dumps({"env": MADE}))
    for gid in ("20991231-000000-1", "x", "", "../../x", str(tmp_path / "x")):
        rc, out, err = run("gate", "show", gid)
        assert (rc, out) == (2, "") and "gate show: no gate " in err, gid
    assert not gate.gate_dir(root).exists()


def test_g4_the_verb_is_named_where_the_gates_verbs_are():
    from pathlib import Path
    top = Path(__file__).resolve().parents[1]
    for rel in ("RUNBOOK.md", "plugin/commands/gate.md", "plugin/skills/session/SKILL.md"):
        assert "gate show <id>" in (top / rel).read_text(), rel
    rc, out, _ = run("gate", "--help")
    assert rc == 0 and "|show|" in out and "    show " in out


# ---- review 1 ------------------------------------------------------------------------------

def group(*pairs):
    """git's counted group of `(key, value)` pairs, as the caller's environment holds it."""
    out = {"GIT_CONFIG_COUNT": str(len(pairs))}
    for n, (k, v) in enumerate(pairs):
        out.update({"GIT_CONFIG_KEY_%d" % n: k, "GIT_CONFIG_VALUE_%d" % n: v})
    return out


PLAIN = ("color.ui", "never")
HEADER = ("http.https" + "://example.invalid/.extraheader", "AUTHORIZATION: bearer " + GHP)
BY_KEY = ("url.https" + URL + ":pw" + AT + "example.invalid/.insteadOf", "made:")


def names_of(*ns, count=False):
    return sorted([f"GIT_CONFIG_{w}_{n}" for n in ns for w in ("KEY", "VALUE")]
                  + ["GIT_CONFIG_COUNT"] * count)


@pytest.mark.parametrize("pairs, left, gone", [
    ((HEADER,), (), (0,)), ((PLAIN, HEADER), (PLAIN,), (1,)), ((HEADER, PLAIN), (PLAIN,), (0,)),
    ((BY_KEY, PLAIN), (PLAIN,), (0,)), ((HEADER, BY_KEY), (), (0, 1)),
    ((PLAIN, HEADER, ("a.b", ""), BY_KEY, PLAIN), (PLAIN, ("a.b", ""), PLAIN), (1, 3)),
    ((PLAIN,) * 6 + (HEADER,) + (("c.d", "1"),) * 6, (PLAIN,) * 6 + (("c.d", "1"),) * 6, (6,))])
def test_r1_a_withheld_pair_goes_and_the_rest_is_renumbered(pairs, left, gone):
    more = {"A": "1", "GIT_CONFIG_GLOBAL": "/made/up", "GIT_CONFIG_KEY_77": "left.over"}
    assert gate.split_env({**more, **group(*pairs)}) == (
        {**more, **(group(*left) if left else {})}, names_of(*gone, count=not left))


def test_r1_a_half_whose_mate_is_missing_and_a_hole_of_the_callers_own():
    env = group(PLAIN, HEADER, PLAIN)
    del env["GIT_CONFIG_KEY_1"]                         # the token's mate is missing: it goes
    assert gate.split_env(env) == (group(PLAIN, PLAIN), ["GIT_CONFIG_VALUE_1"])
    env = group(HEADER, PLAIN, PLAIN)
    del env["GIT_CONFIG_VALUE_2"]                       # the caller's hole stays one
    want = group(PLAIN, PLAIN)
    del want["GIT_CONFIG_VALUE_1"]
    assert gate.split_env(env) == (want, names_of(0))
    env = {**group(HEADER, PLAIN), "GIT_CONFIG_COUNT": "4"}
    assert gate.split_env(env) == ({**group(PLAIN), "GIT_CONFIG_COUNT": "3"}, names_of(0))


@pytest.mark.parametrize("count", ["", "x", "-1", "1x", "0x2",
                                   pytest.param("9" * 5000, id="long"), "\u0662", None, 7])
def test_r1_a_count_that_is_no_number_is_left_as_it_was(count):
    env = {**group(PLAIN, HEADER), "GIT_CONFIG_COUNT": count}
    assert gate.split_env(env) == ({**group(PLAIN), "GIT_CONFIG_COUNT": count}, names_of(1))


def test_r1_a_count_git_reads_and_names_it_does_not():
    env = {**group(HEADER, PLAIN), "GIT_CONFIG_COUNT": " +2"}
    assert gate.split_env(env) == (group(PLAIN), names_of(0))
    env = {**group(PLAIN), "GIT_CONFIG_KEY_1": "k", "GIT_CONFIG_VALUE_1": GHP}  # not counted
    assert gate.split_env(env) == (group(PLAIN), names_of(1))
    odd = {"GIT_CONFIG_KEY_00": "k", "GIT_CONFIG_KEY_" + "9" * 5000: "k", "git_config_key_0": "k"}
    assert gate.split_env({**group(HEADER, PLAIN), **odd}) == ({**group(PLAIN), **odd}, names_of(0))
    env = {k: v for k, v in group(HEADER, PLAIN).items() if k != "GIT_CONFIG_COUNT"}
    assert gate.split_env(env) == ({k: env[k] for k in names_of(1)}, names_of(0))


@pytest.mark.parametrize("remotes", [("origin",), ("origin", "fork")])
@pytest.mark.parametrize("where", ["before", "between", "after", "all"])
def test_r1_the_push_barrier_reaches_the_job(box, monkeypatch, remotes, where):
    """The unattended child's barrier, with a token's pair before, between and after it."""
    if where == "before":
        env = unattended.push_deny(group(HEADER), list(remotes))        # as a child is given it
    else:
        deny = unattended.push_deny({}, list(remotes))
        pairs = [(deny["GIT_CONFIG_KEY_%d" % n], deny["GIT_CONFIG_VALUE_%d" % n])
                 for n in range(int(deny["GIT_CONFIG_COUNT"]))]
        ats = {"between": (1,), "after": (len(pairs),), "all": range(len(pairs), -1, -1)}[where]
        for at in ats:
            pairs.insert(at, HEADER)
        env = group(*pairs)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    for r in remotes:
        git(box.path, "remote", "add", r, str(box.tmp / "made-up-remote"))
    line = "; ".join("git config --get-all remote.%s.pushurl > %s/%s.out" % (r, box.out, r)
                     for r in remotes)
    line += "; env | grep -c -e extraheader -e AUTHORIZATION > %s/held; git status" % box.out
    rc, out, err = run("gate", "run", str(box.path), "--", "/bin/sh", "-c", line)
    gid = out.split()[1]
    assert rc == 0 and json.loads(gate.result_path(box.root, gid).read_text())["exit"] == 0
    assert [(box.out / (r + ".out")).read_text() for r in remotes] \
        == ["\nrelay-denies-push\n"] * len(remotes)
    assert (box.out / "held").read_text().strip() == "0"
    held_nowhere(box.root, (GHP, HEADER[1]))


def test_f1_a_group_with_nothing_withheld_stays_whole():
    env = {**group(PLAIN, ("a.b", "c")), **MADE, "GIT_CONFIG_PARAMETERS": "'a.b=" + GHP + "'"}
    assert gate.split_env(env) == (group(PLAIN, ("a.b", "c")),
                                   sorted([*NAMES, "GIT_CONFIG_PARAMETERS"]))


@pytest.fixture
def counted(box, monkeypatch):
    for k, v in group(PLAIN, HEADER).items():
        monkeypatch.setenv(k, v)
    return box


def test_f1_a_job_that_runs_git_is_green(counted):
    rc, out, err = run("gate", "run", str(counted.path), "--", "git", "status", "--short")
    assert rc == 0, err
    doc = json.loads(gate.result_path(counted.root, out.split()[1]).read_text())
    assert doc["exit"] == 0
    held_nowhere(counted.root, (GHP, HEADER[1]))


BARRIER = group(("remote.origin.pushurl", ""), ("remote.origin.pushurl", "relay-denies-push"))


def test_f1_a_check_is_queued_and_green(counted, monkeypatch):
    for k, v in unattended.push_deny(group(PLAIN, HEADER), ["origin"]).items():
        monkeypatch.setenv(k, v)
    rec = counted.record(counted.check())
    assert (rec["exit"], rec["clean"]) == (0, True)
    # ss1-...-2 R1: the entry renumbers once (the token's pair goes), the check once more (the
    # plain pair goes): the barrier's two pairs alone, from 0, digested.
    assert {k: v for k, v in rec["env"].items() if land.git_config_env(k)} \
        == {k: digest(v) for k, v in BARRIER.items()}
    held_nowhere(counted.root, (GHP, HEADER[1]))


def test_f1_a_landing_is_green(counted):
    rc, out, err = counted.land("--fresh")
    assert rc == 0, err
    held_nowhere(counted.root, (GHP, HEADER[1]))


def test_r1_the_proof_reads_the_group_as_the_job_did(box, monkeypatch):
    gid = box.check()
    bare = box.record(gid)["env"]

    def caller(*pairs):
        for k in group(*[PLAIN] * 4):
            monkeypatch.delenv(k, raising=False)
        for k, v in (group(*pairs) if pairs else {}).items():
            monkeypatch.setenv(k, v)
        return land.kept_for_run(box.root, str(box.tree))

    def rec(*pairs):
        box.rewrite(gid, env={**bare, **{k: digest(v) for k, v in group(*pairs).items()}}
                    if pairs else bare)

    def void(name):
        return None, "environment: GIT_CONFIG_%s differs" % name
    assert caller(HEADER) == caller(PLAIN) == caller(PLAIN, HEADER) == (gid, "")
    rec(PLAIN)                                          # old record digesting git config: refused
    assert caller(PLAIN) == caller(HEADER, PLAIN) == caller() == void("COUNT")
    rec(HEADER, PLAIN)
    assert caller(HEADER, PLAIN) == void("COUNT")
    rec(HEADER)
    assert caller(HEADER) == void("COUNT")

    # ss1-...-2 R2: the barrier's pairs compare as any name.
    def barred(*pairs):
        for k in group(*[PLAIN] * 4):
            monkeypatch.delenv(k, raising=False)
        for k, v in unattended.push_deny(group(*pairs) if pairs else {}, ["origin"]).items():
            monkeypatch.setenv(k, v)
        return land.kept_for_run(box.root, str(box.tree))
    box.rewrite(gid, env={**bare, **{k: digest(v) for k, v in BARRIER.items()}})
    assert barred() == barred(PLAIN, HEADER) == barred(HEADER) == (gid, "")
    assert caller() == caller(PLAIN) == void("COUNT")        # the record barred, the caller not
    box.rewrite(gid, env=bare)
    assert barred() == barred(PLAIN) == void("COUNT")        # the caller barred, the record not


REMOTES = ["xox" + "o-hugs-and-kisses", "gh" + "o_streams.and_more_here",
           "sk-" + "ant-farm-of-many-things", GHP]


@pytest.mark.parametrize("remote", ["made", *REMOTES])
def test_r2f1_the_push_barrier_of_a_remote_named_like_a_token(box, monkeypatch, remote):
    bare = box.tmp / "bare.git"
    git(box.tmp, "init", "-q", "--bare", str(bare))
    git(box.path, "remote", "add", remote, str(bare))
    for k, v in unattended.push_deny({}, [remote]).items():
        monkeypatch.setenv(k, v)
    rc, out, err = run("gate", "run", str(box.path), "--", "git", "push", remote,
                       "HEAD:refs/heads/probe")
    assert json.loads(gate.result_path(box.root, out.split()[1]).read_text())["exit"] == 128
    assert git(box.tmp, "--git-dir", str(bare), "for-each-ref").strip() == ""


@pytest.mark.parametrize("key", ["remote.%s.pushurl", "REMOTE.%s.PushURL", "remote.a.%s.b.pushurl"])
def test_r2f1_the_barriers_pairs_and_no_other_are_kept_whatever_their_text(key):
    key, denied = key % REMOTES[2], unattended.DENIED_PUSH_URL
    keep = group((key, ""), (key, denied))
    assert gate.split_env(keep) == (keep, [])
    assert gate.split_env(group(HEADER, (key, ""), BY_KEY, (key, denied))) == (keep, names_of(0, 2))
    for value in ("/made/up", denied + "x", denied.upper(), " ", GHP,
                  "https" + URL + ":pw" + AT + "a.invalid"):
        assert gate.split_env(group(PLAIN, (key, value))) == (group(PLAIN), names_of(1))
    env = group(PLAIN, (key, ""))
    del env["GIT_CONFIG_VALUE_1"]                       # half a pair is no barrier
    assert gate.split_env(env) == (group(PLAIN), ["GIT_CONFIG_KEY_1"])


@pytest.mark.parametrize("key", [
    "remote.%s.url", "remote.%s.pushurlx", "xremote.%s.pushurl", "branch.%s.pushurl",
    "remote.%s.pu\u017fhurl", "remote.%s.pushurl\n", "%s.pushurl"])
def test_r2f1_another_key_is_read_as_before(key):
    for value in ("", unattended.DENIED_PUSH_URL):
        assert gate.split_env(group((key % REMOTES[2], value), PLAIN)) \
            == (group(PLAIN), names_of(0))


def test_r2f1_a_token_as_the_value_under_the_barriers_key_is_withheld():
    for value in (GHP, "https" + URL + ":pw" + AT + "example.invalid/x"):
        assert gate.split_env(group(("remote.made.pushurl", value), PLAIN)) \
            == (group(PLAIN), names_of(0))
    plain = group(("remote.made.pushurl", "/made/up"))
    assert gate.split_env(plain) == (plain, [])


# ---- ss1-gate-links-reuse-noqueue-3, R1 and R2: the entry carries its caller's barrier -------

def gitgroup(env):
    return {k: v for k, v in env.items() if land.git_config_env(k)}


# R1's five inputs (review 3, B1), its reproduction 1, and the contrast: (caller, remotes).
CARRIED = {
    "long-count-two-remotes": (unattended.push_deny(_group(COLOR, count="12345678901"),
                                                    ["origin", GH_REMOTE]), ["origin", GH_REMOTE]),
    "sk-remote-alone": (unattended.push_deny({"GIT_CONFIG_COUNT": "9999999999"}, [SK_REMOTE]),
                        [SK_REMOTE]),
    "ten-digit-count-two-remotes": (unattended.push_deny({"GIT_CONFIG_COUNT": "9999999997"},
                                                         ["origin", GH_REMOTE]),
                                    ["origin", GH_REMOTE]),
    "token-count": (_group(EMPTY, DENY, count=SECRET_COUNTS[0]), ["origin"]),
    "url-count": (_group(EMPTY, DENY, count=SECRET_COUNTS[2]), ["origin"]),
    "contrast-4x": (_group(EMPTY, DENY, count="4x"), ["origin"]),
    # ss1-...-3 R3 (review 3, section S): a stale empty pair of the remote after its barrier.
    "stale-empty-pair-4x": ({**_group(*_barrier(GH_REMOTE), count="4x"),
                             "GIT_CONFIG_KEY_10000000000": f"remote.{GH_REMOTE}.pushurl",
                             "GIT_CONFIG_VALUE_10000000000": ""}, [GH_REMOTE]),
}
REPRODUCTION_1 = unattended.push_deny(_group(COLOR, count="12345678901"), ["origin"])


@pytest.mark.parametrize("case", [*CARRIED, "reproduction-1"])
def test_r1_an_entry_and_its_rerun_carry_the_callers_barrier(tmp_path, case):
    """ss1-...-3 R1: `enqueue` and `_requeue` read the barrier from the environment they are
    given, before `split_env` withholds, so the job's `barrier_pairs` reads the caller's."""
    caller, remotes = CARRIED.get(case, (REPRODUCTION_1, ["origin"]))
    want = land.barrier_pairs(caller)
    assert want == _group(*_barrier(*remotes))
    w = World(tmp_path)
    on = entry(w.root, put(w, {"PATH": "/bin", **caller})["id"])
    assert land.barrier_pairs(on["env"]) == want
    assert on.get("withheld", []) == gate.split_env({"PATH": "/bin", **caller})[1]
    again = entry(w.root, gate._requeue(w.root, on, 50.0)["id"])
    assert land.barrier_pairs(again["env"]) == want
    held_nowhere(tmp_path, tuple(SECRET_COUNTS))


def check_group(monkeypatch, env, tree):
    """The git group `check_env` reads in `tree` where this process's git config variables are
    `env`'s alone: what a caller under `env`, or a job whose entry's `env` it is, runs with."""
    for k in [k for k in os.environ if land.git_config_env(k)]:
        monkeypatch.delenv(k)
    for k, v in env.items():
        if land.git_config_env(k):
            monkeypatch.setenv(k, v)
    return gitgroup(land.check_env(str(tree), ()))


FIVE = [c for c in CARRIED if c not in ("contrast-4x", "stale-empty-pair-4x")]


@pytest.mark.parametrize("case", FIVE)
def test_r8_an_older_entrys_rerun_carries_the_callers_barrier(tmp_path, monkeypatch, case):
    """ss1-...-3 R8 (review 1, N1): an entry from before gs1-gate-env holds its caller's
    environment as given; `_requeue` passes it through `entry_env`, so the rerun's job reads
    the caller's barrier group, where `split_env` alone would lose it."""
    caller, remotes = CARRIED[case]
    w = World(tmp_path)
    e = put(w, {"PATH": "/bin"})
    e["env"] = {"PATH": "/bin", **caller}                       # as an older plugin wrote it
    (gate._queue(w.root) / f"{e['id']}.json").write_text(json.dumps(e))
    on = entry(w.root, e["id"])
    assert "withheld" not in on and on["env"] == {"PATH": "/bin", **caller}
    own = check_group(monkeypatch, caller, tmp_path)
    assert own == _group(*_barrier(*remotes))
    assert land.barrier_pairs(gate.split_env(on["env"])[0]) != own   # what the test tells apart
    again = entry(w.root, gate._requeue(w.root, on, 50.0)["id"])
    assert again["rerun_of"] == on["id"]
    assert check_group(monkeypatch, again["env"], tmp_path) == own
    text = (gate._queue(w.root) / f"{again['id']}.json").read_text()
    assert not [v for v in SECRET_COUNTS if v in text or digest(v) in text]


def _random_env(rng):
    remotes = ["origin", "fork", GH_REMOTE, SK_REMOTE]
    pairs = [*_barrier(*remotes), COLOR, TOKEN, ("REMOTE.origin.PushURL", "")]
    counts = [None, "0", "2", "4", "7", "13", " +4", "010", "4x", "", "9999999999",
              "12345678901", "00000000002", *SECRET_COUNTS]
    numbers = [str(n) for n in range(13)] + ["9999999999", "10000000000", "12345678901"]
    env = {"PATH": "/bin"}
    count = rng.choice(counts)
    if count is not None:
        env["GIT_CONFIG_COUNT"] = count
    for n in rng.sample(numbers, rng.randint(0, 8)):
        k, v = rng.choice(pairs)
        half = rng.random()
        if half > 0.1:
            env[f"GIT_CONFIG_KEY_{n}"] = k
        if half < 0.9 or half > 0.95:
            env[f"GIT_CONFIG_VALUE_{n}"] = v
    if rng.random() < 0.2:
        env["GIT_CONFIG_PARAMETERS"] = "'core.autocrlf=true'"
    return env


def test_r1_what_holds_for_every_environment():
    """ss1-...-3 R1, "What holds", over 3,000 seeded environments: the entry's barrier is the
    caller's, `barrier_pairs` of its own output is that output, nothing but the barrier's keys
    and values enters through it, no token's value is in the entry, and where the two readings
    agree the entry's `env` is `split_env`'s output."""
    import random
    rng, differ = random.Random(20261216), 0
    for _ in range(3000):
        env = _random_env(rng)
        kept, names = gate.split_env(env)
        got, got_names = gate.entry_env(env)
        carried = land.barrier_pairs(env)
        assert land.barrier_pairs(got) == carried, env
        assert land.barrier_pairs(carried) == carried, env
        assert got_names == names, env
        for k, v in carried.items():
            if k.startswith("GIT_CONFIG_KEY_"):
                assert gate.PUSHURL.fullmatch(v), env
            elif k.startswith("GIT_CONFIG_VALUE_"):
                assert v in ("", unattended.DENIED_PUSH_URL), env
        for k, v in got.items():
            assert TOKEN[1] not in v and SECRET_COUNTS[0] not in v, env
            assert kept.get(k) == v or carried.get(k) == v, (k, env)
        if land.barrier_pairs(kept) == carried:
            assert got == kept, env
        else:
            differ += 1
            assert gitgroup(got) == {**carried, **({"GIT_CONFIG_PARAMETERS": kept[
                "GIT_CONFIG_PARAMETERS"]} if "GIT_CONFIG_PARAMETERS" in kept else {})}, env
    assert differ > 100


def pushing_make(box, monkeypatch, remotes):
    """A `make` first on `PATH` that answers `--version`, writes its environment, pushes to
    each remote, each a bare repository under the test's temp folder, writes each push's exit
    and stderr, and exits 0; the bare repositories, in `remotes`' order."""
    o, bins, bares, lines = box.out, box.tmp / "bin-push", [], []
    bins.mkdir()
    for i, r in enumerate(remotes):
        bare = box.tmp / f"bare-{i}.git"
        git(box.tmp, "init", "-q", "--bare", str(bare))
        git(box.path, "remote", "add", r, str(bare))
        bares.append(bare)
        lines.append(f"git push '{r}' HEAD:refs/heads/probe > {o}/push.{i}.out 2> {o}/push.{i}.err"
                     f"\necho $? > {o}/push.{i}.exit\n")
    make = bins / "make"
    make.write_text('#!/bin/sh\nif [ "$1" = "--version" ]; then echo "GNU Make 4.99-fixture"; '
                    f'exit 0; fi\necho run >> {o}/count\n/usr/bin/env > {o}/make.env\n'
                    + "".join(lines) + "exit 0\n")
    make.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bins}:{os.environ['PATH']}")
    return bares


def pushes(box, bares):
    """Each push's (exit, whether its stderr names the refused URL, whether a ref was made)."""
    import subprocess
    o, denied = box.out, unattended.DENIED_PUSH_URL
    env = {k: v for k, v in os.environ.items() if not land.git_config_env(k)}

    def refs(bare):
        p = subprocess.run(["git", "--git-dir", str(bare), "for-each-ref"], env=env, text=True,
                           capture_output=True, check=True)
        return bool(p.stdout.strip())
    return [(int((o / f"push.{i}.exit").read_text()), denied in (o / f"push.{i}.err").read_text(),
             refs(bare)) for i, bare in enumerate(bares)]


@pytest.mark.parametrize("case", list(CARRIED))
def test_r1r2_a_queued_check_refuses_the_callers_pushes_and_the_caller_takes_it(
        box, monkeypatch, case):
    """ss1-...-3 R1, R2: `gate run <worktree> --check --fresh` under each of review 3's B1
    inputs: `make check`'s git group is the caller's own `check_env`'s, every push under the
    barrier is refused with no ref made, the caller takes its job's record, and a second
    `gate run --check` prints `kept <id>` and queues nothing."""
    caller, remotes = CARRIED[case]
    bares = pushing_make(box, monkeypatch, remotes)
    for k, v in caller.items():
        monkeypatch.setenv(k, v)
    own = gitgroup(land.check_env(str(box.tree), ()))
    gid = box.check()
    seen = dict(ln.split("=", 1) for ln in (box.out / "make.env").read_text().splitlines()
                if "=" in ln)
    got = {"group": gitgroup(seen),
           "refused": [(x != 0, named, made) for x, named, made in pushes(box, bares)],
           "kept": land.kept_for_run(box.root, str(box.tree))}
    assert got == {"group": own, "refused": [(True, True, False)] * len(bares),
                   "kept": (gid, "")}, (case, pushes(box, bares))
    assert own == _group(*_barrier(*remotes))
    runs = (box.out / "count").read_text()
    rc, out, err = run("gate", "run", str(box.tree), "--check")
    assert (rc, out.split()[:2]) == (0, ["kept", gid]), err
    assert (box.out / "count").read_text() == runs
    held_nowhere(box.root, tuple(SECRET_COUNTS))


def test_r9_a_caller_under_another_barrier_or_none_is_refused_the_record(box, monkeypatch):
    """ss1-...-3 R9 (review 1, N7), a pin: after a queued check under a carried barrier is
    green and kept for its caller, a caller under another barrier and a caller under none
    are each refused its record, by the first git config name that differs."""
    caller, remotes = CARRIED["token-count"]
    own = check_group(monkeypatch, caller, box.tree)
    assert own == _group(*_barrier(*remotes))
    gid = box.check()
    assert land.kept_for_run(box.root, str(box.tree)) == (gid, "")
    others = {"another-remote": (_group(*_barrier(GH_REMOTE)), "GIT_CONFIG_KEY_0"),
              "two-remotes": (CARRIED["long-count-two-remotes"][0], "GIT_CONFIG_COUNT"),
              "none": ({}, "GIT_CONFIG_COUNT")}
    got, want = {}, {}
    for name, (env, first) in others.items():
        now = check_group(monkeypatch, env, box.tree)
        assert first == next(k for k in sorted({*own, *now}) if own.get(k) != now.get(k))
        got[name] = land.kept_for_run(box.root, str(box.tree))
        want[name] = (None, f"environment: {first} differs")
    assert got == want
    check_group(monkeypatch, caller, box.tree)                  # the caller again takes it
    assert land.kept_for_run(box.root, str(box.tree)) == (gid, "")


@pytest.mark.parametrize("value", [
    "smtp" + URL + AT + "ex.invalid:pw-91" + AT + "mail.invalid",
    "x smtps" + URL + AT + "ex.invalid:p" + AT + "w" + AT + "mail.invalid:465/y"])
def test_f2_a_url_whose_user_holds_an_at(value):
    assert gate.withheld("SMTP_URL", value) is True


@pytest.mark.parametrize("value", [
    "ssh" + URL + AT + "example.invalid:22/x", "ssh" + URL + AT + "example.invalid:22",
    "ssh" + URL + AT + "a.invalid:22,ssh" + URL + AT + "b.invalid:22",
    "http://[::1]:80/a" + AT + "b", "https" + URL + AT + "example.invalid/a:b" + AT + "c"])
def test_f2_a_url_with_a_user_and_no_password_stays(value):
    assert gate.withheld("INNOCENT", value) is False


PLACES = ["/w/sk-" + "ant-fixtures-recorded/bin", "/opt/xoxo" + "-hugs-and-kisses/bin",
          "/w/gh" + "o_streams.and_more_here/bin",
          "http://a.invalid:8080,me" + AT + "ex.invalid"]


@pytest.mark.parametrize("value", PLACES)
def test_f5_a_list_of_places_is_never_read_by_its_value(value):
    for name in ("PATH", "MANPATH", "INFOPATH", "FPATH"):
        assert gate.withheld(name, "/usr/bin:" + value + ":/bin") is False
    for name in ("MY_PATH", "path", "PYTHONPATH", "INNOCENT"):      # the four names alone
        assert gate.withheld(name, "/usr/bin:" + value + ":/bin") is True


def test_f5_such_a_path_reaches_the_job(box, monkeypatch):
    monkeypatch.setenv("PATH", os.environ["PATH"] + ":" + PLACES[0])
    out = run("gate", "run", str(box.path), "--", "/usr/bin/env")[1]
    log = (gate.entry_dir(box.root, out.split()[1]) / "log").read_text()
    assert "PATH" in {ln.split("=", 1)[0] for ln in log.splitlines()}


def test_f7_the_words_say_of_the_environment():
    doc = " ".join(gate.__doc__.split())
    assert "no file of the state root holds one of the environment" in doc
    assert "a command's own words are kept as typed" in doc
    rc, out, err = run("gate", "--help")
    assert rc == 0 and err == ""
    assert ("environment variable names without their values. A command's own arguments "
            "are kept as typed") in " ".join(out.split())


@pytest.mark.parametrize("value", ["AGE-SECRET-" + "KEY-PQ-1" + "Q" * 60,
                                   "x\nAGE-SECRET-" + "KEY-PQ-1" + "Q" * 60])
def test_f8_an_age_key_of_the_post_quantum_form(value):
    assert gate.withheld("SOPS_AGE_KEY", value) is True


@pytest.mark.parametrize("before", ["\\n", "\\r", "\\t", "%3D", "%3d", "%0A", "%26", "%20", "%09",
                                    '{"t":"a\\n', "t%3D"])
@pytest.mark.parametrize("token", [GHP, "github" + "_pat_" + A40, "sk-" + "ant-api03-" + A40,
                                   "xox" + "b-123456789012-x", "AK" + "IA" + "Z" * 16,
                                   "AGE-SECRET-" + "KEY-1" + "Q" * 20])
def test_f9_a_token_after_an_escape(before, token):
    assert gate.withheld("BLOB", before + token) is True


@pytest.mark.parametrize("before", ["n", "\\x", "\\nn", "%3", "%G0", "%3Dq", "3D", "x"])
def test_f9_a_letter_that_is_no_escapes_still_hides_the_word(before):
    assert gate.withheld("BLOB", before + "sk-" + "ant-farm-of-many-things") is False


@pytest.mark.parametrize("name", [
    "PGPASSWORD", "SSHPASS", "OP_SESSION_made", "OP_SESSION_", "GH_PAT", "NPM_AUTHTOKEN", "gh_pat",
    "GH_TOKEN2", "TOKEN2", "APP_SECRET01", "a_password3", "A_CREDENTIALS9", "A_APIKEY2"])
def test_o1_a_name_that_is_withheld(name):
    assert gate.withheld(name) is True


@pytest.mark.parametrize("name", [
    "PGPASSFILE", "PGPASSWORD_FILE", "OP_SESSION_A_DIR", "OP_SESSION", "MY_PGPASSWORD", "GH_PATH",
    "PAT", "A_PAT", "AUTHTOKEN", "SSHPASSWD2X", "APP_SECRETS", "ENCRYPTION_KEY", "API_KEY2",
    "TOKEN2_A", "GH_TOKEN2X", "GH_2TOKEN", "TOKENS2", "DB_PASS2", "MYTOKEN2", "SHA256", "2", "A_2"])
def test_o1_nothing_else(name):
    assert gate.withheld(name) is False
