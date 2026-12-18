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
import stat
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
_REGULAR_MODES = frozenset({"100644", "100755"})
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
        state="refused" if exit_code == 2 else ("unknown" if exit_code == 3 else "failed"),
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


def _repo_id_of(path: str, env: Optional[Dict[str, str]] = None,
                cache: Optional[Dict[str, Optional[str]]] = None) -> Optional[str]:
    """The common git directory's real path of the repository holding `path` (a folder's own
    real path where it is no checkout); None where `path` does not resolve to a folder."""
    if cache is not None and path in cache:
        return cache[path]
    rid: Optional[str] = None
    if os.path.isabs(path) and os.path.isdir(path):
        try:
            rid = repo_cli.canonical_repo_identity(path, env=env)["id"]
        except OSError:
            rid = None
    if cache is not None:
        cache[path] = rid
    return rid


def _matches_repo_scope(conn: sqlite3.Connection, stored_repo: Optional[str],
                        scope_ident: Dict[str, Any],
                        explicit_records_repo: Optional[str],
                        env: Optional[Dict[str, str]] = None,
                        cache: Optional[Dict[str, Optional[str]]] = None) -> bool:
    """Whether a row whose `records_repo` is `stored_repo` belongs to the caller's repository,
    told by the common git directory's real path, never by a folder name (F-B1)."""
    if not stored_repo:
        return False
    if explicit_records_repo is not None:
        return stored_repo == explicit_records_repo

    want = scope_ident["id"]

    # A path: in scope when its own repository is the caller's.
    if os.path.isabs(stored_repo) or os.sep in stored_repo:
        return _repo_id_of(stored_repo, env=env, cache=cache) == want

    # A bare name (import_hq's default is the root's folder name): the store cannot tell which
    # root wrote the row, so every recorded import root of that name must be the caller's
    # repository; a root that no longer resolves counts as another repository. The roots are
    # read as bytes: one that is not strict UTF-8 or holds a NUL is a root of another
    # repository, never passed to `os.path` (R12), so its name is out of scope.
    sep = os.sep.encode("ascii")
    want_name = stored_repo.encode("utf-8", "surrogateescape")
    roots_for_name: List[Optional[str]] = []
    for (raw,) in conn.execute(
        "SELECT DISTINCT CAST(source_root AS BLOB) FROM import_runs WHERE source_root IS NOT NULL"
    ).fetchall():
        if not raw or bytes(raw).rstrip(sep).rsplit(sep, 1)[-1] != want_name:
            continue
        try:
            root: Optional[str] = bytes(raw).decode("utf-8")
        except UnicodeDecodeError:
            root = None
        roots_for_name.append(None if root is None or "\0" in root else root)
    if not roots_for_name:
        return False
    return all(sr is not None and _repo_id_of(sr, env=env, cache=cache) == want
               for sr in roots_for_name)


def _artifact_in_scope(conn: sqlite3.Connection, art_path: Optional[str], work_item_id: Optional[int],
                       scope_ident: Dict[str, Any], explicit_records_repo: Optional[str],
                       env: Optional[Dict[str, str]] = None,
                       cache: Optional[Dict[str, Optional[str]]] = None) -> bool:
    if work_item_id is not None:
        row = conn.execute(
            "SELECT records_repo FROM work_items WHERE id = ?", (work_item_id,)
        ).fetchone()
        if row is not None:
            return _matches_repo_scope(conn, row[0], scope_ident, explicit_records_repo,
                                       env=env, cache=cache)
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


def _tracked_markdown(top: str, env: Optional[Dict[str, str]] = None) -> List[str]:
    """The `.md` entries of the checkout's index whose mode is a regular file (`100644` or
    `100755`): no link (`120000`), no nested repository or submodule (`160000`), nothing
    under `.git`, nothing untracked or ignored (F-B2). The list is read as bytes and split at
    NUL, each path taken with `os.fsdecode`, so a carriage return or a byte that is not UTF-8
    is kept as git wrote it. The order is the paths' byte order, a folder's files not before
    its subfolders'."""
    rc, out, _ = repo_cli._git_run_bytes(top, ["ls-files", "--stage", "-z"], env=env)
    if rc != 0:
        return []
    found = set()
    for entry in out.split(b"\0"):
        meta, tab, raw = entry.partition(b"\t")
        if not tab or not raw:
            continue
        mode = meta.split(b" ", 1)[0].decode("ascii", "replace")
        if mode not in _REGULAR_MODES or not raw.lower().endswith(b".md"):
            continue
        found.add(raw)
    return [os.fsdecode(raw) for raw in sorted(found)]


def _read_tracked_file(top: str, rel: str) -> Optional[str]:
    """The text of `<top>/<rel>`, opened with no link followed: `lstat` says a regular file,
    no parent folder is a link (the real path is the top joined with the entry), and the open
    uses `O_NOFOLLOW`. None where any of these does not hold."""
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return None
    full = os.path.join(top, *parts)
    try:
        if not stat.S_ISREG(os.lstat(full).st_mode):
            return None
        if os.path.realpath(full) != full:
            return None
        fd = os.open(full, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        with os.fdopen(fd, "rb") as fh:
            fd = -1
            return fh.read(262144).decode("utf-8", "replace")
    except OSError:
        return None
    finally:
        if fd >= 0:
            os.close(fd)


def _scan_ephemeral_markdown(top: str, repo_id: str, query: str, limit: int,
                             env: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
    """Ephemeral in-memory scan of the checkout's tracked `.md` files; a folder that is no git
    checkout gets no scan. Hits come in the tracked paths' byte order, one per file, and stop
    at `limit`."""
    terms = _extract_markdown_terms(query)
    if not terms:
        return []

    hits: List[Dict[str, Any]] = []
    for rel in _tracked_markdown(top, env=env):
        text = _read_tracked_file(top, rel)
        if text is None:
            continue
        fname = rel.rsplit("/", 1)[-1]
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
    p.add_argument(
        "--markdown", action="store_true", default=False,
        help="also scan the checkout's tracked Markdown files; their hits come in the tracked "
             "paths' byte order (a folder's files not before its subfolders'), cut at --limit",
    )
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


class _MalformedQuery(Exception):
    """SQLite refused the MATCH text."""


def _store_hits(conn: sqlite3.Connection, query: str, limit: int, scope_ident: Dict[str, Any],
                records_repo: Optional[str], env: Optional[Dict[str, str]]) -> List[Dict[str, Any]]:
    """The FTS5 hits in the caller's scope, at most `limit`."""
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
        raise _MalformedQuery(str(exc)) from None

    cache: Dict[str, Optional[str]] = {}
    hits: List[Dict[str, Any]] = []
    for _rowid, score, kind, ref_id in raw_matches:
        if len(hits) >= limit:
            break
        if kind == "work_item":
            wi = conn.execute(
                "SELECT records_repo, key, title, status, source_path FROM work_items WHERE id = ?",
                (ref_id,),
            ).fetchone()
            if not wi or not _matches_repo_scope(conn, wi[0], scope_ident, records_repo,
                                                 env=env, cache=cache):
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
            if not fi or not _matches_repo_scope(conn, fi[0], scope_ident, records_repo,
                                                 env=env, cache=cache):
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
            if not art or not _artifact_in_scope(conn, art[1], art[0], scope_ident, records_repo,
                                                 env=env, cache=cache):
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
    return hits


class _NotAStore(sqlite3.DatabaseError):
    """The file at `--db` holds no `schema_version` table: no agentik store."""


def _is_busy(exc: BaseException) -> bool:
    """A held write lock, told from other errors by an `OperationalError` naming it."""
    if not isinstance(exc, sqlite3.OperationalError):
        return False
    msg = str(exc).casefold()
    return "locked" in msg or "busy" in msg


def _require_store(conn: sqlite3.Connection, db_path: str) -> None:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_version'"
    ).fetchone()
    if row is None:
        raise _NotAStore("no schema_version table: %s is no agentik store" % db_path)


def _search_store(db_path: str, reindex: bool, query: str, limit: int,
                  scope_ident: Dict[str, Any], records_repo: Optional[str],
                  env: Optional[Dict[str, str]]) -> Tuple[List[Dict[str, Any]], bool]:
    """(the FTS5 hits, whether rows have no search document). A plain search opens the store
    read-only and writes nothing; `--reindex` first checks, read-only, that an existing file is
    a store, so a file that is none is never migrated into one."""
    if reindex and os.path.exists(db_path):
        probe_conn = state_db.open(db_path, readonly=True)
        try:
            _require_store(probe_conn, db_path)
        finally:
            probe_conn.close()
    conn = state_db.open(db_path, readonly=not reindex)
    try:
        _require_store(conn, db_path)
        unindexed = False
        if reindex:
            index_store(conn)
        else:
            unindexed = _has_unindexed_rows(conn)
        return _store_hits(conn, query, limit, scope_ident, records_repo, env), unindexed
    finally:
        conn.close()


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

    hits: List[Dict[str, Any]] = []
    unindexed = False
    # A plain search only reads: an absent store is an empty answer, and nothing is created
    # or written (F-B3). `--reindex` is the one search that writes.
    if ns.reindex or os.path.exists(db_path):
        try:
            hits, unindexed = _search_store(db_path, ns.reindex, query, ns.limit, scope_ident,
                                            ns.records_repo, env_map)
        except _MalformedQuery as exc:
            return _emit_error(
                t, "invalid_fts5_query", "malformed FTS5 query: %s" % exc,
                fix='agentik search "plain terms"', json_mode=json_mode, exit_code=2,
            )
        except state_db.StateError as exc:
            return _emit_error(
                t, "store_unavailable", exc.reason,
                fix="agentik work import-rows", json_mode=json_mode, exit_code=2,
            )
        except (sqlite3.Error, OSError) as exc:
            if _is_busy(exc):
                return _emit_error(
                    t, "store_busy",
                    "the store %s is busy: another writer held it past the busy timeout (%s)"
                    % (db_path, exc),
                    fix="agentik search --reindex", json_mode=json_mode, exit_code=3,
                )
            return _emit_error(
                t, "store_unavailable", "the store %s cannot be read: %s" % (db_path, exc),
                json_mode=json_mode, exit_code=2,
            )

    if ns.markdown and len(hits) < ns.limit and scope_ident["is_git"]:
        md_hits = _scan_ephemeral_markdown(
            scope_ident["top"], scope_ident["id"], query, ns.limit - len(hits), env=env_map,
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
            "unindexed": unindexed,
            "hits": hits,
        })
        return 0

    if unindexed:
        t.put("search: rows without a search document are not searched; run agentik search --reindex\n",
              err=True)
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
