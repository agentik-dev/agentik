"""Steps of features/content.feature: spec record 9 over `agentik_core.repo_config` and
`agentik_core.content_fence`, each called in a child interpreter under the fixture home."""

import os

from gherkin_run import step
from features.steps import fixture as fx

CONFIG = os.path.join(".claude", "agentik", "config.yaml")
SHAPES = {
    "flow mapping": "schema: agentik.repo/1\nrole: content\ncontent: {check_timeout_sec: 5}\n",
    "list": "- schema\n- role\n",
}


def content_config(timeout=None, extra=""):
    text = "schema: agentik.repo/1\nrole: content\ncontent:\n  allow_write:\n    - \"docs/**\"\n"
    if timeout is not None:
        text += "  check_timeout_sec: %s\n" % timeout
    return text + extra


def make(ctx, text, files=None):
    files = dict(files or {})
    files[CONFIG] = text
    ctx.top = fx.repo(ctx, "proj", files)
    ctx.config = os.path.join(ctx.top, CONFIG)


@step(r"a fixture home")
def fixture_home(ctx):
    fx.home(ctx)


@step(r"a repository whose config reads")
def config_reads(ctx):
    make(ctx, ctx.text + "\n")


@step(r'a repository whose role line is "([^"]+)" and which holds a content key')
def config_role_content(ctx, role):
    # `none` writes no role line: the statement refuses a `content` key wherever the role is
    # not `content`, an absent role included.
    role = "" if role == "none" else role + "\n"
    make(ctx, "schema: agentik.repo/1\n" + role + "content:\n  check_timeout_sec: 60\n")


@step(r"a repository whose config is the (flow mapping|list) text")
def config_shape(ctx, shape):
    make(ctx, SHAPES[shape])


@step(r"a content repository whose check timeout is (\d+)")
def content_timeout(ctx, seconds):
    make(ctx, content_config(seconds))


@step(r"a content repository with no check timeout")
def content_default(ctx):
    make(ctx, content_config())


@step(r'a content repository protecting "([^"]+)" with "([^"]+)" a symbolic link to "([^"]+)"')
def content_link(ctx, pattern, link, target):
    extra = "  protect_design:\n    - \"%s\"\n" % pattern
    make(ctx, content_config(None, extra), {target + "/index.md": "# design\n"})
    os.symlink(target, os.path.join(ctx.top, link))


@step(r"the strict reader reads the repository")
def read_repo(ctx):
    ctx.p = fx.child(ctx, fx.CORE + "sys.exit(repo_config.main(sys.argv[1:]))", ctx.top)


@step(r"the reader exits (\d+)")
def reader_exits(ctx, code):
    p = ctx.p
    assert "Traceback" not in p.stderr, p.stderr[-800:]
    assert p.returncode == int(code), ("exit", p.returncode, p.stderr[-400:])


@step(r"the reader refuses it with exit 2 at line (\d+)")
def refused_at(ctx, line):
    p = ctx.p
    assert "Traceback" not in p.stderr, p.stderr[-800:]
    assert p.returncode == 2, ("exit", p.returncode, p.stdout[-200:], p.stderr[-400:])
    where = "%s:%s: " % (ctx.config, line)
    assert p.stderr.startswith(where), ("refusal names another file or line", where, p.stderr)


@step(r"the reading's check timeout is (\d+)")
def reading_timeout(ctx, seconds):
    got = fx.child_json(ctx, fx.CORE + "print(json.dumps(repo_config.read(sys.argv[1]).content))",
                        ctx.top)
    assert got["check_timeout_sec"] == int(seconds), got


@step(r'the fence judges a write to "([^"]+)"')
def fence_judges(ctx, rel):
    code = fx.CORE + (
        "d = content_fence.ContentFence.from_repo(sys.argv[1]).check_write(sys.argv[2])\n"
        "print(json.dumps({'allowed': d.allowed, 'plane': d.plane, 'rel': d.rel_path,\n"
        "                  'pattern': d.matched_pattern}))\n")
    ctx.decision = fx.child_json(ctx, code, ctx.top, os.path.join(ctx.top, rel))


@step(r'the write is refused by the pattern "([^"]+)" at "([^"]+)"')
def refused_by(ctx, pattern, rel):
    d = ctx.decision
    assert d["allowed"] is False, d
    assert d["pattern"] == pattern and d["rel"] == rel, d


@step(r'the glob "([^"]+)" is matched against "([^"]+)"')
def glob(ctx, pattern, path):
    ctx.match = fx.child_json(
        ctx, fx.CORE + "print(json.dumps(content_fence.glob_match(sys.argv[2], sys.argv[1])))",
        pattern, path)


@step(r"the match reads (true|false)")
def match_reads(ctx, verdict):
    assert ctx.match is (verdict == "true"), ctx.match


@step(r"a foreground check that (sleeps 30 seconds|exits at once|prints its working folder) "
      r"runs with a bound of (\d+) seconds")
def foreground(ctx, what, bound):
    argv = {"sleeps 30 seconds": ["/bin/sleep", "30"], "exits at once": ["/usr/bin/true"],
            "prints its working folder": ["/bin/sh", "-c", "pwd -P"]}[what]
    ctx.worktrees = fx.git(ctx, ctx.top, "worktree", "list", "--porcelain")
    code = fx.CORE + (
        "import time\nt0 = time.monotonic()\n"
        "r = content_fence.run_foreground_check(sys.argv[1], sys.argv[3:], float(sys.argv[2]))\n"
        "wall = time.monotonic() - t0\n"
        "print(json.dumps({'timed_out': r.timed_out, 'bound': r.timeout_sec, 'wall': wall,\n"
        "                  'elapsed': r.elapsed_sec, 'stdout': r.stdout, 'rc': r.returncode,\n"
        "                  'made': r.worktrees_created}))\n")
    ctx.check = fx.child_json(ctx, code, ctx.top, bound, *argv)


@step(r"the check timed out at (\d+) seconds")
def timed_out_at(ctx, seconds):
    c, s = ctx.check, float(seconds)
    assert c["timed_out"] is True and c["bound"] == s, c
    # Ended at the bound: the call's own wall time, measured around it, and the time it reports
    # both lie in [s, s + 0.9). A check ended one second late reads at least s + 1 and fails.
    assert s <= c["wall"] < s + 0.9 and s <= c["elapsed"] < s + 0.9, c


@step(r"the check's bound reads (\d+) seconds")
def bound_reads(ctx, seconds):
    c = ctx.check
    assert c["bound"] == float(seconds) and c["timed_out"] is False and c["rc"] == 0, c


@step(r"the check ran in the repository's checkout")
def ran_in_checkout(ctx):
    c = ctx.check
    assert c["rc"] == 0 and c["stdout"].strip() == os.path.realpath(ctx.top), (c, ctx.top)


@step(r"the repository's worktree list is unchanged")
def worktrees_unchanged(ctx):
    after = fx.git(ctx, ctx.top, "worktree", "list", "--porcelain")
    assert after == ctx.worktrees and ctx.check["made"] == 0, (ctx.worktrees, after, ctx.check)
