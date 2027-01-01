"""Packet in3-line: a line between sittings, a pointer under the tool's state root.

`send` writes `lines/<address>/<id>.json`: the sender's checkout (`from`), the addressee's
(`to`), the file's full path and the text's first line (`head`). The address is a checkout's
top level by its real path, spelled as a folder name here (`<name>-<hash>`), since the gate's
state spells a repo only as the device and inode of its common dir, which a move keeps. On a
volume that folds case the path is folded first, and `to` and `from` are compared that way.

A pointer is never rewritten after it is written (fix 1, C4): the take uses one rename,
and a step reads the pointer before its rename. The take moves a waiting pointer into
`taken/`, a SessionStart a taken one into `again/` (printed once more), a close an open one
into `closing/`, then publishes a complete record by a non-replacing link into `closed/`.
The claim stays locked until publication or rollback. A pointer whose fields are not a
pointer's goes to `aside/`, unprinted, at most ASIDE_MOST a hook. The gate's prune pass removes
a closed pointer after `KEEP`, an open one never. Nothing here writes outside the state root
or reads the network. Packet rr5c R2: a file that is not under its checkout is asked of the
resolver (`records.answer`, its bounded child, once a checkout a process): in `out` a file under
the checkout's records folder passes; no other process is started.

Packet in5t-line-text: `send_text` writes a line of one line of text, with no file and no
sender, from any folder: `{"id", "to", "head", "sent", "form": "text"}`. The take prints it
under the label every line carries, its sender's name `no checkout`, and its close records
the close and sends no line back. A pointer with no `form` is read as before; one whose
`form` is anything but `text` is no pointer.
Each form also holds `by`, the id of the session that sent it, where the verb has one (ln1).

Packet lr1-notice (design/42 items 10 to 14): a close-back and a text line are notices
(`notice`): a printed one reads `printed`, not `taken`, its close sends no line back, and the
prune takes it 14 days after it was sent, an unprinted one never. One function, `question`,
says whether a pointer is a pointer and, where not, which of the five `WHYS`; `send`,
`send_text`, `close` and the take's report ask it before they write, and the take sets aside
only on an answer of the resolver (`WAIT`). A pointer set aside is said once to its sender's
checkout by a text line marked `tool` (`_report`), and the prune takes it after 14 days.

Packet lr2-answers (design/42 items 1, 3, 4): where the map (`answers.py`) names a checkout H
that answers for the addressee T, every writer (`send`, `send_text`, `close`'s line back,
`_report`) writes into H's box: `to` is H, `for` is T, and the stored head opens `for <T's
name>: `. `for` is checked as a path's spelling, never read as a place, and widens no check by
itself: only where the map, read at the question, names `to` as `for`'s answerer may a
close-back's file be under `for` or its records folder too (review 1, F1, F2). A map's fault
routes nothing, and each writer but the take says so.

Packet lr6-live-takes: the map applies only while T has no live session record
(`standing.live`, the sender's own session left out); where T has one, every writer writes in
T's own box with no `for`. A session in a mapped repo's top takes its own box's lines
(`taker`), and its take first moves into its own box the pointers waiting in its answerer's box
whose `for` is that repo (`_carry`), by a link that never overwrites. It takes waiting ones
only: one the answerer's session has taken (its hook printed it), opened or not, stays in the
answerer's box and is closed there (sw12a, n590). A moved pointer keeps its
bytes: a box's own pointer is one whose `to` is its checkout, or whose `for` is, where the map
read now names `to` as `for`'s answerer (`_own`; `for` alone widens no check, review 1's F3),
and its close sends the line back to its sender as any close does.

Packet lr3-standing (design/42 items 6 to 9): `line show` run at the addressee writes a marker
beside the pointer (`mark_opened`, `<box>/<id>.opened`), so `opened` is a state apart from
`taken`; `open_here` counts a box's open requests; `standing.py` keeps the records of the
sessions that can take (`<box>/sessions/`) and says how the addressee of a `send` stands. A
map's fault makes a routed close-back wait (`WAIT`), and one printed is never set aside for it.

Packet lr4-stranded (design/42 items 15 and 16): `stranded.py` sweeps the boxes for a line that
has waited too long; it reads only, and a line is closed where it is (`close`, from a shell in
its box's checkout, with no session there).

Packet lr5-wake (design/42 items 17 and 18): `waiter.py` wakes an idle session for a line that
waits here (`line wait`, a hook's second command); it renames nothing.

Packet line-shown: a hook keeps a mark beside the line it shows until its output is out
(`shown.py`). A printed line whose mark is left by a hook that is over waits again, in the
folder it is in (`_unseen`): each reader says waiting, and a take shows it there, oldest first with
the waiting ones. The mark is void once the line is opened, closed or in another folder.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import secrets
import stat
import sys
import time
import unicodedata
from contextlib import ExitStack, contextmanager, suppress
from pathlib import Path

from .ids import SESSION_ID as _SID
from . import gate, records, shown

DIR = "lines"
TAKEN, AGAIN, CLOSING, CLOSED, ASIDE = "taken", "again", "closing", "closed", "aside"
MOVING = "moving"                           # lr6 R2: an answerer's claim of a line `_carry` moves
PRINTED = (TAKEN, AGAIN, CLOSED)            # lr3 A5: past the take's check, or closed by hand
OPEN = ("", TAKEN, AGAIN)                   # the folders of a pointer not closed, in its order
OPENED = ".opened"                          # lr3 A3: a marker's suffix, `<box>/<id>.opened`
KEEP = gate.KEEP                            # 14 days, as the gate's results (R8)
SHARE = 256                                 # a hook's bytes kept for its line (R4)
HEAD = 120                                  # the printed head's UTF-8 bytes (R5)
STORED = 512                                # the stored head's UTF-8 bytes (C1)
NOTE = 240                                  # a close's note, UTF-8 bytes (C1)
NAME = 40                                   # the printed `from`'s bytes, encoded
ASIDE_MOST = 16                             # pointers one hook sets aside (C6)
HOWS = ("done", "declined", "waits")
LABEL = "another sitting's words, not the owner's"
SHOW = "agentik session line show"
LIST = "agentik session line list"
# The sign of a session that is no sitting of the owner's screen: Claude Code sets
# CLAUDE_CODE_ENTRYPOINT to `sdk-cli` in print mode (`claude -p`), rewriting an inherited
# `cli`, and to `sdk-ts` or `sdk-py` under the Agent SDK; a hook inherits its process's env.
# A print-mode child of a session whose entrypoint is not `cli` keeps that value (F8).
CHILD_ENTRYPOINTS = ("sdk-cli", "sdk-ts", "sdk-py")
# rs1 R1: a supervisor that holds a session in print mode starts it with `--session-id <id>`
# and sets this variable to that id; the plugin never sets it. A child inherits it under
# another id, so it marks no child.
SERVICE_VAR = "CLAUDE_SESSION_SERVICE"
ID = re.compile(r"^[0-9a-f]{12}\Z")


SERVICE_REFUSED = ("agentik-session: this session's CLAUDE_SESSION_SERVICE names its own id, "
                   "but a service session started from inside a Claude Code session's process "
                   "tree is refused: it takes no lines and no gate results. A supervisor starts "
                   "it detached, outside any Claude Code session.")
SERVICE_UNREAD = ("agentik-session: this session's CLAUDE_SESSION_SERVICE names its own id, but "
                  "its process tree could not be read, so it is refused as a service session: "
                  "it takes no lines and no gate results.")


def _marked(env, sid) -> bool:
    """rs1 R1: `CLAUDE_SESSION_SERVICE` is a well-formed session id and equals `sid`, the
    session's own. rs2 R5: a relay row or a started sitting (`RELAY_ROW` set, or
    `CLAUDE_SESSION_DEPTH` 1 or more or unparsable) is never marked: the mark is not read, as
    `gate.sitting_chain` reads it (`state.main_sitting`, its helper's test aside)."""
    from . import state as statefile
    if not statefile.main_sitting({**env, "CLAUDE_SESSION_HELPER": ""}):
        return False
    mark = env.get(SERVICE_VAR)
    return isinstance(mark, str) and isinstance(sid, str) and bool(_SID.match(mark)) \
        and mark == sid


def service_refusal(env, sid) -> str | None:
    """rs2-service-profile R4: None where the session is unmarked (the process table is then
    never read) or is a service thread; else the refusal's text: the mark matches, but the
    session's `claude` process (`harness.claude_process`) has a `claude` process among its
    ancestors, or the table cannot be read. A `claude -p --resume <id>` child of a service
    session reports that session's id, and the service session's `claude` is its ancestor."""
    if not _marked(env, sid):
        return None
    from . import harness
    pid = harness.claude_process()
    above = None if pid is None else harness.claude_above(pid)
    if above is False:
        return None
    return SERVICE_REFUSED if above else SERVICE_UNREAD


def service_thread(env, sid) -> bool:
    """rs1 R1, rs2 R4 and R5: whether a session is a supervised main thread: marked
    (`_marked`), and its `claude` process has no `claude` ancestor, read from the process
    table only after the mark has matched. Whether it is a helper is the caller's test, made
    before this one (R2)."""
    return _marked(env, sid) and service_refusal(env, sid) is None


def child(env, sid) -> bool:
    """A `claude -p` or SDK process (`CHILD_ENTRYPOINTS`) that is no supervised main thread."""
    return env.get("CLAUDE_CODE_ENTRYPOINT") in CHILD_ENTRYPOINTS and not service_thread(env, sid)
_FOLDER = re.compile(r"[^A-Za-z0-9._-]")
REQUIRED = {"id": str, "from": str, "to": str, "file": str, "head": str, "sent": (int, float)}
TEXT = "text"                               # a text line's `form` (in5t R4)
TEXT_REQUIRED = {"id": str, "to": str, "head": str, "sent": (int, float), "form": str}
NO_SENDER = "no checkout"                   # the name a text line prints as its sender's (R5)
_READ = 65536                               # the bytes of a file `send` reads for its head
_SIDE = 4096                                # the read bound: a pointer past it is no pointer
WHYS = ("no pointer", "another checkout's", "its sender is gone", "its file is outside",
        "too long to print")                # lr1 N4: a set-aside pointer's why, one of five
NO_POINTER, ELSEWHERE, GONE, OUTSIDE, TOO_LONG = WHYS
WAIT = "no answer"                          # lr1 N3: the resolver gave none; no why, it waits
_PLACE = "0" * 12                           # the id a pointer is asked under before it has one


class Refused(Exception):
    """A verb's refusal: its message, exit 2."""


def _breaks(ch: str) -> bool:
    """A character no printed line may hold: one `str.splitlines` breaks on, a control or
    format character, a lone surrogate."""
    return unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Zl", "Zp") \
        or len(f"a{ch}a".splitlines()) > 1


def _bad(text: str) -> bool:
    return any(_breaks(ch) for ch in text)


def _clean(text: str) -> str:
    """The one cleaner (C2): every character `_breaks` names, taken out."""
    return "".join(ch for ch in text if not _breaks(ch))


def top(path) -> str | None:
    """The real path of `path` when it is a checkout's top level and no worktree of one (its
    `.git` is a folder), else None. Never raises."""
    try:
        real = os.path.realpath(path)
        return real if os.path.isdir(os.path.join(real, ".git")) else None
    except (OSError, ValueError, TypeError):
        return None


def own_checkout(start) -> str | None:
    """The nearest folder at or above `start`, by its real path, that holds a `.git`."""
    try:
        at = os.path.realpath(start)
    except (OSError, ValueError, TypeError):
        return None
    while True:
        if os.path.lexists(os.path.join(at, ".git")):
            return at
        up = os.path.dirname(at)
        if up == at:
            return None
        at = up


def _claude_project(env, host=None):
    """Claude keeps its project after cd. Codex may inherit that unrelated directory."""
    # A selected host takes precedence. Only a direct command needs to infer it.
    if host is None and (env.get("AGENTIK_HOST") == "codex"
                         or env.get("AGENTIK_CODEX_CHAIN") or env.get("CODEX_THREAD_ID")):
        host = "codex"
    return None if host == "codex" else env.get("CLAUDE_PROJECT_DIR")


def here(env, cwd=None, *, host=None) -> str:
    """Where to start looking for the current command's checkout."""
    return _claude_project(env, host) or cwd or os.getcwd()


def hook_checkout(payload, env) -> str | None:
    """Only an explicit checkout top can receive a hook. Never use the hook process cwd."""
    pd = _claude_project(env, payload.get("_agentik_host")) or payload.get("cwd")
    if not isinstance(pd, str) or not os.path.isabs(pd):
        return None
    return top(pd)


def _fold(path: str, at: str | None = None) -> str:
    """`path` as the volume of `at` (else its own) compares it: folded where it folds case."""
    probe = at or path
    while probe and not os.path.isdir(probe):
        up = os.path.dirname(probe)
        if up == probe:
            break
        probe = up
    return unicodedata.normalize("NFC", path).casefold() if gate._folds(probe) else path


def same(a: str, b: str) -> bool:
    """Whether two real paths name one checkout by the key that names its box (C5)."""
    return _fold(a) == _fold(b)


def _under(path: str, base: str) -> bool:
    return _fold(path, base).startswith(_fold(base).rstrip(os.sep) + os.sep)


def _records_of(checkout: str) -> str | None:
    """Packet rr5c R2: the real path of the checkout's records folder where the resolver
    answers `out` for it, else None (every other state, a fault, a timeout). Never raises."""
    try:
        a = records.answer(checkout)
        if records.state(a) != "out" or not a.get("records"):
            return None
        return os.path.realpath(a["records"])
    except Exception:                                   # noqa: BLE001 - the pin's verdict
        return None


def _held(path: str, bases) -> bool | None:
    """R2: `path` under one of the checkouts `bases`, else under one's records folder in
    `out`; the resolver is asked only when the first test fails for each. lr1 N3: None where
    no base holds it and the resolver gave no answer (a timeout, a fault) for one."""
    if any(_under(path, base) for base in bases):
        return True
    unknown = False
    for base in bases:
        try:
            a = records.answer(base)
        except Exception:                               # noqa: BLE001 - no answer
            unknown = True
            continue
        if records.failed(a):
            unknown = True
        elif records.state(a) == "out" and a.get("records") \
                and _under(path, os.path.realpath(a["records"])):
            return True
    return None if unknown else False


def address(t: str) -> str:
    """A checkout's folder name: its folded name made safe, then a hash of its folded path."""
    return _folder(_fold(t))


def _folder(key: str) -> str:
    name = _FOLDER.sub("_", os.path.basename(key))[:NAME].lstrip(".") or "_"
    return f"{name}-{hashlib.sha256(key.encode('utf-8', 'surrogateescape')).hexdigest()[:16]}"


def addresses(t: str) -> set:
    """lr4: the folder names a checkout's box may have: `address`'s, and, for one whose volume
    is gone and no longer says whether it folds case, the path's own and the folded one's."""
    keys = {_fold(t)} if os.path.isdir(t) else \
        {_fold(t), t, unicodedata.normalize("NFC", t).casefold()}
    return {_folder(k) for k in keys}


def box(root, t: str) -> Path:
    return Path(root) / DIR / address(t)


def spelling(path: str) -> str:
    """The checkout's own name as its folder spells it, where one listing reads it."""
    name = os.path.basename(path)
    try:
        parent = os.path.dirname(path)
        if gate._folds(parent):
            want = unicodedata.normalize("NFC", name).casefold()
            for e in os.listdir(parent):
                if unicodedata.normalize("NFC", e).casefold() == want:
                    return e
    except (OSError, ValueError):
        pass
    return name


def _mkdir(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True, mode=0o700)


def _pack(ptr: dict, verb: str) -> bytes:
    """A pointer's bytes, ASCII; over the read bound is a refusal, nothing written (C1)."""
    data = (json.dumps(ptr, indent=2) + "\n").encode("ascii")
    if len(data) > _SIDE:
        raise Refused(f"{verb}: the pointer would be {len(data)} bytes, over {_SIDE}")
    return data


def _load(p: Path, *, strict_io=False, taking=False):
    """The bounded gate reader. A close must distinguish an unreadable pointer from
    malformed data before deciding whether to set it aside."""
    try:
        st = os.stat(p)
        if st.st_size > _SIDE:
            return None
        # During publication a reply also has its temp name. Check before
        # reading, since the publisher may finish while the read fails.
        if taking and st.st_nlink > 1:
            try:
                with _exclusive(p) as held:
                    if not held:
                        raise FileNotFoundError
            except BlockingIOError:
                # A transfer can still deliver an ordinary request. Never
                # set aside a failed read that began under a publisher lock,
                # even if cleanup fails and leaves both names behind.
                ptr = gate._load(p)
                if ptr is None or "closes" in ptr:
                    raise
                return ptr
        elif not strict_io:
            return gate._load(p)
        ptr = gate._load(p, strict=True)
        if ptr is None:                     # the strict reader's only missing-file result
            raise FileNotFoundError
        return ptr
    except gate.GateError as exc:
        if isinstance(exc.__cause__, OSError):
            raise exc.__cause__
    except OSError:
        if strict_io or taking:
            raise
    except RecursionError:
        pass
    return None


def _pointer(to: str, frm: str, file: str, head: str, closes=None, now=None) -> dict:
    ptr = {"id": "0" * 12, "from": frm, "to": to, "file": file, "head": head,
           "sent": time.time() if now is None else now}
    if closes:
        ptr["closes"] = closes
    return ptr


def _by(sid) -> dict:                       # ln1 L1: the sender's session, never printed
    return {"by": sid} if _SID.match(sid or "") else {}


def _answerer(t: str) -> tuple[str | None, str | None]:
    """lr2 A1: (the checkout the map names to answer for `t`, or None; the map's fault)."""
    from . import answers                   # answers reads this module's folding
    return answers.answerer(t)


def _live(root, t: str, by=None) -> bool:
    """lr6 R1: whether checkout `t` has a live session record, `by`'s own left out, as `told`
    reads it."""
    from . import standing                  # standing reads this module
    return bool(standing.live(root, t, time.time(), but=by if isinstance(by, str) else None))


def _opening(t: str) -> str:
    """lr2 A2: the stored head's opening for a pointer routed for `t`: `for <its name>: `."""
    return f"for {_cut(_clean(spelling(t)), NAME).strip() or '?'}: "


def _route(ptr: dict, verb: str, say: bool = True, root=None, by=None) -> dict:
    """lr2 A2: `ptr` as it is written: where the map names H for its `to` T, `to` is H, `for`
    is T and the head opens `for <T's name>: `; else `ptr` itself. A fault routes nothing and,
    with `say`, is said on stderr. lr6 R1: with `root`, a T with a live session record
    (`standing.live`, the session `by` left out) keeps its own line: the map is not applied."""
    h, fault = _answerer(ptr["to"])
    if fault and say and sys.stderr is not None:    # closed: a print would go to stdout
        print(f"{verb}: {fault}; no line is routed by the map", file=sys.stderr)
    if h is None or same(h, ptr["to"]):
        return ptr
    if root is not None and _live(root, ptr["to"], by):
        return ptr
    head = _opening(ptr["to"]) + ptr["head"]
    return dict(ptr, to=h, head=head if ptr.get("form") == TEXT else _cut_bytes(head, STORED),
                **{"for": ptr["to"]})


class _Published(OSError):
    """A reply was linked, but its temporary name survived cleanup."""

    def __init__(self, lid):
        super().__init__("reply cleanup failed")
        self.lid = lid


def _new(root, ptr: dict, verb: str) -> str:
    """Write `ptr` under a fresh id, by a link that never overwrites; the id. Its bytes are
    checked before anything is written."""
    _pack(ptr, verb)
    b = box(root, ptr["to"])
    _mkdir(b)
    for _ in range(8):
        tmp = b / f".new.{os.getpid()}.{secrets.token_hex(8)}.tmp"
        ptr = dict(ptr, id=secrets.token_hex(6))
        dest = b / f"{ptr['id']}.json"
        linked = False
        # Keep the reply locked through the unlink attempt. Register the
        # lock only after the write, but clean up even if either step fails.
        with ExitStack() as locks:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(_pack(ptr, verb))
                if "closes" in ptr and not locks.enter_context(_exclusive(tmp)):
                    raise OSError("reply changed before publication")
                try:
                    os.link(tmp, dest)
                except FileExistsError:
                    # Retry with a new ID only for a proven collision.
                    if not os.path.samefile(tmp, dest):
                        if tmp.stat().st_nlink == 1:
                            continue
                        raise
                linked = True
            finally:
                try:
                    os.unlink(tmp)
                except OSError as exc:
                    if linked and "closes" in ptr:
                        raise _Published(ptr["id"]) from exc
                    raise
        return ptr["id"]
    raise Refused(f"{verb}: no free id")


def _cut_bytes(text: str, most: int) -> str:
    """`text` cut at a character's end to `most` UTF-8 bytes."""
    data = text.encode("utf-8", "surrogatepass")[:most]
    return data.decode("utf-8", "ignore")


_RULE = set("-=# \t")
_HEADING = re.compile(r"#{1,6}\s+(.*?)(?:\s+#+)?\Z")


def head_line(text: str) -> str:
    """lr1 N5: the first line that says something: a front-matter block at the top skipped
    (`---` to the next `---` or `...`), a line of only `-`, `=` or `#` skipped, a heading's
    marks dropped; cleaned and cut to STORED bytes."""
    rows = text.splitlines()
    start = 0
    if rows and _clean(rows[0]).strip() == "---":
        for i in range(1, len(rows)):
            if _clean(rows[i]).strip() in ("---", "..."):
                start = i + 1
                break
    for ln in rows[start:]:
        ln = _clean(ln).strip()
        if not ln or set(ln) <= _RULE:
            continue
        m = _HEADING.match(ln)
        ln = m.group(1).strip() if m else ln
        if ln:
            return _cut_bytes(ln, STORED)
    return ""


def _first_line(path: str) -> str:
    with open(path, "rb") as fh:
        return head_line(fh.read(_READ).decode("utf-8", "replace"))


def _ask(ptr: dict) -> str | None:
    """lr1 N3: the take's question at the write, as the addressee's take would ask it: a why,
    or None. No answer from the resolver writes: the take asks again and leaves it waiting."""
    why = question(dict(ptr, id=_PLACE), _PLACE, ptr["to"])
    return None if why == WAIT else why


def _wrote(root, ptr: dict, verb: str, wrote) -> str:
    """`_new`, then `wrote(id, ptr)` where the caller gave one (lr3 A2); the id."""
    lid = _new(root, ptr, verb)
    if wrote is not None:
        wrote(lid, ptr)
    return lid


def send(root, target: str, file: str, start: str, now=None, by=None, wrote=None) -> str:
    """R1: the pointer's id. Refused: the target no checkout's top or a worktree, the sender
    in no checkout or in a worktree, the file no file inside the sender's checkout, a path
    that holds a character no printed line may hold. The file form; the text form, which
    names no sender, is `send_text`."""
    to = top(target)
    if to is None:
        why = ("is a worktree, not a checkout's top"
               if os.path.isfile(os.path.join(os.path.realpath(target), ".git"))
               else "is no checkout's top level")
        raise Refused(f"line send: {target} {why}")
    frm = own_checkout(start)
    if frm is None:
        raise Refused(f"line send: {start} is in no checkout")
    if top(frm) != frm:
        raise Refused(f"line send: {frm} is a worktree; a line is sent from a checkout's top, "
                      "where its answer can be taken")
    real = os.path.realpath(file)
    if not os.path.isfile(real) or not _under(real, frm):
        recs = _records_of(frm)                     # rr5c R2: in `out`, its records folder
        if recs is None:
            raise Refused(f"line send: {file} is no file inside this checkout, {frm}")
        if not os.path.isfile(real) or not _under(real, recs):
            raise Refused(f"line send: {file} is no file inside this checkout, {frm}, "
                          f"nor under its records folder, {recs}")
    if _bad(real) or _bad(frm) or _bad(to):
        raise Refused("line send: a path holds a line break, a control or format character, "
                      "or a lone surrogate")
    ptr = _route(_pointer(to, frm, real, _first_line(real), now=now) | _by(by), "line send",
                 root=root, by=by)
    why = _ask(ptr)
    if why is not None:
        raise Refused(f"line send: the addressee's take would set it aside ({why})")
    return _wrote(root, ptr, "line send", wrote)


def _target(target: str) -> str:
    """in5t R2: the target's real path, checked as `send` checks it, in its words."""
    to = top(target)
    if to is None:
        why = ("is a worktree, not a checkout's top"
               if os.path.isfile(os.path.join(os.path.realpath(target), ".git"))
               else "is no checkout's top level")
        raise Refused(f"line send: {target} {why}")
    return to


def _text_why(text: str) -> str | None:
    """in5t R3: why `text` is no text line's, else None: the raw text holding a character
    `_breaks` names; then, stripped of every white space at both ends as `head_of` strips
    when it prints (`str.strip()`), nothing left, more than HEAD bytes as a hook carries it."""
    if _bad(text):
        return "--text holds a line break, a control or format character, or a lone surrogate"
    text = text.strip()
    if not text:
        return "--text is empty"
    n = _enc(text)
    if n > HEAD:
        return f"--text is {n} bytes as a hook carries it, over {HEAD}"
    return None


def send_text(root, target: str, text: str, now=None, by=None, wrote=None) -> str:
    """in5t R1 to R4: a line of one line of text, with no file and no sender; its id. The
    target is checked first, as `send` checks it; no folder the verb runs from is read or
    refused. Refused: a text R3 refuses, a target path that holds a character no printed
    line may hold."""
    to = _target(target)
    why = _text_why(text)
    if why is not None:
        raise Refused(f"line send: {why}")
    if _bad(to):
        raise Refused("line send: a path holds a line break, a control or format character, "
                      "or a lone surrogate")
    ptr = _route({"id": "0" * 12, "to": to, "head": text.strip(),
                  "sent": time.time() if now is None else now, "form": TEXT} | _by(by),
                 "line send", root=root, by=by)
    if "for" in ptr and _text_why(ptr["head"]) is not None:    # lr2 A2: the opening counts
        raise Refused(f"line send: --text is {_enc(ptr['head'])} bytes with its opening "
                      f"`{_opening(ptr['for'])}`, over {HEAD}")
    why = _ask(ptr)
    if why is not None:
        raise Refused(f"line send: the addressee's take would set it aside ({why})")
    return _wrote(root, ptr, "line send", wrote)


def _closed_ok(c) -> bool:
    return c is None or (isinstance(c, dict) and set(c) <= {"as", "note", "at"}
                         and c.get("as") in HOWS and isinstance(c.get("at"), (int, float))
                         and (c.get("note") is None or isinstance(c["note"], str)))


def _text_why_not(ptr: dict, name: str, to: str | None, printed: bool = False) -> str | None:
    """in5t R4: a pointer that holds `form`: a text line's when `form` is TEXT, it holds no
    `from`, `file` or `closes`, its head passes R3 and is its own `str.strip()`, so the head
    printed is the head stored, and its `to` is the taker's (`_whose`, with `printed`); else
    the why (lr1 N4)."""
    if ptr.get("form") != TEXT or {"from", "file", "closes"} & set(ptr) \
            or not set(TEXT_REQUIRED) <= set(ptr) or not _spelt(ptr):
        return NO_POINTER
    for k, t in TEXT_REQUIRED.items():
        if not isinstance(ptr[k], t) or isinstance(ptr[k], bool):
            return NO_POINTER
    if not ID.match(ptr["id"]) or ptr["id"] != name:
        return NO_POINTER
    if _bad(ptr["to"]) or not os.path.isabs(ptr["to"]) or os.path.normpath(ptr["to"]) != ptr["to"]:
        return NO_POINTER
    if _text_why(ptr["head"]) is not None or ptr["head"] != ptr["head"].strip() \
            or not _closed_ok(ptr.get("closed")):
        return NO_POINTER
    if to is not None and not _own(ptr, to, printed):
        return ELSEWHERE if _whose(ptr, to, printed) is False else WAIT   # F3: a fault waits
    return None


def _spelt(ptr: dict) -> bool:
    """lr2 A2: no `for`, or one spelt as an absolute, normal path no printed line breaks on.
    Its place is never read: the checkout it names may be gone by the take."""
    f = ptr.get("for", "/")
    return isinstance(f, str) and not _bad(f) and os.path.isabs(f) and os.path.normpath(f) == f


def _answers(ptr: dict) -> bool | None:
    """lr2 review 1, F1: whether the map, read now, names the pointer's `to` as the answerer of
    its `for`. The map alone is read, so a mapped checkout may be gone; None on its fault (lr3
    A5), which names none."""
    h, fault = _answerer(ptr["for"])
    return None if fault else h is not None and same(h, ptr["to"])


def _whose(ptr: dict, t: str, printed: bool = False) -> bool | None:
    """lr6 R2, review 1's F3: whether checkout `t` is the pointer's own: its `to`, or its `for`,
    spelt as a path, where the map, read now, names `to` as `for`'s answerer (`_answers`), the
    one pointer `_carry` moves into `t`'s box with its bytes as they were written. `for` alone
    widens no check: a `to` the map does not name is another checkout's. None where only the
    map's fault leaves it unsaid (lr3 A5): it waits. With `printed` (a printed folder), a `for`
    spelt as `t` is `t`'s whatever the map now says, judged at its take: no map's fault or
    dropped or moved row undoes a print (review 2, F1)."""
    if same(ptr["to"], t):
        return True
    f = ptr.get("for")
    if not (isinstance(f, str) and not _bad(f) and os.path.isabs(f)
            and os.path.normpath(f) == f and same(f, t)):
        return False
    return True if printed else _answers(ptr)


def _own(ptr: dict, t: str, printed: bool = False) -> bool:
    """Whether checkout `t` is the pointer's own (`_whose`); on the map's fault it is not."""
    return _whose(ptr, t, printed) is True


def _routed_back(ptr) -> bool:
    """A close-back the map routed: the one pointer whose check reads the map."""
    return isinstance(ptr, dict) and "closes" in ptr and "for" in ptr


def _metadata_error(ptr, name, to, printed):
    """Validate identity and fields for counts and IDs, without resolving the file."""
    if isinstance(ptr, dict) and "form" in ptr:          # in5t R4: a text line, or none
        return _text_why_not(ptr, name, to, printed)
    if not isinstance(ptr, dict) or not set(REQUIRED) <= set(ptr):
        return NO_POINTER
    for k, t in REQUIRED.items():
        if not isinstance(ptr[k], t) or isinstance(ptr[k], bool):
            return NO_POINTER
    if not ID.match(ptr["id"]) or ptr["id"] != name:
        return NO_POINTER
    for k in ("from", "to", "file"):
        if _bad(ptr[k]) or not os.path.isabs(ptr[k]) or os.path.normpath(ptr[k]) != ptr[k]:
            return NO_POINTER
    if not _spelt(ptr):
        return NO_POINTER
    if "closes" in ptr and not (isinstance(ptr["closes"], str) and ID.match(ptr["closes"])):
        return NO_POINTER
    if not _closed_ok(ptr.get("closed")):
        return NO_POINTER
    if to is not None and not _own(ptr, to, printed):
        return ELSEWHERE if _whose(ptr, to, printed) is False else WAIT   # F3: a fault waits
    return None


def _why_not(ptr, name: str, to: str | None, from_checkout: bool = True,
             printed: bool = False) -> str | None:
    """None when the fields are a pointer's (R5), else one of WHYS, or WAIT: each known key of
    its type (an unknown one is ignored, as every reader here ignores one, and never printed),
    `id` the file's name, no path holding a character `_breaks` names, `to` the taker's
    checkout by the box's key, `from` a checkout's top and no worktree (unless `from_checkout`
    is False: a close), `file` under `from`, or under `to` or `from` for a close-back (lr1 N2;
    lr2: or under its `for`, where the map names `to` as `for`'s answerer), or, rr5c R2, under
    that checkout's records folder where the resolver answers `out` for it; WAIT where only the
    resolver's answer could hold it and it gave none (lr1 N3), or the map's fault leaves a
    routed close-back's file unheld (lr3 A5). With `printed`, a routed close-back's file was
    judged at its take and is not asked again: no map's fault or dropped row undoes a print."""
    why = _metadata_error(ptr, name, to, printed)
    if why is not None or "form" in ptr:
        return why
    if from_checkout and (top(ptr["from"]) is None or not same(top(ptr["from"]), ptr["from"])):
        return GONE
    bases = (ptr["to"], ptr["from"]) if "closes" in ptr else (ptr["from"],)
    if _routed_back(ptr):
        if printed:
            return None
        answers = _answers(ptr)
        if answers:
            bases = (ptr["for"], *bases)        # lr2: a line back to a routed sender
        elif answers is None:                   # lr3 A5: the map's fault, so it waits
            return None if _held(ptr["file"], bases) else WAIT
    held = _held(ptr["file"], bases)
    return WAIT if held is None else None if held else OUTSIDE


def valid(ptr, name: str, to: str | None, from_checkout: bool = True,
          waits: bool = False, printed: bool = False) -> dict | None:
    """The pointer when its fields are a pointer's (`_why_not` is None), else None. With
    `waits` (`line list`, `close`) a pointer the resolver gave no answer for is one too: the
    take leaves it waiting, so every reader sees it waiting (lr1 review 1's F1). `printed`: in
    a folder only a take that printed it moves a pointer to (PRINTED)."""
    why = _why_not(ptr, name, to, from_checkout, printed)
    return ptr if why is None or (waits and why == WAIT) else None


def question(ptr, name: str, to: str | None, from_checkout: bool = True) -> str | None:
    """lr1 N3: the take's one question. None for a pointer the take prints; else one of WHYS
    (`too long to print` where its line cannot be made within the share), or WAIT where the
    resolver gave no answer. A `closed` field is the folder's matter, not asked here."""
    why = _why_not(ptr, name, to, from_checkout)
    if why is None and render(ptr) is None:
        return TOO_LONG
    return why


def notice(ptr) -> bool:
    """lr1 N1: a close-back or a text line, which asks for nothing and is never counted open."""
    return isinstance(ptr, dict) and (ptr.get("form") == TEXT or "closes" in ptr)


def _enc(text: str) -> int:
    return len(json.dumps(text)) - 2


def _cut(text: str, most: int, limit_bytes: int | None = None) -> str:
    """`text` cut at a character's end to `most` JSON-encoded bytes (and `limit_bytes` of
    UTF-8)."""
    kept, used, raw = [], 0, 0
    for ch in text:
        e, r = _enc(ch), len(ch.encode("utf-8", "surrogatepass"))
        if used + e > most or (limit_bytes is not None and raw + r > limit_bytes):
            break
        kept.append(ch)
        used, raw = used + e, raw + r
    return "".join(kept)


def head_of(ptr: dict) -> str:
    """The head as printed: its first line, cleaned, 120 UTF-8 bytes."""
    lines = ptr["head"].splitlines()
    return _cut(_clean(lines[0] if lines else "").strip(), 4 * HEAD, HEAD).strip()


def render(ptr: dict) -> str | None:
    """R5's line, made here, then checked whole (C2): one line by `splitlines`, no character
    `_breaks` names, within SHARE bytes encoded with its separator; else None."""
    lid = _clean(ptr["id"])
    frame = f"line {lid} from  ({LABEL}): ; whole: {SHOW} {lid}"
    name = NO_SENDER if ptr.get("form") == TEXT else _cut(_clean(spelling(ptr["from"])), NAME)
    room = SHARE - 4 - _enc(frame) - _enc(name)
    head = _cut(_clean(head_of(ptr)), room)
    line = f"line {lid} from {name} ({LABEL}): {head}; whole: {SHOW} {lid}"
    if len(line.splitlines()) != 1 or _bad(line) or _enc(line) + 4 > SHARE:
        return None
    return line


def taker(payload: dict, env) -> str | None:
    """Only the main session can take, including in a mapped checkout (lr6 R2)."""
    if payload.get("agent_id") or env.get("CLAUDE_SESSION_HELPER") == "1" \
            or child(env, payload.get("session_id")):
        return None
    return hook_checkout(payload, env)


def _oldest(d: Path, refused=None) -> list[Path]:
    """The pointer files of `d`, oldest first. An entry whose stat is refused is skipped alone
    (lr4 review 1, F1); it, or a `d` that cannot be listed, is added to the list `refused`."""
    found = []
    try:
        ps = [p for p in d.iterdir() if p.suffix == ".json" and not p.name.startswith(".")]
    except OSError as e:
        if refused is not None and not isinstance(e, FileNotFoundError):
            refused.append(d)
        return []
    for p in ps:
        try:
            st = os.stat(p)
        except OSError as e:                # a missing one that is no dead link moved meanwhile
            if refused is not None and (not isinstance(e, FileNotFoundError)
                                        or os.path.islink(p)):
                refused.append(p)
            continue
        if stat.S_ISREG(st.st_mode):
            found.append((st.st_mtime, p.name, p))
    return [p for _, _, p in sorted(found)]


def _move(p: Path, folder: Path) -> Path | None:
    """`p` renamed into `folder`, the one step a state change is; None when another step
    moved it first."""
    _mkdir(folder)
    dest = folder / p.name
    try:
        os.rename(p, dest)
    except OSError:
        return None
    return dest


def _take_move(p: Path, folder: Path, ptr, *, unreadable=False) -> Path | None:
    """Defer a reply until its publisher has finished linking it. A later hook
    can take it even if the publisher exits before cleaning up its temp file."""
    if not unreadable and not (isinstance(ptr, dict) and "closes" in ptr):
        return _move(p, folder)
    try:
        with _exclusive(p) as held:
            if not held or _exists(folder / p.name):
                return None
            # If the publisher finished during the read, allow a fresh take.
            # A persistently unreadable, unlocked hard link may go aside.
            if unreadable and (held.st_nlink == 1 or _load(p) is not None):
                return None
            return _move(p, folder)
    except OSError:
        return None


def _unseen(b: Path, lid: str, folder: str) -> bool:
    """line-shown: whether the line `lid` in the printed `folder` of the box `b` waits again: its
    mark is for that folder, its hook is over, and nobody opened it."""
    if folder not in (TAKEN, AGAIN):
        return False
    m = shown.read(b, lid)
    return m is not None and m.over and m.folder in (None, folder) \
        and not _opened(b / f"{lid}{OPENED}")


def _unseens(b: Path, ids=None) -> list:
    """The files of the box's lines that wait again, of those in `ids` where given. Reads alone;
    one listing where no mark is."""
    return [b / f / f"{lid}.json" for lid in (shown.names(b) if ids is None else ids)
            for f in (TAKEN, AGAIN)
            if os.path.lexists(b / f / f"{lid}.json") and _unseen(b, lid, f)]


def _waiting(b: Path, cuts=None) -> list:
    """The files of the box's waiting lines, with those that wait again (`cuts`), oldest first."""
    ps, cuts = _oldest(b), _unseens(b) if cuts is None else cuts
    if not cuts:
        return ps
    found = []
    for p in ps + cuts:
        with suppress(OSError):             # moved meanwhile
            found.append((os.stat(p).st_mtime, p.name, p))
    return [p for _, _, p in sorted(found)]


def unshow(root, checkout: str, lid: str) -> bool:
    """line-shown: the line `lid`, printed in `checkout`'s box, waits again, as a hook that was
    cut leaves it; False, with nothing changed, where it is not in a printed folder, or somebody
    opened it, closed it or is closing it. For a caller that knows its showing was in vain."""
    if not ID.match(lid or ""):
        return False
    b = box(root, checkout)
    try:
        for f in (TAKEN, AGAIN):
            p = b / f / f"{lid}.json"
            with _exclusive(p) as held:
                if not held:
                    continue
                ptr = _load(p)
                if not isinstance(ptr, dict) or "closed" in ptr or _exists(_mark(p, f)) \
                        or any(_exists(b / c / p.name) for c in (CLOSING, CLOSED)):
                    return False
                shown.give(b, lid, f)
                return True
    except (OSError, ValueError):
        pass
    return False


def _void(b: Path) -> list:
    """The marks that hold nothing go: of a hook that is over, where the line does not wait
    again. Under the line's own lock, so that no hook is writing a new one meanwhile; one whose
    line a close has claimed stays, since the close may put the line back. The ids listed."""
    ids = shown.names(b)
    for lid in ids:
        name = f"{lid}.json"
        try:
            m = shown.read(b, lid)
            if m is None or not m.over or _exists(b / CLOSING / name):
                continue
            f = next((f for f in OPEN if _exists(b / f / name)), None)
            if f is None:
                shown.drop(b, lid)
                continue
            with _exclusive(b / f / name) as held:
                if held and not _unseen(b, lid, f):
                    shown.drop(b, lid)
        except OSError:
            continue
    return ids


def _claim(b: Path, p: Path, dest: Path, ptr: dict, line: str) -> bool:
    """line-shown: the line `p` is this hook's to show from `dest`: its mark written, then `p`
    moved there, under the pointer's lock; one that waits again is in `dest` already. False where
    another hook shows it, or another step has it."""
    try:
        with _exclusive(p) as held:
            if not held:
                return False
            if p.parent == dest:
                if not _unseen(b, p.stem, dest.name):
                    return False
                shown.make(b, p.stem, dest.name, line)
                return True
            if "closes" in ptr and _exists(dest / p.name):
                return False
            m = shown.read(b, p.stem) if p.parent != b else None
            if m is not None and m.folder in (None, p.parent.name) \
                    and (not m.over or _unseen(b, p.stem, p.parent.name)):
                return False                # a replay of a line not shown yet
            shown.make(b, p.stem, dest.name, line)
            if _move(p, dest) is not None:
                return True
            shown.unmake()
    except BlockingIOError:
        # A close that puts the line back holds the lock until its claim is gone: the line waits
        # all the same. Where the move fails the mark stays: a second showing, never none.
        with suppress(OSError):
            if p.parent == b and "closes" not in ptr and _exists(b / CLOSING / p.name):
                shown.make(b, p.stem, dest.name, line)
                return _move(p, dest) is not None
    except OSError:
        pass
    return False


def _turn(b: Path, start: bool, named, cuts, waiting=True):
    """(a line's file, the folder it is shown from), in the order of the take; `cuts` wait again.
    With `waiting` False, only the second showings of a start."""
    def first(ps):
        return sorted(ps, key=lambda p: named is None or p.stem != named)
    if start:
        for p in first(_oldest(b / TAKEN)):
            yield p, b / AGAIN              # `_claim` leaves one that waits again to what follows
    if not waiting:
        return
    for p in first(_waiting(b, cuts)):
        yield p, b / TAKEN if p.parent == b else p.parent


def take(root, payload: dict, env, start: bool = False) -> str | None:
    """R3 to R6: one printed line, or None. At SessionStart a taken line not yet printed
    again goes first; then the oldest waiting one, or one whose hook was cut. Each pointer is read,
    then marked and claimed by a rename (`_claim`), and the hook takes the mark off. A pointer that is no
    pointer's goes aside, at most ASIDE_MOST a hook, and the next is tried. Before all that,
    in both folders, one not closed that this session sent (`by`) is passed over, unchecked. The
    waiting line an accepted Codex wake was offered for goes before an older one. A Codex start in
    a launch that opted in to wakes (`_agentik_replay_only`) shows second showings alone: Codex
    runs it before the prompt hook that judges a wake (live run 4, finding 1)."""
    t = taker(payload, env)
    if t is None:
        return None
    _carry(root, t, payload.get("session_id"))   # lr6 R2: its answerer's lines for it first
    b = box(root, t)
    if not b.is_dir():
        return None
    aside = 0
    codex = payload.get("_agentik_host") == "codex"
    named = payload.get("_agentik_line") if codex else None
    waiting = not (start and codex and payload.get("_agentik_replay_only") is True)
    for p, dest in _turn(b, start, named, _unseens(b, _void(b)), waiting):
        try:
            ptr = _load(p, taking=True)
        except BlockingIOError:
            continue
        except OSError:
            # Only a completed move consumes the set-aside allowance.
            if _take_move(p, b / ASIDE, None, unreadable=True) is None:
                continue
            aside += 1
            if aside >= ASIDE_MOST:
                return None
            continue
        by = isinstance(ptr, dict) and "closed" not in ptr and ptr.get("by") or None
        if isinstance(by, str) and by == payload.get("session_id"):
            continue                        # ln1 M1: its own, left as it is; `valid` is not asked
        why = _take_why(p, ptr, t)
        if why == WAIT or (dest == b / AGAIN and p.parent != dest and why == OUTSIDE
                           and _routed_back(ptr)):
            continue                        # lr1 N3: no answer, so it waits for a later hook
            #                                 (lr3 A5: or printed once and its row dropped)
        line = render(ptr) if why is None else None
        if line is not None:
            if _claim(b, p, dest, ptr, line):
                return line
            continue
        told = (b / ASIDE / p.name).exists()                # lr1 N4: no second for that line
        # lr2 A5: straight aside, never through `taken/`.
        if _take_move(p, b / ASIDE, ptr) is None:
            continue
        if not told:
            _report(root, ptr, p.stem, t, why or TOO_LONG)
        aside += 1
        if aside >= ASIDE_MOST:
            return None
    return None


def _for(ptr, name: str, t: str, sid=None) -> bool:
    """lr6 R2: a pointer of the file named `name` that `_carry` moves to `t`: well named, not
    closed, its `for` spelt as `t`'s path, and not sent (`by`) by the taking session `sid`, which
    R1 routed to the answerer since that session was `t`'s only live one (review 1, F2). A file that loads as no mapping (unparseable, past the
    read bound, unread, or gone to a racing session) is none (review 1, F1)."""
    if not isinstance(ptr, dict):
        return False
    f = ptr.get("for")
    return ID.match(name) is not None and ptr.get("id") == name and "closed" not in ptr \
        and isinstance(f, str) and not _bad(f) and os.path.isabs(f) \
        and os.path.normpath(f) == f and same(f, t) \
        and not (isinstance(sid, str) and sid and ptr.get("by") == sid)


def _transfer_receipt(hb: Path, tb: Path, lid: str) -> None:
    """Keep the transfer claim until the original receipt has reached its new box."""
    src, dest = (b / f"{lid}{OPENED}" for b in (hb, tb))
    if not _exists(src):
        return
    if not _opened(src):
        raise OSError("unreadable receipt")
    try:
        os.link(src, dest)
    except FileExistsError:
        if not _opened(dest):
            raise
    os.unlink(src)


def _link(src: Path, dest: Path) -> bool:
    """`src` linked at `dest`, never over a file there, and `src` unlinked; False where the
    link failed and `src` stays."""
    try:
        os.link(src, dest)
    except OSError:
        return False
    try:
        if src.parent.name == MOVING and dest.parent != src.parent.parent:
            _transfer_receipt(src.parent.parent, dest.parent, src.stem)
        os.unlink(src)
    except OSError:
        pass
    return True


def _exists(path: Path) -> bool:
    """Only a missing path establishes absence. Permission errors must propagate."""
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


@contextmanager
def _exclusive(path: Path):
    """Lock the pointer across renames and hard links, without creating a lock file.
    A lost race before the lock is acquired is no permission to act on a stale read."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        yield None
        return
    try:
        current = os.fstat(fd)
        if not stat.S_ISREG(current.st_mode):
            raise OSError("unexpected pointer type")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            held = os.path.samestat(current, path.lstat())
        except FileNotFoundError:
            held = False
        yield current if held else None
    finally:
        # A read-only lock has no writes to flush. Preserve the operation's
        # result or exception, and never retry a possibly reused descriptor.
        with suppress(OSError):
            os.close(fd)


def _transferred(claim: Path, hb: Path, tb: Path) -> Path | None:
    """A previous link may already have been taken, claimed or closed in either box.
    Check before even the sender-session fallback. A different waiting file at the
    target still gets the ordinary collision handling in _land."""
    for b in (hb, tb):
        for f in (*OPEN, ASIDE, CLOSING, CLOSED):
            p = b / f / claim.name
            if _exists(p) and (f or b == hb or os.path.samefile(p, claim)):
                return p
    return None


def _retire_transfer(claim: Path, hb: Path, tb: Path, ptr: dict) -> bool:
    """Find a surviving destination even if a hook took it during the link.
    An unrelated file in a later state blocks a second delivery without proving
    that the claim can be discarded."""
    previous = _transferred(claim, hb, tb)
    if previous is None:
        return False
    if os.path.samefile(claim, previous):
        if previous.parent in (tb, tb / TAKEN, tb / AGAIN, tb / CLOSING):
            _transfer_receipt(hb, tb, claim.stem)
        os.unlink(claim)
    elif previous.parent.name == CLOSED:
        closed = _load(previous)
        if (isinstance(closed, dict) and closed.get("closed")
                and _metadata_error(closed, claim.stem, None, True) is None
                and {k: v for k, v in closed.items() if k != "closed"} == ptr):
            if previous.parent.parent == tb:
                _transfer_receipt(hb, tb, claim.stem)
            os.unlink(claim)
    return True


def _land(claim: Path, hb: Path, tb: Path, t: str, sid=None) -> int:
    """lr6 R2: one claim in the answerer's `moving/` linked into `t`'s box, its `opened` marker
    with it; 1 where it moved. A claim whose id `t`'s box holds as another file, or any failed
    link, goes back to the answerer's waiting folder; one already linked there is dropped. A
    claim the taking session `sid` sent goes back too (review 1, F2), unless `t`'s box already
    holds that file, where another session's land was cut or is under way: it is dropped, so
    the line sits in one box (review 2, F2)."""
    ptr = _load(claim)
    if not _for(ptr, claim.stem, t):
        return 0                            # no claim of `_carry`'s: left as it is
    if _retire_transfer(claim, hb, tb, ptr):
        return 0
    if not _for(ptr, claim.stem, t, sid):
        _link(claim, hb / claim.name)       # F2: the answerer's, never over another
        return 0
    _mkdir(tb)
    dest = tb / claim.name
    if _link(claim, dest):
        return 1
    if not _retire_transfer(claim, hb, tb, ptr):
        _link(claim, hb / claim.name)       # back where it waited, never over another
    return 0


def _carry(root, t: str, sid=None) -> int:
    """lr6 R2: the pointers waiting in the box of `t`'s answerer by the map whose `for` is `t`,
    moved into `t`'s own box, oldest first; the count moved. Each is claimed by a rename into the
    answerer's `moving/`, so its take cannot print it meanwhile, then linked into `t`'s box by a
    link that never overwrites (`_land`); a claim a cut move left is landed first. Its bytes are
    never rewritten: `to` stays the answerer's, and `_own` reads it as `t`'s. Only the answerer's
    waiting folder is read: one taken or closed by the answerer stays its own, and so does one
    the taking session `sid` sent (review 1, F2); one the answerer opened but has not taken
    moves, its `opened` marker with it (review 1, note 2), and one it has taken stays, opened or not
    (n590). Never raises: a pointer whose move fails in any way is
    skipped alone, as `_oldest` skips an entry it cannot stat, so the take of `t`'s own box goes
    on (review 1, F1)."""
    try:
        h, fault = _answerer(t)
        if h is None or fault or same(h, t):
            return 0
        hb, tb = box(root, h), box(root, t)
        claims = _oldest(hb / MOVING)
        waiting = _oldest(hb)
    except Exception:                       # closed: a carry never fails the take
        return 0
    n = 0
    for p in claims + waiting:
        try:
            if not _for(_load(p), p.stem, t):
                continue
            with _exclusive(p) as held:
                if not held:
                    continue
                claim = p
                if p.parent == hb:
                    if not _for(_load(p), p.stem, t, sid) or any(
                            _exists(hb / f / p.name) for f in (MOVING, CLOSING, CLOSED)):
                        continue
                    claim = _move(p, hb / MOVING)
                if claim is not None:
                    n += _land(claim, hb, tb, t, sid)
        except Exception:                   # closed: this one alone is skipped
            continue
    return n


def _take_why(p: Path, ptr, t: str | None) -> str | None:
    """The take's question of the file `p` read as `ptr`: a file past the read bound is too
    long to print, one unread no pointer, and a closed one in an open folder no pointer."""
    if ptr is None:
        try:
            return TOO_LONG if os.stat(p).st_size > _SIDE else NO_POINTER
        except OSError:
            return NO_POINTER
    if isinstance(ptr, dict) and "closed" in ptr:
        return NO_POINTER
    return question(ptr, p.stem, t)


def _report(root, ptr, name: str, t: str, why: str) -> str | None:
    """lr1 N4: one text line to the checkout of a set-aside pointer's `from`, where its id and
    `from` are well formed and `from` is a checkout's top: `line <id> to <repo> was set aside
    (<why>)`, marked `tool` (it wakes no session), asked the take's question first. The box is
    the sender's checkout's, or its answerer's where the map names one (lr2 A2), the repo's
    name cut so the head with its opening is within HEAD. Never raises; its id."""
    try:
        if not isinstance(ptr, dict) or not ID.match(name) or ptr.get("id") != name:
            return None
        frm = ptr.get("from")
        if not isinstance(frm, str) or _bad(frm) or not os.path.isabs(frm) \
                or os.path.normpath(frm) != frm:
            return None
        to = top(frm)
        if to is None or not same(to, frm) or _bad(to):
            return None
        h = _answerer(to)[0]
        rest = f"line {name} to  was set aside ({why})"
        room = HEAD - _enc(rest) - (_enc(_opening(to)) if h is not None else 0)
        repo = _cut(_clean(spelling(t)), min(NAME, room)).strip() or "?"
        rep = {"id": _PLACE, "to": to, "head": f"line {name} to {repo} was set aside ({why})",
               "sent": time.time(), "form": TEXT, "tool": True}
        rep = _route(rep, "line take", say=False, root=root)
        if _ask(rep) is not None:
            return None
        return _new(root, rep, "line take")
    except (OSError, ValueError, Refused):
        return None


def _mark(p: Path, folder: str) -> Path:
    """lr3 A3: where the marker of the pointer file `p` is: beside the box's folders, so that no
    rename of the pointer moves it, under a name no reader of pointers lists."""
    return (p.parent.parent if folder else p.parent) / f"{p.stem}{OPENED}"


def _opened(path: Path) -> bool:
    """A receipt is an empty regular file, never a link or directory."""
    try:
        st = path.lstat()
        return stat.S_ISREG(st.st_mode) and st.st_size == 0
    except OSError:
        return False


def mark_opened(root, lid: str, here: str | None, by=None) -> str | None:
    """lr3 A3: `line show` run from the addressee's checkout by any process but the sender's
    session (`by`) marks the line opened, once; the pointer is not touched. A closed pointer,
    or one whose fields `show` withholds, gets no mark. Return an error only if an eligible
    receipt could not be recorded."""
    try:
        if here is None or not ID.match(lid or ""):
            return
        b = box(root, here)
        moved = False
        for f in OPEN:
            p = (b / f if f else b) / f"{lid}.json"
            ptr = _load(p)
            if _withheld(root, f, p, ptr) or "closed" in ptr or not _own(ptr, here) \
                    or (by and ptr.get("by") == by):
                continue
            marker = _mark(p, f)
            try:
                # _carry locks this same inode from claim through receipt
                # transfer. A receipt for a stale location must never succeed.
                with _exclusive(p) as held:
                    if not held or _load(p) != ptr:
                        moved = True
                        continue
                    os.close(os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            except OSError as e:
                # A concurrent show may already have written a valid receipt.
                if not _opened(marker):
                    return e.strerror or type(e).__name__
            return None
        if moved:
            return "pointer changed during receipt"
    except (OSError, ValueError):
        pass


def _state(folder: str, ptr: dict, opened: bool = False, unseen: bool = False) -> str:
    if folder == CLOSED:
        return f"closed as {(ptr.get('closed') or {}).get('as', '?')}"
    if opened:
        return "opened"                     # lr3 A3: past `taken`, which a hook's print is
    if unseen:
        return "waiting"                    # line-shown: the hook that took it was cut
    if folder in (TAKEN, AGAIN) and notice(ptr):
        return "printed"                    # lr1 N1: a notice is never counted open
    return {"": "waiting", MOVING: "waiting", TAKEN: "taken", AGAIN: "taken",
            ASIDE: "set aside"}[folder]          # a claim in `moving/` still waits (note 1)


def _all(root):
    """(folder, path, pointer or None) for each pointer file under the state root; a claim
    `_carry` left in an answerer's `moving/` is read with the rest (review 1, note 1)."""
    try:
        boxes = sorted(p for p in (Path(root) / DIR).iterdir() if p.is_dir())
    except OSError:
        return
    for b in boxes:
        for f in (*OPEN, MOVING, CLOSED, ASIDE):
            for p in _oldest(b / f if f else b):
                ptr = _load(p)
                if f == MOVING and isinstance(ptr, dict) and "for" in ptr and _spelt(ptr):
                    try:
                        if _transferred(p, b, box(root, ptr["for"])) is not None:
                            continue
                    except OSError:
                        pass
                yield f, p, ptr


def _aged(state: str, p: Path, ptr: dict, now: float) -> dict:
    """lr3 A3: the age of one that is open, as it is printed; nothing for another state."""
    from . import mod
    at = _sent_at(p, ptr, now) if state in ("waiting", "taken", "opened") else None
    return {} if at is None else {"age": mod._ago(max(0.0, now - at))}


def _item(f: str, p: Path, ptr) -> dict:
    ok = valid(ptr, p.stem, None, from_checkout=False, waits=True,
               printed=f in PRINTED) if f != ASIDE else None
    if ok is None:
        return {"id": _cut(_clean(p.stem), 64), "state": "set aside"}
    c = ok.get("closed")
    st = _state(f, ok, _opened(_mark(p, f)), _unseen(p.parent.parent, p.stem, f))
    return {"id": ok["id"], "state": st, **_aged(st, p, ok, time.time()),
            "from": ok.get("from"), "to": ok["to"],
            "file": ok.get("file"), "head": head_of(ok), "sent": ok["sent"],
            "closes": ok.get("closes"), **({"for": ok["for"]} if "for" in ok else {}),
            "closed": None if c is None else {"as": c["as"], "note": c.get("note"),
                                              "at": c["at"]}}


def listing(root, t: str) -> dict:
    """R2: the lines addressed to checkout `t`, and the lines it sent, oldest first."""
    mine = box(root, t)
    to, sent = [], []
    for f, p, ptr in _all(root):
        if p.parent in (mine, mine / f):
            to.append(_item(f, p, ptr))
        elif isinstance(ptr, dict) and isinstance(ptr.get("from"), str) \
                and not _bad(ptr["from"]) and os.path.isabs(ptr["from"]) \
                and same(ptr["from"], t):
            it = _item(f, p, ptr)
            if f == ASIDE or it["state"] != "set aside":     # lr1 N4: a set-aside row shows
                sent.append(it)
    # A stranded scan deliberately omits notices. Expose only the ID of an
    # unmatched claim here, without making it a request, receipt or eligible source.
    visible = {item["id"] for item in to}
    for p in _oldest(mine / CLOSING):
        if ID.match(p.stem) and p.stem not in visible:
            to.append({"id": p.stem, "state": "closure unconfirmed"})
    return {"checkout": t, "to": to, "sent": sent}


def _aside_why(root, f: str, p: Path, ptr) -> str:
    """lr3 A3: a set-aside pointer's why, the take's question asked again of its own box."""
    why = _take_why(p, ptr, None)
    where = p.parent.parent if f else p.parent
    if isinstance(ptr, dict) and why not in (NO_POINTER, TOO_LONG) \
            and box(root, ptr["to"]) != where \
            and not ("for" in ptr and _spelt(ptr) and box(root, ptr["for"]) == where
                     and _answers(ptr) is not False):     # lr6 R2: moved to its `for` (F3)
        return ELSEWHERE
    return why if why in WHYS else "a take would not set it aside now"


def _withheld(root, f: str, p: Path, ptr) -> bool:
    """lr3 A3, review 1's F3: whether `show` keeps a pointer's fields back: one in `aside/`, one
    not yet printed that a take would set aside, and in a printed folder one whose fields are no
    pointer's. A printed or closed one was judged at its take; what its sender's checkout is now
    is not asked."""
    if f in PRINTED:
        return _why_not(ptr, p.stem, None, from_checkout=False, printed=True) == NO_POINTER
    return f == ASIDE or _aside_why(root, f, p, ptr) in WHYS


def show(root, lid: str) -> dict | None:
    """R2: the pointer whole, with its folder's state and, open, its age, or None. lr3 A3: of
    one `_withheld`, its id, its state as `list` gives it and its why, and none of its fields;
    it hides no good pointer of the same id."""
    if not ID.match(lid or ""):
        return None
    aside = None
    for f, p, ptr in _all(root):
        if p.stem != lid:
            continue
        if not _withheld(root, f, p, ptr):
            st = _state(f, ptr, _opened(_mark(p, f)), _unseen(p.parent.parent, p.stem, f))
            return {"state": st, **_aged(st, p, ptr, time.time()), "pointer": ptr}
        aside = aside or (f, p, ptr)
    return None if aside is None else {"id": lid, "state": _item(*aside)["state"],
                                       "why": _aside_why(root, *aside)}


def _request(ptr, name: str) -> bool:
    """lr3 A4: a file's pointer by its fields alone, no close-back and not closed; the resolver
    is not asked, since a count is made in a hook."""
    return isinstance(ptr, dict) and not notice(ptr) and "form" not in ptr \
        and "closed" not in ptr and all(
            isinstance(ptr.get(k), v) and not isinstance(ptr.get(k), bool)
            for k, v in REQUIRED.items()) and ptr["id"] == name and os.path.isabs(ptr["to"])


def open_here(root, t: str, sid=None, now=None) -> dict:
    """lr3 A4 (design/42 item 9): checkout `t`'s box counted: `open`, its requests not closed in
    any folder; `oldest`, the oldest one's age in seconds or None; `aside`, its pointers set
    aside. One that the session `sid` sent is not counted."""
    now = time.time() if now is None else now
    b, n, oldest, aside = box(root, t), 0, None, 0
    for f in (*OPEN, ASIDE):
        for p in _oldest(b / f if f else b):
            ptr = _load(p)
            if sid and isinstance(ptr, dict) and ptr.get("by") == sid:
                continue
            if f == ASIDE:
                aside += 1
            elif _request(ptr, p.stem) and _own(ptr, t):
                n += 1
                at = _sent_at(p, ptr, now)
                age = None if at is None else max(0.0, now - at)
                oldest = max((a for a in (oldest, age) if a is not None), default=None)
    return {"open": n, "oldest": oldest, "aside": aside}


def count_line(got: dict) -> str | None:
    """lr3 A4: `open_here`'s one line within the hook's share, None at a count of nothing."""
    from . import mod
    if not got["open"] and not got["aside"]:
        return None
    return _cut(f"lines: {got['open']} requests open here"
                + (f", the oldest {mod._ago(got['oldest'])}" if got["oldest"] is not None else "")
                + (f", {got['aside']} set aside" if got["aside"] else "") + f": {LIST}", SHARE - 4)


def _check_close(b: Path, name: str) -> None:
    """A claim alone carries neither a disposition nor the original folder."""
    record = b / CLOSED / name
    lid = record.stem
    if _exists(record):
        ptr = _load(record)
        if (isinstance(ptr, dict) and ptr.get("closed")
                and _metadata_error(ptr, lid, None, True) is None):
            raise Refused(f"line close: {lid} is already closed")
        raise Refused(f"line close: {lid} has an unreadable closure, inspect {LIST} --closed")
    if _exists(b / CLOSING / name):
        raise Refused(f"line close: {lid} has an unresolved claim, inspect {LIST} --closed "
                      "in the receiving checkout before any further action")


def _release_claim(claim: Path, held: os.stat_result) -> None:
    if not os.path.samestat(held, claim.lstat()):
        raise OSError("claim changed")
    os.unlink(claim)


def _rollback(src: Path, claim: Path, record: Path, held: os.stat_result) -> None:
    """Restore only our own pointer, without replacing any intervening file."""
    try:
        if not _exists(record) and os.path.samestat(held, claim.lstat()):
            os.link(claim, src)
            _release_claim(claim, held)
            return
    except OSError:
        pass
    raise Refused(f"line close: {src.stem} publication or recovery uncertain, inspect "
                  f"{LIST} --closed in the receiving checkout before any further action")


def _publish(src: Path, claim: Path, record: Path, data: bytes, held: os.stat_result) -> bool:
    """Publish once under the pointer lock. Return whether both names were cleaned up."""
    tmp = record.parent / f".{src.stem}.{secrets.token_hex(8)}.tmp"
    created = False
    clean = True
    try:
        _mkdir(record.parent)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        created = True
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        if not os.path.samestat(held, claim.lstat()):
            raise OSError("claim changed")
        os.link(tmp, record)
    except OSError:
        _rollback(src, claim, record, held)
        raise Refused(f"line close: {src.stem} publication failed, pointer restored. "
                      "Check state directory permissions and free space before retrying.")
    finally:
        if created:
            try:
                os.unlink(tmp)
            except OSError:
                clean = False
    try:
        _release_claim(claim, held)
    except OSError:
        clean = False
    return clean


def _reply(root, lid, how, back, why, clean):
    """The record is final even if creating a reply or cleaning up a link fails."""
    problem = f"line close: {lid} closed as {how}"
    check = f"verify with {LIST} --closed --json by matching closes to {lid}"
    if back is None:
        if clean:
            return None, why
        raise Refused(f"{problem}, cleanup failed. No reply intended. Inspect {LIST} --closed")
    try:
        reply = _new(root, back, "line close")
    except _Published as exc:
        reply, clean = exc.lid, False
    except (OSError, Refused):
        raise Refused(f"{problem}, reply delivery unconfirmed. {check}")
    if not clean:
        raise Refused(f"{problem}, reply {reply} published, cleanup failed. {check}")
    return reply, None


def close(root, t: str, lid: str, how: str, note=None, now=None, by=None) -> tuple:
    """R7: validate before claiming. Only an open file can start a close. Check a
    remaining claim under the same lock to distinguish busy from interrupted."""
    verb = "line close"
    if how not in HOWS:
        raise Refused(f"{verb}: --as is one of {', '.join(HOWS)}")
    if note is not None:
        n = len(note.encode("utf-8", "surrogatepass"))
        if _bad(note):
            raise Refused(f"{verb}: --note holds a line break, a control or format character, "
                          "or a lone surrogate")
        if n > NOTE:
            raise Refused(f"{verb}: --note is {n} bytes, over {NOTE}")
    if not ID.match(lid or ""):
        raise Refused(f"{verb}: {_cut(_clean(str(lid)), 64)} is no line id")
    b = box(root, t)
    now = time.time() if now is None else now
    name = f"{lid}.json"
    try:
        for f in (*OPEN, CLOSING):
            src = b / f / name
            with _exclusive(src) as held:
                if not held:
                    continue
                _check_close(b, name)
                if f == CLOSING:
                    continue
                result = _close_open(root, t, b, src, f, held, how, note, now, by)
                if result is not None:
                    return result
        _check_close(b, name)
    except BlockingIOError:
        raise Refused(f"{verb}: {lid} operation in progress, check {LIST} --closed")
    except OSError as exc:
        raise Refused(f"{verb}: cannot access or claim {lid} ({type(exc).__name__}). "
                      "Check state directory permissions and free space.")
    raise Refused(f"{verb}: {lid} is not addressed to this checkout, {t}")


def _close_open(root, t, b, src, f, held, how, note, now, by):
    verb, lid = "line close", src.stem
    try:
        ptr = _load(src, strict_io=True)
    except FileNotFoundError:
        if not _exists(src):
            return None
        raise
    ok = valid(ptr, lid, t, from_checkout=False, waits=True, printed=f in PRINTED)
    if ok is not None and "closed" not in ok:
        if "closes" in ok and note is not None:         # lr1 N1: a notice asks nothing
            raise Refused(f"{verb}: {lid} is a close-back, a notice that asks for nothing, "
                          "and takes no --note; to say more, send a line: "
                          "agentik session line send")
        data = _pack(dict(ok, closed={"as": how, "note": note, "at": now}), verb)
        if ok.get("form") == TEXT:                      # in5t R6: no sender, no line back
            why = "a text line names no sender"
        elif "closes" in ok:
            why = "a close-back is a notice; no line goes back"
        elif top(ok["from"]) is None or not same(top(ok["from"]), ok["from"]):
            why = f"{ok['from']} is no checkout's top"
        else:
            why = None
        back = None if why else _pointer(
            ok["from"], t, ok["file"], f"line {lid} closed as {how}"
            + (f": {note}" if note else ""), closes=lid, now=now)
        if back is not None:
            back = _route(back | _by(by), verb, root=root, by=by)  # lr2 A2, lr6 R1
            try:
                _pack(back, verb)
                asked = _ask(back)                      # lr1 N3: the take's question
            except Refused:                             # lr2 A4: over the bound, closed
                asked = TOO_LONG
            if asked is not None:
                back, why = None, f"the line back would be set aside ({asked})"
        if "for" in ok:
            for key in ("to", "for"):
                peer = box(root, ok[key])
                if peer != b:
                    _check_close(peer, src.name)
                    if any(_exists(peer / folder / src.name) for folder in OPEN):
                        raise Refused(f"{verb}: {lid} in two boxes, inspect {LIST} --closed")
            # A transfer can be interrupted just after linking the pointer. Recover
            # the receipt under that same pointer lock before publishing its close.
            home = box(root, ok["to"])
            moving = home / MOVING / src.name
            if home != b and _exists(moving):
                try:
                    if os.path.samefile(src, moving):
                        _transfer_receipt(home, b, lid)
                except FileNotFoundError:
                    if not _exists(src):
                        return None
                    raise
    claim = b / CLOSING / src.name
    _mkdir(claim.parent)
    try:
        if not os.path.samestat(held, src.lstat()) or _exists(claim):
            raise Refused(f"{verb}: {lid} changed, inspect {LIST} --closed")
        os.rename(src, claim)
    except FileNotFoundError:
        if _exists(src):
            raise
        return None                         # a hook took it, try the next folder
    if ok is None or "closed" in ok:
        _move(claim, b / ASIDE)
        raise Refused(f"{verb}: {lid} is not a pointer; set aside")
    clean = _publish(src, claim, b / CLOSED / src.name, data, held)
    return _reply(root, lid, how, back, why, clean)


def _sent_at(p: Path, ptr, now: float) -> float | None:
    """A pointer's `sent` where 0 <= sent <= now, compared before any conversion to a float (an
    integer past one's range raises there); else its file's time (lr1 N4, its review 1's F2; lr3
    review 1's F2): no `sent` out of that span is trusted."""
    at = ptr.get("sent") if isinstance(ptr, dict) else None
    if isinstance(at, (int, float)) and not isinstance(at, bool) and 0 <= at <= now:
        return at
    try:
        return p.stat().st_mtime
    except OSError:
        return None


def _drop(p: Path, folder: str) -> None:
    """The prune's unlink: a pointer, then its marker (lr3 A3)."""
    for f in (p, _mark(p, folder)):
        try:
            os.unlink(f)
        except OSError:
            pass


def _claimed(root, b: Path, p: Path, ptr) -> bool:
    """Pruning the last evidence of a delivered notice can replay an old transfer."""
    try:
        if _exists(b / CLOSING / p.name):
            return True
        if (isinstance(ptr, dict) and "for" in ptr and _spelt(ptr)
                and isinstance(ptr.get("to"), str)):
            return _exists(box(root, ptr["to"]) / MOVING / p.name)
    except (OSError, ValueError):
        return True
    return False


def prune(root, now: float) -> None:
    """R8: a closed pointer whose close is older than KEEP leaves; lr1 N1 and N4: so does a
    printed notice (`taken/`, `again/`) and a set-aside pointer sent longer ago than KEEP, by
    `_sent_at`, which reads a close's `at` too (sw11b n646: one outside 0 to now is its file's
    time). A waiting pointer never leaves, nor an open request. A symlinked `lines/`, box or
    folder is passed over (C6), each folder alone. line-shown: a mark that no open line stands
    behind goes."""
    top_dir = Path(root) / DIR
    if os.path.islink(top_dir):
        return
    try:
        boxes = [p for p in top_dir.iterdir() if not os.path.islink(p) and p.is_dir()]
    except OSError:
        return
    from . import waiter
    for b in boxes:
        waiter.prune(b, now)                # lr5 A3: the records of wakes
        for p in ([] if os.path.islink(b / CLOSED) else _oldest(b / CLOSED)):
            ptr = _load(p)
            c = ptr.get("closed") if isinstance(ptr, dict) else None
            at = c.get("at") if isinstance(c, dict) else None
            if not isinstance(at, (int, float)) or isinstance(at, bool):
                continue
            at = _sent_at(p, {"sent": at}, now)     # sw11b n646: `sent`'s guard, no overflow
            if at is not None and now - at > KEEP and not _claimed(root, b, p, ptr):
                _drop(p, CLOSED)
        for f in (TAKEN, AGAIN, ASIDE):
            if os.path.islink(b / f):
                continue
            for p in _oldest(b / f):
                ptr = _load(p)
                if f != ASIDE and (not notice(ptr) or _unseen(b, p.stem, f)):
                    continue                # line-shown: one that waits again never leaves
                at = _sent_at(p, ptr, now)
                if at is not None and now - at > KEEP and not _claimed(root, b, p, ptr):
                    _drop(p, f)
        if not os.path.islink(b / shown.DIR):
            _void(b)
            shown.litter(b, now, KEEP)
