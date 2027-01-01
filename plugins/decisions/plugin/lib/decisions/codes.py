"""Row qa4-terminal-challenge-hardening: the one-time code of `accept` and `render --repair`,
minted by a helper the owner runs at a terminal of their own (step 2), used by `--code` (step 3).

The helper, `agentik decisions challenge accept LEDGER:N[,N...]...` or `agentik decisions
challenge repair [--ledger L] [--into P]`, refuses before any code is made unless eg5 R1's three
checks pass: check 1 (`batchaccept.in_session`), then, the terminal open, checks 2 and 3
(`terminal.person_refusal`). It runs the preview itself and writes it, with its digest, to
`/dev/tty`; then it writes the record, then the code, to `/dev/tty` alone (spec 15.14: never
stdout or stderr). Stdout gets one line naming the action, the digest's first 12 characters and
the life, never the code.

The record, the interim form of hq ADR 138's `state.db` that Step 2's import replaces: one file
per record in `<machine state folder>/code-records` (`~/.local/state/agentik`, the home read
from the user database), a folder of `0700` this user owns, each file made `O_CREAT|O_EXCL` and
`0600`: a random salt, `sha256(salt + code)`, the action (`accept`, `render --repair`), the
digest it binds and its expiry, `LIFE` seconds on (spec 15.13's at most 30 minutes). A
sandboxed worker's settings deny it reads and writes there (hq ADR 136). The claim is ADR 136's:
this stops drift and a sandboxed worker, not a hostile unsandboxed process of the user, and a
window an agent opens through a terminal application's own interface passes all three checks
(a residual risk, the owner's question Q-qa4-2).

Use (`take`, step 3): under the records lock the run finds an unexpired record for its action
and digest whose hash matches the code, compared in constant time; a wrong code burns nothing.
The record is burned by the `unlink` whose success is the use, after the journal's commit
marker is fsynced and before the first file is written (spec 15.16, 15.17).
"""

import hashlib
import json
import os
import secrets
import stat
import time

from . import common
from .common import Refusal

__all__ = ["HOST", "LIFE", "CODE_RECORDS", "folder", "mint", "take", "cmd_challenge"]

SCHEMA = "agentik.decisions.code/1"
CODE_RECORDS = os.path.join(".local", "state", "agentik", "code-records")
LIFE = 300                                   # seconds: "a few minutes"; 15.13 allows 30
ACTIONS = {"accept": "accept", "repair": "render --repair"}
NAMES = {value: key for key, value in ACTIONS.items()}
RECORD_CAP = 4096


def _home():
    import pwd
    return pwd.getpwuid(os.getuid()).pw_dir


def _open_person_tty():
    """`/dev/tty`, judged by eg5 R1's checks 2 and 3 before it is returned; `Attached` where
    it is no terminal of a person's own."""
    from . import batchaccept, terminal
    term = open("/dev/tty", "r+b", buffering=0)
    try:
        why = terminal.person_refusal(term)
    except BaseException:
        term.close()
        raise
    if why is not None:
        term.close()
        raise batchaccept.Attached(why)
    return term


# the helper's lookups, each replaced by a test
HOST = {"home": _home, "now": time.time, "tty": _open_person_tty}


def folder(make=False):
    """The record folder; with `make`, made `0700` where absent. A Refusal where it is a link,
    no folder, not this user's, or open to others."""
    path = os.path.join(HOST["home"](), CODE_RECORDS)
    if make:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:
            pass
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() \
            or info.st_mode & 0o077:
        raise Refusal("the code record folder %s is not a folder of mode 0700 that this user "
                      "owns; nothing written" % path)
    return path


def _hash(salt, code):
    return hashlib.sha256(salt + code.encode("ascii")).hexdigest()


def mint(action, digest_):
    """A fresh code for `action` and `digest_`, its record written first; the code."""
    from .batchaccept import CODE_CHARS, CODE_LEN
    home = folder(make=True)
    code = "".join(secrets.choice(CODE_CHARS) for _ in range(CODE_LEN))
    salt = secrets.token_bytes(16)
    record = {"schema": SCHEMA, "action": action, "digest": digest_, "salt": salt.hex(),
              "hash": _hash(salt, code), "expires": HOST["now"]() + LIFE}
    name = "%s.%s.json" % (NAMES[action], secrets.token_hex(8))
    fd = os.open(os.path.join(home, name),
                 os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True))
        handle.flush()
        os.fsync(handle.fileno())
    return code


def _preview_accept(args, shown):
    """The batch `accept`'s preview, as `accept --preview` prints it; its digest."""
    from . import batchaccept
    targets = list(args.targets)
    resolved = batchaccept._resolved(targets, os.getcwd())
    planned = batchaccept._plan(resolved, common.today_iso())
    batchaccept._show(planned, shown, shown)
    return batchaccept.digest(planned)


def _preview_repair(args, shown):
    """`render --repair`'s journal, its sha256 and the files it changes; a Refusal where there
    is nothing a code would confirm."""
    from . import format2, recover
    from .common import records_of
    path = format2.located(getattr(args, "ledger", None), os.getcwd(), refuse=True)
    if path is None:
        raise Refusal("challenge: repair serves a format-2 ledger, and none is found here; "
                      "nothing written")
    home = records_of(os.path.dirname(os.path.abspath(path)), "render", write=False)
    into = getattr(args, "into", None)
    found = recover.examine(home, format2.journal_bounds(path, home, into))
    if found is None or not found.changed:
        raise Refusal("challenge: %s changes no file, so it takes no code; nothing written"
                      % ("there is no stopped write, and render --repair"
                         if found is None else "the stopped write's repair"))
    shown.write("render --repair completes the stopped write of the journal %s, which "
                "changes:\n" % found.shown)
    for name in found.changed:
        shown.write("  %s\n" % name)
    return found.sha256


def cmd_challenge(args, out, err):
    """Step 2: the helper; see the module's text."""
    import io
    from . import batchaccept
    action = ACTIONS[args.action]
    if args.action == "accept":
        bad = [str(t) for t in args.targets if not isinstance(t, batchaccept.Target)]
        if not args.targets or bad:
            raise Refusal("challenge: accept takes the batch's targets, LEDGER:N[,N...]%s; "
                          "nothing written" % (" (not %s)" % ", ".join(bad) if bad else ""))
    elif args.targets:
        raise Refusal("challenge: repair takes no targets (%s); nothing written"
                      % ", ".join(str(t) for t in args.targets))
    rule = "challenge: a code is made only at a terminal of your own"
    why = batchaccept.in_session(batchaccept.HOST["env"](), batchaccept.HOST["ancestors"])
    if why is not None:
        raise Refusal("%s, and this runs inside an agent's session (%s); nothing written"
                      % (rule, why))
    try:
        term = HOST["tty"]()
    except batchaccept.Attached as exc:
        raise Refusal("%s, and this terminal is not one of your own (%s); nothing written"
                      % (rule, exc)) from exc
    except OSError as exc:
        raise Refusal("%s, and there is no terminal (/dev/tty: %s); nothing written"
                      % (rule, exc.strerror or exc)) from exc
    with term:
        shown = io.StringIO()
        if args.action == "accept":
            digest_ = _preview_accept(args, shown)
            shown.write("batch: sha256 %s\n" % digest_)
        else:
            digest_ = _preview_repair(args, shown)
            shown.write("journal: sha256 %s\n" % digest_)
        term.write(shown.getvalue().encode("utf-8", "replace"))
        code = mint(action, digest_)
        term.write(("challenge: the code for %s sha256 %s is %s; it is good once, for %d "
                    "minutes\n" % (action, digest_[:batchaccept.SHOWN], code, LIFE // 60))
                   .encode("utf-8"))
    out.write("challenge: a code for %s sha256 %s is shown at the terminal alone; it expires "
              "in %d minutes; pass it to the run as --code\n"
              % (action, digest_[:batchaccept.SHOWN], LIFE // 60))
    return 0


class Burn:
    """The use of one record: `burn()` removes it, and its `unlink`'s success is the use; a
    Refusal where another run used it first."""

    def __init__(self, path, verb):
        self.path, self.verb = path, verb

    def __call__(self):
        try:
            os.unlink(self.path)
        except FileNotFoundError:
            raise Refusal("%s: the code was used by another run first; nothing written"
                          % self.verb) from None


def _record(path):
    """The record at `path`, read with no link followed, or None where it is no record."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            return None
        raw = os.read(fd, RECORD_CAP + 1)
    finally:
        os.close(fd)
    try:
        record = json.loads(raw.decode("utf-8")) if len(raw) <= RECORD_CAP else None
        salt = bytes.fromhex(record["salt"])
        float(record["expires"])
        if record.get("schema") != SCHEMA or not isinstance(record["hash"], str):
            return None
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    record["salt"] = salt
    return record


def take(action, digest_, code):
    """Step 3, run under the records lock: the `Burn` of the unexpired record of `action` and
    `digest_` whose hash is `code`'s, compared in constant time; else a Refusal, and nothing
    burned (a wrong code burns nothing)."""
    verb = action
    said = ("%s: the code is not one `agentik decisions challenge` made for this %s sha256 "
            "%s, or it has expired or been used; nothing written"
            % (verb, "batch" if action == "accept" else "journal", digest_[:12]))
    home = folder()
    if home is None:
        raise Refusal(said)
    typed = code.strip().encode("ascii", "replace").decode("ascii")
    now = HOST["now"]()
    for name in sorted(os.listdir(home)):
        if not name.startswith(NAMES[action] + "."):
            continue
        path = os.path.join(home, name)
        record = _record(path)
        if record is None or record.get("action") != action \
                or not secrets.compare_digest(str(record.get("digest")), digest_) \
                or float(record["expires"]) <= now:
            continue
        if secrets.compare_digest(_hash(record["salt"], typed), record["hash"]):
            return Burn(path, verb)
    raise Refusal(said)
