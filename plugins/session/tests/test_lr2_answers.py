"""Packet lr2-answers: a repo with no sitting has its lines answered by the checkout the map
names (design/42 §3 A, items 1, 3 and 4), and lr1-notice's review 2, F1 and F2.

Every case runs in the per-test temp HOME and state root (conftest) with temp checkouts under
`tmp_path`; the map is written under the temp HOME, never the live one. The names are made up:
`alpha` answers for `gamma`, a repo no sitting opens; `beta` is a sender."""

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from _timing import scaled
from claude_session import answers, cli, doctor, lines, records, resolver

from test_in3_line import (call, checkout, ctx, forge, intake, plain, said, send,  # noqa: F401
                           state)
from test_rr5c_lines import KEY, git

DAY = 86400
UUID = "0f0e0d0c-0b0a-4908-8706-050403020100"


def map_file() -> Path:
    return Path(os.environ["HOME"]) / ".claude" / "agentik" / "answers.yaml"


def write_map(rows: dict) -> Path:
    """`rows`: a row's name to (its checkout, the checkouts it answers for)."""
    out = ["# who answers for a repo no sitting opens"]
    for name, (co, fors) in rows.items():
        out += [f"{name}:", f'  checkout: "{co}"', "  for:"]
        out += [f'    - "{f}"' for f in fors]
    f = map_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("\n".join(out) + "\n")
    return f


def files(co: Path) -> dict:
    """Each pointer under a checkout's box, by its id: (folder, pointer)."""
    b = lines.box(state(), str(co.resolve()))
    got = {}
    for p in (b.rglob("*.json") if b.is_dir() else ()):
        got[p.stem] = (p.parent.name if p.parent != b else "", json.loads(p.read_text()))
    return got


@contextlib.contextmanager
def alarm(seconds: int):
    """A failure, not a hang, where a read of the map blocks."""
    def cut(*_):
        raise TimeoutError("a read blocked")
    was = signal.signal(signal.SIGALRM, cut)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, was)


@pytest.fixture
def three(tmp_path, monkeypatch):
    """alpha, the answerer this session sits in; beta, a sender; gamma, answered for."""
    alpha, beta, gamma = (checkout(tmp_path, n) for n in ("alpha", "beta", "gamma"))
    write_map({"answer": (alpha, [gamma])})
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(alpha))
    return alpha, beta, gamma


def routed(ptr: dict, alpha: Path, gamma: Path, name="gamma") -> None:
    assert ptr["to"] == str(alpha.resolve()) and ptr["for"] == str(gamma.resolve())
    assert ptr["head"].startswith(f"for {name}: ")
    assert lines.question(ptr, ptr["id"], ptr["to"]) is None


# Acceptance 1, A2: each of the four writers to a mapped repo writes into the answerer's box.

def test_a2_send_to_a_mapped_repo_goes_to_its_answerer(three):
    alpha, beta, gamma = three
    lid = send(beta, gamma)
    assert files(gamma) == {}
    folder, ptr = files(alpha)[lid]
    routed(ptr, alpha, gamma)
    assert ptr["head"] == "for gamma: fix the gate's wall"
    assert ctx(call("UserPromptSubmit", alpha)) == said(lid, "beta", ptr["head"])


def test_a2_send_text_to_a_mapped_repo_goes_to_its_answerer(three):
    alpha, beta, gamma = three
    lid = lines.send_text(state(), str(gamma), "a plain word")
    assert files(gamma) == {}
    _, ptr = files(alpha)[lid]
    routed(ptr, alpha, gamma)
    assert ptr["head"] == "for gamma: a plain word"
    assert ctx(call("UserPromptSubmit", alpha)) == said(lid, lines.NO_SENDER, ptr["head"])
    with pytest.raises(lines.Refused, match="for gamma: "):       # the opening counts
        lines.send_text(state(), str(gamma), "x" * (lines.HEAD - 5))


def test_a2_close_line_back_to_a_mapped_sender_goes_to_its_answerer(three, monkeypatch, capsys):
    alpha, beta, gamma = three
    lid = send(gamma, beta)                                # a mapped repo may send
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(beta))
    assert lid in ctx(call("UserPromptSubmit", beta))
    capsys.readouterr()
    assert cli.main(["line", "close", lid, "--as", "done"]) == 0
    back = capsys.readouterr().out.strip()
    assert lines.ID.match(back) and files(gamma) == {}
    _, ptr = files(alpha)[back]
    routed(ptr, alpha, gamma)
    assert ptr["head"] == f"for gamma: line {lid} closed as done" and ptr["closes"] == lid
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(alpha))
    assert ctx(call("UserPromptSubmit", alpha)) == said(back, "beta", ptr["head"])


def test_a2_report_of_a_set_aside_line_goes_to_the_senders_answerer(three):
    alpha, beta, gamma = three
    g, b = str(gamma.resolve()), str(beta.resolve())
    p = lines.box(state(), b) / "0123456789ab.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"id": "0123456789ab", "from": g, "to": b, "file": "/nowhere/x.md",
                             "head": "a plain head", "sent": time.time()}))
    lines.take(state(), {"session_id": "s", "cwd": b}, {"CLAUDE_PROJECT_DIR": b})
    assert (p.parent / "aside" / p.name).exists() and files(gamma) == {}
    ((rid, (_, ptr)),) = files(alpha).items()
    routed(ptr, alpha, gamma)
    assert ptr["head"] == "for gamma: line 0123456789ab to beta was set aside (its file is outside)"
    assert ptr["tool"] is True


# Acceptance 2, A2: the printed line is one line within 256 bytes at 40-byte names.

def test_a2_print_at_40_byte_names_is_one_line_within_its_share(tmp_path, monkeypatch):
    names = [c * 40 for c in "abc"]
    alpha, beta, gamma = (checkout(tmp_path, n) for n in names)
    write_map({"answer": (alpha, [gamma])})
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(alpha))
    lid = send(beta, gamma, "w" * 300)
    line = ctx(call("UserPromptSubmit", alpha))
    assert line.startswith(f"line {lid} from {names[1]} ") and f": for {names[2]}: w" in line
    assert len(line.splitlines()) == 1 and lines._enc(line) + 4 <= lines.SHARE
    tid = lines.send_text(state(), str(gamma), "t" * (lines.HEAD - 46))
    line = ctx(call("UserPromptSubmit", alpha))
    assert tid in line and len(line.splitlines()) == 1 and lines._enc(line) + 4 <= lines.SHARE


def test_a2_for_is_a_spelling_never_a_place(three):
    alpha, beta, gamma = three
    p = forge(alpha, beta, name="0123456789ab", **{"for": "/gone/repo"})
    assert "0123456789ab" in ctx(call("UserPromptSubmit", alpha))     # T may be gone
    p = forge(alpha, beta, name="0123456789ac", **{"for": "gone/repo"})
    assert ctx(call("UserPromptSubmit", alpha)) == ""
    assert (p.parent / "aside" / p.name).exists()


# Acceptance 3, A3: a mapped repo's answers go to its answerer while it has no live session.
# lr6 R2 turned A3's first test: a mapped repo's session takes its own box's lines.

def test_a3_a_mapped_repos_session_takes_its_own_lines(three, monkeypatch):
    alpha, beta, gamma = three
    forge(gamma, beta, name="0123456789ab")                # a line from before the map
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(gamma))
    assert "0123456789ab" in ctx(call("UserPromptSubmit", gamma))
    assert files(gamma)["0123456789ab"][0] == "taken"


def test_a3_a_mapped_repos_send_is_closed_and_the_line_back_is_its_answerers(three, monkeypatch,
                                                                             capsys):
    alpha, beta, gamma = three
    lid = send(gamma, beta)
    capsys.readouterr()
    back, why = lines.close(state(), str(beta.resolve()), lid, "done")
    assert why is None and back in files(alpha) and files(gamma) == {}
    assert lines.show(state(), lid)["state"] == "closed as done"


# Acceptance 4, A1: faults route nothing, and doctor names them.

def _fault(capsys, gamma, beta, *words):
    lid = send(beta, gamma)
    err = capsys.readouterr().err
    assert "answers.yaml" in err and "no line is routed" in err
    for w in words:
        assert w in err
    assert lid in files(gamma) and "for" not in files(gamma)[lid][1]
    row = doctor._check_answers(os.environ)
    assert row is not None and not row.ok and "answers.yaml" in row.detail
    for w in words:
        assert w in row.detail
    return lid


def test_a1_two_answerers_for_one_repo_is_a_fault(three, capsys):
    alpha, beta, gamma = three
    write_map({"one": (alpha, [gamma]), "two": (beta, [gamma])})
    _fault(capsys, gamma, beta, "two answerers")


def test_a1_an_answerer_answered_for_is_a_fault(three, tmp_path, capsys):
    alpha, beta, gamma = three
    delta = checkout(tmp_path, "delta")
    write_map({"one": (alpha, [gamma]), "two": (delta, [alpha])})
    _fault(capsys, gamma, beta, "answered for")


def test_a1_an_unreadable_file_is_a_fault(three, capsys):
    alpha, beta, gamma = three
    f = map_file()
    f.unlink()
    f.mkdir()                                              # a folder where the file goes
    _fault(capsys, gamma, beta, "unreadable")


def test_a1_a_broken_file_is_a_fault_and_the_take_is_todays(three, monkeypatch, capsys):
    alpha, beta, gamma = three
    map_file().write_text("answer:\n\tcheckout: x\n")
    lid = _fault(capsys, gamma, beta, "line 2")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(gamma))
    assert lid in ctx(call("UserPromptSubmit", gamma))


def test_a1_doctor_names_a_good_map_and_no_file_is_no_row(three):
    alpha, beta, gamma = three
    row = doctor._check_answers(os.environ)
    assert row.ok and row.name == "answers" and "1 checkout" in row.detail
    map_file().unlink()
    assert doctor._check_answers(os.environ) is None
    assert answers.read(os.environ) == ({}, None)


def test_a1_resolver_resolves_and_the_take_takes_with_the_file_present(three):
    alpha, beta, gamma = three
    assert map_file().is_file()
    _, profiles = resolver.load_profiles(os.environ)
    for name in profiles:
        resolver.resolve(alpha, "doctor", os.environ, profile=name, overlay={})
    assert doctor._check_profiles(os.environ, alpha).ok
    lid = send(beta, alpha)
    assert lid in ctx(call("UserPromptSubmit", alpha))


# Acceptance 6, A4 (review 2, F1): a close whose line back would pass 4096 bytes is recorded.

def test_a4_a_close_whose_line_back_is_over_the_bound_closes_and_sends_nothing(three, capsys):
    alpha, beta, gamma = three
    a, b = str(alpha.resolve()), str(beta.resolve())
    for n in range(4000, 3000, -1):
        file = f"{b}/" + "x" * (n - len(b))
        ptr = {"id": "0123456789ab", "from": b, "to": a, "file": file, "head": "x", "sent": 1.0}
        closed = len(json.dumps(dict(ptr, closed={"as": "done", "note": None,
                                                  "at": time.time()}), indent=2)) + 1
        back = len(json.dumps(dict(lines._pointer(b, a, file, "line 0123456789ab closed as done",
                                                  closes="0123456789ab", now=time.time()),
                                   by=UUID), indent=2)) + 1
        if closed <= lines._SIDE - 8 and back > lines._SIDE:
            break
    else:
        pytest.fail("no size fits")
    p = forge(alpha, beta, name="0123456789ab", file=file, head="x", sent=1.0)
    got, why = lines.close(state(), a, p.stem, "done", by=UUID)
    assert got is None and "too long to print" in why
    assert lines.show(state(), p.stem)["state"] == "closed as done"
    assert files(beta) == {}


# Acceptance 7, A5 (review 2, F2): the take moves a pointer with a why straight into `aside/`.

def test_a5_a_set_aside_pointer_never_passes_through_taken(three, monkeypatch):
    alpha, beta, gamma = three
    write_map({})
    p = forge(alpha, beta, name="cccccccccccc", file="/nowhere/x.md",
              head="line abcdefabcdef closed as done", closes="abcdefabcdef",
              sent=time.time() - 20 * DAY)
    real, seen = lines._move, []

    def move(src, folder):
        got = real(src, folder)
        seen.append(folder.name)
        if folder.name == lines.TAKEN:
            lines.prune(state(), time.time())               # the gate's prune in the gap
        return got
    monkeypatch.setattr(lines, "_move", move)
    assert ctx(call("UserPromptSubmit", alpha)) == ""
    assert lines.TAKEN not in seen
    (rid,) = files(beta)
    assert files(beta)[rid][1]["head"] == \
        "line cccccccccccc to alpha was set aside (its file is outside)"


# Review 1, F1: `for` widens the take's file check only where the map, read at the take, names
# the pointer's `to` as `for`'s answerer; with no such row the check is the pin's.

def why_of(alpha, beta, file, spelt):
    ptr = {"id": "0123456789ab", "from": str(beta.resolve()), "to": str(alpha.resolve()),
           "file": str(file), "head": "line abcdefabcdef closed as done", "sent": 1.0,
           "closes": "abcdefabcdef", "for": spelt}
    return lines.question(ptr, ptr["id"], ptr["to"])


def test_f1_a_close_back_for_the_root_naming_a_file_outside_is_set_aside(three):
    alpha, beta, gamma = three
    p = forge(alpha, beta, name="0123456789ab", file="/etc/hosts",
              head="line abcdefabcdef closed as done", closes="abcdefabcdef", **{"for": "/"})
    assert ctx(call("UserPromptSubmit", alpha)) == ""
    assert (p.parent / "aside" / p.name).exists()
    ((_, (_, rep)),) = files(beta).items()
    assert rep["head"] == "line 0123456789ab to alpha was set aside (its file is outside)"


def test_f1_no_spelling_of_for_widens_the_check(three, tmp_path):
    alpha, beta, gamma = three
    g, up = str(gamma.resolve()), str(gamma.resolve().parent)
    link, root = Path(up) / "link", Path(up) / "root"
    link.symlink_to(g)
    root.symlink_to("/")
    for spelt, file in (("/", "/etc/hosts"), ("//", "/etc/hosts"), ("/etc", "/etc/hosts"),
                        (str(root), f"{root}/etc/hosts"), (up, f"{up}/x.md"),
                        (str(link), f"{link}/x.md"), (str(link), f"{g}/x.md"),
                        ("/" + g, f"{g}/x.md"), (g, "/etc/hosts"), (g, g + "x/y.md")):
        assert why_of(alpha, beta, file, spelt) == lines.OUTSIDE, (spelt, file)
    for spelt, file in ((g + "/..", f"{up}/x.md"), ("/..", "/etc/hosts"), (g + "/", f"{g}/x.md"),
                        (f"{g}/../gamma", f"{g}/x.md"), (g, f"{g}/../x.md")):
        assert why_of(alpha, beta, file, spelt) == lines.NO_POINTER, (spelt, file)
    assert why_of(alpha, beta, f"{g}/x.md", g) is None


def test_f1_the_map_is_read_at_the_take_and_must_name_the_taker(three, tmp_path):
    alpha, beta, gamma = three
    g, delta = str(gamma.resolve()), checkout(tmp_path, "delta")
    write_map({"answer": (delta, [gamma])})                # another answers for gamma
    assert why_of(alpha, beta, f"{g}/x.md", g) == lines.OUTSIDE
    write_map({"answer": (alpha, [delta])})                # alpha answers, not for gamma
    assert why_of(alpha, beta, f"{g}/x.md", g) == lines.OUTSIDE
    map_file().write_text("answer:\n\tcheckout: x\n")      # a fault names no answerer: it waits
    assert why_of(alpha, beta, f"{g}/x.md", g) == lines.WAIT     # (lr3 A5)
    map_file().unlink()
    assert why_of(alpha, beta, f"{g}/x.md", g) == lines.OUTSIDE


def test_f1_a_request_s_for_never_widens_its_check(three):
    alpha, beta, gamma = three
    g = str(gamma.resolve())
    ptr = {"id": "0123456789ab", "from": str(beta.resolve()), "to": str(alpha.resolve()),
           "file": f"{g}/x.md", "head": "h", "sent": 1.0, "for": g}
    assert lines.question(ptr, ptr["id"], ptr["to"]) == lines.OUTSIDE


def test_f1_a_mapped_checkout_that_is_gone_still_prints(three, capsys):
    alpha, beta, gamma = three
    lid = send(gamma, beta)
    back, why = lines.close(state(), str(beta.resolve()), lid, "done")
    assert why is None
    shutil.rmtree(gamma)
    assert back in ctx(call("UserPromptSubmit", alpha))


# Review 1, F2: a mapped repo whose records live outside its clone sends from them, and the line
# back of the close reaches its answerer.

@pytest.fixture
def outs(tmp_path, monkeypatch):
    """alpha answers for gamma, whose records live in a holder; beta is an addressee."""
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    root = Path(os.path.realpath(tmp_path))
    alpha, beta, gamma = (root / "code" / n for n in ("alpha", "beta", "gamma"))
    for r in (alpha, beta, gamma, root / "hold"):
        r.mkdir(parents=True)
        git(r, "init", "-q", "-b", "main")
    rec = root / "hold" / "repos" / "gamma"
    rec.mkdir(parents=True)
    git(gamma, "config", KEY, str(rec))
    records.reset()
    write_map({"answer": (alpha, [gamma])})
    yield alpha, beta, gamma, rec
    records.reset()


def test_f2_a_mapped_sender_s_records_file_is_closed_back_to_its_answerer(outs, monkeypatch):
    alpha, beta, gamma, rec = outs
    f = intake(rec)
    lid = lines.send(state(), str(beta), str(f), str(gamma))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(beta))
    assert lid in ctx(call("UserPromptSubmit", beta))
    back, why = lines.close(state(), str(beta), lid, "done")
    assert why is None and files(gamma) == {}
    _, ptr = files(alpha)[back]
    routed(ptr, alpha, gamma)
    assert ptr["file"] == str(f)
    records.reset()                                        # the take asks for itself
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(alpha))
    assert ctx(call("UserPromptSubmit", alpha)) == said(back, "beta", ptr["head"])
    assert files(alpha)[back][0] == "taken"


def test_f2_only_the_mapped_sender_s_records_folder_is_held(outs):
    alpha, beta, gamma, rec = outs
    f, elsewhere = intake(rec), rec.parent / "other" / "x.md"
    assert why_of(alpha, beta, f, str(gamma)) is None
    assert why_of(alpha, beta, elsewhere, str(gamma)) == lines.OUTSIDE
    write_map({})
    assert why_of(alpha, beta, f, str(gamma)) == lines.OUTSIDE


# Review 1, F3: the map is opened only as a regular file, never blocking.

def test_f3_a_fifo_at_the_maps_path_is_a_fault_at_once(three):
    f = map_file()
    f.unlink()
    os.mkfifo(f)
    lib = str(Path(lines.__file__).resolve().parents[1])
    code = (f"import sys; sys.path.insert(0, {lib!r}); from claude_session import answers, doctor; "
            "import os; print(answers.read(os.environ)); print(doctor._check_answers(os.environ))")
    r = subprocess.run([sys.executable, "-c", code], text=True, capture_output=True,
                       timeout=scaled(8),
                       env={k: os.environ[k] for k in ("HOME", "PATH")})
    assert r.returncode == 0, r.stderr
    got, row = r.stdout.splitlines()
    assert got.startswith("({}, ") and "no regular file" in got
    assert "ok=False" in row and "no regular file" in row


def test_f3_a_fifo_routes_nothing_and_doctor_names_it(three, capsys):
    alpha, beta, gamma = three
    f = map_file()
    f.unlink()
    os.mkfifo(f)
    fd = os.open(f, os.O_RDWR)                             # a writer: no open of it blocks here
    try:
        os.write(fd, b"answer:\n")
        with alarm(8):
            _fault(capsys, gamma, beta, "no regular file")
    finally:
        os.close(fd)


def test_f3_a_link_at_the_maps_path_is_a_fault(three, tmp_path, capsys):
    alpha, beta, gamma = three
    f, good = map_file(), tmp_path / "good.yaml"
    f.rename(good)
    f.symlink_to(good)                                     # a link to a good map
    _fault(capsys, gamma, beta, "no regular file")
    f.unlink()
    f.symlink_to(tmp_path / "none.yaml")                   # and a dangling one
    _fault(capsys, gamma, beta, "no regular file")


def test_f3_a_device_at_the_maps_path_is_a_fault(three, monkeypatch):
    monkeypatch.setattr(answers, "path", lambda env=None: Path("/dev/null"))
    assert answers.read(os.environ) == ({}, "/dev/null: unreadable: no regular file")
    assert not doctor._check_answers(os.environ).ok


def test_f3_a_fifo_under_the_config_folder_is_a_fault_never_passed_over(three, tmp_path,
                                                                         monkeypatch, capsys):
    alpha, beta, gamma = three
    f = tmp_path / "ccd" / "agentik" / "answers.yaml"
    f.parent.mkdir(parents=True)
    os.mkfifo(f)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "ccd"))
    with alarm(8):
        _fault(capsys, gamma, beta, "no regular file", "ccd")
