"""agentik_core.search_cli: `agentik search <query>` (R6).

Repo-scoped SQLite FTS5 (`search`/`search_docs`) plus optional ephemeral Markdown scan,
strictly scoped to the canonical repo ID (0 cross-repo leaks). Exits 2 on malformed FTS5 syntax.

Python 3.9 floor; standard library + agentik_core + agentik_term.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import os
import re
import sqlite3
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

from agentik_term import term

from . import repo_cli, repo_config, state_db

__all__ = [
    "SEARCH_SCHEMA",
    "index_store",
    "run_search",
    "cmd_search",
]

SEARCH_SCHEMA = "agentik.search/1"
_SKIP_DIRS = frozenset({".git", "__pycache__", "node_modules", ".venv", "venv"})
_TERM_TOKEN = re.compile(r"[A-Za-z0-9_]+")
_SURROGATE_BAD = re.compile(r"[\ud800-\udfff]")
_FTS_OPERATORS = frozenset({"AND", "OR", "NOT", "NEAR"})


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


def _default_db_path(env: Optional[Dict[str, str]] = None) -> str:
    env_map = os.environ if env is None else env
    if env_map.get("AGENTIK_STATE_DB"):
        return os.path.expanduser(env_map["AGENTIK_STATE_DB"])
    state_home = env_map.get("XDG_STATE_HOME")
    if not state_home:
        home = env_map.get("HOME") or os.path.expanduser("~")
        state_home = os.path.join(home, ".local", "state")
    return os.path.join(state_home, "agentik", "state.db")


def _emit_error(t: term.Term, code: str, message: str, *, fix: str = "",
                json_mode: bool = False, exit_code: int = 2) -> int:
    if json_mode:
        t.json({
            "schema": SEARCH_SCHEMA,
            "ok": False,
            "error": {"code": code, "message": message, "remedy": fix or None},
        })
        return exit_code
    t.refusal_card(
        label="search",
        state="refused" if exit_code == 2 else "failed",
        why=message,
        fix=fix,
        next_command=bool(fix),
        err=True,
    )
    return exit_code


def _upsert_fts_doc(conn: sqlite3.Connection, kind: str, ref_id: int, title: str, body: str) -> int:
    row = conn.execute(
        "SELECT id FROM search_docs WHERE kind = ? AND ref_id = ?",
        (kind, ref_id),
    ).fetchone()
    if row is not None:
        doc_id = row[0]
        conn.execute("DELETE FROM search WHERE rowid = ?", (doc_id,))
    else:
        doc_id = conn.execute(
            "INSERT INTO search_docs (kind, ref_id) VALUES (?, ?)",
            (kind, ref_id),
        ).lastrowid
    conn.execute(
        "INSERT INTO search (rowid, title, body) VALUES (?, ?, ?)",
        (doc_id, title or "", body or ""),
    )
    return doc_id


def index_store(conn: sqlite3.Connection, *, records_repo: Optional[str] = None) -> int:
    """Idempotently populate `search_docs` and contentless FTS5 `search` from state_db tables."""
    indexed = 0
    conn.execute("BEGIN IMMEDIATE")
    try:
        if records_repo is not None:
            wi_rows = conn.execute(
                "SELECT id, key, title, origin, ruling, owed, source_path FROM work_items "
                "WHERE records_repo = ? ORDER BY id",
                (records_repo,),
            ).fetchall()
            f_rows = conn.execute(
                "SELECT id, ext_id, area, section, finding, evidence, origin FROM findings "
                "WHERE records_repo = ? ORDER BY id",
                (records_repo,),
            ).fetchall()
        else:
            wi_rows = conn.execute(
                "SELECT id, key, title, origin, ruling, owed, source_path FROM work_items ORDER BY id"
            ).fetchall()
            f_rows = conn.execute(
                "SELECT id, ext_id, area, section, finding, evidence, origin FROM findings ORDER BY id"
            ).fetchall()

        for wid, key, title, origin, ruling, owed, source_path in wi_rows:
            doc_title = "%s %s" % (key, title or "")
            doc_body = " ".join(p for p in (key, title, origin, ruling, owed, source_path) if p)
            _upsert_fts_doc(conn, "work_item", wid, doc_title.strip(), doc_body)
            indexed += 1

        for fid, ext_id, area, section, finding, evidence, origin in f_rows:
            doc_title = "%s %s" % (ext_id, finding or "")
            doc_body = " ".join(p for p in (ext_id, area, section, finding, evidence, origin) if p)
            _upsert_fts_doc(conn, "finding", fid, doc_title.strip(), doc_body)
            indexed += 1

        art_rows = conn.execute(
            "SELECT id, path FROM review_artifacts ORDER BY id"
        ).fetchall()
        for aid, apath in art_rows:
            art_text = ""
            if apath and os.path.isfile(apath):
                try:
                    with open(apath, "rb") as fh:
                        art_text = fh.read(262144).decode("utf-8", "replace")
                except OSError:
                    art_text = ""
            _upsert_fts_doc(conn, "artifact", aid, os.path.basename(apath or ""), art_text or apath or "")
            indexed += 1

        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return indexed


def _has_unindexed_rows(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT EXISTS ("
        "  SELECT 1 FROM work_items AS w WHERE NOT EXISTS ("
        "    SELECT 1 FROM search_docs AS d WHERE d.kind = 'work_item' AND d.ref_id = w.id"
        "  )"
        ") OR EXISTS ("
        "  SELECT 1 FROM findings AS f WHERE NOT EXISTS ("
        "    SELECT 1 FROM search_docs AS d WHERE d.kind = 'finding' AND d.ref_id = f.id"
        "  )"
        ") OR EXISTS ("
        "  SELECT 1 FROM review_artifacts AS a WHERE NOT EXISTS ("
        "    SELECT 1 FROM search_docs AS d WHERE d.kind = 'artifact' AND d.ref_id = a.id"
        "  )"
        ")"
    ).fetchone()
    return bool(row and row[0])


def _path_matches_ident(cand_path: str, scope_ident: Dict[str, Any],
                        env: Optional[Dict[str, str]] = None) -> bool:
    top = scope_ident["top"]
    cid = scope_ident["id"]
    p_top = scope_ident.get("primary_top") or top
    want_dev_ino = (scope_ident["dev"], scope_ident["ino"])
    if cand_path in (top, cid, p_top):
        return True
    if os.path.exists(cand_path):
        try:
            other = repo_cli.canonical_repo_identity(cand_path, env=env)
            return (
                (other["dev"], other["ino"]) == want_dev_ino
                or other["id"] == cid
                or other["top"] in (top, p_top)
            )
        except OSError:
            return False
    return repo_config.disk_case(os.path.realpath(cand_path)) in (top, cid, p_top)


def _matches_repo_scope(conn: sqlite3.Connection, stored_repo: Optional[str],
                        scope_ident: Dict[str, Any],
                        explicit_records_repo: Optional[str],
                        env: Optional[Dict[str, str]] = None) -> bool:
    """Strict repo scope matcher with zero cross-repo leaks."""
    if not stored_repo:
        return False
    if explicit_records_repo is not None:
        return stored_repo == explicit_records_repo

    top = scope_ident["top"]

    # If stored_repo looks like a filesystem path, match strictly by canonical identity (never basename!)
    if os.path.isabs(stored_repo) or os.sep in stored_repo:
        return _path_matches_ident(stored_repo, scope_ident, env=env)

    # Bare repo name (as import_hq writes os.path.basename(root) by default)
    allowed_names = {os.path.basename(top)}
    cdir = scope_ident.get("common_dir")
    if cdir and os.path.basename(cdir) == ".git":
        allowed_names.add(os.path.basename(os.path.dirname(cdir)))
    if stored_repo not in allowed_names:
        return False

    # Disambiguate bare names against import_runs.source_root so two repos sharing a basename never leak
    source_roots = [
        r[0] for r in conn.execute(
            "SELECT DISTINCT source_root FROM import_runs WHERE source_root IS NOT NULL"
        ).fetchall()
        if isinstance(r[0], str) and r[0]
    ]
    roots_for_name = [
        sr for sr in source_roots
        if os.path.basename(sr.rstrip(os.sep)) == stored_repo
    ]
    if roots_for_name:
        return any(_path_matches_ident(sr, scope_ident, env=env) for sr in roots_for_name)
    return True


def _artifact_in_scope(conn: sqlite3.Connection, art_path: Optional[str], work_item_id: Optional[int],
                       scope_ident: Dict[str, Any], explicit_records_repo: Optional[str],
                       env: Optional[Dict[str, str]] = None) -> bool:
    if work_item_id is not None:
        row = conn.execute(
            "SELECT records_repo FROM work_items WHERE id = ?", (work_item_id,)
        ).fetchone()
        if row is not None:
            return _matches_repo_scope(conn, row[0], scope_ident, explicit_records_repo, env=env)
    if art_path and os.path.exists(art_path):
        try:
            top_st = os.stat(scope_ident["top"])
            real_art = os.path.realpath(art_path)
            return repo_config.within(real_art, top_st)
        except OSError:
            return False
    return False


def _extract_markdown_terms(query: str) -> List[str]:
    terms: List[str] = []
    for tok in _TERM_TOKEN.findall(query):
        if tok.upper() in _FTS_OPERATORS:
            continue
        low = tok.casefold()
        if low and low not in terms:
            terms.append(low)
    return terms


def _scan_ephemeral_markdown(top: str, repo_id: str, query: str, limit: int) -> List[Dict[str, Any]]:
    """Ephemeral in-memory scan of *.md files strictly inside `top` (never follows escaping symlinks)."""
    terms = _extract_markdown_terms(query)
    if not terms:
        return []
    try:
        top_stat = os.stat(top)
    except OSError:
        return []

    hits: List[Dict[str, Any]] = []
    for dirpath, dirnames, filenames in os.walk(top, followlinks=False):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in _SKIP_DIRS and not os.path.islink(os.path.join(dirpath, d))
        )
        for fname in sorted(filenames):
            if not fname.casefold().endswith(".md"):
                continue
            full = os.path.join(dirpath, fname)
            real = os.path.realpath(full)
            if not repo_config.within(real, top_stat):
                continue
            if not os.path.isfile(real):
                continue
            try:
                with open(real, "rb") as fh:
                    text = fh.read(262144).decode("utf-8", "replace")
            except OSError:
                continue
            rel = os.path.relpath(full, top).replace(os.sep, "/")
            title = fname
            for lineno, line in enumerate(text.splitlines(), 1):
                if lineno == 1 and line.startswith("# "):
                    title = line[2:].strip() or fname
                low = line.casefold()
                if all(t_tok in low for t_tok in terms):
                    hits.append({
                        "source": "markdown",
                        "kind": "markdown",
                        "id": "%s:%d" % (rel, lineno),
                        "repo_id": repo_id,
                        "title": title,
                        "snippet": line.strip()[:200],
                        "path": rel,
                        "line": lineno,
                        "score": 0.0,
                    })
                    if len(hits) >= limit:
                        return hits
                    break
    return hits


def _build_search_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agentik search", add_help=False)
    p.add_argument("query", nargs="*")
    p.add_argument("--repo", default=None)
    p.add_argument("--records-repo", default=None)
    p.add_argument("--db", default=None)
    p.add_argument("--markdown", action="store_true", default=False)
    p.add_argument("--reindex", action="store_true", default=False)
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--json", action="store_true", default=False)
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


def run_search(argv: Sequence[str], *, out=None, err=None, env=None,
               cwd: Optional[str] = None,
               global_flags: Optional[Dict[str, Any]] = None) -> int:
    """Execute `agentik search <query>`."""
    env_map = os.environ if env is None else env
    work_cwd = os.getcwd() if cwd is None else cwd
    if any(isinstance(a, str) and bool(_SURROGATE_BAD.search(a)) for a in argv):
        json_mode = ("--json" in argv) or bool((global_flags or {}).get("json_mode", False))
        t = _make_term(out=out, err=err, env=env_map, flags=global_flags, json_mode=json_mode)
        return _emit_error(
            t, "invalid_encoding", "arguments contain invalid UTF-8 bytes",
            json_mode=json_mode, exit_code=2,
        )
    parser = _build_search_parser()
    ns, err_msg = _parse_local(parser, argv)
    json_mode = bool(getattr(ns, "json", False)) or bool((global_flags or {}).get("json_mode", False))
    t = _make_term(out=out, err=err, env=env_map, flags=global_flags, json_mode=json_mode)

    if err_msg or ns is None:
        return _emit_error(
            t, "usage", err_msg or "invalid usage",
            fix="agentik search --help", json_mode=json_mode, exit_code=2,
        )

    query = " ".join(ns.query).strip()
    if not query:
        return _emit_error(
            t, "empty_query", "search query must not be empty",
            fix="agentik search <query>", json_mode=json_mode, exit_code=2,
        )
    if ns.limit is not None and ns.limit < 1:
        return _emit_error(
            t, "invalid_limit", "--limit must be at least 1",
            json_mode=json_mode, exit_code=2,
        )

    repo_dir = ns.repo or work_cwd
    if not os.path.isdir(repo_dir):
        return _emit_error(
            t, "not_a_directory", "%s is not a directory" % repo_dir,
            json_mode=json_mode, exit_code=2,
        )
    scope_ident = repo_cli.canonical_repo_identity(repo_dir, env=env_map)
    db_path = ns.db or _default_db_path(env_map)

    try:
        conn = state_db.open(db_path, readonly=not ns.reindex)
    except state_db.StateError as exc:
        return _emit_error(
            t, "store_unavailable", exc.reason,
            fix="agentik work import-rows", json_mode=json_mode, exit_code=2,
        )

    if not ns.reindex:
        need_sync = False
        try:
            need_sync = _has_unindexed_rows(conn)
        except sqlite3.Error:
            need_sync = False
        if need_sync:
            wconn = None
            with contextlib.suppress(state_db.StateError, sqlite3.Error):
                wconn = state_db.open(db_path, readonly=False)
            if wconn is not None:
                try:
                    index_store(wconn)
                except sqlite3.Error:
                    wconn.close()
                else:
                    conn.close()
                    conn = wconn

    hits: List[Dict[str, Any]] = []
    try:
        if ns.reindex:
            index_store(conn)
        try:
            raw_matches = conn.execute(
                "SELECT s.rowid, bm25(search), d.kind, d.ref_id "
                "FROM search AS s "
                "JOIN search_docs AS d ON d.id = s.rowid "
                "WHERE search MATCH ? "
                "ORDER BY bm25(search), s.rowid",
                (query,),
            ).fetchall()
        except sqlite3.OperationalError as exc:
            return _emit_error(
                t, "invalid_fts5_query", "malformed FTS5 query: %s" % exc,
                fix='agentik search "plain terms"', json_mode=json_mode, exit_code=2,
            )

        for _rowid, score, kind, ref_id in raw_matches:
            if len(hits) >= ns.limit:
                break
            if kind == "work_item":
                wi = conn.execute(
                    "SELECT records_repo, key, title, status, source_path FROM work_items WHERE id = ?",
                    (ref_id,),
                ).fetchone()
                if not wi or not _matches_repo_scope(conn, wi[0], scope_ident, ns.records_repo, env=env_map):
                    continue
                hits.append({
                    "source": "fts5",
                    "kind": "work_item",
                    "id": wi[1],
                    "repo_id": scope_ident["id"],
                    "title": wi[2] or wi[1],
                    "snippet": "%s (%s)" % (wi[2] or wi[1], wi[3]),
                    "path": wi[4],
                    "score": float(score) if score is not None else 0.0,
                })
            elif kind == "finding":
                fi = conn.execute(
                    "SELECT records_repo, ext_id, level, finding, source_path FROM findings WHERE id = ?",
                    (ref_id,),
                ).fetchone()
                if not fi or not _matches_repo_scope(conn, fi[0], scope_ident, ns.records_repo, env=env_map):
                    continue
                hits.append({
                    "source": "fts5",
                    "kind": "finding",
                    "id": fi[1],
                    "repo_id": scope_ident["id"],
                    "title": "%s [%s]" % (fi[1], fi[2] or "unleveled"),
                    "snippet": fi[3],
                    "path": fi[4],
                    "score": float(score) if score is not None else 0.0,
                })
            elif kind == "artifact":
                art = conn.execute(
                    "SELECT work_item_id, path, sha256 FROM review_artifacts WHERE id = ?",
                    (ref_id,),
                ).fetchone()
                if not art or not _artifact_in_scope(conn, art[1], art[0], scope_ident, ns.records_repo, env=env_map):
                    continue
                hits.append({
                    "source": "fts5",
                    "kind": "artifact",
                    "id": str(ref_id),
                    "repo_id": scope_ident["id"],
                    "title": os.path.basename(art[1] or ""),
                    "snippet": art[1] or "",
                    "path": art[1],
                    "score": float(score) if score is not None else 0.0,
                })
    finally:
        conn.close()

    if ns.markdown and len(hits) < ns.limit:
        md_hits = _scan_ephemeral_markdown(
            scope_ident["top"], scope_ident["id"], query, ns.limit - len(hits)
        )
        hits.extend(md_hits)

    if json_mode:
        t.json({
            "schema": SEARCH_SCHEMA,
            "ok": True,
            "query": query,
            "repo_id": scope_ident["id"],
            "records_repo": ns.records_repo or os.path.basename(scope_ident["top"]),
            "markdown_scanned": bool(ns.markdown),
            "hits": hits,
        })
        return 0

    if not hits:
        t.empty_section("search: %s" % query, count_note="0 hits in %s" % os.path.basename(scope_ident["top"]))
        return 0

    rows = [("ok", "%s:%s" % (h["kind"], h["id"]), h["snippet"]) for h in hits]
    t.reading(header="search: %s" % query, grade="healthy", rows=rows, passed=len(hits))
    return 0


def cmd_search(args, out, err) -> int:
    """Adapter for `agentik_harness.cli` dispatch."""
    argv: List[str] = list(getattr(args, "query", None) or [])
    if getattr(args, "repo", None):
        argv.extend(["--repo", args.repo])
    if getattr(args, "records_repo", None):
        argv.extend(["--records-repo", args.records_repo])
    if getattr(args, "db", None):
        argv.extend(["--db", args.db])
    if getattr(args, "markdown", False):
        argv.append("--markdown")
    if getattr(args, "reindex", False):
        argv.append("--reindex")
    if getattr(args, "limit", None) is not None:
        argv.extend(["--limit", str(args.limit)])
    if getattr(args, "json", False):
        argv.append("--json")
    return run_search(
        argv,
        out=out,
        err=err,
        env=getattr(args, "_env", None),
        global_flags=getattr(args, "_global_flags", None),
    )
