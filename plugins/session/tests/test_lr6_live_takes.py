"""Packet lr6-live-takes: the map applies only while the repo has no live session; a session that
starts in a mapped repo takes its own lines and those waiting for it in its answerer's box.

Every case runs in the per-test temp HOME and state root (conftest) with temp checkouts under
`tmp_path`; no live state, box or map is read. The names are made up: `alpha` answers for
`gamma` and `delta`; `beta` is a sender."""

import json
import os
import time

import pytest

from claude_session import answers, cli, doctor, lines, standing

from test_in3_line import SID, call, checkout, ctx, said, send, state  # noqa: F401
from test_lr2_answers import files, map_file, write_map
from test_lr3_standing import dead_pid, made_up, mine, verb  # noqa: F401


@pytest.fixture(autouse=True)
def plain(monkeypatch):
    for k in ("CLAUDE_CODE_ENTRYPOINT", "CLAUDE_PROJECT_DIR", "CLAUDE_SESSION_HELPER",
              "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def four(tmp_path, monkeypatch):
    """alpha, the answerer; beta, a sender; gamma and delta, answered for by alpha."""
    alpha, beta, gamma, delta = (checkout(tmp_path, n) for n in ("alpha", "beta", "gamma",
                                                                    "delta"))
    write_map({"answer": (alpha, [gamma, delta])})
    return alpha, beta, gamma, delta


def r(co) -> str:
    return str(co.resolve())


def own(ptr: dict, co) -> None:
    """Written in `co`'s own box, as a line to it with no map."""
    assert ptr["to"] == r(co) and "for" not in ptr and not ptr["head"].startswith("for ")


def live(co, sid="s-live"):
    return made_up(co, sid, time.time())


# Acceptance 1, R1: a mapped T with a live record gets its lines in its own box.

def test_r1_send_to_a_mapped_repo_with_a_live_session_goes_to_its_own_box(four):
    alpha, beta, gamma, _ = four
    live(gamma)
    lid = send(beta, gamma)
    assert files(alpha) == {}
    own(files(gamma)[lid][1], gamma)


def test_r1_send_text_and_told_say_its_own_box_live(four, capsys):
    alpha, beta, gamma, _ = four
    live(gamma)
    rc, out, err = verb(capsys, "send", str(gamma), "--text", "a word")
    assert rc == 0 and files(alpha) == {}
    lid = out.strip()
    _, ptr = files(gamma)[lid]
    own(ptr, gamma)
    assert ptr["head"] == "a word"
    assert err == f"line send: box of {r(gamma)}: live\n"


def test_r1_a_close_s_line_back_to_a_live_mapped_sender_is_its_own(four):
    alpha, beta, gamma, _ = four
    lid = send(gamma, beta)
    live(gamma)
    back, why = lines.close(state(), r(beta), lid, "done")
    assert why is None and files(alpha) == {}
    _, ptr = files(gamma)[back]
    own(ptr, gamma)
    assert ptr["closes"] == lid and ptr["head"] == f"line {lid} closed as done"


def test_r1_a_report_to_a_live_mapped_sender_is_its_own(four):
    alpha, beta, gamma, _ = four
    live(gamma)
    p = lines.box(state(), r(beta)) / "0123456789ab.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"id": "0123456789ab", "from": r(gamma), "to": r(beta),
                             "file": "/nowhere/x.md", "head": "a plain head",
                             "sent": time.time()}))
    lines.take(state(), {"session_id": "s", "cwd": r(beta)}, {"CLAUDE_PROJECT_DIR": r(beta)})
    assert (p.parent / "aside" / p.name).exists() and files(alpha) == {}
    ((rid, (_, ptr)),) = [(k, v) for k, v in files(gamma).items() if v[0] != "sessions"]
    own(ptr, gamma)
    assert ptr["head"] == "line 0123456789ab to beta was set aside (its file is outside)"


def test_r1_with_no_live_record_the_line_goes_to_the_answerer(four, capsys):
    alpha, beta, gamma, _ = four
    f = made_up(gamma, "s-gone", time.time(), pid=dead_pid())
    lid = send(beta, gamma)
    assert lid in files(alpha) and files(alpha)[lid][1]["for"] == r(gamma)
    assert not f.exists() and lid not in files(gamma)


def test_r1_the_senders_own_session_is_left_out(four, capsys, monkeypatch):
    alpha, beta, gamma, _ = four
    live(gamma, SID)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    rc, out, err = verb(capsys, "send", str(gamma), "--text", "a word")
    assert rc == 0 and out.strip() in files(alpha) and "which answers for" in err


# Acceptance 2, R2: a session at T takes its own box and its answerer's pointers for T.

def _three_for_gamma(beta, gamma):
    ids = []
    for i, word in enumerate(("one", "two", "three")):
        ids.append(send(beta, gamma, word))
        p = next(lines.box(state(), "/").parent.glob(f"*/{ids[-1]}.json"))
        os.utime(p, (1000.0 + i, 1000.0 + i))            # oldest first, by its file's time
    return ids


def test_r2_taker_is_a_mapped_repos_top(four):
    alpha, beta, gamma, _ = four
    assert lines.taker({"cwd": r(gamma)}, {"CLAUDE_PROJECT_DIR": r(gamma)}) == r(gamma)


def test_r2_three_lines_for_t_move_to_t_and_leave_h(four, capsys, monkeypatch):
    alpha, beta, gamma, delta = four
    ids = _three_for_gamma(beta, gamma)
    other = send(beta, delta, "for another repo")
    assert set(files(alpha)) == {*ids, other} and files(gamma) == {}
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", r(gamma))
    got = ctx(call("UserPromptSubmit", gamma))
    assert got == said(ids[0], "beta", "for gamma: one")
    assert set(files(gamma)) == set(ids) and set(files(alpha)) == {other}
    assert files(gamma)[ids[0]][0] == "taken" and files(gamma)[ids[1]][0] == ""
    assert files(gamma)[ids[1]][1]["for"] == r(gamma)        # never rewritten
    rc, out, _ = verb(capsys, "list", "--json")
    rows = {x["id"]: x["state"] for x in json.loads(out)["to"]}
    assert rc == 0 and rows == {ids[0]: "taken", ids[1]: "waiting", ids[2]: "waiting"}
    held = lines.listing(state(), r(alpha))["to"]
    assert [x["id"] for x in held] == [other]
    assert ctx(call("UserPromptSubmit", gamma)) == said(ids[1], "beta", "for gamma: two")


def test_r2_one_the_answerer_has_taken_stays_its_own(four, monkeypatch):
    alpha, beta, gamma, _ = four
    lid = send(beta, gamma)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", r(alpha))
    assert lid in ctx(call("UserPromptSubmit", alpha))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", r(gamma))
    assert ctx(call("UserPromptSubmit", gamma)) == ""
    assert files(alpha)[lid][0] == "taken" and files(gamma) == {}


def test_r2_a_move_never_overwrites_and_a_cut_move_ends_at_the_next_take(four, monkeypatch):
    alpha, beta, gamma, _ = four
    lid, cut = send(beta, gamma, "one"), send(beta, gamma, "two")
    hb, tb = lines.box(state(), r(alpha)), lines.box(state(), r(gamma))
    tb.mkdir(parents=True)
    (tb / f"{lid}.json").write_text("{}")                   # the id is there: no overwrite
    (hb / "moving").mkdir()
    os.rename(hb / f"{cut}.json", hb / "moving" / f"{cut}.json")   # a move cut after its claim
    assert lines._carry(state(), r(gamma)) == 1
    assert (hb / f"{lid}.json").exists() and (tb / f"{lid}.json").read_text() == "{}"
    assert (tb / f"{cut}.json").exists() and not (hb / "moving" / f"{cut}.json").exists()


def test_r2_an_opened_marker_goes_with_its_pointer(four, monkeypatch):
    alpha, beta, gamma, _ = four
    lid = send(beta, gamma)
    lines.mark_opened(state(), lid, r(alpha))
    assert (lines.box(state(), r(alpha)) / f"{lid}.opened").exists()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", r(gamma))
    assert lid in ctx(call("UserPromptSubmit", gamma))
    assert (lines.box(state(), r(gamma)) / f"{lid}.opened").exists()
    assert lines.show(state(), lid)["state"] == "opened"


def test_r2_a_moved_line_counts_and_is_opened_at_t(four, monkeypatch):
    alpha, beta, gamma, _ = four
    ids = _three_for_gamma(beta, gamma)
    assert lines._carry(state(), r(gamma)) == 3
    assert lines.open_here(state(), r(gamma))["open"] == 3
    lines.mark_opened(state(), ids[1], r(gamma))
    assert lines.show(state(), ids[1])["state"] == "opened"


# Acceptance 3, R3: a close at T of a moved line goes back to its sender.

def test_r3_a_close_at_t_of_a_moved_line_reaches_the_sender(four, capsys, monkeypatch):
    alpha, beta, gamma, _ = four
    lid = send(beta, gamma)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", r(gamma))
    assert lid in ctx(call("UserPromptSubmit", gamma))
    rc, out, _ = verb(capsys, "close", lid, "--as", "done")
    back = out.strip()
    assert rc == 0 and lines.ID.match(back)
    _, ptr = files(beta)[back]
    assert ptr["to"] == r(beta) and ptr["from"] == r(gamma) and ptr["closes"] == lid
    assert files(gamma)[lid][0] == "closed" and lines.show(state(), lid)["state"] == \
        "closed as done"
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", r(beta))
    assert back in ctx(call("UserPromptSubmit", beta))


def test_r3_the_line_back_to_a_mapped_sender_with_no_session_goes_to_its_answerer(four,
                                                                                    monkeypatch):
    alpha, beta, gamma, delta = four
    lid = send(delta, gamma)                               # delta, mapped, sends; no session
    assert lines._carry(state(), r(gamma)) == 1
    back, why = lines.close(state(), r(gamma), lid, "done")
    assert why is None
    _, ptr = files(alpha)[back]
    assert ptr["for"] == r(delta) and ptr["closes"] == lid
    assert ptr["head"] == f"for delta: line {lid} closed as done"
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", r(alpha))
    assert ctx(call("UserPromptSubmit", alpha)) == said(back, "gamma", ptr["head"])


def test_r3_a_moved_line_is_closed_at_t_alone(four):
    alpha, beta, gamma, _ = four
    lid = send(beta, gamma)
    lines._carry(state(), r(gamma))
    with pytest.raises(lines.Refused, match="not addressed to this checkout"):
        lines.close(state(), r(alpha), lid, "done")
    assert lines.close(state(), r(gamma), lid, "declined")[1] is None


# Acceptance 4, R4: the map's other rules stand.

def test_r4_a_mapped_repo_with_no_session_is_answered_for(four, monkeypatch):
    alpha, beta, gamma, _ = four
    lid = send(beta, gamma)
    assert files(alpha)[lid][1]["for"] == r(gamma)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", r(alpha))
    assert ctx(call("UserPromptSubmit", alpha)) == said(lid, "beta", "for gamma: fix the gate's wall")


def test_r4_doctor_names_a_faulty_map_and_it_routes_nothing(four, capsys):
    alpha, beta, gamma, _ = four
    map_file().write_text(map_file().read_text() + f"again:\n  checkout: \"{beta}\"\n  for:\n"
                          f"    - \"{gamma}\"\n")
    lid = send(beta, gamma)
    assert "no line is routed" in capsys.readouterr().err and lid in files(gamma)
    row = doctor._check_answers(os.environ)
    assert row is not None and not row.ok


def test_r4_the_docstrings_say_the_rule():
    for mod in (answers, lines):
        assert "lr6" in mod.__doc__ and "live session" in mod.__doc__
    assert standing.live is not None


# Fix round 1 of review 1, F1: a pointer that fails to load in the answerer's box is skipped
# alone; `_carry` never stops the take of the session's own box.

def _bad_and_good(alpha, beta, gamma):
    """A line for gamma waiting in alpha's box, one in gamma's own (live), and a file in alpha's
    box that loads as no mapping."""
    routed = send(beta, gamma, "routed")
    os.utime(next(lines.box(state(), r(alpha)).glob(f"{routed}.json")), (1000.0, 1000.0))
    live(gamma)
    mine_ = send(beta, gamma, "its own")
    (lines.box(state(), r(alpha)) / "abcdefabcdef.json").write_text("[]")
    return routed, mine_


def test_f1_a_file_that_is_no_mapping_in_h_s_box_stops_no_take(four, monkeypatch):
    alpha, beta, gamma, _ = four
    routed, mine_ = _bad_and_good(alpha, beta, gamma)
    assert lines._carry(state(), r(gamma)) == 1
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", r(gamma))
    assert ctx(call("UserPromptSubmit", gamma)) == said(routed, "beta", "for gamma: routed")
    assert ctx(call("UserPromptSubmit", gamma)) == said(mine_, "beta", "its own")
    assert files(alpha)["abcdefabcdef"][0] == ""            # left where it is, for alpha's take


def test_f1_a_claim_a_racing_session_landed_is_skipped_alone(four, monkeypatch):
    alpha, beta, gamma, _ = four
    routed, other = send(beta, gamma, "routed"), send(beta, gamma, "another")
    live(gamma)
    mine_ = send(beta, gamma, "its own")
    tb, real = lines.box(state(), r(gamma)), lines._move

    def raced(p, folder):                   # another session at gamma lands the claim first
        got = real(p, folder)
        if got is not None and folder.name == lines.MOVING and got.stem == routed:
            os.rename(got, tb / got.name)
        return got
    monkeypatch.setattr(lines, "_move", raced)
    assert lines._carry(state(), r(gamma)) == 1             # the other one still moves
    assert {k: v[0] for k, v in files(gamma).items() if v[0] != "sessions"} == \
        {routed: "", mine_: "", other: ""}


def test_f1_a_carry_that_raises_never_fails_the_take(four, monkeypatch):
    alpha, beta, gamma, _ = four
    live(gamma)
    mine_ = send(beta, gamma, "its own")

    def broken(*_a, **_k):
        raise AttributeError("a bug in the move")
    monkeypatch.setattr(lines, "_land", broken)             # a bug past every guard of F1
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", r(gamma))
    (lines.box(state(), r(alpha)) / "moving").mkdir(parents=True)
    (lines.box(state(), r(alpha)) / "moving" / "abcdefabcdef.json").write_text("{}")
    assert ctx(call("UserPromptSubmit", gamma)) == said(mine_, "beta", "its own")



# F2: a line the taking session sent to its own repo stays in the answerer's box.

def test_f2_the_senders_session_leaves_its_line_with_the_answerer(four, capsys, monkeypatch):
    alpha, beta, gamma, _ = four
    live(gamma, SID)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    rc, out, err = verb(capsys, "send", str(gamma), "--text", "a word")
    lid = out.strip()
    assert rc == 0 and files(alpha)[lid][0] == "" and "which answers for" in err
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", r(gamma))
    assert ctx(call("UserPromptSubmit", gamma)) == ""       # the sender's session, SID
    assert lines._carry(state(), r(gamma), SID) == 0
    assert files(alpha)[lid][0] == "" and lid not in files(gamma)
    assert [x["id"] for x in lines.listing(state(), r(alpha))["to"]] == [lid]
    got = ctx(call("UserPromptSubmit", gamma, session_id="s-second"))
    assert got == said(lid, "no checkout", "for gamma: a word")
    assert files(gamma)[lid][0] == "taken" and lid not in files(alpha)


def test_f2_a_claim_of_the_senders_session_goes_back_to_the_answerer(four):
    alpha, beta, gamma, _ = four
    lid = lines.send_text(state(), str(gamma), "a word", by=SID)
    hb = lines.box(state(), r(alpha))
    (hb / "moving").mkdir()
    os.rename(hb / f"{lid}.json", hb / "moving" / f"{lid}.json")
    assert lines._carry(state(), r(gamma), SID) == 0
    assert files(alpha)[lid][0] == "" and lid not in files(gamma)



# F3: `for` alone never widens a close-back's file check.

def _wide_back(tmp_path, co, to="/"):
    eps = checkout(tmp_path, "eps")
    far = tmp_path / "far" / "notes.md"
    far.parent.mkdir(parents=True)
    far.write_text("not under any checkout\n")
    p = lines.box(state(), r(co)) / "fedcba987654.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"id": "fedcba987654", "from": r(eps), "to": to, "for": r(co),
                             "closes": "0123456789ab", "file": str(far.resolve()),
                             "head": "line 0123456789ab closed as done",
                             "sent": time.time()}))
    return p


@pytest.mark.parametrize("who", ["beta", "gamma"])
def test_f3_a_close_back_to_the_root_for_t_is_set_aside(four, tmp_path, monkeypatch, who):
    alpha, beta, gamma, _ = four
    co = {"beta": beta, "gamma": gamma}[who]                 # unmapped, and mapped
    p = _wide_back(tmp_path, co)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", r(co))
    assert "fedcba987654" not in ctx(call("UserPromptSubmit", co))
    assert files(co)["fedcba987654"][0] == "aside"
    assert lines._own(json.loads((p.parent / "aside" / p.name).read_text()), r(co)) is False


def test_f3_a_close_back_for_t_from_another_answerer_is_set_aside(four, tmp_path, monkeypatch):
    alpha, beta, gamma, _ = four
    _wide_back(tmp_path, gamma, to=r(beta))                  # beta answers for no one
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", r(gamma))
    assert "fedcba987654" not in ctx(call("UserPromptSubmit", gamma))
    assert files(gamma)["fedcba987654"][0] == "aside"


def test_f3_a_moved_line_waits_on_a_map_fault_and_is_not_set_aside(four, monkeypatch):
    alpha, beta, gamma, _ = four
    lid = send(beta, gamma)
    assert lines._carry(state(), r(gamma)) == 1
    map_file().write_text(map_file().read_text() + f"again:\n  checkout: \"{beta}\"\n  for:\n"
                          f"    - \"{gamma}\"\n")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", r(gamma))
    assert ctx(call("UserPromptSubmit", gamma)) == ""
    assert files(gamma)[lid][0] == ""                         # it waits for the map's mend



# Notes 1 and 2 of review 1: a claim left in `moving/` is listed; the docstring.

def test_note1_a_claim_left_in_moving_is_listed_as_waiting(four):
    alpha, beta, gamma, _ = four
    lid = send(beta, gamma)
    hb = lines.box(state(), r(alpha))
    (hb / "moving").mkdir()
    os.rename(hb / f"{lid}.json", hb / "moving" / f"{lid}.json")
    assert [(x["id"], x["state"]) for x in lines.listing(state(), r(alpha))["to"]] == \
        [(lid, "waiting")]
    assert lines.show(state(), lid)["state"] == "waiting"
    assert [x["id"] for x in lines.listing(state(), r(beta))["sent"]] == [lid]


def test_note2_carry_s_docstring_says_an_opened_line_moves():
    doc = lines._carry.__doc__
    assert "opened" in doc and "marker" in doc and "stays its own" not in doc.split("opened")[0][-40:]


# Review 2's F1: a moved line T has printed is T's own whatever the map now says.

def _row_changed(alpha, beta, gamma, delta, row):
    if row == "dropped":
        write_map({"answer": (alpha, [delta])})
    else:                                                   # gamma's row now another's
        write_map({"answer": (alpha, [delta]), "other": (beta, [gamma])})


@pytest.mark.parametrize("row", ["dropped", "moved"])
def test_r2f1_a_printed_moved_line_closes_back_after_its_row_changes(four, capsys, monkeypatch,
                                                                       row):
    alpha, beta, gamma, delta = four
    lid = send(beta, gamma)                                 # no session: routed to alpha
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", r(gamma))
    assert lid in ctx(call("UserPromptSubmit", gamma))     # carried and printed
    _row_changed(alpha, beta, gamma, delta, row)
    rc, out, err = verb(capsys, "close", lid, "--as", "done")
    back = out.strip()
    assert rc == 0 and lines.ID.match(back), err
    _, ptr = files(beta)[back]
    assert ptr["to"] == r(beta) and ptr["closes"] == lid
    assert files(gamma)[lid][0] == "closed"


def test_r2f1_a_printed_moved_text_line_closes_after_its_row_is_dropped(four, monkeypatch):
    alpha, beta, gamma, delta = four
    lid = lines.send_text(state(), str(gamma), "a word")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", r(gamma))
    assert lid in ctx(call("UserPromptSubmit", gamma))
    _row_changed(alpha, beta, gamma, delta, "dropped")
    assert lines.close(state(), r(gamma), lid, "done") == (None, "a text line names no sender")
    assert files(gamma)[lid][0] == "closed"


def test_r2f1_an_unprinted_moved_line_is_still_set_aside_when_its_row_is_dropped(four,
                                                                                  monkeypatch):
    alpha, beta, gamma, delta = four
    lid = send(beta, gamma)
    assert lines._carry(state(), r(gamma)) == 1             # moved, not printed
    _row_changed(alpha, beta, gamma, delta, "dropped")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", r(gamma))
    assert lid not in ctx(call("UserPromptSubmit", gamma))
    assert files(gamma)[lid][0] == "aside"


# Review 2's F2: a claim of the sender's session that T's box already holds is dropped, never
# linked back to the answerer, so the line sits in one box and is taken once.

def _taken_once(alpha, gamma, lid, monkeypatch):
    assert lid not in files(alpha) and files(gamma)[lid][0] == ""
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", r(alpha))
    assert lid not in ctx(call("UserPromptSubmit", alpha, session_id="s-alpha"))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", r(gamma))
    assert lid in ctx(call("UserPromptSubmit", gamma, session_id="s-other"))
    assert files(gamma)[lid][0] == "taken" and lid not in files(alpha)


def test_r2f2_a_cut_move_then_the_senders_carry_leaves_one_copy(four, monkeypatch):
    alpha, beta, gamma, _ = four
    lid = lines.send_text(state(), str(gamma), "a word", by=SID)
    hb, tb = lines.box(state(), r(alpha)), lines.box(state(), r(gamma))
    (hb / lines.MOVING).mkdir()
    os.rename(hb / f"{lid}.json", hb / lines.MOVING / f"{lid}.json")
    tb.mkdir(parents=True)
    os.link(hb / lines.MOVING / f"{lid}.json", tb / f"{lid}.json")   # cut before its unlink
    assert lines._carry(state(), r(gamma), SID) == 0
    assert not (hb / lines.MOVING / f"{lid}.json").exists()
    _taken_once(alpha, gamma, lid, monkeypatch)


def test_r2f2_the_senders_carry_racing_another_s_land_leaves_one_copy(four, monkeypatch):
    alpha, beta, gamma, _ = four
    lid = lines.send_text(state(), str(gamma), "a word", by=SID)
    tb, real = lines.box(state(), r(gamma)), lines._link

    def raced(src, dest):                   # the sender's carry runs between link and unlink
        if src.parent.name != lines.MOVING or dest.parent != tb or src.suffix != ".json":
            return real(src, dest)
        os.link(src, dest)
        monkeypatch.setattr(lines, "_link", real)
        lines._carry(state(), r(gamma), SID)
        try:
            os.unlink(src)
        except FileNotFoundError:
            pass
        return True
    monkeypatch.setattr(lines, "_link", raced)
    assert lines._carry(state(), r(gamma), "s-other") == 1
    _taken_once(alpha, gamma, lid, monkeypatch)
