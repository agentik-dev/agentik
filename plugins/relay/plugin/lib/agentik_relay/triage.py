"""Mechanical S1-S4 circuit breaker and one-shot JSON-schema triage for Step 4's coordinator
(row s4-prep-circuit-breaker, R1-R2; agentik-zero-token-serve R1.2, R2).

Enforces:
- S1/S2 executable reproducer commands/selectors exiting non-zero in a detached check worktree
  (empty, placeholder, or exit-0 commands raise `TriageError`, exit code 2);
- S3 hardening milestone cap `max(1, (baseline_planned * 20) // 100)` when `baseline_planned > 0`,
  else `0` (admitted findings excluded from the denominator);
- S4 30-day expiration (`2592000` s) scoped to tasks modifying the identical normalized file path;
- Mechanical `is_spec_bound` detection (failed check/holdout, criterion ref, or `<key>:R<n>.<k>`,
  `@spec-N.K`, `R<n>.<k>` patterns) and refusal of any S3/S4 classification or downgrade even when
  triage JSON omits `criterion`;
- Deterministic SHA-256 pre-spawn idempotency digest (`triage_digest`), strict one-shot JSON
  schema parsing (`parse_triage_response`, 60 s timeout constant, `_check_json_depth` for Python
  3.15), and the Round-2 single fresh-context spec-proposal rule (`resolve_round2_spec_unmet`).

Standard library only; Python 3.9 floor.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import inspect
import json
import os
import posixpath
import re
import shlex
import subprocess
from typing import AbstractSet, Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

TRIAGE_EXIT_CODE = 2
ONE_SHOT_TIMEOUT_SEC = 60
S4_EXPIRY_DAYS = 30
S4_EXPIRY_SECONDS = S4_EXPIRY_DAYS * 86400  # 2,592,000 s
S3_CAP_PERCENT = 20
ROUND2_MAX_SPEC_PROPOSALS = 1
MAX_TRIAGE_JSON_BYTES = 65536
MAX_JSON_DEPTH = 64

VALID_LEVELS = frozenset({"S1", "S2", "S3", "S4"})
NON_EXECUTABLE_EXIT_CODES = frozenset({126, 127})

_PLACEHOLDER_EXACT = frozenset({
    "n/a", "na", "none", "null", "nil", "todo", "tbd", "fixme", "placeholder",
    "manual", "manual inspection", "code review", "visual", "visual inspection",
    "see above", "see description", "self-evident", "obvious", "unknown", "pending",
    "-", "--", "...", "?", ":",
    "true", "/bin/true", "/usr/bin/true",
    "false", "/bin/false", "/usr/bin/false",
})
_PLACEHOLDER_PREFIXES = (
    "todo:", "tbd:", "fixme:", "placeholder:", "manual:", "n/a:", "none:",
)
_TRIVIAL_COMMANDS = frozenset({"true", "false", ":"})
_SHELL_META_RE = re.compile(r"[;&|`$><\n\r\x00]")

# Deterministic spec/requirement identifier matcher (R2):
#   <key>:R<n>.<k>   (e.g. agentik-zero-token-serve:R2.2)
#   @spec-N.K        (e.g. @spec-14.3)
#   R<n>.<k>         (e.g. R1.2)
SPEC_ID_RE = re.compile(
    r"(?:(?<![A-Za-z0-9_-])[A-Za-z][A-Za-z0-9_.-]*:R[0-9]+\.[0-9]+\b"
    r"|(?<![A-Za-z0-9_-])@spec-[0-9]+\.[0-9]+\b"
    r"|(?<![A-Za-z0-9_])R[0-9]+\.[0-9]+\b)"
)

_CRITERION_KEYS = (
    "criterion", "criterion_ref", "requirement", "requirement_id", "spec_id", "spec_ref",
)
_CRITERION_LIST_KEYS = ("criteria", "criterion_refs", "spec_refs")
_TEXT_SCAN_KEYS = (
    "finding", "text", "title", "summary", "description", "detail", "details",
    "body", "message", "reason", "evidence", "notes", "origin", "area", "section",
    "owed", "reproducer", "reproducer_cmd", "test_selector", "tags", "labels",
) + _CRITERION_KEYS + _CRITERION_LIST_KEYS

_JSON_TOKEN = re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"|[\[\]{}]')

TRIAGE_RESPONSE_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["level", "summary"],
    "properties": {
        "level": {"type": "string", "enum": ["S1", "S2", "S3", "S4"]},
        "summary": {"type": "string", "minLength": 1},
        "criterion": {"type": ["string", "null"]},
        "reproducer": {
            "oneOf": [
                {"type": "string"},
                {"type": "array", "items": {"type": "string"}},
                {"type": "null"},
            ]
        },
        "path": {"type": ["string", "null"]},
        "spec_bound": {"type": "boolean"},
        "reason": {"type": ["string", "null"]},
        "failed_check": {"type": "boolean"},
        "failed_holdout": {"type": "boolean"},
    },
}
_TRIAGE_ALLOWED_KEYS = frozenset(TRIAGE_RESPONSE_SCHEMA["properties"].keys())

SPEC_PROPOSAL_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["proposal_written", "summary"],
    "properties": {
        "proposal_written": {"type": "boolean"},
        "proposal_id": {"type": ["string", "null"]},
        "summary": {"type": "string", "minLength": 1},
        "contradiction": {"type": ["string", "null"]},
    },
}
_PROPOSAL_ALLOWED_KEYS = frozenset(SPEC_PROPOSAL_SCHEMA["properties"].keys())


class TriageError(ValueError):
    """Refused finding, downgrade, reproducer, or triage JSON response (exit code 2)."""

    def __init__(self, message: str, *, exit_code: int = TRIAGE_EXIT_CODE) -> None:
        super().__init__(message)
        self.exit_code = exit_code


@dataclass(frozen=True)
class Round2Decision:
    """Outcome of evaluating an unmet spec-bound criterion at Round 2 (R2)."""
    state: str
    digest: str
    spawned: bool
    proposal_written: bool
    proposal_id: Optional[str] = None
    reconciled: bool = False


def _has_control_chars(text: str, *, allow_newlines: bool = False) -> bool:
    for ch in text:
        if allow_newlines and ch in ("\n", "\t"):
            continue
        code = ord(ch)
        if (
            code < 0x20
            or code == 0x7F
            or 0x80 <= code <= 0x9F
            or 0xD800 <= code <= 0xDFFF
            or code in (0x2028, 0x2029)
        ):
            return True
    return False


def _check_decoded_json_strings(root: Any) -> None:
    stack: List[Any] = [root]
    while stack:
        cur = stack.pop()
        if isinstance(cur, str):
            if _has_control_chars(cur, allow_newlines=True):
                raise TriageError("triage JSON string contains control or surrogate character")
        elif isinstance(cur, dict):
            for key, val in cur.items():
                if not isinstance(key, str) or _has_control_chars(key):
                    raise TriageError("triage JSON key contains control or surrogate character")
                stack.append(val)
        elif isinstance(cur, list):
            stack.extend(cur)


def _require_non_neg_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise TriageError("%s must be a non-negative int: %r" % (name, value))
    return value


def _require_non_empty_str(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or _has_control_chars(value):
        raise TriageError("%s must be a non-empty printable string: %r" % (name, value))
    return value


def _validate_level(level: Any) -> str:
    if not isinstance(level, str) or level not in VALID_LEVELS:
        raise TriageError("level must be one of S1, S2, S3, S4: %r" % (level,))
    return level


def _check_json_depth(text: str, limit: int = MAX_JSON_DEPTH) -> None:
    """Raise `TriageError` (exit 2) when `text` nests arrays/objects past `limit`.

    Checked before `json.loads` because Python 3.15's C JSON decoder has no recursion limit,
    whereas Python 3.9 raises `RecursionError`. Brackets inside quoted JSON strings are ignored.
    """
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise TriageError("limit must be a positive int: %r" % (limit,))
    if not isinstance(text, str):
        raise TriageError("JSON input must be a string")
    depth = 0
    for match in _JSON_TOKEN.finditer(text):
        tok = match.group()
        if tok in "[{":
            depth += 1
            if depth > limit:
                raise TriageError("triage JSON nesting exceeds %d" % limit)
        elif tok in "]}":
            if depth == 0:
                raise TriageError("unbalanced JSON closing bracket")
            depth -= 1


def _reject_json_constant(token: str) -> Any:
    raise TriageError("non-standard JSON constant refused: %r" % (token,))


def _no_duplicate_keys(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise TriageError("duplicate JSON key refused: %r" % (key,))
        out[key] = value
    return out


def _loads_strict_object(raw_text: str) -> Dict[str, Any]:
    if not isinstance(raw_text, str):
        raise TriageError("triage JSON must be a string")
    if "\x00" in raw_text:
        raise TriageError("triage JSON contains NUL byte")
    try:
        raw_bytes = raw_text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise TriageError("triage JSON contains invalid Unicode: %s" % exc) from exc
    if len(raw_bytes) > MAX_TRIAGE_JSON_BYTES:
        raise TriageError(
            "triage JSON exceeds %d bytes (%d)" % (MAX_TRIAGE_JSON_BYTES, len(raw_bytes))
        )
    _check_json_depth(raw_text)
    try:
        obj = json.loads(
            raw_text,
            parse_constant=_reject_json_constant,
            object_pairs_hook=_no_duplicate_keys,
        )
    except TriageError:
        raise
    except (json.JSONDecodeError, RecursionError, ValueError, TypeError) as exc:
        raise TriageError("invalid triage JSON: %s" % exc) from exc
    if not isinstance(obj, dict):
        raise TriageError("triage JSON must be an object")
    _check_decoded_json_strings(obj)
    return obj


def _extract_raw_path(finding: Mapping[str, Any]) -> Any:
    for key in ("path", "file_path", "source_path"):
        if key in finding and finding[key] is not None:
            return finding[key]
    for key in ("path", "file_path", "source_path"):
        if key in finding:
            return finding[key]
    return None


def normalize_repo_path(path: Any) -> str:
    """Normalize a repo-relative file path; refuse empty, absolute, control, or escaping paths."""
    if not isinstance(path, str):
        raise TriageError("path must be a string: %r" % (path,))
    raw = path.strip()
    if not raw or _has_control_chars(raw):
        raise TriageError("invalid path: %r" % (path,))
    raw = raw.replace("\\", "/")
    if raw.startswith("/") or raw.endswith("/"):
        raise TriageError("path must be a repo-relative file path: %r" % (path,))
    norm = posixpath.normpath(raw)
    if norm in (".", "..") or norm.startswith("../"):
        raise TriageError("path escapes repository root: %r" % (path,))
    return norm


def s3_milestone_cap(baseline_planned: int) -> int:
    """Return the S3 hardening cap for a milestone (R1 / R2.1).

    `baseline_planned` counts baseline planned milestone tasks only (admitted findings must be
    excluded from the denominator). Returns `max(1, (baseline_planned * 20) // 100)` when
    `baseline_planned > 0`, else `0`.
    """
    n = _require_non_neg_int(baseline_planned, "baseline_planned")
    if n == 0:
        return 0
    return max(1, (n * S3_CAP_PERCENT) // 100)


def baseline_planned_count(tasks: Iterable[Mapping[str, Any]]) -> int:
    """Count baseline planned milestone tasks, excluding admitted findings from the denominator."""
    if isinstance(tasks, (str, bytes, Mapping)) or not isinstance(tasks, Iterable):
        raise TriageError("tasks must be an iterable of task mappings")
    count = 0
    for task in tasks:
        if not isinstance(task, Mapping):
            raise TriageError("task entry must be a mapping")
        if task.get("from_finding") or task.get("origin") == "finding" or task.get("kind") == "finding":
            continue
        count += 1
    return count


def s4_expires_at(created_at: int) -> int:
    """Compute the 30-day (`2592000` s) expiration timestamp for an S4 finding."""
    return _require_non_neg_int(created_at, "created_at") + S4_EXPIRY_SECONDS


def s4_applies_to_task(
    finding: Mapping[str, Any],
    modified_paths: Iterable[str],
    *,
    now: int,
) -> bool:
    """Return True iff an S4 finding is unexpired at `now` and targets an identical normalized path."""
    if not isinstance(finding, Mapping):
        raise TriageError("finding must be a mapping")
    if isinstance(modified_paths, (str, bytes, Mapping)) or not isinstance(modified_paths, Iterable):
        raise TriageError("modified_paths must be an iterable of repo-relative path strings")
    now_ts = _require_non_neg_int(now, "now")
    if _validate_level(finding.get("level")) != "S4":
        return False
    expires_at = finding.get("expires_at")
    if expires_at is None:
        if finding.get("created_at") is None:
            raise TriageError("S4 finding requires created_at or expires_at")
        expires_at = s4_expires_at(finding["created_at"])
    else:
        expires_at = _require_non_neg_int(expires_at, "expires_at")
    if now_ts >= expires_at:
        return False
    raw_path = _extract_raw_path(finding)
    target = normalize_repo_path(raw_path)
    for modified in modified_paths:
        if normalize_repo_path(modified) == target:
            return True
    return False


def _has_non_empty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _iter_strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            if isinstance(item, str):
                yield item


def is_spec_bound(finding: Mapping[str, Any]) -> bool:
    """Mechanically detect whether `finding` is specification-bound (R2 / R2.2).

    True on failed check/holdout, present criterion ref, explicit `spec_bound=True`, or regex
    match for `<key>:R<n>.<k>`, `@spec-N.K`, or `R<n>.<k>`. An explicit `spec_bound=False` never
    suppresses mechanical detection.
    """
    if not isinstance(finding, Mapping):
        raise TriageError("finding must be a mapping")
    if finding.get("spec_bound") is True:
        return True
    if (
        finding.get("failed_check") is True
        or finding.get("check_failed") is True
        or finding.get("failed_holdout") is True
        or finding.get("holdout_failed") is True
    ):
        return True
    if (
        finding.get("source") in ("check", "holdout", "failed_check", "failed_holdout")
        and finding.get("passed") is not True
    ):
        return True
    if (
        finding.get("check_result") in ("fail", "failed", "red")
        or finding.get("holdout_result") in ("fail", "failed", "red")
    ):
        return True
    for list_key in ("failed_scenarios", "failed_tags"):
        val = finding.get(list_key)
        if isinstance(val, (list, tuple, set, frozenset)) and any(_has_non_empty_text(x) for x in val):
            return True
    for key in _CRITERION_KEYS:
        if _has_non_empty_text(finding.get(key)):
            return True
    for key in _CRITERION_LIST_KEYS:
        val = finding.get(key)
        if isinstance(val, (list, tuple, set, frozenset)) and any(_has_non_empty_text(x) for x in val):
            return True
    for key in _TEXT_SCAN_KEYS:
        for text in _iter_strings(finding.get(key)):
            if SPEC_ID_RE.search(text):
                return True
    return False


def check_downgrade(finding: Mapping[str, Any], target_level: str) -> str:
    """Validate classifying or downgrading `finding` to `target_level` (R2)."""
    level = _validate_level(target_level)
    if is_spec_bound(finding) and level in ("S3", "S4"):
        raise TriageError("spec-bound finding cannot be classified or downgraded to %s" % level)
    return level


def _is_trivial_executable(token: str) -> bool:
    low = token.strip().lower()
    if not low or low in _TRIVIAL_COMMANDS:
        return True
    base = posixpath.basename(low.replace("\\", "/"))
    return base in ("true", "false")


def _validate_reproducer_value(reproducer: Any) -> Any:
    if isinstance(reproducer, str):
        cleaned = reproducer.strip()
        if not cleaned or _has_control_chars(cleaned):
            raise TriageError("S1/S2 reproducer must be a non-empty command or selector")
        lowered = cleaned.lower().rstrip(".:")
        if not lowered or lowered in _PLACEHOLDER_EXACT or any(
            cleaned.lower().startswith(prefix) for prefix in _PLACEHOLDER_PREFIXES
        ):
            raise TriageError("placeholder S1/S2 reproducer refused: %r" % (reproducer,))
        try:
            tokens = shlex.split(cleaned)
        except ValueError as exc:
            raise TriageError("unparseable S1/S2 reproducer command: %s" % exc) from exc
        if not tokens or not tokens[0].strip():
            raise TriageError("S1/S2 reproducer must be a non-empty command or selector")
        first_lower = tokens[0].strip().lower().rstrip(".:")
        if len(tokens) == 1 and (
            not first_lower
            or first_lower in _PLACEHOLDER_EXACT
            or any(tokens[0].strip().lower().startswith(p) for p in _PLACEHOLDER_PREFIXES)
        ):
            raise TriageError("placeholder S1/S2 reproducer refused: %r" % (reproducer,))
        if _is_trivial_executable(tokens[0]):
            raise TriageError("trivial S1/S2 reproducer refused: %r" % (reproducer,))
        return cleaned
    if isinstance(reproducer, (list, tuple)):
        if not reproducer or not all(isinstance(arg, str) for arg in reproducer):
            raise TriageError("S1/S2 reproducer argv must be a non-empty list of strings")
        argv = list(reproducer)
        if not argv[0].strip() or any(_has_control_chars(arg) for arg in argv):
            raise TriageError("S1/S2 reproducer argv contains empty or control token")
        first_lower = argv[0].strip().lower().rstrip(".:")
        if len(argv) == 1 and first_lower in _PLACEHOLDER_EXACT:
            raise TriageError("placeholder S1/S2 reproducer refused: %r" % (reproducer,))
        if _is_trivial_executable(argv[0]):
            raise TriageError("trivial S1/S2 reproducer refused: %r" % (reproducer,))
        return argv
    raise TriageError("S1/S2 reproducer is required and must be a command string or argv list")


def _invoke_runner(
    runner: Callable[..., Any],
    reproducer: Any,
    worktree: Optional[str],
) -> int:
    try:
        sig = inspect.signature(runner)
        params = list(sig.parameters.values())
        takes_two = (
            worktree is not None
            and (
                any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params)
                or sum(
                    1
                    for p in params
                    if p.kind in (
                        inspect.Parameter.POSITIONAL_ONLY,
                        inspect.Parameter.POSITIONAL_OR_KEYWORD,
                    )
                ) >= 2
            )
        )
        raw_rc = runner(reproducer, worktree) if takes_two else runner(reproducer)
    except TriageError:
        raise
    except (OSError, subprocess.TimeoutExpired, UnicodeError) as exc:
        raise TriageError("S1/S2 reproducer failed to execute: %s" % exc) from exc
    if hasattr(raw_rc, "returncode"):
        raw_rc = raw_rc.returncode
    if isinstance(raw_rc, bool) or not isinstance(raw_rc, int):
        raise TriageError("reproducer_runner must return an int exit code: %r" % (raw_rc,))
    return raw_rc


def _run_reproducer_in_worktree(reproducer: Any, worktree: str) -> int:
    if not isinstance(worktree, str) or not worktree or not os.path.isdir(worktree):
        raise TriageError("detached check worktree does not exist: %r" % (worktree,))
    if isinstance(reproducer, str):
        if _SHELL_META_RE.search(reproducer):
            raise TriageError("shell metacharacters refused in S1/S2 reproducer: %r" % (reproducer,))
        try:
            argv = shlex.split(reproducer)
        except ValueError as exc:
            raise TriageError("unparseable S1/S2 reproducer command: %s" % exc) from exc
        if not argv:
            raise TriageError("empty S1/S2 reproducer command")
    else:
        argv = list(reproducer)
    try:
        proc = subprocess.run(
            argv,
            cwd=worktree,
            shell=False,
            capture_output=True,
            timeout=ONE_SHOT_TIMEOUT_SEC,
        )
    except (OSError, subprocess.TimeoutExpired, UnicodeError) as exc:
        raise TriageError("S1/S2 reproducer execution failed: %s" % exc) from exc
    return proc.returncode


def validate_finding(
    finding: Mapping[str, Any],
    *,
    reproducer_runner: Optional[Callable[..., Any]] = None,
    worktree: Optional[str] = None,
    now: Optional[int] = None,
    baseline_planned: Optional[int] = None,
    admitted_s3: int = 0,
) -> Dict[str, Any]:
    """Validate a finding against the mechanical S1-S4 circuit breaker and non-downgrade rules."""
    if not isinstance(finding, Mapping):
        raise TriageError("finding must be a mapping")
    raw_level = finding.get("level") if "level" in finding else finding.get("severity")
    level = _validate_level(raw_level)
    spec_bound = is_spec_bound(finding)
    if spec_bound and level in ("S3", "S4"):
        raise TriageError("spec-bound finding cannot be classified or downgraded to %s" % level)

    out: Dict[str, Any] = dict(finding)
    out["level"] = level
    out["spec_bound"] = spec_bound

    if level in ("S1", "S2"):
        raw_repro = finding.get("reproducer")
        if raw_repro is None:
            raw_repro = finding.get("reproducer_cmd")
        if raw_repro is None:
            raw_repro = finding.get("test_selector")
        reproducer = _validate_reproducer_value(raw_repro)
        if reproducer_runner is not None:
            rc = _invoke_runner(reproducer_runner, reproducer, worktree)
        elif worktree is not None:
            rc = _run_reproducer_in_worktree(reproducer, worktree)
        else:
            raise TriageError(
                "S1/S2 reproducer requires a detached check worktree or reproducer_runner"
            )
        if rc == 0:
            raise TriageError("S1/S2 reproducer exited 0; must exit non-zero")
        if rc in NON_EXECUTABLE_EXIT_CODES:
            raise TriageError("S1/S2 reproducer is not executable (exit %d)" % rc)
        out["reproducer"] = reproducer
        out["reproducer_exit_code"] = rc

    elif level == "S3":
        if baseline_planned is not None:
            cap = s3_milestone_cap(baseline_planned)
            used = _require_non_neg_int(admitted_s3, "admitted_s3")
            if used >= cap:
                raise TriageError("S3 milestone cap reached (%d/%d)" % (used, cap))

    elif level == "S4":
        raw_path = _extract_raw_path(finding)
        norm_path = normalize_repo_path(raw_path)
        out["path"] = norm_path
        out["expiry_seconds"] = S4_EXPIRY_SECONDS

        created_at = finding.get("created_at")
        expires_at = finding.get("expires_at")
        if created_at is None and now is not None:
            created_at = _require_non_neg_int(now, "now")
        if created_at is not None:
            created_at = _require_non_neg_int(created_at, "created_at")
            max_exp = created_at + S4_EXPIRY_SECONDS
            if expires_at is None:
                expires_at = max_exp
            else:
                expires_at = _require_non_neg_int(expires_at, "expires_at")
                if expires_at <= created_at or expires_at > max_exp:
                    raise TriageError(
                        "S4 expires_at must lie within 30 days (%d s) of created_at"
                        % S4_EXPIRY_SECONDS
                    )
            out["created_at"] = created_at
            out["expires_at"] = expires_at
        elif expires_at is not None:
            expires_at = _require_non_neg_int(expires_at, "expires_at")
            if expires_at == 0:
                raise TriageError("S4 expires_at must be positive")
            out["expires_at"] = expires_at

    return out


def triage_digest(
    repo: str,
    item_key: str,
    call_kind: str,
    round_num: int,
    branch_sha: str,
) -> str:
    """Build a deterministic SHA-256 pre-spawn idempotency key (R2 / R1.2)."""
    r_repo = _require_non_empty_str(repo, "repo")
    r_item = _require_non_empty_str(item_key, "item_key")
    r_kind = _require_non_empty_str(call_kind, "call_kind")
    r_round = _require_non_neg_int(round_num, "round_num")
    r_sha = _require_non_empty_str(branch_sha, "branch_sha")
    payload = json.dumps(
        ["agentik.triage_digest/1", r_repo, r_item, r_kind, r_round, r_sha],
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def parse_triage_response(
    raw_text: str,
    *,
    context_finding: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Parse and strictly validate a one-shot JSON-schema triage response (R2).

    Enforces byte cap, `_check_json_depth` (Python 3.15 safe), duplicate-key refusal,
    strict schema (`additionalProperties: False`), and mechanical spec-bound non-downgrade
    even when `criterion` is omitted from the JSON.
    """
    obj = _loads_strict_object(raw_text)
    unknown = set(obj.keys()) - _TRIAGE_ALLOWED_KEYS
    if unknown:
        raise TriageError("unknown triage response field(s): %s" % ", ".join(sorted(unknown)))
    if "level" not in obj or "summary" not in obj:
        raise TriageError("triage response requires 'level' and 'summary'")

    level = _validate_level(obj["level"])
    summary = _require_non_empty_str(obj["summary"], "summary")

    for opt_str in ("criterion", "path", "reason"):
        if opt_str in obj and obj[opt_str] is not None:
            if not isinstance(obj[opt_str], str):
                raise TriageError("%s must be a string or null" % opt_str)
    if "criterion" in obj and obj["criterion"] is not None and _has_control_chars(obj["criterion"]):
        raise TriageError("criterion contains control or surrogate character")
    norm_opt_path: Optional[str] = None
    if "path" in obj and obj["path"] is not None:
        norm_opt_path = normalize_repo_path(obj["path"])
    for opt_bool in ("spec_bound", "failed_check", "failed_holdout"):
        if opt_bool in obj and not isinstance(obj[opt_bool], bool):
            raise TriageError("%s must be a boolean" % opt_bool)
    if "reproducer" in obj and obj["reproducer"] is not None:
        rep = obj["reproducer"]
        if isinstance(rep, list):
            if not all(isinstance(x, str) and not _has_control_chars(x) for x in rep):
                raise TriageError("reproducer list elements must be printable strings")
        elif isinstance(rep, str):
            if _has_control_chars(rep):
                raise TriageError("reproducer contains control or surrogate character")
        else:
            raise TriageError("reproducer must be a string, list of strings, or null")

    spec_bound = is_spec_bound(obj)
    if context_finding is not None:
        spec_bound = spec_bound or is_spec_bound(context_finding)
    if spec_bound and level in ("S3", "S4"):
        raise TriageError(
            "triage response attempted %s downgrade on spec-bound finding" % level
        )

    out = dict(obj)
    out["level"] = level
    out["summary"] = summary
    out["spec_bound"] = spec_bound
    if norm_opt_path is not None:
        out["path"] = norm_opt_path
    return out


def parse_spec_proposal_response(raw_text: str) -> Dict[str, Any]:
    """Parse and strictly validate a Round-2 spec-proposal JSON response (R2)."""
    obj = _loads_strict_object(raw_text)
    return _validate_spec_proposal_obj(obj)


def _validate_spec_proposal_obj(obj: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(obj, Mapping):
        raise TriageError("spec-proposal response must be a mapping")
    unknown = set(obj.keys()) - _PROPOSAL_ALLOWED_KEYS
    if unknown:
        raise TriageError("unknown spec-proposal field(s): %s" % ", ".join(sorted(unknown)))
    if "proposal_written" not in obj or "summary" not in obj:
        raise TriageError("spec-proposal response requires 'proposal_written' and 'summary'")
    if not isinstance(obj["proposal_written"], bool):
        raise TriageError("proposal_written must be a boolean")
    summary = _require_non_empty_str(obj["summary"], "summary")
    for opt_str in ("proposal_id", "contradiction"):
        if opt_str in obj and obj[opt_str] is not None and not isinstance(obj[opt_str], str):
            raise TriageError("%s must be a string or null" % opt_str)
    if (
        "proposal_id" in obj
        and obj["proposal_id"] is not None
        and _has_control_chars(obj["proposal_id"])
    ):
        raise TriageError("proposal_id contains control or surrogate character")
    out = dict(obj)
    out["summary"] = summary
    return out


def resolve_round2_spec_unmet(
    finding: Mapping[str, Any],
    *,
    repo: str,
    item_key: str,
    branch_sha: str,
    round_num: int = 2,
    proposal_calls_made: int = 0,
    existing_digests: AbstractSet[str] = frozenset(),
    logged_proposals: Optional[Mapping[str, str]] = None,
    proposal_runner: Optional[Callable[[str, Mapping[str, Any]], Any]] = None,
) -> Round2Decision:
    """Enforce the Round-2 single fresh-context spec-proposal rule (R2 / R1.2 / R2.2).

    At Round 2 with an unmet spec-bound criterion:
    - Computes the deterministic SHA-256 pre-spawn digest (`call_kind="spec_raise"`).
    - If `digest` is already recorded in `logged_proposals`, reconciles immediately to
      `proposal-raised` without spawning a duplicate model call (crash recovery).
    - If `proposal_calls_made >= 1` or `digest` is already in `existing_digests`, refuses any
      second spawn and halts immediately in `specification-unmet`.
    - Otherwise runs at most 1 fresh-context spec-proposal call via `proposal_runner`: enters
      `proposal-raised` iff a concrete proposal (`proposal_written=True` and non-empty
      `proposal_id`) was written, else halts immediately in `specification-unmet`.
    """
    r_num = _require_non_neg_int(round_num, "round_num")
    if r_num != 2:
        raise TriageError("Round-2 spec-proposal rule requires round_num == 2, got %d" % r_num)
    calls = _require_non_neg_int(proposal_calls_made, "proposal_calls_made")
    if not is_spec_bound(finding):
        raise TriageError("Round-2 spec-proposal rule applies only to spec-bound findings")

    digest = triage_digest(repo, item_key, "spec_raise", r_num, branch_sha)
    proposals = logged_proposals or {}

    if digest in proposals and _has_non_empty_text(proposals[digest]):
        return Round2Decision(
            state="proposal-raised",
            digest=digest,
            spawned=False,
            proposal_written=True,
            proposal_id=proposals[digest].strip(),
            reconciled=True,
        )

    if calls >= ROUND2_MAX_SPEC_PROPOSALS or digest in existing_digests:
        return Round2Decision(
            state="specification-unmet",
            digest=digest,
            spawned=False,
            proposal_written=False,
            reconciled=(digest in existing_digests),
        )

    if proposal_runner is None:
        return Round2Decision(
            state="specification-unmet",
            digest=digest,
            spawned=False,
            proposal_written=False,
        )

    raw_result = proposal_runner(digest, finding)
    if isinstance(raw_result, str):
        parsed = parse_spec_proposal_response(raw_result)
    else:
        parsed = _validate_spec_proposal_obj(raw_result)

    pid = parsed.get("proposal_id")
    if parsed["proposal_written"] is True and _has_non_empty_text(pid):
        return Round2Decision(
            state="proposal-raised",
            digest=digest,
            spawned=True,
            proposal_written=True,
            proposal_id=pid.strip(),
        )
    return Round2Decision(
        state="specification-unmet",
        digest=digest,
        spawned=True,
        proposal_written=False,
    )
