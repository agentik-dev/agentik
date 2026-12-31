"""The ledger: one line per ended session in `<state>/ledger.jsonl` (§2.2).

The line carries burn-report's `per_session` fields plus the sitting's own, and
nothing else: the writer refuses any key outside LEDGER_KEYS, so message content
can never reach the file. A respawn chain adds two closed line kinds, `restart` and
`stop` (respawn-r1 §3.6); session lines carry no `kind`, and `read` returns only them, each
session's last (packet S54: a resumed session ends twice under one id). The file stays
append-only. Packet rj2-rejoin adds a third chain kind, `rejoin`, written before the resume.
"""

from __future__ import annotations

import io
import json
import os
import stat
from datetime import datetime, timezone
from pathlib import Path

from agentik_term import term
from . import gitinfo

LEDGER = "ledger.jsonl"
# burn-report's per_session fields (share excepted: it is relative to a report).
PER_SESSION_KEYS = ("session", "project", "turns", "sidechain_turns", "tokens",
                    "median_context", "max_context")
LEDGER_KEYS = ("session", "project", "repo", "turns", "sidechain_turns", "tokens",
               "median_context", "max_context", "profile", "model", "sha_at_end", "dirty",
               "started", "ended", "ceilings", "zone_at_end", "exit_reason", "builders",
               "builders_source",
               # S49: the harness's measures, null when the session has none
               "claude_md_bytes", "rate_limits", "rate_limits_at",
               # b1 R7: the session's effort and where it was read (flag, settings), or null
               "effort", "effort_from")
# The chain's line kinds (respawn-r1 §3.6), each a closed key set; `kind` names it.
RESTART_KEYS = ("kind", "chain", "seq", "at", "from_session", "to_session", "profile", "repo",
                "charter", "charter_sha256", "sitting_seconds", "ended_by", "restarts_24h",
                "cap", "model", "start_model",       # S34: the carried model and the start line's
                "stale_calls")                       # u1 R1: the stale helper calls passed, or null
STOP_KEYS = ("kind", "chain", "at", "session", "profile", "repo", "reason", "exit_status",
             "sitting_seconds", "restarts",
             "launched")                          # rj1: the launch time, as start.json has it
# rj2 A4: a rejoin, the reason and time of the stop it follows (null for none), its launch time.
REJOIN_KEYS = ("kind", "chain", "at", "session", "profile", "repo", "stop", "stop_at", "launched")
CHAIN_KEYS = {"restart": RESTART_KEYS, "stop": STOP_KEYS, "rejoin": REJOIN_KEYS}


class LedgerError(ValueError):
    pass


def path(state: Path) -> Path:
    return Path(state) / LEDGER


def append(state: Path, entry: dict) -> Path:
    """Append one line with exactly LEDGER_KEYS (absent ones null). Refuses others."""
    unknown = sorted(set(entry) - set(LEDGER_KEYS))
    if unknown:
        raise LedgerError("ledger refuses unknown keys: " + ", ".join(unknown))
    return _append_line(state, json.dumps({k: entry.get(k) for k in LEDGER_KEYS},
                                          ensure_ascii=False))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _kind(d: dict) -> str | None:
    k = d.get("kind")
    return k if isinstance(k, str) and k in CHAIN_KEYS else None


def append_chain(state: Path, entry: dict) -> Path:
    """Append one restart, stop or rejoin line with exactly its kind's keys (absent ones null);
    `at`, when the entry has none, is written as `ended` is. Refuses an unknown kind or
    key (LedgerError), and then writes nothing."""
    kind = _kind(entry)
    if kind is None:
        raise LedgerError("ledger refuses an unknown line kind: %r" % str(entry.get("kind"))[:40])
    keys = CHAIN_KEYS[kind]
    unknown = sorted(set(entry) - set(keys))
    if unknown:
        raise LedgerError(f"ledger refuses unknown keys for a {kind} line: " + ", ".join(unknown))
    line = {k: entry.get(k) for k in keys}
    if line["at"] is None:
        line["at"] = _now()
    return _append_line(state, json.dumps(line, ensure_ascii=False))


def _open_regular(p, flags: int) -> int:
    """A ledger is a regular file. Never wait for a peer when opening a pipe."""
    fd = os.open(p, flags | os.O_NONBLOCK | os.O_NOCTTY, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("session ledger is not a regular file")
        return fd
    except BaseException:
        os.close(fd)
        raise


def _text(state: Path) -> str:
    with open(path(state), encoding="utf-8", opener=_open_regular) as f:
        return f.read()


def _last_byte(p: Path) -> bytes | None:
    """The file's last byte; None when it cannot be read (the caller then writes the
    newline anyway: an empty line is skipped by every reader)."""
    try:
        with open(p, "rb", opener=_open_regular) as f:
            f.seek(-1, os.SEEK_END)
            return f.read(1)
    except OSError:
        return None


def _append_line(state: Path, line: str) -> Path:
    p = path(state)
    p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = _open_regular(p, os.O_WRONLY | os.O_APPEND | os.O_CREAT)
    try:
        os.fchmod(fd, 0o600)
        data = (line + "\n").encode()
        if os.fstat(fd).st_size and _last_byte(p) != b"\n":
            data = b"\n" + data        # a torn tail never swallows this line (S20a A-F1)
        # Other launchers append without a shared lock. Retrying a suffix could
        # interleave two records. Leave the torn tail for the next append.
        if os.write(fd, data) != len(data):
            raise OSError("incomplete session ledger write")
    finally:
        os.close(fd)
    return p


def _unique_fields(pairs):
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError("duplicate ledger field")
    return row


def _row(line: str) -> dict | None:
    """Reports skip unreadable rows. The cap still checks the original line for the chain."""
    try:
        value = json.loads(line, object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def lines(state: Path) -> list[dict]:
    """Packet S54 R4: every session line (those without `kind`) as `read` parses it,
    unfiltered and unfolded, in the file's order."""
    out = []
    try:
        raw_lines = _text(state).split("\n")
    except OSError:
        return out
    for raw in raw_lines:
        d = _row(raw)
        if d is None or "kind" in d:
            continue
        out.append(d)
    return out


def _utc_day(v) -> str | None:
    """The UTC day (YYYY-MM-DD) of an ISO time string, one with no offset read as UTC (the
    writer stamps UTC); None for anything that does not parse (wish-list n595: a malformed
    `ended` is outside every window, as a null one is; `--all` shows it)."""
    if not isinstance(v, str):
        return None
    s = v.strip()
    s = s[:-1] + "+00:00" if s[-1:] in ("Z", "z") else s
    try:
        t = datetime.fromisoformat(s)
        if t.tzinfo is not None:
            t = t.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None
    return t.date().isoformat()


def fold(rows: list[dict], since: str | None = None) -> tuple[list[dict], int]:
    """Packet S54 R4: (kept, folded). Each string `session`'s last row, in that row's place
    (a row without a string `session` is kept), then those ended on or after `since`
    (YYYY-MM-DD). A resumed session ends twice and keeps its id, so its last row carries the
    whole transcript; `folded` counts the earlier rows of the sessions kept."""
    last, seen = {}, {}
    for i, d in enumerate(rows):
        s = d.get("session")
        if isinstance(s, str):
            last[s], seen[s] = i, seen.get(s, 0) + 1
    kept, folded = [], 0
    for i, d in enumerate(rows):
        s = d.get("session")
        if isinstance(s, str) and last[s] != i:
            continue
        if since and (_utc_day(d.get("ended")) or "") < since:
            continue
        kept.append(d)
        if isinstance(s, str):
            folded += seen[s] - 1
    return kept, folded


def read(state: Path, since: str | None = None) -> list[dict]:
    """The ledger's session lines (those without `kind`), each session's last, those ended
    on or after `since` (YYYY-MM-DD): `fold(lines(state), since)`'s kept rows."""
    return fold(lines(state), since)[0]


def read_chains(state: Path, since: str | None = None) -> list[dict]:
    """The chain's restart, stop and rejoin lines, those at or after `since` (YYYY-MM-DD), for
    `report --chains`; lenient as `read` is. The cap reads `restarts_in`, never this."""
    out = []
    try:
        lines = _text(state).split("\n")
    except (OSError, ValueError):
        return out
    for raw in lines:
        d = _row(raw)
        if d is None or _kind(d) is None:
            continue
        if since and str(d.get("at") or "")[:10] < since:
            continue
        out.append(d)
    return out


def _epoch(at) -> float | None:
    if not isinstance(at, str):
        return None
    try:
        t = datetime.fromisoformat(at)
    except ValueError:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).timestamp()


def restarts_in(state: Path, chain: str, now: float, hours: float = 24) -> int:
    """The chain's restarts in the `hours` before `now` (epoch seconds), for the cap. It
    fails closed: no file is 0, any other read error raises LedgerError; a restart line
    counts when its `at` is in the window or unparsable; a line that is not a JSON object
    counts when it holds the chain's name as JSON (`json.dumps(chain)`)."""
    try:
        with open(path(state), "rb", opener=_open_regular) as f:
            raw = f.read()
    except FileNotFoundError:
        return 0
    except OSError as e:
        raise LedgerError(f"the ledger cannot be read: {e}") from None
    try:
        lines = raw.decode("utf-8").replace("\r", "\n").split("\n")
    except UnicodeDecodeError as e:
        raise LedgerError(f"the ledger cannot be read: {e}") from None
    name, floor, n = json.dumps(chain), now - hours * 3600, 0
    for line in lines:
        if not line.strip():
            continue
        d = _row(line)
        if d is None:
            n += name in line
        elif d.get("kind") == "restart" and d.get("chain") == chain:
            t = _epoch(d.get("at"))
            n += t is None or t >= floor
    return n


def _git(cwd, *args) -> str | None:
    rc, out = gitinfo._git(str(cwd), *args)
    return out if rc == 0 else None


def git_state(cwd) -> tuple[str | None, str | None, bool | None]:
    """(repo toplevel, sha, dirty); each null when git cannot say."""
    top = _git(cwd, "rev-parse", "--show-toplevel")
    sha = _git(cwd, "rev-parse", "HEAD")
    status = _git(cwd, "status", "--porcelain")
    return ((top or "").strip() or None, (sha or "").strip() or None,
            None if status is None else bool(status.strip()))


def entry_for(m: dict, *, project, profile, cwd, exit_reason, claude_md_bytes=None,
              rate_limits=None, rate_limits_at=None, effort=None, effort_from=None) -> dict:
    """A ledger line from a meter dict (burn-report's numbers are the total's)."""
    repo, sha, dirty = git_state(cwd) if cwd else (None, None, None)
    t = m.get("total") or {}
    return {
        "session": m.get("session_id"), "project": project, "repo": repo,
        "turns": t.get("turns"), "sidechain_turns": t.get("sidechain_turns"),
        "tokens": t.get("tokens"), "median_context": t.get("median_context"),
        "max_context": t.get("max_context"), "profile": profile, "model": m.get("model"),
        "sha_at_end": sha, "dirty": dirty, "started": m.get("started"),
        "ended": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ceilings": m.get("ceilings"), "zone_at_end": m.get("zone"),
        "exit_reason": exit_reason,
        "builders": [{"agent": b.get("agent"), "turns": b.get("turns"),
                      "tokens": b.get("tokens")} for b in m.get("builders") or []],
        "builders_source": m.get("builders_source") or "none",
        "claude_md_bytes": claude_md_bytes, "rate_limits": rate_limits,
        "rate_limits_at": rate_limits_at, "effort": effort, "effort_from": effort_from,
    }


def table(rows: list[dict], term_inst=None) -> str:
    head = ("ended", "session", "project", "turns", "tokens", "max_ctx", "zone", "exit")
    body = [(str(r.get("ended") or "")[:16], str(r.get("session") or "")[:8],
             _project(r), str(r.get("turns")), str(r.get("tokens")),
             str(r.get("max_context")), str(r.get("zone_at_end")), str(r.get("exit_reason")))
            for r in rows]
    return _columns(head, body, term_inst=term_inst)


def _project(r: dict) -> str:
    """Packet ux10 R1: the base name of the row's `repo`, else its project's last 24 bytes."""
    repo = r.get("repo")
    base = os.path.basename(repo.rstrip("/")) if isinstance(repo, str) else ""
    return base or str(r.get("project") or "")[-24:]


def chain_table(rows: list[dict], term_inst=None) -> str:
    """`report --chains`: one row per restart, stop or rejoin line; `why` is a restart's
    `ended_by`, a stop's `reason` or the reason a rejoin follows, `restarts` a restart's
    `restarts_24h/cap`."""
    head = ("at", "kind", "chain", "seq", "session", "why", "secs", "restarts")
    body = []
    for r in rows:
        re_ = r.get("kind") == "restart"
        if r.get("kind") == "rejoin":
            body.append((str(r.get("at") or "")[:16], "rejoin", str(r.get("chain") or "")[:24],
                         "-", str(r.get("session") or "")[:8],
                         f"after {r.get('stop') or 'no stop line'}", "-", "-"))
            continue
        body.append((str(r.get("at") or "")[:16], str(r.get("kind")),
                     str(r.get("chain") or "")[:24], str(r.get("seq")) if re_ else "-",
                     str((r.get("from_session") if re_ else r.get("session")) or "")[:8],
                     str(r.get("ended_by") if re_ else r.get("reason")),
                     str(r.get("sitting_seconds")),
                     f"{r.get('restarts_24h')}/{r.get('cap')}" if re_ else str(r.get("restarts"))))
    return _columns(head, body, term_inst=term_inst)


def _columns(head: tuple, body: list, term_inst=None) -> str:
    buf = io.StringIO()
    if term_inst is not None:
        m = term_inst.mode(err=False)
        env = dict(term_inst.out.env)
        env["COLUMNS"] = str(term_inst.out.width())
        t = term.Term(
            no_color=not m.color,
            env=env,
            out=buf,
            err=io.StringIO(),
            plain=(m.surface == term.SURFACE_PLAIN),
            force_color=m.color,
            ascii_mode=m.ascii,
            tier=m.effective_tier(),
        )
        t.out.tty = term_inst.out.tty
        t.out.mode = m
        t.out.colour = m.color
        t.out.ascii = m.ascii
    else:
        t = term.Term(plain=True, no_color=True, out=buf, err=io.StringIO())
    table_rows = [(None, [(h, "name") for h in head], None)] + [(None, list(r), None) for r in body]
    t.table(table_rows, indent=0)
    return buf.getvalue().rstrip("\n")
