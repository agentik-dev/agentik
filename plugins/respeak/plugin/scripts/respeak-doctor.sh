#!/bin/bash
# respeak-doctor.sh: check python, claude, marketplace, plugin, provider, and config.
#
#   respeak-doctor.sh [--all] [--json] [--plain] [--color] [--no-color]
#                     [--ascii] [--accessible] [--no-input]
#   respeak-doctor.sh --help | help | --version | version | describe --json
#
# Exit 0 ok/warn, 1 fail (missing PyYAML or unreadable config), 2 usage/refusal, 3 unknown.
# Reads only: the plugin's own files, `claude --version`, and the two
# `claude plugin ... --json` lists. Writes nothing. bash 3.2 compatible.
set -u

script_dir="$(cd "$(dirname "$0")" && pwd)"
root="${CLAUDE_PLUGIN_ROOT:-$(cd "$script_dir/.." && pwd)}"

plain=0; json=0; all_rows=0; probe=0
help_mode=0; version_mode=0; describe_mode=0
bad_arg=""
gflags=()

while [ $# -gt 0 ]; do
  case "$1" in
    --plain) plain=1; gflags+=("$1"); shift ;;
    --json) json=1; gflags+=("$1"); shift ;;
    --color|--no-color|--ascii|--accessible|--no-input) gflags+=("$1"); shift ;;
    --all) all_rows=1; shift ;;
    --probe) probe=1; shift ;;
    -h|--help|help) help_mode=1; shift ;;
    --version|version) version_mode=1; shift ;;
    describe) describe_mode=1; shift ;;
    *) bad_arg="$1"; break ;;
  esac
done

manifest_version() {
  local v
  v="$(sed -n 's/^[[:space:]]*"version":[[:space:]]*"\([^"]*\)".*/\1/p' "$root/.claude-plugin/plugin.json" 2>/dev/null | head -n 1)"
  printf '%s' "${v:-unknown}"
}

print_help_text() {
  cat <<'EOF'
respeak-doctor: check the tool and what it needs.

usage: respeak-doctor [--all] [--json] [global flags]

commands:
  --all           Show every check row including passing checks
  --json          Emit agentik.doctor/1 JSON on stdout
  version         Print the tool version (zero I/O)
  help            Print this help (zero I/O)

global:
  --plain         Emit plain text with zero escapes
  --color         Force color escapes
  --no-color      Disable color escapes
  --ascii         Use 1-column ASCII marks
  --accessible    Screen-reader mode (no live redraw)
  --no-input      Non-interactive mode
  --json          Emit clean UTF-8 JSON on stdout

exit codes:
  0  ok or warning only
  1  one or more checks failed
  2  usage error or conflicting flags
  3  one or more checks could not be read (unknown)
EOF
}

if [ "$version_mode" -eq 1 ] && [ -z "$bad_arg" ]; then
  if [ "$plain" -eq 1 ] && [ "$json" -eq 1 ]; then
    echo "x respeak-doctor  refused: --json and --plain are two surfaces; give one" >&2
    exit 2
  fi
  echo "respeak-doctor $(manifest_version)"
  exit 0
fi

if [ "$help_mode" -eq 1 ] && [ -z "$bad_arg" ]; then
  if [ "$plain" -eq 1 ] && [ "$json" -eq 1 ]; then
    echo "x respeak-doctor  refused: --json and --plain are two surfaces; give one" >&2
    exit 2
  fi
  print_help_text
  exit 0
fi

if [ "$describe_mode" -eq 1 ] && [ -z "$bad_arg" ]; then
  if [ "$plain" -eq 1 ] && [ "$json" -eq 1 ]; then
    echo "x respeak-doctor  refused: --json and --plain are two surfaces; give one" >&2
    exit 2
  fi
  if [ "$json" -ne 1 ]; then
    echo "x respeak-doctor  refused: describe requires --json" >&2
    exit 2
  fi
  printf '{"schema": "agentik.describe/1", "ok": true, "tool": "respeak-doctor", "version": "%s"}\n' "$(manifest_version)"
  exit 0
fi

. "$script_dir/respeak-python.sh"
py="${RESPEAK_PY:-${RESPEAK_PY_STD:-}}"

if [ "$plain" -eq 1 ] && [ "$json" -eq 1 ]; then
  if [ -n "$py" ]; then
    "$py" -B "$script_dir/respeak_term.py" refuse "respeak-doctor" "refused: --json and --plain are two surfaces; give one" "agentik-respeak doctor --help"
  else
    echo "x respeak-doctor  refused: --json and --plain are two surfaces; give one" >&2
  fi
  exit 2
fi

if [ -n "$bad_arg" ]; then
  if [ -n "$py" ]; then
    "$py" -B "$script_dir/respeak_term.py" refuse ${gflags[@]+"${gflags[@]}"} "respeak-doctor" "unknown argument $bad_arg" "agentik-respeak doctor --help"
  else
    echo "x respeak-doctor  unknown argument $bad_arg" >&2
  fi
  exit 2
fi

if [ "$json" -eq 1 ] && [ "$probe" -ne 1 ]; then
  if [ -n "$py" ]; then
    exec "$py" -B "$script_dir/respeak-plug.py" doctor ${gflags[@]+"${gflags[@]}"}
  fi
  printf '{"schema": "agentik.doctor/1", "ok": false, "tool": "respeak", "error": {"code": "missing_need", "message": "no python3 found on PATH", "remedy": null}}\n'
  exit 2
fi

new_mkt="agentik"
old_mkt="claude-code-respeak"

probe_checks() {
  # python
  if [ -n "$py" ]; then
    ver="$("$py" -B -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])' 2>/dev/null)"
    path="$("$py" -B -c 'import sys; print(sys.executable)' 2>/dev/null)"
    if [ -n "${RESPEAK_PY:-}" ]; then yaml=yes; else yaml=no; fi
    echo "python: ${path:-$py} ${ver:-unknown} pyyaml=$yaml"
  else
    echo "python: missing pyyaml=no"
  fi

  # The selector and lookup value are data, including quotes in a path.
  json_field() {
    [ -n "$py" ] || return 0
    "$py" -B -c 'import json, os, sys
try:
    data = json.load(sys.stdin)
except ValueError:
    sys.exit(1)
kind, key = sys.argv[1:]
if kind == "manifest":
    if isinstance(data, dict) and data.get("version"):
        print(data["version"])
    sys.exit()
for row in data:
    if not isinstance(row, dict):
        continue
    if kind == "market" and row.get("name") == key:
        print(row.get("source", "?"), row.get("path") or row.get("repo")
              or row.get("url") or row.get("installLocation", "?"))
        break
    if kind == "plugin" and row.get("id") == key:
        print(row.get("version", "?"))
        break
    path = row.get("installPath")
    if kind == "folder" and row.get("id") and isinstance(path, str):
        try:
            if os.path.samefile(path, key):
                print(row["id"], row.get("version", "?"))
                break
        except (OSError, ValueError):
            continue' "$@" 2>/dev/null
  }

  json_is_list() {
    [ -n "$py" ] || return 1
    "$py" -B -c 'import json, sys
try:
    d = json.load(sys.stdin)
    sys.exit(0 if isinstance(d, list) else 1)
except Exception:
    sys.exit(1)' 2>/dev/null
  }

  # claude, marketplace, plugin
  inst=""
  if command -v claude >/dev/null 2>&1; then
    cver="$(claude --version 2>/dev/null | head -n 1)"
    if [ -n "$cver" ]; then
      echo "claude: ${cver%% *}"
    else
      echo "claude: unknown (claude --version unreadable)"
    fi
    mlist="$(claude plugin marketplace list --json 2>/dev/null)"
    plist="$(claude plugin list --json 2>/dev/null)"

    if [ -n "$py" ] && ! printf '%s' "$mlist" | json_is_list; then
      echo "marketplace: unknown (unreadable marketplace list)"
    else
      mkt_of() { printf '%s' "$mlist" | json_field market "$1"; }
      mkt="$(mkt_of "$new_mkt")"
      if [ -n "$mkt" ]; then
        echo "marketplace: $new_mkt $mkt"
      else
        mkt="$(mkt_of "$old_mkt")"
        if [ -n "$mkt" ]; then
          echo "marketplace: $old_mkt $mkt; old, the switch moves it"
        else
          echo "marketplace: none"
        fi
      fi
    fi

    if [ -n "$py" ] && ! printf '%s' "$plist" | json_is_list; then
      echo "plugin: unknown (unreadable plugin list)"
      inst="__unknown__"
    else
      inst_of() { printf '%s' "$plist" | json_field plugin "$1"; }
      inst_at() { printf '%s' "$plist" | json_field folder "$1"; }
      pid="respeak@$new_mkt"; note=""
      hit="$(inst_at "$root")"
      if [ -n "$hit" ]; then
        pid="${hit%% *}"; inst="${hit#* }"
      else
        inst="$(inst_of "$pid")"
        [ -z "$inst" ] && { inst="$(inst_of "respeak@$old_mkt")"; [ -n "$inst" ] && pid="respeak@$old_mkt"; }
      fi
      [ -n "$inst" ] && [ "$pid" = "respeak@$old_mkt" ] && note="; old id, use respeak@$new_mkt"
      if [ -n "$inst" ]; then
        mver="$(json_field manifest "" < "$root/.claude-plugin/plugin.json")"
        echo "plugin: $pid $inst, manifest ${mver:-unknown}$note"
      else
        echo "plugin: not installed"
      fi
    fi
  else
    echo "claude: missing"
    echo "marketplace: unchecked, claude missing"
    echo "plugin: unchecked, claude missing"
  fi

  # provider, config
  if [ -n "${RESPEAK_PY:-}" ]; then
    prov="$(CLAUDE_PLUGIN_ROOT="$root" bash "$script_dir/respeak-config.sh" explain --for README.md 2>/dev/null | grep -m 1 '^provider:')"
    echo "${prov:-provider: unknown}"
    cfgdir="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
    proj="${CLAUDE_PROJECT_DIR:-$PWD}"
    files=""
    for f in "$cfgdir/respeak/config.yaml" "$proj/.claude/respeak/config.yaml" "$proj/.claude/respeak/config.local.yaml"; do
      [ -f "$f" ] && files="$files
$f"
    done
    n=0
    if [ -n "$files" ]; then
      n="$(printf '%s\n' "$files" | sed '/^$/d' | while IFS= read -r f; do
        "$RESPEAK_PY" -B "$script_dir/respeak-config.py" validate --plugin-root "$root" "$f" 2>/dev/null
      done | grep -c 'unknown top-level key')"
    fi
    echo "config: ${n:-0} unknown keys"
  else
    echo "provider: unchecked, no PyYAML"
    echo "config: unchecked, no PyYAML"
  fi
}

if [ "$probe" -eq 1 ]; then
  probe_checks
  exit 0
fi

if [ -n "$py" ]; then
  [ "$all_rows" -eq 1 ] && gflags+=(--all)
  probe_checks | "$py" -B "$script_dir/respeak-plug.py" doctor-reading ${gflags[@]+"${gflags[@]}"}
  exit $?
fi

# Fallback when no python3 exists on PATH at all.
probe_checks
exit 1
