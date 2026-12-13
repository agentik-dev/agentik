#!/bin/bash
# Render README.md from design/readme/source.md through respeak-render.sh
# (supports RESPEAK_RUNNER=agy or claude), verify prose-only structure via
# respeak-verify-edit.py, and stamp design/readme/rendered.sha256.
set -eu

here="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$here/.." && pwd)"
RESPEAK_PLUGIN="${RESPEAK_ROOT:-}"
if [ -z "$RESPEAK_PLUGIN" ]; then
  # respeak is a folder of this repository: its prefix is the `respeak` row of components.tsv.
  TOP="$(git -C "$REPO" rev-parse --show-toplevel 2>/dev/null || true)"
  if [ -n "$TOP" ] && [ -f "$TOP/components.tsv" ]; then
    prefix="$(awk -F'\t' '$1 == "respeak" { print $2; exit }' "$TOP/components.tsv")"
    if [ -n "$prefix" ] && [ -d "$TOP/$prefix/plugin" ]; then
      RESPEAK_PLUGIN="$TOP/$prefix/plugin"
    fi
  fi
fi
[ -n "$RESPEAK_PLUGIN" ] && [ -f "$RESPEAK_PLUGIN/scripts/respeak-render.sh" ] || {
  echo "readme-render: set RESPEAK_ROOT to a respeak plugin directory, or run inside a repository whose components.tsv names respeak" >&2
  exit 2
}

PY="${RESPEAK_PYTHON:-}"
if [ -z "$PY" ] && [ -x "$HOME/.pyenv/versions/agentik-respeak/bin/python3" ]; then
  PY="$HOME/.pyenv/versions/agentik-respeak/bin/python3"
elif [ -z "$PY" ]; then
  PY="python3"
fi
export RESPEAK_PYTHON="$PY"
export RESPEAK_RUNNER="${RESPEAK_RUNNER:-agy}"

cd "$REPO"
SOURCE="design/readme/source.md"
CONTRACT="design/readme/contract.txt"
tmpd="$(mktemp -d "$REPO/.readme-render.XXXXXX")"
trap 'rm -rf "$tmpd"' EXIT
src_copy="$tmpd/source.md"
out="$tmpd/README.md"
cp "$SOURCE" "$src_copy"

"$PY" - "$src_copy" <<'PY'
import datetime, json, os, re, sys, unittest
src = sys.argv[1]
text = open(src, encoding="utf-8").read()
line_re = re.compile(r"^Status: version .*$", re.M)
if len(line_re.findall(text)) != 1:
    sys.exit("readme-render: expected exactly one Status: version line in source.md")
version = json.load(open("plugin/.claude-plugin/plugin.json", encoding="utf-8"))["version"]
sys.path.insert(0, os.path.abspath("plugin/lib"))
cases = unittest.TestLoader().discover("tests", top_level_dir=".").countTestCases()
line = "Status: version `%s`, rendered `%s`, `%d` unittest cases." % (
    version, datetime.date.today().isoformat(), cases
)
text = line_re.sub(lambda _m: line, text)
open(src, "w", encoding="utf-8").write(text)
PY

bash "$RESPEAK_PLUGIN/scripts/respeak-render.sh" \
  --mode technical \
  --source "$src_copy" \
  --out "$out" \
  --contract "$CONTRACT"

"$PY" - "$src_copy" "$out" <<'PY'
import re, sys
line = re.search(r"^Status: version .*$", open(sys.argv[1], encoding="utf-8").read(), re.M).group(0)
lines = open(sys.argv[2], encoding="utf-8").read().split("\n")
if "## Status" in lines:
    i = lines.index("## Status") + 1
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i < len(lines):
        lines[i] = line
open(sys.argv[2], "w", encoding="utf-8").write("\n".join(lines))
PY

"$PY" "$RESPEAK_PLUGIN/scripts/respeak-verify-edit.py" "$src_copy" "$out"
mv "$src_copy" "$SOURCE"
mv "$out" README.md
shasum -a 256 design/readme/source.md README.md > design/readme/rendered.sha256
echo "readme-render: wrote README.md and stamped design/readme/rendered.sha256"
