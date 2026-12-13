"""Since you last looked (observer-r1 section 3.4).

The cursor is `<state>/last-look.json`: the time of the last `report`, and per
session the charter's Done-ness count, the newest commit it saw and the Next act.
`report` moves it unless `--peek`; `--since` overrides it once. A session the
cursor has never seen is a first look: its whole Done-ness count and its last
commit. Written through `guard.write` alone.
"""
import json
import os

from observer import guard, roots

NAME = "last-look.json"


def path():
    return os.path.join(roots.observer_root(), NAME)


def read():
    """The cursor: `{"at": epoch or None, "sessions": {sid: {done, commit, next}}}`.

    An absent or misshapen file reads as no look yet.
    """
    try:
        with open(path(), encoding="utf-8") as fh:
            value = json.load(fh)
    except (OSError, ValueError):
        return {"at": None, "sessions": {}}
    if not isinstance(value, dict):
        return {"at": None, "sessions": {}}
    at = value.get("at")
    sessions = value.get("sessions")
    return {"at": at if isinstance(at, (int, float)) else None,
            "sessions": sessions if isinstance(sessions, dict) else {}}


def write(now, per_session):
    """Move the cursor to now, with `{sid: {done, commit, next}}` for each session seen."""
    text = json.dumps({"at": now, "sessions": per_session}, indent=2, sort_keys=True) + "\n"
    return guard.write(path(), text)


def since(cursor, session):
    """`(at, entry)` for a session the cursor has seen; `(None, None)` on its first look."""
    entry = (cursor.get("sessions") or {}).get(session["sid"])
    if cursor.get("at") is None or not isinstance(entry, dict):
        return None, None
    return cursor["at"], entry
