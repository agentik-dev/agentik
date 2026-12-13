"""Packet r1-m4-check-seam, M4-R0: characterization of `train.log_lines` and `train.red_after`,
which no test drove directly before M5 moves `train.py` into the runner core. Each test pins
what the function does at session main; none reads the live home."""

from claude_session import land, train

GID = "20261210-000000-1"


def write(path, text):
    path.write_bytes(text.encode())
    return str(path)


# log_lines: the job log's own `land <name>: ` and `train <name>: ` lines, in order.

def test_log_lines_keeps_both_openings_in_order_stripped(tmp_path):
    log = write(tmp_path / "log", "land-step: merge: x\n"
                "  land crate: ok a1, main readied, check g\n"
                "train-step: check: runs its own (a train)\n"
                "train crate: ok s1, 2 cars, check g  \n"
                "land other: ok b2\n"
                "land crate:no space\n"
                "train crate: red check exit 2, none landed\n")
    assert train.log_lines(log, GID, "crate") == [
        "land crate: ok a1, main readied, check g",
        "train crate: ok s1, 2 cars, check g",
        "train crate: red check exit 2, none landed"]


def test_log_lines_skips_the_gates_own_lines(tmp_path):
    log = write(tmp_path / "log", "gate %s: land crate: ok a1\n"
                "land crate: ok a2\n" % GID)
    assert train.log_lines(log, GID, "crate") == ["land crate: ok a2"]


def test_log_lines_reads_the_last_64_kib_only(tmp_path):
    lead = "land crate: early\n"
    pad = "x" * (65536 - len("land crate: late\n") - 1) + "\n"
    log = write(tmp_path / "log", lead + pad + "land crate: late\n")
    assert train.log_lines(log, GID, "crate") == ["land crate: late"]
    # A line the window cuts at its start no longer opens with the name.
    cut = "land crate: cut in two\n"
    log = write(tmp_path / "log2", cut + "y" * (65536 - len(cut) + 3) + "\n")
    assert train.log_lines(log, GID, "crate") == []
    # Exactly 65536 bytes: the first line is read whole.
    whole = "land crate: whole\n"
    log = write(tmp_path / "log3", whole + "z" * (65536 - len(whole) - 1) + "\n")
    assert train.log_lines(log, GID, "crate") == ["land crate: whole"]


def test_log_lines_decodes_bad_bytes_with_replacement(tmp_path):
    path = tmp_path / "log"
    path.write_bytes(b"land crate: ok \xff\n")
    assert train.log_lines(str(path), GID, "crate") == ["land crate: ok �"]


def test_log_lines_unreadable_is_empty(tmp_path):
    assert train.log_lines(str(tmp_path / "missing"), GID, "crate") == []
    assert train.log_lines(str(tmp_path), GID, "crate") == []
    assert train.log_lines(None, GID, "crate") == []


# red_after: a red once main has moved, main standing at S.

def test_red_after_with_a_note(capsys):
    train.red_after("crate", land.Red("remove", 3, "worktree stays"), "b2", "s1", GID)
    out, err = capsys.readouterr()
    assert out == "train crate: red remove exit 3, at b2, main at s1, check %s\n" % GID
    assert err == "train-step: worktree stays\n"


def test_red_after_without_a_note_and_no_gid(capsys):
    train.red_after("crate", land.Red("branch"), "b1", "s2", None)
    out, err = capsys.readouterr()
    assert out == "train crate: red branch exit 1, at b1, main at s2, check None\n"
    assert err == ""


def test_red_after_ignores_unrun(capsys):
    train.red_after("crate", land.Red("check", 2, unrun="lint"), "b1", "s2", GID)
    out, err = capsys.readouterr()
    assert out == "train crate: red check exit 2, at b1, main at s2, check %s\n" % GID
    assert err == ""
