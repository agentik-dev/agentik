"""Row sw11b-session-lines: the wish-list rows n644 (`answers.py`) and n646 (`lines.prune`),
each red at main's head 3d842dfe. n649 (`lines.close`) is left (build 3): its fix raced a
live close."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from claude_session import answers, lines
from test_in3_line import call, checkout, ctx, send, state, two  # noqa: F401
from test_lr2_answers import map_file, three, write_map  # noqa: F401


# n644: a mapped checkout moved, with a link left at its old path, keeps its waiting answers;
# a row that answers for `/` is a fault.

def test_n644_a_moved_checkout_with_a_link_left_keeps_its_waiting_answer(three):
    alpha, beta, gamma = three
    lid = send(gamma, beta)
    back, why = lines.close(state(), str(beta.resolve()), lid, "done")
    assert why is None and lines.ID.match(back)
    moved = gamma.parent / "gamma-moved"
    gamma.rename(moved)
    gamma.symlink_to(moved)                     # the map still names gamma, now a link
    assert answers.answerer(str(gamma))[0] == str(alpha.resolve())
    assert back in ctx(call("UserPromptSubmit", alpha))
    assert lines.box(state(), str(alpha.resolve())).joinpath("aside", f"{back}.json").exists() is False


def test_n644_the_link_spelling_counts_only_where_the_map_names_it(three):
    alpha, beta, gamma = three
    link = gamma.parent / "link"
    link.symlink_to(gamma)
    assert answers.answerer(str(gamma.resolve()))[0] == str(alpha.resolve())
    assert answers.answerer(str(link)) == (None, None)     # the map names gamma, not the link
    write_map({"answer": (alpha, [link])})
    assert answers.answerer(str(link))[0] == str(alpha.resolve())
    assert answers.answerer(str(gamma.resolve()))[0] == str(alpha.resolve())


@pytest.mark.parametrize("spelt", ["/", "//", "root-link"])
def test_n644_a_row_that_answers_for_the_root_is_a_fault(three, spelt):
    alpha, beta, gamma = three
    if spelt == "root-link":
        spelt = str(gamma.parent / "root")
        Path(spelt).symlink_to("/")
    write_map({"answer": (alpha, [gamma, spelt])})
    whom, fault = answers.read()
    assert whom == {} and fault is not None and "the root" in fault, fault
    assert answers.answerer(str(gamma.resolve()))[0] is None


# n646: `prune` and a closed pointer whose `closed.at` is past a float's range.

def closed(b: Path, name: str, at, age: float | None = None) -> Path:
    (b / lines.CLOSED).mkdir(parents=True, exist_ok=True)
    p = b / lines.CLOSED / f"{name}.json"
    p.write_text(json.dumps({"id": name, "closed": {"as": "done", "note": None, "at": at}}))
    if age is not None:
        t = time.time() - age
        os.utime(p, (t, t))
    return p


def test_n646_prune_takes_a_closed_at_past_a_float_as_its_files_time(two):
    alpha, beta = two
    b = lines.box(state(), str(alpha.resolve()))
    now = time.time()
    big_new = closed(b, "a" * 12, 10 ** 400)
    big_old = closed(b, "b" * 12, 10 ** 400, age=lines.KEEP + 60)
    old = closed(b, "c" * 12, now - lines.KEEP - 60)
    new = closed(b, "d" * 12, now - 60)
    lines.prune(state(), now)
    assert (big_new.exists(), big_old.exists(), old.exists(), new.exists()) \
        == (True, False, False, True)
