"""Zero-footprint external target driver (hq ADR 152).

Resolves `<product-repo>/targets/<name>/` for an external checkout from its root, any nested
subdirectory, or any linked worktree via `git rev-parse --git-common-dir` `realpath`.

Invariants:
- Writes zero files in the external repository.
- Refuses ambiguous product-root matches with exit code 2.
- Refuses network/transport/CA/credential/billing/write-allowlist keys in target-stub config with
  `<path>:<line>:` and exit code 2 so those controls stay user-home exclusive.
- Verifies live uncached `git status --porcelain` (and tracked `git ls-files`) for 0 suite or
  `.augment/` files in the external repository.

Standard library only (Python 3.9+).
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import subprocess
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import repo_config

PRODUCT_REPOS_ENV = "AGENTIK_PRODUCT_REPOS"
PRODUCT_REPO_ENV = "AGENTIK_PRODUCT_REPO"

PROMPT_CANDIDATES = (
    "prompt.md",
    "system-prompt.md",
    "CLAUDE.md",
    "instructions.md",
)

TARGET_CONFIG_CANDIDATES = (
    "config.yaml",
    "target.yaml",
)

FORBIDDEN_TARGET_KEYS = frozenset({
    "allow_api",
    "allow_write_repos",
    "anthropic_api_key",
    "anthropic_auth_token",
    "anthropic_base_url",
    "api_base_url",
    "api_enabled",
    "api_key",
    "api_proxy",
    "api_proxy_url",
    "auth_token",
    "base_url",
    "billing",
    "budget_usd",
    "ca_bundle",
    "ca_cert",
    "ca_path",
    "cost_cap",
    "cost_cap_usd",
    "custom_ca",
    "daily_budget_usd",
    "enable_api",
    "encrypted_api_key",
    "endpoint",
    "http_proxy",
    "https_proxy",
    "insecure",
    "max_budget_usd",
    "monthly_budget_usd",
    "openai_api_key",
    "proxy",
    "proxy_url",
    "spend_cap",
    "spend_cap_usd",
    "ssl_cert_file",
    "tls_ca",
    "verify_ssl",
    "write_allowlist",
    "write_repo_allowlist",
    "write_repos",
    "write_repositories",
})

_SUITE_DIR_PREFIXES = (
    ".claude",
    ".agentik",
    ".augment",
)

_LEDGER_DIR = "decision" + "s"

_SUITE_EXACT_PATHS = frozenset({
    "claude.md",
    "agents.md",
    _LEDGER_DIR + ".md",
    _LEDGER_DIR + "/log.jsonl",
    "spec.md",
    "spec/log.jsonl",
    "preferences.md",
    "preferences/log.jsonl",
    "handoff.md",
    "suite.json",
    "agentik.yaml",
    ".agentik.yaml",
    ".augmentignore",
})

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


class ExternalTargetError(ValueError):
    """Refusal while resolving or validating an external target (exit 2)."""

    def __init__(self, message: str, *, exit_code: int = 2) -> None:
        super().__init__(message)
        self.exit_code = exit_code


@dataclasses.dataclass(frozen=True)
class ExternalTarget:
    name: str
    product_root: str
    target_dir: str
    repo_common_dir: str
    prompt_path: Optional[str]
    prompt_text: str
    config: Dict[str, Any]


@dataclasses.dataclass(frozen=True)
class CleanCheckResult:
    clean: bool
    repo_top: str
    offending_paths: Tuple[str, ...]
    porcelain_paths: Tuple[str, ...]
    tracked_paths: Tuple[str, ...]


def _clean_git_env(env: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    base = os.environ if env is None else env
    return {k: v for k, v in base.items() if k not in _GIT_ENV_STRIP}


def _run_git(cwd: str, *args: str, env: Optional[Mapping[str, str]] = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "--no-optional-locks", "-c", "core.quotePath=false", "-C", cwd, *args],
        capture_output=True,
        env=_clean_git_env(env),
        timeout=10.0,
    )


def git_common_dir(path: str, env: Optional[Mapping[str, str]] = None) -> Optional[str]:
    """Return canonical `realpath` of git common dir for `path` (root, subdir, or worktree)."""
    if not path or not os.path.isdir(path):
        return None
    try:
        proc = _run_git(path, "rev-parse", "--git-common-dir", env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    raw = proc.stdout.decode("utf-8", errors="replace").strip()
    if not raw:
        return None
    if not os.path.isabs(raw):
        raw = os.path.join(os.path.realpath(path), raw)
    return repo_config.disk_case(os.path.realpath(raw))


def git_toplevel(path: str, env: Optional[Mapping[str, str]] = None) -> Optional[str]:
    """Return canonical `realpath` of git top-level directory for `path`, else None. One final
    line feed ends git's answer; every other blank is the folder's name."""
    if not path or not os.path.isdir(path):
        return None
    try:
        proc = _run_git(path, "rev-parse", "--show-toplevel", env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    raw = proc.stdout.decode("utf-8", errors="replace")
    raw = raw[:-1] if raw.endswith("\n") else raw
    if not raw:
        return None
    return repo_config.disk_case(os.path.realpath(raw))


def _is_within(child: str, parent: str) -> bool:
    if child == parent:
        return True
    prefix = parent.rstrip(os.sep) + os.sep
    return child.startswith(prefix)


def _check_non_network_keys(
    obj: Any,
    where: Dict[Tuple[Any, ...], int],
    cfg_path: str,
    prefix: Tuple[Any, ...] = (),
) -> None:
    """Refuse forbidden network/transport/CA/billing/credential/write-allowlist keys with file:line."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            key_path = prefix + (k,)
            norm_k = re.sub(r"[-.]+", "_", str(k).strip().lower())
            if norm_k in FORBIDDEN_TARGET_KEYS:
                ln = where.get(key_path)
                loc = f"{cfg_path}:{ln}" if ln is not None else cfg_path
                raise ExternalTargetError(
                    f"{loc}: forbidden user-home-only key {k!r} in external target config"
                )
            _check_non_network_keys(v, where, cfg_path, key_path)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _check_non_network_keys(item, where, cfg_path, prefix + (idx,))


def _load_target_stub_config(target_dir: str) -> Dict[str, Any]:
    for name in TARGET_CONFIG_CANDIDATES:
        candidate = os.path.join(target_dir, name)
        if not os.path.lexists(candidate):
            continue
        real_cand = repo_config.disk_case(os.path.realpath(candidate))
        if not _is_within(real_cand, target_dir):
            raise ExternalTargetError(
                f"{candidate}: target config symlink escapes {target_dir}"
            )
        if not os.path.isfile(real_cand):
            raise ExternalTargetError(f"{candidate}: target config is not a regular file")
        try:
            with open(real_cand, "rb") as fh:
                raw = fh.read()
            text = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise ExternalTargetError(f"{candidate}: cannot read target config: {exc}")
        try:
            doc, where = repo_config.load(text, candidate)
        except repo_config.RepoConfigError as exc:
            raise ExternalTargetError(str(exc))
        _check_non_network_keys(doc, where, candidate)
        return doc
    return {}


def _load_target_prompt(target_dir: str, config: Mapping[str, Any]) -> Tuple[Optional[str], str]:
    explicit = config.get("prompt_file")
    candidates: List[str] = []
    if explicit is not None:
        if not isinstance(explicit, str) or not explicit.strip():
            raise ExternalTargetError(f"{target_dir}: prompt_file must be a non-empty relative path")
        if os.path.isabs(explicit) or ".." in explicit.replace("\\", "/").split("/"):
            raise ExternalTargetError(
                f"{target_dir}: prompt_file {explicit!r} must stay within target directory"
            )
        candidates.append(explicit)
    else:
        candidates.extend(PROMPT_CANDIDATES)

    for rel in candidates:
        cand = os.path.join(target_dir, rel)
        if not os.path.lexists(cand):
            if explicit is not None:
                raise ExternalTargetError(f"{cand}: configured prompt_file does not exist")
            continue
        real_cand = repo_config.disk_case(os.path.realpath(cand))
        if not _is_within(real_cand, target_dir):
            raise ExternalTargetError(f"{cand}: prompt stub escapes target directory {target_dir}")
        if not os.path.isfile(real_cand):
            raise ExternalTargetError(f"{cand}: prompt stub is not a regular file")
        try:
            with open(real_cand, "rb") as fh:
                raw = fh.read()
        except OSError as exc:
            raise ExternalTargetError(f"{cand}: cannot read prompt stub: {exc}")
        try:
            text = raw.decode("utf-8").strip()
        except UnicodeDecodeError as exc:
            raise ExternalTargetError(f"{cand}: prompt stub is not valid UTF-8: {exc}") from None
        return real_cand, text
    return None, ""


def _product_roots_from_env(env: Optional[Mapping[str, str]] = None) -> List[str]:
    source = os.environ if env is None else env
    raw_list: List[str] = []
    multi = str(source.get(PRODUCT_REPOS_ENV) or "").strip()
    if multi:
        for item in multi.split(os.pathsep):
            item = item.strip()
            if item:
                raw_list.append(item)
    single = str(source.get(PRODUCT_REPO_ENV) or "").strip()
    if single:
        raw_list.append(single)
    return raw_list


def _target_repo_path(product_root: str, merged_cfg: Mapping[str, Any]) -> Optional[str]:
    for key in ("repo", "path", "checkout"):
        val = merged_cfg.get(key)
        if isinstance(val, str) and val.strip():
            raw = os.path.expanduser(val.strip())
            if not os.path.isabs(raw):
                raw = os.path.join(product_root, raw)
            return raw
    return None


def resolve_external_target(
    cwd: str,
    *,
    product_roots: Optional[Sequence[str]] = None,
    env: Optional[Mapping[str, str]] = None,
) -> Optional[ExternalTarget]:
    """Resolve `<product-repo>/targets/<name>/` for `cwd` via git common-dir `realpath`.

    Returns `None` if `cwd` is not in a git repo, already declares a `role:` of its own, or
    matches no active target. Raises `ExternalTargetError` (exit_code=2) on ambiguous matches or
    invalid/forbidden target configuration. Writes zero files.
    """
    target_common = git_common_dir(cwd, env=env)
    if target_common is None:
        return None

    target_top = git_toplevel(cwd, env=env)
    if target_top is not None:
        try:
            own_rc = repo_config.read(target_top)
        except repo_config.RepoConfigError:
            own_rc = None
        if own_rc is not None and own_rc.role is not None:
            return None

    roots_in = list(product_roots) if product_roots is not None else _product_roots_from_env(env)
    dedup_roots: List[str] = []
    seen_roots = set()
    for r in roots_in:
        if not r or not os.path.isdir(r):
            continue
        real_r = repo_config.disk_case(os.path.realpath(r))
        if real_r not in seen_roots:
            seen_roots.add(real_r)
            dedup_roots.append(real_r)

    matches: List[ExternalTarget] = []
    for prod_root in dedup_roots:
        try:
            prod_rc = repo_config.read(prod_root)
        except repo_config.RepoConfigError as exc:
            raise ExternalTargetError(str(exc))
        if prod_rc.role != "product":
            continue

        manifest_targets = dict(prod_rc.targets or {})
        targets_base = os.path.join(prod_root, "targets")
        real_targets_base: Optional[str] = None
        if os.path.lexists(targets_base):
            cand_targets_base = repo_config.disk_case(os.path.realpath(targets_base))
            if not _is_within(cand_targets_base, prod_root):
                raise ExternalTargetError(
                    f"{targets_base}: targets directory symlink escapes {prod_root}"
                )
            if os.path.isdir(cand_targets_base):
                real_targets_base = cand_targets_base

        # Validate manifest targets entries for forbidden keys too
        if prod_rc.path and manifest_targets:
            try:
                with open(prod_rc.path, "r", encoding="utf-8") as fh:
                    doc, where = repo_config.load(fh.read(), prod_rc.path)
            except (OSError, repo_config.RepoConfigError):
                doc, where = {}, {}
            if isinstance(doc.get("targets"), dict):
                _check_non_network_keys(doc["targets"], where, prod_rc.path, ("targets",))

        candidate_names = set(manifest_targets.keys())
        if real_targets_base is not None:
            try:
                for entry in os.listdir(real_targets_base):
                    if not entry.startswith(".") and os.path.isdir(os.path.join(real_targets_base, entry)):
                        candidate_names.add(entry)
            except OSError:
                pass

        for name in sorted(candidate_names):
            if "/" in name or "\\" in name or name in ("", ".", ".."):
                raise ExternalTargetError(
                    f"{prod_root}: invalid target name {name!r}"
                )
            tdir = os.path.join(prod_root, "targets", name)
            stub_cfg: Dict[str, Any] = {}
            real_tdir = tdir
            if os.path.lexists(tdir):
                real_tdir = repo_config.disk_case(os.path.realpath(tdir))
                if real_targets_base is None or not _is_within(real_tdir, real_targets_base):
                    raise ExternalTargetError(
                        f"{tdir}: target directory symlink escapes {targets_base}"
                    )
                if os.path.isdir(real_tdir):
                    stub_cfg = _load_target_stub_config(real_tdir)

            merged: Dict[str, Any] = {}
            if isinstance(manifest_targets.get(name), dict):
                merged.update(manifest_targets[name])
            merged.update(stub_cfg)

            if merged.get("active") is False:
                continue

            repo_path = _target_repo_path(prod_root, merged)
            if not repo_path:
                continue
            cand_common = git_common_dir(repo_path, env=env)
            if cand_common is None or cand_common != target_common:
                continue

            prompt_path: Optional[str] = None
            prompt_text = ""
            if os.path.isdir(real_tdir):
                prompt_path, prompt_text = _load_target_prompt(real_tdir, merged)

            matches.append(
                ExternalTarget(
                    name=name,
                    product_root=prod_root,
                    target_dir=real_tdir,
                    repo_common_dir=target_common,
                    prompt_path=prompt_path,
                    prompt_text=prompt_text,
                    config=merged,
                )
            )

    if not matches:
        return None
    if len(matches) > 1:
        desc = ", ".join(f"{m.product_root}/targets/{m.name}" for m in matches)
        raise ExternalTargetError(
            f"ambiguous external target match for {target_common}: {desc}"
        )
    return matches[0]


def _is_suite_or_augment_path(rel_path: str) -> bool:
    norm = rel_path.strip().replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    norm = norm.rstrip("/")
    if not norm:
        return False
    low = norm.casefold()
    if low in _SUITE_EXACT_PATHS:
        return True
    segments = [s for s in low.split("/") if s and s != "."]
    if any(seg in _SUITE_DIR_PREFIXES for seg in segments):
        return True
    if segments and segments[-1] in (".augmentignore", ".agentik.yaml"):
        return True
    return False


def verify_external_clean(
    repo_path: str,
    *,
    env: Optional[Mapping[str, str]] = None,
) -> CleanCheckResult:
    """Verify via live uncached `git status --porcelain` and `git ls-files` that 0 suite or
    `.augment/` files exist in the external repository. Writes zero files.
    """
    top = git_toplevel(repo_path, env=env)
    if top is None:
        raise ExternalTargetError(f"{repo_path}: not inside a git work tree")

    try:
        status_proc = subprocess.run(
            [
                "git",
                "--no-optional-locks",
                "-c",
                "core.quotePath=false",
                "-c",
                "core.excludesFile=/dev/null",
                "-C",
                top,
                "status",
                "--porcelain=v1",
                "-z",
                "--untracked-files=all",
                "--ignored=matching",
                "--no-renames",
            ],
            capture_output=True,
            env=_clean_git_env(env),
            timeout=10.0,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ExternalTargetError(f"{top}: git status failed: {exc}") from None
    if status_proc.returncode != 0:
        err = status_proc.stderr.decode("utf-8", errors="replace").strip()
        raise ExternalTargetError(f"{top}: git status failed: {err}")

    porcelain_paths: List[str] = []
    ignored_paths: List[str] = []
    for entry in status_proc.stdout.decode("utf-8", errors="replace").split("\0"):
        if len(entry) > 3:
            p = entry[3:]
            if entry[:2] == "!!":
                ignored_paths.append(p)
            else:
                porcelain_paths.append(p)

    try:
        ls_proc = _run_git(top, "ls-files", "-z", env=env)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ExternalTargetError(f"{top}: git ls-files failed: {exc}") from None
    if ls_proc.returncode != 0:
        err = ls_proc.stderr.decode("utf-8", errors="replace").strip()
        raise ExternalTargetError(f"{top}: git ls-files failed: {err}")
    tracked_paths = [
        entry
        for entry in ls_proc.stdout.decode("utf-8", errors="replace").split("\0")
        if entry
    ]

    offending = sorted({
        p for p in (porcelain_paths + ignored_paths + tracked_paths) if _is_suite_or_augment_path(p)
    })
    return CleanCheckResult(
        clean=len(offending) == 0,
        repo_top=top,
        offending_paths=tuple(offending),
        porcelain_paths=tuple(sorted(set(porcelain_paths))),
        tracked_paths=tuple(sorted(set(tracked_paths))),
    )


def main(argv: Sequence[str]) -> int:
    """`<cwd> [--product-root DIR ...]`: print resolved external target JSON or exit 2."""
    args = list(argv)
    if not args or args[0].startswith("-"):
        print(
            "usage: python3 -I -m agentik_core.external_target <cwd> [--product-root DIR ...]",
            file=sys.stderr,
        )
        return 2
    cwd = args.pop(0)
    roots: List[str] = []
    while args:
        flag = args.pop(0)
        if flag == "--product-root" and args:
            roots.append(args.pop(0))
        else:
            print(
                "usage: python3 -I -m agentik_core.external_target <cwd> [--product-root DIR ...]",
                file=sys.stderr,
            )
            return 2
    try:
        resolved = resolve_external_target(cwd, product_roots=roots if roots else None)
    except ExternalTargetError as exc:
        print(str(exc), file=sys.stderr)
        return exc.exit_code
    payload = dataclasses.asdict(resolved) if resolved is not None else None
    print(json.dumps(payload, sort_keys=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
