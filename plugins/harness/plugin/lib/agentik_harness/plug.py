"""GUIDE section 11 plug (`agentik.describe/1` and `agentik.config/1`)."""

import json
import os

from . import VERSION
from .paths import default_agy_plugin_dir
from .vocabulary import discover_vocabulary
from .yaml_lite import (
    HOST_CONFIG_CHOICES,
    DEFAULT_PREFERENCES,
    find_git_top,
    host_preference,
    load_merged_preferences,
)

__all__ = ["cmd_describe", "config_object", "describe_object"]

TOOL = "harness"
REPO = "agentik-dev/agentik-harness"
PLUGIN = "harness@agentik"
SUMMARY = "Multi-host bootstrap and control plane for Antigravity, Claude Code, and Auggie."

NEEDS = [
    {
        "name": "git",
        "kind": "program",
        "why": "finds repo top levels and checks edit-gates",
        "optional": False,
    },
    {
        "name": "agy",
        "kind": "program",
        "why": "queries Antigravity usage windows and validates the native plugin",
        "optional": True,
    },
    {
        "name": "decisions@agentik",
        "kind": "plugin",
        "why": "maintains DECISIONS.md and OPEN-QUESTIONS.md",
        "optional": True,
    },
    {
        "name": "respeak@agentik",
        "kind": "plugin",
        "why": "renders narratives in ELI5, BLUF, and technical modes",
        "optional": True,
    },
]

READS = [
    {"kind": "config", "name": "settings", "argv": ["describe", "config", "--json"]},
    {"kind": "doctor", "name": "doctor", "argv": ["doctor", "--json"]},
    {"kind": "status", "name": "band", "argv": ["band", "--json"]},
    {"kind": "status", "name": "status", "argv": ["status", "--json"]},
]

SUMMARIES = {
    "defaults.host": "Default host for agentik harness session (auto, agy, claude, or auggie).",
    "context.auggie_ceiling_tokens": "Positive token limit for Auggie. Auto follows the window that the session log states, else the model's, with a 140000 fallback.",
    "context.ceiling_tokens": "The token ceiling on Antigravity 1M context windows before clean charter respawn.",
    "alignment.max_parallel_workers": "Default maximum active builder subagents per sitting.",
    "alignment.cutoff_severity": "Lowest severity built in active runs before deferring to NICE_TO_HAVE.md.",
    "pacing.steady_max_5h": "Five-hour usage fraction below which steady frontier pacing holds.",
    "pacing.reserve_5h": "Five-hour usage fraction at which reserve sleeps until window reset.",
    "agy.plugin_dir": "Where sync writes the native Antigravity agentik-agy plugin.",
    "vocabulary.path": "Active .agentik/vocabulary.yaml discovered for this directory.",
}


def _verbs_list():
    from .verbs import ALL_VERB_SUMMARIES, TOP_VERBS
    return [
        {"name": name, "summary": summary, "top": name in TOP_VERBS}
        for name, summary in ALL_VERB_SUMMARIES.items()
    ]


def describe_object():
    return {
        "schema": "agentik.describe/1",
        "ok": True,
        "tool": TOOL,
        "version": VERSION,
        "summary": SUMMARY,
        "repo": REPO,
        "plugin": PLUGIN,
        "needs": NEEDS,
        "verbs": _verbs_list(),
        "reads": READS,
    }


def _make_setting(key, value, default, stype, layer="default", path=None, choices=None):
    return {
        "key": key,
        "value": value,
        "default": default,
        "type": stype,
        "choices": choices,
        "summary": SUMMARIES[key],
        "source": {"layer": layer, "path": path, "line": None},
        "change": {
            "kind": "edit" if path else "command",
            "command": None if path else "agentik harness sync",
            "path": path,
            "block": "%s: %s" % (key.split(".")[-1], json.dumps(value)) if path else None,
            "note": "Edit ~/.config/agentik/config.yaml, preferences.yaml, or .agentik/config.yaml, then run `agentik harness sync`.",
        },
        "live": True,
        "values": [] if value is None else [{"layer": layer, "value": value}],
    }


SUITE_DEFAULT_SUMMARIES = {
    "checkouts": "The repos the suite reads across, one path an item.",
    "kind": "What this repo is to the suite; hq marks the top of a tree.",
    "watcher.match": "The program and the words after it that find the watcher's process.",
    "watcher.start": "The line that starts the watcher.",
    "watcher.beat": "The file the watcher writes while it runs.",
    "watcher.writer": "The name a beat must carry to count as the watcher's own.",
    "sources": "Where a tool comes from: a plugin id, or the folder of its plugin.",
}


def config_object(key=None, cwd=None, env=None, summaries=None):
    cwd = os.getcwd() if cwd is None else cwd
    env = os.environ if env is None else env
    sources = {}
    prefs, layers = load_merged_preferences(cwd=cwd, env=env, sources=sources)
    warnings = []

    def preference(dotted, kind, convert):
        section, name = dotted.split(".")
        default = DEFAULT_PREFERENCES[section][name]
        block = prefs.get(section)
        value = block.get(name, default) if isinstance(block, dict) else default
        origin = sources.get(dotted, ("default", None))
        try:
            value = convert(value)
        except (TypeError, ValueError, OverflowError):
            warnings.append({"key": dotted, "path": origin[1], "line": None,
                             "reason": "value", "value": value})
            value, origin = default, ("default", None)
        return _make_setting(dotted, value, default, kind, *origin)

    vpath = discover_vocabulary(cwd, env=env)
    vocab_layer = "default"
    if vpath:
        top = find_git_top(cwd)
        vocab_layer = "tree" if top and os.path.dirname(os.path.dirname(vpath)) == os.path.dirname(top) else "repo"
    pdir = default_agy_plugin_dir(env)
    plugin_layer = "env" if env.get("AGENTIK_AGY_PLUGIN_DIR") else "default"
    host_key, default_host = host_preference(prefs)
    host_layer, host_path = sources.get(host_key, ("default", None))
    if default_host not in HOST_CONFIG_CHOICES:
        warnings.append({
            "path": host_path,
            "line": None,
            "key": "defaults.host",
            "reason": "choice",
            "value": default_host,
        })
    rows = [
        _make_setting(
            "defaults.host",
            default_host,
            "auto",
            "choice",
            host_layer,
            host_path,
            choices=list(HOST_CONFIG_CHOICES),
        ),
        preference("context.ceiling_tokens", "integer", int),
        _make_setting("context.auggie_ceiling_tokens",
                      (prefs["context"].get("auggie_ceiling_tokens", "auto")
                       if isinstance(prefs["context"], dict) else "auto"),
                      "auto", "integer", *sources.get("context.auggie_ceiling_tokens", ("default", None))),
        preference("alignment.max_parallel_workers", "integer", int),
        preference("alignment.cutoff_severity", "string", str),
        preference("pacing.steady_max_5h", "number", float),
        preference("pacing.reserve_5h", "number", float),
        _make_setting("agy.plugin_dir", pdir, default_agy_plugin_dir({"HOME": env.get("HOME")}),
                      "path", plugin_layer, None),
        _make_setting("vocabulary.path", vpath, None, "path", vocab_layer, vpath),
    ]
    from agentik_suite import settings as suite_settings
    suite_body = suite_settings.resolve(env, cwd, summaries or SUITE_DEFAULT_SUMMARIES)
    seen_paths = {ly.get("path") for ly in layers if ly.get("path")}
    merged_layers = list(layers)
    for sly in suite_body["layers"]:
        if sly.get("path") and sly.get("path") not in seen_paths:
            merged_layers.append(sly)
            seen_paths.add(sly.get("path"))
    rows.extend(suite_body["settings"])
    if key is not None:
        rows = [r for r in rows if r["key"] == key]
    return {
        "schema": "agentik.config/1",
        "ok": True,
        "tool": TOOL,
        "layers": merged_layers,
        "settings": rows,
        "warnings": warnings + list(suite_body["warnings"]),
    }


def cmd_describe(args, out, err):
    env = getattr(args, "_env", None)
    words = list(args.words or [])
    if not args.json or (words and words[0] != "config") or len(words) > 2:
        err.write("describe takes `describe --json` or `describe config --json [KEY]`\n")
        return 2
    if not words:
        out.write(json.dumps(describe_object(), indent=2) + "\n")
        return 0
    key = words[1] if len(words) == 2 else None
    try:
        obj = config_object(key=key, env=env)
    except Exception as exc:  # noqa: BLE001
        path = getattr(exc, "path", None)
        line = getattr(exc, "line", None)
        loc = "%s:%s: " % (path, line) if path and line else ("%s: " % path if path else "")
        out.write(json.dumps({
            "schema": "agentik.config/1",
            "ok": False,
            "tool": TOOL,
            "error": {"code": "bad_file", "message": "%s%s" % (loc, exc), "remedy": None},
        }) + "\n")
        return 2
    out.write(json.dumps(obj, indent=2) + "\n")
    return 0
