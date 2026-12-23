"""agentik_core.holdouts: post-build blind holdouts runner.

Resolves `<target>` strictly from canonical `state.db` / product-manifest / target-stub /
git-common-dir registration (unknown target fails closed exit 1), invokes
`gherkin-run --steps ... --out ...` with `cwd=<target_checkout>` and `AGENTIK_CPUS=1`,
supports optional ciphertext decryption in a mode-0700 supervisor temp directory wiped in
`finally`, enforces `state_db._check_json_depth` before parsing reports (Python 3.15 safety),
caps automatic retries at 1 (refusing `retries > 1`), bounds each attempt by a timeout and ends
every process left in the attempt's own process group, and returns ONLY counts
(`passed`, `failed`, `total`) and failed `@spec-N.K` / `<key>:R<n>.<k>` tags with zero leaked
assertion diffs or scenario text.

Python 3.9 floor; standard library only.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import tempfile
from typing import Any, Callable, Dict, List, Mapping, Optional, Set, Tuple

from agentik_core import repo_config, state_db

MAX_RETRIES = 1
RUN_TIMEOUT_SEC = 600  # each attempt's bound; a run past it is not retried
TARGET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SPEC_TAG_RE = re.compile(r"^@spec-[1-9][0-9]{0,8}(?:\.(?:0|[1-9][0-9]{0,8}))?$")
QUAL_TAG_RE = re.compile(r"^@?([a-z][a-z0-9-]{0,63}:R\d+\.\d+)$")


class HoldoutError(Exception):
    """Base failure for blind holdout resolution or execution (fails closed, exit 1)."""

    exit_code = 1


class UnknownTargetError(HoldoutError):
    """Raised when `<target>` is not registered or fails canonical git-common-dir checks."""

    exit_code = 1


class HoldoutUsageError(HoldoutError, ValueError):
    """Raised when caller arguments violate holdout runner bounds (such as `retries > 1`)."""

    exit_code = 2


def _scrubbed_git_env(base_env: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    src = os.environ if base_env is None else base_env
    return {k: v for k, v in src.items() if not k.startswith("GIT_")}


def _same_git_dir(dir_a: str, dir_b: str) -> bool:
    if not os.path.isdir(dir_a) or not os.path.isdir(dir_b):
        return False
    try:
        if os.path.samestat(os.stat(dir_a), os.stat(dir_b)):
            return True
    except OSError:
        return False
    return os.path.realpath(dir_a) == os.path.realpath(dir_b)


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
    raw_top, raw_common = lines[0], lines[1]
    top = raw_top if os.path.isabs(raw_top) else os.path.join(checkout, raw_top)
    common = raw_common if os.path.isabs(raw_common) else os.path.join(checkout, raw_common)
    if not os.path.isdir(top) or not os.path.isdir(common):
        return None
    return repo_config.disk_case(os.path.realpath(top)), repo_config.disk_case(os.path.realpath(common))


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
            common_col = (
                "git_common_dir"
                if "git_common_dir" in cols
                else ("common_dir" if "common_dir" in cols else None)
            )
            if key_col and (path_col or common_col):
                sel = [c for c in (path_col, common_col) if c]
                row = conn.execute(
                    "SELECT %s FROM targets WHERE %s = ? LIMIT 1" % (", ".join(sel), key_col),
                    (target,),
                ).fetchone()
                if row:
                    chk = str(row[0]) if (path_col and row[0]) else None
                    raw_cmn = row[1] if (path_col and common_col) else (row[0] if common_col else None)
                    cmn = str(raw_cmn) if raw_cmn else None
                    return chk, cmn
    except sqlite3.Error as exc:
        raise UnknownTargetError("state.db target query failed") from exc

    # Canonical state.db v1 target lease registration: `purpose = 'target:<name>'`.
    try:
        row = conn.execute(
            "SELECT checkout_path FROM checkout_leases WHERE purpose = ? "
            "ORDER BY acquired_at DESC LIMIT 1",
            ("target:" + target,),
        ).fetchone()
        if row and row[0]:
            return str(row[0]), None
    except sqlite3.Error as exc:
        raise UnknownTargetError("state.db target lease query failed") from exc

    return None, None


def _lookup_checkout_by_common_dir(conn, expected_common: str) -> Optional[str]:
    if conn is None or not os.path.isdir(expected_common):
        return None
    try:
        rows = conn.execute(
            "SELECT checkout_path FROM checkout_leases ORDER BY acquired_at DESC"
        ).fetchall()
    except sqlite3.Error:
        return None
    for (chk,) in rows:
        ident = _git_repo_identity(str(chk))
        if ident is not None and _same_git_dir(ident[1], expected_common):
            return ident[0]
    return None


def _resolve_relative(base_dir: str, raw_path: Any) -> Optional[str]:
    if not raw_path or not isinstance(raw_path, str):
        return None
    if os.path.isabs(raw_path):
        return raw_path
    return os.path.join(base_dir, raw_path)


def _extract_target_paths(base_dir: str, mapping: Mapping[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    raw_chk = (
        mapping.get("checkout_path")
        or mapping.get("checkout")
        or mapping.get("path")
        or mapping.get("repo")
    )
    raw_cmn = mapping.get("git_common_dir") or mapping.get("common_dir")
    return _resolve_relative(base_dir, raw_chk), _resolve_relative(base_dir, raw_cmn)


def _read_product_target_stub(repo_root: str, target: str) -> Tuple[Optional[str], Optional[str]]:
    """Read `<product-repo>/targets/<target>/target.yaml` (`I1` target stub) failing closed."""
    targets_dir = os.path.join(repo_root, "targets")
    try:
        tst = os.lstat(targets_dir)
    except FileNotFoundError:
        return None, None
    if stat.S_ISLNK(tst.st_mode) or not stat.S_ISDIR(tst.st_mode):
        raise UnknownTargetError("invalid product targets directory")

    stub_dir = os.path.join(targets_dir, target)
    try:
        dst = os.lstat(stub_dir)
    except FileNotFoundError:
        return None, None
    if stat.S_ISLNK(dst.st_mode) or not stat.S_ISDIR(dst.st_mode):
        raise UnknownTargetError("invalid target stub directory: %s" % target)

    yaml_path = os.path.join(stub_dir, "target.yaml")
    try:
        yst = os.lstat(yaml_path)
    except FileNotFoundError:
        return None, None
    if stat.S_ISLNK(yst.st_mode) or not stat.S_ISREG(yst.st_mode):
        raise UnknownTargetError("invalid target stub manifest: %s" % target)

    try:
        with open(yaml_path, "rb") as handle:
            text = handle.read().decode("utf-8")
        doc, _ = repo_config.load(text, yaml_path)
    except (OSError, UnicodeDecodeError, repo_config.RepoConfigError):
        raise UnknownTargetError("invalid target stub manifest: %s" % target) from None

    if not isinstance(doc, dict):
        raise UnknownTargetError("invalid target stub manifest: %s" % target)
    declared_name = doc.get("name")
    if declared_name is not None and str(declared_name) != target:
        raise UnknownTargetError("target stub name mismatch: %s" % target)
    return _extract_target_paths(repo_root, doc)


def resolve_target(product_repo, target: str, *, conn=None) -> Dict[str, str]:
    """Resolve `<target>` strictly from canonical `state.db` / product manifest / git-common-dir.

    Raises `UnknownTargetError` (exit 1) whenever the target is invalid, unregistered, missing,
    not a git checkout, has a corrupt manifest/stub, or fails its `git-common-dir` check.
    """
    if not isinstance(target, str) or not TARGET_RE.match(target) or target in (".", ".."):
        raise UnknownTargetError("unknown holdout target: %r" % (target,))

    repo_root = os.path.abspath(os.fspath(product_repo))
    try:
        rst = os.lstat(repo_root)
    except FileNotFoundError:
        raise UnknownTargetError("product repository does not exist") from None
    if stat.S_ISLNK(rst.st_mode) or not stat.S_ISDIR(rst.st_mode):
        raise UnknownTargetError("product repository is not a real directory")

    try:
        cfg = repo_config.read(repo_root)
    except repo_config.RepoConfigError:
        raise UnknownTargetError("invalid product repository configuration") from None

    manifest_checkout: Optional[str] = None
    manifest_common: Optional[str] = None
    if cfg.posture == "product" and isinstance(cfg.targets, dict):
        entry = cfg.targets.get(target)
        if isinstance(entry, dict):
            manifest_checkout, manifest_common = _extract_target_paths(repo_root, entry)

    stub_checkout, stub_common = _read_product_target_stub(repo_root, target)
    db_checkout, db_common = _lookup_state_db_target(conn, target)

    expected_commons = [c for c in (manifest_common, stub_common, db_common) if c is not None]
    candidate_checkouts = [c for c in (manifest_checkout, stub_checkout, db_checkout) if c is not None]

    candidate_checkout = candidate_checkouts[0] if candidate_checkouts else None
    if candidate_checkout is None and expected_commons:
        primary_common = expected_commons[0]
        candidate_checkout = _lookup_checkout_by_common_dir(conn, primary_common)
        if candidate_checkout is None and os.path.basename(primary_common.rstrip(os.sep)) == ".git":
            candidate_checkout = os.path.dirname(primary_common.rstrip(os.sep))

    if candidate_checkout is None:
        raise UnknownTargetError("unregistered holdout target: %s" % target)

    ident = _git_repo_identity(candidate_checkout)
    if ident is None:
        raise UnknownTargetError("registered target is not a valid git checkout: %s" % target)
    toplevel, actual_common = ident

    for exp_common in expected_commons:
        if not _same_git_dir(exp_common, actual_common):
            raise UnknownTargetError(
                "target git-common-dir mismatch for registered target: %s" % target
            )

    for extra_chk in candidate_checkouts[1:]:
        extra_ident = _git_repo_identity(extra_chk)
        if extra_ident is None or not _same_git_dir(extra_ident[1], actual_common):
            raise UnknownTargetError(
                "conflicting target registrations for: %s" % target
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
        if stat.S_ISLNK(st.st_mode):
            raise HoldoutError("holdout feature file cannot be a symbolic link")
        if stat.S_ISREG(st.st_mode):
            found.append(fp)
    return found


def _verify_real_steps_dir(steps_dir: str, target: str) -> None:
    try:
        sst = os.lstat(steps_dir)
    except FileNotFoundError:
        raise HoldoutError("holdout steps directory not found for target: %s" % target) from None
    if stat.S_ISLNK(sst.st_mode) or not stat.S_ISDIR(sst.st_mode):
        raise HoldoutError("holdout steps path is not a real directory for target: %s" % target)
    for name in sorted(os.listdir(steps_dir)):
        if not name.endswith(".py"):
            continue
        fp = os.path.join(steps_dir, name)
        fst = os.lstat(fp)
        if stat.S_ISLNK(fst.st_mode):
            raise HoldoutError("holdout steps file cannot be a symbolic link")


def _end_group(pgid: int) -> None:
    """End every process still in the attempt's own process group."""
    try:
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def _run_attempt(cmd: List[str], cwd: str, env: Mapping[str, str], timeout: float) -> int:
    """Run one attempt of gherkin-run in a process group of its own, its output discarded so no
    pipe can hold the run; whatever ends the attempt, every process left in the group is ended.
    """
    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        env=dict(env),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        try:
            return proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            raise HoldoutError(
                "holdout run exceeded its time bound of %g s" % timeout
            ) from None
    finally:
        _end_group(proc.pid)
        if proc.returncode is None:
            proc.wait()


def run_holdouts(
    product_repo,
    target: str,
    *,
    conn=None,
    retries: int = 0,
    decrypt_fn: Optional[Callable[[str, str], None]] = None,
    gherkin_run: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    timeout: float = RUN_TIMEOUT_SEC,
) -> Dict[str, Any]:
    """Execute blind holdouts for `<target>` and return ONLY counts and failed allowed tags.

    Automatic retries are strictly capped at `MAX_RETRIES` (1); passing `retries > 1` or
    `retries < 0` raises `HoldoutUsageError` (`HoldoutError` + `ValueError`). Any optional
    ciphertext decryption runs inside a mode-0700 supervisor temp directory wiped in `finally`.
    Each attempt is bounded by `timeout` seconds (`RUN_TIMEOUT_SEC`); a run past it raises
    `HoldoutError` and is not retried, and every process left in the attempt's process group is
    ended whatever ends the attempt.
    """
    if isinstance(retries, bool) or not isinstance(retries, int) or retries < 0:
        raise HoldoutUsageError("retries must be a non-negative integer")
    if retries > MAX_RETRIES:
        raise HoldoutUsageError("retries cannot exceed %d" % MAX_RETRIES)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not timeout > 0:
        raise HoldoutUsageError("timeout must be a positive number of seconds")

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
    max_attempts = 1 + retries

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
        _verify_real_steps_dir(steps_dir, target)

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
            # Blindness invariant: stdout and stderr go to the null device, never kept.
            returncode = _run_attempt(cmd, target_checkout, child_env, timeout)
            try:
                rst = os.lstat(report_path)
            except FileNotFoundError:
                rst = None
            if (
                returncode not in (0, 1)
                or rst is None
                or stat.S_ISLNK(rst.st_mode)
                or not stat.S_ISREG(rst.st_mode)
            ):
                raise HoldoutError("holdout runner refused or produced no report")

            try:
                with open(report_path, "rb") as handle:
                    raw_text = handle.read().decode("utf-8")
            except (OSError, UnicodeDecodeError):
                raise HoldoutError("holdout report could not be read") from None

            parsed = parse_blind_report(raw_text)
            ok = returncode == 0 and parsed["failed"] == 0 and parsed["total"] > 0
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
