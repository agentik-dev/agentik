"""The priority and pacing defaults every sitting meets (packet S21).

Two session keys, `priority` and `pacing`, sit in profiles.yaml's `defaults`; any
layer overrides them field by field, the four level names and their count fixed
(S1 to S4: a layer replaces one level's text, never adds or removes a level), and
`set` never touches them. A key that is absent (a resolved file older than this
module) reads as the default, on.

What a layer may not do: set either key, or `priority.levels`, to null or a
scalar (a merge would delete it: a ResolveError, never a silent delete). What a
layer may do and is dropped: name a field outside them; `normalize` records it
in the resolver's `unknown` list as `<layer>: session.<key>.<field>`, the layer
kept (the doctor reads that list).

The SessionStart block (`clause`) is one line of at most 320 bytes: each label
is its level text to the first colon, at most 24 characters of
`[A-Za-z0-9 '.,-]`, and the integers are bounded (`fallback` 60 to 3600 s,
`waiting` 1 to 9), so four labels at the bound read 319 bytes. No hook enforces
either rule set; `agentik session rules` prints both (`render`).

The prompt cache's lifetime (packet S30) is read, never assumed (`lifetime`): an idle
wait on the 1h lifetime wakes at most 3300 s apart, and on 5m it takes the long fallback,
since any wait past about 270 s misses anyway, as it does with the cache off
(DISABLE_PROMPT_CACHING). The block names it only when it is known
and the whole block still fits BLOCK_MAX; `rules` prints it as pacing item 6, and the
prompt hook as one line (`hint`), said at a session's first prompt and again only when
the lifetime or its bound changes (row ux14).
"""

from __future__ import annotations

import json
import math
import os
import re
import stat
from datetime import datetime, timezone
from pathlib import Path

LEVELS = ("S1", "S2", "S3", "S4")
PRIORITY = {"enabled": True, "levels": {
    "S1": "harm: a reproduced bug that can do harm (a wrong write, data loss, a leaked "
          "secret, a safety path) or the repo's own gate red on main; it goes first, ahead "
          "of the current goal",
    "S2": "blocks the goal: an unmet acceptance criterion of the current goal, a defect in "
          "a new user's first run, or a dependency that holds the goal",
    "S3": "the build order: the goal's next slice, then the repo's pending list",
    "S4": "the rest: review notes, polish, refactors, docs; filed in NICE_TO_HAVE.md with "
          "its level, taken on an S3 slice's path, or while fill is on; never ahead of "
          "S3"}}
# Packet b1 R1: `meter_line_minutes`, the meter's percent line in the clear zone at most once
# this often (0: on every prompt, as before b1); it binds whatever `enabled` says.
PACING = {"enabled": True, "fallback": 1800, "waiting": 3, "meter_line_minutes": 30}
FIELDS = {"priority": ("enabled", "levels"),
          "pacing": ("enabled", "fallback", "waiting", "meter_line_minutes")}
BOUNDS = {"fallback": (60, 3600), "waiting": (1, 9), "meter_line_minutes": (0, 1440)}
TEXT_MAX = 240
LABEL_MAX = 24
BLOCK_MAX = 320
HANDOVER = "- open by level:"
SEED = HANDOVER + " none yet"

RULES = ("an item gets its level when filed",
         "the Next act is the highest level ready",
         "a signed-off component's finding is work only as a reproduced S1",
         f"each Handover lists the open items by level, highest first (`{HANDOVER} ...`)")
BUGS = ("A bug ranks by harm and what it blocks, never by how sure or cheap its fix is; "
        "with neither it is S4, below S3, however easy.",
        "Met in an S3 slice, it is fixed there only on the slice's path, else filed S4 with "
        "a one-line repro and the slice goes on.",
        "One S4 item a sitting at most off a slice's path, and only while fill is on; a "
        "review's notes are S4 unless they show harm (S1) or an unmet criterion (S2).")
# Packets FW1a and FW1b (hq design/08 section 2): fill is the owner's word, set by `set fill`
# in this session's overlay alone (fill.py), never a key of a profile or a layer.
FILL = ("fill, off-path S4 work that uses a window up, is off unless the owner's word turns it "
        "on: the main thread, never a helper, runs agentik session set fill <reset|opus> "
        "--until <zoned time> on an orchestrator's 1M window; it ends then, never past the "
        "week's reset; no memory, ledger or charter turns it on or keeps it")
PACE = ("the fallback wakeup rides the message of the act's last tool call, never a turn of "
        "its own",
        "while a helper, a Monitor or a background task is pending, its completion is the "
        "wake: one fallback of {fallback} s or more, never re-armed on a hand-back",
        "an act ready: the minimum delay",
        "waiting on an outside party: the Next act says `WAITING <n>: <what>; <how to "
        "tell>; by <who>; est <zoned time|none>`, n the wakes in a row with nothing changed, "
        "est the blocker's own estimate; a wait is legal when no S1 to S3 row is ready and "
        "nothing is owed, and While waiting's S4 rows run only while fill is on; the wake, "
        "first that applies: est within 6 h, a wakeup at est, kept warm before it only on the "
        "1h cache (item 6); by the owner, no wakeup; else no wakeup and one background task "
        "that ends at est (6 h on when est is none) or when the event's file moves; STALLED is "
        "said once, when a wait by the owner starts, when that task ends with nothing changed, "
        "or at n = {waiting}: the Next act becomes `STALLED: <what>; by <who>; since <when>` in "
        "a turn that ends on text with one PushNotification and no ScheduleWakeup, and after "
        "it no wakeup is armed; a wait never closes the sitting, only the checkpoint does; the "
        "charter is brought current when a wait starts or its line changes, never at each wake "
        "(a respawn reads n from the charter)",
        "waiting on the usage meter (room for 0, or a usage limit hit) is not WAITING: the "
        "Next act stays the act, the wake is the band's reset or one fallback, whichever is "
        "first, and it never counts toward n")
# Packet S53 ruling 6: with session.admission.mix on, one more pacing item; advice only.
# Packet pl1 R4: the family is `agentik session status`'s to name, since the line no longer does.
MIX_ITEM = ("the spend mix (session.admission.mix): a helper takes the family `agentik "
            "session status` names (its `mix:` line's `next`) unless its task needs the "
            "other; design, refutation and "
            "judgment are Fable's, bounded builds, records and reads are Opus's; `reset now` "
            "is the owner's Fable reset in Settings; advice only, nothing is held")
BOUND = ("a packet or brief bounds them: a builder files what lies outside it and takes "
         "none; no hook enforces them")

# What both hosts' `rules` say of continuous work and messages, the same bytes on each.
PRIVATE_STEPS = ("save progress through the private assignment supervisor and pause. "
                 "Leave the queue charter unchanged. Never compact")
PRIVATE_WORK = ("Private assignment: follow only the bound brief within repository rules and owner limits. "
                "At completion, pause without taking queue work.")
WORK = ("continuous work: take the highest item of the build order that can move, finish it, "
        "then the next until CHECKPOINT or the owner's word. A limit, wait or blocker covers "
        "only the item it names. Keep limits word for word until their event. A bounded "
        "start instruction or goal ends with its task.")
MESSAGES = ("messages: the owner authorizes messages between their sessions. Run `agentik session "
            "line inbox` at the start and between items. Answer each request once with `agentik "
            "session line close ID --as done` (or `declined`, or `waits` for the owner), and do "
            "what it asks when it fits this repository's remit and rules and the owner's limits on "
            "pushes, deployments, devices, accounts and spending.")
# A Codex host's own lines. Codex has no wakeup, cache lifetime or helper family to pace.
WAITS = ("waits: check one between items. Never sleep or poll. Recheck inbox before idle. "
         "If only waits remain, name each and its release, then end the turn.")
CONFIDENCE = ("confidence: decide a reversible choice yourself when you are {sure} of it, and note "
              "the choice and the reason. Leave any other to the owner, say that it waits, and "
              "go on.")
CODEX_CHAIN = "AGENTIK_CODEX_CHAIN"     # the Codex launcher's mark: its chain's name
# Every step of a Codex handoff, for a session under the launcher and for one without it,
# which has no chain to hand off to: there `checkpoint --respawn` is refused.
HANDOFF_STEPS = ("commit the work in flight by path; bring the charter current with a Next act that "
                 "opens `RESPAWN:`; at the repository root run `agentik session checkpoint "
                 "--commit FILE --respawn --charter FILE`, FILE the charter's path; then end the "
                 "turn: the launcher starts the next session. Never compact")
HANDOFF_ALONE = ("commit the work in flight by path; bring the charter current with a Next act that "
                 "opens `RESPAWN:`; at the repository root run `agentik session checkpoint "
                 "--commit FILE`, FILE the charter's path; then end the turn, saying that the "
                 "session is ready to be started again. Never compact")
HANDOFF = ("handoff: run `agentik session status --host codex` after each item. At CHECKPOINT, "
           "{steps}. At EXIT, do that at once.")

# The prompt cache's lifetime (packet S30; Claude Code's "How Claude Code uses prompt
# caching"): the main conversation gets 1h only on a subscription within plan usage, else
# 5m. WARM is the longest idle wait that still reads a warm cache: 3300 s leaves 300 under
# the hour for a wakeup's late fire (3600 s was seen to fire at 3636 to 3648).
TTLS = ("5m", "1h")
WARM = {"1h": 3300, "5m": 270}
FORCE_5M = "FORCE_PROMPT_CACHING_5M"
TTL_VAR = "CLAUDE_CODE_PROMPT_CACHE_TTL"
ENABLE_1H = "ENABLE_PROMPT_CACHING_1H"
CLOUD = ("CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY",
         "CLAUDE_CODE_USE_ANTHROPIC_AWS", "CLAUDE_CODE_USE_MANTLE")   # fix round F2
PLAN = 100                        # a usage reading at or past this is on usage credits
SETTINGS_MAX = 1 << 20            # a settings file past this, or not a regular file, is unread
KEYED = ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL")   # a key or a gateway: no plan to read
DISABLE = "DISABLE_PROMPT_CACHING"     # and its per-model `_<MODEL>` forms: no cache (F3)
UNKNOWN = "no usage reading and no override"
LIFETIME = {
    "1h": "the prompt cache lives 1h here ({why}): an idle wait (items 2, 4 and 5) wakes at "
          "most {warm} s apart, whatever the fallback, so the cache survives; a wake at 3600 s "
          "lands past the hour and rewrites the whole context",
    "5m": "the prompt cache lives 5m here ({why}): any wait past about {warm} s misses it "
          "anyway, so an idle wait takes the long fallback ({fallback} s or more) and never "
          "wakes early just to keep the cache",
    None: "the prompt cache's lifetime is not known here ({why}): on 1h (a subscription "
          "within plan usage) an idle wait wakes at most {warm1h} s apart; on 5m (usage "
          "credits, an API key, a cloud provider or promptCacheTtl 5m) it takes the long "
          "fallback and never wakes early to keep the cache",
    "off": "the prompt cache is off here ({why}): no wait keeps it warm, so an idle wait "
           "takes the long fallback ({fallback} s or more) and never wakes early to keep a "
           "cache"}
CLAUSE = {"1h": f", cache 1h: idle wakes <={WARM['1h']}s", "5m": ", cache 5m: no keep-warm wakes",
          "off": ", cache off: no keep-warm wakes"}
HINT = {"1h": "cache 1h ({why}): an idle wake waits at most {warm} s, so the cache survives",
        "5m": "cache 5m ({why}): a wait past about {warm} s misses anyway; an idle wait takes "
              "the long fallback, never an early wake to keep the cache",
        "off": "cache off ({why}): no wait keeps it warm; an idle wait takes the long "
               "fallback, never an early wake to keep a cache"}
# The usage figure `lifetime` ends a plan reason with; the prompt line drops it (row ux14),
# in any form `{:g}` gives it: exponent and negative too (row ux14-cache-edges R3).
_FIGURE = re.compile(r", (?:5h|7d) [^,]*%\Z")
TAIL = "; agentik-session rules prints both"
# With a fill word on the block holds three parts, and `rules` prints all three; two bytes
# shorter, so the cache part stays with either word (the FW1b refuter round's F3).
TAIL_FILL = "; agentik-session rules lists all"

_LABEL = re.compile(r"[A-Za-z0-9 '.,-]*")


def normalize(session: dict, unknown: list, layer: str) -> dict:
    """One layer's `session` mapping with its unknown priority and pacing fields
    dropped, each recorded as `<layer>: session.<key>.<field>`. Raises ValueError
    when the layer sets either key, or `priority.levels`, to anything but a mapping."""
    out = dict(session)
    for key, fields in FIELDS.items():
        if key not in out:
            continue
        body = out[key]
        if not isinstance(body, dict):
            raise ValueError(f"{layer}: session.{key} must be a mapping of "
                             f"{', '.join(fields)} (null or a scalar would delete it)")
        body = dict(body)
        for k in list(body):
            if k not in fields:
                unknown.append(f"{layer}: session.{key}.{k}")
                del body[k]
        if key == "priority" and "levels" in body:
            lv = body["levels"]
            if not isinstance(lv, dict):
                raise ValueError(f"{layer}: session.priority.levels must be a mapping of "
                                 f"{', '.join(LEVELS)}")
            for k in list(lv):
                if k not in LEVELS:
                    unknown.append(f"{layer}: session.priority.levels.{k}")
            body["levels"] = {k: v for k, v in lv.items() if k in LEVELS}
        out[key] = body
    return out


def _text_ok(v) -> bool:
    return (isinstance(v, str) and 1 <= len(v) <= TEXT_MAX and bool(v.strip())
            and len(v.splitlines()) == 1)


def _int_ok(v, key: str) -> bool:
    lo, hi = BOUNDS[key]
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def check(session: dict) -> None:
    """The merged values; raises ValueError naming the first bad one."""
    for key, fields in FIELDS.items():
        body = session.get(key)
        if not isinstance(body, dict):
            raise ValueError(f"session.{key} must be a mapping of {', '.join(fields)}")
        if not isinstance(body.get("enabled"), bool):
            raise ValueError(f"{key}.enabled must be true or false")
    for n in LEVELS:
        if not _text_ok(session["priority"].get("levels", {}).get(n)):
            raise ValueError(f"priority.levels.{n} must be one line of 1 to {TEXT_MAX} "
                             "characters")
    for k, (lo, hi) in BOUNDS.items():
        if not _int_ok(session["pacing"].get(k), k):
            raise ValueError(f"pacing.{k} must be an integer from {lo} to {hi}")


def parts(session) -> tuple[dict, dict]:
    """(priority, pacing) as they bind: an absent or unreadable field is its default,
    so a missing key is on."""
    s = session if isinstance(session, dict) else {}
    pr = s.get("priority") if isinstance(s.get("priority"), dict) else {}
    pa = s.get("pacing") if isinstance(s.get("pacing"), dict) else {}
    lv = pr.get("levels") if isinstance(pr.get("levels"), dict) else {}
    levels = {n: lv[n] if _text_ok(lv.get(n)) else PRIORITY["levels"][n] for n in LEVELS}
    pacing = {"enabled": pa.get("enabled") is not False}
    for k in BOUNDS:
        pacing[k] = pa[k] if _int_ok(pa.get(k), k) else PACING[k]
    return {"enabled": pr.get("enabled") is not False, "levels": levels}, pacing


def _label(text: str) -> str:
    return _LABEL.match(text.split(":", 1)[0]).group(0)[:LABEL_MAX].strip()


def clause(session, ttl=None, fill=None) -> str:
    """The SessionStart block: empty when both are off, else one line of at most
    BLOCK_MAX bytes opening `; `. With pacing on and `ttl` known (`1h`, `5m`), the pacing
    part ends with CLAUSE[ttl] when the whole block still fits; never cut for it (S30).
    `fill`, fill.part's `fill <word> to <Ddd HH:MM>` while the word is on, takes the
    pacing part's `fill off` (packet FW1b R6), and the tail is TAIL_FILL."""
    pr, pa = parts(session)
    on = isinstance(fill, str) and bool(fill)
    tail = TAIL_FILL if on and pa["enabled"] else TAIL
    out = []
    if pr["enabled"]:
        labels = ", ".join(f"{n} {_label(pr['levels'][n])}".rstrip() for n in LEVELS)
        out.append(f"priority: {labels}; the Next act takes the highest ready")
    if pa["enabled"]:
        out.append(f"pacing: wake in the act's last tool call, a pending helper is the wake "
                   f"(one fallback, {pa['fallback']}s+), a wait is said and cheap; "
                   f"{fill if on else 'fill off'}")
    if not out:
        return ""
    if pa["enabled"] and ttl in CLAUSE:
        named = "; " + "; ".join(out) + CLAUSE[ttl] + tail
        if len(named.encode()) <= BLOCK_MAX:
            return named
    return ("; " + "; ".join(out) + tail)[:BLOCK_MAX]


def render(session, life=None, fill=None, *, private=False, fable_used=(0, None)) -> str:
    """What `agentik session rules` prints: both parts as resolved, and with pacing on, item
    6: the prompt cache's lifetime `life`, `(ttl, why)` from `lifetime` (unknown when None).
    `fill`, fill.line's, is the last line (packet FW1b R4)."""
    pr, pa = parts(session)
    lines = []
    if pr["enabled"]:
        lines.append("priority: on (session.priority)")
        lines += [f"  {n} {pr['levels'][n]}" for n in LEVELS]
        lines += [f"  - {r}" for r in RULES]
        lines += [f"  - {b}" for b in BUGS]
        lines.append(f"  - {FILL}")
    else:
        lines.append("priority: off (session.priority.enabled is false)")
    if pa["enabled"]:
        lines.append(f"pacing: on (session.pacing: fallback {pa['fallback']} s, "
                     f"waiting {pa['waiting']}, meter line {pa['meter_line_minutes']} min)")
        lines += [f"  {i}. " + p.format(**pa) for i, p in enumerate(PACE, 1)]
        ttl, why = life if isinstance(life, tuple) and len(life) == 2 else (None, UNKNOWN)
        ttl = ttl if ttl in LIFETIME else None
        lines.append(f"  {len(PACE) + 1}. " + LIFETIME[ttl].format(
            why=why, warm=WARM.get(ttl), warm1h=WARM["1h"], fallback=pa["fallback"]))
        if _mix_on(session):
            lines.append(f"  {len(PACE) + 2}. " + MIX_ITEM)
    else:
        lines.append("pacing: off (session.pacing.enabled is false)")
    work = PRIVATE_WORK + " For a checkpoint, " + PRIVATE_STEPS + "." if private else WORK
    lines += [work, MESSAGES, BOUND]
    lines.append(house_line(session))
    lines.append(fable_line(session, *fable_used))
    if isinstance(fill, str):                  # packet FW1b R4: fill.line's, the last line
        lines.append(fill)
    return "\n".join(lines) + "\n"


def handoff_steps(env) -> str:
    """The steps of a Codex handoff that work in this environment. `status`, its lines in the
    hook's context and `rules` all take them from here."""
    from .config import PRIVATE_MARK
    if env.get(PRIVATE_MARK):
        return PRIVATE_STEPS
    return HANDOFF_STEPS if env.get(CODEX_CHAIN) else HANDOFF_ALONE


def render_codex(session, confidence, env) -> str:
    """What `agentik session rules` prints on a Codex host: the levels as resolved, then one
    line for each part. `confidence` is resolver.confidence's percent; None names no number.
    `env` chooses the handoff's steps."""
    pr, _ = parts(session)
    if pr["enabled"]:
        lines = ["priority: an item gets its level when filed; the highest ready goes first"]
        lines += [f"  {n} {pr['levels'][n]}" for n in LEVELS]
    else:
        lines = ["priority: off (session.priority.enabled is false)"]
    sure = "confident" if confidence is None else f"at least {confidence}% sure"
    from .config import PRIVATE_MARK
    work = PRIVATE_WORK if env.get(PRIVATE_MARK) else WORK
    lines += [work, MESSAGES, WAITS, CONFIDENCE.format(sure=sure),
              HANDOFF.format(steps=handoff_steps(env))]
    return "\n".join(lines) + "\n"


def house_line(session) -> str:
    """Packet ux-answers-hooks R1: the house rules' state and why, as resolved; a section with
    none (a resolve that failed, an old file) reads as on, which is what the hook holds."""
    s = session if isinstance(session, dict) else {}
    state = "off" if s.get("house_rules") == "off" else "on"
    why = s.get("house_rules_source")
    why = why if isinstance(why, str) and why else "the default"
    return (f"house rules: {state} ({why}): the Workflow denial and the rule that a helper "
            "runs at or below its session's model family")


def fable_count(used, top, chain=None, alone=None) -> str:
    """`1 of 2 used`, and whose count it is: a chain's (hooks.fable_used), or, from a shell that
    is not the session's own, the session `alone`'s with no chain known; "" is no session, and
    no count (hooks.fable_seen)."""
    if alone == "":
        return f"at most {top}, no count shown since this shell is in no session"
    if alone is not None:
        return (fable_count(used, top) + ("" if used is None else f" by session {alone[:8]} alone")
                + ", a chain's count is not shown")
    return ("count not read" if used is None else f"{used} of {top} used") + (
        f" today by chain {chain}" if chain and used is not None else "")


def fable_line(session, used, chain=None, alone=None) -> str:
    """Row s2-fable-reviews-under-opus: `helpers.fable` and `helpers.fable_max` as resolved,
    the count used (None: not read) by this session, or today by the `chain` it is in (`alone`:
    fable_count's), and who sets them. A section with none reads as off and 2, which is what
    the hook holds; with the house rules off neither is held, and the line says so."""
    s = session if isinstance(session, dict) else {}
    h = s.get("helpers") if isinstance(s.get("helpers"), dict) else {}
    state = "review" if h.get("fable") == "review" else "off"
    top = h.get("fable_max")
    top = top if isinstance(top, int) and not isinstance(top, bool) and top >= 0 else 2
    why = s.get("helpers_fable_source")
    why = why if isinstance(why, str) and why else "the default"
    n = fable_count(used, top, chain, alone)
    if s.get("house_rules") == "off":
        return (f"fable helpers: {state}, {n} ({why}): the house rules are off, so a Fable "
                "helper starts unchecked and uncounted, whatever helpers.fable says")
    what = ("a session of a lower family may start a Fable helper only as a read-only "
            "reviewer" if state == "review" else
            "a Fable helper starts only under a Fable session")
    return (f"fable helpers: {state}, {n} ({why}): {what}; only the user file and the "
            "session's profile set helpers.fable and helpers.fable_max, a repository's "
            "file cannot")


def fable_told(session, used) -> bool:
    """Whether `status` prints fable_line: a layer states one of the two keys (resolver puts both
    in the section then, and neither otherwise), or a Fable helper has been counted. At the
    shipped default with no count, or one not read, the line tells nothing and `status` is as it
    was before the row; `rules` prints it always."""
    h = session.get("helpers") if isinstance(session, dict) else None
    return isinstance(h, dict) and ("fable" in h or "fable_max" in h) or bool(used)


def _truthy(v) -> bool:
    return isinstance(v, str) and v.strip().lower() in ("1", "true", "yes", "on")


def _small(path: Path, cap: int = SETTINGS_MAX):
    """A regular file's text of at most `cap` bytes, else None: opened non-blocking, so a
    FIFO there never hangs a hook, as admission.read_band reads band.json (fix round F5)."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > cap:
            return None
        chunks, n = [], 0
        while n <= cap:
            b = os.read(fd, cap + 1 - n)
            if not b:
                break
            chunks.append(b)
            n += len(b)
    except OSError:
        return None
    finally:
        os.close(fd)
    if n > cap:
        return None
    try:
        return b"".join(chunks).decode("utf-8")
    except UnicodeDecodeError:
        return None


def _settings(env, cwd) -> list:
    """`[(scope, doc)]` for the local, project, then user settings that read as one JSON
    object. The user's are under CLAUDE_CONFIG_DIR when it is set, else ~/.claude (fix
    round F4); each file is read by `_small` (F5)."""
    moved = env.get("CLAUDE_CONFIG_DIR")
    user = (Path(moved).expanduser() if moved
            else Path(env.get("HOME") or Path.home()) / ".claude")
    here = [] if cwd is None else [("local", Path(cwd) / ".claude" / "settings.local.json"),
                                   ("project", Path(cwd) / ".claude" / "settings.json")]
    out = []
    for scope, path in [*here, ("user", user / "settings.json")]:
        try:
            doc = json.loads(_small(path) or "")
        except (ValueError, RecursionError):
            continue
        if isinstance(doc, dict):
            out.append((scope, doc))
    return out


def _setting(docs: list):
    """`promptCacheTtl`, the first in `docs`: (ttl, why) or None. A value but `5m` or `1h`
    is skipped, as Claude Code ignores it."""
    for scope, doc in docs:
        if doc.get("promptCacheTtl") in TTLS:
            return doc["promptCacheTtl"], f"promptCacheTtl, {scope} settings"
    return None


def _keyed(env, docs: list):
    """Why the default may not be a subscription's: an API key, an `apiKeyHelper` or a
    gateway base URL (the fix round's observation); None when none is in play."""
    for var in KEYED:
        if env.get(var):
            return f"{var} is set"
    for scope, doc in docs:
        if doc.get("apiKeyHelper"):
            return f"apiKeyHelper, {scope} settings"
    return None


def _percent(v):
    ok = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    return v if ok else None


def _instant(v):
    try:
        t = datetime.fromisoformat(v) if isinstance(v, str) else None
    except ValueError:
        return None
    return t if t is not None and t.tzinfo is not None else None


def lifetime(env, cwd, band=None, now=None) -> tuple:
    """The main conversation's prompt-cache lifetime, `(ttl, why)`. `off` when
    DISABLE_PROMPT_CACHING or a per-model form is set (fix round F3); else Claude Code's
    order: FORCE_PROMPT_CACHING_5M; CLAUDE_CODE_PROMPT_CACHE_TTL; the `promptCacheTtl`
    setting; ENABLE_PROMPT_CACHING_1H; then the default: 5m on a cloud provider; unknown
    with an API key, an apiKeyHelper or a gateway base URL in play; else band.json's
    five-hour reading while its reset is ahead: 5m past plan usage (5h or 7d at PLAN or
    more), 1h within it. An entry whose `window` is `none` reads its seven-day reading the
    same way, its reset the week's (packet S43), as does a `five_hour` entry with no five-hour
    figure, no ceiling and the week's bound, its reset the week's too (packet S51). `(None, UNKNOWN)` when nothing says. The
    project's settings are under CLAUDE_PROJECT_DIR, which Claude's `cd` never moves; under
    `cwd` only when it is unset (fix round F1)."""
    cwd = env.get("CLAUDE_PROJECT_DIR") or cwd
    for k in [DISABLE, *sorted(k for k in env if k.startswith(DISABLE + "_"))]:
        if _truthy(env.get(k)):
            return "off", k
    if _truthy(env.get(FORCE_5M)):
        return "5m", FORCE_5M
    if env.get(TTL_VAR) in TTLS:
        return env[TTL_VAR], TTL_VAR
    docs = _settings(env, cwd)
    found = _setting(docs)
    if found:
        return found
    if _truthy(env.get(ENABLE_1H)):
        return "1h", ENABLE_1H
    if any(_truthy(env.get(k)) for k in CLOUD):
        return "5m", "a cloud provider"
    keyed = _keyed(env, docs)
    if keyed:
        return None, keyed
    b = band if isinstance(band, dict) else {}
    p, p7, resets = _percent(b.get("P")), _percent(b.get("P7")), _instant(b.get("resetsAt"))
    if b.get("window") == "none" or (b.get("window") == "five_hour" and p is None and b.get("ceiling") is None
                                    and b.get("bound") == "seven_day"):
        if p7 is None or resets is None or resets <= (now or datetime.now(timezone.utc)):
            return None, UNKNOWN
        return ("5m", f"past plan usage, 7d {p7:g}%") if p7 >= PLAN else ("1h", f"within plan usage, 7d {p7:g}%")
    if p is None or resets is None or resets <= (now or datetime.now(timezone.utc)):
        return None, UNKNOWN
    if p >= PLAN:
        return "5m", f"past plan usage, 5h {p:g}%"
    if p7 is not None and p7 >= PLAN:
        return "5m", f"past plan usage, 7d {p7:g}%"
    return "1h", f"within plan usage, 5h {p:g}%"


def hint(ttl, why) -> str | None:
    """The prompt hook's line for a known lifetime; None when it is not known. The reason
    goes in without its usage figure (row ux14 R1): the meter's line gives that, and the
    hook prints this line only when the lifetime or its bound changes."""
    return (HINT[ttl].format(why=_FIGURE.sub("", str(why)), warm=WARM.get(ttl))
            if ttl in HINT else None)


def handover_listed(text: str) -> bool:
    """True when the charter's `## Handover` section holds a HANDOVER line."""
    inside = False
    for line in text.splitlines():
        if line.startswith("## "):
            inside = line.rstrip() == "## Handover"
        elif inside and line.startswith(HANDOVER):
            return True
    return False


# ---- session.admission (packet S26 ruling 3): the admission verdict's knobs ----
# Read field by field with defaults, as `parts` reads priority and pacing: an absent or
# unreadable field is its default. The seeds stand in for the fit until 20 intervals exist
# (design/admission-r1.md §3.2; reversible, replaced by P3).
ADMISSION = {"mode": "observe", "ceiling": 97, "margin": 3, "ceiling_7d": 97,
             "seeds": {"a": 0.10, "b": {"opus": 0.15, "sonnet": 0.05, "haiku": 0.02,
                                        "fable": 0.25, "other": 0.15}, "life": 15}}
# (low, high, low included): a percent, a margin, points a minute, minutes of life.
ADMISSION_BOUNDS = {"ceiling": (0, 100, False), "margin": (0, 100, True),
                    "ceiling_7d": (0, 100, False), "a": (0, 10, True), "b": (0, 10, True),
                    "life": (0, 300, False)}
ENFORCE = "session.admission.mode: enforce is not built yet (S27a); read as observe"
# The window mode's override (packet S42). A slot is a login's weekly reset, weekday and
# minute: spelled to load as a key of the YAML subset, which admits no space or colon.
WINDOW_MODES = ("auto", "five_hour", "none")
_SLOT = re.compile(r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)-(?:[01]\d|2[0-3])[0-5]\dZ\Z")


def _window_override(ad: dict, notes: list | None) -> dict:
    """{window, windows} as far as each is set and readable; each unreadable part is one
    note and reads as unset, so the rule decides."""
    out, bad = {}, []
    w = ad.get("window")
    if isinstance(w, str) and w in WINDOW_MODES:
        if w != "auto":
            out["window"] = w
    elif w is not None:
        # ss4 R1: the value is a layer file's text (a mis-indented `ntfy_topic` line among
        # them), so the note says what the key takes and never what it holds
        bad.append("session.admission.window: is not auto, five_hour or none; read as auto")
    by = ad.get("windows")
    if isinstance(by, dict):
        good = {k: v for k, v in by.items() if isinstance(k, str) and _SLOT.match(k)
                and isinstance(v, str) and v in WINDOW_MODES}
        if good:
            out["windows"] = good
        # ss4 R6: a key is the file's text, so only one shaped as a slot (which cannot hold
        # a secret) is named
        bad += ["session.admission.windows: "
                + (repr(k) if isinstance(k, str) and _SLOT.match(k) else "a key (withheld)")
                + " is not a slot like Wed-1500Z with auto, five_hour or none; ignored"
                for k in by if k not in good]
    elif by is not None:
        bad.append("session.admission.windows: not a mapping; ignored")
    if notes is not None:
        notes.extend(bad)
    return out


def _real(v, key: str) -> bool:
    lo, hi, closed = ADMISSION_BOUNDS[key]
    try:                                  # an int past a float's range is unreadable (S53 F1)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(float(v)):
            return False
    except OverflowError:
        return False
    return (v >= lo if closed else v > lo) and v <= hi and not (key == "margin" and v >= hi)


def admission(session, notes: list | None = None) -> dict:
    """`session.admission` as it binds: `mode` is always `observe` in S26 (`enforce` is
    refused, one note in `notes`, and read as `observe`); every other field is its value
    when in bounds, else its default; `window` and `windows` are there only when set."""
    s = session if isinstance(session, dict) else {}
    ad = s.get("admission") if isinstance(s.get("admission"), dict) else {}
    sd = ad.get("seeds") if isinstance(ad.get("seeds"), dict) else {}
    bd = sd.get("b") if isinstance(sd.get("b"), dict) else {}
    if ad.get("mode") == "enforce" and notes is not None:
        notes.append(ENFORCE)
    out = {"mode": "observe"}
    for k in ("ceiling", "margin", "ceiling_7d"):
        out[k] = ad[k] if _real(ad.get(k), k) else ADMISSION[k]
    seeds = ADMISSION["seeds"]
    out["seeds"] = {
        "a": sd["a"] if _real(sd.get("a"), "a") else seeds["a"],
        "b": {f: bd[f] if _real(bd.get(f), "b") else v for f, v in seeds["b"].items()},
        "life": sd["life"] if _real(sd.get("life"), "life") else seeds["life"]}
    return {**out, **_window_override(ad, notes)}


# ---- session.admission.mix (packet S53 ruling 1): the week's spend shares, advice only ----
# Off unless `shares` names at least one family with a positive number. Prices are USD per
# million tokens, one row a family, its newest model's: the pricing page of
# platform.claude.com, read 2026-11-12, for Fable 5.2, Opus 5.5, Sonnet 5.5 and Haiku 5.5
# (prompts up to 100,000 tokens) (packet h4 R4). cache_write defaults to 1.25 times the
# input price for every family, cache_read to the family's MIX_READ times it, so a user's
# `input` scales that family's cache prices and a given cache price wins.
MIX_FAMILIES = ("fable", "opus", "sonnet", "haiku")
MIX_PRICES = {"fable": (8.0, 40.0), "opus": (4.0, 20.0), "sonnet": (2.0, 10.0),
              "haiku": (0.10, 0.50)}
MIX_WRITE = 1.25
MIX_READ = {"fable": 0.025, "opus": 0.05, "sonnet": 0.05, "haiku": 0.1}
# The weekly meter's points for a dollar of this table, against Opus's: 2.41 to 2.47, 2026-11-28.
MIX_WEIGHTS = {"fable": 2.45}
MIX_CAP, MIX_RESETS_MAX = 50, 99


def _positive(v) -> bool:
    """A number in (0, 1e6]; one that overflows a float is not (S53 F1)."""
    try:
        return (isinstance(v, (int, float)) and not isinstance(v, bool)
                and math.isfinite(float(v)) and 0 < v <= 1e6)
    except OverflowError:
        return False


def _zoned(v):
    """An ISO time with its zone, as given; else None."""
    if not isinstance(v, str) or len(v) > 64:
        return None
    try:
        t = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    return v if t.tzinfo is not None else None


def _mix_on(session) -> bool:
    """Whether `session.admission.mix` is on, for `render`; False on any malformed value."""
    try:
        ad = session.get("admission") if isinstance(session, dict) else None
        return mix(ad.get("mix") if isinstance(ad, dict) else None) is not None
    except Exception:  # noqa: BLE001 - render never raises on a malformed mix (S53 F1)
        return False


def mix(m) -> dict | None:
    """`admission.mix` as it binds: None (off) without a readable `shares`; else shares, the
    Fable cap (points of the week, (0, 100]), the resets in hand, `until` and the prices,
    each field its default when absent or unreadable."""
    if not isinstance(m, dict) or not isinstance(m.get("shares"), dict):
        return None
    shares = {f: m["shares"][f] for f in MIX_FAMILIES if _positive(m["shares"].get(f))}
    if not shares:
        return None
    cap = m.get("fable_cap")
    cap = cap if _positive(cap) and cap <= 100 else MIX_CAP
    n = m.get("resets")
    n = n if isinstance(n, int) and not isinstance(n, bool) and 0 <= n <= MIX_RESETS_MAX else 0
    given = m.get("prices") if isinstance(m.get("prices"), dict) else {}
    prices = {}
    for f, (i, o) in MIX_PRICES.items():
        g = given.get(f) if isinstance(given.get(f), dict) else {}
        i = g["input"] if _positive(g.get("input")) else i
        p = {"input": i, "output": g["output"] if _positive(g.get("output")) else o}
        for k, x in (("cache_write", MIX_WRITE), ("cache_read", MIX_READ[f])):
            p[k] = g[k] if _positive(g.get(k)) else round(x * i, 6)
        prices[f] = p
    w = m.get("weights") if isinstance(m.get("weights"), dict) else {}
    weights = {f: w[f] if _positive(w.get(f)) else MIX_WEIGHTS.get(f, 1) for f in MIX_FAMILIES}
    return {"shares": shares, "fable_cap": cap, "resets": n, "until": _zoned(m.get("until")),
            "prices": prices, "weights": weights}
