"""`accept LEDGER:N[,N...]...`: one batch over the drafts of several format-2 ledgers (row
dc2-batch-accept-fold).

R1: each target is a ledger's file, as `--ledger` takes it, a colon, and its draft numbers;
the batch form takes no bare number, no `--ledger` and no `--source`. R2: `--preview` prints
each ledger's batch as `accept --preview` prints one, in the order given, then one line
`batch: sha256 <hex>` (`digest`); one ledger's refusal refuses the batch. Two targets that
name one ledger, or two ledgers kept in one records folder, are refused before any lock is
taken, since `_lock` is the records folder's lock (hq 2026-12-15-5).

R3: without `--preview` the batch is written only on a code typed at the terminal device
(`TerminalChallenge`): refused at once where an agent's variable is set or an ancestor process
is an agent, as the session plugin's `gatesconfirm` defines them (its eg5 R1 check 1, copied
here, since no plugin imports another's module), and, once the terminal is open, where a live
agent process is attached to it (check 2, spec 15.11, `decisions.terminal`, qa4 step 1), or
where it is not shown to be a person's terminal session (check 3, spec 19.1, which replaces 15.12:
the helper's function, so a terminal multiplexer, `screen` or an editor's terminal panel is
refused with a line saying to run it in a plain terminal window); else a code of six characters drawn fresh from `secrets` goes to `/dev/tty` alone, never stdout or
stderr, and one typed line confirms. This guards against drift in a session an agent drives,
not against a hostile process of the same user. R4: the write path calls one authorizer, once,
with the digest computed again under every lock; `batch_code`, hq ADR 138's one-time code of a
question batch, is the second authorizer, and refuses until Step 2's state store holds codes.
No variable or stdin stands in for either. qa4 step 3 amends R4: `--code CODE` picks
`batch_code`, spec 15.13's batch code, made by the helper `agentik decisions challenge` and
checked against its record (`decisions.codes`), the interim form of Step 2's state store; the
code is checked under every lock, and burned after the first ledger's journal and commit marker
are fsynced and before its first file is written (spec 15.16, 15.17); a wrong code burns
nothing.
"""

import argparse
import contextlib
import hashlib
import os
import secrets
import subprocess

from . import adrlog, format2, recover
from . import common
from .common import PartWritten, Refusal, commit_texts, read_text, records_of
from .ledger import display, format_of, where

__all__ = ["Target", "accept_arg", "is_batch", "digest", "cmd_accept_batch"]

VERB = "accept"
SEP = ":"
LOG_KIND, DRAFT_KIND = "log", "draft"
# R3, from gatesconfirm (eg5 R1 check 1, R8, R13): an agent's variables and process names
SESSION_MARKERS = ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "AGENTIK_DRIVER", "AGENTIK_ROLE")
AGENT_FAMILIES = ("CLAUDE_", "ANTIGRAVITY_", "GEMINI_", "AUGMENT_", "CODEX_")
# s1-codex-owner-confirm R5: an agent's own config folder, which the owner's shell sets;
# s2-session-owner-tmpdir: Claude Code's temp folder, which the owner's login shell exports
OWNER_NAMES = ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_TMPDIR", "CODEX_HOME")
AGENTS = ("claude", "agy", "antigravity", "auggie", "codex")
PS = "/bin/ps"                              # by full path: no PATH entry chooses it
WALL = 10.0                                 # seconds for the one ps call
CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"    # no 0, O, 1 or I to misread
CODE_LEN = 6
ANSWER_CAP = 1024
SHOWN = 12                                  # R5: the digest's characters a source names


class Target:
    """One `LEDGER:N[,N...]` word: `word` as typed, `ledger` before the last colon,
    `numbers` after it."""

    def __init__(self, word, ledger, numbers):
        self.word, self.ledger, self.numbers = word, ledger, numbers

    def __repr__(self):
        return "Target(%r)" % self.word


def accept_arg(text):
    """R1: `accept`'s word: a draft number as an int, as before; a word with a colon, a
    Target. argparse makes the error its usage error, exit 2."""
    if SEP not in text:
        try:
            return int(text)
        except ValueError:
            raise argparse.ArgumentTypeError("invalid int value: %r" % text)
    ledger, _sep, listed = text.rpartition(SEP)
    numbers = []
    for part in listed.split(","):
        if not part.isdigit() or not part.isascii() or int(part) < 1:
            raise argparse.ArgumentTypeError(
                "%r: a target is LEDGER:N[,N...], each N a draft's number" % text)
        numbers.append(int(part))
    if not ledger:
        raise argparse.ArgumentTypeError(
            "%r: a target names its ledger's file before the colon" % text)
    return Target(text, ledger, numbers)


def is_batch(args):
    """True when `accept`'s words hold a target."""
    return any(isinstance(word, Target) for word in getattr(args, "numbers", ()) or ())


def _targets(args):
    """R1: the targets, or a Refusal for a bare number beside one, `--ledger` or `--source`."""
    bare = [str(word) for word in args.numbers if not isinstance(word, Target)]
    if bare:
        raise Refusal("accept: the batch form takes targets alone, LEDGER:N[,N...]; the bare "
                      "number %s names no ledger; nothing written" % ", ".join(bare))
    for flag, value in (("--ledger", getattr(args, "ledger", None)),
                        ("--source", getattr(args, "source", None))):
        if value is not None:
            raise Refusal("accept: the batch form takes no %s: each target names its ledger, "
                          "and the code typed at the terminal is the source; nothing written"
                          % flag)
    return list(args.numbers)


def _ledger(target, cwd):
    """The format-2 ledger `target` names from `cwd`, or a Refusal naming the target."""
    path = where(target.ledger, cwd)
    try:
        text = read_text(path)
    except Refusal:
        raise Refusal("accept: %s: no ledger at %s; nothing written"
                      % (target.word, target.ledger)) from None
    if format_of(text) != format2.FORMAT:
        raise Refusal("accept: %s: %s is format 1, and the batch form accepts the drafts of "
                      "format-2 ledgers alone; nothing written" % (target.word, target.ledger))
    found = format2.located(target.ledger, cwd, refuse=True)
    if found is None:
        raise Refusal("accept: %s: no format-2 ledger at %s; nothing written"
                      % (target.word, target.ledger))
    return found


def _home(path):
    """The real path of the records folder whose `.new.lock` `format2.write_lock` takes."""
    return os.path.realpath(records_of(os.path.dirname(os.path.abspath(path)), VERB,
                                       write=True))


def _one_file(first, second):
    """R9: whether two paths are one file, by its identity rather than its spelling, so
    `north` and `NORTH` on a disk blind to letter case, a symlink and a hard link are one;
    paths that cannot be read compare by their real paths."""
    try:
        return os.path.samefile(first, second)
    except OSError:
        return os.path.realpath(first) == os.path.realpath(second)


def _resolved(targets, cwd):
    """[(target, path, home)], or a Refusal naming both targets where two name one ledger
    or two ledgers share a records folder; no lock is taken."""
    found = []
    for target in targets:
        path = _ledger(target, cwd)
        home = _home(path)
        for other, other_path, other_home in found:
            if _one_file(other_path, path):
                raise Refusal("accept: %s and %s name one ledger; name each ledger once, its "
                              "numbers joined by commas; nothing written"
                              % (other.word, target.word))
            if _one_file(other_home, home):
                raise Refusal("accept: %s and %s are ledgers kept in one records folder, "
                              "whose lock a batch takes once; accept them in two batches; "
                              "nothing written" % (other.word, target.word))
        found.append((target, path, home))
    return found


def _plan(resolved, date):
    """[(target, path, Batch)] of every ledger, each checked as `accept` checks one: the
    main working tree on its branch, a sound folder, every draft accepted; the first
    ledger's refusal refuses the batch, naming its target."""
    planned = []
    for target, path, _home_ in resolved:
        try:
            format2.main_tree_only(path, VERB)
            format2.require_sound(path, VERB)
            batch = format2.Batch(path, target.numbers, VERB, date)
        except Refusal as exc:
            said = str(exc)
            said = said[len(VERB) + 2:] if said.startswith(VERB + ": ") else said
            raise Refusal("%s: %s: %s" % (VERB, target.word, said)) from exc
        if batch.refusals:
            raise Refusal("accept: %s: %s Nothing written." % (target.word,
                                                               " ".join(batch.refusals)))
        planned.append((target, path, batch))
    return planned


def _parts(planned):
    """R2's order: for each target as given, each named draft in the order named, then the
    ledger's `decisions/log.jsonl`."""
    for _target, path, batch in planned:
        for _number, draft, _text, _parsed in batch.items:
            yield DRAFT_KIND, draft
        yield LOG_KIND, os.path.join(format2.folder_of(path), adrlog.LOG)


def digest(planned):
    """R2: SHA-256 over `_parts`, each part a line `<kind> <real path> <size>` (`-` where a
    log is absent) and then its bytes."""
    h = hashlib.sha256()
    for kind, path in _parts(planned):
        real = os.path.realpath(path)
        try:
            with open(real, "rb") as handle:
                data = handle.read()
        except FileNotFoundError:
            if kind != LOG_KIND:
                raise Refusal("accept: %s is gone; nothing written" % display(path)) from None
            data = None
        except OSError as exc:
            raise Refusal("accept: %s cannot be read (%s); nothing written"
                          % (display(path), exc.strerror or exc)) from exc
        h.update(("%s %s %s\n" % (kind, real, "-" if data is None else len(data)))
                 .encode("utf-8"))
        h.update(data or b"")
    return h.hexdigest()


def _show(planned, out, err):
    """Each ledger's batch and diffs as `accept --preview` prints one, under its name."""
    for target, path, batch in planned:
        out.write("ledger %s (%s)\n" % (target.ledger, target.word))
        format2.preview(path, batch, format2.vocabulary(path), out)
        format2.warn(err, VERB, format2.preference_warnings(path, format2.batch_adrs(batch),
                                                             VERB))


def cmd_accept_batch(args, out, err):
    """R1, R2: the batch form of `accept`."""
    targets = _targets(args)
    resolved = _resolved(targets, os.getcwd())
    date = common.today_iso()
    planned = _plan(resolved, date)
    _show(planned, out, err)
    previewed = digest(planned)
    out.write("batch: sha256 %s\n" % previewed)
    if args.preview:
        return 0
    if getattr(args, "_no_input", False) and getattr(args, "code", None) is None:
        # R10: as `reply` and `rows close` refuse, before a code is drawn or a lock taken
        raise Refusal("accept: --no-input is set, so accept cannot ask for the code at the "
                      "terminal; run it again without --no-input; nothing written")
    code = getattr(args, "code", None)
    asked = authorizer(code) if code is not None else authorizer()
    with contextlib.ExitStack() as stack:
        _lock_all(resolved, err, stack)
        planned = _again(resolved, date, previewed)
        burn = asked(previewed, err)
        planned = _again(resolved, date, previewed)
        source = "%s, batch sha256 %s" % (asked.source, previewed[:SHOWN])
        written = _write(planned, source, date, err, burn)
    _written(written, out, err)
    return 0


def _lock_all(resolved, err, stack):
    """R5: every ledger's `_lock`, taken in the real-path order of the records folders."""
    for _target, path, _home_ in sorted(resolved, key=lambda found: found[2]):
        stack.enter_context(format2.write_lock(path, VERB, err))


def _again(resolved, date, previewed):
    """R4: every check and the digest once more, under every lock; a digest other than the
    previewed one refuses."""
    planned = _plan(resolved, date)
    if digest(planned) != previewed:
        raise Refusal("accept: a draft or a log of the batch changed after the preview "
                      "(batch sha256 %s); preview it again; nothing written"
                      % previewed[:SHOWN])
    return planned


def _write(planned, source, date, err, burn=None):
    """R5: every ledger's texts made before the first write; then each ledger written as
    `accept` writes one, all its texts or none, and its drafts removed. A failure after a
    first ledger names those written and those not; one whose rollback failed part-way (row
    283 fix 1 R2) is named as written in part, with what its Refusal said, and never as not
    written. [(path, batch, staged, warnings)]."""
    made = []
    for target, path, batch in planned:
        warnings = format2.preference_warnings(path, format2.batch_adrs(batch), VERB)
        texts, staged = format2.accepted_texts(path, batch, source, date)
        made.append((target, path, batch, texts, staged, warnings))
    written = []
    for k, (target, path, batch, texts, staged, warnings) in enumerate(made):
        drafts = [draft for _number, draft, _text, _parsed in batch.items]
        try:
            commit_texts(texts, journal=recover.path_of(_home(path)), removes=drafts,
                         on_remove_error=format2.warn_unlink(VERB, err),
                         on_commit=None if written else burn)
        except (Refusal, OSError) as exc:
            said = str(exc)
            said = said[len(VERB) + 2:] if said.startswith(VERB + ": ") else said
            done = ", ".join(t.ledger for t, _p, _b, _s, _w in written)
            if isinstance(exc, PartWritten):
                if not written:
                    raise PartWritten("accept: %s: %s" % (target.ledger, said)) from exc
                after = ", ".join(found[0].ledger for found in made[k + 1:])
                raise PartWritten("accept: wrote %s; written in part: %s (%s)%s" % (
                    done, target.ledger, said, "; not written: " + after if after else "")
                ) from exc
            if not written:
                raise Refusal("accept: %s: %s; nothing written" % (target.ledger, said)) from exc
            raise Refusal("accept: wrote %s; not written: %s (%s: %s)" % (
                done, ", ".join(found[0].ledger for found in made[k:]), target.ledger, said)) from exc
        written.append((target, path, batch, staged, warnings))
    return written


def _written(written, out, err):
    """Each ledger's lines as `accept` prints them: the files written, the ADRs recorded,
    its warnings and the gate lists that hold its files."""
    from .render import gate_said
    for _target, path, batch, staged, warnings in written:
        format2.report_views(out, VERB, path, staged)
        format2.recorded(out, batch)
        format2.warn(err, VERB, warnings)
        gate_said(out, VERB, format2.list_gates(path, err, VERB, preferences=True))


def authorizer(code=None):
    """R4: the authorizer the CLI's write path calls; the terminal's, or, where `--code` is
    given (qa4 step 3), `batch_code` bound to that code."""
    if code is None:
        return TerminalChallenge()

    def given(digest_, err):
        return batch_code(digest_, err, code)
    given.source = batch_code.source
    return given


def batch_code(digest_, err, code=None):
    """R4, qa4 step 3: spec 15.13's batch code, checked against the helper's record, the
    interim form of Step 2's state store (`codes.take`); the record's `Burn`, which the
    write calls after the commit marker. Refused where no code is given."""
    if code is None:
        raise Refusal("accept: a batch code is checked against the interim record of Step 2's "
                      "state store, and none was given; run `agentik decisions challenge` "
                      "at a terminal of your own; nothing written")
    from . import codes
    return codes.take("accept", digest_, code)


batch_code.source = "a question batch's one-time code"


class TerminalChallenge:
    """R3: one code typed at `/dev/tty` confirms the batch; a Refusal otherwise."""

    source = "accepted by a code typed at the terminal"

    def __call__(self, digest_, err):
        challenge("accept",
                  "accept: this batch is written only on a code typed at a terminal of your own",
                  lambda code: "accept: to write the batch sha256 %s, type the code %s and press "
                               "return (anything else writes nothing): " % (digest_[:SHOWN], code))


def challenge(verb, rule, prompt, tail="nothing written"):
    """R3: one code typed at `/dev/tty` confirms, else a Refusal opening with `rule` or
    `verb` and ending with `tail`; `prompt(code)` is the line written to the terminal alone.
    The batch `accept` and `render --repair` (qa3-decisions-recovery-2 R2) share it."""
    why = in_session(HOST["env"](), HOST["ancestors"])
    if why is not None:
        raise Refusal("%s, and this runs inside an agent's session (%s): run the line in a "
                      "terminal of your own; %s" % (rule, why, tail))
    try:
        term = HOST["tty"]()
    except NotSession as exc:
        raise Refusal("%s, and eg5 check 3 refuses this terminal (%s): a terminal multiplexer "
                      "(tmux), screen or an editor's terminal panel is no terminal session of a "
                      "person's own (spec 19.1): run the line in a plain terminal window; %s"
                      % (rule, exc, tail)) from exc
    except Attached as exc:
        raise Refusal("%s, and this terminal is not one of your own (%s): run the line in a "
                      "terminal of your own; %s" % (rule, exc, tail)) from exc
    except OSError as exc:
        raise Refusal("%s, and there is no terminal to ask at (/dev/tty: %s): run the line "
                      "in a terminal of your own; %s" % (rule, exc.strerror or exc, tail)) from exc
    try:
        with term:
            code = "".join(secrets.choice(CODE_CHARS) for _ in range(CODE_LEN))
            term.write(prompt(code).encode("utf-8", "replace"))
            answer = term.readline(ANSWER_CAP)
    except OSError as exc:
        raise Refusal("%s: the terminal could not be read (%s); %s"
                      % (verb, exc.strerror or exc, tail)) from exc
    if not answer:
        raise Refusal("%s: end of input at the terminal, and no code typed; %s" % (verb, tail))
    if not secrets.compare_digest(answer.strip(), code.encode("ascii")):
        raise Refusal("%s: the answer was not the code shown at the terminal; %s"
                      % (verb, tail))


GATED_SHOWN = 10                            # qa3-decisions-recovery-2 R2: files a prompt names


def repair_challenge(digest_, gated):
    """qa3-decisions-recovery-2 R2: `render --repair`'s one question at the terminal before
    it changes the edit-gated files `gated` (their names as shown), for the journal whose
    sha256 is `digest_`. No variable or stdin stands in for it; qa4 step 3 amends R2:
    `render --repair --code CODE` stands in for it with the helper's code (`codes.take`),
    checked under the records lock and burned before the first replacement."""
    named = ", ".join(gated[:GATED_SHOWN])
    if len(gated) > GATED_SHOWN:
        named += " and %d more" % (len(gated) - GATED_SHOWN)
    challenge("render --repair",
              "render --repair: a stopped write that changes an edit-gated file is completed "
              "only on a code typed at a terminal of your own",
              lambda code: "render --repair: to complete the stopped write of the journal "
                           "sha256 %s, which changes %s, type the code %s and press return "
                           "(anything else writes nothing): " % (digest_[:SHOWN], named, code),
              tail="nothing written, and the journal stays")


def _base(command):
    """A process's command as one name: its base name, a login shell's `-` dropped, folded."""
    return os.path.basename(command.strip()).lstrip("-").casefold()


def _interpreter(command):
    found = _base(command)
    return found in ("node", "bun", "deno") or found.startswith("python")


def _scripts(words):
    """gatesconfirm's eg5 R22, R25, R27: the words of an interpreter's command line that are
    no option, each by its base name, folded, read up to and with the first word no option
    comes right before; the module of `-m` ends the reading, and after `--` every word is
    read."""
    rest, out, after_option = words[1:], [], False
    for i, word in enumerate(rest):
        if word == "--":
            return out + [_base(x) for x in rest[i + 1:]]
        if word == "-m":
            return out + ([_base(rest[i + 1])] if i + 1 < len(rest) else [])
        if word.startswith("-"):
            after_option = True
            continue
        out.append(_base(word))
        if not after_option:
            break
        after_option = False
    return out


def hosted(words, interpreter=None):
    """The agent an interpreter hosts (`node .../agy`), by its script's name or any word of
    its own options, or None. `interpreter` says whether the process is an interpreter;
    else its first word does."""
    if not words:
        return None
    if not (_interpreter(words[0]) if interpreter is None else interpreter):
        return None
    return next((name for name in _scripts(words) if name in AGENTS), None)



def argv_of(pid):
    """R6 of s1-codex-owner-confirm: process `pid`'s argv as the kernel holds it, by `sysctl`
    `KERN_PROCARGS2` on macOS and `/proc/<pid>/cmdline` on Linux, each word whole, never `ps`'s
    text joined on spaces; None where it cannot be read (another user's process, one ended)."""
    import sys
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return None
    if sys.platform == "darwin":
        import ctypes
        try:
            libc = ctypes.CDLL(None, use_errno=True)
            most, size = ctypes.c_int(0), ctypes.c_size_t(ctypes.sizeof(ctypes.c_int))
            if libc.sysctl((ctypes.c_int * 2)(1, 8), ctypes.c_uint(2), ctypes.byref(most),
                           ctypes.byref(size), None, ctypes.c_size_t(0)) != 0 or most.value < 8:
                return None                                         # CTL_KERN, KERN_ARGMAX
            buf, size = ctypes.create_string_buffer(most.value), ctypes.c_size_t(most.value)
            if libc.sysctl((ctypes.c_int * 3)(1, 49, pid), ctypes.c_uint(3), buf,
                           ctypes.byref(size), None, ctypes.c_size_t(0)) != 0:
                return None                                         # KERN_PROCARGS2
        except (OSError, AttributeError, ValueError, TypeError, OverflowError):
            return None
        raw = buf.raw[:size.value]
        count = int.from_bytes(raw[:4], sys.byteorder) if len(raw) >= 4 else 0
        end = raw.find(b"\0", 4)                                    # after the executable's path
        if count < 1 or end < 0:
            return None
        words = raw[end:].lstrip(b"\0").split(b"\0")[:count]
        if len(words) < count:
            return None
    else:
        try:
            with open("/proc/%d/cmdline" % pid, "rb") as fh:
                raw = fh.read()
        except OSError:
            return None
        if not raw:
            return None                                             # a kernel thread, a zombie
        words = (raw[:-1] if raw.endswith(b"\0") else raw).split(b"\0")
    return [word.decode("utf-8", "surrogateescape") for word in words]


def _own(pid, command, args):
    """R6: the names process `pid` goes by, from its `ps` row (`ucomm`, `args`): its command and
    its first word by base name, as before, and the agent an interpreter hosts, read from the
    argv the kernel holds (`argv_of`), never from `args` split on spaces; None where an
    interpreter's argv cannot be read or its first word names no interpreter (build 4, review 3
    F1: an empty argv[0] shifts the words the kernel holds, so the reading fails closed)."""
    words = args.split()
    own = {os.path.basename(command)} | {os.path.basename(word) for word in words[:1]}
    if _interpreter(command) or any(_interpreter(word) for word in words[:1]):
        whole = argv_of(pid)
        if not whole or not _interpreter(whole[0]):
            return None
        agent = hosted(whole, True)
        if agent:
            own.add(agent)
    return own - {""}


def ancestor_names():
    """The base names of this process's ancestors up to pid 1 (each one's command and its
    first word, and an interpreter's script read whole, `_own`), or None where `ps` cannot say
    or an interpreter's argv cannot be read."""
    try:
        found = subprocess.run([PS, "-A", "-ww", "-o", "pid=", "-o", "ppid=", "-o", "ucomm=",
                                "-o", "args="], capture_output=True, text=True, errors="replace",
                               timeout=WALL, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    if found.returncode != 0:
        return None
    rows = {}
    for line in found.stdout.splitlines():
        parts = line.split(None, 3)
        if len(parts) >= 3 and parts[0].isdigit() and parts[1].isdigit():
            rows[int(parts[0])] = (int(parts[1]), parts[2], parts[3] if len(parts) > 3 else "")
    names, pid, seen = [], os.getppid(), set()
    while pid in rows and pid not in seen:
        seen.add(pid)
        ppid, command, args = rows[pid]
        own = _own(pid, command, args)
        if own is None:
            return None
        names.extend(sorted(own))
        if pid <= 1:
            break
        pid = ppid
    return names or None


class Attached(Exception):
    """eg5 R1 check 2 (spec 15.11): the terminal is refused before any code is made."""


class NotSession(Attached):
    """eg5 R1 check 3 (spec 19.1): the terminal is not shown to be a person's terminal
    session, so it is refused before any code is made."""


def open_tty():
    """The controlling terminal, read and written unbuffered; OSError where there is none.
    qa4 step 1: eg5 R1 check 2 (spec 15.11) judges it before it is returned, and `Attached`
    is raised, the terminal closed, where an agent may be attached to it. Then check 3 (spec
    19.1, the helper's `terminal.session_refusal`), and `NotSession` is raised, the terminal
    closed, where it is not shown to be a person's terminal session."""
    from . import terminal
    term = open("/dev/tty", "r+b", buffering=0)
    try:
        why = terminal.attached(term)
        third = None if why is not None else terminal.session_refusal(term)
    except BaseException:
        term.close()
        raise
    if why is not None:
        term.close()
        raise Attached(why)
    if third is not None:
        term.close()
        raise NotSession(third)
    return term


def agent_variable(env):
    """The first variable of an agent's families set in `env`, or None; every `CLAUDE_*`
    name counts, one a later release adds included, except the exact names of `OWNER_NAMES`
    (`CLAUDE_CONFIG_DIR`, `CLAUDE_CODE_TMPDIR`)."""
    for key in sorted(env):
        if key in OWNER_NAMES:
            continue
        if key in SESSION_MARKERS or key.startswith(AGENT_FAMILIES):
            return key
    return None


def in_session(env, ancestors):
    """Why this process runs inside an agent's session, or None; the variables first, so
    an agent's variable refuses before `ps` is run."""
    key = agent_variable(env)
    if key is not None:
        return "the environment holds %s" % key
    names = ancestors()
    if names is None:
        return "this process's ancestors cannot be read"
    for name in names:
        if _base(name) in AGENTS:
            return "an ancestor process is `%s`" % _base(name)
    return None


# R3: the terminal's lookups, each replaced by a test
HOST = {"env": lambda: os.environ, "ancestors": ancestor_names, "tty": open_tty}
