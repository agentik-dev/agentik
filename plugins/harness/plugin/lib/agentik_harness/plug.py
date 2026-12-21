"""GUIDE section 11 plug (`agentik.describe/1` and `agentik.config/1`)."""

import json
import os

from . import VERSION
from .sync import default_agy_plugin_dir
from .vocabulary import discover_vocabulary
from .yaml_lite import (
    HOST_CONFIG_CHOICES,
    configured_default_host,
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
    "context.auggie_ceiling_tokens": "Positive token limit for Auggie. Auto follows the model window with a 140000 fallback.",
    "context.ceiling_tokens": "The token ceiling on Antigravity 1M context windows before clean charter respawn.",
    "alignment.max_parallel_workers": "Default maximum active builder subagents per sitting.",
    "alignment.cutoff_severity": "Lowest severity built in active runs before deferring to NICE_TO_HAVE.md.",
    "pacing.steady_max_5h": "Five-hour usage fraction below which steady frontier pacing holds.",
    "pacing.reserve_5h": "Five-hour usage fraction at which reserve sleeps until window reset.",
    "agy.plugin_dir": "Where sync writes the native Antigravity agentik-agy plugin.",
    "vocabulary.path": "Active .agentik/vocabulary.yaml discovered for this directory.",
}


def _verbs_list():
    from .cli import ALL_VERB_SUMMARIES, TOP_VERBS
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
    aug_key = "context.auggie_ceiling_tokens"
    aug_layer, aug_path = sources.get(aug_key, ("default", None))
    active_layer = "default"
    active_path = None
    for ly in layers:
        if ly["present"] and ly["path"]:
            active_layer = ly["name"]
            active_path = ly["path"]

    vpath = discover_vocabulary(cwd, env=env)
    pdir = default_agy_plugin_dir(env)
    default_host = configured_default_host(prefs)
    host_warnings = []
    if default_host not in HOST_CONFIG_CHOICES:
        host_warnings.append({
            "path": active_path,
            "line": None,
            "key": "defaults.host",
            "reason": "choice",
            "value": default_host,
        })
    host_layer = active_layer if default_host != "auto" else "default"
    host_path = active_path if default_host != "auto" else None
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
        _make_setting(
            "context.ceiling_tokens",
            int((prefs.get("context") or {}).get("ceiling_tokens", 350000)),
            350000,
            "integer",
            active_layer,
            active_path,
        ),
        _make_setting(
            aug_key,
            (prefs.get("context") or {}).get("auggie_ceiling_tokens", "auto"),
            "auto",
            "integer",
            aug_layer,
            aug_path,
        ),
        _make_setting(
            "alignment.max_parallel_workers",
            int((prefs.get("alignment") or {}).get("max_parallel_workers", 1)),
            1,
            "integer",
            active_layer,
            active_path,
        ),
        _make_setting(
            "alignment.cutoff_severity",
            str((prefs.get("alignment") or {}).get("cutoff_severity", "S3")),
            "S3",
            "string",
            active_layer,
            active_path,
        ),
        _make_setting(
            "pacing.steady_max_5h",
            float((prefs.get("pacing") or {}).get("steady_max_5h", 0.65)),
            0.65,
            "number",
            active_layer,
            active_path,
        ),
        _make_setting(
            "pacing.reserve_5h",
            float((prefs.get("pacing") or {}).get("reserve_5h", 0.92)),
            0.92,
            "number",
            active_layer,
            active_path,
        ),
        _make_setting("agy.plugin_dir", pdir, pdir, "path", "default", None),
        _make_setting("vocabulary.path", vpath, None, "path", "repo" if vpath else "default", vpath),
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
        "warnings": host_warnings + list(suite_body["warnings"]),
    }


def cmd_describe(args, out, err):
    env = getattr(args, "_env", None)
    words = list(args.words or [])
    if args.json and words and words[0] == "sources":
        from agentik_suite import cli as suite_cli
        return suite_cli.main(["describe"] + words + ["--json"], env=env, out=out, err=err)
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
