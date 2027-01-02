"""Read-only foreground inbox for a coordinator without delivery hooks."""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import time

from . import lines, resolver, store

DISPLAY = 10
MAX_ENTRIES = 4096
COMMAND = "agentik session line inbox"


def _entries(folder):
    try:
        if folder.is_symlink():
            raise lines.Refused("line inbox: unsafe inbox directory")
        with os.scandir(folder) as entries:
            for n, entry in enumerate(entries):
                if n >= MAX_ENTRIES:
                    raise lines.Refused("line inbox: too many entries, use " + lines.LIST)
                if entry.name.endswith(".json") and lines.ID.fullmatch(entry.name[:-5]):
                    yield folder / entry.name
    except FileNotFoundError:
        return


def _read(path, *, limit=lines._SIDE):
    """Skip invalid pointers but propagate permission failures to the caller."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            raw = store.read_up_to(fd, limit + 1)
        finally:
            os.close(fd)
        if len(raw) <= limit:
            doc = json.loads(raw)
            if isinstance(doc, dict):
                return doc
    except (FileNotFoundError, ValueError, RecursionError):
        pass
    return None


def snapshot(root, checkout, sid, *, waiting_only=False):
    """Return local IDs and states only. Neither claim nor open any pointer."""
    box = lines.box(root, checkout)
    if box.parent.is_symlink():
        raise lines.Refused("line inbox: unsafe inbox directory")
    rows = {}
    now = time.time()
    unseen = {p: p.parent.name for p in lines._unseens(box)}    # line-shown: waiting again
    for folder in (("",) if waiting_only else lines.OPEN):
        for p in (*_entries(box / folder), *(unseen if waiting_only else ())):
            folder = unseen.get(p, folder)
            try:
                st = p.lstat()
            except FileNotFoundError:
                continue  # Moved to another state during the read.
            if not stat.S_ISREG(st.st_mode) or st.st_size > lines._SIDE:
                continue
            ptr = _read(p)
            if not ptr or "closed" in ptr or (sid and ptr.get("by") == sid):
                continue
            if lines._metadata_error(ptr, p.stem, checkout, folder in lines.PRINTED):
                continue
            state = lines._state(folder, ptr, lines._opened(lines._mark(p, folder)), p in unseen)
            if lines.notice(ptr):
                if state != "waiting":
                    continue
                kind = "reply" if "closes" in ptr else "text"
            else:
                kind = "request"
            rows[p.stem] = (state, kind, lines._sent_at(p, ptr, now) or 0)
    return rows


def active_hint(payload, env, folder):
    """Offer a count-free reminder on arrival. Never claim a message or grant permission."""
    import fcntl

    if env.get("AGENTIK_PRIVATE_ASSIGNMENT"):
        return ""
    checkout = lines.taker(payload, env)
    if not checkout:
        return ""
    root = resolver.state_dir(env)
    # Only new pointers are interesting during work. Skip the printed history.
    if not lines.box(root, checkout).is_dir():
        return ""
    key = [checkout, env.get("AGENTIK_CHAIN"), env.get("AGENTIK_CHAIN_GEN")]
    path = folder / "codex-inbox-hint.json"
    fd = os.open(str(path) + ".lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rows = snapshot(root, checkout, payload["session_id"], waiting_only=True)
        current = sorted(lid for lid, row in rows.items() if row[0] == "waiting")
        if not current:
            return ""
        previous = _read(path, limit=MAX_ENTRIES * 18 + 8192) or {}
        known = previous.get("ids", []) if previous.get("key") == key else []
        if (isinstance(known, list) and all(isinstance(v, str) for v in known)
                and not set(current).difference(known)):
            return ""
        store._write_private(path, json.dumps(dict(key=key, ids=current)))
        return ("Inbox changed. Run `agentik session line inbox` now. "
                "Check send history before replying. Keep owner limits.")
    finally:
        os.close(fd)


def cursor(checkout, rows):
    # Ages, filesystem enumeration order and receipt timestamps never change the cursor.
    digest = hashlib.sha256(os.fsencode(checkout))
    for lid, (state, kind, _) in sorted(rows.items()):
        digest.update(f"\0{lid} {state} {kind}".encode("ascii"))
    return digest.hexdigest()[:32]


def _print(token, rows):
    print(f"cursor {token}")
    print(f"inbox {len(rows)}")
    for lid in sorted(rows, key=lambda k: (rows[k][2], k), reverse=True)[:DISPLAY]:
        state, kind, _ = rows[lid]
        print(f"  {lid} {state} {kind}")
    if rows:
        print(f"Read requests and send history with {lines.LIST} --closed --json. "
              f"A receipt ({lines.SHOW} ID) is optional for a reply.")


def run(root, checkout, env, sid, after, timeout):
    if lines.taker({"cwd": checkout, "session_id": sid}, env) != checkout:
        raise lines.Refused("line inbox: run in the receiving checkout as its coordinator")
    if after is not None and not re.fullmatch("[a-f0-9]{32}", after):
        raise lines.Refused("line inbox: use the cursor printed by " + COMMAND)
    if timeout is not None and (not after or not 1 <= timeout <= 3600):
        raise lines.Refused("line inbox: --timeout requires --after and 1 to 3600 seconds")
    deadline = time.monotonic() + (timeout or 60)
    while True:
        rows = snapshot(root, checkout, sid)
        token = cursor(checkout, rows)
        if token != after:
            _print(token, rows)
            return 0
        left = deadline - time.monotonic()
        if left <= 0:
            print("timeout: inbox unchanged")
            _print(token, rows)
            return 1
        time.sleep(min(left, 5))


def summary(env, cwd, sid, *, compact=False):
    """An unavailable inbox never makes a meter or a footer fail."""
    try:
        checkout = lines.own_checkout(cwd)
        # Explicit Codex status and the footer can run without any thread environment.
        payload = {"cwd": checkout, "session_id": sid, "_agentik_host": "codex"}
        if not checkout or lines.taker(payload, env) != checkout:
            return None
        root = resolver.state_dir(env)
        rows = snapshot(root, checkout, sid)
        if compact:
            return f"inbox {len(rows)}" if rows else None
        aside = sum(1 for p in _entries(lines.box(root, checkout) / lines.ASIDE)
                    if not sid or (_read(p) or {}).get("by") != sid)
        if not rows and not aside:
            return None
        from . import mod
        sent = [at for _, kind, at in rows.values() if kind == "request"]
        texts = sum(kind == "text" for _, kind, _ in rows.values())
        replies = len(rows) - len(sent) - texts
        return (f"lines: {len(sent)} requests open here"
                + (f", the oldest {mod._ago(max(0, time.time() - min(sent)))}" if sent else "")
                + (f", {aside} set aside" if aside else "")
                + (f", {texts} text" + ("s" if texts > 1 else "") if texts else "")
                + (f", {replies} " + ("replies" if replies > 1 else "reply") if replies else "")
                + f". Run {lines.LIST} --closed --json now. Check prior replies. A receipt "
                + f"is optional. Check changes with {COMMAND}.")
    except (OSError, ValueError, TypeError, lines.Refused):
        return None if compact else "lines: inbox unavailable, check " + lines.LIST
