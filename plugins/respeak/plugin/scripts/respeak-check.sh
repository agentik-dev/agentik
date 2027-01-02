#!/bin/bash
# Gate, and optionally verify, a set of Markdown files from the committed
# configuration: the style check, run by hand or in CI. No hook runs it.
#
#   respeak-check.sh [--verify <git-ref>] [--prose-keys KEYS] [--allow-strings]
#                    [--allow-restructure] [--packs A,B] [--quiet] [FILE...]
#
# With no FILE, every Markdown file git knows about under the current
# directory is checked: tracked files plus untracked files that are not
# ignored, so a new page is gated before its first commit. The project's
# gate.include and gate.exclude decide which of them apply, so an excluded
# file reports "skipped", never "blocked".
#
# --verify REF  For each file that differs from REF, also require the edit
#               to be meaning-invariant (scripts/respeak-verify-edit.py):
#               headings, block structure, links, fenced code, inline code,
#               and numbers unchanged. Each path is read at REF from the
#               current directory, so a project nested in a larger repo
#               compares its own files. Files absent from REF are new and are
#               not verified. What the verifier may relax comes from each
#               file's resolved configuration, `editorial_pass`:
#               `restructure: apply` passes --allow-restructure,
#               `verify.prose_keys` passes --prose-keys, `verify.allow_strings`
#               passes --allow-strings, and `verify.paths` (git pathspecs,
#               read from the project layer) names the non-Markdown files
#               (page generators, data YAML) that are verified as well, though
#               never gated. --prose-keys, --allow-strings, and
#               --allow-restructure set the same things for one run, for every
#               file, on top of the configuration.
# --packs A,B   Measure against these corpus packs for this run, in place of
#               the committed style.packs; the committed
#               style.extra_corpora still follow them.
#
# RESPEAK_CONFIG, RESPEAK_PACKS and the session provider
# (CLAUDE_CODE_SESSION_ID, XDG_STATE_HOME) are ignored here on purpose: this
# command answers what the committed configuration says, not what one session
# or one shell chose. Every gate.* key, style.packs and style.extra_corpora
# come from the plugin defaults and the committed project file (its scopes
# included), so a folder file, an ignored local file or the user file cannot
# soften the verdict either; each key dropped from another layer is named in
# the report. A file the gate cannot judge is an ERROR, never a
# pass: no python, a resolver failure, a measure setup error, or a measure
# past RESPEAK_GATE_DEADLINE seconds (default 15). A file over
# RESPEAK_GATE_MAX_BYTES (default 2097152) blocks as too large to gate.
# Exit 0 = every file allowed and verified; 1 =
# at least one block, error, or verification failure; 2 = usage or setup
# error, a git failure (the run stops at the first, with its line), or the
# per-file counts do not add up to the files named.
# bash 3.2 compatible.
set -u
unset RESPEAK_CONFIG RESPEAK_PACKS CLAUDE_CODE_SESSION_ID XDG_STATE_HOME 2>/dev/null || true
script_dir="$(cd "$(dirname "$0")" && pwd)"
plugin_root_default="$(cd "$script_dir/.." && pwd)"

ref=""; quiet=0; files=(); cli_keys=""; cli_strings=0; cli_restructure=0; cli_packs=""; packs_given=0
plain=0; json_mode=0; ascii_mode=0; gflags=()
help_mode=0; version_mode=0; describe_mode=0; bad_opt=""

while [ $# -gt 0 ]; do
  case "$1" in
    --verify) [ $# -ge 2 ] || { bad_opt="--verify needs a git ref"; break; }; ref="$2"; shift 2 ;;
    --prose-keys) [ $# -ge 2 ] || { bad_opt="--prose-keys needs a key list"; break; }; cli_keys="$2"; shift 2 ;;
    --allow-strings) cli_strings=1; shift ;;
    --packs) [ $# -ge 2 ] || { bad_opt="--packs needs a list of packs"; break; }; cli_packs="$2"; packs_given=1; shift 2 ;;
    --packs=*) cli_packs="${1#--packs=}"; packs_given=1; shift ;;
    --allow-restructure) cli_restructure=1; shift ;;
    --quiet) quiet=1; shift ;;
    --plain) plain=1; gflags+=("$1"); shift ;;
    --json) json_mode=1; gflags+=("$1"); shift ;;
    --ascii) ascii_mode=1; gflags+=("$1"); shift ;;
    --color|--no-color|--accessible|--no-input) gflags+=("$1"); shift ;;
    -h|--help) help_mode=1; shift ;;
    --version) version_mode=1; shift ;;
    --*) bad_opt="unknown option $1"; break ;;
    *) files+=("$1"); shift ;;
  esac
done

# A --packs that names no pack is a setup error, never a run against no rules.
if [ -z "$bad_opt" ] && [ "$packs_given" -eq 1 ] && [ -z "$(printf '%s' "$cli_packs" | tr -d ', \t\n')" ]; then
  bad_opt="--packs names no pack"
fi

# Zero-I/O help/version/describe when passed as sole verb.
if [ -z "$bad_opt" ] && [ "${#files[@]}" -eq 1 ]; then
  case "${files[0]}" in
    help) help_mode=1; files=() ;;
    version) version_mode=1; files=() ;;
    describe) describe_mode=1; files=() ;;
  esac
fi

check_manifest_version() {
  local v
  v="$(sed -n 's/^[[:space:]]*"version":[[:space:]]*"\([^"]*\)".*/\1/p' "${CLAUDE_PLUGIN_ROOT:-$plugin_root_default}/.claude-plugin/plugin.json" 2>/dev/null | head -n 1)"
  printf '%s' "${v:-unknown}"
}

if [ "$plain" -eq 1 ] && [ "$json_mode" -eq 1 ]; then
  RESPEAK_PY=""; RESPEAK_PY_STD=""
  . "$script_dir/respeak-python.sh"
  py="${RESPEAK_PY:-${RESPEAK_PY_STD:-}}"
  if [ -n "$py" ]; then
    "$py" -B "$script_dir/respeak_term.py" refuse "respeak-check" "refused: --json and --plain are two surfaces; give one" "respeak-check.sh --help"
  else
    echo "x respeak-check  refused: --json and --plain are two surfaces; give one" >&2
  fi
  exit 2
fi

if [ "$version_mode" -eq 1 ] && [ -z "$bad_opt" ]; then
  echo "respeak-check $(check_manifest_version)"
  exit 0
fi

if [ "$help_mode" -eq 1 ] && [ -z "$bad_opt" ]; then
  # The header runs from line 2 to the line before "# bash 3.2 compatible.",
  # found by that pattern so an edit to the header never cuts the help short.
  sed -n '2,/^# bash 3\.2 compatible/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'
  echo ""
  echo "Global flags: --plain --color --no-color --ascii --accessible --no-input --json"
  exit 0
fi

if [ "$describe_mode" -eq 1 ] && [ -z "$bad_opt" ]; then
  if [ "$json_mode" -ne 1 ]; then
    echo "x respeak-check  describe requires --json" >&2
    exit 2
  fi
  printf '{"schema": "agentik.describe/1", "ok": true, "tool": "respeak-check", "version": "%s"}\n' "$(check_manifest_version)"
  exit 0
fi

RESPEAK_PY=""; RESPEAK_PY_STD=""
. "$script_dir/respeak-python.sh"
if [ -n "$bad_opt" ]; then
  py="${RESPEAK_PY:-${RESPEAK_PY_STD:-}}"
  if [ -n "$py" ]; then
    "$py" -B "$script_dir/respeak_term.py" refuse ${gflags[@]+"${gflags[@]}"} "respeak-check" "respeak-check: $bad_opt" "respeak-check.sh --help"
  else
    echo "respeak-check: $bad_opt" >&2
  fi
  exit 2
fi

[ -n "$RESPEAK_PY" ] || { echo "respeak-check: no python3 with PyYAML found; set RESPEAK_PYTHON or install PyYAML" >&2; exit 2; }
export CLAUDE_PLUGIN_ROOT="${CLAUDE_PLUGIN_ROOT:-$plugin_root_default}"
resolver="$script_dir/respeak-config.py"
# The files git lists for these pathspecs, in `listed`. A read that failed is no empty list: git's
# own line, asked for once more as git_failure below asks, and exit 2.
git_list() {
  listed="$(git ls-files --cached --others --exclude-standard -- "$@" 2>/dev/null)" && return 0
  local status=$?
  git ls-files --cached --others --exclude-standard -- "$@" 2>&1 >/dev/null | tail -n 5 >&2
  echo "respeak-check: git ls-files exited $status; the files to check are not known" >&2
  exit 2
}
named="${#files[@]}"
if [ "${#files[@]}" -eq 0 ]; then
  git rev-parse --show-toplevel >/dev/null 2>&1 || { echo "respeak-check: not in a git repository; name the files to check" >&2; exit 2; }
  git_list '*.md' '*.markdown' '*.mdx'
  while IFS= read -r f; do [ -n "$f" ] && files+=("$f"); done < <(printf '%s\n' "$listed" | sort -u)
fi
if [ "${#files[@]}" -eq 0 ]; then
  if [ "$json_mode" -eq 1 ]; then
    printf '{"schema": "agentik.respeak.check/1", "ok": true, "passed": 0, "skipped": 0, "blocked": 0, "errors": 0, "missing": 0, "suggestions": 0, "suggest_files": 0, "verified": 0, "changed": 0, "files": []}\n'
  else
    echo "respeak-check: nothing to check"
  fi
  exit 0
fi
if [ -n "$ref" ]; then git rev-parse --verify --quiet "$ref^{commit}" >/dev/null || { echo "respeak-check: unknown git ref $ref" >&2; exit 2; }; fi
launch_dir="$(pwd -P)"

# The verifier's leniencies for one file, one flag per line, from the
# file's resolved `editorial_pass`. A resolver failure yields no flags: the
# strict verdict, never a skipped check.
verify_flags() {
  "$RESPEAK_PY" "$resolver" resolve --for "$1" --launch-dir "$launch_dir" --format json 2>/dev/null \
    | "$RESPEAK_PY" -c '
import json, sys
try:
    d = json.load(sys.stdin)
except Exception:
    sys.exit(0)
ep = d.get("editorial_pass") or {}
v = ep.get("verify") or {}
keys = v.get("prose_keys") or []
if isinstance(keys, list) and keys:
    print("--prose-keys=" + ",".join(str(k) for k in keys))
if v.get("allow_strings") is True:
    print("--allow-strings")
if ep.get("restructure") == "apply":
    print("--allow-restructure")
' 2>/dev/null
}

# The non-Markdown files the project asks to have verified
# (editorial_pass.verify.paths): only with --verify, and only when the
# file list was not given by hand.
vonly=(); globs=()
if [ -n "$ref" ] && [ "$named" -eq 0 ]; then
  while IFS= read -r g; do [ -n "$g" ] && globs+=("$g"); done < <("$RESPEAK_PY" "$resolver" resolve --for "$launch_dir" --launch-dir "$launch_dir" --format json 2>/dev/null | "$RESPEAK_PY" -c '
import json, sys
try:
    d = json.load(sys.stdin)
except Exception:
    sys.exit(0)
for g in ((d.get("editorial_pass") or {}).get("verify") or {}).get("paths") or []:
    print(g)
' 2>/dev/null)
  if [ "${#globs[@]}" -gt 0 ]; then
    git_list "${globs[@]}"
    while IFS= read -r f; do
      case "$f" in ""|*.md|*.markdown|*.mdx) continue ;; esac
      vonly+=("$f")
    done < <(printf '%s\n' "$listed" | sort -u)
  fi
fi

say() { [ "$quiet" -eq 1 ] || [ "$json_mode" -eq 1 ] || echo "$*"; }
# gate_one keeps the resolver's stderr to itself, so its exit 3 asks the
# resolver once more for its reason; a `git failed` line is a failure of the
# whole run, never one file's error (review ADV11-2).
git_failure() {
  "$RESPEAK_PY" "$resolver" gate --for "$1" --committed 2>&1 >/dev/null | grep -m1 'respeak-config: git failed'
}
. "$script_dir/respeak-scratch.sh" || exit 2
scratch="$(respeak_scratch check)" || { echo "respeak-check: mktemp failed" >&2; exit 2; }
tmp="$scratch/report"
trap 'rm -f "$tmp" "$tmp.before" "$tmp.cfg" "$tmp.records" "$tmp.sg"; rmdir "${scratch:?}"' EXIT
passed=0; skipped=0; blocked=0; errors=0; missing=0; verified=0; vfailed=0
: > "$tmp.records"

# The committed verdict for one file, its report on stdout. Exit 0 = passed
# or not Markdown; 2 = blocked; 3 = no verdict; 4 = skipped, not applicable.
gate_one() {
  case "$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')" in
    *.md|*.markdown|*.mdx) ;;
    *) return 0 ;;
  esac
  local decision verdict fail_on report status size max_bytes deadline sg_args
  decision="$("$RESPEAK_PY" "$resolver" gate --for "$1" --committed --write-config "$tmp.cfg" 2>/dev/null)" \
    || { echo "respeak gate: resolver failed; no verdict for $1 (committed)"; return 3; }
  verdict="$(printf '%s' "$decision" | "$RESPEAK_PY" -c '
import json, os, sys
d = json.load(sys.stdin)
# The project'"'"'s own suggestions.yaml, found as the narrator finds it
# (.claude/respeak/ in the project, else the plugin'"'"'s), written to argv[2].
sg, rel = "", d.get("rel_path")
if d.get("applies") and isinstance(rel, str):
    target = os.path.realpath(sys.argv[1])
    if target.endswith(os.sep + rel):
        p = os.path.join(target[:-len(rel) - 1], ".claude", "respeak", "suggestions.yaml")
        sg = p if os.path.isfile(p) else ""
with open(sys.argv[2], "w", encoding="utf-8") as fh:
    fh.write(sg)
fail_on = d.get("fail_on") if d.get("fail_on") in ("none", "warn", "error") else "error"
print(("1" if d.get("applies") else "0") + " " + fail_on)
for x in d.get("dropped") or []:
    layer, _, key = str(x).rpartition(": ")
    print("respeak gate: ignored %s %s (committed)" % (layer, key))
' "$1" "$tmp.sg" 2>/dev/null)" || { echo "respeak gate: resolver output unparseable; no verdict for $1 (committed)"; return 3; }
  printf '%s\n' "$verdict" | sed '1d'
  verdict="$(printf '%s\n' "$verdict" | sed -n '1p')"
  [ "${verdict%% *}" = "1" ] || return 4
  fail_on="${verdict#* }"
  max_bytes="${RESPEAK_GATE_MAX_BYTES:-2097152}"
  case "$max_bytes" in ''|*[!0-9]*) max_bytes=2097152 ;; esac
  size="$(wc -c < "$1" 2>/dev/null | tr -d ' ')"
  if [ -n "$size" ] && [ "$size" -gt "$max_bytes" ]; then
    echo "respeak gate: $1 is too large to gate ($size bytes, over RESPEAK_GATE_MAX_BYTES=$max_bytes); split it or exclude it in gate.exclude"
    return 2
  fi
  deadline="${RESPEAK_GATE_DEADLINE:-15}"
  case "$deadline" in ''|*[!0-9]*|0) deadline=15 ;; esac
  # The measure reads the packs the committed configuration names, or this
  # run's --packs; a project's own suggestions.yaml replaces their joined
  # one (wish-list n20).
  sg_args=()
  [ "$ascii_mode" -eq 1 ] && sg_args+=(--ascii)
  [ -s "$tmp.sg" ] && sg_args+=(--suggestions "$(cat "$tmp.sg")")
  [ "$packs_given" -eq 1 ] && sg_args+=(--packs "$cli_packs")
  report="$(bash "$script_dir/respeak-deadline.sh" "$deadline" "$RESPEAK_PY" "$script_dir/respeak-measure.py" "$1" \
    --fail-on "$fail_on" --config "$tmp.cfg" ${sg_args[@]+"${sg_args[@]}"} \
    --plain 2>&1 </dev/null)"
  status=$?
  # A passing file's suggest block (design/41): candidates to read, never a
  # verdict; the caller prints it under the file's pass line.
  if [ "$status" -eq 0 ]; then printf '%s\n' "$report" | suggest_block; return 0; fi
  if [ "$status" -eq 1 ]; then
    echo "respeak gate: $1 failed the style gate (fail-on: $fail_on)"
    echo "$report"
    return 2
  fi
  [ "$status" -eq 124 ] && { echo "respeak gate: measure passed its $deadline s deadline (RESPEAK_GATE_DEADLINE); no verdict for $1 (committed)"; return 3; }
  echo "$report"
  echo "respeak gate: measure exited $status (setup error, not a verdict); no verdict for $1 (committed)"
  return 3
}

# Verify one file against REF when it exists there and differs. The path is
# read at REF from the folder the run is in (`REF:./path`), as `git ls-files`
# and a named FILE give it, so a project nested in a larger repo compares its
# own files, never the repo top's file at the same relative path.
verify_one() {
  git cat-file -e "$ref:./$1" 2>/dev/null && ! git diff --quiet "$ref" -- "$1" 2>/dev/null || return 0
  git show "$ref:./$1" > "$tmp.before" || exit 2
  vargs=()
  while IFS= read -r a; do [ -n "$a" ] && vargs+=("$a"); done < <(verify_flags "$1")
  [ -n "$cli_keys" ] && vargs+=("--prose-keys=$cli_keys")
  [ "$cli_strings" -eq 1 ] && vargs+=(--allow-strings)
  [ "$cli_restructure" -eq 1 ] && vargs+=(--allow-restructure)
  note=""; [ "${#vargs[@]}" -gt 0 ] && note="; ${vargs[*]}"
  if "$RESPEAK_PY" "$script_dir/respeak-verify-edit.py" ${vargs[@]+"${vargs[@]}"} "$tmp.before" "$1" >"$tmp" 2>&1; then
    verified=$((verified + 1)); say "verified $1 (prose-only edit since $ref$note)"
  elif [ "$?" -ne 1 ]; then
    echo "respeak-check: cannot verify $1 against $ref" >&2
    sed 's/^/         /' "$tmp" >&2
    exit 2
  else
    vfailed=$((vfailed + 1))
    if [ "$json_mode" -ne 1 ]; then
      echo "CHANGED  $1 (meaning-carrying content differs from $ref)"; sed 's/^/         /' "$tmp"
    fi
  fi
}

suggestions=0; suggest_files=0

# measure's suggest block (design/41, defined below gate_one so its
# lines keep their numbers in a shell error): its `suggest: N candidates` line and
# the indented candidates under it. suggest_block keeps it, no_suggest_block
# drops it; suggest_count adds a report's candidates to the summary's count.
suggest_block() { awk '/^suggest: [0-9]/ {f = 1; print; next} f && /^  / {print; next} {f = 0}'; }
no_suggest_block() { awk '/^ *suggest: [0-9]/ {f = 1; next} f && /^  / {next} {f = 0; print}'; }
suggest_count() {
  local n
  n="$(sed -n 's/^ *suggest: \([0-9][0-9]*\) candidate.*/\1/p' "$1" | head -1)"
  [ -n "$n" ] || return 0
  suggestions=$((suggestions + n)); suggest_files=$((suggest_files + 1))
}

for f in "${files[@]}"; do
  [ -f "$f" ] || { missing=$((missing + 1)); say "missing  $f"; printf 'missing\t%s\n' "$f" >> "$tmp.records"; continue; }
  gate_one "$f" >"$tmp" 2>&1; rc=$?
  if [ "$rc" -eq 3 ] && gitfail="$(git_failure "$f")"; then
    echo "$gitfail" >&2
    echo "respeak-check: stopped at $f; a git failure spoils every file, not one" >&2
    exit 2
  elif [ "$rc" -eq 2 ]; then
    blocked=$((blocked + 1)); suggest_count "$tmp"
    printf 'blocked\t%s\n' "$f" >> "$tmp.records"
    if [ "$json_mode" -ne 1 ]; then
      echo "BLOCKED  $f"
      if [ "$quiet" -eq 1 ]; then no_suggest_block < "$tmp" | sed 's/^/         /'; else sed 's/^/         /' "$tmp"; fi
    fi
  elif [ "$rc" -eq 4 ]; then
    skipped=$((skipped + 1)); say "skipped  $f"; printf 'skipped\t%s\n' "$f" >> "$tmp.records"
  elif [ "$rc" -ne 0 ]; then
    errors=$((errors + 1))
    printf 'error\t%s\n' "$f" >> "$tmp.records"
    if [ "$json_mode" -ne 1 ]; then
      echo "ERROR    $f"; sed 's/^/         /' "$tmp"
    fi
  else
    passed=$((passed + 1)); say "pass     $f"; suggest_count "$tmp"
    printf 'pass\t%s\n' "$f" >> "$tmp.records"
    # A pass prints its suggest list alone, never gate_one's other lines (the
    # resolver's dropped keys), so its output is the one it had before (review 3 F2).
    if [ "$json_mode" -ne 1 ] && [ "$quiet" -ne 1 ]; then
      suggest_block < "$tmp" | sed 's/^/         /'
    fi
  fi
  [ -n "$ref" ] && verify_one "$f"
done
for f in ${vonly[@]+"${vonly[@]}"}; do
  [ -f "$f" ] && verify_one "$f"
done
# Invariant: every file named lands in exactly one count. A file that
# slipped through every branch would otherwise read as a quiet green.
counted=$((passed + skipped + blocked + errors + missing))
if [ "$counted" -ne "${#files[@]}" ]; then
  echo "respeak-check: counted $counted of ${#files[@]} files; refusing to report" >&2
  exit 2
fi
if [ "$json_mode" -eq 1 ]; then
  "$RESPEAK_PY" -B - "$tmp.records" "$passed" "$skipped" "$blocked" "$errors" "$missing" "$suggestions" "$suggest_files" "$verified" "$vfailed" "$ref" <<'PY'
import json, sys
records_file, passed, skipped, blocked, errors, missing, suggestions, suggest_files, verified, vfailed, ref = sys.argv[1:12]
rows = []
with open(records_file, encoding="utf-8") as fh:
    for ln in fh:
        ln = ln.rstrip("\n")
        if not ln:
            continue
        st, _, path = ln.partition("\t")
        rows.append({"path": path, "status": st})
obj = {
    "schema": "agentik.respeak.check/1",
    "ok": int(blocked) == 0 and int(errors) == 0 and int(vfailed) == 0,
    "passed": int(passed),
    "skipped": int(skipped),
    "blocked": int(blocked),
    "errors": int(errors),
    "missing": int(missing),
    "suggestions": int(suggestions),
    "suggest_files": int(suggest_files),
    "verified": int(verified),
    "changed": int(vfailed),
    "ref": ref or None,
    "files": rows,
}
sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
PY
else
  sgline=""
  if [ "$suggestions" -gt 0 ]; then
    sgline="; $suggestions suggestion$([ "$suggestions" -eq 1 ] || echo s) in $suggest_files file$([ "$suggest_files" -eq 1 ] || echo s)"
  fi
  echo "respeak-check: $passed passed, $skipped skipped, $blocked blocked, $errors errors$sgline${ref:+; $verified verified, $vfailed changed against $ref}"
fi
[ "$blocked" -eq 0 ] && [ "$errors" -eq 0 ] && [ "$vfailed" -eq 0 ]
