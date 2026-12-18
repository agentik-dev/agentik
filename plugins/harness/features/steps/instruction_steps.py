"""Steps of features/instruction-files.feature: spec record 10 over
`agentik_core.content_fence.validate_instruction_files` in a child interpreter."""

import os

from gherkin_run import step
from features.steps import fixture as fx


@step(r'a repository whose CLAUDE.md is a symbolic link to "([^"]+)"')
def claude_link(ctx, target):
    ctx.top = fx.repo(ctx, "proj", {target: "# guide\n"})
    os.symlink(target, os.path.join(ctx.top, "CLAUDE.md"))


@step(r"a repository whose CLAUDE.md is a regular file")
def claude_file(ctx):
    ctx.top = fx.repo(ctx, "proj", {"CLAUDE.md": "# proj\n"})


@step(r"the instruction files are validated")
def validate(ctx):
    code = fx.CORE + (
        "r = content_fence.validate_instruction_files(sys.argv[1])\n"
        "print(json.dumps({'ok': r.ok, 'errors': list(r.errors)}))\n")
    ctx.result = fx.child_json(ctx, code, ctx.top)


@step(r'they are refused with "([^"]+)"')
def refused_with(ctx, sentence):
    r = ctx.result
    assert r["ok"] is False and sentence in r["errors"], r


@step(r"they are taken")
def taken(ctx):
    assert ctx.result == {"ok": True, "errors": []}, ctx.result
