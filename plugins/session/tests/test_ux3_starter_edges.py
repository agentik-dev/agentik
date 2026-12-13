"""Packet ux3-starter-edges: `run`'s starter lines and a named profile's run say what is true.

R1: the user-file line `run` prints under starter is in block form, and following it (merged
under an existing `defaults:` block, or alone) loads `frontier` and leaves `setup --yes` able
to write. R2: `run` under a named profile other than starter, with no `history/sittings/`,
adds no `run.prompt` and says why on one line, exit 0. R3: a helper's `run` is never starter.
"""
import os
import shlex

import pytest

from claude_session import chain, cli, resolver
from test_ux3_run_starter import _run, _user, box, home  # noqa: F401  (fixtures)

SID = "ux3e-sess-0000-1111"


# ---- R1: the user-file line in block form -------------------------------------------------

def _block(err, user):
    """The lines R1 prints after the user-file line, dedented: what the user writes."""
    lines = err.splitlines()
    at = next(i for i, ln in enumerate(lines) if str(user) in ln)
    body = []
    for ln in lines[at + 1:]:
        if not ln.startswith("    "):
            break
        body.append(ln[4:])
    return body


def _merged(text, block):
    """The block merged by hand as R1's words say: under an existing `defaults:` line, its
    inner lines go under that line; with none, the block as printed."""
    lines = text.splitlines()
    if "defaults: {}" in lines:                   # fix round N1: the block in its place
        at = lines.index("defaults: {}")
        return "\n".join(lines[:at] + block + lines[at + 1:]) + "\n"
    if "defaults:" not in lines:
        return "\n".join(lines + block) + "\n"
    at = lines.index("defaults:")
    nxt = lines[at + 1] if at + 1 < len(lines) else ""
    pad = nxt[:len(nxt) - len(nxt.lstrip())] or "  "  # N1: at the block's own indent
    return "\n".join(lines[:at + 1] + [pad + block[1].strip()] + lines[at + 1:]) + "\n"


@pytest.mark.parametrize("before", ["", "defaults:\n  burst: {line: 0.5}\n", "defaults: {}\n",
                                    "defaults:\n    burst: {line: 0.5}\n"])
def test_r1_the_printed_lines_load_frontier_and_setup_still_writes(box, monkeypatch, before):
    rc, out, err = _run(box, box["fresh"], "run")
    assert rc == 2, err
    user = _user(box["home"])
    block = _block(err, user)
    assert block == ["defaults:", "  profile: frontier"], err
    assert "under" in err and "defaults:" in err.splitlines()[-3], err
    assert "indent" in err and "defaults: {}" in err, err          # fix round N1
    user.parent.mkdir(parents=True, exist_ok=True)
    user.write_text(_merged(before, block))
    for k, v in box["env"].items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(chain, "on_tty", lambda: False)
    assert resolver.user_profile(dict(os.environ)) == "frontier", user.read_text()
    assert cli.main(["setup", "--yes"]) == 0
    assert resolver.user_profile(dict(os.environ)) == "frontier", user.read_text()
    if "burst" in before:
        assert "burst: {line: 0.5}" in user.read_text()


def _follow(text, err, user):
    """The printed words followed as told (fix round F1): where they say to change the
    `profile:` line under `defaults:`, that line is changed in place."""
    block = _block(err, user)
    lines = text.splitlines()
    at = lines.index("defaults:")
    for i in range(at + 1, len(lines)):
        if lines[i].lstrip().startswith("profile:"):
            pad = lines[i][:len(lines[i]) - len(lines[i].lstrip())]
            lines[i] = pad + block[-1].strip()
            return "\n".join(lines) + "\n"
    raise AssertionError(f"no profile line to change: {err}")


def _setup_keeps(box, monkeypatch, user):
    for k, v in box["env"].items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(chain, "on_tty", lambda: False)
    assert resolver.user_profile(dict(os.environ)) == "frontier", user.read_text()
    assert cli.main(["setup", "--yes"]) == 0
    assert resolver.user_profile(dict(os.environ)) == "frontier", user.read_text()


def test_f1_a_user_file_naming_starter_is_told_to_change_that_line(box, monkeypatch):
    user = _user(box["home"])
    user.parent.mkdir(parents=True, exist_ok=True)
    before = "defaults:\n  profile: starter\n  admission: {window: 5h}\n"
    user.write_text(before)
    rc, out, err = _run(box, box["fresh"], "run")
    assert rc == 2, err
    assert _block(err, user) == ["profile: frontier"], err
    assert "change" in err.splitlines()[-2], err
    user.write_text(_follow(before, err, user))
    _setup_keeps(box, monkeypatch, user)
    assert "admission: {window: 5h}" in user.read_text()


# ---- R2: a named profile with no history/sittings/ sends no run.prompt -------------------

def _prompt(box):
    return resolver.resolve(box["crate"], SID, box["env"], profile="balanced", overlay={},
                            chain=True).sections["session"]["run"]["prompt"]


def _words(out):
    return shlex.split(out.strip().splitlines()[-1])


def _frontier_user(box):
    user = _user(box["home"])
    user.parent.mkdir(parents=True, exist_ok=True)
    user.write_text("defaults:\n  profile: frontier\n")


def _said_no_prompt(err):
    said = [ln for ln in err.splitlines() if "run.prompt" in ln]
    assert len(said) == 1 and "history/sittings/" in said[0], err
    assert said[0].startswith("akt: no agentik setup here ("), err    # fix round N4
    assert "starter" not in err, err


@pytest.mark.parametrize("case", ["fresh-profile", "loose-user"])
def test_r2_a_named_profile_without_sittings_sends_no_run_prompt(box, case):
    if case == "loose-user":
        _frontier_user(box)
        rc, out, err = _run(box, box["loose"], "run", "-n")
    else:
        rc, out, err = _run(box, box["fresh"], "run", "-n", "--profile", "balanced")
    assert rc == 0, err
    assert _prompt(box) not in _words(out), out
    _said_no_prompt(err)


@pytest.mark.parametrize("where", ["fresh", "loose"])
def test_r2_a_prompt_given_is_sent_as_before(box, where):
    rc, out, err = _run(box, box[where], "run", "-n", "--profile", "balanced", "--", "do X")
    assert rc == 0, err
    assert _words(out)[-1] == "do X" and "run.prompt" not in err, (out, err)


def test_r2_a_set_up_folder_still_sends_run_prompt(box):
    rc, out, err = _run(box, box["crate"], "run", "-n", "--profile", "balanced")
    assert rc == 0, err
    assert _words(out)[-1] == _prompt(box) and "run.prompt" not in err, (out, err)


def test_r2_the_chain_starts_with_no_prompt_and_exit_0(box, monkeypatch, capsys):
    seen, said = [], []

    class Held:
        def __init__(self, *a, **kw):
            seen.append(list(a[1]))
            said.extend(kw.get("warnings") or [])

        def run(self):
            return 0
    for k, v in box["env"].items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("CLAUDE_SESSION_PROFILE", raising=False)
    monkeypatch.chdir(box["fresh"])
    monkeypatch.setattr(chain, "on_tty", lambda: True)
    monkeypatch.setattr(chain, "Chain", Held)
    assert cli.main(["run", "--profile", "balanced"]) == 0
    assert len(seen) == 1 and _prompt(box) not in seen[0], seen
    _said_no_prompt("\n".join(said))          # fix round F2: said at the chain's start
    assert "run.prompt" not in capsys.readouterr().err


def test_f2_a_refusal_after_the_no_prompt_case_is_one_line(box):
    rc, out, err = _run(box, box["fresh"], "run", "--profile", "balanced")
    assert rc == 2 and out == "", (out, err)
    assert len(err.splitlines()) == 1 and "not a terminal" in err, err


# ---- R3: a helper's run is never starter --------------------------------------------------

@pytest.mark.parametrize("where", ["fresh", "loose"])
def test_r3_a_helper_s_run_is_not_starter(box, where):
    rc, out, err = _run(box, box[where], "run", "-n", CLAUDE_SESSION_HELPER="1")
    assert rc == 0, err
    assert "starter" not in err and "agentik session setup" not in err, err
    rc, out, err = _run(box, box[where], "run", "-n", "--", "do X", CLAUDE_SESSION_HELPER="1")
    assert rc == 0 and "starter" not in err, err


def test_n4_a_loose_folder_with_sittings_is_no_agentik_setup(box):
    (box["loose"] / "history" / "sittings").mkdir(parents=True)
    rc, out, err = _run(box, box["loose"], "run", "-n", "--profile", "balanced")
    assert rc == 0, err
    _said_no_prompt(err)
    assert "in a git repo" in err, err
