"""Row sw12a, wish-list n552: `admission.subs`, the band's `sub N`, matches a resumed helper's
run to the resume line's own `session` before the spawn map, so a run `running` counts is in
its session's `sub` where its spawn left the ledger or its `to` is not the spawn's agentId.
Red at 378ccb53 (al15c review 1's F1: `P1 running 1 subs {}`). Pure: no file is read."""
from claude_session import admission, rules

from test_band import NOW, SID, at, done, iso, spawn

OTHER = "test-sess-9999-8888-7777"


def resume(t, to, sid=SID):
    r = {"ts": iso(t), "kind": "resume", "to": to}
    return {**r, "session": sid} if sid is not None else r


def seeds():
    return rules.admission({})["seeds"]


def test_a_resume_whose_spawn_left_the_ledger_counts_in_its_session():
    rows = [resume(at(12, 45), "h1")]
    assert admission.subs(rows, NOW, seeds()) == {SID: 1}


def test_a_resume_whose_to_is_no_agent_id_counts_in_its_session():
    rows = [spawn(at(12, 30), "h1"), done(at(12, 40), "h1", 10), resume(at(12, 45), "worker")]
    assert admission.subs(rows, NOW, seeds()) == {SID: 1}


def test_a_resume_is_counted_in_the_session_that_sent_it():
    rows = [spawn(at(12, 30), "h1"), done(at(12, 40), "h1", 10),
            resume(at(12, 45), "h1", sid=OTHER)]
    assert admission.subs(rows, NOW, seeds()) == {OTHER: 1}


def test_a_resume_with_no_session_falls_back_to_the_spawn_as_at_the_pin():
    rows = [spawn(at(12, 30), "h1"), done(at(12, 40), "h1", 10), resume(at(12, 45), "h1", None)]
    assert admission.subs(rows, NOW, seeds()) == {SID: 1}
    assert admission.subs([resume(at(12, 45), "h2", None)], NOW, seeds()) == {}


def test_a_spawn_and_an_ended_resume_are_as_at_the_pin():
    rows = [spawn(at(12, 30), "h1"), done(at(12, 40), "h1", 10), resume(at(12, 45), "h1"),
            done(at(12, 50), "h1", 5), spawn(at(12, 51), "h2")]
    assert admission.subs(rows, NOW, seeds()) == {SID: 1}
