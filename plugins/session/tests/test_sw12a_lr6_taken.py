"""Row sw12a, wish-list n590: lr6's carry takes the pointers waiting in the answerer's box only.
One the answerer's session has taken (its hook printed it) and then opened stays the answerer's
at T's restart, as in the report that filed the row, and the module texts say so. The text
test is red at 378ccb53; the take's test pins the pin's behaviour. Every case runs in the
per-test temp HOME and state root (conftest); the names are made up."""
from claude_session import answers, lines

from test_in3_line import call, ctx, send, state  # noqa: F401
from test_lr2_answers import files
from test_lr6_live_takes import four, plain, r  # noqa: F401  (fixtures)


def test_a_taken_and_opened_pointer_stays_the_answerers(four, monkeypatch):
    alpha, beta, gamma, _ = four
    taken, waiting = send(beta, gamma, "one"), send(beta, gamma, "two")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", r(alpha))
    assert taken in ctx(call("UserPromptSubmit", alpha))       # the answerer's hook prints it
    lines.mark_opened(state(), taken, r(alpha))
    lines.mark_opened(state(), waiting, r(alpha))
    assert lines.show(state(), taken)["state"] == "opened"
    assert lines.show(state(), waiting)["state"] == "opened"
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", r(gamma))
    assert waiting in ctx(call("SessionStart", gamma))         # opened, not taken: it moves
    assert files(alpha)[taken][0] == "taken" and set(files(gamma)) == {waiting}


def test_the_texts_say_the_carry_takes_waiting_ones_only():
    for doc in (lines.__doc__, answers.__doc__, lines._carry.__doc__):
        assert "n590" in doc and "opened or not" in doc
    assert "waiting ones" in lines.__doc__ and "waiting ones" in answers.__doc__
