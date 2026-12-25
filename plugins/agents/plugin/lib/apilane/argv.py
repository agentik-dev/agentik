"""The shard's command line, and the CLI it starts (design/21 items 28, 29; §9 R1-F5).

The argv is constructed, never filtered: there is no pass-through, so no caller flag can
widen it. The prompt travels on stdin and is never an argument; no key, token or base URL
is ever an argument. Claude Code resolves a repeated flag first-wins, so each flag is
written once.
"""
import math
import os
import re

from . import types as _types

# --add-dir does not confine Read, so the highest-value credential paths are denied for
# Read, Grep and Glob as a second layer behind --tools (the old wrapper's list, as it was).
# The kernel wall is the boundary; this is defence in depth. '~/...' is home-relative and
# '//...' absolute in Claude Code's rule syntax.
DENY_PATHS = (
    "~/.ssh/**",
    "~/.gnupg/**",
    "~/.aws/**",
    "~/.config/gh/**",
    "~/.kube/**",
    "~/.docker/**",
    "~/.netrc",
    "~/.config/claude-code/**",
    "~/.claude/**",
    "~/.claude.json",
    "~/.config/sops/**",
    "~/.git-credentials",
    "~/.npmrc",
    "~/.pypirc",
    "~/.config/gcloud/**",
    "~/.password-store/**",
    "~/.local/share/keyrings/**",
    "//proc/**",
)

# The flags a built argv must carry; a missing one is a bug in this module. The money flag is
# required of a worker with no provider and refused for one with an endpoint, which costs nothing
# the CLI can count.
MONEY = "--max-budget-usd"
INVARIANT = ("--tools", "--allowedTools", "--disallowedTools", "--permission-mode",
             MONEY, "--output-format")


class ClaudeNone(Exception):
    """No executable `claude` on the path searched."""

    code = "claude.none"

    def __init__(self, path):
        Exception.__init__(self, self.code)
        self.fields = {"path": path}

    def __str__(self):
        return self.code


# A writing type's tools denied by name beside its paths (design/32 D13): no shell, no web, no
# agent under either of the names the CLI has carried. `Write` is no tool of the type (al9c W1):
# a `Write(<path>)` rule matches nothing, so it is denied by name alone.
WRITER_DENIED = ("Write", "Bash", "WebFetch", "WebSearch", "Agent", "Task")


def deny_reads():
    return ["%s(%s)" % (t, p) for p in DENY_PATHS for t in _types.TOOLS]


def deny_writes(tools):
    """A writing type's `--disallowedTools`: the denied paths for each of its tools, then the
    tools it never has, by name."""
    return (["%s(%s)" % (t, p) for p in DENY_PATHS for t in tools]
                    + list(WRITER_DENIED))


def _value(flag, val):
    if not isinstance(val, str) or not val or val.startswith("-"):
        raise ValueError("%s: a value may not be empty or begin with '-'" % flag)
    return val


def _ceiling(val):
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError("--max-budget-usd: not a number")
    if not math.isfinite(val) or val < 0:
        raise ValueError("--max-budget-usd: not a non-negative finite number")
    return "%.4f" % val


def with_tool(argv, path):
    """`argv` with the lane's check tool (al22 R2, N7): `--mcp-config <path> --strict-mcp-config`
    after `--bare`, and the tool's name one more value of `--allowedTools` alone, never of
    `--tools` and never a path rule of `--disallowedTools`."""
    from apilane import checktool
    if not os.path.isabs(_value("--mcp-config", path)):
        raise ValueError("--mcp-config: %s is not an absolute path" % path)
    argv = list(argv)
    at = argv.index("--disallowedTools")
    return argv[:2] + ["--mcp-config", path, "--strict-mcp-config"] + argv[2:at] + [
        checktool.TOOL_NAME] + argv[at:]


# al25 R8: a session id as the CLI prints it in its envelope; any other value is no id
SESSION_ID = re.compile(r"\A[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")


def session_id(val):
    """`val` where it is a plain session id (the shape the CLI prints), else None: a leading
    dash, a path separator or any other character is no id (al25 R8)."""
    return val if isinstance(val, str) and SESSION_ID.match(val) else None


def with_session(argv, resume=None):
    """`argv` with the turn's session kept in the run's config folder: `--no-session-persistence`
    left out; with `resume`, a plain session id, `--resume <id>` before `--print` (al25 R8,
    probe 5). The rest is the argv as given, in its order."""
    argv = list(argv)
    if "--no-session-persistence" in argv:
        argv.remove("--no-session-persistence")
    if resume is not None:
        if session_id(resume) is None:
            raise ValueError("--resume: not a session id")
        at = argv.index("--print")
        argv[at:at] = ["--resume", resume]
    return argv


def build(shard, *, claude, dirs, ceiling_usd, run_dir, restricted=True, lane=None):
    """The child's argv: `claude` first, `--bare` second, the type's flags, then the dirs."""
    return _build(shard, claude=claude, dirs=dirs, run_dir=run_dir, restricted=restricted,
                  money=[MONEY, _ceiling(ceiling_usd)], provider=None, lane=lane)


def build_endpoint(shard, *, claude, dirs, run_dir, provider, restricted=True, ceiling_usd=None):
    """`build` for a worker whose model is a declared endpoint (`provider.Endpoint`): its model
    and its effort, `--max-turns` where it declares one, and no money flag. An amount, a shard
    that asks for `fable`, or a value made for another type is an error."""
    if provider is None:
        raise ValueError("provider: none given")
    if ceiling_usd is not None:
        raise ValueError("%s: refused for a worker with a provider" % MONEY)
    if getattr(shard, "fable", False) is True:
        raise ValueError("fable: refused for a worker with a provider")
    if provider.kind != getattr(shard, "type", None):
        raise ValueError("provider: made for type %s, not %s" % (
            provider.kind, getattr(shard, "type", None)))
    return _build(shard, claude=claude, dirs=dirs, run_dir=run_dir, restricted=restricted,
                  money=[], provider=provider)


def _build(shard, *, claude, dirs, run_dir, restricted, money, provider, lane=None):
    t = _types.TYPES.get(getattr(shard, "type", None))
    if t is None:
        raise ValueError("type: not one of %s" % ", ".join(sorted(_types.TYPES)))
    if not os.path.isabs(_value("claude", claude)) or not os.path.isabs(
            _value("run_dir", run_dir)):
        raise ValueError("claude and run_dir are absolute paths")
    writes = getattr(t, "writes", False)
    tools = t.tools if writes else _types.TOOLS
    deny = deny_writes(t.tools) if writes else deny_reads()   # al9d: one argument for each rule
    argv = [claude, "--bare",
            "--tools", ",".join(tools),
            "--allowedTools", *[_value("--allowedTools", r) for r in tools],
            "--disallowedTools", *[_value("--disallowedTools", r) for r in deny],
            "--permission-mode", "dontAsk",
            "--permission-prompts", "none",
            *money,
            "--exclude-dynamic-system-prompt-sections",
            "--output-format", "stream-json", "--verbose",
            "--no-session-persistence"]
    if restricted:
        argv.append("--restricted")
    fable = getattr(shard, "fable", False) is True      # al16 T3
    if provider is None:
        argv += ["--model", _types.model(t.name, fable, lane=lane), "--effort",
                 _types.effort(t.name, fable)]
    else:
        argv += ["--model", _value("--model", provider.model), "--effort", provider.effort]
        if provider.max_turns is not None:
            argv += ["--max-turns", str(provider.max_turns)]
    if t.schema is not None:
        argv += ["--json-schema", t.schema]
    argv += ["--append-system-prompt", _types.ROLES[t.name], "--print"]
    for d in dirs:
        if not os.path.isabs(_value("--add-dir", d)):
            raise ValueError("--add-dir: %s is not an absolute path" % d)
        argv += ["--add-dir", d]
    for flag in INVARIANT:
        if (flag in argv) != (flag != MONEY or provider is None):
            raise AssertionError("argv built %s %s" % (
                "with" if flag in argv else "without", flag))
    return argv


def find_claude(path=None):
    """The real path of the first `claude` on `path` that resolves to an executable file.

    Under the wall the PATH name, often a link inside the denied home, does not start;
    the resolved path does, so the resolved path is what a shard runs.
    """
    if path is None:
        path = os.environ.get("PATH", "")
    for d in path.split(os.pathsep):
        if not d:
            continue
        real = os.path.realpath(os.path.join(d, "claude"))
        if os.path.isfile(real) and os.access(real, os.X_OK):
            return real
    raise ClaudeNone(path)
