"""Fault injection for line close in temporary checkouts and state."""
import errno
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from _timing import scaled
from claude_session import line_inbox, lines, stranded
from test_in3_line import intake, send, state, two  # noqa: F401
from test_lr2_answers import three  # noqa: F401
from test_lr3_standing import marks, plain, shown, verb  # noqa: F401


def take(checkout, sid="reader", start=False):
    return lines.take(state(), {"cwd": checkout, "session_id": sid},
                      {"CODEX_THREAD_ID": sid}, start=start)


def replies(sender, lid):
    return [r["id"] for r in lines.listing(state(), sender)["to"] if r.get("closes") == lid]


def scan(receiver, lid):
    result, fault = stranded.sweep(state(), receiver, now=time.time() + lines.KEEP + 10, older=0)
    assert not fault and not result["unread"]
    return [r["state"] for r in result["rows"] if r["id"] == lid]


@pytest.mark.parametrize("position", lines.OPEN)
@pytest.mark.parametrize("opened", [False, True])
@pytest.mark.parametrize("failure", ["claim", "mkdir", "write", "publish", "reply", "cleanup"])
def test_publication(two, plain, monkeypatch, capsys, position, opened, failure):
    a, b = two
    receiver, sender = str(a.resolve()), str(b.resolve())
    root, lid = state(), send(b, a)
    monkeypatch.chdir(a)
    monkeypatch.setenv("CODEX_THREAD_ID", "reader")
    for n in range(lines.OPEN.index(position)):
        assert lid in take(receiver, start=bool(n))
    if opened:
        assert shown(capsys, lid)["state"] == "opened"
    box, outbox = lines.box(root, receiver), lines.box(root, sender)
    src = box / position / (lid + ".json")
    original = src.read_bytes()
    closed = box / lines.CLOSED
    note = "private fixture"
    fired = []

    def close():
        return verb(capsys, "close", lid, "--as", "done", "--note", note)

    def deny():
        fired.append(True)
        raise PermissionError(errno.EACCES, note)

    rename, mkdir, create, link, unlink = os.rename, lines._mkdir, os.open, os.link, os.unlink

    def move(p, dest):
        if failure == "claim" and Path(dest).parent == box / lines.CLOSING:
            deny()
        return rename(p, dest)

    def make(p):
        if failure == "mkdir" and p == closed:
            deny()
        return mkdir(p)

    def write(p, flags, *args, **kwargs):
        if failure == "write" and Path(p).parent == closed and flags & os.O_CREAT:
            deny()
        return create(p, flags, *args, **kwargs)

    def publish(p, dest):
        if {"reply": outbox, "publish": closed}.get(failure) == Path(dest).parent:
            deny()
        return link(p, dest)

    def cleanup(p, *args, **kwargs):
        if failure == "cleanup" and Path(p).parent == outbox and Path(p).suffix == ".tmp":
            deny()
        return unlink(p, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "rename", move)
        patch.setattr(lines, "_mkdir", make)
        patch.setattr(os, "open", write)
        patch.setattr(os, "link", publish)
        patch.setattr(os, "unlink", cleanup)
        rc, out, error = close()
    assert fired and rc == 2 and lid in error and note not in error + out
    assert len(marks(a)) == int(opened)
    assert "not addressed" not in error
    published = failure in ("reply", "cleanup")
    expected = "closed as done" if published else "opened" if opened else (
        "taken" if position else "waiting")
    for checkout, part in [(sender, "sent"), (receiver, "to")]:
        assert [r["state"] for r in lines.listing(root, checkout)[part]
                if r["id"] == lid] == [expected]
    assert lines.show(root, lid)["state"] == expected
    inbox = line_inbox.snapshot(root, receiver, "reader")
    if published:
        assert lid not in inbox and not scan(receiver, lid)
        assert "closed as done" in error and "closes" in error
        if failure == "cleanup":
            back, = replies(sender, lid)
            assert back in error and "published" in error
        else:
            assert "unconfirmed" in error and not replies(sender, lid)
    else:
        assert src.read_bytes() == original and not replies(sender, lid)
        assert inbox[lid][0] == expected and scan(receiver, lid) == [expected]
        rc, out, _ = close()
        assert rc == 0 and replies(sender, lid) == [out.strip()]
    record = lines.show(root, lid)["pointer"]["closed"]
    sent = replies(sender, lid)
    assert record["note"] == note and close()[0] == 2
    assert lines.show(root, lid)["pointer"]["closed"] == record and replies(sender, lid) == sent


@pytest.mark.parametrize("restore", ["conflict", "hook", "interrupted", "denied"])
def test_rollback(two, plain, monkeypatch, restore):
    a, b = two
    receiver, sender = str(a.resolve()), str(b.resolve())
    root, lid = state(), send(b, a)
    box = lines.box(root, receiver)
    src = box / (lid + ".json")
    original = src.read_bytes()
    claim = box / lines.CLOSING / src.name
    link = os.link
    fired = []

    def attempt(reason):
        with pytest.raises(lines.Refused, match=reason):
            lines.close(root, receiver, lid, "declined")

    def cut(p, dest):
        if Path(dest).parent == box / lines.CLOSED:
            fired.append("publish")
            if restore == "conflict":
                src.write_bytes(b"other")
            raise OSError
        if p == claim:
            fired.append("rollback")
            if restore == "denied":
                raise OSError
            link(p, dest)
            if restore == "interrupted":
                raise KeyboardInterrupt
            assert lid in take(receiver)
            attempt("in progress")
            return
        return link(p, dest)

    with monkeypatch.context() as patch:
        patch.setattr(os, "link", cut)
        with pytest.raises(KeyboardInterrupt if restore == "interrupted" else lines.Refused):
            lines.close(root, receiver, lid, "done")
    assert fired == ["publish", "rollback"] and not replies(sender, lid)
    if restore == "hook":
        assert not claim.exists() and not src.exists()
        assert lines.close(root, receiver, lid, "done")[0] == replies(sender, lid)[0]
    else:
        assert claim.read_bytes() == original
        if restore == "conflict":
            assert src.read_bytes() == b"other"
        elif restore == "interrupted":
            assert os.path.samefile(src, claim)
            assert lid in take(receiver)
        else:
            assert scan(receiver, lid) == ["taken"]
        attempt("unresolved")
        assert not replies(sender, lid)


@pytest.mark.parametrize("opened", [False, True])
def test_retention_after_cleanup_failure(two, plain, monkeypatch, opened):
    a, b = two
    receiver, sender = str(a.resolve()), str(b.resolve())
    root, lid = state(), send(b, a)
    if opened:
        lines.mark_opened(root, lid, receiver)
    box = lines.box(root, receiver)
    claim = box / lines.CLOSING / (lid + ".json")
    unlink, now = os.unlink, time.time()

    def fail(p, *args, **kwargs):
        if p == claim:
            raise OSError
        return unlink(p, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "unlink", fail)
        with pytest.raises(lines.Refused, match="closed as done"):
            lines.close(root, receiver, lid, "done", now=now)
    assert claim.exists()
    sent = replies(sender, lid)
    assert len(sent) == 1
    for age in (lines.KEEP, lines.KEEP + 2):
        lines.prune(root, now + age)
        assert not scan(receiver, lid)
        assert lines.show(root, lid)["state"] == "closed as done"
        assert len(marks(a)) == int(opened)
        with pytest.raises(lines.Refused, match="already closed"):
            lines.close(root, receiver, lid, "waits")
        assert replies(sender, lid) == sent


@pytest.mark.parametrize("writer", [False, True])
def test_cut_transfer(three, plain, monkeypatch, writer):
    a, b, c = three
    home, sender, target = (str(p.resolve()) for p in three)
    root = state()
    if writer:
        sender = target
        lid = lines.send(root, target, str(intake(c, "test")), target, by="writer")
    else:
        lid = send(b, c)
    hb, tb = lines.box(root, home), lines.box(root, target)
    moving = hb / lines.MOVING / (lid + ".json")
    unlink, fired = os.unlink, []

    def cut(p, *args, **kwargs):
        if p == moving:
            assert os.path.samefile(p, tb / p.name)
            fired.append(True)
            with pytest.raises(lines.Refused, match="in progress"):
                lines.close(root, target, lid, "waits")
            raise OSError
        return unlink(p, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "unlink", cut)
        assert lid in take(target)
    assert fired and moving.exists()
    back, why = lines.close(root, target, lid, "done")
    assert back and not why
    record = tb / lines.CLOSED / moving.name
    first = record.read_bytes()
    take(target, "writer" if writer else "reader")
    for place in (home, target):
        with pytest.raises(lines.Refused):
            lines.close(root, place, lid, "declined")
        assert lid not in line_inbox.snapshot(root, place, "reader") and not scan(place, lid)
    assert lines.show(root, lid)["state"] == "closed as done"
    assert first == record.read_bytes() and not (hb / lines.CLOSED / moving.name).exists()
    assert replies(sender, lid) == [back]



@pytest.mark.parametrize("phase", ["before", "after", "replace"])
def test_uncertain_publication(two, plain, monkeypatch, phase):
    a, b = two
    receiver, sender = str(a.resolve()), str(b.resolve())
    root, lid = state(), send(b, a)
    box = lines.box(root, receiver)
    src = box / (lid + ".json")
    claim = box / lines.CLOSING / src.name
    record = box / lines.CLOSED / src.name
    link, fired = os.link, []
    original = src.read_bytes()

    def uncertain(p, dest):
        if dest != record:
            return link(p, dest)
        fired.append(True)
        if phase == "after":
            link(p, dest)                   # acknowledgement lost after commit
            raise OSError
        if phase == "before":
            # A different record wins publication. It must never be replaced.
            ptr = lines._load(claim)
            ptr["closed"] = {"as": "waits", "at": time.time()}
            record.write_bytes(lines._pack(ptr, "test"))
            return link(p, dest)
        claim.rename(box / "saved")
        claim.write_bytes(b"something else")
        raise OSError

    with monkeypatch.context() as patch:
        patch.setattr(os, "link", uncertain)
        with pytest.raises(lines.Refused):
            lines.close(root, receiver, lid, "done")
    assert fired and not src.exists()
    if phase == "replace":
        assert (box / "saved").read_bytes() == original
        assert claim.read_bytes() == b"something else"
    else:
        expected = "done" if phase == "after" else "waits"
        assert lines.show(root, lid)["state"] == "closed as " + expected
    sent = replies(sender, lid)
    assert len(sent) <= int(phase == "after")
    with pytest.raises(lines.Refused):
        lines.close(root, receiver, lid, "declined")
    assert replies(sender, lid) == sent


def test_access_denied_and_wrong_checkout(two, plain, monkeypatch):
    a, b = two
    receiver, sender = str(a.resolve()), str(b.resolve())
    root, lid = state(), send(b, a)
    src = lines.box(root, receiver) / (lid + ".json")
    original = src.read_bytes()
    with pytest.raises(lines.Refused, match="not addressed"):
        lines.close(root, sender, lid, "done")
    create = os.open

    def denied(p, *args, **kwargs):
        if p == src:
            raise PermissionError
        return create(p, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "open", denied)
        with pytest.raises(lines.Refused, match="permissions"):
            lines.close(root, receiver, lid, "done")
    assert original == src.read_bytes() and not replies(sender, lid)
    assert lines.close(root, receiver, lid, "done")[0] == replies(sender, lid)[0]


def test_claim_changes_from_active_to_unresolved(two, plain, monkeypatch):
    a, b = two
    root, lid = state(), send(b, a)
    receiver = str(a.resolve())
    box = lines.box(root, receiver)
    claim = box / lines.CLOSING / (lid + ".json")
    mkdir = lines._mkdir

    def interrupt(p):
        if p == box / lines.CLOSED:
            os.utime(claim, (1, 1))
            with pytest.raises(lines.Refused, match="in progress"):
                lines.close(root, receiver, lid, "declined")
            raise KeyboardInterrupt
        mkdir(p)

    monkeypatch.setattr(lines, "_mkdir", interrupt)
    with pytest.raises(KeyboardInterrupt):
        lines.close(root, receiver, lid, "done")
    with pytest.raises(lines.Refused, match="unresolved"):
        lines.close(root, receiver, lid, "declined")
    assert scan(receiver, lid) == ["taken"] and claim.exists()
    assert not replies(str(b.resolve()), lid)


def test_parallel_stale_open(two, plain, monkeypatch):
    """The second closer already has the file open when a hook and a close win."""
    from threading import Event

    a, b = two
    receiver, sender = str(a.resolve()), str(b.resolve())
    root, lid = state(), send(b, a)
    opened, resume = Event(), Event()
    flock = lines.fcntl.flock

    def pause(fd, op):
        if not opened.is_set():
            opened.set()
            assert resume.wait(scaled(scaled(5)))
        return flock(fd, op)

    monkeypatch.setattr(lines.fcntl, "flock", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        stale = pool.submit(lines.close, root, receiver, lid, "declined")
        try:
            assert opened.wait(scaled(scaled(5)))
            assert lid in take(receiver)
            reply, why = lines.close(root, receiver, lid, "done")
            assert reply and not why
        finally:
            resume.set()
        with pytest.raises(lines.Refused, match="already closed"):
            stale.result(timeout=scaled(scaled(5)))
    assert replies(sender, lid) == [reply]
    assert lines.show(root, lid)["state"] == "closed as done"


def test_read_error_under_lock(two, plain, monkeypatch):
    a, b = two
    lid = send(b, a)
    receiver = str(a.resolve())
    src = lines.box(state(), receiver) / (lid + ".json")
    original, read = src.read_bytes(), Path.read_text

    def fail(path, *args, **kwargs):
        if path == src:
            raise PermissionError
        return read(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_text", fail)
        with pytest.raises(lines.Refused, match="permissions"):
            lines.close(state(), receiver, lid, "done")
    assert src.read_bytes() == original
    assert lines.close(state(), receiver, lid, "done")[0]


@pytest.mark.parametrize("replay", [True, False])
def test_reply_link_collision(two, plain, monkeypatch, replay):
    a, b = two
    receiver, sender = (str(p.resolve()) for p in two)
    root, lid = state(), send(b, a)
    link, first = os.link, []

    def collide(src, dest):
        if dest.parent == lines.box(root, sender) and not first:
            first.append(dest)
            if replay:
                link(src, dest)
            else:
                dest.write_bytes(b"other")
        return link(src, dest)

    monkeypatch.setattr(os, "link", collide)
    reply, _ = lines.close(root, receiver, lid, "done")
    assert replies(sender, lid) == [reply]
    assert not list(first[0].parent.glob(".new.*.tmp"))
    assert (first[0].stem == reply) is replay
    if not replay:
        assert first[0].read_bytes() == b"other"


@pytest.mark.parametrize("stage", ["taken", "linked", "unlink"])
def test_interrupted_transfer_receipt(three, plain, monkeypatch, stage):
    a, b, c = three
    home, sender, target = (str(p.resolve()) for p in three)
    root, lid = state(), send(b, c)
    hb, tb = lines.box(root, home), lines.box(root, target)
    moving = hb / lines.MOVING / (lid + ".json")
    assert lines.mark_opened(root, lid, home) is None
    link, unlink, fired = os.link, os.unlink, []

    def cut_link(src, dest):
        link(src, dest)
        if src == moving and dest.parent == tb and stage != "unlink":
            fired.append(True)
            if stage == "linked":
                raise KeyboardInterrupt
            assert lid in take(target, "other")
            raise OSError(errno.EIO, "uncertain")

    def cut_unlink(p, *args, **kwargs):
        if p == moving and stage == "unlink":
            fired.append(True)
            raise KeyboardInterrupt
        return unlink(p, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "link", cut_link)
        patch.setattr(os, "unlink", cut_unlink)
        if stage == "taken":
            lines._carry(root, target, "reader")
        else:
            with pytest.raises(KeyboardInterrupt):
                take(target)
    assert fired and not (hb / moving.name).exists()
    reply, _ = lines.close(root, target, lid, "done")
    assert replies(sender, lid) == [reply]
    assert marks(c) and not marks(a)
    assert not take(target) and not moving.exists()
    assert lines.show(root, lid)["state"] == "closed as done"


def test_retained_transfer_notice(three, plain, monkeypatch):
    from test_lr3_standing import routed_back
    a, b, c = three
    home, _, target = (str(p.resolve()) for p in three)
    root, lid = state(), routed_back(c, b)
    moving = lines.box(root, home) / lines.MOVING / (lid + ".json")
    unlink = os.unlink

    def cut(p, *args, **kwargs):
        if p == moving:
            raise PermissionError
        return unlink(p, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "unlink", cut)
        assert lid in take(target)
    assert moving.exists()
    now = time.time() + lines.KEEP + 2
    lines.prune(root, now)
    assert lines.show(root, lid)["state"] == "printed"
    assert not take(target) and not moving.exists()
    lines.prune(root, now)
    assert lines.show(root, lid) is None


def test_unresolved_notice_is_inspectable(two, plain, monkeypatch, capsys):
    a, b = two
    receiver, sender = (str(p.resolve()) for p in two)
    root, req = state(), send(b, a)
    lid, _ = lines.close(root, receiver, req, "done")
    dest = lines.box(root, sender)
    link = os.link

    def fail(src, dst):
        if dst.parent in (dest / lines.CLOSED, dest):
            raise PermissionError
        return link(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(os, "link", fail)
        with pytest.raises(lines.Refused, match="list --closed"):
            lines.close(root, sender, lid, "done")
    monkeypatch.chdir(b)
    monkeypatch.setenv("CODEX_THREAD_ID", "reader")
    claim = dest / lines.CLOSING / (lid + ".json")
    original = claim.read_bytes()
    rc, out, _ = verb(capsys, "list", "--closed")
    assert rc == 0 and f"{lid}  closure unconfirmed" in out
    assert not scan(sender, lid) and lid not in line_inbox.snapshot(root, sender, "reader")
    assert not take(sender)
    assert original == claim.read_bytes() and not marks(b)
    with pytest.raises(lines.Refused, match="unresolved"):
        lines.close(root, sender, lid, "done")


@pytest.mark.parametrize("phase", ["early", "unlink", "late"])
@pytest.mark.parametrize("finish", ["taken", "closed"])
def test_receipt(three, plain, monkeypatch, phase, finish):
    _, sender, target = three
    home, origin, dest = [str(p.resolve()) for p in three]
    root, lid = state(), send(sender, target)
    hb, tb = lines.box(root, home), lines.box(root, dest)
    moving = hb / lines.MOVING / (lid + ".json")
    marker = hb / (lid + ".opened")
    create, unlink = os.open, os.unlink
    ready, resume = threading.Event(), threading.Event()
    delivered, cuts = [], []

    def pause(path, *args, **kwargs):
        if path == marker and not ready.is_set():
            ready.set()
            assert resume.wait(10)
        return create(path, *args, **kwargs)

    def retire(path, *args, **kwargs):
        if path == moving and phase == "unlink":
            cuts.append(path)
            resume.set()
            assert writer.result(5) is None
        return unlink(path, *args, **kwargs)

    if phase == "early":
        assert lines.mark_opened(root, lid, home) is None
    else:
        with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as pool:
            patch.setattr(os, "open", pause)
            patch.setattr(os, "unlink", retire)
            writer = pool.submit(lines.mark_opened, root, lid, home)
            try:
                assert ready.wait(5)
                delivered.append(take(dest, "first"))
            finally:
                resume.set()
            assert writer.result(5) is None
        assert delivered == [None] and not cuts
    # A nonblocking transfer can defer while the receipt writer holds the pointer.
    delivered.append(take(dest, "next"))
    assert sum(lid in (msg or "") for msg in delivered) == 1
    if finish == "closed":
        reply, why = lines.close(root, dest, lid, "done")
        assert why is None and replies(origin, lid) == [reply]
    else:
        assert lines.show(root, lid)["state"] == "opened"
    assert (tb / marker.name).is_file()
    assert not marker.exists() and not moving.exists()


@pytest.mark.parametrize("replay", [False, True])
@pytest.mark.parametrize("prior", ["waiting", "taken", "repeated", "denied"])
def test_reply(two, plain, monkeypatch, prior, replay):
    receiver, sender = two
    here, there = [str(p.resolve()) for p in two]
    root, lid = state(), send(sender, receiver)
    box, link = lines.box(root, there), os.link
    published, observed = [], []

    def publish(src, dst, *args, **kwargs):
        link(src, dst, *args, **kwargs)
        if dst.parent != box or published:
            return
        published.append(dst.stem)
        if prior == "denied":
            read, attempts = Path.read_text, []

            def denied(path, *args, **kwargs):
                if path == dst:
                    attempts.append(path)
                    raise PermissionError
                return read(path, *args, **kwargs)

            with monkeypatch.context() as fault:
                fault.setattr(Path, "read_text", denied)
                observed.append(take(there, "first"))
            assert attempts == [dst] and dst.exists()
            assert not (box / lines.ASIDE / dst.name).exists()
        elif prior != "waiting":
            observed.append(take(there, "first"))
        if prior == "repeated":
            observed.append(take(there, "restart", start=True))
        if replay:
            link(src, dst, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "link", publish)
        reply, why = lines.close(root, here, lid, "done")
    assert why is None and published == [reply]
    assert replies(there, lid) == [reply]
    assert not any(observed)
    assert reply in take(there, "second")
    assert not take(there, "third")
    assert reply in take(there, "restart", start=True)
    assert not take(there, "restart2", start=True)
    assert replies(there, lid) == [reply]
    assert not (box / (reply + ".json")).exists()


def test_reply_never_replaces_another_file(two, plain):
    a, b = two
    here, there = [str(p.resolve()) for p in two]
    root, lid = state(), send(b, a)
    reply, _ = lines.close(root, here, lid, "done")
    box = lines.box(root, there)
    waiting = box / (reply + ".json")
    taken = box / lines.TAKEN / waiting.name
    taken.parent.mkdir(exist_ok=True)
    taken.write_bytes(b"unrelated")
    assert take(there) is None
    assert taken.read_bytes() == b"unrelated" and waiting.exists()


@pytest.mark.parametrize("operation", ["close", "prompt", "restart", "refusal"])
@pytest.mark.parametrize("error", [0, errno.EIO, errno.EINTR])
def test_pointer_lock_release(two, plain, monkeypatch, operation, error):
    receiver, sender = two
    here, there = [str(p.resolve()) for p in two]
    root, lid = state(), send(sender, receiver)
    box = lines.box(root, there)
    source = lines.box(root, here) / (lid + ".json")
    start = operation == "restart"
    if operation != "close":
        reply, _ = lines.close(root, here, lid, "done")
        if start:
            assert reply in take(there, "initial")
        source = (box / lines.TAKEN if start else box) / (reply + ".json")
    before = source.stat()
    close_fd, fired = os.close, []

    def finish(fd):
        assert fd not in fired, "never retry close on a released descriptor"
        if os.path.samestat(before, os.fstat(fd)):
            fired.append(fd)
            close_fd(fd)
            if error:
                raise OSError(error, "simulated descriptor cleanup failure")
            return
        return close_fd(fd)

    with monkeypatch.context() as patch:
        patch.setattr(os, "close", finish)
        if operation == "close":
            reply, _ = lines.close(root, here, lid, "done")
        elif operation == "refusal":
            with pytest.raises(lines.Refused, match="takes no --note"):
                lines.close(root, there, reply, "done", note="unused")
        else:
            assert reply in (take(there, "first", start=start) or "")
    assert fired and source.exists() == (operation == "refusal")
    assert replies(there, lid) == [reply]
    if operation in ("close", "refusal"):
        assert reply in take(there, "first")
    assert not take(there, "next", start=start)
    assert lines.show(root, lid)["state"] == "closed as done"


@pytest.mark.parametrize("mode", ["malformed", "denied", "permissions", "linked"])
def test_take_keeps_the_limit_and_gets_past_faulty_files(two, plain, monkeypatch, mode):
    a, b = two
    here, root = str(a.resolve()), state()
    lid = send(b, a)
    box = lines.box(root, here)
    bad = [box / ("%012x.json" % n) for n in range(lines.ASIDE_MOST)]
    for p in bad:
        p.write_text("invalid")
        os.utime(p, (1, 1))
        if mode == "permissions":
            p.chmod(0)
        if mode == "linked":
            os.link(p, box / ("." + p.name))
    read = Path.read_text

    def denied(path, *args, **kwargs):
        if mode in ("denied", "linked") and path in bad:
            raise PermissionError
        return read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", denied)
    assert take(here) is None
    assert all((box / lines.ASIDE / p.name).exists() for p in bad)
    assert lid in take(here)


@pytest.mark.parametrize("finish", ["before", "after"])
@pytest.mark.parametrize("fail_cleanup", [False, True])
def test_publish_finishes_during_a_failed_read(two, plain, monkeypatch, finish, fail_cleanup):
    a, b = two
    here, there = [str(p.resolve()) for p in two]
    root, lid = state(), send(b, a)
    box, link, read = lines.box(root, there), os.link, Path.read_text
    ready, resume = threading.Event(), threading.Event()
    hooks = []

    def publish(src, dst):
        link(src, dst)
        if dst.parent != box:
            return

        def denied(path, *args, **kwargs):
            if path == dst:
                ready.set()
                assert resume.wait(10)
                raise PermissionError
            return read(path, *args, **kwargs)

        patch.setattr(Path, "read_text", denied)
        hooks.append(pool.submit(take, there))
        assert ready.wait(5)

    unlink, cleaned = os.unlink, []

    def cleanup(path, *args, **kwargs):
        if path.parent == box and path.suffix == ".tmp":
            cleaned.append(path)
            if finish == "before":
                resume.set()
                assert hooks[0].result(5) is None
            if fail_cleanup:
                raise PermissionError
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as pool:
        patch.setattr(os, "link", publish)
        patch.setattr(os, "unlink", cleanup)
        try:
            if fail_cleanup:
                with pytest.raises(lines.Refused, match="published, cleanup failed"):
                    lines.close(root, here, lid, "done")
            else:
                reply, _ = lines.close(root, here, lid, "done")
        finally:
            resume.set()
        assert hooks[0].result(5) is None
    if fail_cleanup:
        reply, = replies(there, lid)
    assert len(cleaned) == 1 and cleaned[0].exists() == fail_cleanup
    assert replies(there, lid) == [reply]
    assert reply in take(there)
    assert not take(there)


@pytest.mark.parametrize("kind", ["reply", "malformed"])
@pytest.mark.parametrize("linked", [False, True])
def test_inaccessible_prefix(two, plain, kind, linked):
    receiver, sender = two
    here, there = [str(p.resolve()) for p in two]
    root = state()
    box = lines.box(root, there)
    good = send(receiver, sender)
    for n in range(lines.ASIDE_MOST):
        if kind == "reply":
            reply, _ = lines.close(root, here, send(sender, receiver), "done")
            p = box / (reply + ".json")
        else:
            p = box / ("%012x.json" % n)
            p.write_text("invalid")
        if linked:
            os.link(p, box / (".new.%d.tmp" % n))
        p.chmod(0)
        os.utime(p, (1, 1))
        with pytest.raises(PermissionError):
            p.read_bytes()
    delivered = []
    for _ in range(2):
        before = set((box / lines.ASIDE).glob("*.json"))
        delivered.append(take(there))
        assert len(set((box / lines.ASIDE).glob("*.json")) - before) <= lines.ASIDE_MOST
    assert sum(good in (text or "") for text in delivered) == 1


@pytest.mark.parametrize("stage", ["write", "lock", "link"])
def test_early_reply_failure_removes_temp(two, plain, monkeypatch, stage):
    a, b = two
    here, there = [str(p.resolve()) for p in two]
    root, lid = state(), send(b, a)
    box = lines.box(root, there)
    create, link, pack = os.open, os.link, lines._pack
    denied = []

    def deny():
        denied.append(stage)
        raise PermissionError

    def encode(ptr, verb):
        if stage == "write" and "closes" in ptr and list(box.glob(".new.*.tmp")):
            deny()
        return pack(ptr, verb)

    def acquire(path, flags, *args, **kwargs):
        if stage == "lock" and not flags & os.O_CREAT and Path(path).parent == box:
            deny()
        return create(path, flags, *args, **kwargs)

    def publish(src, dst):
        if stage == "link" and dst.parent == box:
            deny()
        link(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(lines, "_pack", encode)
        patch.setattr(os, "open", acquire)
        patch.setattr(os, "link", publish)
        with pytest.raises(lines.Refused, match="reply delivery unconfirmed"):
            lines.close(root, here, lid, "done")
    assert denied == [stage]
    assert not list(box.glob(".new.*.tmp")) and not replies(there, lid)
    # A fresh read after an interrupted close must distinguish closure from a send.
    history = lines.listing(root, here)
    assert [r["closed"]["as"] for r in history["to"] if r["id"] == lid] == ["done"]
    assert not any(r.get("closes") == lid for r in history["sent"])
