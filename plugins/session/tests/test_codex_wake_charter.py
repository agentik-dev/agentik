"""Fix brief 6: `charter open` in a --wake-work chain's own Codex thread marks the charter with the
launch that opened it, and the chain is woken for the work of that one alone.

The CLI is the real one, with the environment a chain gives its child; the launch, the Codex
record and the sender are doubles in temporary folders. No Codex runs."""
import json
import os
import re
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
        """In an attended chain's sandbox: it refuses the chain's home every write, throughout."""
        os.chmod(self.home, 0o500)
        try:
            self._run(argv, cwd, more)
        finally:
            os.chmod(self.home, 0o700)

    def _run(self, argv, cwd, more):
        with pytest.MonkeyPatch.context() as m:
            env = self.child(**more)
            for k in set(os.environ) - set(env):
                m.delenv(k)
            for k, v in env.items():
                m.setenv(k, v)
            m.chdir(cwd or self.cwd)
            assert cli.main(list(argv)) in (0, None)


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
    assert not err and (not argv or os.path.basename(path) != mine)     # that one has no row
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

ROW = re.compile(r"\| chain \| ([0-9a-f]{12}) ([0-9a-f]{16}) ([0-9a-f]{8}) \|\n")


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
    f1 = printed(capsys, first.cwd)[0]
    one = text(f1)
    relaunched(first)
    first.open()
    f2 = printed(capsys, first.cwd)[0]
    two_ = text(f2)
    first.open(CODEX_THREAD_ID="")
    plain_ = text(printed(capsys, first.cwd)[0])
    (a, b, x), (c, d, y) = ROW.search(one).groups(), ROW.search(two_).groups()
    assert a == c and b != d and (c, d) == codex_work._mark(first.home, first.doc, T1)
    assert x == codex_work.value(f"{a} {b}", os.path.basename(f1)).split()[2] != y
    assert y == codex_work.value(f"{c} {d}", os.path.basename(f2)).split()[2]
    assert d not in codex_wake.launch_id(first.name, first.doc) and T1 not in two_
    assert "| agents | 0 |\n| chain | " in one and len(ROW.findall(one)) == 1
    assert ROW.sub("", one) == plain_.replace("-3:", "-1:") and "chain" not in plain_


def test_two_chains_and_two_homes_have_marks_of_their_own(two, plain, tmp_path):
    a, b = First(two[0]), First(two[0], "beta-codex", T2)
    marks = [codex_work.mark(s.child(), s.dir).split()[0] for s in (a, b)]
    away = tmp_path / "away" / a.home.name
    away.mkdir(parents=True)
    assert marks[0] != marks[1]
    # Fix brief 7, item 4: of the chain's random value alone, with no name or path in it.
    assert codex_work._mark(away, a.doc, T1)[0] == marks[0]
    assert codex_work._mark(a.home, dict(a.doc, chain_key=b.doc["chain_key"]), T1)[0] == marks[1]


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
    value = codex_work.value(codex_work.mark(first.child(), first.dir), os.path.basename(f))
    row = f"| chain | {value} |\n"
    assert same and not err and before != after
    assert after == ROW.sub(row, before) and len(os.listdir(first.dir)) == 1
    was = os.stat(f).st_mtime_ns
    same, _, again, _ = adopts(first, capsys)               # a second time writes nothing
    assert same and again == after and os.stat(f).st_mtime_ns == was


@pytest.mark.parametrize("end", ["\n", "\r\n"], ids=["lf", "crlf"])
@pytest.mark.parametrize("rest", ["\n## Next act\n\nREADY: a\x0cb\u2028c  \n\n\n", "", None],
                         ids=["more", "table last", "no last newline"])
def test_continue_opens_its_own_beside_a_charter_with_no_mark(first, capsys, end, rest):
    """Fix brief 7, item 2: the day's newest is adopted only where it holds this chain's mark."""
    head = "# Sitting {d}-1: made up\n\n| item | value |\n|---|---|\n| goal | made up |"
    was = (head.format(d=charter.today()) + ("" if rest is None else "\n" + rest)).replace("\n", end)
    f = first.dir / f"{charter.today()}-1.md"
    f.write_bytes(was.encode())
    same, _, after, err = adopts(first, capsys)
    assert not same and not err and after == was and len(os.listdir(first.dir)) == 2


@pytest.mark.parametrize("how", ["another chain's", "two marks", "its own row copied",
                                 "a check that does not fit", "a row cut short"])
def test_continue_leaves_another_chains_charter_and_opens_its_own(two, plain, capsys, how):
    """And where the newest holds a row that is not good, this chain's own among them."""
    a, b = First(two[0]), First(two[0], "beta-codex", T2)
    b.open(goal="the lexer")
    hers, _ = printed(capsys, b.cwd)
    value = codex_work.mark(a.child(), a.dir)
    mark = f"| chain | {codex_work.value(value, os.path.basename(hers))} |\n"
    if how != "another chain's":
        ours = {"two marks": mark,
                "its own row copied": f"| chain | {codex_work.value(value, '2026-12-31-9.md')} |\n",
                "a check that does not fit": f"| chain | {value} {'0' * 8} |\n",
                "a row cut short": f"| chain | {value} |\n"}[how]
        lines = text(hers).split("\n")
        if how != "two marks":
            lines = [x for x in lines if not x.startswith("| chain |")]
        both = "\n".join(lines).replace("| agents | 0 |\n", "| agents | 0 |\n" + ours)
        with open(hers, "w", encoding="utf-8") as f:
            f.write(both)
    was = text(hers)
    a.open("--continue")
    mine, err = printed(capsys, a.cwd)
    assert mine != hers and not err and text(hers) == was and len(os.listdir(a.dir)) == 2
    assert ROW.search(text(mine)).group() == (
        f"| chain | {codex_work.value(value, os.path.basename(mine))} |\n")


def earlier(s, name=None, line="READY: build the parser"):
    """A charter of today that an earlier launch of this chain opened: its good mark."""
    name = name or f"{charter.today()}-1.md"
    chain = codex_work._mark(s.home, s.doc, s.thread)[0]
    s.note(line, name, record=False)
    f = s.dir / name
    row = f"| chain | {codex_work.value(chain + ' ' + 'e' * 16, name)} |\n"
    f.write_text(f.read_text().replace("|---|---|\n", "|---|---|\n" + row))
    return f


@pytest.mark.parametrize("how", ["no table", "prose before the table", "a link", "its mark linked"])
def test_continue_opens_its_own_where_the_row_has_no_place(first, capsys, how):
    table = "| item | value |\n|---|---|\n| goal | x |\n"
    f = first.dir / f"{charter.today()}-1.md"
    if how == "its mark linked":
        earlier(first)
    else:
        f.write_text(f"# Sitting {charter.today()}-1: made up\n\n" + {
            "no table": "words\n", "prose before the table": "words\n\n" + table}.get(how, table))
    if "link" in how:
        os.rename(f, first.dir / "kept")
        f.symlink_to("kept")
    same, was, after, err = adopts(first, capsys)
    assert not same and after == was and not err and len(os.listdir(first.dir)) == 3 - ("link" not in how)


@pytest.mark.parametrize("end", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_continue_sets_an_earlier_launchs_row_and_nothing_else(first, capsys, end):
    f = earlier(first)
    was = f.read_text().replace("\n", end)
    f.write_bytes(was.encode())
    same, _, after, err = adopts(first, capsys)
    row = f"| chain | {codex_work.value(codex_work.mark(first.child(), first.dir), f.name)} |"
    assert same and not err and after == ROW.sub(row + "\n", was.replace(end, "\n")).replace("\n", end)
    assert first.own() == str(f)


def test_continue_adopts_its_own_as_it_is_where_it_cannot_be_written(first, capsys):
    f = earlier(first)
    os.chmod(f, 0o400)
    same, was, after, err = adopts(first, capsys)
    assert same and after == was and not err and first.own() is None


class Full:
    """A file open for writing whose second write fails, as on a full disk."""

    def __init__(self, f):
        self.f, self.n = f, 0

    def write(self, data):
        self.n += 1
        if self.n > 1 or len(data) > 8:
            self.f.write(data[:len(data) // 2])
            self.f.flush()
            raise OSError(28, "No space left on device")
        return self.f.write(data)

    def __getattr__(self, name):
        return getattr(self.f, name)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.f.close()


@pytest.mark.parametrize("how", ["a write cut short", "a rename that fails", "changed in between"])
def test_continue_that_cannot_set_the_row_keeps_the_charter_as_it_was(first, capsys, monkeypatch,
                                                                     how):
    """HQ's addition to item 6: a new text goes in by one rename, or not at all."""
    import io
    f = earlier(first)
    os.chmod(f, 0o640)
    was, names, other = f.read_bytes(), sorted(os.listdir(first.dir)), b"| agents | 1 |\n"
    real = io.open

    def opened(file, mode="r", *a, **k):
        fh = real(file, mode, *a, **k)
        return Full(fh) if how == "a write cut short" and "w" in mode and "b" in mode else fh

    def replace(a, b):
        raise OSError(18, "Cross-device link")

    def changed(fd):                        # another writer, between the read and the rename
        with real(f, "ab") as fh:
            fh.write(other)
        return os.fsync.__wrapped__(fd)

    if how == "a write cut short":
        monkeypatch.setattr(io, "open", opened)
    elif how == "a rename that fails":
        monkeypatch.setattr(os, "replace", replace)
        monkeypatch.setattr(os, "rename", replace)
    else:
        changed.__wrapped__ = os.fsync
        monkeypatch.setattr(os, "fsync", changed)
    first.open("--continue")
    monkeypatch.undo()
    path, err = printed(capsys, first.cwd)
    assert path == str(f) and not err and sorted(os.listdir(first.dir)) == names
    assert f.read_bytes() == was + (other if how == "changed in between" else b"")
    assert stat.S_IMODE(f.stat().st_mode) == 0o640 and first.own() is None


def test_continue_sets_the_row_by_one_rename_keeping_the_mode(first, capsys, monkeypatch):
    first.open()
    f = printed(capsys, first.cwd)[0]
    os.chmod(f, 0o604)
    relaunched(first)
    ino, real, seen = os.stat(f).st_ino, os.replace, []
    monkeypatch.setattr(os, "replace", lambda a, b: (seen.append((a, b)), real(a, b))[1])
    same, before, after, err = adopts(first, capsys)
    monkeypatch.undo()
    (tmp, to), = seen
    name, tmp = os.path.basename(tmp), os.path.join(first.cwd, tmp)
    assert same and before != after and os.path.join(first.cwd, to) == f
    assert os.path.dirname(tmp) == str(first.dir)
    assert not charter.NAME.match(name) and name.startswith(".") and os.stat(f).st_ino != ino
    assert stat.S_IMODE(os.stat(f).st_mode) == 0o604 and os.listdir(first.dir) == [
        os.path.basename(f)]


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


# ---- which charter a chain reads (item 3) ------------------------------------------------------

WAIT = "WAITING 1: the review; its line; by the owner; est none"
OLD = "RESPAWN: READY: build the parser"
DID = "a wake is offered for ready work"


def woken(s, at):
    """One look at `at`; a wake offered there is accepted, and its turn ends a minute on."""
    had = len(s.fx.queued)
    s.poll(at=at)
    if len(s.fx.queued) == had:
        return False
    s.accept(at + 2)
    s.idle(f"turn-{len(s.fx.queued) + 1}")
    s.record.ended_at = at + 60
    return True


def looks(s, n=4):
    """Whether each of `n` looks, half an hour and more apart, woke it."""
    t = time.time() + HALF
    return [woken(s, t + k * 32 * 60) for k in range(n)]


def successor(s, line=OLD, name="2026-12-30-9.md", gen=2, mark=True):
    """The chain's next generation, begun by the handoff of a charter whose Next act is `line`."""
    s.note(line, name, record=mark)
    _handed(s, f"{charter.DEFAULT_DIR}/{name}", gen=gen)


def test_a_successor_that_opened_its_own_reads_that_alone(first, capsys):
    """Review 5's q1 and its control q1b."""
    successor(first)
    first.open()
    path = printed(capsys, first.cwd)[0]
    acts(path, WAIT)
    assert first.act() == WAIT and looks(first) == [False] * 4
    acts(path, "READY: build the lexer")
    assert looks(first, 1) == [True]


def test_no_wake_for_the_job_a_predecessor_waited_for(first, capsys):
    """Review 5's b7."""
    successor(first, wait_on(JOB))
    first.open()
    acts(printed(capsys, first.cwd)[0], WAIT)
    result()
    assert first.poll() is None and not first.fx.queued


def test_the_second_open_of_one_start_is_the_one_read(first, capsys):
    """Review 5's q2."""
    first.open()
    acts(printed(capsys, first.cwd)[0], "READY: build the parser")
    first.open()
    acts(printed(capsys, first.cwd)[0], WAIT)
    assert first.act() == WAIT and looks(first) == [False] * 4


def test_continue_after_another_chains_open_wakes_for_its_own_alone(two, plain, capsys):
    """Review 5's q3 and q8."""
    a, b = First(two[0]), First(two[0], "beta-codex", T2)
    a.open()
    acts(printed(capsys, a.cwd)[0], WAIT)
    b.open()
    hers = printed(capsys, b.cwd)[0]
    acts(hers, "READY: build the lexer")
    a.open("--continue")
    mine = printed(capsys, a.cwd)[0]
    assert mine != hers and a.own() == mine
    assert looks(a) == [False] * 4
    acts(hers, "READY: build the lexer, part 2")                # beta's own progress
    assert looks(a) == [False] * 4 and b.own() == hers
    assert looks(b, 1) == [True]


def test_two_chains_are_each_woken_for_their_own_alone(two, plain, capsys):
    a, b = First(two[0]), First(two[0], "beta-codex", T2)
    a.open()
    mine = printed(capsys, a.cwd)[0]
    b.open()
    hers = printed(capsys, b.cwd)[0]
    for ready, waits, yes, no in ((mine, hers, a, b), (hers, mine, b, a)):
        acts(ready, "READY: build it")
        acts(waits, WAIT)
        assert looks(no, 2) == [False] * 2 and looks(yes, 1) == [True]


def test_continue_after_midnight_opens_one_and_that_is_read(first, capsys, monkeypatch):
    """Review 5's q4."""
    first.open()
    acts(printed(capsys, first.cwd)[0], "READY: build the parser")
    monkeypatch.setattr(charter, "today", lambda: "2099-01-01")
    first.open("--continue")
    path = printed(capsys, first.cwd)[0]
    assert os.path.basename(path) == "2099-01-01-1.md" == os.path.basename(first.own())
    acts(path, WAIT)
    assert looks(first) == [False] * 4


@pytest.mark.parametrize("gen", [1, 2], ids=["the same number", "the next"])
def test_a_charter_of_an_earlier_launch_wakes_nobody_until_it_is_adopted(first, capsys, gen):
    """A chain started again: no handoff came in."""
    first.open()
    acts(printed(capsys, first.cwd)[0], "READY: build the parser")
    relaunched(first, gen)
    assert first.own() is None and looks(first) == [False] * 4
    first.open("--continue")
    assert looks(first, 1) == [True]


def unattended(s):
    s.doc.update(unattended=True)
    (s.home / "launch.json").write_text(json.dumps(s.doc))
    s.offers = codex_wake.Offers(codex_wake.launch_id(s.name, s.doc), work=True)


@pytest.mark.parametrize("alone", [False, True], ids=["attended", "unattended"])
@pytest.mark.parametrize("gen", [1, 2, 3])
@pytest.mark.parametrize("argv", [(), ("--continue",)], ids=["open", "continue"])
@pytest.mark.parametrize("act", ["ready", "named"])
def test_each_generation_is_woken_for_the_charter_it_opened(two, plain, capsys, alone, gen, argv,
                                                            act):
    """Review 6's item 3, with fix brief 7: by `open` and by `--continue`, which takes up the
    predecessor's charter of today."""
    s = First(two[0])
    if gen > 1:
        successor(s, WAIT, name=f"{charter.today()}-1.md", gen=gen)
    if alone:
        unattended(s)
    s.open(*argv)
    path = printed(capsys, s.cwd)[0]
    assert (os.path.basename(path) == f"{charter.today()}-1.md") is (gen == 1 or bool(argv))
    if act == "ready":
        acts(path, "READY: the parser")
        assert looks(s, 1) == [True]
    else:
        acts(path, wait_on(JOB))
        assert s.poll() is None
        result()
        assert "waits for" in s.poll() and s.sent()["ids"] == [JOB]


@pytest.mark.parametrize("how", ["a respawn", "started again"])
def test_continue_takes_up_the_handed_charter_whole_and_wakes_for_its_act(first, capsys, how):
    first.open()
    f = printed(capsys, first.cwd)[0]
    acts(f, OLD)
    was = text(f)
    if how == "a respawn":
        _handed(first, os.path.relpath(f, first.cwd))
    else:
        relaunched(first)
    assert first.own() is None and looks(first, 1) == [False]
    first.open("--continue")
    assert printed(capsys, first.cwd)[0] == f
    value = codex_work.value(codex_work.mark(first.child(), first.dir), os.path.basename(f))
    assert text(f) == ROW.sub(f"| chain | {value} |\n", was) != was
    assert looks(first, 1) == [True]


@pytest.mark.parametrize("later", [
    None, "another chain's", "no mark", "an older mark", "two marks", "a link", "no text", "a folder",
    "the same number", "before the first day"])
def test_a_successor_that_opened_none_is_not_woken(two, plain, later):
    """Fix brief 7, item 1: the handoff's charter is not read, whatever stands beside it."""
    a, b = First(two[0]), First(two[0], "beta-codex", T2)
    old = " ".join(codex_work._mark(a.home, a.doc, a.thread))
    successor(a, name="2026-12-29-9.md" if later == "before the first day" else "2026-12-31-5.md")
    f = a.dir / {"the same number": "2026-12-31-5-row.md",
                 "before the first day": "2026-12-30-1.md"}.get(later, "2026-12-31-6.md")
    if later == "a folder":
        f.mkdir()
    elif later:
        (b if later == "another chain's" else a).note(WAIT, f.name, record=later == "another chain's")
        if later in ("an older mark", "two marks"):
            row = f"| chain | {codex_work.value(old, f.name)} |\n" + (
                b.row(f.name) if later == "two marks" else "")
            f.write_text(f.read_text().replace("|---|---|\n", "|---|---|\n" + row))
        elif later == "a link":
            os.rename(f, a.dir / "kept")
            f.symlink_to("kept")
        elif later == "no text":
            f.write_bytes(f.read_bytes() + b"\xff")
    assert a.own() is None and looks(a, 1) == [False]


@pytest.mark.parametrize("how", ["as handed", "no mark", "another session's", "an earlier start's"])
def test_the_file_of_the_handed_name_wakes_nobody(two, plain, how):
    """Review 6's n1, n1b and n1c: the successor has opened none, and a switch of branch may put
    another file under the handed name."""
    s = First(two[0])
    name = f"{charter.today()}-5.md"
    successor(s, "READY: the predecessor's", name=name, mark=how != "no mark")
    f = s.dir / name
    if how == "another session's":
        f.write_text(f"# Sitting {charter.today()}-5: made up, another session's\n\n| item | value |\n"
                     "|---|---|\n| goal | the other's |\n\n## Next act\n\nREADY: theirs\n")
    elif how == "an earlier start's":
        chain = codex_work._mark(s.home, s.doc, s.thread)[0]
        s.note("READY: an earlier start's", name, record=False)
        row = f"| chain | {codex_work.value(chain + ' ' + 'e' * 16, name)} |\n"
        f.write_text(f.read_text().replace("|---|---|\n", "|---|---|\n" + row))
    assert s.own() is None and looks(s, 2) == [False] * 2


def test_a_charter_written_anew_from_the_predecessors_text(first, capsys):
    """Its own, the predecessor's whole text in it, its old mark and its old act too."""
    successor(first, name=f"{charter.today()}-1.md")
    old = text(first.dir / f"{charter.today()}-1.md")
    first.open()
    path = printed(capsys, first.cwd)[0]
    with open(path, "w", encoding="utf-8") as f:
        f.write(old)
    assert ROW.search(old) and first.act() is None and looks(first) == [False] * 4
    first.open("--continue")                # the way back: its row is not good, so a new one
    new = printed(capsys, first.cwd)[0]
    assert new != path and first.own() == new and text(path) == old
    acts(new, "READY: build the lexer")
    assert looks(first, 1) == [True]


def test_an_older_mark_in_a_later_charter_hides_the_launchs_first(first, capsys):
    """Two opened in one start, the second written anew from the predecessor's text."""
    successor(first)
    old = text(first.dir / "2026-12-30-9.md")
    first.open()
    acts(printed(capsys, first.cwd)[0], "READY: build the lexer")
    first.open()
    with open(printed(capsys, first.cwd)[0], "w", encoding="utf-8") as f:
        f.write(old)
    assert first.act() is None and looks(first) == [False] * 4


def test_another_chain_does_not_adopt_a_handoffs_charter(two, plain, capsys):
    a, b = First(two[0]), First(two[0], "beta-codex", T2)
    name = f"{charter.today()}-1.md"
    successor(a, name=name, mark=False)
    assert a.act() is None and looks(a, 1) == [False]
    b.open("--continue")
    hers = printed(capsys, b.cwd)[0]
    assert os.path.basename(hers) != name and b.own() == hers
    acts(hers, "READY: build the lexer")
    assert a.act() is None and looks(a, 2) == [False] * 2 and looks(b, 1) == [True]


def test_its_own_charter_gone_wakes_nobody(first, capsys):
    """Review 6's n2: gone before any look, as by a switch of the branch."""
    successor(first, "READY: the predecessor's")
    first.open()
    path = printed(capsys, first.cwd)[0]
    acts(path, WAIT)
    os.unlink(path)
    assert first.own() is None and looks(first) == [False] * 4


# ---- a mark is good for one file, one launch and one thread (item 6) ---------------------------

def test_a_thread_whose_record_begins_with_the_chains_prompt(first, capsys):
    """Build 9's L1: a forked helper's thread gets a row, but not this thread's."""
    first.open()
    acts(printed(capsys, first.cwd)[0], WAIT)
    recorded(os.environ, first.cwd, T2, f"made-up start prompt {codex_chain.tag(first.name)}")
    first.open(CODEX_THREAD_ID=T2)
    helper = printed(capsys, first.cwd)[0]
    acts(helper, "READY: the helper's")
    assert ROW.search(text(helper)) and first.act() is None and looks(first) == [False] * 4


def test_another_sessions_charter_with_this_launchs_row_copied_in(first, capsys):
    """Build 9's L2: a copied row is none, so it is a later charter with no mark."""
    first.open()
    mine = printed(capsys, first.cwd)[0]
    acts(mine, WAIT)
    first.open(CODEX_THREAD_ID="")
    other = printed(capsys, first.cwd)[0]
    with open(other, "w", encoding="utf-8") as f:
        f.write(text(mine))
    acts(other, "READY: another session's")
    assert first.act() is None and looks(first) == [False] * 4


def test_two_opened_in_one_start_the_seconds_row_lost(first, capsys):
    """Build 9's L3: the first is not read while a later one may be this start's own."""
    first.open()
    acts(printed(capsys, first.cwd)[0], "READY: the first's")
    first.open()
    b = printed(capsys, first.cwd)[0]
    with open(b, "w", encoding="utf-8") as f:
        f.write("\n".join(x for x in text(b).split("\n") if "| chain |" not in x))
    acts(b, WAIT)
    assert first.act() is None and looks(first) == [False] * 4


def test_its_own_written_anew_from_another_chains_text(two, plain, capsys):
    """Build 9's L4: that chain's row in it is none, so the handoff's is not read."""
    a, b = First(two[0]), First(two[0], "beta-codex", T2)
    successor(a)
    b.open()
    hers = printed(capsys, b.cwd)[0]
    a.open()
    mine = printed(capsys, a.cwd)[0]
    with open(mine, "w", encoding="utf-8") as f:
        f.write(text(hers))
    acts(mine, WAIT)
    assert a.act() is None and looks(a) == [False] * 4
    acts(hers, "READY: build the lexer")
    assert looks(b, 1) == [False]                   # for beta too, a later one with no mark
    b.open()
    acts(printed(capsys, b.cwd)[0], "READY: build the lexer")
    assert looks(b, 1) == [True] and looks(a) == [False] * 4


@pytest.mark.parametrize("to", ["-7.md", "-1-row.md"], ids=["later", "a row's"])
def test_a_renamed_charter_holds_no_mark(first, capsys, to):
    to = charter.today() + to
    first.open()
    path = printed(capsys, first.cwd)[0]
    acts(path, "READY: build the parser")
    os.rename(path, first.dir / to)
    assert first.act() is None and looks(first) == [False] * 4
    first.open("--continue")
    new = printed(capsys, first.cwd)[0]
    assert os.path.basename(new) != to and first.own() == new


def with_mark(how, row):
    """A charter's text with `row` where `how` says, and ready work."""
    title, table = "# Sitting 2026-12-31-5: made up\n\n", "| item | value |\n|---|---|\n| goal | x |\n"
    return {
        "in the table": title + table + row,
        "in prose": title + table + "\nIts row was " + row,
        "in a fence": title + table + "\n```\n" + table + row + "```\n",
        "in a fence first": "```\n" + title + table + row + "```\n" + title + table,
        "in a second table": title + table + "\n" + table + row,
        "after prose": title + "words\n\n" + table + row,
        "twice": title + table + row + row,
        "beside another's": title + table + row + f"| chain | {'0' * 12} {'0' * 16} {'0' * 8} |\n",
        "indented": title + "    " + (table + row).replace("\n", "\n    ").rstrip(" "),
        "with no title": table + row,
        "under prose for a title": "words\n\n" + table + row,
        "with no rule": title + "| item | value |\n| goal | x |\n" + row,
        "with a word more": title + table + row.replace(" |\n", " x |\n"),
        "cut short": title + table + row[:-4] + " |\n",
    }[how] + "\n## Next act\n\nREADY: build the parser\n"


@pytest.mark.parametrize("how", [
    "in the table", "in prose", "in a fence", "in a fence first", "in a second table", "after prose",
    "twice", "beside another's", "indented", "with no title", "under prose for a title",
    "with no rule", "with a word more", "cut short"])
def test_the_mark_counts_once_and_in_the_table_under_the_title_alone(first, how):
    (first.dir / "2026-12-31-5.md").write_text(with_mark(how, first.row("2026-12-31-5.md")))
    assert looks(first, 1) == [how == "in the table"]


def test_a_charter_is_read_again_only_where_it_changed(first, capsys, monkeypatch):
    for day in ("2026-12-28", "2026-12-29"):
        first.note(WAIT, f"{day}-3.md", record=False)
    first.note(WAIT, "2026-12-31-1.md", record=False)
    first.open()
    path = printed(capsys, first.cwd)[0]
    acts(path, WAIT)
    real, seen = charter._read_regular, []
    monkeypatch.setattr(charter, "_read_regular",
                        lambda p: (seen.append(os.path.basename(p)), real(p))[1])
    for k in range(3):
        assert first.poll(after=HALF + 2 * k) is None
    mine = os.path.basename(path)
    assert sorted(seen) == sorted({"2026-12-31-1.md", mine})
    acts(path, "READY: build the parser")
    assert first.poll(after=HALF + 8) == DID and seen[2:] == [mine]


def test_a_marked_charter_through_a_handoff(box, capsys):
    """`checkpoint --respawn` of the charter that a wake-work chain's session opened."""
    from test_codex_wake import NAME, SID, Writer
    on(box)
    w = Writer(box)
    w.issue(dict(json.loads(w.launch.read_text()), wake_work=True, chain_key="c" * 64))
    recorded(w.env, w.cwd, SID, f"made-up start prompt {codex_chain.tag(NAME)}")
    env = {k: w.env[k] for k in ("AGENTIK_HOST", "AGENTIK_CHAIN", "AGENTIK_CHAIN_GEN",
                                 codex_chain.CHAIN_VAR, codex_wake.LAUNCH_VAR, "CODEX_THREAD_ID")}
    said = []
    for more in ({}, {"CODEX_THREAD_ID": ""}):                  # marked, and then a plain one
        rc, out, err = _run(box, "charter", "open", "made-up goal", env={**env, **more})
        assert rc == 0 and not err
        path = out.strip()
        f = os.path.join(w.cwd, path)
        assert bool(ROW.search(text(f))) is not bool(more)
        acts(f, "RESPAWN: READY: build the parser")
        check = _run(box, "charter", "check", path, env=env)
        w.handoff.unlink(missing_ok=True)
        rc, out, err = _run(box, "checkpoint", "--commit", path, "--respawn", "--charter", path,
                            env=env)
        assert rc == 0, err
        said.append([x.replace(path, "PATH") for x in (*check[1:], err)])
        assert json.loads(w.handoff.read_text())["charter_path"] == path
        assert codex_chain.verified(w.home, 1, w.cwd)
    assert said[0] == said[1]


# ---- for whom ---------------------------------------------------------------------------------

def test_an_open_writes_the_charter_alone(first, capsys):
    sdir = resolver.session_dir(state(), T1)
    sdir.mkdir(parents=True)
    resolver.save_request(sdir, first.cwd, None, None)
    before = tree(state())
    for argv in ((), ("--continue",)):
        first.open(*argv)
        path, err = printed(capsys, first.cwd)
        assert not err and ROW.search(text(path)) and tree(state()) == before

@pytest.mark.parametrize("how", ["no flag", "a torn launch", "wake.codex off", "no key",
                                 "a key in capitals", *OTHERS])
def test_any_other_command_writes_and_prints_as_before(first, capsys, monkeypatch, how):
    if how in ("no flag", "no key", "a key in capitals"):
        key = first.doc.pop("chain_key" if how != "no flag" else "wake_work")
        if how == "a key in capitals":
            first.doc["chain_key"] = key.upper()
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
    assert not err and "| chain |" not in text(path)
    assert (sdir / hooks.CHARTER_REC).read_text() == json.dumps({"path": path}) + "\n"


def test_an_open_in_another_folder_is_not_read(first, two, capsys, tmp_path):
    """As the Claude session's record: an open in a worktree never takes its place."""
    first.open()
    path, _ = printed(capsys, first.cwd)
    first.open(cwd=two[1])
    assert "| chain |" not in text(printed(capsys, two[1])[0])
    first.open("--dir", str(tmp_path / "away"))
    assert "| chain |" not in text(printed(capsys, first.cwd)[0])
    assert first.own() == path


# ---- over the chain itself ----------------------------------------------------------------------

@pytest.mark.parametrize("alone", [False, True], ids=["attended", "unattended"])
def test_a_command_of_the_chains_own_child_marks_it(box, monkeypatch, alone):  # noqa: F811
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


def test_a_start_without_the_flag_in_between_wakes_for_nothing_of_before(first, capsys):
    """Fix brief 7, item 4: that start leaves no value, so the next one makes another."""
    first.open()
    f = printed(capsys, first.cwd)[0]
    acts(f, "READY: the first start's")
    relaunched(first, chain_key="d" * 64)
    assert first.own() is None and looks(first) == [False] * 4
    first.open("--continue")
    new = printed(capsys, first.cwd)[0]
    assert new != f and first.own() == new and text(f).endswith("READY: the first start's\n")
    acts(new, WAIT)
    assert looks(first) == [False] * 4
