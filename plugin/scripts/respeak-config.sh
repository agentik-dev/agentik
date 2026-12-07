#!/bin/bash
# CLI entry point for the layered-config resolver: picks a python3 that has
# PyYAML (scripts/respeak-python.sh) and runs scripts/respeak-config.py.
#
#   bash "${CLAUDE_PLUGIN_ROOT}/scripts/respeak-config.sh" explain [--for PATH]
#   bash "${CLAUDE_PLUGIN_ROOT}/scripts/respeak-config.sh" resolve --for docs/x.md --format yaml
#   bash "${CLAUDE_PLUGIN_ROOT}/scripts/respeak-config.sh" validate docs/.respeak.yaml
set -u
script_dir="$(cd "$(dirname "$0")" && pwd)"
. "$script_dir/respeak-python.sh"
if [ -z "$RESPEAK_PY" ]; then
  py_std="${RESPEAK_PY_STD:-}"
  if [ -n "$py_std" ]; then
    "$py_std" -B "$script_dir/respeak_term.py" refuse "respeak-config" \
      "no python3 with PyYAML found (tried python3, /usr/bin/python3, brew pythons)" \
      "python3 -m pip install pyyaml"
  else
    echo "x respeak-config  no python3 with PyYAML found; set RESPEAK_PYTHON=/path/to/python3 or install PyYAML" >&2
  fi
  exit 2
fi
exec "$RESPEAK_PY" "$script_dir/respeak-config.py" "$@"
