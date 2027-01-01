"""Fix brief 5, item 6: `charter open` in a chain's own Codex thread keeps the charter's path in the
chain's home, so its first generation is woken for its own work too.

The CLI is the real one, with the environment a chain gives its child; the launch, the Codex
record and the sender are doubles in temporary folders. No Codex runs."""
import json
import os
import re
import shlex
import stat
import time

import pytest

from claude_session import (charter, cli, codex_chain, codex_record, codex_wake, codex_work, hooks,
                            resolver)
from test_codex_chain import Fx as ChainFx, _run, box, meta_line, user_message  # noqa: F401
from test_codex_offer import T1, T2, switched_on  # noqa: F401
from test_codex_wake_named import JOB, Work, _handed, result, wait_on
from test_codex_wake_setting import on
from test_in3_line import state, tree, two  # noqa: F401
from test_lr3_standing import plain  # noqa: F401

HALF = 31 * 60.0


def recorded(env, cwd, thread, prompt):
    """Codex's record of `thread`, whose first prompt is `prompt`."""
    d = codex_record.sessions(env) / time.strftime("%Y/%m/%d")
    d.mkdir(parents=True, exist_ok=True)
    now = time.time()
    (d / f"rollout-{time.strftime('%Y-%m-%dT%H-%M-%S')}-{thread}.jsonl").write_text("".join(
        json.dumps(line) + "\n" for line in (meta_line(thread, cwd, now),
                                             user_message(now, prompt))))


class First(Work):
    """A chain's first generation: its thread has opened no charter yet."""

    def __init__(self, co, name="alpha-codex", thread=T1, **kw):
        super().__init__(co, name, thread, **kw)
        recorded(os.environ, self.cwd, thread, f"made-up start prompt {codex_chain.tag(name)}")

    def child(self, **more):
        """The environment of a command that the chain's Codex runs."""
        return {**codex_chain.child_env(os.environ, self.name, self.gen),
                codex_wake.LAUNCH_VAR: codex_wake.launch_id(self.name, self.doc),
                "CODEX_THREAD_ID": self.thread, **more}

    def open(self, *argv, goal="made-up goal", **more):
        """`agentik session charter open` there, which goes through."""
        self.run("charter", "open", *argv, goal, **more)

    def run(self, *argv, cwd=None, **more):
        with pytest.MonkeyPatch.context() as m:
            env = self.child(**more)
            for k in set(os.environ) - set(env):
                m.delenv(k)
            for k, v in env.items():
                m.setenv(k, v)
            m.chdir(cwd or self.cwd)
            assert cli.main(list(argv)) in (0, None)

    @property
    def kept(self):
        return self.home / codex_work.KEPT


@pytest.fixture
def first(two, plain):
    return First(two[0])


def printed(capsys, cwd):
    """(the one path `charter open` printed, absolute; its stderr)."""
    out, err = capsys.readouterr()
    assert out.count("\n") == 1 and out.endswith("\n")
    return os.path.join(cwd, out[:-1]), err


def acts(path, line):
    """The session writes its Next act in the charter it opened."""
    with open(path, encoding="utf-8") as f:
        head = f.read().split("## Next act")[0]
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"{head}## Next act\n\n{line}\n")


# ---- the wake ---------------------------------------------------------------------------------

@pytest.mark.parametrize("argv", [(), ("--continue",)], ids=["open", "continue"])
def test_a_first_generation_is_woken_for_its_own_ready_work(first, capsys, argv):
    if argv:
        mine = f"{time.strftime('%Y-%m-%d')}-1.md"
        first.note("none", mine, record=False)
    first.open(*argv)
    path, err = printed(capsys, first.cwd)
    assert not err and (not argv or os.path.basename(path) == mine)
    acts(path, "READY: build the parser")
    assert first.poll(after=HALF) == "a wake is offered for ready work"
    assert len(first.fx.queued) == 1


def test_a_first_generation_is_woken_for_the_result_it_named(first, capsys):
    first.open()
    acts(printed(capsys, first.cwd)[0], wait_on(JOB))
    assert first.poll() is None
    result()
    assert "waits for" in first.poll() and first.sent()["ids"] == [JOB]


def test_a_first_generation_is_not_woken_for_a_second_chains(two, plain, capsys):
    alpha, beta = First(two[0]), First(two[0], "beta-codex", T2)
    beta.open()
    acts(printed(capsys, beta.cwd)[0], "WAITING 1: the review; its line; by me; est none")
    alpha.open()
    acts(printed(capsys, alpha.cwd)[0], "READY: build the parser")
    assert alpha.poll(after=HALF) == "a wake is offered for ready work"
    assert beta.poll(after=HALF) is None and not beta.fx.queued


def test_the_last_charter_opened_is_the_one_read(first, capsys):
    first.open()
    acts(printed(capsys, first.cwd)[0], "READY: build the parser")
    first.open()
    acts(printed(capsys, first.cwd)[0], "WAITING 1: the review; its line; by me; est none")
    assert first.act().startswith("WAITING")
    assert first.poll(after=HALF) is None and not first.fx.queued


# ---- the mark: which launch of which chain opened the charter (fix brief 6, item 1) ------------

ROW = re.compile(r"\| chain \| ([0-9a-f]{12}) ([0-9a-f]{16}) \|\n")


def text(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def relaunched(s, gen=2, **more):
    """The chain's next launch, its record as the chain writes it."""
    s.gen = gen
    s.doc.update(gen=gen, started=s.doc["started"] + 1, **more)
    (s.home / "launch.json").write_text(json.dumps(s.doc))
    s.offers = codex_wake.Offers(codex_wake.launch_id(s.name, s.doc), work=True)


def test_the_charter_says_which_launch_opened_it(first, capsys):
    """One more row, in the chain's own table, and nothing else."""
    first.open()
    one = text(printed(capsys, first.cwd)[0])
    relaunched(first)
    first.open()
    two_ = text(printed(capsys, first.cwd)[0])
    first.open(CODEX_THREAD_ID="")
    plain_ = text(printed(capsys, first.cwd)[0])
    (a, b), (c, d) = ROW.search(one).groups(), ROW.search(two_).groups()
    assert a == c and b != d and d == codex_wake.launch_id(first.name, first.doc)[:16]
    assert "| agents | 0 |\n| chain | " in one and len(ROW.findall(one)) == 1
    assert ROW.sub("", one) == plain_.replace("-3:", "-1:") and "chain" not in plain_


def test_two_chains_and_two_homes_have_marks_of_their_own(two, plain, tmp_path):
    a, b = First(two[0]), First(two[0], "beta-codex", T2)
    marks = [codex_work.mark(s.child(), s.dir).split()[0] for s in (a, b)]
    away = tmp_path / "away" / a.home.name
    away.mkdir(parents=True)
    assert len({*marks, codex_work._mark(away, a.doc)[0]}) == 3


def test_a_marked_charter_checks_as_a_plain_one(first, capsys):
    first.open()
    path = printed(capsys, first.cwd)[0]
    session = {"priority": {"enabled": True}, "pacing": {"enabled": True, "waiting": 3}}
    raw = open(path, "rb").read()
    assert b"| chain | " in raw and charter.check_text(raw) == []
    assert charter.warnings(raw, session) == charter.warnings(
        ROW.sub("", raw.decode()).encode(), session)
    first.run("charter", "check", path)
    first.run("charter", "close", path)
    assert "chain" not in "".join(capsys.readouterr())


OTHERS = {"a helper's mark": {"CLAUDE_SESSION_HELPER": "1"},
          "a helper's thread": {"CODEX_THREAD_ID": T2},
          "a thread with no record": {"CODEX_THREAD_ID": T2},
          "no thread": {"CODEX_THREAD_ID": ""},
          "a Claude Code session": {"CLAUDE_CODE_SESSION_ID": T2},
          "an earlier launch": {codex_wake.LAUNCH_VAR: "0" * 64},
          "an earlier generation": {"AGENTIK_CHAIN_GEN": "2"},
          "no launch": {codex_wake.LAUNCH_VAR: ""}}


# ---- `--continue` (item 2) ---------------------------------------------------------------------

def adopts(s, capsys, **more):
    """`charter open --continue`: (whether it took the day's newest, that one's text before and
    after, its error stream)."""
    newest = charter.newest_today(s.dir)
    before = text(newest)
    s.open("--continue", **more)
    path, err = printed(capsys, s.cwd)
    return path == os.path.join(s.cwd, charter.DEFAULT_DIR, newest.name), before, text(newest), err


def test_continue_sets_the_row_of_this_chains_charter_to_this_launch(first, capsys):
    first.open()
    f = printed(capsys, first.cwd)[0]
    acts(f, "READY: build the parser")
    relaunched(first)
    same, before, after, err = adopts(first, capsys)
    row = f"| chain | {codex_work.mark(first.child(), first.dir)} |\n"
    assert same and not err and before != after
    assert after == ROW.sub(row, before) and len(os.listdir(first.dir)) == 1
    was = os.stat(f).st_mtime_ns
    same, _, again, _ = adopts(first, capsys)               # a second time writes nothing
    assert same and again == after and os.stat(f).st_mtime_ns == was


@pytest.mark.parametrize("end", ["\n", "\r\n"], ids=["lf", "crlf"])
@pytest.mark.parametrize("rest", ["\n## Next act\n\nREADY: a\x0cb\u2028c  \n\n\n", "", None],
                         ids=["more", "table last", "no last newline"])
def test_continue_gives_a_charter_with_no_mark_one_row(first, capsys, end, rest):
    head = "# Sitting {d}-1: made up\n\n| item | value |\n|---|---|\n| goal | made up |"
    was = (head.format(d=charter.today()) + ("" if rest is None else "\n" + rest)).replace("\n", end)
    f = first.dir / f"{charter.today()}-1.md"
    f.write_bytes(was.encode())
    os.chmod(f, 0o640)
    same, _, after, err = adopts(first, capsys)
    assert same and not err and stat.S_IMODE(f.stat().st_mode) == 0o640
    row = f"| chain | {codex_work.mark(first.child(), first.dir)} |"
    if rest is None:
        assert after == was + end + row
    else:
        goal = f"| goal | made up |{end}"
        assert after == was.replace(goal, goal + row + end)


@pytest.mark.parametrize("how", ["another chain's", "two marks"])
def test_continue_leaves_another_chains_charter_and_opens_its_own(two, plain, capsys, how):
    a, b = First(two[0]), First(two[0], "beta-codex", T2)
    b.open(goal="the lexer")
    hers, _ = printed(capsys, b.cwd)
    mark = f"| chain | {codex_work.mark(a.child(), a.dir)} |\n"
    if how == "two marks":
        both = text(hers).replace("| agents | 0 |\n", "| agents | 0 |\n" + mark)
        with open(hers, "w", encoding="utf-8") as f:
            f.write(both)
    was = text(hers)
    a.open("--continue")
    mine, err = printed(capsys, a.cwd)
    assert mine != hers and not err and text(hers) == was and len(os.listdir(a.dir)) == 2
    assert ROW.search(text(mine)).group() == mark


@pytest.mark.parametrize("how", ["no table", "prose before the table", "a link", "no write"])
def test_continue_adopts_as_before_where_the_row_has_no_place(first, capsys, how):
    table = "| item | value |\n|---|---|\n| goal | x |\n"
    was = f"# Sitting {charter.today()}-1: made up\n\n" + {
        "no table": "words\n", "prose before the table": "words\n\n" + table}.get(how, table)
    f = first.dir / f"{charter.today()}-1.md"
    f.write_text(was)
    if how == "a link":
        os.rename(f, first.dir / "kept")
        f.symlink_to("kept")
    elif how == "no write":
        os.chmod(f, 0o400)
    same, _, after, err = adopts(first, capsys)
    assert same and after == was and not err


@pytest.mark.parametrize("how", ["no flag", "wake.codex off", *OTHERS])
def test_continue_elsewhere_writes_nothing_to_the_file(first, capsys, monkeypatch, how):
    first.open()
    f = printed(capsys, first.cwd)[0]
    relaunched(first)
    more = dict(OTHERS.get(how, {}))
    if how == "no flag":
        del first.doc["wake_work"]
        (first.home / "launch.json").write_text(json.dumps(first.doc))
    elif how == "wake.codex off":
        monkeypatch.setattr(codex_wake, "enabled", lambda *a, **k: False)
    elif how == "an earlier generation":
        more["AGENTIK_CHAIN_GEN"] = "1"
    at = os.stat(f).st_mtime_ns
    same, was, after, err = adopts(first, capsys, **more)
    assert same and after == was and os.stat(f).st_mtime_ns == at and not err


# ---- what is kept, and for whom ---------------------------------------------------------------

def test_the_path_is_kept_in_the_chains_home_alone_and_owner_only(first, capsys):
    sdir = resolver.session_dir(state(), T1)
    sdir.mkdir(parents=True)
    resolver.save_request(sdir, first.cwd, None, None)
    before = tree(state())
    first.open()
    path, err = printed(capsys, first.cwd)
    assert not err and set(tree(state())) - set(before) == {str(first.kept)}
    assert stat.S_IMODE(first.kept.stat().st_mode) == 0o600
    assert json.loads(first.kept.read_text()) == {
        "launch": codex_wake.launch_id(first.name, first.doc), "thread": T1, "path": path}


@pytest.mark.parametrize("gen", [1, 2], ids=["the same number", "the next"])
def test_a_path_kept_by_an_earlier_launch_is_not_used(first, capsys, gen):
    first.open()
    acts(printed(capsys, first.cwd)[0], "READY: build the parser")
    first.gen = gen
    first.doc.update(gen=gen, started=first.doc["started"] + 1)
    (first.home / "launch.json").write_text(json.dumps(first.doc))
    first.offers = codex_wake.Offers(codex_wake.launch_id(first.name, first.doc), work=True)
    assert codex_work.own(first.home, first.doc, T1) is None
    assert first.poll(after=HALF) is None and not first.fx.queued
    first.open("--continue")                            # adopted by the launch that stands
    assert first.poll(after=HALF) == "a wake is offered for ready work"


def test_a_path_kept_by_an_earlier_generation_gives_way_to_the_handoffs(first, capsys):
    first.open()
    acts(printed(capsys, first.cwd)[0], "READY: build the parser")
    first.note("WAITING 1: the review; its line; by me; est none", "2026-12-31-9.md", record=False)
    _handed(first, f"{charter.DEFAULT_DIR}/2026-12-31-9.md")
    assert first.act().startswith("WAITING")
    assert first.poll(after=HALF) is None and not first.fx.queued


@pytest.mark.parametrize("how", ["no flag", "a torn launch", "wake.codex off", *OTHERS])
def test_any_other_command_writes_and_prints_as_before(first, capsys, monkeypatch, how):
    if how == "no flag":
        del first.doc["wake_work"]
        (first.home / "launch.json").write_text(json.dumps(first.doc))
    elif how == "a torn launch":
        (first.home / "launch.json").write_text("{")
    elif how == "wake.codex off":                       # turned off since the launch
        monkeypatch.setattr(codex_wake, "enabled", lambda *a, **k: False)
    elif how == "a helper's thread":                    # Codex's own helper: no chain's tag
        recorded(os.environ, first.cwd, T2, "review the parser")
    before = tree(state())
    first.open(**OTHERS.get(how, {}))
    path, err = printed(capsys, first.cwd)
    assert not err and "| chain |" not in text(path) and tree(state()) == before


def test_a_claude_code_session_keeps_its_own_record_as_before(first, capsys):
    """One started from a chain's Codex inherits the chain's names."""
    sdir = resolver.session_dir(state(), T2)
    sdir.mkdir(parents=True)
    resolver.save_request(sdir, first.cwd, None, None)
    first.open(CLAUDE_CODE_SESSION_ID=T2)
    path, err = printed(capsys, first.cwd)
    assert not err and not first.kept.exists()
    assert (sdir / hooks.CHARTER_REC).read_text() == json.dumps({"path": path}) + "\n"


def test_an_open_in_another_folder_leaves_the_path_kept(first, two, capsys, tmp_path):
    """As the Claude session's record: an open in a worktree never takes it."""
    first.open()
    path, _ = printed(capsys, first.cwd)
    first.open(cwd=two[1])
    assert "| chain |" not in text(printed(capsys, two[1])[0])
    first.open("--dir", str(tmp_path / "away"))
    assert "| chain |" not in text(printed(capsys, first.cwd)[0])
    assert codex_work.own(first.home, first.doc, T1) == path


def test_a_home_that_cannot_be_written_lets_the_open_through_and_says_so_once(first, capsys):
    os.chmod(first.home, 0o500)
    try:
        first.open()
    finally:
        os.chmod(first.home, 0o700)
    path, err = printed(capsys, first.cwd)
    assert os.path.isfile(path) and not first.kept.exists()
    assert err.startswith("note: charter open: ") and err.count("\n") == 1


@pytest.mark.parametrize("argv", [(), ("--dir", charter.DEFAULT_DIR)], ids=["plain", "dir"])
def test_the_act_the_note_names_keeps_the_charter_just_opened(first, capsys, argv):
    """An attended chain's shell cannot write the state folder until the session asks."""
    os.chmod(first.home, 0o500)
    try:
        first.open(*argv, goal="build the parser's\nlexer")
    finally:
        os.chmod(first.home, 0o700)
    path, err = printed(capsys, first.cwd)
    assert err.count("\n") == 1 and "request approval" in err and "state folder" in err
    act = shlex.split(err[err.index("agentik session charter open"):])
    assert act == ["agentik", "session", "charter", "open", "--continue", *argv,
                   "build the parser's lexer"]
    acts(path, "READY: build the parser")
    assert first.poll(after=HALF) is None and not first.fx.queued
    held = open(path, "rb").read()
    first.run(*act[2:])
    assert printed(capsys, first.cwd) == (path, "")
    assert os.listdir(first.dir) == [os.path.basename(path)] and open(path, "rb").read() == held
    assert json.loads(first.kept.read_text())["path"] == path
    assert first.poll(after=HALF) == "a wake is offered for ready work"


# ---- over the chain itself ----------------------------------------------------------------------

@pytest.mark.parametrize("alone", [False, True], ids=["attended", "unattended"])
def test_a_command_of_the_chains_own_child_keeps_it(box, monkeypatch, alone):  # noqa: F811
    from claude_session import codex_ready
    on(box)
    monkeypatch.setattr(codex_ready, "doctor", lambda *a: {"prelaunch": True, "roots": []})
    fx, seen = ChainFx(box["env"]), []

    def spawn(argv, env):
        recorded(env, c.cwd, T1, argv[-1])
        seen.append(_run({**box, "env": dict(env, CODEX_THREAD_ID=T1)}, "charter", "open", "goal"))
        raise OSError("stop before starting the host")

    monkeypatch.setattr(fx, "spawn", spawn)
    c = codex_chain.Chain("crate-none-codex", [], "made-up start prompt", box["state"], fx, {},
                          cwd=box["crate"], unattended=alone, wake_work=True)
    assert c.run() == 1
    (rc, out, err), = seen
    assert rc == 0 and not err, err
    launch = json.loads((c.home / "launch.json").read_text())
    assert codex_work.own(c.home, launch, T1) == os.path.join(
        os.path.realpath(box["crate"]), out.strip())
