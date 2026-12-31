"""agentik_core.repo_cli: `agentik repo` (R4) and `agentik target` (R5).

Deduplicates checkouts by git common-dir (st_dev, st_ino) + disk_case(realpath),
classifies product|managed|content|external|unconfigured via repo_config.read,
validates CLAUDE.md/AGENTS.md per Draft 155, reports active leases and cleanliness,
and registers/verifies external target stubs under <product-repo>/targets/<name>/
with zero files written in external checkouts.

Python 3.9 floor; standard library + agentik_core + agentik_term.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import os
import re
import shlex
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata
from typing import Any, Dict, List, Optional, Sequence, Tuple

from agentik_term import term

from . import repo_config, state_db

__all__ = [
    "REPO_SCHEMA",
    "TARGET_SCHEMA",
    "SUITE_FILES",
    "canonical_repo_identity",
    "discover_targets",
    "validate_instructions",
    "verify_external_checkout",
    "run_repo",
    "run_target",
    "cmd_repo",
    "cmd_target",
]

REPO_SCHEMA = "agentik.repo/1"
TARGET_SCHEMA = "agentik.target/1"
TARGET_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*\Z")
_SURROGATE_BAD = re.compile(r"[\ud800-\udfff]")
GIT_TIMEOUT = 10
# Left out of every git call's environment: each names a repository, a work tree or an index
# other than the folder `-C` gives (a hook's git exports them).
GIT_LOCATION_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE")

# Suite-owned filenames/folders checked in external targets (case-folded comparison).
# .claude and .augment are ALWAYS refused in external targets; the rest are refused
# when untracked or newly added (HEAD-tracked upstream files are tolerated).
FORBIDDEN_EXTERNAL_DIRS = frozenset({".claude", ".augment"})
SUITE_FILES = frozenset({
    "claude.md",
    "agents.md",
    "decisions.md",
    "spec.md",
    "handoff.md",
    "nice_to_have.md",
    "open-questions.md",
    "preferences.md",
    ".agentik",
    "decisions",
    "spec",
    "requirements",
    "holdouts",
})


def _make_term(out=None, err=None, env=None, flags: Optional[Dict[str, Any]] = None,
               json_mode: bool = False) -> term.Term:
    env_map = os.environ if env is None else env
    fl = flags if isinstance(flags, dict) else {}
    return term.Term(
        no_color=bool(fl.get("no_color", False)),
        quiet=bool(json_mode or fl.get("json_mode", False)),
        env=env_map,
        out=sys.stdout if out is None else out,
        err=sys.stderr if err is None else err,
        plain=bool(fl.get("plain", False)),
        force_color=bool(fl.get("force_color", False)),
        ascii_mode=bool(fl.get("ascii_mode", False)),
        accessible=bool(fl.get("accessible", False)),
        accessible_env="AGENTIK_ACCESSIBLE",
    )


def _emit_error(t: term.Term, schema: str, label: str, code: str, message: str,
                *, fix: str = "", json_mode: bool = False, exit_code: int = 2,
                extra: Optional[Dict[str, Any]] = None) -> int:
    if json_mode:
        err_obj: Dict[str, Any] = {"code": code, "message": message, "remedy": fix or None}
        if extra:
            err_obj.update(extra)
        t.json({"schema": schema, "ok": False, "error": err_obj})
        return exit_code
    state = "refused" if exit_code == 2 else ("unknown" if exit_code == 3 else "failed")
    t.refusal_card(
        label=label,
        state=state,
        why=message,
        fix=fix,
        next_command=bool(fix),
        err=True,
    )
    return exit_code


def _git_env(env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """A copy of the caller's environment without git's location variables, so git answers
    for the folder it is given (`-C`), not for a repository a hook or a caller exported (F-B4).
    The caller's mapping is not changed."""
    base = dict(os.environ if env is None else env)
    for name in GIT_LOCATION_VARS:
        base.pop(name, None)
    return base


def _git_run_bytes(repo_dir: str, args: Sequence[str],
                   env: Optional[Dict[str, str]] = None) -> Tuple[int, bytes, str]:
    """Run git and return its standard output as bytes, untranslated: a path that holds a
    carriage return or is not UTF-8 reaches the caller as git wrote it."""
    cmd = ["git", "--no-optional-locks", "-C", repo_dir] + list(args)
    try:
        proc = subprocess.run(
            cmd,
            env=_git_env(env),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=GIT_TIMEOUT,
        )
        return proc.returncode, proc.stdout, proc.stderr.decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, b"", str(exc)


def _git_run(repo_dir: str, args: Sequence[str], env: Optional[Dict[str, str]] = None) -> Tuple[int, str, str]:
    """Run git; its output is decoded as `os.fsdecode` does, with no newline translation, so
    no decode error leaves this function."""
    rc, out, err = _git_run_bytes(repo_dir, args, env=env)
    return rc, os.fsdecode(out), err


def _rev_parse_paths(real: str, env: Optional[Dict[str, str]] = None) -> Optional[Tuple[str, str]]:
    """(the top, the common git directory) as git prints them, or None outside a work tree.

    Each value is one line that ends at a line feed alone, so a carriage return, a form feed or
    U+2028 in a folder's name stays in the path. Where a path holds a line feed, the two lines
    cannot be told apart, and git is asked for each value alone."""
    rc, out, _ = _git_run(real, ["rev-parse", "--show-toplevel", "--git-common-dir"], env=env)
    if rc != 0:
        return None
    parts = out.split("\n")
    if len(parts) == 3 and parts[2] == "":
        top, common = parts[0], parts[1]
    else:
        rc_top, top, _ = _git_run(real, ["rev-parse", "--show-toplevel"], env=env)
        rc_common, common, _ = _git_run(real, ["rev-parse", "--git-common-dir"], env=env)
        if rc_top != 0 or rc_common != 0 or not top.endswith("\n") or not common.endswith("\n"):
            return None
        top, common = top[:-1], common[:-1]
    if not top or not common:
        return None
    return top, common


def canonical_repo_identity(path: str, env: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Resolve canonical repository identity using git common-dir (st_dev, st_ino) + disk_case(realpath)."""
    real = repo_config.disk_case(os.path.realpath(path))
    paths = _rev_parse_paths(real, env=env)
    if paths is not None:
        raw_top, raw_common = paths
        top_abs = raw_top if os.path.isabs(raw_top) else os.path.join(real, raw_top)
        common_abs = raw_common if os.path.isabs(raw_common) else os.path.join(real, raw_common)
        top_real = repo_config.disk_case(os.path.realpath(top_abs))
        common_real = repo_config.disk_case(os.path.realpath(common_abs))
        try:
            st = os.stat(common_real)
            dev_ino = (st.st_dev, st.st_ino)
        except OSError:
            st = os.stat(top_real)
            dev_ino = (st.st_dev, st.st_ino)
        primary_top = top_real
        if os.path.basename(common_real) == ".git":
            cand_primary = os.path.dirname(common_real)
            if os.path.isdir(cand_primary):
                primary_top = repo_config.disk_case(os.path.realpath(cand_primary))
        return {
            "is_git": True,
            "dev": dev_ino[0],
            "ino": dev_ino[1],
            "common_dir": common_real,
            "top": top_real,
            "primary_top": primary_top,
            "id": common_real,
        }
    st = os.stat(real)
    return {
        "is_git": False,
        "dev": st.st_dev,
        "ino": st.st_ino,
        "common_dir": None,
        "top": real,
        "primary_top": real,
        "id": real,
    }


def _git_cleanliness(top: str, is_git: bool, env: Optional[Dict[str, str]] = None) -> Tuple[Optional[bool], Optional[int]]:
    if not is_git:
        return None, None
    rc, out, _ = _git_run(
        top,
        ["status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames"],
        env=env,
    )
    if rc != 0:
        return None, None
    entries = [e for e in out.split("\0") if e]
    return (len(entries) == 0), len(entries)


def _git_worktrees(top: str, is_git: bool, env: Optional[Dict[str, str]] = None) -> List[str]:
    """The repository's work trees, each path as git wrote it: the list is read at NUL (`-z`)
    and no path is stripped, so a line feed, a carriage return, a form feed or U+2028 in a
    folder's name stays in it. A git too old for `-z` (before 2.36) is read by lines, as
    before."""
    if not is_git:
        return [top]
    rc, raw, _ = _git_run_bytes(top, ["worktree", "list", "--porcelain", "-z"], env=env)
    if rc == 0:
        fields = [os.fsdecode(f) for f in raw.split(b"\0")]
    else:
        rc, out, _ = _git_run(top, ["worktree", "list", "--porcelain"], env=env)
        if rc != 0:
            return [top]
        fields = [ln.strip() for ln in out.split("\n")]
    trees: List[str] = []
    for field in fields:
        if field.startswith("worktree "):
            wt = field[len("worktree "):]
            if wt:
                trees.append(repo_config.disk_case(os.path.realpath(wt)))
    return trees or [top]


def validate_instructions(top: str, posture: str) -> Dict[str, Any]:
    """Validate CLAUDE.md and AGENTS.md per Draft 155.

    CLAUDE.md and AGENTS.md must be regular files (by lstat), with one exception:
    AGENTS.md may be a symbolic link iff ALL FOUR hold:
      1. posture == "content" (role: content)
      2. Neither DECISIONS.md nor decisions/ exists in top (case-insensitive)
      3. os.readlink(AGENTS.md) == "CLAUDE.md" (exact text)
      4. "CLAUDE.md" is in os.listdir(top) in exact case and is a regular file by lstat
    """
    errors: List[str] = []
    try:
        entries = os.listdir(top)
    except OSError as exc:
        return {
            "ok": False,
            "claude_md": "unreadable",
            "agents_md": "unreadable",
            "errors": ["cannot list %s: %s" % (top, exc.strerror or exc)],
        }

    folded = {name.casefold() for name in entries}
    claude_state = "absent"
    agents_state = "absent"
    claude_exact_regular = False
    claude_has_symlink = False

    for cname in sorted(e for e in entries if e.casefold() == "claude.md"):
        cpath = os.path.join(top, cname)
        try:
            cst = os.lstat(cpath)
            if stat.S_ISLNK(cst.st_mode):
                claude_state = "symlink"
                claude_has_symlink = True
                errors.append("%s is a symbolic link, must be a regular file" % cname)
            elif stat.S_ISREG(cst.st_mode):
                if cname == "CLAUDE.md":
                    if not claude_has_symlink:
                        claude_state = "regular"
                    claude_exact_regular = True
                elif claude_state == "absent":
                    claude_state = "regular_wrong_case"
            else:
                claude_state = "other"
                errors.append("%s is not a regular file" % cname)
        except OSError as exc:
            claude_state = "unreadable"
            errors.append("cannot stat %s: %s" % (cname, exc.strerror or exc))

    if claude_has_symlink:
        claude_exact_regular = False

    for aname in sorted(e for e in entries if e.casefold() == "agents.md"):
        apath = os.path.join(top, aname)
        try:
            ast = os.lstat(apath)
            if stat.S_ISREG(ast.st_mode):
                if agents_state == "absent":
                    agents_state = "regular" if aname == "AGENTS.md" else "regular_wrong_case"
            elif stat.S_ISLNK(ast.st_mode):
                link_text = os.readlink(apath)
                has_ledger = ("decisions.md" in folded) or ("decisions" in folded)
                reasons: List[str] = []
                if aname != "AGENTS.md":
                    reasons.append("%s must be exact-case AGENTS.md" % aname)
                if posture != "content":
                    reasons.append("role is %s, requires role: content" % posture)
                if has_ledger:
                    reasons.append("DECISIONS.md or decisions/ exists in folder")
                if link_text != "CLAUDE.md":
                    reasons.append("readlink is %r, must be exactly 'CLAUDE.md'" % link_text)
                if not claude_exact_regular:
                    reasons.append("CLAUDE.md must exist in exact case as a regular file")
                if reasons:
                    agents_state = "symlink_refused"
                    errors.append("%s symlink refused: %s" % (aname, ", ".join(reasons)))
                else:
                    agents_state = "symlink_allowed"
            else:
                agents_state = "other"
                errors.append("%s is not a regular file" % aname)
        except OSError as exc:
            agents_state = "unreadable"
            errors.append("cannot stat %s: %s" % (aname, exc.strerror or exc))

    return {
        "ok": len(errors) == 0,
        "claude_md": claude_state,
        "agents_md": agents_state,
        "errors": errors,
    }


def _read_target_stub(stub_dir: str, name: str) -> Optional[Dict[str, Any]]:
    yaml_path = os.path.join(stub_dir, "target.yaml")
    if not os.path.isfile(yaml_path):
        return None
    with open(yaml_path, "rb") as fh:
        text = fh.read().decode("utf-8")
    doc, where = _load_stub(text, yaml_path)
    for key in ("name", "checkout_path", "common_dir"):
        val = doc.get(key)
        if val is None or isinstance(val, str):
            continue
        if key == "name" and isinstance(val, (bool, int, float)):
            # An earlier `target add` wrote the name unquoted (`name: 007`): the name is the
            # scalar's own characters, never the number or boolean YAML reads in them.
            doc[key] = _plain_scalar_text(text, where[(key,)])
            continue
        raise repo_config.RepoConfigError(
            yaml_path, where.get((key,)), "%s is a %s, not a string" % (key, type(val).__name__))
    return {
        "name": doc.get("name") or name,
        "stub_dir": repo_config.disk_case(os.path.realpath(stub_dir)),
        "target_yaml": yaml_path,
        "checkout_path": doc.get("checkout_path"),
        "common_dir": doc.get("common_dir"),
        "branch_policy": "pr" if doc.get("branch_policy") is None else doc.get("branch_policy"),
        "worktree": "required" if doc.get("worktree") is None else doc.get("worktree"),
    }


# `repo_config.load`'s reason for a float beyond a double's range: the one refusal the stub's
# second read answers.
_FLOAT_OVERFLOW = "a float that is not finite: it overflows a double"


def _load_stub(text: str, yaml_path: str):
    """`repo_config.load` of a stub. Where the load is refused because the plain scalar of a
    top-level `name:` line is a float beyond a double's range, and that scalar is a name
    `target add` admits (an earlier `add` wrote `name: 1.5e999`), the stub is read again with
    that scalar quoted, and the name is the scalar's characters as written. Every other
    refusal stands, a tab or control character on the `name:` line among them."""
    try:
        return repo_config.load(text, yaml_path)
    except repo_config.RepoConfigError as exc:
        if exc.reason != _FLOAT_OVERFLOW:
            raise
        lines = text.split("\n")
        ln = exc.line
        if ln is None or not 1 <= ln <= len(lines):
            raise
        m = repo_config._KEY.match(lines[ln - 1].rstrip("\r").rstrip(" "))
        if not m or m.group(1) != "name":
            raise
        written = _plain_scalar_text(text, ln)
        if not TARGET_NAME_RE.match(written):
            raise
        lines[ln - 1] = "name: " + _yaml_quote(written)
        return repo_config.load("\n".join(lines), yaml_path)


def _plain_scalar_text(text: str, line: int) -> str:
    """The plain scalar on a top-level `key: value` line of `text` (1-based `line`), as written:
    its trailing comment and spaces cut, as `repo_config.load` cuts them before it reads one."""
    raw = text.split("\n")[line - 1]
    if raw.endswith("\r"):
        raw = raw[:-1]
    m = repo_config._KEY.match(raw.lstrip(" ").rstrip(" "))
    rest = ((m.group(2) or "") if m else "").strip(" ")
    cut = rest.find(" #")
    return rest[:cut].rstrip(" ") if cut >= 0 else rest


def _unreadable_stub(stub_dir: str, name: str, exc: BaseException) -> Dict[str, Any]:
    """A stub whose `target.yaml` the reader refuses, or which is not UTF-8: an entry that
    carries the reader's reason, so one bad stub fails only itself (F-B9)."""
    if isinstance(exc, UnicodeDecodeError):
        reason = "%s: not UTF-8 (%s)" % (os.path.join(stub_dir, "target.yaml"), exc.reason)
    else:
        reason = str(exc)
    return {
        "name": name,
        "stub_dir": repo_config.disk_case(os.path.realpath(stub_dir)),
        "target_yaml": os.path.join(stub_dir, "target.yaml"),
        "checkout_path": None,
        "common_dir": None,
        "branch_policy": None,
        "worktree": None,
        "error": {"code": "invalid_target_yaml", "reason": reason},
    }


def discover_targets(product_repo: str) -> Dict[str, Dict[str, Any]]:
    """Read active targets from <product-repo>/targets/<name>/target.yaml and config targets:."""
    real_prod = repo_config.disk_case(os.path.realpath(product_repo))
    found: Dict[str, Dict[str, Any]] = {}
    targets_dir = os.path.join(real_prod, "targets")
    if os.path.isdir(targets_dir):
        for entry in sorted(os.listdir(targets_dir)):
            sub = os.path.join(targets_dir, entry)
            if os.path.isdir(sub) and not os.path.islink(sub):
                try:
                    stub = _read_target_stub(sub, entry)
                except (repo_config.RepoConfigError, UnicodeDecodeError, OSError) as exc:
                    found.setdefault(entry, _unreadable_stub(sub, entry, exc))
                    continue
                if stub is not None:
                    found[stub["name"]] = stub
    rc = repo_config.read(real_prod)
    if rc.role == "product" and rc.targets:
        for name, cfg in sorted(rc.targets.items()):
            if name not in found and isinstance(cfg, dict):
                wrong = [k for k in ("checkout_path", "path", "common_dir")
                         if cfg.get(k) is not None and not isinstance(cfg.get(k), str)]
                if wrong:
                    # One entry with a path that is not a string fails itself alone, as a
                    # refused stub does: no caller passes it to `os.path`.
                    exc = repo_config.RepoConfigError(
                        os.path.join(real_prod, rc.path or ""), None, "targets: %s: %s is a %s, not a string"
                        % (name, wrong[0], type(cfg.get(wrong[0])).__name__))
                    found[name] = _unreadable_stub(os.path.join(targets_dir, name), name, exc)
                    continue
                found[name] = {
                    "name": name,
                    "stub_dir": os.path.join(targets_dir, name),
                    "target_yaml": os.path.join(targets_dir, name, "target.yaml"),
                    "checkout_path": cfg.get("checkout_path") or cfg.get("path"),
                    "common_dir": cfg.get("common_dir"),
                    "branch_policy": cfg.get("branch_policy") or "pr",
                    "worktree": cfg.get("worktree") or "required",
                }
    return found


def _match_external_target(ident: Dict[str, Any], product_repos: Sequence[str],
                           env: Optional[Dict[str, str]] = None) -> Optional[Dict[str, Any]]:
    """Return matching target stub if `ident` is governed by an active product target stub."""
    want_dev_ino = (ident["dev"], ident["ino"])
    want_id = ident["id"]
    want_top = ident["top"]
    for prod in product_repos:
        if not os.path.isdir(prod):
            continue
        try:
            rc = repo_config.read(prod)
        except repo_config.RepoConfigError:
            continue
        if rc.role != "product":
            continue
        try:
            targets = discover_targets(prod)
        except (OSError, UnicodeDecodeError, repo_config.RepoConfigError):
            continue
        for stub in targets.values():
            cpath = stub.get("checkout_path")
            cdir = stub.get("common_dir")
            if cdir and cdir == want_id:
                return stub
            if cpath and os.path.isdir(cpath):
                try:
                    t_ident = canonical_repo_identity(cpath, env=env)
                    if (t_ident["dev"], t_ident["ino"]) == want_dev_ino or t_ident["top"] == want_top:
                        return stub
                except OSError:
                    continue
            elif cpath and repo_config.disk_case(os.path.realpath(cpath)) == want_top:
                return stub
    return None


def _active_leases_for_repo(db_path: str, worktrees: Sequence[str], now: float) -> Tuple[List[Dict[str, Any]], bool]:
    """Return (active_leases, db_unknown)."""
    if not os.path.isfile(db_path):
        return [], False
    try:
        conn = state_db.open(db_path, readonly=True)
    except state_db.SchemaOld:
        raise
    except (state_db.StateError, sqlite3.Error, OSError):
        return [], True
    leases: List[Dict[str, Any]] = []
    seen = set()
    try:
        for wt in worktrees:
            h = state_db.holder(conn, wt, now=now)
            if h and h["checkout_path"] not in seen:
                seen.add(h["checkout_path"])
                leases.append(h)
    except (state_db.StateError, sqlite3.Error, OSError):
        # A `--db` that is no store (no lease table, or not a database): the leases are unknown.
        return [], True
    finally:
        conn.close()
    return leases, False


def _inspect_repo(path: str, product_repos: Sequence[str], db_path: str,
                  now: float, env: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    ident = canonical_repo_identity(path, env=env)
    top = ident["top"]
    rc = repo_config.read(top)  # raises RepoConfigError on flow YAML / unknown key
    target_stub = None
    if rc.role in ("product", "managed", "content"):
        posture = rc.role
    else:
        target_stub = _match_external_target(ident, product_repos, env=env)
        posture = "external" if target_stub is not None else "unconfigured"

    instructions = validate_instructions(top, posture)
    clean, dirty_count = _git_cleanliness(top, ident["is_git"], env=env)
    worktrees = _git_worktrees(top, ident["is_git"], env=env)
    leases, lease_unknown = _active_leases_for_repo(db_path, worktrees, now)

    return {
        "id": ident["id"],
        "dev": ident["dev"],
        "ino": ident["ino"],
        "top": top,
        "common_dir": ident["common_dir"],
        "is_git": ident["is_git"],
        "posture": posture,
        "role": rc.role,
        "schema": rc.schema,
        "config_path": rc.path,
        "target_name": target_stub["name"] if target_stub else None,
        "clean": clean,
        "dirty_count": dirty_count,
        "leases": leases,
        "leases_unknown": lease_unknown,
        "instructions": instructions,
    }


def _dedup_paths(paths: Sequence[str], env: Optional[Dict[str, str]] = None) -> List[str]:
    """Deduplicate input paths by git common-dir (st_dev, st_ino) + disk_case(realpath)."""
    key_to_idx: Dict[Tuple[int, int, str], int] = {}
    unique: List[str] = []
    for raw in paths:
        ident = canonical_repo_identity(raw, env=env)
        key = (ident["dev"], ident["ino"], ident["id"])
        if key in key_to_idx:
            idx = key_to_idx[key]
            if ident["top"] == ident.get("primary_top") and unique[idx] != ident["top"]:
                unique[idx] = ident["top"]
            continue
        key_to_idx[key] = len(unique)
        unique.append(ident["top"])
    return unique


def _head_tracked_paths(top: str, env: Optional[Dict[str, str]] = None) -> set:
    rc, out, _ = _git_run(top, ["ls-tree", "-r", "-z", "--name-only", "HEAD"], env=env)
    if rc != 0:
        return set()
    return {p for p in out.split("\0") if p}


def verify_external_checkout(ext_path: str, env: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Verify an external checkout per R5 (ADR 152).

    Exit semantics:
      - 3 (unknown): path unmounted / does not exist / not a directory
      - 1 (fail): .claude/ or .augment/ present, or untracked/newly-added suite files
        (tolerating HEAD-tracked upstream files), with non-destructive porcelain remediation only
      - 0 (ok): mounted and clean of forbidden/untracked suite files
    """
    if not ext_path or not os.path.exists(ext_path) or not os.path.isdir(ext_path):
        return {
            "state": "unknown",
            "exit_code": 3,
            "path": ext_path,
            "mounted": False,
            "violations": ["path is not mounted or does not exist: %s" % ext_path],
            "remedy": None,
        }

    ident = canonical_repo_identity(ext_path, env=env)
    top = ident["top"]
    violations: List[str] = []

    try:
        top_entries = sorted(os.listdir(top))
    except OSError as exc:
        return {
            "state": "unknown",
            "exit_code": 3,
            "path": top,
            "mounted": False,
            "violations": ["cannot read directory %s: %s" % (top, exc.strerror or exc)],
            "remedy": None,
        }

    # 1. .claude/ and .augment/ are always forbidden in external targets
    for entry in top_entries:
        if entry.casefold() in FORBIDDEN_EXTERNAL_DIRS:
            violations.append("forbidden directory or file present: %s" % entry)

    # 2. Check suite files: tolerate HEAD-tracked upstream files; refuse untracked/newly-added
    tracked_head = _head_tracked_paths(top, env=env) if ident["is_git"] else set()
    for tp in sorted(tracked_head):
        if any(part.casefold() in FORBIDDEN_EXTERNAL_DIRS for part in tp.split("/")):
            violations.append("forbidden directory or file tracked in git: %s" % tp)
    tracked_top_folded = {p.split("/", 1)[0].casefold() for p in tracked_head}

    for entry in top_entries:
        low = entry.casefold()
        if low in SUITE_FILES and low not in tracked_top_folded:
            violations.append("untracked suite file present: %s" % entry)

    # Also check git porcelain including ignored files for .claude/, .augment/, or untracked suite files
    git_status_unknown = False
    if ident["is_git"]:
        rc, out, _ = _git_run(
            top,
            ["status", "--porcelain=v1", "-z", "--untracked-files=all", "--ignored=matching", "--no-renames"],
            env=env,
        )
        if rc == 0:
            for item in out.split("\0"):
                if len(item) < 4:
                    continue
                xy, rel = item[:2], item[3:]
                first_part = rel.split("/", 1)[0].casefold()
                if any(part.casefold() in FORBIDDEN_EXTERNAL_DIRS for part in rel.split("/")):
                    msg = "forbidden directory or file in git status (%s): %s" % (xy.strip() or "?", rel)
                    if msg not in violations and ("forbidden directory or file present: " + rel.split("/", 1)[0]) not in violations:
                        violations.append(msg)
                elif first_part in SUITE_FILES and rel not in tracked_head and (xy in ("??", "!!") or "A" in xy):
                    msg = "untracked suite file in git status (%s): %s" % (xy.strip(), rel)
                    if msg not in violations and ("untracked suite file present: " + rel.split("/", 1)[0]) not in violations:
                        violations.append(msg)
        else:
            git_status_unknown = True

    if violations:
        remedy = "git -C %s status --short --ignored" % shlex.quote(top)
        return {
            "state": "fail",
            "exit_code": 1,
            "path": top,
            "common_dir": ident["common_dir"],
            "mounted": True,
            "violations": sorted(set(violations)),
            "remedy": remedy,
        }

    if git_status_unknown:
        return {
            "state": "unknown",
            "exit_code": 3,
            "path": top,
            "common_dir": ident["common_dir"],
            "mounted": True,
            "violations": ["git status probe failed in %s" % top],
            "remedy": "git -C %s status --short --ignored" % shlex.quote(top),
        }

    return {
        "state": "ok",
        "exit_code": 0,
        "path": top,
        "common_dir": ident["common_dir"],
        "mounted": True,
        "violations": [],
        "remedy": None,
    }


def _write_atomic_text(path: str, content: str, mode: int = 0o644) -> None:
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix="." + os.path.basename(path) + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            os.fchmod(fh.fileno(), mode)
            fh.write(content.encode("utf-8"))
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _yaml_quote(val: str) -> str:
    escaped = val.replace("\\", "\\\\").replace('"', '\\"')
    return '"%s"' % escaped


def _control_char(val: str) -> Optional[str]:
    """The first character of Unicode category `Cc`, or U+2028 or U+2029, in `val`; None where
    there is none. `repo_config.load` refuses each on a line, so none may enter `target.yaml`."""
    for ch in val:
        if ch in "\u2028\u2029" or unicodedata.category(ch) == "Cc":
            return ch
    return None


def _build_repo_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agentik repo", add_help=False)
    p.add_argument("--json", action="store_true", default=False)
    subs = p.add_subparsers(dest="subcommand")

    p_list = subs.add_parser("list", add_help=False)
    p_list.add_argument("paths", nargs="*")
    p_list.add_argument("--product-repo", action="append", dest="product_repos", default=None)
    p_list.add_argument("--db", default=None)
    p_list.add_argument("--json", action="store_true", default=argparse.SUPPRESS)

    p_status = subs.add_parser("status", add_help=False)
    p_status.add_argument("path", nargs="?", default=None)
    p_status.add_argument("--product-repo", action="append", dest="product_repos", default=None)
    p_status.add_argument("--db", default=None)
    p_status.add_argument("--json", action="store_true", default=argparse.SUPPRESS)

    return p


def _build_target_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agentik target", add_help=False)
    p.add_argument("--json", action="store_true", default=False)
    subs = p.add_subparsers(dest="subcommand")

    p_add = subs.add_parser("add", add_help=False)
    p_add.add_argument("name")
    p_add.add_argument("checkout_path")
    p_add.add_argument("--product-repo", default=None)
    p_add.add_argument("--branch-policy", default="pr")
    p_add.add_argument("--worktree", default="required")
    p_add.add_argument("--json", action="store_true", default=argparse.SUPPRESS)

    p_status = subs.add_parser("status", add_help=False)
    p_status.add_argument("name", nargs="?", default=None)
    p_status.add_argument("--product-repo", default=None)
    p_status.add_argument("--json", action="store_true", default=argparse.SUPPRESS)

    return p


def _parse_local(parser: argparse.ArgumentParser, argv: Sequence[str]):
    cap_out, cap_err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(cap_out), contextlib.redirect_stderr(cap_err):
            ns = parser.parse_args(list(argv))
            return ns, None
    except SystemExit:
        msg = cap_err.getvalue().strip().splitlines()
        return None, (msg[-1] if msg else "invalid usage")


def _has_surrogate(argv: Sequence[str]) -> bool:
    return any(isinstance(a, str) and bool(_SURROGATE_BAD.search(a)) for a in argv)


def _grade_repos(repos: Sequence[Dict[str, Any]]) -> int:
    outcomes: List[str] = []
    for r in repos:
        if not r["instructions"]["ok"]:
            outcomes.append("fail")
        elif r.get("leases_unknown") or (r.get("is_git") and r.get("clean") is None):
            outcomes.append("unknown")
        else:
            outcomes.append("ok")
    return term.grade_exit(outcomes)


def _render_repos(t: term.Term, repos: Sequence[Dict[str, Any]], header: str, exit_code: int) -> None:
    if not repos:
        t.empty_section(header, start_cmd="agentik repo status .", count_note="0 repositories")
        return
    rows = []
    need = 0
    unknown = 0
    passed = 0
    for r in repos:
        name = os.path.basename(r["top"]) or r["top"]
        if r["clean"] is True:
            clean_txt = "clean"
        elif r["clean"] is False:
            clean_txt = "dirty(%d)" % r["dirty_count"]
        elif r.get("is_git"):
            clean_txt = "cleanliness:unknown"
        else:
            clean_txt = "non-git"
        lease_txt = "leases:%d" % len(r["leases"]) if r["leases"] else "leases:0"
        detail = "%s  %s  %s" % (r["posture"], clean_txt, lease_txt)
        if not r["instructions"]["ok"]:
            need += 1
            rows.append(("fail", name, detail + "  " + ", ".join(r["instructions"]["errors"])))
        elif r.get("leases_unknown") or (r.get("is_git") and r.get("clean") is None):
            unknown += 1
            why_unk = "leases unknown" if r.get("leases_unknown") else "git status unknown"
            rows.append(("unknown", name, detail + "  " + why_unk))
        else:
            passed += 1
            rows.append(("ok", name, detail))
    grade = "fail" if exit_code == 1 else ("unknown" if exit_code == 3 else "healthy")
    t.reading(header=header, grade=grade, rows=rows, need=need, unknown=unknown, passed=passed)


def run_repo(argv: Sequence[str], *, out=None, err=None, env=None,
             now: Optional[float] = None, cwd: Optional[str] = None,
             global_flags: Optional[Dict[str, Any]] = None) -> int:
    """Execute `agentik repo (list|status)`."""
    env_map = os.environ if env is None else env
    now_ts = time.time() if now is None else now
    work_cwd = os.getcwd() if cwd is None else cwd
    if _has_surrogate(argv):
        json_mode = ("--json" in argv) or bool((global_flags or {}).get("json_mode", False))
        t = _make_term(out=out, err=err, env=env_map, flags=global_flags, json_mode=json_mode)
        return _emit_error(
            t, REPO_SCHEMA, "repo", "invalid_encoding",
            "arguments contain invalid UTF-8 bytes",
            json_mode=json_mode, exit_code=2,
        )
    parser = _build_repo_parser()
    ns, err_msg = _parse_local(parser, argv)
    json_mode = bool(getattr(ns, "json", False)) or bool((global_flags or {}).get("json_mode", False))
    t = _make_term(out=out, err=err, env=env_map, flags=global_flags, json_mode=json_mode)

    if err_msg or ns is None or not ns.subcommand:
        return _emit_error(
            t, REPO_SCHEMA, "repo", "usage",
            err_msg or "expected subcommand: list or status",
            fix="agentik repo --help", json_mode=json_mode, exit_code=2,
        )

    try:
        db_path = ns.db or state_db.default_path(env_map)
    except state_db.StateError as exc:
        return _emit_error(t, REPO_SCHEMA, "repo " + ns.subcommand, exc.code, exc.reason,
                           json_mode=json_mode, exit_code=2)
    product_repos = list(ns.product_repos or [])

    if ns.subcommand == "list":
        raw_paths = list(ns.paths) if ns.paths else [work_cwd]
        for p in raw_paths:
            if not os.path.isdir(p):
                return _emit_error(
                    t, REPO_SCHEMA, "repo list", "not_a_directory",
                    "%s is not a directory" % p, json_mode=json_mode, exit_code=2,
                )
        # Also treat any role: product repo in raw_paths as a product repo for external resolution
        all_prods = list(product_repos) + [p for p in raw_paths if p not in product_repos]
        unique_paths = _dedup_paths(raw_paths, env=env_map)
        repos: List[Dict[str, Any]] = []
        for p in unique_paths:
            try:
                repos.append(_inspect_repo(p, all_prods, db_path, now_ts, env=env_map))
            except state_db.SchemaOld as exc:
                return _emit_error(t, REPO_SCHEMA, "repo list", "store_unavailable",
                                   exc.reason, json_mode=json_mode, exit_code=2)
            except repo_config.RepoConfigError as exc:
                return _emit_error(
                    t, REPO_SCHEMA, "repo list", "invalid_config", str(exc),
                    fix="agentik doctor", json_mode=json_mode, exit_code=2,
                    extra={"path": exc.path, "line": exc.line, "reason": exc.reason},
                )
        exit_code = _grade_repos(repos)
        if json_mode:
            t.json({"schema": REPO_SCHEMA, "ok": exit_code == 0, "repos": repos})
            return exit_code
        _render_repos(t, repos, "repositories", exit_code)
        return exit_code

    if ns.subcommand == "status":
        target_path = ns.path or work_cwd
        if not os.path.isdir(target_path):
            return _emit_error(
                t, REPO_SCHEMA, "repo status", "not_a_directory",
                "%s is not a directory" % target_path, json_mode=json_mode, exit_code=2,
            )
        try:
            info = _inspect_repo(target_path, product_repos, db_path, now_ts, env=env_map)
        except state_db.SchemaOld as exc:
            return _emit_error(t, REPO_SCHEMA, "repo status", "store_unavailable",
                               exc.reason, json_mode=json_mode, exit_code=2)
        except repo_config.RepoConfigError as exc:
            return _emit_error(
                t, REPO_SCHEMA, "repo status", "invalid_config", str(exc),
                fix="agentik doctor", json_mode=json_mode, exit_code=2,
                extra={"path": exc.path, "line": exc.line, "reason": exc.reason},
            )
        exit_code = _grade_repos([info])
        if json_mode:
            t.json({"schema": REPO_SCHEMA, "ok": exit_code == 0, "repo": info})
            return exit_code
        _render_repos(t, [info], "repository status", exit_code)
        return exit_code

    return _emit_error(
        t, REPO_SCHEMA, "repo", "usage", "unknown subcommand %r" % ns.subcommand,
        fix="agentik repo --help", json_mode=json_mode, exit_code=2,
    )


def run_target(argv: Sequence[str], *, out=None, err=None, env=None,
               cwd: Optional[str] = None,
               global_flags: Optional[Dict[str, Any]] = None) -> int:
    """Execute `agentik target (add|status)`."""
    env_map = os.environ if env is None else env
    work_cwd = os.getcwd() if cwd is None else cwd
    if _has_surrogate(argv):
        json_mode = ("--json" in argv) or bool((global_flags or {}).get("json_mode", False))
        t = _make_term(out=out, err=err, env=env_map, flags=global_flags, json_mode=json_mode)
        return _emit_error(
            t, TARGET_SCHEMA, "target", "invalid_encoding",
            "arguments contain invalid UTF-8 bytes",
            json_mode=json_mode, exit_code=2,
        )
    parser = _build_target_parser()
    ns, err_msg = _parse_local(parser, argv)
    json_mode = bool(getattr(ns, "json", False)) or bool((global_flags or {}).get("json_mode", False))
    t = _make_term(out=out, err=err, env=env_map, flags=global_flags, json_mode=json_mode)

    if err_msg or ns is None or not ns.subcommand:
        return _emit_error(
            t, TARGET_SCHEMA, "target", "usage",
            err_msg or "expected subcommand: add or status",
            fix="agentik target --help", json_mode=json_mode, exit_code=2,
        )

    product_repo = ns.product_repo or work_cwd
    if not os.path.isdir(product_repo):
        return _emit_error(
            t, TARGET_SCHEMA, "target", "not_a_directory",
            "product repo %s is not a directory" % product_repo,
            json_mode=json_mode, exit_code=2,
        )
    try:
        prod_cfg = repo_config.read(product_repo)
    except repo_config.RepoConfigError as exc:
        return _emit_error(
            t, TARGET_SCHEMA, "target", "invalid_config", str(exc),
            json_mode=json_mode, exit_code=2,
            extra={"path": exc.path, "line": exc.line, "reason": exc.reason},
        )
    if prod_cfg.role != "product":
        return _emit_error(
            t, TARGET_SCHEMA, "target", "not_product_repo",
            "%s has posture %r; target stubs require role: product" % (prod_cfg.top, prod_cfg.posture),
            fix="agentik repo status %s" % prod_cfg.top, json_mode=json_mode, exit_code=2,
        )

    if ns.subcommand == "add":
        name = ns.name
        if not TARGET_NAME_RE.match(name):
            return _emit_error(
                t, TARGET_SCHEMA, "target add", "invalid_name",
                "invalid target name %r: use lowercase letters, digits, dots, dashes, underscores" % name,
                json_mode=json_mode, exit_code=2,
            )
        for what, val in (("the checkout path", ns.checkout_path),
                          ("--branch-policy", ns.branch_policy),
                          ("--worktree", ns.worktree)):
            bad = _control_char(val)
            if bad is not None:
                return _emit_error(
                    t, TARGET_SCHEMA, "target add", "invalid_value",
                    "%s holds a control character or line separator (U+%04X)" % (what, ord(bad)),
                    json_mode=json_mode, exit_code=2,
                )
        verdict = verify_external_checkout(ns.checkout_path, env=env_map)
        if verdict["exit_code"] == 3:
            if json_mode:
                t.json({
                    "schema": TARGET_SCHEMA,
                    "ok": False,
                    "product_repo": prod_cfg.top,
                    "target": dict(verdict, name=name),
                })
                return 3
            t.reading(
                header="target add",
                grade="unknown",
                rows=[("unknown", name, "unmounted path: %s" % ns.checkout_path)],
                unknown=1,
            )
            return 3
        if verdict["exit_code"] == 1:
            if json_mode:
                t.json({
                    "schema": TARGET_SCHEMA,
                    "ok": False,
                    "product_repo": prod_cfg.top,
                    "target": dict(verdict, name=name),
                })
                return 1
            return _emit_error(
                t, TARGET_SCHEMA, "target add", "dirty_external",
                ", ".join(verdict["violations"]),
                fix=verdict["remedy"] or "",
                json_mode=False,
                exit_code=1,
            )

        for what, val in (("the checkout's real path", verdict.get("path") or ""),
                          ("the checkout's common git directory", verdict.get("common_dir") or "")):
            bad = _control_char(val)
            if bad is not None:
                return _emit_error(
                    t, TARGET_SCHEMA, "target add", "invalid_value",
                    "%s holds a control character or line separator (U+%04X)" % (what, ord(bad)),
                    json_mode=json_mode, exit_code=2,
                )

        # Write stub ONLY inside <product-repo>/targets/<name>/ (0 files in external checkout)
        targets_root = os.path.join(prod_cfg.top, "targets")
        stub_dir = os.path.join(targets_root, name)
        prod_st = os.stat(prod_cfg.top)
        if (
            (os.path.lexists(targets_root) and (
                os.path.islink(targets_root) or not repo_config.within(os.path.realpath(targets_root), prod_st)
            ))
            or (os.path.lexists(stub_dir) and (
                os.path.islink(stub_dir) or not repo_config.within(os.path.realpath(stub_dir), prod_st)
            ))
        ):
            return _emit_error(
                t, TARGET_SCHEMA, "target add", "symlink_escape",
                "refused: targets/ stub path must not traverse a symbolic link outside %s" % prod_cfg.top,
                json_mode=json_mode, exit_code=2,
            )
        yaml_lines = [
            "schema: agentik.target/1",
            "name: %s" % _yaml_quote(name),
            "checkout_path: %s" % _yaml_quote(verdict["path"]),
        ]
        if verdict.get("common_dir"):
            yaml_lines.append("common_dir: %s" % _yaml_quote(verdict["common_dir"]))
        yaml_lines.extend([
            "branch_policy: %s" % _yaml_quote(ns.branch_policy),
            "worktree: %s" % _yaml_quote(ns.worktree),
            "",
        ])
        target_yaml = os.path.join(stub_dir, "target.yaml")
        _write_atomic_text(target_yaml, "\n".join(yaml_lines), mode=0o644)
        prompt_md = os.path.join(stub_dir, "prompt.md")
        if not os.path.exists(prompt_md):
            _write_atomic_text(
                prompt_md,
                "# External target: %s\n\nGoverned from product repository; write 0 suite files in external checkout.\n" % name,
                mode=0o644,
            )
        rec = {
            "name": name,
            "stub_dir": stub_dir,
            "target_yaml": target_yaml,
            "checkout_path": verdict["path"],
            "common_dir": verdict.get("common_dir"),
            "state": "ok",
            "violations": [],
        }
        if json_mode:
            t.json({"schema": TARGET_SCHEMA, "ok": True, "product_repo": prod_cfg.top, "target": rec})
            return 0
        t.reading(
            header="target add",
            grade="healthy",
            rows=[("ok", name, "registered %s" % verdict["path"])],
            passed=1,
        )
        return 0

    if ns.subcommand == "status":
        try:
            targets = discover_targets(prod_cfg.top)
        except repo_config.RepoConfigError as exc:
            return _emit_error(
                t, TARGET_SCHEMA, "target status", "invalid_target_yaml", str(exc),
                json_mode=json_mode, exit_code=2,
            )
        if ns.name:
            if ns.name not in targets:
                return _emit_error(
                    t, TARGET_SCHEMA, "target status", "not_found",
                    "target %r is not registered under %s/targets/" % (ns.name, prod_cfg.top),
                    fix="agentik target status --product-repo %s" % prod_cfg.top,
                    json_mode=json_mode, exit_code=2,
                )
            selected = [targets[ns.name]]
            if selected[0].get("error"):
                return _emit_error(
                    t, TARGET_SCHEMA, "target status", "invalid_target_yaml",
                    selected[0]["error"]["reason"], json_mode=json_mode, exit_code=2,
                )
        else:
            selected = [targets[k] for k in sorted(targets)]

        results: List[Dict[str, Any]] = []
        outcomes: List[str] = []
        for stub in selected:
            if stub.get("error"):
                results.append({
                    "name": stub["name"],
                    "stub_dir": stub["stub_dir"],
                    "state": "fail",
                    "exit_code": 1,
                    "path": None,
                    "mounted": None,
                    "violations": ["invalid_target_yaml: %s" % stub["error"]["reason"]],
                    "remedy": None,
                    "error": dict(stub["error"]),
                })
                outcomes.append("fail")
                continue
            verdict = verify_external_checkout(stub.get("checkout_path") or "", env=env_map)
            row = dict(verdict, name=stub["name"], stub_dir=stub["stub_dir"])
            results.append(row)
            outcomes.append(verdict["state"])

        exit_code = term.grade_exit(outcomes) if outcomes else 0
        if json_mode:
            t.json({
                "schema": TARGET_SCHEMA,
                "ok": exit_code == 0,
                "product_repo": prod_cfg.top,
                "targets": results,
            })
            return exit_code

        if not results:
            t.empty_section(
                "external targets",
                start_cmd="agentik target add <name> <path> --product-repo %s" % prod_cfg.top,
                count_note="0 registered targets",
            )
            return 0

        rows = []
        need = unknown = passed = 0
        for r in results:
            if r["state"] == "fail":
                need += 1
                rows.append(("fail", r["name"], ", ".join(r["violations"]), r.get("remedy") or ""))
            elif r["state"] == "unknown":
                unknown += 1
                rows.append(("unknown", r["name"], ", ".join(r["violations"])))
            else:
                passed += 1
                rows.append(("ok", r["name"], r["path"]))
        grade = "fail" if exit_code == 1 else ("unknown" if exit_code == 3 else "healthy")
        t.reading(header="external targets", grade=grade, rows=rows, need=need, unknown=unknown, passed=passed)
        return exit_code

    return _emit_error(
        t, TARGET_SCHEMA, "target", "usage", "unknown subcommand %r" % ns.subcommand,
        fix="agentik target --help", json_mode=json_mode, exit_code=2,
    )


def cmd_repo(args, out, err) -> int:
    """Adapter for `agentik_harness.cli` dispatch."""
    argv: List[str] = []
    sub = getattr(args, "repo_cmd", None)
    if sub:
        argv.append(sub)
    if sub == "list":
        argv.extend(list(getattr(args, "paths", None) or []))
    elif sub == "status" and getattr(args, "path", None):
        argv.append(args.path)
    for prod in (getattr(args, "product_repos", None) or []):
        argv.extend(["--product-repo", prod])
    if getattr(args, "db", None):
        argv.extend(["--db", args.db])
    if getattr(args, "json", False):
        argv.append("--json")
    return run_repo(
        argv,
        out=out,
        err=err,
        env=getattr(args, "_env", None),
        global_flags=getattr(args, "_global_flags", None),
    )


def cmd_target(args, out, err) -> int:
    """Adapter for `agentik_harness.cli` dispatch."""
    argv: List[str] = []
    sub = getattr(args, "target_cmd", None)
    if sub:
        argv.append(sub)
    if sub == "add":
        argv.append(args.name)
        argv.append(args.checkout_path)
        if getattr(args, "branch_policy", None):
            argv.extend(["--branch-policy", args.branch_policy])
        if getattr(args, "worktree", None):
            argv.extend(["--worktree", args.worktree])
    elif sub == "status" and getattr(args, "name", None):
        argv.append(args.name)
    if getattr(args, "product_repo", None):
        argv.extend(["--product-repo", args.product_repo])
    if getattr(args, "json", False):
        argv.append("--json")
    return run_target(
        argv,
        out=out,
        err=err,
        env=getattr(args, "_env", None),
        global_flags=getattr(args, "_global_flags", None),
    )
