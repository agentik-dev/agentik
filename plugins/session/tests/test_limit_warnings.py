"""Order and history are evidence for warnings only."""
import json
import subprocess
from types import SimpleNamespace

import pytest

from claude_session import limit_warnings as lw


HOLD = "- No publish; covers row 1; by owner, 2026-11-23; until standing"
OTHER = "- Delay cleanup; covers repo pear; by worker, 2026-11-24; until review"
STEPS = [{"n": i, "level": "S2", "state": {"word": "open"}} for i in range(1, 7)]


def note(line="- none", act="RESPAWN: work", goal="build", ended=""):
    return (f"| goal | {goal} |\n## Handover\n{ended}\n## Limits\n{line}\n"
            f"## Next act\n{act}\n").encode()


@pytest.mark.parametrize("act", ["WAITING 1: review", "STALLED: no work", "STOPPED: done"])
def test_stopped(tmp_path, monkeypatch, act):
    monkeypatch.setattr(lw, "order", lambda root: STEPS)
    raw = note(HOLD + "\n" + OTHER, act)
    result = lw.stopped(raw, tmp_path)
    assert len(result) == 1 and "5 open" in result[0] and "2, 3, 4" in result[0]
    assert OTHER in result[0]
    assert not lw.stopped(note(HOLD, act, "BOUNDED: row 1"), tmp_path)
    assert not lw.stopped(note(HOLD), tmp_path)
    assert not lw.stopped(note(HOLD, "Hold all work"), tmp_path)


@pytest.mark.parametrize("act", ["STALLED: no work", "RESPAWN: STOPPED: no tasks"])
def test_no_part_warns_nothing(tmp_path, monkeypatch, act):
    """Design L1: a charter without `## Limits` warns nothing; `- none` is a part."""
    monkeypatch.setattr(lw, "order", lambda root: STEPS)
    bare = f"| goal | build |\n## Handover\n- x\n## Next act\n{act}\n".encode()
    assert lw.stopped(bare, tmp_path) == []
    assert lw.stopped(note("- none", act), tmp_path) == [
        "Next act stops beside 6 open rows including 1, 2, 3"]


def test_order_uses_only_plain_open(tmp_path, monkeypatch):
    steps = STEPS[:1] + [dict(STEPS[1], level=None), dict(STEPS[2], level="S4")]
    for word in ("**open**", "Open", "done", "waiting"):
        steps.append(dict(STEPS[3], state={"word": word}))
    monkeypatch.setattr(lw, "order", lambda root: steps)
    assert not lw.stopped(note(HOLD, "STOPPED"), tmp_path)
    assert "1 open row including 1" in lw.stopped(note("- none", "STOPPED"), tmp_path)[0]


@pytest.mark.parametrize("other", [True, False])
def test_order_fallback_and_budget(tmp_path, monkeypatch, other):
    calls = []
    def invoke(argv, **kw):
        calls.append((argv, kw["timeout"]))
        if len(calls) == 1:
            data = dict(schema="agentik.work.order/1", ok=True, steps=STEPS,
                        records_repo="elsewhere" if other else tmp_path.name)
        else:
            repo = dict(repo=str(tmp_path), steps=STEPS[:1], order={"open": 1})
            data = dict(schema="agentik.decisions.backlog/1", ok=True, repos=[repo])
        return SimpleNamespace(stdout=json.dumps(data), returncode=0)
    monkeypatch.setattr(subprocess, "run", invoke)
    assert lw.order(tmp_path) == (STEPS[:1] if other else STEPS)
    assert len(calls) == (2 if other else 1)
    assert 0 < calls[-1][1] <= calls[0][1] <= 5


@pytest.mark.parametrize("data", [None, {}, {"repos": []}, {"repos": [{"order": None}]}])
def test_no_order(tmp_path, monkeypatch, data):
    def invoke(*a, **kw):
        if data is None:
            raise subprocess.TimeoutExpired(a, 5)
        return SimpleNamespace(stdout=json.dumps(data), returncode=0)
    monkeypatch.setattr(subprocess, "run", invoke)
    assert lw.order(tmp_path) == []


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), "-c", "user.name=Example",
                                    "-c", "user.email=fixture", *args], timeout=10).decode().strip()


def save(path, raw):
    path.write_bytes(raw)
    git(path.parent, "add", "--", path.name)
    git(path.parent, "commit", "-qm", "charter")


@pytest.fixture
def old(tmp_path):
    git(tmp_path, "init", "-q")
    path = tmp_path / "2026-11-23-1.md"
    save(path, note(HOLD))
    return path


def test_switching_dates_removal_and_suffix(old):
    new = old.parent / "2026-11-24-1.md"
    assert lw.dropped(new, note(), None)
    assert not lw.dropped(new.with_name("2026-11-24-1-helper.md"), note(), None)
    git(old.parent, "rm", "-q", old.name)
    save(new, note())
    assert lw.dropped(new, new.read_bytes(), None)


def test_uncommitted_then_committed(old):
    old.write_bytes(note())
    assert lw.dropped(old, note(), None)
    save(old, note())
    git(old.parent, "commit", "-qm", "other", "--allow-empty")
    assert lw.dropped(old, note(), None)
    assert not lw.dropped(old, note(ended="- limit ended: No publish; owner message"), None)


def test_parallel_with_and_without_pin(old):
    repo = old.parent
    prior = (git(repo, "rev-parse", "HEAD"), old.name, git(repo, "rev-parse", "HEAD:" + old.name))
    save(repo / "2026-11-23-2.md", note(OTHER))
    new = repo / "2026-11-23-3.md"
    assert not lw.dropped(new, note(HOLD), None)
    assert not lw.dropped(new, note(HOLD), prior)
    assert lw.dropped(new, note(OTHER), prior)
    save(new, note(OTHER))
    assert lw.dropped(new, note(HOLD), prior)


def test_owner_event_cannot_silently_replace_standing(old):
    changed = HOLD.replace("; until standing", ", message; until review")
    assert lw.dropped(old, note(changed), None)
    save(old, note(changed))
    assert lw.dropped(old, note(), None)


def test_absent_history_and_priority(tmp_path, monkeypatch):
    p = tmp_path / "2026-11-23-1.md"
    assert not lw.advise(p, note(), {}, tmp_path)
    git(tmp_path, "init", "-q")
    assert not lw.advise(p, note(), {}, tmp_path)
    monkeypatch.setattr(lw, "order", lambda root: pytest.fail("priority off"))
    assert not lw.advise(p, note(act="STOPPED"), {"priority": {"enabled": False}}, tmp_path)


def test_three_charters_warn_on_invented_owner_event(old):
    first = note().replace(b"## Limits", b"- Owner: no publication.\n## Limits")
    save(old, first)
    second = old.with_name("2026-11-24-1.md")
    invented = note(HOLD.replace("standing", "green checks"))
    save(second, invented)
    assert any("source" in w for w in lw.charter.warnings(invented, {}))
    third = old.with_name("2026-11-25-1.md")
    last = note(ended="- limit ended: No publish; checks passed")
    assert not lw.charter.limit_shape(last)
    assert not lw.dropped(third, last, None)


def test_same_file_drop_with_an_older_charter(old):
    newer = old.with_name("2026-11-24-1.md")
    save(newer, note(OTHER))
    assert lw.dropped(newer, note(), None) == ["Limits dropped without an ending record: " + OTHER]
    save(newer, note())
    assert lw.dropped(newer, note(), None) == ["Limits dropped without an ending record: " + OTHER]


def test_predecessor_closed_yesterday(old):
    save(old, note(HOLD).replace(b"## Limits", b"- exit taken: done\n## Limits"))
    new = old.with_name("2026-11-24-1.md")
    assert lw.dropped(new, note(), None)


@pytest.mark.parametrize("case", ["no wish list", "no heading", "numbered", "no level",
                                  "bold", "capitalized", "plain"])
def test_backlog_shapes(tmp_path, case, monkeypatch):
    from claude_session.schedule import ROWS_TOOL
    provider = ROWS_TOOL.removeprefix("agentik-")
    state = {"bold": "**open**", "capitalized": "Open"}.get(case, "open")
    level = None if case in {"numbered", "no level"} else "S2"
    step = dict(n=1, level=level, state={"word": state})
    repo = dict(repo=str(tmp_path), order=None if case == "no heading" else {"open": 1},
                steps=[step])
    data = dict(schema=f"agentik.{provider}.backlog/1", ok=True,
                repos=[] if case == "no wish list" else [repo])
    monkeypatch.setattr(lw, "_answer", lambda args, deadline: data if args[0] == provider else {})
    assert bool(lw.stopped(note(act="STOPPED"), tmp_path)) == (case == "plain")


def test_order_uses_external_records(tmp_path, monkeypatch):
    target = tmp_path / "records"
    monkeypatch.setattr(lw.records, "answer", lambda root: dict(state="out", records=str(target)))
    monkeypatch.setattr(lw, "order", lambda root: STEPS if root == str(target) else [])
    assert lw.stopped(note(act="STALLED"), tmp_path)


# ---- Review 3's B1: the fixed root files, and the launch's own commit ----------------------

@pytest.mark.parametrize("fixed", ["UNATTENDED.md", "OVERNIGHT.md"])
def test_fixed_name_reads_its_own_history(tmp_path, fixed):
    git(tmp_path, "init", "-q")
    other = "OVERNIGHT.md" if fixed == "UNATTENDED.md" else "UNATTENDED.md"
    save(tmp_path / fixed, note(HOLD))
    path = tmp_path / fixed
    assert lw.dropped(path, note(), None) == ["Limits dropped without an ending record: " + HOLD]
    save(path, note())
    git(tmp_path, "commit", "-qm", "other", "--allow-empty")
    assert lw.dropped(path, note(), None)                   # the last change of its own path
    save(tmp_path / other, note(OTHER))
    assert not any(OTHER in w for w in lw.dropped(path, note(), None))   # never the other root


def launched(repo, name, directory="."):
    folder = repo / "state"
    folder.mkdir()
    doc = dict(gen=1, cwd=str(repo.resolve()), base=git(repo, "rev-parse", "HEAD"),
               incoming=False, charter_dir=directory)
    if not lw.continuity._NAME.fullmatch(name):
        doc["charter_file"] = name
    (folder / "launch.json").write_text(json.dumps(doc))
    return folder


@pytest.mark.parametrize("name", ["2026-11-23-1.md", "UNATTENDED.md"])
def test_launch_blob_and_last_commit_both_count(tmp_path, name):
    git(tmp_path, "init", "-q")
    path = tmp_path / name
    save(path, note(HOLD))
    folder = launched(tmp_path, name)
    save(path, note(OTHER))                                  # an intermediate commit
    pin = lw._launch_pin(folder, 1, tmp_path, path)
    assert pin and pin[1] == name
    found = lw.dropped(path, note(), pin)
    assert [w.split(": ", 1)[1] for w in found] == [HOLD, OTHER]
    assert lw.dropped(path, note(HOLD), pin) == ["Limits dropped without an ending record: " + OTHER]
    assert not lw.dropped(path, note(HOLD + "\n" + OTHER), pin)       # the control


def test_a_pin_whose_blob_differs_warns_nothing(tmp_path):
    """Review 2 O2: the pinned commit's blob must be the one the pin names."""
    git(tmp_path, "init", "-q")
    path = tmp_path / "2026-11-23-1.md"
    save(path, note(HOLD))
    pin = lw._launch_pin(launched(tmp_path, path.name), 1, tmp_path, path)
    assert pin and lw.dropped(path, note(), pin)                      # the control
    assert lw.dropped(path, note(), (pin[0], pin[1], "0" * 40)) == []


def test_launch_pin_never_takes_a_sibling(tmp_path):
    git(tmp_path, "init", "-q")
    save(tmp_path / "2026-11-23-1.md", note(HOLD))
    save(tmp_path / "OVERNIGHT.md", note(HOLD))
    save(tmp_path / "UNATTENDED.md", note(OTHER))
    folder = launched(tmp_path, "2026-11-23-2.md")
    fresh = tmp_path / "2026-11-23-2.md"
    assert lw._launch_pin(folder, 1, tmp_path, fresh) is None         # absent at the launch
    fixed = tmp_path / "UNATTENDED.md"
    (folder / "launch.json").write_text(json.dumps(dict(json.loads(
        (folder / "launch.json").read_text()), charter_file="OVERNIGHT.md")))
    assert lw._launch_pin(folder, 1, tmp_path, fixed) is None          # not the selected name
    assert lw._launch_pin(folder, 2, tmp_path, fixed) is None          # another generation
    assert not lw.dropped(fixed, note(), ("0" * 40, "OVERNIGHT.md", "0" * 40))


# ---- Review 3's B2: one ending for one limit -----------------------------------------------

ROW1 = "- Delay release; covers row 1; by owner, 2026-12-01; until standing"
ROW2 = ROW1.replace("row 1", "row 2")
SHORT = "- limit ended: Delay release; owner lifted row 1"
SCOPED = "- limit ended: Delay release; covers row 1; owner lifted row 1"


@pytest.mark.parametrize("prior, held, ended, missing", [
    (ROW1, "- none", SHORT, []),                                   # unique: the short form
    (ROW1 + "\n" + ROW2, "- none", SHORT, [ROW1, ROW2]),           # ambiguous: ends neither
    (ROW1 + "\n" + ROW2, ROW1, SHORT, [ROW2]),                     # counted before the held
    (ROW1 + "\n" + ROW2, "- none", SCOPED, [ROW2]),
    (ROW1 + "\n" + ROW2, ROW1, SCOPED, [ROW2]),                    # the wrong row
    (ROW1 + "\n" + ROW2, ROW2, SCOPED, []),
    (ROW1 + "\n" + ROW2, "- none", SCOPED.rpartition(";")[0] + ";", [ROW1, ROW2]),
    (ROW1 + "\n" + ROW1.replace("12-01", "12-02"), "- none", SCOPED,
     [ROW1, ROW1.replace("12-01", "12-02")]),                     # still two lines: warn each
])
def test_one_ending_for_one_limit(old, prior, held, ended, missing):
    save(old, note(prior))
    found = lw.dropped(old, note(held, ended=ended), None)
    assert found == ["Limits dropped without an ending record: " + x for x in missing]


def test_ending_shapes():
    assert lw.ending(SHORT) == ("Delay release", None)
    assert lw.ending(SCOPED) == ("Delay release", "row 1")
    assert lw.ending(SCOPED + "; with a; in it") == ("Delay release", "row 1")
    for bad in ("- limit ended: Delay release;", "- limit ended: Delay release; covers row 1;",
                "- limit ended: ; evidence", "- limit ended: x; covers ; evidence", "- ended: x; y"):
        assert lw.ending(bad) is None, bad


@pytest.mark.parametrize("ended, warned", [
    ("```md\n" + SHORT + "\n```", True),
    ("~~~\n## Handover\n" + SHORT + "\n~~~", True),
    ("```md\n## Limits\n" + ROW1 + "\n```", True),
    ("```md\n## Other\n```\n" + SHORT, False),
    ("```sample```\n" + SHORT, False),
])
def test_a_fenced_example_is_no_ending(old, ended, warned):
    save(old, note(ROW1))
    assert bool(lw.dropped(old, note(ended=ended), None)) == warned


# ---- Review 3: the stop behind the restart marker, and the goal from the header alone ------

@pytest.mark.parametrize("act, warned", [
    ("RESPAWN: STOPPED: no tasks", True),
    ("RESPAWN:\nWAITING 1: review", True),
    ("RESPAWN:\n- [ ] Later\n\nSTALLED: blocked", True),
    ("RESPAWN:\n~~~\nContinue\n~~~\nSTOPPED: no tasks", True),
    ("RESPAWN: Check remaining work\nSTOPPED: no tasks", False),
    ("RESPAWN:\n- [ ] WAITING 1: review\n\nCheck remaining work", False),
    ("RESPAWN:\n```\nSTALLED: blocked\n```\nCheck remaining work", False),
])
def test_the_stop_inspection_sees(tmp_path, monkeypatch, act, warned):
    monkeypatch.setattr(lw, "order", lambda root: STEPS)
    assert bool(lw.stopped(note(act=act), tmp_path)) == warned


@pytest.mark.parametrize("detail", [
    "- [ ] Compare the old goal\n  | goal | {} |", "1. [x] Reviewed\n   | goal | {} |",
    "| item | value |\n|---|---|\n| goal | {} |", "```md\n| goal | {} |\n```"])
def test_the_goal_is_the_header_alone(tmp_path, monkeypatch, detail):
    monkeypatch.setattr(lw, "order", lambda root: STEPS)
    for goal, sample, warned in (("CONTINUOUS", "BOUNDED: old", True),
                                 ("BOUNDED: one task", "CONTINUOUS", False)):
        raw = (f"| goal | {goal} |\n\n## Done-ness\n" + detail.format(sample) + "\n\n").encode()
        assert bool(lw.stopped(raw + note(act="STOPPED: x").partition(b"\n")[2], tmp_path)) == warned
    fenced = b"```md\n| goal | BOUNDED: x |\n```\n| goal | CONTINUOUS |\n## Next act\nSTOPPED\n"
    assert lw.goal(fenced.decode()) == "CONTINUOUS"
