"""agentik_core.distill: atomic milestone distillation into Studio-clean Markdown and snapshot.

Writes three files atomically and deterministically under a product repository (or `out_dir`):
  1. `STATE.md`: milestone summary with zero requirement citations outside structured bullets.
  2. `DELTA-m<M>.md`: top-level `- ` bullets (`M1..Mn`) carrying EITHER funnel-qualified
     `<key>:R<n>.<k>` tag(s) OR `[non-spec]` (never both, never bare `R<n>.<k>`).
  3. `state/snapshot-open.json`: the bytes `agentik state export` writes there, its closures and
     its size bound included (`work_cli.snapshot_to_write`).

Refuses symlink destinations (`lstat`/`O_NOFOLLOW`) across all target files and intermediate
segments before touching any file, stages all three outputs via `O_CREAT | O_EXCL | O_NOFOLLOW`
temporary files, and commits via `os.replace`: a refusal or error before the commit leaves zero
partial output, and the three files are replaced as one set against an error raised during the
commit (each old file is kept by a hard link until all three are in place, and put back on error).

Python 3.9 floor; standard library only.
"""
from __future__ import annotations

import contextlib
import os
import re
import secrets
import stat
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from agentik_core import state_db, work_cli

MILESTONE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MILESTONE_PREFIX_RE = re.compile(r"^[mM]([0-9][A-Za-z0-9._-]*)$")
KEY_RE = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
QUAL_REQ_EXACT_RE = re.compile(r"^[a-z][a-z0-9-]{0,63}:R\d+\.\d+$")
QUAL_REQ_FIND_RE = re.compile(r"(?<![a-z0-9-])([a-z][a-z0-9-]{0,63}):(R\d+\.\d+)\b")
ANY_PREFIX_REQ_FIND_RE = re.compile(r"([A-Za-z0-9_:-]*):(R\d+\.\d+)\b")
ANY_REQ_TOKEN_RE = re.compile(r"R\d+\.\d+")
BARE_REQ_FIND_RE = re.compile(r"(?<![A-Za-z0-9_:-])(R\d+\.\d+)\b")
NON_SPEC_MARKER_RE = re.compile(r"\[non-spec\]", re.IGNORECASE)
TOP_LIST_ITEM_RE = re.compile(r"^( {0,1})(?:[-*+]|\d+[.)])\s+(.+?)\s*$")
CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]")
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
FENCE_OPEN_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
HEADING_RE = re.compile(r"^ {0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
HR_LINE_RE = re.compile(r"^ {0,3}(?:-\s*){3,}$|^ {0,3}(?:\*\s*){3,}$|^ {0,3}(?:_\s*){3,}$")
EM_DASH = "\u2014"
_OS_ROOT_LINKS = frozenset({"private/tmp", "private/var", "private/etc"})

O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)


class DistillError(ValueError):
    """Raised when milestone distillation inputs or outputs violate safety or grammar rules."""


class SymlinkError(DistillError, OSError):
    """Raised when a destination file or parent folder is a symbolic link."""


def normalize_milestone(milestone: Any) -> str:
    """Validate and normalize a milestone identifier into its canonical `<M>` slug."""
    if isinstance(milestone, bool):
        raise DistillError("milestone must be an integer or string, not bool")
    if isinstance(milestone, int):
        if milestone < 1:
            raise DistillError("milestone integer must be >= 1")
        return str(milestone)
    if not isinstance(milestone, str):
        raise DistillError("milestone must be an integer or string")
    raw = milestone.strip()
    if not raw or "/" in raw or "\\" in raw or ".." in raw or CTRL_RE.search(raw):
        raise DistillError("invalid milestone identifier: %r" % (milestone,))
    prefixed = MILESTONE_PREFIX_RE.match(raw)
    if prefixed:
        raw = prefixed.group(1)
    if raw in (".", "..") or not MILESTONE_RE.match(raw) or ANY_REQ_TOKEN_RE.search(raw):
        raise DistillError("invalid milestone identifier: %r" % (milestone,))
    return raw


def _mask_html_comments(text: str) -> str:
    return HTML_COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)


def _collapse_line(text: Any, label: str) -> str:
    if not isinstance(text, str):
        raise DistillError("%s must be a string" % label)
    if CTRL_RE.search(text):
        raise DistillError("%s contains control or surrogate characters" % label)
    normalized = text.replace(EM_DASH, "--")
    cleaned = " ".join(normalized.split())
    if not cleaned or not " ".join(_mask_html_comments(cleaned).split()):
        raise DistillError("%s must not be empty" % label)
    return cleaned


def _neutralize_bare_reqs(text: str, *, allow_qual_reqs: bool = True) -> str:
    """Neutralize bare `R<n>.<k>` and malformed `<bad>:R<n>.<k>` tokens in derived DB summaries."""
    if not allow_qual_reqs:
        return ANY_REQ_TOKEN_RE.sub(lambda m: "req-" + m.group(0)[1:], text)

    def _fix_prefixed(match: "re.Match[str]") -> str:
        prefix, req = match.group(1), match.group(2)
        if KEY_RE.fullmatch(prefix):
            return "%s:%s" % (prefix, req)
        return "%s:req-%s" % (prefix, req[1:])

    step1 = ANY_PREFIX_REQ_FIND_RE.sub(_fix_prefixed, text)
    parts: List[str] = []
    pos = 0
    for match in QUAL_REQ_FIND_RE.finditer(step1):
        before = step1[pos:match.start()]
        parts.append(BARE_REQ_FIND_RE.sub(lambda m: "req-" + m.group(1)[1:], before))
        parts.append(match.group(0))
        pos = match.end()
    parts.append(BARE_REQ_FIND_RE.sub(lambda m: "req-" + m.group(1)[1:], step1[pos:]))
    return "".join(parts)


def _sanitize_db_field(value: Any, fallback: str, *, allow_qual_reqs: bool) -> str:
    raw = fallback if value is None else str(value)
    raw = CTRL_RE.sub(" ", raw).replace(EM_DASH, "--")
    raw = HTML_COMMENT_RE.sub(" ", raw)
    collapsed = " ".join(raw.split()) or fallback
    return _neutralize_bare_reqs(collapsed, allow_qual_reqs=allow_qual_reqs)


def _scan_req_tokens(text: str) -> Tuple[List[str], List[str], List[str]]:
    """Return `(valid_quals, bad_prefixed, bare_reqs)` matching Studio's comment-masked view."""
    masked = HTML_COMMENT_RE.sub(" ", text)
    bad_prefixed: List[str] = []
    valid_quals: List[str] = []
    for match in ANY_PREFIX_REQ_FIND_RE.finditer(masked):
        prefix, req = match.group(1), match.group(2)
        token = "%s:%s" % (prefix, req)
        if KEY_RE.fullmatch(prefix):
            if token not in valid_quals:
                valid_quals.append(token)
        elif token not in bad_prefixed:
            bad_prefixed.append(token)

    without_prefixed = ANY_PREFIX_REQ_FIND_RE.sub(" ", masked)
    bare_reqs = list(dict.fromkeys(BARE_REQ_FIND_RE.findall(without_prefixed)))
    return valid_quals, bad_prefixed, bare_reqs


def format_delta_bullet(item: Any) -> str:
    """Format one delta item as a top-level `- ` bullet matching Studio's parser grammar.

    Every bullet carries EITHER funnel-qualified `<key>:R<n>.<k>` tag(s) OR `[non-spec]`,
    never both and never a bare or malformed `R<n>.<k>` citation.
    """
    reqs: List[str] = []
    non_spec_flag = False
    if isinstance(item, str):
        text = _collapse_line(item, "delta item")
    elif isinstance(item, dict):
        raw_text = item.get("text")
        if raw_text is None:
            raw_text = item.get("summary")
        if raw_text is None:
            raw_text = item.get("description")
        text = _collapse_line(raw_text, "delta item text")
        raw_reqs = item.get("reqs")
        if raw_reqs is None:
            raw_reqs = item.get("requirements")
        if raw_reqs is None:
            raw_reqs = item.get("tags")
        if raw_reqs is not None:
            if isinstance(raw_reqs, str):
                raw_reqs = [raw_reqs]
            elif isinstance(raw_reqs, (set, frozenset)):
                raw_reqs = sorted(raw_reqs)
            elif not isinstance(raw_reqs, (list, tuple)):
                raise DistillError("delta item reqs must be a sequence of strings")
            for tag in raw_reqs:
                if not isinstance(tag, str):
                    raise DistillError("requirement tag must be a string")
                tag_s = tag.strip()
                if not QUAL_REQ_EXACT_RE.match(tag_s):
                    raise DistillError(
                        "requirement tag %r must be funnel-qualified as <key>:R<n>.<k>" % (tag,)
                    )
                if tag_s not in reqs:
                    reqs.append(tag_s)
        non_spec_flag = bool(item.get("non_spec", False))
    else:
        raise DistillError("delta item must be a string or mapping")

    # Strip any accidental leading bullet marker so we emit exactly one `- `.
    if text.startswith("- "):
        text = text[2:].strip()
        if not text or not " ".join(_mask_html_comments(text).split()):
            raise DistillError("delta item text must not be empty")

    text_quals, bad_prefixed, bare_reqs = _scan_req_tokens(text)
    if bad_prefixed:
        raise DistillError(
            "delta item cites malformed funnel requirement(s) (%s); expected <key>:R<n>.<k>"
            % (", ".join(bad_prefixed),)
        )
    if bare_reqs:
        raise DistillError(
            "delta item cites bare requirement(s) (%s); qualify each as <key>:R<n>.<k>"
            % (", ".join(bare_reqs),)
        )

    masked_text = HTML_COMMENT_RE.sub(" ", text)
    has_inline_non_spec = bool(NON_SPEC_MARKER_RE.search(masked_text))
    combined_quals = list(reqs)
    for tq in text_quals:
        if tq not in combined_quals:
            combined_quals.append(tq)

    if combined_quals and (non_spec_flag or has_inline_non_spec):
        raise DistillError(
            "delta item cannot combine funnel-qualified requirement(s) (%s) with [non-spec]"
            % (", ".join(combined_quals),)
        )

    if combined_quals:
        missing_in_text = [tag for tag in reqs if tag not in text_quals]
        if missing_in_text:
            return "- %s: %s" % (", ".join(missing_in_text), text)
        return "- %s" % text

    if has_inline_non_spec:
        return "- %s" % text
    return "- %s [non-spec]" % text


def validate_distillation_markdown(
    text: str, *, require_tagged_bullets: bool = False
) -> Tuple[int, List[str]]:
    """Verify 0 em-dashes, 0 unstructured citations outside bullets, and 0 invalid-non-spec."""
    errors: List[str] = []
    if EM_DASH in text:
        errors.append("forbidden U+2014 em-dash in distillation markdown")

    masked = _mask_html_comments(text)
    lines = masked.splitlines()
    in_fence = False
    fence_char = ""
    fence_len = 0
    outside: List[Tuple[int, str]] = []
    bullets: List[Tuple[int, str]] = []

    for idx, line in enumerate(lines, 1):
        if in_fence:
            sf = line.strip()
            if sf.startswith(fence_char * fence_len) and sf == fence_char * len(sf):
                in_fence = False
            continue
        mf = FENCE_OPEN_RE.match(line)
        if mf:
            marker = mf.group(1)
            info = mf.group(2).strip()
            if not (marker[0] == "`" and "`" in info):
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
                continue
        mh = HEADING_RE.match(line)
        if mh:
            title = mh.group(2).strip()
            if title:
                outside.append((idx, title))
            continue
        if HR_LINE_RE.match(line):
            continue
        mt = TOP_LIST_ITEM_RE.match(line)
        if mt:
            bullets.append((idx, mt.group(2).strip()))
            continue
        stripped = line.strip()
        if stripped:
            outside.append((idx, stripped))

    for line_no, otext in outside:
        o_quals, o_bad, o_bare = _scan_req_tokens(otext)
        if o_quals or o_bad or o_bare:
            errors.append("unstructured requirement citation on line %d" % line_no)

    for line_no, btext in bullets:
        b_quals, b_bad, b_bare = _scan_req_tokens(btext)
        has_ns = bool(NON_SPEC_MARKER_RE.search(btext))
        if b_quals and has_ns:
            errors.append("invalid-non-spec on line %d" % line_no)
        if b_bad:
            errors.append("malformed requirement citation on line %d" % line_no)
        if b_bare:
            errors.append("bare requirement citation on line %d" % line_no)
        if require_tagged_bullets and not (bool(b_quals) ^ has_ns):
            errors.append("bullet on line %d must carry qualified req or [non-spec]" % line_no)

    return len(bullets), errors


def _lstat_if_exists(path: str) -> Optional[os.stat_result]:
    try:
        return os.lstat(path)
    except FileNotFoundError:
        return None


def _refuse_symlink_ancestors(path: str) -> None:
    """Refuse any symlink strict-ancestor component (allowing depth-1 OS `/tmp` -> `private/tmp`)."""
    norm = os.path.abspath(path)
    parts = [p for p in norm.split(os.sep) if p]
    cur = os.sep
    for depth, part in enumerate(parts[:-1], 1):
        cur = os.path.join(cur, part)
        st = _lstat_if_exists(cur)
        if st is None:
            break
        if stat.S_ISLNK(st.st_mode):
            if depth == 1:
                with contextlib.suppress(OSError):
                    if os.readlink(cur) in _OS_ROOT_LINKS:
                        continue
            raise SymlinkError("refusing symlink directory destination: %s" % cur)


def _refuse_symlink_dir(path: str, *, must_exist: bool) -> None:
    norm = os.path.abspath(path)
    _refuse_symlink_ancestors(norm)
    st = _lstat_if_exists(norm)
    if st is None:
        if must_exist:
            raise FileNotFoundError(norm)
        return
    if stat.S_ISLNK(st.st_mode):
        raise SymlinkError("refusing symlink directory destination: %s" % norm)
    if not stat.S_ISDIR(st.st_mode):
        raise DistillError("destination is not a directory: %s" % norm)


def _refuse_symlink_file(path: str) -> None:
    norm = os.path.abspath(path)
    _refuse_symlink_ancestors(norm)
    st = _lstat_if_exists(norm)
    if st is None:
        return
    if stat.S_ISLNK(st.st_mode):
        raise SymlinkError("refusing symlink file destination: %s" % norm)
    if not stat.S_ISREG(st.st_mode):
        raise DistillError("destination is not a regular file: %s" % norm)


def _ensure_real_dir(path: str) -> None:
    """Ensure `path` exists as a non-symlink directory, refusing symlinks at each segment."""
    norm = os.path.abspath(path)
    _refuse_symlink_ancestors(norm)
    st = _lstat_if_exists(norm)
    if st is not None:
        if stat.S_ISLNK(st.st_mode):
            raise SymlinkError("refusing symlink directory destination: %s" % norm)
        if not stat.S_ISDIR(st.st_mode):
            raise DistillError("destination is not a directory: %s" % norm)
        return
    parent = os.path.dirname(norm)
    if parent and parent != norm:
        st_parent = _lstat_if_exists(parent)
        if st_parent is None:
            _ensure_real_dir(parent)
        elif stat.S_ISLNK(st_parent.st_mode):
            # Allowed only when parent is an OS depth-1 root link like /tmp -> private/tmp.
            parts = [p for p in parent.split(os.sep) if p]
            if not (len(parts) == 1 and os.readlink(parent) in _OS_ROOT_LINKS):
                raise SymlinkError("refusing symlink directory destination: %s" % parent)
        elif not stat.S_ISDIR(st_parent.st_mode):
            raise DistillError("destination is not a directory: %s" % parent)
    os.mkdir(norm, 0o755)
    st2 = os.lstat(norm)
    if stat.S_ISLNK(st2.st_mode) or not stat.S_ISDIR(st2.st_mode):
        raise SymlinkError("refusing symlink directory destination: %s" % norm)


def _probe_dir_nofollow(folder: str) -> None:
    _refuse_symlink_dir(folder, must_exist=True)
    dir_fd = os.open(folder, os.O_RDONLY | O_DIRECTORY | O_NOFOLLOW)
    os.close(dir_fd)


def _stage_atomic_nofollow(dest_path: str, data: bytes, mode: int = 0o644) -> str:
    """Write `data` to a sibling `O_CREAT|O_EXCL|O_NOFOLLOW` temp file and return its path."""
    dest_path = os.path.abspath(dest_path)
    parent = os.path.dirname(dest_path)
    _probe_dir_nofollow(parent)
    _refuse_symlink_file(dest_path)

    base = os.path.basename(dest_path)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | O_NOFOLLOW
    tmp_path = ""
    fd = -1
    for _ in range(32):
        candidate = os.path.join(parent, ".%s.%s.tmp" % (base, secrets.token_hex(8)))
        try:
            fd = os.open(candidate, flags, mode)
            tmp_path = candidate
            break
        except FileExistsError:
            continue
    if fd < 0:
        raise DistillError("could not allocate temporary file in %s" % parent)

    try:
        with os.fdopen(fd, "wb") as handle:
            fd = -1
            handle.write(data)
            handle.flush()
            os.fchmod(handle.fileno(), mode)
            os.fsync(handle.fileno())
        return tmp_path
    except BaseException:
        if fd >= 0:
            with contextlib.suppress(OSError):
                os.close(fd)
        if tmp_path:
            with contextlib.suppress(OSError):
                os.unlink(tmp_path)
        raise


def _keep_existing(dest_path: str) -> Optional[str]:
    """Hard-link an existing destination to a new `.<name>.<hex>.keep` beside it; None where the
    destination is absent. Never over an existing file."""
    if _lstat_if_exists(dest_path) is None:
        return None
    parent, base = os.path.split(dest_path)
    for _ in range(32):
        keep_path = os.path.join(parent, ".%s.%s.keep" % (base, secrets.token_hex(8)))
        try:
            os.link(dest_path, keep_path, follow_symlinks=False)
            return keep_path
        except FileExistsError:
            continue
    raise DistillError("could not allocate a kept file in %s" % parent)


def _commit_staged_writes(staged: Sequence[Tuple[str, str]]) -> None:
    """Re-verify symlink-free destinations and replace all staged files as one set.

    Each existing destination is kept by a hard link before the first replace, so none is ever
    absent; where a replace or a keep raises, each destination already replaced is put back (its
    kept file restored, or the new file removed where none existed), every temp and kept file is
    removed, and `DistillError` is raised. One set against an error raised during the commit; a
    process killed between two replaces can still leave a mixed set.
    """
    for _tmp_path, dest_path in staged:
        _probe_dir_nofollow(os.path.dirname(dest_path))
        _refuse_symlink_file(dest_path)
    kept: List[Tuple[str, Optional[str]]] = []
    replaced: List[str] = []
    try:
        for _tmp_path, dest_path in staged:
            kept.append((dest_path, _keep_existing(dest_path)))
        for tmp_path, dest_path in staged:
            os.replace(tmp_path, dest_path)
            replaced.append(dest_path)
    except BaseException as exc:
        keep_of = dict(kept)
        unrestored = set()
        for dest_path in reversed(replaced):
            keep_path = keep_of.get(dest_path)
            try:
                if keep_path is None:
                    os.unlink(dest_path)
                else:
                    os.replace(keep_path, dest_path)
            except OSError:
                unrestored.add(keep_path)
        for _dest_path, keep_path in kept:
            if keep_path is not None and keep_path not in unrestored:
                with contextlib.suppress(OSError):
                    os.unlink(keep_path)
        for tmp_path, _dest_path in staged:
            with contextlib.suppress(OSError):
                os.unlink(tmp_path)
        if isinstance(exc, DistillError) or not isinstance(exc, Exception):
            raise
        raise DistillError(
            "milestone distill commit failed, the earlier files put back: %s" % exc
        ) from exc
    for _dest_path, keep_path in kept:
        if keep_path is not None:
            with contextlib.suppress(OSError):
                os.unlink(keep_path)


def _query_rows(conn, sql: str) -> List[Dict[str, Any]]:
    cur = conn.execute(sql)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def _derive_default_items(
    open_items: Sequence[Dict[str, Any]],
    parked_s3: Sequence[Dict[str, Any]],
    milestone_id: str,
) -> List[str]:
    derived: List[str] = []
    for item in open_items:
        key = _sanitize_db_field(item.get("key"), "item", allow_qual_reqs=False)
        level = _sanitize_db_field(item.get("level"), "S4", allow_qual_reqs=False)
        title = _sanitize_db_field(item.get("title") or key, key, allow_qual_reqs=True)
        line = "Work item %s (%s): %s" % (key, level, title)
        quals, _, _ = _scan_req_tokens(line)
        if quals:
            line = " ".join(NON_SPEC_MARKER_RE.sub("", line).split())
            derived.append(format_delta_bullet(line))
        else:
            derived.append(format_delta_bullet({"text": line, "non_spec": True}))

    for finding in parked_s3:
        ext_id = _sanitize_db_field(finding.get("ext_id"), "finding", allow_qual_reqs=False)
        area = _sanitize_db_field(finding.get("area"), "general", allow_qual_reqs=False)
        body = _sanitize_db_field(finding.get("finding") or ext_id, ext_id, allow_qual_reqs=True)
        line = "Parked S3 finding %s (%s): %s" % (ext_id, area, body)
        quals, _, _ = _scan_req_tokens(line)
        if quals:
            line = " ".join(NON_SPEC_MARKER_RE.sub("", line).split())
            derived.append(format_delta_bullet(line))
        else:
            derived.append(format_delta_bullet({"text": line, "non_spec": True}))

    if not derived:
        derived.append(
            format_delta_bullet(
                {
                    "text": (
                        "Milestone m%s distillation recorded with 0 open work items "
                        "and 0 parked S3 findings." % milestone_id
                    ),
                    "non_spec": True,
                }
            )
        )
    return derived


def _render_state_markdown(
    milestone_id: str,
    open_items: Sequence[Dict[str, Any]],
    parked_s3: Sequence[Dict[str, Any]],
    delta_count: int,
) -> str:
    lines: List[str] = [
        "# Milestone m%s State" % milestone_id,
        "",
        "Milestone: m%s" % milestone_id,
        "Open work items: %d" % len(open_items),
        "Parked S3 findings: %d" % len(parked_s3),
        "Delta items: %d" % delta_count,
        "Delta file: DELTA-m%s.md" % milestone_id,
        "Snapshot file: state/snapshot-open.json",
    ]
    if open_items:
        lines.extend(["", "## Open Work Items", ""])
        for item in open_items:
            key = _sanitize_db_field(item.get("key"), "item", allow_qual_reqs=False)
            level = _sanitize_db_field(item.get("level"), "unleveled", allow_qual_reqs=False)
            status = _sanitize_db_field(item.get("status"), "open", allow_qual_reqs=False)
            title = _sanitize_db_field(item.get("title") or key, key, allow_qual_reqs=True)
            raw = "%s (%s, %s): %s" % (key, level, status, title)
            quals, _, _ = _scan_req_tokens(raw)
            if quals:
                raw = " ".join(NON_SPEC_MARKER_RE.sub("", raw).split())
                lines.append("- %s" % raw)
            else:
                if not NON_SPEC_MARKER_RE.search(raw):
                    raw = "%s [non-spec]" % raw
                lines.append("- %s" % raw)

    if parked_s3:
        lines.extend(["", "## Parked S3 Findings", ""])
        for finding in parked_s3:
            ext_id = _sanitize_db_field(finding.get("ext_id"), "finding", allow_qual_reqs=False)
            area = _sanitize_db_field(finding.get("area"), "general", allow_qual_reqs=False)
            body = _sanitize_db_field(finding.get("finding") or ext_id, ext_id, allow_qual_reqs=True)
            raw = "%s (%s): %s" % (ext_id, area, body)
            quals, _, _ = _scan_req_tokens(raw)
            if quals:
                raw = " ".join(NON_SPEC_MARKER_RE.sub("", raw).split())
                lines.append("- %s" % raw)
            else:
                if not NON_SPEC_MARKER_RE.search(raw):
                    raw = "%s [non-spec]" % raw
                lines.append("- %s" % raw)

    return "\n".join(lines) + "\n"


def _render_delta_markdown(milestone_id: str, bullets: Sequence[str]) -> str:
    lines: List[str] = [
        "# Milestone m%s Delta" % milestone_id,
        "",
    ]
    lines.extend(bullets)
    return "\n".join(lines) + "\n"


def distill_milestone(
    conn,
    product_repo,
    milestone,
    *,
    items: Optional[Iterable[Any]] = None,
    out_dir=None,
) -> Dict[str, Any]:
    """Atomically distill `STATE.md`, `DELTA-m<M>.md`, and `state/snapshot-open.json`.

    Validates all inputs, checks every destination path and intermediate directory for symbolic
    links, reads the store in one read transaction (the caller's where one is open), renders
    `state/snapshot-open.json` as `agentik state export` does (`work_cli.snapshot_to_write`;
    `state_db.SnapshotTooLarge` past its bound), stages all three `O_CREAT|O_EXCL|O_NOFOLLOW` temp
    files, and commits them via `os.replace`: any refusal or error before the commit leaves zero
    partial output behind, and the three files are replaced as one set against an error raised
    during the commit. The result has `standing_snapshot` only where the snapshot that stood
    there could not be read, so that no closure was carried from it: why.
    """
    milestone_id = normalize_milestone(milestone)
    repo_path = os.path.abspath(os.fspath(product_repo))
    _refuse_symlink_dir(repo_path, must_exist=True)

    dest_dir = repo_path if out_dir is None else os.path.abspath(os.fspath(out_dir))
    _refuse_symlink_dir(dest_dir, must_exist=(out_dir is None))

    state_path = os.path.join(dest_dir, "STATE.md")
    delta_path = os.path.join(dest_dir, "DELTA-m%s.md" % milestone_id)
    snapshot_dir = os.path.join(dest_dir, "state")
    snapshot_path = os.path.join(dest_dir, state_db.SNAPSHOT_FILE)

    # Pre-flight symlink checks on ALL destinations before any write occurs.
    _refuse_symlink_file(state_path)
    _refuse_symlink_file(delta_path)
    _refuse_symlink_dir(snapshot_dir, must_exist=False)
    _refuse_symlink_file(snapshot_path)

    with state_db._one_moment(conn):
        open_items = _query_rows(
            conn, "SELECT * FROM work_items WHERE status = 'open' ORDER BY id"
        )
        parked_s3 = _query_rows(
            conn, "SELECT * FROM findings WHERE status = 'parked' AND level = 'S3' ORDER BY id"
        )
        snapshot_bytes, _body, unread = work_cli.snapshot_to_write(conn, dest_dir, time.time())

    if items is None:
        bullets = _derive_default_items(open_items, parked_s3, milestone_id)
    else:
        bullets = [format_delta_bullet(entry) for entry in items]

    state_md = _render_state_markdown(milestone_id, open_items, parked_s3, len(bullets))
    delta_md = _render_delta_markdown(milestone_id, bullets)

    _, state_errs = validate_distillation_markdown(state_md, require_tagged_bullets=False)
    if state_errs:
        raise DistillError("rendered STATE.md failed validation: %s" % "; ".join(state_errs))

    _, delta_errs = validate_distillation_markdown(delta_md, require_tagged_bullets=True)
    if delta_errs:
        raise DistillError(
            "rendered DELTA-m%s.md failed validation: %s" % (milestone_id, "; ".join(delta_errs))
        )

    if out_dir is not None:
        _ensure_real_dir(dest_dir)
    _ensure_real_dir(snapshot_dir)
    _refuse_symlink_file(snapshot_path)

    staged: List[Tuple[str, str]] = []
    try:
        staged.append((_stage_atomic_nofollow(state_path, state_md.encode("utf-8"), 0o644), state_path))
        staged.append((_stage_atomic_nofollow(delta_path, delta_md.encode("utf-8"), 0o644), delta_path))
        staged.append((_stage_atomic_nofollow(snapshot_path, snapshot_bytes, 0o644), snapshot_path))
        _commit_staged_writes(staged)
        staged.clear()
    finally:
        for tmp_path, _dest in staged:
            with contextlib.suppress(OSError):
                os.unlink(tmp_path)

    result = {
        "milestone": milestone_id,
        "state_path": state_path,
        "delta_path": delta_path,
        "snapshot_path": os.path.abspath(snapshot_path),
        "delta_count": len(bullets),
        "open_work_items": len(open_items),
        "parked_s3_findings": len(parked_s3),
    }
    if unread:
        result["standing_snapshot"] = unread
    return result
