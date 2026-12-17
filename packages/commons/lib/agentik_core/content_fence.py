"""Three-plane write fence, Draft 155 instruction-file check, and foreground check for `role: content`.

Standard library only (Python 3.9+). Provides:
- Deepest-existing-parent `os.path.realpath` path normalization (`resolve_deepest_existing`,
  `normalize_repo_path`) preventing symlink and `..` escapes even on non-existent target tails.
- Segment-aware `**` globbing (`glob_match`) where `*`/`?`/`[...]` stay inside one segment and
  a `**` segment matches zero or more path segments.
- `ContentFence`: 3-plane precedence:
    Plane 1 (edit-gated/governance paths) > Plane 2 (`protect_design`) > Plane 3 (`allow_write`).
- Read-only shell validator detection (`is_readonly_validator`) and live git diff/status screening
  (`screen_git_changes`) refusing shell-written governance or design edits.
- Draft 155 `validate_instruction_files(repo_root)`: `CLAUDE.md`/`AGENTS.md` must be regular files
  by `lstat`, except `AGENTS.md` may symlink to `CLAUDE.md` only when `role == "content"`, neither
  the ledger file nor the ledger folder exists (case-insensitive),
  `readlink("AGENTS.md") == "CLAUDE.md"`, and exact-case `CLAUDE.md` is in `os.listdir()` and is
  a regular file by `lstat`.
- `run_foreground_check(repo_root, cmd, timeout_sec=120)`: runs bounded in the foreground with
  0 detached worktrees created.
"""

from __future__ import annotations

import dataclasses
import fnmatch
import hashlib
import math
import os
import re
import shlex
import signal
import stat
import subprocess
import time
import unicodedata
from typing import Dict, FrozenSet, Iterable, List, Mapping, Optional, Sequence, Tuple, Union

from . import repo_config
from . import settle

# The index's mode of a gitlink, as settle names it (R10: one predicate, one constant).
_GITLINK_MODE = settle.GITLINK

EDIT_GATES_CAP = 64 * 1024
DEFAULT_TIMEOUT_SEC = repo_config.CONTENT_TIMEOUT_DEFAULT
MAX_TIMEOUT_SEC = repo_config.CONTENT_TIMEOUT_MAX

# A git directory, a `.git` file and `.gitmodules` are plane 1 at any depth: git runs the
# programs a nested configuration names (`core.fsmonitor`, a diff driver) for a gitlink.
DEFAULT_GOVERNANCE_PATTERNS = (
    ".git",
    ".git/**",
    "**/.git",
    "**/.git/**",
    "**/.gitmodules",
    ".claude/edit-gates",
    ".claude/agentik/config.yaml",
    "CLAUDE.md",
    "AGENTS.md",
)

_GIT_ENV_STRIP = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_NAMESPACE",
    "GIT_REPLACE_REF_BASE",
    "GIT_SHALLOW_FILE",
)

_SYSTEM_BIN_DIRS = frozenset({
    "/bin",
    "/usr/bin",
    "/usr/local/bin",
    "/opt/homebrew/bin",
})

_PC_CASE_SENSITIVE = 11
_SHELL_SPLIT_RE = re.compile(r"(\|\||&&|[|;])")
_LEDGER_DIR = "decision" + "s"
_LEDGER_NAMES = frozenset({_LEDGER_DIR, _LEDGER_DIR + ".md"})


def _clean_git_env(env: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    base = os.environ if env is None else env
    return {k: v for k, v in base.items() if k not in _GIT_ENV_STRIP}


# The owner's design lock (row s3-content-external-postures-3, R8): every git command the fence
# runs itself names no program a repository's configuration could set. `--no-optional-locks`
# keeps a read from rewriting the index; the two `-c` pairs reach a nested repository too, since
# git passes them to its children; a subcommand that takes them gets `--no-ext-diff` and
# `--ignore-submodules=all`, so git never starts in a gitlink's work tree. R12: no hook runs
# (`core.hooksPath` names no folder; `git diff` refreshing the index fires `post-index-change`),
# and no filter driver: the global attributes file is off. Brief 4 (the sign-off's F1): the
# status and diff probes read attributes from HEAD's tree (`GIT_ATTR_SOURCE`; the empty tree
# where HEAD is unborn), so git's builtin conversions (`text`, `eol`) hold and a fresh clone's
# racily clean files compare equal, while a `.gitattributes` the session writes is not read; and
# they pass, for every hook and filter driver the configuration names (one read, with includes),
# `hook.<n>.enabled=false` and the driver's programs blanked (`settle.programs_off`), since a
# configuration hook (git 2.54) is not stopped by `core.hooksPath`.
_GIT_PROBE_GLOBAL = (
    "--no-optional-locks",
    "-c", "core.fsmonitor=false",
    "-c", "core.pager=cat",
    "-c", "core.hooksPath=/dev/null",
    "-c", "core.attributesFile=/dev/null",
    "-c", "core.quotePath=false",
)
_GIT_PROBE_SUB_OPTIONS = {
    "status": ("--ignore-submodules=all",),
    "diff": ("--no-ext-diff", "--ignore-submodules=all"),
}
# The empty tree's name in each object format git has: the hash of `tree 0\0`.
_EMPTY_TREE = {
    "sha1": hashlib.sha1(b"tree 0\0").hexdigest(),
    "sha256": hashlib.sha256(b"tree 0\0").hexdigest(),
}


def _git_probe_argv(top: str, sub: str, *args: str, config: Sequence[str] = ()) -> List[str]:
    return ["git", *_GIT_PROBE_GLOBAL, *config, "-C", top, sub,
            *_GIT_PROBE_SUB_OPTIONS.get(sub, ()), *args]


def _run_git_probe(
    top: str, sub: str, *args: str, timeout: float, text: bool = False,
    attr_source: Optional[str] = None, config: Sequence[str] = (),
):
    """The one runner of the fence's own git commands: `git <the lock's options> <config> -C top
    sub ...`, under _clean_git_env(), with no stdin; `attr_source` sets `GIT_ATTR_SOURCE` for the
    call. Raises what subprocess.run raises."""
    env = _clean_git_env()
    if attr_source is not None:
        env["GIT_ATTR_SOURCE"] = attr_source
    return subprocess.run(
        _git_probe_argv(top, sub, *args, config=config),
        capture_output=True,
        stdin=subprocess.DEVNULL,
        env=env,
        timeout=timeout,
        text=text,
    )


def _empty_tree(top: str) -> Tuple[Optional[str], Optional[str]]:
    """`(the empty tree's name in top's object format, error)`: read with `git rev-parse
    --show-object-format`; a failed read or an unknown format is the error."""
    try:
        proc = _run_git_probe(top, "rev-parse", "--show-object-format", timeout=15.0)
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"git rev-parse failed: {exc}"
    fmt = proc.stdout.decode("utf-8", errors="replace").strip()
    if proc.returncode != 0 or fmt not in _EMPTY_TREE:
        err = proc.stderr.decode("utf-8", errors="replace").strip() or f"object format {fmt!r}"
        return None, f"git rev-parse failed: {err}"
    return _EMPTY_TREE[fmt], None


def _probe_settings(top: str) -> Tuple[Optional[str], List[str], Optional[str]]:
    """`(attribute source, -c pairs, error)` for the status and diff probes (brief 4, F1): HEAD's
    tree, or the empty tree where HEAD is unborn; and `settle.programs_off` of the hook and filter
    names one `git config --includes` read lists. Any failed read is the error."""
    empty, err = _empty_tree(top)
    if err is not None:
        return None, [], err
    try:
        head = _run_git_probe(top, "rev-parse", "--verify", "--quiet", "HEAD^{tree}", timeout=15.0)
        names = _run_git_probe(top, *settle.PROGRAM_NAMES_ARGS, timeout=15.0)
    except (OSError, subprocess.SubprocessError) as exc:
        return None, [], f"git rev-parse or config failed: {exc}"
    oid = head.stdout.decode("utf-8", errors="replace").strip()
    if head.returncode == 1 and not oid:
        source = empty
    elif head.returncode == 0 and len(oid) == len(empty) and not oid.strip("0123456789abcdef"):
        source = oid
    else:
        return None, [], f"git rev-parse HEAD^{{tree}} failed: exit {head.returncode}"
    if names.returncode not in (0, 1):
        err = names.stderr.decode("utf-8", errors="replace").strip() or f"exit {names.returncode}"
        return None, [], f"git config failed: {err}"
    try:
        off = settle.programs_off(settle.config_names(names.stdout))
    except ValueError as exc:
        return None, [], str(exc)
    return source, off, None


def _volume_folds_case(path: str) -> bool:
    """Return True when the filesystem hosting `path` is case-insensitive."""
    try:
        val = os.pathconf(path, _PC_CASE_SENSITIVE)
        if val in (0, 1):
            return val == 0
    except (OSError, ValueError, AttributeError):
        pass
    return False


def resolve_deepest_existing(path: str) -> str:
    """Resolve `path` using `os.path.realpath` on the deepest existing ancestor.

    `os.path.realpath` resolves every existing component and symlink left-to-right (including
    dangling symlinks and `..` following symlinks), and walking up to the deepest existing
    ancestor ensures non-existent nested tails attach to the canonical parent path.
    """
    resolved = os.path.realpath(path)
    tail: List[str] = []
    cur = resolved
    while cur and cur != os.path.dirname(cur) and not os.path.lexists(cur):
        cur, part = os.path.split(cur)
        if part:
            tail.append(part)
    base = repo_config.disk_case(os.path.realpath(cur)) if cur else resolved
    if tail:
        return os.path.join(base, *reversed(tail))
    return base


def _is_within(child: str, parent: str, fold: bool = False) -> bool:
    c = child.casefold() if fold else child
    p = parent.casefold() if fold else parent
    if c == p:
        return True
    prefix = p.rstrip(os.sep) + os.sep
    return c.startswith(prefix)


def normalize_repo_path(repo_root: str, target_path: str) -> Tuple[str, Optional[str]]:
    """Normalize `target_path` relative to `repo_root` via deepest-existing-parent realpath.

    Returns `(resolved_abs, rel_posix)` where `rel_posix` is the `/`-separated path relative to
    `realpath(repo_root)`, or `None` if `resolved_abs` escapes `repo_root` or equals `repo_root`.
    """
    real_root = repo_config.disk_case(os.path.realpath(repo_root))
    fold = _volume_folds_case(real_root)
    if os.path.isabs(target_path):
        candidate = target_path
    else:
        candidate = os.path.join(real_root, target_path)
    resolved = resolve_deepest_existing(candidate)
    if not _is_within(resolved, real_root, fold=fold):
        return resolved, None
    if (resolved.casefold() if fold else resolved) == (real_root.casefold() if fold else real_root):
        return resolved, None
    rel = resolved[len(real_root.rstrip(os.sep)) + 1:]
    rel_posix = "/".join(p for p in rel.split(os.sep) if p and p != ".")
    return resolved, rel_posix or None


def _lexical_repo_rel(repo_root: str, target_path: str) -> Optional[str]:
    """Return unfollowed repo-relative path if `target_path` stays lexically inside `repo_root`."""
    real_root = repo_config.disk_case(os.path.realpath(repo_root))
    fold = _volume_folds_case(real_root)
    if os.path.isabs(target_path):
        cand = os.path.normpath(target_path)
    else:
        cand = os.path.normpath(os.path.join(real_root, target_path))
    if not _is_within(cand, real_root, fold=fold):
        return None
    if (cand.casefold() if fold else cand) == (real_root.casefold() if fold else real_root):
        return None
    rel = cand[len(real_root.rstrip(os.sep)) + 1:]
    rel_posix = "/".join(p for p in rel.split(os.sep) if p and p != ".")
    return rel_posix or None


def _clean_pattern(pattern: str) -> Optional[Tuple[str, ...]]:
    s = pattern.strip()
    if os.altsep:
        s = s.replace(os.altsep, "/")
    while s.startswith("./"):
        s = s[2:]
    if not s or s.startswith("/") or s.startswith("~"):
        return None
    if s.endswith("/"):
        s = s + "**"
    parts = tuple(p for p in s.split("/") if p)
    if not parts or "." in parts or ".." in parts:
        return None
    return parts


def _match_segments(parts: Tuple[str, ...], pats: Tuple[str, ...]) -> bool:
    memo: Dict[Tuple[int, int], bool] = {}
    n, m = len(parts), len(pats)

    def dp(i: int, j: int) -> bool:
        key = (i, j)
        if key in memo:
            return memo[key]
        if j == m:
            res = i == n
        elif pats[j] == "**":
            res = dp(i, j + 1) or (i < n and dp(i + 1, j))
        elif i == n:
            res = False
        else:
            res = fnmatch.fnmatchcase(parts[i], pats[j]) and dp(i + 1, j + 1)
        memo[key] = res
        return res

    return dp(0, 0)


def glob_match(rel_path: str, pattern: str, *, case_sensitive: bool = True, nfc: bool = False) -> bool:
    """Segment-aware glob matching supporting `**` across 0 or more segments.

    `*`, `?`, and `[...]` match within a single path segment only. A standalone `**` segment
    matches zero or more directory segments. Trailing `/` on `pattern` matches everything under
    that directory. With `nfc` the path and the pattern are put in Unicode NFD before the case
    fold and in NFC after it, so every spelling canonically equal to a name matches.
    """
    pat_parts = _clean_pattern(pattern)
    if pat_parts is None or not rel_path:
        return False
    norm_rel = rel_path.replace(os.altsep, "/") if os.altsep else rel_path
    while norm_rel.startswith("./"):
        norm_rel = norm_rel[2:]
    if not norm_rel or norm_rel.startswith("/"):
        return False
    rel_parts = tuple(p for p in norm_rel.split("/") if p)
    if not rel_parts or "." in rel_parts or ".." in rel_parts:
        return False
    if nfc:
        # NFD before the fold: the fold turns a combining mark (U+0345) into a letter, so a
        # spelling in neither form would otherwise fold apart from the name it equals.
        rel_parts = tuple(unicodedata.normalize("NFD", p) for p in rel_parts)
        pat_parts = tuple(unicodedata.normalize("NFD", p) for p in pat_parts)
    if not case_sensitive:
        rel_parts = tuple(p.casefold() for p in rel_parts)
        pat_parts = tuple(p.casefold() for p in pat_parts)
    if nfc:
        rel_parts = tuple(unicodedata.normalize("NFC", p) for p in rel_parts)
        pat_parts = tuple(unicodedata.normalize("NFC", p) for p in pat_parts)
    return _match_segments(rel_parts, pat_parts)


def _load_edit_gate_patterns(repo_root: str, edit_gates_rel: Optional[str]) -> Tuple[Tuple[str, ...], Optional[str]]:
    """Read active edit-gate patterns from `<repo_root>/.claude/edit-gates` (or `edit_gates_rel`).

    Returns `(patterns, fail_closed_reason)`. If the list file is oversized, unreadable, invalid,
    or a symlink escaping `repo_root`, `fail_closed_reason` is non-None and Plane 1 fails closed.
    """
    real_root = repo_config.disk_case(os.path.realpath(repo_root))
    rel_list = edit_gates_rel or ".claude/edit-gates"
    patterns: List[str] = list(DEFAULT_GOVERNANCE_PATTERNS)
    if rel_list not in patterns:
        patterns.append(rel_list)

    resolved, rel_checked = normalize_repo_path(real_root, rel_list)
    if rel_checked is None:
        return tuple(patterns), f"edit-gates path {rel_list!r} escapes repository root"
    if rel_checked not in patterns:
        patterns.append(rel_checked)
    lex_list = _lexical_repo_rel(real_root, rel_list)
    if lex_list and lex_list not in patterns:
        patterns.append(lex_list)
    if not os.path.lexists(resolved):
        return tuple(patterns), None
    try:
        st = os.stat(resolved)
    except OSError as exc:
        return tuple(patterns), f"cannot stat edit-gates {rel_list!r}: {exc.strerror}"
    if not stat.S_ISREG(st.st_mode):
        return tuple(patterns), f"edit-gates {rel_list!r} is not a regular file"
    try:
        with open(resolved, "rb") as fh:
            raw = fh.read(EDIT_GATES_CAP + 1)
    except OSError as exc:
        return tuple(patterns), f"cannot read edit-gates {rel_list!r}: {exc.strerror}"
    if len(raw) > EDIT_GATES_CAP:
        return tuple(patterns), f"edit-gates {rel_list!r} exceeds {EDIT_GATES_CAP} bytes"
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError:
        return tuple(patterns), f"edit-gates {rel_list!r} is not valid UTF-8"
    for line in decoded.splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            if _clean_pattern(s) is None:
                return tuple(patterns), f"invalid pattern {s!r} in edit-gates {rel_list!r}"
            if s not in patterns:
                patterns.append(s)
    return tuple(patterns), None


@dataclasses.dataclass(frozen=True)
class FenceDecision:
    allowed: bool
    plane: Optional[str]
    rel_path: Optional[str]
    resolved_path: str
    matched_pattern: Optional[str]
    reason: str


@dataclasses.dataclass(frozen=True)
class ScreenResult:
    ok: bool
    checked_paths: Tuple[str, ...]
    violations: Tuple[FenceDecision, ...]


@dataclasses.dataclass(frozen=True)
class InstructionCheckResult:
    ok: bool
    role: Optional[str]
    errors: Tuple[str, ...]
    agents_is_allowed_symlink: bool = False


@dataclasses.dataclass(frozen=True)
class ForegroundCheckResult:
    ok: bool
    returncode: int
    timed_out: bool
    timeout_sec: float
    elapsed_sec: float
    stdout: str
    stderr: str
    worktrees_created: int
    screen: Optional[ScreenResult] = None


class ContentFence:
    """Three-plane write fence for `role: content` repositories.

    Precedence:
      Plane 1: edit-gated / governance paths (always denied; fail-closed on bad gate list)
      Plane 2: `protect_design` globs (denied; beats Plane 3)
      Plane 3: optional non-empty `allow_write` globs (paths outside denied when non-empty)
    """

    def __init__(
        self,
        repo_root: str,
        *,
        edit_gates: Iterable[str] = (),
        protect_design: Iterable[str] = (),
        allow_write: Iterable[str] = (),
        check_timeout_sec: int = DEFAULT_TIMEOUT_SEC,
        edit_gates_fail_closed: Optional[str] = None,
        case_sensitive: Optional[bool] = None,
    ) -> None:
        self.repo_root = repo_config.disk_case(os.path.realpath(repo_root))
        self.case_sensitive = (
            not _volume_folds_case(self.repo_root)
            if case_sensitive is None
            else bool(case_sensitive)
        )
        gate_list = list(DEFAULT_GOVERNANCE_PATTERNS)
        for pat in edit_gates:
            if pat not in gate_list:
                gate_list.append(pat)
        self.edit_gates: Tuple[str, ...] = tuple(gate_list)
        self.protect_design: Tuple[str, ...] = tuple(protect_design)
        self.allow_write: Tuple[str, ...] = tuple(allow_write)
        self.check_timeout_sec: int = int(check_timeout_sec)
        self.edit_gates_fail_closed: Optional[str] = edit_gates_fail_closed

    @classmethod
    def from_repo(cls, repo_root: str) -> "ContentFence":
        rc = repo_config.read(repo_root)
        if rc.role != "content":
            raise ValueError(
                f"ContentFence requires role: content (got {rc.posture!r} at {rc.top})"
            )
        content_cfg = rc.content or {}
        gates, fail_closed = _load_edit_gate_patterns(rc.top, rc.edit_gates)
        return cls(
            rc.top,
            edit_gates=gates,
            protect_design=content_cfg.get("protect_design", ()),
            allow_write=content_cfg.get("allow_write", ()),
            check_timeout_sec=content_cfg.get("check_timeout_sec", DEFAULT_TIMEOUT_SEC),
            edit_gates_fail_closed=fail_closed,
        )

    def _match_any(
        self, candidates: Sequence[str], patterns: Sequence[str], *, nfc: bool = False
    ) -> Optional[str]:
        for pat in patterns:
            for cand in candidates:
                if glob_match(cand, pat, case_sensitive=self.case_sensitive, nfc=nfc):
                    return pat
        return None

    def check_write(self, target_path: str) -> FenceDecision:
        resolved, rel = normalize_repo_path(self.repo_root, target_path)
        if rel is None:
            return FenceDecision(
                allowed=False,
                plane="escape",
                rel_path=None,
                resolved_path=resolved,
                matched_pattern=None,
                reason=f"path {target_path!r} resolves outside repository root {self.repo_root}",
            )

        if self.edit_gates_fail_closed is not None:
            return FenceDecision(
                allowed=False,
                plane="plane1_edit_gates",
                rel_path=rel,
                resolved_path=resolved,
                matched_pattern=None,
                reason=f"plane 1 fail-closed: {self.edit_gates_fail_closed}",
            )

        candidates = [rel]
        lex_rel = _lexical_repo_rel(self.repo_root, target_path)
        if lex_rel and lex_rel not in candidates:
            candidates.append(lex_rel)

        # Plane 1: edit-gated paths
        # Planes 1 and 2 compare in NFC; plane 3 does not, so a form it misses is denied.
        hit1 = self._match_any(candidates, self.edit_gates, nfc=True)
        if hit1 is not None:
            return FenceDecision(
                allowed=False,
                plane="plane1_edit_gates",
                rel_path=rel,
                resolved_path=resolved,
                matched_pattern=hit1,
                reason=f"denied by plane 1 (edit-gates pattern {hit1!r})",
            )

        # Plane 1 too: git's own paths at any depth, by settle's predicate (R10), in the spellings
        # git takes as `.git` or `.gitmodules` on a case-folding volume.
        git_hit = _git_control_hit(candidates)
        if git_hit is not None:
            return FenceDecision(
                allowed=False,
                plane="plane1_edit_gates",
                rel_path=rel,
                resolved_path=resolved,
                matched_pattern=None,
                reason=f"denied by plane 1 ({git_hit[1]!r} is git's own path: {git_hit[0]})",
            )

        # Plane 2: protect_design (beats Plane 3)
        hit2 = self._match_any(candidates, self.protect_design, nfc=True)
        if hit2 is not None:
            return FenceDecision(
                allowed=False,
                plane="plane2_protect_design",
                rel_path=rel,
                resolved_path=resolved,
                matched_pattern=hit2,
                reason=f"denied by plane 2 (protect_design pattern {hit2!r})",
            )

        # Plane 3: optional non-empty allow_write
        if self.allow_write:
            hit3 = self._match_any([rel], self.allow_write)
            if hit3 is None:
                return FenceDecision(
                    allowed=False,
                    plane="plane3_allow_write",
                    rel_path=rel,
                    resolved_path=resolved,
                    matched_pattern=None,
                    reason=f"denied by plane 3 ({rel!r} is outside allow_write)",
                )
            return FenceDecision(
                allowed=True,
                plane=None,
                rel_path=rel,
                resolved_path=resolved,
                matched_pattern=hit3,
                reason=f"allowed by plane 3 (allow_write pattern {hit3!r})",
            )

        return FenceDecision(
            allowed=True,
            plane=None,
            rel_path=rel,
            resolved_path=resolved,
            matched_pattern=None,
            reason="allowed (not blocked by plane 1 or plane 2; allow_write unrestricted)",
        )


def _is_valid_env_name(key: str) -> bool:
    return bool(key) and (key[0].isalpha() or key[0] == "_") and all(c.isalnum() or c == "_" for c in key)


@dataclasses.dataclass(frozen=True)
class _ArgTable:
    """The option words one allowed program, or one git subcommand, accepts.

    `flags` are short letters with no value; `values` are short letters whose value is the rest
    of the word or the next word; `attached` are short letters whose optional value is only the
    rest of the word. A short cluster is split and judged letter by letter. `long_flags` take no
    value, `long_values` take one (`--name=value` or `--name value`), `long_optional` take one
    only as `--name=value` and stand alone without it, `long_eq` take one only as
    `--name=value` and are refused alone; each is matched whole, never by prefix. `words` maps an exact option
    word (no cluster splitting, as `find -name`) to the number of words it consumes after it;
    with `clusters=False` no other word starting with `-` is accepted, `--` included. `numeric` accepts
    `-<digits>`. Operands are bounded by `min_operands` and `max_operands`; where `max_operands`
    is set, every word after the first operand counts as an operand, whatever it begins with. With `one_letter` a
    short option word holds one option letter, with its value attached where the letter takes
    one: a word of two or more option letters is refused. With `next_word=False` no option takes
    the next word as its value: a value letter at a word's end, a `long_values` word without `=`
    and a `words` entry that consumes words each refuse, so every word is judged by itself.
    """

    flags: str = ""
    values: str = ""
    attached: str = ""
    long_flags: FrozenSet[str] = frozenset()
    long_values: FrozenSet[str] = frozenset()
    long_optional: FrozenSet[str] = frozenset()
    long_eq: FrozenSet[str] = frozenset()
    words: Tuple[Tuple[str, int], ...] = ()
    clusters: bool = True
    numeric: bool = False
    min_operands: int = 0
    max_operands: Optional[int] = None
    one_letter: bool = False
    next_word: bool = True


def _longs(names: str) -> FrozenSet[str]:
    return frozenset("--" + n for n in names.split())


def _merge(*tables: _ArgTable, **over: object) -> _ArgTable:
    base = _ArgTable(
        flags="".join(t.flags for t in tables),
        values="".join(t.values for t in tables),
        attached="".join(t.attached for t in tables),
        long_flags=frozenset().union(*(t.long_flags for t in tables)),
        long_values=frozenset().union(*(t.long_values for t in tables)),
        long_optional=frozenset().union(*(t.long_optional for t in tables)),
        long_eq=frozenset().union(*(t.long_eq for t in tables)),
        numeric=any(t.numeric for t in tables),
    )
    return dataclasses.replace(base, **over)


_NUMERIC_OPT_RE = re.compile(r"-[0-9]+")

_TEST_WORDS = tuple(
    (w, 0)
    for w in (
        "-a -b -c -d -e -f -g -h -k -L -n -o -p -r -s -S -t -u -w -x -z -O -G "
        "-eq -ne -lt -le -gt -ge -nt -ot -ef"
    ).split()
)

_FIND_WORDS = tuple(
    [(w, 1) for w in (
        "-name -iname -path -ipath -wholename -iwholename -type -maxdepth -mindepth -newer "
        "-mtime -mmin -atime -amin -ctime -cmin -size -perm -regex -iregex -user -group -links "
        "-inum -samefile -lname -ilname"
    ).split()]
    + [(w, 0) for w in (
        "-empty -print -print0 -prune -not -o -a -and -or -depth -follow -xdev -nouser "
        "-nogroup -true -false -L -H -P -E -x -s -d"
    ).split()]
)

_GREP = _ArgTable(
    flags="rRnilLcvwxEFGHhoqsaIzUZbT",
    values="efABCmdD",
    long_flags=_longs(
        "recursive dereference-recursive line-number ignore-case no-ignore-case "
        "files-with-matches files-without-match count invert-match word-regexp line-regexp "
        "extended-regexp fixed-strings basic-regexp perl-regexp with-filename no-filename "
        "only-matching quiet silent no-messages text null null-data byte-offset line-buffered "
        "initial-tab"
    ),
    long_values=_longs(
        "regexp file after-context before-context context max-count include exclude "
        "exclude-dir exclude-from directories devices binary-files label"
    ),
    long_optional=_longs("color colour"),
)

_SUM = _ArgTable(
    flags="bctwz",
    long_flags=_longs("binary check text tag quiet status strict warn zero ignore-missing"),
)

# The allowed programs. Dropped from the earlier set (they write, run a program of the
# caller's choice, or have no table here): env, date, file, html5validator, linkchecker,
# lychee, markdownlint, vale, xmllint.
_PROGRAM_TABLES: Mapping[str, _ArgTable] = {
    "cat": _ArgTable(
        flags="benstuvAET",
        long_flags=_longs("number number-nonblank squeeze-blank show-all show-ends show-tabs show-nonprinting"),
    ),
    "cmp": _ArgTable(
        flags="lsbhxz",
        values="in",
        long_flags=_longs("verbose silent quiet print-bytes"),
        long_values=_longs("ignore-initial bytes"),
    ),
    "comm": _ArgTable(flags="123iz", long_flags=_longs("check-order nocheck-order")),
    "cut": _ArgTable(
        flags="nswz",
        values="bcfd",
        long_flags=_longs("complement only-delimited zero-terminated"),
        long_values=_longs("bytes characters fields delimiter output-delimiter"),
    ),
    "diff": _ArgTable(
        flags="uaqrNbBiwstTEdpy",
        values="UCxXIL",
        long_flags=_longs(
            "brief recursive new-file unidirectional-new-file text ignore-case ignore-all-space "
            "ignore-space-change ignore-blank-lines ignore-tab-expansion report-identical-files "
            "side-by-side minimal speed-large-files expand-tabs initial-tab suppress-common-lines "
            "show-c-function strip-trailing-cr no-dereference"
        ),
        long_values=_longs("exclude exclude-from label ignore-matching-lines from-file to-file width tabsize"),
        long_optional=_longs("unified context color normal"),
    ),
    "echo": _ArgTable(flags="neE"),
    "egrep": _GREP,
    "false": _ArgTable(),
    "fgrep": _GREP,
    "find": _ArgTable(words=_FIND_WORDS, clusters=False),
    "grep": _GREP,
    "head": _ArgTable(
        flags="qv", values="nc", numeric=True,
        long_flags=_longs("quiet silent verbose"), long_values=_longs("lines bytes"),
    ),
    "jq": _ArgTable(
        flags="rcensSjaMCR",
        long_flags=_longs(
            "raw-output compact-output exit-status null-input slurp sort-keys join-output "
            "ascii-output monochrome-output color-output raw-input tab seq stream"
        ),
        long_values=_longs("indent"),
    ),
    "ls": _ArgTable(
        flags="1@ABCFGHLOPRSTUWabcdefghiklmnopqrstuvwx",
        long_flags=_longs("all almost-all human-readable recursive directory classify reverse"),
        long_optional=_longs("color"),
    ),
    "md5": _ArgTable(flags="qrnp", values="s"),
    "md5sum": _SUM,
    "printf": _ArgTable(),
    "pwd": _ArgTable(flags="LP", max_operands=0),
    "rg": _ArgTable(
        flags="iIlLcvwxFSsuHNoqaUP0",
        values="egtTmABCMEfrj",
        long_flags=_longs(
            "hidden no-ignore no-ignore-vcs files type-list json line-number no-line-number "
            "ignore-case smart-case case-sensitive fixed-strings word-regexp line-regexp "
            "invert-match count count-matches files-with-matches files-without-match "
            "no-filename with-filename only-matching quiet follow multiline no-heading heading "
            "vimgrep null text trim stats sort-files no-messages column byte-offset"
        ),
        long_values=_longs(
            "glob iglob type type-not max-count after-context before-context context regexp "
            "max-depth sort sortr max-columns threads encoding replace max-filesize file"
        ),
        long_optional=_longs("color"),
    ),
    "sha256sum": _SUM,
    "shasum": _ArgTable(
        flags="bctUp0w",
        values="a",
        long_flags=_longs("binary check text tag status warn quiet strict"),
        long_values=_longs("algorithm"),
    ),
    "sort": _ArgTable(
        flags="bdfgiMnrRsuVcChmz",
        values="ktS",
        long_flags=_longs(
            "ignore-leading-blanks dictionary-order ignore-case general-numeric-sort "
            "ignore-nonprinting month-sort numeric-sort reverse random-sort stable unique "
            "version-sort human-numeric-sort merge zero-terminated"
        ),
        long_values=_longs("key field-separator buffer-size"),
        long_optional=_longs("check"),
    ),
    "stat": _ArgTable(
        flags="FLnqrslx",
        values="ftc",
        long_flags=_longs("dereference file-system terse"),
        long_values=_longs("format printf"),
    ),
    "tail": _ArgTable(
        flags="qrv", values="nc", numeric=True,
        long_flags=_longs("quiet silent verbose"), long_values=_longs("lines bytes"),
    ),
    "test": _ArgTable(words=_TEST_WORDS, clusters=False),
    "tr": _ArgTable(flags="cdsCu", long_flags=_longs("complement delete squeeze-repeats truncate-set1")),
    "true": _ArgTable(),
    "uname": _ArgTable(
        flags="amnoprsv",
        long_flags=_longs(
            "all kernel-name nodename kernel-release kernel-version machine processor "
            "hardware-platform operating-system"
        ),
        max_operands=0,
    ),
    "uniq": _ArgTable(
        flags="cdiuDz",
        values="fs",
        long_flags=_longs("count repeated ignore-case unique zero-terminated"),
        long_values=_longs("skip-fields skip-chars check-chars"),
        long_optional=_longs("all-repeated group"),
        max_operands=1,
    ),
    "wc": _ArgTable(flags="clmwL", long_flags=_longs("bytes lines chars words max-line-length")),
    "which": _ArgTable(flags="as"),
    "[": _ArgTable(words=_TEST_WORDS, clusters=False),
}

# R9 (row s3-content-external-postures-3, the owner's design lock): git is judged against a closed
# template per subcommand, never an open option table. A template names exact option words, each
# `--name=` that takes a value with the value's shape, and the few options that take the next
# word, whose shape is digits or a line range, so that word can never be an option itself. No
# prefix of a long option, no cluster of short ones, no short option with its value attached
# (`-U5`, `-n3`) and no `-<n>` is taken. An option a template does not name is refused, whatever
# git would do with it; write containment stays the worker sandbox's `denyWrite` and settle's.
_COUNT = r"[0-9]{1,9}"
_SIGNED = r"-?[0-9]{1,9}"
_ANY = r"(?s).*"
_PLAIN = r"[^\x00-\x1f]*"


def _words(text: str) -> FrozenSet[str]:
    return frozenset(text.split())


@dataclasses.dataclass(frozen=True)
class _GitTemplate:
    """A git subcommand's closed grammar: `flags` are exact words; `eq` maps an option name to
    the shape (a regular expression, matched whole) of the value it takes as `--name=value`;
    `next` maps an option word to the shape of the one next word it takes. Operands are words
    not starting with `-`, and every word after `--`; where `max_operands` is set, every word
    after the first operand counts as one."""

    flags: FrozenSet[str] = frozenset()
    eq: Mapping[str, str] = dataclasses.field(default_factory=dict)
    next: Mapping[str, str] = dataclasses.field(default_factory=dict)
    min_operands: int = 0
    max_operands: Optional[int] = None


def _template(*parts: _GitTemplate, **over: object) -> _GitTemplate:
    eq: Dict[str, str] = {}
    nxt: Dict[str, str] = {}
    for p in parts:
        eq.update(p.eq)
        nxt.update(p.next)
    base = _GitTemplate(
        flags=frozenset().union(*(p.flags for p in parts)), eq=eq, next=nxt,
    )
    return dataclasses.replace(base, **over)


_GIT_GLOBAL_FLAGS = _words(
    "-P --no-pager --no-optional-locks --literal-pathspecs --glob-pathspecs --noglob-pathspecs "
    "--icase-pathspecs --no-replace-objects"
)

# The diff machinery `diff`, `log`, `show` and `rev-list` share. No `--output`, `--ext-diff`,
# `--textconv` or `--submodule`: each writes a file or starts a program.
_GIT_DIFF_T = _GitTemplate(
    flags=_words(
        "-p --patch -s --no-patch --raw --patch-with-raw --patch-with-stat --stat --numstat "
        "--shortstat --summary --compact-summary --name-only --name-status --full-index --binary "
        "--no-color --color --text -a -R -w -b --ignore-all-space --ignore-space-change "
        "--ignore-space-at-eol --ignore-cr-at-eol --ignore-blank-lines --minimal --patience "
        "--histogram --no-renames -M --find-renames -C --find-copies --no-ext-diff --no-textconv "
        "--no-prefix --function-context -W --exit-code --quiet --check --word-diff --color-words "
        "--relative --ignore-submodules=all -z --abbrev"
    ),
    eq={
        "--stat": r"[0-9]{1,6}(,[0-9]{1,6}){0,2}",
        "--unified": _COUNT,
        "--diff-filter": r"[ACDMRTUXBacdmrtuxb*]{1,20}",
        "--abbrev": _COUNT,
        "--color": r"always|never|auto",
        "--word-diff": r"plain|color|porcelain|none",
        "--diff-algorithm": r"default|myers|minimal|patience|histogram",
        "--find-renames": r"[0-9]{1,3}%?",
        "--find-copies": r"[0-9]{1,3}%?",
        "--relative": _PLAIN,
        "--src-prefix": _PLAIN,
        "--dst-prefix": _PLAIN,
    },
)

# The revision walk of `log`, `show`, `rev-list` and `shortlog`.
_GIT_REVS_T = _GitTemplate(
    flags=_words(
        "--all --branches --tags --remotes --first-parent --merges --no-merges --reverse "
        "--topo-order --date-order --author-date-order --no-walk --left-right --boundary "
        "--ancestry-path --full-history --simplify-by-decoration --all-match --invert-grep -i "
        "--regexp-ignore-case -E --extended-regexp -F --fixed-strings --basic-regexp --cherry-pick "
        "--cherry-mark --left-only --right-only --cherry --dense --sparse"
    ),
    eq={
        "--max-count": _COUNT, "--skip": _COUNT, "--min-parents": _COUNT,
        "--max-parents": _COUNT, "--since": _PLAIN, "--until": _PLAIN, "--after": _PLAIN,
        "--before": _PLAIN, "--author": _PLAIN, "--committer": _PLAIN, "--grep": _PLAIN,
    },
)

_GIT_LOG_T = _template(
    _GIT_DIFF_T,
    _GIT_REVS_T,
    _GitTemplate(
        flags=_words(
            "--oneline --graph --decorate --no-decorate --follow --abbrev-commit "
            "--no-abbrev-commit --source --use-mailmap --parents --children --pretty --log-size "
            "--date-order"
        ),
        eq={
            "--format": _PLAIN, "--pretty": _PLAIN, "--date": _PLAIN,
            "--decorate": r"short|full|auto|no",
        },
        next={"-n": _COUNT},
    ),
)

_GIT_TEMPLATES: Mapping[str, _GitTemplate] = {
    "blame": _GitTemplate(
        flags=_words(
            "-l -t -s -e -w -n -f -p -c -b -M -C --porcelain --line-porcelain --incremental --root "
            "--show-stats --show-name --show-number --show-email --minimal"
        ),
        eq={"--date": _PLAIN, "--abbrev": _COUNT},
        next={"-L": r"[0-9]{1,9}(,[+-]?[0-9]{1,9})?"},
    ),
    "branch": _GitTemplate(
        flags=_words(
            "--list -l -v --verbose -a --all -r --remotes --show-current -i --ignore-case "
            "--no-color --no-abbrev --omit-empty --merged --no-merged --contains --no-contains"
        ),
        eq={"--sort": _PLAIN, "--format": _PLAIN, "--points-at": _PLAIN, "--abbrev": _COUNT,
            "--color": r"always|never|auto"},
        max_operands=0,
    ),
    "cat-file": _GitTemplate(
        flags=_words(
            "-t -s -e -p --batch --batch-check --batch-all-objects --follow-symlinks --buffer "
            "--unordered"
        ),
        eq={"--batch": _PLAIN, "--batch-check": _PLAIN},
    ),
    "check-attr": _GitTemplate(flags=_words("-a --all --stdin -z --cached"), eq={"--source": _PLAIN}),
    "check-ignore": _GitTemplate(
        flags=_words("-q --quiet -v --verbose -n --non-matching --stdin -z --no-index"),
    ),
    "describe": _GitTemplate(
        flags=_words("--tags --all --long --always --exact-match --contains --first-parent --abbrev"),
        eq={"--match": _PLAIN, "--exclude": _PLAIN, "--candidates": _COUNT, "--abbrev": _COUNT},
    ),
    "diff": _template(_GIT_DIFF_T, _GitTemplate(flags=_words("--cached --staged --merge-base --no-index"))),
    "for-each-ref": _GitTemplate(
        flags=_words(
            "--shell --perl --python --tcl --ignore-case --omit-empty --merged --no-merged "
            "--contains --no-contains"
        ),
        eq={"--format": _PLAIN, "--sort": _PLAIN, "--count": _COUNT, "--points-at": _PLAIN,
            "--merged": _PLAIN, "--no-merged": _PLAIN, "--contains": _PLAIN,
            "--no-contains": _PLAIN, "--exclude": _PLAIN, "--color": r"always|never|auto"},
    ),
    "grep": _GitTemplate(
        flags=_words(
            "-n --line-number -i --ignore-case -l --files-with-matches -L --files-without-match "
            "-c --count -v --invert-match -w --word-regexp -h -H -E --extended-regexp -F "
            "--fixed-strings -G --basic-regexp -P --perl-regexp -I -a --text -z --null -q --quiet "
            "-o --only-matching --cached --untracked --no-index --full-name --column --heading "
            "--break --name-only --all-match --and --or --not --no-color --no-textconv -W "
            "--function-context -p --show-function --exclude-standard --no-exclude-standard"
        ),
        eq={"--max-depth": _SIGNED, "--context": _COUNT, "--after-context": _COUNT,
            "--before-context": _COUNT, "--max-count": _COUNT, "--threads": _COUNT,
            "--color": r"always|never|auto"},
        next={"-A": _COUNT, "-B": _COUNT, "-C": _COUNT, "-m": _COUNT},
    ),
    "log": _GIT_LOG_T,
    "ls-files": _GitTemplate(
        flags=_words(
            "-c --cached -d --deleted -m --modified -o --others -i --ignored -s --stage -u "
            "--unmerged -k --killed -t -v -f -z --directory --no-empty-directory --exclude-standard "
            "--full-name --error-unmatch --eol --deduplicate --abbrev"
        ),
        eq={"--exclude": _PLAIN, "--exclude-per-directory": _PLAIN, "--format": _PLAIN,
            "--with-tree": _PLAIN, "--abbrev": _COUNT},
    ),
    "ls-tree": _GitTemplate(
        flags=_words(
            "-d -r -t -l --long -z --name-only --name-status --object-only --full-name --full-tree "
            "--abbrev"
        ),
        eq={"--format": _PLAIN, "--abbrev": _COUNT},
    ),
    "merge-base": _GitTemplate(flags=_words("-a --all --octopus --independent --is-ancestor --fork-point")),
    "name-rev": _GitTemplate(
        flags=_words("--tags --all --name-only --no-undefined --always --annotate-stdin"),
        eq={"--refs": _PLAIN, "--exclude": _PLAIN},
    ),
    "rev-list": _template(_GIT_LOG_T, _GitTemplate(flags=_words("--count --objects --timestamp"))),
    "rev-parse": _GitTemplate(
        flags=_words(
            "-q --quiet --verify --show-toplevel --git-dir --absolute-git-dir --git-common-dir "
            "--is-inside-work-tree --is-bare-repository --is-inside-git-dir "
            "--is-shallow-repository --show-prefix --show-cdup --symbolic --symbolic-full-name "
            "--all --branches --tags --remotes --show-superproject-working-tree --sq --revs-only "
            "--no-revs --flags --no-flags --show-object-format --abbrev-ref --short"
        ),
        eq={"--abbrev-ref": r"strict|loose", "--short": _COUNT,
            "--path-format": r"absolute|relative", "--branches": _PLAIN, "--tags": _PLAIN,
            "--remotes": _PLAIN},
    ),
    # In shortlog `-n` is `--numbered`, `-c` and `--committer` a choice of name; none takes a value.
    "shortlog": _template(
        _GitTemplate(flags=_GIT_REVS_T.flags,
                     eq={k: v for k, v in _GIT_REVS_T.eq.items() if k != "--committer"}),
        _GitTemplate(
            flags=_words("-s --summary -n --numbered -e --email -c --committer"),
            eq={"--group": _PLAIN, "--format": _PLAIN},
        ),
    ),
    "show": _GIT_LOG_T,
    "status": _GitTemplate(
        flags=_words(
            "-s --short -b --branch --long -v --verbose --porcelain -z --null --show-stash "
            "--ahead-behind --no-ahead-behind --renames --no-renames --ignored -u --untracked-files"
        ),
        eq={"--porcelain": r"v1|v2|1|2", "--untracked-files": r"no|normal|all",
            "--ignored": r"traditional|no|matching",
            "--ignore-submodules": r"none|untracked|dirty|all"},
    ),
    "symbolic-ref": _GitTemplate(flags=_words("-q --quiet --short --no-recurse"), min_operands=1, max_operands=1),
    "var": _GitTemplate(flags=_words("-l")),
    "version": _GitTemplate(flags=_words("--build-options"), max_operands=0),
    "worktree list": _GitTemplate(flags=_words("-v --verbose --porcelain -z"), max_operands=0),
}


def _git_fits(t: _GitTemplate, args: Sequence[str]) -> bool:
    """True where every word of `args` is a word `t` names, in its shape."""
    n = len(args)
    i = 0
    operands = 0
    only_operands = False
    while i < n:
        a = args[i]
        if only_operands or not a.startswith("-"):
            operands += 1
            if t.max_operands is not None:
                only_operands = True
            i += 1
            continue
        if a == "--":
            only_operands = True
            i += 1
            continue
        if a in t.flags:
            i += 1
            continue
        if a in t.next:
            if i + 1 >= n or re.fullmatch(t.next[a], args[i + 1]) is None:
                return False
            i += 2
            continue
        name, eq, value = a.partition("=")
        if eq and name in t.eq and re.fullmatch(t.eq[name], value) is not None:
            i += 1
            continue
        return False
    if operands < t.min_operands:
        return False
    return t.max_operands is None or operands <= t.max_operands


def _is_readonly_git(args: Sequence[str]) -> bool:
    i = 0
    while i < len(args) and args[i] in _GIT_GLOBAL_FLAGS:
        i += 1
    if i >= len(args) or args[i].startswith("-"):
        return False
    sub, rest = args[i], list(args[i + 1:])
    if sub == "worktree":
        if not rest or rest[0] != "list":
            return False
        sub, rest = "worktree list", rest[1:]
    t = _GIT_TEMPLATES.get(sub)
    return t is not None and _git_fits(t, rest)


def _scan_args(table: _ArgTable, args: Sequence[str], *, stop_at_operand: bool = False) -> Optional[Tuple[int, int]]:
    """Judge `args` against `table`: `(operand_count, index)` or None where a word is refused.

    With `stop_at_operand` the scan ends at the first operand and `index` is its position."""
    words = dict(table.words)
    n = len(args)
    i = 0
    operands = 0
    only_operands = False
    while i < n:
        a = args[i]
        if only_operands or a == "-" or not a.startswith("-"):
            if stop_at_operand:
                return operands, i
            operands += 1
            # A program that bounds its operands stops reading options at the first one (`uniq`
            # takes the word after its input as its output file): every later word is an operand.
            if table.max_operands is not None:
                only_operands = True
            i += 1
            continue
        if a == "--":
            # A table of exact words (`find`, `test`) reads on after `--`, so it is refused.
            if stop_at_operand or not table.clusters:
                return None
            only_operands = True
            i += 1
            continue
        if a in words:
            if words[a] and not table.next_word:
                return None
            i += 1 + words[a]
            if i > n:
                return None
            continue
        if table.numeric and _NUMERIC_OPT_RE.fullmatch(a):
            i += 1
            continue
        if a.startswith("--"):
            name, eq, _value = a.partition("=")
            if eq:
                if name in table.long_values or name in table.long_optional or name in table.long_eq:
                    i += 1
                    continue
                return None
            if name in table.long_flags or name in table.long_optional:
                i += 1
                continue
            if name in table.long_values:
                if not table.next_word or i + 1 >= n:
                    return None
                i += 2
                continue
            return None
        if not table.clusters:
            return None
        if table.one_letter and len(a) > 2 and a[1] in table.flags:
            return None
        step = 1
        for j in range(1, len(a)):
            ch = a[j]
            if ch in table.flags:
                continue
            if ch in table.attached:
                break
            if ch in table.values:
                if j + 1 == len(a):
                    if not table.next_word or i + 1 >= n:
                        return None
                    step = 2
                break
            return None
        i += step
    return operands, i


def _args_fit(table: _ArgTable, args: Sequence[str]) -> bool:
    res = _scan_args(table, args)
    if res is None:
        return False
    operands = res[0]
    if operands < table.min_operands:
        return False
    return table.max_operands is None or operands <= table.max_operands


def _is_readonly_simple_argv(argv: Sequence[str]) -> bool:
    """One simple command judged against the allow list: its program, then each word."""
    if not argv:
        return False
    raw_prog = argv[0]
    if not raw_prog:
        return False
    # An environment assignment before a command is refused (`NAME=value cmd`).
    if "=" in raw_prog and _is_valid_env_name(raw_prog.split("=", 1)[0]):
        return False
    if "/" in raw_prog or (os.altsep and os.altsep in raw_prog):
        if os.path.dirname(raw_prog) not in _SYSTEM_BIN_DIRS:
            return False
    prog = os.path.basename(raw_prog)
    args = list(argv[1:])

    if prog == "command":
        return len(args) == 2 and args[0] in ("-v", "-V") and bool(args[1]) and not args[1].startswith("-")

    if prog == "git":
        return _is_readonly_git(args)

    table = _PROGRAM_TABLES.get(prog)
    return table is not None and _args_fit(table, args)


_SEPARATORS = frozenset({"|", "||", "&&", ";"})
_OPERATOR_CHARS = "|&;<>()"
_EXPANDING_CHARS = frozenset("*?[{~$")


def _expands_in_sh(text: str) -> bool:
    """True where `/bin/sh` would expand a word of `text`: `*`, `?`, `[`, `{` or `~` outside
    quotes, or `$` outside single quotes, a backslash before it or not. A backslash outside
    single quotes takes the next character as a plain one, as the shell does."""
    quote = ""
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if quote == "'":
            if ch == "'":
                quote = ""
        elif ch == "\\":
            # Inside double quotes `/bin/sh` removes a backslash before `$` and the reader keeps
            # it, so the word judged would not be the word run.
            if quote == '"' and i + 1 < n and text[i + 1] == "$":
                return True
            i += 1
        elif quote == '"':
            if ch == '"':
                quote = ""
            elif ch == "$":
                return True
        elif ch in "'\"":
            quote = ch
        elif ch in _EXPANDING_CHARS:
            return True
        i += 1
    return False


_SEPARATOR_CHARS = frozenset("|&;")
_SH_BLANKS = " \t\n"


def _separator_in_a_word(text: str) -> bool:
    """True where `|`, `&` or `;` stands inside quotes or after a backslash: `/bin/sh` reads it as
    a plain character of a word, where the reader would split on it."""
    quote = ""
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if quote == "'":
            if ch == "'":
                quote = ""
            elif ch in _SEPARATOR_CHARS:
                return True
        elif ch == "\\":
            i += 1
            if i < n and text[i] in _SEPARATOR_CHARS:
                return True
        elif quote == '"':
            if ch == '"':
                quote = ""
            elif ch in _SEPARATOR_CHARS:
                return True
        elif ch in "'\"":
            quote = ch
        i += 1
    return False


def is_readonly_validator(cmd: Union[str, Sequence[str]]) -> bool:
    """Return True if `cmd` is a read-only shell validator with no output redirections or writes.

    A string is judged as `/bin/sh` would run it, or refused: `#` is a plain character, a word
    the shell would expand (a glob, a brace list, `~`, a `$`) refuses the string, and so does an
    operator other than the separators `|`, `||`, `&&` and `;`, and a `|`, `&` or `;` inside quotes
    or after a backslash. The string is trimmed of spaces, tabs and newlines alone; any other
    white-space character in it refuses it."""
    if isinstance(cmd, (list, tuple)):
        return _is_readonly_simple_argv([str(x) for x in cmd])
    if not isinstance(cmd, str):
        return False
    # `/bin/sh` splits on space, tab and newline alone: any other white space is part of a word.
    text = cmd.strip(_SH_BLANKS)
    if not text or any(ch.isspace() and ch not in _SH_BLANKS for ch in text):
        return False
    if any( bad in text for bad in ("`", "$(", "${", "<(", ">(", "\n", "\r") ):
        return False
    if _expands_in_sh(text) or _separator_in_a_word(text):
        return False
    try:
        lexer = shlex.shlex(text, posix=True, punctuation_chars=_OPERATOR_CHARS)
        lexer.whitespace_split = True
        lexer.commenters = ""
        tokens = list(lexer)
    except ValueError:
        return False
    if not tokens:
        return False

    segments: List[List[str]] = []
    cur: List[str] = []
    for tok in tokens:
        if tok in _SEPARATORS:
            if not cur:
                return False
            segments.append(cur)
            cur = []
            continue
        if any(ch in tok for ch in "<>()") or (tok and all(ch in _OPERATOR_CHARS for ch in tok)):
            return False
        cur.append(tok)
    if not cur:
        return False
    segments.append(cur)
    return all(_is_readonly_simple_argv(seg) for seg in segments)


def _git_changed_paths(repo_root: str) -> Tuple[List[str], Optional[str]]:
    """Return `(paths, git_error)` for live uncached modified, staged, or untracked paths, as
    `_git_changed_entries` reads them."""
    paths, _not_worktree_alone, err = _git_changed_entries(repo_root)
    return paths, err


def _git_changed_entries(repo_root: str) -> Tuple[List[str], FrozenSet[str], Optional[str]]:
    """Return `(paths, worktree_alone, git_error)` for live uncached modified, staged, or
    untracked paths; `worktree_alone` holds each path whose status line is ` M`: a tracked path
    whose index entry equals HEAD's, changed in the work tree alone. It is an allowlist (brief 6,
    F1): every other form (staged, removed, untracked, intent-to-add ` A`, unmerged, a type
    change) is left out, so the screen never excuses it. A
    gitlink's own work tree is not entered (`--ignore-submodules=all`, R8); a gitlink staged is
    named by the snapshot's index read. Both reads take their attributes from HEAD's tree with
    every configured filter driver blanked and hook off (`_probe_settings`), so no program runs
    (R12), a `text`/`eol` file compares as git converts it, and a file a filter normalizes is
    compared as its bytes stand. Where a setting cannot be read the screen fails closed."""
    paths: List[str] = []
    seen = set()

    def _add(p: str) -> None:
        if p and p not in seen:
            seen.add(p)
            paths.append(p)

    worktree_alone = set()
    source, off, err = _probe_settings(repo_root)
    if err is not None:
        return [], frozenset(), err

    # Working tree & untracked via git status --porcelain=v1 -z
    try:
        proc = _run_git_probe(
            repo_root, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames",
            timeout=15.0, attr_source=source, config=off,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return [], frozenset(), f"git status failed: {exc}"
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip() or f"exit {proc.returncode}"
        return [], frozenset(), f"git status failed: {err}"
    for entry in proc.stdout.decode("utf-8", errors="replace").split("\0"):
        if len(entry) > 3:
            _add(entry[3:])
            if entry[:2] == " M":
                worktree_alone.add(entry[3:])

    # Diff against HEAD (if HEAD exists; unborn HEAD returns non-zero while status above succeeded)
    try:
        diff_proc = _run_git_probe(
            repo_root, "diff", "--name-only", "--no-renames", "-z", "HEAD", timeout=15.0,
            attr_source=source, config=off,
        )
    except (OSError, subprocess.SubprocessError):
        diff_proc = None
    if diff_proc is not None and diff_proc.returncode == 0:
        for p in diff_proc.stdout.decode("utf-8", errors="replace").split("\0"):
            _add(p)

    return sorted(paths), frozenset(worktree_alone), None


_StatRecord = Tuple[object, ...]

# Files of the git directory that git itself rewrites on a read (`git status` refreshes the
# index) or that hold only history and content (`objects/`, `logs/`), left out of the snapshot.
_GIT_DIR_SKIP_DIRS = frozenset({"objects", "logs"})


@dataclasses.dataclass(frozen=True)
class ProtectedSnapshot:
    """Stat records, taken before a command, of the paths planes 1 and 2 match and of the git
    directory's files, and the index's gitlinks. Keys of `tree` are `/`-separated paths below
    the top; a nested `.git` entry is one of them. Keys of `git_files` are such paths where the
    git directory is below the top, else absolute paths; they hold the top's git directory and
    every nested `.git` directory's files alike. `gitlinks` holds the paths below the top that
    the index holds with mode 160000, or None where reading them failed. `unlisted` holds the
    folders, keyed as `git_files` is, that a walk could not list (brief 4, points B1) or in which
    it could not `lstat` a name it listed (brief 5, F2)."""

    top: str
    tree: Mapping[str, _StatRecord]
    git_files: Mapping[str, _StatRecord]
    gitlinks: Optional[FrozenSet[str]]
    unlisted: FrozenSet[str] = frozenset()


def _stat_record(path: str) -> Optional[_StatRecord]:
    try:
        st = os.lstat(path)
    except OSError:
        return None
    if stat.S_ISLNK(st.st_mode):
        try:
            return ("link", os.readlink(path))
        except OSError:
            return ("link", None)
    if stat.S_ISDIR(st.st_mode):
        kind = "dir"
    elif stat.S_ISREG(st.st_mode):
        kind = "file"
    else:
        kind = "other"
    # The change time too: a process can put the mtime back, never the ctime.
    return (kind, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino)


def _git_control_hit(candidates: Sequence[str]) -> Optional[Tuple[str, str]]:
    """(settle's reason, the candidate) for the first candidate settle.git_control_path names."""
    for cand in candidates:
        reason = settle.git_control_path(cand)
        if reason:
            return reason, cand
    return None


def _protected_plane(fence: ContentFence, rel: str) -> Optional[Tuple[str, Optional[str]]]:
    hit1 = fence._match_any([rel], fence.edit_gates, nfc=True)
    if hit1 is not None:
        return "plane1_edit_gates", hit1
    if _git_control_hit([rel]) is not None:
        return "plane1_edit_gates", None
    hit2 = fence._match_any([rel], fence.protect_design, nfc=True)
    if hit2 is not None:
        return "plane2_protect_design", hit2
    return None


def _git_dirs(top: str) -> List[str]:
    try:
        proc = _run_git_probe(top, "rev-parse", "--absolute-git-dir", "--git-common-dir", timeout=15.0)
    except (OSError, subprocess.SubprocessError):
        return []
    if proc.returncode != 0:
        return []
    dirs: List[str] = []
    for line in proc.stdout.decode("utf-8", errors="replace").splitlines():
        if not line:
            continue
        path = line if os.path.isabs(line) else os.path.join(top, line)
        real = os.path.realpath(path)
        if real not in dirs:
            dirs.append(real)
    return dirs


def _git_file_key(top: str, path: str) -> str:
    if _is_within(path, top) and path != top:
        return "/".join(p for p in path[len(top.rstrip(os.sep)) + 1:].split(os.sep) if p)
    return path


def _unlisted_into(top: str, unlisted: Optional[set]):
    """An `os.walk` onerror that keeps, by `_git_file_key`, the folder it could not list."""
    def _onerror(exc: OSError) -> None:
        if unlisted is not None:
            name = getattr(exc, "filename", None)
            unlisted.add(_git_file_key(top, os.fspath(name)) if name else "?")
    return _onerror


def _listed_record(top: str, dirpath: str, path: str, unlisted: Optional[set]) -> Optional[_StatRecord]:
    """`_stat_record` of a name a walk listed in `dirpath`. Where it cannot be read (a folder
    with its read bit and no search bit lists its names and lets none be `lstat`ed), the folder
    goes into `unlisted`, keyed by `_git_file_key`, and the screen fails closed on it (brief 5,
    F2)."""
    rec = _stat_record(path)
    if rec is None and unlisted is not None:
        unlisted.add(_git_file_key(top, dirpath))
    return rec


def _snapshot_git_dir(
    top: str, base: str, out: Dict[str, _StatRecord], unlisted: Optional[set] = None,
) -> None:
    for dirpath, dirnames, filenames in os.walk(base, onerror=_unlisted_into(top, unlisted)):
        rel_dir = os.path.relpath(dirpath, base)
        parts = [] if rel_dir == os.curdir else rel_dir.split(os.sep)
        at_git_top = not parts or (len(parts) == 2 and parts[0] == "worktrees")
        if at_git_top:
            dirnames[:] = [d for d in dirnames if d not in _GIT_DIR_SKIP_DIRS]
        names = list(filenames) + [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]
        for name in names:
            if name.endswith(".lock") or (at_git_top and name == "index"):
                continue
            path = os.path.join(dirpath, name)
            rec = _listed_record(top, dirpath, path, unlisted)
            if rec is not None:
                out[_git_file_key(top, path)] = rec


def _index_gitlinks(top: str) -> Optional[FrozenSet[str]]:
    """The paths below `top` that the index holds with mode 160000; None where the read fails."""
    try:
        proc = _run_git_probe(top, "ls-files", "--stage", "-z", timeout=15.0)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    links = set()
    for entry in proc.stdout.decode("utf-8", errors="replace").split("\0"):
        if not entry:
            continue
        meta, tab, path = entry.partition("\t")
        if not tab:
            return None
        if meta.split(" ", 1)[0] == _GITLINK_MODE:
            links.add(path)
    return frozenset(links)


def snapshot_protected(repo_root: str, fence: Optional[ContentFence] = None) -> ProtectedSnapshot:
    """Record every path below the top that plane 1 or plane 2 matches (ignored and untracked
    ones included, links not followed, no `.git` directory entered) and every file of the git
    directory and the common directory except `objects/`, `logs/`, `index` and `*.lock`: by
    type, mode, size, `st_mtime_ns`, `st_ctime_ns` and inode, a link by its target text.

    Below the top, each entry named `.git` (compared as plane 1 compares) is a nested git
    directory, `.git` file or link: the entry itself is recorded (a directory by type, mode and
    inode alone, since git rewrites its files on a read), a directory's files by the rules of the
    top's git directory, keyed by their path below the top; a link or file is never followed.
    The index's gitlinks (mode 160000) are recorded by path, read with `git ls-files --stage`.
    A folder either walk cannot list is recorded in `unlisted`, never skipped (brief 4, points
    B1): a git directory below it would be unseen, so the screen fails closed on it. So is a
    folder holding a name the walk lists and cannot `lstat` (a folder readable but not
    searchable; brief 5, F2)."""
    active_fence = ContentFence.from_repo(repo_root) if fence is None else fence
    top = active_fence.repo_root

    def _is_git_name(name: str) -> bool:
        return glob_match(name, ".git", case_sensitive=active_fence.case_sensitive, nfc=True)

    tree: Dict[str, _StatRecord] = {}
    git_files: Dict[str, _StatRecord] = {}
    unlisted: set = set()
    for dirpath, dirnames, filenames in os.walk(top, onerror=_unlisted_into(top, unlisted)):
        names = list(dirnames) + list(filenames)
        nested = dirpath != top
        dirnames[:] = [d for d in dirnames if not _is_git_name(d)]
        if not nested:
            names = list(dirnames) + list(filenames)
            rel_dir = ""
        else:
            rel_dir = "/".join(p for p in os.path.relpath(dirpath, top).split(os.sep) if p)
        for name in names:
            rel = f"{rel_dir}/{name}" if rel_dir else name
            if _protected_plane(active_fence, rel) is None:
                continue
            path = os.path.join(dirpath, name)
            rec = _listed_record(top, dirpath, path, unlisted)
            if rec is None:
                continue
            if nested and _is_git_name(name) and rec[0] == "dir":
                tree[rel] = (rec[0], rec[1], rec[5])
                _snapshot_git_dir(top, path, git_files, unlisted)
            else:
                tree[rel] = rec
    for base in _git_dirs(top):
        _snapshot_git_dir(top, base, git_files, unlisted)
    return ProtectedSnapshot(top=top, tree=tree, git_files=git_files, gitlinks=_index_gitlinks(top),
                             unlisted=frozenset(unlisted))


def _snapshot_changes(
    fence: ContentFence, before: ProtectedSnapshot, after: ProtectedSnapshot
) -> List[FenceDecision]:
    out: List[FenceDecision] = []

    def _how(key: str, old: Mapping[str, _StatRecord], new: Mapping[str, _StatRecord]) -> Optional[str]:
        if key not in old:
            return "added"
        if key not in new:
            return "removed"
        return "changed" if old[key] != new[key] else None

    for key in sorted(set(before.tree) | set(after.tree)):
        how = _how(key, before.tree, after.tree)
        if how is None:
            continue
        hit = _protected_plane(fence, key)
        plane, pat = hit if hit is not None else ("plane1_edit_gates", None)
        out.append(
            FenceDecision(
                allowed=False,
                plane=plane,
                rel_path=key,
                resolved_path=os.path.join(after.top, *key.split("/")),
                matched_pattern=pat,
                reason=f"{key!r} {how} by the command ({plane})",
            )
        )
    for key in sorted(set(before.git_files) | set(after.git_files)):
        how = _how(key, before.git_files, after.git_files)
        if how is None:
            continue
        out.append(
            FenceDecision(
                allowed=False,
                plane="plane1_edit_gates",
                rel_path=key,
                resolved_path=key if os.path.isabs(key) else os.path.join(after.top, *key.split("/")),
                matched_pattern=None,
                reason=f"git directory file {key!r} {how} by the command (plane1_edit_gates)",
            )
        )
    for key in sorted(before.unlisted | after.unlisted):
        out.append(
            FenceDecision(
                allowed=False,
                plane="git_error",
                rel_path=key,
                resolved_path=key if os.path.isabs(key) else os.path.join(after.top, *key.split("/")),
                matched_pattern=None,
                reason=f"folder {key!r} could not be listed, so a git directory below it is unseen",
            )
        )
    if before.gitlinks is None or after.gitlinks is None:
        out.append(
            FenceDecision(
                allowed=False,
                plane="git_error",
                rel_path=None,
                resolved_path=after.top,
                matched_pattern=None,
                reason="the index's gitlinks could not be read (git ls-files --stage)",
            )
        )
    else:
        for key in sorted(after.gitlinks - before.gitlinks):
            out.append(
                FenceDecision(
                    allowed=False,
                    plane="plane1_edit_gates",
                    rel_path=key,
                    resolved_path=os.path.join(after.top, *key.split("/")),
                    matched_pattern=None,
                    reason=f"gitlink {key!r} added to the index by the command (plane1_edit_gates)",
                )
            )
    return out


def _untouched(before: ProtectedSnapshot, after: ProtectedSnapshot, rel: str) -> bool:
    """True where the snapshot before the command recorded `rel` and the one after holds the same
    stat record (brief 4, F1): the command did not touch it. A file a filter driver normalizes is
    listed by the probes whenever its bytes differ from its blob, which the screen cannot judge
    without running the filter (R12); untouched, it is excused."""
    old = before.tree.get(rel)
    return old is not None and after.tree.get(rel) == old


def screen_git_changes(
    repo_root: str,
    fence: Optional[ContentFence] = None,
    *,
    before: Optional[ProtectedSnapshot] = None,
) -> ScreenResult:
    """Screen a command's changes against the 3-plane `ContentFence`.

    Catches any shell-written edit to Plane 1 (governance/edit-gates), Plane 2 (`protect_design`),
    or paths outside Plane 3 (`allow_write`). Fails closed if `git status` fails.

    With `before` (a `snapshot_protected` taken before the command), each plane 1 or plane 2
    path and each git directory file added, removed or changed since then is refused too, so a
    commit inside the command, a skip-worktree bit, an ignored path and a write below `.git/`
    are seen; a nested `.git` directory, file or link and a nested git directory's files are
    plane 1 paths the same way, and each gitlink (mode 160000) the index holds after the command
    and did not hold before is a plane 1 violation naming its path. Where the index's gitlinks
    cannot be read the screen fails closed with a `git_error` violation. A gitlink removed or
    moved to another commit is not named by that rule. With `before`, a path the probes list
    whose stat record before the command equals its record after is excused (a filtered file's
    bytes differ from its blob without any change; brief 4, F1), but only where its status line
    is ` M`, a tracked path changed in the work tree alone: every other form (a blob staged, the
    path unstaged, its mode flipped, an untracked path, an intent-to-add entry ` A`) is never
    excused, by this check or a later one (briefs 5 and 6, F1); a path the snapshot does not
    record (outside planes 1 and 2) is judged by `check_write` alone. With `before=None` the
    screen sees only what `git status` and `git diff HEAD` list.
    """
    active_fence = ContentFence.from_repo(repo_root) if fence is None else fence
    snap_violations: List[FenceDecision] = []
    after: Optional[ProtectedSnapshot] = None
    if before is not None:
        after = snapshot_protected(active_fence.repo_root, active_fence)
        snap_violations = _snapshot_changes(active_fence, before, after)
    changed, worktree_alone, git_err = _git_changed_entries(active_fence.repo_root)
    if git_err is not None:
        return ScreenResult(
            ok=False,
            checked_paths=(),
            violations=(
                FenceDecision(
                    allowed=False,
                    plane="git_error",
                    rel_path=None,
                    resolved_path=active_fence.repo_root,
                    matched_pattern=None,
                    reason=git_err,
                ),
            )
            + tuple(snap_violations),
        )
    violations: List[FenceDecision] = []
    for rel in changed:
        if (before is not None and after is not None and rel in worktree_alone
                and _untouched(before, after, rel)):
            continue
        decision = active_fence.check_write(rel)
        if not decision.allowed:
            violations.append(decision)
    named = {v.rel_path for v in violations}
    checked = list(changed)
    for v in snap_violations:
        if v.rel_path not in named:
            named.add(v.rel_path)
            violations.append(v)
        if v.rel_path not in checked:
            checked.append(v.rel_path)
    return ScreenResult(
        ok=len(violations) == 0,
        checked_paths=tuple(checked),
        violations=tuple(violations),
    )


def validate_instruction_files(repo_root: str) -> InstructionCheckResult:
    """Validate `CLAUDE.md` and `AGENTS.md` per Draft ADR 155.

    `CLAUDE.md` and `AGENTS.md` must be regular files by `lstat`, with one exception:
    `AGENTS.md` may be a symbolic link where ALL THREE hold:
      1. The repository's role is `content`.
      2. Neither the ledger file nor the ledger folder exists in `repo_root` (case-insensitive).
      3. `os.readlink("AGENTS.md") == "CLAUDE.md"` AND exact-case `"CLAUDE.md"` is an entry of
         `os.listdir(repo_root)` AND is a regular file by `lstat`.
    """
    real_root = repo_config.disk_case(os.path.realpath(repo_root))
    try:
        rc = repo_config.read(real_root)
    except repo_config.RepoConfigError as exc:
        return InstructionCheckResult(ok=False, role=None, errors=(str(exc),))

    try:
        entries = os.listdir(real_root)
    except OSError as exc:
        return InstructionCheckResult(
            ok=False,
            role=rc.role,
            errors=(f"cannot list {real_root}: {exc.strerror}",),
        )

    errors: List[str] = []
    agents_is_allowed_symlink = False

    # Check any CLAUDE.md / AGENTS.md entries (including case variants for symlink refusal)
    claude_exact_present = "CLAUDE.md" in entries
    claude_exact_is_reg = False
    if claude_exact_present:
        try:
            st_c = os.lstat(os.path.join(real_root, "CLAUDE.md"))
        except OSError as exc:
            errors.append(f"cannot lstat CLAUDE.md: {exc.strerror}")
        else:
            if stat.S_ISLNK(st_c.st_mode):
                errors.append("CLAUDE.md must be a regular file, not a symbolic link")
            elif not stat.S_ISREG(st_c.st_mode):
                errors.append("CLAUDE.md must be a regular file")
            else:
                claude_exact_is_reg = True

    for name in sorted(entries):
        cf = name.casefold()
        if (cf == "claude.md" and name != "CLAUDE.md") or (cf == "agents.md" and name != "AGENTS.md"):
            try:
                st = os.lstat(os.path.join(real_root, name))
            except OSError as exc:
                errors.append(f"cannot lstat {name}: {exc.strerror}")
                continue
            if stat.S_ISLNK(st.st_mode):
                errors.append(f"{name} must be a regular file, not a symbolic link")
            elif not stat.S_ISREG(st.st_mode):
                errors.append(f"{name} must be a regular file")

    if "AGENTS.md" in entries:
        agents_path = os.path.join(real_root, "AGENTS.md")
        try:
            st_a = os.lstat(agents_path)
        except OSError as exc:
            errors.append(f"cannot lstat AGENTS.md: {exc.strerror}")
            st_a = None
        if st_a is None:
            pass
        elif stat.S_ISREG(st_a.st_mode):
            pass
        elif stat.S_ISLNK(st_a.st_mode):
            link_reasons: List[str] = []
            if rc.role != "content":
                link_reasons.append(
                    f"repository role is {rc.posture!r}, not 'content'"
                )
            ledger_hits = sorted(
                e for e in entries if e.casefold() in _LEDGER_NAMES
            )
            if ledger_hits:
                link_reasons.append(
                    f"ledger entry present ({', '.join(ledger_hits)})"
                )
            try:
                link_text = os.readlink(agents_path)
            except OSError as exc:
                link_text = ""
                link_reasons.append(f"cannot readlink AGENTS.md: {exc.strerror}")
            if link_text != "CLAUDE.md":
                link_reasons.append(
                    f"AGENTS.md link target is {link_text!r}, expected exact 'CLAUDE.md'"
                )
            if not claude_exact_present:
                link_reasons.append("exact-case 'CLAUDE.md' is absent from directory listing")
            elif not claude_exact_is_reg:
                link_reasons.append("'CLAUDE.md' is not a regular file by lstat")

            if link_reasons:
                errors.append(
                    "AGENTS.md symlink refused: " + "; ".join(link_reasons)
                )
            else:
                agents_is_allowed_symlink = True
        else:
            errors.append("AGENTS.md must be a regular file")

    return InstructionCheckResult(
        ok=len(errors) == 0,
        role=rc.role,
        errors=tuple(errors),
        agents_is_allowed_symlink=agents_is_allowed_symlink,
    )


def _count_worktrees(repo_root: str) -> Optional[int]:
    if not os.path.lexists(os.path.join(repo_root, ".git")):
        return None
    proc = _run_git_probe(repo_root, "worktree", "list", "--porcelain", timeout=10.0, text=True)
    if proc.returncode != 0:
        return None
    return sum(1 for line in proc.stdout.splitlines() if line.startswith("worktree "))


_KILL_GRACE_SEC = 1.0
_PS = "/bin/ps"


def _process_table() -> List[Tuple[int, int, int]]:
    """Return `(pid, ppid, pgid)` rows from `/bin/ps`, or `[]` when it cannot be read."""
    try:
        proc = subprocess.run(
            [_PS, "-A", "-o", "pid=,ppid=,pgid="],
            capture_output=True,
            timeout=5.0,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if proc.returncode != 0:
        return []
    rows: List[Tuple[int, int, int]] = []
    for line in proc.stdout.decode("ascii", errors="replace").splitlines():
        parts = line.split()
        if len(parts) == 3 and all(p.isdigit() for p in parts):
            rows.append((int(parts[0]), int(parts[1]), int(parts[2])))
    return rows


def _command_tree(pid: int, *, include_root: bool) -> List[int]:
    """The command's descendants, followed transitively from `pid` and from its group's members.

    `include_root` is False once the command has been reaped, so a reused pid is never a root;
    the group's members are roots while the group exists, and a pid cannot be reused while a
    group of that id exists.
    """
    rows = _process_table()
    children: Dict[int, List[int]] = {}
    roots: List[int] = [pid] if include_root else []
    for p, pp, pg in rows:
        children.setdefault(pp, []).append(p)
        if pg == pid and p != pid:
            roots.append(p)
    seen = set()
    order: List[int] = []
    stack = list(roots)
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        order.append(cur)
        stack.extend(children.get(cur, ()))
    me = os.getpid()
    return [p for p in order if p > 1 and p != me and (include_root or p != pid)]


def _signal_pids(pids: Iterable[int], sig: int) -> None:
    for p in pids:
        try:
            os.kill(p, sig)
        except OSError:
            pass


def _end_command(pid: int, *, reaped: bool) -> None:
    """End the command's process group and every descendant read from the process table.

    The tree is stopped first, so no member forks while it is read again, then killed.
    """
    try:
        os.killpg(pid, signal.SIGSTOP)
    except OSError:
        pass
    first = _command_tree(pid, include_root=not reaped)
    _signal_pids(first, signal.SIGSTOP)
    second = _command_tree(pid, include_root=not reaped)
    try:
        os.killpg(pid, signal.SIGKILL)
    except OSError:
        pass
    _signal_pids(dict.fromkeys(first + second), signal.SIGKILL)


def run_foreground_check(
    repo_root: str,
    cmd: Union[str, Sequence[str]],
    timeout_sec: float = DEFAULT_TIMEOUT_SEC,
    *,
    env: Optional[Mapping[str, str]] = None,
    screen_after: bool = True,
) -> ForegroundCheckResult:
    """Run a check command in the foreground in `repo_root` with bounded timeout and 0 worktrees.

    The timeout is bounded to `min(timeout_sec, content.check_timeout_sec)` when `repo_root` has
    `role: content` (default `120` seconds, maximum `600` seconds). The command runs in its own
    process group; at the bound and on every return path the group and every descendant read
    from the process table are killed, and after the bound's kill output is read for at most
    `_KILL_GRACE_SEC`. A child that left the group and whose parent has already exited is out of
    reach. In a `role: content` repository the plane 1 and plane 2 paths and the git directory
    are snapshotted before the command and screened after it. Creates zero detached worktrees.
    """
    if (
        isinstance(timeout_sec, bool)
        or not isinstance(timeout_sec, (int, float))
        or not math.isfinite(timeout_sec)
        or timeout_sec <= 0
    ):
        raise ValueError("timeout_sec must be a finite positive number")

    if isinstance(cmd, str):
        if not cmd.strip():
            raise ValueError("cmd must not be empty")
        argv = ["/bin/sh", "-c", cmd]
    else:
        argv = [str(x) for x in cmd]
        if not argv:
            raise ValueError("cmd must not be empty")

    real_root = repo_config.disk_case(os.path.realpath(repo_root))
    cfg_cap = MAX_TIMEOUT_SEC
    fence: Optional[ContentFence] = None
    rc = repo_config.read(real_root)
    if rc.role == "content" and rc.content is not None:
        cfg_cap = int(rc.content.get("check_timeout_sec", DEFAULT_TIMEOUT_SEC))
        fence = ContentFence.from_repo(real_root)

    effective_timeout = min(float(timeout_sec), float(cfg_cap))
    run_env = dict(os.environ if env is None else env)

    before_wt = _count_worktrees(real_root)
    before_snap: Optional[ProtectedSnapshot] = None
    if screen_after and fence is not None and os.path.lexists(os.path.join(real_root, ".git")):
        before_snap = snapshot_protected(real_root, fence)
    t0 = time.monotonic()
    timed_out = False
    stdout_text = ""
    stderr_text = ""
    returncode = 1

    proc = subprocess.Popen(
        argv,
        cwd=real_root,
        env=run_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    out_b: Optional[bytes] = b""
    err_b: Optional[bytes] = b""
    try:
        try:
            out_b, err_b = proc.communicate(timeout=effective_timeout)
            returncode = int(proc.returncode)
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            returncode = 124
            out_b, err_b = exc.stdout, exc.stderr
            _end_command(proc.pid, reaped=False)
            try:
                out_b, err_b = proc.communicate(timeout=_KILL_GRACE_SEC)
            except subprocess.TimeoutExpired as exc2:
                # A process outside the tree still holds a pipe: keep what was read, close
                # the pipes, and reap the command with the same limit.
                out_b, err_b = exc2.stdout, exc2.stderr
                for pipe in (proc.stdout, proc.stderr):
                    try:
                        if pipe is not None:
                            pipe.close()
                    except OSError:
                        pass
                try:
                    proc.wait(timeout=_KILL_GRACE_SEC)
                except subprocess.TimeoutExpired:
                    pass
    finally:
        _end_command(proc.pid, reaped=proc.returncode is not None)
    stdout_text = (out_b or b"").decode("utf-8", errors="replace")
    stderr_text = (err_b or b"").decode("utf-8", errors="replace")

    elapsed = time.monotonic() - t0
    after_wt = _count_worktrees(real_root)
    worktrees_created = 0
    if before_wt is not None and after_wt is not None:
        worktrees_created = max(0, after_wt - before_wt)

    screen: Optional[ScreenResult] = None
    if screen_after and fence is not None and os.path.lexists(os.path.join(real_root, ".git")):
        screen = screen_git_changes(real_root, fence=fence, before=before_snap)

    ok = (
        not timed_out
        and returncode == 0
        and worktrees_created == 0
        and (screen is None or screen.ok)
    )
    return ForegroundCheckResult(
        ok=ok,
        returncode=returncode,
        timed_out=timed_out,
        timeout_sec=effective_timeout,
        elapsed_sec=elapsed,
        stdout=stdout_text,
        stderr=stderr_text,
        worktrees_created=worktrees_created,
        screen=screen,
    )
