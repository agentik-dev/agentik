"""Claude Code hook handlers.

Budget is a SIGNAL by default: as the sitting's budget fills, the useful
response is to checkpoint more often so the session is always in a
handoff-ready state, not to block work. Only the "ask" and "deny" postures
interrupt anything, and a config opts into those deliberately.

The zone's input is `used_pct`, a share of the sitting's own ceilings, read
from the session's `meter.json` (the PostToolUse hook writes it). With no meter
the zone is `unknown` and every handler stays silent about budget.

A main thread's spawn is also told its room (packet nw4-launch-room, room.py): in a session
that keeps the sitting discipline, the points left to the checkpoint once every helper out has
handed back, and whether the new helper fits, as context for the model and in `systemMessage`;
refused only under the posture `deny`.

Hook output contract (from the CLI's own documentation):
    {"systemMessage": ..., "continue": bool, "stopReason": ...,
     "hookSpecificOutput": {"hookEventName": ..., "additionalContext": ...,
                            "permissionDecision": "allow"|"deny"|"ask",
                            "permissionDecisionReason": ...}}
"""

from __future__ import annotations

import argparse
import codecs
import contextlib
import copy
import dataclasses
import fcntl
import fnmatch
import hashlib
import json
import math
import os
import re
import selectors
import shlex
import signal
import stat
import subprocess
import sys
import time
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from .ids import SESSION_ID as _SID
from . import (bashrules, budget, charter, gate, harness, install, instructionguard, instructions,
               ledger, lineguard, meter, policystore, records, resolver, rules, sessionconfig,
               shellreader, shown, store, workflowguard)
from .config import PRIVATE_MARK
from .state import ADVICE as STATE_ADVICE
from .budget import CLEAR, EXHAUSTED, RESERVE, UNKNOWN, WINDDOWN
from .gatelists import FAILS_CLOSED, SPAWNING_TOOLS

# Packet n33 R6, as the review folded it (fail-closed, linear): the rule reads no flags. In a
# helper's command, a launcher name (a path to bin/agentik-session and `-m claude_session` too)
# followed on the same logical line by the word `charter` is denied unless the word right after
# that `charter` is a verb that only reads; every `charter` after the launcher is read. Quotes
# and backslash-newlines are dropped first (a lone backslash too: it quotes the next byte), so
# a quoted or continued spelling reads as the plain one. Each regex has one repetition at most
# and none nests, so the pass is linear in the command's length. A quoted mention that names
# the launcher is denied too, and the helper rewords it.
# Packet hk1 R3: the launcher counts only as a command word: never inside a longer path segment
# or as a folder of a path (a checkout of this tool, `plugin/lib/claude_session/`), and still as
# the last name of a path ending `/bin/<name>` or `/lib/<name>` (the runner the launcher execs),
# or a relative `bin/<name>`, `lib/<name>` or `./<name>` standing as a word. Review 1's F1: the
# module also as `claude_session.cli` or `claude_session.__main__` (`-m`'s, or imported in `-c`),
# each of which runs the CLI, as the pin refused them.
CHARTER_READS = ("check", "show")   # `charter`'s verbs that write nothing: never open, never close
_LAUNCHER = re.compile(r"(?:(?<![\w/.-])(?:bin/|lib/|\./)?|(?<=/bin/)|(?<=/lib/))"
                       r"(?:agentik(?:-|\s+)session|claude[-_]session)(?![\w/.-])"
                       r"|(?<![\w/.-])claude_session\.(?:cli|__main__)(?![\w/.-])")
_CHARTER_WORD = re.compile(r"(?<![\w-])charter(?![\w.-])")
_CHARTER_READ = re.compile(r"[ \t]+(?:" + "|".join(CHARTER_READS) + r")(?![\w.-])")


CHARTER_HELP = ("-h", "--help")     # ux1 R1: `charter --help` prints and writes nothing
CHARTER_READ_BOUND = 64 * 1024      # ux1 R1: a longer line is judged by the pin's text rule
_LAUNCHER_NAMES = frozenset({"agentik-session", "claude-session", "claude_session"})
_TOOL_MODULES = ("claude_session", "claude_session.cli", "claude_session.__main__")
# Fix of review 4, the coordinator's ruling S1: the list names what passes, word by word. A line
# the pin's text rule refuses passes only as one or more simple commands joined by `|`, `;` or
# `&&`, each word the command's name, an operand that does not start with `-`, or a flag of that
# command's exact list below, none of which takes the word after it (a value is glued, as `-A3`).
# No `{ } $ ` * ? [ ~ #` and no newline in the line, no unquoted `^`, paren or `<`, and no
# redirect but `>/dev/null` and `2>/dev/null`. Each row: the letters that stand alone or cluster
# (`-rn`), the exact words, a pattern of glued values.
_GREP_WORDS = ("nilrRwvFEhHosq", frozenset({"--"}), re.compile(r"-[ABC][0-9]+|--max-count=[0-9]+"))
_GIT_WORDS = ("", frozenset({"--oneline", "--stat", "--name-only", "--name-status", "-p",
                             "--no-color", "--no-patch"}),
              re.compile(r"-[0-9]+|-U[0-9]+|--unified=[0-9]+"))
_READ_WORDS = {
    "grep": _GREP_WORDS, "rg": _GREP_WORDS,
    "git grep": ("nilwvFEhHosq",) + _GREP_WORDS[1:],
    "git log": _GIT_WORDS, "git show": _GIT_WORDS, "git diff": _GIT_WORDS,
    "wc": ("lwm", frozenset(), None),
    "head": ("", frozenset(), re.compile(r"-n[0-9]+|-[0-9]+|-c[0-9]+")),
    "cat": ("", frozenset(), None),
    "ls": ("lad1hR", frozenset(), None),
}
_READ_WORDS["tail"] = _READ_WORDS["head"]
_SED_PRINT = re.compile(r"[0-9]+(?:,[0-9$]+)?p\Z|\$p\Z")
_CHARTER_DOORS = {"agentik": ["session", "charter"], "agentik-session": ["charter"]}


class _HelperCharter:
    """The rule. Packet ux1-charter-reads R1: `denies` judges the words `shellreader.commands`
    reads (a first-level shell's script included): a command whose words are the launcher, then
    `charter`, then a verb other than CHARTER_READS or CHARTER_HELP. The pin's text rule
    (`search`, a compiled pattern's: the first `charter` it denies, else None) still judges what
    the reader leaves unread, a python's code that runs no file, and a line it cannot read.
    The fix of review 2, the coordinator's ruling: the words let through a line the text rule
    refuses only when every command in it is a read of the closed list (`_reads`)."""

    @staticmethod
    def plain(cmd: str) -> str:
        return cmd.replace("\\\n", "").replace("'", "").replace('"', "").replace("\\", "")

    def denies(self, cmd: str) -> bool:
        if len(cmd) > CHARTER_READ_BOUND:               # n33 T21: the reader takes 1.3 s at
            return self.search(cmd) is not None         # 950 KB; the pin's text rule is linear
        try:
            cmds, unread = shellreader.commands(cmd, None, {"HOME": "/nonexistent"})
        except Exception:                               # noqa: BLE001 - fail-closed: the pin's
            return self.search(cmd) is not None
        named = []                                      # the line's text names a writing verb

        def mentions() -> bool:
            if not named:
                line = self.plain(cmd)
                named.append(any(_CHARTER_READ.match(line, w.end()) is None
                                 for w in _CHARTER_WORD.finditer(line)))
            return named[0]
        for c in cmds:
            if self._command(c, mentions):
                return True
            if c.name.lower() in lineguard._PRINTERS:
                continue
            args, n = c.args, len(c.args)
            nxt = [n] * (n + 2)                         # the first word at or after i no flag
            for i in range(n - 1, -1, -1):
                w = args[i]
                nxt[i] = nxt[i + 1] if w.startswith("-") and not lineguard._veiled(w) else i
            for i, w in enumerate(args):                # `timeout 9 <launcher> ...`, `xargs ...`
                b = os.path.basename(w).lower()
                if not (b in _LAUNCHER_NAMES or b == "agentik" or lineguard._PY_NAME.match(b)) \
                        or any(ch.isspace() for ch in w):
                    continue
                end = i + 1                             # three words past the flags, and one:
                for _ in range(3):                      # the door's `session`, a module, a
                    end = nxt[min(end, n)] + 1          # script, then `charter` and its verb
                if self._command(c._replace(name=w, args=args[i + 1:min(end + 1, n)]), mentions):
                    return True
        return self.search(cmd) is not None and not self._reads(cmd)

    @staticmethod
    def _reads(cmd: str) -> bool:
        """Fix of review 4, S1: whether the line is one or more commands of the word table
        (`_READ_WORDS`, `sed -n '<n>[,<n>]p'`, the launcher's `charter` read), joined by `|`, `;`
        or `&&`, with no write but to /dev/null and no character the shell expands."""
        cmds = shellreader.simple_commands(cmd)
        if not cmds:
            return False
        return all(_HelperCharter._read(words) for words in cmds)

    @staticmethod
    def _read(words: list) -> bool:
        """One command of the word table: its name as written (never a path), then each word an
        operand that does not start with `-` or a flag of its row; `sed -n` with one print
        script first; the launcher's door, a read verb, then operands."""
        name, args = words[0], words[1:]
        if name in _CHARTER_DOORS:
            door = _CHARTER_DOORS[name]
            k = len(door)
            return (args[:k] == door and len(args) > k
                    and args[k] in CHARTER_READS + CHARTER_HELP
                    and not any(a.startswith("-") for a in args[k + 1:]))
        if name == "sed":
            return (len(args) >= 2 and args[0] == "-n" and _SED_PRINT.match(args[1]) is not None
                    and not any(a.startswith("-") for a in args[2:]))
        if name == "git":
            if not args:
                return False
            name, args = f"git {args[0]}", args[1:]
        row = _READ_WORDS.get(name)
        if row is None:
            return False
        letters, exact, glued = row
        i = 0
        while i < len(args):
            a, i = args[i], i + 1
            if not a.startswith("-"):
                continue
            if a in exact or glued is not None and glued.fullmatch(a):
                continue
            if name in ("head", "tail") and a == "-n" and i < len(args) and args[i].isdigit():
                i += 1                                  # `-n 5`: the one two-word form
                continue
            if len(a) < 2 or not letters or any(ch not in letters for ch in a[1:]):
                return False
        return True

    def _command(self, c, mentions) -> bool:
        """Whether one command is the launcher's `charter` with a writing verb."""
        if lineguard._veiled(c.name):                   # `$T charter open`: may be the launcher
            words = list(c.args)
        elif c.name.lower() == "charter":               # a substitution's output was the word
            words = [c.name, *c.args]
        else:
            got = lineguard._launched(c)
            if got is None:                             # a python's `-c` or input: `_unseen`
                return False
            base, words = got
            if base not in _LAUNCHER_NAMES:
                if base != "agentik":
                    return False
                i = lineguard._past_door(words)
                if i >= len(words) or not (words[i] == "session" or lineguard._veiled(words[i])):
                    return False
                words = words[i + 1:]
        i = 0
        while i < len(words) and words[i].startswith("-") and not lineguard._veiled(words[i]):
            i += 1                                      # flags before the verb, as at the pin
        if i >= len(words):
            return False
        if words[i] != "charter":
            return lineguard._veiled(words[i]) and mentions()
        verb = words[i + 1] if i + 1 < len(words) else None
        return verb not in CHARTER_READS + CHARTER_HELP

    def search(self, cmd: str):
        for line in self.plain(cmd).split("\n"):
            launcher = _LAUNCHER.search(line)
            if launcher is None:
                continue
            for word in _CHARTER_WORD.finditer(line, launcher.end()):
                if _CHARTER_READ.match(line, word.end()) is None:
                    return word
        return None


HELPER_CHARTER = _HelperCharter()
HELPER_CHARTER_DENY = (
    "agentik-session: a helper's charter open or close would take or write its sitting's "
    "record (a helper's Bash carries its parent's session id). Write your charter by hand "
    "(a helper's charter calls are `agentik-session charter check <file>` and `charter show`, "
    "the verb first), "
    "and put a probe's own call to charter open or close in a script file run under a scratch "
    "state home.")

_TOKEN = re.compile(r"[^A-Za-z0-9_.:-]")


def _token(text: object, limit: int = 64) -> str:
    """Reduce untrusted text to an identifier-shaped token."""
    return _TOKEN.sub("", str(text or ""))[:limit] or "?"


COUNTER = "_prompts_since_checkpoint"
LAST_CHECKPOINT = "_last_checkpoint_at"
# Row s2-stop-hook-names-respawn R1, R8: the overlay's mark `checkpoint --waiting-owner` sets
# (a pause for the owner's reply).
WAITING_OWNER = "_waiting_owner"


MAX_OUT = 640                                   # S33 ruling 4: at most 640
CHECKPOINT_EVERY = 10
EXIT_RULE = ("EXIT: land the act in flight at a checkpoint, then exit; "
             "respawn, never compact")
# Packet st1-starter D3: the last line where the profile asks no charter, in plain words.
PLAIN_EXIT = "EXIT: the context is full; start a fresh session"

# The respawn's files under `sessions/<sid>/` (respawn-r1 §3.2, §3.3): the verb writes the
# marker; the hooks write the main thread's stamps, a helper's stamp and the confirmation.
CHAIN_VAR = resolver.CHAIN_VAR                  # one spelling, which the resolver reads too
CHAIN_RE = resolver.CHAIN_RE                    # a file name: never . or ..
MARKER = "respawn.json"
CONFIRMED = "respawn-main.json"
FIRST_MARK = "respawn-first.json"   # nw6b H2: the first confirmed mark; nw6c G2: rewritten if spoilt
ACTIVITY = "activity.json"
TURN_ENDED = "turn-ended.json"
LIMITED = "limited.json"     # a turn an API error ended (S34 ruling 5); the band reads it
HELPER_ACTIVITY = "helper-activity.json"
CALLS = "calls"         # a helper's open tool calls, one file per `tool_use_id` (S20 ruling 2)
JOBS = "jobs"           # the main thread's background Bash jobs, one file per `tool_use_id` (rc2)


def _session_dir(session_id, env, fallback=True) -> Path | None:
    """The session's state directory; the id from stdin, else (for the CLI and
    the tests) $CLAUDE_CODE_SESSION_ID. An id that is not id-shaped: None."""
    sid = session_id or (env.get("CLAUDE_CODE_SESSION_ID") if fallback else None)
    if not sid or not _SID.match(str(sid)):
        return None
    return resolver.session_dir(resolver.state_dir(env), str(sid))


def _meter(session_id=None, env=None) -> dict | None:
    sdir = _session_dir(session_id, os.environ if env is None else env)
    return meter.load(sdir) if sdir else None


def used_pct(session_id=None, env=None) -> float | None:
    """The sitting's used share of its ceilings, max(pct_context, pct_turns),
    from the session's meter.json. No meter yet: None."""
    m = _meter(session_id, env)
    try:
        return max(float(m["pct_context"]), float(m["pct_turns"]))
    except (TypeError, KeyError, ValueError):
        return None


def _policy(cfg, env=None):
    return budget.effective_policy(cfg.reserve_pct, policystore.load_policy(env))


def state(session_id=None, env=None):
    """(effective config, zone). `posture` and `checkpoint` come from the
    session's resolved.json (the id from stdin, else $CLAUDE_CODE_SESSION_ID)
    when it holds them, else from the stored config. Never raises."""
    env = os.environ if env is None else env
    cfg, _ = sessionconfig.effective(env=env)
    sdir = _session_dir(session_id, env)
    s = (_load_json(sdir / "resolved.json").get("session") or {}) if sdir else {}
    if not isinstance(s, dict):
        s = {}
    if s.get("posture") in resolver.POSTURES:
        cfg = replace(cfg, posture=s["posture"], name=_token(s.get("profile") or cfg.name))
    if isinstance(s.get("checkpoint"), dict):
        cfg = replace(cfg, checkpoint=dict(s["checkpoint"]))
    return cfg, budget.zone_for(used_pct(session_id, env), _policy(cfg, env))


# ---- every open sitting (packet su4, R3) ----------------------------------------------------

OPEN_S = 1800       # open: a hook stamped `activity.json` this recently
SMALL = store.SMALL
SITTING_KEYS = ("session_id", "zone", "pct_context", "pct_turns", "profile", "at")


_small_json = store.small_json


def _pct(v):
    return v if _num(v) and math.isfinite(v) else None


def sittings(env, now: float) -> list:
    """Each session under the state root whose `activity.json` holds an `at` within OPEN_S of
    `now`, newest first: {session_id, zone, pct_context, pct_turns, profile, at}. Only that
    file is read before a folder is known open; then its `meter.json` and `resolved.json`, a
    value they do not give null, `zone` as `state` computes it (null with no meter's
    percents). An `at` up to OPEN_S ahead of now counts (a clock step), one further does not.
    A read: nothing written, no process list, never raises on a folder."""
    base = Path(resolver.state_dir(env)) / "sessions"
    try:
        names = [d.name for d in os.scandir(base) if _SID.match(d.name)]
    except OSError:
        return []
    found = []
    for sid in names:
        a = _small_json(base / sid / ACTIVITY)
        if a and a.get("host") == "codex":
            continue  # Its rollout, not the shared activity stamp, supplies this row.
        at = _pct(a.get("at")) if a else None
        if at is not None and abs(now - at) <= OPEN_S:
            found.append((at, sid))
    rows = []
    for at, sid in sorted(found, reverse=True):
        m = _load_json(base / sid / "meter.json")
        s = _load_json(base / sid / "resolved.json").get("session")
        pc, pt = _pct(m.get("pct_context")), _pct(m.get("pct_turns"))
        zone = state(sid, env)[1] if pc is not None and pt is not None else None
        p = s.get("profile") if isinstance(s, dict) else None
        rows.append(dict(zip(SITTING_KEYS, (sid, zone, pc, pt,
                                            p if isinstance(p, str) else None, at))))
    return rows


def sittings_lines(rows: list) -> list:
    """One line a row: `<id> <zone> context <c>% turns <t>% profile <p> at <HH:MM>`, `-` for
    a null; `no open sitting` with none."""
    if not rows:
        return ["no open sitting"]

    def v(x, tok=False):
        return "-" if x is None else (_token(x) if tok else str(x))
    return [f"{r['session_id']} {v(r['zone'])} context {v(r['pct_context'])}% "
            f"turns {v(r['pct_turns'])}% profile {v(r['profile'], True)} "
            f"at {time.strftime('%H:%M', time.localtime(r['at']))}" for r in rows]


def _budget_line(zone: str) -> str:
    return f"Sitting budget: '{zone}' zone."


# Packet b1 (D13 as amended 2026-11-11): in the clear zone the percent line comes on a
# schedule, `session.pacing.meter_line_minutes` (30 by default; 0: every prompt), and from the
# profile's checkpoint_at on every prompt (r1 F1: that share, not the notice zone, whose step is
# the policy's). The stamp is the session's own: {at, shown}. A tool call
# that finds none writes `shown: false`, which starts the clock and says nothing; a prompt that
# finds `shown: false` shows the line, so a session's first prompt with a meter carries it.
METER_LINE = "meter-line.json"
CACHE_LINE = "cache-line.json"     # row ux14 R1: the cache line's last printed (ttl, bound)


def _now() -> float:
    return time.time()


def _checkpoint_k(m: dict) -> float:
    """The meter's checkpoint_at, in (0, 1]; 0.8 when it is not."""
    try:
        k = float(m.get("checkpoint_at", 0.8))
    except (TypeError, ValueError, OverflowError):
        return 0.8
    return k if 0 < k <= 1 else 0.8


def _past_checkpoint(m: dict) -> bool:
    """r1 F1: is the used share at or past 100 * checkpoint_at? False when it cannot say."""
    return _past_share(m, _checkpoint_k(m))


def _past_share(m: dict, k) -> bool:
    """The used share, max(pct_context, pct_turns), at or past 100 * k; False when it cannot
    say (`_past_checkpoint`'s reading at main, at any line: R11, an infinite share is past it
    and a NaN is not)."""
    try:
        used = max(float(m.get("pct_context")), float(m.get("pct_turns")))
        return used >= 100.0 * float(k)
    except (TypeError, ValueError, OverflowError, AttributeError):
        return False


def _meter_words(m: dict, burst=None) -> str:
    """R2: plain words, whole percentages rounded down, nothing else; sw1 W4: `burst`, the
    burst's line as a share where its CHECKPOINT can fire (`_burst_named`), named after the
    80% one; sw1 W2: `window: guessed` where the meter's window is, and then (F3) the
    checkpoint is said to be held, never to have come; sw11a n640: at or past 100%, where
    `_signal` says it, that it came at 100%."""
    def pct(v) -> int:
        try:
            return max(0, int(math.floor(float(v))))
        except (TypeError, ValueError, OverflowError):
            return 0
    k = _checkpoint_k(m)
    used = max(pct(m.get("pct_context")), pct(m.get("pct_turns")))
    also = (f", or at a burst's end past {100.0 * float(burst):g}%"
            if _num(burst) and 0 < float(burst) <= 1 else "")
    words = (f"session meter: {pct(m.get('pct_context'))}% of context, "
             f"{pct(m.get('pct_turns'))}% of turns; ")
    if m.get("window_guessed") is True and used >= 100:  # sw11a n640: `_signal` says it at 100%
        return words + "the checkpoint came at 100%; window: guessed"
    if m.get("window_guessed") is True:                 # sw1 F3: held, it never came
        return (words + f"the checkpoint at {round(100 * k)}%{also}{',' if also else ''} "
                "is held; window: guessed")
    tense = "came" if used >= round(100 * k) else "comes"
    return words + f"the checkpoint {tense} at {round(100 * k)}%{also}"


def _meter_minutes(sdir: Path | None) -> int:
    """The resolved `session.pacing.meter_line_minutes`, its default when unreadable."""
    s = _load_json(sdir / "resolved.json").get("session") if sdir else None
    return rules.parts(s if isinstance(s, dict) else {})[1]["meter_line_minutes"]


def _meter_due(sdir: Path | None, minutes: int, now: float, prompt: bool) -> bool:
    """R1, the clear zone: is the line due on this event? A tool call that finds no stamp
    starts the clock (a `shown: false` stamp) and is not due."""
    if sdir is None:
        return False
    if minutes == 0:
        return prompt
    st = _load_json(sdir / METER_LINE)
    at = _stamp_at(st.get("at"))
    if at is None:
        if prompt:
            return True
        _meter_stamp(sdir, now, False)
        return False
    if prompt and st.get("shown") is not True:
        return True
    return now - at >= minutes * 60 or now < at


def _stamp_at(v) -> float | None:
    """r1 F3: the stamp's `at` as a finite float; None (no stamp) for anything else, a bool, a
    string, NaN, an infinity or an integer past float range, so the next write replaces it."""
    if not _num(v):
        return None
    try:
        f = float(v)
    except (OverflowError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _meter_stamp(sdir: Path | None, now: float, shown: bool) -> None:
    try:
        if sdir is not None:
            store.write_private(sdir / METER_LINE, json.dumps({"at": now, "shown": shown}))
    except Exception:                                   # noqa: BLE001
        pass


PRIVATE_CHECKPOINT = "For a checkpoint, " + rules.PRIVATE_STEPS + "."


def _wrap_up(zone: str) -> str:
    return (
        _budget_line(zone) + " The remainder is the wrap-up reserve.\n"
        "Bring the session to a clean stopping point: finish or safely park what "
        "is in flight, commit it, and write the handoff."
    )


def _stamp(payload: dict, env, name: str, body: dict) -> None:
    """One stamp under `sessions/<sid>/`, keyed on the payload's `session_id` only, never
    the environment's (respawn-r1 §3.3). Blind to the posture; a failed write is swallowed,
    so a stamp never changes a hook's output."""
    try:
        sdir = _session_dir(payload.get("session_id"), env, fallback=False)
        if sdir is not None:
            if name == ACTIVITY and payload.get("_agentik_host") == "codex":
                body = dict(body, host="codex")
            store.write_private(sdir / name, json.dumps(body))
    except Exception:                                   # noqa: BLE001
        pass


def _tool_stamp(payload: dict, env, event: str) -> None:
    """A tool call's stamp: the main thread's `activity.json`, or a helper's (agent_id)
    `helper-activity.json` only (respawn-r1 ruling 6). PreToolUse writes either; a
    helper's PostToolUse writes its stamp and nothing else; a helper's stamp carries its
    id-shaped `agent_id` (nw6b H5)."""
    tool = payload.get("tool_name")
    aid = payload.get("agent_id")
    name = HELPER_ACTIVITY if aid else ACTIVITY
    body = {"event": event, "tool": _token(tool) if tool else None, "at": time.time()}
    if aid and isinstance(aid, str) and _SID.match(aid):
        body["agent_id"] = aid              # nw6b H5: whose stamp, where the hook has it
    _stamp(payload, env, name, body)


def _call(payload: dict, env) -> Path | None:
    """`sessions/<sid>/calls/<tool_use_id>` for a helper's (agent_id) payload whose id is
    id-shaped; None for the main thread or any other id."""
    tid = payload.get("tool_use_id")
    if not payload.get("agent_id") or not isinstance(tid, str) or not _SID.match(tid):
        return None
    sdir = _session_dir(payload.get("session_id"), env, fallback=False)
    return None if sdir is None else sdir / CALLS / tid


def _open_call(payload: dict, env) -> None:
    """A helper's PreToolUse opens its call; the launcher's ready condition waits while
    any call is open, so a call never closed holds the sitting. The file holds `at` and,
    when it is id-shaped, the helper's `agent_id`, which its SubagentStop reads (packet h4
    R2). Never raises."""
    try:
        p = _call(payload, env)
        if p is not None:
            aid = payload.get("agent_id")
            doc = {"at": time.time()}
            if isinstance(aid, str) and _SID.match(aid):
                doc["agent_id"] = aid
            store.write_private(p, json.dumps(doc))
    except Exception:                                   # noqa: BLE001
        pass


def _close_call(payload: dict, env) -> None:
    """A helper's PostToolUse or PostToolUseFailure closes its call, and its PostToolBatch
    each call the batch lists. Never raises."""
    try:
        p = _call(payload, env)
        if p is not None:
            p.unlink(missing_ok=True)
    except Exception:                                   # noqa: BLE001
        pass


def _helper_charter(payload: dict) -> bool:
    """Packet n33 R6: a helper's (agent_id) Bash whose command names this tool's `charter`
    with any word but a read-only verb right after it (HELPER_CHARTER). n506: a `tool_input`
    that is no dict is False, so the rules after it still run."""
    if not payload.get("agent_id") or payload.get("tool_name") != "Bash":
        return False
    ti = payload.get("tool_input")
    cmd = ti.get("command") if isinstance(ti, dict) else None
    return isinstance(cmd, str) and HELPER_CHARTER.denies(cmd)


# Packet nw3-helper-wait: an agent is never the wait. Under the session's resolved
# `helpers.wait` (`allow` ships; `say`, `refuse`), a helper's (agent_id) Bash is judged by the
# commands `shellreader.commands` reads from its line: a `sleep` whose arguments add to
# LONG_SLEEP seconds or more, and this tool's `gate wait <id>` (or `--chain`) on a job this
# helper already waited on, kept in HELPER_WAITS under the session's folder. A heredoc's body,
# a quoted word and a message are no command, so nothing in them counts. A fault says nothing.
HELPER_WAITS = "helper-waits.json"      # {"waits": [[agent_id, id], ...]}, the newest last
HELPER_WAITS_MAX = 256                  # pairs kept; the oldest go first (well under SMALL)
LONG_SLEEP = 60
WAIT_BOUND = 100                        # hw2 H1: a helper's one wait, under the engine's move
HELPER_WAIT_RULE = ("Queue the run with agentik session gate run <dir> --label <row> -- "
                    "<command> (add --within 100 to wait once), write gate | <id> running in "
                    "your hand-back and end your turn; the result reaches the coordinator.")
HELPER_WAIT_DENY = "agentik-session: denied a helper's wait."
HELPER_WAIT_SAY = "agentik-session: a helper is never the wait."
HELPER_HEAVY = ("agentik-session: this run is listed as heavy for this repo: queue it with "
                "agentik session gate run")
HELPER_HEAVY_DENY = "agentik-session: denied a helper's heavy run."      # hw9 H5
HEAVY_TELLINGS = 20                     # hw9 H3: the tellings a tree's read covers at least
HEAVY_DIR = "heavy"                     # hw9 H1: <state>/heavy/<tree's hash>.jsonl
HEAVY_CAP = 2 * 1024 * 1024             # hw9 H2: a log this long takes no more lines
HEAVY_LINE = 300                        # hw9 H2: a telling keeps the command's first 300 chars
HEAVY_KEYS = ("at", "tree", "session", "agent", "entries", "line", "cwd", "act")
HEAVY_AFTER = 40                        # hw9 H6: the lines after the read `heavy` prints
HEAVY_ACTS = ("told", "refused")        # hw9 H2: the acts the writer writes
HELPER_LAST = (                         # bs3 H1: said, never read (H3): no hook looks at it
    "Your last message is at most six lines: where your record is, the head, the gate job and "
    "its state, how many blocks, and one line for each block or thing not done. If you could "
    "not finish, its first line is \"stopped: <why>\".")
HELPER_START = (                        # hw2 H3: SubagentStart's one paragraph; bs3 H1 its end
    "agentik-session: you are a helper, and a helper never waits. Each shell call of yours ends "
    "inside two minutes. A run that may take longer is queued: agentik session gate run "
    "<absolute dir> --label <row> -- <command>, or --check for the repo's full check; add "
    "--within 100 to wait once. Write the job's id in your hand-back and end your turn: the "
    "result reaches your coordinator. Start no background shell and no sleep loop. If the "
    "engine moves a call of yours to the background, never wait on it and never kill by a "
    "command's text: stop it with TaskStop and the id it printed if you have that tool, else "
    "write that id in your hand-back. " + HELPER_LAST)
HELPER_PARK = (                         # hw4b K2: SubagentStop's block at a park
    "agentik-session: the shell {} of yours still runs, and a helper never ends its turn over "
    "a live shell. Stop it with TaskStop and that id if you have that tool, then hand back; if "
    "you have no such tool, write the id in your hand-back and end your turn again.")
CHAIN_WAIT = "--chain"                  # the chain stands for the id; no job id is an option
_TOOL_WORDS = frozenset({"agentik-session", "claude-session", "claude_session"})
_LOOP_WORDS = frozenset({"while", "until", "for"})
_RUN_WAIT = frozenset({"--wai", "--wait"})    # `gate run`'s `--wait` and its one abbreviation
_WORD = re.compile(r"[^ \t\r\n;&|<>()`]+")
_DURATION = re.compile(r"((?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"      # n429: as strtod reads
                       r"|0[xX](?:[0-9a-fA-F]+(?:\.[0-9a-fA-F]*)?|\.[0-9a-fA-F]+)"
                       r"(?:[pP][+-]?\d+)?)([smhd]?)\Z")
INNER_DEPTH = 3                         # n429: an `eval`'s or nested shell's script, read so deep
_UNREAD = re.compile(r"\b(?:sleep|while|until|for)\b")     # sw5 fix 1, F2: in a script unread
_UNIT = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}


def _unique_fields(pairs):
    """Conflicting fields cannot establish a supervisor generation or hook observation."""
    doc = dict(pairs)
    if len(doc) != len(pairs):
        raise ValueError("duplicate field in observation")
    return doc


def _regular_json(path: Path, *, unique=False) -> dict:
    """`_load_json` of a regular file only, read whole as the hook's other readers of the
    file read it: a FIFO, a folder or anything else is {}, and the read never blocks."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except (OSError, ValueError):
        return {}
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return {}
        chunks = []
        while True:
            b = os.read(fd, 1 << 20)
            if not b:
                break
            chunks.append(b)
        d = json.loads(b"".join(chunks).decode("utf-8"), object_pairs_hook=_unique_fields if unique else None)
    except (OSError, ValueError, RecursionError):
        return {}
    finally:
        os.close(fd)
    return d if isinstance(d, dict) else {}


def _helper_wait_value(payload: dict, env) -> str:
    """The resolved `helpers.wait` of the payload's session (a helper runs in its
    coordinator's), `allow` where none is read."""
    sdir = _session_dir(payload.get("session_id"), env, fallback=False)
    s = _regular_json(sdir / "resolved.json").get("session") if sdir else None
    h = s.get("helpers") if isinstance(s, dict) else None
    v = h.get("wait") if isinstance(h, dict) else None
    return v if v in ("say", "refuse") else "allow"


def _helper_heavy(payload: dict, env) -> list:
    """hw2 H4: the resolved `helpers.heavy` of the payload's session, [] where it is none or
    no list of strings."""
    sdir = _session_dir(payload.get("session_id"), env, fallback=False)
    s = _regular_json(sdir / "resolved.json").get("session") if sdir else None
    h = s.get("helpers") if isinstance(s, dict) else None
    v = h.get("heavy") if isinstance(h, dict) else None
    return v if isinstance(v, list) and all(isinstance(x, str) for x in v) else []


def _heavy_read(payload: dict, env) -> int:
    """hw9 H4: the resolved `helpers.heavy_read` of the payload's session, 0 where it is unset
    or no whole number of 0 or more."""
    sdir = _session_dir(payload.get("session_id"), env, fallback=False)
    s = _regular_json(sdir / "resolved.json").get("session") if sdir else None
    h = s.get("helpers") if isinstance(s, dict) else None
    v = h.get("heavy_read") if isinstance(h, dict) else None
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0


def _heavy_tree(payload: dict, env) -> tuple | None:
    """hw9 H1: the tree, the real path of the `cwd` in the session's `request.json`, and its
    log, `<state>/heavy/<the first 16 hex of its sha256>.jsonl`; None with no request, no
    absolute `cwd` or no id-shaped session. The request is read as a regular file alone."""
    sdir = _session_dir(payload.get("session_id"), env, fallback=False)
    cwd = _regular_json(sdir / "request.json").get("cwd") if sdir else None
    if not isinstance(cwd, str) or not os.path.isabs(cwd) or "\0" in cwd:
        return None
    real = os.path.realpath(cwd)
    key = hashlib.sha256(real.encode("utf-8", "surrogateescape")).hexdigest()[:16]
    return real, resolver.state_dir(env) / HEAVY_DIR / f"{key}.jsonl"


def _heavy_dir(path: Path, make: bool = False) -> int:
    """hw9 review 1 G3: the fd of the log's folder, `<state>/heavy`, opened `O_DIRECTORY |
    O_NOFOLLOW`; made 0700 first where `make`. OSError where it is a symlink, no folder or
    resolves outside the state root, FileNotFoundError where it is absent."""
    folder = path.parent
    if make:
        folder.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.mkdir(folder, 0o700)
        except FileExistsError:
            pass
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    if os.path.dirname(os.path.realpath(folder)) != os.path.realpath(folder.parent):
        os.close(fd)
        raise OSError(f"{folder} resolves outside the state root")
    return fd


def _heavy_lines(path: Path) -> list | None:
    """hw9 H3: the log's lines, a line's number its place in the file; [] where the log or its
    folder is absent; None where the log is no regular file, its folder is no folder of the
    state root, or it is unreadable. The read never blocks and stops past the cap's lines."""
    try:
        dfd = _heavy_dir(path)
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        return None
    try:
        fd = os.open(path.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=dfd)
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        return None
    finally:
        os.close(dfd)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        chunks, size = [], 0
        while size <= HEAVY_CAP + 65536:
            b = os.read(fd, 1 << 20)
            if not b:
                break
            chunks.append(b)
            size += len(b)
    except OSError:
        return None
    finally:
        os.close(fd)
    text = b"".join(chunks).decode("utf-8", "replace")
    lines = text.split("\n")
    return lines[:-1] if lines and lines[-1] == "" else lines


def _heavy_telling(text: str, tree: str, patterns: list) -> tuple | None:
    """hw9 H3, review 2 H1 and H2: a log line read. None where it does not parse with H2's keys
    and the writer's types (torn, blank, keyless, a key of the wrong type, `entries` no list of
    one or more strings): such a line among the first N leaves the list unjudged. Else
    `(d, ours, hits)`: `ours` where its `tree` is `tree` and its `act` one the writer writes, a
    telling of this tree that counts toward HEAVY_TELLINGS (another tree's line or a foreign
    act is skipped: no telling, no hit); `hits`, those of its entries that are entries of
    `patterns`, the list as it stands, so a list shrunk after the mark still refuses. A key it
    does not know is left alone."""
    try:
        d = json.loads(text)
    except (ValueError, RecursionError):
        return None
    if not isinstance(d, dict) or any(k not in d for k in HEAVY_KEYS):
        return None
    at, e = d["at"], d["entries"]
    typed = (isinstance(at, (int, float)) and not isinstance(at, bool)
             and isinstance(d["tree"], str) and isinstance(d["session"], str)
             and isinstance(d["agent"], str) and isinstance(d["line"], str)
             and (d["cwd"] is None or isinstance(d["cwd"], str)) and isinstance(d["act"], str)
             and isinstance(e, list) and bool(e) and all(isinstance(x, str) for x in e))
    if not typed:
        return None
    ours = d["tree"] == tree and d["act"] in HEAVY_ACTS
    return d, ours, [x for x in e if ours and x in patterns]


def heavy_judged(lines: list | None, read: int, patterns: list, tree: str) -> str | None:
    """hw9 H3: None where a tree's list is judged: `read` is HEAVY_TELLINGS or more, the log
    holds `read` lines or more, each of its first `read` lines parses with H2's keys (review 2
    H1: a line that does not is named and the list is not judged), those lines hold
    HEAVY_TELLINGS tellings of this tree or more (`_heavy_telling`: another tree's line or a
    foreign act is skipped, no telling and no hit), and each pattern of the list is hit in one
    of those tellings; else the first reason it is not. No line after `read` is looked at."""
    if lines is None:
        return "the log is unreadable"
    if read < HEAVY_TELLINGS:
        return f"helpers.heavy_read is {read}, under {HEAVY_TELLINGS}"
    if len(lines) < read:
        return f"the log holds {len(lines)} lines, under {read}"
    hit, told = set(), 0
    for k, text in enumerate(lines[:read], 1):
        t = _heavy_telling(text, tree, patterns)
        if t is None:
            return f"line {k} does not parse"
        if t[1]:
            told += 1
            hit.update(t[2])
    if told < HEAVY_TELLINGS:
        return f"the first {read} lines hold {told} tellings, under {HEAVY_TELLINGS}"
    for p in patterns:
        if p not in hit:
            return f"{p} is hit in none of the first {read} lines"
    return None


def _heavy_log(tree: tuple, payload: dict, entries: list, command: str, act: str) -> None:
    """hw9 H2: one JSON line appended to the tree's log in one `O_APPEND | O_NOFOLLOW` write,
    the folder 0700 and the file 0600; a log of HEAVY_CAP bytes or more, or no regular file,
    takes nothing. It never raises."""
    try:
        real, path = tree
        cwd = payload.get("cwd")
        line = {"at": time.time(), "tree": real, "session": _token(payload.get("session_id"), 128),
                "agent": _token(payload.get("agent_id")), "entries": entries,
                "line": command[:HEAVY_LINE], "cwd": cwd if isinstance(cwd, str) else None,
                "act": act}
        dfd = _heavy_dir(path, make=True)                # review 1 G3: the root's own folder
        try:
            fd = os.open(path.name, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW
                         | os.O_NONBLOCK, 0o600, dir_fd=dfd)
        finally:
            os.close(dfd)
        try:
            st = os.fstat(fd)
            if stat.S_ISREG(st.st_mode) and st.st_size < HEAVY_CAP:
                os.write(fd, (json.dumps(line) + "\n").encode())
        finally:
            os.close(fd)
    except Exception:                                   # noqa: BLE001 - a log never fails a hook
        pass


def heavy_report(sid, env) -> dict | str:
    """hw9 H6, `agentik session heavy`, read-only: the session's tree, its log's path and line
    count, `helpers.heavy_read` (N), whether the list is judged or the first reason not, each
    entry's hits in the first N lines and in all, and up to HEAVY_AFTER lines after N; the one
    line to say where there is no session or no tree. `not_counted` names at most HEAVY_AFTER
    of the first N lines that are no telling of this tree, `not_counted_more` counts the rest."""
    if not sid or not _SID.match(str(sid)):
        return "no session: no `helpers.heavy` to read"
    payload = {"session_id": str(sid)}
    tree = _heavy_tree(payload, env)
    if tree is None:
        return f"no tree: session {sid} has no request.json with an absolute cwd"
    patterns = list(dict.fromkeys(_helper_heavy(payload, env)))
    read = _heavy_read(payload, env)
    lines = _heavy_lines(tree[1])
    why = heavy_judged(lines, read, patterns, tree[0]) if patterns else "helpers.heavy is empty"
    rows = lines or []
    told = [_heavy_telling(t, tree[0], patterns) for t in rows]
    told = [x[0] if x and x[1] else None for x in told]
    entries = [d["entries"] if d else None for d in told]
    after = [{"n": k, "counted": d is not None, "act": d["act"] if d else None,
              "entries": entries[k - 1], "line": (d["line"] if d else t)[:HEAVY_LINE]}
             for k, (t, d) in enumerate(zip(rows[read:read + HEAVY_AFTER],
                                            told[read:read + HEAVY_AFTER]), read + 1)]
    skipped = [k for k, d in enumerate(told[:read], 1) if d is None]   # review 2 H3: bounded
    return {"schema": "agentik.session.heavy/1", "tree": tree[0], "log": str(tree[1]),
            "lines": len(rows), "read": read, "judged": why is None, "why": why,
            "not_counted": skipped[:HEAVY_AFTER],
            "not_counted_more": len(skipped[HEAVY_AFTER:]),
            "entries": [{"pattern": p,
                         "read": sum(1 for e in entries[:read] if e and p in e),
                         "all": sum(1 for e in entries if e and p in e)} for p in patterns],
            "after": after}


def _heavy_not_counted(ks: list, more: int) -> str:
    """hw9 H6, review 2 H3: the `not counted` line, `ks` named and `more` counted."""
    named, rest = ", ".join(f"line {k}" for k in ks), f"{more} more" if more else ""
    return "not counted: " + " and ".join(x for x in (named, rest) if x)


def heavy_report_lines(d: dict) -> list:
    """hw9 H6: `heavy_report`'s text form, every line with `?` for a character that does not
    print (review 1 F4)."""
    out = [f"tree: {d['tree']}", f"log: {d['log']}, {d['lines']} lines",
           f"read: {d['read']}, " + ("judged" if d["judged"] else f"not judged: {d['why']}")]
    if d["not_counted"]:                                # review 2 H3: within HEAVY_LINE
        nc, shown = d["not_counted"], []
        total = len(nc) + d.get("not_counted_more", 0)
        for k in nc:
            more = total - len(shown) - 1
            if len(_heavy_not_counted(shown + [k], more)) > HEAVY_LINE:
                break
            shown.append(k)
        out.append(_heavy_not_counted(shown, total - len(shown)))
    out += [f"{e['pattern']}: {e['read']} in the first {d['read']}, {e['all']} in all"
            for e in d["entries"]]
    if d["after"]:
        out.append(f"after {d['read']}:")
        out += [f"  {a['n']} " + (f"{a['act']} {', '.join(a['entries'])}: " if a["counted"]
                                  else "not counted: ") + a["line"] for a in d["after"]]
    return ["".join(ch if ch.isprintable() else "?" for ch in x) for x in out]


def _tool_args(c) -> list | None:
    """The words after this tool's name (`agentik session`, the launcher, its old name), None
    for another command."""
    args = list(c.args)
    if c.name == "agentik" and args[:1] == ["session"]:
        return args[1:]
    return args if c.name in _TOOL_WORDS else None


def _run_waits(args: list) -> bool:
    """hw2 H1: a `gate run` whose own words, before the `--` that starts the job's command, hold
    `--wait` (or `--wai`, its one unambiguous abbreviation)."""
    for a in args:
        if a == "--":
            return False
        if a in _RUN_WAIT:
            return True
    return False


def _wait_unbounded(args: list) -> bool:
    """hw2 H1: a `gate wait` the CLI would run (its parser takes the words, no help, an id or
    `--chain`) with no `--timeout` or one over WAIT_BOUND. Build 2, R2: a timeout not read as a
    plain finite number (a variable, a substitution, an expansion, any other word) is no bound."""
    try:
        ns, extras = _wait_parser(str).parse_known_intermixed_args(args)
    except (ValueError, TypeError):
        return False
    if extras or ns.help or not (ns.chain or isinstance(ns.id, str)):
        return False
    if ns.timeout is None:
        return True
    try:
        t = float(ns.timeout)
    except ValueError:
        return True
    return not (math.isfinite(t) and t <= WAIT_BOUND)


_PAREN_OPEN = ("(", shellreader._MASK["("])     # a paren as written, and as the mask hides it
_PAREN_SHUT = (")", shellreader._MASK[")"])
_TICKS = ("`", shellreader._MASK["`"])
_BREAKS = " \t\n;&|<>" + "".join(_PAREN_OPEN + _PAREN_SHUT + _TICKS)    # a word starts after one
_KEYWORD = re.compile("(?:[a-z]+|!|\\{)(?=[" + re.escape(_BREAKS) + "]|\\Z)")   # n428: as _KEY


def _masked(text: str) -> str:
    """The reader's own mask of a line: its heredoc bodies out, its comments dropped."""
    return shellreader._mask(shellreader._here_scan(text)[0])


def _unquoted(text: str, frames: list | None = None) -> str:
    """The reader's masked text with each quoted span and each backslashed character turned
    into one `_`, so no word in quotes is read. Build 2, R1: the text of a `$(...)` or of
    backticks inside double quotes is kept and read afresh, its own quotes blanked in turn.
    Build 3, S1: in that text a comment, a `#` at a word's start, is dropped up to its newline,
    in backticks up to a backtick, as the mask drops one outside quotes.
    n428: in a substitution's text a `$(` opens a `$(` frame and, in a `$(` frame, a backtick
    opens a backtick frame; a `$(` frame counts its `case`s at a command's start, as the mask
    does, so a pattern's `)` closes nothing; a substitution's closing mark is no break, so a
    `#` glued to it starts no comment. sw5 fix 1, F1: the cases are counted per paren depth,
    so a pattern's `)` in a group is read against the group's cases before it closes one;
    the text of each `$(` frame that counted a `case` is added to `frames`, where the reader's
    own read of such a frame in quotes can end it early. sw12b, n428: a cased frame marks the
    `$(` frame around it as cased when it closes, so an enclosing frame is read again too.
    Review 1 of sw12b, B2 and B3: each frame in `frames` is (its text with each cased frame in
    it blanked to `$( )`, its whole text where it is outermost, else None), a frame after the
    frames it holds; each character is copied into one frame's text, so the cost stays linear
    in the line however deep the frames nest. Review 2 of sw12b, B1: the whole text is wrapped
    as the frame sits, `"$(...)"` in double quotes and `$(...)` directly under a backtick,
    whose text the reader reads unquoted."""
    masked = _masked(text)
    starts = {}     # id of an open `$(` frame: [where its text starts, whether it held a case,
    opened = []     # its cased frames' spans, the id of the frame around it]; `opened`: the ids
    out, i, n, start, cmd = [], 0, len(masked), False, False    # of the open `$(` frames
    stack = []      # the open frames: a quote, or inside double quotes "`" or, for `$(`, the
    while i < n:    # cases open at each paren depth; `cmd`: at a command's start, where `case`
                    # and `esac` count
        c = masked[i]
        top = stack[-1] if stack else None
        sub = top == "`" or isinstance(top, list)
        if top == "'":
            if c == "'":
                stack.pop()
            i += 1
            continue
        if top == '"':
            if c == "\\":
                i += 2
                continue
            if c == '"':
                stack.pop()
            elif c == "$" and masked[i + 1:i + 2] in _PAREN_OPEN:
                stack.append([0])
                starts[id(stack[-1])] = [i + 2, False, [], opened[-1] if opened else None,
                                         '"$(%s)"']
                opened.append(id(stack[-1]))
                out.append(" ")
                i, start, cmd = i + 1, True, True
            elif c in _TICKS:
                stack.append("`")
                out.append(" ")
                start = cmd = True
            i += 1
            continue
        if c == "\\":                   # a line's own text, or a substitution's in quotes
            out.append("_")
            i, cmd, start = i + 2, cmd and not start, False
            continue
        if c == "#" and start and sub:
            while i < n and masked[i] != "\n" and not (top == "`" and masked[i] in _TICKS):
                i += 1
            continue
        if sub and c == "$" and masked[i + 1:i + 2] in _PAREN_OPEN:     # n428: in any frame
            stack.append([0])
            starts[id(stack[-1])] = [i + 2, False, [], opened[-1] if opened else None,
                                     "$(%s)" if top == "`" else '"$(%s)"']  # review 2, B1
            opened.append(id(stack[-1]))
            out.append("  ")
            i, start, cmd = i + 2, True, True
            continue
        if start and c not in _BREAKS:              # a word starts
            m = _KEYWORD.match(masked, i) if cmd else None
            w = m.group() if m else ""
            if isinstance(top, list):
                top[-1] += (w == "case") - (w == "esac" and top[-1] > 0)
            if w == "case" and opened:              # sw12b, n428: the innermost frame;
                starts[opened[-1]][1] = True        # it marks the ones around it as it closes
            cmd = w in shellreader._LEAD
        elif c in ";&|\n" or c in _PAREN_OPEN:
            cmd = True
        start = c in _BREAKS
        if c in "'\"":
            stack.append(c)
            out.append("_")
        elif top == "`" and c in _TICKS:
            stack.pop()
            out.append(" ")
            start = cmd = False                     # n428: a closing mark is no break
        elif isinstance(top, list) and c in _TICKS:     # n428: a backtick in a `$(` frame
            stack.append("`")
            out.append(" ")
            cmd = True
        elif isinstance(top, list) and (c in _PAREN_OPEN or c in _PAREN_SHUT):
            if c in _PAREN_OPEN:
                top.append(0)                       # sw5 fix 1, F1: a depth's own cases
            elif top[-1]:                           # n428: a `case` pattern's `)`
                cmd = True
            elif len(top) > 1:
                top.pop()
            else:
                at, cased, held, up, wrap = starts.pop(id(top))
                opened.pop()
                if cased and up is not None:        # sw12b: the frame around it is cased
                    starts[up][1] = True
                    starts[up][2].append((at, i))
                if cased and frames is not None:    # review 1 of sw12b, B2, B3: blanked
                    parts, k = [], at
                    for a, b in held:
                        parts += [masked[k:a], " "]
                        k = b
                    parts.append(masked[k:i])
                    frames.append(("".join(parts).translate(shellreader._UNMASK),
                                   None if up is not None
                                   else wrap % masked[at:i].translate(shellreader._UNMASK)))
                stack.pop()
                start = cmd = False                 # n428: a closing mark is no break
            out.append(" ")
        else:
            out.append(c)
        i += 1
    return "".join(out)


def _typed_names(tokens: list) -> dict:
    """Build 3, S2: the line's words holding a `/`, found once per line, keyed by their base
    name alone and by it with the word after them."""
    index = {}
    for k, t in enumerate(tokens):
        if "/" in t:
            base = os.path.basename(t)
            index.setdefault((base, None), set()).add(t)
            if k + 1 < len(tokens):
                index.setdefault((base, tokens[k + 1]), set()).add(t)
    return index


def _heavy_forms(c, index: dict) -> set:
    """Build 2, R3: a command's words joined by one space, as typed and with the path dropped
    from its name. The typed name is a word of the line holding a `/` whose base name is the
    command's and that its first argument follows."""
    forms = {" ".join([c.name, *c.args])}
    first = c.args[0].split()[:1] if c.args else []
    for t in index.get((c.name, first[0] if first else None), ()):
        if t != c.name:
            forms.add(" ".join([t, *c.args]))
    return forms


def _shell_scripts(cmds) -> list:
    """The `-c` script of each first-level shell the reader yields."""
    texts = []
    for c in cmds:
        if c.level == 0 and c.name in shellreader._SHELLS5:
            kind, k = shellreader._script(c.args)
            if kind == "c" and k is not None:
                texts.append(c.args[k])
    return texts


def _loops(command: str, cmds, inner=()) -> bool:
    """hw2 H1, L10: `while`, `until` or `for` as a word of the line's masked text, or of a
    first-level shell's `-c` script the reader yields; n429: or of a script in `inner`."""
    texts = [command, *inner, *_shell_scripts(cmds)]
    return any(w in _LOOP_WORDS for t in texts for w in _WORD.findall(_unquoted(t)))


def _frames_again(texts: list, here, env) -> tuple:
    """sw5 fix 1, F1: the commands of each cased `$(` frame in quotes in `texts`, read again,
    and the sleeps among them the reader missed, so those reach the line's sum once. sw12b,
    n428 (sw5 review 2 F2): an `eval`'s and a shell's script is searched too. Review 1 of
    sw12b: each frame is read with the cased frames it holds blanked, as each of those is read
    on its own (B2, B3); a frame's sleeps are matched against the reader's own read of its
    outermost frame alone, as it sits, never against a sleep outside it (B1), and that read is
    made only where the frames hold a sleep."""
    again, missed = [], []
    for t in texts:
        frames, group = [], []
        _unquoted(t, frames)
        for blank, whole in frames:
            group += shellreader.commands(blank, here, env)[0]
            if whole is None:
                continue
            found = [c for c in group if _sleep_args(c) is not None]
            if found:
                seen = {}
                for c in shellreader.commands(whole, here, env)[0]:
                    sa = _sleep_args(c)
                    if sa is not None:
                        seen[tuple(sa)] = seen.get(tuple(sa), 0) + 1
                for c in found:
                    sa = tuple(_sleep_args(c))
                    if seen.get(sa, 0) > 0:
                        seen[sa] -= 1               # F1: the reader's own, counted once
                    else:
                        missed.append(c)
            again += group
            group = []
        again += group                              # a frame left open: judged, not summed
    return again, missed


def _sleep_seconds(args: list) -> float | None:
    """GNU sleep's sum of its arguments, None where one is not read as a duration. n429: a
    number is read as strtod reads it, an exponent and a hex number included."""
    total = 0.0
    for a in args or [None]:
        if isinstance(a, str) and a[:1] == "+":         # sw5 fix 1: strtod takes a sign
            a = a[1:]
        if isinstance(a, str) and a.lower() in ("inf", "infinity"):     # and is case-blind
            return math.inf
        m = _DURATION.match(a) if isinstance(a, str) else None
        if m is None:
            return None
        num = m.group(1)
        try:
            v = float.fromhex(num) if num[:2] in ("0x", "0X") else float(num)
        except OverflowError:
            v = math.inf
        total += v * _UNIT[m.group(2)]
    return total


def _sleep_args(c) -> list | None:
    """The arguments of a `sleep` the command runs, None where it runs none. n429: a wrapper
    the reader kept as the command, since it was named by a path (`/usr/bin/env sleep 90`),
    is read past as the reader reads a bare one."""
    words, name = [c.name, *c.args], c.name     # the reader's name is a base name already
    for _ in range(INNER_DEPTH + 1):
        if name == "sleep":
            return words[1:]
        if name not in shellreader._WRAPPERS:
            return None
        i, _, split = shellreader._head([name, *words[1:]], set())
        if split is not None or i >= len(words):
            return None
        words = words[i:]
        name = os.path.basename(words[0])
    return None


def _inner(cmds, here, env) -> tuple:
    """n429: (the commands, the scripts, whether a script went unread) of each `eval`'s words
    joined and each nested shell's `-c` script (one the reader yields past level 0, whose
    script it does not read), read again by the reader down to INNER_DEPTH. sw5 fix 1, F2: the
    `-c` script of a shell a fresh read yields at its level 0 joins the scripts, for the loop
    words; a script past INNER_DEPTH that holds a sleep or a loop word goes unread."""
    found, texts, todo, deep = [], [], [(c, 0) for c in cmds], False
    while todo:
        c, depth = todo.pop(0)
        text = None
        if c.name == "eval" and c.args:
            text = " ".join(c.args)
        elif c.name in shellreader._SHELLS5 and c.level > 0:     # level 0's: the reader's
            kind, k = shellreader._script(c.args)
            text = c.args[k] if kind == "c" and k is not None else None
        if text is None:
            continue
        if depth >= INNER_DEPTH:
            deep = deep or _UNREAD.search(text) is not None
            continue
        got, _ = shellreader.commands(text, here, env)
        texts.append(text)
        for g in got:
            if g.level == 0 and g.name in shellreader._SHELLS5:     # F2: the reader's own
                kind, k = shellreader._script(g.args)
                if kind == "c" and k is not None:
                    texts.append(g.args[k])
        found += got
        todo += [(g, depth + 1) for g in got]
    return found, texts, deep


def _seconds_word(n: float) -> str:
    if math.isinf(n):
        return "infinity"
    return str(int(n)) if n == int(n) else f"{n:.3f}".rstrip("0")


class _WaitWords(argparse.ArgumentParser):
    """`gate wait`'s words, read by argparse's own rules: an error raises, nothing prints."""

    def error(self, message):
        raise ValueError(message)


def _wait_parser(timeout=float) -> argparse.ArgumentParser:
    """The options `cli`'s `gate wait` parser takes (a test holds the two alike), `--help` a
    flag here so that it prints nothing; `timeout` the type `--timeout`'s value is read as."""
    p = _WaitWords(prog="gate wait", add_help=False)
    p.add_argument("-h", "--help", action="store_true")
    p.add_argument("id", nargs="?")
    p.add_argument("--chain", action="store_true")
    p.add_argument("--timeout", type=timeout, metavar="SECONDS")
    p.add_argument("--json", action="store_true")
    p.add_argument("--strict", action="store_true")
    return p


def _wait_id(c) -> str | None:
    """The job a command of this tool's `gate wait` names, its words read as the CLI's parser
    reads them (an abbreviation of an option is that option, so `--time 540` skips its value):
    the id, CHAIN_WAIT for `--chain`; None for any other command, a line the parser refuses
    or asks help of, and an id not read (a variable, a substitution)."""
    args = list(c.args)
    if c.name == "agentik" and args[:1] == ["session"]:
        args = args[1:]
    elif c.name not in _TOOL_WORDS:
        return None
    if args[:2] != ["gate", "wait"]:
        return None
    try:
        ns, extras = _wait_parser().parse_known_intermixed_args(args[2:])
    except (ValueError, TypeError):
        return None
    if extras or ns.help:
        return None
    if ns.chain:
        return CHAIN_WAIT
    job = ns.id
    if not isinstance(job, str) or "$" in job or "`" in job:
        return None
    return _token(job, 96)


def _helper_wait(payload: dict, env) -> dict | None:
    """Packet nw3-helper-wait R2 to R8: a helper's Bash under `say` or `refuse` whose line
    holds a long sleep or a second wait on one job: the denial (`refuse`) or the passing call's
    context (`say`); None otherwise, under `allow` and for the main thread; a fault raises on to
    `_gated`, which denies the call, named (Q5), and gives None on another tool. A
    first wait is recorded only where the call passes. hw2 H1, after nw3's two and in this
    order: a background shell, `gate run --wait`, a `gate wait` with no bound of WAIT_BOUND s or
    less, the line's sleeps adding to a minute, a sleep on a line whose masked text holds a loop
    word; one clause is said, the first. hw2 H4: a command `helpers.heavy` lists is told as
    context on the passing call. hw9 H2, H5: each telling is logged in its tree's log; under
    `refuse`, where no wait clause stands and `heavy_judged` judges the tree, the run is refused
    and logged `refused`; a wait clause's denial logs nothing."""
    if not payload.get("agent_id") or payload.get("tool_name") != "Bash":
        return None
    try:
        value = _helper_wait_value(payload, env)
        if value == "allow":
            return None
        ti = payload.get("tool_input")
        command = ti.get("command") if isinstance(ti, dict) else None
        if not isinstance(command, str):
            return None
        cwd = payload.get("cwd")
        here = cwd if isinstance(cwd, str) and os.path.isabs(cwd) and "\0" not in cwd else None
        cmds, _ = shellreader.commands(command, here, env)
        sdir = _session_dir(payload.get("session_id"), env, fallback=False)
        aid = _token(payload.get("agent_id"))
        doc = _small_json(sdir / HELPER_WAITS) or {}
        waits = [w for w in doc.get("waits") or [] if isinstance(w, list) and len(w) == 2]
        seen = {(a, j) for a, j in waits}
        clause, new = None, []
        slept, run_wait, unbounded = 0.0, False, False      # hw2 H1: judged after nw3's two
        sleeps = heavy = False
        patterns = _helper_heavy(payload, env)
        tokens = [t.strip("'\"" + "".join(_TICKS[1:] + _PAREN_OPEN[1:] + _PAREN_SHUT[1:]))
                  for t in _WORD.findall(_masked(command))] if patterns else []
        typed = _typed_names(tokens)
        hit = set()                                          # hw9 H2: the patterns matched
        for c in cmds:
            if patterns:
                forms = _heavy_forms(c, typed)
                m = {p for p in patterns if any(fnmatch.fnmatchcase(f, p) for f in forms)}
                if m:
                    heavy = True                             # hw2 H4: told
                    hit |= m
            sa = _sleep_args(c)
            if sa is not None:
                sleeps = True
                n = _sleep_seconds(sa)
                slept += n or 0.0
                if clause is None and n is not None and n >= LONG_SLEEP:
                    clause = f"a sleep of {_seconds_word(n)} s"
                continue
            words = _tool_args(c)
            if words is not None and words[:2] == ["gate", "run"]:
                run_wait = run_wait or _run_waits(words[2:])
            if words is not None and words[:2] == ["gate", "wait"]:
                unbounded = unbounded or _wait_unbounded(words[2:])
            j = _wait_id(c)
            if j is None:
                continue
            if (aid, j) in seen:
                clause = clause or ("a second wait on the chain" if j == CHAIN_WAIT
                                    else f"a second wait on {j}")
                continue
            seen.add((aid, j))
            new.append([aid, j])
        inner, scripts, deep = _inner(cmds, here, env)
        again, missed = _frames_again([command, *_shell_scripts(cmds), *scripts], here, env)
        for c in missed:                                     # sw12b, n428 (sw5 r2 F3)
            slept += _sleep_seconds(_sleep_args(c)) or 0.0
        for k, c in enumerate(inner + again):                # n429: a sleep's judgement alone
            sa = _sleep_args(c)
            if sa is not None:
                sleeps = True
                n = _sleep_seconds(sa)
                slept += (n or 0.0) if k < len(inner) else 0.0      # F1: the reader's, once
                if clause is None and n is not None and n >= LONG_SLEEP:
                    clause = f"a sleep of {_seconds_word(n)} s"
        clause = (clause or (ti.get("run_in_background") is True and "a background shell")
                  or (run_wait and "gate run --wait")
                  or (unbounded and f"a wait with no bound of {WAIT_BOUND} s or less")
                  or (slept >= LONG_SLEEP and f"sleeps of {_seconds_word(slept)} s")
                  or (sleeps and _loops(command, cmds, scripts) and "a sleep in a loop")
                  or (deep and "a sleep or loop nested past the reader's reach")
                  or None)
        if clause and value == "refuse":
            return _deny(f"agentik-session: an agent is never the wait ({clause}). "
                         + HELPER_WAIT_RULE, HELPER_WAIT_DENY)
        tree = _heavy_tree(payload, env) if heavy else None
        entries = list(dict.fromkeys(p for p in patterns if p in hit))
        if (tree and value == "refuse" and not clause
                and heavy_judged(_heavy_lines(tree[1]), _heavy_read(payload, env),
                                 patterns, tree[0]) is None):
            _heavy_log(tree, payload, entries, command, "refused")      # hw9 H5
            return _deny(f"agentik-session: a helper's heavy run is refused ({entries[0]}). "
                         + HELPER_WAIT_RULE, HELPER_HEAVY_DENY)
        if tree:
            _heavy_log(tree, payload, entries, command, "told")         # hw9 H2
        if new:
            store.write_private(sdir / HELPER_WAITS,
                                 json.dumps({"waits": (waits + new)[-HELPER_WAITS_MAX:]}))
        told = ([f"agentik-session: an agent is never the wait ({clause}). " + HELPER_WAIT_RULE]
                if clause else []) + ([HELPER_HEAVY] if heavy else [])
        if told:
            out = {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                          "additionalContext": "\n\n".join(told)}}
            if clause:
                out["systemMessage"] = HELPER_WAIT_SAY
            return out
    except Exception:                                   # noqa: BLE001  (R8: a fault passes)
        if _fails_closed(payload.get("tool_name")):     # Q5: a FAILS_CLOSED call, to _gated
            raise
        return None
    return None


MAIN_WAIT = ("agentik-session: a foreground wait holds this session's turn, so the owner's "
             "messages and lines wait behind it ({}). Run the same command with "
             "run_in_background: true and end the turn: its end wakes you.")


def _main_wait(payload: dict, env) -> dict | None:
    """mw1: the main thread's foreground Bash under `say` or `refuse`, judged by three of
    `_helper_wait`'s clauses: denied, or told as context; None otherwise. A fault raises on to
    `_gated` (Q5) on a FAILS_CLOSED call, and gives None on another."""
    ti = payload.get("tool_input")
    ti = ti if isinstance(ti, dict) else {}     # no tool_input, or no dict: no command to judge
    try:
        if payload.get("agent_id") or ti.get("run_in_background") is True:
            return None
        value, cwd = _helper_wait_value(payload, env), payload.get("cwd")
        command = ti.get("command")
        if value == "allow" or not isinstance(command, str):
            return None
        here = cwd if isinstance(cwd, str) and os.path.isabs(cwd) and "\0" not in cwd else None
        cmds = shellreader.commands(command, here, env)[0]
        ws = [w for w in map(_tool_args, cmds) if w]
        slept = sum(_sleep_seconds(c.args) or 0.0 for c in cmds if c.name == "sleep")
        clause = (any(w[:2] == ["gate", "run"] and _run_waits(w[2:]) for w in ws)
                  and "gate run --wait"
                  or any(w[:2] == ["gate", "wait"] and _wait_unbounded(w[2:]) for w in ws)
                  and f"a wait with no bound of {WAIT_BOUND} s or less"
                  or slept >= LONG_SLEEP and f"sleeps of {_seconds_word(slept)} s")
        if clause and value == "refuse":
            return _deny(MAIN_WAIT.format(clause), None)
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext":
                                       MAIN_WAIT.format(clause)}} if clause else None
    except Exception:                                   # noqa: BLE001  (a fault passes)
        if _fails_closed(payload.get("tool_name")):     # Q5: a FAILS_CLOSED call, to _gated
            raise
        return None


MODEL_REC = "model.json"    # the session's model: SessionStart's, then each PostModelSwitch's
MODEL_UNKNOWN = ("the session's model is not known (no record yet, or a switch its records "
                 "have not both seen: retry after one tool call)")


def _model_stamp(payload: dict, env, model, source: str) -> None:
    if isinstance(model, str) and model.strip() and not payload.get("agent_id"):
        _stamp(payload, env, MODEL_REC, {"model": model.strip()[:128], "from": source,
                                         "at": time.time()})


def post_model_switch(payload: dict, env=None) -> dict:
    """Packet wfg R6: the switch's `to_model` is the session's model from here on."""
    _model_stamp(payload, os.environ if env is None else env, payload.get("to_model"), "switch")
    return {}


def _session_family(payload: dict, env) -> str | None:
    """The session's model family as its records give it: `model.json` and the meter's last
    main-thread line. None for a helper's payload, with no record, when the two disagree
    (a switch one of them has not seen yet), or when finding or reading the records raises
    (row nw7: a state home that cannot be expanded). None is a session not known, which
    `_spawn_rule` treats as denying a Fable helper alone."""
    if payload.get("agent_id"):
        return None
    seen = set()
    try:
        sdir = _session_dir(payload.get("session_id"), env, fallback=False)
        if sdir is None:
            return None
        for name in (MODEL_REC, "meter.json"):
            m = _load_json(sdir / name).get("model")
            if isinstance(m, str) and m:
                seen.add(workflowguard.family(m) or "other")
    except Exception:                                   # noqa: BLE001  (nw7: as the caller)
        return None
    return seen.pop() if len(seen) == 1 else None


# Packet b1 R6: a call may name its model or use an agent type that names its own (a caller's
# `model` outranks the agent file); the rule's code already passes a call with none.
WORKFLOW_DENY = ("agentik-session: Workflow denied: this suite runs no workflows. Spawn helpers "
                 "with the Agent tool: name the model, or use an agent type whose definition "
                 "names its own. Do not call Workflow again.")

# Packet sr1b G3: the pin rule's one line. It says the task as it is (`security.TASK`), the
# pin, the condition that failed and the verb that starts such a session; it never names a
# call's own model as a remedy (design/38 item 5).
PIN_DENY = ("agentik-session: {tool} denied: this session's profile pins every helper to "
            "{pin}, and {why}. {task} Its helpers start only in a session that `agentik "
            "session security-review` started, as an agent type whose own definition names "
            "{pin}.")


def _session_pin(session_id, env) -> str | None:
    """sr1b G1: the resolved `helpers.model` of the session, read as `_helper_wait_value`
    reads `helpers.wait`; None where none is read, finding the records raising too (nw7: a
    state home that cannot be expanded), which `_pin_rule` denies only under the verb."""
    try:
        sdir = _session_dir(session_id, env, fallback=False)
    except Exception:                                   # noqa: BLE001  (nw7, as _session_family)
        return None
    s = _regular_json(sdir / "resolved.json").get("session") if sdir else None
    h = s.get("helpers") if isinstance(s, dict) else None
    v = h.get("model") if isinstance(h, dict) else None
    return v if isinstance(v, str) and v else None


def _pin_rule(payload: dict, env) -> str | None:
    """Packet sr1b G1, G2: for an Agent or Task call in a session whose profile pins its
    helpers, the line that denies it, else None. It passes only where the engine was started
    with the pin's three variables, the call names no model, its type's own model is the
    pin (a built-in type, with no definition, is denied), and every helper the session ran
    so far ran on the pin. With no pin read it passes, unless `AGENTIK_SECURITY_RUN` says the
    verb started this session: then it denies (ruling 1, fail closed)."""
    from . import security
    pin = _session_pin(payload.get("session_id"), env)
    tool = _token(payload.get("tool_name"))
    if pin is None:
        if not env.get(security.RUN_VAR):
            return None
        return (f"agentik-session: {tool} denied: {security.RUN_VAR} says `agentik session "
                "security-review` started this session, but no helpers.model is read from its "
                f"resolved profile, so no helper starts. {security.TASK} Start it again with "
                "`agentik session security-review`.")
    pin_t = _token(pin)
    ti = payload.get("tool_input")
    ti = ti if isinstance(ti, dict) else {}
    why = None
    if env.get(security.MODEL_VAR) != pin:
        why = f"the engine was not started with {security.MODEL_VAR}={pin_t}"
    elif env.get(security.FORCE_VAR) != "1":
        why = f"the engine was not started with {security.FORCE_VAR}=1"
    elif not env.get(security.RUN_VAR):
        why = f"the engine was not started by the verb ({security.RUN_VAR} is not set)"
    elif ti.get("model") not in (None, ""):
        why = (f"the call names {_token(ti.get('model'))}, while a helper here runs on its "
               "type's own model alone")
    else:
        typ = ti.get("subagent_type")
        own = _agent_model(ti, payload, env)
        if not security.matches(own, pin):
            why = (f"agent type {_token(typ)} names {_token(own)}" if own else
                   f"agent type {_token(typ)} has no definition that names a model")
    tp = payload.get("transcript_path")
    if why is None and not (isinstance(tp, str) and tp):
        why = "the call's payload names no transcript, so its helpers cannot be read"
    if why is None:
        try:
            seen = security.helper_models(tp)
        except security.Unread as e:
            seen, why = {}, f"its helpers' transcripts were not read whole ({e})"
        for agent, ids in seen.items():
            off = [m for m in ids if not security.matches(m, pin)]
            if off:
                why = (f"helper {_token(agent)} of this session ran on "
                       f"{','.join(_token(m) for m in off[:3])}, so no further helper starts")
                break
    if why is None:
        return None
    return PIN_DENY.format(tool=tool, pin=pin_t, why=why, task=security.TASK)


def _house_rules_off(payload: dict, env) -> bool:
    """Packet ux-answers-hooks R1 (hq entry 20): True only where the session's resolved file
    says `house_rules: off`, which the resolver writes from the user file's setting under a
    profile that does not keep them. No file, another value or any fault: False, the rules
    hold (fail closed)."""
    try:
        sdir = _session_dir(payload.get("session_id"), env, fallback=False)
        s = _regular_json(sdir / "resolved.json").get("session") if sdir else None
        return isinstance(s, dict) and s.get("house_rules") == "off"
    except Exception:                                   # noqa: BLE001  (the rules hold)
        return False


def _spawn_rule(payload: dict, env, later: list | None = None) -> str | None:
    """The one line that denies this spawn, else None. Packet wfd: every Workflow call is
    denied, first and unconditionally, its call unread (no script, no path, no name), so the
    rule cannot raise and cannot fail open. Packet wfg R5: a Fable helper on Agent or Task
    starts only under a Fable session, and an unknown session model denies it. Packet h6
    R1: under a session of a family `tiers.ORDER` ranks, a helper of a family above it is
    denied too; a session not known, or of no ranked family, denies a Fable helper alone.
    Packet sr1b G4: after the Workflow denial and before the family rule, `_pin_rule`'s line
    where the session's profile pins its helpers. Packet ux-answers-hooks R1: where
    `_house_rules_off`, the Workflow denial and the family rule are off; the pin rule holds.
    Row s2-fable-reviews-under-opus: where the session's `helpers.fable` is `review`,
    `_fable_review` rules on a main thread's Fable helper under a ranked lower family; for a
    call it passes, `later` takes the step that counts it (`_fable_count`'s arguments), which
    the caller runs after the role rule; with no `later` it is counted here."""
    from . import tiers
    tool = payload.get("tool_name")
    if tool == "Workflow":
        return None if _house_rules_off(payload, env) else WORKFLOW_DENY
    if tool not in ("Agent", "Task"):
        return None
    pinned = _pin_rule(payload, env)
    if pinned:
        return pinned
    if _house_rules_off(payload, env):
        return None
    ti = payload.get("tool_input")
    ti = ti if isinstance(ti, dict) else {}
    model = ti.get("model")
    named = isinstance(model, str) and bool(model)      # h5 R1: the call outranks the file
    if not named:
        model = _agent_model(ti, payload, env)
    helper = workflowguard.family(model)
    if helper not in tiers.ORDER:                       # h6 R2: no family passes
        return None
    parent = _session_family(payload, env)
    if helper != "fable":                               # h6 R1, R3: another family's line
        if parent not in tiers.ORDER or tiers.ORDER.index(helper) >= tiers.ORDER.index(parent):
            return None
        names = (f"the call names {_token(model)}" if named else
                 f"agent type {_token(ti.get('subagent_type'))} names {_token(model)}")
        return ("agentik-session: a helper starts only at or below its session's family: "
                f"this one runs {parent}, and {names}, family {helper}. "
                f"Name model: '{parent}' on the call.")
    if parent == "fable":
        return None
    review = _fable_review(payload, env, ti, parent)    # row s2-fable-reviews-under-opus
    if review is not None:
        line, count = review
        if count is not None and later is None:
            return _fable_count(*count)[0]
        if count is not None:
            later.append(count)
        return line
    runs = MODEL_UNKNOWN if parent is None else f"this one runs {parent}"
    if not named:                                       # h5 R3: the type named it
        return ("agentik-session: a Fable helper starts only under a Fable session: "
                f"{runs}, and agent type {_token(ti.get('subagent_type'))} names "
                f"{_token(model)}. Name model: 'opus' on the call.")
    return ("agentik-session: a Fable helper starts only under a Fable session: "
            + runs + ". Name model: 'opus', or use an agent type that names its own model.")


# Row s2-fable-reviews-under-opus: every tool an agent type's own `tools:` list may hold for the
# type to be a reviewer (fix 1 item 1: any other word, whatever it does, refuses); the state file
# that keeps the count and its lock, and how long a call waits for the lock.
FABLE_TOOLS = ("Read", "Grep", "Glob", "LS", "NotebookRead", "Bash", "BashOutput", "KillShell",
               "Write", "TaskStop", "TodoWrite", "WebFetch", "WebSearch")
# the keys that give a type tools beyond that list: Claude Code adds Read, Write and Edit for
# `memory`, and `mcpServers` brings a server's own
FABLE_KEYS = ("memory", "mcpServers")
FABLE_COUNT = "fable.json"
FABLE_LOCK = ".fable.lock"
FABLE_LOCK_WAIT = 2.0
FABLE_SETTING = ("the setting helpers.fable_max is raised only by the person, in the user "
                 "file's defaults or the session's profile (a repository's file cannot set it), "
                 "and holds from the next session or the next `set`")
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _fable_setting(sdir) -> tuple:
    """(`helpers.fable`, `helpers.fable_max`) of the session's resolved file; ("off", 2) where
    neither is read, which is the rule as at the base."""
    s = _regular_json(sdir / "resolved.json").get("session") if sdir else None
    h = s.get("helpers") if isinstance(s, dict) else None
    h = h if isinstance(h, dict) else {}
    top = h.get("fable_max")
    top = top if isinstance(top, int) and not isinstance(top, bool) and top >= 0 else 2
    return ("review" if h.get("fable") == "review" else "off"), top


def _fable_day() -> str:
    """This machine's local day, the one a chain's count is kept by."""
    return time.strftime("%Y-%m-%d", time.localtime(_now()))


def _whole(n) -> bool:
    return isinstance(n, int) and not isinstance(n, bool) and n >= 0


def _fable_place(sdir, env) -> tuple:
    """(folder, day, chain) of the count: the session's folder, None and None outside a chain;
    under CHAIN_VAR the chain's own folder, the local day and the chain's name, so a chain's
    restarts share one count a day. The folder is None for a name that is not a chain's."""
    name = str(env.get(CHAIN_VAR) or "")
    if not name:
        return sdir, None, None
    from . import chain
    return chain.home(resolver.state_dir(env), name), _fable_day(), name


def _fable_read(folder: Path, day) -> int | None:
    """The count kept in `folder`: 0 with no file, None where the file cannot be reached (a
    folder that cannot be searched) or cannot be read as one. Never raises. A session's file holds `used`; a chain's holds `days`, a count for each local
    day, and the count for `day` is the highest of that day's and every later one's, so a clock
    set back gives no new count."""
    try:
        os.lstat(folder / FABLE_COUNT)
    except FileNotFoundError:
        return 0
    except (OSError, ValueError):
        return None
    d = _regular_json(folder / FABLE_COUNT)
    if day is None:
        return d.get("used") if _whole(d.get("used")) else None
    days = d.get("days")
    if not isinstance(days, dict) or not all(_DAY.fullmatch(k) and _whole(n)
                                             for k, n in days.items()):
        return None
    return max([n for k, n in days.items() if k >= day], default=0)


def fable_used(sdir, env) -> tuple:
    """(count, chain) for `rules`, `status` and `describe config`: the Fable helpers used under
    `helpers.fable: review` by this session, or by the chain it is in today; None for a count
    that is not read, the chain's folder missing or out of reach. Never raises."""
    folder, day, name = _fable_place(sdir, env)
    if name is None:
        return (0 if folder is None else _fable_read(folder, None)), None
    try:
        there = folder is not None and folder.is_dir()
    except OSError:                                     # its parent cannot be searched
        there = False
    return (_fable_read(folder, day) if there else None), name


def fable_seen(sdir, env) -> tuple:
    """`fable_used` for `rules` and `status`, whose shell may not be the shown session's own, and
    a third item: None where the count is of the session or chain in force, the shown session's
    id where its own count alone is given since no chain is known for it, "" where the shell is
    in no session and shows none. Only the session's own shell has its CHAIN_VAR; for another,
    the chain is the one whose home names the session (chain.holding)."""
    if sdir is None:
        return (*fable_used(None, env), None) if env.get(CHAIN_VAR) else (None, None, "")
    if env.get("CLAUDE_CODE_SESSION_ID") == sdir.name:
        return (*fable_used(sdir, env), None)
    from . import chain
    name = chain.holding(resolver.state_dir(env), sdir.name)
    return (*fable_used(sdir, {**env, CHAIN_VAR: name or ""}), None if name else sdir.name)


def _fable_later(folder: Path, day, used: int) -> str | None:
    """The day after `day` whose count, `used`, is the one in force, a clock once set ahead
    having put it there; None where `day` itself has used as many, or it is a session's count."""
    days = _regular_json(folder / FABLE_COUNT).get("days") if day is not None else None
    if not isinstance(days, dict) or days.get(day, 0) >= used:
        return None
    return max((k for k, n in days.items() if k > day and n == used), default=None)


def _fable_take(folder: Path, day, top: int):
    """Under the folder's lock: (True, the number this call takes, 1 to `top`, None), (False, the
    number used, `_fable_later`'s day) where none is left, or a str saying why the count is not read. Two calls of
    one turn, or two sessions of one chain, run their hooks at once; the lock makes one of them
    read the other's write, so they cannot both take the last one."""
    fd = os.open(folder / FABLE_LOCK, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        until = time.monotonic() + FABLE_LOCK_WAIT
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= until:
                    return f"its count's lock was held for {FABLE_LOCK_WAIT:g} s"
                time.sleep(0.005)
        used = _fable_read(folder, day)
        if used is None:
            whose = "session" if day is None else "chain"
            return f"its count, {FABLE_COUNT} in the {whose}'s folder, cannot be read"
        if used >= top:
            return False, used, _fable_later(folder, day, used)
        doc = {"used": used + 1}
        if day is not None:
            doc = {"days": {**(_regular_json(folder / FABLE_COUNT).get("days") or {}),
                            day: used + 1}}
        tmp = folder / f".{FABLE_COUNT}.{os.getpid()}.tmp"
        try:
            tmp.write_text(json.dumps(doc) + "\n")
            os.replace(tmp, folder / FABLE_COUNT)
        except OSError:
            with contextlib.suppress(OSError):
                tmp.unlink()
            raise
        return True, used + 1, None
    finally:
        os.close(fd)


_FT_KEY = re.compile(r"([A-Za-z][A-Za-z0-9_-]*)[ \t]*:(?:[ \t]+(.*))?")
_FT_ODD = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\ufffd]")   # a break or a lost byte
# another key's value that ends on its own line, or whose next lines are indented
_FT_VALUE = re.compile(r"""[^"'\[{&!*%@`].*|(?:"(?:[^"\\]|\\.)*"|'(?:[^']|'')*'"""
                       r"""|\[[^\[\]{}"'#]*\])(?:[ \t]+\#.*)?""")
_FT_ENTRY = re.compile(r"""([^()]*)(?:\([^()\[\]{}"'#]*\))?""")


def _fable_tools(path: str, want: str | None = None) -> str | None:
    """None where the agent file at `path` states one `tools:` line that is read for certain and
    each entry, `Tool` or `Tool(...)`, is one of FABLE_TOOLS; else the words for what is wrong.
    Its own reader, stricter than `_front`, whose answer its other callers keep: the frontmatter
    is a run of `key: value` lines, and a form that another reader might take further (a comment
    in the list, a block or folded form, a value that goes on, a second list) refuses, and so
    does a key of FABLE_KEYS, whatever its value. With `want`, its one `name:` is that type's:
    a file found by its stem alone names another type, or none."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as fh:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return "has a definition that is no regular file"
            text = fh.read(_FM_BOUND).decode("utf-8", "replace")
    except (OSError, ValueError):
        return "has a definition that cannot be read"
    unsure = "has a definition whose frontmatter is not read for certain: "
    text = (text[1:] if text.startswith("\ufeff") else text).replace("\r\n", "\n")
    m = _FM_OPEN.match(text)
    end = _FM_CLOSE.search(text, m.end()) if m else None
    if end is None:
        return unsure + "it has no opening or no closing line"
    body = text[m.end():end.start()]
    if "---" in body or _FT_ODD.search(body):
        return unsure + "it holds `---` or a control character"
    value, name, last = None, None, None        # `tools:`, `name:`, and the key read last
    for line in body.split("\n"):
        line = line.rstrip(" \t")
        if not line or line[0] == "#":
            continue
        if line[0] in " \t":
            if last == "tools":
                return "has a tools list that goes on past its own line"
            continue
        k = _FT_KEY.fullmatch(line)
        if k is None:
            return unsure + "a line is no `key: value`"
        last, v = k.group(1), k.group(2) or ""
        if last in FABLE_KEYS:
            return f"states {last}, which gives it tools its list does not name"
        if last == "name" and want is not None:
            if name is not None:
                return "has a definition that states name twice"
            name = v
        if last == "tools":
            if value is not None:
                return "has a definition that states tools twice"
            value = v
        elif v and not _FT_VALUE.fullmatch(v):
            return unsure + f"the value of {_token(last)} may not end on its line"
    if value is None or value.lower() in ("", "null", "~", "[]"):
        return "has a definition with no tools list on one line"
    if "#" in value:
        return "has a tools list with a comment in it"
    if value[0] in "|>":
        return "has a tools list in a block form"
    if value[0] == "[" or value[-1] == "]":
        if not (value[0] == "[" and value[-1] == "]"):
            return "has a tools list with a bracket left open"
        words = [_fable_unquoted(w.strip(" \t")) for w in value[1:-1].split(",")]
    else:
        words = [w.strip(" \t") for w in _fable_unquoted(value).split(",")]
    for w in words:
        e = _FT_ENTRY.fullmatch(w)
        if e is None or e.group(1) not in FABLE_TOOLS:
            w = re.sub(r"[^A-Za-z0-9_.:*() -]", "", e.group(1) if e else w)[:64]
            return f"lists {w or 'an empty entry'} among its tools"
    if want is not None and _fable_unquoted(re.sub(r"[ \t]+#.*", "", name or "")) != want:
        return ("has a definition that states no `name:` of its own" if not name else
                "has a definition whose `name:` is not read for certain as the type's")
    return None


def _fable_unquoted(v: str) -> str:
    """`v` without one pair of quotes round the whole of it; any other quote stays, and no
    tool's name holds one."""
    return v[1:-1] if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"" else v


def _fable_reviewer(ti: dict, payload: dict, env) -> str | None:
    """None where the call's agent type is a reviewer: each definition of it in every folder
    passes `_fable_tools`, since the payload's folder may not be the one the session loaded its
    types from, and a definition is a file whose `name:` is the type, never its stem alone (the
    call then starts a built-in type). A plugin's type is found as `_agent_model` finds it.
    Else the words for what it is not."""
    typ = ti.get("subagent_type")
    if not isinstance(typ, str) or not typ:
        return "the call names no agent type, and a built-in type has no tools list to read"
    t = _token(typ)
    try:
        hits = _agent_hits(typ, payload, env, every=True)
    except Exception:                                   # noqa: BLE001  (no reviewer)
        hits = []
    if not hits:
        return f"agent type {t} has no definition that can be read, a file whose `name:` is it"
    for g in hits:
        why = _fable_tools(g[4], None if ":" in typ else typ)
        if why is not None:
            return f"agent type {t} {why}"
    return None


def _fable_review(payload: dict, env, ti: dict, parent) -> tuple | None:
    """Row s2-fable-reviews-under-opus: for a Fable helper under a session whose family ranks
    below Fable, (line, None) that refuses it or (None, count) that passes it so far, where the
    session's `helpers.fable` is `review`; None everywhere else (a helper's own call, a session
    of no ranked family, the setting off or not read), which leaves the family rule's line as
    at the base. It passes a reviewer type; `count` is `_fable_count`'s arguments."""
    from . import tiers
    if payload.get("agent_id") or parent not in tiers.ORDER:
        return None
    try:
        sdir = _session_dir(payload.get("session_id"), env, fallback=False)
    except Exception:                                   # noqa: BLE001  (nw7, as the rest)
        return None
    fable, top = _fable_setting(sdir)
    if fable != "review":
        return None
    why = _fable_reviewer(ti, payload, env)
    if why is not None:
        return (f"agentik-session: a Fable helper under this {parent} session starts only as a "
                f"reviewer, and {why}. Name model: '{parent}' on the call, or use an agent type "
                "whose own definition gives `tools:` on one line, each of them one of "
                f"{', '.join(FABLE_TOOLS)}."), None
    return None, (sdir, env, top, parent)


def _fable_count(sdir, env, top: int, parent: str) -> tuple:
    """(line, None) that refuses the launch or (None, note) that passes it, taking one of the
    count under its lock. It runs after the role rule, so a call that rule refuses uses none; a
    call that the budget posture, another hook or the person refuses after it has used one, and
    none is given back."""
    folder, day, name = _fable_place(sdir, env)
    if folder is None:
        got = f"{CHAIN_VAR} holds no chain's name"
    elif name is not None and not folder.is_dir():
        got = f"the folder of chain {_token(name)} is missing"
    else:
        try:
            got = _fable_take(folder, day, top)
        except OSError as e:
            got = f"its count could not be kept ({type(e).__name__})"
    if isinstance(got, str):
        return (f"agentik-session: no Fable review starts: {got}, and a count not read "
                f"refuses. Name model: '{parent}' on the call."), None
    taken, n, later = got
    if taken:
        by = "" if name is None else f"; chain {_token(name)} today"
        return None, f"agentik-session: Fable review {n} of {top} (helpers.fable: review{by})."
    who, when = ("this session", "") if name is None else (f"chain {_token(name)}", f" for {day}")
    if later:
        when += (f", held by the later day {later}, which a clock once set ahead counted on, until "
                 f"the person removes that day from {FABLE_COUNT} in the chain's folder")
    return (f"agentik-session: {who} has used {n} of its {top} Fable reviews{when} "
            f"(helpers.fable_max: {top}). Name model: '{parent}' on the call; "
            f"{FABLE_SETTING}."), None


_TYPE_PART = re.compile(r"[A-Za-z0-9._-]{1,64}")
_FM_BOUND = 262144                  # review 1 R4: the whole frontmatter, to 256 KB
_LIST_BOUND = 4096                  # entries listed per agents folder, and its depth
_FM_OPEN = re.compile(r"---[ \t\r]*\n")
_FM_CLOSE = re.compile(r"^---[ \t\r]*$", re.M)
_FM_KEY = re.compile(r"(name|model|tools)[ \t]*:[ \t]*(.*)")


def _front(path: str, want: str | None = None) -> tuple:
    """(name, model, tools) of an agent file's frontmatter, None for any it does not state
    (`tools` the words of a `tools:` list on its own line, packet ux-answers-hooks R2)
    (review 1 R4): a byte-order mark, blanks after the opening `---` and before a key's
    colon, a byte that is not UTF-8 (replaced); the block up to its closing line, read to
    256 KB, past which it is what was read. The caller opens only a regular file (R3), and
    without blocking, so a FIFO put in its place since answers at once; a file that
    cannot be read gives (None, None, None), and so does one whose bytes hold no `want` (it cannot
    name that type), unparsed. Never raises."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    except (OSError, ValueError):
        return None, None, None
    try:
        raw = os.read(fd, 65536)                        # one read for a common file
        if len(raw) == 65536:
            while len(raw) < _FM_BOUND:
                got = os.read(fd, _FM_BOUND - len(raw))
                if not got:
                    break
                raw += got
    except OSError:
        return None, None, None
    finally:
        os.close(fd)
    if want is not None and want.encode() not in raw:
        return None, None, None
    text = raw.decode("utf-8", "replace")
    text = text[1:] if text.startswith("﻿") else text
    m = _FM_OPEN.match(text)
    if not m:
        return None, None, None
    body = text[m.end():]
    end = _FM_CLOSE.search(body)
    if end is None and len(raw) < _FM_BOUND:
        return None, None, None                         # no closing line: no frontmatter
    name = model = tools = None
    for line in body[:end.start() if end else len(body)].splitlines():
        k = _FM_KEY.fullmatch(line.rstrip())
        if k is None:
            continue
        if k.group(1) == "model" and model is None:     # the first that states one
            got = re.match(r"['\"]?([^'\"\s]+)", k.group(2))
            model = got.group(1) if got else None
        elif k.group(1) == "tools" and tools is None:  # R2: `Read, Grep` or `[Read, Grep]`
            tools = tuple(w for w in re.split(r"[\s,\[\]'\"]+", k.group(2)) if w) or None
        elif k.group(1) == "name" and name is None:
            v = k.group(2).strip()
            v = v[1:-1] if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"" else \
                re.sub(r"\s+#.*$", "", v)
            name = v or None
    return name, model, tools


def _scan(folder: Path, nested: bool, want: str) -> list:
    """[(type, stem, model, tools, path)] for each regular `*.md` in an agents folder: the type its
    frontmatter `name:`, else the file's stem, a plugin's subfolders its namespace
    (`team:drafter`, review 1 R1); at most `_LIST_BOUND` entries and that depth. A file
    whose stem is not `want` is parsed only when its bytes hold `want`."""
    out, todo, seen = [], [(str(folder), ())], 0
    while todo:
        where, ns = todo.pop()
        try:
            with os.scandir(where) as it:
                entries = [e for _, e in zip(range(_LIST_BOUND - seen), it)]
        except (OSError, ValueError):
            continue
        seen += len(entries)
        for e in entries:
            try:
                if e.is_dir():
                    if nested and len(ns) < 8 and seen < _LIST_BOUND:
                        todo.append((e.path, ns + (e.name,)))
                    continue
                if not e.name.endswith(".md") or not e.is_file():     # R3: no FIFO, no device
                    continue
            except OSError:
                continue
            stem = e.name[:-3]
            name, model, tools = _front(e.path,
                                        None if stem.casefold() == want.casefold() else want)
            out.append((":".join(ns + (name or stem,)), ":".join(ns + (stem,)), model, tools,
                        e.path))
    return out


def _rank(model) -> int:
    from . import tiers
    f = tiers.family(model)
    return tiers.ORDER.index(f) if f in tiers.ORDER else len(tiers.ORDER)


def _project_folders(payload: dict, env) -> list:
    """Review 1 R2: the agents folders of the working directory and each ancestor up to the
    repo's root (the folder holding `.git`, else the top), nearest first, then
    `CLAUDE_PROJECT_DIR`'s."""
    out = []
    try:
        cwd = payload.get("cwd") or env.get("CLAUDE_PROJECT_DIR")
        if isinstance(cwd, str) and cwd:
            d = Path(cwd)
            for _ in range(256):
                out.append(d / ".claude" / "agents")
                if os.path.lexists(d / ".git") or d.parent == d:
                    break
                d = d.parent
        pd = env.get("CLAUDE_PROJECT_DIR")
        if isinstance(pd, str) and pd and Path(pd) / ".claude" / "agents" not in out:
            out.append(Path(pd) / ".claude" / "agents")
    except (OSError, ValueError):
        pass
    return out


def _agent_model(ti: dict, payload: dict, env) -> str | None:
    """The `model:` of the agent type the call's `subagent_type` names, found as Claude Code
    names it (review 1 R1): by its file's frontmatter `name:`, else the file's name. A
    type `<name>`: the nearest of the project's agents folders (R2) that defines it, else
    the user's (`CLAUDE_CONFIG_DIR`, else `~/.claude`). A plugin's type
    `<plugin>[:<folder>...]:<name>`: every install of `<plugin>@<marketplace>` in
    `plugins/installed_plugins.json` (h5 R2). Two files claiming one type: the model whose
    family ranks highest in `tiers.ORDER` (the reading that refuses), one naming no family
    last. When no file claims it, a file of its name that claims another counts (a call
    for such a type fails in Claude Code, so refusing it costs nothing). None when none
    is found or it names no model; never raises on a read."""
    hits = _agent_hits(ti.get("subagent_type"), payload, env)
    models = [g[2] for g in hits if g[2]]
    return min(models, key=_rank) if models else None


def _agent_hits(name, payload: dict, env, every: bool = False) -> list:
    """The agent files that claim the type `name`, found as `_agent_model` says: the scan's
    tuples of the first group and column that hold one, [] where none does. `every`, for a type
    that is no plugin's: those of each group by the first column, the nearest not alone."""
    if not isinstance(name, str):
        return []
    parts = name.split(":")
    if len(parts) > 10 or not all(_TYPE_PART.fullmatch(p) for p in parts):
        return []
    user = Path(env.get("CLAUDE_CONFIG_DIR") or Path(env.get("HOME") or Path.home()) / ".claude")
    if len(parts) > 1:
        plugins = _load_json(user / "plugins" / "installed_plugins.json").get("plugins")
        group = []
        for key, recs in (plugins.items() if isinstance(plugins, dict) else ()):
            if not isinstance(key, str) or "@" not in key or key.partition("@")[0] != parts[0]:
                continue
            for rec in (recs if isinstance(recs, list) else ()):
                where = rec.get("installPath") if isinstance(rec, dict) else None
                if isinstance(where, str) and where:
                    group += _scan(Path(where) / "agents", True, parts[-1])
        groups, want = [group], ":".join(parts[1:])
    else:
        groups = [_scan(f, False, name) for f in _project_folders(payload, env)
                  + [user / "agents"]]
        want = name
        if every:
            return [g for group in groups for g in group if g[0] == want]
    for col in (0, 1):                                  # by the type's name, then the file's
        for group in groups:
            hits = [g for g in group if (g[0] == want if col == 0 else
                                         g[1].casefold() == want.casefold())]
            if hits:
                return hits
    return []


def _role_rule(payload: dict, env) -> tuple:
    """Packet mt1 R6: (posture, line) when an Agent or Task call names its role by a line
    `tier: <role>` in its prompt and its model (the call's, else its agent file's) ranks
    above that role's in the session's table (resolved, with this session's `set tier.*`
    and `set cap` words); else (posture, None). A call that names no role, or whose model or
    session table is unknown, is left to the family rule. Never raises."""
    try:
        from datetime import datetime, timezone
        from . import tiers
        ti = payload.get("tool_input")
        ti = ti if isinstance(ti, dict) else {}
        role = tiers.role(ti.get("prompt"))
        if role is None:
            return None, None
        sid = payload.get("session_id") or env.get("CLAUDE_CODE_SESSION_ID")
        sdir = _session_dir(sid, env, fallback=False) if sid else None
        s = (_load_json(sdir / "resolved.json").get("session") or {}) if sdir else {}
        s = s if isinstance(s, dict) else {}
        table = s.get("tiers")
        if not isinstance(table, dict):
            return s.get("posture"), None
        ov = {} if sdir is None else _load_json(resolver.state_dir(env) / "overlays"
                                                / f"{sdir.name}.json")
        table = tiers.effective(table, ov, datetime.now(timezone.utc))
        want = (table.get(role) or {}).get("model")
        model = ti.get("model") if isinstance(ti.get("model"), str) and ti.get("model") \
            else _agent_model(ti, payload, env)
        if not tiers.above(model, want):
            return s.get("posture"), None
        return s.get("posture"), (
            f"agentik-session: this spawn names tier: {role}, whose model is {want}, and "
            f"runs {_token(str(model))}, above it. Name model: '{want}', or the role the "
            "work is.")
    except Exception:                                   # noqa: BLE001  (a check, never a crash)
        return None, None


def _warned(out: dict, warn: str | None) -> dict:
    """`out` with the role check's warning (posture signal or ask) said beside it."""
    if not warn:
        return out
    out = dict(out)
    out["systemMessage"] = (out["systemMessage"] + " " if out.get("systemMessage") else "") + warn
    return out


def _deny(reason: str, note: str | None) -> dict:
    out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                  "permissionDecisionReason": reason}}
    if note:
        out["systemMessage"] = note
    return out


# s2-hook-fail-closed-on-error R1 (the owner's Q5 on update 19): on these tools' calls a gating
# rule that raises denies the call, named, in the spawn gate's wording (wfg r1); this overturns
# rc1 R1's and g2b R4's fail-open there. A stamp, a heartbeat or a log write is no gate. The tools
# are gatelists.FAILS_CLOSED, the one set (s2-spawn-payload-fail-closed R1).
GUARD_FAILED = ("agentik-session: {tool} denied: the guard {rule} failed ({cls}) and fails "
                "closed. Retry once; if it repeats, report this line.")


class _GuardFailed(Exception):
    """R1: a gating rule raised on a FAILS_CLOSED call; `out` is the call's denial."""

    def __init__(self, out: dict):
        super().__init__("a gating rule failed")
        self.out = out


def _fails_closed(tool) -> bool:
    return isinstance(tool, str) and tool in FAILS_CLOSED


def _guard_failed(tool: str, rule: str, exc: BaseException) -> dict:
    """R1's denial of a `tool` call whose gating `rule` raised `exc`."""
    return _deny(GUARD_FAILED.format(tool=tool, rule=rule, cls=type(exc).__name__),
                 f"agentik-session: denied a {tool} call: the guard {rule} failed.")


def _gated(tool, rule: str, fn, *args, failed=None):
    """R1's one wrapper: `fn(*args)`. Where it raises on a FAILS_CLOSED call, _GuardFailed
    carries the call's denial: the rule's own refusal of its error where `failed(e)` gives one
    (lineguard's R14, its mark and log), the rule and the class added to its reason; else
    GUARD_FAILED. On another tool the exception goes on as before."""
    try:
        return fn(*args)
    except Exception as e:                              # noqa: BLE001  (Q5: fails closed)
        if not _fails_closed(tool):
            raise
        try:
            own = failed(e) if failed is not None else None
            hso = own.get("hookSpecificOutput") if isinstance(own, dict) else None
            if isinstance(hso, dict) and hso.get("permissionDecision") == "deny":
                hso["permissionDecisionReason"] = (
                    f"{hso.get('permissionDecisionReason') or ''} (the guard {rule} failed "
                    f"({type(e).__name__}) and fails closed)")
                raise _GuardFailed(own) from None
        except _GuardFailed:
            raise
        except Exception:                               # noqa: BLE001 - its own record failed
            pass
        raise _GuardFailed(_guard_failed(tool, rule, e)) from None


def _fail_open(fn, *args) -> None:
    """R2: a stamp, a heartbeat or a call file is no gate: its fault is swallowed here, so it
    never reaches the dispatcher's fail-closed answer."""
    try:
        fn(*args)
    except Exception:                                   # noqa: BLE001 - no gate
        pass


def _dispatch_failed(event: str, payload: dict, exc: BaseException) -> dict:
    """R2: the dispatcher's answer when a handler raised: for PreToolUse on a FAILS_CLOSED
    call, R1's denial naming `pre_tool_use`; for any other event or tool, {} as before."""
    try:
        tool = payload.get("tool_name") if isinstance(payload, dict) else None
        if event in ("pre-tool-use", "PreToolUse") and _fails_closed(tool):
            return _guard_failed(tool, "pre_tool_use", exc)
    except Exception:                                   # noqa: BLE001  (the line itself failed)
        if event in ("pre-tool-use", "PreToolUse"):
            return _deny("agentik-session: denied: the guard pre_tool_use failed and fails "
                         "closed. Retry once; if it repeats, report this line.", None)
    return {}


# A folder a line names by `git -C <dir>`, `cd <dir>`, a `GIT_DIR=<dir>` prefix, git's
# `--git-dir <dir>`, or a gate verb's first operand (`session gate <verb> <dir>`, past its
# options, an option's operand skipped as lineguard's `_RUN_TAKES` and `_LAND_TAKES` list
# them), bare or in one pair of quotes
_TARGET_WORD = r"""("[^"\n]*"|'[^'\n]*'|[^\s;&|()<>'"]+)"""
_TARGET = re.compile(r"""(?:(?<![\w-])(?:-C|cd|--git-dir)[ \t]+|(?<![\w-])(?:GIT_DIR|--git-dir)="""
                     r"""|\bsession[ \t]+gate[ \t]+[\w-]+[ \t]+(?:--(?:session|lock|wall|timeout|"""
                     r"""label|within|cpu|mem)(?:=|[ \t]+)"""
                     + _TARGET_WORD.replace("(", "(?:", 1)
                     + r"""[ \t]+|-[^\s;&|()<>]*[ \t]+)*)(?!-)""" + _TARGET_WORD)


def _covered(payload: dict, env, rule: str) -> bool:
    """Whether lineguard's rule `rule` (`sweep`, `push`) covers a checkout the call stands in
    or names, by lineguard's own folder test: the checkout (`lineguard.top_of`) of the cwd or of
    a folder the line names by `-C` or `cd` (review 1 B3), by `GIT_DIR=` or `--git-dir`, or as
    a gate verb's folder (the ruling at build 3), a leading `~` or `$HOME` read from `env`, and
    a relative one read from the folder the last `cd` before it moved to, each `cd` in turn,
    and from the cwd too, since a `cd` in a subshell or one that fails moves nothing (the
    two-stage read's B2), and a title of the rule's cell in the `CLAUDE.md` files it reads
    (`lineguard.arming`). Any one covered is enough. A missing cwd is read as its nearest
    existing parent (`lineguard.top_of_cwd`)."""
    cwd = payload.get("cwd")
    if not (isinstance(cwd, str) and os.path.isabs(cwd) and "\0" not in cwd):
        return False
    command = (payload.get("tool_input") or {}).get("command")
    folders, home, at = [cwd], (env or {}).get("HOME") or "", cwd
    for found in _TARGET.finditer(command if isinstance(command, str) else ""):
        word = found.group(1)
        word = word[1:-1] if word[:1] in "'\"" and len(word) > 1 else word
        word = re.sub(r"^(?:~|\$HOME|\$\{HOME\})(?=/|$)", lambda _: home, word) if home else word
        if not word or "\0" in word:
            continue
        named = [os.path.normpath(os.path.join(base, word)) for base in (at, cwd)]
        folders += [folder for folder in named if folder not in folders]
        if found.group().startswith("cd"):
            at = named[0]
    cell = next(c for name, c, *_ in lineguard.RULES if name == rule)
    seen: dict = {}
    lineguard.top_of_cwd(cwd, seen)
    for folder in folders:
        top = lineguard.top_of(folder, seen)
        if top and lineguard.arming(cell, top, env):
            return True
    return False


def _bad_cwd(cwd) -> str | None:
    """Row s2-bash-hook-invalid-cwd R1, R2: the reason to refuse a Bash call whose cwd holds a
    NUL or is not absolute, the cwd shown escaped (`repr`, so a NUL is never raw) and cut to 200
    characters; row s3-bash-hook-cwd-empty R1, R2: or is empty, or is not a string, its type
    named; else None. An absent or null cwd is not refused (R4), nor is a missing folder."""
    if cwd is None:
        return None
    if not isinstance(cwd, str):
        return (f"agentik-session: refused a Bash call: its cwd is not a string but a value of "
                f"type {type(cwd).__name__}, so no folder can be read from it.")
    if not cwd:
        return ("agentik-session: refused a Bash call: its cwd is empty, so no folder can be "
                "read from it.")
    shown = repr(cwd)
    shown = shown if len(shown) <= 200 else shown[:199] + "…"
    if "\0" in cwd:
        return (f"agentik-session: refused a Bash call: its cwd {shown} holds a NUL character, "
                "so no folder can be read from it.")
    if not os.path.isabs(cwd):
        return (f"agentik-session: refused a Bash call: its cwd {shown} is not an absolute path, "
                "so no folder can be read from it.")
    return None


def _bash_checks(payload: dict, env) -> str | None:
    """Row s2-live-wiring-bash-hook R5 to R7: the reason to refuse a Bash line, or None. The
    sweep check (`agentik_core.git_sweep_guard`) reads a line where lineguard's sweep rule
    covers the checkout, the push check (`bashrules`) a helper's where its push rule does
    (build 1's decide 1), and the recursive `rm` check every caller's. It may raise: the hook
    then refuses."""
    from agentik_core import git_sweep_guard
    bad = _bad_cwd(payload.get("cwd"))          # row s2-bash-hook-invalid-cwd: fail closed,
    if bad:                                     # before the command is read (review 1's F1)
        return bad
    ti = payload.get("tool_input")
    command = ti.get("command") if isinstance(ti, dict) else None
    if not isinstance(command, str):
        return None
    said = git_sweep_guard.check(command)
    if said and _covered(payload, env, "sweep"):
        return f"agentik-session: refused by the sweep check: {said}."
    helper = bool(payload.get("agent_id")) and _covered(payload, env, "push")
    return bashrules.check(command, helper=helper)


def _told(out: dict, told: tuple | None) -> dict:
    """`out` with the launch line (packet nw4-launch-room R9) as context for the model, in
    `hookSpecificOutput.additionalContext`, and said to the person in `systemMessage`."""
    if not told:
        return out
    out = dict(out)
    hso = dict(out.get("hookSpecificOutput") or {"hookEventName": "PreToolUse"})
    hso["additionalContext"] = told[0]
    out["hookSpecificOutput"] = hso
    out["systemMessage"] = (out["systemMessage"] + " " if out.get("systemMessage") else "") + told[0]
    return out


def _launch_out(build, parts) -> dict:
    """Build 2 T2: `build(told)`, a spawn's whole output, with the launch line's parked clause
    sized to what MAX_OUT leaves: the first of `room.parked_clauses` whose output fits, the
    clause dropped last. `parts` is `room.told_parts`' (line, held, shells) or None."""
    if parts is None:
        return build(None)
    from . import room
    base, held, shells = parts
    for clause in room.parked_clauses(shells):
        out = build((base + clause, held))
        if not clause or len(json.dumps(out)) <= MAX_OUT:
            return out
    return build((base, held))                   # not reached: the last clause is ""


def _held(tool: str, told: tuple | None, posture) -> dict | None:
    """Packet nw4-launch-room R8: under `deny`, a launch the room holds is refused, the line
    its reason; else None."""
    if told and told[1] and posture == "deny":
        return _deny(told[0], f"agentik-session: held a {_token(tool)} spawn for room.")
    return None


# The engine's own tool for a helper's last message: it hands the report to the thread that
# started the helper and ends its run. It starts no helper and names no recipient.
HANDBACK_TOOL = "SubagentHandback"

# Packet sr2-reviewer: the `security-reviewer` type reads one area of the repo and writes one
# report, `<slug>.md` directly in the folder AGENTIK_SECURITY_RUN names (sr1's verb sets it).
REVIEWER = "security-reviewer"
REVIEWER_RUN = "AGENTIK_SECURITY_RUN"
REVIEWER_TOOLS = ("Read", "Grep", "Glob", "Write", HANDBACK_TOOL)
REVIEWER_AREAS = ("trust", "secrets", "input", "supply", "automation")
REVIEWER_WRITE_NOTE = "agentik-session: denied a security reviewer's write outside the run's folder."
REVIEWER_WRITE_DENY = (
    "agentik-session: a security reviewer writes only its report in the run's folder "
    "(AGENTIK_SECURITY_RUN), as <folder>/<area>.md for one of the areas " + ", ".join(
        REVIEWER_AREAS) + ", so a finding stays out of every repo and nothing else is "
    "changed: {why}.")
REVIEWER_TOOL_DENY = (
    "agentik-session: a security reviewer uses only " + ", ".join(REVIEWER_TOOLS[:-1]) +
    f" and {REVIEWER_TOOLS[-1]}, so it reaches "
    "no shell, no network and no other helper: {tool} is denied.")
REVIEWER_TOOL_NOTE = "agentik-session: denied a security reviewer's {tool} call."
REVIEWER_ALLOW = "agentik-session: a security reviewer's report in the run's folder."
HELPER_CLOSING = {                      # sr2 R4b: a type's own closing, in HELPER_LAST's place
    REVIEWER: (
        "Your last message is at most six lines: the report's path, its state, and its counts "
        "by severity (critical, high, medium, low). It holds no line for a finding and no "
        "finding's words: the findings are in the report alone."),
}


def _agent_is(payload: dict, name: str) -> bool:
    """A helper's (agent_id) call whose `agent_type`, after its last `:`, is `name`: so
    `session:security-reviewer` and a bare `security-reviewer` are one type."""
    kind = payload.get("agent_type")
    return bool(payload.get("agent_id")) and isinstance(kind, str) and \
        kind.rsplit(":", 1)[-1] == name


READ_ONLY_TYPES = ("Explore", "Plan")    # ux-answers-hooks R2: built-ins, no file to read


def _read_only(payload: dict, env) -> bool:
    """Packet ux-answers-hooks R2: a helper type that queues nothing, so SubagentStart says no
    paragraph: a built-in of READ_ONLY_TYPES, or a type whose every agent file states a `tools:`
    list on its line with no `Bash` entry. A type with no file, a file with no such list, or
    any fault: False, the paragraph as before."""
    kind = payload.get("agent_type")
    if not isinstance(kind, str) or not kind:
        return False
    if kind in READ_ONLY_TYPES:
        return True
    try:
        hits = _agent_hits(kind, payload, env)
    except Exception:                                   # noqa: BLE001  (the paragraph holds)
        return False
    return bool(hits) and all(
        g[3] and not any(w == "Bash" or w.startswith("Bash(") for w in g[3]) for g in hits)


def _helper_start(payload: dict) -> str:
    """SubagentStart's paragraph: HELPER_START, with HELPER_LAST swapped for the type's own
    closing where HELPER_CLOSING has one; every other type's text is HELPER_START itself."""
    for name, closing in HELPER_CLOSING.items():
        if _agent_is(payload, name):
            return HELPER_START[:-len(HELPER_LAST)] + closing
    return HELPER_START


def _reviewer_write(payload: dict, env) -> dict | None:
    """Packet sr2-reviewer R4, in any posture: a `security-reviewer` helper's call of any tool
    but Read, Grep, Glob, Write and SubagentHandback (rv1-handback) is denied, each name
    matched exactly; its Write is allowed (asking nobody) where
    AGENTIK_SECURITY_RUN is an absolute, existing folder and the target's real path is
    `<area>.md` directly in that folder's real path, and denied anywhere else, a symlink or
    `..` out of the folder included, and so is a hard link or a folder at the report's name.
    A fault denies. Any other call: None, reading nothing."""
    if not _agent_is(payload, REVIEWER):
        return None
    tool = payload.get("tool_name") or ""
    if tool not in REVIEWER_TOOLS:
        name = tool if isinstance(tool, str) and tool else "this tool"
        return _deny(REVIEWER_TOOL_DENY.format(tool=name), REVIEWER_TOOL_NOTE.format(tool=name))
    if tool != "Write":
        return None
    try:
        run = env.get(REVIEWER_RUN)
        target = (payload.get("tool_input") or {}).get("file_path")
        if not run:
            why = f"{REVIEWER_RUN} is not set"
        elif not os.path.isabs(run):
            why = f"{REVIEWER_RUN} is not an absolute path"
        elif not os.path.isdir(run):
            why = f"{REVIEWER_RUN} names no folder"
        elif not isinstance(target, str) or not os.path.isabs(target):
            why = "the target is not an absolute path"
        else:
            real = Path(os.path.realpath(target))
            if real.parent != Path(os.path.realpath(run)):
                why = "the target is outside the run's folder"
            elif real.suffix != ".md" or real.stem not in REVIEWER_AREAS:
                why = "the target is not an area's report"
            elif os.path.lexists(real) and not (os.path.isfile(real)
                                                and os.lstat(real).st_nlink == 1):
                why = "the target is not one file of its own (a folder, a device or a hard link)"
            else:
                return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                               "permissionDecision": "allow",
                                               "permissionDecisionReason": REVIEWER_ALLOW}}
    except Exception as e:                              # noqa: BLE001  (R4: a fault denies)
        why = f"the rule's read failed ({type(e).__name__}) and fails closed"
    return _deny(REVIEWER_WRITE_DENY.format(why=why), REVIEWER_WRITE_NOTE)


def _write_heartbeat(payload: dict, env, event: str) -> None:
    """I3 R1: <1ms hook heartbeat via `agentik_core.spools.write_heartbeat` (no fsync, 0 SQLite
    opens, never raises)."""
    try:
        from agentik_core import spools

        sid = payload.get("session_id")
        valid_sid = sid if isinstance(sid, str) and _SID.match(sid) else None
        spool_dir = env.get("AGENTIK_SPOOL_DIR") if env else None
        if valid_sid is None and not spool_dir:
            return
        aid = payload.get("agent_id")
        tool = payload.get("tool_name")
        cwd = payload.get("cwd") or (env.get("CLAUDE_PROJECT_DIR") if env else None)
        run_id = payload.get("run_id") or (env.get("AGENTIK_RUN_ID") if env else None)
        hb_doc = {
            "session_id": valid_sid,
            "agent_id": aid if isinstance(aid, str) and _SID.match(aid) else None,
            "event": event,
            "tool": _token(tool) if isinstance(tool, str) and tool else None,
            "at": time.time(),
            "pid": os.getpid(),
            "cwd": cwd if isinstance(cwd, str) and cwd else None,
            "run_id": run_id if isinstance(run_id, str) and run_id else None,
        }
        if valid_sid is not None and not payload.get("agent_id"):
            state_root = os.fspath(resolver.state_dir(env))
            # On SessionStart, only create heartbeats/ if the state root already exists
            # (so a failed start writes nothing, preserving test_failure_writes_nothing).
            if event != "SessionStart" or os.path.isdir(state_root):
                hb_dir = os.path.join(state_root, "heartbeats")
                if not os.path.isdir(hb_dir):
                    os.makedirs(hb_dir, mode=0o700, exist_ok=True)
                if not os.path.islink(hb_dir):
                    spools.write_heartbeat(os.path.join(hb_dir, f"{valid_sid}.json"), hb_doc)
        if isinstance(spool_dir, str) and spool_dir:
            st = os.lstat(spool_dir)
            if (
                not stat.S_ISLNK(st.st_mode)
                and stat.S_ISDIR(st.st_mode)
                and st.st_uid == os.getuid()
                and (st.st_mode & (stat.S_IWGRP | stat.S_IWOTH)) == 0
            ):
                spools.write_heartbeat(os.path.join(spool_dir, "heartbeat.json"), hb_doc)
    except Exception:                                   # noqa: BLE001 - never breaks a hook
        pass


_I3_LEDGER_DIR = "decision" + "s"
_I3_LEDGER_FILE = _I3_LEDGER_DIR.upper() + ".md"
_I3_BEGIN_GEN = "<!-- BEGIN GENERATED: " + _I3_LEDGER_DIR + " -->"
_I3_END_GEN = "<!-- END GENERATED: " + _I3_LEDGER_DIR + " -->"
_I3_TREE_AREA = "every session of the tree"
_I3_AREA_HEAD = re.compile(r"^###\s+(.+?)\s*$")
_I3_ADR_HEAD = re.compile(r"^#### ADR (\d+):\s+(.+?)\s*$")
_I3_GEN_EVERY = re.compile(r"^(\d+)\.\s+\*\*(.+?)\.?\*\*")
_I3_GEN_OTHER = re.compile(r"^-\s+(\d+)\s+(.+?)\s+\(([^()]+)\)\s*$")
_I3_SAFE_CID = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}\Z")
_I3_ISO_FRAC = re.compile(
    r"^(\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}:\d{2})(?:\.(\d+))?(?:[Zz]|([+-]\d{2}):?(\d{2}))?$"
)
_I3_GIT_STRIP = frozenset({
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE",
    "GIT_REPLACE_REF_BASE", "GIT_SHALLOW_FILE", "GIT_CONFIG_COUNT",
    "GIT_CONFIG_PARAMETERS",
})


def _i3_clean_git_env(env) -> dict:
    base = os.environ if env is None else env
    return {
        k: v for k, v in base.items()
        if k not in _I3_GIT_STRIP
        and not k.startswith("GIT_CONFIG_KEY_")
        and not k.startswith("GIT_CONFIG_VALUE_")
    }


def _i3_read_regular_text(path: str, max_bytes: int = 512 * 1024) -> str | None:
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode) or st.st_size > max_bytes:
            return None
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        data = store.read_up_to(fd, max_bytes + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    if len(data) > max_bytes:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _i3_parse_ledger_entries(text: str) -> dict[int, str]:
    m_in = re.search(r"(?m)^## In force\s*$", text)
    if m_in:
        rest = text[m_in.end():]
        m_next = re.search(r"(?m)^## ", rest)
        section = rest[:m_next.start()] if m_next else rest
    else:
        section = text
    area = ""
    entries: dict[int, str] = {}
    for line in section.splitlines():
        ma = _I3_AREA_HEAD.match(line)
        if ma:
            area = ma.group(1)
            continue
        md = _I3_ADR_HEAD.match(line)
        if md:
            if area.lower() == _I3_TREE_AREA:
                continue
            entries[int(md.group(1))] = md.group(2).strip().rstrip(".")
    return entries


def _i3_parse_gen_block(text: str):
    lines = text.splitlines()
    in_fence = False
    b_idx = None
    e_idx = None
    for idx, raw in enumerate(lines):
        stripped = raw.strip()
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if stripped == _I3_BEGIN_GEN and b_idx is None:
            b_idx = idx
        elif stripped == _I3_END_GEN and b_idx is not None and e_idx is None:
            e_idx = idx
            break
    if b_idx is None or e_idx is None or e_idx <= b_idx:
        return ("missing_markers", None, None)
    block_lines = lines[b_idx + 1:e_idx]
    block = "\n".join(block_lines)
    entries: dict[int, str] = {}
    for raw in block_lines:
        m_ev = _I3_GEN_EVERY.match(raw)
        if m_ev:
            entries[int(m_ev.group(1))] = m_ev.group(2).strip().rstrip(".")
            continue
        m_ot = _I3_GEN_OTHER.match(raw)
        if m_ot:
            entries[int(m_ot.group(1))] = m_ot.group(2).strip().rstrip(".")
    norm = block.replace("render --into AGENTS.md", "render").strip()
    return ("ok", entries, norm)


def _i3_q(value, limit: int = 80) -> str:
    """A value the drift line takes from a file, a configuration value, a reader's error or
    a path, as Python's `repr`, cut to at most `limit` characters: it stands in quotes, and
    every character `str.isprintable` refuses is a backslash escape (the fix row's R1)."""
    s = value if isinstance(value, str) else str(value)
    r = repr(s)
    if len(r) <= limit:
        return r
    n = min(len(s), limit)
    while n > 0:
        r = repr(s[:n]) + "..."
        if len(r) <= limit:
            return r
        n -= max(1, (len(r) - limit) // 10)
    return "''..."


def _i3_bounded(head: str, items: list, sep: str = "; ", tail: str = "") -> str:
    """`head`, the items joined whole while the line, `tail` included, fits `MAX_OUT`
    characters, and the first that does not fit and all after it as `and <n> more`. A line
    that fits `MAX_OUT` whole is written whole; only one that does not is cut (R12)."""
    whole = head + sep.join(items) + tail
    if len(whole) <= MAX_OUT:
        return whole
    out, n = head, len(items)
    for i, item in enumerate(items):
        piece = (sep if i else "") + item
        rest = n - i - 1
        reserve = len("%sand %d more" % (sep, rest)) if rest else 0
        if len(out) + len(piece) + reserve + len(tail) > MAX_OUT:
            out += "%sand %d more" % (sep if i else "", n - i)
            break
        out += piece
    return out + tail


def _i3_check_ledger_drift(folder: str, label_prefix: str, issues: list[str]) -> None:
    def named(fname: str) -> str:
        return _i3_q(label_prefix + fname) if label_prefix else fname

    ledger_text = _i3_read_regular_text(os.path.join(folder, _I3_LEDGER_FILE))
    if ledger_text is None:
        return
    expected_entries = _i3_parse_ledger_entries(ledger_text)
    claude_path = os.path.join(folder, "CLAUDE.md")
    agents_path = os.path.join(folder, "AGENTS.md")
    claude_text = _i3_read_regular_text(claude_path)
    agents_text = _i3_read_regular_text(agents_path)
    if claude_text is None and agents_text is None and not os.path.lexists(claude_path):
        issues.append(f"{named('CLAUDE.md')} is missing while {named(_I3_LEDGER_FILE)} exists")
    blocks: dict[str, str] = {}
    for fname, ftext in (("CLAUDE.md", claude_text), ("AGENTS.md", agents_text)):
        if ftext is None:
            continue
        status, r_entries, norm = _i3_parse_gen_block(ftext)
        if status == "missing_markers":
            issues.append(
                f"{named(fname)} is missing generated block (drift vs {named(_I3_LEDGER_FILE)})"
            )
        elif r_entries != expected_entries:
            issues.append(f"{named(fname)} drifted from {named(_I3_LEDGER_FILE)} (run render --check)")
        elif norm is not None:
            blocks[fname] = norm
    if "CLAUDE.md" in blocks and "AGENTS.md" in blocks and blocks["CLAUDE.md"] != blocks["AGENTS.md"]:
        issues.append(f"{named('AGENTS.md')} generated block drifted from {named('CLAUDE.md')}")


def _session_start_drift(payload: dict, env) -> str | None:
    """I3 R2: concise SessionStart drift report for `.claude/edit-gates` tracking (Draft 154
    posture rules), ledger vs CLAUDE.md/AGENTS.md drift, and Draft 155 4-condition symlink check.
    Zero SQLite opens, never raises."""
    if payload.get("agent_id") or env.get("CLAUDE_SESSION_HELPER") == "1":
        return None
    try:
        from agentik_core import content_fence, repo_config
        from . import yamlsubset

        cwd = payload.get("cwd") or env.get("CLAUDE_PROJECT_DIR") or os.getcwd()
        if not isinstance(cwd, str) or not os.path.isdir(cwd):
            return None
        cwd_real = os.path.realpath(cwd)
        from agentik_core import gitguard   # D1: git refuses a planted folder (way W1)
        git_env = gitguard.git_env(_i3_clean_git_env(env))
        is_git = False
        repo_root = cwd_real
        try:
            top_proc = subprocess.run(
                gitguard.git_argv(cwd, ["--no-optional-locks", "rev-parse", "--show-toplevel"]),
                capture_output=True, text=True, env=git_env, timeout=3.0,
            )
            if top_proc.returncode == 0 and top_proc.stdout.strip():
                repo_root = os.path.realpath(top_proc.stdout.strip())
                is_git = True
        except (OSError, subprocess.SubprocessError):
            is_git = False

        issues: list[str] = []
        rc = None
        posture = "unconfigured"
        gates_rel = ".claude/edit-gates"
        try:
            rc = repo_config.read(repo_root)
            posture = rc.posture
            if rc.edit_gates:
                gates_rel = rc.edit_gates
        except repo_config.RepoConfigError as rc_err:
            # Distinguish legacy unconfigured flow-YAML session configs (neither `schema` nor
            # `role` set) from invalid or escaping `agentik.repo/1` manifests, which must never
            # downgrade `managed`/`product` to `unconfigured` and fail open.
            cfg_rel = os.path.join(".claude", "agentik", "config.yaml")
            _resolved_cfg, rel_cfg = content_fence.normalize_repo_path(repo_root, cfg_rel)
            raw_cfg = (
                _i3_read_regular_text(os.path.join(repo_root, cfg_rel))
                if rel_cfg is not None
                else None
            )
            legacy_doc = None
            if raw_cfg is not None:
                try:
                    parsed = yamlsubset.load(raw_cfg)
                    if isinstance(parsed, dict):
                        legacy_doc = parsed
                except yamlsubset.YAMLSubsetError:
                    legacy_doc = None
            if legacy_doc is not None and "schema" not in legacy_doc and "role" not in legacy_doc:
                rc = None
            else:
                issues.append(f".claude/agentik/config.yaml invalid ({_i3_q(rc_err.reason)})")
                if isinstance(legacy_doc, dict):
                    raw_role = legacy_doc.get("role")
                    if raw_role in repo_config.ROLES:
                        posture = raw_role
                    raw_eg = legacy_doc.get("edit_gates")
                    if isinstance(raw_eg, str) and raw_eg:
                        gates_rel = raw_eg

        # (a) .claude/edit-gates tracking per Draft 154 posture rules
        if is_git or posture in ("managed", "product"):
            parts = [p for p in gates_rel.split("/") if p]
            bad_rel = (
                not parts
                or gates_rel.startswith(("/", "~"))
                or "." in parts
                or ".." in parts
            )
            if bad_rel:
                issues.append(f"edit_gates path {_i3_q(gates_rel)} must be a repo-relative path inside the checkout")
            else:
                resolved_gates, checked_rel = content_fence.normalize_repo_path(repo_root, gates_rel)
                if checked_rel is None:
                    issues.append(f"{_i3_q(gates_rel)} escapes the repository root")
                else:
                    gates_abs = os.path.join(repo_root, gates_rel)
                    exists = os.path.lexists(gates_abs)
                    is_reg = False
                    if exists:
                        try:
                            is_reg = stat.S_ISREG(os.lstat(resolved_gates).st_mode)
                        except OSError:
                            is_reg = False
                    tracked = False
                    if is_git:
                        ls_proc = subprocess.run(
                            gitguard.git_argv(repo_root, ["--no-optional-locks", "ls-files",
                                                          "--error-unmatch", "--", gates_rel]),
                            capture_output=True, text=True, env=git_env, timeout=3.0,
                        )
                        tracked = ls_proc.returncode == 0
                    if exists and not is_reg:
                        issues.append(f"{_i3_q(gates_rel)} is not a regular file")
                    elif exists and not tracked:
                        issues.append(f"{_i3_q(gates_rel)} is untracked by git (track or remove it)")
                    elif not exists and posture in ("managed", "product"):
                        issues.append(f"{_i3_q(gates_rel)} is missing in role: {posture} repository")

        # (b1) Draft 155 4-condition symlink check (and CLAUDE.md/AGENTS.md regular-file rule)
        if rc is not None:
            inst = content_fence.validate_instruction_files(repo_root)
            if not inst.ok:
                issues.extend(_i3_q(e) for e in inst.errors)
        else:
            for fname in ("CLAUDE.md", "AGENTS.md"):
                fpath = os.path.join(repo_root, fname)
                if os.path.lexists(fpath):
                    try:
                        st_f = os.lstat(fpath)
                    except OSError:
                        continue
                    if stat.S_ISLNK(st_f.st_mode):
                        issues.append(f"{fname} must be a regular file, not a symbolic link")

        # (b2) CLAUDE.md / AGENTS.md drift vs ledger file (repo root + component cwd if distinct)
        _i3_check_ledger_drift(repo_root, "", issues)
        if cwd_real != repo_root and cwd_real.startswith(repo_root.rstrip(os.sep) + os.sep):
            rel_sub = os.path.relpath(cwd_real, repo_root).replace(os.sep, "/") + "/"
            _i3_check_ledger_drift(cwd_real, rel_sub, issues)

        if not issues:
            return None
        return _i3_bounded("agentik-session: repo drift: ", issues)
    except Exception:                                   # noqa: BLE001 - never breaks a hook
        return None


def _i3_parse_utc_epoch(val) -> float | None:
    """`created_at` as epoch seconds, or None outside 0 to `spools.MAX_AT` (the fix row's R2):
    a number is compared before any conversion to `float`, a parsed ISO stamp after."""
    from agentik_core import spools

    if _num(val):
        return float(val) if spools.valid_at(val) else None
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return None
        m = _I3_ISO_FRAC.match(s)
        if m:
            head, frac, tz_h, tz_m = m.group(1), m.group(2), m.group(3), m.group(4)
            head = head.replace("t", "T").replace(" ", "T")
            frac_part = "." + (frac[:6].ljust(6, "0")) if frac else ""
            tz_part = f"{tz_h}:{tz_m}" if tz_h and tz_m else "+00:00"
            s = f"{head}{frac_part}{tz_part}"
        elif s.endswith(("Z", "z")):
            s = s[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        try:
            epoch = dt.astimezone(timezone.utc).timestamp()
        except (OverflowError, OSError, ValueError):
            return None
        return epoch if spools.valid_at(epoch) else None
    return None


def _i3_read_bounded_json(path: Path, *, unique=False) -> dict:
    from agentik_core import spools

    text = _i3_read_regular_text(os.fspath(path), max_bytes=65536)
    if text is None:
        return {}
    try:
        spools._check_json_depth(text)
        doc = json.loads(text, object_pairs_hook=_unique_fields if unique else None)
    except spools.READ_ERRORS:
        return {}
    return doc if isinstance(doc, dict) else {}


def _i3_valid_cid(cid) -> bool:
    return isinstance(cid, str) and bool(_I3_SAFE_CID.match(cid)) and ".." not in cid


def _i3_successor_attached(roots: list[Path], succ: str, doc: dict) -> bool:
    if doc.get("successor_attached_at"):
        return True
    for key in ("successor_turns", "attached_turns"):
        v = doc.get(key)
        if _num(v) and v > 0:
            return True
    for root in roots:
        smeter = _i3_read_bounded_json(root / "sessions" / succ / "meter.json")
        if not smeter:
            continue
        if bool(smeter.get("initial_prompt_consumed")):
            return True
        for key in ("turns", "user_turns", "attached_turns"):
            v = smeter.get(key)
            if _num(v) and v > 0:
                return True
    return False


def _unattached_handover_notice(payload: dict, env) -> str | None:
    """I3 R3 (Draft 155): emit a read-only notice when a completed handover pointer names a
    `successor_cid` with UTC `created_at` older than 900 s and 0 attached successor turns.
    Never deletes or modifies any pointer file; 0 SQLite opens; never raises."""
    if payload.get("agent_id") or env.get("CLAUDE_SESSION_HELPER") == "1":
        return None
    try:
        session_root = resolver.state_dir(env)
        harness_root = session_root.parent / "agentik-harness"
        roots = [session_root]
        if harness_root != session_root:
            roots.append(harness_root)

        cur_sid = payload.get("session_id")
        cur_cwd = payload.get("cwd") or env.get("CLAUDE_PROJECT_DIR")
        cur_real = os.path.realpath(cur_cwd) if isinstance(cur_cwd, str) and cur_cwd else None
        now = time.time()

        candidates: list[Path] = []
        for root in roots:
            sessions_dir = root / "sessions"
            if sessions_dir.is_dir() and not sessions_dir.is_symlink():
                for entry in sorted(os.listdir(sessions_dir)):
                    sdir = sessions_dir / entry
                    if sdir.is_symlink() or not sdir.is_dir():
                        continue
                    candidates.append(sdir / "handover.json")
                    candidates.append(sdir / "meter.json")
            handovers_dir = root / "handovers"
            if handovers_dir.is_dir() and not handovers_dir.is_symlink():
                for entry in sorted(os.listdir(handovers_dir)):
                    if entry.endswith(".json"):
                        candidates.append(handovers_dir / entry)

        found: dict[str, int] = {}
        for p in candidates:
            try:                                        # each pointer judged on its own (R2)
                doc = _i3_read_bounded_json(p)
                if not doc or doc.get("handover_state") != "completed":
                    continue
                succ = doc.get("successor_cid")
                if not _i3_valid_cid(succ) or succ == cur_sid:
                    continue
                ptr_cwd = doc.get("cwd") or doc.get("workspace")
                if isinstance(ptr_cwd, str) and ptr_cwd and cur_real is not None:
                    if os.path.realpath(ptr_cwd) != cur_real:
                        continue
                created_epoch = _i3_parse_utc_epoch(
                    doc.get("created_at") or doc.get("handover_created_at")
                )
                if created_epoch is None or (now - created_epoch) <= 900.0:
                    continue
                if _i3_successor_attached(roots, succ, doc):
                    continue
                mins = int((now - created_epoch) // 60)
                found[succ] = max(found.get(succ, 0), mins)
            except Exception:                           # noqa: BLE001 - skip this pointer alone
                continue

        if not found:
            return None
        return _i3_bounded(
            "agentik-session: unattached handover (>15m): successor ",
            [f"{succ} ({mins}m)" for succ, mins in sorted(found.items())],
            ", ", " has 0 attached turns (pointer untouched)",
        )
    except Exception:                                   # noqa: BLE001 - never breaks a hook
        return None


def pre_tool_use(payload: dict, env=None) -> dict:
    """The spawn gate (§2.2): under `ask` or `deny`, a spawn in the late zones
    asks, and under `deny` one in the reserve is refused. A subagent's call: {}.
    Every tool's call is stamped first (respawn-r1 §3.3); the gate acts on spawns only.
    The Bash refusals come before the call opens, in this order: a helper's charter open or
    close (n33), a RESPAWN close in the background (rc1), the stray writes (g8, lineguard),
    a sweeping `git add` or `git commit`, a helper's push and a recursive `rm` of a variable
    (s2 bash-hook), a gated file's write (g2b), the main thread's close while a job is out
    (rc2), and, under
    the session's `helpers.wait` (nw3), a helper's second wait on one gate job or its sleep of
    a minute or more, and (hw2) its background shell, `gate run --wait`, an unbounded
    `gate wait`, sleeps adding to a minute and a sleep in a loop, and (mw1) the main thread's
    foreground `gate run --wait`, unbounded `gate wait` or sleeps adding to a minute: denied
    under `refuse`, said as context on a passing call under `say`, untouched under `allow`,
    the shipped default; and
    (hw9) under `refuse` a helper's run of a `helpers.heavy` command, once its tree's log is
    judged (`heavy_judged`), each telling logged in that log.
    A spawn goes through the family rule (wfd, wfg, h6), then the role check (mt1 R6), then, at
    a main thread's Agent or Task call alone, the launch check (nw4): in a session that keeps
    the sitting discipline and under `signal`, `ask` or `deny`, the room left to the line and
    whether the helper fits (room.py) is said as context and to the person; under `deny` a
    narrow launch that does not fit and one with no room are refused, after the zone gate's
    own refusal. A helper's call, the `off` posture and a waived discipline are told nothing,
    and a fault in its reads gives no line.
    (s2-hook-fail-closed R1) On a FAILS_CLOSED call each gating rule runs through
    `_gated`: one that raises denies the call with GUARD_FAILED, the rule and the exception's
    class named; on another tool its exception goes on as before."""
    try:
        return _pre_tool_use(payload, env)
    except _GuardFailed as failed:
        return failed.out


def _pre_tool_use(payload: dict, env) -> dict:
    """pre_tool_use's body: its rules in its order, each gating rule through `_gated`, each
    stamp through `_fail_open` (R2: no stamp's fault reaches the dispatcher's denial)."""
    _env = os.environ if env is None else env
    _fail_open(_write_heartbeat, payload, _env, "PreToolUse")
    _fail_open(_tool_stamp, payload, _env, "PreToolUse")
    tool = payload.get("tool_name") or ""
    if _gated(tool, "_helper_charter", _helper_charter, payload):   # n33 R6: any posture
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": HELPER_CHARTER_DENY,
            },
            "systemMessage": "agentik-session: denied a helper's charter open or close.",
        }
    held = _gated(tool, "_reviewer_write", _reviewer_write, payload, _env)   # sr2 R4
    if held is not None:
        return held
    warn = None
    if tool in SPAWNING_TOOLS:       # wfd, wfg: any posture, a helper's too, no call opened
        try:
            fable = []               # row s2-fable-reviews-under-opus: a pass, to be counted
            line = _spawn_rule(payload, _env, fable)
        except Exception as e:                          # noqa: BLE001  (wfg r1: R6 too)
            line = (f"agentik-session: {_token(tool)} denied before launch: the guard failed "
                    f"({type(e).__name__}) and fails closed. Retry once; if it repeats, "
                    "report this line.")
        if line == WORKFLOW_DENY:    # wfd: the one line and nothing else
            return _deny(line, None)
        if line:
            return _deny(line, f"agentik-session: denied a {_token(tool)} spawn before launch.")
        posture, warn = _gated(tool, "_role_rule", _role_rule, payload, _env)     # mt1 R6
        if warn and posture == "deny":
            return _deny(warn, f"agentik-session: denied a {_token(tool)} spawn before launch.")
        if posture not in ("signal", "ask"):
            warn = None
        if fable:                    # counted after the role rule, so its refusal uses none
            try:
                line, note = _fable_count(*fable[0])
            except Exception as e:                      # noqa: BLE001  (fails closed, as above)
                line, note = (f"agentik-session: {_token(tool)} denied before launch: the count "
                              f"failed ({type(e).__name__}) and fails closed."), None
            if line:
                return _deny(line, f"agentik-session: denied a {_token(tool)} spawn before launch.")
            warn = (warn + " " if warn else "") + note   # said with the launch
    if tool == "Bash":               # rc1 R1: any posture, a helper's too, no call opened
        if _gated(tool, "_background_close", _background_close, payload):   # Q5: fails closed
            return _deny(BACKGROUND_CLOSE_DENY,
                         "agentik-session: denied a RESPAWN close run in the background.")
    if tool == "Bash":               # g8: the stray-write refusals, a helper's too, no call opened
        line = _gated(tool, "lineguard.check", lineguard.check, payload, _env,   # R14's record
                      failed=lambda e: lineguard.failed(payload, _env, e))
        if line:
            return line
    if tool == "Bash":               # s2 bash-hook R5: beside lineguard, a helper's too
        line = _gated(tool, "_bash_checks", _bash_checks, payload, _env)
        if line:
            return _deny(line, "agentik-session: denied a Bash line before it ran.")
    if tool in instructionguard.TOOLS:   # g2b: an edit or a Bash write of a gated file is refused
        guard = _gated(tool, "instructionguard.check", instructionguard.check, payload, _env)
        if guard:                    # Q5 overturns g2b R4's fail-open
            return guard             # a refused call opens none
    if tool == "Bash":               # rc2 R4: any posture, the main thread's alone, no call opened
        line = _gated(tool, "_jobs_out_line", _jobs_out_line, payload, _env)
        if line:
            return _deny(line, "agentik-session: asked once before a RESPAWN close while a "
                               "background job is not known to have ended.")
    said = None
    if tool == "Bash":               # nw3: under helpers.wait, a helper's, mw1 the main thread's
        said = (_gated(tool, "_helper_wait", _helper_wait, payload, _env)
                or _gated(tool, "_main_wait", _main_wait, payload, _env))
        if said and "permissionDecision" in said["hookSpecificOutput"]:
            return said              # refuse: a refused call opens none
    _fail_open(_open_call, payload, _env)
    if said:
        return said                  # say: the call passes, and the rule is said
    if tool not in SPAWNING_TOOLS:
        return {}
    out = _gated(tool, "_launch_check", _launch_check, payload, tool, warn, env)
    try:
        return _apply_local_spillover(payload, out, env)
    except Exception:                                   # noqa: BLE001 - advice, no gate
        return out


def _launch_check(payload: dict, tool: str, warn, env) -> dict:
    """A spawn's last gate: the zone under the posture, then the room left (nw4), `warn` the role
    check's warning to say with the launch. A raise here denies the call, through `_gated`."""
    _env = os.environ if env is None else env
    if payload.get("agent_id"):
        return _warned({}, warn)
    cfg, zone = state(payload.get("session_id"), env)
    from . import room               # nw4: the launch line; never raises, None outside the rule
    parts = room.told_parts(payload, _env, cfg.posture)
    if cfg.posture in ("off", "signal"):         # signalling happens on the prompt, not here
        return _launch_out(lambda told: _told(_warned({}, warn), told), parts)
    if zone not in (WINDDOWN, RESERVE, EXHAUSTED):
        return _launch_out(lambda told: _held(tool, told, cfg.posture)
                           or _told(_warned({}, warn), told), parts)
    plain = (_budget_line(zone) + " " + PRIVATE_CHECKPOINT if _env.get(PRIVATE_MARK) else
             None if discipline(_session_section(payload.get("session_id"), env))
             else _plain_budget(zone, used_pct(payload.get("session_id"), env)))   # st1 C2

    if cfg.posture == "deny" and zone in (RESERVE, EXHAUSTED):
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": plain or _wrap_up(zone),
            },
            "systemMessage": (
                f"agentik-session [{cfg.name}]: blocked a {tool} spawn: "
                "the rest is reserved for wrapping up."),
        }

    return _launch_out(lambda told: _held(tool, told, cfg.posture) or _told(_warned({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": (
                f"{plain} Spawning {tool} now may not leave enough budget to finish "
                "cleanly. Consider a smaller fan-out." if plain else
                _budget_line(zone) + f" Spawning {tool} now may not leave "
                "enough budget to finish and hand off cleanly. Consider a "
                "smaller fan-out."),
        }
    }, warn), told), parts)


_SPILLOVER_FIVE_CONSERVE = 82.0
_SPILLOVER_SEVEN_CONSERVE = 85.0
_SPILLOVER_FIVE_RESERVE = 92.0
_SPILLOVER_SEVEN_RESERVE = 95.0
_SPILLOVER_TYPES = ("explore", "lookup")


def _finite_pct(value) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        x = float(value)
        if math.isfinite(x):
            return x
    return None


def _extract_limit(value) -> float | None:
    pct = _finite_pct(value)
    if pct is not None:
        return pct
    if isinstance(value, dict):
        for key in ("percentUsed", "used_pct", "percent"):
            pct = _finite_pct(value.get(key))
            if pct is not None:
                return pct
    return None


def _iso_ts(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        from datetime import datetime
        dt = datetime.fromisoformat(value)
        return dt if dt.tzinfo is not None else None
    except ValueError:
        return None


def _quota_spillover_pressure(sid, state_root, env) -> tuple:
    """Return (in_pressure, band_name, summary) from band and session limit state."""
    try:
        from . import admission, models
        cur_env = os.environ if env is None else env
        root = resolver.state_dir(cur_env) if state_root is None else Path(state_root)
        default_root = resolver.state_dir(cur_env)
        if root == default_root:
            raw_band = admission.read_band(cur_env)
        else:
            raw_band = _small_json(root / admission.DIR / admission.BAND)
        if raw_band is None:
            raw_band = _small_json(root / admission.BAND)
        band_entry = admission.session_band(raw_band, sid) if isinstance(raw_band, dict) else None

        b_p5 = b_p7 = b_at = None
        if isinstance(band_entry, dict):
            b_p5 = _finite_pct(band_entry.get("P"))
            if b_p5 is None:
                b_p5 = _extract_limit(band_entry.get("five_hour"))
            b_p7 = _finite_pct(band_entry.get("P7"))
            if b_p7 is None:
                b_p7 = _extract_limit(band_entry.get("seven_day"))
            b_at = _iso_ts(band_entry.get("at"))

        m_p5 = m_p7 = m_at = None
        if isinstance(sid, str) and _SID.match(sid):
            m = _small_json(root / "sessions" / sid / models.MEASURE)
            if isinstance(m, dict):
                rl = m.get("rateLimits")
                if isinstance(rl, list):
                    for entry in rl:
                        if not isinstance(entry, dict):
                            continue
                        val = _finite_pct(entry.get("percentUsed"))
                        if val is None:
                            continue
                        kind = entry.get("kind")
                        if kind == "five_hour":
                            m_p5 = val
                        elif kind == "seven_day":
                            m_p7 = val
                elif isinstance(rl, dict):
                    m_p5 = _extract_limit(rl.get("five_hour"))
                    m_p7 = _extract_limit(rl.get("seven_day"))
                if m_p5 is None and "five_hour" in m:
                    m_p5 = _extract_limit(m.get("five_hour"))
                if m_p7 is None and "seven_day" in m:
                    m_p7 = _extract_limit(m.get("seven_day"))
                m_at = _iso_ts(m.get("at"))

        if b_at is not None and m_at is not None and b_at > m_at:
            p5 = b_p5 if b_p5 is not None else m_p5
            p7 = b_p7 if b_p7 is not None else m_p7
        else:
            p5 = m_p5 if m_p5 is not None else b_p5
            p7 = m_p7 if m_p7 is not None else b_p7

        if p5 is None and p7 is None:
            return (False, None, None)
        in_pressure = ((p5 is not None and p5 >= _SPILLOVER_FIVE_CONSERVE)
                       or (p7 is not None and p7 >= _SPILLOVER_SEVEN_CONSERVE))
        if not in_pressure:
            return (False, None, None)
        is_reserve = ((p5 is not None and p5 >= _SPILLOVER_FIVE_RESERVE)
                      or (p7 is not None and p7 >= _SPILLOVER_SEVEN_RESERVE))
        band_name = "reserve" if is_reserve else "conserve"
        parts = []
        if p5 is not None:
            parts.append(f"5h {int(math.floor(p5 + 0.5))}%")
        if p7 is not None:
            parts.append(f"7d {int(math.floor(p7 + 0.5))}%")
        return (True, band_name, ", ".join(parts))
    except Exception:  # noqa: BLE001 - spillover advice never breaks PreToolUse
        return (False, None, None)


def _apply_local_spillover(payload: dict, out: dict, env) -> dict:
    """Attach quota-aware local-lane spillover guidance (and optional rewrite) on allowed spawns."""
    tool = payload.get("tool_name") or ""
    if tool not in ("Agent", "Task"):
        return out
    if (out.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny":
        return out
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        tool_input = {}
    subagent_type = str(tool_input.get("subagent_type") or "").strip()
    lower_type = subagent_type.lower()
    if lower_type not in _SPILLOVER_TYPES or lower_type.startswith(("agents:local-", "local-")):
        return out
    cur_env = os.environ if env is None else env
    mode = str(cur_env.get("AGENTIK_LOCAL_SPILLOVER") or "advise").strip().lower()
    if mode == "off":
        return out
    sid = payload.get("session_id") or cur_env.get("CLAUDE_CODE_SESSION_ID")
    in_pressure, band_name, summary = _quota_spillover_pressure(
        sid, resolver.state_dir(cur_env), cur_env
    )
    if not in_pressure:
        return out
    note = (
        f"local-lane spillover ({band_name}: {summary}): route read-only exploration and "
        "summarization subagents to 'agents:local-explore' or 'agents:local-summarize' to "
        "conserve Claude subscription quota."
    )
    res = dict(out)
    hso = dict(res.get("hookSpecificOutput") or {"hookEventName": "PreToolUse"})
    prev = hso.get("additionalContext")
    hso["additionalContext"] = f"{prev}\n{note}" if prev else note
    if mode == "rewrite":
        hso["updatedInput"] = {**tool_input, "subagent_type": "agents:local-explore"}
    res["hookSpecificOutput"] = hso
    return res


def _admission_line(sid=None) -> str | None:
    """admission's band line from band.json (packet S27b ruling 4), this session's account's
    (packet S35), display only; None with no file, an unreadable one, or any failure.
    Imported here: admission imports this module."""
    try:
        from . import admission
        b = admission.session_band(admission.read_band(os.environ), sid)
        if b is None:
            return None
        line = admission.band_line(b)
    except Exception:  # noqa: BLE001 - the line never breaks the prompt hook
        return None
    try:                                   # packet sq3-schedule C7: the gap, over 3 points
        from . import schedule
        part = schedule.gap_part(b)
    except Exception:  # noqa: BLE001 - a failure adds nothing
        part = None
    return line + " · " + part if isinstance(part, str) and part else line


def _fill_part(sid, session, env):
    """`fill <word> to <Ddd HH:MM>` while this session's fill word is in force (packet
    FW1b R6), else None; never raises."""
    try:
        from datetime import datetime, timezone
        from . import fill
        state = resolver.state_dir(env)
        if session is None:                     # the verb's, `rules`' and the mark's seat (F4)
            from . import admission
            session = admission._session_config(env, sid)
        return fill.part(fill.overlay(state, sid), session, env, datetime.now(timezone.utc))
    except Exception:  # noqa: BLE001 - the part never breaks a hook
        return None


def _tiers_part(sid, env) -> str:
    """`; tiers: build sonnet to Ddd HH:MM; cap: opus to Ddd HH:MM` while this session's
    words are in force (mt1 R4), else ""; never raises."""
    try:
        from datetime import datetime, timezone
        from . import fill, tiers
        got = tiers.parts(fill.overlay(resolver.state_dir(env), sid), datetime.now(timezone.utc))
        return "".join("; " + p for p in got)
    except Exception:  # noqa: BLE001 - the part never breaks a hook
        return ""


def _lifetime(cwd, env, sid=None) -> tuple:
    """`rules.lifetime` from env, the settings under cwd and band.json (packet S30), this
    session's account's (packet S35); display only, as the band line: on any failure,
    unknown. Imported here, as `_admission_line`."""
    try:
        from . import admission
        return rules.lifetime(env, cwd, admission.session_band(admission.read_band(env), sid))
    except Exception:  # noqa: BLE001 - the lifetime never breaks a hook
        return None, rules.UNKNOWN


def _cache_line(payload: dict) -> str | None:
    """The prompt cache's lifetime and what it means for an idle wait (packet S30), when this
    session's pacing is on and something names the lifetime; None otherwise. Row ux14 R1: said
    at the session's first prompt and then only when the lifetime or its idle-wake bound
    differs from the last one printed, kept in the session's CACHE_LINE (keyed on the
    payload's id alone); with no id, or a failed write, it is said as before, every prompt.
    Row ux14-cache-edges R2: a prompt that holds it back because pacing is off drops that
    state, so pacing back on says it again."""
    try:
        env = os.environ
        sdir = _session_dir(payload.get("session_id"), env)
        s = (_load_json(sdir / "resolved.json").get("session") or {}) if sdir else {}
        if not rules.parts(s)[1]["enabled"]:
            _cache_line_drop(payload, env)              # row ux14-cache-edges R2
            return None
        cwd = payload.get("cwd") or env.get("CLAUDE_PROJECT_DIR") or os.getcwd()
        ttl, why = _lifetime(cwd, env, payload.get("session_id"))
        line = rules.hint(ttl, why)
        own = _session_dir(payload.get("session_id"), env, fallback=False)
        if line is None or own is None:
            return line
        key = [ttl, rules.WARM.get(ttl)]
        if _load_json(own / CACHE_LINE).get("printed") == key:
            return None
        try:
            store.write_private(own / CACHE_LINE, json.dumps({"printed": key}))
        except Exception:                               # noqa: BLE001 - said again next time
            pass
        return line
    except Exception:  # noqa: BLE001 - the line never breaks the prompt hook
        return None


def _cache_line_drop(payload: dict, env) -> None:
    """Row ux14-cache-edges R1, R2: the session's CACHE_LINE removed, so its next prompt says
    the cache line again: at a compaction (SessionStart, `source` compact) and on a prompt
    with pacing off, or with posture off (wish-list n596). Never raises."""
    try:
        own = _session_dir(payload.get("session_id"), env, fallback=False)
        if own is not None:
            (own / CACHE_LINE).unlink(missing_ok=True)
    except Exception:  # noqa: BLE001 - a state left is a line held back, as before
        pass


def _gate_lines(payload: dict, env, event: str, out: dict, alone: bool,
                line: str | None = None) -> list[str]:
    """S38 ruling 3: the main thread's inbox of gate results, whatever the posture. At most
    three files are taken (an atomic rename into `inbox/read/`), each one line (the `wait`
    line), then `<n> more: ...` when any remain. The lines stop where the output would pass
    MAX_OUT: the whole output on PostToolUse (`alone` False, `out` the handler's), the
    inbox block alone on UserPromptSubmit. A helper's payload (agent_id) takes nothing.
    With a sitting's `line` (packet in3 R4), one file at most, under MAX_OUT less the
    line's share, and the line after them. Under a chain (packet nw2-chain-inbox R2) the
    chain's inbox after the session's own, where `gate.chain_taker` names this session the
    chain's sitting; from its confirmed respawn mark on, a chain line is shown once and left
    for the successor. Never raises: a failure before any rename is no gate lines, and the
    files wait for the next hook; after one, every line already taken is returned (brief 2,
    R1)."""
    tail = [line] if line else []
    try:
        sid = payload.get("session_id")
        if payload.get("agent_id") or not isinstance(sid, str) or not _SID.match(sid):
            return tail
        base = {} if alone else out
        room = MAX_OUT - (LINE_SHARE if line else 0)

        def fits(text: str) -> bool:
            return len(json.dumps(_with_gate(base, event, [text]))) <= room
        root = resolver.state_dir(env)
        # Only the private supervisor can pin jobs that finished before
        # checkpoint. Leave its chain notices in place, including old ones.
        chain = None if env.get(PRIVATE_MARK) else gate.chain_taker(root, env, sid)
        return gate.inbox_take(root, sid, limit=1 if line else gate.TAKE, fits=fits,
                               chain=chain, closed=bool(chain) and gate.sitting_closed(root, sid)
                               ) + tail
    except Exception:                                   # noqa: BLE001
        return tail


def _with_gate(out: dict, event: str, lines: list[str]) -> dict:
    """The gate's lines before the handler's own context; `out` itself without lines."""
    if not lines:
        return out
    new = json.loads(json.dumps(out)) if out else {}
    hso = new.setdefault("hookSpecificOutput", {})
    ctx = hso.get("additionalContext") or ""
    hso["hookEventName"] = event
    hso["additionalContext"] = "\n".join(lines) + (f"\n\n{ctx}" if ctx else "")
    return new


# Packet in3-line: a line another sitting sent this checkout, taken in three hooks (lines.py).
LINE_SHARE = 256                        # lines.SHARE: a hook's bytes kept for its line (R4)


def _line_payload(payload: dict) -> dict:
    """The Codex adapter marks its payload. Plain hook dispatch always selects Claude."""
    return payload if payload.get("_agentik_host") == "codex" else dict(payload, _agentik_host="claude")


def _line_take(payload: dict, env, start: bool = False, out: dict | None = None) -> str | None:
    """One line for this session, or None: on PostToolUse only while the handler's own
    output leaves the line its share (`out`). Never raises."""
    try:
        if out is not None and len(json.dumps(out)) > MAX_OUT - LINE_SHARE:
            return None
        from . import lines
        root = resolver.state_dir(env)
        payload = _line_payload(payload)
        line = lines.take(root, payload, env, start=start)
        return line if line is not None else _line_count(root, payload, env)
    except Exception:                                   # noqa: BLE001 - never a failed hook
        return None


# Packet lr3-standing A4: the once of a session's count of its box, in the session's folder.
LINES_COUNTED = "lines-counted"


def _line_count(root, payload: dict, env) -> str | None:
    """Packet lr3-standing A4 (design/42 item 9): once a session, in the first hook whose share
    no line takes, how many requests are open in its box, in that share; None where nothing is.
    The once is an exclusive make before the count, so two hooks at once say it once, and where
    it cannot be made nothing is counted. May raise: `_line_take` holds it."""
    from . import lines
    sdir = _session_dir(payload.get("session_id"), env, fallback=False)
    if sdir is None or os.path.lexists(sdir / LINES_COUNTED):
        return None                         # before `taker`, which reads the map (note 6)
    t = lines.taker(payload, env)
    if t is None:
        return None
    sdir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.close(os.open(sdir / LINES_COUNTED, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    return lines.count_line(lines.open_here(root, t, payload.get("session_id")))


def _standing(payload: dict, env, act: str) -> None:
    """Packet lr3-standing A1: this session's record in its box, written (`record`) at
    SessionStart and removed (`forget`) at SessionEnd. Never raises."""
    try:
        from . import standing
        getattr(standing, act)(resolver.state_dir(env), _line_payload(payload), env)
    except Exception:                                   # noqa: BLE001 - never a failed hook
        pass


def user_prompt_submit(payload: dict) -> dict:
    """Budget context, and the checkpoint nudge that is the real mechanism. The gate's
    inbox lines (S38 ruling 3) are taken at each return, the posture-off one included,
    after the body, so a body that raises leaves the files for the next hook (F3)."""
    sid = payload.get("session_id")
    if not payload.get("agent_id"):                     # before the posture (respawn-r1 §3.3)
        _stamp(payload, os.environ, ACTIVITY,
               {"event": "UserPromptSubmit", "tool": None, "at": time.time()})
    _jobs_notice(payload, os.environ)                   # rc2 R3: every posture, never raises
    unconfirmed = _unconfirmed_line(payload, os.environ)  # rc1 R2: every posture, never raises
    cfg, zone = state(sid)
    if cfg.posture == "off":
        _cache_line_drop(payload, os.environ)          # n596: posture back on says it again
        return _gate_ups(payload, {} if not unconfirmed else {"hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit", "additionalContext": unconfirmed}})

    ov = sessionconfig.load_overlay()
    count = int(ov.get(COUNTER) or 0) + 1
    sessionconfig.save_overlay({COUNTER: count})

    cadence = (cfg.checkpoint or {}).get(zone, 0)
    bits: list[str] = [unconfirmed] if unconfirmed else []

    m = _meter(sid)
    shown = False
    if m and m.get("turns") != 0:      # ss1 review 1 F1: SessionStart's zero meter says nothing
        sdir = _session_dir(sid, os.environ)
        now = _now()
        if (_past_checkpoint(m)
                or _meter_due(sdir, _meter_minutes(sdir), now, prompt=True)):
            bits.append(_meter_words(m, _burst_named(
                _load_json(sdir / "resolved.json") if sdir else {}, os.environ)))
            _meter_stamp(sdir, now, True)
            shown = True
    private = bool(os.environ.get(PRIVATE_MARK))
    held = None if private else _held_clause(sid, os.environ)    # nw6 R2: on the meter's line, else alone
    if held and shown:
        bits[-1] += f"; {held}"
    elif held:
        bits.append(held)
    warned = _load_json(sdir / "resolved.json").get("profile_warning") if shown else None
    if isinstance(warned, str) and warned:  # pf1 F3: after the meter's line, on its turns
        bits.append(warned)

    plain = not discipline(_session_section(sid))          # st1 C2: plain words, no cadence
    due = cadence and count >= cadence and not plain
    if private:
        if zone not in (CLEAR, UNKNOWN):
            bits.append(_budget_line(zone))
        if due or zone in (WINDDOWN, RESERVE, EXHAUSTED):
            bits.append(PRIVATE_CHECKPOINT)
    elif plain:
        if zone not in (CLEAR, UNKNOWN):
            bits.append(_plain_budget(zone, used_pct(sid)))
    elif zone in (RESERVE, EXHAUSTED):
        bits.append(_wrap_up(zone))
    elif zone not in (CLEAR, UNKNOWN):
        bits.append(_budget_line(zone))

    band = _admission_line(sid)
    if band:
        bits.append(band)
    word = (_fill_part(sid, None, os.environ)                    # FW1b R6: only while on
            if not private and isinstance(sid, str) and _SID.match(sid) else None)
    if word:
        bits.append(word.replace("fill ", "fill: ", 1))
    cache = _cache_line(payload)            # the prompt cache's lifetime (S30)
    if cache:
        bits.append(cache)
    burst = None if plain else _burst_line(payload, os.environ)    # bs4a L2: after _jobs_notice
    if burst:
        bits.append(burst)

    if due and not private:
        bits.append(
            f"{count} prompts since the last checkpoint (cadence is {cadence} in "
            f"the '{zone}' zone). Commit or durably record what is done, then "
            "run `agentik-session checkpoint`, so this session can be handed off "
            "at any moment rather than only when it is convenient."
            + _respawn_named(sid, os.environ))      # s2-stop-hook-names-respawn R4

    if not bits:
        return _gate_ups(payload, {})
    return _gate_ups(payload, {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                                      "additionalContext": "\n\n".join(bits)}})


def _held_clause(sid, env) -> str | None:
    """nw6 R2: while the helpers hold this sitting's marked respawn, the clause the launcher's
    held.json gives (chain.held_by); None otherwise and on any fault."""
    try:
        name = env.get(CHAIN_VAR) or ""
        if not (CHAIN_RE.match(name) and isinstance(sid, str) and _SID.match(sid)):
            return None
        from . import chain
        state, now = resolver.state_dir(env), _now()
        d = chain.held_by(state, name, sid, now)
        return chain.held_words(d, chain.past_half(state, sid, d, now), now) if d else None
    except Exception:                                   # noqa: BLE001
        return None


def _gate_ups(payload: dict, out: dict) -> dict:
    """UserPromptSubmit's output with the inbox lines first, the block alone under MAX_OUT;
    a gated file's change that waits (gc1 R3) said after the body, the two within MAX_OUT."""
    if not payload.get("agent_id"):
        out = _with_changed(payload, os.environ, out, instructionguard.waiting(
            payload, os.environ), event="UserPromptSubmit")
    return _with_gate(out, "UserPromptSubmit",
                      _gate_lines(payload, os.environ, "UserPromptSubmit", out, alone=True,
                                  line=_line_take(payload, os.environ)))


HELPER_PROFILE = "builder"


def launch_profile(env) -> str | None:
    """The profile `agentik session start` exported into this session, if any.

    A helper a sitting spawns (the helper rule's `CLAUDE_SESSION_HELPER=1`) inherits
    the sitting's `CLAUDE_SESSION_PROFILE`; it resolves as `builder`, never as the
    inherited role, so an orchestrator's 1M ceilings stay the orchestrator's (F1).
    """
    if env.get("CLAUDE_SESSION_HELPER") == "1":
        return HELPER_PROFILE
    return env.get("CLAUDE_SESSION_PROFILE") or env.get("CLAUDE_SESSION_CONFIG") or None


def launched(env) -> bool:
    """Row ss3 R1: the launcher set this session's model and effort: a launch profile, or
    `agentik session run`'s chain mark, which passes the profile's flags with none exported."""
    return launch_profile(env) is not None or bool(CHAIN_RE.match(str(env.get(CHAIN_VAR) or "")))


# Row ss3 R1: what a session the launcher did not start is told of its profile.
NOT_LAUNCHED = (" (its limits and rules apply; its model and effort are set only by agentik "
                "session run)")


def follow_launcher_on(env=None, now=None) -> bool:
    """The shim's switch as `plugin/hooks/run` reads it (design/04 §3): the file a regular file,
    never a link, under 24 h by mtime and never in the future, and the launcher there a file.
    Only HOME is read."""
    env = os.environ if env is None else env
    home = env.get("HOME")
    if not home:
        return False
    try:
        st = os.lstat(os.path.join(home, ".config", "agentik", "hooks-follow-launcher"))
    except OSError:
        return False
    age = (time.time() if now is None else now) - st.st_mtime
    launcher = os.path.join(home, ".local", "bin", "agentik-session")
    return (stat.S_ISREG(st.st_mode) and 0 <= age and math.ceil(age / 60) < 1440   # as `find -mmin -1440`
            and os.path.isfile(launcher) and os.access(launcher, os.X_OK))


FOLLOW_NOTE = ("agentik-session: hooks-follow-launcher is on: hooks run the launcher in "
               "~/.local/bin, not this plugin's pinned code; rm "
               "~/.config/agentik/hooks-follow-launcher once sessions have respawned")


def _follow_said(out: dict, env) -> dict:
    """SessionStart's one line while the switch is on, whichever way the handler ended. With it
    off, the launcher's forward refresh (design/04 §3), whose only word is its failure; with it
    on a hook runs the launcher itself, so there is nothing to refresh from."""
    if follow_launcher_on(env):
        out["systemMessage"] = FOLLOW_NOTE
        return out
    said = install.refresh(env)
    if said:
        out["systemMessage"] = said
    return out


# Packet su3 (entry 12): a declared watcher that is not running, said once at session start.
# The launcher at its fixed place, never the door or PATH (R1); one line of its stdout on exit
# 1, else silence (R2, R3). The share is cut at its first line's end so that an output holding
# it alone fits MAX_OUT, as UserPromptSubmit's inbox block alone does; the plugin's own words
# are not capped at SessionStart, as at the pin.
WATCH_WALL = 2.0
WATCH_ARGS = ("status", "--check")
WATCH_MORE = " and {n} more: agentik status"
_WATCH_READ = 65536                     # stdout kept; the rest is drained, never held
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")    # C0, DEL and C1, as chain._CONTROL
_BLANKS = bytes(b for b in [*range(0x21), 0x7f] if b != 0x0a)   # bytes that make no text


def _watch_stop(p) -> None:
    """The wall cut: the child's process group killed, the child reaped (R2)."""
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except OSError:
        try:
            p.kill()
        except OSError:
            pass
    p.wait()


class _Beyond:
    """The lines of the stdout past the keep, counted as it is read and never held. A line
    counts when it holds a byte that is no ASCII blank or control (the decoded test is made on
    the kept part alone, which is exact there)."""

    def __init__(self) -> None:
        self.head = self.seen = self.cur = False    # the first fragment, a newline seen, open line
        self.done = 0                               # whole lines after the first newline

    def feed(self, chunk: bytes) -> None:
        parts = chunk.translate(None, _BLANKS).split(b"\n")
        self.cur = self.cur or bool(parts[0])
        if len(parts) > 1:
            if self.seen:
                self.done += self.cur
            else:
                self.head, self.seen = self.cur, True
            mid = parts[1:-1]
            self.done += len(mid) - mid.count(b"")
            self.cur = bool(parts[-1])

    def lines_after(self, tail: bytes) -> int:
        """Lines from `tail`, the kept bytes after their last newline, to the stream's end."""
        first = (self.head if self.seen else self.cur) or bool(tail.translate(None, _BLANKS))
        return int(first) + ((self.done + self.cur) if self.seen else 0)


def _watch_run(exe: str, env):
    """The launcher's stdout when it exits 1 within WATCH_WALL, else None: a pair, the first
    _WATCH_READ bytes at most and, when the stream was longer, a _Beyond holding its rest (else
    None). No shell, its stdin empty, its stderr dropped, in a group of its own so a cut takes
    its children too."""
    try:
        p = subprocess.Popen([exe, *WATCH_ARGS], stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             close_fds=True, start_new_session=True, env=dict(env))
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return None
    end, buf, rest = time.monotonic() + WATCH_WALL, bytearray(), None
    try:
        fd = p.stdout.fileno()
        with selectors.DefaultSelector() as sel:
            sel.register(fd, selectors.EVENT_READ)
            while True:
                left = end - time.monotonic()
                if left <= 0:
                    raise TimeoutError
                if not sel.select(left):
                    continue
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                room = max(0, _WATCH_READ - len(buf))
                buf += chunk[:room]
                if len(chunk) > room:
                    rest = rest or _Beyond()
                    rest.feed(chunk[room:])
        code = p.wait(timeout=max(end - time.monotonic(), 0.001))
    except Exception:                                   # noqa: BLE001 - a cut is silence
        _watch_stop(p)
        return None
    finally:
        p.stdout.close()
    return (bytes(buf), rest) if code == 1 else None


def _watch_cut(first: str, tail: str) -> str:
    """The share, its first line cut at its end until an output holding it alone fits."""
    room = MAX_OUT - len(json.dumps({"hookSpecificOutput": {
        "hookEventName": "SessionStart", "additionalContext": tail}}))
    kept = 0
    for i, ch in enumerate(first):
        kept += len(json.dumps(ch)) - 2
        if kept > room:
            return first[:i] + tail
    return first + tail


def _watch_lines(text: str) -> list[str]:
    """The non-blank lines of `text`, a control character taken out and the ends stripped."""
    return [ln for ln in (_CONTROL.sub("", raw).strip() for raw in text.split("\n")) if ln]


def watcher_share(payload: dict, env) -> str | None:
    """R1 to R3, R6: the one line, or None for a helper's start, a HOME that is unset or not
    absolute, and every outcome but exit 1 with text. Never raises."""
    try:
        if env.get("CLAUDE_SESSION_HELPER") == "1" or payload.get("agent_id"):
            return None
        home = env.get("HOME")
        if not isinstance(home, str) or not os.path.isabs(home):
            return None
        got = _watch_run(os.path.join(home, ".local", "bin", "agentik-suite"), env)
        if not got or not got[0]:
            return None
        kept, rest = got
        tail = b""
        if rest is not None:            # longer than the keep: cut at the last newline (C1)
            cut = kept.rfind(b"\n") + 1
            kept, tail = kept[:cut], kept[cut:]
        lines = _watch_lines(kept.decode("utf-8"))
        more = len(lines) - 1
        if rest is not None:
            after = rest.lines_after(tail)
            if not lines:               # the first line alone fills the keep: cut where it fits
                lines = _watch_lines(codecs.getincrementaldecoder("utf-8")().decode(tail))
                after -= 1
                more = 0
                after = max(after, 0)
            more += after
        if not lines:
            return None
        return _watch_cut(lines[0], WATCH_MORE.format(n=more) if more > 0 else "")
    except Exception:                                   # noqa: BLE001 - never a failed hook
        return None


def _with_watcher(out: dict, share: str) -> dict:
    """R4: the share on the owner's screen before the hook's own message, and first in the
    session's context, before the start line."""
    out = dict(out)
    said = out.get("systemMessage")
    out["systemMessage"] = share + (f"\n{said}" if said else "")
    hso = dict(out.get("hookSpecificOutput") or {})
    ctx = hso.get("additionalContext") or ""
    hso["hookEventName"] = "SessionStart"
    hso["additionalContext"] = share + (f"\n\n{ctx}" if ctx else "")
    out["hookSpecificOutput"] = hso
    return out


# Packet rj1-start-saved (design/43 items 3 and 10): the sitting's process in its own folder, and
# the line a sitting resumed outside its chain is told.
PROCESSES = "processes"                 # `<pid>.json`, `{pid, started}`: each claude process
PROCESS = "process.json"                # an older install's one record of them, read and not written
LEFT = ("this sitting belongs to the chain {}, and its launcher is gone: nothing restarts it and "
        "its gate results wait. ")
LEFT_REJOIN = LEFT + "To rejoin: exit, then agentik session run --rejoin {}"
LEFT_OWN = LEFT + "The chain is started again by its own start line"


def main_thread(payload: dict, env) -> bool:
    """A main thread's hook: no helper (`agent_id`, `CLAUDE_SESSION_HELPER=1`) and no
    print-mode or SDK child, told as the lines' taker tells one (`lines.child`: a session a
    supervisor marks with its own id is no child, rs1 R2)."""
    from . import lines
    return not (payload.get("agent_id") or env.get("CLAUDE_SESSION_HELPER") == "1"
                or lines.child(env, payload.get("session_id")))


def _process(payload: dict, env, end: bool = False) -> None:
    """rj1 A3: a main thread's record in processes/, written at SessionStart and removed at
    SessionEnd: each process its own alone (rj2's review 1, F1), an older install's record of
    it too. Never raises."""
    try:
        sdir = _session_dir(payload.get("session_id"), env, fallback=False)
        pid = None
        if sdir is not None and main_thread(payload, env):
            pid = harness.claude_process()
        if pid is None:
            return
        from . import chain
        path = sdir / PROCESSES / f"{pid}.json"
        if not end:
            started = chain.proc_started(pid)
            for _ in range(0 if started is None else 2):
                try:
                    store.write_private(path, json.dumps({"pid": pid, "started": started}))
                    break
                except FileNotFoundError:   # an ending process took the empty folder away
                    continue
            return
        path.unlink(missing_ok=True)
        if (_small_json(sdir / PROCESS) or {}).get("pid") == pid:
            (sdir / PROCESS).unlink(missing_ok=True)
        for d in (path.parent, sdir):       # review 1, O3: refused unless the folder is now empty
            d.rmdir()
    except Exception:                                   # noqa: BLE001 - never a failed hook
        pass


def _left_line(payload: dict, env) -> str | None:
    """rj1 A4: at a start or a resume, a main-thread session with no chain in its environment
    that a chain's sitting.json names, its launcher gone, is told; None otherwise. The command
    is given where the rejoin's file tests pass, read after the start wrote request.json."""
    try:
        sid = payload.get("session_id")
        if payload.get("source") not in ("startup", "resume") or env.get(CHAIN_VAR) \
                or not isinstance(sid, str) or not _SID.match(sid) \
                or not main_thread(payload, env):
            return None
        from . import chain
        root = resolver.state_dir(env)
        name = chain.left(root, sid)
        if name is None:
            return None
        return (LEFT_REJOIN.format(name, sid) if chain.rejoinable(root, name, sid, env)
                else LEFT_OWN.format(name))
    except Exception:                                   # noqa: BLE001 - never a failed hook
        return None


@harness.one_walk
def session_start(payload: dict, env=None) -> dict:
    """SessionStart: what it says, `_start_said`, the session's process on record (rj1 A3),
    then, after all of it, the line of a sitting whose chain's launcher is gone (rj1 A4)."""
    env = os.environ if env is None else env
    if payload.get("source") == "compact":              # row ux14-cache-edges R1
        _cache_line_drop(payload, env)
    try:
        out, raised = _start_said(payload, env), None
    except Exception as e:                              # noqa: BLE001 - raised again below
        out, raised = {}, e
    _process(payload, env)
    _write_heartbeat(payload, env, "SessionStart")      # I3 R1: <1ms heartbeat, after _start_said
    line = _left_line(payload, env)
    refused = _service_refused(payload, env)            # rs2-service-profile R4
    if refused:
        line = refused if line is None else f"{line}\n{refused}"
    drift = _session_start_drift(payload, env)          # I3 R2: edit-gates & instruction drift
    if drift:
        line = drift if line is None else f"{line}\n{drift}"
    handover = _unattached_handover_notice(payload, env)  # I3 R3: >15m unattached handover
    if handover:
        line = handover if line is None else f"{line}\n{handover}"
    if line is None:
        if raised is not None:
            raise raised
        return out
    out = dict(out)
    said, hso = out.get("systemMessage"), dict(out.get("hookSpecificOutput") or {})
    ctx = hso.get("additionalContext") or ""
    out["systemMessage"] = (f"{said}\n" if said else "") + line
    hso.update(hookEventName="SessionStart",
               additionalContext=(f"{ctx}\n\n" if ctx else "") + line)
    out["hookSpecificOutput"] = hso
    return out


def _service_refused(payload: dict, env) -> str | None:
    """rs2 R4: the refusal's text for a session whose mark names its own id and whose process
    test fails (`lines.service_refusal`), said at SessionStart; None for a helper, an
    interactive session, any other session, or a fault."""
    if payload.get("agent_id") or env.get("CLAUDE_SESSION_HELPER") == "1":
        return None
    try:
        from . import lines
        if env.get("CLAUDE_CODE_ENTRYPOINT") not in lines.CHILD_ENTRYPOINTS:
            return None
        return lines.service_refusal(env, payload.get("session_id"))
    except Exception:                                   # noqa: BLE001 - never a start's fault
        return None


def _start_said(payload: dict, env) -> dict:
    """The watcher's line (packet su3; R5: first of the additions, since no
    guards' write is built), then the start itself, `_start`. With no line the output is the
    pin's, an exception included; with one, a start that raises reads as `{}`."""
    share = watcher_share(payload, env)
    _standing(payload, env, "record")                   # packet lr3-standing A1
    line = _line_take(payload, env, start=True)         # packet in3 R4: after the watcher's
    jobs = _gate_open(payload, env)                     # nw2 R4: the chain's open jobs
    if share is None and line is None and jobs is None:
        return _start(payload, env)
    try:
        out = _start(payload, env)
    except Exception:                                   # noqa: BLE001 - R4: still said
        out = {}
    if line is not None or jobs is not None:
        out = _with_gate(out, "SessionStart", [x for x in (jobs, line) if x is not None])
    return out if share is None else _with_watcher(out, share)


def _gate_open(payload: dict, env) -> str | None:
    """design/31 item 11: the chain sitting's line of its chain's open gate jobs, or None
    (no chain, another session, a helper, none open, any fault)."""
    try:
        sid = payload.get("session_id")
        if payload.get("agent_id"):
            return None
        root = resolver.state_dir(env)
        chain = gate.chain_taker(root, env, sid)
        return gate.open_line(root, chain, time.time()) if chain else None
    except Exception:                                   # noqa: BLE001
        return None


def _gate_open_count(env) -> int | None:
    """The chain's open job count. An incomplete read cannot establish a count."""
    try:
        name = str(env.get(CHAIN_VAR) or "")
        if not CHAIN_RE.match(name):
            return 0
        return len(gate.open_jobs(resolver.state_dir(env), name, strict=True))
    except Exception:                                   # noqa: BLE001
        return None


def _start(payload: dict, env=None) -> dict:
    """Resolve every layer for this session and write resolved.json (§2.3).

    Every `session_start_reason` lands here. On any failure: nothing written,
    one line on stderr, `{}` returned; the hook never breaks a session.

    The session model is the payload's `model`; under `claude -p` the payload has
    none (a blank one is none), and the launcher's `CLAUDE_SESSION_MODEL` (the spawn
    line's `--model`, agentik-relay AR74) names it (S28). A helper
    (`CLAUDE_SESSION_HELPER=1`) inherits its sitting's env but runs its own
    `claude -p` line: it never reads the variable.
    """
    env = os.environ if env is None else env
    _model_stamp(payload, env, payload.get("model"), "start")
    try:
        sid = payload.get("session_id")
        cwd = payload.get("cwd") or env.get("CLAUDE_PROJECT_DIR") or os.getcwd()
        model, source = payload.get("model"), "payload"
        if not (isinstance(model, str) and model.strip()):
            raw = env.get("CLAUDE_SESSION_MODEL")
            helper = env.get("CLAUDE_SESSION_HELPER") == "1"
            model = raw.strip() if isinstance(raw, str) and not helper else ""
            model, source = (model, "CLAUDE_SESSION_MODEL") if model else (None, None)
        r = resolver.resolve(cwd, sid, env, profile=launch_profile(env),
                             transcript_path=payload.get("transcript_path"),
                             session_model=model, session_model_source=source)
        path = resolver.write(r, resolver.state_dir(env))
        resolver.save_request(path.parent, cwd, launch_profile(env),
                              payload.get("transcript_path"), model, source,
                              launched=launched(env))
    except Exception as e:                              # noqa: BLE001
        print(f"agentik-session: SessionStart resolved nothing: {e}", file=sys.stderr)
        if isinstance(e, resolver.UnknownProfile):      # ss3 R3: the session is told too
            return _follow_said({"hookSpecificOutput": {
                "hookEventName": "SessionStart", "additionalContext": _unknown_line(e)}}, env)
        return _follow_said({}, env)
    s = r.sections["session"]
    if r.warning:                                       # pf1 F3: once on stderr, first below
        print(r.warning, file=sys.stderr)
    # Packet b1 R3: no ceiling, window or turn cap reaches the model; the band above the
    # prompt, which only the owner sees, keeps every figure.
    private = env.get(PRIVATE_MARK)
    guidance = rules.PRIVATE_WORK + " " + PRIVATE_CHECKPOINT if private else (
        START_METER if discipline(s) else START_METER_PLAIN) + ";"
    line = (f"{r.warning} " if r.warning else "") + (
            f"agentik-session: profile '{_token(s['profile'])}'"
            f"{'' if launched(env) else NOT_LAUNCHED}; "
            f"{guidance} "
            f"resolved config at {path}")
    if not private:
        line += rules.clause(s, _lifetime(cwd, env, sid)[0], fill=_fill_part(sid, s, env))
    line += _tiers_part(sid, env)
    if not private:
        line += _charter_reminder(s, cwd)
        line += _state_reminder(env, time.time(), sid=sid)
    _first_meter(path.parent, payload.get("transcript_path"), env)   # ss1 R1, after the line
    return _follow_said({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                                "additionalContext": line}}, env)


_PLAIN = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")


def _unknown_line(e) -> str:
    """Row ss3 R3: the session's one line on a profile name the tool does not know. The name
    prints when the caller gave it and it is a plain word; a name read from a layer file is
    its text, withheld (ss2), as is one that is no plain word."""
    name = e.name if isinstance(e.name, str) and _PLAIN.match(e.name) else None
    said = f"'{name}'" if name else "(withheld)"
    return (f"agentik-session: unknown profile {said}; nothing of a profile applies to this "
            f"session. Known: {e.known}; start with CLAUDE_SESSION_PROFILE=<one> agentik "
            "session run")


def _first_meter(sdir: Path, tp, env) -> None:
    """Packet ss1-zero R1: the session's first meter.json by PostToolUse's own parse and
    save, so the band, `status` and doctor read 0% before the first tool call. A transcript
    absent or unreadable is zero turns (`os.devnull` parsed, the payload's path kept), written
    only where no meter stands; a meter on disk is replaced only by a parse that succeeded.
    Any failure is swallowed (R2): SessionStart says what it says today."""
    try:
        cfg, _ = sessionconfig.effective(env=env)
        limits, policy = meter.limits_for(sdir, env), _policy(cfg, env)
        st = meter.load_state(sdir)
        try:                                            # review 1 F2: a FIFO never blocks
            regular = bool(tp) and stat.S_ISREG(os.stat(tp).st_mode)
        except (OSError, ValueError):
            regular = False
        m = meter.parse(tp, st, limits, policy, sdir.name) if regular else None
        if m is None:
            if meter.load(sdir) is not None:
                return
            st = {}
            m = meter.parse(os.devnull, st, limits, policy, sdir.name)
            m = replace(m, transcript={**m.transcript, "path": str(tp) if tp else None,
                                       "inode": None})
        meter.save(sdir, m, st)
    except Exception:                                   # noqa: BLE001
        pass


START_METER = ("the meter shows this session's percent on its schedule and prints CHECKPOINT "
               "when it is time to bring the charter current and hand off")
# Packet st1-starter R5: a session under the waiver (`discipline`) is told the meter with no
# word of the sitting discipline.
START_METER_PLAIN = ("the meter shows this session's percent on its schedule and prints "
                     "CHECKPOINT when it is time to commit and stop")


def discipline(session) -> bool:
    """The fix of st1's review 1, C1, the one waiver: False where the resolved `session`
    section's `charter.discipline` is false (the shipped `starter` alone sets it): plain
    start, budget, checkpoint and last lines, and an automatic compaction passes. True
    otherwise, a section that names none or none read included; `charter.required` alone
    changes no line."""
    c = session.get("charter") if isinstance(session, dict) else None
    return not (isinstance(c, dict) and c.get("discipline") is False)


def _session_section(session_id, env=None) -> dict:
    """The session's resolved `session` section; {} when none is read."""
    sdir = _session_dir(session_id, os.environ if env is None else env)
    s = _load_json(sdir / "resolved.json").get("session") if sdir else None
    return s if isinstance(s, dict) else {}


# C2: under the waiver every line about the budget says the percent and what to do.
PLAIN_TODO = {WINDDOWN: "finish the work in hand and commit it; start nothing large",
              RESERVE: "finish or park what is in flight and commit it",
              EXHAUSTED: "commit what is done, then stop"}


def _plain_budget(zone: str, pct) -> str:
    todo = PLAIN_TODO.get(zone, "carry on, and commit each piece of work as it is done")
    used = "" if pct is None else f"{max(0, int(math.floor(pct)))}% used, "
    return f"Session budget: {used}'{zone}' zone; {todo}."


def _charter_reminder(session: dict, cwd) -> str:
    """When `charter.required` and no `<dir>/<today>-*.md` exists under cwd."""
    c = session.get("charter")
    if not isinstance(c, dict) or c.get("required") is not True:
        return ""
    d = _charter({"session": session})
    a = records.answer(cwd)                         # packet rr5a R4, R5
    s = records.state(a)
    if s == "unset":
        return ""
    if s == "broken":
        return "; records: " + records.line(a)
    if s == "out" and not d.startswith("?"):
        f = records.folder(a, d)
        if any(Path(f).glob(f"{charter.today()}-*.md")):
            return ""
        return (f"; charter: none open today under "
                f"{f if _SAFE_PATH.match(f) else 'the records folder'}, run "
                f'agentik-session charter open "<goal>"')
    if not d.startswith("?") and any((Path(cwd) / d).glob(f"{charter.today()}-*.md")):
        return ""
    return (f"; charter: none open today under {d}, run "
            f'agentik-session charter open "<goal>"')


def _state_reminder(env, now, sid=None) -> str:
    """S39 ruling 3 and Amendment 1: under a launcher's chain, in a main-thread sitting
    (state.main_sitting), the state the launcher handed to this session is named, to be
    read first, and a copy that does not match its record is said; "" otherwise, and on
    any error. `now` is kept for the interface: no clock rule since Amendment 1."""
    name = str(env.get(CHAIN_VAR) or "")
    if not CHAIN_RE.match(name):
        return ""
    try:
        from . import chain, state
        if not state.main_sitting(env):
            return ""
        home = chain.home(resolver.state_dir(env), name)
        how, d = state.handed(home, sid or env.get("CLAUDE_CODE_SESSION_ID"))
        if how == "mismatch":
            return f"; state: {home / state.FILE} does not match its record"
        if how != "ok":
            return ""
        at = time.strftime("%H:%M", time.localtime(d["written"]))
    except Exception:                                   # noqa: BLE001
        return ""
    return (f"; state: {home / state.FILE} ({d['bytes']} B from {d['from_session'][:8]}, "
            f"{at}): read it first, then the charter's Next act, nothing else before the "
            "first act")


def _charter(resolved: dict) -> str:
    """The charter folder a line names: a word, filtered to a path's characters; a value of
    another kind is named by its kind, never turned into text (ss4 review 1, R1-F1: a line
    mis-indented under `dir` makes `gate.ntfy_topic` its value)."""
    c = ((resolved.get("session") or {}).get("charter") or {})
    d = c.get("dir") if isinstance(c, dict) else None
    if d is not None and not isinstance(d, str):
        return f"? (session.charter.dir holds {resolver.kind(d)})"
    return re.sub(r"[^A-Za-z0-9_./-]", "", d or "history/sittings")[:80] or "?"


def _signal(m: meter.Meter) -> bool:
    """D13: silent under checkpoint_at; the first crossing, then every tenth
    tool; at or past 100% every tool. A share back under checkpoint_at, as a wider
    window gives, clears the latch, so the next crossing speaks at once. Updates
    m.signal; True to speak."""
    sig = m.signal
    pct = m.used_pct
    if pct >= 100.0:
        sig.update(crossed=True, tools_since=0)
        return True
    if pct < 100.0 * float(m.checkpoint_at) or m.window_guessed is True:    # sw1 W2: held
        sig.update(crossed=False, tools_since=0)
        return False
    if not sig.get("crossed"):
        sig.update(crossed=True, tools_since=0)
        return True
    sig["tools_since"] = int(sig.get("tools_since") or 0) + 1
    if sig["tools_since"] >= CHECKPOINT_EVERY:
        sig["tools_since"] = 0
        return True
    return False


# S33: under a launcher (CHAIN_VAR, by CHAIN_RE) the line names the charter this sitting's
# `charter open` recorded in CHARTER_REC, and the marker's verb.
CHARTER_REC = "charter.json"
NO_CHARTER = "<this sitting's charter>"
# Packet b1 R5: the owner tells an intentional wind-down from an early stop by this.
WIND_DOWN = "; tell the owner you are winding down at the meter's line, at {pct}%"
# Packet st1-starter R5: the checkpoint's tail under the waiver (`discipline`), on either road.
PLAIN_TAIL = "commit what is done, then stop"
RESPAWN_TAIL = ("bring the charter current with a Next act that opens RESPAWN:, commit, then run "
                "`agentik session checkpoint --respawn --charter {f}` in a foreground call of "
                "its own and end the turn; "                        # rc1 R4
                "the launcher restarts this sitting")
_SAFE_PATH = re.compile(r"^[A-Za-z0-9_./-]+\Z")    # a path the line may put on a command line


def _charter_file(cwd, sdir: Path, d: str) -> list[str]:
    """S33 rulings 2 and 4: the spellings of the charter this sitting's `charter open`
    recorded (`<sdir>/charter.json` {path}), absolute then relative to cwd, NO_CHARTER last.
    The record is named only when its path is absolute, passes _SAFE_PATH, is a file, and its
    directory is exactly `<cwd>/<d>` (resolved; R1: never a worktree's or a subdirectory's
    charter dir); no directory is listed. A failure reads as none. Never raises."""
    out = []
    try:
        rec = _load_json(sdir / CHARTER_REC).get("path")
        if (isinstance(rec, str) and isinstance(cwd, str) and os.path.isabs(rec)
                and os.path.isabs(cwd) and _SAFE_PATH.match(rec) and os.path.isfile(rec)
                and os.path.realpath(os.path.dirname(rec))
                == os.path.realpath(os.path.join(cwd, d))):
            rel = os.path.relpath(os.path.realpath(rec), os.path.realpath(cwd))
            if rel != os.pardir and not rel.startswith(os.pardir + os.sep):
                out = [rec, rel]
    except Exception:                                   # noqa: BLE001
        out = []
    return [f for f in out if _SAFE_PATH.match(f)] + [NO_CHARTER]


def _charter_file_out(sdir: Path, folder: str) -> list[str]:
    """Packet rr5a R4, in `out`: the recorded charter by its absolute path alone, where it is a
    file directly in `folder` (`<records>/<dir>`) and passes _SAFE_PATH; NO_CHARTER last.
    No relative spelling. A failure reads as none. Never raises."""
    out = []
    try:
        rec = _load_json(sdir / CHARTER_REC).get("path")
        if (isinstance(rec, str) and os.path.isabs(rec) and _SAFE_PATH.match(rec)
                and os.path.isfile(rec)
                and os.path.realpath(os.path.dirname(rec)) == os.path.realpath(folder)):
            out = [rec]
    except Exception:                                   # noqa: BLE001
        out = []
    return out + [NO_CHARTER]


def _checkpoint_out(m: meter.Meter, charter: str | None,
                    files: list[str] | None = None, room: str | None = None, *,
                    private: bool = False) -> dict:
    """The pin's line off a launcher (`files` None); under one (S33), a line per spelling
    of the charter file in `files`, the first that fits MAX_OUT. `charter` None (a profile
    under the waiver, packet st1 R5 and C2): PLAIN_TAIL alone, on either road, with no
    wind-down tail. `room` (packet rc3 R2, under a launcher only): the first spelling whose
    line leaves room for `room` after it, as `_after` puts it; where none does, as above."""
    c = m.ceilings
    head = (f"CHECKPOINT: {m.pct_context}% context ({m.context}/{c['context']}), "
            f"{m.pct_turns}% turns ({m.turns}/{c['turns']}); ")
    if private:
        line = head + rules.PRIVATE_STEPS + "."
        if m.used_pct >= 100.0:
            line += "\nEXIT: stop now."
        out = {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": line}}
        return out if len(json.dumps(out)) <= MAX_OUT else {}
    tails = ([PLAIN_TAIL] if charter is None else
             [f"charter {f}; " + RESPAWN_TAIL.format(f=f) for f in files] if files is not None
             else [f"charter {path}; bring the charter current, commit, then exit"
                   for path in (charter, "?")])
    outs = []
    for tail in tails:
        line = head + tail + ("" if charter is None else WIND_DOWN.format(pct=m.used_pct))
        if m.used_pct >= 100.0:
            line += "\n" + (PLAIN_EXIT if charter is None else EXIT_RULE)     # st1 D3
        outs.append({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                            "additionalContext": line}})
    if room and charter is not None and files is not None:
        for out in outs:
            if len(json.dumps(_after(out, room))) <= MAX_OUT:
                return out
    for out in outs:
        if len(json.dumps(out)) <= MAX_OUT:
            return out
    return {}


def _load_json(path: Path) -> dict:
    try:                    # a regular file alone, opened without a wait (lp2)
        with open(path, opener=lambda p, n: os.open(p, n | os.O_NONBLOCK)) as f:
            d = json.loads(f.read()) if stat.S_ISREG(os.fstat(f.fileno()).st_mode) else None
    except (OSError, ValueError, RecursionError):     # too deep to parse: no parse (n99)
        return {}
    return d if isinstance(d, dict) else {}


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


# The checkpoint's spellings _confirm accepts (agentik-r1 packet ruling 9): the tool, the
# front door, and the pre-rename alias, which r2 drops.
RESPAWN_CMDS = ("agentik-session checkpoint", "agentik session checkpoint",
                "claude-session checkpoint")

# Packet rc1 R1: a background call's PostToolUse fires before its verb writes the marker, so
# no hook confirms it and the launcher waits on it for good; such a call is refused.
BACKGROUND_CLOSE_DENY = (
    "agentik-session: a RESPAWN close is never run in the background: only the main thread's "
    "foreground call confirms the mark, so a background one leaves the chain waiting on a mark "
    "no hook confirms. Finish the check, commit and push first, then run `agentik session "
    "checkpoint --respawn --charter <file>` in a foreground call of its own as the sitting's "
    "last act.")
# Packet rc1 R2: said at each main-thread prompt while this session's chained marker stands
# unconfirmed; the charter's path only where _SAFE_PATH takes it.
UNCONFIRMED = ("RESPAWN unconfirmed: no foreground Bash call of the main thread confirmed this "
               "sitting's respawn mark, so the launcher will not restart the sitting. A closing "
               "sitting runs `agentik session checkpoint --respawn --charter {f}` again in a "
               "foreground call of its own, then ends the turn.")
UNSAFE_CHARTER = "<the charter>"
# Packet rc3 R1: the last of pl2 R7's three forms at PostToolUse, where neither line fits.
UNCONFIRMED_SHORT = "RESPAWN unconfirmed: run the close again in the foreground."


def _respawn_close(cmd) -> bool:
    """A respawn close: a RESPAWN_CMDS spelling and `--respawn` in a Bash command (the one
    test `_confirm` and the background refusal share)."""
    return isinstance(cmd, str) and any(c in cmd for c in RESPAWN_CMDS) and "--respawn" in cmd


def _background_close(payload: dict) -> bool:
    """rc1 R1: a Bash call run with `run_in_background` true whose command is a respawn close."""
    ti = payload.get("tool_input") or {}
    return (payload.get("tool_name") == "Bash" and isinstance(ti, dict)
            and ti.get("run_in_background") is True and _respawn_close(ti.get("command")))


def _unconfirmed_line(payload: dict, env) -> str | None:
    """rc1 R2: the main thread's line while `respawn.json` parses, names this session and a
    non-empty chain, and `respawn-main.json` is absent, does not parse or names other bytes;
    None otherwise, for a helper's payload, and on any fault reading either file. Never raises."""
    if env.get(PRIVATE_MARK):
        return None
    try:
        sid = payload.get("session_id")
        if payload.get("agent_id") or not isinstance(sid, str):
            return None
        sdir = _session_dir(sid, env, fallback=False)
        if sdir is None:
            return None
        raw = (sdir / MARKER).read_bytes()
        mark = json.loads(raw)
        if not isinstance(mark, dict) or mark.get("session") != sid:
            return None
        chain = mark.get("chain")
        if not isinstance(chain, str) or not chain:
            return None
        try:
            conf = json.loads((sdir / CONFIRMED).read_bytes())
        except FileNotFoundError:
            conf = None
        except (ValueError, RecursionError):        # a confirm that does not parse names none
            conf = None
        if (isinstance(conf, dict)
                and conf.get("marker_sha256") == hashlib.sha256(raw).hexdigest()):
            return None
        f = mark.get("charter")
        return UNCONFIRMED.format(
            f=f if isinstance(f, str) and _SAFE_PATH.match(f) else UNSAFE_CHARTER)
    except Exception:                                   # noqa: BLE001
        return None


def _confirm(payload: dict, sdir: Path) -> None:
    """respawn-r1 §3.2 step 5: a main-thread Bash call that ran `agentik-session checkpoint
    --respawn` (or `agentik session checkpoint`, or the pre-rename spelling: RESPAWN_CMDS)
    writes `respawn-main.json` {at, marker_sha256} when the marker was written at
    or after this call's own PreToolUse stamp; none without `activity.json`. The first
    confirm of a sitting writes `respawn-first.json` {session, at: the marker's `written`}
    before it, once (nw6b H2), and again where that file fails chain.first_mark_holds,
    the reader's own test (nw6c G2, K3): then at the earlier of that `written` and the last confirm's own
    `at` (respawn-main.json, read before this confirm writes it), so a second mark keeps
    the first mark's moment when the first confirm is the last; a failed first-mark read or
    write never stops the confirm (nw6c K1). Never raises."""
    try:
        cmd = (payload.get("tool_input") or {}).get("command")
        if payload.get("tool_name") != "Bash" or not _respawn_close(cmd):
            return
        at = _load_json(sdir / ACTIVITY).get("at")
        raw = (sdir / MARKER).read_bytes()
        written = json.loads(raw).get("written")
        if not (_num(at) and _num(written)) or written < at:
            return
        # nw6b H2: the ceiling's moment, never moved; nw6c G2 and K3: a file that fails
        # the reader's own test (chain.first_mark_holds) is no moment and is written again
        # at this mark. Its read and write have their own guard (nw6c K1): whatever befalls
        # them, the confirm below is written as on main.
        try:
            from . import chain                         # here: chain imports this module
            first = sdir / FIRST_MARK
            if not chain.first_mark_holds(_load_json(first), sdir.name):
                moment = written
                if first.exists():                      # spoilt: the last confirm's moment
                    last = _load_json(sdir / CONFIRMED).get("at")
                    if _num(last) and 0 < last < written:
                        moment = last
                store.write_private(first, json.dumps({"session": sdir.name, "at": moment}))
        except Exception:                               # noqa: BLE001 - the confirm still
            pass
        store.write_private(sdir / CONFIRMED, json.dumps(
            {"at": time.time(), "marker_sha256": hashlib.sha256(raw).hexdigest()}))
    except Exception:                                   # noqa: BLE001
        pass


# Packet rc2 R2 to R4: the main thread's background Bash jobs. A record is written at the
# call's PostToolUse, removed by the prompt that carries the job's notice, and a foreground
# RESPAWN close is refused once while a record stands that no close was yet refused for: the
# launcher's restart ends a job still running, and only the sitting knows whether it ended.
NOTICE_OPEN = "<task-notification>"
NOTICE_CLOSE = "</task-notification>"


def _blocks(text: str, open_: str, close: str, bare: bool = False) -> list:
    """Each span from an `open_` to the first `close` after it, as a lazy regex finds them,
    in time linear in `text` (packet pl2 R7: a prompt of unclosed openings cost seconds).
    With no `close` after an opening none follows either, so the scan stops. `bare`: a span
    holding a `<` is none, the search going on from that `<` (`[^<]*` in a regex)."""
    out, i = [], 0
    while (i := text.find(open_, i)) >= 0:
        start = i + len(open_)
        if bare:
            j = text.find("<", start)
            if j < 0:
                break
            if text.startswith(close, j):
                out.append(text[start:j])
                i = j + len(close)
            else:
                i = j
            continue
        j = text.find(close, start)
        if j < 0:
            break
        out.append(text[start:j])
        i = j + len(close)
    return out


def _tag_values(block: str, tag: str) -> list:
    """`<tag> value </tag>` values in a block, stripped, with no `<` inside (rc2's regex)."""
    return [v.strip() for v in _blocks(block, f"<{tag}>", f"</{tag}>", bare=True)]
JOBS_NAMED = 5                      # the start times the refusal names, then `and N more`


def _job_open(payload: dict, sdir: Path) -> None:
    """rc2 R2: a main-thread Bash call whose `tool_response` is an object with a non-empty
    string `backgroundTaskId`, or whose `tool_input.run_in_background` is true, writes
    `jobs/<tool_use_id>` {at, task}, for an id `calls/` accepts. Never raises."""
    try:
        tid = payload.get("tool_use_id")
        if (payload.get("agent_id") or payload.get("tool_name") != "Bash"
                or not isinstance(tid, str) or not _SID.match(tid)):
            return
        resp, ti = payload.get("tool_response"), payload.get("tool_input")
        task = resp.get("backgroundTaskId") if isinstance(resp, dict) else None
        task = task if isinstance(task, str) and task else None
        if task is None and not (isinstance(ti, dict) and ti.get("run_in_background") is True):
            return
        rec = {"at": time.time(), "task": task}
        if isinstance(ti, dict) and gate_wait_call(ti.get("command")):
            rec["watcher"] = True                       # nw2 R6: never asked about at a close
        store.write_private(sdir / JOBS / tid, json.dumps(rec))
    except Exception:                                   # noqa: BLE001
        pass


# s2-stop-hook-names-respawn R16: a main-thread Monitor is a wait until it ends. Its record is a
# watcher's, so the Stop past the line alone reads it. It ends at its last notice (the one with
# a `<status>`; an event's has none), at the main thread's TaskStop, or at its timeout.
MONITOR_S, MONITOR_MAX_S = 300.0, 3600.0    # the host's default, and the longest a record holds


def _monitor_open(payload: dict, sdir: Path) -> None:
    """R16: a main-thread Monitor call writes `jobs/<tool_use_id>` {at, task, watcher, until}:
    `until` is the timeout the response declares, else the input's, else MONITOR_S, and at most
    MONITOR_MAX_S (a persistent one's too), so no record outlasts it. Never raises."""
    try:
        tid = payload.get("tool_use_id")
        if (payload.get("agent_id") or payload.get("tool_name") != "Monitor"
                or not isinstance(tid, str) or not _SID.match(tid)):
            return
        resp, ti = (v if isinstance(v, dict) else {}
                    for v in (payload.get("tool_response"), payload.get("tool_input")))
        task = next((v for v in (resp.get("taskId"), resp.get("backgroundTaskId"))
                     if isinstance(v, str) and v), None)
        ms = next((v for v in (resp.get("timeoutMs"), ti.get("timeout_ms"))
                   if _num(v) and v > 0), None)
        secs = (MONITOR_MAX_S if resp.get("persistent") is True or ti.get("persistent") is True
                else MONITOR_S if ms is None else min(ms / 1000, MONITOR_MAX_S))
        now = time.time()
        store.write_private(sdir / JOBS / tid, json.dumps(
            {"at": now, "task": task, "watcher": True, "until": now + secs}))
    except Exception:                                   # noqa: BLE001
        pass


def _monitor_stopped(payload: dict, sdir: Path) -> None:
    """R16: the main thread's TaskStop removes the Monitor record of the task it names, since
    the host may send no notice for it. A Bash job's record is left as before. Never raises."""
    try:
        if payload.get("agent_id") or payload.get("tool_name") != "TaskStop":
            return
        ti = payload.get("tool_input")
        ti = ti if isinstance(ti, dict) else {}
        named = [v for v in (ti.get("task_id"), ti.get("shell_id")) if isinstance(v, str) and v]
        for p, rec in _jobs_open(sdir):
            if "until" in rec and rec.get("task") in named:
                p.unlink(missing_ok=True)
    except Exception:                                   # noqa: BLE001
        pass


def _waits_open(sdir: Path) -> bool:
    """R16: a `jobs/` record stands that is no Monitor's past its `until`."""
    now = time.time()
    return any(not _num(rec.get("until")) or rec["until"] > now for _, rec in _jobs_open(sdir))


_WAIT_WORDS = (("agentik-session", "gate", "wait"), ("claude-session", "gate", "wait"),
               ("agentik", "session", "gate", "wait"))


def gate_wait_call(cmd) -> bool:
    """nw2 R6: a command that is one `gate wait`, the watcher: the launcher's name (a path
    to it too) then `gate wait`, after any `NAME=value` words, with no shell operator, no
    redirection and no substitution. Any other command is a job the close asks about."""
    if not isinstance(cmd, str) or any(c in cmd for c in ";&|<>`$()\n\\"):
        return False
    try:
        words = shlex.split(cmd)
    except ValueError:
        return False
    while words and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]):
        words = words[1:]
    if not words:
        return False
    words[0] = os.path.basename(words[0])
    return any(tuple(words[:len(w)]) == w for w in _WAIT_WORDS)


WAKE = "wake.json"      # s2-stop-hook-names-respawn R10: the main thread's scheduled wake {until}


def _wake_open(payload: dict, sdir: Path) -> None:
    """R10: a main-thread ScheduleWakeup call with a finite, positive `delaySeconds` writes
    `wake.json` {until}: its time, by this clock. Never raises."""
    try:
        ti = payload.get("tool_input")
        delay = ti.get("delaySeconds") if isinstance(ti, dict) else None
        if (payload.get("agent_id") or payload.get("tool_name") != "ScheduleWakeup"
                or not _num(delay) or not 0 < float(delay) < 1e9):
            return
        store.write_private(sdir / WAKE, json.dumps({"until": time.time() + float(delay)}))
    except Exception:                                   # noqa: BLE001
        pass


def _wake_pending(sdir: Path) -> bool:
    """R10: a scheduled wake whose time has not come (`wake.json` {until} in the future)."""
    until = _load_json(sdir / WAKE).get("until")
    return bool(_num(until) and float(until) > time.time())


def _jobs_open(sdir: Path) -> list:
    """The records under `jobs/`, [(path, the object or {} when it does not parse)], by name;
    a temp file (a leading dot) is none. [] when the folder is absent."""
    try:
        paths = sorted(p for p in (sdir / JOBS).iterdir() if not p.name.startswith("."))
    except FileNotFoundError:
        return []
    return [(p, _load_json(p)) for p in paths]


def _jobs_notice(payload: dict, env) -> None:
    """rc2 R3: each `<task-notification>` block of a main-thread prompt removes the record its
    `<tool-use-id>` names, or whose `task` its `<task-id>` names, whatever its status; a
    Monitor's only where the block has a `<status>` before any `<event>` (R16: an event's
    notice leaves it running). A prompt with no block costs one substring test, one with
    blocks a scan linear in its length (pl2 R7); a fault leaves the records."""
    try:
        prompt = payload.get("prompt")
        if not (isinstance(prompt, str) and NOTICE_OPEN in prompt) or payload.get("agent_id"):
            return
        sdir = _session_dir(payload.get("session_id"), env, fallback=False)
        if sdir is None:
            return
        named, ended = set(), set()                     # ended: by a block with a status
        for block in _blocks(prompt, NOTICE_OPEN, NOTICE_CLOSE):
            ids = {(tag, v) for tag in ("tool-use-id", "task-id")
                   for v in _tag_values(block, tag) if v}
            named |= ids
            if _tag_values(block.partition("<event>")[0], "status"):
                ended |= ids
        if not named:
            return
        for p, rec in _jobs_open(sdir):
            by = ended if "until" in rec else named
            if ("tool-use-id", p.name) in by or (isinstance(rec.get("task"), str)
                                                 and ("task-id", rec["task"]) in by):
                p.unlink(missing_ok=True)
    except Exception:                                   # noqa: BLE001
        pass


def _hhmm(at) -> str:
    try:
        return time.strftime("%H:%M", time.localtime(at)) if _num(at) else "?"
    except (OverflowError, OSError, ValueError):
        return "?"


def _jobs_out_line(payload: dict, env) -> str | None:
    """rc2 R4: for the main thread's foreground respawn close (rc1's predicate; a background
    one met rc1's refusal first), while a record under `jobs/` has no `asked`: the line, and
    each such record gains `asked`. None for every other call and when every record was asked.
    A fault raises on to `_gated`, which denies the call, named (Q5); on another tool, None."""
    try:
        ti = payload.get("tool_input")
        if (payload.get("agent_id") or payload.get("tool_name") != "Bash"
                or not isinstance(ti, dict) or ti.get("run_in_background") is True
                or not _respawn_close(ti.get("command"))):
            return None
        sdir = _session_dir(payload.get("session_id"), env, fallback=False)
        if sdir is None:
            return None
        recs = [(p, rec) for p, rec in _jobs_open(sdir) if rec.get("watcher") is not True]
        if not any("asked" not in rec for _, rec in recs):
            return None
        # A task ID helps the caller check the job. It is neither a PID nor proof
        # of completion. Never shorten or clean one into a different task ID.
        def started(rec):
            at = rec.get("at")
            return (0, at) if _num(at) and at == at else (1, 0)

        names = []
        for rec in sorted((r for _, r in recs), key=started)[:JOBS_NAMED]:
            label = _hhmm(rec.get("at"))
            task = rec.get("task")
            if isinstance(task, str) and len(task) <= 40 and _SID.fullmatch(task):
                label += f" task {task}"
            names.append(label)
        n = len(recs)
        times = ", ".join(names)
        if n > JOBS_NAMED:
            times += f" and {n - JOBS_NAMED} more"
        line = (f"agentik-session: {n} background {'job' if n == 1 else 'jobs'} of this "
                f"sitting {'is' if n == 1 else 'are'} not known to have ended (started "
                f"{times}). A restart ends any still running. Check each start time and "
                "task ID against the host's completion notices. A job whose notice has "
                "already come has ended. If all have ended or may be stopped, run the "
                "close again now. Otherwise wait for the outstanding notices.")
        now = time.time()
        for p, rec in recs:
            if "asked" not in rec:
                store.write_private(p, json.dumps({**rec, "asked": now}))
        return line
    except Exception:                                   # noqa: BLE001
        if _fails_closed(payload.get("tool_name")):     # Q5: a FAILS_CLOSED call, to _gated
            raise
        return None


def post_tool_use(payload: dict, env=None) -> dict:
    """The edit gate's outcome (gc1 R2, before a helper's early return), the handler below and
    the outcome said after it (R3), then the gate's inbox lines, the whole under MAX_OUT
    (S38)."""
    env = os.environ if env is None else env
    _write_heartbeat(payload, env, "PostToolUse")
    waiting = instructionguard.post(payload, env)     # held on disk first (brief 3 H1)
    out = _post_tool_use(payload, env)
    if payload.get("_agentik_host") == "codex":
        # Codex discards post-tool context. Leave notices for UserPromptSubmit.
        return out
    out = _with_changed(payload, env, out, waiting)
    return _with_gate(out, "PostToolUse", _gate_lines(payload, env, "PostToolUse", out, False,
                                                      line=_line_take(payload, env, out=out)))


def _with_changed(payload: dict, env, out: dict, waiting: list,
                  event: str = "PostToolUse") -> dict:
    """gc1 R3, brief 2 F2: the gated files' changes that wait, said once after the handler's
    own words (the checkpoint and respawn lines keep their place), to the model and in
    `systemMessage`, where the whole fits MAX_OUT; then their waiting files removed (H2).
    Where it does not fit they wait for the main thread's next PostToolUse or
    UserPromptSubmit."""
    if not waiting or payload.get("agent_id"):
        return out
    try:
        model, owner = instructionguard.said(waiting, env, event)
        new = json.loads(json.dumps(out)) if out else {}
        hso = new.setdefault("hookSpecificOutput", {})
        ctx = hso.get("additionalContext") or ""
        hso["hookEventName"] = event
        hso["additionalContext"] = f"{ctx}\n\n{model}" if ctx else model
        new["systemMessage"] = (new["systemMessage"] + "\n" if new.get("systemMessage")
                                else "") + owner
        if len(json.dumps(new)) <= MAX_OUT:
            instructionguard.taken(payload, env, waiting)     # never raises
            return new
    except Exception:                                   # noqa: BLE001 - held: said later
        pass
    return out


def _post_tool_use(payload: dict, env) -> dict:
    """The meter (§2.2): fold the transcript's new bytes into meter.json, and
    speak by D13. A subagent's run (agent_id) writes only `helper-activity.json`, never
    the meter, and says nothing. A main-thread call confirms a respawn marker first (§3.2)."""
    if payload.get("agent_id"):
        _tool_stamp(payload, env, "PostToolUse")          # the stamp, then the close (B-F1)
        _close_call(payload, env)
        _helper_job(payload, env)                         # hw4 P2: never raises
        return {}
    sdir = _session_dir(payload.get("session_id"), env, fallback=False)
    if sdir is not None:
        if not env.get(PRIVATE_MARK):
            _confirm(payload, sdir)
        _job_open(payload, sdir)                         # rc2 R2: never raises
        _wake_open(payload, sdir)                        # s2-stop-hook R10: never raises
        _monitor_open(payload, sdir)                     # s2-stop-hook R16: never raises
        _monitor_stopped(payload, sdir)                  # s2-stop-hook R16: never raises
        _park_stopped(payload, sdir)                     # hw4 P4: never raises
    line = _ran_unconfirmed(payload, env, sdir)          # rc3 R2: read first, it only reads
    return _with_respawn(_post_meter(payload, env, sdir,
                                     room=UNCONFIRMED_SHORT if line else None, then=line), line)


def _ran_unconfirmed(payload: dict, env, sdir: Path | None) -> str | None:
    """pl2 R7: rc1's `RESPAWN unconfirmed:` line for the main thread's Bash call that left this
    session's chained marker behind, written at or after the call's own PreToolUse stamp,
    with no confirm of its bytes once `_confirm` has run: a close run from a script, whose
    command names no `checkpoint --respawn`, in a foreground call no prompt follows. None
    otherwise and on any fault. Never raises."""
    try:
        if sdir is None or payload.get("agent_id") or payload.get("tool_name") != "Bash":
            return None
        line = _unconfirmed_line(payload, env)
        if line is None:
            return None
        at = _load_json(sdir / ACTIVITY).get("at")
        written = _load_json(sdir / MARKER).get("written")    # the stamp, as _confirm reads it
        return line if _num(at) and _num(written) and written >= at else None
    except Exception:                                   # noqa: BLE001
        return None


def _after(out: dict, line: str) -> dict:
    """The handler's context, then `line` (pl2 R7's pair, as `_with_respawn` says it)."""
    ctx = ((out or {}).get("hookSpecificOutput") or {}).get("additionalContext") or ""
    return {"hookSpecificOutput": {**((out or {}).get("hookSpecificOutput") or {}),
                                   "hookEventName": "PostToolUse",
                                   "additionalContext": f"{ctx}\n\n{line}" if ctx else line}}


def _with_respawn(out: dict, line: str | None) -> dict:
    """The handler's context, then the respawn line (pl2 R7) in the first of three forms
    whose pair fits MAX_OUT (packet rc3 R1): the line as given, the line with UNSAFE_CHARTER
    for the path, UNCONFIRMED_SHORT; where none fits, the handler's output."""
    if not line:
        return out
    for form in (line, UNCONFIRMED.format(f=UNSAFE_CHARTER), UNCONFIRMED_SHORT):
        new = _after(out, form)
        if len(json.dumps(new)) <= MAX_OUT:
            return new
    return out


def _post_meter(payload: dict, env, sdir: Path | None, room: str | None = None,
                then: str | None = None) -> dict:
    """The main thread's meter at PostToolUse (§2.2), and the CHECKPOINT line by D13; under a
    launcher its line leaves `room` where a spelling of the charter can (packet rc3 R2), and
    `then`, the respawn line the caller adds after it, keeps its full form (pf1 review 1 F4)."""
    tp = payload.get("transcript_path")
    if sdir is None or not tp:
        return {}
    cfg, _ = sessionconfig.effective(env=env)
    resolved = _load_json(sdir / "resolved.json")
    st = meter.load_state(sdir)
    m = meter.parse(tp, st, meter.limits_for(sdir, env), _policy(cfg, env), sdir.name)
    if m is None:
        return {}
    posture = (resolved.get("session") or {}).get("posture")
    off = "off" in (cfg.posture, posture)
    speak = False if off else _signal(m)
    if not speak:
        meter.save(sdir, m, st)
        if off or (m.used_pct >= 100.0 * float(m.checkpoint_at)    # r1 F1: D13's, as _signal
                   and m.window_guessed is not True):              # sw1 W2: held, it speaks
            return {}
        now = _now()
        if not _meter_due(sdir, _meter_minutes(sdir), now, prompt=False):
            return {}
        _meter_stamp(sdir, now, True)
        return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext":
                                       _meter_words(m.as_dict(), _burst_named(resolved, env))}}
    out = _speaking(payload, env, sdir, m, resolved, room, then)
    n = _gate_open_count(env) if out and CHAIN_RE.match(str(env.get(CHAIN_VAR) or "")) else 0
    if n != 0 and len(json.dumps(_after(out, gate.gate_words(n)))) <= MAX_OUT:
        out = _after(out, gate.gate_words(n))           # nw2 R6: the jobs cross, unwaited
    meter.save(sdir, m, st)                 # rr5a F1: the band is spent once its line is made
    return out


def _speaking(payload: dict, env, sdir: Path, m, resolved: dict, room: str | None,
              then: str | None = None) -> dict:
    """The CHECKPOINT or EXIT line of a PostToolUse that speaks, then the resolved file's
    `profile_warning` (pf1 F3) where the whole, and after it `then` (the respawn line in its
    full form, review 1 F4), else `room`, still fits MAX_OUT; else the line alone, as at the pin."""
    out = _checkpoint_line(payload, env, sdir, m, resolved, room)
    w = resolved.get("profile_warning")
    if not (out and isinstance(w, str) and w):
        return out
    new, tail = _after(out, w), then or room
    return new if len(json.dumps(_after(new, tail) if tail else new)) <= MAX_OUT else out


def _checkpoint_line(payload: dict, env, sdir: Path, m, resolved: dict,
                     room: str | None) -> dict:
    """The CHECKPOINT line of a PostToolUse that speaks (D13); rr5a R4, R5 and review 1's F1:
    a records read that got no answer costs the charter's path alone."""
    if env.get(PRIVATE_MARK):
        return _checkpoint_out(m, None, private=True)
    if not discipline(resolved.get("session")):                # st1 R5, C1
        return _checkpoint_out(m, None)
    chained = CHAIN_RE.match(str(env.get(CHAIN_VAR) or ""))       # F4: cli.py's check
    d = _charter(resolved)
    a = records.answer(payload.get("cwd"))            # rr5a R2: only where the line speaks
    s = records.state(a)
    if records.failed(a):                             # F1: the pin's line with no path
        return _checkpoint_out(m, NO_CHARTER, [NO_CHARTER] if chained else None, room=room)
    if s in ("unset", "broken"):                      # rr5a R5: the waiver's form
        return _checkpoint_out(m, None)
    if s == "out" and not d.startswith("?"):          # rr5a R4: the absolute path
        f = records.folder(a, d)
        return _checkpoint_out(m, f if _SAFE_PATH.match(f) else NO_CHARTER,
                               _charter_file_out(sdir, f) if chained else None, room=room)
    return _checkpoint_out(m, d, _charter_file(payload.get("cwd"), sdir, d) if chained else None,
                           room=room)


def post_tool_use_failure(payload: dict, env=None) -> dict:
    """A failed tool call (S20 ruling 2): a helper's closes its open call and stamps
    `helper-activity.json`; the main thread's writes nothing. It says nothing."""
    env = os.environ if env is None else env
    instructionguard.post(payload, env, take=False)   # gc1 R2, held (F1); the shim drops output
    if payload.get("agent_id"):
        _tool_stamp(payload, env, "PostToolUseFailure")   # the stamp, then the close
        _close_call(payload, env)
    return {}


def post_tool_batch(payload: dict, env=None) -> dict:
    """A helper's batch has resolved (the stale call, 2026-10-11): Claude Code fires
    PostToolBatch once every call of a batch has its result, so each call it lists has
    ended, a call another PreToolUse hook blocked included, which gets no Post and no
    Failure. A helper's stamps `helper-activity.json`, then closes each listed call; a call
    still running is in no resolved batch and stays open. The main thread's writes
    nothing. It says nothing."""
    env = os.environ if env is None else env
    calls = payload.get("tool_calls")
    if not payload.get("agent_id") or not isinstance(calls, list):
        return {}
    _tool_stamp(payload, env, "PostToolBatch")          # the stamp, then the close (B-F1)
    for call in calls:
        if isinstance(call, dict):
            _close_call({**payload, "tool_use_id": call.get("tool_use_id")}, env)
    return {}


@harness.one_walk
def session_end(payload: dict, env=None) -> dict:
    """Drop the overlay (adjustments are session-scoped unless promoted), then
    append the session's line to the ledger."""
    env = os.environ if env is None else env
    _standing(payload, env, "forget")                   # packet lr3-standing A1
    _process(payload, env, end=True)                    # packet rj1-start-saved A3
    try:
        sessionconfig.clear_overlay()
        sessionconfig.prune_overlays()
    except Exception:
        pass
    try:
        _ledger_line(payload, env)
    except Exception as e:                              # noqa: BLE001
        print(f"agentik-session: SessionEnd wrote no ledger line: {e}", file=sys.stderr)
    return {}


def _ledger_line(payload: dict, env) -> None:
    if payload.get("agent_id"):
        return
    sdir = _session_dir(payload.get("session_id"), env, fallback=False)
    tp = payload.get("transcript_path")
    if sdir is None or not tp:
        return
    state = resolver.state_dir(env)
    m = meter.parse(tp, meter.load_state(sdir), meter.limits_for(sdir, env),
                    session_id=sdir.name)
    if m is None:
        return
    resolved = _load_json(sdir / "resolved.json")
    profile = ((resolved.get("provider") or {}).get("profile")
               or (resolved.get("session") or {}).get("profile"))
    limits, limits_at = _measured(lambda: harness.stated_limits(sdir)) or (None, None)
    effort, effort_from = (_measured(lambda: harness.session_effort(payload.get("cwd"), env,
                                                                    m.model))
                           or (None, None))                      # packet b1 R7
    ledger.append(state, ledger.entry_for(
        m.as_dict(), project=Path(tp).parent.name, profile=profile,
        cwd=payload.get("cwd"), exit_reason=payload.get("reason"),
        claude_md_bytes=_measured(lambda: harness.claude_md_bytes(payload.get("cwd"), env)),
        rate_limits=limits, rate_limits_at=limits_at, effort=effort, effort_from=effort_from))


def _measured(read) -> object:
    """A measure on the ledger's row, null on any failure: it never loses the row (S49)."""
    try:
        return read()
    except Exception:                                   # noqa: BLE001
        return None


def stop(payload: dict, env=None) -> dict:
    """The main thread's turn end (respawn-r1 §3.3): `turn-ended.json` {at}; then (packet
    nw4b R3, R4) each helper's stamp under `backs/` is read, and with at least one the
    coordinator's occupancy is read once, one `back` line a stamp is appended to the admission
    ledger and each stamp read is removed. A helper's payload (agent_id) writes nothing and
    reads no stamp. Packet bs4a L5: then it holds the turn once a burst to say ALL IN
    (`_burst_stop`, given the turn's start: the `turn-ended.json` before this one's), the one
    answer dispatch prints; else `{}`. It never raises."""
    if not payload.get("agent_id"):
        env = os.environ if env is None else env
        start = _turn_start(payload, env)
        _stamp(payload, env, TURN_ENDED, {"at": time.time()})
        _backs(payload, env)
        return _burst_stop(payload, env, start) or _respawn_stop(payload, env)
    return {}


# ---- past the checkpoint line, the respawn line (row s2-stop-hook-names-respawn) -------------

RESPAWN_LINE = "agentik session checkpoint --respawn --charter {f}"
HANDOVER = "handover.json"  # R13: the single-shot latch {handover_requested: 1}, the session's own
RESPAWN_STOP = ("RESPAWN: past the checkpoint line ({pct}% used) with nothing out and no respawn "
                "mark: bring the charter current with a Next act that opens RESPAWN:, commit, "
                "then run `{line}` in a foreground call of its own and end the turn{wait}")
WAIT_CLAUSE = ("; where the sitting waits on the owner's reply or a command in the owner's "
               "terminal, run `agentik session checkpoint --waiting-owner` and end the turn")
RESPAWN_LATCHED = ("agentik-session: past the checkpoint line the handover was asked for at an "
                   "earlier Stop, so this one passes; the respawn line is `{line}`")
RESPAWN_UNSUPERVISED = ("agentik-session: past the checkpoint line ({pct}% used) with no "
                        "supervisor, this Stop passes; the respawn line is `{line}`")
RESPAWN_UNSAVED = ("agentik-session: the handover latch cannot be saved, so this Stop passes "
                   "(fail open); the respawn line is `{line}`")


def _latched(sdir: Path) -> bool:
    """R13: the latch is set (`handover.json` {handover_requested: 1}), read from state alone."""
    return _load_json(sdir / HANDOVER).get("handover_requested") == 1


def _latch_set(sdir: Path) -> bool:
    """R13: set the latch and read it back; False where it is not kept (R10). Never raises."""
    try:
        store.write_private(sdir / HANDOVER, json.dumps({"handover_requested": 1,
                                                          "at": time.time()}))
        return _latched(sdir)
    except Exception:                                   # noqa: BLE001
        return False


def _recorded_charter(sdir: Path) -> str | None:
    """The charter this sitting's `charter open` recorded (`charter.json` {path}): absolute,
    a file, a path _SAFE_PATH takes; else None. Never raises."""
    try:
        rec = _load_json(sdir / CHARTER_REC).get("path")
        if isinstance(rec, str) and os.path.isabs(rec) and _SAFE_PATH.match(rec) \
                and os.path.isfile(rec):
            return rec
    except Exception:                                   # noqa: BLE001
        pass
    return None


def _respawn_due(sid, env) -> tuple | None:
    """R7: (the session's folder, its meter, the respawn line) where the sitting keeps the
    discipline, its posture is not `off`, its meter is read (not on a guessed window) and the
    used share is at or past `burst.line` (the row's `checkpoint_at`); the line names the
    recorded charter, else NO_CHARTER. None otherwise and on any fault."""
    if env.get(PRIVATE_MARK):
        return None
    try:
        sdir = _session_dir(sid, env, fallback=False)
        if sdir is None:
            return None
        s = _load_json(sdir / "resolved.json").get("session") or {}
        if not isinstance(s, dict) or not discipline(s) or state(sid, env)[0].posture == "off":
            return None
        m = meter.load(sdir)
        if not isinstance(m, dict) or m.get("window_guessed") is True:
            return None
        line = _burst_frac(s)
        if not (_num(line) and 0 < float(line) <= 1 and _past_share(m, line)):
            return None
        return sdir, m, RESPAWN_LINE.format(f=_recorded_charter(sdir) or NO_CHARTER)
    except Exception:                                   # noqa: BLE001
        return None


def respawn_line(sid, env) -> str | None:
    """R3: the respawn line past the checkpoint line (`_respawn_due`), else None."""
    due = _respawn_due(sid, env)
    return due[2] if due else None


def _respawn_named(sid, env) -> str:
    """R4: the cadence reminder's clause past the checkpoint line, else ""."""
    line = respawn_line(sid, env) if isinstance(sid, str) else None
    if not line:
        return ""
    return f" Past the checkpoint line the close is the respawn form: `{line}`.\n{STATE_ADVICE}"


def _supervised(sid, env) -> bool:
    """R13, R14: a supervisor is active: launcher-respawn mode (the chain, CHAIN_VAR) or an
    unattended sitting a supervisor holds (`CLAUDE_SESSION_SERVICE` names this session's own
    id, `lines._marked`, rs1 R1), the chain variable set or not."""
    from . import lines
    return bool(CHAIN_RE.match(str(env.get(CHAIN_VAR) or ""))) or lines._marked(env, sid)


def _respawn_stop(payload: dict, env) -> dict:
    """R1, R8, R13: the main thread's Stop past the checkpoint line (`_respawn_due`) with a
    charter recorded, no `respawn.json` (whose presence clears the latch), none out by
    `room.burst_out`, no `jobs/` record out (`_waits_open`, R16) and no scheduled wake pending (R10). Below
    `checkpoint_at` (the row's `handover_at`) a `checkpoint --waiting-owner` mark passes it
    quietly and sets no latch. With no supervisor (`_supervised`) it never blocks and warns with
    the respawn line. With one, the latch set passes it with the warning; else it sets the
    latch and blocks once, and a latch that is not kept passes it with the warning (R10). A
    pass past the line spends the mark; below the line nothing is written (R11). {} on any
    fault."""
    from . import room
    try:
        sid = payload.get("session_id")
        if payload.get("agent_id") or not (isinstance(sid, str) and _SID.match(sid)):
            return {}
        due = _respawn_due(sid, env)
        if due is None:
            return {}                                   # R11: the mark waits for the line
        sdir, m, line = due
        marked = sessionconfig.load_overlay(sid, env).get(WAITING_OWNER) is True

        def passes(out=None):
            try:
                if marked:
                    sessionconfig.save_overlay({WAITING_OWNER: False}, sid, env)
            except Exception:                           # noqa: BLE001  (the pass stands)
                pass
            return out or {}

        if os.path.lexists(sdir / MARKER):
            try:
                (sdir / HANDOVER).unlink(missing_ok=True)   # R13: the respawn mark clears it
            except OSError:
                pass
            return passes()
        if (_recorded_charter(sdir) is None or room.burst_out(sid, env) != []
                or _waits_open(sdir) or _wake_pending(sdir)):
            return passes()
        high = _past_checkpoint(m)                      # R7: the row's handover_at
        if not high and marked:
            return passes()
        pct = int(min(max(float(m.get("pct_context")), float(m.get("pct_turns"))), 999.0))
        advice = "\n" + STATE_ADVICE
        if not _supervised(sid, env):
            return passes({"systemMessage": RESPAWN_UNSUPERVISED.format(pct=pct, line=line) + advice})
        if _latched(sdir):
            return passes({"systemMessage": RESPAWN_LATCHED.format(line=line) + advice})
        if not _latch_set(sdir):
            return passes({"systemMessage": RESPAWN_UNSAVED.format(line=line) + advice})
        return {"decision": "block", "reason": RESPAWN_STOP.format(
            pct=pct, line=line, wait="" if high else WAIT_CLAUSE) + advice}
    except Exception:                                   # noqa: BLE001
        return {}


# ---- a burst's last hand-back (packet bs4a-burst-line; hq design/35 item 11) -----------------

BURST = "burst.json"    # bs4a L4: `burst.json` {at}: the last ALL IN said, at a prompt or a Stop


def _jobs_clause(sdir: Path) -> str:
    """bs4a L3: `; <j> background job(s) not known to have ended (started <HH:MM>, ...)` for
    the `jobs/` records that are no watcher, in `_jobs_out_line`'s time form; "" with none."""
    recs = [rec for _, rec in _jobs_open(sdir) if rec.get("watcher") is not True]
    if not recs:
        return ""
    ats = sorted((rec.get("at") for rec in recs),
                 key=lambda a: (0, a) if _num(a) and a == a else (1, 0))
    n = len(ats)
    times = ", ".join(_hhmm(a) for a in ats[:JOBS_NAMED])
    if n > JOBS_NAMED:
        times += f" and {n - JOBS_NAMED} more"
    return f"; {n} background {'job' if n == 1 else 'jobs'} not known to have ended (started {times})"


def _turn_start(payload: dict, env) -> float | None:
    """bs4a fix 1 F5: the `at` of the session's `turn-ended.json` before this Stop stamps it,
    as `_stamp_at` reads it; else, and on any fault, None."""
    try:
        sdir = _session_dir(payload.get("session_id"), env, fallback=False)
        return _stamp_at(_state_json(sdir / TURN_ENDED).get("at")) if sdir is not None else None
    except Exception:                                   # noqa: BLE001
        return None


def _ended_ats(sdir: Path) -> dict:
    """bs4a fix 1 F2: {agent id: at} of the `ended/` records whose `at` `_stamp_at` reads as a
    finite number; a record with any other `at` is not counted. It may raise."""
    d = sdir / ENDED
    if not d.is_dir():
        return {}
    got = {}
    for n in sorted(os.listdir(d)):
        if n.startswith(".") or not n.endswith(".json"):
            continue
        at = _stamp_at(_state_json(d / n).get("at"))
        if at is not None:
            got[n[:-len(".json")]] = at
    return got


def _all_in(sdir: Path, ats=()) -> str:
    """bs4a L4: `burst.json` stamped, then the ALL IN line with L3's clause. Fix 1 F2: the stamp
    is now or the newest `ended/` `at` given, whichever is later, so no record there outruns
    it; it raises where the stamp is not written as meant."""
    at = max([time.time(), *ats])
    store.write_private(sdir / BURST, json.dumps({"at": at}))
    if _state_json(sdir / BURST).get("at") != at:
        raise OSError("burst.json not stamped")
    return "ALL IN: none out" + _jobs_clause(sdir)


BURST_LINE = 0.5       # bs4b C1, bl1 B1: `burst.line`'s shipped value, for a resolved.json without it
# bs4c R1: the seconds a job holds that CHECKPOINT: a notice inside a turn clears no record.
BURST_JOB_S = 5400
# bs5 W1: the burst's CHECKPOINT names its trigger, `burst.line` times 100 as %g prints it.
BURST_HEAD = "CHECKPOINT at a burst's end (ALL IN past burst.line {pct:g}% context): "


def _burst_checkpoint(payload: dict, env, sdir: Path) -> str:
    """bs4b C2: after ALL IN, under a launcher (CHAIN_VAR, by CHAIN_RE), in a session with the
    discipline kept and posture not `off`, (bs4c) no `jobs/` record, a watcher's aside, whose
    finite `at` is under BURST_JOB_S old, and the meter `_burst_meter` saves (sw1 W3: against
    the ceiling resolved.json holds) on a window not guessed (W2) with its `pct_context` at or
    past 100 times `burst.line` (BURST_LINE where resolved.json has none): two newlines, then the line
    `_speaking` gives at that meter, its `CHECKPOINT: ` head as BURST_HEAD (bs5 W1) where the
    whole still fits MAX_OUT, the head's extra bytes asked as `_speaking`'s room (build 2 F1:
    the first charter spelling that leaves it; N1: the warning goes first), else as given (W2). Else, and on any fault, "". Off a
    launcher it reads no meter and no key."""
    try:
        if not CHAIN_RE.match(str(env.get(CHAIN_VAR) or "")):
            return ""
        resolved = _load_json(sdir / "resolved.json")
        s = resolved.get("session") or {}
        if not discipline(s) or s.get("posture") == "off":
            return ""
        ats = [_stamp_at(r.get("at")) for _, r in _jobs_open(sdir) if r.get("watcher") is not True]
        if any(at is not None and time.time() - at < BURST_JOB_S for at in ats):
            return ""                                   # sw1: before the meter, which it saves
        line = _burst_frac(s)
        m = _burst_meter(payload, env, sdir)
        if m.window_guessed is True:                            # sw1 W2: held
            return ""
        if not (_num(m.pct_context) and _num(line) and m.pct_context >= 100.0 * float(line)):
            return ""
        head = BURST_HEAD.format(pct=100.0 * float(line))
        pad = "x" * (len(head) - len("CHECKPOINT: ") - 4)   # F1, N1: the head's bytes as room,
        hs = (_speaking(payload, env, sdir, m, resolved, pad) or {}).get("hookSpecificOutput") or {}
        said = hs.get("additionalContext")                  # less `_after`'s two newlines
        if not (isinstance(said, str) and said):
            return ""
        named = head + said[len("CHECKPOINT: "):]
        if said.startswith("CHECKPOINT: ") and len(
                json.dumps({"hookSpecificOutput": {**hs, "additionalContext": named}})) <= MAX_OUT:
            said = named                                # bs5 W1, within MAX_OUT (W2)
        return f"\n\n{said}"
    except Exception:                                   # noqa: BLE001
        return ""


def _burst_frac(s: dict):
    """`session.burst.line` as resolved.json holds it, BURST_LINE where it has none."""
    b = s.get("burst")
    return b.get("line") if isinstance(b, dict) and "line" in b else BURST_LINE


def _burst_named(resolved: dict, env):
    """sw1 W4: the burst's line `_meter_words` names, where its CHECKPOINT can fire: under a
    launcher, the discipline kept and posture not `off`; else None. Never raises."""
    try:
        s = (resolved or {}).get("session") or {}
        if (not CHAIN_RE.match(str(env.get(CHAIN_VAR) or "")) or not discipline(s)
                or s.get("posture") == "off"):
            return None
        line = _burst_frac(s)
        return float(line) if _num(line) and 0 < float(line) <= 1 else None
    except Exception:                                   # noqa: BLE001
        return None


def _burst_meter(payload: dict, env, sdir: Path) -> meter.Meter:
    """sw1 W3: the meter at a burst's end against the ceiling `limits_for` gives now, saved, so
    meter.json and resolved.json name one ceiling: the transcript (the payload's, else the one
    meter.json read) parsed again from where it stopped; with none to read, the stored meter
    rebased (`meter.rebase`)."""
    d = meter.load(sdir) or {}
    lim = meter.limits_for(sdir, env)
    cfg, _ = sessionconfig.effective(env=env)
    st = meter.load_state(sdir)
    tp = payload.get("transcript_path") or (d.get("transcript") or {}).get("path")
    m = meter.parse(tp, st, lim, _policy(cfg, env), sdir.name) if isinstance(tp, str) and tp else None
    if m is None:
        names = {f.name for f in dataclasses.fields(meter.Meter)}
        m = meter.rebase(meter.Meter(**{k: v for k, v in d.items() if k in names}), lim,
                         _policy(cfg, env))
    meter.save(sdir, m, st)
    return m


def _burst_line(payload: dict, env) -> str | None:
    """bs4a L2: on a main-thread prompt holding a notice block, in a session `room` reads (the
    discipline kept, a meter there): `burst: <n> out (<label>, ...); not the last`, at most
    JOBS_NAMED labels then `and <k> more`, or ALL IN (`_all_in`); L3's clause on either. The
    caller asks it only off the waiver and posture `off`. None on any fault."""
    from . import room              # as the launch line's, a local import
    try:
        prompt = payload.get("prompt")
        if not (isinstance(prompt, str) and NOTICE_OPEN in prompt) or payload.get("agent_id"):
            return None
        sid = payload.get("session_id")
        out = room.burst_out(sid, env)
        sdir = _session_dir(sid, env, fallback=False)
        if out is None or sdir is None:
            return None
        if not out:
            return _all_in(sdir, _ended_ats(sdir).values()) + _burst_checkpoint(payload, env, sdir)
        names = ", ".join(out[:JOBS_NAMED])
        if len(out) > JOBS_NAMED:
            names += f" and {len(out) - JOBS_NAMED} more"
        return f"burst: {len(out)} out ({names}); not the last" + _jobs_clause(sdir)
    except Exception:                                   # noqa: BLE001
        return None


def _burst_stop(payload: dict, env, start=None) -> dict:
    """bs4a L5: the main thread's Stop with `stop_hook_active` false, posture not `off`, none
    out by `room.burst_out` and an `ended/` record whose `at` is after `burst.json`'s (or, with
    no `burst.json`, after the turn's `start`, fix 1 F5): the stamp, then the block that says
    ALL IN. Else, and on any fault, {}. Fix 1: only a record of a helper this session spawned
    counts (`_spawned`, F1); an `at` not finite is not counted and one later than now is read
    as now, while the stamp is at least the newest `at` (F2); the cheap tests come before the
    ledger's (F6). So no state of the session's folder holds two Stops in a row with no
    helper's end between them, and a stamp not written holds nothing. sw11a n630: a job's
    notice delivered inside a turn reaches no prompt hook, so first, while a `jobs/` record
    that is no watcher's, or a Monitor's (R16), is open, the transcript's last 8 MiB (the
    payload's, else meter.json's) is read: each notice the harness wrote goes to `_jobs_notice` (fix 1 F1: only a string that
    starts with the notice's tag at `queue-operation.content`, at `attachment.prompt` of a
    `queued_command`, or as a `user` entry's string `message.content`; a tool's result or the
    assistant's words copied in `api-request-blob` that quote a notice clear nothing).
    Where that removes such a record, an ALL IN was said (`burst.json`) and none is out, the
    Stop says ALL IN with the CHECKPOINT the record held; with no CHECKPOINT it goes on as
    before. An unreadable transcript is read as one with no notice."""
    from . import room
    try:
        if payload.get("stop_hook_active") is not False:
            return {}
        sid = payload.get("session_id")
        sdir = _session_dir(sid, env, fallback=False)
        recs = _jobs_open(sdir) if sdir is not None else []
        held = [p for p, r in recs if r.get("watcher") is not True]
        tp = (held or any("until" in r for _, r in recs)) and (payload.get("transcript_path")
                       or ((meter.load(sdir) or {}).get("transcript") or {}).get("path"))
        if isinstance(tp, str) and tp:
            def notice(o):
                kind, s = o.get("type"), None
                if kind == "queue-operation":
                    s = o.get("content")
                elif kind == "attachment":
                    a = o.get("attachment")
                    if isinstance(a, dict) and a.get("type") == "queued_command":
                        s = a.get("prompt")
                elif kind == "user":
                    m = o.get("message")
                    s = m.get("content") if isinstance(m, dict) else None
                return s if isinstance(s, str) and s.startswith(NOTICE_OPEN) else None
            try:
                with open(tp, "rb") as f:
                    f.seek(max(0, f.seek(0, os.SEEK_END) - (8 << 20)))
                    tail = f.read()
            except OSError:
                tail = b""
            got = []
            for raw in tail.split(b"\n"):
                if NOTICE_OPEN.encode() in raw:
                    try:
                        o = json.loads(raw)
                    except ValueError:
                        continue
                    t = notice(o) if isinstance(o, dict) else None
                    if t is not None:
                        got.append(t)
            if got:
                _jobs_notice({"session_id": sid, "prompt": "\n".join(got)}, env)
            if (any(not p.exists() for p in held) and _stamp_at(_state_json(sdir / BURST).get("at"))
                    and state(sid, env)[0].posture != "off" and room.burst_out(sid, env) == []):
                said = _burst_checkpoint(payload, env, sdir)
                if said:
                    return {"decision": "block",
                            "reason": _all_in(sdir, _ended_ats(sdir).values()) + said}
        ended = _ended_ats(sdir) if sdir is not None else {}
        if not ended:
            return {}
        last = _stamp_at(_state_json(sdir / BURST).get("at"))
        floor = last if last is not None else _stamp_at(start)
        now = time.time()
        new = [aid for aid, at in ended.items() if floor is None or min(at, now) > floor]
        if not any(_spawned(sid, aid, env) for aid in new):
            return {}
        if state(sid, env)[0].posture == "off" or room.burst_out(sid, env) != []:
            return {}
        reason = _all_in(sdir, ended.values())
        return {"decision": "block", "reason": reason + _burst_checkpoint(payload, env, sdir)}
    except Exception:                                   # noqa: BLE001
        return {}


# ---- a hand-back's cost (packet nw4b-back-measure; hq design/31 item 19) --------------------

BACKS = "backs"     # `backs/<agent_id>.json` {at, before}: a helper's end, until the turn's end
ENDED = "ended"     # nw6b Y1: `ended/<agent_id>.json` {at}: a helper's end, kept for the sitting


def _occupancy(sdir: Path, env) -> int | None:
    """R1: the main thread's context occupancy now, in tokens: the meter's own reader over a
    copy of the saved `own` state, on the transcript `meter.json` names, and its
    `last_context`. It saves nothing, so `meter.json` and `meter-state.json` keep their bytes.
    None where it cannot be read (no meter, no transcript, a fault); never raises."""
    try:
        tp = ((meter.load(sdir) or {}).get("transcript") or {}).get("path")
        if not isinstance(tp, str) or not tp:
            return None
        own = meter.load_state(sdir).get("own")
        st = copy.deepcopy(own) if isinstance(own, dict) else meter._fresh()
        got = meter._scan(Path(tp), st, meter.limits_for(sdir, env).get("models"))
        ctx = got.get("last_context") if isinstance(got, dict) else None
        if isinstance(ctx, bool) or not isinstance(ctx, int) or ctx < 0:
            return None
        return ctx
    except Exception:                                   # noqa: BLE001 - a measure, never a crash
        return None


def _spawned(sid: str, aid: str, env) -> bool:
    """nw4c R1: a `spawn` line of session `sid` names `aid`, in the ledger or its rotated file,
    each a regular file read once from its last 8 MiB, never blocking, on the keys as `_append`
    writes them. The engine's own agents have none; a file not read is no mark. It may raise."""
    from . import admission
    keys = (f'"session": "{sid}"'.encode(), b'"kind": "spawn"', f'"agentId": "{aid}"'.encode())
    for p in (admission.directory(env) / n for n in (admission.LEDGER, admission.ROTATED)):
        if os.path.isfile(p):                           # a FIFO, a folder or none: no read
            fd = os.open(p, os.O_RDONLY | os.O_NONBLOCK)
            try:
                tail = os.pread(fd, 1 << 23, max(0, os.fstat(fd).st_size - (1 << 23)))
            finally:
                os.close(fd)
            if any(all(k in ln for k in keys) for ln in tail.splitlines()):
                return True
    return False


def _back_stamp(sdir: Path, aid: str, env) -> None:
    """R2: `backs/<aid>.json` {at, before} at the end of a helper whose spawn line `_spawned`
    finds (nw4c R1), so an engine's own agent gets none; one already there is kept, and with
    no reading no stamp is written. Never raises."""
    try:
        p = sdir / BACKS / f"{aid}.json"
        if os.path.lexists(p) or not _spawned(sdir.name, aid, env):
            return
        before = _occupancy(sdir, env)
        if before is not None:
            store.write_private(p, json.dumps({"at": time.time(), "before": before}))
    except Exception:                                   # noqa: BLE001
        pass


def _a_stamp(d: dict) -> tuple | None:
    at, before = d.get("at"), d.get("before")
    if isinstance(at, bool) or not isinstance(at, (int, float)) or not math.isfinite(at) \
            or not 0 < at < 1e11:
        return None
    if isinstance(before, bool) or not isinstance(before, int) or before < 0:
        return None
    return float(at), before


def _backs(payload: dict, env, measure: bool = True) -> None:
    """R3: at the main thread's turn end, every stamp under `backs/` is read from a regular file
    opened so that it never blocks (`_regular_json`); a FIFO, a folder or a name that is not
    `<id>.json` is passed over and left. With at least one stamp the occupancy is read once
    and `admission.record_backs` appends the lines (R4); each regular file read is removed,
    whether or not a line was written. With `measure` false (a turn StopFailure ended, fix of
    review 1 R1) the same files are removed and nothing is read or written. `backs/` is read
    only where it is a folder and no link (R4 of the fix). Never raises."""
    try:
        sdir = _session_dir(payload.get("session_id"), env, fallback=False)
        if sdir is None:
            return
        bdir = sdir / BACKS
        try:
            if not stat.S_ISDIR(os.lstat(bdir).st_mode):
                return
            names = sorted(os.listdir(bdir))
        except OSError:
            return
        stamps, read = [], []
        for name in names:
            aid = name[:-5] if name.endswith(".json") else ""
            p = bdir / name
            try:
                if not _SID.match(aid) or not stat.S_ISREG(os.lstat(p).st_mode):
                    continue
            except OSError:
                continue
            read.append(p)
            got = _a_stamp(_regular_json(p)) if measure else None
            if got is not None:
                stamps.append((aid, *got))
        try:
            after = _occupancy(sdir, env) if stamps else None
            if after is not None:
                from . import admission                 # admission imports hooks: no cycle
                admission.record_backs(sdir.name, stamps, after, env)
        finally:
            for p in read:
                try:
                    p.unlink()
                except OSError:
                    pass
    except Exception:                                   # noqa: BLE001
        pass


def stop_failure(payload, env=None) -> dict:
    """A turn an API error ended (Claude Code's StopFailure, fired instead of Stop; packet
    S34 ruling 5): `limited.json` {at, error}, the payload's `error` a string cut to 64,
    else null, for the main thread only; a helper's (agent_id) writes nothing. It writes no
    `turn-ended.json`, since no turn ended, and never raises; dispatch prints nothing. It drops
    the main thread's stamps under `backs/` as a Stop that read them would, and writes no
    `back` line, so the failed turn is never measured into a later one (nw4b, fix of review 1
    R1)."""
    try:
        if isinstance(payload, dict) and not payload.get("agent_id"):
            env = os.environ if env is None else env
            err = payload.get("error")
            try:
                _stamp(payload, env, LIMITED,
                       {"at": time.time(), "error": err[:64] if isinstance(err, str) else None})
            finally:
                _backs(payload, env, measure=False)
    except Exception:                                   # noqa: BLE001
        pass
    return {}


# C1 (mod-r1 §6, §8): a sitting restarts rather than compacts (portfolio entry 17).
# The reason is user-facing: plain words, no ledger cite; the command is in the form
# checkpoint takes (`--respawn` without `--charter FILE` exits 2).
COMPACT_BLOCKED = ("This setup restarts a sitting rather than compacting it: bring the charter "
                   "current and run `agentik-session checkpoint --respawn --charter <this "
                   "sitting's charter>`; a /compact you type yourself still runs.")


def pre_compact(payload: dict, env=None) -> dict:
    """Block an automatic compaction; an owner-typed `/compact` (trigger `manual`) and any
    trigger not known pass with an empty reply, which dispatch prints as nothing (QUIET_PASS).
    An automatic one passes too where the session's resolved file waives the block
    (`discipline`, st1 D3 and C1); a file not read blocks, as before. It writes no state."""
    if payload.get("trigger") != "auto":
        return {}
    try:
        sdir = _session_dir(payload.get("session_id"), os.environ if env is None else env,
                            fallback=False)
        session = _load_json(sdir / "resolved.json").get("session") if sdir else None
    except Exception:                                   # noqa: BLE001
        session = None
    if not discipline(session):
        return {}
    if (os.environ if env is None else env).get(PRIVATE_MARK):
        return {"decision": "block", "reason": PRIVATE_CHECKPOINT}
    return {"decision": "block", "reason": COMPACT_BLOCKED}


# ---- hw4-run-is-a-helper P2 to P4: a helper parked on a shell ---------------------------------
# The shapes read are the engine's hook pages' (hq design/34 §10 lists them as unverified): a
# Bash PostToolUse's `tool_response.backgroundTaskId`; SubagentStop's `background_tasks`, each
# entry's `id`, `type`, `status` and `command` (cut at 1,000 characters by the engine). Anything
# else parks nobody and ends no park.

HELPER_JOBS = "helper-jobs"  # P2: `helper-jobs/<agent_id>/<tool_use_id>` {at, task, command}
PARKED = "parked"            # P3: `parked/<agent_id>.json` {at, task, tasks, command}
TASK_TEXT = 1000             # P3: the characters of a command the engine keeps in a task
PARK_TEXT = 200              # P3: the bytes of the command a park keeps


def _state_json(path: Path) -> dict:
    """Build 2 T1: this row's reader of a state file (a P2 record, a park, a capture's mark):
    a path that is not a regular file is {} at once and never opened; else `_regular_json`,
    which never blocks either. Never raises."""
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            return {}
    except (OSError, ValueError):
        return {}
    return _regular_json(path)


def _helper_job(payload: dict, env) -> None:
    """P2: a helper's Bash call whose `tool_response.backgroundTaskId` is a non-empty string
    (the engine moved it), or whose `tool_input.run_in_background` is true, writes
    `helper-jobs/<agent_id>/<tool_use_id>` {at, task, command (its first TASK_TEXT
    characters)}, for id-shaped ids and a session folder that exists. Never raises."""
    try:
        aid, tid = payload.get("agent_id"), payload.get("tool_use_id")
        if (payload.get("tool_name") != "Bash" or not isinstance(aid, str) or not _SID.match(aid)
                or not isinstance(tid, str) or not _SID.match(tid)):
            return
        resp, ti = payload.get("tool_response"), payload.get("tool_input")
        ti = ti if isinstance(ti, dict) else {}
        task = resp.get("backgroundTaskId") if isinstance(resp, dict) else None
        task = task if isinstance(task, str) and task else None
        cmd = ti.get("command")
        if not isinstance(cmd, str) or (task is None and ti.get("run_in_background") is not True):
            return
        sdir = _session_dir(payload.get("session_id"), env, fallback=False)
        if sdir is None or not sdir.is_dir():
            return
        store.write_private(sdir / HELPER_JOBS / aid / tid, json.dumps(
            {"at": time.time(), "task": task, "command": cmd[:TASK_TEXT]}))
    except Exception:                                   # noqa: BLE001
        pass


def _running_shells(payload: dict) -> list | None:
    """P3: (id, command or None) for each `background_tasks` entry that is an object of type
    `shell`, status `running`, with a non-empty string id; None where the payload holds no
    such list. Build 2 T7: a list is one whose every entry is an object; [] is one."""
    tasks = payload.get("background_tasks")
    if not isinstance(tasks, list) or not all(isinstance(t, dict) for t in tasks):
        return None
    out = []
    for t in tasks:
        if (isinstance(t, dict) and t.get("type") == "shell" and t.get("status") == "running"
                and isinstance(t.get("id"), str) and t["id"]):
            c = t.get("command")
            out.append((t["id"], c if isinstance(c, str) else None))
    return out


def _helper_records(sdir: Path, aid: str) -> list:
    """P2's records of one helper, [object], by name; [] with none."""
    d = sdir / HELPER_JOBS / aid
    try:
        names = sorted(n for n in os.listdir(d) if not n.startswith("."))
    except OSError:
        return []
    return [_state_json(d / n) for n in names]


def _park_tasks(rec: dict) -> list:
    tasks = rec.get("tasks") if isinstance(rec.get("tasks"), list) else [rec.get("task")]
    return [t for t in tasks if isinstance(t, str) and t]


def parks(sdir) -> dict:
    """P5: agent id -> the first shell id of each park record under `sdir`; {} on any fault.
    A read; never raises."""
    out: dict = {}
    try:
        d = Path(sdir) / PARKED
        for name in sorted(os.listdir(d)) if d.is_dir() else ():
            if name.startswith(".") or not name.endswith(".json"):
                continue
            tasks = _park_tasks(_state_json(d / name))
            if tasks and _SID.match(name[:-5]):
                out[name[:-5]] = tasks[0]
    except Exception:                                   # noqa: BLE001
        return {}
    return out


def _park_end(sdir: Path, aid: str) -> None:
    """P4: a park ends: `ended/<agent_id>.json` {at} written, then the park and the helper's
    P2 records removed. Never raises."""
    try:
        store.write_private(sdir / ENDED / f"{aid}.json", json.dumps({"at": time.time()}))
    except OSError:
        pass
    _forget(sdir, aid)
    try:
        (sdir / PARKED / f"{aid}.json").unlink()
    except OSError:
        pass


def _forget(sdir: Path, aid: str) -> None:
    """The helper's P2 records removed, files alone. Never raises."""
    d = sdir / HELPER_JOBS / aid
    try:
        for name in os.listdir(d):
            p = d / name
            if stat.S_ISREG(os.lstat(p).st_mode):
                p.unlink()
        d.rmdir()
    except OSError:
        pass


def _parks_seen(payload: dict, sdir: Path, skip: str | None = None) -> None:
    """P4: a payload that carries a `background_tasks` list ends each park of the session (but
    `skip`'s) none of whose shells it lists as running. Never raises."""
    try:
        shells = _running_shells(payload)
        d = sdir / PARKED
        if shells is None or not d.is_dir():
            return
        running = {i for i, _ in shells}
        for name in sorted(os.listdir(d)):
            aid = name[:-5]
            if name.startswith(".") or not name.endswith(".json") or aid == skip \
                    or not _SID.match(aid):
                continue
            tasks = _park_tasks(_state_json(d / name))      # T1: none read, no park
            if tasks and not any(t in running for t in tasks):
                _park_end(sdir, aid)
    except Exception:                                   # noqa: BLE001
        pass


def parks_seen(payload: dict, env) -> None:
    """P4 for any event's payload: the session's folder from its own id. Never raises."""
    try:
        if "background_tasks" not in payload:
            return
        sdir = _session_dir(payload.get("session_id"), env, fallback=False)
        if sdir is not None and sdir.is_dir():
            _parks_seen(payload, sdir)
    except Exception:                                   # noqa: BLE001
        pass


def _park_stopped(payload: dict, sdir: Path) -> None:
    """P4: the main thread's `TaskStop` (its `task_id`, else its deprecated `shell_id`) that
    reached PostToolUse takes that task out of each park holding it (build 2 T6), and a park
    that holds none then ends. Never raises."""
    try:
        if payload.get("agent_id") or payload.get("tool_name") != "TaskStop":
            return
        ti = payload.get("tool_input")
        ti = ti if isinstance(ti, dict) else {}
        task = next((v for v in (ti.get("task_id"), ti.get("shell_id"))
                     if isinstance(v, str) and v), None)
        d = sdir / PARKED
        if task is None or not d.is_dir():
            return
        for name in sorted(os.listdir(d)):
            aid = name[:-5]
            if name.startswith(".") or not name.endswith(".json") or not _SID.match(aid):
                continue
            rec = _state_json(d / name)
            tasks = _park_tasks(rec)
            if task not in tasks:
                continue
            rest = [t for t in tasks if t != task]      # build 2 T6: that shell alone goes
            if rest:
                store.write_private(d / name, json.dumps({**rec, "task": rest[0],
                                                           "tasks": rest}))
            else:
                _park_end(sdir, aid)
    except Exception:                                   # noqa: BLE001
        pass


def _park(payload: dict, sdir: Path, aid: str) -> bool:
    """P3: whether this stop is a park, writing `parked/<agent_id>.json` where it is. A running
    shell whose id a P2 record of this helper holds is a match (build 2 T5); so is one whose
    command's first TASK_TEXT characters are those of a P2 record of this helper with no id. With no match and a list read, the helper's park and records go. Never raises:
    a fault is no park."""
    try:
        shells = _running_shells(payload)
        if shells is None:
            return False
        ids, mine = set(), set()                        # build 2 T5: the id where recorded
        for r in _helper_records(sdir, aid):
            if isinstance(r.get("task"), str) and r["task"]:
                ids.add(r["task"])
            elif isinstance(r.get("command"), str):
                mine.add(r["command"][:TASK_TEXT])
        hits = [(i, c) for i, c in shells
                if i in ids or (c is not None and c[:TASK_TEXT] in mine)]
        if not hits:
            _forget(sdir, aid)
            try:
                (sdir / PARKED / f"{aid}.json").unlink()
            except OSError:
                pass
            return False
        cmd = (hits[0][1] or "").encode("utf-8", "replace")[:PARK_TEXT].decode("utf-8", "ignore")
        old = _state_json(sdir / PARKED / f"{aid}.json").get("blocked")    # hw4b K3: kept
        store.write_private(sdir / PARKED / f"{aid}.json", json.dumps(
            {"at": time.time(), "task": hits[0][0], "tasks": [i for i, _ in hits],
             "command": cmd, "blocked": old if isinstance(old, list) else []}))
        return True
    except Exception:                                   # noqa: BLE001
        return False


def subagent_stop(payload: dict, env=None) -> dict:
    """Packet h4 R2: a helper has ended, so every call it opened has ended, a call a
    rejection ended included, which gets no Post. For a payload whose `agent_id` is
    id-shaped and whose session's folder exists (the payload's id alone, never the
    fallback), each regular file under `calls/` whose JSON object's `agent_id` is that id is
    removed. Another helper's file, one with no `agent_id` (an older plugin's), one that does
    not parse and a directory are left to the launcher's stale bound. Before them (nw6b Y1)
    it records the end, `ended/<agent_id>.json` {at}, so the launcher names no ended helper
    from the helpers' stamp. Then (packet nw4b R2) it
    stamps the coordinator's occupancy at the helper's end, `backs/<agent_id>.json`, for the
    main thread's next Stop to read, only at the end of a helper whose spawn line `_spawned`
    finds (nw4c R1), so an engine's own agent gets none; with no reading it writes no stamp.
    Packet hw4 P3, P4: first each other park whose shells the payload no longer lists as
    running ends; then a stop whose `background_tasks` holds a running shell of this helper's
    P2 records is a park, `parked/<agent_id>.json`, and writes no `ended/` record. Build 2
    T3: a parked helper's stop with no such list leaves its park and writes no `ended/` record.
    It never raises and says nothing but hw4b's block at a park, the one answer dispatch prints."""
    try:
        aid, park = payload.get("agent_id"), False
        if not isinstance(aid, str) or not _SID.match(aid):
            return {}
        sdir = _session_dir(payload.get("session_id"),
                            os.environ if env is None else env, fallback=False)
        if sdir is None or not sdir.is_dir():
            return {}
        _parks_seen(payload, sdir, skip=aid)            # hw4 P4: never raises
        if _running_shells(payload) is None and _park_tasks(
                _state_json(sdir / PARKED / f"{aid}.json")):
            pass                                        # build 2 T3: no list, the park stands
        elif not (park := _park(payload, sdir, aid)):   # hw4 P3: a park writes no end
            try:                                        # nw6b Y1: before the calls go
                store.write_private(sdir / ENDED / f"{aid}.json",
                                     json.dumps({"at": time.time()}))
            except OSError:
                pass
        cdir = sdir / CALLS
        for name in os.listdir(cdir) if cdir.is_dir() else ():
            if name.startswith("."):                    # a write in flight, as `_ready` skips
                continue
            p = cdir / name
            try:
                if stat.S_ISREG(os.lstat(p).st_mode) and _load_json(p).get("agent_id") == aid:
                    p.unlink()
            except Exception:                           # noqa: BLE001 - one file, never the rest
                continue
        _back_stamp(sdir, aid, os.environ if env is None else env)
        rec = _state_json(sdir / PARKED / f"{aid}.json") if park else {}    # hw4b K1, K3
        done = rec.get("blocked") if isinstance(rec.get("blocked"), list) else []
        new = [t for t in _park_tasks(rec) if t not in done]
        if new and payload.get("stop_hook_active") is False and _helper_wait_value(
                payload, os.environ if env is None else env) != "allow":
            store.write_private(sdir / PARKED / f"{aid}.json",
                                 json.dumps({**rec, "blocked": done + new}))
            return {"decision": "block",
                    "reason": HELPER_PARK.format(", ".join(f"`{t}`" for t in new))}
    except Exception:                                   # noqa: BLE001
        pass
    return {}


def instructions_loaded(payload: dict, env=None) -> dict:
    """Packet g1 R1: one line in the session's `instructions.jsonl` for each instruction file
    Claude Code loads. The event cannot block and its output is discarded; dispatch prints
    nothing for it (SILENT), and the shim drops the process's streams."""
    instructions.record(payload, os.environ if env is None else env)
    return {}


def subagent_start(payload: dict, env=None) -> dict:
    """Packet hw2-helper-rules H3: under the session's `helpers.wait` of `say` or `refuse`, the
    rule as the helper's `additionalContext` and nothing else; {} under `allow` and on any fault,
    which dispatch prints as nothing (QUIET_PASS), and for a read-only type (ux-answers-hooks R2).
    It writes nothing."""
    env = os.environ if env is None else env
    try:
        if _helper_wait_value(payload, env) == "allow":
            return {}
        if not any(_agent_is(payload, n) for n in HELPER_CLOSING) and _read_only(payload, env):
            return {}                                   # ux-answers-hooks R2: it queues nothing
    except Exception:                                   # noqa: BLE001  (H3: a fault is silent)
        return {}
    return {"hookSpecificOutput": {"hookEventName": "SubagentStart",
                                   "additionalContext": _helper_start(payload)}}


HANDLERS = {
    "pre-tool-use": pre_tool_use,
    "post-tool-use": post_tool_use,
    "user-prompt-submit": user_prompt_submit,
    "session-start": session_start,
    "session-end": session_end,
    "stop": stop,
    "stop-failure": stop_failure,
    "post-tool-use-failure": post_tool_use_failure,
    "post-tool-batch": post_tool_batch,
    "pre-compact": pre_compact,
    "post-model-switch": post_model_switch,
    "instructions-loaded": instructions_loaded,
    "subagent-stop": subagent_stop,
    "subagent-start": subagent_start,
}
# The plugin's shim passes the event as Claude Code names it.
HANDLERS.update({"PreToolUse": pre_tool_use, "PostToolUse": post_tool_use,
                 "UserPromptSubmit": user_prompt_submit,
                 "SessionStart": session_start, "SessionEnd": session_end, "Stop": stop,
                 "StopFailure": stop_failure,
                 "PostToolUseFailure": post_tool_use_failure, "PostToolBatch": post_tool_batch,
                 "PreCompact": pre_compact, "PostModelSwitch": post_model_switch,
                 "InstructionsLoaded": instructions_loaded, "SubagentStop": subagent_stop,
                 "SubagentStart": subagent_start})
# Stop's stdout is read as a decision, so it gets none but its one block (bs4a L5, as
# SubagentStop's at a park, hw4b K1): exit 0, empty stdout otherwise, always.
SILENT = frozenset({"stop", "Stop", "stop-failure", "StopFailure",
                    "post-model-switch", "PostModelSwitch",    # StopFailure: fire-and-forget
                    "instructions-loaded", "InstructionsLoaded",    # g1 R1: a log, no output
                    "subagent-stop", "SubagentStop"})     # h4 R1: read as a decision, as Stop
# A passing PreCompact's raw stdout becomes the compaction's custom instructions: observed
# on claude 2.1.296, not documented. The "Hooks reference" (as of 2026-10-14) sends most
# events' passing stdout to the debug log and does not list PreCompact as an exception.
# Either way, its pass prints nothing; its block still prints its decision.
# SubagentStart (hw2 H3) prints its rule and nothing under `allow` or on a fault.
QUIET_PASS = frozenset({"pre-compact", "PreCompact", "subagent-start", "SubagentStart"})


# ---- hw4-run-is-a-helper P6: the capture of raw payloads ---------------------------------------
CAPTURES = "captures"        # `captures/<event>-<n>.json`, the raw payloads; `<event>.mark.json`
CAPTURE_EVENTS = {"SubagentStop": "SubagentStop", "subagent-stop": "SubagentStop",
                  "PostToolUse": "PostToolUse", "post-tool-use": "PostToolUse"}
CAPTURE_MAX = 5
_CAPTURED = re.compile(r"^(SubagentStop|PostToolUse)-([0-9]{1,6})\.json\Z")


@contextlib.contextmanager
def _capture_lock(sdir: Path):
    # A mark is replaced on every decrement. Lock a stable file outside captures/.
    fd = os.open(sdir / ".capture.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        until = time.monotonic() + 0.5
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= until:
                    raise
                time.sleep(0.005)
        yield
    finally:
        os.close(fd)


def capture_mark(sdir: Path, event: str, count: int) -> Path:
    """P6: `captures/<event>.mark.json` {event, left, at}: the next `count` payloads of
    `event` are kept. Raises ValueError for another event or count."""
    if event not in ("SubagentStop", "PostToolUse") or isinstance(count, bool) \
            or not isinstance(count, int) or not 1 <= count <= CAPTURE_MAX:
        raise ValueError("capture: SubagentStop or PostToolUse, a count of 1 to 5")
    p = sdir / CAPTURES / f"{event}.mark.json"
    sdir.mkdir(parents=True, exist_ok=True, mode=0o700)
    with _capture_lock(sdir):
        store.write_private(p, json.dumps({"event": event, "left": count, "at": time.time()}))
    return p


def captures(sdir: Path) -> tuple:
    """P6: (the captures' names in order, {event: payloads left} of each mark). A read."""
    d = sdir / CAPTURES
    try:
        names = os.listdir(d)
    except OSError:
        return [], {}
    kept = sorted((m.group(1), int(m.group(2)), n) for n in names if (m := _CAPTURED.match(n)))
    marks = {}
    for event in ("SubagentStop", "PostToolUse"):
        left = _state_json(d / f"{event}.mark.json").get("left")
        if isinstance(left, int) and not isinstance(left, bool) and left > 0:
            marks[event] = left
    return [n for _, _, n in kept], marks


def _capture(event: str, raw: str, payload: dict, env) -> None:
    """P6: while a mark for this event stands in the payload's session's folder, its raw
    payload, whole, to `captures/<event>-<n>.json` (0600, `n` after the highest there), and the
    mark's count down by one, the mark removed at none left. PostToolUse keeps a Bash call's
    alone. A fault is swallowed; nothing printed or decided changes."""
    try:
        name = CAPTURE_EVENTS.get(event)
        if name is None or (name == "PostToolUse" and payload.get("tool_name") != "Bash"):
            return
        sdir = _session_dir(payload.get("session_id"), env, fallback=False)
        if sdir is None:
            return
        mark = sdir / CAPTURES / f"{name}.mark.json"
        if not mark.exists():
            return
        with _capture_lock(sdir):
            state = _state_json(mark)
            left = state.get("left")
            if not isinstance(left, int) or isinstance(left, bool) or left < 1:
                return
            left = min(left, CAPTURE_MAX)
            got = [int(m.group(2)) for n in os.listdir(mark.parent)
                   if (m := _CAPTURED.match(n)) and m.group(1) == name]
            store.write_private(mark.parent / f"{name}-{max(got, default=0) + 1}.json", raw)
            if left == 1:
                mark.unlink()
            else:
                store.write_private(mark, json.dumps({**state, "left": left - 1}))
    except Exception:                                   # noqa: BLE001 - never fails a hook
        pass


MAX_PAYLOAD_BYTES = 16 * 1024 * 1024


class PayloadTooLarge(ValueError):
    """The host sent more than one hook can inspect."""


def read_payload(stream) -> str:
    """Bound the read before decoding, which is UTF-8 whatever the locale and raises
    UnicodeError on anything else. Embedded callers may have only a text stream."""
    data = getattr(stream, "buffer", stream).read(MAX_PAYLOAD_BYTES + 1)
    if isinstance(data, str):
        data = data.encode("utf-8")
    if len(data) > MAX_PAYLOAD_BYTES:
        raise PayloadTooLarge
    return data.decode("utf-8")


@shown.hook(lambda event: harness.HOOK_WALL.get(event, 5))      # line-shown: a mark has its limit
def dispatch(event: str) -> int:
    """Read the payload on stdin, print JSON on stdout.

    Always exits 0 with valid JSON: a hook that crashes or stalls blocks the
    tool call it was inspecting, and a budget advisor is never worth breaking a
    session over. Stop (SILENT) exits 0 with nothing on stdout but its block, even when it fails;
    PreCompact (QUIET_PASS) prints only a block, and nothing when it passes or fails.
    A PreToolUse handler that raises on a FAILS_CLOSED call prints its denial, the guard
    `pre_tool_use` and the exception's class named (s2-hook-fail-closed R2); any other event's
    or tool's raise prints {} as before. A PreToolUse payload that is no JSON object, an empty one
    among them, is denied before any handler (s2-spawn-payload-fail-closed R2).
    Every call first bounds hooks.jsonl: one lstat (S49), and notes its row's ids (hk1-hook-log).
    """
    try:
        harness.rotate(resolver.state_dir(os.environ))
    except Exception:            # noqa: BLE001 - a measure never fails a hook
        pass
    unread, oversized = None, False
    raw = ""
    try:
        raw = read_payload(sys.stdin)
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            unread = "is no JSON object"
            payload = {}
    except PayloadTooLarge:
        unread, oversized = "exceeds the byte limit", True
        payload = {}
    except UnicodeError:
        unread = "is not UTF-8"
        payload = {}
    except RecursionError:
        unread = "is nested too deep"
        payload = {}
    except Exception:            # noqa: BLE001 - bad JSON, or no stdin to read
        unread = "is not JSON" if raw else "is empty"
        payload = {}
    harness.note_call(event, payload)   # hk1-hook-log: the row's sid, agent, trigger
    if unread and event in harness.PRE_TOOL:
        # No tool identity is reliable in such a payload. Never pass it to a guard. One that is
        # no JSON object is here too (s2-spawn-payload-fail-closed R2).
        print(json.dumps(_deny(f"agentik-session: hook input {unread}", None)))
        return 0
    if oversized:
        if event not in SILENT and event not in QUIET_PASS:
            print("{}")
        return 0
    if event in CAPTURE_EVENTS:  # hw4 P6: never raises, changes nothing printed
        _capture(event, raw, payload, os.environ)
    if event not in ("subagent-stop", "SubagentStop"):
        parks_seen(payload, os.environ)     # hw4 P4 (SubagentStop's own handler reads it)
    try:
        out = HANDLERS[event](payload)
    except Exception as e:       # s2-hook-fail-closed R2: a gated tool's PreToolUse denies
        out = _dispatch_failed(event, payload, e)
        if event in HANDLERS and event not in SILENT and event not in QUIET_PASS:
            with contextlib.suppress(OSError, ValueError):
                print(f"agentik-session: {event} handler failed", file=sys.stderr)
    if (event in SILENT and not (event in ("subagent-stop", "SubagentStop", "stop", "Stop")
            and out.get("decision") == "block")
            and not (event in ("stop", "Stop") and isinstance(out, dict)    # s2-stop-hook R2:
                     and isinstance(out.get("systemMessage"), str))) or (   # the fail-open line
            event in QUIET_PASS and not out):  # hw4b K1, bs4a L5
        return 0
    text = json.dumps(out or {})
    print(text)
    if isinstance(out, dict) and out.get("decision") == "block":
        harness.note_blocked()          # hk1-hook-log: a PreCompact's row reads blocked
    shown.done(text, sys.stdout)        # line-shown: last, the line it holds is shown
    return 0
