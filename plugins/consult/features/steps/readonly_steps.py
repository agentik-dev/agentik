"""Steps of features/readonly.feature over the fixtures of tests/test_c1_check.py.

scripts/gherkin-run loads this file with the working folder on sys.path, so `tests` is the
repo's suite; `make acceptance` runs it with plugin/lib on PYTHONPATH, as `make test` does.
"""

import json
import os

from gherkin_run import step
from tests import test_c1_check as c1

FINDINGS = {"render-lint": c1.RECORDED["render-lint lint"],
            "render-check": c1.RECORDED["render-check stale"],
            "audit": c1.RECORDED["audit marks"], "backlog": c1.RECORDED["backlog red"],
            "charter": c1.RECORDED["charter refused"]}
NINE = {"render-lint", "render-check", "backlog-check", "recordlint", "doclint",
        "charter-check", "description-bytes", "readme-top", "hygiene"}


def snapshot(case, top):
    """The suite's snapshot (each file's bytes and mtime, each folder's mtime, .git whole) with
    each path's mode added, and the repo's top folder as an entry of its own: a chmod moves no
    mtime, and the suite's walk lists no entry for the top."""
    seen = {path: kept + (os.lstat(path).st_mode,) for path, kept in case.snapshot(top).items()}
    st = os.lstat(top)
    seen[top] = ("top", st.st_mtime_ns, st.st_mode)
    return seen


def ran(ctx):
    """check ran and wrote its report: an uncaught exception exits 1 too."""
    p = ctx.p
    assert "Traceback" not in p.stderr, ("check raised", p.stderr[-400:])
    if ctx.form == "json":
        try:
            got = json.loads(p.stdout)
        except ValueError:
            raise AssertionError(("standard output is not JSON", p.stdout[:200], p.stderr[-200:]))
        assert isinstance(got, dict) and isinstance(got.get("checks"), list) and got["checks"], \
            ("no checks in the JSON report", p.stdout[:200])
        return got
    assert any(name in p.stdout for name in NINE), \
        ("standard output names no checker", p.stdout[:200], p.stderr[-200:])
    return None


@step(r"the two tools are stubs that report a finding for each checker")
def stubs(ctx):
    case = c1.Readonly("test_readonly_a_finding_for_each_checker_changes_no_byte")
    case.setUp()
    ctx.cleanup(case.doCleanups)
    case.spec(c1.CLEAN_SPEC, **FINDINGS)
    ctx.case = case


@step(r"a repo with a finding for each checker")
def repo(ctx):
    files = dict(c1.CLEAN)
    files.update({"README.md": "# widgets\n", "notes.txt": "host %s\n" % c1.ADDRESS,
                  "HANDOFF.md": c1.HANDOFF + "| 1 | again | S9 | widgets | here | open |\n",
                  "plugin/commands/paint.md": "---\nallowed-tools: Bash\n---\n",
                  "history/sittings/2026-01-01-1.md": "# no\n"})
    ctx.top = ctx.case.repo(files=files)
    ctx.case.git(ctx.top, "add", "README.md")
    ctx.before = snapshot(ctx.case, ctx.top)


@step(r"check runs over the repo in (json|text) form")
def run_check(ctx, form):
    ctx.form = form
    argv = ["check", "--json", ctx.top] if form == "json" else ["check", ctx.top]
    ctx.p = ctx.case.run_tool(*argv)


@step(r"check exits 1 with a failure from each of the nine checkers")
def nine(ctx):
    assert ctx.p.returncode == 1, ("exit", ctx.p.returncode, ctx.p.stderr)
    got = ran(ctx)
    failed = set(r["checker"] for r in got["checks"] if r["status"] == "fail")
    assert failed == NINE, ("failed checkers differ", sorted(failed ^ NINE))


@step(r"check exits 1")
def exits_1(ctx):
    assert ctx.p.returncode == 1, ("exit", ctx.p.returncode, ctx.p.stderr)
    ran(ctx)


@step(r"no file or folder of the repo changed")
def unchanged(ctx):
    after = snapshot(ctx.case, ctx.top)
    changed = sorted(p for p in set(after) | set(ctx.before) if after.get(p) != ctx.before.get(p))
    assert not changed, ("paths written, made or removed", changed)
