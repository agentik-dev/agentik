#!/bin/bash
# Exercise lookup and link failure with local fixtures and no network.
set -eu
base="$(CDPATH= cd -- "${TMPDIR:-/tmp}" && pwd -P)" || exit 1
box="$(mktemp -d "$base/site.XXXXXXXXXX")" || exit 1
[[ $box == "$base"/site.?????????? && -O $box && -d $box && ! -L $box ]] || exit 1
[[ "$(CDPATH= cd -- "$box" && pwd -P)" == "$box" ]] || exit 1
trap 'rm -rf "${box:?}"' EXIT
mkdir -p "$box/bin" "$box/root/scripts" "$box/sibling/.git" "$box/root/component"
# A failed allocator can leave output. Neither fixture may use it or
# register cleanup for that directory. Only disposable paths are returned.
mkdir -p "$box/refused" "$box/alloc"
printf '#!/bin/sh\necho "$TMPDIR/refused"\nexit 1\n' > "$box/alloc/mktemp"
printf '#!/bin/sh\necho attempted >> "$TMPDIR/actions"\nexit 1\n' > "$box/alloc/rm"
cp "$box/alloc/rm" "$box/alloc/git"
chmod +x "$box/alloc/"*
for probe in scripts/test-git-env scripts/test-makefile; do
  if TMPDIR="$box" PATH="$box/alloc:$PATH" bash "$probe" > "$box/output" 2>&1; then
    echo "$probe ignored mktemp failure" >&2
    exit 1
  fi
  if [ -e "$box/actions" ] || [ -n "$(ls -A "$box/refused")" ]; then
    echo "$probe used the refused directory" >&2
    exit 1
  fi
done
cp scripts/sources "$box/root/scripts/"
printf 'commons\tcomponent\tagentik-commons\n' > "$box/root/components.tsv"
export HOME="$box" PATH="$box/bin:$PATH"
cat > "$box/bin/git" <<'STUB'
#!/bin/bash
case "$*" in
  "rev-parse --show-toplevel") echo "$HOME/root" ;;
  "-C $HOME/root/../sibling remote get-url origin") echo "agentik-dev/agentik-agents" ;;
  *"rev-parse --short HEAD") echo fixture ;;
  clone*) echo "no fixture for clone" >&2; exit 1 ;;
  *) exit 1 ;;
esac
STUB
chmod +x "$box/bin/git"
cd "$box/root"
mkdir -p .sources/{agentik-decisions,agentik-relay,agentik-session,agentik-respeak,.github}
bash scripts/sources
[ .sources/agentik-commons -ef component ]
[ .sources/agentik-agents -ef "$box/sibling" ]
ln -s missing .sources/broken
mv .sources/agentik-commons old
mv .sources/broken .sources/agentik-commons
if bash scripts/sources 2>err; then exit 1; fi
grep -q 'broken link' err
[ -L .sources/agentik-commons ]
mv .sources/agentik-commons broken
printf '#!/bin/sh\nexit 1\n' > "$box/bin/ln"
chmod +x "$box/bin/ln"
if bash scripts/sources 2>err; then exit 1; fi
grep -q 'could not link' err
mv "$box/bin/ln" "$box/bin/disabled"
bash scripts/sources
[ .sources/agentik-commons -ef component ]
mv .sources/agentik-relay relay
if bash scripts/sources 2>err; then exit 1; fi
grep -q 'no fixture for clone' err
