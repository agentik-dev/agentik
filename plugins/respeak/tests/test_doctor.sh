#!/bin/bash
# Tests for scripts/respeak-doctor.sh (`make doctor`): agentik_term reading,
# 0/1/2/3 exits, --json parity, and --all against fake `claude` binaries. Bash 3.2 compatible.
#
# Run: bash tests/test_doctor.sh
set -u

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$HERE/.." && pwd)"
DOCTOR="$REPO_ROOT/plugin/scripts/respeak-doctor.sh"

pass=0
fail=0
check() {
  # $1 = description, $2 = expected, $3 = actual
  if [ "$2" = "$3" ]; then pass=$((pass + 1)); echo "ok   - $1"
  else fail=$((fail + 1)); echo "FAIL - $1 (expected '$2', got '$3')"; fi
}
check_in() {
  # $1 = description, $2 = substring, $3 = haystack (collapsed whitespace for wrapped lines)
  local flat
  flat="$(printf '%s' "$3" | tr '\n' ' ' | sed 's/  */ /g')"
  if printf '%s\n' "$flat" | grep -Fq -- "$2"; then pass=$((pass + 1)); echo "ok   - $1"
  else fail=$((fail + 1)); echo "FAIL - $1 (expected '$2' in: $3)"; fi
}

base="$(CDPATH= cd -- "${TMPDIR:-/tmp}" && pwd -P)" || exit 1
work="$(mktemp -d "$base/agentik.XXXXXXXXXX")" || exit 1
[[ $work == "$base"/agentik.?????????? && -d $work && ! -L $work && -O $work ]] || exit 1
[[ "$(CDPATH= cd -- "$work" && pwd -P)" == "$work" ]] || exit 1
trap 'rm -rf "${work:?}"' EXIT
py="$("${PYTHON:-python3}" -c 'import sys; print(sys.executable)')"
pyver="$("$py" -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])')"
manifest="$("$py" -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$REPO_ROOT/plugin/.claude-plugin/plugin.json")"

mkdir -p "$work/bin" "$work/oldbin" "$work/cfg/respeak" "$work/proj/.claude/respeak"
cat > "$work/bin/claude" <<'SH'
#!/bin/bash
case "$*" in
  "--version") echo "9.9.9 (Claude Code)" ;;
  "plugin marketplace list --json") echo '[{"name":"other","source":"github","repo":"x/y"},{"name":"agentik","source":"github","repo":"agentik-dev/agentik"}]' ;;
  "plugin list --json") echo '[{"id":"respeak@agentik","version":"0.6.0","scope":"user"}]' ;;
  *) exit 1 ;;
esac
SH
old_mkt="claude-code-respeak"
cat > "$work/oldbin/claude" <<SH
#!/bin/bash
case "\$*" in
  "--version") echo "9.9.9 (Claude Code)" ;;
  "plugin marketplace list --json") echo '[{"name":"$old_mkt","source":"directory","path":"/src/respeak"}]' ;;
  "plugin list --json") echo '[{"id":"respeak@$old_mkt","version":"0.6.0","scope":"user"}]' ;;
  *) exit 1 ;;
esac
SH
chmod +x "$work/bin/claude" "$work/oldbin/claude"
printf 'narrative: {default_mode: technical}\nno_such_key: 1\n' > "$work/proj/.claude/respeak/config.yaml"

run_doctor() { # $1 = PATH, rest = args
  local p="$1"; shift
  (cd "$work/proj" && env -u CLAUDE_PLUGIN_ROOT PATH="$p" HOME="$work" CLAUDE_CONFIG_DIR="$work/cfg" \
    CLAUDE_PROJECT_DIR="$work/proj" RESPEAK_PYTHON="$py" RESPEAK_CACHE_DIR="$work/cache" bash "$DOCTOR" "$@")
}

# 1. Fake claude answers with 1 unknown config key (warn): exits 0, reading shows degraded + --all shows all 6 checks.
out="$(run_doctor "$work/bin:$(dirname "$py"):/usr/bin:/bin")"; rc=$?
check "exits 0 with a PyYAML python" 0 "$rc"
check_in "reading header" "agentik-respeak doctor" "$out"
check_in "reading degraded grade" "degraded" "$out"
check_in "config row warns" "1 unknown keys" "$out"
check_in "fix line" "fix: agentik respeak config explain" "$out"
check_in "more pointer" "more: agentik-respeak doctor --all" "$out"

out_all="$(run_doctor "$work/bin:$(dirname "$py"):/usr/bin:/bin" --all)"; rc=$?
check "exits 0 with --all" 0 "$rc"
check_in "all: python row" "$py $pyver pyyaml=yes" "$out_all"
check_in "all: claude row" "9.9.9" "$out_all"
check_in "all: marketplace row" "agentik github agentik-dev/agentik" "$out_all"
check_in "all: plugin row" "respeak@agentik 0.6.0, manifest $manifest" "$out_all"
check_in "all: provider row" "provider" "$out_all"
check_in "all: config row" "1 unknown keys" "$out_all"

# 2. Only the old IDs: both lines warn, exits 0.
out="$(run_doctor "$work/oldbin:$(dirname "$py"):/usr/bin:/bin")"; rc=$?
check "exits 0 with the old ids" 0 "$rc"
check_in "old marketplace warns" "$old_mkt directory /src/respeak; old, the switch moves it" "$out"
check_in "old id warns" "respeak@$old_mkt 0.6.0, manifest $manifest; old id, use respeak@agentik" "$out"

# 3. No claude on PATH: marketplace & plugin are unknown (?), exits 3; --json keeps exit 3.
mkdir -p "$work/nobin"
for t in bash dirname sed grep head cat env; do ln -s "$(command -v $t)" "$work/nobin/$t"; done
out="$(run_doctor "$work/nobin:$(dirname "$py")")"; rc=$?
check "exits 3 without claude (unknown probes)" 3 "$rc"
check_in "unknown grade" "unknown" "$out"
check_in "claude missing warns" "! claude" "$out"
check_in "marketplace unknown (?)" "? marketplace" "$out"
check_in "plugin unknown (?)" "? plugin" "$out"

out_json="$(run_doctor "$work/nobin:$(dirname "$py")" --json)"; rc_json=$?
check "--json keeps exit 3 without claude" 3 "$rc_json"
check_in "--json reports unknown count" '"unknown": 2' "$out_json"

# 4. Plugin entry matched by installPath (forks and symlinks).
P="$REPO_ROOT/plugin"
L="$work/L"
ln -s "$P" "$L"
mkdir -p "$work/other"
fake_list() { # $1 = a new bin dir, $2 = the plugin list it prints
  mkdir -p "$1"
  printf '%s\n' "$2" > "$1/plist.json"
  cat > "$1/claude" <<SH
#!/bin/bash
case "\$*" in
  "--version") echo "9.9.9 (Claude Code)" ;;
  "plugin marketplace list --json") echo '[]' ;;
  "plugin list --json") cat "$1/plist.json" ;;
  *) exit 1 ;;
esac
SH
  chmod +x "$1/claude"
}
run_script() { # $1 = PATH, $2 = the script, the rest = env overrides (KEY=VAL) then flags
  p="$1"; s="$2"; shift 2
  (cd "$work/proj" && env -u CLAUDE_PLUGIN_ROOT PATH="$p" HOME="$work" CLAUDE_CONFIG_DIR="$work/cfg" \
    CLAUDE_PROJECT_DIR="$work/proj" RESPEAK_PYTHON="$py" RESPEAK_CACHE_DIR="$work/cache" "$@" bash "$s" --all)
}
tail_path="$(dirname "$py"):/usr/bin:/bin"
fork="respeak@acme-tools 0.12.6-acme.1, manifest $manifest"

fake_list "$work/fork" '[{"id":"respeak@acme-tools","version":"0.12.6-acme.1","scope":"user","installPath":"'"$P"'"}]'
out="$(run_script "$work/fork:$tail_path" "$DOCTOR")"; rc=$?
check_in "a fork's install, by its installPath" "$fork" "$out"
check "exits 0 from a fork's install" 0 "$rc"
out="$(run_script "$work/fork:$tail_path" "$L/scripts/respeak-doctor.sh")"
check_in "a fork's install, run through a link to it" "$fork" "$out"
out="$(run_script "$work/fork:$tail_path" "$DOCTOR" CLAUDE_PLUGIN_ROOT="$L")"
check_in "a fork's install, CLAUDE_PLUGIN_ROOT a link to it" "$fork" "$out"

fake_list "$work/both" '[{"id":"respeak@agentik","version":"0.6.0","scope":"user","installPath":"'"$work/other"'"},{"id":"respeak@acme-tools","version":"0.12.6-acme.1","scope":"user","installPath":"'"$P"'"}]'
out="$(run_script "$work/both:$tail_path" "$DOCTOR")"
check_in "the path decides, not the fixed id" "$fork" "$out"

fake_list "$work/oldat" '[{"id":"respeak@'"$old_mkt"'","version":"0.6.0","scope":"user","installPath":"'"$P"'"}]'
out="$(run_script "$work/oldat:$tail_path" "$DOCTOR")"
check_in "the old id at this folder keeps its note" "respeak@$old_mkt 0.6.0, manifest $manifest; old id, use respeak@agentik" "$out"

# 5. No entry at this folder: fixed id (0), old id (0), not installed (0), invalid JSON (3).
fake_list "$work/gone" '[{"id":"respeak@agentik","version":"0.6.0","scope":"user","installPath":"'"$work/gone-folder"'"}]'
out="$(run_script "$work/gone:$tail_path" "$DOCTOR")"; rc=$?
check_in "an installPath that is gone: the fixed id" "respeak@agentik 0.6.0, manifest $manifest" "$out"
check "exits 0 with an installPath that is gone" 0 "$rc"

fake_list "$work/gonefork" '[{"id":"respeak@acme-tools","version":"0.12.6-acme.1","scope":"user","installPath":"'"$work/gone-folder"'"}]'
out="$(run_script "$work/gonefork:$tail_path" "$DOCTOR")"; rc=$?
check_in "a fork at a folder that is gone: not installed" "not installed" "$out"
check "exits 0 with a fork at a folder that is gone" 0 "$rc"

fake_list "$work/elsewhere" '[{"id":"respeak@acme-tools","version":"0.12.6-acme.1","scope":"user","installPath":"'"$work/other"'"}]'
out="$(run_script "$work/elsewhere:$tail_path" "$DOCTOR")"
check_in "a fork at another folder: not installed" "not installed" "$out"

fake_list "$work/nojson" 'not json'
out="$(run_script "$work/nojson:$tail_path" "$DOCTOR")"; rc=$?
check_in "a list that is no JSON: unknown plugin list" "unreadable plugin list" "$out"
check "exits 3 with a list that is no JSON" 3 "$rc"
out_nojson="$(run_doctor "$work/nojson:$tail_path" --json)"; rc_nojson=$?
check "--json exits 3 with invalid plugin JSON" 3 "$rc_nojson"

fake_list "$work/nopath" '[{"id":"respeak@agentik","version":"0.6.0","scope":"user"},{"id":"respeak@acme-tools","version":"1.0.0","installPath":null}]'
out="$(run_script "$work/nopath:$tail_path" "$DOCTOR")"
check_in "entries with no installPath: the fixed id" "respeak@agentik 0.6.0, manifest $manifest" "$out"

# 6. Global flags, zero-I/O metadata verbs, and refusals.
out="$(run_doctor "$work/bin:$tail_path" --plain --json 2>&1)"; rc=$?
check "--plain + --json exits 2" 2 "$rc"
check_in "--plain + --json refuses cleanly" "refused" "$out"

out="$(run_doctor "$work/nobin" --version)"; rc=$?
check "--version exits 0 with zero claude/py" 0 "$rc"
check "version matches manifest" "respeak-doctor $manifest" "$out"

out="$(run_doctor "$work/nobin" help)"; rc=$?
check "help exits 0" 0 "$rc"
check_in "help lists global flags" "--plain" "$out"

echo "$pass passed, $fail failed"
[ "$fail" -eq 0 ]
