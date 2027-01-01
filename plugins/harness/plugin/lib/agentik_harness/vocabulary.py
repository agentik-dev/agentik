"""Deterministic zero-token project vocabulary scanner (`.agentik/vocabulary.yaml`)."""

import fnmatch
import os
import re

from .term_io import refuse, term_from_args
from .yaml_lite import find_git_top, load_yaml_file

__all__ = [
    "DEFAULT_ROW_CODE_PATTERN",
    "check_files",
    "check_text",
    "cmd_vocabulary",
    "discover_vocabulary",
    "load_vocabulary_spec",
]

VOCAB_REL = os.path.join(".agentik", "vocabulary.yaml")
FENCE_RE = re.compile(r"^\s{0,3}(```+|~~~+)")
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
DEFAULT_ROW_CODE_PATTERN = (
    r"(?<![vV./-])\b(?!k8s\b|p2p\b|c2c\b)(?:(?:nm|al|hw|ux|nw|bs|lr|sc|ak|ar|dc|fk|rp|rw"
    r"|sq|sr|sw|sd|pl|lg|ld|fl|hk|gs|rj|lk|ab|aw|rl|pd|ci|bl|da)[0-9]{1,3}[a-z0-9]*"
    r"(?:-[a-z0-9-]+)?|[pkc][0-9]{1,3}[a-z]|r[0-9]{1,2}-[a-z0-9]+)\b"
)


def _auto_vocab_disabled(env=None):
    env = os.environ if env is None else env
    for key in ("AGENTIK_NO_AUTO_VOCAB", "RESPEAK_NO_AUTO_VOCAB"):
        val = (env.get(key) or "").strip().lower()
        if val and val not in ("0", "false", "no", "off"):
            return True
    return False


def discover_vocabulary(start_dir, env=None):
    """Find `.agentik/vocabulary.yaml` at or above `start_dir` (including tree folder)."""
    if not start_dir or _auto_vocab_disabled(env):
        return None
    cur = os.path.abspath(start_dir)
    if os.path.isfile(cur):
        cur = os.path.dirname(cur)
    while True:
        cand = os.path.join(cur, VOCAB_REL)
        if os.path.isfile(cand):
            return cand
        if os.path.exists(os.path.join(cur, ".git")):
            parent_cand = os.path.join(os.path.dirname(cur), VOCAB_REL)
            if os.path.isfile(parent_cand):
                return parent_cand
            break
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return None


def load_vocabulary_spec(path):
    raw = load_yaml_file(path)
    try:
        return _compile_vocabulary(raw, path)
    except (re.error, TypeError, RecursionError, OverflowError) as exc:
        raise ValueError(f"{path}: invalid vocabulary rule ({exc})") from exc


def _compile_vocabulary(raw, path):
    rules_cfg = raw.get("rules") if isinstance(raw.get("rules"), dict) else {}
    compiled = []

    for entry in raw.get("preferred") or []:
        if not isinstance(entry, dict):
            continue
        term = str(entry.get("term") or "").strip()
        if not term:
            continue
        severity = str(entry.get("severity") or "warn")
        flags = 0 if entry.get("case_sensitive") else re.I
        excs = [re.compile(str(x), flags) for x in (entry.get("exceptions") or [])]
        scopes = [str(g) for g in (entry.get("scopes") or [])]
        for bad in entry.get("instead_of") or []:
            bad_s = str(bad)
            if not bad_s:
                continue
            pat = (
                r"\b" + re.escape(bad_s) + r"\b"
                if re.match(r"^\w", bad_s) and re.search(r"\w$", bad_s)
                else re.escape(bad_s)
            )
            item_excs = list(excs)
            if bad_s.lower() in term.lower():
                item_excs.append(re.compile(r"\b" + re.escape(term) + r"\b", flags))
            compiled.append({
                "kind": "preferred",
                "rx": re.compile(pat, flags),
                "severity": severity,
                "fix": "use '%s' instead of '%s'" % (term, bad_s),
                "exceptions": item_excs,
                "scopes": scopes,
            })

    for entry in raw.get("retired") or []:
        if not isinstance(entry, dict):
            continue
        severity = str(entry.get("severity") or "error")
        flags = 0 if entry.get("case_sensitive") else re.I
        phrase = entry.get("phrase")
        pat_s = str(entry.get("pattern") or "")
        if not pat_s and phrase:
            phrase_s = str(phrase)
            pat_s = (
                r"\b" + re.escape(phrase_s) + r"\b"
                if re.match(r"^\w", phrase_s) and re.search(r"\w$", phrase_s)
                else re.escape(phrase_s)
            )
        if not pat_s:
            continue
        excs = [re.compile(str(x), flags) for x in (entry.get("exceptions") or [])]
        scopes = [str(g) for g in (entry.get("scopes") or [])]
        fix = str(entry.get("fix") or "retired by project vocabulary")
        compiled.append({
            "kind": "retired",
            "rx": re.compile(pat_s, flags),
            "severity": severity,
            "fix": fix,
            "exceptions": excs,
            "scopes": scopes,
        })

    if rules_cfg.get("no_bare_row_codes_to_owner") is True:
        row_pat = str(rules_cfg.get("row_code_pattern") or DEFAULT_ROW_CODE_PATTERN)
        owner_scopes = rules_cfg.get("owner_scopes")
        scopes = [str(g) for g in owner_scopes] if isinstance(owner_scopes, list) else []
        compiled.append({
            "kind": "bare_row_code",
            "rx": re.compile(row_pat),
            "severity": "error",
            "fix": "describe the change in plain words and wrap any row id in backticks",
            "exceptions": [],
            "scopes": scopes,
        })

    if rules_cfg.get("no_em_dash") is True:
        compiled.append({
            "kind": "em_dash",
            "rx": re.compile("\u2014"),
            "severity": "error",
            "fix": "replace em-dash with a colon, semicolon, comma, or period",
            "exceptions": [],
            "scopes": [],
        })

    return {
        "path": os.path.abspath(path),
        "domain": raw.get("domain") or "",
        "rules": compiled,
    }


def _scope_matches(scopes, rel_path):
    if not scopes:
        return True
    if not rel_path:
        return False
    norm = rel_path.replace(os.sep, "/").lstrip("./")
    base = os.path.basename(norm)
    for glob in scopes:
        if fnmatch.fnmatch(norm, glob) or fnmatch.fnmatch(base, glob):
            return True
    return False


def check_text(text, spec, rel_path="", owner_facing=False):
    """Scan `text` outside fenced code and inline backticks, returning hit dicts."""
    hits = []
    fence = None
    for lineno, raw_line in enumerate((text or "").splitlines(), 1):
        opened = FENCE_RE.match(raw_line)
        if opened:
            ch = opened.group(1)[0]
            fence = None if fence == ch else (fence or ch)
            continue
        if fence is not None:
            continue
        if raw_line.lstrip().startswith("<!--") and raw_line.rstrip().endswith("-->"):
            continue
        cleaned = INLINE_CODE_RE.sub(" ", raw_line)
        for rule in spec.get("rules") or []:
            if rule["kind"] == "bare_row_code" and rule["scopes"] and not owner_facing:
                if not _scope_matches(rule["scopes"], rel_path):
                    continue
            elif not _scope_matches(rule["scopes"], rel_path):
                continue
            # A permitted phrase exempts only the occurrence it contains.
            spans = sorted(match.span() for ex in rule["exceptions"] for match in ex.finditer(cleaned))
            index, covered = 0, -1
            for m in rule["rx"].finditer(cleaned):
                while index < len(spans) and spans[index][0] <= m.start():
                    covered = max(covered, spans[index][1])
                    index += 1
                if covered >= m.end():
                    continue
                hits.append({
                    "line": lineno,
                    "match": m.group(0),
                    "kind": rule["kind"],
                    "severity": rule["severity"],
                    "fix": rule["fix"],
                })
    return hits


def check_files(paths, repo=None, vocab_file=None, env=None):
    base_dir = os.path.abspath(repo) if repo else (
        os.path.dirname(os.path.abspath(paths[0])) if paths else os.getcwd()
    )
    vpath = os.path.abspath(vocab_file) if vocab_file else discover_vocabulary(base_dir, env=env)
    if not vpath:
        return {"ok": True, "vocabulary": None, "files": [], "errors": 0, "warnings": 0}
    spec = load_vocabulary_spec(vpath)
    top = find_git_top(base_dir) or os.path.dirname(os.path.dirname(vpath))
    file_reports = []
    err_count = 0
    warn_count = 0
    for path in paths:
        apath = os.path.abspath(path)
        rel = os.path.relpath(apath, top) if apath.startswith(top + os.sep) else os.path.basename(apath)
        with open(apath, encoding="utf-8", errors="replace") as fh:
            hits = check_text(fh.read(), spec, rel_path=rel)
        for h in hits:
            if h["severity"] == "error":
                err_count += 1
            else:
                warn_count += 1
        file_reports.append({"path": apath, "rel": rel, "hits": hits})
    return {
        "ok": err_count == 0,
        "vocabulary": vpath,
        "domain": spec.get("domain") or "",
        "files": file_reports,
        "errors": err_count,
        "warnings": warn_count,
    }


def cmd_vocabulary(args, out, err):
    t = term_from_args(args, out=out, err=err)
    try:
        report = check_files(args.files, repo=args.repo, vocab_file=args.vocabulary,
                             env=getattr(args, "_env", None))
    except (OSError, ValueError) as exc:
        if args.json:
            t.json({"ok": False, "error": str(exc)})
            return 2
        return refuse(t, "vocabulary", str(exc))
    if args.json:
        t.json(report)
    else:
        if not report["vocabulary"]:
            t.out.put("vocabulary: no .agentik/vocabulary.yaml found; 0 findings\n")
            return 0
        for item in report["files"]:
            for h in item["hits"]:
                t.out.put("%s:%d: [%s] %r: %s\n" % (
                    item["rel"], h["line"], h["severity"], h["match"], h["fix"]
                ))
        t.out.put("vocabulary: %d errors, %d warnings (%s)\n" % (
            report["errors"], report["warnings"], report["vocabulary"]
        ))
    return 0 if report["ok"] else 1
