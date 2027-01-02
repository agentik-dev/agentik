"""agentik-session: verbs, argument parsing, and all the printing.

Every sys.exit lives in this module; everything below it returns values.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import signal
import sys
import time
from pathlib import Path
from typing import NoReturn

from . import (admission, charter, doctor, gitinfo, guardproc, harness, hooks, install, instructionguard,
               ledger, measure, meter, mod, plug, pretool, records, resolver,
               rules,
               sessionconfig, shown, store, tiers)
from . import headroom
from . import state as statefile
from . import SEMVER
from .yamlsubset import dump
from .sessionconfig import (IN_SESSION_EQUIVALENT, LAUNCH_ONLY, LIVE,
                            SETTABLE, SessionConfig)
from agentik_runner import launch
from agentik_term import term


_UX_FLAGS = frozenset(("--plain", "--color", "--no-color", "--ascii", "--accessible", "--no-input"))
_ACTIVE_FLAGS: dict | None = None


def _make_term(flags: dict | None = None, env=None, out=None, err=None) -> term.Term:
    f = flags or {}
    e = os.environ if env is None else env
    return term.Term(
        no_color=bool(f.get("no_color", False)),
        env=e,
        out=sys.stdout if out is None else out,
        err=sys.stderr if err is None else err,
        plain=bool(f.get("plain", False)),
        force_color=bool(f.get("force_color", False)),
        ascii_mode=bool(f.get("ascii_mode", False)),
        accessible=bool(f.get("accessible", False)),
    )


def _ux_term(args=None) -> term.Term:
    flags = getattr(args, "_ux_flags", None) if args is not None else None
    if flags is None:
        flags = _ACTIVE_FLAGS
    return _make_term(flags)


def _split_ux_argv(raw: list[str], env=None) -> tuple[dict, list[str]]:
    e = os.environ if env is None else env
    if "--" in raw:
        cut = raw.index("--")
        head, tail = raw[:cut], raw[cut:]
    else:
        head, tail = list(raw), []
    flags, _ = term.parse_global_flags(head, env=e)
    rest_head = []
    for arg in head:
        name = arg.split("=", 1)[0] if arg.startswith("--") and "=" in arg else arg
        if name in _UX_FLAGS:
            continue
        rest_head.append(arg)
    return flags, rest_head + tail


def _die(msg: str, code: int = 1, fix: str = "") -> NoReturn:
    if code == 2:
        if "\n" in msg:
            head, rest = msg.split("\n", 1)
            _ux_term().refusal_card(label="error", state=head, fix=fix, next_command=bool(fix))
            print(rest, file=sys.stderr)
        else:
            _ux_term().refusal_card(label="error", state=msg, fix=fix, next_command=bool(fix))
    else:
        print(f"error: {msg}", file=sys.stderr)
        if fix:
            print(f"    {fix}", file=sys.stderr)
    raise SystemExit(code)


def cmd_budget(args) -> int:
    cfg, zone = hooks.state()
    cadence = (cfg.checkpoint or {}).get(zone, 0)
    print(f"zone       {zone}")
    print(f"posture    {cfg.posture}")
    print("cadence    " + (f"checkpoint every {cadence} prompts" if cadence
                           else "no checkpoint nudge in this zone"))
    for z, n in sorted((cfg.checkpoint or {}).items()):
        print(f"           {z:<10} every {n}")
    return 0


def _capture_count(text: str) -> int:
    try:
        n = int(text)
    except ValueError:
        n = 0
    if not 1 <= n <= hooks.CAPTURE_MAX:
        raise argparse.ArgumentTypeError(f"a count of 1 to {hooks.CAPTURE_MAX}")
    return n


def cmd_capture(args) -> int:
    """Packet hw4-run-is-a-helper P6: `hook capture <event> [--count N]` sets the mark in this
    session's state folder ($CLAUDE_CODE_SESSION_ID); `--show` lists the captures and marks."""
    sdir = hooks._session_dir(None, os.environ)
    if sdir is None:
        print("capture: no session: CLAUDE_CODE_SESSION_ID names none", file=sys.stderr)
        return 1
    if args.show:
        names, marks = hooks.captures(sdir)
        where = sdir / hooks.CAPTURES
        for name in names:
            print(f"{where / name}  {(where / name).stat().st_size} bytes")
        for event, left in sorted(marks.items()):
            print(f"capture mark: {event}: {left} left")
        if not names and not marks:
            print("capture: no capture in this session")
        return 0
    if args.target is None:
        print("capture: name SubagentStop or PostToolUse, or --show", file=sys.stderr)
        return 2
    p = hooks.capture_mark(sdir, args.target, args.count)
    print(f"capture: the next {args.count} {args.target} payload"
          f"{'' if args.count == 1 else 's'} of this session go to {p.parent}")
    return 0


def cmd_hook(args) -> int:
    """The hook, and last the row of what it did (S49 Amendment 1): `code` is what this process
    will exit with, whichever way the handler leaves. A KeyboardInterrupt dies by the signal, so
    it has no row. Nothing after the row but the handlers put back and the interpreter's
    teardown, which record_hook's flush keeps from moving the exit.
    Packet hk1 R1, for a call the shim measures: SIGTERM writes the row with exit 143 and exits
    143; the hook's own deadline (harness.deadline, half a second inside its wall) writes it with
    exit 124 and exits 0 with nothing printed, so the call passes as an engine's cut lets it.
    Row s2-hook-timeout-fail-closed: a PreToolUse hook takes none of this. Its guard runs in a
    process of its own, and the one that holds its deadline answers the host, writes the row and
    takes the TERM (pretool.run); the runner starts the two before this module is imported, and a
    hook reached another way starts them here.
    Both leave by `os._exit`, so nothing buffered is printed and no teardown runs; `done`, set
    before the row of a hook that ended, keeps a late signal from writing a second one.
    Review 1's F2: the handlers stay in place until that row is written, so a TERM as the hook
    ends meets a handler that has seen `done` and returns: the row is the cut's or the finished
    one, once, never none.
    Packet rr5a, review 1's F1: the records resolver asked inside the hook ends its child by the
    hook's own deadline less its margin, and a cut kills any child still alive."""
    if getattr(args, "host", None) == "codex":
        if args.event in harness.PRE_TOOL:
            if guardproc.held():
                return _codex_guard()
            return pretool.run(_codex_guard, harness.take_t0(os.environ),
                               harness.deadline(args.event), args.event)
        from . import codex_hooks
        return codex_hooks.dispatch(args.event)
    if args.event == "capture":     # hw4 P6: a verb, not an event: no hook row
        return cmd_capture(args)
    t0 = harness.take_t0(os.environ)
    if args.event in harness.PRE_TOOL:
        if guardproc.held():
            return _guard(args.event)
        return pretool.run(lambda: _guard(args.event), t0, harness.deadline(args.event), args.event)
    code = 1                        # an uncaught exception's exit
    done = []
    # Review 1's F3: armed only for the start record_hook takes (19 digits); an empty or
    # malformed one (the shim exports "" when `date` fails) arms nothing.
    left = harness.remaining(args.event, t0)
    if harness.measured(t0):
        shown.started(t0)           # line-shown: the host's limit runs from the shim's start
    armed = _arm_cut(t0, args.event, done, left) if harness.measured(t0) else None
    records.within(time.monotonic() + left)
    try:
        code = hooks.dispatch(args.event)
        return code
    except SystemExit as e:
        code = harness.exit_status(e.code)
        raise
    except KeyboardInterrupt:
        code = None
        raise
    finally:
        done.append(True)
        records.within(None)
        harness.record_hook(t0, args.event, code, os.environ)
        _disarm_cut(armed)


def _codex_guard() -> int:
    try:
        from .codex_hooks import dispatch
    except Exception:
        return pretool.unavailable()
    return dispatch("PreToolUse")


def _guard(event) -> int:
    """A PreToolUse's guards, in the process that runs them."""
    records.within(pretool.END[0])
    try:
        return hooks.dispatch(event)
    finally:
        records.within(None)


def _arm_cut(t0, event, done, left):
    """hk1 R1: the SIGTERM handler and the deadline's timer, `left` seconds from now; the
    handlers they replace, or None when they cannot be set (not the main thread, no timer): a
    failure arms nothing."""
    def cut(row, leave):
        def handler(signum, frame):
            if done:                # the hook ended: its own row is written or being written
                return
            done.append(True)
            try:
                try:
                    signal.setitimer(signal.ITIMER_REAL, 0)
                except Exception:   # noqa: BLE001 - a cut never raises
                    pass
                records.kill_live()     # rr5a F1: no resolver's group outlives the hook
                harness.record_hook(t0, event, row, os.environ, flush=False)
            finally:
                os._exit(leave)
        return handler
    try:
        old = (signal.signal(signal.SIGTERM, cut(harness.CUT_TERM, harness.CUT_TERM)),
               signal.signal(signal.SIGALRM, cut(harness.CUT_DEADLINE, 0)))
    except Exception:               # noqa: BLE001 - a measure never fails a hook
        return None
    try:
        signal.setitimer(signal.ITIMER_REAL, left)
    except Exception:               # noqa: BLE001 - no timer: TERM alone is armed
        pass
    return old


def _disarm_cut(old) -> None:
    """The timer stopped and the two handlers put back; never raises."""
    if old is None:
        return
    try:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGTERM, old[0])
        signal.signal(signal.SIGALRM, old[1])
    except Exception:               # noqa: BLE001 - a measure never fails a hook
        pass



# --- session configurations -------------------------------------------------

def _nonempty_path(v: str) -> str:
    if not v:
        raise argparse.ArgumentTypeError("a path is wanted, not an empty word")
    return v


def _positive_int(v: str) -> int:
    if not v.strip().isdigit() or int(v) <= 0:
        raise argparse.ArgumentTypeError(f"{v!r} is not a positive integer")
    return int(v)


def _line_age(v: str) -> int:
    from . import stranded
    s = stranded.seconds(v)
    if s is None:
        raise argparse.ArgumentTypeError(f"{v[:20]!r} is no age: up to nine digits and one of "
                                         "s, m, h, d, as 90m or 3d")
    return s


def _on_line(args, flag: str) -> bool:
    """claude's arguments name `flag` (`--model x` or `--model=x`)."""
    return any(str(a) == flag or str(a).startswith(flag + "=") for a in args or ())


def profile_flags(model, effort, args) -> list:
    """mt1 R7: the profile's `--model` and `--effort` for a start whose claude arguments
    name no `--model`; one on the line wins, and with it the profile passes neither."""
    if _on_line(args, "--model"):
        return []
    out = ["--model", model] if model else []
    if effort and not _on_line(args, "--effort"):
        out += ["--effort", effort]
    return out


# The profiles whose description says they respawn: a start of one that no launcher holds says so.
RESPAWNS = ("orchestrator", "orchestrator-opus")
REPORT_DAYS = 7              # `report`'s window with no --since and no --all (packet ux10, R1)


def start_prompt(cwd, env) -> str:
    """Packet rs2-start-launcher, settled point 5: the resolved `run.prompt`, which each
    restart of a launched start sends. Raises resolver.ResolveError."""
    from . import chain
    r = resolver.resolve(cwd, chain._GUARD_SESSION, env,     # st1 C4: as its chain
                         profile=env.get("CLAUDE_SESSION_PROFILE") or None, overlay={},
                         chain=True)
    return r.sections["session"]["run"]["prompt"]


def no_launcher(args, cfg, env) -> str | None:
    """Packet rs2-start-launcher R3: why no launcher holds this start, or None, in the order
    of the packet's settled point 1. `env` is this process's, with the started profile's
    name. A dry run skips the terminal check alone. Makes nothing and refuses nothing.
    With None, `args.run_prompt` is the `run.prompt` judged here, the one read of it (Z4):
    a restart sends that value."""
    from . import chain, security
    if args.no_launcher:
        return "--no-launcher"
    if cfg.lane != "seat":
        return f"the profile runs on the {cfg.lane} lane"
    if not statefile.main_sitting(env):
        return "this is no main sitting: a helper's, a started or a relay sitting"
    why = chain.refusal(args.claude_args, env)     # the person's alone, never launch.build's
    if why:
        return why.split("; run akt ", 1)[0]       # `akt` would meet the same refusal here
    if not args.dry_run and not chain.on_tty():
        return "stdin or stdout is not a terminal"
    cwd = os.getcwd()
    name = chain.default_name(cwd, env)
    if not hooks.CHAIN_RE.match(name):
        return f"the chain name {name[:80]!r} is refused"
    why = security.held(resolver.state_dir(env), name)
    if why:
        return why
    try:
        chain.run_guards(cwd, env, {})
        args.run_prompt = prompt = start_prompt(cwd, env)
    except (resolver.ResolveError, OSError) as e:
        return str(e)
    if prompt.startswith("-") or chain.refusal([prompt], env, where=False):
        return "run.prompt, which a restart sends, reads as an option or holds /compact"
    return None


def _exec_start(args, cfg, l, child, why) -> int:
    """A start that no launcher holds, for the reason `why`, found by `no_launcher` or by
    the chain before its first spawn (Z2): the warning, then claude in this process's place
    at depth `child`, or with `-n` its command."""
    from . import chain
    l.env[launch.DEPTH_VAR] = str(child)        # a launched start sets none (settled point 3)
    if cfg.name in RESPAWNS and not args.no_launcher and not chain.prints(args.claude_args):
        print("warning: no launcher holds this start, so a RESPAWN close will not restart "
              f"the sitting; the launcher's reason: {why}", file=sys.stderr)
    if args.dry_run:
        print(l.shell_preview())
        return 0
    sessionconfig.set_active(cfg.name)
    launch.exec_launch(l)
    return 0            # not reached


def _launch_start(args, cfg, l, own, turns, env, child) -> int:
    """Packet rs2-start-launcher R2, R3 and R5: the start under its launcher, or with `-n`
    its first command. A restart sends `own` (launch.build's options, which end at the value
    of `--name`), `run.prompt`, the person's arguments less their positional words, then
    `turns`. A chain that cannot begin gives way to `_exec_start`, in the environment found
    here."""
    from . import chain
    cwd = os.getcwd()
    name = chain.default_name(cwd, env)
    if args.dry_run:
        print(launch.Launch(
            l.program, ["--session-id", chain.Effects().uuid(), *l.argv],
            {**l.env, "CLAUDE_SESSION_PROFILE": cfg.name, hooks.CHAIN_VAR: name}
        ).shell_preview())
        return 0
    rest = [args.run_prompt, *chain.options(args.claude_args)]
    again = ([*own, *rest, *turns],
             ["agentik", "session", "start", cfg.name, *(["--nested"] if args.nested else []),
              *turns, "--", *rest])
    found = os.environ.get("CLAUDE_SESSION_PROFILE")

    def unheld(why: str) -> int:
        if found is None:
            del os.environ["CLAUDE_SESSION_PROFILE"]
        else:
            os.environ["CLAUDE_SESSION_PROFILE"] = found
        return _exec_start(args, cfg, l, child, why)
    os.environ["CLAUDE_SESSION_PROFILE"] = cfg.name     # as security-review: the chain reads it
    sessionconfig.set_active(cfg.name)
    manual = _manual_launch(args)
    return chain.Chain(name, l.argv, resolver.state_dir(env), chain.Effects(),
                       lambda: chain.run_guards(cwd, env, {}, manual),
                       argv=["agentik", "session", *args.raw_argv],
                       names=l.env, again=again, unheld=unheld).run()


def cmd_start(args) -> int:
    try:
        _, known = resolver.load_profiles(os.environ)
        cfg = sessionconfig.from_profile(args.config, os.getcwd(), os.environ) \
            if args.config in known else None
    except resolver.ResolveError as e:
        _die(str(e), 2)
    if not cfg:
        _die(f"unknown profile {args.config!r}. Known: "              # ss4 R5
             f"{resolver.known(known, os.environ)}",
             fix="agentik session profile")
    if _on_line(args.claude_args, "--model"):           # mt1 R7: the line's model wins
        cfg.model = cfg.effort = None
    elif _on_line(args.claude_args, "--effort"):
        cfg.effort = None
    here = launch.depth(os.environ)
    if here is None:
        _die(f"{launch.DEPTH_VAR}={os.environ[launch.DEPTH_VAR]!r} is not a depth; "
             "nothing started.", 2, fix=f"unset {launch.DEPTH_VAR}")
    child = here + 1
    if child > launch.MAX_DEPTH and not args.nested:
        # A profile can also be an option value. If ambiguous, insert after the
        # verb so we never split an option from its value or cross a separator.
        given = args.start_argv
        first = given.index("start") + 1
        at = first
        if given[first:].count(args.config) == 1:
            at = given.index(args.config, first)
            if "--" in given[first:at]:
                at = first
        fix = shlex.join(["agentik", "session", *given[:at], "--nested", *given[at:]])
        reason = (f"this would start a session at depth {child} ({launch.DEPTH_VAR}="
                  f"{child - 1} here); a started session does not start another.")
        if term.clean(fix) != fix:
            _die(reason + " Add --nested after start in your original command.", 2)
        _die(reason, 2, fix=fix)
    try:
        l = launch.build(cfg, args.claude_args)
    except (launch.LaunchError, ValueError) as e:
        _die(str(e))
    own, turns = l.argv[:len(l.argv) - len(args.claude_args)], []
    if args.max_turns is not None:
        # review r6 E5: the meter's turn ceiling follows N. claude's own --max-turns works
        # in print mode only and defaults to no limit (Claude Code's "CLI reference", as of
        # 2026-10-14), so in an interactive start only the meter's ceiling and its rule apply.
        turns = ["--max-turns", str(args.max_turns)]
        l.argv += turns
        l.env[resolver.MAX_TURNS_VAR] = str(args.max_turns)
    env = {**os.environ, "CLAUDE_SESSION_PROFILE": cfg.name}
    why = no_launcher(args, cfg, env)
    for w in l.warnings:
        print(f"warning: {w}", file=sys.stderr)
    if why is None:
        return _launch_start(args, cfg, l, own, turns, env, child)
    return _exec_start(args, cfg, l, child, why)


def _fmt_value(v):
    if isinstance(v, (dict, list)):
        return json.dumps(v, sort_keys=True)
    return "-" if v is None else str(v)


def cmd_doctor(args) -> int:
    if getattr(args, "host", None) == "codex":
        from . import codex_ready
        doc = codex_ready.doctor(os.environ, os.getcwd())
        print(plug.dumps(doc) if args.json else "\n".join(f"{k}: {v}" for k, v in doc.items()))
        return 0 if doc["ok"] else 1
    t = _ux_term(args)
    try:
        rep = doctor.run()
    except doctor.NoCwd as no:     # review 2, R2-F3: one line, or the envelope's error
        d = plug.no_cwd("doctor", no.args[0])
        if args.json:
            print(plug.dumps(d))
        else:
            t.refusal_card(label="doctor", state=d["error"]["message"])
        return 2
    rc = doctor.exit_code(rep)
    if args.json:
        print(plug.dumps(rep.as_dict()))
        return rc
    show_all = bool(getattr(args, "all", False))
    more = "" if show_all or not any(c.status == "ok" for c in rep.checks) else "agentik session doctor --all"
    t.out.write(doctor.render(rep, mode=t.mode(), width=t.out.width(),
                              all_rows=show_all, more=more))
    return rc


def cmd_describe(args) -> int:
    """Packet ak5: `describe --json` and `describe config --json [KEY]`, the reads the suite's
    `agentik config` and `agentik doctor` take; one JSON object on stdout, nothing written."""
    t = _ux_term(args)
    words = list(args.words or [])
    if not args.json:
        t.refusal_card(
            label="describe",
            state="missing --json",
            fix="agentik session describe --json",
            next_command=True,
        )
        return 2
    if not words:
        print(plug.dumps(plug.describe(build_parser())))
        return 0
    if words[0] != "config" or len(words) > 2:
        t.refusal_card(
            label="describe",
            state=f"no read {' '.join(words)[:60]!r}",
            fix="agentik session describe config --json",
            next_command=True,
        )
        return 2
    try:
        cwd = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    except OSError as err:         # review 2, R2-F3
        print(plug.dumps(plug.no_cwd("config", err)))
        return 2
    d, rc = plug.config_read(cwd, os.environ, words[1] if len(words) > 1 else None)
    print(plug.dumps(d))
    return rc


def cmd_gates(args) -> int:
    """g2b: what the edit gates guard here; `gates write`, the lane's write of a gated file;
    `gates batch`, one approval for several."""
    if getattr(args, "gates_verb", None) == "batch":
        from . import gatesbatch
        return gatesbatch.gates_batch(args.manifest, args.expect, os.environ, os.getcwd(),
                                      plug.PlainOut(sys.stdout), sys.stderr)
    if getattr(args, "gates_verb", None) == "write":
        return instructionguard.gates_write(args.file, args.draft, args.expect, os.environ,
                                            os.getcwd(), plug.PlainOut(sys.stdout), sys.stderr)
    for line in instructionguard.listing(os.environ, os.getcwd()):
        print(plug.plain(line))          # n512: a path stdout cannot hold is escaped
    return 0


def cmd_guard(args) -> int:
    """g9: which guards hold where it runs, what arms each, and this session's refusals; a read
    that exits 0 whatever it finds. The reading and the drawing are `guardread.py`'s."""
    from . import guardread
    try:
        folder = os.getcwd()
    except OSError as err:         # X1: a folder that is gone, or one that cannot be read
        d = plug.no_cwd("guard", err)
        if args.json:
            print(plug.dumps(d))
        else:
            print(f"agentik-session: guard: {d['error']['message']}", file=sys.stderr)
        return 2
    d = guardread.read(folder, os.environ, sessionconfig.session_id())
    print(plug.dumps(plug.envelope("guard", d)) if args.json
          else plug.plain("\n".join(guardread.lines(d))))      # n512, the plain form
    return 0


def cmd_install_cli(args) -> int:
    """Freeze this code and write the launcher, the old name's link where ours stands, and the
    door (design/04 §3); a newer command install-cli wrote is left, unless --force (row
    up3s-session-forward R2)."""
    t = _ux_term(args)
    try:
        done = install.install(args.prefix, force=args.force)
    except (OSError, KeyError, ValueError) as e:
        t.refusal_card(label="install-cli", state=str(e))
        return 1
    if done["kept"]:     # row up3s-session-forward R2: commons' line; no link, door or prune moved
        print(f"Left {_from_home(done['launcher'], os.environ)} at {done['kept']}, newer than this "
              f"plugin's {done['version']}; --force places it.")
        return 0
    link = f"{done['link']} links to it, " if done["link"] else ""    # is1-old-name R4
    print(f"installed {done['launcher']} -> {done['tree']} ({done['version']}), {link}{done['door']}")
    for line in done["pruned"]:
        print(line)
    for line in _path_lines(os.path.dirname(done["launcher"]), os.environ):
        print(line)
    return 0


def _from_home(path, env) -> str:
    """A path as a person reads it: from `~` where it is under HOME, as commons' `shown`."""
    home = (env.get("HOME") or "").rstrip("/")
    return "~" + path[len(home):] if home and path.startswith(home + "/") else path


def _path_lines(bin_dir, env) -> list:
    """is2-first-read R2: none where `bin_dir` is on PATH; else why, then last the line that mends
    this terminal, a command that runs as printed: `$HOME/.local/bin` for the default prefix,
    the folder itself otherwise, single-quoted where double quotes would not hold it."""
    entries = [os.path.normpath(p) for p in (env.get("PATH") or "").split(os.pathsep) if p]
    if os.path.normpath(bin_dir) in entries:
        return []
    home = env.get("HOME") or ""
    if home and os.path.normpath(bin_dir) == os.path.join(os.path.abspath(home), ".local", "bin"):
        mend = 'export PATH="$HOME/.local/bin:$PATH"'
    elif any(c in bin_dir for c in '"$`\\!\n'):
        mend = f'export PATH={shlex.quote(bin_dir)}:"$PATH"'
    else:
        mend = f'export PATH="{bin_dir}:$PATH"'
    return [f"{bin_dir} is not on PATH, so this terminal does not find {install.NAME}; "
            "this line adds it:", mend]


def cmd_schedule(args) -> int:
    """`agentik session schedule [--json]` (packet sq3-schedule): advice, a read that exits 0;
    the gathering and the drawing are `schedule.py`'s."""
    from datetime import datetime
    from . import schedule
    d = schedule.gather(os.environ, schedule.now(), datetime.now().astimezone().tzinfo)
    print(plug.dumps(d) if args.json else "\n".join(schedule.lines(d)))
    return 0


def cmd_resume(args) -> int:
    from . import gate, resume
    try:
        doc = resume.inspect(os.environ, os.getcwd(), args.handoff, args.pending_gate,
                             report=args.record)
    except (gate.GateError, OSError, ValueError, RuntimeError) as e:
        if args.json:
            print(plug.dumps({"ok": False, "error": str(e)}))
            return 1
        _die(f"resume: {e}")
    print(plug.dumps({"ok": True, **doc}) if args.json else "\n".join(resume.lines(doc)))
    return 0


def cmd_status(args) -> int:
    """The session's meter: one line, or meter.json with --json; then the band, the spend mix
    and the admission's mode, which the prompt line no longer says (pl1 R3), and last, in a
    session that keeps the sitting discipline, the `launch:` line: the room left to the line and
    each helper out with its expected end (nw4 R10). `--all` (packet su4, R3): every open
    sitting, one line each, or `agentik.session.sittings/1`."""
    env = os.environ
    host = getattr(args, "host", None)
    if getattr(args, "all", False):
        from . import codex_chain
        now = time.time()
        rows = [] if host == "codex" else hooks.sittings(env, now)
        if host != "claude":
            rows.extend(codex_chain.sittings(env, now, observations=host == "codex" and args.json))
            rows.sort(key=lambda r: r["at"], reverse=True)
        if args.json:
            print(plug.dumps(plug.envelope("sittings", {"sittings": rows})))
        elif rows:
            for row in rows:
                prefix = "codex " if row.get("host") == "codex" else ""
                print(prefix + hooks.sittings_lines([row])[0])
        else:
            print("no open sitting")
        return 0
    if host == "codex" or (host is None and _in_codex(env)):
        if getattr(args, "transcript", None):
            _die("status --transcript needs --host claude", 2)
        return _status_codex(args)

    def warned(sdir) -> dict:              # pf1 F3: the resolved file's warning, where set
        w = hooks._regular_json(sdir / "resolved.json").get("profile_warning")   # in READERS
        return {"profile_warning": w} if isinstance(w, str) and w else {}
    state = resolver.state_dir(env)
    if args.transcript:
        stem = os.path.splitext(os.path.basename(args.transcript))[0]
        sdir = resolver.session_dir(state, stem)
        limits = meter.limits_for(sdir, env)
        m = meter.parse(args.transcript, {}, limits)
        if m is None:
            _die(f"transcript unreadable: {args.transcript}", 2)
        d = {**m.as_dict(), "launched": _launched(sdir, env), **warned(sdir)}
    else:
        sid = sessionconfig.session_id() or resolver.newest_session(state)
        sdir = resolver.session_dir(state, sid) if sid else None
        d = meter.load(sdir) if sdir else None
        if not d:
            print("no meter for this session: PostToolUse has not run (see "
                  "`agentik session doctor`)", file=sys.stderr)
            return 2
        d = {**d, "launched": _launched(sdir, env), **warned(sdir)}   # ss3 R2; pf1 F3
        band = admission.session_band(admission.read_band(env), sid)   # S44: the band, from band.json
        if args.json and admission.draws_week(band):   # pl1 review 1 F1: S51's week line too
            d = {**d, "band": {"window": band["window"]}}   # under `band`: the meter's own `window` is its context
        facts = _admission_facts(band)          # pl1 R3: what left the prompt line
        if args.json and facts:
            d = {**d, "admission": facts}
        from . import chain
        now = time.time()
        hb = chain.held_by(state, env.get(hooks.CHAIN_VAR) or "", sid, now)
        if args.json and hb:                    # nw6 R2: the helpers' hold, as fields
            d = {**d, "respawn_held": {**hb, "line": chain.held_words(hb, now=now)}}
        if not args.json:
            if d.get("profile_warning"):        # pf1 F3: first on the plain road
                print(d["profile_warning"])
            print(headroom.with_warning(_role_line(d), env))
            print(f"measure: {measure.line(sdir)}")   # the engine's figure beside it (mod-r1 S2)
            print(f"model: {mod.model_line(d, measure.load(sdir))}")   # S41: the band's facts
            print(f"mod: {mod.line(sdir)}")     # the band's module, seen or not (mod-r1 §4)
            section = hooks._regular_json(sdir / "resolved.json").get("session")
            seen = hooks.fable_seen(sdir, env)   # row s2-fable-reviews-under-opus
            if rules.fable_told(section, seen[0]):
                print(rules.fable_line(section, *seen))
            held = (chain.held_words(hb, now=now) if hb    # nw6 R2: the helpers' hold
                    else chain.held_line(state, env.get(hooks.CHAIN_VAR) or "", sid))
            if held:                            # S37: a respawn hold, said while it stands
                print(held)
            from datetime import datetime, timezone
            mix = admission.mix_status(facts.get("mix"), datetime.now(timezone.utc))   # F2
            if mix:                             # pl1 R3: each family's share, the next family
                print(mix)
            if "mode" in facts:                 # pl2 R1: the ceiling left the line for here
                c = facts.get("ceiling")
                print(f"admission mode: {facts['mode']}"
                      + (f" · ceiling {admission.ceiling_word(c)}" if c is not None else ""))
            said = _lines_open(state, sid, env)
            if said:                            # lr3 A4: the requests open in this checkout's box
                print(said)
            from . import room
            told = room.status_for(sid, env)   # nw4 R10: under the discipline; never raises
            if told:
                print(told)
            return 0
    if d.get("profile_warning") and not args.json:     # pf1 F3: the transcript's road too
        print(d["profile_warning"])
    print(json.dumps(plug.envelope("meter", d), indent=2) if args.json else
          headroom.with_warning(_role_line(d), env))
    return 0


ROLE_NOTE = " (limits and rules only)"      # ss3 R2: its model and effort are claude's own


def _launched(sdir, env) -> bool:
    """Row ss3 R2: whether the launcher set the session's model and effort, as its SessionStart
    recorded it; a session with no record of it, by this shell's environment."""
    req = resolver.load_request(sdir) if sdir else None
    mark = (req or {}).get("launched")
    return mark if isinstance(mark, bool) else hooks.launched(env)


def _role_line(d: dict) -> str:
    """The meter's line; for a session the launcher did not start, ROLE_NOTE once, after its
    `role:<name>` or, with none in the line, at its end."""
    line = meter.one_line({k: v for k, v in d.items() if k != "launched"})
    if d.get("launched", True):
        return line
    m = re.search(r"role:\S+", line)
    return line[:m.end()] + ROLE_NOTE + line[m.end():] if m else line + ROLE_NOTE


def _admission_facts(band) -> dict:
    """pl1 R3: the facts that left the prompt line, from this session's band.json entry: the
    admission's `mode`, its `ceiling` (pl2 R1, a finite number) and the spend `mix` object,
    each only when the entry has it."""
    if not isinstance(band, dict):
        return {}
    out = {"mode": band["mode"]} if isinstance(band.get("mode"), str) else {}
    if admission._real(band.get("ceiling")) is not None:
        out["ceiling"] = band["ceiling"]
    return {**out, "mix": band["mix"]} if isinstance(band.get("mix"), dict) else out


def cmd_mod(args) -> int:
    """`mod start`: the hooks module's one verb; mod.json written, the session dir printed,
    the predecessor's draft where a chain's successor has one (sd1 D3), and the API lane's
    live folder for this session (packet al5-band R2: the module has no
    password database, so it is told the account's home here), and the chain home's held.json
    in a chain (sd1 fix 1). `mod private`: the session's draft.json made 0600, exit 0 whether
    or not there is one (sd1 fix 1, D1's mode)."""
    if getattr(args, "mod_verb", "start") == "private":        # sd1 fix 1: draft.json 0600
        try:
            mod.private(args.session, os.environ)
        except mod.ModError as e:
            print(f"agentik-session: {e}", file=sys.stderr)
            return e.code
        return 0
    try:
        sdir = mod.start(args.session, os.environ)
    except mod.ModError as e:
        print(f"agentik-session: {e}", file=sys.stderr)
        return e.code
    lane = admission.api_folder(args.session)
    try:
        draft = mod.draft_from(args.session, os.environ)        # sd1 D3: never a refusal
    except Exception:                                           # noqa: BLE001
        draft = None
    try:
        held = mod.held_at(os.environ)                          # sd1 fix 1: the band's hold
    except Exception:                                           # noqa: BLE001
        held = None
    print(json.dumps({"dir": str(sdir), **({"api": str(lane)} if lane is not None else {}),
                      **({"draft": draft} if draft else {}), **({"held": held} if held else {})}))
    return 0


def _stdin() -> str | None:
    """stdin's text for the two record verbs, or None when it is not UTF-8 (M2's fix round,
    F2): the verb then refuses, exit 2, and writes nothing."""
    try:
        return sys.stdin.read()
    except UnicodeDecodeError:
        print("agentik-session: stdin is not UTF-8; nothing written", file=sys.stderr)
        return None


def cmd_admission(args) -> int:
    """`admission record`: one line on the machine's admission ledger (admission-r1, S25);
    `admission admit`: the verdict on one spawn, its line appended and its answer printed
    as JSON (S26, observe: it never refuses a spawn)."""
    text = _stdin()
    if text is None:
        return 2
    try:
        if args.admission_verb == "admit":
            answer = admission.admit(args.session, text, os.environ)
            print(json.dumps(answer, ensure_ascii=False))
            for note in answer.get("notes", ()):
                print(f"agentik-session: {note}", file=sys.stderr)
        else:
            admission.record(args.session, text, os.environ)
    except admission.AdmissionError as e:
        print(f"agentik-session: {e}", file=sys.stderr)
        return e.code
    except OSError as e:                  # the disk, not the content: retry, as the lock
        msg = " ".join(f"admission: {e}".split())[:200]
        print(f"agentik-session: {msg}; nothing written", file=sys.stderr)
        return 3
    return 0


def cmd_measure(args) -> int:
    """`measure record`: the engine's session.measure as measure.json (mod-r1 S2, packet M2)."""
    text = _stdin()
    if text is None:
        return 2
    try:
        measure.record(args.session, text, os.environ)
    except measure.MeasureError as e:
        print(f"agentik-session: {e}", file=sys.stderr)
        return e.code
    return 0


def cmd_report(args) -> int:
    """The ledger, one row per ended session; then admission's five-hour windows."""
    t = _ux_term(args)
    if args.since:
        try:
            time.strptime(args.since, "%Y-%m-%d")
        except ValueError:
            _die(f"--since wants YYYY-MM-DD, not {args.since!r}")
    if args.hooks:
        return _report_hooks(args)
    if args.chains:
        rows = ledger.read_chains(resolver.state_dir(os.environ), args.since)
        if not rows:
            t.empty_section("chains", count_note=f"since {args.since}" if args.since else "",
                            err=True)
            return 2
        if args.json:
            t.json(rows)
        else:
            print(ledger.chain_table(rows, term_inst=t))
        return 0
    # Packet ux10 R1: no --since and no --all reads the last REPORT_DAYS days alone.
    from datetime import datetime, timedelta, timezone
    if args.all and args.since:
        _die("report: --all reads the whole ledger and --since from a day; name one", 2)
    since = args.since or (None if args.all else (
        datetime.now(timezone.utc) - timedelta(days=REPORT_DAYS)).strftime("%Y-%m-%d"))
    window = (f"last {REPORT_DAYS} days since {since} (--all reads the whole ledger)"
              if since and not args.since else None)
    # Packet S54 R4, R5: `read`'s rows, each session's last, and the count folded, in one read.
    rows, folded = ledger.fold(ledger.lines(resolver.state_dir(os.environ)), since)
    note = (f"folded: {folded} earlier rows (a resumed session reads as its last)"
            if folded > 0 else None)
    # The admission section (packet S27b ruling 5) follows the plain table, and stands alone
    # when the session ledger is empty: an idle window is reported, never hidden (§3.6).
    if not rows:
        t.empty_section(
            "ledger",
            start_cmd="agentik session report --all" if window else "",
            count_note=f"since {since}" if since else "",
            err=True,
        )
        if not args.json:
            print(admission.report(os.environ))
        return 2
    if args.json:
        t.json(rows)
        if note:
            print(note, file=sys.stderr)
        return 0
    print(ledger.table(rows, term_inst=t))
    if note:
        print(note)
    if window:
        print(window)
    print()
    print(admission.report(os.environ))
    return 0


def _report_hooks(args) -> int:
    """`report --hooks` (packet S49): this plugin's hooks per event, then claude_md_bytes.
    `--since` filters the ledger's rows only, and the output says so: a hook row has no time."""
    t = _ux_term(args)
    state = resolver.state_dir(os.environ)
    hook_rows = harness.read_hooks(state)
    stats = harness.hook_stats(hook_rows)
    cut = harness.cut_stats(hook_rows)          # hk1 R2: exit 124 and 143, by event
    rows = ledger.read(state, args.since)
    md = harness.claude_md_stats(rows)
    line = harness.claude_md_line(rows, args.since)
    if not stats and md is None:
        t.empty_section("hooks", count_note=f"no hook rows ({line})", err=True)
        return 2
    if args.json:
        t.json({"events": stats, "events_filtered": False, "since": args.since,
                "ledger_rows": len(rows), "claude_md_bytes": md, "cut": cut})
        return 0
    print(harness.hooks_table(stats))
    if cut:
        print(harness.cut_line(cut))
    if args.since:
        print("hook rows: all of them, unfiltered; a hook row has no time, so --since "
              "filters the ledger only")
    print(line)
    return 0


def _session_section(cwd: str) -> dict:
    """The resolved `session` section: this session's resolved.json, else resolved
    now from `cwd` (nothing written)."""
    state = resolver.state_dir(os.environ)
    sid = sessionconfig.session_id()
    if sid:
        try:
            d = json.loads((resolver.session_dir(state, sid) / "resolved.json").read_text())
            if isinstance(d.get("session"), dict):
                return d["session"]
        except (OSError, ValueError, AttributeError):
            pass
    try:
        r = resolver.resolve(cwd, sid or "unsaved", os.environ,
                             profile=hooks.launch_profile(os.environ))
    except resolver.ResolveError as e:
        _die(str(e), 2)
    return r.sections["session"]


def _charter_dir(section: dict) -> str:
    c = section.get("charter")
    return (c.get("dir") if isinstance(c, dict) else None) or charter.DEFAULT_DIR


def _run_charter_dir(section: dict) -> str | None:
    """Only omitted or null settings and the empty string use the default.
    A malformed value must not select another task from that directory."""
    settings = section.get("charter")
    if settings is None:
        return charter.DEFAULT_DIR
    if not isinstance(settings, dict):
        return None
    directory = settings.get("dir")
    if directory is None or directory == "":
        return charter.DEFAULT_DIR
    return directory if isinstance(directory, str) and "\0" not in directory else None


def _records_dir(cwd, given, default: str, verb: str) -> str:
    """Packet rr5a R4, R5: the charter folder of `open` and a bare `close`. An absolute `given`
    (--dir) stands; in `out` the folder is `<records>/<given or default>`; in `unset` and
    `broken` with no `given` the verb refuses with the records line, exit 2; else the pin's,
    relative to cwd. Review 1's F3: in `unset` and `broken` a `given` whose real path lies in the
    clone refuses as no `given` does; one outside the clone stands."""
    a = records.answer(cwd)
    s = records.state(a)
    if given and os.path.isabs(given):
        if s in ("unset", "broken") and records.inside(a, given, cwd):
            _die(f"{verb}: {records.line(a)}", 2)
        return given
    if s == "out":
        return records.folder(a, given or default)
    if s in ("unset", "broken") and (not given or records.inside(a, given, cwd)):
        _die(f"{verb}: {records.line(a)}", 2)
    return given or default


def _this_meter() -> dict | None:
    state = resolver.state_dir(os.environ)
    sid = sessionconfig.session_id()
    return meter.load(resolver.session_dir(state, sid)) if sid else None


def _rules_section(cwd: str) -> dict | None:
    """The `session` section resolved from cwd for the charter's warnings (S21); None
    when the resolve fails in any way, as SessionStart's does, so a failed resolve leaves only
    the independent Limits shape check and the exit is unchanged."""
    try:
        return resolver.resolve(cwd, sessionconfig.session_id() or "unsaved", os.environ,
                                profile=hooks.launch_profile(os.environ)).sections["session"]
    except Exception:                                   # noqa: BLE001
        return None


def _warn(path, section: dict | None, *, checkpoint=False, raw=None) -> bool:
    """Print the charter's warnings; True when the first is the red (S40). Only check and
    close use the pacing warnings and their red; a checkpoint prints the Limits advice alone
    and is never refused for it (row 263 L4)."""
    from . import limit_warnings
    if raw is None:
        try:
            if checkpoint:
                raw, _ = charter._read_regular(path)
            else:
                raw = Path(path).read_bytes()
        except OSError:
            return False
    found = (charter.limit_shape(raw) if checkpoint or section is None
             else charter.warnings(raw, section))
    if section is not None:
        found.extend(limit_warnings.advise(path, raw, section, Path.cwd()))
    for w in found:
        print(f"{path}: warning: {w}", file=sys.stderr)
    return bool(found) and found[0].startswith(charter.REDS)


def _in_codex(env) -> bool:
    return bool(env.get("CODEX_THREAD_ID") or env.get("AGENTIK_CODEX_CHAIN"))


def cmd_rules(args) -> int:
    """The priority and pacing this session meets, as resolved (S21), with the prompt
    cache's lifetime in force (S30). On a Codex host, the short text without Claude Code's
    pacing."""
    cwd = os.getcwd()
    if _in_codex(os.environ):
        sys.stdout.write(rules.render_codex(_session_section(cwd),
                                            resolver.confidence(os.environ, cwd), os.environ))
        return 0
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID")               # its account's band (S35)
    life = rules.lifetime(os.environ, cwd,
                          admission.session_band(admission.read_band(os.environ), sid))
    from datetime import datetime, timezone
    from . import fill
    section = _session_section(cwd)
    fsid = sessionconfig.session_id()
    seat = admission._session_config(os.environ, fsid) if fsid else {}   # F4: one seat
    now = datetime.now(timezone.utc)
    ov = sessionconfig.load_overlay()
    word = fill.line(ov, seat, os.environ, now)                  # packet FW1b R4
    words = tiers.parts(ov, now)                                 # mt1 R4: while in force
    from .config import PRIVATE_MARK
    used = hooks.fable_seen(hooks._session_dir(sid, os.environ, fallback=False), os.environ)   # s2 row
    sys.stdout.write(rules.render(section, life, fill=word, private=bool(os.environ.get(PRIVATE_MARK)),
                                  fable_used=used)
                     + "".join(w + "\n" for w in words))
    return 0


def cmd_charter(args) -> int:
    """The session's charter: open, check, close (the shape of D10); show reads (in2)."""
    if getattr(args, "cont", False) and args.action != "open":
        _die(f"charter --continue works only with `open`, not `{args.action}`.", 2,
             fix='agentik session charter open --continue "<goal>"')
    if getattr(args, "replace", False) and args.action != "open":
        _die(f"charter --replace works only with `open`, not `{args.action}`.", 2,
             fix='agentik session charter open --replace "<goal>"')
    if getattr(args, "json", False) and args.action != "show":
        _die(f"charter --json works only with `show`, not `{args.action}`.", 2,
             fix="agentik session charter show --json")
    if args.action == "show":
        return _charter_show(args)
    if args.action == "check":
        if not args.args:
            _die("charter check wants at least one file")
        a = records.answer(os.getcwd())     # rr5a F3, rr5b R6: `broken` reads nothing in
        if records.state(a) == "broken" and any(  # the clone, a --dir or a FILE
                records.inside(a, p, os.getcwd()) for p in [args.dir or None, *args.args] if p):
            _die(f"charter check: {records.line(a)}", 2)
        bad = red = 0
        section = _rules_section(os.getcwd())
        for f in args.args:
            try:
                refusals = charter.check(f)
            except OSError as e:
                _die(f"{f}: {e.strerror or e}")
            for r in refusals:
                print(f"{f}: refused: {r}", file=sys.stderr)
            bad += bool(refusals)
            red += _warn(f, section)
        # S40: 2 a refusal, 1 the red (a WAITING Next act beside a ready row), 0 otherwise.
        return 2 if bad else 1 if red else 0
    from . import gate
    if os.environ.get(gate.PRIVATE_MARK):
        _die("Private assignment active. Leave queue charters unchanged and save progress through the supervisor.", 2)
    cwd = os.getcwd()
    if args.action == "open":
        if len(args.args) != 1:
            _die('charter open wants one goal: agentik-session charter open "<goal>"')
        section = _session_section(cwd)
        d = _records_dir(cwd, args.dir, _charter_dir(section), "charter open")
        row = os.environ.get("RELAY_ROW")
        # design/05 §6: --continue adopts today's newest charter, when it is of this suffix
        # and under 3,584 bytes, recorded and printed as a new one is, its bytes untouched.
        path = charter.adoptable(d, row) if getattr(args, "cont", False) else None
        # Packet n33 R1: an open that would move this sitting's record off a charter still
        # open in the same directory (a helper's Bash carries its parent's id) refuses,
        # before any write, unless --replace; R2 records what a replace moved off.
        recorded = _recorded_charter()
        holds = charter.held(d, recorded) if _records_here(d, section) else None
        if holds is not None and path is not None and _same(path, holds):
            holds = None                         # --continue adopts the recorded file
        if holds is not None and not getattr(args, "replace", False):
            _die(f"charter open: this session's record names {holds}, still open (no exit "
                 f"line); close it first (charter close {holds}), open in a worktree of your "
                 "own, or take the record on purpose with charter open --replace", 2)
        # design/71 section 5: under --wake-work the file says which launch of which chain
        # opened it, and only the one this launch and thread opened is adopted.
        mark = _chain_mark(d)
        if mark and path is not None and not _adopt_marked(path, mark):
            path = None
        if path is None:
            rc, top = gitinfo._git(cwd, "rev-parse", "--show-toplevel")
            rc2, head = gitinfo._git(cwd, "rev-parse", "--short", "HEAD")
            path = charter.open(d, args.args[0], section,
                                head.strip() if rc2 == 0 else None,
                                repo=os.path.basename(top.strip()) if rc == 0 else None,
                                row=row, chain=_chain_row(mark))
        _record_charter(path, section,
                        replaced=str(holds) if holds is not None else None)
        print(path)
        return 0
    if len(args.args) > 1:
        _die("charter close takes at most one file")
    if args.args:
        path = args.args[0]
    else:
        # Packet S54 R2, FW1a R11: this sitting's recorded charter, else today's newest of its
        # suffix; an outside record, or two of the suffix with no record, refuses.
        d = _records_dir(cwd, args.dir, _charter_dir(_session_section(cwd)), "charter close")
        try:
            path = charter.bare_target(d, os.environ.get("RELAY_ROW"), _recorded_charter(),
                                       _recorded_charter("replaced"))
        except charter.CharterError as e:
            _die(str(e), 2)
    try:
        charter.close(path, args.exit or "goal met", _this_meter())
    except OSError as e:
        _die(f"{path}: {e.strerror or e}")
    except charter.CharterError as e:
        print(f"{path}: refused: {e}", file=sys.stderr)
        return 2
    _warn(path, _rules_section(cwd))
    print(path)
    # Packet S22: the exit line is written, so name what takes it (a commit) and, on a
    # RESPAWN close, the checkpoint that marks it; callers read the path, first.
    dirty = _charter_dirty(str(path))
    if dirty:
        print(f"next: {_commit_line(str(path))}")
    elif dirty is None:                      # rr5b R7: a record in no repository says so
        a = records.answer(cwd)
        if (records.state(a) == "out" and not a.get("holder") and a.get("records")
                and _under(os.path.realpath(path), os.path.realpath(a["records"]))):
            print("next: nothing is committed: the records folder is in no repository")
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            line = charter.next_act_line(fh.read())
    except OSError:
        line = None
    if line is not None and charter.RESPAWN.match(line):
        print("then: agentik-session checkpoint --respawn --charter "
              + shlex.quote(os.path.abspath(path)))
        # S39: the then: line stays byte-stable for its callers; the optional state is said
        # beside it, on stderr.
        if not _codex_checkpoint():
            print('See RUNBOOK "Restarting a sitting" for the state file rules.',
                  statefile.ADVICE, sep="\n", file=sys.stderr)
    return 0


def _charter_show(args) -> int:
    """Packet in2 R5 to R8: each REPO's newest charter, read and never written: no session
    record, no resolved.json, no lock; `git` only to find the default REPO. Exit 0 whenever
    the read ran."""
    repos = list(args.args)
    if not repos:
        cwd = os.getcwd()
        rc, top = gitinfo._git(cwd, "rev-parse", "--show-toplevel")
        repos = [top.strip() if rc == 0 and top.strip() else cwd]

    answers = {}

    def held(repo: str):
        """Packet rr5a R5: `unset` and `broken` read no charter; the state stands beside the
        repo. An explicit --dir reads as at the pin, but in `broken` one that lies in the clone
        (review 1's F3)."""
        a = answers.setdefault(repo, records.answer(repo))
        s = records.state(a)
        if s not in ("unset", "broken"):
            return None
        if args.dir and not (s == "broken" and records.inside(a, args.dir, repo)):
            return None
        return {"why": f"records {s}",
                "records": {"state": s, "why": a.get("why"), "line": records.line(a)}}

    def dir_of(repo: str) -> str:
        a = answers.setdefault(repo, records.answer(repo))
        if args.dir:                         # rr5a R4: a relative --dir is joined in `out`
            return records.folder(a, args.dir) or args.dir
        d = _dir_of(repo)
        return records.folder(a, d) or d

    def _dir_of(repo: str) -> str:
        try:                                 # the repo's own session.charter.dir; writes nothing
            section = resolver.resolve(repo, sessionconfig.session_id() or "unsaved",
                                       os.environ, profile=hooks.launch_profile(os.environ)
                                       ).sections["session"]
        except Exception:                                   # noqa: BLE001
            return charter.DEFAULT_DIR
        # Review 1's F2: a charter.dir that is not a non-empty string reads as the default.
        d = _charter_dir(section) if isinstance(section, dict) else None
        return d if isinstance(d, str) and d else charter.DEFAULT_DIR

    doc = charter.show(repos, dir_of, held)
    if args.json:
        print(plug.dumps(doc))
    else:
        sys.stdout.write(plug.plain(charter.show_text(doc)))      # n512, the plain form
    return 0


def _commit_line(path: str) -> str:
    """The line that commits the charter, run verbatim from any cwd (S22 fix round, F1
    and F2): `git -C <its dir> add` takes an untracked one, and `-C` the absolute
    directory reaches its own repo from another one."""
    d, name = (shlex.quote(p) for p in os.path.split(os.path.abspath(path)))
    return (f"git -C {d} add -- {name} && "
            f'git -C {d} commit -m "charter: the exit taken" -- {name}')


def _charter_dirty(path: str) -> bool | None:
    """Packet S22: True when `git status --porcelain` reads a line for the charter
    (modified, staged or untracked), False clean, None unknown or outside a work tree."""
    st = gitinfo.path_state(path)
    return None if st is None or st is gitinfo._NOT_A_REPO else bool(st)


def _show_resolved() -> int:
    """This session's resolved file; the newest one when no session id is set."""
    state = resolver.state_dir(os.environ)
    sid = sessionconfig.session_id()
    if not sid:
        sid = resolver.newest_session(state)
        if sid:
            print(f"note: $CLAUDE_CODE_SESSION_ID unset; showing the newest session, {sid}",
                  file=sys.stderr)
    path = resolver.session_dir(state, sid) / "resolved.yaml" if sid else None
    if path and path.exists():
        sys.stdout.write(path.read_text())
        return 0
    try:
        r = resolver.resolve(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd(),
                             sid or "unsaved", os.environ,
                             profile=hooks.launch_profile(os.environ))
    except resolver.ResolveError as e:
        _die(str(e), 2)
    print("note: no resolved file for this session (SessionStart did not write one); "
          "resolved now, not saved", file=sys.stderr)
    sys.stdout.write(dump(r.as_dict()))
    return 0


# Packet st1 R6: the list's mark on the profile a session runs when no launch, local or repo
# layer names one: the user file's `defaults.profile`, else `starter`.
# Packet ux9-help-profiles R3: the list's header, each word over its column, and its marks,
# one pair of brackets per row: the shipped default, the profile the user file names, and what
# runs here in place of a user name that names no profile.
PROFILE_HEADER = (f"{'profile':<17} {'model':<14} {'effort':<7} {'helpers':<20} "
                  f"{'posture':<7} description")
SHIPPED_MARK = "shipped default"
USER_MARK = "your default"
RUNS_MARK = "runs here"


def _runs_here(profiles) -> tuple:
    """Under a user `defaults.profile` that names no profile: the name a session resolved at
    the cwd runs, and the warning only where `resolve` gives one (a launch, local or repo name
    never reaches the user's, pf1 review 1 F1); where the cwd resolves nothing, the fallback and
    its warning, as where it cannot be read (review 2 F1: a file, a folder, no access, no cwd)."""
    try:
        r = resolver.resolve(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd(), "profile",
                             os.environ, profile=hooks.launch_profile(os.environ), overlay={})
        return r.sections["session"]["profile"], r.warning
    except (resolver.ResolveError, OSError):
        ran = resolver.fallback_profile(os.environ)
        return ran, resolver.profile_warning(os.environ, ran, resolver.known(profiles, os.environ))


# Packet ux3-run-starter R1 (entry 10): setup's one question, its answer's mark in the state
# root, and the how-to a run with no terminal prints in its place.
SETUP_QUESTION = "Restart from a written plan instead of compacting?"
SETUP_MARK = "setup.json"
SETUP_HOWTO = (f"setup: {SETUP_QUESTION} Answer at a terminal with agentik session setup, or "
               "here with: agentik session setup --yes (or --no)")


def _save_default_profile(path: Path, name: str) -> None:
    """R1's yes, written as `_save_tier` writes the file: `profile: <name>` under the
    top-level `defaults:` block, a line there already replaced; every other line kept."""
    from .yamlsubset import load
    try:
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        if text.strip():
            load(text)
    except ValueError as e:
        _die(f"{resolver.withheld(f'{path}: {e}')}; nothing written", 2)
    lines, out, at = text.splitlines(), [], None
    for i, ln in enumerate(lines):
        if re.match(r"defaults:\s*(#.*)?$", ln):
            at = i
        elif ln.startswith("defaults:"):
            _die(f"{path}: its defaults are on one line; write `profile: {name}` under "
                 "`defaults:` by hand; nothing written", 2)
    if at is None:
        out = lines + ["defaults:", f"  profile: {name}"]
    else:
        body = at + 1
        while body < len(lines) and (not lines[body].strip() or lines[body][:1] in " \t"):
            body += 1
        inner = [ln for ln in lines[at + 1:body] if ln.strip()
                 and not ln.lstrip().startswith("#")]
        pad = (re.match(r"[ \t]*", inner[0]).group(0) if inner else "") or "  "
        kept = [ln for ln in lines[at + 1:body]
                if not re.match(re.escape(pad) + r"profile:(\s|$)", ln)]
        out = lines[:at + 1] + [f"{pad}profile: {name}"] + kept + lines[body:]
    new = "\n".join(out) + "\n"
    try:
        d = load(new).get("defaults")
        ok = isinstance(d, dict) and d.get("profile") == name
    except ValueError:
        ok = False
    if not ok:
        _die(f"{path}: the edit would not parse; write `profile: {name}` under `defaults:` "
             "by hand; nothing written", 2)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new, encoding="utf-8")


def cmd_setup(args) -> int:
    """`agentik session setup [--yes | --no]` (packet ux3-run-starter R1, entry 10): asks once,
    at a terminal, whether to restart from a written plan in place of compacting. A yes
    writes `profile: frontier` under `defaults:` in the user file; a no writes nothing there.
    Either leaves the mark, and no later setup asks; a user file that names a profile is an
    answer already. Off a terminal, with no flag, it prints the how-to and asks nothing."""
    from . import chain
    env = dict(os.environ)
    mark = resolver.state_dir(env) / SETUP_MARK
    user = resolver._user_file(env)
    answer = "yes" if args.yes else "no" if args.no else None
    if answer is None:
        named = resolver.user_profile(env)
        if named:
            print(f"setup: the user file names the profile {named}; nothing asked "
                  f"({user})")
            return 0
        if mark.exists():
            print(f"setup: answered already; to turn the restart loop on, write `profile: "
                  f"{resolver.FULL_PROFILE}` under `defaults:` in {user}, or run: "
                  "agentik session setup --yes")
            return 0
        if not chain.on_tty():
            print(SETUP_HOWTO)
            return 0
        try:
            typed = input(f"{SETUP_QUESTION} [y/N] ")
        except EOFError:
            typed = ""
        except KeyboardInterrupt:
            print()
            return 130
        answer = "yes" if typed.strip().lower() in ("y", "yes") else "no"
    if answer == "yes":
        _save_default_profile(user, resolver.FULL_PROFILE)
        print(f"setup: the profile {resolver.FULL_PROFILE} is named under defaults in {user}; "
              "a session restarts from its charter in place of compacting")
    else:
        print(f"setup: nothing written; the profile stays {resolver.DEFAULT_PROFILE}, which "
              "never restarts")
    try:
        mark.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        mark.write_text(json.dumps({"restart": answer, "at": int(time.time())}) + "\n")
    except OSError as e:
        print(f"setup: the answer's mark was not written ({e})", file=sys.stderr)
    return 0


def cmd_profile(args) -> int:
    try:
        defaults, profiles = resolver.load_profiles(os.environ)
    except resolver.ResolveError as e:
        _die(str(e), 2)
    if getattr(args, "json", False) and not args.name:          # rs2-service-profile R2
        _die("profile --json takes a profile's name", 2)
    if not args.name:
        up = defaults.get("profile")       # the user's: the shipped defaults name none
        user = up if isinstance(up, str) and up in profiles else None
        runs = None
        if up is not None and user is None:
            runs, said = _runs_here(profiles)       # pf1 F3, review 1 F1: what runs here
            if said:
                print(said, file=sys.stderr)
        shipped = resolver.DEFAULT_PROFILE
        t = _ux_term(args)
        print(t.out.paint(PROFILE_HEADER, "1") if t.mode().surface == term.SURFACE_SCREEN else PROFILE_HEADER)
        for name in sorted(profiles, key=lambda n: n != shipped):   # R3: starter first
            body = profiles[name]
            eff = {**defaults, **(body or {})}
            build = tiers.merge(defaults.get("tiers") or {}, (body or {}).get("tiers"))
            marks = [m for m, on in ((SHIPPED_MARK, name == shipped), (USER_MARK, name == user),
                                     (RUNS_MARK, name == runs)) if on]
            print(f"{name:<17} {str(eff.get('model')):<14} {str(eff.get('effort')):<7} "
                  f"build={str((build.get('build') or {}).get('model')):<14} "
                  f"{str(eff.get('posture')):<7} {eff.get('description') or ''}"
                  f"{' (' + ', '.join(marks) + ')' if marks else ''}")
        return 0
    if args.name not in profiles:
        _die(f"unknown profile {args.name!r}. Known: {resolver.known(profiles, os.environ)}")
    try:
        r = resolver.resolve(os.getcwd(), "profile", os.environ, profile=args.name,
                             overlay={})
    except resolver.ResolveError as e:
        _die(str(e), 2)
    if getattr(args, "json", False):    # rs2 R2: what a supervisor passes, read and not applied
        s = r.sections["session"]
        print(json.dumps({"profile": args.name, "permission_mode": s.get("permission_mode"),
                          "allowed_tools": list(s.get("allowed_tools") or []),
                          "disallowed_tools": list(s.get("disallowed_tools") or [])}),
              flush=True)
        return 0
    print(f"# tiers ({args.name}, resolved here): role, model, effort")   # mt1 R3
    for line in tiers.render(r.sections["session"]["tiers"]):
        print("#" + line[1:])
    sys.stdout.write(dump({k: v for k, v in r.sections.items()}))
    return 0


def cmd_config(args) -> int:
    if args.action == "show" and args.resolved:
        return _show_resolved()
    configs = sessionconfig.load_configs()

    if args.action == "list":
        active = sessionconfig.get_active()
        for name, c in sorted(configs.items()):
            mark = "*" if name == active else " "
            lane = c.lane if c.lane != "seat" else ""
            print(f"{mark} {name:<12} {(c.model or 'inherit'):<14} "
                  f"{(c.effort or '-'):<7} sub={(c.subagent_model or '-'):<14} "
                  f"{c.posture:<7} {lane:<10} {c.description}")
        if active:
            print("\n* = active in this session")
        return 0

    if args.action == "show":
        # With no name, show what is actually in force for this session --
        # config plus overlay. With an explicit name, show that stored config,
        # and still apply the overlay when it is the one running.
        active = sessionconfig.get_active() or "balanced"
        name = args.name or active
        cfg = configs.get(name)
        if not cfg:
            _die(f"unknown configuration {name!r}. Known: "         # ss4 R6, as R5
                 f"{resolver.known(sorted(configs), os.environ)}")
        ov = {} if args.stored else (
            sessionconfig.load_overlay() if name == active else {})
        eff = cfg.merged(ov)
        print(f"{eff.name}: {eff.description}")
        for f in sorted(SessionConfig.__dataclass_fields__):
            if f in ("name", "description"):
                continue
            base_v, eff_v = getattr(cfg, f), getattr(eff, f)
            flag = ("" if base_v == eff_v else
                    f"   <- session only; stored: {_fmt_value(base_v)}")
            print(f"  {f:<16} {_fmt_value(eff_v)}{flag}")
        try:
            print(f"\n`start {cfg.name}` launches as (stored config; a session-only "
                  "overlay never reaches a launch):\n  " + launch.build(cfg).shell_preview())
        except (launch.LaunchError, ValueError) as e:
            print(f"\ncannot launch: {e}")
        live_ov = {k for k in ov if k in LIVE}
        if live_ov:
            print(f"\nin force for THIS session only: {', '.join(sorted(live_ov))}")
        return 0

    if args.action in ("delete", "new"):         # mt1 R2: the profiles are the one table
        _die(f"config {args.action}: the configurations are the profiles now; add or change "
             f"one under `profiles:` in {resolver._user_file(os.environ)}, or name one in a "
             "repo's .claude/agentik/config.yaml (session: {profile: <name>})", 2)

    return 0


def _coerce(key: str, raw: str):
    field = SessionConfig.__dataclass_fields__.get(key)
    if field is None:
        return raw
    if key == "reserve_pct":
        try:
            return float(raw)
        except ValueError:
            _die("reserve_pct must be a number")
    if key in ("plugins", "add_dirs"):
        return [x.strip() for x in raw.split(",") if x.strip()]
    if key in ("settings", "env", "checkpoint"):
        try:
            v = json.loads(raw)
        except json.JSONDecodeError:
            _die(f"{key} must be JSON, e.g. '{{\"clear\": 20}}'")
        if not isinstance(v, dict):
            _die(f"{key} must be a JSON object")
        return v
    nullable = {"model", "effort", "subagent_model", "tools", "permission_mode",
                "setting_sources", "fallback_model"}
    if key in nullable and raw.lower() in ("none", "null", "-"):
        return None
    return raw


def _set_fill(args) -> int:
    """`set fill <reset|opus|off> [--until <zoned time>]` (packet FW1b R1 to R5): this
    session's overlay alone, its end stamped at `set`; under a launcher the chain home keeps
    a copy for the hand. Refused with --save or --config, with no session, in a helper or a
    relay child, and off an orchestrator's 1M window; `off` is never refused by the seat.
    A failure, or a kill between the two writes, leaves the successor less fill, never more
    (the refuter round's F1, F2): `off` removes the copy first, a word is written to the
    overlay first, and a write that fails takes back what it can and says what stands."""
    from datetime import datetime, timezone
    from . import chain, fill
    word = args.value
    if args.save or args.config:
        _die("fill is this session's alone: --save and --config are refused, and no "
             "configuration, profile or config layer keeps a fill override")
    if word not in fill.WORDS + ("off",):
        _die("fill takes reset, opus or off", 2)
    if word == "off" and args.until is not None:
        _die("--until goes with fill reset or fill opus", 2)
    until = None
    if args.until is not None:
        until = fill.when(args.until)
        if until is None:
            _die("--until takes an ISO time with its zone, as 2026-11-10T18:00-08:00", 2)
    elif word == "opus":
        _die(f"fill {word} needs its end: --until <zoned time>", 2)
    sid = sessionconfig.session_id()
    if not sid:
        _die("not inside a Claude Code session ($CLAUDE_CODE_SESSION_ID is unset), so "
             "there is no session to scope a fill override to")
    name = _chain_name()
    home = chain.home(resolver.state_dir(os.environ), name) if name else None
    if word == "off":
        try:
            _fill_off(sid, home)
        except OSError as e:
            _fill_failed(word, e, sid, home)
        print(fill.OFF)
        return 0
    now = datetime.now(timezone.utc)
    section = admission._session_config(os.environ, sid)     # the hook's and the mark's seat
    try:
        why = fill.seat(section, os.environ)
        if why:
            raise fill.Refused(why)
        d = admission.directory(os.environ)
        rows = [r for f in (admission.ROTATED, admission.LEDGER) for r in admission._rows(d / f)]
        v, cut = fill.stamp(word, until, admission.week_reset(rows, sid, now), now)
    except fill.Refused as e:
        _die(str(e), e.code)
    try:
        sessionconfig.save_overlay({fill.KEY: v}, sid)
        if home is not None:
            home.mkdir(parents=True, exist_ok=True, mode=0o700)
            fill.keep(home, sid, v)
    except OSError as e:
        _fill_failed(word, e, sid, home)
    line = fill.line({fill.KEY: v}, section, os.environ, now)
    print(line + (f" (the week's reset; --until named {args.until})" if cut else ""))
    return 0


def _fill_off(sid, home) -> None:
    """The chain home's copy first, then this session's word: a kill between the two leaves
    the successor nothing to take (the refuter round's F1). Raises OSError."""
    from . import fill
    if home is not None:
        fill.keep(home, sid, None)
    cur = sessionconfig.load_overlay(sid)
    if cur.pop(fill.KEY, None) is not None:
        path = sessionconfig.overlay_path(sid)
        if path is None:
            raise OSError("no session overlay path")
        store.write_private(path, json.dumps(cur, indent=2))


def _fill_failed(word, e, sid, home):
    """A fill write failed: take back what can be, as `off` does, each step on its own, and
    say in one line what still stands; exit 2, a failed precondition (F1, F2)."""
    from . import fill
    if home is not None:
        try:
            fill.keep(home, sid, None)
        except OSError:
            pass
    try:
        _fill_off(sid, None)
    except OSError:
        pass
    stands = []
    if fill.KEY in sessionconfig.load_overlay(sid):
        stands.append("this session's word stands")
    copy = home / fill.RECORD if home is not None else None
    if copy is not None and copy.exists():
        stands.append(f"the chain's copy stands and its successor takes it: remove {copy}")
    where = f" ({e.filename})" if e.filename else ""
    _die(f"fill {word}: {e.strerror or e}{where}; "
         + ("; ".join(stands) if stands else "nothing stands, fill: off"), 2)


def _until(raw):
    """mt1 R4: `--until`'s zoned time, ahead of now, else a refusal; None when not given."""
    from datetime import datetime, timezone
    if raw is None:
        return None
    t = tiers.when(raw)
    if t is None:
        _die("--until takes an ISO time with its zone, as 2026-11-10T18:00-08:00", 2)
    if t <= datetime.now(timezone.utc):
        _die(f"--until names a time that has passed ({t.isoformat(timespec='seconds')})")
    return t.isoformat(timespec="seconds")


def _family_or_die(value: str) -> None:
    """Round 1 F7: a model word is letters, digits and `._/[]-` alone, and names a family;
    refused before any write."""
    if not tiers.MODEL_WORD.fullmatch(value) or tiers.family(value) is None:
        _die(f"{value[:40]!r} names no model: a model name uses letters, digits and . _ / [ ] - "
             f"and names a family ({', '.join(tiers.ORDER)})", 2)


def _layer_file(where: str) -> Path:
    if where == "repo":
        return resolver.repo_dir(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()) \
            / "config.yaml"
    return resolver._user_file(os.environ)


def _save_tier(path: Path, role: str, model: str) -> None:
    """mt1 R4's `--save`: the file's top-level `tiers:` block gains or changes `role`; every
    other line, its comments among them, stays as it was."""
    from .yamlsubset import load
    try:                                    # ss2 R1-F1: a file not UTF-8 is its own error
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        doc = load(text) if text.strip() else {}
    except ValueError as e:                 # the file, the line and the reason, never the line
        _die(f"{resolver.withheld(f'{path}: {e}')}; nothing written", 2)
    cur = doc.get("tiers") if isinstance(doc, dict) and isinstance(doc.get("tiers"), dict) \
        else {}
    table = tiers.merge(cur, {role: {"model": model}})
    block = ["tiers:"] + [
        f"  {r}: {{" + ", ".join(f'{k}: "{v}"' if k == "model" else f"{k}: {v}"
                                 for k, v in table[r].items()) + "}"
        for r in tiers.ROLES if r in table]
    lines, out, skip = text.splitlines(), [], False
    for ln in lines:
        if skip and (not ln.strip() or ln[:1] in (" ", "\t")):
            continue
        skip = False
        if ln.rstrip() == "tiers:" or ln.startswith("tiers:"):
            out += block
            block, skip = [], True
            continue
        out.append(ln)
    out += block
    new = "\n".join(out) + "\n"
    try:
        check = load(new)
        tiers.merge({}, check.get("tiers"))
    except ValueError as e:
        why = resolver.withheld(f": {e}")[2:]
        _die(f"{path}: the edit would not parse ({why}); nothing written", 2)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new, encoding="utf-8")


def _set_tier(args, key: str) -> int:
    """mt1 R4: `set tier.<role> <model|off> [--until <zoned time>] [--save [user|repo]]`."""
    from datetime import datetime, timezone
    role = key.split(".", 1)[1]
    if role not in tiers.ROLES:
        _die(f"no tier {role!r}; the tiers are {', '.join(tiers.ROLES)}", 2)
    if args.config:
        _die("tier.<role> takes no --config: it is this session's, or with --save a layer's", 2)
    if args.save:
        if args.until is not None or args.value == "off":
            _die("--save writes a layer file, which keeps no end and no `off`", 2)
        _family_or_die(args.value)
        path = _layer_file(args.save)
        _save_tier(path, role, args.value)
        cwd = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
        try:                                # round 1 F3: as the next session resolves
            r = resolver.resolve(cwd, "save-check", os.environ,
                                 profile=hooks.launch_profile(os.environ), overlay={})
        except resolver.ResolveError as e:
            _die(f"tiers: {role} {args.value} saved in {path}, but the next session here "
                 f"resolves nothing: {e}")
        got = ((r.sections["session"].get("tiers") or {}).get(role) or {}).get("model")
        if got != args.value:
            origin = r.tier_origins.get(role, "a layer above it")
            prof = r.sections["session"].get("profile")
            there = (f"change it under profiles.{prof}.tiers in {resolver._user_file(os.environ)}"
                     if origin.startswith("the launch profile") else "change it there")
            _die(f"tiers: {role} {args.value} saved in {path}, but the next session's {role} "
                 f"is {got}, from {origin}: {there}")                   # mt1 R2-F4
        print(f"tiers: {role} {args.value} (saved in {path}; the next session reads it)")
        return 0
    sid = sessionconfig.session_id()
    if not sid:
        _die("not inside a Claude Code session ($CLAUDE_CODE_SESSION_ID is unset), so "
             "there is no session to scope this to; --save writes a layer file")
    cur = sessionconfig.load_overlay(sid).get(tiers.KEY)
    cur = dict(cur) if isinstance(cur, dict) else {}
    if args.value == "off":
        if args.until is not None:
            _die("--until goes with a model, never with off", 2)
        cur.pop(role, None)
    else:
        _family_or_die(args.value)
        cur[role] = {"model": args.value, "until": _until(args.until)}
    sessionconfig.save_overlay({tiers.KEY: cur}, sid)
    now = datetime.now(timezone.utc)
    print("\n".join(tiers.parts({tiers.KEY: cur}, now)) or f"tiers: {role} as the profile")
    return 0


def _set_cap(args) -> int:
    """mt1 R4: `set cap <model|off> [--until <zoned time>]`, this session's alone and never
    saved; under a launcher a cap with an end is kept in the chain home for the successor."""
    from datetime import datetime, timezone
    from . import chain
    if args.save or args.config:
        _die("cap is this session's alone: --save and --config are refused, and no "
             "profile or config layer keeps a cap", 2)
    sid = sessionconfig.session_id()
    if not sid:
        _die("not inside a Claude Code session ($CLAUDE_CODE_SESSION_ID is unset), so "
             "there is no session to scope a cap to")
    name = _chain_name()
    home = chain.home(resolver.state_dir(os.environ), name) if name else None
    cur = sessionconfig.load_overlay(sid)
    if args.value == "off":
        if args.until is not None:
            _die("--until goes with a model, never with off", 2)
        if home is not None:
            tiers.keep(home, sid, None)
        cur.pop(tiers.CAP, None)
        cur.pop("_updated_at", None)
        sessionconfig.clear_overlay(sid)
        sessionconfig.save_overlay(cur, sid)
        print("cap: off")
        return 0
    _family_or_die(args.value)
    v = {"model": args.value, "until": _until(args.until)}
    sessionconfig.save_overlay({tiers.CAP: v}, sid)
    if home is not None:
        home.mkdir(parents=True, exist_ok=True, mode=0o700)
        tiers.keep(home, sid, v if v["until"] else None)
    print(tiers.parts({tiers.CAP: v}, datetime.now(timezone.utc))[0])
    return 0


def cmd_set(args) -> int:
    key = args.key.replace("-", "_")
    if key == "fill":                       # packet FW1b R1: ahead of the field check
        return _set_fill(args)
    if key == "cap":                        # mt1 R4
        return _set_cap(args)
    if key.startswith("tier."):
        return _set_tier(args, key)
    if args.until is not None:
        _die("--until goes with fill, cap or tier.<role>", 2)
    # `set checkpoint 8` is the common case: one number for every zone.
    if key == "checkpoint" and args.value.isdigit():
        n = int(args.value)
        value = {z: n for z in ("clear", "notice", "wind-down", "reserve")}
    elif key not in SessionConfig.__dataclass_fields__:
        _die(f"unknown key {args.key!r}. Settable: "
             f"{', '.join(sorted(LAUNCH_ONLY | LIVE))}")
    else:
        value = _coerce(key, args.value)

    if key not in SETTABLE:
        _die(f"{args.key!r} is not a settable key. Settable: "
             f"{', '.join(sorted(SETTABLE))}")

    configs = sessionconfig.load_configs()
    target = args.config or sessionconfig.get_active() or "balanced"

    if args.config and not args.save:
        # An overlay is keyed to THIS session, not to a config name. Writing a
        # session-only change "for" another config silently applies it here.
        _die(f"--config {args.config} names no session: a session-only change always "
             "applies to the session you are in "
             f"(currently '{sessionconfig.get_active() or 'balanced'}'). To change "
             f"{args.config}, set it under `profiles: {args.config}:` in "
             f"{resolver._user_file(os.environ)}.")          # mt1 R2-F3

    keep = (f"To keep it, set it under `profiles: {target}:` in "      # round 1 F5
            f"{resolver._user_file(os.environ)}.")
    if args.save:                           # mt1 R4: no configs.json is written
        _die(f"--save keeps a tier alone (set tier.<role> <model> --save); {key} is a "
             f"profile's field: change it under `profiles: {target}:` in "
             f"{resolver._user_file(os.environ)}", 2)
    else:
        probe = configs.get(target) or SessionConfig(name=target)
        from dataclasses import replace as _replace
        try:
            _replace(probe, **{key: value}).validate(typed=key == "checkpoint")
        except ValueError as e:
            _die(str(e))
        if not sessionconfig.save_overlay({key: value}):
            _die("not inside a Claude Code session ($CLAUDE_CODE_SESSION_ID is "
                 f"unset), so there is no session to scope this to. {keep}")
        print(f"{key} = {_fmt_value(value)}  (this session only; {keep})")
        _rewrite_resolved(model_set=key == "model" and value is not None)

    if key in LAUNCH_ONLY and not args.save:
        # An overlay dies with this session and `start` reads the STORED
        # config, so a session-only launch key can never reach a launch. Say
        # so, and say what does work.
        tmpl = IN_SESSION_EQUIVALENT.get(key)
        now_hint = (f" To change it in this session right now, run  "
                    f"{tmpl.format(value=value)}." if tmpl and value else "")
        print(f"note: {key} is a launch-time setting. This session-only record "
              "is informational -- it will NOT be applied by the next `start`, "
              f"because the overlay ends with this session.{now_hint} "
              f"To change what `start {target}` launches, set it under `profiles: "
              f"{target}:` in {resolver._user_file(os.environ)}.")
    return 0


def cmd_commit(args) -> int:
    """`agentik session commit <paths...> --check <cmd> --message-file <f>` (packet FW4d): add
    by path, check, commit on green; the check's code on red, 2 for a refusal."""
    from . import commit
    for flag, word in (("all", "-A"), ("update", "-u")):
        if getattr(args, flag):
            _die(f"commit: {word} is refused: it takes every changed path; name each path", 2)
    from . import gate
    cwd = os.getcwd()
    if args.in_job is not None:     # row s3-commit-job-survives-exit: the queued call's job
        if not os.environ.get(gate.JOB_MARK):
            _die("commit --in-job runs only inside a gate job, which sets "
                 f"{gate.JOB_MARK}; call commit with a make check and it queues one", 2)
        cwd = args.in_job
    try:
        return commit.commit(cwd, list(args.paths), args.check, args.message_file,
                             os.environ, args, in_job=args.in_job is not None)
    except commit.Refused as err:
        if args.in_job is not None:     # review 1 F2: plain, so its caller relays the reason
            print(f"commit: {err}", file=sys.stderr, flush=True)
            return 2
        _die(f"commit: {err}", 2)


def _rewrite_resolved(model_set: bool = False) -> None:
    """`set` is the one other writer of resolved.json (§2.3): same request, new overlay.
    A model set here is newer than the SessionStart payload's (round 2 F1): the request
    drops that model, so with no reading of the engine's the declared one (the overlay's)
    decides the window until the next SessionStart names the model in force; with a reading,
    the reading keeps it (window-r1 R4)."""
    sid = sessionconfig.session_id()
    state = resolver.state_dir(os.environ)
    sdir = resolver.session_dir(state, sid) if sid else None
    req = resolver.load_request(sdir) if sdir else None
    if not req:
        return                      # no SessionStart resolved this session; nothing to rewrite
    if model_set:
        req["model"] = None
    try:
        r = resolver.resolve(req["cwd"], sid, os.environ, profile=req.get("profile"),
                             transcript_path=req.get("transcript_path"),
                             session_model=req.get("model"),
                             session_model_source=req.get("model_source"))
        resolver.write(r, state)
        if model_set:
            resolver.save_request(sdir, req["cwd"], req.get("profile"),
                                  req.get("transcript_path"), None,
                                  launched=req.get("launched"))
    except (resolver.ResolveError, OSError, KeyError) as e:
        print(f"note: resolved.json not rewritten: {e}", file=sys.stderr)


def _same(a, b) -> bool:
    try:
        return os.path.realpath(a) == os.path.realpath(b)
    except (OSError, ValueError):
        return False


def _records_here(d, section: dict) -> os.PathLike | None:
    """Packet n33: `_record_charter`'s tests, read before the open. The session dir when an
    open in directory `d` would write this sitting's record: a valid session id outside a
    helper, the session dir there, and `d` exactly `<the session's cwd>/<charter dir>`, the
    cwd read from its `request.json`; else None."""
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID") or ""
    if not hooks._SID.match(sid) or os.environ.get("CLAUDE_SESSION_HELPER") == "1":
        return None
    sdir = resolver.session_dir(resolver.state_dir(os.environ), sid)
    if not sdir.is_dir():
        return None
    scwd = (resolver.load_request(sdir) or {}).get("cwd")
    if not isinstance(scwd, str) or not os.path.isabs(scwd):
        return None
    dd = hooks._charter({"session": section})
    want = records.folder(records.answer(scwd), dd) or os.path.join(scwd, dd)   # rr5a R4
    return sdir if _same(os.path.abspath(d), want) else None


def _record_charter(path, section: dict, replaced: str | None = None) -> None:
    """S33 ruling 2: `charter open` records the file it made, absolute, in this sitting's
    session dir (`sessions/<sid>/charter.json` {path}), found as `checkpoint --respawn`
    finds it; the CHECKPOINT line names it under a launcher. It writes only when the file's
    directory is exactly `<the session's cwd>/<charter dir>`, the cwd read from the session
    dir's `request.json` (R1: a helper's Bash carries its parent's id, so its open in a
    worktree never takes the parent's record). Without a session id, in a helper, with no
    session dir or no recorded cwd it writes nothing; a failed write is a note, never a
    refusal, since the charter is open either way. Packet n33 R2: `replaced`, the still-open
    file an `open --replace` moved the record off, is kept as {path, replaced}."""
    sdir = _records_here(os.path.dirname(os.path.abspath(path)), section)
    if sdir is None:
        return
    rec = {"path": os.path.abspath(path)}
    if replaced is not None and not _same(replaced, path):
        rec["replaced"] = replaced
    try:
        store.write_private(sdir / hooks.CHARTER_REC, json.dumps(rec) + "\n")
    except OSError as e:
        print(f"note: charter open: the session's charter record was not written: {e}",
              file=sys.stderr)


def _chain_mark(d) -> str | None:
    """design/71 section 5: in the Codex thread of a chain started with --wake-work, the value of
    the `chain` row that a charter opened in `d` gets, for the wakes of the chain's work
    (`codex_work.mark`); None everywhere else."""
    if not _in_codex(os.environ):
        return None
    from . import codex_work
    return codex_work.mark(os.environ, d)


def _chain_row(mark):
    """The `chain` row's value for a charter's name, of `mark`; None where there is no mark."""
    if not mark:
        return None
    from . import codex_work
    return lambda name: codex_work.value(mark, name)


def _adopt_marked(path, mark) -> bool:
    from . import codex_work
    return codex_work.adopt(path, mark)


def _recorded_charter(key: str = "path") -> str | None:
    """Packet S54 R2: the path `charter open` recorded in this sitting's session dir
    (`sessions/<sid>/charter.json`), read only with a valid session id and outside a helper;
    any failure reads as None. Packet n33 R3: `key` "replaced" reads what a replace moved
    off."""
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID") or ""
    if not hooks._SID.match(sid) or os.environ.get("CLAUDE_SESSION_HELPER") == "1":
        return None
    try:                                         # read as the hook reads it (hooks._load_json)
        sdir = resolver.session_dir(resolver.state_dir(os.environ), sid)
        path = hooks._load_json(sdir / hooks.CHARTER_REC).get(key)
    except (OSError, ValueError):
        return None
    return path if isinstance(path, str) else None


def _respawn_check(args) -> tuple[str, str, str, str | None] | None:
    """respawn-r1 §3.2's steps 1 to 3, before anything is written: (session id, the
    charter's absolute path, the sha256 of the bytes read, the checked state file's
    absolute path or None), or None without any of the three flags.
    Every refusal exits 2 with one line and writes nothing."""
    if not (args.respawn or args.charter or args.state):
        return None
    if args.state and not args.respawn:
        _die("checkpoint --state FILE works only with `--respawn`.", 2,
             fix="agentik session checkpoint --respawn --charter <file> --state <file>")
    if not args.charter:
        a = records.answer(os.getcwd())             # rr5a R5: no charter to name
        if records.state(a) in ("unset", "broken"):
            _die(f"checkpoint --respawn: {records.line(a)}", 2)
        _die("checkpoint --respawn needs --charter FILE, the session's charter "
             "(there is no default).", 2,
             fix="agentik session checkpoint --respawn --charter <file>")
    if not args.respawn:
        _die("checkpoint --charter FILE works only with `--respawn`.", 2,
             fix="agentik session checkpoint --respawn --charter <file>")
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID") or ""
    if not hooks._SID.match(sid):
        _die("checkpoint --respawn: $CLAUDE_CODE_SESSION_ID is not a session id; "
             "only a session marks its own close.", 2)
    if os.environ.get("CLAUDE_SESSION_HELPER") == "1":
        _die("checkpoint --respawn is refused in a helper (CLAUDE_SESSION_HELPER=1); "
             "only the main session marks its own close.", 2)
    path = os.path.abspath(args.charter)
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as e:
        _die(f"checkpoint --respawn: cannot read the charter {path}: "
             f"{e.strerror or type(e).__name__}", 2)
    text = raw.decode("utf-8", "replace")
    line = charter.next_act_line(text)
    if line is None:
        found = any(l.rstrip() == charter.NEXT_ACT for l in text.splitlines())
        _die(f"checkpoint --respawn: {path}: "
             + ("the '## Next act' section is empty or its opening is ambiguous"
                if found else "no '## Next act' section")
             + "; a RESPAWN close opens it on RESPAWN", 2)
    if not charter.RESPAWN.match(line):
        from agentik_core import continuity
        opening = " ".join(continuity.prose(line).split())[:80] or "checklist or example"
        _die(f"checkpoint --respawn: {path}: the Next act opens on "
             f"{opening!r}, not RESPAWN", 2)
    # Packet S22 ruling 2, in one git call: an uncommitted charter is refused (the
    # launcher's successor reads the commit, and a dirty main holds its siblings);
    # `--commit` takes a tracked one, never an untracked one. Legacy free-form
    # paths retain the old warning for an unknown state.
    st = gitinfo.path_state(path)
    if st is None:
        if charter.NAME.fullmatch(os.path.basename(path)):
            _die("checkpoint --respawn: cannot verify prior charter. Check repository history and retry", 2)
        print(f"note: checkpoint --respawn: {path}: the charter's commit state is unknown "
              "(git status failed or timed out); the respawn goes on", file=sys.stderr)
    elif st and st is not gitinfo._NOT_A_REPO and (
            st == "??" or not (args.commit and _named(path, getattr(args, "paths", None)))):
        _die(f"checkpoint --respawn: {path} is not committed; nothing recorded.", 2,
             fix=_commit_line(path))
    if st is not None and st is not gitinfo._NOT_A_REPO:
        from agentik_core import continuity
        try:
            continuity.verify(path, raw)
        except ValueError as e:
            _die(f"checkpoint --respawn: {e}", 2)
    src = _state_check(args.state) if args.state else None
    _warn(path, _rules_section(os.getcwd()), checkpoint=True, raw=raw)
    return sid, path, hashlib.sha256(raw).hexdigest(), src


def _state_check(arg: str) -> str:
    """Packet S39 ruling 2: the state file is read and checked before anything is
    written; a fault refuses the checkpoint (exit 2, every fault on stderr)."""
    src = os.path.abspath(arg)
    try:
        with open(src, "rb") as fh:
            raw = fh.read()
    except OSError as e:
        _die(f"checkpoint --respawn --state: cannot read {src}: "
             f"{e.strerror or type(e).__name__}", 2)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        _die(f"checkpoint --respawn --state: {src} is not UTF-8 text", 2)
    faults = statefile.check(text)
    for f in faults:
        print(f"error: checkpoint --respawn --state: {src}: {f}", file=sys.stderr)
    if faults:
        raise SystemExit(2)
    return src


def _chain_name() -> str | None:
    """The launcher's chain, from CLAUDE_SESSION_CHAIN, when it is a chain's name."""
    chain = os.environ.get(hooks.CHAIN_VAR) or ""
    return chain if hooks.CHAIN_RE.match(chain) else None


def _state_handoff(sid: str, src: str | None) -> None:
    """Packet S39 ruling 2, before the marker: copy the checked state to the chain home
    (with no chain, to the session's own directory, where no successor looks), or, with
    no --state, clear a predecessor's copy so no later successor reads it; say which."""
    from . import chain
    state = resolver.state_dir(os.environ)
    name = _chain_name()
    home = chain.home(state, name) if name else None
    if src is None:
        if home is not None and statefile.main_sitting(os.environ):     # Amendment 1 (P5)
            try:
                statefile.clear(home)
            except OSError as e:
                print(f"note: an older state in {home} was not cleared: {e}", file=sys.stderr)
        print("no --state: the successor orients from the charter alone", file=sys.stderr)
        return
    where = home or resolver.session_dir(state, sid)
    try:
        d = statefile.write(where, src, sid, time.time())
    except (OSError, ValueError) as e:
        _die(f"checkpoint recorded, but the state was not copied: {e}")
    copy = where / statefile.FILE
    if home is not None:
        print(f"state copied to {copy} ({d['bytes']} B); the successor reads it first")
    else:
        print(f"note: state copied to {copy} ({d['bytes']} B), but no launcher runs this "
              "sitting, so the successor will not find it", file=sys.stderr)


def _respawn_mark(sid: str, path: str, sha: str) -> str:
    """Write `sessions/<sid>/respawn.json` (exactly its five keys); return the line to print."""
    chain = _chain_name()
    marker = {"session": sid, "charter": path, "charter_sha256": sha,
              "written": time.time(), "chain": chain}
    sdir = resolver.session_dir(resolver.state_dir(os.environ), sid)
    try:
        store.write_private(sdir / hooks.MARKER, json.dumps(marker) + "\n")
    except OSError as e:
        _die(f"checkpoint recorded, but the respawn marker was not written: {e}")
    if chain:
        from . import gate
        n = hooks._gate_open_count(os.environ)
        from . import chain as chain_mod, room
        out = chain_mod.mark_holders(resolver.state_dir(os.environ), sid,   # nw6 Z2: what the
                                     os.environ)                  # launcher's rule waits on
        at = chain_mod.floor_time(resolver.state_dir(os.environ), sid, os.environ, time.time())
        if out is None:
            words = "respawn marked; helper activity unknown, the launcher checks again"
        elif not out:
            words = ("respawn marked; the launcher restarts this sitting at about "
                     f"{at}, when it is old enough (respawn.floor), and then too if it exits sooner"
                     if at else "respawn marked; the launcher restarts this sitting after this turn ends")
        else:
            until = chain_mod.mark_until(resolver.state_dir(os.environ), sid, os.environ)
            if until is not None and chain_mod.past_until(until, time.time()):
                words = room.waits_line(out, chain_mod.PAST_CEILING)
            else:
                words = room.waits_line(out) + (f", {chain_mod.when_words(until)}" if until else "")
        if at and out != []:
            words += f"; and not before about {at} (respawn.floor): do not exit before then"
        return words + (f"; {gate.gate_words(n)}" if n != 0 else "")
    return "respawn marked; no launcher runs this sitting: print your start line and stop"


CHECKPOINT_FORM = "checkpoint --commit <paths...> [-m <message>]"


def _named(path: str, paths) -> bool:
    """fw5 R3: `--commit` takes a modified charter only when its line names it, or a directory
    holding it."""
    real = os.path.realpath(path)
    for p in paths or ():
        q = os.path.realpath(p)
        if real == q or real.startswith(q.rstrip(os.sep) + os.sep):
            return True
    return False


def _commit_one(workdir: str, paths: list, msg: str) -> str | None:
    """fw5 R3: the named paths alone, through `commit`'s core with no check (its witness, its
    lock, `commit --only`), so another writer's staged or edited file stays out."""
    from . import commit as core
    try:
        got = []
        code = core.commit_paths(workdir, paths, msg, os.environ, got)
    except core.Nothing:
        print("nothing to commit")
    except core.Refused as err:
        _die(f"checkpoint --commit: {err}", 2)
    else:
        if code != 0:
            _die(f"commit failed: exit {code}; nothing recorded")
        return got[0] if got else None


def _under(full: str, top: str) -> bool:
    return full == top or full.startswith(top.rstrip(os.sep) + os.sep)


def _refuse_records_here(workdir: str, paths: list, a) -> None:
    """Packet rr5c R7b, review 1's round: in `unset` and `broken`, the clone's commit is refused
    before it starts, with the state's line, exit 2, where a named path lies under a record name
    (`records.record_name`), each judged as the core spells it (`core._where`), or where a file
    the commit would take under a named folder does (`core.taken`, git's own reading)."""
    from . import commit as core
    try:
        top = os.path.realpath(core._top(workdir))
    except core.Refused:
        return                                      # the pin's refusal comes from the core
    here, inner = os.path.realpath(workdir), []
    for p in paths:
        full = core._where(here, p)
        if not _under(full, top) or full == top:
            continue                                # the core's own refusal stands
        if records.record_name(os.path.relpath(full, top)):
            _die(f"checkpoint --commit: {p} is a record path in the clone; {records.line(a)}; "
                 "nothing committed", 2)
        inner.append(p)
    if not inner:
        return
    files = core.taken(workdir, inner)
    if files is None:
        _die("checkpoint --commit: git cannot say which files the clone's commit would take, "
             f"so none is known not to be a record path in the clone; {records.line(a)}; "
             "nothing committed", 2)
    for f in files:
        if records.record_name(f):
            _die(f"checkpoint --commit: {f}, which a named path takes, is a record path in the "
                 f"clone; {records.line(a)}; nothing committed", 2)


def _guard_charters(files, top, folder, checked=None):
    """Inspect every selected charter, including removals. Only the charter
    already verified against the active Codex predecessor skips path lookup."""
    from agentik_core import continuity
    selected = [Path(top) / f for f in files if charter.NAME.fullmatch(os.path.basename(f))
                and os.path.dirname(os.path.join(top, f)) == folder]
    try:
        continuity.verify_selection(selected, checked)
    except (OSError, ValueError) as e:
        _die(f"checkpoint --commit: {e}", 2)


def _guard_named_charters(workdir, paths, checked=None):
    """Ordinary checkpoints can also commit a charter before a later close."""
    from . import commit as core
    if all(os.path.isfile(p) and not charter.NAME.fullmatch(os.path.basename(p)) for p in paths):
        return
    try:
        top = core._top(workdir)
    except core.Refused as exc:
        _die(f"checkpoint --commit: {exc}", 2)
    folder = os.path.realpath(os.path.join(top, _charter_dir(_session_section(workdir))))
    if not any(os.path.dirname(os.path.realpath(p)) == folder for p in paths) and not _named(folder, paths):
        return
    files = core.taken(workdir, paths)
    if files is None:
        _die("checkpoint --commit: cannot verify which charters would be committed", 2)
    _guard_charters(files, top, folder, checked)


def _charter_reds(workdir: str, a, theirs: list, hold: str, rel: list) -> list:
    """Packet rr5c R6 (hq design/28 §11 lead 6), review 1's round: `charter check`'s refusal
    lines for each charter the holder's commit would take, before it takes it: the holder's git
    says which files `rel` takes (a named folder's included), and each that lies under the
    charter folder, bears a charter's name (`charter.NAME`) and is a file is read. A file that
    is no charter, a charter the holder holds unchanged and a removal are not read."""
    from . import commit as core
    d = records.folder(a, _charter_dir(_session_section(workdir)))
    if not d:
        return []
    files = core.taken(hold, rel)
    if files is None:
        _die("checkpoint --commit: cannot verify which records would be committed", 2)
    d, out = os.path.realpath(d), []
    _guard_charters(files, hold, d)
    said = {os.path.realpath(full): p for p, full in theirs}   # a file named keeps its spelling
    for f in files:
        full = os.path.join(hold, f)
        if not (charter.NAME.match(os.path.basename(f)) and os.path.isfile(full)
                and _under(os.path.realpath(full), d)):
            continue
        try:
            refusals = charter.check(full)
        except OSError as e:
            refusals = [e.strerror or str(e)]
        p = said.get(os.path.realpath(full), full)
        out.extend(f"{p}: refused: {r}" for r in refusals)
    return out


def _commit_named(workdir: str, paths: list, msg: str, given=None, *, checked=None) -> str | None:
    """Packet rr5b R1 to R5. `own`, `unset` and `broken` (and `out` with no record path named):
    the pin, `_commit_one`. In `out` each path is sorted by its real path: under the work tree
    the call stands in, the clone's; under the records folder, a record; under neither, the
    pin's refusal. Every refusal known beforehand is made for both repositories before the
    first commit; then the clone's commit, then the holder's, one lock at a time. Returns only
    when the checkpoint is to be recorded; else exits with the line."""
    from . import commit as core
    a = records.answer(workdir)
    if records.state(a) in ("unset", "broken"):     # rr5c R7b: no record is written in the clone
        _refuse_records_here(workdir, paths, a)
    if records.state(a) != "out" or not a.get("records"):
        _guard_named_charters(workdir, paths, checked)
        return _commit_one(workdir, paths, msg)
    try:
        top = core._top(workdir)
    except core.Refused as err:
        _die(f"checkpoint --commit: {err}", 2)
    recs, here = os.path.realpath(a["records"]), os.path.realpath(workdir)
    mine, theirs = [], []
    for p in paths:
        full = core._where(here, p)
        if _under(full, top) and _under(os.path.realpath(full), recs):   # review 1 F1, ruled
            _die(f"checkpoint --commit: {p} is a symbolic link in the clone whose real path is "
                 f"under the records folder at {recs}; its blob would publish the records "
                 f"folder's path; nothing committed", 2)
        if _under(full, top):
            mine.append(p)
        elif _under(full, recs):
            theirs.append((p, full))
        else:
            _die(f"checkpoint --commit: {p} is outside the repo at {top}", 2)
    if not theirs:
        return _commit_one(workdir, paths, msg)
    names = [p for p, _ in theirs]
    if mine:
        try:
            core.precheck(workdir, mine)
        except core.Refused as err:
            _die(f"checkpoint --commit: the clone at {top}: {err}", 2)
    hold, rel = a.get("holder"), []
    if hold:
        try:
            hold = core._top(hold)
            rel = [os.path.relpath(full, hold) for _, full in theirs]
            core.precheck(hold, rel)
        except core.Refused as err:
            _die(f"checkpoint --commit: the records' repository at {hold}: {err}", 2)
    reds = _charter_reds(workdir, a, theirs, hold, rel) if hold else []
    sha = None
    if mine:
        got = []
        try:
            code = core.commit_paths(workdir, mine, msg, os.environ, got)
        except core.Nothing:
            print("nothing to commit in the clone")
        except core.Refused as err:
            _die(f"checkpoint --commit: the clone at {top}: {err}; nothing committed", 2)
        else:
            if code != 0:
                _die(f"commit failed: exit {code}; nothing recorded; the record paths are not "
                     f"committed either: {', '.join(names)}")
            sha = got[0] if got else None
    if not hold:
        print("checkpoint --commit: the records folder is in no repository, so nothing of the "
              f"record paths is committed: {', '.join(names)}")
        return None
    if reds:                                        # rr5c R6: a red charter stays out
        for line in reds:
            print(line, file=sys.stderr)
        why, code = f"the records' repository at {hold}: charter check refused it", 2
    else:
        try:
            code = core.commit_paths(hold, rel, msg, os.environ)
        except core.Nothing:
            print("nothing to commit in the records' repository")
            return None
        except core.Refused as err:
            why, code = f"the records' repository at {hold}: {err}", 2
        else:
            if code == 0:
                return None
            why = f"the records' repository at {hold}: exit {code}"
    if sha is None:
        _die(f"commit failed: {why}; nothing recorded", code)
    full = [f for _, f in theirs]                   # review 1: right from any cwd, its -m kept
    again = " ".join(shlex.quote(f) for f in full) + (f" -m {shlex.quote(given)}" if given else "")
    _die(f"checkpoint --commit: the clone's commit stands: {sha}; the record paths are not "
         f"committed ({why}): {', '.join(full)}; nothing recorded; commit them with "
         f"checkpoint --commit {again}", code)


def _codex_checkpoint() -> bool:
    return bool(os.environ.get("AGENTIK_HOST") == "codex" or os.environ.get("AGENTIK_CODEX_CHAIN")
                or os.environ.get("CODEX_THREAD_ID"))


def cmd_checkpoint(args) -> int:
    from . import gate
    if os.environ.get(gate.PRIVATE_MARK):
        _die("Private assignment active. Save progress through its supervisor. Nothing was committed.", 2)
    paths = list(getattr(args, "paths", None) or [])
    if args.commit and not paths:
        _die(f"checkpoint --commit commits the paths its line names and nothing else: "
             f"{CHECKPOINT_FORM}", 2)
    if paths and not args.commit:
        _die(f"checkpoint: a path is committed only with --commit: {CHECKPOINT_FORM}", 2)
    if getattr(args, "waiting_owner", False) and args.respawn:
        _die("checkpoint --waiting-owner marks a pause for the owner and is never a RESPAWN "
             "close; drop one of the two flags", 2)
    if _codex_checkpoint():
        from . import codex_chain
        if not args.commit or args.state or args.waiting_owner:
            _die("Codex checkpoint needs --commit FILE --respawn --charter FILE", 2)

        def commit():
            if rel:
                _warn(rel, _rules_section(os.getcwd()), checkpoint=True)
            return _commit_named(os.getcwd(), paths, args.message or "checkpoint", args.message,
                                 checked=Path.cwd() / rel if rel else None)

        rel = args.charter
        if not rel and os.environ.get("AGENTIK_CHAIN_GEN"):
            candidates = [p for p in paths if charter.NAME.fullmatch(os.path.basename(p))]
            if len(candidates) == 1:
                rel = candidates[0]
        if not args.respawn and not rel:
            if getattr(args, "pending_gate", ()):
                _die("checkpoint --pending-gate needs a Codex charter", 2)
            from . import codex_work
            codex_work.committed(os.environ, commit())
        else:
            try:
                codex_chain.checkpoint(os.environ, os.getcwd(), paths, rel, commit,
                                       getattr(args, "pending_gate", ()))
            except (ValueError, RuntimeError, OSError) as e:
                _die(f"Codex checkpoint: {e}", 2)
        return 0
    if getattr(args, "pending_gate", ()):
        _die("use resume --inspect --pending-gate ID to inspect a job outside a Codex checkpoint", 2)
    mark = _respawn_check(args)
    cfg, _ = sessionconfig.effective()
    workdir = os.getcwd()
    if not sessionconfig.session_id():
        _die("not inside a Claude Code session ($CLAUDE_CODE_SESSION_ID unset); "
             "there is no session to checkpoint.")
    if args.commit:
        if not gitinfo.is_repo(workdir):
            _die("not a git repository, so there is nothing to commit")
        msg = args.message or ("checkpoint" if not sessionconfig.get_active()
                               else f"checkpoint ({cfg.name})")
        _commit_named(workdir, paths, msg, args.message)
    # s2-stop-hook-names-respawn R9: a checkpoint never resets the count of Stops held (only
    # a Stop that passes does). R1, R11, R17: --waiting-owner sets the mark past the checkpoint
    # line alone (below it every Stop passes, and a mark kept would pass a later one past the
    # line); a plain checkpoint clears one that is set and otherwise adds no key.
    past = hooks.respawn_line(sessionconfig.session_id(), os.environ)
    waiting = bool(getattr(args, "waiting_owner", False)) and past is not None
    owner = ({hooks.WAITING_OWNER: True} if waiting
             else {hooks.WAITING_OWNER: False}
             if sessionconfig.load_overlay().get(hooks.WAITING_OWNER) is True else {})
    if not sessionconfig.save_overlay({hooks.COUNTER: 0,
                                       hooks.LAST_CHECKPOINT: time.time(), **owner}):
        _die("could not record the checkpoint (no session overlay path)")
    # One `git status` (ADV6-5); a failed or timed-out one reads unknown, never
    # clean (review r6 E2). Outside a repository there is no tree line at all.
    st = gitinfo.tree_state(workdir)
    line = "checkpoint recorded"
    if st is not None:
        head, branch, dirty = st
        line += f" at {head[:8]} on {branch}" if head else ""
        line += ("  (tree state unknown: git status failed or timed out)" if dirty is None
                 else "  (tree is dirty)" if dirty else "  (tree is clean)")
    print(line)
    if getattr(args, "waiting_owner", False):
        print("waiting on the owner: the next Stop below the checkpoint's handover line passes"
              if waiting else "waiting on the owner: no mark is set, since the sitting is not "
              "past the checkpoint line, where a Stop is never held")
    respawn = None if mark else past
    if respawn:                                         # s2-stop-hook-names-respawn R3
        print(f"past the checkpoint line: close with `{respawn}` in a foreground call of its "
              "own, the charter's Next act opening RESPAWN:")
        print(statefile.ADVICE, file=sys.stderr)
    if mark:
        sid, path, sha, src = mark
        _state_handoff(sid, src)
        print(_respawn_mark(sid, path, sha))
    return 0



def _respawn_flag(key: str, raw: str) -> int:
    """A `run --cap/--floor/--settle` value: a non-negative integer, else exit 2 naming
    the key (packet S20 ruling 8); above resolver.RESPAWN_MAX, exit 2 naming the bound
    (nw6c G1). The number is read from its digits with the leading zeros off, so no length
    or count of zeros raises Python's limit on digits (nw6c K2)."""
    if not (raw.isascii() and raw.isdigit()):          # A-F7: ASCII digits only
        _die(f"respawn.{key} must be a non-negative integer (--{key} {raw!r})", 2)
    top, digits = resolver.RESPAWN_MAX, raw.lstrip("0") or "0"
    if len(digits) > len(str(top)) or int(digits) > top:
        _die(f"respawn.{key} must be a non-negative integer at most {top} "
             f"(--{key} {raw[:20]!r}{'...' if len(raw) > 20 else ''})", 2)
    return int(digits)


# Packet akt-run R4a: the prefix of `run`'s lines, respoken; one whether `akt` or `run` was typed.
RUN = "akt"


def run_args(cwd, env, claude_args) -> list:
    """mt1 R7: the arguments every start of a chain sends: the resolved profile's `--model`
    and `--effort` ahead of the owner's when theirs name no `--model` (on the seat lane
    only: `run` starts claude itself, never the local lane's dispatcher)."""
    from . import chain
    try:
        r = resolver.resolve(cwd, chain._GUARD_SESSION, env,     # st1 C4: as its chain
                             profile=env.get("CLAUDE_SESSION_PROFILE") or None, overlay={},
                             chain=True)
    except resolver.ResolveError as e:
        _die(f"{RUN}: {e}", 2)
    s = r.sections["session"]
    if (s.get("lane") or "seat") != "seat":
        return list(claude_args)
    return profile_flags(s.get("model"), s.get("effort"), claude_args) + list(claude_args)


# Packet ux3-run-starter R2 (entry 10): what `run` under starter says in place of akt-run
# R2's refusal: the profile, and the two lines that turn the restart loop on.
STARTER_WARNING = ("warning: the profile is starter, which never restarts: this chain ends "
                   "with its first sitting; to turn the restart loop on: agentik session setup")


def starter_lines(env) -> list:
    """R2: `run`'s words under starter, the setup line and the user-file lines last, in block
    form (packet ux3-starter-edges R1), which `setup --yes` can later edit; where the file's
    `defaults:` already names a profile, that line is changed (its fix round F1)."""
    head = [f"{RUN}: the profile here is starter, which never restarts; to restart from a "
            "written plan instead of compacting, run the first line below, or write the "
            "lines after it in the user file:",
            "  agentik session setup"]
    if resolver.user_profile_key(env):     # F1, n598: a second `profile:` is a duplicate key
        return head + [f"  {resolver._user_file(env)}: change the `profile:` line under its "
                       "`defaults:` to:",
                       f"    profile: {resolver.FULL_PROFILE}"]
    return head + [f"  {resolver._user_file(env)}, the profile line under its `defaults:` "
                   "where it has one, at that block's own indent (these two lines in place "
                   "of a `defaults: {}`):",                       # its fix round N1
                   "    defaults:",
                   f"      profile: {resolver.FULL_PROFILE}"]


# Packet ux3-starter-edges R2: what `run` says where it sends no `run.prompt`.
_NO_SETUP = ("no agentik setup here (history/sittings/ in a git repo, or in its records folder), "
             "so run.prompt, which reads the newest charter there, is not sent;")
RUN_NO_PROMPT = (f"{RUN}: {_NO_SETUP} claude starts with no first prompt; each restart "
                 "looks again and sends it once the folder is there")                 # its fix round N4


# Row s2-run-restart-sends-prompt R4: what `--rejoin` says of a saved start it cannot read so.
REJOIN_NO_PROMPT = (f"{RUN}: --rejoin: the saved start sends no first prompt at a restart and "
                    "does not show that run.prompt was left out, so none is sent")


def run_starter(cwd, env) -> bool:
    """R2: whether `run` here is under starter: a layer (or `--profile`, or the launch's
    variable) names `starter`, or none names a profile and the folder is no agentik setup
    (a set-up folder keeps st1 C4: its chain runs frontier)."""
    from . import chain
    if env.get("CLAUDE_SESSION_HELPER") == "1":      # packet ux3-starter-edges R3: a helper
        return False                                 # resolves as builder (hooks.launch_profile)
    prof = env.get("CLAUDE_SESSION_PROFILE") or None
    try:
        as_chain = resolver.resolve(cwd, chain._GUARD_SESSION, env, profile=prof, overlay={},
                                    chain=True).provider["profile"]
        alone = resolver.resolve(cwd, chain._GUARD_SESSION, env, profile=prof, overlay={},
                                 chain=False).provider["profile"]
    except resolver.ResolveError as e:
        _die(f"{RUN}: {e}", 2)
    if as_chain == resolver.DEFAULT_PROFILE:
        return True
    return (as_chain == resolver.FULL_PROFILE and alone == resolver.DEFAULT_PROFILE
            and not agentik_setup(cwd))


def agentik_setup(cwd) -> bool:
    """Packet akt-run R2: the cwd's git top holds a `history/sittings/` folder."""
    rc, top = gitinfo._git(str(cwd), "rev-parse", "--show-toplevel")
    if not (rc == 0 and bool(top.strip())):
        return False
    a = records.answer(top.strip())              # rr5a R4: `out` reads <records>/<dir>
    s = records.state(a)
    if s == "out":
        # The default folder may contain another task. Match preview before
        # enabling the automatic prompt, including when a restart checks again.
        directory = _run_charter_dir(_rules_section(top.strip()) or {})
        return directory is not None and os.path.isdir(records.folder(a, directory))
    return s == "own" and os.path.isdir(os.path.join(top.strip(), "history", "sittings"))


def _charter_folder_now(cwd) -> bool:
    """Row s2-run-restart-sends-prompt R1: agentik_setup as a restart reads it, hours after the
    launcher's first look: the records answer that look kept is asked for again."""
    records.reset()
    return agentik_setup(cwd)


def _left_out(cwd, env, start) -> tuple:
    """R4: (the run.prompt that the saved `start` left out, or None; True where its restarts
    send no first prompt and its record does not show why). A start.json of an older version
    has no word on it, but every version that saves one gives a `run` with no first prompt its
    run.prompt, so a saved `run` without one had it left out. run.prompt is then read now."""
    from . import chain
    if chain.UNSENT in start:
        return start[chain.UNSENT], False
    again = start["args_again"]
    if chain.prompt_gap(again) is None:
        return None, False
    if start["argv"][:3] == ["agentik", "session", "run"]:
        out, added, _ = run_defaults(cwd, env, again)
        if added:
            return out[-1], False
    return None, True


def run_defaults(cwd, env, claude_args) -> tuple:
    """Packet akt-run R1: (claude's arguments with `run.model` ahead where they name no
    `--model` and `run.prompt` last where they carry no first prompt; True when the prompt
    was added; None, or the option that would read an added prompt as its value ("" for a
    valued option with none), which `run` refuses as mt1 R7 did)."""
    from . import chain
    try:
        r = resolver.resolve(cwd, chain._GUARD_SESSION, env,     # st1 C4: as its chain
                             profile=env.get("CLAUDE_SESSION_PROFILE") or None, overlay={},
                             chain=True)
    except resolver.ResolveError as e:
        _die(f"{RUN}: {e}", 2)
    rn = r.sections["session"].get("run") or {}
    out, added, swallow = list(claude_args), False, None
    if chain.prompt_gap(out) is not None:
        swallow = chain.prompt_gap([*out, "x"])
        if swallow is None:
            out, added = out + [rn["prompt"]], True
    if rn.get("model") and not _on_line(out, "--model"):
        out = ["--model", rn["model"], *out]
    return out, added, swallow


def _rejoin(args) -> int:
    """`agentik session run --rejoin [SID]` (packet rj2-rejoin, design/43 items 4 to 9): the
    chain's saved start, its one first start a resume of the sitting its window closed on.
    Every refusal exits 2 and starts nothing."""
    from . import chain
    name = f"{RUN}: --rejoin"
    if args.claude_args or args.dry_run or any(
            getattr(args, k, None) is not None for k in ("chain", "cap", "floor", "settle",
                                                    "profile")):
        _die(f"{name} takes a session id alone: what the chain runs is what was saved", 2)
    if not chain.on_tty():
        _die(f"{name}: stdin or stdout is not a terminal; run it at a terminal", 2)
    env = dict(os.environ)
    why = chain.refusal([], env)
    if why:
        _die(f"{name}: {why}", 2)
    cwd, state, fx = os.getcwd(), resolver.state_dir(env), chain.Effects()
    try:
        got = chain.rejoin_find(state, None if args.rejoin is True else args.rejoin, cwd, env, fx)
    except chain.Refused as e:
        _die(f"{name}: {e}", 2)
    start = got.start
    env = got.env(env)                          # item 7: before the guards resolve
    if start["profile"] is None:
        os.environ.pop("CLAUDE_SESSION_PROFILE", None)
    else:
        os.environ["CLAUDE_SESSION_PROFILE"] = start["profile"]
    unsent, unknown = _left_out(cwd, env, start)        # row s2-run-restart-sends-prompt R4
    return chain.Chain(got.name, start["args"], state, fx,
                       lambda: chain.run_guards(cwd, env, start["flags"]),
                       argv=start["argv"], names={k: str(v) for k, v in start["names"].items()},
                       again=(start["args_again"], start["argv_again"]),
                       flags=start["flags"], rejoin=got,
                       resolved=start.get("profile_resolved") is True,
                       warnings=[REJOIN_NO_PROMPT] if unknown else (),
                       unsent=unsent, look=lambda: _charter_folder_now(cwd)).run()


def cmd_style(args) -> int:
    from . import styles
    cwd, env = os.getcwd(), os.environ
    try:
        if args.action == "init":
            if args._ux_flags.get("no_input"):
                _die("session style init requires confirmation at a terminal", 2)
            styles.init(args.name, cwd, env)
        else:
            selected = (styles.resolve(args.name, cwd, env) if args.pinned is None else
                        styles.pinned(args.name, args.pinned, cwd, env))
            print(selected.text, end="" if selected.text.endswith("\n") else "\n")
    except styles.StyleError as exc:
        _die(str(exc), 2)
    return 0


def _style_preview(args, env, role, mode, prompt=False):
    from . import styles
    try:
        selected = styles.resolve(args.style, os.getcwd(), env)
    except styles.StyleError as exc:
        _die(str(exc), 2)
    print(f"host={args.host} role={role} mode={mode} style={selected.name} "
          f"version={selected.version} sources={','.join(selected.sources)}"
          + (" prompt=run.prompt" if prompt else ""))
    return 0


def _offer_style(args, env, profile=None):
    from . import styles
    return not args._ux_flags.get("no_input") and styles.eligible(env, profile)


def _codex_session(cwd, env) -> dict:
    """The resolved session section for a supervised chain."""
    from . import chain
    return resolver.resolve(cwd, chain._GUARD_SESSION, env,
                            profile=env.get("CLAUDE_SESSION_PROFILE") or None, overlay={},
                            chain=True).sections["session"]


def _rex_foreground() -> bool:
    """Only a direct foreground command may replace itself with a shell."""
    try:
        return os.isatty(0) and os.isatty(1) and os.tcgetpgrp(0) == os.getpgrp()
    except OSError:
        return False


def _manual_launch(args) -> bool:
    """Only a new foreground invocation can authorize additional restarts."""
    return (not getattr(args, "unattended", False) and not getattr(args, "nested", False)
            and not args._ux_flags.get("no_input") and _rex_foreground())


def _run_codex(args) -> int:
    """`agentik session run --harness codex` (row s2-codex-respawn K1, K5): start `codex` with
    the profile's start prompt, and restart it at each RESPAWN charter. Every refusal before
    the first start exits 2 with one line."""
    from . import chain, codex_chain
    if getattr(args, "rejoin", None) is not None:
        _die(f"{RUN}: --rejoin is not made for a Codex chain", 2)
    env = dict(os.environ)
    prof = getattr(args, "profile", None)
    if prof is not None:
        if not prof:
            _die(f"{RUN}: --profile takes a profile's name", 2)
        env["CLAUDE_SESSION_PROFILE"] = prof
    flags = {k: _respawn_flag(k, getattr(args, k)) for k in resolver.RESPAWN_KEYS
             if getattr(args, k, None) is not None}
    dry = getattr(args, "dry_run", False)
    cwd = os.getcwd()
    given = list(args.claude_args)
    unattended = getattr(args, "unattended", False)
    if getattr(args, "diagnose", False):
        from . import codex_ready
        doc = codex_ready.doctor(env, cwd)
        if given and unattended:
            doc["errors"].append("unattended Codex does not accept host overrides")
            doc.update(ok=False, prelaunch=False)
        print(plug.dumps(doc))
        return 0 if doc["ok"] else 1
    if unattended and given:
        _die("unattended Codex does not accept host overrides", 2)
    wake_work = getattr(args, "wake_work", False)
    if wake_work:
        from . import codex_wake
        if not codex_wake.enabled(env, cwd):
            _die(f"{RUN}: --wake-work needs wake.codex: on (and lines.wake), and it is off here", 2)
    why = codex_chain.refusal(given, env, where=False)
    if why:
        _die(f"{RUN}: {why}", 2)
    if not dry and not chain.on_tty():
        _die(f"{RUN}: stdin or stdout is not a terminal; run it at a terminal", 2)
    why = codex_chain.refusal(given, env, where=not dry)
    if why:
        _die(f"{RUN}: {why}", 2)
    name = args.chain if args.chain is not None else codex_chain.default_name(cwd, env)
    if not hooks.CHAIN_RE.match(name):
        _die(f"{RUN}: chain name {name[:80]!r} refused; use 1 to 64 characters of "
             "A-Z a-z 0-9 . _ -", 2)
    try:
        chain.guards(cwd, env, flags)
        sect = _codex_session(cwd, env)
    except resolver.ResolveError as e:
        _die(f"{RUN}: {e}", 2)
    text = codex_chain.prompt(sect["run"]["prompt"])
    # Unattended work travels in the environment. Only interactive starts
    # append the separator and chain tag to this text. Fix brief 5, item 2: the chain puts
    # READY_WORK first in each generation's text with --wake-work, so it is in the count.
    told = codex_chain.READY_WORK if wake_work else ""
    length = len(told) + len(text) + (0 if unattended else 1 + len(codex_chain.tag(name)))
    style = getattr(args, "style", None)
    offer = False
    if style:
        from . import style_args
        try:
            style_args.codex(given)
        except ValueError as exc:
            _die(str(exc), 2)
        if length + len(style_args.guidance(style, "0" * 64)) > codex_chain.PROMPT_MAX:
            _die(f"{RUN}: styled prompt exceeds {codex_chain.PROMPT_MAX} characters", 2)
        offer = _offer_style(args, env, sect["profile"])
    if "\0" in text or length > codex_chain.PROMPT_MAX:
        _die(f"{RUN}: run.prompt is longer than {codex_chain.PROMPT_MAX} characters or holds "
             "a NUL", 2)
    d = _run_charter_dir(sect)
    # A dry run formats the command without using the directory. Preserve
    # that behavior, but report a malformed section instead of raising.
    if d is None and (not dry or not isinstance(sect.get("charter") or {}, dict)):
        _die(f"{RUN}: set session.charter to a mapping with a directory path in session.charter.dir", 2)
    if dry:
        if style:
            return _style_preview(args, env, sect["profile"], "interactive")
        import shutil
        program = shutil.which("codex", path=env.get("PATH")) or "codex"
        if unattended:
            from . import codex_ready
            try:
                options = codex_ready.options(given, codex_ready.doctor(env, cwd))
            except ValueError as e:
                _die(str(e), 2)
            print(shlex.join(codex_chain.command(program, options, codex_ready.START)))
            return 0
        print(codex_chain.dry_line(program, given, told + text, env, name))
        return 0
    original = None
    if getattr(args, "rex_driver", False) and not unattended and not args._ux_flags.get("no_input"):
        from . import styles
        if _rex_foreground() and styles.eligible(env, sect["profile"]):
            original = dict(os.environ)
    if env.get("CLAUDE_SESSION_PROFILE"):
        os.environ["CLAUDE_SESSION_PROFILE"] = env["CLAUDE_SESSION_PROFILE"]
    # Saved restart instructions are for the shell, not the tab's initial command.
    restart = list(args.raw_argv)
    if getattr(args, "rex_driver", False):
        restart.remove("--rex-driver")
    manual = _manual_launch(args)
    supervisor = codex_chain.Chain(
        name, given, text, resolver.state_dir(env), codex_chain.Effects(),
        lambda: chain.run_guards(cwd, env, flags, manual), cwd=cwd, charter_dir=d,
        flags=flags, unattended=unattended, style=style, offer_style=offer, wake_work=wake_work,
        by_hand=manual, argv=["agentik", "session", *restart])
    code = supervisor.run()
    # A forwarded hangup or termination can return success. Check the actual
    # termination and wait status after the chain has restored the terminal.
    if original is not None and supervisor.can_return_to_shell() and _rex_foreground():
        shell = original.get("SHELL") or "/bin/sh"
        if not os.path.isabs(shell):
            _die("Rex driver needs an absolute SHELL path")
        try:
            os.execve(shell, [shell, "-i"], original)
        except OSError as exc:
            _die(f"Rex driver could not start the interactive shell: {exc}")
    return code


def cmd_codex_statusline(args) -> int:
    """`agentik session codex-statusline` (row s2-codex-respawn K7 c)."""
    from . import codex_statusline
    return codex_statusline.serve()


def _status_codex(args) -> int:
    """`agentik session status --host codex` (row s2-codex-respawn K4, K7 b)."""
    from . import codex_chain
    env = dict(os.environ)
    cwd = os.getcwd()
    try:
        cp = float(_codex_session(cwd, env).get("checkpoint_at") or 0.8)
    except resolver.ResolveError:
        cp = 0.8
    doc, lines, code = codex_chain.status(env, cwd, cp)
    if args.json:
        print(plug.dumps({**plug.envelope("meter", doc), "ok": code == 0}))
    else:
        from . import line_inbox
        if doc.get("band"):
            lines[0] = headroom.with_warning(lines[0], env)
        count = line_inbox.summary(env, cwd, env.get("CODEX_THREAD_ID"))
        if count:
            lines.append(count)
        print("\n".join(lines), file=sys.stdout if code == 0 else sys.stderr)
    return code


# The run's first prompt as Harness reads it, which alone knows whether it may be placed. An
# environment name and no option: an older Harness ignores it and starts as it did.
HARNESS_PROMPT = "AGENTIK_START_PROMPT"


def harness_prompt(host, cwd, env) -> tuple:
    """For a run on agy or Auggie: (the run.prompt to send, None), or (None, why none goes).
    Neither host needed these settings to start, so a refused one costs the prompt alone."""
    if not agentik_setup(cwd):
        return None, f"session run: {_NO_SETUP} {host} starts with no first prompt"
    try:
        text = start_prompt(cwd, env)
    except resolver.ResolveError as e:
        return None, f"session run: {e}; {host} starts with no first prompt"
    if text.startswith("-") or "\0" in text:
        return None, (f"session run: run.prompt starts with a dash or holds a NUL character, so it is "
                      f"not sent; {host} starts with no first prompt")
    return text, None


# The options of agy and Auggie as Harness reads them (its session_loop.py, _names_no_work).
_HARNESS_TOLD = frozenset((
    "-i", "--prompt-interactive", "-p", "--print", "--prompt", "-r", "--resume", "--conversation",
    "--conversation-id", "--session-id", "-c", "--continue", "--help", "-h", "--version"))
_HARNESS_VALUED = frozenset((
    "-m", "--model", "--mode", "--add-dir", "--cwd", "--workspace", "--output-format",
    "--input-format"))
_HOST_VALUED = {
    "agy": _HARNESS_VALUED | {"--project-id", "--environment-id", "--permission-mode",
                              "--settings", "--effort"},
    "auggie": _HARNESS_VALUED | {"--workspace-root", "--rules", "--print-file"}}


def _harness_places(host, words) -> bool:
    """Whether Harness places the start prompt beside these native arguments: they hold no
    prompt, resume nothing and ask for no help. Harness decides; this is what `run` says."""
    words = iter(words)
    for word in words:
        name, inline, _ = word.partition("=")
        if word == "--":
            return next(words, None) is None
        if (not word.startswith("-") or name in _HARNESS_TOLD or word[:2] in _HARNESS_TOLD
                or (host == "auggie" and word.startswith("--session="))):
            return False
        if name in _HOST_VALUED[host] and not inline:
            next(words, None)
    return True


def _run_harness(args) -> int:
    """Give the existing interactive supervisor the terminal and the host's arguments."""
    import shutil
    from . import chain, preview

    host = args.host
    for name in ("chain", "profile", "floor", "rejoin"):
        if getattr(args, name, None) is not None:
            _die(f"session run: --{name} is unsupported for --harness {host}", 2)
    argv = ["agentik-harness", "session", "--driver", host, "--auto-rotate"]
    for name, flag in (("cap", "--max-rotations"), ("settle", "--quiet-seconds")):
        value = getattr(args, name, None)
        if value is not None:
            argv.extend([flag, str(_respawn_flag(name, value))])
    style = getattr(args, "style", None)
    env = dict(os.environ)
    env.pop(HARNESS_PROMPT, None)
    prompt, unsent = harness_prompt(host, os.getcwd(), env)
    places = _harness_places(host, args.claude_args)
    if not places:
        unsent = None
    if unsent and args.dry_run:
        print(unsent, file=sys.stderr)
    if style:
        from . import style_args
        try:
            mode = style_args.agy(args.claude_args)
        except ValueError as exc:
            _die(str(exc), 2)
        if args.dry_run:
            return _style_preview(args, env, "driver", mode, places and prompt is not None)
    elif args.claude_args:
        argv.extend(["--", *args.claude_args])
    if args.dry_run:
        sent = f"{HARNESS_PROMPT}={shlex.quote(prompt)} " if places and prompt is not None else ""
        print(sent + shlex.join(argv))
        return 0

    if preview.delegated_inside_session(env):
        _die("session run: inside an agent session. Start from a plain terminal", 2)
    if not chain.on_tty():
        _die("session run: stdin and stdout must be a terminal", 2)
    search = os.pathsep.join([env.get("PATH", os.defpath), str(Path.home() / ".local/bin")])
    binary = shutil.which(argv[0], path=search)
    if not binary:
        _die("session run: cannot find agentik-harness. Install the harness or check PATH", 2)
    key = host.upper() + "_BIN"
    command = env.get(key) or host
    executable = shutil.which(command, path=search)
    if not executable:
        _die(f"session run: cannot find {host} executable {command!r}. Check {key} and PATH", 2)
    if style:
        from . import styles
        offer = (mode == "interactive" and _offer_style(args, env)
                 and "--" not in args.claude_args)
        try:
            selected = styles.resolve(style, os.getcwd(), env, offer=offer, pin=True)
        except styles.StyleError as exc:
            _die(str(exc), 2)
        # Keep the wrapper delimiter even when agy has no options. An older harness
        # must refuse the internal option instead of sending it on to the host.
        argv.extend([f"--session-style={style}:{selected.version}", "--", *args.claude_args])
    env.update(AGENTIK_HOST=host, AGENTIK_DRIVER=host, AGENTIK_SESSION_MODE="interactive")
    env[key] = executable
    if prompt is not None:
        env[HARNESS_PROMPT] = prompt
    if unsent:
        print(unsent, file=sys.stderr)
    try:
        os.execve(binary, argv, env)
    except OSError as exc:
        _die(f"session run: cannot start agentik-harness: {exc}", 2)


def cmd_run(args, extra_env=None, writes=True) -> int:
    """`agentik session run`: start claude, and restart it at each confirmed RESPAWN
    close (respawn-r1 §3). Every refusal before the first start exits 2 with one line.
    `extra_env` (packet sr1a-review-profile A4), names the dry line shows and the chain's
    every start carries; None, as `run` itself passes, changes nothing."""
    from . import chain
    briefs = getattr(args, "brief", None)
    if briefs is not None and (len(briefs) != 1 or not args.preview):
        _die("Use one --brief FILE with --preview. Private launches are disabled.", 2)
    if getattr(args, "preview", False):
        from . import preview
        if (args.claude_args or args.rejoin is not None or args.style or args.rex_driver
                or args.dry_run or args.diagnose or args.unattended or args.wake_work
                or args.chain is not None
                or any(getattr(args, k, None) is not None for k in resolver.RESPAWN_KEYS)):
            _die("--preview checks automatic selection only. Use --harness and optional --profile", 2)
        host = args.host or "claude"
        if args.profile is not None and (not args.profile or host in ("agy", "auggie")):
            _die("--preview accepts a named profile for Claude or Codex only", 2)
        env = dict(os.environ)
        if args.profile:
            env["CLAUDE_SESSION_PROFILE"] = args.profile
        cwd = os.getcwd()
        try:
            starter = host == "claude" and run_starter(cwd, env)
            # Harness owns the other settings of its two hosts: they are read for the prompt alone.
            delegated = host in ("agy", "auggie")
            sends = delegated and harness_prompt(host, cwd, env)[0] is not None
            section = _codex_session(cwd, env) if sends or not delegated else {}
        except resolver.ResolveError as exc:
            _die(f"{RUN}: {exc}", 2)
        directory = _run_charter_dir(section)
        automatic = host == "claude" and not starter and not briefs and directory is not None
        report = preview.inspect(host, cwd, env, None if delegated else section.get("profile"),
                                 directory, starter, run=section.get("run"),
                                 brief=briefs[0] if briefs else None, prompt_sent=sends,
                                 prompt_withheld=automatic and not agentik_setup(cwd),
                                 no_input=args._ux_flags.get("no_input", False))
        print(plug.dumps(report))
        return 1 if report["blockers"] else 0
    if getattr(args, "rex_driver", False):
        if args.host != "codex":
            _die("--rex-driver requires --harness codex", 2)
        # argparse expands long-option abbreviations. Require one exact spelling
        # before the host delimiter, ignoring an optional -- before the verb.
        options = args.raw_argv[args.raw_argv.index("run") + 1:]
        if "--" in options:
            options = options[:options.index("--")]
        if args.rex_driver != 1 or "--rex-driver" not in options:
            _die("spell --rex-driver in full exactly once for a direct Rex tab", 2)
    if getattr(args, "style", None):
        if args.host not in ("codex", "agy"):
            _die("--style requires --harness codex or --harness agy", 2)
        if args.unattended or args.diagnose:
            _die("--style is unsupported with --unattended or --diagnose", 2)
    if getattr(args, "wake_work", False) and args.host != "codex":
        _die("--wake-work requires --harness codex", 2)
    if getattr(args, "host", None) == "codex":          # row s2-codex-respawn K1
        return _run_codex(args)
    if getattr(args, "unattended", False) or getattr(args, "diagnose", False):
        _die("--unattended and --diagnose require --harness codex", 2)
    if getattr(args, "host", None) in ("agy", "auggie"):
        return _run_harness(args)
    if getattr(args, "rejoin", None) is not None:
        return _rejoin(args)
    env = dict(os.environ)
    prof = getattr(args, "profile", None)
    if prof is not None:                # packet ux3-run-starter R3: the chain's profile
        if not prof:
            _die(f"{RUN}: --profile takes a profile's name", 2)
        env["CLAUDE_SESSION_PROFILE"] = prof
    flags = {k: _respawn_flag(k, getattr(args, k)) for k in resolver.RESPAWN_KEYS
             if getattr(args, k, None) is not None}       # nw6b: hold_max has no flag
    dry = getattr(args, "dry_run", False)
    cwd = os.getcwd()
    starter = run_starter(cwd, env)                    # packet ux3-run-starter R2
    named = dict(env)                   # the default chain name reads what was named
    if starter and not env.get("CLAUDE_SESSION_PROFILE"):
        env["CLAUDE_SESSION_PROFILE"] = resolver.DEFAULT_PROFILE   # R4: not st1 C4's frontier
    given, defaulted, swallow = run_defaults(cwd, env, args.claude_args)
    why = chain.refusal(given, env, where=False)       # the arguments' own refusals first
    if why:
        _die(f"{RUN}: {why}", 2)
    if defaulted and starter:           # R2: in place of akt-run R2's refusal, `-n` alike
        print("\n".join(starter_lines(env)), file=sys.stderr)
        return 2
    unsent = None
    if defaulted and not agentik_setup(cwd):        # packet ux3-starter-edges R2: a named
        unsent = given[-1]                          # profile, no charter here to read
        given, defaulted = given[:-1], False
    if not dry and not chain.on_tty():
        _die(f"{RUN}: stdin or stdout is not a terminal; run akt at a terminal", 2)
    why = chain.refusal(given, env, where=not dry)
    if why:
        _die(f"{RUN}: {why}", 2)
    name = args.chain if args.chain is not None else chain.default_name(cwd, named)
    if not hooks.CHAIN_RE.match(name):
        _die(f"{RUN}: chain name {name[:80]!r} refused; use 1 to 64 characters of "
             "A-Z a-z 0-9 . _ -", 2)
    try:
        chain.guards(cwd, env, flags)
    except resolver.ResolveError as e:
        _die(f"{RUN}: {e}", 2)
    warnings = [STARTER_WARNING] if starter else []    # R2: said once, at the chain's start
    if unsent is not None:              # its fix round F2: a refusal above stays one line
        warnings.append(RUN_NO_PROMPT)
    if swallow is not None:             # mt1 R7: refused (S31 warned): each restart would idle
        why = (f", since {swallow} takes every argument after it as its value; write "
               f"{swallow}=<value>, or" if swallow else ";")
        _die(f'{RUN}: no first prompt{why} give one: akt "<first prompt>"', 2)
    claude_args = run_args(cwd, env, given)
    minutes = chain.long_loop(given)
    if minutes is not None:
        warnings.append(f"warning: the first prompt is a /loop of {minutes:g} minutes; 60 or "
                        "more asks cloud or session before it arms, so each restart waits; "
                        "use under 60m, or none")
    if dry:                             # packet akt-run R3: the first start, as `start -n`
        import shutil
        for w in warnings:
            print(w, file=sys.stderr)
        program = shutil.which("claude", path=env.get("PATH")) or "claude"
        set_here = env.get("CLAUDE_SESSION_PROFILE") != os.environ.get("CLAUDE_SESSION_PROFILE")
        names = "".join(f"{k}={shlex.quote(str(v))} " for k, v in {     # R3, R4: run's own
            **({"CLAUDE_SESSION_PROFILE": env["CLAUDE_SESSION_PROFILE"]} if set_here else {}),
            **(extra_env or {})}.items())
        print(f"{names}{hooks.CHAIN_VAR}={shlex.quote(name)} "
              + shlex.join([program, "--session-id", chain.Effects().uuid(), *claude_args]))
        return 0
    if env.get("CLAUDE_SESSION_PROFILE"):      # R3, R4: every start, and the saved start
        os.environ["CLAUDE_SESSION_PROFILE"] = env["CLAUDE_SESSION_PROFILE"]
    for k, v in (extra_env or {}).items():      # sr1a A4: the chain's one copy carries them
        os.environ[k] = str(v)
    manual = extra_env is None and _manual_launch(args)
    return chain.Chain(name, claude_args, resolver.state_dir(env),
                       chain.Effects(), lambda: chain.run_guards(cwd, env, flags, manual),
                       argv=["agentik", "session", *args.raw_argv], warnings=warnings,
                       flags=flags, added=extra_env, unsent=unsent,
                       look=lambda: _charter_folder_now(cwd),
                       resolved=starter and not named.get("CLAUDE_SESSION_PROFILE"),
                       writes=writes).run()


def _security_models(args) -> int:
    """`agentik session security-review models [--transcript <path>]` (packet sr1b P1 to P4):
    each helper of the session and the model ids it ran on, `: ok` or `: differs` against the
    session's resolved `helpers.model`, then `pin <id>: <n> helpers, <k> differ`. The session
    is this one (`CLAUDE_CODE_SESSION_ID`, no newest-session fallback), its transcript
    meter.json's; with --transcript, that file and its stem's session. Exit 0 where one or
    more helper is found and all match, 1 where any differs or none is found, 2 for no session,
    no transcript, no configured model or a read that fails. With no session the error
    includes a fix line naming --transcript."""
    from . import security
    name = "security-review models"
    if args.harden or args.areas or args.dry_run or len(args.claude_args) > 1:
        _die(f"{name}: takes --transcript <path> alone", 2)
    env = os.environ
    if args.transcript:
        tp = os.path.abspath(args.transcript)          # V2: the reader takes an absolute path
        sid = os.path.splitext(os.path.basename(tp))[0]
    else:
        sid = sessionconfig.session_id()
        if not sid:
            _die(f"{name}: no session id (CLAUDE_CODE_SESSION_ID is not set); run inside "
                 "the review session or pass --transcript.", 2,
                 fix="agentik session security-review models --transcript <path>")
        m = meter.load(resolver.session_dir(resolver.state_dir(env), sid)) or {}
        t = m.get("transcript") if isinstance(m, dict) else None
        tp = t.get("path") if isinstance(t, dict) else None
    if not (isinstance(tp, str) and tp and os.path.isfile(tp)):
        _die(f"{name}: no transcript " + (f"at {security.shown(tp, 256)}"
                                          if isinstance(tp, str) and tp else
                                          "named by this session's meter.json"), 2)
    pin = hooks._session_pin(sid, env)
    if not pin:
        _die(f"{name}: no configured model: session {hooks._token(sid)}'s resolved profile "
             "sets no helpers.model", 2)
    try:
        seen = security.helper_models(tp)
    except security.Unread as e:
        _die(f"{name}: {e}", 2)
    differ = 0
    for agent, ids in seen.items():
        ok = all(security.matches(i, pin) for i in ids)
        differ += not ok
        print(f"{hooks._token(agent, 128)} {','.join(hooks._token(i, 128) for i in ids)}: "
              + ("ok" if ok else "differs"))
    print(f"pin {hooks._token(pin, 128)}: {len(seen)} helpers, {differ} differ")
    return 0 if seen and not differ else 1


def cmd_security_review(args) -> int:
    """`agentik session security-review` (packet sr1a-review-profile A3 to A7): a defensive
    security review of this repo, started as `run` starts a chain, from the repo's top, under
    the `security-review` profile, every helper pinned to `helpers.model`, its files in a
    run's folder under the state root. Every refusal before the start exits 2 with one line.
    Packet sr1b P1: `models`, read only as the first word after the verb, prints the
    helpers' models instead (`_security_models`); --transcript is refused without it."""
    from . import chain, gate, security
    name = "security-review"
    raw = list(getattr(args, "raw_argv", None) or [])
    at = raw.index(name) + 1 if name in raw else len(raw)
    if args.claude_args[:1] == ["models"] and raw[at:at + 1] == ["models"]:
        return _security_models(args)
    if args.transcript:
        _die(f"{name}: --transcript works only with `models`.", 2,
             fix="agentik session security-review models --transcript <path>")
    dry = bool(args.dry_run)
    try:
        picked = security.areas(args.areas)
        top = security.top(os.getcwd())
        env = {**os.environ, "CLAUDE_SESSION_PROFILE": security.PROFILE}
        try:
            r = resolver.resolve(top, chain._GUARD_SESSION, env, profile=security.PROFILE,
                                 overlay={}, chain=True)
        except resolver.ResolveError as e:
            raise security.Refused(str(e)) from None
        s = r.sections["session"]
        pin = (s.get("helpers") or {}).get("model")
        if not pin:
            raise security.Refused("the resolved profile sets no helpers.model, so no helper "
                                   "would be pinned; set it to a full model id, such as "
                                   "claude-opus-4-8")
        state = resolver.state_dir(env)
        folder = security.planned(state, top)
        given = list(args.claude_args)
        security.claude_args(given, folder, s.get("effort"), "")      # refusals first
        if not dry:
            if not chain.on_tty():
                raise security.Refused("stdin or stdout is not a terminal; run it at a "
                                       "terminal")
            why = (chain.refusal(security.claude_args(given, folder, s.get("effort"), "x"), env)
                   or security.held(state, chain.default_name(top, env)))
            if why:
                raise security.Refused(why)
            folder = security.make(state, top, gate.repo_key(top), picked, args.harden, pin)
    except security.Refused as e:
        _die(f"{name}: {e}", 2)
    if args.harden:
        print(security.HARDEN_LINE, file=sys.stderr)
    first = security.prompt(folder, picked, args.harden)
    os.chdir(top)                       # A3: the chain starts from the repo's top
    os.environ["CLAUDE_SESSION_PROFILE"] = security.PROFILE
    run = argparse.Namespace(claude_args=security.claude_args(given, folder, s.get("effort"),
                                                              first),
                             dry_run=dry, chain=None, raw_argv=args.raw_argv)
    try:
        # its session writes in the run's folder alone: it runs beside the checkout's writer
        rc = cmd_run(run, extra_env=security.names(pin, folder), writes=False)
    except SystemExit:                  # G4: a refusal after the make leaves no run folder
        if not dry:
            security.unmake(folder)
        raise
    if rc == 2 and not dry:
        security.unmake(folder)
    return rc


def _lines_open(root, sid, env) -> str | None:
    """Packet lr3-standing A4: the count of this checkout's box, as the hook says it, or None."""
    from . import lines
    try:
        t = lines.own_checkout(lines.here(env, host="claude"))
        return lines.count_line(lines.open_here(root, t, sid)) if t else None
    except (OSError, ValueError):
        return None


LINE_SANDBOX = "the state folder is outside the sandbox: run the same command with approval"
_DENIED = ("permission denied", "operation not permitted", "read-only file system")


def _denied(e) -> bool:
    """A write the sandbox refused: a PermissionError, EROFS, or a Refused raised from one."""
    seen = set()
    while e is not None and id(e) not in seen:
        seen.add(id(e))
        if isinstance(e, str):
            return e.lower().startswith(_DENIED)
        if isinstance(e, PermissionError) or getattr(e, "errno", None) == 30:
            return True
        e = e.__cause__ or e.__context__
    return False


def _line_said(make) -> None:
    """One line on stderr, `make()`'s, beside an answer that is already whole, so a fault here
    says nothing; nor is anything said where stderr is closed, since a print to no file goes to
    stdout (lr3's review 1, F4). It is one write to stderr's descriptor: a print that fails
    leaves its text in the buffer, and the flush at exit then fails again and makes the verb's
    exit 120 (its review 2, F1)."""
    if sys.stderr is None:
        return
    try:
        said = make() + "\n"
        try:
            fd = sys.stderr.fileno()
        except (AttributeError, ValueError):            # no descriptor (a capture in process)
            sys.stderr.write(said)
            return
        os.write(fd, said.encode(sys.stderr.encoding or "utf-8", "backslashreplace"))
    except Exception:                                   # noqa: BLE001 - the answer is out
        pass


def _line_told(root, ptr: dict, by) -> None:
    """Packet lr3-standing A2: one line on stderr, how the addressee stands; the id is out."""
    from . import standing
    _line_said(lambda: standing.told(root, ptr, time.time(), by))


def _line_stranded(root, here, args) -> int:
    """Packet lr4-stranded A1, A2: `line list --stranded`: the sweep's rows, or its object."""
    from . import lines, stranded
    older = stranded.OLDER if args.older is None else args.older
    got, fault = stranded.sweep(root, here, older=older, every=args.all)
    if args.json:
        print(json.dumps(got, indent=2), flush=True)
    else:
        for row in got["rows"]:
            print(stranded.text(row), flush=True)
    if fault:
        _line_said(lambda: lines._clean(f"line list: {fault}; this checkout alone is covered"))
    for d in got["unread"]:
        _line_said(lambda: f"line list: not read: {d}")
    return 0


def _line_wait(root, env) -> int:
    """Packet lr5-wake A1, A2: the hook's payload on stdin; `waiter.WAKE` for a wake, else 0. A
    terminal's shell sends no payload, so it is answered at once."""
    from . import waiter
    try:
        raw = "" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.read()
        payload = json.loads(raw)
    except (OSError, ValueError, RecursionError):
        return 0
    return waiter.wait(root, payload, env) if isinstance(payload, dict) else 0


def _line_wake(root, env, args) -> int:
    """design/73 section 4: `line wake take` and `return`, for a supervisor. One JSON object on
    stdout; 2 for a usage error, 1 where a `return` is not written."""
    from . import line_wake
    why = line_wake.usage(getattr(args, "conversation", None), getattr(args, "supervisor", None),
                          getattr(args, "began", None), args.wake)
    if why:
        print(f"line wake {args.wake_act}: {why}", file=sys.stderr)
        return 2
    if args.wake_act == "take":
        got = line_wake.take(root, env, args.dir, args.conversation, int(args.supervisor),
                             args.began, args.wake, args.profile)
        print(json.dumps(got), flush=True)
        return 0
    try:
        back = line_wake.give_back(root, args.dir, args.wake)
    except (OSError, line_wake._Late) as e:
        print(f"line wake return: the record of wakes is not written ({type(e).__name__})",
              file=sys.stderr)
        return 1
    print(json.dumps({"form": line_wake.FORM, "returned": back}), flush=True)
    return 0


def cmd_line(args) -> int:
    """`agentik session line send|list|inbox|show|close|wait` (packet in3-line): a pointer under the
    state root, never a file of a checkout. Codex uses the shell's working directory.
    Claude prefers its project directory. `send --text` (packet in5t-line-text) reads neither:
    a text line names no sender and works from any folder. A refusal is exit 2 with its reason."""
    from . import lines
    env = os.environ
    root = resolver.state_dir(env)
    verb = args.line_verb
    text = getattr(args, "text", None) if verb == "send" else None
    start = None if text is not None else lines.here(env)   # in5t R2: a text names no sender
    # Keep one private sender identity across send, inbox, show and close, even
    # when the Codex process inherited the outer session's environment.
    # design/73 section 4 item 3: an Auggie session by its conversation, where neither is set.
    by = env.get("CODEX_THREAD_ID") or env.get("CLAUDE_CODE_SESSION_ID") \
        or env.get("AUGMENT_CONVERSATION_ID")
    try:
        if verb == "wait":
            return _line_wait(root, env)
        if verb == "wake":
            return _line_wake(root, env, args)
        if verb == "send":
            def wrote(lid, ptr):                # lr3 A2: the id alone, then how they stand
                print(lid, flush=True)
                _line_told(root, ptr, by)
            if text is None:
                lines.send(root, args.checkout, args.file, start, by=by, wrote=wrote)
            else:
                lines.send_text(root, args.checkout, text, by=by, wrote=wrote)
            return 0
        if verb == "show":
            fault = lines.mark_opened(root, args.id, lines.own_checkout(start), by)
            got = lines.show(root, args.id)
            if got is None:
                raise lines.Refused(f"line show: no line {args.id[:40]!r}")
            got.get("pointer", {}).pop("by", None)
            print(json.dumps(got, indent=2))
            if fault and got["state"] != "opened":
                _line_said(lambda: f"line show: receipt not recorded ({fault}). "
                           + (LINE_SANDBOX.capitalize() + ". " if _denied(fault) else "")
                           + "A receipt is optional for a reply. Retry with permission to write "
                           f"session state only if you need the receipt ({lines.SHOW} {args.id}).")
                return 1
            return 0
        sweep = verb == "list" and args.stranded
        if verb == "list" and not sweep and (args.all or args.older is not None):
            raise lines.Refused("line list: --older and --all go with --stranded")
        here = lines.own_checkout(start)
        if here is None and not (sweep and args.all):
            raise lines.Refused(lines._clean(f"line {verb}: {start} is in no checkout"))
        if verb == "inbox":
            from . import line_inbox
            return line_inbox.run(root, here, env, by, args.after, args.timeout)
        if sweep:
            return _line_stranded(root, here, args)
        if verb == "close":
            back, why = lines.close(root, here, args.id, args.how, args.note, by=by)
            print(back if back else f"line close: {args.id} closed as {args.how}; no line "
                                    f"back: {why}")
            return 0
        got = lines.listing(root, here)
        if args.json:
            print(json.dumps(got, indent=2))
            return 0
        hidden = 0
        for part, word in (("to", "from"), ("sent", "to")):
            shown = [it for it in got[part]       # ux10 R2: open lines, unless --closed
                     if args.closed or not str(it.get("state")).startswith("closed")]
            hidden += len(got[part]) - len(shown)
            print(f"{'addressed to this checkout' if part == 'to' else 'sent'}: "
                  f"{len(shown) or 'none'}")
            for it in shown:
                who = (lines.NO_SENDER if word == "from" and word in it and it[word] is None
                       else os.path.basename(it.get(word) or "") or "?")
                st = it["state"] + (f" {it['age']}" if "age" in it else "")    # lr3 A3
                print(f"  {it['id']}  {st}  {word} {who}: {it.get('head') or ''}"
                      .rstrip(": "))
        if hidden:
            print(f"closed: {hidden}, not shown; --closed shows them")
        return 0
    except lines.Refused as e:
        _die(str(e) + (f" ({LINE_SANDBOX})" if _denied(e) else ""), 2)
    except OSError as e:
        _die(f"line {verb}: {e.strerror or e}" + (f" ({LINE_SANDBOX})" if _denied(e) else ""), 2)


def cmd_gate(args) -> int:
    """`agentik session gate run|wait|status|land|publish` (design/gate-r1.md): the per-Mac gate queue.
    `run` and `wait` refuse with 2; `wait` exits 0 whatever the gate's code (the agentik
    guide's rule: exit codes report the task, not the content), the job's code with
    --strict (packet FW2), 1 past --timeout; `land` exits the landing's code (packet FW4c);
    `publish` pushes main's proven head in this process (packet land5-publish, publish.py);
    `show` prints one entry, the names and no value of its environment (gs1-gate-env);
    `status --repo PATH` lists that folder's jobs and every result kept for it, each with its
    head, a read that exits 0 (packet rw3-gate-repo); `import-results` writes the kept results
    into the machine's store (hq ADR 138); `serve` is the runner, internal."""
    from pathlib import Path
    from . import gate
    env = os.environ
    root = Path(args.root) if getattr(args, "root", None) else resolver.state_dir(env)
    verb = args.gate_verb
    if verb == "serve":
        return gate.serve(root)
    if verb == "wait" and args.chain:
        return _gate_wait_chain(root, args, env)
    if verb == "wait" and args.id is None:
        _die("gate wait requires a gate id or --chain.", 2,
             fix="agentik session gate status")
    if verb == "wait":
        own = _own_entry(root, env)
        target = next((e for e in gate.entries(root) if e["id"] == args.id), None)
        if own and target and not gate.result_path(root, args.id).exists() \
                and gate.entry_key(target) == gate.entry_key(own):
            _die(f"gate wait: this is gate job {own['id'][:40]}; {args.id[:40]} is queued on its "
                 "own repo and waits behind it until the wall cuts it: wait from outside the "
                 "job", 2)
        return _gate_wait(root, args.id, args.timeout, args.json, args.strict, observe=True)
    if verb == "land":
        return _gate_land(root, args, env)
    if verb == "train":                                   # sq2a-train
        return _gate_train(root, args, env)
    if verb == "drop":                                    # hw5 F4
        rc, text = gate.drop(root, args.id)
        if rc == 2:
            _die(text, 2)
        print(text, flush=True)
        if rc == 0:
            _store_failed_of(root, text)
        return rc
    if verb == "show":                                    # gs1-gate-env, G4
        doc = gate.show(root, args.id)
        if doc is None:
            _die(f"gate show: no gate {args.id[:40]!r} under {gate.gate_dir(root)}.", 2,
                 fix="agentik session gate status")
        print(json.dumps(doc, indent=2), flush=True)
        return 0
    if verb == "import-results" and args.check:           # s2-gate-import-drift R3, R5
        return _gate_import_check(root, env)
    if verb == "import-results":                          # hq ADR 138
        try:
            print(f"imported {gate.import_results(root, env)}", flush=True)
        except gate.GateError as err:
            _die(f"gate import-results: {err}", 2)
        return 0
    if verb == "publish":
        from . import publish
        if args.in_job:                                   # pp1 R2: publish's check job
            return publish.check_job(list(args.repos) if not (args.dry_run or args.install)
                                     else [], root, env.get(gate.JOB_MARK))
        return publish.main(list(args.repos), root, env, dry=args.dry_run, install=args.install)
    if verb == "status" and args.chain is not None:
        name = gate.environment_chain(env, args.chain)
        if not name:
            _die("gate status --chain: no chain is named, and the environment names none",
                 2)
        if args.json:                                  # rs2-service-profile R10: reads only
            print(json.dumps(gate.chain_status(root, name, time.time()), allow_nan=False),
                  flush=True)
            return 0
        lines = gate.chain_status_lines(root, name, time.time())
        print("\n".join(lines), flush=True)
        for line in lines:
            _store_failed_of(root, line)
        return 0
    if verb == "status":
        st = gate.status(root, time.time(), repo=getattr(args, "repo", None),
                         largest=_disk_largest(env, root))      # hw6 fix 1, F1 and F4
        est = gate.entry_estimates(root)
        t = _ux_term(args)
        if args.json:
            t.json(plug.envelope("gate", {**st, "est": est}))
        else:
            print("\n".join(gate.render_status(st, est, root=root, term_inst=t)))
            drift = gate.drift_status_line(root, env)     # s2-gate-import-drift R1, R4
            if drift is not None:
                print(drift, flush=True)
        return 0
    command = list(args.command)
    if command[:1] == ["--"]:
        command = command[1:]
    within = _gate_within(args)
    if args.json and not args.no_queue:
        _die("gate run: --json is for --no-queue", 2)
    if args.no_queue and (within is not None or args.wait):
        _die("gate run: --no-queue probes or waits itself; not with --wait or --within", 2)
    if args.no_queue and args.in_job:                     # ss1-...-2 R3: before the check runs
        _die("gate run: --no-queue probes the slot; not with --in-job, the check job's own form",
             2)
    if args.light:                                        # hw5 F2
        if args.check or args.in_job:
            _die("gate run: --light is for a short job; a check is never light", 2)
        if args.wall is not None and args.wall > gate.LIGHT_WALL:
            _die(f"gate run: --light runs at most {gate.LIGHT_WALL} s, not "
                 f"{getattr(args.wall, 'flag', '--wall')} {args.wall}", 2)
        if gate.land_branch(command) is not None:
            _die("gate run: --light is for a short job; a landing is never light", 2)
    if args.jvm and args.mem is None:                     # hw6 B1
        _die("gate run: --jvm says the heap as --mem MB; give --mem", 2)
    if args.check or args.in_job:
        checked = _gate_check(root, args, env, command)
        if isinstance(checked, int):
            return checked
        command = checked
        if not args.fresh and not args.no_queue and _gate_kept(root, args.repo):     # hw1 W3: nothing queued
            return 0
    own = _own_entry(root, env)
    if args.wait and own and os.path.isdir(args.repo) \
            and gate.repo_key(os.path.realpath(args.repo)) == gate.entry_key(own):
        _die(f"gate run: this is gate job {own['id'][:40]}; a job queued here on its own repo "
             "waits until the wall cuts it: run the command directly, or queue it without "
             "--wait", 2)
    tree = gate.clean_tree(os.path.realpath(args.repo)) if os.path.isdir(args.repo) else None
    try:                             # sw12a, n426: where this caller's result line would go
        to = gate.resolve_caller(args, env)
        to = gate.chain_for(root, env, to, named=args.session is not None) or to
    except gate.GateError:
        to = None                    # refused below, as at the pin, where no job is open
    hit = None if (args.fresh or args.no_queue) else gate.open_entry(
        root, args.repo, command, tree, to=to,
        locks=[gate.lock_path(p) for p in args.lock or []])
    if hit is not None and own is not None and hit[0]["id"] == own["id"]:
        hit = None                   # hw1 R4: never its own open entry; queued as at the pin
    if hit is not None:                                  # hw1 W4: the open job, not a second
        e, state = hit
        print(f"open {e['id']} {state} repo {e['repo']}; result "
              f"{gate.result_path(root, e['id'])}", flush=True)
        if within is not None:
            return _gate_within_wait(root, e, within)
        return _gate_wait(root, e["id"], None, False) if args.wait else 0
    if args.check and not args.in_job:                   # n914: the landing's screen first
        began = time.monotonic()
        screened = _gate_screen(args.repo)
        if screened is not None:
            return screened
        if within is not None:                           # review 1, F1: its time is the caller's
            within = max(0.0, within - (time.monotonic() - began))
    busy_box: list = []
    now = time.time()
    slot_key = gate.repo_key(os.path.realpath(args.repo)) \
        if (args.no_queue and os.path.isdir(args.repo)) else None

    def unless_busy():
        b = gate.busy_slot(root, slot_key, args.priority, now)
        if b is not None:
            busy_box.append(b)
        return b

    try:
        caller = gate.resolve_caller(args, env)
        wall = args.wall if args.wall is not None else \
            gate.LIGHT_WALL if args.light else \
            _gate_wall(env, root, command, args.repo) if args.check or args.in_job else \
            _gate_wall(env)                          # p1b change 3: a check's own history
        e = gate.enqueue(root, args.repo, command, dict(env), args.lock or [], wall,
                         args.label or "", caller, now,
                         named=args.session is not None, tree=tree,  # nw2 R1: a session, no chain
                         priority=args.priority, light=args.light,   # hw5 F1, F2
                         rerun=True,          # build 2, S1: the verb's job alone may be rerun
                         cpu=args.cpu, mem_mb=args.mem, jvm=args.jvm,   # hw6 B1
                         classes=gate._config(env).get("classes"),
                         unless=unless_busy if args.no_queue else None)
    except gate.GateError as err:
        _die(f"gate run: {err}", 2)
    if busy_box:
        b = busy_box[0]
        if args.json:
            print(json.dumps(b), flush=True)
        else:
            print(f"busy: {len(b['ahead'])} of this repo's jobs ahead, position {b['position']}; "
                  "queued nothing", flush=True)
        return 3
    gate.spawn_serve(root)
    # hw1 W1: under --within (and ss1 R7: --no-queue) the queued line goes to stderr, so stdout is the one outcome.
    print(f"queued {e['id']} position {gate.position(root, e['id'])} repo {e['repo']} "
          f"caller {caller[:8] if caller else 'none'}; result {gate.result_path(root, e['id'])}",
          flush=True, file=sys.stderr if (within is not None or args.no_queue) else sys.stdout)
    # Packet FW2 R5: the estimate on stderr, so run's stdout stays the queued line alone.
    got = gate.key_estimates(root, e["command"]).get(e["key"])     # nw2 R7: this command's
    if got is not None:
        print(f"est {gate.est_text(got[0])} min: the median of this repo's last {got[1]} greens",
              file=sys.stderr, flush=True)
    if args.no_queue:
        rc, result = gate.wait(root, e["id"], follow=True)
        if rc != 0 or result is None:
            _die(f"gate run: {e['id']} has no result under {gate.gate_dir(root)}", 1)
        code = gate.strict_code(result)
        if args.json:
            print(json.dumps({"busy": False, **result}), flush=True)
        else:
            print(gate.wait_line(result), flush=True)
        gate.say_store_failed(result)
        if code != 0 and not args.json:
            for ln in gate.log_lines(result.get("log"))[-gate.TAIL:]:
                print(ln)
        return 0 if code == 0 else 1
    if within is not None:
        return _gate_within_wait(root, e, within)
    return _gate_wait(root, e["id"], None, False) if args.wait else 0


HELD_MOST = 120             # the bytes of a hold `--within`'s queued line names (hw6 fix 1, A4)


def _held_by(root, gid: str) -> str | None:
    """What holds a queued entry, in `gate status`'s words, cut to `HELD_MOST`; None where
    nothing does or the gate cannot be read."""
    from . import gate
    try:
        st = gate.status(root, time.time())
    except Exception:                                   # noqa: BLE001 - the line goes on
        return None
    why = next((x.get("wait") for x in st.get("queued") or [] if x.get("id") == gid), None)
    if not isinstance(why, str) or not why:
        return None
    return why if len(why.encode()) <= HELD_MOST else gate._label(why, HELD_MOST)


def _disk_largest(env, root):
    """hw6 fix 1, F1 and F4: a disk hold's reader names its volume's largest consumer from the
    roots `machine status` sizes, read at most once a call, in the reader's own process."""
    from . import machine
    rows: list = []

    def largest(folder):
        if not rows:
            roots = _machine_roots(env, root)
            roots.setdefault("gocache", machine.gocache(machine.default_probe()))
            rows.append(machine.consumers(roots))
        try:
            dev = os.stat(folder).st_dev
        except (OSError, TypeError, ValueError):
            return None
        for r in rows[0]:
            try:
                if r.get("gb") is not None and os.stat(r["path"]).st_dev == dev:
                    return f"largest {r['path']} {r['gb']:g} GB ({r['kind']})"
            except (OSError, KeyError, TypeError, ValueError):
                continue
        return None
    return largest


def _gate_within(args) -> int | None:
    """hw1 W1: `--within`'s seconds, a whole number from 1 to `gate.WITHIN_MOST`; anything else,
    or `--within` beside `--wait`, refused with 2 before anything is queued."""
    from . import gate
    raw = getattr(args, "within", None)
    if raw is None:
        return None
    if args.wait:
        _die("gate run: --within is the bounded wait; give it or --wait, not both", 2)
    if not (raw.isascii() and raw.isdigit()) or not 1 <= int(raw) <= gate.WITHIN_MOST:
        _die(f"gate run: --within takes a whole number of seconds from 1 to {gate.WITHIN_MOST}, "
             f"not {raw[:20]!r}", 2)
    return int(raw)


def _store_failed_of(root, line: str) -> None:
    """s2-gate-import-drift R11: `gate.say_store_failed` for the job a printed result line
    names, `gate <id> <repo>: ...`: a dropped rerun's line is its first's."""
    from . import gate
    words = line.split(" ", 2)
    if words[0] == "gate" and len(words) == 3 and gate.ID.match(words[1]):
        gate.say_store_failed(gate._load(gate.result_path(root, words[1])))


def _gate_import_check(root, env) -> int:
    """`gate import-results --check` (R3, R5, R7): writes nothing; a line for the jobs with no
    row, one for those whose row differs and one for those no import can prove, and 1 for any;
    `not imported 0` and 0 at none; 2 with no store, or one that cannot be read in its limit."""
    from . import gate
    got = gate.store_compare(root, env)
    if got is None:
        _die(f"gate import-results --check: no store at {gate.store_path(env)}; "
             "`agentik work import-rows` makes it", 2)
    found, why = got
    if why is not None:
        _die(f"gate import-results --check: {gate.drift_line(None, why)}", 2)
    lines = gate.compare_lines(*found)
    print("\n".join(lines) or "not imported 0", flush=True)
    return 1 if lines else 0


def _gate_within_wait(root, e: dict, within: int) -> int:
    """hw1 W1: wait at most `within` seconds, as `gate wait` polls; the result's line, the log's
    last lines on a red, and the job's code; else the queued line, and 75."""
    from . import gate
    rc, result = gate.wait(root, e["id"], timeout=within)
    if rc == 2:
        _die(f"gate run: gate {e['id']} is neither queued nor done under {gate.gate_dir(root)}", 2)
    gid = e["id"]
    if rc == 0 and gate.followed(root, gid) != gid:          # hw5 F3: a load flake's rerun
        rc, gid = 1, gate.followed(root, gid)
    if rc == 1:
        got = gate.key_estimates(root, e.get("command")).get(gate.entry_key(e))
        est = f", est {gate.est_text(got[0])} min" if got is not None else ""
        why = _held_by(root, gid)                                # hw6 fix 1, A4
        held = f", held by {why}" if why else ""
        print(f"queued {gid}{est}{held}: write the id in your hand-back and end your turn",
              flush=True)
        return gate.QUEUED
    print(gate.wait_line(result), flush=True)
    gate.say_store_failed(result)
    if gate.strict_code(result) != 0:
        for ln in gate.log_lines(result.get("log"))[-gate.TAIL:]:
            print(ln)
    return gate.strict_code(result)


def _gate_kept(root, repo) -> bool:
    """hw1 W3: True, `kept <id>` and that result's line printed, where a kept check of this
    clean worktree's head holds (`land.kept_for_run`) and that id's result is green and not cut
    (review 1, R1); False, nothing printed, else."""
    from . import gate, land
    gid, _ = land.kept_for_run(root, repo)
    result = gate._load(gate.result_path(root, gid)) if gid else None
    if not isinstance(result, dict) or gate.strict_code(result) != 0 \
            or result.get("cut") is not None:
        return False
    print(f"kept {gid}", flush=True)
    print(gate.wait_line(result), flush=True)
    gate.say_store_failed(result)
    return True


def _gate_screen(repo) -> int | None:
    """n914: `land.check_screen` of the worktree before its check is queued. Where settle
    refuses, its lines on stderr, the landing's red on stdout, exit 1 and nothing queued; an
    error of the screen is one line on stderr and the check is queued (None), as where the
    screen does not apply."""
    from . import land
    real = os.path.realpath(repo)
    try:
        why = land.check_screen(real)
    except land.Red as red:
        for line in (red.note or "").splitlines():
            print(line, file=sys.stderr)
        head = land._rev(real, "HEAD") or "?"
        from . import gate
        print(f"gate run --check: red {red.step} exit {red.code}, nothing queued: the landing "
              f"of {gate._branch(real)} at {head[:12]} would be refused", flush=True)
        return red.code
    if why:
        print(f"gate run --check: the settle screen failed, so the check is queued and the "
              f"landing screens again: {why}", file=sys.stderr, flush=True)
    return None


def _gate_check(root, args, env, command):
    """`gate run <worktree> --check` (packet nw5-check-proof R3): the job's command, the
    in-job form, or a refusal, exit 2 and nothing queued: a command after it, a folder that is
    not there, a tree whose status is not empty, untracked files counted, read as the landing
    reads its worktree, or a `gate.checkout` at main that no reader takes. Where that key is
    `commit` the job's command also holds the head and the common directory (`land.queued_form`).
    `--in-job` is the job: the one function there, only inside a job."""
    from . import gate, land
    if args.in_job and not args.check:
        _die("gate run: --in-job is the --check job's own form", 2)
    if command and not args.in_job:
        _die("gate run --check runs make check itself: no command after it", 2)
    if args.in_job:
        mark = env.get(gate.JOB_MARK) or ""
        if not gate.ID.match(mark):
            _die("gate run --check --in-job runs only inside a gate job, which sets "
                 f"{gate.JOB_MARK}; queue it: agentik session gate run <worktree> --check", 2)
        words = [args.repo, *command]
        if gate.check_worktree([*gate.self_argv(), *gate.CHECK_JOB, *words]) is None:
            _die("gate run --check --in-job takes one word or three: the worktree, and with it "
                 "the commit's full sha and the repository's common directory", 2)
        return land.check_main(words, root, mark)
    if not os.path.isdir(args.repo):
        _die(f"gate run --check: no such directory: {args.repo}", 2)
    real = os.path.realpath(args.repo)
    try:
        dirt = land.worktree_dirt(real, env=land.bare_env())
    except land.Red as red:
        _die(f"gate run --check: {red.note}", 2)
    if dirt:
        _die(f"gate run --check: {real} is not clean, so its check proves no tree "
             f"({len(dirt)} status lines; the first: {dirt[0][:80]})", 2)
    marks = land.index_marks(real)      # brief 2, R3: what status never shows
    if marks is None:
        _die(f"gate run --check: cannot read the index of {real}", 2)
    if marks:
        _die(f"gate run --check: {real} is not clean, so its check proves no tree "
             f"({len(marks)} index entries marked skip-worktree or assume-unchanged; "
             f"the first: {marks[0][:80]})", 2)
    try:
        form = land.queued_form(real)
    except land.Red as red:
        _die(f"gate run --check: {red.note}", 2)
    return [*gate.self_argv(), *gate.CHECK_JOB, real, *form]


def _own_entry(root, env) -> dict | None:
    """fw5 R5: the entry of this state root that `$CLAUDE_SESSION_GATE_JOB` names, or None."""
    from . import gate
    mark = env.get(gate.JOB_MARK) or ""
    if not gate.ID.match(mark):
        return None
    return next((e for e in gate.entries(root) if e["id"] == mark), None)


def cmd_reconcile(args) -> int:
    """`agentik session reconcile [--json] [--force]` (packet R2): R1's detectors over the
    tree the cwd's `session.reconcile` names, when `every` hours have passed since the last
    record. 0 clean or not due, 1 a finding flagged and nothing else, 2 the config, an
    unwritable record or any other error, one line and never a traceback (R2's review fold,
    F4)."""
    from .reconcile import runner

    def warn(line):
        print(line, file=sys.stderr)
    try:
        code, lines, doc = runner.run(os.getcwd(), dict(os.environ), time.time(), args.force,
                                      warn=warn)
    except runner.ConfigError as e:
        for line in str(e).splitlines():
            print(f"error: agentik-session reconcile: {line}", file=sys.stderr)
        return 2
    except OSError as e:
        _die(f"agentik-session reconcile: the record was not written ({e})", 2)
    except Exception as e:                       # noqa: BLE001  (exit 1 is flagged alone)
        why = " ".join(str(e).split()) or "no message"
        _die(f"agentik-session reconcile: {type(e).__name__}: {why}", 2)
    if args.json:
        print(json.dumps(doc, indent=2))
    else:
        for line in lines:
            print(line)
    return code


def cmd_unattended(args) -> int:
    """`agentik session unattended run|status|report` (hq design/07 §2): the unattended
    loop. `run` exits 0 on queue-spent, until or max-rows, 3 on
    another stop, 2 on a refusal before the first row; `status` exits 0; `report` 0, 2 for
    an unknown run."""
    from . import unattended
    if args.unattended_verb == "status":
        if args.live:                   # row n92 (R2): the suite's read, null when none is live
            st = unattended.live(os.environ, time.time())
            print(json.dumps(plug.envelope("unattended", st), indent=2) if args.json
                  else "\n".join(unattended.status_lines(st)) if st else "no live run")
            return 0
        st = unattended.status(os.environ, time.time())
        print(json.dumps(plug.envelope("unattended", st), indent=2) if args.json
              else "\n".join(unattended.status_lines(st)))
        return 0
    if args.unattended_verb == "report":
        d = unattended.find_run(os.environ, args.run)
        if d is None and args.run is not None:
            _die(f"unattended report: no run {args.run[:40]!r} under "
                 f"{unattended.runs_dir(os.environ)}", 2)
        print(unattended.report(d) if d else "no run yet", end="" if d else "\n")
        return 0
    keep = [r for r in (args.rows or "").split(",") if r] or None
    try:
        return unattended.run(args.repo, keep, until=args.until, max_rows=args.max_rows,
                         land=args.land)
    except unattended.UnattendedError as err:
        _die(f"unattended run: {err}", 2)


def _gate_land(root, args, env) -> int:
    """`gate land <repo> <branch> <sha> <merge-file>` (packet FW4c): one landing as one gate
    job, the job `gate land --in-job` with the same four, absolute. Stdout is one line, the
    land line, last; the queued line and wait's go to stderr; the exit is the job's
    (`wait --strict`'s). The verdict is the log's last land line of this repo, never the log's
    last line (fold r1, F1); an ok line is exit 0, since the steps write it last, so a code
    after it is the gate's (125, the runner died), not the job's. A job's log with no land
    line of this repo reads `red gate`, never ok. `--in-job` is that job: it runs the steps
    here, and only inside a gate job. `--push` (packet land5-publish R9) refuses a caller that
    may not push before it queues, then runs publish.py's turn for the repo after an ok land
    line, its line after the land line; never with `--in-job`. `--install` (packet land5b-install)
    refuses as `--push` does, then follows the publish line with deliver.py's install line, or
    with no `--push` follows an ok land line with it, on the same pushed rule."""
    from . import deliver, gate, land, publish
    mark = env.get(gate.JOB_MARK) or ""
    if args.push or args.install:
        if args.in_job:
            print("land-step: --push and --install run in the caller's own process, never in "
                  "the job; " + land.USAGE, file=sys.stderr)
            print("land ?: red usage exit 2", flush=True)
            return 2
        why = publish.refusal(env)
        if why:
            print("land-step: " + why, file=sys.stderr)
            print("land ?: red caller exit 1", flush=True)
            return 1
    if args.dry_run:
        # land4 R11: the reads alone, here, in a job or not; nothing queued, nothing written.
        code = land.main(list(args.args), None, dry=True, root=root, fresh=args.fresh)
        if code != 0 or not (args.push or args.install):
            return code
        if args.push:
            return publish.after_land(args.args[0], root, dry=True, install=args.install, env=env)
        return _install_line(deliver, args.args[0], root, env, dry=True)
    if args.in_job:
        if not mark:
            _die("gate land --in-job runs only inside a gate job, which sets "
                 f"{gate.JOB_MARK}; queue it: agentik session gate land <repo> <branch> <sha> "
                 "<merge-file>", 2)
        # gl1 R5: the job's own log, where a red check's stop line is read (land.log_size
        # trusts it only when it is the job's stderr).
        log = str(gate.entry_dir(root, mark) / "log") if gate.ID.match(mark) else None
        return land.main(list(args.args), log, root=root, gid=mark)
    if mark:
        _die(f"gate land: this is gate job {mark[:40]}; a landing queued here waits on its "
             "own repo until the wall cuts it: run gate land --in-job", 2)
    if len(args.args) != 4:
        print("land-step: " + land.USAGE, file=sys.stderr)
        print("land ?: red usage exit 2", flush=True)
        return 2
    try:
        repo = land.resolve_repo(args.args[0])
    except land.Red as red:
        print(f"land-step: {red.note}", file=sys.stderr)
        print(f"land {os.path.basename(os.path.normpath(args.args[0]))}: red repo exit 1",
              flush=True)
        return 1
    name = os.path.basename(repo)
    if not os.path.isdir(repo):
        print(f"land-step: no such directory: {repo}", file=sys.stderr)
        print(f"land {name}: red repo exit 1", flush=True)
        return 1
    branch, sha, merge = args.args[1], args.args[2], os.path.abspath(args.args[3])
    command = [*gate.self_argv(), "gate", "land", "--in-job", repo, branch, sha, merge]
    try:
        caller = gate.resolve_caller(args, env)
        wall = args.wall if args.wall is not None else _gate_wall(env)
        # nw5 R6: --fresh travels in the entry's env, never as a word of the job's command.
        job_env = {k: v for k, v in env.items() if k != land.FRESH}
        if args.fresh:
            job_env[land.FRESH] = "1"
        e = gate.enqueue(root, repo, command, job_env, [], wall, f"land {branch}", caller,
                         time.time(), named=args.session is not None, priority=True,  # hw5 F1
                         cpu=getattr(args, "cpu", None),
                         classes=gate._config(env).get("classes"))                   # hw6 B1
    except gate.GateError as err:
        _die(f"gate land: {err}", 2)
    gate.spawn_serve(root)
    print(f"queued {e['id']} position {gate.position(root, e['id'])} repo {e['repo']} "
          f"caller {caller[:8] if caller else 'none'}; result {gate.result_path(root, e['id'])}",
          file=sys.stderr, flush=True)
    rc, result = gate.wait(root, e["id"])
    if rc != 0 or result is None:
        _die(f"gate land: {e['id']} has no result under {gate.gate_dir(root)}", 1)
    print(gate.wait_line(result), file=sys.stderr, flush=True)
    gate.say_store_failed(result)
    code = gate.strict_code(result)
    line = gate.last_line(result.get("log"), e["id"], f"land {name}: ") or ""
    if line.startswith(f"land {name}: ok "):
        code = 0
    else:
        code = code or 1
        if not line.startswith(f"land {name}: red "):
            line = f"land {name}: red gate exit {code}"
    print(line, flush=True)
    if args.push and code == 0:
        return publish.after_land(repo, root, install=args.install, env=env)
    if args.install and code == 0:
        return _install_line(deliver, repo, root, env)
    return code


def _gate_train(root, args, env) -> int:
    """`gate train <repo> <branch> <sha> <merge-file> <branch> <sha> <merge-file>...` (packet
    sq2a-train): two or more cars landed as one gate job, `gate train --in-job` with the repo
    and the triples, absolute; the job is train.py's. One car is `gate land` of it (R2), its
    flags passed. A count other than 1 + 3n or a branch twice is `red usage exit 2`, nothing
    queued. Stdout is the log's land and train lines of this repo, in order; a log with no
    train line reads `red gate` last; the exit is the job's. `--push` and `--install` (packet
    sq2b-train-publish, R1) refuse as `gate land`'s do, `train ?: red usage exit 2` with
    `--in-job` and `train ?: red caller exit 1` for a caller that may not push, before it
    queues; after an ok train line `--push` runs publish.py's turn once, `--install` alone
    deliver.py's install line once; the exit is the train's when red, else theirs."""
    from . import deliver, gate, land, publish, train
    words = list(args.args)
    if len(words) == 4:
        one = argparse.Namespace(**{**vars(args), "args": words, "dry_run": False,
                                    "fresh": False})
        return _gate_land(root, one, env)
    if args.push or args.install:
        if args.in_job:
            print("train-step: --push and --install run in the caller's own process, never in "
                  "the job; " + train.USAGE, file=sys.stderr)
            print("train ?: red usage exit 2", flush=True)
            return 2
        why = publish.refusal(env)
        if why:
            print("train-step: " + why, file=sys.stderr)
            print("train ?: red caller exit 1", flush=True)
            return 1
    try:
        name = os.path.basename(land.resolve_repo(words[0])) if words else "?"
    except land.Red:
        name = "?"
    why = train.shape(words)
    if why:
        print(f"train-step: {why}; {train.USAGE}", file=sys.stderr)
        print(f"train {name}: red usage exit 2", flush=True)
        return 2
    mark = env.get(gate.JOB_MARK) or ""
    if args.in_job:
        if not mark:
            _die("gate train --in-job runs only inside a gate job, which sets "
                 f"{gate.JOB_MARK}; queue it: agentik session gate train <repo> <branch> <sha> "
                 "<merge-file>...", 2)
        log = str(gate.entry_dir(root, mark) / "log") if gate.ID.match(mark) else None
        return train.main(words, log, root=root, gid=mark)
    if mark:
        _die(f"gate train: this is gate job {mark[:40]}; a train queued here waits on its "
             "own repo until the wall cuts it: run gate train --in-job", 2)
    repo = land.resolve_repo(words[0]) if name != "?" else None
    if repo is None or not os.path.isdir(repo):
        print(f"train-step: no repo at {words[0]}", file=sys.stderr)
        print(f"train {name}: red repo exit 1", flush=True)
        return 1
    triples = []
    for i in range(1, len(words), 3):
        triples += [words[i], words[i + 1], os.path.abspath(words[i + 2])]
    command = [*gate.self_argv(), *gate.TRAIN_JOB, repo, *triples]
    try:
        caller = gate.resolve_caller(args, env)
        wall = args.wall if args.wall is not None else _gate_wall(env)
        e = gate.enqueue(root, repo, command, dict(env), [], wall,
                         "train " + "+".join(words[1::3]), caller, time.time(),
                         named=args.session is not None, priority=True,
                         cpu=getattr(args, "cpu", None),
                         classes=gate._config(env).get("classes"))
    except gate.GateError as err:
        _die(f"gate train: {err}", 2)
    gate.spawn_serve(root)
    print(f"queued {e['id']} position {gate.position(root, e['id'])} repo {e['repo']} "
          f"caller {caller[:8] if caller else 'none'}; result {gate.result_path(root, e['id'])}",
          file=sys.stderr, flush=True)
    rc, result = gate.wait(root, e["id"])
    if rc != 0 or result is None:
        _die(f"gate train: {e['id']} has no result under {gate.gate_dir(root)}", 1)
    print(gate.wait_line(result), file=sys.stderr, flush=True)
    gate.say_store_failed(result)
    code = gate.strict_code(result)
    lines = train.log_lines(result.get("log"), e["id"], name)
    for line in lines:
        print(line, flush=True)
    if not lines or not lines[-1].startswith(f"train {name}: "):
        code = code or 1
        print(f"train {name}: red gate exit {code}", flush=True)
    elif lines[-1].startswith(f"train {name}: ok ") and (args.push or args.install):
        if args.push:
            return publish.after_land(repo, root, install=args.install, env=env)
        if args.install:
            return _install_line(deliver, repo, root, env)
    return code


def _install_line(deliver, repo, root, env, dry=False) -> int:
    """`gate land --install` with no `--push`: the install line after an ok land line."""
    from . import publish
    publish._clean_env()
    line, code = deliver.turn(repo, root, env, dry)
    print(line, flush=True)
    return code


def _gate_wall(env, root=None, command=None, repo=None) -> int:
    """`run`'s default wall: the gate section's user layer, else 5400; for a check (root,
    command and repo given), p1b change 3's wall from the job's own history and the load."""
    from . import gate
    if root is None or command is None or repo is None:
        return gate._config(env)["wall"]
    cfg = gate._config(env, log=lambda text: print(f"agentik-session: {text}", file=sys.stderr))
    try:
        return gate.check_wall(root, command, gate.repo_key(os.path.realpath(repo)), cfg)[0]
    except Exception:                    # R7: any error of the estimate, a full check's default
        return max(gate.WALL, cfg.get("wall", gate.WALL))


def _gate_wait_chain(root, args, env) -> int:
    """design/31 item 12: `gate wait --chain [--timeout S]`: 0 when the chain's inbox holds a
    line not yet taken (the count printed; the hook prints the lines), 2 with no open job and
    no line, or for a session `sitting.json` does not name, 1 past the timeout."""
    from . import gate
    if args.id is not None or args.json or args.strict:
        _die("gate wait --chain takes no id, --json or --strict", 2)
    name = gate.environment_chain(env)
    sid = env.get("CODEX_THREAD_ID" if (name or "").startswith(gate.CODEX_PREFIX)
                  else "CLAUDE_CODE_SESSION_ID") or ""
    if gate.chain_taker(root, env, sid) != name or not name:
        _die("gate wait --chain: this session is not its chain's active session.", 2,
             fix="agentik session gate wait <id>")
    from . import codex_process
    with codex_process.awake(name.startswith(gate.CODEX_PREFIX)):
        rc, n = gate.wait_chain(root, name, sid, timeout=args.timeout)
    if rc == 2:
        _die(f"gate wait --chain: chain {name} has no open job and no line", 2)
    if rc == 1 and gate.sitting_closed(root, sid):      # brief 2, R4: a line may wait
        _die("gate wait --chain: this session has closed; the chain's messages wait for the "
             "successor", 1)
    if rc == 1:
        _die(f"gate wait --chain: no line of chain {name} after {args.timeout:g} s", 1)
    print(f"gate: {n} {'line' if n == 1 else 'lines'} of chain {name} waiting; the next "
          "hook prints them")
    return 0


def _gate_wait(root, gid: str, timeout, as_json: bool, strict: bool = False, *, observe=False) -> int:
    from . import gate
    from . import codex_process
    with codex_process.awake(bool(os.environ.get("CODEX_THREAD_ID") or
                                  os.environ.get("AGENTIK_CODEX_CHAIN"))):
        rc, result = gate.wait(root, gid, timeout=timeout, follow=True, observe=observe)
    if rc == 2:
        _die(f"gate wait: no gate {gid[:40]!r} under {gate.gate_dir(root)}.", 2,
             fix="agentik session gate status")
    if rc == 1:
        _die(f"gate wait: {gid} is still queued or running after {timeout:g} s.", 1,
             fix="agentik session gate status")
    print(json.dumps(result, indent=2) if as_json else gate.wait_line(result), flush=True)
    gate.say_store_failed(result)
    # Packet FW2 R1: wait's own 2 and 1 print nothing on stdout, so a line there marks the
    # code as the job's.
    return gate.strict_code(result) if strict else 0


class _Parser(argparse.ArgumentParser):
    """A verb's positionals may stand on either side of an option, on every interpreter.

    Before 3.12 argparse spends a `nargs="*"` or `"?"` positional on an empty match at the
    first option, and strips a later `--` out of what follows it (sc1, a test under the
    floor). So a verb with one parses intermixed, and what follows the first `--` is marked
    if it starts with a dash: only a literal NUL can make it so, and no argv holds one.
    `_get_value` takes the mark off, so no value holds it; `error` takes it off any message,
    since 3.12.7's ambiguous-option error names the last argument raw. Before 3.11 a lone
    `--` given as one single-valued argument's own, as in `--exit=--` or `set K -- --`, is
    dropped and it reads as []: `_get_values` holds it.
    """
    _mixing = False
    _given: list = []

    def error(self, message):
        _ux_term().refusal_card(
            label="usage",
            state=_listed_choices(self, _ambiguous_named(self._given, message.replace("\0", ""))),
        )
        raise SystemExit(2)

    def print_help(self, file=None):
        target = sys.stdout if file is None else file
        t = _make_term(_ACTIVE_FLAGS, out=target, err=sys.stderr)
        _show_help(t, self.format_help())

    def _get_value(self, action, arg_string):
        return super()._get_value(action, arg_string.lstrip("\0"))

    def _get_values(self, action, arg_strings):
        if action.nargs is None and arg_strings == ["--"]:
            value = self._get_value(action, "--")
            self._check_value(action, value)
            return value
        return super()._get_values(action, arg_strings)

    def parse_known_args(self, args=None, namespace=None):
        args = list(sys.argv[1:] if args is None else args)
        if self._subparsers is not None and args[:1] == ["--"]:
            args = args[1:]                 # before 3.12 the verb's choices refuse it
        if not self._mixing:
            self._given = list(args)        # n608: what `error` reads an abbreviation from
        loose = [a for a in self._get_positional_actions() if a.nargs in ("*", "?")]
        if self._mixing or not loose:
            return super().parse_known_args(args, namespace)
        if "--" in args:
            cut = args.index("--") + 1
            args[cut:] = ["\0" + a if a.startswith("-") else a for a in args[cut:]]
        self._mixing = True
        try:
            namespace, extras = self.parse_known_intermixed_args(args, namespace)
        finally:
            self._mixing = False
        return namespace, [a.lstrip("\0") for a in extras]


def _ambiguous_named(given, message):
    """n608: 3.12.7's ambiguous-option error names the last argument (`true`) where the caller
    gave an abbreviation (`--wa`); name the first word before `--` that is a prefix of every
    option the message lists. A message that names such a prefix before `--` already is
    kept; one that names any other word, even a word the caller gave (`true` on a line with
    no `--`, `--w` after `--`), is not. Any other message is returned as it came."""
    m = re.match(r"ambiguous option: (.*?) could match (--\S+(?:, --\S+)*)$", message)
    if not m:
        return message
    opts = m.group(2).split(", ")

    def abbreviates(w):
        return w.startswith("--") and len(w) > 2 and all(o.startswith(w) for o in opts)

    cut = given.index("--") if "--" in given else len(given)
    head = [w.split("=", 1)[0] for w in given[:cut]]
    named = m.group(1).split("=", 1)[0]
    if named in head and abbreviates(named):
        return message                      # it names the abbreviation already
    for w in head:
        if abbreviates(w):
            return f"ambiguous option: {w} could match {m.group(2)}"
    return message


def _listed_choices(parser, message):
    """ux9 review 1 N2: a verb typo's `choose from` names only the verbs help lists, so a
    hidden one (`line wait`, `mod`) stays unnamed. Any other message is returned as it came.
    n592: the list keeps the order of a `a|b|c` metavar, and 3.14's `suggest_on_error` (on by default
    from 3.15) loses its `, maybe you meant '<w>'?` where `<w>` is not listed."""
    head, sep, tail = message.partition(" (choose from ")
    sub = parser._subparsers
    if not sep or "invalid choice" not in head or sub is None:
        return message
    act = sub._group_actions[0]
    listed = {a.dest for a in act._choices_actions}
    order = str(act.metavar or "").split("|")
    shown = sorted((a.dest for a in act._choices_actions),
                   key=lambda n: order.index(n) if n in order else len(order))
    named = re.findall(r"[\w-]+", tail)
    if not shown or not named or not set(named) <= set(act.choices):
        return message
    head = re.sub(r", maybe you meant '([^']*)'\?",
                  lambda m: m.group(0) if m.group(1) in listed else "", head)
    return f"{head}{sep}{', '.join(repr(n) for n in shown)})"


class _PublishParser(_Parser):
    """`gate publish`'s parser (packet land5-publish R1): an unknown flag or a bad value is
    `publish ?: red usage exit 2`, never argparse's own line alone."""

    def error(self, message):
        print("publish-step: " + message.replace("\0", ""), file=sys.stderr)
        print("publish ?: red usage exit 2", flush=True)
        raise SystemExit(2)

    def parse_known_args(self, args=None, namespace=None):
        outer = not self._mixing
        namespace, extras = super().parse_known_args(args, namespace)
        if outer and extras:
            self.error("unrecognized arguments: " + " ".join(extras))
        return namespace, extras


# Packet ux9-help-profiles R1: the verbs the hooks and the suite run, never the user. Each is
# added with no `help=`, so the top help's list leaves it out; each keeps its own --help, and a
# typo's nearest verb (R2) is never one.
HIDDEN_VERBS = ("mod", "admission", "measure", "describe", "heavy", "hook")


class _Seconds(int):
    """mh1c fix 1 F2: a --wall or --timeout value, equal to its int, that keeps the spelling
    the caller gave (`flag`) for a refusal to name."""
    flag = "--wall"


class _SpelledSeconds(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        got = _Seconds(values)
        got.flag = option_string or got.flag
        setattr(namespace, self.dest, got)


def _wall_or_timeout(parser, text: str) -> None:
    """mh1c R2 (design/48 1.1): --timeout is --wall, the same dest and type; both given exit 2."""
    one = parser.add_mutually_exclusive_group()
    one.add_argument("--wall", dest="wall", type=_positive_int, metavar="SECONDS", help=text,
                     action=_SpelledSeconds)
    one.add_argument("--timeout", dest="wall", type=_positive_int, metavar="SECONDS",
                     help="the same as --wall", action=_SpelledSeconds)


_FIRST_RUN = (
    ("./plugins/harness/setup --host claude --dry-run", "Preview setup from the suite checkout"),
    ("agentik session run --harness claude --preview", "Check launch inputs in your project"),
    ("agentik session resume --inspect", "Inspect the handoff inside a successor"),
)
_ADVANCED = "agentik session help advanced"
_INTRO = "Preview a supervised session and inspect its handoff.\n\n" + "\n".join(
    f"{label}\n  {command}" for command, label in _FIRST_RUN
) + (
    "\n\nRead readiness and next. A preview cannot verify runtime behavior."
    "\nResolve blockers and check host permissions before launching."
    "\nFor launch options and other hosts, see agentik session help run."
    "\nFor compatibility commands and unattended work, see\n  " + _ADVANCED
)
_ADVANCED_HELP = """Advanced Session commands

Named Claude configurations
  agentik session start --help
Use start for an existing named configuration. The --no-launcher option
runs Claude directly and disables automatic restarts.

Compatibility
  agentik session run --help
The --host option is another spelling of --harness. The installed akt
shortcut forwards arguments to Claude. Only an initial --dry-run belongs
to Session. Use the full run command for --preview and host selection.

Host drivers and unattended work
  agentik harness session --help
Harness manages the agy and Auggie driver. Use Session run for a supervised
launch. Check unattended prerequisites before starting any queue.
  agentik session run --harness codex --unattended --diagnose
  agentik session unattended --help
"""


def build_parser() -> argparse.ArgumentParser:
    p = _Parser(
        prog="agentik session",
        description=_INTRO, formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--version", action="version", version=f"agentik-session {SEMVER}")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="<command>")


    st2 = sub.add_parser("start", help="launch claude with a named configuration, and "
                                       "restart it on each RESPAWN close",
                         description="Launch claude with a named configuration. At a "
                                     "terminal, outside any session, with no local models, "
                                     "start also restarts the session on each RESPAWN close, "
                                     "as run does. A restart sends run.prompt, never the first prompt. "
                                     "Any other start runs claude with no launcher.")
    st2.add_argument("config")
    st2.add_argument("-n", "--dry-run", action="store_true",
                     help="print the command instead of running it")
    st2.add_argument("--nested", action="store_true",
                     help="allow a start from inside a started session (depth 2 or more)")
    st2.add_argument("--no-launcher", action="store_true",
                     help="run claude in this process's place, so nothing restarts the "
                          "session on a RESPAWN close")
    st2.add_argument("--max-turns", type=_positive_int, metavar="N",
                     help="pass --max-turns N to claude; the meter's turn ceiling "
                          "becomes the smaller of N and the profile's")
    st2.add_argument("claude_args", nargs="*",
                     help="extra arguments passed through to claude")
    st2.set_defaults(func=cmd_start)

    cf = sub.add_parser("config", help="manage named session configurations")
    cf.add_argument("action", choices=["list", "show", "new", "delete"])
    cf.add_argument("name", nargs="?")
    cf.add_argument("--from", dest="From", metavar="CONFIG")
    cf.add_argument("--description")
    cf.add_argument("--stored", action="store_true",
                    help="show the saved configuration, ignoring session overrides")
    cf.add_argument("--resolved", action="store_true",
                    help="show this session's resolved file, provider block first")
    cf.set_defaults(func=cmd_config)

    dr = sub.add_parser("doctor", help="check the tool, the plugin and its dependencies")
    dr.add_argument("--json", action="store_true")
    dr.add_argument("--all", action="store_true", help="show passing checks too")
    dr.add_argument("--host", choices=("claude", "codex"))
    dr.set_defaults(func=cmd_doctor)

    ds = sub.add_parser("describe", description="The reads the agentik suite takes: "
                        "describe --json, describe config --json [KEY].")
    ds.add_argument("--json", action="store_true")
    ds.add_argument("words", nargs="*", metavar="config [KEY]")
    ds.set_defaults(func=cmd_describe)

    ic = sub.add_parser("install-cli", help="give the terminal the CLI: freeze this code, write "
                        "the launcher and agentik wrapper in ~/.local/bin, refresh the old "
                        "name's link where one of ours stands, and prune")
    ic.add_argument("--prefix", help="instead of $HOME/.local")
    ic.add_argument("--force", action="store_true", help="place this tree even over a newer "
                    "command install-cli wrote, which is otherwise left as it is")
    ic.set_defaults(func=cmd_install_cli)

    pf = sub.add_parser("profile", help="list the profiles, or show one resolved here")
    pf.add_argument("name", nargs="?")
    pf.add_argument("--json", action="store_true",
                    help="with a name: the permission mode, the allowlist and the tools turned "
                         "off, as JSON, for a supervisor")
    pf.set_defaults(func=cmd_profile)

    su = sub.add_parser("setup", help="ask once whether to restart from a written plan in "
                                       "place of compacting; a yes names frontier in the "
                                       "user file")
    sa = su.add_mutually_exclusive_group()
    sa.add_argument("--yes", action="store_true", help="answer yes: name frontier under "
                                                        "defaults in the user file")
    sa.add_argument("--no", action="store_true", help="answer no: write nothing there")
    su.set_defaults(func=cmd_setup)

    se = sub.add_parser("set", help="adjust a setting for this session only")
    se.add_argument("key")
    se.add_argument("value")
    se.add_argument("--save", nargs="?", const="user", choices=["user", "repo"],
                    help="with tier.<role>: write it to the user's profiles.yaml (the "
                         "default) or the repo's .claude/agentik/config.yaml")
    se.add_argument("--config", metavar="NAME")
    se.add_argument("--until", metavar="TIME",
                    help="with fill reset or fill opus, never with fill off; with cap or "
                         "tier.<role>: the zoned ISO time the override ends at, as "
                         "2026-11-10T18:00-08:00")
    se.set_defaults(func=cmd_set)

    cm = sub.add_parser("commit", help="add by explicit path, run the check, commit on green")
    cm.add_argument("paths", nargs="*", help="each path to commit, as git takes it from the cwd")
    cm.add_argument("--check", required=True, metavar="CMD",
                    help="the check, one string split as a shell would (no shell); a leading "
                         "make or gmake runs it as a gate job")
    cm.add_argument("--message-file", required=True, metavar="FILE", help="the commit message")
    cm.add_argument("--session", metavar="SID",
                    help="the session told of a gate check (default: $CLAUDE_CODE_SESSION_ID)")
    cm.add_argument("-A", "--all", action="store_true", help="refused: name each path")
    cm.add_argument("-u", "--update", action="store_true", help="refused: name each path")
    cm.add_argument("--in-job", metavar="DIR", help=argparse.SUPPRESS)  # the queued call's job
    cm.set_defaults(func=cmd_commit)

    cp = sub.add_parser("checkpoint", help="mark a handoff-ready point",
                        formatter_class=argparse.RawDescriptionHelpFormatter,
                        epilog="Codex checkpoints do not accept --state.\n" + statefile.ADVICE)
    cp.add_argument("paths", nargs="*",
                    help="with --commit, each path to commit, as git takes it from the cwd")
    cp.add_argument("-m", "--message")
    cp.add_argument("-c", "--commit", action="store_true",
                    help="commit the named paths first, and nothing else (no add -u, no "
                         "sweep): checkpoint --commit <paths...>; where the records live "
                         "outside the clone, the record paths are a second commit, in the "
                         "records folder's own repository")
    cp.add_argument("--respawn", action="store_true",
                    help="mark a respawn close, the session's last act: the charter's "
                         "Next act must open on RESPAWN (needs --charter)")
    one = cp.add_mutually_exclusive_group()     # mh1c R3 (design/48 1.1): --handoff is --charter
    one.add_argument("--charter", dest="charter", metavar="FILE",
                     help="the session's charter, read for --respawn")
    one.add_argument("--handoff", dest="charter", metavar="FILE",
                     help="the same as --charter: the handoff note, read for --respawn")
    cp.add_argument("--h", action="help", help=argparse.SUPPRESS)  # fix 1 F3: help, as at main
    cp.add_argument("--waiting-owner", action="store_true",
                    help="mark the session as paused for the owner's reply or a command in the "
                         "owner's terminal, so the next Stop below the handover line passes")
    cp.add_argument("--state", metavar="FILE",
                    help="Claude Code only, optional with --respawn: state for the successor "
                         "(a title line, then ## Helpers, ## Gates, ## Last acts and ## Read "
                         "first, under 8192 bytes), checked, then copied to the chain home")
    cp.add_argument("--pending-gate", action="append", default=[], metavar="ID",
                    help="carry this gate job by ID in the Codex handoff (repeatable)")
    cp.set_defaults(func=cmd_checkpoint)

    rs = sub.add_parser("resume", allow_abbrev=False,
                        help="inspect a handoff or record a local successor report")
    mode = rs.add_mutually_exclusive_group(required=True)
    mode.add_argument("--inspect", action="store_true", help="read the next action and jobs without writing")
    mode.add_argument("--record", choices=("acknowledged", "first_action", "stopped"),
                      help="report a milestone for the current verified Codex handoff")
    rs.add_argument("--json", action="store_true")
    rs.add_argument("--handoff", metavar="FILE", help="a committed Codex handoff from another chain")
    rs.add_argument("--pending-gate", action="append", default=[], metavar="ID")
    rs.set_defaults(func=cmd_resume)

    sm = sub.add_parser("status", help="this session's meter: context, turns, zone")
    sm.add_argument("--json", action="store_true", help="print meter.json")
    sm.add_argument("--host", choices=("claude", "codex"),
                    help="codex: the Codex session's band, context and lines, from its "
                         "record (the default inside Codex, where CODEX_THREAD_ID is set)")
    one = sm.add_mutually_exclusive_group()
    one.add_argument("--transcript", metavar="PATH",
                     help="parse this transcript once; write nothing")
    one.add_argument("--all", action="store_true",
                     help="every session a hook stamped in the last 30 min: its id, zone, "
                          "percents and profile, newest first; --json the sessions read")
    sm.set_defaults(func=cmd_status)

    sd = sub.add_parser("schedule", help="advice, a read: each login's balance of Fable and "
                        "Opus and its rate, who spent it by tree, the gate's queue by repo, "
                        "and a summary for each tree that ran a coordinator this week")
    sd.add_argument("--json", action="store_true", help="print agentik.session.schedule/1")
    sd.set_defaults(func=cmd_schedule)

    md = sub.add_parser("mod", description="The session plugin's hooks module's verbs: start, "
                        "private.")
    msub = md.add_subparsers(dest="mod_verb", required=True, metavar="start|private")
    ms = msub.add_parser("start", help="write mod.json in the session's directory and print "
                         "the directory as JSON (run by plugin/hooks/session.ts)")
    ms.add_argument("--session", required=True, metavar="ID", help="the session id")
    ms.set_defaults(func=cmd_mod)
    mp = msub.add_parser("private", help="make the session's draft.json private (0600) "
                         "(run by plugin/hooks/session.ts after a write)")
    mp.add_argument("--session", required=True, metavar="ID", help="the session id")
    mp.set_defaults(func=cmd_mod)

    ad = sub.add_parser("admission", description="The admission module's verbs: record one "
                        "line on the machine's admission ledger, or admit one spawn.")
    asub = ad.add_subparsers(dest="admission_verb", required=True, metavar="record|admit")
    ar = asub.add_parser("record", help="append stdin's one JSON object {kind, ...} to "
                         "admission/ledger.jsonl (run by plugin/hooks/session.ts); "
                         "exit 2 refused, 3 the lock or the disk")
    ar.add_argument("--session", required=True, metavar="ID", help="the session id")
    ar.set_defaults(func=cmd_admission)
    aa = asub.add_parser("admit", help="decide one spawn from stdin's JSON object (observe: "
                         "never refuses), append its verdict line and print {verdict, mode, "
                         "text, peak}; exit 2 refused, 3 the lock or the disk")
    aa.add_argument("--session", required=True, metavar="ID", help="the session id")
    aa.set_defaults(func=cmd_admission)

    me = sub.add_parser("measure", description="The hooks module's measure verb: record the "
                        "engine's session.measure beside the meter.")
    mesub = me.add_subparsers(dest="measure_verb", required=True, metavar="record")
    mr = mesub.add_parser("record", help="write stdin's one JSON object {context, rateLimits, "
                          "cost, changed} as the session's measure.json (run by "
                          "plugin/hooks/session.ts); exit 1 no session, 2 refused")
    mr.add_argument("--session", required=True, metavar="ID", help="the session id")
    mr.set_defaults(func=cmd_measure)

    rp = sub.add_parser("report", help="the ledger: one row per ended session")
    rp.add_argument("--since", metavar="YYYY-MM-DD",
                    help=f"the rows ended on or after this day (default: the last {REPORT_DAYS} "
                         "days)")
    rp.add_argument("--all", action="store_true", help="the whole ledger")
    rp.add_argument("--json", action="store_true")
    rw = rp.add_mutually_exclusive_group()
    rw.add_argument("--chains", action="store_true",
                    help="the launcher's restart and stop lines instead (--since reads their at)")
    rw.add_argument("--hooks", action="store_true",
                    help="this plugin's hooks instead: count, p50, p95 and nonzero exits per event, "
                         "then claude_md_bytes (--since reads the rows only; a hook row has no time)")
    rp.set_defaults(func=cmd_report)

    ch = sub.add_parser("charter", help="the session's charter: open, check, close; show "
                                         "reads each repo's newest, writing nothing")
    ch.add_argument("action", choices=["open", "check", "close", "show"])
    ch.add_argument("args", nargs="*", metavar="GOAL|FILE|REPO")
    ch.add_argument("--dir", metavar="D", help="the charter directory (open, close; show: "
                                               "under each REPO)")
    ch.add_argument("--json", action="store_true",
                    help="show: one object, agentik.charter/1, and nothing else on stdout")
    ch.add_argument("--exit", metavar="TEXT", help="the exit taken (close)")
    ch.add_argument("--continue", dest="cont", action="store_true",
                    help="open: adopt today's newest charter of the same suffix while under "
                         "3,584 bytes, writing nothing to it; else open the next")
    ch.add_argument("--replace", action="store_true",
                    help="open: take this session's record off a charter still open in the "
                         "same directory, recording the file it replaced")
    ch.set_defaults(func=cmd_charter)

    ru = sub.add_parser("rules", help="the priority and pacing this session meets, "
                                       "as resolved")
    ru.set_defaults(func=cmd_rules)

    b = sub.add_parser("budget", help="the budget zone and checkpoint cadence")
    b.set_defaults(func=cmd_budget)

    sr = sub.add_parser("security-review", help="start a defensive, read-only security review "
                                                 "of this repo as `run` starts a chain: the "
                                                 "security-review profile, every helper on its "
                                                 "pinned model, the findings outside the repo")
    sr.add_argument("--harden", action="store_true",
                    help="record that the review's critical and high findings are to be fixed "
                         "(the fixes are not built by this version)")
    sr.add_argument("--areas", metavar="A,B",
                    help="the areas to review, comma-separated (default: all)")
    sr.add_argument("-n", "--dry-run", action="store_true",
                    help="print the first start's command and the run's folder; make nothing")
    sr.add_argument("--transcript", metavar="PATH",
                    help="with models: read this transcript's helpers and its stem's session")
    sr.add_argument("claude_args", nargs="*",
                    help="claude's options after --, sent the same at every start; no prompt; "
                         "or `models` alone, first: print each helper's model ids against the "
                         "configured model and exit 0, 1 on a mismatch or none found, 2 on no session")
    sr.set_defaults(func=cmd_security_review)

    cs = sub.add_parser("codex-statusline", help="a Codex status line provider (a stdio MCP "
                        "server): the band in Codex's footer; add it to ~/.codex/config.toml "
                        "and pick it in /statusline")
    cs.set_defaults(func=cmd_codex_statusline)

    from .styles import NAMES as style_names
    style = sub.add_parser("style", help="preview or tailor design and execution guidance",
                           description="Preview or tailor design and execution guidance for "
                                       "this project. Select it explicitly with run --style.")
    actions = style.add_subparsers(dest="action", required=True)
    show = actions.add_parser("show", help="print the effective style without changing files")
    show.add_argument("name", choices=style_names)
    show.add_argument("--pinned", metavar="VERSION", help="read the version used by a session")
    init = actions.add_parser("init", help="preview and confirm a project focus without overwriting")
    init.add_argument("name", choices=style_names)
    style.set_defaults(func=cmd_style)

    rn = sub.add_parser("run", help="start a supervised session (default claude)",
                        description="Start Claude, Codex, agy or Auggie. With no prompt of "
                                    "yours, each gets run.prompt, which reads the newest "
                                    "charter, where the repo has a charter folder. "
                                    "For agy and Auggie "
                                    "the harness switches after an idle handoff. Use --cap and "
                                    "--settle to set its rotation limit and quiet seconds.")
    rn.add_argument("-n", "--dry-run", action="store_true",
                    help="print the first start's command instead of starting the chain")
    rn.add_argument("--preview", action="store_true",
                    help="check automatic launch inputs as JSON without starting a host. "
                         "Exit 1 for known blockers. Runtime checks remain unknown.")
    rn.add_argument("--brief", metavar="FILE", action="append",
                    help="with --preview, validate a private UTF-8 brief. Launch is disabled.")
    rn.add_argument("--rex-driver", action="count", default=0,
                    help="for a direct Rex tab running --harness codex, start the interactive "
                         "shell after the final foreground command exits")
    rn.add_argument("--rejoin", nargs="?", const=True, metavar="SID",
                    help="alone: resume the session a closed window left, under its chain's "
                         "saved start (default: the chain of this folder that stopped last, "
                         "within 24 h)")
    rn.add_argument("--unattended", action="store_true",
                    help="require verified Codex guards and disable prompts")
    rn.add_argument("--wake-work", action="store_true",
                    help="with --harness codex and wake.codex: on, wake the idle session for the "
                         "one reply or gate result its Next act waits for, and for ready work")
    rn.add_argument("--diagnose", action="store_true",
                    help="print read-only Codex readiness checks, without launching")
    rn.add_argument("--harness", "--host", dest="host", choices=("claude", "codex", "agy", "auggie"),
                    help="choose the harness (default: claude). agy and auggie enable "
                         "automatic rotation. Give native arguments after --")
    rn.add_argument("--style", choices=style_names,
                    help="use design or execution guidance with interactive codex or agy "
                         "(including agy print). Dry runs list sources without project text.")
    rn.add_argument("--chain", metavar="NAME",
                    help="the chain's name (default: <cwd name>-<profile or none>)")
    rn.add_argument("--profile", metavar="NAME",
                    help="the chain's profile, at every start (as CLAUDE_SESSION_PROFILE); "
                         "with none named, in a folder with no history/sittings/, `run` "
                         "is under starter, which never restarts")
    rn.add_argument("--cap", metavar="N",
                    help="total restarts in 24 h, including earlier launches (respawn.cap)")
    rn.add_argument("--floor", metavar="S",
                    help="seconds a session runs before it may restart (respawn.floor)")
    rn.add_argument("--settle", metavar="S",
                    help="seconds the turn's end stands before the signal (respawn.settle)")
    rn.add_argument("claude_args", nargs="*",
                    help="host arguments after --")
    rn.set_defaults(func=cmd_run)

    gt = sub.add_parser("gate", help="the gate queue: one running per repo under a load "
                                      "ceiling, its result to the caller; publish, and land "
                                      "--push, push main's head a gate result proves green")
    gsub = gt.add_subparsers(dest="gate_verb", required=True,
                             metavar="run|drop|show|wait|status|land|train|batch-merge|"
                                     "publish|import-results")
    gr = gsub.add_parser("run", help="queue a gate command in a repo and print its id")
    gr.add_argument("repo", help="the repo the command runs in")
    gr.add_argument("--session", metavar="SID",
                    help="the session told of the result (default: $CLAUDE_CODE_SESSION_ID)")
    gr.add_argument("--lock", action="append", metavar="PATH",
                    help="wait while PATH exists (repeatable)")
    _wall_or_timeout(gr, "cut the command after SECONDS (default: gate.wall, 5400)")
    gr.add_argument("--label", metavar="TEXT", help="a label for status")
    gr.add_argument("--wait", action="store_true", help="then wait for the result")
    gr.add_argument("--within", metavar="SECONDS",
                    help="wait at most SECONDS, 1 to 100: the result's line and the job's exit, "
                         "else 'queued <id>' and exit 75; not with --wait")
    gr.add_argument("--no-queue", action="store_true",
                    help="probe the repo's slot (exits 2, 1, 3, 0 in that order): exit 2 on bad "
                         "usage, exit 3 without queueing when an entry of this repo's key is "
                         "queued or running, else queue without taking a kept check, wait and "
                         "exit 0 on green or 1 on red; not with --wait or --within")
    gr.add_argument("--json", action="store_true",
                    help="with --no-queue, print {\"busy\": true, \"position\": p, \"ahead\": "
                         "[ids]} when busy")
    gr.add_argument("--fresh", action="store_true",
                    help="queue it even where a kept check, or an open job of the same clean "
                         "tree and command, would be returned")
    gr.add_argument("--check", action="store_true",
                    help="queue make check in this clean worktree, run as a landing runs it, "
                         "and keep its record, so a landing of the same tree may take it; no "
                         "command after it")
    gr.add_argument("--in-job", action="store_true", help=argparse.SUPPRESS)
    gr.add_argument("--priority", action="store_true",
                    help="picked before the unmarked entries of its repo; an entry queued an "
                         "hour or more ago still goes first")
    gr.add_argument("--light", action="store_true",
                    help="a short job (a stamp, a lint), walled at 120 s: runs beside its "
                         "repo's job of another worktree and counts against no max_running; "
                         "not with --check or a --wall over 120")
    gr.add_argument("--cpu", type=_positive_int, metavar="N",
                    help="the job's cores; else the profile's gate.classes, the "
                         "job's history, or 4 (1 for --light)")
    gr.add_argument("--mem", type=_positive_int, metavar="MB",
                    help="the job's memory in MB; with --jvm, its heap, granted plus a quarter")
    gr.add_argument("--jvm", action="store_true",
                    help="a JVM job (TLC): --mem is its heap; needs --mem")
    gr.add_argument("command", nargs="*", help="the command after --, run as argv")
    gd = gsub.add_parser("drop", help="take a queued gate job out, its result exit 130 and its "
                                       "line 'dropped'; a running job is not touched (exit 1)")
    gd.add_argument("id")
    gs = gsub.add_parser("show", help="print one queued or running entry as JSON, showing "
                                      "environment variable names without their values. A "
                                      "command's own arguments are kept as typed. For a "
                                      "completed job, print its result")
    gs.add_argument("id")
    gw = gsub.add_parser("wait", help="wait for a gate's result and print its line")
    gw.add_argument("id", nargs="?")
    gw.add_argument("--chain", action="store_true",
                    help="wait for a line of this chain's inbox (the chain's session alone)")
    gw.add_argument("--timeout", type=float, metavar="SECONDS",
                    help="give up after SECONDS (exit 1)")
    gw.add_argument("--json", action="store_true", help="print result.json")
    gw.add_argument("--strict", action="store_true",
                    help="exit the job's code (0 to 255, else 1), not 0; wait's own 2 (no such "
                         "id) and 1 (the timeout) print nothing on stdout, so a line there "
                         "marks the code as the job's")
    gl = gsub.add_parser("land", help="land a branch as one gate job: check, hygiene, merge "
                                       "--no-ff on main, remove the worktree, delete the branch")
    gl.add_argument("args", nargs="*", metavar="repo branch sha merge-file",
                    help="the repo (a bare name is that checkout in ~/code, else the one "
                         "a folder below), the branch, its head's sha, the merge message's file")
    gl.add_argument("--session", metavar="SID",
                    help="the session told of the result (default: $CLAUDE_CODE_SESSION_ID)")
    _wall_or_timeout(gl, "cut the landing after SECONDS (default: gate.wall, 5400)")
    gl.add_argument("--dry-run", action="store_true",
                    help="queue nothing and write nothing: make the reads up to the merge of "
                         "main, print what the ready step would do, and exit 0 (a read that "
                         "reds prints its land line and exits its code)")
    gl.add_argument("--push", action="store_true",
                    help="then, after an ok land line, publish's steps for the repo in this "
                         "process: refused before it queues where the caller may not push")
    gl.add_argument("--install", action="store_true",
                    help="then, where main is pushed and no relay run, unattended run or gate "
                         "job of the repo is live, install its plugin and its make install, or "
                         "each component's in a repository of components")
    gl.add_argument("--fresh", action="store_true",
                    help="run the landing's own make check even where a kept check of the "
                         "same tree would prove it")
    gl.add_argument("--cpu", type=_positive_int, metavar="N",
                    help="the job's cores; else the profile's gate.classes, the job's history, "
                         "or 4")
    gl.add_argument("--in-job", action="store_true", help=argparse.SUPPRESS)
    gn = gsub.add_parser("train", aliases=["batch-merge"],        # mh1c R1: design/48 1.1
                         help="train, or batch-merge, the same verb: land two or more ready "
                              "branches of one repo as one gate job: each readied and merged "
                              "in a scratch worktree at main's head, one make check of the "
                              "last merge's tree, then main fast-forwarded to it")
    gn.set_defaults(gate_verb="train")      # mh1c R1: batch-merge dispatches as train
    gn.add_argument("args", nargs="*", metavar="repo branch sha merge-file",
                    help="the repo, then a branch, its head's sha and its merge message's file "
                         "for each car, in order; one car is `gate land` of it")
    gn.add_argument("--session", metavar="SID",
                    help="the session told of the result (default: $CLAUDE_CODE_SESSION_ID)")
    _wall_or_timeout(gn, "cut the train after SECONDS (default: gate.wall, 5400)")
    gn.add_argument("--push", action="store_true",
                    help="after an ok train line, push main's head as gate publish does; a "
                         "main session alone")
    gn.add_argument("--install", action="store_true",
                    help="after the push, or an ok train line with no --push, install the "
                         "plugin as gate land --install does")
    gn.add_argument("--cpu", type=_positive_int, metavar="N",
                    help="the job's cores; else the profile's gate.classes, the job's history, "
                         "or 4")
    gn.add_argument("--in-job", action="store_true", help=argparse.SUPPRESS)
    gp = gsub.add_parser("publish", help="prove main's head checked green by a gate result, run "
                                          "the repo's hygiene on it and its range, and push that "
                                          "sha to main's upstream; a main session alone")
    gp.__class__ = _PublishParser    # R1: its own errors are the usage line
    gp.add_argument("repos", nargs="*", metavar="repo",
                    help="a bare name is that checkout in ~/code, else the one a folder below")
    gp.add_argument("--dry-run", action="store_true",
                    help="every step but the push, which it says it would make; no ref written")
    gp.add_argument("--install", action="store_true",
                    help="then, after an ok line, install what was pushed: the plugin its "
                         "plugin.json names and its make install, or in a repository of "
                         "components each component's, session first, one line each; held "
                         "while a run is live")
    gp.add_argument("--in-job", action="store_true", help=argparse.SUPPRESS)  # pp1 R2
    gs = gsub.add_parser("status", help="what runs, what waits, the last five done")
    gs.add_argument("--json", action="store_true")
    gs.add_argument("--chain", nargs="?", const="", metavar="NAME",
                    help="the chain's open jobs and its results of the last 24 hours "
                         "(default: $AGENTIK_CHAIN, $AGENTIK_CODEX_CHAIN, $CLAUDE_SESSION_CHAIN)")
    gs.add_argument("--repo", type=_nonempty_path, metavar="PATH",
                    help="list this folder's jobs and every result kept for it, newest first")
    gi = gsub.add_parser("import-results", help="write each kept result.json into the machine's "
                                           "store (state.db) and print how many; run again it "
                                           "changes no row; with no store, exit 2")
    gi.add_argument("--check", action="store_true",
                    help="write nothing: count the finished jobs not in the store, and name "
                         "those whose repository, head or exit differs from their row and those "
                         "whose result.json cannot be compared; exit 1 where any is, 0 at none, "
                         "2 with no store or one that cannot be read")
    gv = gsub.add_parser("serve")     # internal: the runner started at submission
    gv.add_argument("--root", help=argparse.SUPPRESS)
    gt.set_defaults(func=cmd_gate)

    ln = sub.add_parser("line", help="a message between sessions: send a file's pointer, or one "
                                      "line of text, to a checkout; list, show, close")
    lsub = ln.add_subparsers(dest="line_verb", required=True, metavar="send|list|inbox|show|close")
    ls_ = lsub.add_parser("send", help="send a file of this checkout, or one line of text, "
                                       "to another checkout's session; print the line's id")
    ls_.add_argument("checkout", help="the checkout's top level the line is addressed to")
    lsg = ls_.add_mutually_exclusive_group(required=True)
    lsg.add_argument("--file", metavar="PATH",
                     help="a file inside this checkout, or under its records folder where "
                          "its records live outside it, the line's whole text")
    lsg.add_argument("--text", metavar="TEXT",
                     help="one line of text, at most 120 bytes as a hook carries it, the "
                          "line's whole text, sent from any folder; it names no sender, and "
                          "its close sends no line back")
    ll = lsub.add_parser("list", help="the open lines addressed to this checkout, and those it "
                                      "sent")
    ll.add_argument("--closed", action="store_true", help="the closed ones too")
    ll.add_argument("--json", action="store_true", help="every line, closed ones too")
    ll.add_argument("--stranded", action="store_true",
                    help="instead, each line that has waited too long, each one set aside and "
                         "each box whose checkout is gone, here and in the checkouts this one "
                         "answers for; it reads only")
    ll.add_argument("--older", type=_line_age, metavar="AGE",
                    help="with --stranded, longer than this is too long: 90m, 12h, 3d "
                         "(default: 1d)")
    ll.add_argument("--all", action="store_true", help="with --stranded, every box")
    li = lsub.add_parser("inbox", help="read incoming IDs and states, optionally until changed",
                         description="Print a read-only inbox snapshot and cursor. Exit 0 for a "
                                     "snapshot or change, 1 for timeout, 2 for error.")
    li.add_argument("--after", metavar="CURSOR", help="return when the printed cursor changes")
    li.add_argument("--timeout", type=int, metavar="SECONDS",
                    help="with --after, poll for 1 to 3600 seconds (default 60)")
    lw = lsub.add_parser("show", help="one line's pointer whole")
    lw.add_argument("id")
    lc = lsub.add_parser("close", help="close a line addressed to this checkout and send one "
                                       "line back to its sender")
    lc.add_argument("id")
    lc.add_argument("--as", dest="how", required=True, choices=("done", "declined", "waits"))
    lc.add_argument("--note", metavar="TEXT")
    lsub.add_parser("wait", description="What the hooks run in the background: wait for a "
                    "line and wake the idle session (lines.wake).")     # ux9 R1: unlisted
    lk = lsub.add_parser("wake", description="For a supervisor (design/73): judge a wake of "
                         "an idle Auggie session, or give one back.")   # unlisted, as `wait`
    ksub = lk.add_subparsers(dest="wake_act", required=True, metavar="take|return")
    kt = ksub.add_parser("take", description="Record a wake where a line is due; one JSON object.")
    kt.add_argument("--host", required=True, choices=("auggie",))
    kt.add_argument("--dir", required=True)
    kt.add_argument("--conversation", required=True)
    kt.add_argument("--supervisor", required=True, metavar="PID")
    kt.add_argument("--began", required=True, metavar="START")
    kt.add_argument("--wake", required=True, metavar="WAKEID")
    kt.add_argument("--profile", metavar="NAME")
    kr = ksub.add_parser("return", description="Give a wake back by its ID; one JSON object.")
    kr.add_argument("--dir", required=True)
    kr.add_argument("--wake", required=True, metavar="WAKEID")
    ln.set_defaults(func=cmd_line)

    rk = sub.add_parser("reconcile", help="the reconciler's detectors when due "
                                          "(session.reconcile): one record, 0 clean or not "
                                          "due, 1 flagged, 2 the config")
    rk.add_argument("--json", action="store_true", help="the findings, or when not due, as JSON")
    rk.add_argument("--force", action="store_true", help="run though `every` has not elapsed")
    rk.set_defaults(func=cmd_reconcile)

    nt = sub.add_parser("unattended", help="the unattended loop: one claude -p builder per queue "
                                       "row, landed through the gate, to a stop")
    nsub = nt.add_subparsers(dest="unattended_verb", required=True, metavar="run|status|report")
    nr = nsub.add_parser("run", help="run <repo>/relay/queue.yaml's rows in file order",
                         description="An out repo's queue and packets are read under its "
                                     "records folder (git config agentik.records), its "
                                     "worktrees, branches and land staying the repo's.")
    nr.add_argument("repo", help="the repo whose queue runs")
    nr.add_argument("--rows", metavar="A,B", help="only these row ids")
    nr.add_argument("--until", metavar="HH:MM", help="start no row at or past this time "
                                                     "(HH:MM, or YYYY-MM-DDTHH:MM)")
    nr.add_argument("--max-rows", type=_positive_int, metavar="N",
                    help="spawn at most N rows")
    nr.add_argument("--land", metavar="PATH",
                    help="the land script (default: <repo>/scripts/land when executable)")

    ns = nsub.add_parser("status", help="the newest run: rows by state, the running row, "
                                         "the stop")
    ns.add_argument("--json", action="store_true")
    ns.add_argument("--live", action="store_true",
                    help="the newest run only while it is live: no stop and its process "
                         "alive; else null with --json")
    nrp = nsub.add_parser("report", help="a run's report in markdown, from its ledger")
    nrp.add_argument("--run", metavar="ID", help="the run (default: the newest)")

    nt.set_defaults(func=cmd_unattended)


    eg = sub.add_parser("gates", help="what the edit gates guard here; `gates write` writes a "
                        "gated file from a draft, on the owner's yes")
    egsub = eg.add_subparsers(dest="gates_verb", metavar="write|batch")
    ew = egsub.add_parser("write", help="preview a gated file's draft (diff, bytes, hash), or "
                          "write it with --expect <hash>")
    ew.add_argument("file", help="the gated file")
    ew.add_argument("--from", dest="draft", required=True, metavar="DRAFT",
                    help="an ungated file holding the whole new text")
    emx = ew.add_mutually_exclusive_group()
    emx.add_argument("--preview", action="store_true", help="print the diff, the byte change "
                     "and the hash; write nothing (the default)")
    emx.add_argument("--expect", metavar="HASH", help="write, when the file and the draft "
                     "are as the preview hashed them")
    eb = egsub.add_parser("batch", help="preview a batch of gated files' drafts, or write them "
                          "all on one code with --expect <hash>")
    eb.add_argument("manifest", help='a JSON file: {"schema": "agentik.gates-batch/1", "top": '
                    '"/checkout", "files": [{"file": "path/below/top", "from": "/draft", "note": '
                    '"at most 60 characters, optional"}]}')
    ebx = eb.add_mutually_exclusive_group()
    ebx.add_argument("--preview", action="store_true", help="print every change, the list of "
                     "files and the hash; write nothing (the default)")
    ebx.add_argument("--expect", metavar="HASH", help="show it all at your terminal, ask for one "
                     "code there, then write; only when nothing changed since the preview")
    eg.set_defaults(func=cmd_gates)

    gd = sub.add_parser("guard", help="which guards hold here, the file and line that arm each, "
                        "and how many calls each refused this session; a read, no setting")
    gd.add_argument("--json", action="store_true")
    gd.set_defaults(func=cmd_guard)

    hk = sub.add_parser(           # internal: invoked by Claude Code hooks
        "hook", description="The plugin's hook handler, run by Claude Code with an event's name. "
        "`hook capture SubagentStop|PostToolUse [--count N]` keeps that event's next N raw "
        "payloads (1 to 5, 1 by default; PostToolUse a Bash call's alone), whole, under this "
        "session's state folder in captures/; `hook capture --show` lists them. A capture "
        "changes nothing the hook prints or decides.")
    hk.add_argument("--host", choices=("claude", "codex"))
    hk.add_argument("event", choices=sorted(hooks.HANDLERS) + ["capture"],
                    help="the event, or `capture`")
    hk.add_argument("target", nargs="?", choices=sorted(set(hooks.CAPTURE_EVENTS.values())),
                    help="with `capture`: the event whose payloads are kept")
    hk.add_argument("--count", type=_capture_count, default=1,
                    help="with `capture`: how many payloads, 1 to 5 (1)")
    hk.add_argument("--show", action="store_true", help="with `capture`: list the captures")
    hk.set_defaults(func=cmd_hook)

    mc = sub.add_parser("machine", help="the machine's meter: cores, load, memory, disks and "
                                        "what holds the disk; whether a run fits")
    msub = mc.add_subparsers(dest="machine_verb", required=True, metavar="status|fits|reclaim")
    mst = msub.add_parser("status", help="the snapshot, the budget against the gate's running "
                                         "jobs, the queue's depth and the three largest "
                                         "consumers of the disk")
    mst.add_argument("--json", action="store_true")
    mft = msub.add_parser("fits", help="exit 0 where a run of N cores and MB fits now, else "
                                       "75 with the why on stderr")
    mft.add_argument("--cpu", type=_positive_int, required=True, metavar="N")
    mft.add_argument("--mem", type=_positive_int, required=True, metavar="MB")
    mrc = msub.add_parser("reclaim", help="queue the unlocked cleanups as one gate job; with "
                                          "--dry-run, the disk's known consumers by kind "
                                          "and what auto and idle would free; it removes "
                                          "nothing",
                          description="With --dry-run, the disk's known consumers by kind and "
                                      "what auto and idle would free; it removes nothing. "
                                      "Each row names its cleanup and the exact command it "
                                      "would run, and gate.reclaim_unattended lists the "
                                      "cleanups the owner unlocks to run unattended, none as "
                                      "shipped. Without it, reclaim queues the unlocked "
                                      "cleanups as one gate job, which the disk and pressure "
                                      "guards never hold, and names each locked one as by "
                                      "hand; --run is that job's own road.")
    mrw = mrc.add_mutually_exclusive_group()
    mrw.add_argument("--dry-run", action="store_true")
    mrw.add_argument("--run", action="store_true", help="the gate's reclaim job alone runs it")
    mrc.add_argument("--json", action="store_true")
    mc.set_defaults(func=cmd_machine)

    hv = sub.add_parser("heavy", description="The session's tree, its heavy telling log and "
                        "whether its `helpers.heavy` list is judged: each entry's hits, the "
                        "lines after `helpers.heavy_read`.")
    hv.add_argument("--json", action="store_true")
    hv.set_defaults(func=cmd_heavy)
    return p


MACHINE_SCHEMA = "agentik.machine.status/1"
MACHINE_TOP = 3             # `machine status`'s largest consumers
MACHINE_SCRATCH = "/tmp/claude-{uid}"      # the scratch root Claude Code's sittings share


def _machine_roots(env, root) -> dict:
    """The folders `machine status` and `reclaim` size: the gate's, the transcripts, each
    state folder beside this tool's, the scratch root, and the worktrees of this folder's
    repo and of each repo the gate's queue and kept results name, but a repo inside the
    scratch root, whose size the scratch root's holds."""
    from . import gate
    home = env.get("HOME") or os.path.expanduser("~")
    conf = env.get("CLAUDE_CONFIG_DIR") or os.path.join(home, ".claude")
    try:
        paths = [os.getcwd()]
    except OSError:                                     # a removed folder: its repo is not read
        paths = []
    paths += [x.get("repo") for x in gate.entries(root)]
    try:
        names = os.listdir(gate.gate_dir(root))
    except OSError:
        names = []
    for name in names:
        if gate.ID.match(name):
            paths.append((gate._load(gate.result_path(root, name)) or {}).get("repo"))
    scratch = MACHINE_SCRATCH.format(uid=os.getuid())
    inside = os.path.realpath(scratch).rstrip("/") + "/"
    repos: list[str] = []
    for p in paths:
        top = _main_checkout(p) if isinstance(p, str) and p else None
        if top and top not in repos and not (top + "/").startswith(inside):
            repos.append(top)
    return {"gate": str(gate.gate_dir(root)), "home": home,
            "transcripts": os.path.join(conf, "projects"), "state_home": str(Path(root).parent),
            "scratch": scratch, "repos": repos}


def _main_checkout(path: str) -> str | None:
    """The main checkout of the repo `path` is in: the folder above its common `.git`."""
    from . import gate
    p = os.path.realpath(path)
    while True:
        if os.path.exists(os.path.join(p, ".git")):
            common = gate._common_dir(p)
            common = os.path.realpath(common) if common else None
            return os.path.dirname(common) if common and os.path.basename(common) == ".git" \
                else None
        if p == os.path.dirname(p):
            return None
        p = os.path.dirname(p)


def _machine_gate(root, now) -> tuple[int | None, int | None, str | None]:
    """(running, queued, None) of the gate, read once; (None, None, why) where its state
    cannot be read, which `status` names in a fault and `fits` holds on (review 1, F10)."""
    from . import gate
    try:
        st = gate.status(root, now, strict=True)        # hw6 B6: unreadable is not empty
        running, queued = st.get("running") or [], st.get("queued") or []
        if not isinstance(running, list) or not isinstance(queued, list):
            raise ValueError("its status is not two lists")
    except Exception as err:                            # noqa: BLE001 - the meter goes on
        return None, None, f"the gate's state could not be read ({err})"
    return len(running), len(queued), None


def _machine_config(env) -> dict:
    """The gate's own `load_ceiling`, `mem_reserve_mb` and `disk_floor_gb` where the user set
    them, so the verb and the gate read one profile (hw6 R2)."""
    try:
        g = resolver.gate_config(env)
    except Exception:                                   # noqa: BLE001 - the defaults hold
        g = {}
    return {k: g[k] for k in ("load_ceiling", "mem_reserve_mb", "disk_floor_gb")
            if isinstance(g.get(k), (int, float)) and not isinstance(g.get(k), bool)}


def _home_short(path, home) -> str:
    h = (home or "").rstrip("/")
    return "~" + path[len(h):] if h and (path == h or path.startswith(h + "/")) else path


def _machine_lines(doc, home) -> list[str]:
    from . import machine
    s, b, g = doc["snapshot"], doc["budget"], doc["gate"]
    c, m, load = s["cores"], s["memory"], s["load"]

    def n(x, unit=""):
        return "unknown" if x is None else f"{x:g}{unit}"
    kinds = "" if c["performance"] is None else \
        f" ({c['performance']} performance, {c['efficiency']} efficiency)"
    out = [f"cores: {n(c['total'])}{kinds}; load "
           + (" ".join(f"{x:.2f}" for x in load) if load else "unknown"),
           f"memory: {n(m['total_mb'], ' MB')}, {n(m['free_mb'], ' MB')} free, "
           f"pressure {m['pressure']}"]
    for d in s["disks"]:
        out.append(f"disk: {d['mount']} {n(d['total_gb'], ' GB')}, {n(d['free_gb'], ' GB')} "
                   f"free ({', '.join(d['holds'])})")
    if s["processes"]:
        out.append("processes: " + ", ".join(
            f"{k} {v['count']}" + (f" ({v['rss_mb']} MB)" if v["count"] else "")
            for k, v in s["processes"].items()))
    out.append(f"budget: {n(b['cores'])} cores, {n(b['mem_mb'], ' MB')}; granted "
               f"{b['granted']['count']} jobs ({b['granted']['cpu']:g} cores, "
               f"{b['granted']['mem_mb']:g} MB); free {n(b['free']['cpu'])} cores, "
               f"{n(b['free']['mem_mb'], ' MB')}")
    out.append(f"gate: {n(g['running'])} running, {n(g['queued'])} queued")
    cls = machine.DEFAULT_CLASS
    out.append(f"a {cls['cpu']}-core {cls['mem_mb']} MB job: "
               + ("fits now" if b["fit"]["ok"] else "held: " + b["fit"]["why"]))
    for r in doc["consumers"]:
        out.append(f"largest: {_home_short(r['path'], home)} {n(r['gb'], ' GB')} "
                   f"({r['kind']}: {r['what']})")
    for f in doc["faults"]:
        out.append(f"fault: {f}")
    return out


def _machine_reclaim_queue(env, root, roots, unlocked, rows) -> int:
    """hw10 R1: each locked cleanup's command as `by hand`; one reclaim entry queued (or
    the open one named), none where nothing is unlocked."""
    from . import gate, machine
    for r in rows:
        if r["cleanup"] is not None and not machine.unattended(r, unlocked):
            for argv in r["commands"]:
                print(f"by hand: {r['cleanup']}: {shlex.join(argv)}")
    if not unlocked:
        print("nothing unlocked: gate.reclaim_unattended is empty")
        return 0
    try:
        e, state = gate.reclaim_enqueue(root, env, time.time())
    except gate.GateError as err:
        _die(f"machine reclaim: {err}", 2)
    if state == "queued":
        gate.spawn_serve(root)
    print(f"{state} {e['id']}", flush=True)
    return 0


def _machine_reclaim_run(env, root, roots, unlocked) -> int:
    """hw10 R2: the reclaim job's own road; refused, 2, outside the gate's reclaim job."""
    from . import gate, machine
    own = _own_entry(root, env)
    if own is None or not gate.is_reclaim(own):
        print("agentik-session: machine reclaim --run is the gate's reclaim job alone; "
              "`machine reclaim` queues it", file=sys.stderr)
        return 2
    return machine.reclaim_run(roots, unlocked, prune=lambda: gate._prune(root, time.time()),
                               log=lambda line: print(line, flush=True))


def cmd_machine(args) -> int:
    """`agentik session machine status|fits|reclaim` (packet hw3-machine, M6): the module's
    snapshot joined with the gate, which the verb reads and the module never does. Each
    running job is the grant the gate's runner names (hw6 fix 1, A5). `fits` exits 0 or 75;
    `reclaim` with no `--dry-run` queues the reclaim job, and `--run` is that job (hw10)."""
    from . import gate, machine
    env = dict(os.environ)
    try:
        os.getcwd()
    except OSError as err:                              # review 1, F11
        print(f"agentik-session: machine: the current folder is gone ({err.strerror}); run "
              "it from one that is there", file=sys.stderr)
        return 2
    if args.machine_verb == "reclaim" and args.json and not args.dry_run:
        print("agentik-session: machine reclaim: --json is for --dry-run", file=sys.stderr)
        return 2
    root = resolver.state_dir(env)
    roots = _machine_roots(env, root)
    if args.machine_verb == "reclaim":
        roots.setdefault("gocache", machine.gocache(machine.default_probe()))
        faults: list = []
        unlocked = resolver.gate_config(env, log=lambda text: print(
            f"agentik-session: {text}", file=sys.stderr))["reclaim_unattended"]
        if args.run:                                    # hw10 R2
            return _machine_reclaim_run(env, root, roots, unlocked)
        rows = machine.consumers(roots, faults=faults, cleanups=True)
        if not args.dry_run:                            # hw10 R1
            return _machine_reclaim_queue(env, root, roots, unlocked, rows)
        for r in rows:                                  # hw8 C4, C6: asked, never run
            r["unattended"] = machine.unattended(r, unlocked)
        sums = machine.reclaimable(rows)
        if args.json:
            print(json.dumps({"schema": MACHINE_SCHEMA, "consumers": rows, "kinds": sums,
                              "unlocked": unlocked, "faults": faults}, indent=2))
            return 0
        for kind in machine.KINDS:
            print(f"{kind}: {sums[kind]['count']}, {sums[kind]['gb']:g} GB")
            for r in (x for x in rows if x["kind"] == kind):
                gb = "unknown" if r["gb"] is None else f"{r['gb']:g} GB"
                print(f"  {_home_short(r['path'], roots['home'])} {gb}: {r['what']}")
                if r["cleanup"] is None:                # hw8 C5
                    print("    cleanup: none; never removed")
                    continue
                print(f"    cleanup: {r['cleanup']}; unattended: "
                      f"{'yes' if r['unattended'] else 'no'}")
                for argv in r["commands"]:
                    print(f"    run: {shlex.join(argv)}")
        print(f"unlocked to run unattended: {', '.join(unlocked) or 'none'}")
        free = round(sums["auto"]["gb"] + sums["idle"]["gb"], 1)
        print(f"would free: {free:g} GB (auto and idle); a dry run, nothing removed")
        for f in faults:
            print(f"fault: {f}")
        return 0
    snap = machine.snapshot({"home": roots["home"], "state": str(root)})
    running, queued, unread = _machine_gate(root, time.time())
    try:                                                # hw6 fix 1, A5: the gate's own grants
        grants = [] if unread else gate.running_grants(root, strict=True)
    except Exception as err:                            # noqa: BLE001 - the meter goes on
        grants, unread = [], f"the gate's state could not be read ({err})"
    held = {"ok": False, "why": unread} if unread else None
    if args.machine_verb == "fits":
        b = machine.budget(snap, grants, _machine_config(env),
                           {"cpu": args.cpu, "mem_mb": args.mem})
        fit = held or b["fit"]
        out = sys.stdout if fit["ok"] else sys.stderr
        print(fit["why"], file=out)
        for name in machine.PARTS:                      # hw6 R3: the same parts as the gate
            part = b["parts"][name]
            if name == "grant" and held:                # fix 1, A5: no grant read on no gate
                print("grant: unread: the gate's grants are not known", file=out)
                continue
            print(f"{name}: {part['state']}: {part['why']}", file=out)
        return 0 if fit["ok"] else 75
    b = machine.budget(snap, grants, _machine_config(env), dict(machine.DEFAULT_CLASS))
    if held:
        b["fit"] = held
    faults = list(snap["faults"]) + ([unread] if unread else [])
    if snap["paths"].get("gocache"):
        roots["gocache"] = snap["paths"]["gocache"]
    rows = machine.consumers(roots, faults=faults)[:MACHINE_TOP]
    doc = {"schema": MACHINE_SCHEMA, "snapshot": snap, "budget": b,
           "gate": {"running": running, "queued": queued}, "consumers": rows,
           "faults": faults}
    print(json.dumps(doc, indent=2) if args.json
          else "\n".join(_machine_lines(doc, roots["home"])))
    return 0


def cmd_heavy(args) -> int:
    """hw9 H6: the session `status` reads, its tree's heavy log, read-only; one line and exit 1
    with no session or no tree."""
    env = os.environ
    sid = sessionconfig.session_id() or resolver.newest_session(resolver.state_dir(env))
    d = hooks.heavy_report(sid, env)
    if isinstance(d, str):
        print(d, file=sys.stderr)
        return 1
    print(plug.dumps(plug.envelope("heavy", d)) if args.json
          else "\n".join(hooks.heavy_report_lines(d)))
    return 0


def _verbs(parser: argparse.ArgumentParser) -> dict:
    return next(a.choices for a in parser._actions
                if isinstance(a, argparse._SubParsersAction))


def _nearest_verb(word: str) -> str | None:
    """Packet ux9-help-profiles R2: the listed verb nearest `word`, never a hidden one (R1),
    else None."""
    import difflib
    listed = [v for v in _verbs(build_parser()) if v not in HIDDEN_VERBS]
    near = difflib.get_close_matches(word, listed, n=1, cutoff=0.6)
    return near[0] if near else None


_HELP_FLAGS_TEXT = """agentik session flags and exit codes

global:
  --plain        plain output without ANSI color, rules, or redraw
  --color        force tiered ANSI color even when piped
  --no-color     disable ANSI color (equivalent to NO_COLOR=1)
  --ascii        use 1-column ASCII glyphs instead of UTF-8 marks
  --accessible   screen-reader mode (static lines, no redraw)
  --no-input     non-interactive mode (no prompts)
  --json         machine-readable UTF-8 JSON on stdout
  --version      print version and exit 0 (zero I/O)
  -h, --help     show help and exit 0 (zero I/O)

exit codes:
  0  ok          task completed with zero fail and zero unknown rows
  1  fail        at least one check failed
  2  usage       bad arguments, unknown verb, or pre-execution refusal
  3  unknown     at least one check unknown and zero failed
"""


def _show_help(t: term.Term, text: str) -> None:
    # On a terminal, help_page treats the timestamp's colon as a section heading.
    # Print the example literally in both checkpoint help and the combined page.
    before, example, after = text.partition(statefile.EXAMPLE)
    t.help_page(before, version=SEMVER, tool_name="agentik session")
    if example:
        t.put(example + "\n", err=False)
        if after.strip():
            t.help_page(after.removeprefix("\n"), version=SEMVER, tool_name="agentik session")


def _run_help(rest: list[str], parser: argparse.ArgumentParser, t: term.Term) -> int:
    topic = rest[1] if len(rest) > 1 else ""
    if not topic:
        t.help_page(parser.format_help(), version=SEMVER, tool_name="agentik session")
        return 0
    if topic == "advanced":
        t.help_page(_ADVANCED_HELP, version=SEMVER, tool_name="agentik session")
        return 0
    if topic == "flags":
        t.help_page(_HELP_FLAGS_TEXT, version=SEMVER, tool_name="agentik session")
        return 0
    if topic == "all":
        chunks = [parser.format_help().rstrip(), _ADVANCED_HELP.rstrip()]
        for name, sp in _verbs(parser).items():
            if name not in HIDDEN_VERBS:
                chunks.append(sp.format_help().rstrip())
        _show_help(t, "\n\n".join(chunks))
        return 0
    if topic in _verbs(parser):
        parser.parse_args([topic, "--help"])
        return 0
    near = _nearest_verb(topic)
    t.refusal_card(
        label="agentik session",
        state=f"no help topic {topic}",
        fix=f"agentik session {near or 'help'} --help" if near else "agentik session help",
        next_command=True,
    )
    raise SystemExit(2)


def main(argv: list[str] | None = None) -> int:
    global _ACTIVE_FLAGS
    install.restore_parent_env()    # before anything can spawn (design/04 §3)
    raw = list(sys.argv[1:] if argv is None else argv)
    try:
        flags, rest = _split_ux_argv(raw, env=os.environ)
    except ValueError as exc:
        _make_term({"plain": True}).refusal_card(
            label="usage",
            state="refused",
            why=str(exc),
            fix="use either --json or --plain",
            next_command=True,
        )
        return 2
    prev_flags = _ACTIVE_FLAGS
    _ACTIVE_FLAGS = flags
    try:
        t = _make_term(flags)
        parser = build_parser()
        if not rest:
            t.welcome(
                name="agentik session",
                version=SEMVER,
                state="ok",
                summary="Preview setup from the suite checkout, check launch inputs in your project, "
                        "then inspect the handoff inside a successor.",
                commands=[(f"{n}. ", command, label) for n, (command, label) in enumerate(_FIRST_RUN, 1)],
                footers=[("Other hosts", "agentik session help run"), ("Advanced", _ADVANCED),
                         ("Every command", "agentik session help")],
                err=True,
            )
            raise SystemExit(2)
        if rest == ["version"]:
            print(f"agentik-session {SEMVER}")
            return 0
        if rest[0] == "help":
            return _run_help(rest, parser, t)
        word = (rest[1:] if rest[:1] == ["--"] else rest)[:1]
        if word and not word[0].startswith("-") and word[0] not in _verbs(parser):
            near = _nearest_verb(word[0])     # R2: in place of argparse's usage and choice list
            t.refusal_card(
                label="agentik session",
                state=f"no verb {word[0]}",
                fix=f"agentik session {near or '--help'}",
                next_command=True,
            )
            raise SystemExit(2)
        args = parser.parse_args(rest)
        args.raw_argv = rest             # `run` prints its own start line from it
        if args.func is cmd_start:
            args.start_argv = raw
        args._ux_flags = flags
        return args.func(args)
    finally:
        _ACTIVE_FLAGS = prev_flags


if __name__ == "__main__":
    raise SystemExit(main())
