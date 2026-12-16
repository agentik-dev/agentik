"""agentik_core.holdouts: post-build blind holdouts runner.

Resolves `<target>` strictly from canonical `state.db` / product-manifest / git-common-dir
registration (unknown target fails closed exit 1), invokes `gherkin-run --steps ... --out ...`
with `cwd=<target_checkout>` and `AGENTIK_CPUS=1`, supports optional ciphertext decryption in
a mode-0700 supervisor temp directory wiped in `finally`, enforces `state_db._check_json_depth`
before parsing reports (Python 3.15 safety), caps automatic retries at 1, and returns ONLY
counts (`passed`, `failed`, `total`) and failed `@spec-N.K` / `<key>:R<n>.<k>` tags with zero
leaked assertion diffs or scenario text.

Python 3.9 floor; standard library only.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from typing import Any, Callable, Dict, List, Mapping, Optional, Set, Tuple

from agentik_core import repo_config, state_db

MAX_RETRIES = 1
TARGET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SPEC_TAG_RE = re.compile(r"^@spec-[1-9][0-9]{0,8}(?:\.(?:0|[1-9][0-9]{0,8}))?$")
QUAL_TAG_RE = re.compile(r"^@?([a-z][a-z0-9-]{0,63}:R\d+\.\d+)$")


class HoldoutError(Exception):
    """Base failure for blind holdout resolution or execution (fails closed, exit 1)."""

    exit_code = 1


class UnknownTargetError(HoldoutError):
    """Raised when `<target>` is not registered or fails canonical git-common-dir checks."""

    exit_code = 1


def _scrubbed_git_env(base_env: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    src = os.environ if base_env is None else base_env
    return {k: v for k, v in src.items() if not k.startswith("GIT_")}


def _git_repo_identity(checkout: str) -> Optional[Tuple[str, str]]:
    """Return `(toplevel_realpath, git_common_dir_realpath)` for a git checkout, else None."""
    if not checkout or not os.path.isdir(checkout):
        return None
    try:
        proc = subprocess.run(
            [
                "git",
                "--no-optional-locks",
                "-C",
                checkout,
                "rev-parse",
                "--path-format=absolute",
                "--show-toplevel",
                "--git-common-dir",
            ],
            env=_scrubbed_git_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    lines = [ln.strip() for ln in proc.stdout.decode("utf-8", "replace").splitlines() if ln.strip()]
    if len(lines) < 2:
        return None
    top, common = lines[0], lines[1]
    if not os.path.isdir(top) or not os.path.isdir(common):
        return None
    return os.path.realpath(top), os.path.realpath(common)


def _lookup_state_db_target(conn, target: str) -> Tuple[Optional[str], Optional[str]]:
    """Return `(checkout, expected_common_dir)` from canonical `state.db` tables, if present."""
    if conn is None:
        return None, None
    try:
        has_targets = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'targets'"
        ).fetchone()
        if has_targets:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(targets)")}
            key_col = "target" if "target" in cols else ("name" if "name" in cols else None)
            path_col = (
                "checkout_path"
                if "checkout_path" in cols
                else ("checkout" if "checkout" in cols else ("path" if "path" in cols else None))
            )
            common_col = "git_common_dir" if "git_common_dir" in cols else None
            if key_col and (path_col or common_col):
                sel = [c for c in (path_col, common_col) if c]
                row = conn.execute(
                    "SELECT %s FROM targets WHERE %s = ? LIMIT 1" % (", ".join(sel), key_col),
                    (target,),
                ).fetchone()
                if row:
                    chk = row[0] if path_col else None
                    cmn = row[1] if (path_col and common_col) else (row[0] if common_col else None)
                    return chk, cmn
    except Exception:
        pass

    # Standard state.db v1 tables: checkout_leases (`purpose = 'target:<name>'`) then gate_jobs.
    try:
        row = conn.execute(
            "SELECT checkout_path FROM checkout_leases WHERE purpose = ? "
            "ORDER BY acquired_at DESC LIMIT 1",
            ("target:" + target,),
        ).fetchone()
        if row and row[0]:
            return str(row[0]), None
    except Exception:
        pass

    try:
        row = conn.execute(
            "SELECT repo_path FROM gate_jobs WHERE label = ? AND repo_path IS NOT NULL "
            "ORDER BY rowid DESC LIMIT 1",
            (target,),
        ).fetchone()
        if row and row[0]:
            return str(row[0]), None
    except Exception:
        pass

    return None, None


def _lookup_checkout_by_common_dir(conn, expected_common: str) -> Optional[str]:
    if conn is None:
        return None
    want = os.path.realpath(expected_common)
    try:
        rows = conn.execute(
            "SELECT checkout_path FROM checkout_leases ORDER BY acquired_at DESC"
        ).fetchall()
    except Exception:
        return None
    for (chk,) in rows:
        ident = _git_repo_identity(str(chk))
        if ident is not None and ident[1] == want:
            return ident[0]
    return None


def _resolve_relative(base_dir: str, raw_path: Optional[str]) -> Optional[str]:
    if not raw_path or not isinstance(raw_path, str):
        return None
    if os.path.isabs(raw_path):
        return raw_path
    return os.path.join(base_dir, raw_path)


def resolve_target(product_repo, target: str, *, conn=None) -> Dict[str, str]:
    """Resolve `<target>` strictly from canonical `state.db` / product manifest / git-common-dir.

    Raises `UnknownTargetError` (exit 1) whenever the target is invalid, unregistered, missing,
    not a git checkout, or fails its registered `git-common-dir` check.
    """
    if not isinstance(target, str) or not TARGET_RE.match(target) or target in (".", ".."):
        raise UnknownTargetError("unknown holdout target: %r" % (target,))

    repo_root = os.path.abspath(os.fspath(product_repo))
    if not os.path.isdir(repo_root):
        raise UnknownTargetError("product repository does not exist")

    manifest_checkout: Optional[str] = None
    manifest_common: Optional[str] = None
    try:
        cfg = repo_config.read(repo_root)
    except repo_config.RepoConfigError:
        cfg = None

    if cfg is not None and cfg.posture == "product" and isinstance(cfg.targets, dict):
        entry = cfg.targets.get(target)
        if isinstance(entry, dict):
            raw_chk = entry.get("checkout") or entry.get("path") or entry.get("repo")
            raw_cmn = entry.get("git_common_dir")
            manifest_checkout = _resolve_relative(repo_root, raw_chk)
            manifest_common = _resolve_relative(repo_root, raw_cmn)

    db_checkout, db_common = _lookup_state_db_target(conn, target)

    expected_common = manifest_common or db_common
    candidate_checkout = manifest_checkout or db_checkout

    if candidate_checkout is None and expected_common is not None:
        candidate_checkout = _lookup_checkout_by_common_dir(conn, expected_common)
        if candidate_checkout is None and os.path.basename(expected_common.rstrip(os.sep)) == ".git":
            candidate_checkout = os.path.dirname(expected_common.rstrip(os.sep))

    if candidate_checkout is None:
        raise UnknownTargetError("unregistered holdout target: %s" % target)

    ident = _git_repo_identity(candidate_checkout)
    if ident is None:
        raise UnknownTargetError("registered target is not a valid git checkout: %s" % target)
    toplevel, actual_common = ident

    if expected_common is not None:
        if not os.path.isdir(expected_common) or os.path.realpath(expected_common) != actual_common:
            raise UnknownTargetError(
                "target git-common-dir mismatch for registered target: %s" % target
            )

    if db_checkout is not None and manifest_checkout is not None:
        db_ident = _git_repo_identity(db_checkout)
        if db_ident is None or db_ident[1] != actual_common:
            raise UnknownTargetError(
                "state.db registration disagrees with product target: %s" % target
            )

    return {
        "target": target,
        "checkout": toplevel,
        "git_common_dir": actual_common,
    }


def _extract_allowed_tags(feature: Mapping[str, Any], element: Mapping[str, Any]) -> List[str]:
    """Keep ONLY `@spec-N.K` and `<key>:R<n>.<k>` tags; drop every other tag."""
    found: Set[str] = set()
    for owner in (feature, element):
        raw_tags = owner.get("tags")
        if not isinstance(raw_tags, list):
            continue
        for entry in raw_tags:
            if isinstance(entry, dict):
                raw_name = entry.get("name")
            elif isinstance(entry, str):
                raw_name = entry
            else:
                continue
            if not isinstance(raw_name, str):
                continue
            tag = raw_name.strip()
            if SPEC_TAG_RE.match(tag):
                found.add(tag)
                continue
            mq = QUAL_TAG_RE.match(tag)
            if mq:
                found.add(mq.group(1))
    return sorted(found)


def _step_passed(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    res = entry.get("result")
    return isinstance(res, dict) and res.get("status") == "passed"


def parse_blind_report(raw_text: str) -> Dict[str, Any]:
    """Parse a Cucumber JSON report after `_check_json_depth`, returning counts and failed tags."""
    if not isinstance(raw_text, str):
        raise HoldoutError("holdout report must be UTF-8 text")
    try:
        state_db._check_json_depth(raw_text)
        report = json.loads(raw_text)
    except (RecursionError, ValueError, TypeError):
        raise HoldoutError("holdout report failed JSON depth or syntax check") from None

    if not isinstance(report, list):
        raise HoldoutError("holdout report root must be a list")

    passed = 0
    failed = 0
    total = 0
    failed_tags: Set[str] = set()

    for feature in report:
        if not isinstance(feature, dict):
            raise HoldoutError("holdout report contains a non-object feature")
        elements = feature.get("elements")
        if not isinstance(elements, list):
            continue
        pending_bg: List[Any] = []
        for elem in elements:
            if not isinstance(elem, dict):
                continue
            etype = elem.get("type")
            if etype == "background":
                bg_steps = elem.get("steps")
                pending_bg = list(bg_steps) if isinstance(bg_steps, list) else []
                continue
            if etype != "scenario":
                continue
            steps = elem.get("steps")
            steps_list = list(steps) if isinstance(steps, list) else []
            hooks = elem.get("after")
            hooks_list = list(hooks) if isinstance(hooks, list) else []
            all_exec = pending_bg + steps_list + hooks_list
            pending_bg = []

            total += 1
            if steps_list and all(_step_passed(item) for item in all_exec):
                passed += 1
            else:
                failed += 1
                failed_tags.update(_extract_allowed_tags(feature, elem))

    return {
        "passed": passed,
        "failed": failed,
        "total": total,
        "failed_tags": sorted(failed_tags),
    }


def _locate_gherkin_run(explicit: Optional[str] = None) -> str:
    if explicit:
        path = os.path.abspath(os.fspath(explicit))
        if os.path.isfile(path):
            return path
        raise HoldoutError("gherkin-run runner script not found")

    here = os.path.abspath(__file__)
    # packages/commons/lib/agentik_core/holdouts.py -> packages/commons/scripts/gherkin-run
    direct = os.path.abspath(
        os.path.join(os.path.dirname(here), "..", "..", "scripts", "gherkin-run")
    )
    if os.path.isfile(direct):
        return direct

    # Walk ancestors for monorepo layout packages/commons/scripts/gherkin-run
    cur = os.path.dirname(here)
    for _ in range(10):
        cand = os.path.join(cur, "packages", "commons", "scripts", "gherkin-run")
        if os.path.isfile(cand):
            return cand
        up = os.path.dirname(cur)
        if up == cur:
            break
        cur = up

    on_path = shutil.which("gherkin-run")
    if on_path:
        return on_path
    raise HoldoutError("gherkin-run runner script not found")


def _wipe_dir(path: str) -> None:
    """Overwrite regular files with zero bytes and remove `path` completely."""
    if not path or not os.path.lexists(path):
        return
    if os.path.islink(path) or not os.path.isdir(path):
        with contextlib.suppress(OSError):
            os.unlink(path)
        return
    for root, dirs, files in os.walk(path, topdown=False):
        for name in files:
            fp = os.path.join(root, name)
            try:
                st = os.lstat(fp)
                if stat.S_ISREG(st.st_mode):
                    with contextlib.suppress(OSError):
                        os.chmod(fp, 0o600)
                    if st.st_size > 0:
                        with open(fp, "r+b") as fh:
                            fh.write(b"\x00" * st.st_size)
                            fh.flush()
                os.unlink(fp)
            except OSError:
                with contextlib.suppress(OSError):
                    os.unlink(fp)
        for dname in dirs:
            dp = os.path.join(root, dname)
            with contextlib.suppress(OSError):
                os.chmod(dp, 0o700)
            with contextlib.suppress(OSError):
                os.rmdir(dp)
    with contextlib.suppress(OSError):
        os.chmod(path, 0o700)
    shutil.rmtree(path, ignore_errors=True)


def _discover_features(folder: str) -> List[str]:
    found: List[str] = []
    if not os.path.isdir(folder):
        return found
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".feature"):
            continue
        fp = os.path.join(folder, name)
        st = os.lstat(fp)
        if stat.S_ISREG(st.st_mode):
            found.append(fp)
    return found


def run_holdouts(
    product_repo,
    target: str,
    *,
    conn=None,
    retries: int = 0,
    decrypt_fn: Optional[Callable[[str, str], None]] = None,
    gherkin_run: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    """Execute blind holdouts for `<target>` and return ONLY counts and failed allowed tags.

    Automatic retries are strictly capped at `MAX_RETRIES` (1). Any optional ciphertext
    decryption runs inside a mode-0700 supervisor temp directory wiped in `finally`.
    """
    if isinstance(retries, bool) or not isinstance(retries, int) or retries < 0:
        raise ValueError("retries must be a non-negative integer")

    resolved = resolve_target(product_repo, target, conn=conn)
    target_checkout = resolved["checkout"]

    repo_root = os.path.abspath(os.fspath(product_repo))
    holdout_dir = os.path.join(repo_root, "holdouts", target)
    try:
        hst = os.lstat(holdout_dir)
    except FileNotFoundError:
        raise HoldoutError("holdout suite directory not found for target: %s" % target) from None
    if stat.S_ISLNK(hst.st_mode) or not stat.S_ISDIR(hst.st_mode):
        raise HoldoutError("holdout suite path is not a real directory for target: %s" % target)

    runner_path = _locate_gherkin_run(gherkin_run)
    max_attempts = 1 + min(retries, MAX_RETRIES)

    tmp_dir = tempfile.mkdtemp(prefix="agentik-holdouts-")
    try:
        os.chmod(tmp_dir, 0o700)
        if stat.S_IMODE(os.lstat(tmp_dir).st_mode) != 0o700:
            raise HoldoutError("failed to secure holdout supervisor temp directory")

        if decrypt_fn is not None:
            dec_dir = os.path.join(tmp_dir, "decrypted")
            os.mkdir(dec_dir, 0o700)
            os.chmod(dec_dir, 0o700)
            try:
                decrypt_fn(holdout_dir, dec_dir)
            except Exception:
                raise HoldoutError("holdout ciphertext decryption failed") from None
            run_dir = dec_dir
        else:
            run_dir = holdout_dir

        feature_files = _discover_features(run_dir)
        if not feature_files:
            raise HoldoutError("no runnable .feature holdouts found for target: %s" % target)

        steps_dir = os.path.join(run_dir, "steps")
        if not os.path.isdir(steps_dir):
            raise HoldoutError("holdout steps directory not found for target: %s" % target)

        child_env = dict(os.environ if env is None else env)
        child_env["AGENTIK_CPUS"] = "1"
        child_env.pop("PYTHONOPTIMIZE", None)

        last_result: Optional[Dict[str, Any]] = None
        for attempt in range(1, max_attempts + 1):
            report_path = os.path.join(tmp_dir, "report-%d.json" % attempt)
            cmd = [
                sys.executable,
                runner_path,
                "--steps",
                steps_dir,
                "--out",
                report_path,
            ] + feature_files
            proc = subprocess.run(
                cmd,
                cwd=target_checkout,
                env=child_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
            # Blindness invariant: stdout and stderr are never returned or logged.
            if proc.returncode == 2 or not os.path.isfile(report_path):
                raise HoldoutError("holdout runner refused or produced no report")

            try:
                with open(report_path, "rb") as handle:
                    raw_text = handle.read().decode("utf-8")
            except (OSError, UnicodeDecodeError):
                raise HoldoutError("holdout report could not be read") from None

            parsed = parse_blind_report(raw_text)
            ok = proc.returncode == 0 and parsed["failed"] == 0 and parsed["total"] > 0
            last_result = {
                "ok": ok,
                "target": target,
                "passed": parsed["passed"],
                "failed": parsed["failed"],
                "total": parsed["total"],
                "failed_tags": parsed["failed_tags"],
                "attempts": attempt,
            }
            if ok:
                break

        if last_result is None:
            raise HoldoutError("holdout runner did not complete")
        return last_result
    finally:
        _wipe_dir(tmp_dir)
