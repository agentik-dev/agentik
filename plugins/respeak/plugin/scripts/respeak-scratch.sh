#!/bin/bash
# Source from the checker and renderer before registering their EXIT traps.
respeak_scratch() {
  local base dir
  base="$(CDPATH= cd -- "${TMPDIR:-/tmp}" && pwd -P)" || return 1
  dir="$(mktemp -d "$base/respeak-$1.XXXXXXXXXX" 2>/dev/null)" || return 1
  [[ ${dir%/*} == "$base" && ${dir##*/} == "respeak-$1."?????????? ]] || return 1
  [[ -d $dir && ! -L $dir && -O $dir ]] || return 1
  [[ "$(CDPATH= cd -- "$dir" && pwd -P)" == "$dir" ]] || return 1
  printf '%s\n' "$dir"
}
