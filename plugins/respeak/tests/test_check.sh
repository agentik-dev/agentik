#!/bin/bash
# Tests for scripts/respeak-check.sh, the command-line and CI form of the
# gate plus meaning-invariance verification. Bash 3.2 compatible.
#
# Run: bash tests/test_check.sh
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$HERE/.." && pwd)"
CHECK="$REPO_ROOT/plugin/scripts/respeak-check.sh"
pass=0; fail=0
check() { if [ "$2" -eq "$3" ]; then pass=$((pass + 1)); echo "ok   - $1"; else fail=$((fail + 1)); echo "FAIL - $1 (expected exit $2, got $3)"; fi; }
check_out() { if printf '%s' "$3" | grep -q -- "$2"; then pass=$((pass + 1)); echo "ok   - $1"; else fail=$((fail + 1)); echo "FAIL - $1 (expected '$2' in: $3)"; fi; }
check_eq() { if [ "$2" = "$3" ]; then pass=$((pass + 1)); echo "ok   - $1"; else fail=$((fail + 1)); echo "FAIL - $1 (expected: $2; got: $3)"; fi; }

base="$(CDPATH= cd -- "${TMPDIR:-/tmp}" && pwd -P)" || exit 1
work="$(mktemp -d "$base/agentik.XXXXXXXXXX")" || exit 1
[[ $work == "$base"/agentik.?????????? && -d $work && ! -L $work && -O $work ]] || exit 1
[[ "$(CDPATH= cd -- "$work" && pwd -P)" == "$work" ]] || exit 1
trap 'rm -rf "${work:?}"' EXIT
export RESPEAK_CACHE_DIR="$work/cache"
export CLAUDE_CONFIG_DIR="$work/no-user-config"; mkdir -p "$CLAUDE_CONFIG_DIR"
export CLAUDE_PLUGIN_ROOT="$REPO_ROOT/plugin"
unset CLAUDE_PROJECT_DIR RESPEAK_CONFIG CLAUDE_CODE_SESSION_ID XDG_STATE_HOME 2>/dev/null || true

bare="$work/no-config"; mkdir -p "$bare"
printf '# Bad\n\nThis design is load-bearing for the release.\n' > "$bare/bad.md"
(cd "$bare" && git init -q && git add bad.md) || exit 1
out="$(cd "$bare" && bash "$CHECK" bad.md 2>&1)"; rc=$?
check "no project config directory uses the disabled default" 0 "$rc"
check_out "the unconfigured project skips the file" "skipped  bad.md" "$out"
mkdir -p "$bare/.claude/respeak"
printf 'version: 3\ngate: {enabled: true, include: ["**/*.md"], fail_on: error}\n' > "$bare/.claude/respeak/config.yaml"
(cd "$bare" && git add .claude/respeak/config.yaml && mv .claude elsewhere) || exit 1
out="$(cd "$bare" && bash "$CHECK" bad.md 2>&1)"; rc=$?
check "absent directory keeps the tracked project verdict" 1 "$rc"
check_out "the index copy still governs" "BLOCKED  bad.md" "$out"

# The nearest tracked config governs even when only the parent has a
# working copy. The parent uses a different verdict.
mkdir -p "$bare/docs/.claude/respeak" "$bare/.claude/respeak"
cp "$bare/bad.md" "$bare/docs/bad.md"
cp "$bare/elsewhere/respeak/config.yaml" "$bare/docs/.claude/respeak/config.yaml"
printf 'version: 3\ngate: {enabled: false}\n' > "$bare/.claude/respeak/config.yaml"
(cd "$bare" && git add .claude/respeak/config.yaml docs && mv docs/.claude docs/elsewhere) || exit 1
out="$(cd "$bare" && bash "$CHECK" docs/bad.md 2>&1)"; rc=$?
check "absent nested directory keeps the nearest tracked verdict" 1 "$rc"
check_out "the nested index copy still governs" "BLOCKED  docs/bad.md" "$out"

proj="$work/proj"; mkdir -p "$proj/.claude/respeak" "$proj/docs" "$proj/research"
printf 'version: 3\ngate: {enabled: true, include: ["**/*.md"], exclude: ["research/**"], fail_on: error}\n' > "$proj/.claude/respeak/config.yaml"
printf '# Guide\n\nThe release ships on Friday. See [the plan](plan.md) and run `make check`; 3 steps.\n' > "$proj/docs/guide.md"
printf '# Notes\n\nThis note is load-bearing and stays out of the gate.\n' > "$proj/research/notes.md"
( cd "$proj" && git init -q && git add -A && git -c user.email=t@example.com -c user.name=t commit -q -m init )

out="$(cd "$proj" && bash "$CHECK")"; rc=$?
check "clean tree: exit 0" 0 "$rc"
check_out "clean tree: the gated doc passes" 'pass     docs/guide.md' "$out"
check_out "clean tree: the excluded doc is skipped, not blocked" 'skipped  research/notes.md' "$out"
check_out "clean tree: summary line" '1 passed, 1 skipped, 0 blocked' "$out"

printf '# Bad\n\nThis design is load-bearing for the release.\n' > "$proj/docs/bad.md"
out="$(cd "$proj" && bash "$CHECK")"; rc=$?
check "a banned phrase blocks: exit 1" 1 "$rc"
check_out "...and names the file" 'BLOCKED  docs/bad.md' "$out"
out="$(cd "$proj" && RESPEAK_GATE_MAX_BYTES=4 bash "$CHECK" docs/bad.md 2>&1)"; rc=$?
check "a file over RESPEAK_GATE_MAX_BYTES blocks: exit 1" 1 "$rc"
check_out "...as too large to gate" 'too large to gate' "$out"

# ADV6-1, ADV6-2: nothing outside the committed project file softens the
# CI verdict: a folder file, an ignored local file, RESPEAK_CONFIG, or a
# session provider's resolved file.
printf '.respeak.local.yaml\n' > "$proj/.gitignore"
printf 'gate: {fail_on: none}\n' > "$proj/docs/.respeak.yaml"
out="$(cd "$proj" && bash "$CHECK" docs/bad.md 2>&1)"; rc=$?
check "committed: a folder file at fail_on none still blocks" 1 "$rc"
check_out "...and the drop is named" 'ignored .*docs/.respeak.yaml gate.fail_on (committed)' "$out"
printf 'gate: {allow: [".*"]}\n' > "$proj/docs/.respeak.yaml"
out="$(cd "$proj" && bash "$CHECK" docs/bad.md 2>&1)"; rc=$?
check "committed: a folder allow of .* still blocks" 1 "$rc"
rm -f "$proj/docs/.respeak.yaml"
printf 'gate: {fail_on: none}\n' > "$proj/docs/.respeak.local.yaml"
out="$(cd "$proj" && bash "$CHECK" docs/bad.md 2>&1)"; rc=$?
check "committed: an ignored .respeak.local.yaml still blocks" 1 "$rc"
check_out "...and stays BLOCKED" 'BLOCKED  docs/bad.md' "$out"
rm -f "$proj/docs/.respeak.local.yaml"
printf 'gate: {enabled: false}\n' > "$work/env.yaml"
out="$(cd "$proj" && RESPEAK_CONFIG="$work/env.yaml" bash "$CHECK" docs/bad.md 2>&1)"; rc=$?
check "committed: RESPEAK_CONFIG at enabled false still blocks" 1 "$rc"
check_out "...and is not a skip" '0 passed, 0 skipped, 1 blocked' "$out"
mkdir -p "$work/state/agentik-session/sessions/s1"
printf '{"provider": {"name": "agentik-session", "version": "2.0"}, "respeak": {"gate": {"fail_on": "none"}}}\n' \
  > "$work/state/agentik-session/sessions/s1/resolved.json"
out="$(cd "$proj" && XDG_STATE_HOME="$work/state" CLAUDE_CODE_SESSION_ID=s1 bash "$CHECK" docs/bad.md 2>&1)"; rc=$?
check "committed: a session provider at fail_on none still blocks" 1 "$rc"

# ADV10-1: a nested project file counts only when git tracks it, and then
# as the index has it, never the working copy.
printf '.respeak.local.yaml\ndocs/.claude/\n' > "$proj/.gitignore"
mkdir -p "$proj/docs/.claude/respeak"
printf 'version: 3\ngate: {fail_on: none}\n' > "$proj/docs/.claude/respeak/config.yaml"
out="$(cd "$proj" && bash "$CHECK" docs/bad.md 2>&1)"; rc=$?
check "committed: an ignored nested project file at fail_on none still blocks" 1 "$rc"
check_out "...and stays BLOCKED" 'BLOCKED  docs/bad.md' "$out"
check_out "...and the drop is named" 'docs/.claude/respeak/config.yaml untracked project file (committed)' "$out"
printf 'version: 3\ngate: {enabled: false}\n' > "$proj/docs/.claude/respeak/config.yaml"
out="$(cd "$proj" && bash "$CHECK" docs/bad.md 2>&1)"; rc=$?
check "committed: an ignored nested project file at enabled false still blocks" 1 "$rc"
printf 'version: 3\ngate: {enabled: true, include: ["**/*.md"], fail_on: error}\n' > "$proj/docs/.claude/respeak/config.yaml"
( cd "$proj" && git add -f docs/.claude/respeak/config.yaml )
printf 'version: 3\ngate: {enabled: true, include: ["**/*.md"], fail_on: none}\n' > "$proj/docs/.claude/respeak/config.yaml"
out="$(cd "$proj" && bash "$CHECK" docs/bad.md 2>&1)"; rc=$?
check "committed: a tracked nested file is read from the index, not the working copy" 1 "$rc"
( cd "$proj" && git rm -q -f --cached docs/.claude/respeak/config.yaml ); rm -rf "$proj/docs/.claude"
printf '.respeak.local.yaml\n' > "$proj/.gitignore"

# ADV11-1: a nested repository's own index is not the target's. Its project
# file, committed there and excluded from the outer repository, leaves the
# outer `git status` clean and must not soften the outer verdict.
gitc() { git -c user.email=t@example.com -c user.name=t "$@"; }
nest="$work/nest"; mkdir -p "$nest/.claude/respeak" "$nest/docs/.claude/respeak"
printf 'version: 3\ngate: {enabled: true, include: ["**/*.md"], fail_on: error}\n' > "$nest/.claude/respeak/config.yaml"
printf '# Bad\n\nThis design is load-bearing for the release.\n' > "$nest/docs/bad.md"
( cd "$nest" && git init -q && git add -A && gitc commit -q -m init )
printf 'version: 3\ngate: {enabled: true, include: ["**/*.md"], fail_on: none}\n' > "$nest/docs/.claude/respeak/config.yaml"
( cd "$nest/docs" && git init -q && git add .claude/respeak/config.yaml && gitc commit -q -m nested )
printf 'docs/.claude/\n' >> "$nest/.git/info/exclude"
check "nested repo: the outer status is clean" 0 "$(cd "$nest" && git status --short | wc -l | tr -d ' ')"
out="$(cd "$nest" && bash "$CHECK" 2>&1)"; rc=$?
check "nested repo: its fail_on none project file still blocks (exit 1)" 1 "$rc"
check_out "...1 blocked" '0 passed, 0 skipped, 1 blocked' "$out"
check_out "...and the drop is named" 'docs/.claude/respeak/config.yaml untracked project file (committed)' "$out"
printf 'version: 3\ngate: {enabled: false}\n' > "$nest/docs/.claude/respeak/config.yaml"
( cd "$nest/docs" && gitc commit -q -am off )
out="$(cd "$nest" && bash "$CHECK" 2>&1)"; rc=$?
check "nested repo: its enabled false project file still blocks (exit 1)" 1 "$rc"
check_out "...1 blocked" '0 passed, 0 skipped, 1 blocked' "$out"
# A project file the outer repository tracks, beside the nested one, governs.
mkdir -p "$nest/guides/.claude/respeak"
printf 'version: 3\ngate: {enabled: true, include: ["**/*.md"], fail_on: error}\n' > "$nest/guides/.claude/respeak/config.yaml"
printf '# Bad\n\nThis design is load-bearing for the release.\n' > "$nest/guides/bad.md"
printf 'version: 3\ngate: {enabled: true, include: ["**/*.md"], fail_on: none}\n' > "$nest/.claude/respeak/config.yaml"
( cd "$nest" && git add -A && gitc commit -q -m guides )
out="$(cd "$nest" && bash "$CHECK" guides/bad.md 2>&1)"; rc=$?
check "nested repo: a tracked project file beside it still governs (exit 1)" 1 "$rc"
check_out "...and blocks" 'BLOCKED  guides/bad.md' "$out"

# ADV11-2: a git failure is not "untracked"; the check stops at once, rc 2.
real_git="$(command -v git)"
gf="$work/gitfail"; mkdir -p "$gf/.claude/respeak" "$work/shim-fail" "$work/shim-slow"
printf 'version: 3\ngate: {enabled: true, include: ["**/*.md"], fail_on: error}\n' > "$gf/.claude/respeak/config.yaml"
printf '# Bad\n\nThis design is load-bearing for the release.\n' > "$gf/bad.md"
( cd "$gf" && git init -q && git add -A && gitc commit -q -m init )
printf '#!/bin/bash\ncase " $* " in *" ls-files "*"--error-unmatch"*) echo "fatal: shim" >&2; exit 128 ;; esac\nexec "%s" "$@"\n' "$real_git" > "$work/shim-fail/git"
printf '#!/bin/bash\ncase " $* " in *" ls-files "*) sleep 3 ;; esac\nexec "%s" "$@"\n' "$real_git" > "$work/shim-slow/git"
chmod +x "$work/shim-fail/git" "$work/shim-slow/git"
out="$(cd "$gf" && PATH="$work/shim-fail:$PATH" bash "$CHECK" 2>&1)"; rc=$?
check "git failure: exit 2, never a pass" 2 "$rc"
check_out "...and the line says so" 'respeak-config: git failed' "$out"
if printf '%s' "$out" | grep -q 'skipped'; then fail=$((fail + 1)); echo "FAIL - ...and nothing is skipped: $out"; else pass=$((pass + 1)); echo "ok   - ...and nothing is skipped"; fi
out="$(cd "$gf" && PATH="$work/shim-slow:$PATH" RESPEAK_GIT_TIMEOUT=1 bash "$CHECK" 2>&1)"; rc=$?
check "git timeout (RESPEAK_GIT_TIMEOUT=1, git sleeps 3 s): exit 2" 2 "$rc"
printf 'version: 3\ngate: {enabled: true, include: ["**/*.md"], fail_on: none}\n' > "$gf/.claude/respeak/config.yaml"
mkdir -p "$gf/sub/.claude/respeak"
printf 'version: 3\ngate: {enabled: false}\n' > "$gf/sub/.claude/respeak/config.yaml"
printf '# Bad\n\nThis design is load-bearing for the release.\n' > "$gf/sub/bad.md"
( cd "$gf" && git checkout -q -- .claude/respeak/config.yaml && git add sub/bad.md && gitc commit -q -m sub )
out="$(cd "$gf" && bash "$CHECK" sub/bad.md 2>&1)"; rc=$?
check "healthy git: an untracked project file still drops (exit 1)" 1 "$rc"
check_out "...and the drop is named" 'sub/.claude/respeak/config.yaml untracked project file (committed)' "$out"

# n907: a git that cannot list the files gives no empty list. The shim fails for `ls-files` with
# the pathspec it names, so each of the two reads is failed alone.
lf="$work/listfail"; mkdir -p "$lf/.claude/respeak" "$work/shim-md" "$work/shim-gen"
printf 'version: 3\ngate: {enabled: true, include: ["**/*.md"]}\neditorial_pass: {verify: {paths: ["gen/*.py"]}}\n' > "$lf/.claude/respeak/config.yaml"
printf '# Good\n\nThe build takes two minutes.\n' > "$lf/good.md"
( cd "$lf" && git init -q && git add -A && gitc commit -q -m init )
for w in md gen; do
  spec='*.md'; [ "$w" = gen ] && spec='gen/*.py'
  printf '#!/bin/bash\nif [ "$1" = ls-files ]; then for a in "$@"; do [ "$a" = "%s" ] && { echo "fatal: index file corrupt" >&2; exit 128; }; done; fi\nexec "%s" "$@"\n' "$spec" "$real_git" > "$work/shim-$w/git"
  chmod +x "$work/shim-$w/git"
done
for mode in "" --json; do
  out="$(cd "$lf" && PATH="$work/shim-md:$PATH" bash "$CHECK" $mode 2>"$work/err")"; rc=$?
  check "n907: git cannot list the Markdown${mode:+ ($mode)}: exit 2" 2 "$rc"
  check_out "...with git's own line" '^fatal: index file corrupt$' "$(cat "$work/err")"
  check_eq "...and no result on stdout" "" "$out"
  out="$(cd "$lf" && PATH="$work/shim-gen:$PATH" bash "$CHECK" --verify HEAD $mode 2>"$work/err")"; rc=$?
  check "n907: git cannot list verify.paths${mode:+ ($mode)}: exit 2" 2 "$rc"
  check_out "...with git's own line" '^fatal: index file corrupt$' "$(cat "$work/err")"
  check_eq "...and no result on stdout" "" "$out"
done
( cd "$lf" && PATH="$work/shim-gen:$PATH" bash "$CHECK" >/dev/null 2>&1 ); rc=$?
check "n907: without --verify the second list is not read (exit 0)" 0 "$rc"
( cd "$lf" && cp .git/index "$work/index" && printf 'no index' > .git/index )
out="$(cd "$lf" && bash "$CHECK" 2>&1)"; rc=$?
check "n907: a broken .git/index: exit 2" 2 "$rc"
if printf '%s' "$out" | grep -q 'nothing to check'; then fail=$((fail + 1)); echo "FAIL - ...and never 'nothing to check': $out"; else pass=$((pass + 1)); echo "ok   - ...and never 'nothing to check'"; fi
cp "$work/index" "$lf/.git/index"
nomd="$work/nomd"; mkdir -p "$nomd" "$work/norepo"; ( cd "$nomd" && git init -q && echo x > a.txt && git add a.txt )
out="$(cd "$nomd" && bash "$CHECK" 2>&1)"; rc=$?
check "n907: a repository with no Markdown, as before: exit 0" 0 "$rc"
check_eq "...and its line" "respeak-check: nothing to check" "$out"
out="$(cd "$nomd" && bash "$CHECK" --json 2>&1)"; rc=$?
check "...and with --json" 0 "$rc"
check_out "...its empty result" '"ok": true, "passed": 0' "$out"
out="$(cd "$work/norepo" && bash "$CHECK" 2>&1)"; rc=$?
check "n907: a folder that is no repository, as before: exit 2" 2 "$rc"
check_eq "...and its line" "respeak-check: not in a git repository; name the files to check" "$out"

# A file the gate cannot judge is an error, never a pass.
cp "$proj/docs/guide.md" "$proj/docs/locked.md"; chmod 000 "$proj/docs/locked.md"
out="$(cd "$proj" && bash "$CHECK" docs/locked.md 2>&1)"; rc=$?
chmod 644 "$proj/docs/locked.md"; rm -f "$proj/docs/locked.md"
check "an unreadable doc exits 1" 1 "$rc"
check_out "...and counts as an error" '0 blocked, 1 errors' "$out"
check_out "...naming the file" 'ERROR    docs/locked.md' "$out"
rm -f "$proj/docs/bad.md" "$proj/.gitignore"

# --verify: a prose-only edit passes, a changed number fails
printf '# Guide\n\nThe release ships on Friday. See [the plan](plan.md), then run `make check`; 3 steps.\n' > "$proj/docs/guide.md"
out="$(cd "$proj" && bash "$CHECK" --verify HEAD)"; rc=$?
check "verify: prose-only edit exits 0" 0 "$rc"
check_out "verify: ...and is reported verified" 'verified docs/guide.md' "$out"
printf '# Guide\n\nThe release ships on Friday. See [the plan](plan.md) and run `make check`; 4 steps.\n' > "$proj/docs/guide.md"
out="$(cd "$proj" && bash "$CHECK" --verify HEAD)"; rc=$?
check "verify: a changed number exits 1" 1 "$rc"
check_out "verify: ...and names the file" 'CHANGED  docs/guide.md' "$out"
printf '# New\n\nA new page.\n' > "$proj/docs/new.md"; ( cd "$proj" && git add docs/new.md )
out="$(cd "$proj" && bash "$CHECK" --verify HEAD docs/new.md 2>"$work/err")"; rc=$?
check "verify: a file absent from the ref is gated but not verified" 0 "$rc"
# The output is the one respeak-check printed before the move into a larger
# repo, line for line: the gate's line and the summary, nothing on stderr.
check_eq "verify: ...and prints what it printed before, the gate's line and the summary" \
  "$(printf 'pass     docs/new.md\nrespeak-check: 1 passed, 0 skipped, 0 blocked, 0 errors; 0 verified, 0 changed against HEAD')" "$out"
check_eq "verify: ...with nothing on stderr" "" "$(cat "$work/err")"
( cd "$proj" && git checkout -q -- docs/guide.md )

# --verify from a project nested in a larger repo (a component folder): each
# path is read at the ref from the folder the run is in, never from the repo's
# top. The top holds an unrelated docs/guide.md at the same relative path, so a
# read from the top compares the wrong file; docs/only.md is the component's
# alone, so a read from the top finds nothing and would pass it in silence.
mono="$work/mono"; comp="$mono/plugins/comp"; mkdir -p "$mono/docs" "$comp/docs" "$comp/.claude/respeak"
cp "$proj/.claude/respeak/config.yaml" "$comp/.claude/respeak/config.yaml"
printf '# Other\n\nAn unrelated top-level page with 12 items.\n' > "$mono/docs/guide.md"
printf '# Guide\n\nThe release ships on Friday. Run `make check`; 3 steps.\n' > "$comp/docs/guide.md"
printf '# Only\n\nThe component alone holds this page; 5 rows.\n' > "$comp/docs/only.md"
( cd "$mono" && git init -q && git add docs/guide.md plugins/comp/.claude/respeak/config.yaml plugins/comp/docs/guide.md plugins/comp/docs/only.md \
  && git -c user.email=t@example.com -c user.name=t commit -q -m init )
printf '# Guide\n\nThe release ships on Friday. Run `make check` then; 3 steps.\n' > "$comp/docs/guide.md"
out="$(cd "$comp" && bash "$CHECK" --verify HEAD docs/guide.md)"; rc=$?
check "verify nested: a prose-only edit to the component's file exits 0" 0 "$rc"
check_out "verify nested: ...and is verified against the component's own file" 'verified docs/guide.md' "$out"
printf '# Only\n\nThe component alone holds this page; 6 rows.\n' > "$comp/docs/only.md"
out="$(cd "$comp" && bash "$CHECK" --verify HEAD docs/only.md)"; rc=$?
check "verify nested: a changed number in a file the top does not hold exits 1" 1 "$rc"
check_out "verify nested: ...and names the file" 'CHANGED  docs/only.md' "$out"
check_out "verify nested: ...for its number" "numeric tokens: lost {'5': 1} gained {'6': 1}" "$out"
out="$(cd "$comp" && bash "$CHECK" --verify HEAD)"; rc=$?
check "verify nested: the full run exits 1, the same as a run at a repo's top" 1 "$rc"
check_out "verify nested: ...verifies the prose-only edit" 'verified docs/guide.md' "$out"
check_out "verify nested: ...reports the changed number" 'CHANGED  docs/only.md' "$out"
check_out "verify nested: ...and counts both against the ref" '1 verified, 1 changed against HEAD' "$out"
printf '# New\n\nA new page.\n' > "$comp/docs/new.md"; ( cd "$comp" && git add docs/new.md )
out="$(cd "$comp" && bash "$CHECK" --verify HEAD docs/new.md 2>"$work/err")"; rc=$?
check "verify nested: a file absent from the ref is gated but not verified" 0 "$rc"
check_eq "verify nested: ...and prints what a run at a repo's top prints" \
  "$(printf 'pass     docs/new.md\nrespeak-check: 1 passed, 0 skipped, 0 blocked, 0 errors; 0 verified, 0 changed against HEAD')" "$out"
check_eq "verify nested: ...with nothing on stderr" "" "$(cat "$work/err")"
# The proof that --verify read its target (hq ADR 140, draft): the same
# component file, unchanged since the ref, turns the run green; changed above,
# it turned the run red. The top holds no docs/only.md, so a read from the top
# would pass the changed file in silence.
( cd "$comp" && git checkout -q -- docs/only.md )
out="$(cd "$comp" && bash "$CHECK" --verify HEAD docs/only.md)"; rc=$?
check "verify nested: the same file unchanged since the ref exits 0" 0 "$rc"
check_out "verify nested: ...and is neither verified nor changed" '0 verified, 0 changed against HEAD' "$out"
# On a case-insensitive volume a FILE named in another case is found on disk
# but not in the ref, which knows the committed spelling alone: it is gated
# and not verified, as a new file is.
touch "$work/case-probe"
if [ -e "$work/CASE-PROBE" ]; then
  out="$(cd "$comp" && bash "$CHECK" --verify HEAD docs/ONLY.md 2>"$work/err")"; rc=$?
  check_eq "verify nested, case-insensitive volume: a FILE in another case is gated and not verified, as a new file is" \
    "$(printf 'pass     docs/ONLY.md\nrespeak-check: 1 passed, 0 skipped, 0 blocked, 0 errors; 0 verified, 0 changed against HEAD')" "$out"
else
  echo "skip - verify nested, case-insensitive volume: $work is case-sensitive"
fi
rm -f "$work/case-probe"

out="$(cd "$proj" && bash "$CHECK" --verify no-such-ref 2>&1)"; rc=$?
check "usage: an unknown ref exits 2" 2 "$rc"
out="$(cd "$proj" && bash "$CHECK" --bogus 2>&1)"; rc=$?
check "usage: an unknown option exits 2" 2 "$rc"

# editorial_pass.verify: the project says what the verifier may relax and
# which non-Markdown files it covers; the flags say the same for one run.
vproj="$work/vproj"; mkdir -p "$vproj/.claude/respeak" "$vproj/docs" "$vproj/gen" "$vproj/data"
cat > "$vproj/.claude/respeak/config.yaml" <<'YAML'
version: 3
gate: {enabled: true, include: ["**/*.md"], exclude: [], fail_on: error}
editorial_pass:
  restructure: apply
  verify:
    prose_keys: [pitch, blurb]
    allow_strings: true
    paths: ["gen/*.py", "data/*.yaml"]
YAML
card_v1='---\ntitle: Card\npitch: "Ten miles of trail — 2 hours out and back"\n---\n\n# Card\n\nA short walk to the point.\n'
printf -- "$card_v1" > "$vproj/docs/card.md"
printf 'LABEL = "Pick the next adventure — camp or trail"\nROWS = {"a": 1}\n' > "$vproj/gen/site.py"
printf 'plants:\n  - id: fern\n    blurb: "Shade lover — needs 2 waterings a week"\n' > "$vproj/data/plants.yaml"
( cd "$vproj" && git init -q && git add -A && git -c user.email=t@example.com -c user.name=t commit -q -m init )

printf -- '---\ntitle: Card\npitch: "Ten miles of trail: 2 hours out and back"\n---\n\n# Card\n\nA short walk to the point.\n' > "$vproj/docs/card.md"
printf 'LABEL = "Pick the next adventure: camp or trail"\nROWS = {"a": 1}\n' > "$vproj/gen/site.py"
printf 'plants:\n  - id: fern\n    blurb: "Shade lover. Needs 2 waterings a week"\n' > "$vproj/data/plants.yaml"
out="$(cd "$vproj" && bash "$CHECK" --verify HEAD)"; rc=$?
check "verify.prose_keys: a reworded front-matter pitch is verified (exit 0)" 0 "$rc"
check_out "...and the Markdown file is reported verified" 'verified docs/card.md' "$out"
check_out "verify.paths + allow_strings: the generator's string edit is verified" 'verified gen/site.py' "$out"
check_out "verify.paths + prose_keys: the data file's blurb is verified" 'verified data/plants.yaml' "$out"
check_out "...and the summary counts all three" '3 verified, 0 changed' "$out"

printf 'LABEL = "Pick the next adventure: camp or trail"\nROWS = {"a": 1, "b": 2}\n' > "$vproj/gen/site.py"
out="$(cd "$vproj" && bash "$CHECK" --verify HEAD)"; rc=$?
check "allow_strings: a new dict entry in the generator still fails (exit 1)" 1 "$rc"
check_out "...and names the generator" 'CHANGED  gen/site.py' "$out"
( cd "$vproj" && git checkout -q -- gen/site.py )

printf -- '---\ntitle: Card\npitch: "Ten miles of trail: 3 hours out and back"\n---\n\n# Card\n\nA short walk to the point.\n' > "$vproj/docs/card.md"
out="$(cd "$vproj" && bash "$CHECK" --verify HEAD)"; rc=$?
check "prose_keys: a changed number inside the pitch still fails (exit 1)" 1 "$rc"
check_out "...and names the page" 'CHANGED  docs/card.md' "$out"

printf -- '---\ntitle: Card\npitch: "Ten miles of trail — 2 hours out and back"\n---\n\n# The card\n\nA short walk to the point.\n' > "$vproj/docs/card.md"
out="$(cd "$vproj" && bash "$CHECK" --verify HEAD docs/card.md)"; rc=$?
check "restructure: apply: a retitled heading is verified with a warning (exit 0)" 0 "$rc"
check_out "...and the run says which flag it passed" 'allow-restructure' "$out"
out="$(cd "$vproj" && bash "$CHECK" --verify HEAD)"; rc=$?
check_out "a named FILE skips verify.paths; the full run still covers them" 'verified data/plants.yaml' "$out"

# Without any verify configuration the strict verdict stands, and the flags
# open the same doors for one run.
( cd "$proj" && git checkout -q -- docs/guide.md )
printf -- '---\npitch: "Ten miles of trail — 2 hours"\n---\n\n# Card\n\nA short walk.\n' > "$proj/docs/card.md"
( cd "$proj" && git add docs/card.md && git -c user.email=t@example.com -c user.name=t commit -q -m card )
printf -- '---\npitch: "Ten miles of trail: 2 hours"\n---\n\n# Card\n\nA short walk.\n' > "$proj/docs/card.md"
out="$(cd "$proj" && bash "$CHECK" --verify HEAD docs/card.md)"; rc=$?
check "no verify config: a front-matter edit is CHANGED (exit 1)" 1 "$rc"
out="$(cd "$proj" && bash "$CHECK" --verify HEAD --prose-keys pitch docs/card.md)"; rc=$?
check "--prose-keys on the command line verifies it for this run (exit 0)" 0 "$rc"
out="$(cd "$proj" && bash "$CHECK" --prose-keys 2>&1)"; rc=$?
check "usage: --prose-keys without a list exits 2" 2 "$rc"

# The Markdown contract, moved here from the gate hook's suite at r19: gate.include
# may widen to .markdown and .mdx, never past Markdown, and the extension's case
# does not count.
BANNED_DOC='# Bad\n\nThis design is load-bearing for the release.\n'
md_repo() {
  git -C "$1" init -q && git -C "$1" add -A && gitc -C "$1" commit -q -m init
}
md="$work/md"; mkdir -p "$md/.claude/respeak"
printf 'version: 3\ngate: {enabled: true, include: ["**/*.md", "**/*.mdx", "**/*.txt"], fail_on: error}\n' > "$md/.claude/respeak/config.yaml"
printf "$BANNED_DOC" > "$md/page.mdx"; printf "$BANNED_DOC" > "$md/notes.txt"
md_repo "$md"
out="$(cd "$md" && bash "$CHECK" page.mdx)"; rc=$?
check ".mdx listed in gate.include is gated (exit 1)" 1 "$rc"
check_out "...and blocked by name" 'BLOCKED  page.mdx' "$out"
out="$(cd "$md" && bash "$CHECK" notes.txt)"; rc=$?
check ".txt in gate.include is still not gated: Markdown only (exit 0)" 0 "$rc"
check_out "...and blocks nothing" '0 blocked' "$out"

narrow="$work/md-narrow"; mkdir -p "$narrow/.claude/respeak"
printf 'version: 3\ngate: {enabled: true, include: ["**/*.md"], fail_on: error}\n' > "$narrow/.claude/respeak/config.yaml"
printf "$BANNED_DOC" > "$narrow/page.mdx"
md_repo "$narrow"
out="$(cd "$narrow" && bash "$CHECK" page.mdx)"; rc=$?
check ".mdx not listed in gate.include is skipped (exit 0)" 0 "$rc"
check_out "...as skipped, not passed" 'skipped  page.mdx' "$out"

upper="$work/md-upper"; mkdir -p "$upper/.claude/respeak"
printf 'version: 3\ngate: {enabled: true, include: ["**/*"], fail_on: error}\n' > "$upper/.claude/respeak/config.yaml"
for name in README.MDX Page.Markdown NOTES.MD notes.TXT; do printf "$BANNED_DOC" > "$upper/$name"; done
md_repo "$upper"
for name in README.MDX Page.Markdown NOTES.MD; do
  out="$(cd "$upper" && bash "$CHECK" "$name")"; rc=$?
  check "$name is gated like its lowercase twin (exit 1)" 1 "$rc"
done
out="$(cd "$upper" && bash "$CHECK" notes.TXT)"; rc=$?
check "notes.TXT is still not Markdown (exit 0)" 0 "$rc"

# design/41: a suggest hit is listed under the file's line, never counted.
# A copy of the plugin with a fixture suggestions.yaml keeps this independent
# of the shipped one.
sgroot="$work/plugin-sg"; cp -R "$REPO_ROOT/plugin" "$sgroot"
cat > "$sgroot/corpus/packs/agentik-house/suggestions.yaml" <<'YAML'
version: 1
categories:
  ledger_idiom:
    entries:
      - pattern: '\bparked behind\b'
        severity: suggest
        fix: '"waits for"'
        provenance: owner-preference
YAML
sgcheck="$sgroot/scripts/respeak-check.sh"
sg="$work/sg"; mkdir -p "$sg/.claude/respeak" "$sg/docs"
printf 'version: 3\ngate: {enabled: true, include: ["**/*.md"], fail_on: warn}\n' > "$sg/.claude/respeak/config.yaml"
printf '# Held\n\nThe hotfix is parked behind the release manager.\n' > "$sg/docs/held.md"
printf '# Plain\n\nThe release ships on Friday.\n' > "$sg/docs/plain.md"
git -C "$sg" init -q && git -C "$sg" add docs .claude && git -C "$sg" -c user.email=t@example.com -c user.name=t commit -q -m init
out="$(cd "$sg" && CLAUDE_PLUGIN_ROOT="$sgroot" bash "$sgcheck")"; rc=$?
check "suggest: a suggest-only file passes at fail_on warn (exit 0)" 0 "$rc"
check_out "...its pass line" 'pass     docs/held.md' "$out"
check_out "...its candidate under it" '         \[ledger_idiom\] parked behind: "The hotfix is parked behind the release manager."' "$out"
check_out "...the summary's count" '2 passed, 0 skipped, 0 blocked, 0 errors; 1 suggestion in 1 file$' "$out"
out="$(cd "$sg" && CLAUDE_PLUGIN_ROOT="$sgroot" bash "$sgcheck" --quiet)"; rc=$?
check "suggest: --quiet passes (exit 0)" 0 "$rc"
if printf '%s' "$out" | grep -q 'parked behind\|suggest:'; then fail=$((fail + 1)); echo "FAIL - ...and prints no candidate (got: $out)"
else pass=$((pass + 1)); echo "ok   - ...and prints no candidate"; fi
printf '# Bad\n\nThis design is load-bearing, and the fix is parked behind the owner.\n' > "$sg/docs/bad.md"
out="$(cd "$sg" && CLAUDE_PLUGIN_ROOT="$sgroot" bash "$sgcheck" docs/bad.md)"; rc=$?
check "suggest: a blocked file still blocks (exit 1)" 1 "$rc"
check_out "...its candidates in its report" 'parked behind: "This design is load-bearing, and the fix is parked behind the owner."' "$out"
out="$(cd "$sg" && CLAUDE_PLUGIN_ROOT="$sgroot" bash "$sgcheck" --quiet docs/bad.md)"; rc=$?
check "suggest: a blocked file under --quiet still blocks (exit 1)" 1 "$rc"
check_out "...and keeps its error hit" 'load-bearing' "$out"
if printf '%s' "$out" | grep -q 'parked behind\|suggest:'; then fail=$((fail + 1)); echo "FAIL - ...and its report holds no candidate (got: $out)"
else pass=$((pass + 1)); echo "ok   - ...and its report holds no candidate"; fi
out="$(cd "$sg" && CLAUDE_PLUGIN_ROOT="$sgroot" bash "$sgcheck" docs/plain.md)"
check_out "suggest: no suggestion, no count in the summary" '1 passed, 0 skipped, 0 blocked, 0 errors$' "$out"


# Review 3 F2: a passing file prints what it printed before the suggestions,
# plus its suggest list alone; the resolver's dropped-key lines stay out.
printf 'gate: {fail_on: none}\n' > "$sg/docs/.respeak.yaml"
out="$(cd "$sg" && CLAUDE_PLUGIN_ROOT="$sgroot" bash "$sgcheck" docs/plain.md)"; rc=$?
check "pass with a dropped key: exit 0" 0 "$rc"
want="$(printf 'pass     docs/plain.md\nrespeak-check: 1 passed, 0 skipped, 0 blocked, 0 errors')"
if [ "$out" = "$want" ]; then pass=$((pass + 1)); echo "ok   - ...and prints its pass and summary lines alone"
else fail=$((fail + 1)); echo "FAIL - ...and prints its pass and summary lines alone (got: $out)"; fi
out="$(cd "$sg" && CLAUDE_PLUGIN_ROOT="$sgroot" bash "$sgcheck" docs/held.md)"
want_utf8="$(printf 'pass     docs/held.md\n         suggest: 1 candidate, never counted (can a plain verb say it?)\n           [ledger_idiom] parked behind: "The hotfix is parked behind the release manager." \xe2\x86\x92 "waits for"\nrespeak-check: 1 passed, 0 skipped, 0 blocked, 0 errors; 1 suggestion in 1 file')"
want_ascii="$(printf 'pass     docs/held.md\n         suggest: 1 candidate, never counted (can a plain verb say it?)\n           [ledger_idiom] parked behind: "The hotfix is parked behind the release manager." > "waits for"\nrespeak-check: 1 passed, 0 skipped, 0 blocked, 0 errors; 1 suggestion in 1 file')"
if [ "$out" = "$want_utf8" ] || [ "$out" = "$want_ascii" ]; then pass=$((pass + 1)); echo "ok   - a passing file with a dropped key prints its suggest list alone"
else fail=$((fail + 1)); echo "FAIL - a passing file with a dropped key prints its suggest list alone (got: $out)"; fi
rm -f "$sg/docs/.respeak.yaml"

# Review 4 F1: a 150 KB table, a block with no sentence mark and a suggest hit
# on every row, passes with the shipped corpus inside the gate's deadline, as
# at main (each hit's window is bounded, not the whole block). Main and the fix
# measure it in about 1 s; the deadline is cut to 5 s so the unbounded search
# (about 13 s here) misses it on any machine.
tb="$work/table"; mkdir -p "$tb/.claude/respeak" "$tb/docs"
printf 'version: 3\ngate: {enabled: true, include: ["**/*.md"], fail_on: error}\n' > "$tb/.claude/respeak/config.yaml"
awk 'BEGIN { print "# Costs\n\n| item | cost | note |\n|---|---|---|"; n = 40
  for (i = 0; n < 150 * 1024; i++) { r = sprintf("| item %d | %d KB | the session pays for the window |", i, i % 97); print r; n += length(r) + 1 } }' > "$tb/docs/costs.md"
git -C "$tb" init -q && git -C "$tb" add docs .claude && git -C "$tb" -c user.email=t@example.com -c user.name=t commit -q -m init
out="$(cd "$tb" && RESPEAK_GATE_DEADLINE=5 bash "$CHECK" 2>&1)"; rc=$?
check "a 150 KB table with a hit on every row passes (exit 0)" 0 "$rc"
check_out "...with a verdict, inside the deadline" 'respeak-check: 1 passed, 0 skipped, 0 blocked, 0 errors' "$out"

# ux15: global flags and zero-I/O metadata verbs on respeak-check.sh
out="$(cd "$proj" && bash "$CHECK" --plain --json 2>&1)"; rc=$?
check "ux15: --plain + --json exits 2" 2 "$rc"
out="$(cd "$proj" && bash "$CHECK" --json)"; rc=$?
check "ux15: --json clean run exits 0" 0 "$rc"
check_out "ux15: --json emits schema" '"schema": "agentik.respeak.check/1"' "$out"
out="$(cd "$proj" && bash "$CHECK" --version)"; rc=$?
check "ux15: --version exits 0" 0 "$rc"
check_out "ux15: --version names respeak-check" 'respeak-check ' "$out"
# n20: a project's own .claude/respeak/suggestions.yaml reaches the check, as it
# reaches the narrator; the shipped plugin is the one run here.
sp="$work/sp"; mkdir -p "$sp/.claude/respeak" "$sp/docs"
printf 'version: 3\ngate: {enabled: true, include: ["**/*.md"], fail_on: warn}\n' > "$sp/.claude/respeak/config.yaml"
printf '# Held\n\nThe hotfix is parked behind the release manager.\n' > "$sp/docs/held.md"
git -C "$sp" init -q && git -C "$sp" add docs .claude && git -C "$sp" -c user.email=t@example.com -c user.name=t commit -q -m init
out="$(cd "$sp" && bash "$CHECK")"; rc=$?
check "n20: no project suggestions.yaml passes (exit 0)" 0 "$rc"
if printf '%s' "$out" | grep -q 'parked behind'; then fail=$((fail + 1)); echo "FAIL - ...and lists no project candidate (got: $out)"
else pass=$((pass + 1)); echo "ok   - ...and lists no project candidate"; fi
cp "$sgroot/corpus/packs/agentik-house/suggestions.yaml" "$sp/.claude/respeak/suggestions.yaml"
out="$(cd "$sp" && bash "$CHECK")"; rc=$?
check "n20: with the project's suggestions.yaml, still a pass (exit 0)" 0 "$rc"
check_out "...its candidate under the pass line" '         \[ledger_idiom\] parked behind: "The hotfix is parked behind the release manager."' "$out"
out="$(cd "$sp/docs" && bash "$CHECK" held.md)"; rc=$?
check_out "n20: the same from a folder below the project" 'parked behind: "The hotfix' "$out"
out="$(cd "$proj" && bash "$CHECK" describe --json)"; rc=$?
check "ux15: describe --json exits 0" 0 "$rc"
check_out "ux15: describe --json names tool" '"tool": "respeak-check"' "$out"
out="$(bash "$CHECK" --help)"; rc=$?
check "--help exits 0" 0 "$rc"
check_out "--help prints the header to the exit-code paragraph's end" 'per-file counts do not add up to the files named' "$out"

echo; echo "$pass passed, $fail failed"; [ "$fail" -eq 0 ]
