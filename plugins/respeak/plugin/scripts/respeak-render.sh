#!/bin/bash
# Headless respeak renderer for the API lane — no interactive Claude Code
# session available (CI, or a make target).
#
# Usage:
#   respeak-render.sh --mode {eli5|bluf|technical} --source <file> --out <file>
#                      [--contract <file>] [--max-rounds 2]
#
# Runner: Claude Code's print mode (`claude -p`) by default, which every
# installer already has. RESPEAK_RENDER_CMD names another runner that
# accepts the same flags (-p, --model, --tools, --allowedTools, --max-turns,
# --output-format json, --system-prompt-file, --add-dir; prompt on stdin,
# JSON with a `result` string on stdout). RESPEAK_RENDER_MODEL picks the
# model (default claude-sonnet-5). --max-rounds bounds the spend.
#
# What it does:
#   1. Builds a system prompt from agents/respeak.md: strips the YAML
#      frontmatter and substitutes ${CLAUDE_PLUGIN_ROOT} (unset outside a
#      Claude Code plugin session) so the agent's own "resolve config/corpus
#      here" instructions resolve to real paths.
#   1b. Resolves the layered configuration for --out (docs/config-layers.md):
#      user file, project file + scopes, and any .respeak.yaml in the folders
#      above the output file, with --mode applied on top. The resolved YAML
#      goes into the prompt as the agent's configuration (so a folder's tone
#      applies headlessly too) and into every measure call as --config.
#   2. Runs the runner non-interactively, piping a prompt (mode + resolved
#      config + optional contract notes + the source material) on stdin.
#   3. Extracts the `.result` string from the runner's --output-format json
#      output; when the marker is not its first non-blank line and the source
#      is led by `---` or `#`, strips any preamble above the first such line — belt-and-suspenders
#      against a chatty preamble the agent's own output contract forbids but
#      a model might still emit — then a marker line on top (a marker-led
#      line anywhere else is narrative and stays) and the
#      agent's closing `gate:` and `config:` lines below the narrative, and
#      in technical mode its edit report (from an `Edit report` or
#      `Editorial report` line, with a thematic break above it that is not a
#      front matter's, to the end, with no heading after it) to stderr, unless
#      the source has such a line; in technical mode a fenced block that differs
#      from the source's only in whitespace is put back byte for byte; and
#      writes it to --out. The output ends
#      in exactly one newline when the source ends in one, and in none when
#      the source does not (ruling 10).
#      Everything above that first line is dropped, which is why a README
#      source keeps its icon line (the HTML img) under the title, never
#      above it: above the title, the strip would remove it.
#   4. Gates --out with respeak-measure.py --fail-on error. On FAIL, re-runs
#      with the measure report appended to the prompt as a rewrite request,
#      then gates again; repeats up to --max-rounds (default 2, i.e. one
#      retry). Exits nonzero if still failing after the last round.
#
# Bounds (fail early; review ADV6-5, the relay's defect brief D2). Each
# refusal is one stderr line naming its cause and exit 2, before any runner
# starts:
#   RESPEAK_RENDER_DEPTH set    a render inside a render; the renderer
#                               exports it to the runner, so a runner that
#                               reaches `make readme` refuses there.
#   1-minute load over RESPEAK_LOAD_MAX (default 4 x the core count; from
#                               `sysctl -n vm.loadavg`, else /proc/loadavg)
#   --max-rounds not 1 to 5
#   --out the source itself, by any path (a symlink, a relative path)
#   the corpus packs do not load: an unknown pack, a selection of no pack,
#                               or one entry in two packs (the measure's exit 2)
# The runner gets `--tools Read Grep Glob` (a restriction, where
# --allowedTools only pre-approves) and `--max-turns RESPEAK_RENDER_MAX_TURNS`
# (default 8), and runs under respeak-deadline.sh for RESPEAK_RENDER_WALL
# seconds (default 600) in its own process group, killed as a group.
#
# A runner result with `is_error` true, or a `subtype` other than
# `success`, is a failure and nothing reaches --out (the narrative goes to a
# temp name and moves over --out only on success). The failure is an account
# failure when the result, the runner's stderr, or its raw stdout (JSON or
# not) matches ACCOUNT_FAILURE_RE below (any case): exit 4 with one stderr
# line, `respeak-render: account failure: <the first matching line>`, so a
# sitting stops the run instead of retrying.
#
# Exit codes: 0 = wrote a passing narrative. 1 = still failing the gate
# after --max-rounds. 2 = usage/setup error (missing runner, bad args,
# missing files, runner/parse failure, a refusal above, the wall clock).
# 4 = account failure (usage or rate limit, login, API key, credit, OAuth token).
#
# bash 3.2 compatible (macOS default): indexed arrays only, no associative
# arrays, no mapfile.
set -u

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PLUGIN_ROOT="${CLAUDE_PLUGIN_ROOT:-$(cd "$SCRIPT_DIR/.." && pwd)}"
. "$SCRIPT_DIR/respeak-python.sh"

MODE=""
SOURCE=""
OUT=""
CONTRACT=""
MAX_ROUNDS=2
RUNNER="${RESPEAK_RUNNER:-}"
if [ -z "$RUNNER" ]; then
  case "$(basename "${RESPEAK_RENDER_CMD:-claude}")" in
    agy) RUNNER="agy" ;;
    *) RUNNER="claude" ;;
  esac
fi
if [ "$RUNNER" = "agy" ]; then
  RENDER_CMD="${RESPEAK_RENDER_CMD:-agy}"
  RENDER_MODEL="${RESPEAK_RENDER_MODEL:-gemini-4-neon-medium}"
else
  RENDER_CMD="${RESPEAK_RENDER_CMD:-claude}"
  RENDER_MODEL="${RESPEAK_RENDER_MODEL:-claude-sonnet-5}"
fi
# The account failures (ADV10-3, ADV11-5): one extended regex, matched
# without case. The relay's account stop owns the canonical pattern; this copy
# holds until a re-sync brings it, and tests/test_render.sh pins each
# measured phrasing so the two cannot drift silently.
ACCOUNT_FAILURE_RE='usage limit|limit reached|rate_limit|quota exceeded|resource_exhausted|/login|not logged in|invalid api key|credit balance|oauth token (has )?expired'

while [ $# -gt 0 ]; do
  case "$1" in
    --mode) MODE="$2"; shift 2 ;;
    --source) SOURCE="$2"; shift 2 ;;
    --out) OUT="$2"; shift 2 ;;
    --contract) CONTRACT="$2"; shift 2 ;;
    --max-rounds) MAX_ROUNDS="$2"; shift 2 ;;
    *) echo "respeak-render: unknown argument $1" >&2; exit 2 ;;
  esac
done

if [ -z "$MODE" ] || [ -z "$SOURCE" ] || [ -z "$OUT" ]; then
  echo "usage: respeak-render.sh --mode {eli5|bluf|technical} --source <file> --out <file> [--contract <file>] [--max-rounds N]" >&2
  exit 2
fi

# --- 0. the breakers: every one refuses before a runner can start ---
refuse() { echo "respeak-render: refusing: $*" >&2; exit 2; }
if [ -n "${RESPEAK_RENDER_DEPTH:-}" ]; then
  refuse "RESPEAK_RENDER_DEPTH=$RESPEAK_RENDER_DEPTH is set (a render inside a render)"
fi
case "$RUNNER" in claude|agy) ;; *) refuse "RESPEAK_RUNNER must be 'claude' or 'agy', not '$RUNNER'" ;; esac
case "$MAX_ROUNDS" in 1|2|3|4|5) ;; *) refuse "--max-rounds must be an integer from 1 to 5, not '$MAX_ROUNDS'" ;; esac
MAX_TURNS="${RESPEAK_RENDER_MAX_TURNS:-8}"
case "$MAX_TURNS" in ''|*[!0-9]*|0) refuse "RESPEAK_RENDER_MAX_TURNS must be a positive integer, not '$MAX_TURNS'" ;; esac
WALL="${RESPEAK_RENDER_WALL:-600}"
case "$WALL" in ''|*[!0-9]*|0) refuse "RESPEAK_RENDER_WALL must be a positive integer of seconds, not '$WALL'" ;; esac
load="$(sysctl -n vm.loadavg 2>/dev/null | tr -d '{}' | awk '{print $1}')"
[ -n "$load" ] || load="$(awk '{print $1}' /proc/loadavg 2>/dev/null)"
if [ -n "${RESPEAK_LOAD_MAX:-}" ]; then
  load_max="$RESPEAK_LOAD_MAX"
else
  cores="$(sysctl -n hw.ncpu 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null)"
  case "$cores" in ''|*[!0-9]*) load_max="" ;; *) load_max=$((cores * 4)) ;; esac
fi
if [ -n "$load" ] && [ -n "$load_max" ] && awk -v l="$load" -v m="$load_max" 'BEGIN { exit !(l + 0 > m + 0) }'; then
  refuse "the 1-minute load $load is over RESPEAK_LOAD_MAX=$load_max"
fi

[ -n "$RESPEAK_PY" ] || {
  echo "respeak-render: no python3 with PyYAML found — the resolver and the style gate need it (set RESPEAK_PYTHON=/path/to/python3 or install PyYAML)." >&2
  exit 2
}

command -v "$RENDER_CMD" >/dev/null 2>&1 || {
  echo "respeak-render: runner '$RENDER_CMD' not found on PATH (Claude Code's 'claude' is the default; set RESPEAK_RENDER_CMD to use another runner with the same flags)." >&2
  exit 2
}

[ -f "$SOURCE" ] || { echo "respeak-render: source not found: $SOURCE" >&2; exit 2; }
"$RESPEAK_PY" -c 'import os, sys; sys.exit(not os.path.exists(sys.argv[2]) or not os.path.samefile(*sys.argv[1:]))' \
  "$SOURCE" "$OUT" && refuse "--out is the source, $OUT; name another file"

AGENT_MD="$PLUGIN_ROOT/agents/respeak.md"
[ -f "$AGENT_MD" ] || { echo "respeak-render: agent spec not found: $AGENT_MD" >&2; exit 2; }

MEASURE="$PLUGIN_ROOT/scripts/respeak-measure.py"
[ -f "$MEASURE" ] || { echo "respeak-render: measure script not found: $MEASURE" >&2; exit 2; }

TMPDIR_R="$(mktemp -d 2>/dev/null)" || { echo "respeak-render: mktemp failed" >&2; exit 2; }
runner_pid=""
trap 'rm -rf "$TMPDIR_R"' EXIT
# A TERM or INT to the renderer reaches the runner's whole process group
# through respeak-deadline.sh, so a killed render leaves no orphan runner.
trap '[ -n "$runner_pid" ] && kill -TERM "$runner_pid" 2>/dev/null; wait 2>/dev/null; exit 143' TERM INT HUP

# --- 1. system prompt: agents/respeak.md, frontmatter stripped, ${CLAUDE_PLUGIN_ROOT}
#        substituted so the agent's path instructions resolve outside a session ---
SYSTEM_PROMPT="$TMPDIR_R/system-prompt.md"
"$RESPEAK_PY" - "$AGENT_MD" "$PLUGIN_ROOT" > "$SYSTEM_PROMPT" <<'PY'
import re, sys
path, plugin_root = sys.argv[1], sys.argv[2]
text = open(path).read()
text = re.sub(r"^---\n.*?\n---\n", "", text, flags=re.S)
text = text.replace("${CLAUDE_PLUGIN_ROOT}", plugin_root)
sys.stdout.write(text)
PY

# --- 1b. resolved configuration for the output path (layered; --mode on top) ---
RESOLVED="$TMPDIR_R/resolved-config.yaml"
# $RESPEAK_PACKS (agentik-respeak render --packs) replaces style.packs for the agent and the measure.
packs_set=()
[ -n "${RESPEAK_PACKS:-}" ] && packs_set=(--set "style.packs=[${RESPEAK_PACKS}]")
if ! CLAUDE_PLUGIN_ROOT="$PLUGIN_ROOT" "$RESPEAK_PY" "$SCRIPT_DIR/respeak-config.py" resolve \
      --for "$OUT" --mode "$MODE" ${packs_set[@]+"${packs_set[@]}"} --format yaml > "$RESOLVED" 2> "$TMPDIR_R/resolve.err"; then
  echo "respeak-render: could not resolve the layered config for $OUT; rendering with the agent's own file reads" >&2
  cat "$TMPDIR_R/resolve.err" >&2
  RESOLVED=""
fi

# --- 1c. the corpus packs load once before any runner starts: an unknown pack, a
#         selection of no pack or one entry in two packs is a setup error (exit 2),
#         never a style failure found after a narrator round ---
PREFLIGHT="$TMPDIR_R/preflight.md"
: > "$PREFLIGHT"
if [ -n "$RESOLVED" ] && [ -s "$RESOLVED" ]; then
  preflight_report="$("$RESPEAK_PY" "$MEASURE" "$PREFLIGHT" --config "$RESOLVED" 2>&1 </dev/null)"
else
  preflight_report="$("$RESPEAK_PY" "$MEASURE" "$PREFLIGHT" 2>&1 </dev/null)"
fi
if [ $? -ne 0 ]; then
  # One stderr line: the measure's own cause, else its last line.
  cause="$(printf '%s\n' "$preflight_report" | sed -n 's/^[[:space:]]*respeak-measure: //p' | tail -n 1)"
  [ -n "$cause" ] || cause="$(printf '%s\n' "$preflight_report" | sed '/^[[:space:]]*$/d' | tail -n 1)"
  refuse "the corpus packs do not load: ${cause:-the measure failed}; fix --packs, style.packs or style.extra_corpora"
fi

# --- 2. prompt: mode + resolved config + optional contract notes + source material ---
prompt_body() {
  # writes the base prompt (mode + config + contract + source) to stdout
  if [ "$RUNNER" = "agy" ]; then
    echo "<system_instructions>"
    cat "$SYSTEM_PROMPT"
    echo "</system_instructions>"
    echo
  fi
  echo "Render the following source material as a respeak '$MODE' narrative."
  echo "Write only the rendered narrative, per your output contract — no preamble."
  echo
  if [ -n "$RESOLVED" ] && [ -s "$RESOLVED" ]; then
    echo "Resolved respeak configuration for this render (every layer already merged; use these values instead of reading config files):"
    echo '```yaml'
    cat "$RESOLVED"
    echo '```'
    echo
  fi
  if [ -n "$CONTRACT" ] && [ -f "$CONTRACT" ]; then
    echo "Additional contract notes for this render:"
    cat "$CONTRACT"
    echo
  fi
  echo "--- source material ($SOURCE) ---"
  cat "$SOURCE"
}

PROMPT_FILE="$TMPDIR_R/prompt-1.md"
prompt_body > "$PROMPT_FILE"

# --- add-dir: plugin root (config/corpus) + the source and output dirs ---
src_dir="$(cd "$(dirname "$SOURCE")" && pwd)"
out_dir="$(cd "$(dirname "$OUT")" 2>/dev/null && pwd || pwd)"
ADD_DIRS=("$PLUGIN_ROOT")
[ "$src_dir" != "$PLUGIN_ROOT" ] && ADD_DIRS+=("$src_dir")
[ "$out_dir" != "$PLUGIN_ROOT" ] && [ "$out_dir" != "$src_dir" ] && ADD_DIRS+=("$out_dir")

run_agent() {
  # $1 = prompt file, $2 = destination for raw --output-format json.
  # In the background and waited on, so the TERM trap above can run.
  if [ "$RUNNER" = "agy" ]; then
    local agy_dirs=()
    local d
    for d in "${ADD_DIRS[@]}"; do
      agy_dirs+=(--add-dir "$d")
    done
    local agy_prompt
    agy_prompt="$(cat "$1")"
    RESPEAK_RENDER_DEPTH=1 bash "$SCRIPT_DIR/respeak-deadline.sh" "$WALL" "$RENDER_CMD" \
      --model "$RENDER_MODEL" \
      --mode plan \
      --disable-slash-commands \
      --output-format json \
      --print-timeout "${WALL}s" \
      "${agy_dirs[@]}" \
      -p "$agy_prompt" </dev/null > "$2" &
  else
    RESPEAK_RENDER_DEPTH=1 bash "$SCRIPT_DIR/respeak-deadline.sh" "$WALL" "$RENDER_CMD" -p \
      --model "$RENDER_MODEL" \
      --tools Read Grep Glob \
      --allowedTools Read Grep Glob \
      --max-turns "$MAX_TURNS" \
      --output-format json \
      --system-prompt-file "$SYSTEM_PROMPT" \
      --add-dir "${ADD_DIRS[@]}" \
      < "$1" > "$2" &
  fi
  runner_pid=$!
  wait "$runner_pid"
  local rc=$?
  runner_pid=""
  return "$rc"
}

extract_and_write() {
  # $1 = raw --output-format json file, $2 = destination narrative file,
  # $3 = the runner's stderr log, $4 = the runner's exit status.
  # Exits 0 (written), 2 (runner or parse failure), 4 (account failure).
  "$RESPEAK_PY" - "$1" "$2" "$3" "$4" "$ACCOUNT_FAILURE_RE" "$SOURCE" "$MODE" <<'PY'
import json, os, re, sys, tempfile
src, dest, err_log, status, account_re, source, mode = sys.argv[1:8]
account = re.compile(account_re, re.I)
raw = open(src).read()
try:
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
except ValueError as e:
    data, parse_error = None, e
result = data.get("result") if data else None
if result is None and data is not None and "response" in data:
    result = data.get("response", "")
if not isinstance(result, str):
    result = ""
agy_status = data.get("status") if data is not None else None
agy_failed = agy_status is not None and str(agy_status).upper() != "SUCCESS"
failed = status != "0" or (data is not None and (
    data.get("is_error") is True or agy_failed or (
        "response" not in data and data.get("subtype", "success") != "success")))
if failed:
    try:
        err_lines = open(err_log, errors="replace").read().splitlines()
    except OSError:
        err_lines = []
    # The result, the runner's stderr, then the raw stdout whether or not
    # it parsed as JSON: a plain-text limit line is still the account's.
    line = next((l for l in result.splitlines() + err_lines + raw.splitlines()
                 if account.search(l)), None)
    if line is not None:
        sys.stderr.write("respeak-render: account failure: %s\n" % line.strip())
        sys.exit(4)
    if status == "0":
        first = next((l for l in result.splitlines() if l.strip()), "(no result)")
        sys.stderr.write("respeak-render: the runner reported an error (is_error %s, subtype %s): %s\n"
                         % (data.get("is_error"), data.get("subtype"), first.strip()))
    sys.exit(2)
if data is None:
    sys.stderr.write(f"respeak-render: could not parse the runner output as JSON: {parse_error}\n")
    sys.exit(2)
if not result.strip():
    sys.stderr.write("respeak-render: no non-empty string .result in the runner output\n")
    sys.exit(2)
marker = re.match(r"\s*\U0001F4E3[^\n]*\n+", result)
m = None if marker else re.search(r"^(?:---|#)", result, re.M)
if m and re.match(r"\s*(?:---|#)", open(source, errors="replace").read()):
    result = result[m.start():]
# The agent opens with an activation marker for interactive readers; a
# rendered file does not want it, nor the closing lines it writes for its caller.
result = result[marker.end():] if marker else result
source_text = open(source, errors="replace").read()
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")

def fences(t):
    """The (start, end) span of each fenced block, opening line to closing line."""
    out, pos, opened = [], 0, None
    for line in t.splitlines(True):
        m = FENCE.match(line)
        if opened is None and m:
            opened = (pos, m.group(1))
        elif opened is not None and re.match(r" {0,3}%s%s*[ \t]*$" % (re.escape(opened[1]), re.escape(opened[1][0])), line.rstrip("\n")):
            out.append((opened[0], pos + len(line.rstrip("\n"))))
            opened = None
        pos += len(line)
    if opened is not None:
        out.append((opened[0], len(t)))
    return out

def in_fence(t, i):
    return any(a <= i < b for a, b in fences(t))

# Technical mode: the agent's edit report at the reply's end, below a thematic
# break with no heading after it, is for its caller: it goes to stderr, never
# into the file (wish-list n22). A report line with no break above it is
# narrative and stays, as does any report in another mode, or in a file whose
# source has such a line of its own. A reply that is only a report fails.
report_line = re.compile(r"^[*_ \t]*(?:edit|editorial) report\b", re.M | re.I)
report = re.compile(r"^[ \t]*(?:-{3,}|\*{3,}|_{3,})[ \t]*\n\s*" + report_line.pattern, re.M | re.I)
# A heading is a `#` line, or a setext title: a paragraph's last line
# underlined with `=` or `-` (review 2 F1). A line of a list item or a quote
# is no paragraph's, so a `---` below it is a thematic break (wish-list n24).
atx = re.compile(r" {0,3}#{1,6}(?:[ \t]|$)")
underline = re.compile(r" {0,3}(?:=+|-+)[ \t]*$")
# A line no paragraph runs through: a break, a fence, or an ATX heading ends
# the paragraph above it; a list item or a quote holds the lines below it.
ends_above = re.compile(r" {0,3}(?:(?:-[ \t]*){3,}$|(?:\*[ \t]*){3,}$|(?:_[ \t]*){3,}$|`{3,}|~{3,}|#{1,6}(?:[ \t]|$))")
item = re.compile(r" {0,3}(?:[-*+](?:[ \t]|$)|>)")
numbered = re.compile(r" {0,3}(\d{1,9})[.)](?:[ \t]|$)")
# A line indented less than four columns; one indented four spaces or a tab
# is a code line or a list item's continuation (review 1 F1).
unindented = re.compile(r" {0,3}\S")

def headings(t, start):
    """The offset of each heading line at or after `start`."""
    lines, pos = [], 0
    for line in t.split("\n"):
        lines.append((pos, line))
        pos += len(line) + 1
    for i, (at, line) in enumerate(lines):
        if at < start:
            continue
        if atx.match(line):
            yield at
        elif i + 1 < len(lines) and underline.match(lines[i + 1][1]) and setext(lines, i):
            yield at

def setext(lines, i):
    """True when line `i`, above an underline, ends a paragraph: walking up
    to a blank line, a break, a fence or a heading meets no list item or
    quote (a numbered item interrupts a paragraph only from 1). Line `i`
    itself is indented less than four columns, as before n24; an indented
    line that starts a run is a code line, and the paragraph begins below it."""
    if not unindented.match(lines[i][1]):
        return False
    for j in range(i, -1, -1):
        line = lines[j][1]
        top = j == 0 or not lines[j - 1][1].strip()
        if not line.strip() or ends_above.match(line):
            return j < i
        n = numbered.match(line)
        if item.match(line) or (n and (top or n.group(1) == "1")):
            return False
        if top:
            return True
    return True
if mode == "technical" and not report_line.search(source_text):
    # CRLF line ends are read as LF (review 2 F3); the cut, a line start, is
    # mapped back to the reply by its line count.
    lf = result.replace("\r\n", "\n")
    # A front matter (the reply's first line is `---`) is never the break,
    # its closing `---` included (review 2 F2): the search starts below it.
    front = re.match(r"---[ \t]*\n(?:[^\n]*\n)*?(?:---|\.\.\.)[ \t]*(?:\n|\Z)", lf)
    for m in report.finditer(lf, front.end() if front else 0):
        if in_fence(lf, m.start()) or any(
                not in_fence(lf, h) for h in headings(lf, m.end())):
            continue
        sys.stderr.write("respeak-render: the runner's report, kept out of the file:\n%s\n"
                         % lf[m.start():].strip("\n"))
        cut = sum(len(l) + 1 for l in result.split("\n")[:lf.count("\n", 0, m.start())])
        result = re.sub(r"(\r?\n)(?:\r?\n)*\Z", r"\1", result[:cut])
        if not result.strip():
            sys.stderr.write("respeak-render: the runner's reply holds only its report, no narrative\n")
            sys.exit(2)
        break
closing = re.compile(r"\n+(?:gate: \d+ banned terms? removed from source"
                     r"|config: approximated from files \(no resolved block\))\s*\Z")
while closing.search(result):
    result = closing.sub("", result)
# Technical mode: a fenced block that differs from the source's only in
# whitespace is put back byte for byte (wish-list n22); any other change stays
# for the verifier to see.
if mode == "technical":
    have, want = fences(result), fences(source_text)
    if len(have) == len(want):
        for (a, b), (c, d) in reversed(list(zip(have, want))):
            r, w = result[a:b], source_text[c:d]
            if r != w and "".join(r.split()) == "".join(w.split()):
                result = result[:a] + w + result[b:]
with open(source, "rb") as f:
    source_newline = f.read().endswith(b"\n")
result = result.rstrip("\n") + ("\n" if source_newline else "")
fd, tmp = tempfile.mkstemp(prefix=".respeak-render.", dir=os.path.dirname(os.path.abspath(dest)))
umask = os.umask(0)
os.umask(umask)
try:
    os.chmod(tmp, 0o666 & ~umask)
    with os.fdopen(fd, "w") as f:
        f.write(result)
    os.replace(tmp, dest)
except BaseException:
    os.unlink(tmp)
    raise
PY
}

# --- 3-4. run, extract, gate; retry with the report appended on failure ---
round=1
final_status=1

while [ "$round" -le "$MAX_ROUNDS" ]; do
  raw_out="$TMPDIR_R/agent-output-$round.json"
  err_log="$TMPDIR_R/agent-stderr-$round.log"

  run_agent "$PROMPT_FILE" "$raw_out" 2> "$err_log"
  agent_status=$?
  if [ "$agent_status" -eq 124 ]; then
    echo "respeak-render: runner '$RENDER_CMD' killed at the ${WALL} s wall clock (RESPEAK_RENDER_WALL, round $round)" >&2
    cat "$err_log" >&2
    exit 2
  fi
  extract_and_write "$raw_out" "$OUT" "$err_log" "$agent_status"
  extract_status=$?
  [ "$extract_status" -eq 4 ] && exit 4
  if [ "$agent_status" -ne 0 ]; then
    echo "respeak-render: runner '$RENDER_CMD' exited $agent_status (round $round)" >&2
    cat "$err_log" >&2
    exit 2
  fi
  [ "$extract_status" -eq 0 ] || exit 2

  if [ -n "$RESOLVED" ] && [ -s "$RESOLVED" ]; then
    gate_report="$("$RESPEAK_PY" "$MEASURE" "$OUT" --fail-on error --config "$RESOLVED" 2>&1)"
  else
    gate_report="$("$RESPEAK_PY" "$MEASURE" "$OUT" --fail-on error 2>&1)"
  fi
  gate_status=$?
  if [ "$gate_status" -eq 0 ]; then
    final_status=0
    break
  fi

  echo "respeak-render: round $round failed the style gate:" >&2
  echo "$gate_report" >&2

  [ "$round" -ge "$MAX_ROUNDS" ] && break

  next_round=$((round + 1))
  PROMPT_FILE="$TMPDIR_R/prompt-$next_round.md"
  {
    prompt_body
    echo
    echo "--- previous attempt failed the respeak style gate; rewrite to clear every error-severity hit below ---"
    # The suggest block stays out (design/41): a candidate is a question the
    # narrator already asked, never a hit to clear.
    printf '%s\n' "$gate_report" | awk '/^suggest: [0-9]/ {f = 1; next} f && /^  / {next} {f = 0; print}'
  } > "$PROMPT_FILE"

  round=$next_round
done

if [ "$final_status" -ne 0 ]; then
  echo "respeak-render: still failing the style gate after $MAX_ROUNDS round(s); see $OUT and the report above" >&2
  exit 1
fi

echo "respeak-render: wrote $OUT (passed --fail-on error in round $round)"
exit 0
