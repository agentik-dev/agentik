"""Steps of features/store.feature, work.feature, findings.feature, state.feature and
search.feature: spec records 11, 17 and 23 over the store `agentik_core.state_db` and the
`agentik work`, `findings`, `state` and `search` verbs, each run as `agentik-harness <verb>` in
a child interpreter under the fixture home (`features.steps.fixture`). A child can carry one
fake of SQLite, named by its first argument: `ver:X.Y.Z` answers version X.Y.Z, `nofts` answers
compile options without FTS5, `delete` answers journal mode `delete` to the WAL pragma, `spy`
logs each path `sqlite3.connect` is given to `$SPY_LOG`, and `none` is no fake."""

import hashlib
import json
import os
import shlex
import sqlite3
import time

from gherkin_run import step
from features.steps import fixture as fx

DAY = 86400.0

# The fakes, then a statement of `code` or the CLI; the CLI's exit is the child's.
FAKES = r"""
import os, runpy, sqlite3, sys, urllib.parse
fake = sys.argv[1]
real = sqlite3.connect
class Conn(sqlite3.Connection):
    def execute(self, sql, *a):
        low = sql.lower()
        if fake == "nofts" and "compile_options" in low:
            sql = "SELECT 'THREADSAFE=1'"
        if fake == "delete" and "journal_mode" in low and "wal" in low:
            sql = "PRAGMA journal_mode = DELETE"
        return sqlite3.Connection.execute(self, sql, *a)
def connect(db, *a, **k):
    if fake == "spy":
        name = str(db)
        if name.startswith("file:"):
            name = urllib.parse.unquote(name[5:].split("?", 1)[0])
        if name != ":memory:":
            with open(os.environ["SPY_LOG"], "a") as fh:
                fh.write(name + "\n")
    return real(db, *a, factory=Conn, **k)
sqlite3.connect = connect
if fake == "spy" and not os.environ.get("AGENTIK_STATE_DB"):
    import agentik_harness
    from agentik_core import state_db
    state_db.__file__ = os.path.join(os.environ["HOME"], ".local/share/agentik-harness/tree/state_db.py")
if fake.startswith("ver:"):
    sqlite3.sqlite_version = fake[4:]
    sqlite3.sqlite_version_info = tuple(int(n) for n in fake[4:].split("."))
"""
CLI = FAKES + ("sys.argv = ['agentik-harness'] + sys.argv[2:]\n"
               "runpy.run_module('agentik_harness.cli_entry', run_name='__main__', alter_sys=True)\n")
STORE = "import json, sys, time, agentik_harness\nfrom agentik_core import state_db\n"

ROW = ("# Row {key}: a fixture row\n\n| item | value |\n|---|---|\n| level | S3 |\n"
       "| branch | {key} |\n| base | main |\n| done | |\n")
NICE = ("# Nice to have\n\n| id | level | area | finding | evidence | from |\n"
        "|---|---|---|---|---|---|\n| {fid} | S3 | core | {text} | none | {name} |\n")


def repos(ctx):
    if not hasattr(ctx, "repos"):
        ctx.repos = {}
    return ctx.repos


def records_repo(ctx, name, fid="n1", text=None, key="alpha"):
    """A product records repository: its config, one row and one parked finding; the store's
    folder is made, since nothing in the store makes one."""
    os.makedirs(os.path.dirname(ctx.env["AGENTIK_STATE_DB"]), exist_ok=True)
    top = fx.repo(ctx, name, {
        ".claude/agentik/config.yaml": "schema: agentik.repo/1\nrole: product\n",
        "history/rows/%s/row.md" % key: ROW.format(key=key),
        "NICE_TO_HAVE.md": NICE.format(fid=fid, text=text or "a widget finding of " + name,
                                       name=name),
    })
    repos(ctx)[name] = top
    return top


def expand(ctx, text):
    out = text
    for name, top in repos(ctx).items():
        out = out.replace("<%s>" % name, top)
    return out.replace("<tmp>", ctx.tmp)


def verb(ctx, argv, cwd, fake="none", env=None):
    ctx.p = fx.child(ctx, CLI, fake, *argv, cwd=cwd, env=env)
    return ctx.p


def store_json(ctx, code, *args):
    os.makedirs(os.path.dirname(ctx.env["AGENTIK_STATE_DB"]), exist_ok=True)
    return fx.child_json(ctx, STORE + code, *args)


def db_rows(path, sql):
    if not os.path.exists(path):
        return []
    conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def listing(top):
    """Each entry under `top`, folders included, with its kind, size and modification time."""
    seen = {}
    for folder, dirs, names in os.walk(top):
        for name in dirs + names:
            path = os.path.join(folder, name)
            st = os.lstat(path)
            seen[os.path.relpath(path, top)] = (st.st_mode, st.st_size, st.st_mtime_ns)
    st = os.lstat(top)
    seen["."] = (st.st_mode, st.st_mtime_ns)
    return seen


# ---- the store ----------------------------------------------------------------------------------

@step(r"a store made at the state path")
def store_made(ctx):
    store_json(ctx, "c = state_db.open(sys.argv[1], create=True); c.close(); print('{}')",
               ctx.env["AGENTIK_STATE_DB"])
    ctx.store_before = listing(os.path.dirname(ctx.env["AGENTIK_STATE_DB"]))


@step(r"a store opened by state_db\.open answers PRAGMA (busy_timeout|journal_mode)")
def store_pragma(ctx, name):
    ctx.answer = store_json(ctx, "c = state_db.open(sys.argv[1], create=True)\n"
                                 "print(json.dumps(c.execute('PRAGMA %s' % sys.argv[2]).fetchone()[0]))",
                            ctx.env["AGENTIK_STATE_DB"], name)


@step(r"the answer is (\w+)")
def the_answer(ctx, want):
    assert str(ctx.answer).lower() == want.lower(), (ctx.answer, want)


@step(r"state_db\.open makes a writable store where SQLite answers journal mode delete")
def open_delete(ctx):
    code = ("import agentik_harness\nfrom agentik_core import state_db\n"
            "try:\n    state_db.open(os.environ['AGENTIK_STATE_DB'], create=True)\n"
            "except state_db.Unavailable as exc:\n    print('Unavailable', exc)\n"
            "else:\n    print('opened')\n")
    os.makedirs(os.path.dirname(ctx.env["AGENTIK_STATE_DB"]), exist_ok=True)
    ctx.p = fx.child(ctx, FAKES + code, "delete")


@step(r"the open raises Unavailable naming the mode")
def raised_unavailable(ctx):
    assert ctx.p.returncode == 0, ctx.p.stderr[-800:]
    assert ctx.p.stdout.startswith("Unavailable") and "delete" in ctx.p.stdout.lower(), ctx.p.stdout


@step(r"`agentik (.+)` runs in (\w+) where SQLite (is \d+\.\d+\.\d+|has no FTS5|is as linked)")
def verb_with_sqlite(ctx, args, name, how):
    fake = {"has no FTS5": "nofts", "is as linked": "none"}.get(how) or "ver:" + how[3:]
    verb(ctx, shlex.split(expand(ctx, args)), repos(ctx)[name], fake)


@step(r"`agentik (.+)` runs in (\w+)")
def verb_runs(ctx, args, name):
    verb(ctx, shlex.split(expand(ctx, args)), repos(ctx)[name])


@step(r"the verb exits (\d+)")
def verb_exits(ctx, code):
    assert ctx.p.returncode == int(code), (ctx.p.returncode, ctx.p.stdout[-800:], ctx.p.stderr[-800:])


@step(r"the (unset|set|XDG|home) store path is (made|named)")
def store_path(ctx, which, how):
    if which in ("XDG", "home"):
        del ctx.env["AGENTIK_STATE_DB"]
    if which == "home":
        del ctx.env["XDG_STATE_HOME"]
        ctx.want_db = os.path.join(ctx.home, ".local", "state", "agentik", "state.db")
    elif which == "XDG":
        ctx.want_db = os.path.join(ctx.state, "agentik", "state.db")
    else:
        ctx.want_db = os.path.join(ctx.tmp, "elsewhere", "chosen.db")
        ctx.env["AGENTIK_STATE_DB"] = ctx.want_db
    os.makedirs(os.path.dirname(ctx.want_db), exist_ok=True)
    fx.child_json(ctx, STORE + "state_db.open(sys.argv[1], create=True).close(); print('{}')", ctx.want_db)


@step(r"`agentik (.+)` runs in (\w+) with each SQLite open logged")
def verb_spied(ctx, args, name):
    ctx.spy = os.path.join(ctx.tmp, "spy.log")
    env = dict(ctx.env, SPY_LOG=ctx.spy)
    verb(ctx, shlex.split(expand(ctx, args)), repos(ctx)[name], "spy", env)


@step(r"the store opened is that path, and no other")
def opened_that(ctx):
    assert os.path.exists(ctx.spy), ("no open logged", ctx.p.returncode, ctx.p.stderr[-800:])
    with open(ctx.spy) as fh:
        seen = {os.path.realpath(ln.strip()) for ln in fh if ln.strip()}
    assert seen == {os.path.realpath(ctx.want_db)}, (seen, ctx.want_db, ctx.p.stderr[-400:])


@step(r"the hook event (\w+) runs with each SQLite open logged")
def hook_spied(ctx, event):
    ctx.spy = os.path.join(ctx.tmp, "spy.log")
    env = dict(ctx.env, SPY_LOG=ctx.spy)
    top = repos(ctx).get("proj") or fx.repo(ctx, "proj")
    payload = {"session_id": "proj-conv", "cwd": top, "hook_event_name": event,
               "transcript_path": os.path.join(ctx.tmp, "none.jsonl"),
               "tool_name": "Bash", "tool_input": {"command": "ls"}, "prompt": "hello"}
    code = ("from agentik_harness import hooks\n"
            "try:\n    hooks.handle_hook_event(sys.argv[2], json.loads(sys.argv[3]))\n"
            "except Exception as exc:\n    print('raised', type(exc).__name__)\n"
            "print('hook done')\n")
    ctx.p = fx.child(ctx, FAKES + "import json\n" + code, "spy", event, json.dumps(payload),
                     cwd=top, env=env)


@step(r"no SQLite connection named a file, and the state path's folder is unchanged")
def no_store_open(ctx):
    assert ctx.p.returncode == 0 and "hook done" in ctx.p.stdout, (ctx.p.stdout[-400:],
                                                                   ctx.p.stderr[-800:])
    seen = []
    if os.path.exists(ctx.spy):
        with open(ctx.spy) as fh:
            seen = [ln.strip() for ln in fh if ln.strip()]
    assert not seen, ("the hook opened", seen)
    folder = os.path.dirname(ctx.env["AGENTIK_STATE_DB"])
    now = listing(folder) if os.path.isdir(folder) else {}
    assert now == getattr(ctx, "store_before", now), (getattr(ctx, "store_before", None), now)


@step(r"no file is at the state path")
def no_file(ctx):
    path = ctx.env["AGENTIK_STATE_DB"]
    folder = os.path.dirname(path)
    names = os.listdir(folder) if os.path.isdir(folder) else []
    assert not [n for n in names if n.startswith(os.path.basename(path))], names


@step(r"a review report is indexed by state_db\.add_review_artifact")
def review_artifact(ctx):
    ctx.report = fx.write(os.path.join(ctx.tmp, "reports", "review-1.md"), "# Review 1\nproj holds.\n")
    ctx.row = store_json(ctx, "c = state_db.open(sys.argv[1], create=True)\n"
                              "i = state_db.add_review_artifact(c, sys.argv[2], None, time.time())\n"
                              "print(json.dumps(list(c.execute('SELECT sha256, bytes FROM review_artifacts "
                              "WHERE id = ?', (i,)).fetchone())))",
                         ctx.env["AGENTIK_STATE_DB"], ctx.report)


@step(r"the row holds the SHA-256 of the report's bytes")
def artifact_digest(ctx):
    with open(ctx.report, "rb") as fh:
        data = fh.read()
    assert ctx.row == [hashlib.sha256(data).hexdigest(), len(data)], ctx.row


# ---- records, work and findings -----------------------------------------------------------------

@step(r"a records repository (\w+)(?: whose finding reads \"(.+)\")?")
def given_records(ctx, name, text=None):
    records_repo(ctx, name, fid="n1" if name == "proj" else "n2", text=text)


@step(r"its rows are imported")
def rows_imported(ctx, which=None):
    for name, top in sorted(repos(ctx).items()):
        p = verb(ctx, ["work", "import-rows", "--json"], top)
        assert p.returncode == 0, (name, p.stdout[-600:], p.stderr[-600:])


@step(r"(\w+)'s row file has an? (staged|unstaged) edit")
def row_edit(ctx, name, how):
    top = repos(ctx)[name]
    with open(os.path.join(top, "history/rows/alpha/row.md"), "a") as fh:
        fh.write("\nan edit\n")
    if how == "staged":
        fx.git(ctx, top, "add", "history/rows/alpha/row.md")


@step(r"the store holds no work item")
def no_items(ctx):
    rows = db_rows(ctx.env["AGENTIK_STATE_DB"], "SELECT COUNT(*) FROM work_items")
    assert not rows or rows[0][0] == 0, rows


@step(r"each listed item holds these keys first, in this order")
def leading_keys(ctx):  # the schema's readers take a key by its name, so later keys may follow
    doc = json.loads(ctx.p.stdout.strip().splitlines()[-1])
    assert doc["rows"], doc
    want = ctx.text.split()
    for row in doc["rows"]:
        assert want and list(row)[:len(want)] == want, (list(row), want)


@step(r"(\w+) has a worktree for its row alpha")
def worktree(ctx, name):
    ctx.wt = os.path.join(ctx.tmp, "repos", "alpha-wt")
    fx.git(ctx, repos(ctx)[name], "worktree", "add", "-q", "-b", "alpha", ctx.wt)


@step(r"a file is written in that worktree")
def dirty_wt(ctx):
    fx.write(os.path.join(ctx.wt, "scratch.txt"), "proj\n")


@step(r"the listed row alpha reads dirty (\d+)")
def dirty_count(ctx, n):
    doc = json.loads(ctx.p.stdout.strip().splitlines()[-1])
    got = [r for r in doc["rows"] if r["row"] == "alpha"]
    assert got and got[0]["dirty"] == int(n), (got, ctx.p.stderr[-400:])


@step(r"a check-queue job (\w+) labelled alpha is recorded in the store")
def gate_job(ctx, job):
    # as the check queue records one: it ran in proj at the tip of the row's branch. Each a minute
    # after the last, so the one recorded last is the newest
    ctx.jobs = getattr(ctx, "jobs", 0) + 1
    top = repos(ctx)["proj"]
    if not fx.git(ctx, top, "branch", "--list", "alpha").strip():
        fx.git(ctx, top, "branch", "alpha")
    head = fx.git(ctx, top, "rev-parse", "alpha").strip()
    code = ("c = state_db.open(sys.argv[1], create=True)\n"
            "at = time.time() + 60 * int(sys.argv[3])\n"
            "state_db.upsert_gate_result(c, {'id': sys.argv[2], 'repo': sys.argv[4], 'head': sys.argv[5],\n"
            "    'label': 'alpha', 'exit': 1, 'started': at, 'ended': at}, sys.argv[2] + '.json')\n"
            "c.close(); print('{}')\n")
    store_json(ctx, code, ctx.env["AGENTIK_STATE_DB"], job, str(ctx.jobs), top, head)


@step(r"the listed row alpha reads check-queue job (\w+)")
def gate_of(ctx, job):
    doc = json.loads(ctx.p.stdout.strip().splitlines()[-1])
    got = [r for r in doc["rows"] if r["row"] == "alpha"]
    assert got, (doc, ctx.p.stderr[-400:])
    gate = got[0]["gate"]
    if job == "none":
        assert gate is None, gate
    else:
        assert gate is not None and gate["id"] == job and gate["label"] == "alpha", gate
        assert gate["against_tip"] == "current", gate


@step(r"the decisions tool is on PATH from this tree")
def decisions_tool(ctx):
    tool = os.path.join(os.path.dirname(fx.TOP), "decisions", "plugin", "bin", "agentik-decisions")
    assert os.path.exists(tool), tool
    fx.write(os.path.join(ctx.stubs, "agentik-decisions"), '#!/bin/sh\nexec "%s" "$@"\n' % tool, 0o755)


@step(r"`agentik-decisions backlog --json` and `agentik findings list --json` run in (\w+)")
def both_lists(ctx, name):
    top = repos(ctx)[name]
    p = fx.run(ctx, [os.path.join(ctx.stubs, "agentik-decisions"), "backlog", "--json", top], cwd=top)
    assert p.returncode == 0, (p.stdout[-400:], p.stderr[-400:])
    ctx.backlog = json.loads(p.stdout.strip().splitlines()[-1])
    p = verb(ctx, ["findings", "list", "--json"], top)
    assert p.returncode == 0, (p.stdout[-400:], p.stderr[-400:])
    ctx.findings = json.loads(p.stdout.strip().splitlines()[-1])


@step(r"each finding listed holds every key of the backlog's item")
def keys_held(ctx):
    items = [i for r in ctx.backlog["repos"] for i in r["items"]]
    found = [i for r in ctx.findings["repos"] for i in r["items"]]
    assert items and found, (ctx.backlog, ctx.findings)
    want = set(items[0])
    for item in found:
        assert want <= set(item), sorted(want - set(item))


@step(r"finding n1 is set to level (S\d) in (\w+) with the reason (.+?)(?: and the reproduction (.+))?")
def level(ctx, lvl, name, reason, repro=None):
    def unquote(t):  # a quoted text carries its escapes, as `\x07`
        return t[1:-1].encode("ascii").decode("unicode_escape") if t.startswith('"') else t
    text = unquote(reason)
    extra = ["--reproducer", unquote(repro)] if repro else []
    verb(ctx, ["findings", "level", "n1", lvl, "--reason", text, "--json"] + extra, repos(ctx)[name])


@step(r"finding n1 reads level (S\d)")
def finding_level(ctx, lvl):
    rows = db_rows(ctx.env["AGENTIK_STATE_DB"], "SELECT level FROM findings WHERE ext_id = 'n1'")
    assert rows == [(lvl,)], rows


# ---- state export and search --------------------------------------------------------------------

@step(r"(\w+)'s state is exported twice")
def export_twice(ctx, name):
    top = repos(ctx)[name]
    snaps = []
    for _ in range(2):
        p = verb(ctx, ["state", "export", "--json"], top)
        assert p.returncode == 0, (p.stdout[-400:], p.stderr[-400:])
        with open(os.path.join(top, "state", "snapshot-open.json"), "rb") as fh:
            snaps.append(fh.read())
        time.sleep(1.1)
    ctx.snaps = snaps


@step(r"the two snapshots are byte-equal and hold the open row")
def snaps_equal(ctx):
    a, b = ctx.snaps
    assert a == b
    assert [w["key"] for w in json.loads(a)["work_items"]] == ["alpha"], a[:400]


@step(r"the snapshots hold the parked S3 finding n1")
def snaps_findings(ctx):
    found = json.loads(ctx.snaps[0])["findings"]
    assert [(f["ext_id"], f["level"], f["status"]) for f in found] == [("n1", "S3", "parked")], found


@step(r"(\w+)'s row alpha was closed (\d+(?:\.\d+)?) days ago")  # half a day either side of the bound
def closed_ago(ctx, name, days):
    store_json(ctx, "c = state_db.open(sys.argv[1], create=True)\n"
                    "c.execute(\"UPDATE work_items SET status = 'closed', closed_at = ? WHERE key = 'alpha'\", "
                    "(state_db.iso(time.time() - float(sys.argv[2]) * 86400),))\nprint('{}')",
               ctx.env["AGENTIK_STATE_DB"], days)


@step(r"(\w+)'s state is exported")
def export_once(ctx, name):
    top = repos(ctx)[name]
    verb(ctx, ["state", "export", "--json"], top)
    assert ctx.p.returncode == 0, (ctx.p.stdout[-400:], ctx.p.stderr[-400:])
    with open(os.path.join(top, "state", "snapshot-open.json")) as fh:
        ctx.snap = json.load(fh)


@step(r"the snapshot holds (a|no) tombstone for alpha")
def tombstone(ctx, which):
    keys = [t["key"] for t in ctx.snap["closed_tombstones"]]
    assert keys == (["alpha"] if which == "a" else []), ctx.snap["closed_tombstones"]


@step(r"the search hits name only (\w+)'s finding")
def hits_only(ctx, name):
    doc = json.loads(ctx.p.stdout.strip().splitlines()[-1])
    ids = sorted(h["id"] for h in doc["hits"])
    want = {"proj": ["n1"], "beta": ["n2"]}[name]
    assert ids == want, (ids, doc["hits"])
